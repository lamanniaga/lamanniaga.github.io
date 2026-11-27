#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bot 2 - Lead Finder (RM0 by default)
====================================
Finds Malaysian small businesses that have a phone number but NO website and
saves up to MAX_LEADS (default 10) fresh ones per run into prospects.json.
The admin dashboard reads that file ("Discovered Leads" tab).

Two modes, chosen automatically:

  a) GOOGLE_PLACES_API_KEY is set  -> Google Places API (New) Text Search,
     e.g. "bengkel kereta Kuala Lumpur", "servis aircond Shah Alam",
     "klinik gigi Puchong"; keeps ONLY places where websiteUri is missing.
     (Google Maps Platform usually needs a billing account, so this mode is
     optional. If it fails, the bot falls back to mode b.)

  b) no key (default, no credit card) -> free OpenStreetMap Overpass API
     (https://overpass-api.de/api/interpreter): businesses tagged shop=*,
     craft=* or amenity=clinic/dentist/car_repair inside Selangor and
     Kuala Lumpur that have a phone tag and NO website tag.

Phone numbers are normalised to Malaysian international format without "+":
mobile -> 601xxxxxxxx (WhatsApp-ready); landline -> 603xxxxxxxx (stored, but
flagged as landline because it cannot receive WhatsApp).

Leads already in leads.json, prospects.json or seen before (even if you
dismissed them) are skipped.  Run:  python bot2_lead_finder.py

Environment: GOOGLE_PLACES_API_KEY (optional), DISCORD_WEBHOOK_URL (optional),
MAX_LEADS (default 10), DRY_RUN=1 (print only: no files, no Discord).
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import traceback
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parent
LEADS_FILE = ROOT / "leads.json"
PROSPECTS_FILE = ROOT / "prospects.json"
STATE_FILE = ROOT / ".bot2_leads_state.json"

MYT = timezone(timedelta(hours=8))
MAX_NEW = max(1, int(os.getenv("MAX_LEADS", "10") or 10))
MAX_PROSPECTS = 300          # keep the queue short; oldest are dropped
MAX_SEEN = 6000
USER_AGENT = "ai-agency-lead-finder/1.0 (GitHub Actions bot; OpenStreetMap Overpass client)"

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",   # public mirror, used only if the main one is busy
]
OVERPASS_LIMIT = 800

# Overpass groups; one run walks through them until it has enough leads.
# Selectors cover shop=*, craft=* and amenity=clinic/dentist/car_repair.
OSM_GROUPS = [
    {"label": "Bengkel & kenderaan", "filters": [
        '["shop"~"^(car_repair|tyres|motorcycle_repair|car_parts|motorcycle)$"]',
        '["amenity"="car_repair"]',
        '["craft"~"^(car_repair|motorcycle_repair)$"]',
    ]},
    {"label": "Tukang & servis (craft)", "filters": ['["craft"]']},
    {"label": "Klinik & gigi", "filters": [
        '["amenity"~"^(clinic|dentist|doctors)$"]',
        '["healthcare"~"^(clinic|dentist|doctor)$"]',
    ]},
    {"label": "Salon & kecantikan", "filters": [
        '["shop"~"^(hairdresser|beauty|massage|nail_salon|tattoo)$"]',
    ]},
    {"label": "Kedai lain", "filters": [
        '["shop"]["shop"!~"^(vacant|yes|mall|department_store|supermarket|convenience|car_repair|tyres|hairdresser|beauty)$"]',
    ]},
]

# Google mode: query = "<service> <area>", rotated with a stride so every run differs.
GOOGLE_SERVICES = ["bengkel kereta", "servis aircond", "klinik gigi", "salon rambut", "kedai tayar",
                   "bengkel motosikal", "klinik", "servis kereta", "kedai gunting rambut", "kedai bunga"]
