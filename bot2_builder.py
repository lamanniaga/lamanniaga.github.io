#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bot 2 - SME Website Builder
===========================
Reads leads.json and, for every client that is new or changed:

  1. Asks Google Gemini (gemini-3.8-flash, multimodal when brand_refs/{slug}.jpg
     exists) for a *design spec*: exact brand hex colours, style, fonts and
     Bahasa Melayu copy.
  2. Renders a responsive single-file website  -> docs/{slug}.html
     (hero, services, WhatsApp appointment calendar, demo/active banner).
  3. Rebuilds the directory page                -> docs/index.html
  4. Records a 15s mobile (390x844) Playwright walkthrough, converts it with
     ffmpeg                                      -> videos/{slug}_demo.mp4
  5. Posts the live link + the mp4 + a ready-to-copy BM WhatsApp pitch to
     DISCORD_WEBHOOK_URL.

Why a "spec" instead of raw HTML from the model?  The booking calendar,
layout and accessibility are deterministic code that always works; Gemini only
decides the creative parts (colours, fonts, wording).  If only the status
changes (demo <-> active) the site is re-rendered from the cached spec: no
Gemini call, no new video, just a short Discord note.

Usage (the workflow runs these two phases, with a git commit in between so the
live link exists by the time the Discord message arrives):

    python bot2_builder.py build
    python bot2_builder.py notify

Environment: GEMINI_API_KEY, DISCORD_WEBHOOK_URL, FORCE_ALL ("true" = rebuild
everything), GITHUB_REPOSITORY (set automatically by GitHub Actions),
optional SITE_BASE_URL, GEMINI_MODEL, PITCH_PRICE.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# --------------------------------------------------------------------------- #
# Paths & settings
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parent
LEADS_FILE = ROOT / "leads.json"
BRAND_DIR = ROOT / "brand_refs"
DOCS_DIR = ROOT / "docs"
VIDEO_DIR = ROOT / "videos"
STATE_FILE = ROOT / ".bot2_state.json"
OUT_DIR = ROOT / "build_out"          # scratch space, never committed
NOTIFY_FILE = OUT_DIR / "notify.json"

RESERVED_SLUGS = {"index", "admin"}
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
PITCH_PRICE = os.getenv("PITCH_PRICE", "RM180")
MYT = timezone(timedelta(hours=8))

# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")
    return t[:60].strip("-")


def normalize_whatsapp(value) -> str:
    d = re.sub(r"\D", "", str(value or ""))
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0"):
        d = "6" + d
    elif d.startswith("1"):
        d = "60" + d
    return d if re.fullmatch(r"601\d{7,9}", d) else ""


def pretty_phone(wa: str) -> str:
    rest = wa[2:]
    return f"+60 {rest[:2]}-{rest[2:5]} {rest[5:]}"


def clip(value, limit: int, default: str = "") -> str:
    if not isinstance(value, (str, int, float)):
        return default
    s = re.sub(r"\s+", " ", str(value)).strip()
    return s[:limit].rstrip() or default


def site_base() -> str:
    override = os.getenv("SITE_BASE_URL", "").strip()
    if override:
        return override.rstrip("/") + "/"
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        if name.lower() == f"{owner.lower()}.github.io":
            return f"https://{owner.lower()}.github.io/"
        return f"https://{owner.lower()}.github.io/{name}/"
    return ""


def live_url(slug: str) -> str:
    base = site_base()
    return f"{base}{slug}.html" if base else f"(set GITHUB_REPOSITORY) {slug}.html"


def fill(template: str, values: dict) -> str:
    """Single-pass __TOKEN__ replacement (inserted text is never re-scanned)."""
    return re.sub(r"__([A-Z_]+)__", lambda m: str(values.get(m.group(1), m.group(0))), template)


# --------------------------------------------------------------------------- #
# Colour maths (keeps AI-chosen palettes readable)
# --------------------------------------------------------------------------- #
def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(c) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(x))) for x in c)


def _lum(h: str) -> float:
    def f(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (f(x) for x in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def mix(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] * (1 - t) + rb[i] * t for i in range(3)])


def best_on(*backgrounds: str) -> str:
    return max(("#ffffff", "#111827"), key=lambda c: min(contrast(c, b) for b in backgrounds))


def clean_hex(value, default: str) -> str:
    if isinstance(value, str):
        v = value.strip()
        if re.fullmatch(r"#[0-9a-fA-F]{3}", v):
            v = "#" + "".join(ch * 2 for ch in v[1:])
        if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            return v.lower()
    return default


