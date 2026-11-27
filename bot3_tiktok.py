#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bot 3 - Malaysian TikTok Shop Affiliate Script Bot (3 accounts)
================================================================
Runs daily at 08:00 MYT (cron 0 0 * * * UTC).  For each account it asks
Google Gemini (gemini-2.5-flash) for ONE ready-to-film 15-second BM/Manglish
script and posts it to that account's own Discord channel:

    Account 1 - Home & Kitchen                  -> WEBHOOK_ACC1  (#acc1-home)
    Account 2 - Car Accessories & Tools         -> WEBHOOK_ACC2  (#acc2-auto)
    Account 3 - Lifestyle & Personal Care       -> WEBHOOK_ACC3  (#acc3-lifestyle)

The bot suggests a PRODUCT TYPE + Showcase search keywords (it cannot see live
TikTok Shop data); you pick the actual trending product in Showcase.
Product ideas from the last 14 days are remembered in data/bot3_history.json
so the scripts do not repeat.

Environment: GEMINI_API_KEY, WEBHOOK_ACC1, WEBHOOK_ACC2, WEBHOOK_ACC3,
optional ONLY_ACCOUNT (acc1|acc2|acc3|all), GEMINI_MODEL.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
HISTORY_FILE = ROOT / "data" / "bot3_history.json"
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
MYT = timezone(timedelta(hours=8))
HISTORY_DAYS = 14

DAYS_MS = ["Isnin", "Selasa", "Rabu", "Khamis", "Jumaat", "Sabtu", "Ahad"]
MONTHS_MS = ["Jan", "Feb", "Mac", "Apr", "Mei", "Jun", "Jul", "Ogos", "Sep", "Okt", "Nov", "Dis"]

ACCOUNTS = [
    {
        "key": "acc1",
        "env": "WEBHOOK_ACC1",
        "label": "Account 1 · Home & Kitchen",
        "emoji": "🏠",
        "niche": "Home & Kitchen (barang dapur, storan & penyusun rumah, pembersih rumah, perkakas kecil, "
                 "dekorasi ringkas, barang bilik air)",
        "audience": "suri rumah, ibu bapa muda, penyewa bilik/rumah kecil, pelajar yang tinggal sendiri",
        "angles": ["before/after kemas", "jimat ruang", "senang cuci", "hack dapur", "barang bawah RM30",
                   "satisfying clean", "rumah sewa lebih kemas"],
    },
    {
        "key": "acc2",
        "env": "WEBHOOK_ACC2",
        "label": "Account 2 · Car Accessories & Tools",
        "emoji": "🚗",
        "niche": "Car Accessories & Tools (aksesori kereta/motor, pembersih kereta, alat kecemasan, "
                 "tools DIY isi rumah dan bengkel kecil)",
        "audience": "pemandu harian, penunggang motor, lelaki yang suka DIY, e-hailing & p-hailing driver",
        "angles": ["kecemasan di jalan raya", "jimat kos bengkel", "kereta bersih macam baru", "DIY senang",
                   "keselamatan pemanduan", "muat dalam glovebox", "musim hujan / banjir"],
    },
    {
        "key": "acc3",
        "env": "WEBHOOK_ACC3",
        "label": "Account 3 · Lifestyle & Personal Care",
        "emoji": "✨",
        "niche": "Lifestyle & Personal Care (penjagaan diri asas, rambut, badan, gajet kecil gaya hidup, "
                 "barang travel, organiser meja, kelengkapan kerja/belajar)",
        "audience": "pekerja muda, mahasiswa, ibu-ibu, sesiapa yang mahu gaya hidup lebih teratur dan jimat",
        "angles": ["rutin pagi ringkas", "worth it ke tak", "barang viral tapi berguna", "bawah RM20",
                   "travel/office essentials", "self-care murah", "dupe berpatutan"],
    },
]

SCHEMA_EXAMPLE = """{
  "product_type": "jenis produk yang perlu dicari di Showcase (cth: 'pemegang span dapur sink caddy')",
  "search_keywords": ["kata kunci 1", "kata kunci 2", "kata kunci 3"],
  "why_now": "1 ayat kenapa produk jenis ini sesuai hari ini",
  "hook":  { "visual": "apa yang ditunjukkan pada kamera (0-3s)", "voiceover": "ayat pembuka", "on_screen": "teks atas skrin, max 8 patah perkataan" },
  "demo":  { "visual": "apa yang ditunjukkan (3-10s)", "voiceover": "ayat demo/masalah->penyelesaian", "on_screen": "teks atas skrin" },
  "cta":   { "visual": "apa yang ditunjukkan (10-15s)", "voiceover": "ayat ajak tekan Beg Kuning", "on_screen": "teks atas skrin" },
  "caption": "caption siap pakai, max 150 aksara, ada 1 emoji",
  "hashtags": ["#tiktokshopmy", "#...", "#..."],
  "alt_hooks": ["hook alternatif 1", "hook alternatif 2"],
  "filming_tips": ["tip 1", "tip 2", "tip 3"]
}"""


# --------------------------------------------------------------------------- #
# Gemini
# --------------------------------------------------------------------------- #
def parse_json(text: str):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    return json.loads(t)


def gemini_json(prompt: str, retries: int = 5):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY belum ditetapkan di GitHub Secrets")
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 1.0,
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


# --------------------------------------------------------------------------- #
# Context + prompt
# --------------------------------------------------------------------------- #
def day_context(now: datetime) -> str:
    hints = [f"Hari ini {DAYS_MS[now.weekday()]}, {now.day} {MONTHS_MS[now.month - 1]} {now.year} (waktu Malaysia)."]
    if now.day >= 25 or now.day <= 3:
        hints.append("Musim gaji (hujung/awal bulan): orang lebih sanggup berbelanja.")
    if now.day == now.month:
        hints.append(f"Hari ini tarikh kembar {now.day}.{now.month} - ada kempen mega sale di platform e-dagang.")
    if now.weekday() >= 5:
        hints.append("Hujung minggu: orang ada masa untuk kemas rumah, basuh kereta, dan self-care.")
    if now.month in (11, 12, 1):
        hints.append("Musim tengkujuh/hujan lebat di banyak negeri; cuti sekolah hujung tahun.")
    hints.append("Jika ada musim perayaan, cuti umum atau tren yang relevan di Malaysia pada tarikh ini, "
                 "gunakan jika sesuai (jangan paksa).")
    return " ".join(hints)


def build_prompt(acc: dict, now: datetime, avoid: list) -> str:
    avoid_txt = "\n".join(f"  - {a}" for a in avoid) if avoid else "  (tiada)"
    return f"""Anda ialah pakar kandungan TikTok Shop affiliate untuk pasaran Malaysia.
Hasilkan SATU skrip video 15 saat yang boleh terus difilemkan hari ini.

AKAUN: {acc['label']}
NICHE: {acc['niche']}
PENONTON SASARAN: {acc['audience']}
SUDUT KANDUNGAN YANG BOLEH DIGUNAKAN: {', '.join(acc['angles'])}
KONTEKS: {day_context(now)}

JANGAN ulang jenis produk berikut (sudah digunakan 14 hari lepas):
{avoid_txt}

PERATURAN
1. Bahasa: Bahasa Melayu santai + Manglish ala TikTok Malaysia (cth: "korang", "weh", "gila senang", "worth it",
   "tak payah", "bawah RM20"). Ayat pendek, bunyi macam orang betul bercakap, bukan iklan TV.
2. Hook 3 saat pertama mesti menarik perhatian (soalan, masalah biasa, hasil mengejutkan, atau "stop scroll").
3. Struktur: HOOK (0-3s) -> DEMO/MASALAH->PENYELESAIAN (3-10s) -> CTA (10-15s) yang minta penonton tekan Beg Kuning (Yellow Basket).
4. Cadangkan JENIS produk dan kata kunci carian untuk dicari di TikTok Shop Showcase. JANGAN reka nama jenama,
   harga, rating, jumlah jualan atau komisen. Pilih produk yang mudah ditunjuk/dirakam dalam 15 saat dan
   tidak memerlukan kelulusan khas.
5. Tuntutan mesti jujur: tiada janji perubatan/hasil pasti, tiada "100% berkesan", tiada perbandingan palsu
   dengan jenama lain. Elakkan produk kesihatan/ubat/suplemen.
6. Hashtag: 4-6 sahaja, termasuk #tiktokshopmy dan hashtag niche yang relevan.
7. "on_screen" ialah teks pendek di atas video (max 8 patah perkataan).

Balas dengan JSON SAHAJA (tiada markdown, tiada penjelasan) mengikut struktur ini:
{SCHEMA_EXAMPLE}
"""


def _s(value, limit: int, default: str = "") -> str:
    if not isinstance(value, (str, int, float)):
        return default
    s = re.sub(r"[ \t]+", " ", str(value)).strip()
    return s[:limit].rstrip() or default


def _list(value, limit: int, count: int) -> list:
    if not isinstance(value, list):
        return []
    return [x for x in (_s(v, limit) for v in value) if x][:count]


def _beat(value) -> dict:
    v = value if isinstance(value, dict) else {}
    return {
        "visual": _s(v.get("visual"), 260, "-"),
        "voiceover": _s(v.get("voiceover"), 320, "-"),
        "on_screen": _s(v.get("on_screen"), 80, "-"),
    }


def clean_script(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("respons Gemini bukan objek JSON")
    product = _s(raw.get("product_type"), 120)
    if not product:
        raise ValueError("respons Gemini tiada 'product_type'")
    tags = []
    for h in _list(raw.get("hashtags"), 40, 8):
        h = "#" + re.sub(r"[^\w]", "", h.lstrip("#"))
        if len(h) > 1 and h.lower() not in [t.lower() for t in tags]:
            tags.append(h)
    if "#tiktokshopmy" not in [t.lower() for t in tags]:
        tags.insert(0, "#tiktokshopmy")
    return {
        "product_type": product,
        "search_keywords": _list(raw.get("search_keywords"), 60, 4) or [product],
        "why_now": _s(raw.get("why_now"), 220),
        "hook": _beat(raw.get("hook")),
        "demo": _beat(raw.get("demo")),
        "cta": _beat(raw.get("cta")),
        "caption": _s(raw.get("caption"), 200),
        "hashtags": tags[:7],
        "alt_hooks": _list(raw.get("alt_hooks"), 200, 3),
        "filming_tips": _list(raw.get("filming_tips"), 200, 4),
    }


def format_script(acc: dict, d: dict, now: datetime) -> str:
    date_str = f"{DAYS_MS[now.weekday()]}, {now.day} {MONTHS_MS[now.month - 1]} {now.year}"
    out = [
        f"{acc['emoji']} **{acc['label']}** - {date_str}",
        "",
        f"🎯 **Cari produk:** {d['product_type']}",
        "🔎 **Carian Showcase:** " + ", ".join(f"`{k}`" for k in d["search_keywords"]),
    ]
    if d["why_now"]:
        out.append(f"📈 **Kenapa sekarang:** {d['why_now']}")
    out += ["", "🎬 **SKRIP 15 SAAT**"]
    for title, key in (("0-3s · HOOK", "hook"), ("3-10s · DEMO", "demo"), ("10-15s · CTA", "cta")):
        b = d[key]
        out += [
            f"**⏱ {title}**",
            f"🎥 {b['visual']}",
            f"🗣️ \"{b['voiceover']}\"",
            f"🔤 Teks skrin: **{b['on_screen']}**",
            "",
        ]
    out += ["📝 **Caption + hashtag (copy terus):**", "```", d["caption"], " ".join(d["hashtags"]), "```"]
    if d["alt_hooks"]:
        out += ["🔁 **Hook alternatif:**"] + [f"• {h}" for h in d["alt_hooks"]]
    if d["filming_tips"]:
        out += ["", "🎞️ **Tip rakaman:**"] + [f"• {t}" for t in d["filming_tips"]]
    out += [
        "",
        "⚠️ Rakam video sendiri, jangan guna semula fail video yang sama untuk akaun lain. "
        "Tunjuk produk dengan jujur - tiada janji hasil pasti.",
    ]
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Discord
# --------------------------------------------------------------------------- #
def chunk_text(text: str, limit: int = 1900) -> list:
    chunks, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            chunks.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    # keep ``` fences balanced across chunks so Discord renders them properly
    fixed, open_fence = [], False
    for c in chunks:
        if open_fence:
            c = "```\n" + c
        if c.count("```") % 2 == 1:
            c += "\n```"
            open_fence = True
        else:
            open_fence = False
        fixed.append(c)
    return fixed


def discord_post(hook: str, content: str) -> None:
    payload = {"content": content[:1990], "allowed_mentions": {"parse": []}}
    for _ in range(4):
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
# History
# --------------------------------------------------------------------------- #
def load_history() -> dict:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_history(hist: dict) -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(hist, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def recent_products(hist: dict, key: str, today: str) -> list:
    cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%d")
    return [e["product"] for e in hist.get(key, []) if e.get("date", "") >= cutoff and e.get("product")]


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    now = datetime.now(MYT)
    today = now.strftime("%Y-%m-%d")
    only = os.getenv("ONLY_ACCOUNT", "").strip().lower()
    accounts = [a for a in ACCOUNTS if only in ("", "all", a["key"])]
    if not accounts:
        print(f"ONLY_ACCOUNT tidak sah: {only!r}")
        return 2

    hist = load_history()
    failures = 0

    for i, acc in enumerate(accounts):
        hook = os.getenv(acc["env"], "").strip()
        if not hook:
            print(f"[{acc['key']}] {acc['env']} belum ditetapkan di GitHub Secrets - dilangkau.")
            failures += 1
            continue
        try:
            if i:
                time.sleep(4)  # gentle on the free Gemini rate limit
            avoid = recent_products(hist, acc["key"], today)
            script = clean_script(gemini_json(build_prompt(acc, now, avoid)))
            for chunk in chunk_text(format_script(acc, script, now)):
                discord_post(hook, chunk)
                time.sleep(0.8)
            entries = [e for e in hist.get(acc["key"], []) if e.get("date") != today]
            entries.append({"date": today, "product": script["product_type"]})
            hist[acc["key"]] = entries[-(HISTORY_DAYS * 2):]
            print(f"[{acc['key']}] OK - {script['product_type']}")
        except Exception as e:
            failures += 1
            traceback.print_exc()
            try:
                discord_post(hook, f"⚠️ {acc['emoji']} **{acc['label']}** - skrip hari ini gagal dijana: "
                                   f"{str(e)[:300]}\nTekan *Run workflow* di tab Actions untuk cuba semula.")
            except Exception as e2:
                print(f"[{acc['key']}] gagal hantar amaran ke Discord: {e2}")

    save_history(hist)
    print(f"Selesai: {len(accounts) - failures}/{len(accounts)} akaun berjaya.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