GOOGLE_AREAS = ["Kuala Lumpur", "Shah Alam", "Puchong", "Petaling Jaya", "Subang Jaya", "Klang", "Kajang",
                "Cheras", "Ampang", "Rawang", "Bangi", "Seri Kembangan", "Setapak", "Kepong",
                "Sungai Buloh", "Cyberjaya"]
GOOGLE_STRIDE = 37          # coprime with 10 * 16, so all combinations are visited
GOOGLE_QUERIES_PER_RUN = 8
GOOGLE_ENDPOINT = "https://places.googleapis.com/v1/places:searchText"
GOOGLE_FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.nationalPhoneNumber",
    "places.internationalPhoneNumber", "places.websiteUri", "places.googleMapsUri",
    "places.primaryTypeDisplayName", "places.businessStatus",
])

CAT_LABELS = {
    "car_repair": "Bengkel kereta", "tyres": "Kedai tayar", "motorcycle_repair": "Bengkel motosikal",
    "motorcycle": "Motosikal", "car_parts": "Alat ganti kereta", "hairdresser": "Salon rambut",
    "beauty": "Kecantikan", "massage": "Urut / spa", "nail_salon": "Salon kuku", "tattoo": "Tatu",
    "clinic": "Klinik", "dentist": "Klinik gigi", "doctors": "Klinik", "doctor": "Klinik",
    "hvac": "Servis aircond", "electrician": "Tukang elektrik", "plumber": "Tukang paip",
    "carpenter": "Tukang kayu", "tailor": "Tukang jahit", "bakery": "Bakeri", "laundry": "Dobi",
    "painter": "Tukang cat", "locksmith": "Tukang kunci", "electronics_repair": "Baiki elektronik",
    "shoemaker": "Tukang kasut", "photographer": "Jurugambar", "florist": "Kedai bunga",
    "clothes": "Kedai pakaian", "beverages": "Kedai minuman", "pet": "Kedai haiwan",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:60].strip("-")


def classify_phone(raw) -> tuple[str, str]:
    """Return (kind, number). kind: 'mobile' (601...), 'landline' (603...-609...) or ''.

    A tag can hold several numbers ("03-1234 5678; 012-345 6789"): a mobile
    number wins over a landline.
    """
    mobile, landline = "", ""
    for part in re.split(r"[;,/|]|\s+(?:atau|or|dan)\s+", str(raw or ""), flags=re.I):
        d = re.sub(r"\D", "", part)
        if not d:
            continue
        if d.startswith("00"):
            d = d[2:]
        if d.startswith("0"):
            d = "6" + d
        elif d.startswith("1"):
            d = "60" + d
        if re.match(r"^60(1300|1700|1800|1500|1600)", d):      # toll-free / shared-cost lines
            continue
        if re.fullmatch(r"601\d{7,9}", d):
            mobile = mobile or d
        elif re.fullmatch(r"60[3-9]\d{7,8}", d):
            landline = landline or d
    if mobile:
        return "mobile", mobile
    if landline:
        return "landline", landline
    return "", ""


def pretty_phone(num: str) -> str:
    rest = num[2:]
    if num.startswith("601"):                       # mobile: +60 12-345 6789 / +60 11-2345 6789
        cut = 5 if len(rest) <= 9 else 6
        return f"+60 {rest[:2]}-{rest[2:cut]} {rest[cut:]}"
    return f"+60 {rest[:1]}-{rest[1:5]} {rest[5:]}"  # landline: +60 3-7890 1234