# --------------------------------------------------------------------------- #
# leads.json
# --------------------------------------------------------------------------- #
def normalize_lead(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("entry bukan objek JSON")
    name = clip(raw.get("name"), 80)
    if not name:
        raise ValueError("tiada nama perniagaan")
    slug = slugify(raw.get("slug") or name)
    if not slug or slug in RESERVED_SLUGS:
        raise ValueError(f"slug '{slug}' tidak sah atau dikhaskan")
    wa = normalize_whatsapp(raw.get("whatsapp"))
    if not wa:
        raise ValueError(f"nombor WhatsApp tidak sah: {raw.get('whatsapp')!r} (guna format 601xxxxxxxx)")
    services = raw.get("services") or []
    if isinstance(services, str):
        services = services.split(",")
    cleaned, seen = [], set()
    for s in services:
        s = clip(s, 70)
        if s and s.lower() not in seen:
            seen.add(s.lower())
            cleaned.append(s)
    return {
        "name": name,
        "slug": slug,
        "status": "active" if str(raw.get("status", "demo")).strip().lower() == "active" else "demo",
        "tagline": clip(raw.get("tagline"), 120),
        "whatsapp": wa,
        "location": clip(raw.get("location"), 120) or "Malaysia",
        "services": cleaned[:12] or ["Pertanyaan Umum"],
    }


def load_leads():
    """Returns (valid_leads, problems[str])."""
    if not LEADS_FILE.exists():
        return [], []
    try:
        data = json.loads(LEADS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"leads.json bukan JSON yang sah: {e}")
    if not isinstance(data, list):
        raise SystemExit("leads.json mesti berupa senarai (array) []")
    leads, problems, seen = [], [], set()
    for i, raw in enumerate(data):
        try:
            lead = normalize_lead(raw)
            if lead["slug"] in seen:
                raise ValueError(f"slug '{lead['slug']}' berulang")
            seen.add(lead["slug"])
            leads.append(lead)
        except ValueError as e:
            label = raw.get("name", f"#{i + 1}") if isinstance(raw, dict) else f"#{i + 1}"
            problems.append(f"{label}: {e}")
    return leads, problems


def find_brand_image(slug: str):
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        p = BRAND_DIR / f"{slug}{ext}"
        if p.exists() and p.stat().st_size > 0:
            return p
    return None


def content_hash(lead: dict, img: Path | None) -> str:
    payload = {k: lead[k] for k in ("name", "slug", "tagline", "whatsapp", "location", "services")}
    h = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    if img:
        h.update(img.read_bytes())
    return h.hexdigest()


def load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Gemini
# --------------------------------------------------------------------------- #
FONT_CHOICES = {
    "Poppins": "Poppins:wght@400;500;600;700",
    "Montserrat": "Montserrat:wght@400;500;600;700",
    "Playfair Display": "Playfair+Display:wght@500;600;700",
    "Inter": "Inter:wght@400;500;600;700",
    "Nunito": "Nunito:wght@400;600;700",
    "DM Sans": "DM+Sans:wght@400;500;700",
    "Lora": "Lora:wght@400;500;600;700",
    "Raleway": "Raleway:wght@400;500;600;700",
}
SERIF_FONTS = {"Playfair Display", "Lora"}
VIBES = ("modern", "elegant", "bold", "friendly", "clean")
RADII = {"sharp": ("4px", "4px"), "soft": ("12px", "10px"), "round": ("22px", "999px")}
DEFAULT_PALETTE = {
    "primary": "#0f766e",
    "secondary": "#134e4a",
    "accent": "#f59e0b",
    "background": "#ffffff",
    "surface": "#f6f7f9",
    "text": "#111827",
}

SCHEMA_EXAMPLE = """{
  "palette": {
    "primary": "#RRGGBB",
    "secondary": "#RRGGBB",
    "accent": "#RRGGBB",
    "background": "#RRGGBB",
    "surface": "#RRGGBB",
    "text": "#RRGGBB"
  },
  "style": {
    "vibe": "modern | elegant | bold | friendly | clean",
    "radius": "sharp | soft | round",
    "hero_layout": "center | left"
  },
  "fonts": { "heading": "<one of the allowed fonts>", "body": "<one of the allowed fonts>" },
  "hero": {
    "headline": "max 70 chars",
    "subheadline": "max 160 chars",
    "cta": "max 25 chars, e.g. Tempah Sekarang"
  },
  "about": { "title": "max 50 chars", "text": "max 300 chars" },
  "highlights": [
    { "icon": "one emoji", "title": "max 30 chars", "text": "max 110 chars" },
    { "icon": "one emoji", "title": "max 30 chars", "text": "max 110 chars" },
    { "icon": "one emoji", "title": "max 30 chars", "text": "max 110 chars" }
  ],
  "services": [
    { "name": "EXACT service name from the input", "description": "max 110 chars", "icon": "one emoji" }
  ],
  "opening_hours": { "open": "HH:MM", "close": "HH:MM" },
  "closing_line": "max 90 chars"
}"""


def build_prompt(lead: dict, has_image: bool) -> str:
    if has_image:
        image_rule = (
            "Imej yang dilampirkan ialah rujukan jenama sebenar perniagaan ini (logo / gambar muka depan / "
            "FB cover). Ekstrak warna jenama SEBENAR daripada imej itu (hex yang tepat, bukan anggaran) dan "
            "tiru gaya visualnya (moden, klasik, ceria, mewah, dsb.). Warna primary mesti warna dominan jenama."
        )
    else:
        image_rule = (
            "Tiada imej rujukan. Pilih palet warna dan gaya yang sesuai dengan jenis perniagaan dan "
            "pelanggan sasarannya di Malaysia."
        )
    services = "\n".join(f"  - {s}" for s in lead["services"])
    fonts = ", ".join(FONT_CHOICES)
    return f"""Anda ialah pereka web dan penulis iklan (copywriter) untuk perniagaan kecil di Malaysia.
Hasilkan SPEC reka bentuk untuk laman web satu halaman bagi perniagaan ini.

PERNIAGAAN
- Nama: {lead['name']}
- Tagline: {lead['tagline'] or '(tiada)'}
- Lokasi: {lead['location']}
- Servis:
{services}

PERATURAN
1. {image_rule}
2. Semua teks untuk pelanggan mesti dalam Bahasa Melayu yang mesra, ringkas dan profesional
   (boleh selit perkataan English biasa seperti "booking" jika semula jadi).
3. JANGAN reka fakta: tiada harga, tiada tahun pengalaman, tiada testimoni, tiada pensijilan atau anugerah,
   tiada alamat jalan, tiada nombor telefon, tiada tuntutan "terbaik di Malaysia".
4. Semua warna ialah hex 6-digit. Pastikan "text" mudah dibaca di atas "background" dan "surface".
5. "fonts" mesti dipilih HANYA daripada: {fonts}.
6. "services" mesti mengandungi SEMUA servis di atas dengan nama yang SAMA PERSIS (satu entri setiap servis).
7. "opening_hours" ialah waktu tempahan yang munasabah untuk jenis perniagaan ini (format 24 jam).

Balas dengan JSON SAHAJA (tiada markdown, tiada penjelasan) mengikut struktur ini:
{SCHEMA_EXAMPLE}
"""


def parse_json(text: str):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    return json.loads(t)


def gemini_json(prompt: str, img_path: Path | None = None, retries: int = 5):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY belum ditetapkan di GitHub Secrets")
    parts = [{"text": prompt}]
    if img_path is not None:
        mime = {".png": "image/png", ".webp": "image/webp"}.get(img_path.suffix.lower(), "image/jpeg")
        parts.append({"inline_data": {"mime_type": mime,
                                      "data": base64.b64encode(img_path.read_bytes()).decode("ascii")}})
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.8,
            "maxOutputTokens": 4096,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    last = ""
    for attempt in range(retries):
        try:
            r = requests.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                              json=body, timeout=120)
        except requests.RequestException as e:
            last = f"rangkaian: {e}"
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            last = f"HTTP {r.status_code}: {r.text[:200]}"
            time.sleep(8 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Gemini HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]
                           if not p.get("thought"))
        except (KeyError, IndexError, TypeError):
            last = f"respons kosong/disekat: {json.dumps(data)[:200]}"
            time.sleep(3)
            continue
        try:
            return parse_json(text)
        except ValueError as e:
            last = f"JSON tidak sah: {e}"
            continue
    raise RuntimeError(f"Gemini gagal selepas {retries} cubaan - {last}")


def _hhmm(value, default: str) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return default


def sanitize_spec(raw, lead: dict) -> dict:
    """Turn (possibly messy) model output into a safe, fully-populated spec."""
    raw = raw if isinstance(raw, dict) else {}
    pal_raw = raw.get("palette") if isinstance(raw.get("palette"), dict) else {}
    pal = {k: clean_hex(pal_raw.get(k), d) for k, d in DEFAULT_PALETTE.items()}
    if contrast(pal["text"], pal["background"]) < 4.5:
        pal["text"] = best_on(pal["background"])
    if contrast(pal["text"], pal["surface"]) < 4.5:
        pal["surface"] = pal["background"]

    style = raw.get("style") if isinstance(raw.get("style"), dict) else {}
    vibe = style.get("vibe") if style.get("vibe") in VIBES else "modern"
    radius = style.get("radius") if style.get("radius") in RADII else "soft"
    layout = style.get("hero_layout") if style.get("hero_layout") in ("center", "left") else "left"

    fonts_raw = raw.get("fonts") if isinstance(raw.get("fonts"), dict) else {}
    heading = fonts_raw.get("heading") if fonts_raw.get("heading") in FONT_CHOICES else "Poppins"
    body = fonts_raw.get("body") if fonts_raw.get("body") in FONT_CHOICES else "Inter"

    tokens = {
        "primary": pal["primary"],
        "secondary": pal["secondary"],
        "accent": pal["accent"],
        "bg": pal["background"],
        "surface": pal["surface"],
        "text": pal["text"],
        "muted": mix(pal["text"], pal["background"], 0.38),
        "border": mix(pal["text"], pal["background"], 0.86),
        "on_primary": best_on(pal["primary"]),
        "on_hero": best_on(pal["primary"], pal["secondary"]),
    }
    tokens["link"] = pal["primary"] if contrast(pal["primary"], pal["background"]) >= 3 else pal["text"]
    if contrast(pal["accent"], pal["primary"]) >= 1.8 and contrast(pal["accent"], pal["secondary"]) >= 1.8:
        tokens["cta"] = pal["accent"]
    else:
        tokens["cta"] = tokens["on_hero"]
    tokens["on_cta"] = best_on(tokens["cta"])

    hero = raw.get("hero") if isinstance(raw.get("hero"), dict) else {}
    about = raw.get("about") if isinstance(raw.get("about"), dict) else {}
    loc = lead["location"]

    default_hl = [
        ("🗓️", "Tempahan mudah", "Pilih servis, tarikh dan masa dalam beberapa saat sahaja."),
        ("💬", "Terus ke WhatsApp", "Butiran tempahan dihantar terus kepada kami melalui WhatsApp."),
        ("📍", "Mudah dicari", f"Berada di {loc}."),
    ]
    hl_raw = raw.get("highlights") if isinstance(raw.get("highlights"), list) else []
    highlights = []
    for i in range(3):
        item = hl_raw[i] if i < len(hl_raw) and isinstance(hl_raw[i], dict) else {}
        d_icon, d_title, d_text = default_hl[i]
        highlights.append({
            "icon": clip(item.get("icon"), 4, d_icon),
            "title": clip(item.get("title"), 40, d_title),
            "text": clip(item.get("text"), 140, d_text),
        })

    svc_raw = raw.get("services") if isinstance(raw.get("services"), list) else []
    svc_map = {}
    for s in svc_raw:
        if isinstance(s, dict) and isinstance(s.get("name"), str):
            svc_map[s["name"].strip().lower()] = s
    services = []
    for name in lead["services"]:
        s = svc_map.get(name.lower(), {})
        services.append({
            "name": name,
            "description": clip(s.get("description"), 140, "Hubungi kami untuk maklumat lanjut."),
            "icon": clip(s.get("icon"), 4, "✨"),
        })

    hours_raw = raw.get("opening_hours") if isinstance(raw.get("opening_hours"), dict) else {}
    open_t = _hhmm(hours_raw.get("open"), "09:00")
    close_t = _hhmm(hours_raw.get("close"), "18:00")
    if open_t >= close_t:
        open_t, close_t = "09:00", "18:00"

    return {
        "tokens": tokens,
        "fonts": {"heading": heading, "body": body},
        "radius": radius,
        "vibe": vibe,
        "hero_layout": layout,
        "hero": {
            "headline": clip(hero.get("headline"), 90, lead["tagline"] or lead["name"]),
            "subheadline": clip(hero.get("subheadline"), 200,
                                f"Tempah janji temu anda di {lead['name']} melalui WhatsApp, pilih tarikh dan masa yang sesuai."),
            "cta": clip(hero.get("cta"), 30, "Tempah Sekarang"),
        },
        "about": {
            "title": clip(about.get("title"), 60, f"Kenapa pilih {lead['name']}"),
            "text": clip(about.get("text"), 360,
                         f"{lead['name']} menawarkan perkhidmatan yang boleh anda tempah dengan mudah. "
                         f"Pilih servis, tarikh dan masa, dan kami akan sahkan melalui WhatsApp."),
        },
        "highlights": highlights,
        "services": services,
        "hours": {"open": open_t, "close": close_t},
        "closing": clip(raw.get("closing_line"), 110, "Kami sedia membantu anda. Tempah slot anda sekarang."),
    }