def load_list(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def short_location(parts: list[str], fallback: str) -> str:
    parts = [re.sub(r"^\d{5}\s*", "", p.strip()) for p in parts if p and p.strip()]
    parts = [p for p in parts if p and p.lower() != "malaysia"]
    return ", ".join(parts[-3:]) if parts else fallback


# --------------------------------------------------------------------------- #
# Mode b: OpenStreetMap Overpass (free, no key)
# --------------------------------------------------------------------------- #
def overpass_query(filters: list[str]) -> str:
    # name + any phone key, and none of the website keys; chains (brand) are skipped.
    common = ('["name"][~"^(phone|mobile|contact:phone|contact:mobile)$"~"."]'
              '[!"website"][!"contact:website"][!"url"][!"brand"][!"brand:wikidata"]')
    body = "\n".join(f"  nwr{f}{common}(area.a);" for f in filters)
    return ('[out:json][timeout:90];\n'
            '(area["ISO3166-2"="MY-10"];area["ISO3166-2"="MY-14"];)->.a;\n'   # Selangor + Kuala Lumpur
            f'(\n{body}\n);\n'
            f'out center tags {OVERPASS_LIMIT};')


def overpass_fetch(query: str) -> list:
    last = ""
    for attempt in range(3):
        for url in OVERPASS_ENDPOINTS:
            try:
                r = requests.post(url, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=130)
            except requests.RequestException as e:
                last = f"{url}: {e}"
                continue
            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    last = f"{url}: respons bukan JSON (server sibuk?)"
                    continue
                remark = str(data.get("remark", ""))
                if not data.get("elements") and re.search(r"timed out|out of memory|runtime error", remark, re.I):
                    last = f"{url}: {remark[:120]}"
                    continue
                return data.get("elements", [])
            last = f"{url}: HTTP {r.status_code}"
            if r.status_code == 400:
                raise RuntimeError(f"Overpass query error: {r.text[:300]}")
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Overpass tidak dapat dicapai ({last})")


def osm_category(tags: dict) -> str:
    for key in ("shop", "craft", "amenity", "healthcare"):
        v = tags.get(key)
        if v and v not in ("yes", "clinic;doctors"):
            return CAT_LABELS.get(v, v.replace("_", " ").capitalize())
    return "Perniagaan"


def osm_candidate(el: dict) -> dict | None:
    tags = el.get("tags") or {}
    name = (tags.get("name") or tags.get("name:ms") or tags.get("name:en") or "").strip()
    if len(name) < 3:
        return None
    raw = ";".join(tags[k] for k in ("phone", "mobile", "contact:phone", "contact:mobile") if tags.get(k))
    kind, num = classify_phone(raw)
    if not num:
        return None
    street = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    parts = [tags.get("addr:full") or street, tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
             tags.get("addr:city"), tags.get("addr:postcode"), tags.get("addr:state")]
    parts = [p for p in parts if p]
    etype, eid = el.get("type", "node"), el.get("id")
    return {
        "id": f"osm:{etype}/{eid}",
        "name": name,
        "category": osm_category(tags),
        "phone": num,
        "phone_type": kind,
        "whatsapp": num if kind == "mobile" else "",
        "location": short_location(parts, "Selangor / Kuala Lumpur"),
        "address": ", ".join(parts),
        "source": "osm",
        "map_url": f"https://www.openstreetmap.org/{etype}/{eid}",
    }


# --------------------------------------------------------------------------- #
# Mode a: Google Places (optional)
# --------------------------------------------------------------------------- #
def google_search(key: str, query: str) -> list:
    r = requests.post(
        GOOGLE_ENDPOINT,
        headers={"Content-Type": "application/json", "X-Goog-Api-Key": key, "X-Goog-FieldMask": GOOGLE_FIELDS},
        json={"textQuery": query, "languageCode": "ms", "regionCode": "MY", "pageSize": 20},
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Google Places HTTP {r.status_code}: {r.text[:300]}")
    return r.json().get("places", [])


def google_candidate(p: dict) -> dict | None:
    if p.get("websiteUri"):                                   # strict: websiteUri must be missing
        return None
    if p.get("businessStatus") not in (None, "OPERATIONAL"):
        return None
    name = ((p.get("displayName") or {}).get("text") or "").strip()
    kind, num = classify_phone(p.get("nationalPhoneNumber") or p.get("internationalPhoneNumber"))
    if len(name) < 3 or not num or not p.get("id"):
        return None
    addr = p.get("formattedAddress") or ""
    return {
        "id": f"gp:{p['id']}",
        "name": name,
        "category": ((p.get("primaryTypeDisplayName") or {}).get("text") or "Perniagaan"),
        "phone": num,
        "phone_type": kind,
        "whatsapp": num if kind == "mobile" else "",
        "location": short_location(addr.split(","), "Malaysia"),
        "address": addr,
        "source": "google",
        "map_url": p.get("googleMapsUri") or "",
    }


# --------------------------------------------------------------------------- #
# Dedup + selection
# --------------------------------------------------------------------------- #
class Known:
    def __init__(self, leads: list, prospects: list, seen: list):
        self.ids = set(seen) | {p.get("id") for p in prospects if isinstance(p, dict)}
        self.phones, self.names = set(), set()
        for l in leads:
            if isinstance(l, dict):
                self.phones.add(classify_phone(l.get("whatsapp"))[1])
                self.phones.add(classify_phone(l.get("phone"))[1])
                self.names.add(slugify(l.get("name", "")))
        for p in prospects:
            if isinstance(p, dict):
                self.phones.add(p.get("phone", ""))
                self.names.add(slugify(p.get("name", "")))
        self.phones.discard("")
        self.names.discard("")

    def is_dup(self, c: dict) -> bool:
        return c["id"] in self.ids or c["phone"] in self.phones or slugify(c["name"]) in self.names

    def add(self, c: dict) -> None:
        self.ids.add(c["id"])
        self.phones.add(c["phone"])
        self.names.add(slugify(c["name"]))


def pick(cands: list[dict], known: Known, room: int, rng: random.Random) -> list[dict]:
    """Shuffle, drop duplicates, mobile numbers first (they can receive WhatsApp)."""
    rng.shuffle(cands)
    cands.sort(key=lambda c: 0 if c["phone_type"] == "mobile" else 1)
    out = []
    for c in cands:
        if len(out) >= room:
            break
        if known.is_dup(c):
            continue
        known.add(c)
        out.append(c)
    return out


def run_osm(state: dict, known: Known, rng: random.Random) -> tuple[list[dict], list[str]]:
    found, notes, visited = [], [], 0
    start = int(state.get("osm_cursor", 0))
    for step in range(len(OSM_GROUPS)):
        if len(found) >= MAX_NEW:
            break
        group = OSM_GROUPS[(start + step) % len(OSM_GROUPS)]
        visited += 1
        try:
            elements = overpass_fetch(overpass_query(group["filters"]))
        except RuntimeError as e:
            notes.append(f"{group['label']}: {e}")
            continue
        cands = [c for c in (osm_candidate(el) for el in elements) if c]
        got = pick(cands, known, MAX_NEW - len(found), rng)
        print(f"[osm] {group['label']}: {len(elements)} elemen, {len(cands)} calon, {len(got)} baharu")
        found += got
        time.sleep(2)  # be polite to the public Overpass servers
    state["osm_cursor"] = (start + visited) % len(OSM_GROUPS)
    if not found and notes and len(notes) >= visited:
        raise RuntimeError("; ".join(notes))
    return found, notes


def run_google(key: str, state: dict, known: Known, rng: random.Random, found: list[dict]) -> list[dict]:
    """Appends to `found` in place so partial results survive an API error."""
    total = len(GOOGLE_SERVICES) * len(GOOGLE_AREAS)
    cursor = int(state.get("google_cursor", 0))
    done = 0
    for j in range(GOOGLE_QUERIES_PER_RUN):
        if len(found) >= MAX_NEW:
            break
        idx = ((cursor + j) * GOOGLE_STRIDE) % total
        query = f"{GOOGLE_SERVICES[idx // len(GOOGLE_AREAS)]} {GOOGLE_AREAS[idx % len(GOOGLE_AREAS)]}"
        places = google_search(key, query)
        done += 1
        cands = [c for c in (google_candidate(p) for p in places) if c]
        got = pick(cands, known, MAX_NEW - len(found), rng)
        print(f"[google] '{query}': {len(places)} tempat, {len(cands)} tanpa laman web, {len(got)} baharu")
        found += got
        time.sleep(0.5)
    state["google_cursor"] = cursor + done
    return found


# --------------------------------------------------------------------------- #
# Discord
# --------------------------------------------------------------------------- #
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


def summary_message(found: list[dict], mode: str, note: str, queue: int) -> str:
    if not found:
        return (f"🔎 **Lead Finder** ({mode}) - tiada lead baharu kali ini.\n{note}"
                f"Tekan *Pull Fresh Leads Now* di dashboard esok, atau cuba lagi nanti.").strip()
    lines = [f"🔎 **Lead Finder** - **{len(found)} lead baharu** tanpa laman web ({mode})"]
    for i, c in enumerate(found, 1):
        icon = "📱" if c["phone_type"] == "mobile" else "☎️"
        tail = "" if c["phone_type"] == "mobile" else " _(talian tetap)_"
        lines.append(f"{i}. **{c['name']}** - {c['category']} · {icon} {pretty_phone(c['phone'])}{tail} · {c['location']}")
    if note:
        lines.append(note.strip())
    lines.append(f"📥 Dalam baris gilir: {queue}. Buka dashboard → tab **Leads** → **Move to Builder**.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    dry = os.getenv("DRY_RUN", "").strip() not in ("", "0", "false")
    key = os.getenv("GOOGLE_PLACES_API_KEY", "").strip()
    hook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    now = datetime.now(MYT)
    rng = random.Random(now.strftime("%Y-%m-%d %H"))

    leads = load_list(LEADS_FILE)
    prospects = load_list(PROSPECTS_FILE)
    state = load_state()
    known = Known(leads, prospects, state.get("seen", []))

    mode, note, found = "", "", []
    try:
        if key:
            mode = "Google Places"
            try:
                run_google(key, state, known, rng, found)
            except Exception as e:                      # bad key, API disabled, quota...
                print(f"Google Places gagal: {e}")
                if not found:
                    note = f"⚠️ Google Places gagal ({str(e)[:120]}), guna OpenStreetMap sebagai ganti.\n"
                    mode = "OpenStreetMap (RM0)"
                    found, _ = run_osm(state, known, rng)
        else:
            mode = "OpenStreetMap (RM0)"
            found, osm_notes = run_osm(state, known, rng)
            if osm_notes:
                note = "ℹ️ Sebahagian pertanyaan gagal: " + osm_notes[0][:120] + "\n"
    except Exception as e:
        traceback.print_exc()
        msg = f"⚠️ **Lead Finder** gagal ({mode or 'tiada mod'}): {str(e)[:300]}\nTekan *Run workflow* untuk cuba semula."
        if hook and not dry:
            try:
                discord_post(hook, msg)
            except Exception as e2:
                print(f"Discord error: {e2}")
        return 1

    stamp = now.strftime("%Y-%m-%d")
    for c in found:
        c["found"] = stamp
    merged = (found + prospects)[:MAX_PROSPECTS]
    seen = (state.get("seen", []) + [c["id"] for c in found])[-MAX_SEEN:]
    state.update({"seen": seen, "last_run": now.isoformat(timespec="seconds"), "last_mode": mode,
                  "last_found": len(found)})

    text = summary_message(found, mode, note, len(merged))
    print(text)
    if dry:
        print("[DRY_RUN] tiada fail ditulis, tiada Discord.")
        return 0

    PROSPECTS_FILE.write_text(json.dumps(merged, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    STATE_FILE.write_text(json.dumps(state, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    if hook:
        try:
            discord_post(hook, text)
        except Exception as e:
            print(f"Discord error: {e}")
            return 1
    else:
        print("DISCORD_WEBHOOK_URL tidak ditetapkan - ringkasan Discord dilangkau.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