def gemini_spec(lead: dict, img: Path | None) -> dict:
    return sanitize_spec(gemini_json(build_prompt(lead, img is not None), img), lead)


# --------------------------------------------------------------------------- #
# HTML rendering
# --------------------------------------------------------------------------- #
SITE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ms">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__DESC__">
__ROBOTS__
<meta name="theme-color" content="__THEME__">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="__FONT_URL__" rel="stylesheet">
<style>
:root{__CSS_VARS__}
*{box-sizing:border-box;margin:0;padding:0}
html{-webkit-text-size-adjust:100%}
body{font-family:var(--font-body);background:var(--bg);color:var(--text);line-height:1.65;font-size:16px;-webkit-font-smoothing:antialiased}
[hidden]{display:none!important}
a{color:var(--link)}
h1,h2,h3{font-family:var(--font-head);line-height:1.18;letter-spacing:-.015em}
body.vibe-bold h1,body.vibe-bold h2{text-transform:uppercase;letter-spacing:0}
body.vibe-elegant h1,body.vibe-elegant h2{font-weight:500;letter-spacing:.005em}
.wrap{max-width:1040px;margin:0 auto;padding:0 20px}
#demo-banner{background:#111827;color:#fff;text-align:center;font-size:13px;font-weight:600;padding:9px 14px}
.nav{position:sticky;top:0;z-index:50;background:var(--bg);border-bottom:1px solid var(--border)}
.nav .wrap{display:flex;align-items:center;justify-content:space-between;gap:12px;height:58px}
.brand{font-family:var(--font-head);font-weight:700;font-size:17px;color:var(--text);text-decoration:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:62%}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;background:var(--primary);color:var(--on-primary);border:2px solid var(--primary);border-radius:var(--rb);padding:13px 24px;font:600 15px var(--font-body);cursor:pointer;text-decoration:none;line-height:1.2}
.btn:focus-visible,.slot:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.btn-sm{padding:9px 16px;font-size:14px}
.btn-cta{background:var(--cta);border-color:var(--cta);color:var(--on-cta)}
.btn-line{background:transparent;color:var(--on-hero);border-color:var(--on-hero)}
.btn-wa{background:#15803d;border-color:#15803d;color:#fff;width:100%}
.hero{background:linear-gradient(135deg,var(--primary),var(--secondary));color:var(--on-hero);padding:60px 0 68px}
.hero h1{font-size:clamp(32px,8.5vw,56px);margin-bottom:16px;max-width:760px}
.hero p.sub{font-size:clamp(16px,4.2vw,20px);opacity:.93;max-width:600px}
.hero .cta-row{display:flex;flex-wrap:wrap;gap:12px;margin-top:28px}
.hero .loc{margin-top:22px;font-size:15px;opacity:.9}
.hero.center{text-align:center}
.hero.center h1,.hero.center p.sub{margin-left:auto;margin-right:auto}
.hero.center .cta-row{justify-content:center}
section{padding:58px 0}
section.alt{background:var(--surface)}
.sec-title{font-size:clamp(25px,6vw,36px);margin-bottom:8px}
.sec-sub{color:var(--muted);margin-bottom:28px;max-width:560px}
.grid{display:grid;gap:16px}
@media(min-width:640px){.grid.g2,.grid.g3{grid-template-columns:repeat(2,1fr)}}
@media(min-width:900px){.grid.g3{grid-template-columns:repeat(3,1fr)}}
.card{background:var(--bg);border:1px solid var(--border);border-radius:var(--r);padding:22px}
section.alt .card{background:var(--bg)}
.svc{display:flex;flex-direction:column;align-items:flex-start}
.ico{font-size:28px;margin-bottom:10px;line-height:1}
.card h3{font-size:18px;margin-bottom:6px}
.card p{color:var(--muted);font-size:15px;margin-bottom:14px}
.card p:last-child{margin-bottom:0}
.svc .btn{margin-top:auto}
.about p.lead{max-width:640px;margin-bottom:28px;font-size:17px}
.book-card{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:24px;max-width:620px}
label,.lbl{display:block;font-weight:600;font-size:14px;margin:16px 0 6px}
label:first-of-type{margin-top:0}
input,select{width:100%;padding:13px 14px;border:1.5px solid var(--border);border-radius:calc(var(--r) * .6);font:16px var(--font-body);background:var(--bg);color:var(--text)}
.slots{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.slot{padding:11px 0;border:1.5px solid var(--border);background:var(--bg);color:var(--text);border-radius:calc(var(--r) * .6);font:600 14px var(--font-body);cursor:pointer}
.slot[aria-pressed="true"]{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}
.hint{grid-column:1/-1;color:var(--muted);font-size:14px}
.msg{color:#e11d48;font-size:14px;min-height:22px;margin:12px 0 4px}
.contact-grid{display:grid;gap:24px}
@media(min-width:760px){.contact-grid{grid-template-columns:1fr 1fr}}
.contact-grid p{margin-bottom:10px}
footer{padding:28px 0 96px;text-align:center;color:var(--muted);font-size:14px;border-top:1px solid var(--border)}
.wa-float{position:fixed;right:16px;bottom:16px;z-index:55;background:#15803d;color:#fff;text-decoration:none;font-weight:600;font-size:15px;padding:12px 18px;border-radius:999px;box-shadow:0 6px 18px rgba(0,0,0,.25)}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
</style>
<script type="application/ld+json">__JSONLD__</script>
</head>
<body class="vibe-__VIBE__">
<div id="demo-banner" __BANNER_HIDDEN__>🚧 LAMAN WEB DEMO &mdash; contoh reka bentuk untuk __NAME__ (belum diaktifkan)</div>
<header class="nav"><div class="wrap">
  <a class="brand" href="#top">__NAME__</a>
  <a class="btn btn-sm" href="#book" data-go="book">Tempah</a>
</div></header>
<main id="top">
<section class="hero __LAYOUT__"><div class="wrap">
  <h1>__HEADLINE__</h1>
  <p class="sub">__SUBHEAD__</p>
  <div class="cta-row">
    <a class="btn btn-cta" href="#book" data-go="book">__CTA__</a>
    <a class="btn btn-line" href="https://wa.me/__WA__" target="_blank" rel="noopener">WhatsApp kami</a>
  </div>
  <p class="loc">📍 __LOCATION__</p>
</div></section>

<section id="services"><div class="wrap">
  <h2 class="sec-title">Servis kami</h2>
  <p class="sec-sub">Pilih servis yang anda perlukan, kemudian tempah slot masa anda.</p>
  <div class="grid g3">__SERVICE_CARDS__</div>
</div></section>

<section id="why" class="alt about"><div class="wrap">
  <h2 class="sec-title">__ABOUT_TITLE__</h2>
  <p class="lead">__ABOUT_TEXT__</p>
  <div class="grid g3">__HIGHLIGHTS__</div>
</div></section>

<section id="book"><div class="wrap">
  <h2 class="sec-title">Tempah janji temu</h2>
  <p class="sec-sub">Isi butiran di bawah. Mesej tempahan akan dibuka di WhatsApp untuk anda hantar kepada kami.</p>
  <form id="booking" class="book-card" novalidate>
    <label for="bk-service">Servis</label>
    <select id="bk-service"><option value="">Pilih servis</option></select>
    <label for="bk-date">Tarikh</label>
    <input id="bk-date" type="date">
    <span class="lbl">Masa</span>
    <div id="bk-slots" class="slots" role="group" aria-label="Pilih masa"><p class="hint">Pilih tarikh dahulu untuk lihat slot masa.</p></div>
    <label for="bk-name">Nama anda</label>
    <input id="bk-name" type="text" autocomplete="name" placeholder="Contoh: Ahmad Faizal">
    <p id="bk-msg" class="msg" role="alert"></p>
    <button id="bk-send" class="btn btn-wa" type="submit">Hantar tempahan melalui WhatsApp</button>
  </form>
</div></section>

<section id="contact" class="alt"><div class="wrap contact-grid">
  <div>
    <h2 class="sec-title">Hubungi kami</h2>
    <p class="sec-sub">__CLOSING__</p>
  </div>
  <div>
    <p>📍 __LOCATION__<br><a href="__MAPS__" target="_blank" rel="noopener">Buka di Google Maps</a></p>
    <p>🕘 Waktu tempahan: __OPEN__ &ndash; __CLOSE__</p>
    <p>📱 <a href="https://wa.me/__WA__" target="_blank" rel="noopener">__PHONE__</a> (WhatsApp)</p>
  </div>
</div></section>
</main>
<footer><div class="wrap">&copy; __YEAR__ __NAME__</div></footer>
<a class="wa-float" href="https://wa.me/__WA__" target="_blank" rel="noopener" aria-label="WhatsApp">💬 WhatsApp</a>

<script>
(function () {
  var B = __DATA__;
  function $(s) { return document.querySelector(s); }
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function iso(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
  function toMin(t) { var p = t.split(':'); return (+p[0]) * 60 + (+p[1]); }
  function fmt(m) { return pad(Math.floor(m / 60)) + ':' + pad(m % 60); }

  /* demo / active banner */
  var banner = $('#demo-banner');
  if (banner) banner.hidden = (B.status === 'active');

  /* smooth in-page links */
  function go(id) {
    var el = document.getElementById(id);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  Array.prototype.forEach.call(document.querySelectorAll('[data-go]'), function (a) {
    a.addEventListener('click', function (e) { e.preventDefault(); go(a.getAttribute('data-go')); });
  });

  /* appointment calendar */
  var svcSel = $('#bk-service'), dateEl = $('#bk-date'), slotsEl = $('#bk-slots');
  var nameEl = $('#bk-name'), msgEl = $('#bk-msg'), chosen = '';
  B.services.forEach(function (s) {
    var o = document.createElement('option');
    o.value = s; o.textContent = s; svcSel.appendChild(o);
  });
  var today = new Date(), last = new Date();
  last.setDate(last.getDate() + 90);
  dateEl.min = iso(today); dateEl.max = iso(last);

  function renderSlots() {
    slotsEl.innerHTML = ''; chosen = '';
    if (!dateEl.value) {
      slotsEl.innerHTML = '<p class="hint">Pilih tarikh dahulu untuk lihat slot masa.</p>';
      return;
    }
    var now = new Date(), isToday = dateEl.value === iso(now);
    var earliest = now.getHours() * 60 + now.getMinutes() + 30, count = 0;
    for (var m = toMin(B.open); m < toMin(B.close); m += B.slot) {
      if (isToday && m < earliest) continue;
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'slot'; b.textContent = fmt(m);
      b.setAttribute('aria-pressed', 'false');
      b.addEventListener('click', function (ev) {
        Array.prototype.forEach.call(slotsEl.querySelectorAll('.slot'), function (x) { x.setAttribute('aria-pressed', 'false'); });
        ev.currentTarget.setAttribute('aria-pressed', 'true');
        chosen = ev.currentTarget.textContent; msgEl.textContent = '';
      });
      slotsEl.appendChild(b); count++;
    }
    if (!count) slotsEl.innerHTML = '<p class="hint">Tiada slot lagi untuk hari ini. Sila pilih tarikh lain.</p>';
  }
  dateEl.addEventListener('change', renderSlots);
  dateEl.addEventListener('input', renderSlots);

  Array.prototype.forEach.call(document.querySelectorAll('[data-service]'), function (btn) {
    btn.addEventListener('click', function () {
      svcSel.value = btn.getAttribute('data-service'); go('book');
    });
  });

  $('#booking').addEventListener('submit', function (e) {
    e.preventDefault();
    var name = nameEl.value.trim(), svc = svcSel.value, d = dateEl.value;
    if (!svc) { msgEl.textContent = 'Sila pilih servis.'; return; }
    if (!d) { msgEl.textContent = 'Sila pilih tarikh.'; return; }
    if (d < iso(new Date())) { msgEl.textContent = 'Tarikh tidak boleh pada masa lalu.'; return; }
    if (!chosen) { msgEl.textContent = 'Sila pilih masa.'; return; }
    if (!name) { msgEl.textContent = 'Sila masukkan nama anda.'; return; }
    msgEl.textContent = '';
    var p = d.split('-'), dt = new Date(+p[0], +p[1] - 1, +p[2]), label;
    try {
      label = dt.toLocaleDateString('ms-MY', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
    } catch (err) { label = d; }
    var text = 'Salam ' + B.name + ', saya ingin membuat tempahan.\n\n' +
      'Nama: ' + name + '\n' +
      'Servis: ' + svc + '\n' +
      'Tarikh: ' + label + '\n' +
      'Masa: ' + chosen + '\n\n' +
      'Mohon sahkan. Terima kasih.';
    var url = 'https://wa.me/' + B.whatsapp + '?text=' + encodeURIComponent(text);
    var w = window.open(url, '_blank', 'noopener');
    if (!w) window.location.href = url;
  });
})();
</script>
</body>
</html>
"""

INDEX_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ms">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>Direktori Laman Web</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;background:#f3f4f6;color:#111827;line-height:1.55;padding:28px 18px 60px}
.wrap{max-width:760px;margin:0 auto}
h1{font-size:26px;margin-bottom:4px}
.sub{color:#6b7280;margin-bottom:22px}
.list{display:grid;gap:12px}
a.item{display:block;background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:16px 18px;text-decoration:none;color:inherit}
a.item:hover{border-color:#9ca3af}
.row{display:flex;justify-content:space-between;gap:10px;align-items:center}
.name{font-weight:700;font-size:17px}
.tag{color:#4b5563;font-size:14px;margin-top:2px}
.loc{color:#6b7280;font-size:13px;margin-top:6px}
.chip{font-size:12px;font-weight:700;padding:3px 10px;border-radius:999px;white-space:nowrap}
.chip.demo{background:#fef3c7;color:#92400e}
.chip.active{background:#dcfce7;color:#166534}
.empty{background:#fff;border:1px dashed #d1d5db;border-radius:14px;padding:22px;color:#6b7280}
</style>
</head>
<body><div class="wrap">
<h1>Direktori laman web</h1>
<p class="sub">__COUNT__ laman web dibina.</p>
<div class="list">__ITEMS__</div>
</div></body>
</html>
"""


def render_site(lead: dict, spec: dict) -> str:
    t = spec["tokens"]
    r, rb = RADII[spec["radius"]]
    fh, fb = spec["fonts"]["heading"], spec["fonts"]["body"]

    def stack(name: str) -> str:
        tail = "Georgia,'Times New Roman',serif" if name in SERIF_FONTS else \
            "system-ui,-apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
        return f"'{name}',{tail}"

    families = {FONT_CHOICES[fh], FONT_CHOICES[fb]}
    font_url = "https://fonts.googleapis.com/css2?" + "&".join(f"family={f}" for f in sorted(families)) + "&display=swap"
    css_vars = (
        f"--primary:{t['primary']};--secondary:{t['secondary']};--accent:{t['accent']};--bg:{t['bg']};"
        f"--surface:{t['surface']};--text:{t['text']};--muted:{t['muted']};--border:{t['border']};"
        f"--on-primary:{t['on_primary']};--on-hero:{t['on_hero']};--cta:{t['cta']};--on-cta:{t['on_cta']};"
        f"--link:{t['link']};--r:{r};--rb:{rb};--font-head:{stack(fh)};--font-body:{stack(fb)};"
    )

    cards = "".join(
        f'<article class="card svc"><div class="ico" aria-hidden="true">{esc(s["icon"])}</div>'
        f'<h3>{esc(s["name"])}</h3><p>{esc(s["description"])}</p>'
        f'<button type="button" class="btn btn-sm" data-service="{esc(s["name"])}">Tempah servis ini</button></article>'
        for s in spec["services"]
    )
    highlights = "".join(
        f'<div class="card"><div class="ico" aria-hidden="true">{esc(h["icon"])}</div>'
        f'<h3>{esc(h["title"])}</h3><p>{esc(h["text"])}</p></div>'
        for h in spec["highlights"]
    )
    maps = "https://www.google.com/maps/search/?api=1&query=" + requests.utils.quote(f"{lead['name']} {lead['location']}")
    data = {
        "name": lead["name"],
        "whatsapp": lead["whatsapp"],
        "status": lead["status"],
        "services": lead["services"],
        "open": spec["hours"]["open"],
        "close": spec["hours"]["close"],
        "slot": 60,
    }
    jsonld = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "name": lead["name"],
        "telephone": "+" + lead["whatsapp"],
        "address": lead["location"],
        "description": spec["hero"]["subheadline"],
    }
    robots = '<meta name="robots" content="noindex,nofollow">' if lead["status"] == "demo" else ""
    values = {
        "TITLE": esc(f"{lead['name']} - {lead['location']}"),
        "DESC": esc(spec["hero"]["subheadline"]),
        "ROBOTS": robots,
        "THEME": t["primary"],
        "FONT_URL": esc(font_url),
        "CSS_VARS": css_vars,
        "JSONLD": json.dumps(jsonld, ensure_ascii=False).replace("<", "\\u003c"),
        "VIBE": spec["vibe"],
        "BANNER_HIDDEN": "hidden" if lead["status"] == "active" else "",
        "NAME": esc(lead["name"]),
        "LAYOUT": spec["hero_layout"],
        "HEADLINE": esc(spec["hero"]["headline"]),
        "SUBHEAD": esc(spec["hero"]["subheadline"]),
        "CTA": esc(spec["hero"]["cta"]),
        "WA": lead["whatsapp"],
        "LOCATION": esc(lead["location"]),
        "SERVICE_CARDS": cards,
        "ABOUT_TITLE": esc(spec["about"]["title"]),
        "ABOUT_TEXT": esc(spec["about"]["text"]),
        "HIGHLIGHTS": highlights,
        "CLOSING": esc(spec["closing"]),
        "MAPS": esc(maps),
        "OPEN": spec["hours"]["open"],
        "CLOSE": spec["hours"]["close"],
        "PHONE": esc(pretty_phone(lead["whatsapp"])),
        "YEAR": datetime.now(MYT).year,
        "DATA": json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"),
    }
    return fill(SITE_TEMPLATE, values)


def render_index(leads: list) -> str:
    items = []
    for l in leads:
        if not (DOCS_DIR / f"{l['slug']}.html").exists():
            continue
        items.append(
            f'<a class="item" href="{esc(l["slug"])}.html"><div class="row"><span class="name">{esc(l["name"])}</span>'
            f'<span class="chip {l["status"]}">{"AKTIF" if l["status"] == "active" else "DEMO"}</span></div>'
            f'<div class="tag">{esc(l["tagline"])}</div><div class="loc">📍 {esc(l["location"])}</div></a>'
        )
    body = "".join(items) or '<div class="empty">Belum ada laman web. Tambah klien melalui dashboard admin.</div>'
    return fill(INDEX_TEMPLATE, {"ITEMS": body, "COUNT": len(items)})


# --------------------------------------------------------------------------- #
# Demo video (Playwright -> ffmpeg)
# --------------------------------------------------------------------------- #
SMOOTH_SCROLL_JS = """([y, d]) => new Promise(res => {
  const start = window.scrollY, delta = y - start, t0 = performance.now();
  const ease = t => t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  function step(now) {
    const t = Math.min(1, (now - t0) / d);
    window.scrollTo(0, start + delta * ease(t));
    if (t < 1) requestAnimationFrame(step); else res();
  }
  requestAnimationFrame(step);
})"""


def _scroll_to(page, selector: str, duration: int, offset: int = 64) -> None:
    y = page.evaluate(
        "([sel, off]) => { const e = document.querySelector(sel); "
        "return e ? e.getBoundingClientRect().top + window.scrollY - off : 0; }",
        [selector, offset],
    )
    page.evaluate(SMOOTH_SCROLL_JS, [max(0, y), duration])


def record_demo(lead: dict, html_path: Path, out_mp4: Path) -> None:
    from playwright.sync_api import sync_playwright

    rec_dir = OUT_DIR / "rec" / lead["slug"]
    shutil.rmtree(rec_dir, ignore_errors=True)
    rec_dir.mkdir(parents=True, exist_ok=True)
    tomorrow = (datetime.now(MYT) + timedelta(days=1)).strftime("%Y-%m-%d")

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            device_scale_factor=1,
            locale="ms-MY",
            timezone_id="Asia/Kuala_Lumpur",
            record_video_dir=str(rec_dir),
            record_video_size={"width": 390, "height": 844},
        )
        page = ctx.new_page()
        video = page.video
        page.set_default_timeout(20000)
        try:
            page.goto(html_path.resolve().as_uri(), wait_until="load")
            try:
                page.evaluate("document.fonts.ready.then(() => true)")
            except Exception:
                pass
            page.wait_for_timeout(2200)                       # hero
            _scroll_to(page, "#services", 1600)               # services
            page.wait_for_timeout(1000)
            _scroll_to(page, "#why", 1400)                    # why us
            page.wait_for_timeout(600)
            _scroll_to(page, "#book", 1400)                   # booking form
            page.wait_for_timeout(300)
            page.select_option("#bk-service", index=1)
            page.wait_for_timeout(500)
            page.fill("#bk-date", tomorrow)
            page.wait_for_timeout(600)
            _scroll_to(page, "#bk-slots", 700, offset=300)
            page.locator("#bk-slots .slot").first.click()
            page.wait_for_timeout(500)
            _scroll_to(page, "#bk-name", 600, offset=380)
            page.locator("#bk-name").click()
            page.locator("#bk-name").press_sequentially("Ahmad Faizal", delay=70)
            page.wait_for_timeout(400)
            _scroll_to(page, "#bk-send", 600, offset=520)
            page.wait_for_timeout(1100)                       # hold on send button
        finally:
            ctx.close()
            browser.close()
        raw = Path(video.path())

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    for crf in (26, 32):
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-ss", "1.0", "-i", str(raw), "-t", "15",
            "-vf", "scale=390:844:flags=lanczos,fps=30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out_mp4),
        ], check=True)
        if out_mp4.stat().st_size <= 8 * 1024 * 1024:
            break


# --------------------------------------------------------------------------- #
# Discord
# --------------------------------------------------------------------------- #
def make_pitch(lead: dict, url: str) -> str:
    return (
        f"Salam, saya ada siapkan *contoh laman web* untuk {lead['name']} 👋\n\n"
        f"Pelanggan boleh terus pilih servis, tarikh & masa - tempahan masuk ke WhatsApp tuan/puan.\n\n"
        f"🎥 Tengok video 15 saat tu, atau cuba sendiri di sini:\n{url}\n\n"
        f"Kalau berminat, saya boleh aktifkan laman web ni untuk {lead['name']} "
        f"(caj sekali bayar bermula {PITCH_PRICE}, bayar melalui DuitNow). "
        f"Nama, gambar & servis boleh disesuaikan.\n\n"
        f"Boleh saya teruskan? 🙏"
    )


def discord_post(hook: str, content: str, file_path: str | None = None) -> None:
    payload = {"content": content[:1990], "allowed_mentions": {"parse": []}}
    for _ in range(4):
        if file_path:
            with open(file_path, "rb") as fh:
                r = requests.post(hook, data={"payload_json": json.dumps(payload)},
                                  files={"files[0]": (Path(file_path).name, fh, "video/mp4")}, timeout=180)
        else:
            r = requests.post(hook, json=payload, timeout=30)
        if r.status_code == 429:
            try:
                wait = float(r.json().get("retry_after", 2))
            except Exception:
                wait = 2.0
            time.sleep(wait + 0.5)
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Discord HTTP {r.status_code}: {r.text[:200]}")
        return
    raise RuntimeError("Discord: terlalu banyak cubaan (rate limit)")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_build() -> int:
    for d in (DOCS_DIR, VIDEO_DIR, OUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / ".nojekyll").touch()

    force = os.getenv("FORCE_ALL", "").strip().lower() == "true"
    leads, problems = load_leads()
    state = load_state()
    notes: list[dict] = []
    errors = 0

    for msg in problems:
        errors += 1
        notes.append({"content": f"⚠️ **leads.json** - entry dilangkau: {msg}", "video": None})

    live = {l["slug"] for l in leads}
    for slug in sorted(set(state) - live):
        name = state[slug].get("name", slug)
        (DOCS_DIR / f"{slug}.html").unlink(missing_ok=True)
        (VIDEO_DIR / f"{slug}_demo.mp4").unlink(missing_ok=True)
        del state[slug]
        notes.append({"content": f"🗑️ **{name}** dibuang daripada senarai - laman web & video dipadam.", "video": None})
        print(f"[removed] {slug}")

    for idx, lead in enumerate(leads):
        slug = lead["slug"]
        page_path = DOCS_DIR / f"{slug}.html"
        video_path = VIDEO_DIR / f"{slug}_demo.mp4"
        img = find_brand_image(slug)
        chash = content_hash(lead, img)
        prev = state.get(slug)
        url = live_url(slug)
        try:
            full = force or not prev or prev.get("hash") != chash or not page_path.exists() or "spec" not in prev
            if full:
                print(f"[build] {slug} ({'brand image' if img else 'no image'})")
                if idx:
                    time.sleep(4)  # be gentle with the free Gemini rate limit
                spec = gemini_spec(lead, img)
                page_path.write_text(render_site(lead, spec), encoding="utf-8")
                video_ok, video_err = True, ""
                try:
                    record_demo(lead, page_path, video_path)
                except Exception as e:  # video failure must not lose the site
                    video_ok, video_err = False, f"{type(e).__name__}: {e}"
                    print(f"[video-error] {slug}: {video_err}")
                state[slug] = {"name": lead["name"], "hash": chash, "status": lead["status"], "spec": spec,
                               "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                lines = [
                    f"{'🆕' if not prev else '♻️'} **{lead['name']}** - {'demo siap' if not prev else 'laman web dikemaskini'}",
                    f"🔗 {url}  _(live dalam ~1 minit)_",
                    f"📲 WhatsApp pemilik: https://wa.me/{lead['whatsapp']}",
                    f"🎨 Brand: {'dipadankan dengan screenshot ✅' if img else 'tiada screenshot - AI pilih gaya'}",
                    f"📊 Status: **{lead['status'].upper()}**",
                ]
                if video_ok:
                    lines.append("🎞️ Video demo 15s dilampirkan - forward terus ke WhatsApp.")
                else:
                    lines.append(f"⚠️ Video gagal dirakam ({video_err[:120]}). Tekan *Run workflow* dengan force_all.")
                lines += ["", "📋 **Pitch BM - copy & hantar:**", "```", make_pitch(lead, url), "```"]
                notes.append({"content": "\n".join(lines), "video": str(video_path) if video_ok else None})
            elif prev.get("status") != lead["status"]:
                print(f"[status] {slug}: {prev.get('status')} -> {lead['status']}")
                page_path.write_text(render_site(lead, prev["spec"]), encoding="utf-8")
                prev["status"] = lead["status"]
                prev["name"] = lead["name"]
                if lead["status"] == "active":
                    text = (f"✅ **{lead['name']}** kini **AKTIF** - banner demo dibuang.\n🔗 {url}\n"
                            f"💰 Pastikan bayaran DuitNow sudah diterima.")
                else:
                    text = f"↩️ **{lead['name']}** ditukar semula ke **DEMO** - banner demo dipaparkan.\n🔗 {url}"
                notes.append({"content": text, "video": None})
            else:
                print(f"[skip] {slug} (tiada perubahan)")
        except Exception as e:
            errors += 1
            traceback.print_exc()
            notes.append({"content": (f"⚠️ Gagal bina **{lead['name']}**: {str(e)[:350]}\n"
                                      f"Tekan *Run workflow* di tab Actions untuk cuba semula."), "video": None})

    (DOCS_DIR / "index.html").write_text(render_index(leads), encoding="utf-8")
    save_state(state)
    NOTIFY_FILE.write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Done: {len(notes)} notification(s), {errors} error(s).")
    return 1 if errors else 0


def cmd_notify() -> int:
    if not NOTIFY_FILE.exists():
        print("Tiada notifikasi.")
        return 0
    notes = json.loads(NOTIFY_FILE.read_text(encoding="utf-8"))
    if not notes:
        print("Tiada notifikasi.")
        return 0
    hook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not hook:
        print("DISCORD_WEBHOOK_URL belum ditetapkan di GitHub Secrets - notifikasi tidak dihantar.")
        return 1
    failed = 0
    for n in notes:
        try:
            video = n.get("video")
            discord_post(hook, n["content"], video if video and Path(video).exists() else None)
            time.sleep(1.2)
        except Exception as e:
            failed += 1
            print(f"Discord error: {e}")
    return 1 if failed else 0


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build":
        return cmd_build()
    if cmd == "notify":
        return cmd_notify()
    print("Usage: python bot2_builder.py [build|notify]")
    return 2


if __name__ == "__main__":
    sys.exit(main())
