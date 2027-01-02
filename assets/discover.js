"use strict";
/* ============ Discover 2026: Morning/Night Street + Map + Inside Shop ============ */
/* This file runs after the main inline script and replaces the Discover renderers. */

const DS_COUNTRY = {
  Malaysia: { code: "MY", flag: "🇲🇾", dishes: ["Nasi Lemak Ayam", "Laksa Johor", "Teh Tarik"], style: "Straits Heritage Shophouse &amp; Warung" },
  Indonesia: { code: "ID", flag: "🇮🇩", dishes: ["Nasi Padang", "Sate Ayam", "Bakso"], style: "Joglo &amp; Betawi Warung" },
  Thailand: { code: "TH", flag: "🇹🇭", dishes: ["Tom Yam Seafood", "Pad Kra Pao", "Mango Sticky Rice"], style: "Sino-Portuguese &amp; Street Stall" },
  Vietnam: { code: "VN", flag: "🇻🇳", dishes: ["Beef Pho", "Banh Mi", "Fresh Spring Rolls"], style: "Hoi An &amp; Hanoi Tube House" },
  Japan: { code: "JP", flag: "🇯🇵", dishes: ["Halal Wagyu Ramen", "Chicken Karaage", "Matcha Latte"], style: "Kyoto Machiya &amp; Izakaya" },
  "South Korea": { code: "KR", flag: "🇰🇷", dishes: ["Halal Dakgalbi", "Bibimbap", "Tteokbokki"], style: "Hanok-Fusion &amp; Pojangmacha" }
};
const DS_THEME_CODES = ["MY", "ID", "TH", "VN", "JP", "KR"];

const dsState = {
  mode: "street", time: "day", autoTime: true, activeId: null, list: [],
  cart: {}, insideId: null, insideDishes: [], bound: false, clockTimer: null,
  sheetOpen: false, _supStreet: false, _supStrip: false
};
let dsGeo = { nodes: [], w: 0, h: 0 };
let dsRealMap = null, dsTileDay = null, dsTileNight = null, dsMarkerLayer = null;
let dsMarkerState = { groups: [], key: "" };
const DS_STREET_BG = {
  MY: ["assets/street/street-MY-day.jpg", "assets/street/street-MY-night.jpg"],
  ID: ["assets/street/street-ID-day.jpg", "assets/street/street-ID-night.jpg"],
  TH: ["assets/street/street-TH-day.jpg", "assets/street/street-TH-night.jpg"],
  VN: ["assets/street/street-VN-day.jpg", "assets/street/street-VN-night.jpg"],
  JP: ["assets/street/street-JP-day.jpg", "assets/street/street-JP-night.jpg"],
  KR: ["assets/street/street-KR-day.jpg", "assets/street/street-KR-night.jpg"]
};
function dsPreloadStreetArt() {
  if (dsState._streetPreloaded) return;
  dsState._streetPreloaded = true;
  Object.keys(DS_STREET_BG).forEach(code => DS_STREET_BG[code].forEach(src => { const img = new Image(); img.src = src; }));
}
const DS_MAP_FALLBACK = {
  Malaysia: [3.139, 101.6869], Indonesia: [-6.2, 106.8166], Thailand: [13.7445, 100.5299],
  Vietnam: [10.7769, 106.7009], Japan: [35.6905, 139.7049], "South Korea": [37.5615, 126.9852]
};

function dsId(r) { return String((r && (r.id || r.slug || r.name)) || ""); }
function dsMeta(country) { return DS_COUNTRY[country] || DS_COUNTRY.Malaysia; }
function dsCode(country) { return dsMeta(country).code; }
function dsFindShop(id) {
  const sid = String(id || "");
  return dsState.list.find(r => dsId(r) === sid) || ALL_RESTAURANTS.find(r => dsId(r) === sid) || null;
}
function dsCurrentShop() {
  return dsState.list.find(r => dsId(r) === dsState.activeId) || dsState.list[0] || null;
}
function dsAreaLabel() {
  if (selectedCountry === "Malaysia") {
    if (currentVillage && currentVillage !== "ALL" && currentVillage !== "KL & Selangor") return currentVillage;
    return "Jalan Raja Alang, KL";
  }
  return (currentVillage && currentVillage !== "ALL") ? currentVillage : selectedCountry;
}
function dsClock() {
  const d = new Date();
  let h = d.getHours();
  const m = String(d.getMinutes()).padStart(2, "0");
  const ampm = h >= 12 ? "PM" : "AM";
  h = h % 12 || 12;
  return { hour: h, minute: m, ampm, text: `${h}:${m} ${ampm}` };
}
function dsAutoMode() { const h = new Date().getHours(); return (h >= 6 && h < 19) ? "day" : "night"; }
function dsDisplayClock() {
  const c = dsClock();
  const day = dsState.time === "day";
  const h24 = new Date().getHours();
  const dayNow = h24 >= 6 && h24 < 18;
  if (day && !dayNow) return "8:30 AM";
  if (!day && dayNow) return "8:15 PM";
  return c.text;
}
function dsUpdateTimePill() {
  const el = document.getElementById("dsTimePill");
  if (!el) return;
  const day = dsState.time === "day";
  el.textContent = `${day ? "☀️ Day" : "🌙 Night"} • ${dsDisplayClock()}`;
  el.title = "Tap to switch Morning / Night";
}

function dsApplyDayNight() {
  const stage = document.getElementById("dsStage");
  if (!stage) return;
  stage.classList.toggle("night", dsState.time === "night");
  stage.classList.toggle("day", dsState.time === "day");
  dsUpdateTimePill();
}
function dsApplyTheme() {
  const stage = document.getElementById("dsStage");
  if (!stage) return;
  DS_THEME_CODES.forEach(c => stage.classList.remove("theme-" + c));
  stage.classList.add("theme-" + dsCode(selectedCountry));
  stage.dataset.country = selectedCountry || "Malaysia";
}
function dsStartClock() {
  if (!dsState.autoTime) { dsUpdateTimePill(); return; }
  dsState.time = dsAutoMode();
  dsApplyDayNight();
  if (!dsState.clockTimer) {
    dsState.clockTimer = setInterval(() => {
      const auto = dsAutoMode();
      if (dsState.autoTime && auto !== dsState.time) {
        dsState.time = auto;
        dsApplyDayNight();
        if (currentView === "discover") renderAll();
      }
      dsUpdateTimePill();
    }, 30000);
  }
}
function dsToggleTime() {
  dsState.autoTime = false;
  dsState.time = dsState.time === "day" ? "night" : "day";
  dsApplyDayNight();
  renderAll();
  dsScrollStreetToActive("auto");
  if (dsState.mode === "map") dsRecenterMap(false);
  showToast(`Switched to ${dsState.time === "day" ? "Morning" : "Night"} mode`);
}

/* ================= Destination, header, render loop ================= */
function updateDiscoverHeader() {
  const input = document.getElementById("searchInput");
  if (input) input.placeholder = "Search Halal food, dishes, shops...";
  const loc = document.getElementById("dsLocPill");
  if (loc) {
    const day = dsState.time === "day";
    loc.textContent = day ? `📍 ${dsAreaLabel()} • 0% Fee` : "📍 Night Market Food Street • Open Till 2AM";
  }
  const cnt = document.getElementById("dsSheetCount");
  if (cnt) cnt.textContent = `${dsState.list.length} spot${dsState.list.length === 1 ? "" : "s"}`;
}
function onDiscoverDestChange() {
  const sel = document.getElementById("discoverDest");
  if (!sel) return;
  const parts = String(sel.value || "").split("|");
  const meta = countryMeta(parts[0]);
  if (!meta) return;
  selectedCountry = meta.name;
  currentRegion = meta.name === "Malaysia" ? "Malaysia" : "Overseas";
  currentVillage = parts[1] || "ALL";
  activeFilters = new Set();
  syncFilterChips();
  const input = document.getElementById("searchInput");
  if (input) input.value = "";
  dsState.activeId = null;
  dsState.insideId = null;
  dsCloseSheet();
  renderAll();
  dsScrollStreetToActive("auto");
  showToast(`Exploring ${dsAreaLabel()} — ${dsState.list.length} curated ${dsState.list.length === 1 ? "spot" : "spots"}`);
}
function renderAll() {
  const list = getFilteredRestaurants();
  dsState.list = list;
  const ids = new Set(list.map(dsId));
  if (!dsState.activeId || !ids.has(dsState.activeId)) dsState.activeId = list.length ? dsId(list[0]) : null;
  dsApplyTheme();
  dsApplyDayNight();
  const empty = document.getElementById("dsEmpty");
  if (empty) empty.classList.toggle("show", !list.length);
  renderStreetView(list);
  renderMapView(list);
  renderSignboardStrip(list);
  writeActiveShopUI({});
  updateDiscoverHeader();
  dsScrollStreetToActive("auto");
  dsRecenterMap(false);
}

/* ================= Shop building art (SVG) ================= */
function dsBulbsHTML() {
  return `<div class="ds-bulbs" aria-hidden="true"><svg viewBox="0 0 480 120" preserveAspectRatio="none">
    <path class="bulb-wire" d="M0 16 Q120 60 240 32 T480 16"/><path class="bulb-wire" d="M0 38 Q120 82 240 54 T480 38"/>
    <g class="bulb-dot"><circle cx="40" cy="34" r="3"/><circle cx="92" cy="44" r="3"/><circle cx="144" cy="47" r="3"/><circle cx="196" cy="42" r="3"/><circle cx="248" cy="35" r="3"/><circle cx="300" cy="34" r="3"/><circle cx="352" cy="38" r="3"/><circle cx="404" cy="45" r="3"/><circle cx="452" cy="40" r="3"/></g>
    <g class="bulb-dot"><circle cx="66" cy="58" r="2.5"/><circle cx="118" cy="67" r="2.5"/><circle cx="170" cy="64" r="2.5"/><circle cx="222" cy="58" r="2.5"/><circle cx="274" cy="57" r="2.5"/><circle cx="326" cy="60" r="2.5"/><circle cx="378" cy="66" r="2.5"/><circle cx="430" cy="64" r="2.5"/></g>
  </svg></div>`;
}

const DS_BUILDINGS = {
  MY: `<svg class="ds-building-svg" viewBox="0 0 480 620" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <ellipse class="b-shadow" cx="240" cy="562" rx="196" ry="16"/>
    <rect class="b-wall" x="88" y="186" width="304" height="364" rx="3"/>
    <rect class="b-wall2" x="88" y="186" width="304" height="18"/>
    <path class="b-roof" d="M62 190 L110 118 L370 118 L418 190 Z"/>
    <path class="b-roofdark" d="M110 118 L370 118 L378 134 L102 134 Z"/>
    <path class="b-line" d="M82 164 L398 164 M72 178 L408 178 M120 132 L134 190 M168 132 L176 190 M216 132 L220 190 M264 132 L260 190 M312 132 L304 190 M360 132 L346 190"/>
    <rect class="b-trim" x="108" y="222" width="74" height="112" rx="2"/><rect class="b-window" x="116" y="230" width="58" height="96"/><rect class="b-trim" x="114" y="270" width="62" height="4"/>
    <rect class="b-trim" x="298" y="222" width="74" height="112" rx="2"/><rect class="b-window" x="306" y="230" width="58" height="96"/><rect class="b-trim" x="304" y="270" width="62" height="4"/>
    <rect class="b-trim" x="196" y="222" width="88" height="112" rx="2"/><rect class="b-window" x="204" y="230" width="72" height="96"/><rect class="b-trim" x="200" y="264" width="80" height="4"/><rect class="b-trim" x="200" y="292" width="80" height="4"/>
    <path class="b-awning" d="M98 372 L382 372 L414 432 L66 432 Z"/>
    <path class="b-strip2" d="M120 372 L152 372 L130 432 L96 432 Z M184 372 L216 372 L196 432 L162 432 Z M248 372 L280 372 L262 432 L228 432 Z M312 372 L344 372 L328 432 L294 432 Z"/>
    <g class="b-strip1"><circle cx="82" cy="432" r="16"/><circle cx="114" cy="432" r="16"/><circle cx="146" cy="432" r="16"/><circle cx="178" cy="432" r="16"/><circle cx="210" cy="432" r="16"/><circle cx="242" cy="432" r="16"/><circle cx="274" cy="432" r="16"/><circle cx="306" cy="432" r="16"/><circle cx="338" cy="432" r="16"/><circle cx="370" cy="432" r="16"/><circle cx="400" cy="432" r="16"/></g>
    <rect class="b-dark" x="112" y="432" width="256" height="118" rx="2"/>
    <rect class="b-interior" x="124" y="448" width="232" height="94"/>
    <rect class="b-wood" x="124" y="508" width="232" height="34"/>
    <rect class="b-glow" x="136" y="452" width="20" height="10" rx="2"/><rect class="b-glow" x="178" y="452" width="20" height="10" rx="2"/><rect class="b-glow" x="220" y="452" width="20" height="10" rx="2"/><rect class="b-glow" x="300" y="452" width="20" height="10" rx="2"/>
    <rect class="b-trim" x="104" y="432" width="10" height="118"/><rect class="b-trim" x="366" y="432" width="10" height="118"/>
    <rect class="b-dark" x="196" y="466" width="88" height="80" rx="2"/><rect class="b-interior" x="204" y="476" width="72" height="70"/><rect class="b-wood" x="230" y="476" width="4" height="70"/>
    <rect class="b-wood" x="92" y="512" width="20" height="30"/><circle class="b-vine" cx="102" cy="502" r="18"/><circle class="b-vine" cx="92" cy="512" r="11"/>
    <rect class="b-wood" x="368" y="512" width="20" height="30"/><circle class="b-vine" cx="378" cy="502" r="18"/><circle class="b-vine" cx="388" cy="510" r="11"/>
    <rect class="b-walk" x="0" y="550" width="480" height="40"/><rect class="b-road" x="0" y="590" width="480" height="30"/>
  </svg>`,
  ID: `<svg class="ds-building-svg" viewBox="0 0 480 620" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <ellipse class="b-shadow" cx="240" cy="562" rx="190" ry="16"/>
    <path class="b-roof" d="M44 214 Q120 192 182 148 Q210 128 240 112 Q270 128 298 148 Q360 192 436 214 L420 232 Q356 212 300 178 Q270 160 240 154 Q210 160 180 178 Q124 212 60 232 Z"/>
    <path class="b-roofdark" d="M116 180 Q150 148 240 118 Q330 148 364 180 L346 190 Q318 164 240 142 Q162 164 134 190 Z"/>
    <path class="b-wood" d="M62 232 Q128 204 240 170 Q352 204 418 232 L406 246 Q346 220 240 190 Q134 220 74 246 Z"/>
    <rect class="b-wall" x="112" y="236" width="256" height="314"/>
    <rect class="b-wall2" x="112" y="236" width="256" height="14"/>
    <rect class="b-bamboo" x="124" y="320" width="48" height="86" rx="2" opacity=".85"/><rect class="b-bamboo" x="308" y="320" width="48" height="86" rx="2" opacity=".85"/>
    <path class="b-line" d="M124 336H172M124 352H172M124 368H172M124 384H172M308 336H356M308 352H356M308 368H356M308 384H356"/>
    <rect class="b-trim" x="124" y="256" width="74" height="56" rx="2"/><rect class="b-window" x="132" y="264" width="58" height="40"/>
    <rect class="b-trim" x="282" y="256" width="74" height="56" rx="2"/><rect class="b-window" x="290" y="264" width="58" height="40"/>
    <path class="b-trim" d="M146 292v22M334 292v22" stroke-width="3" fill="none"/><path class="b-lantern" d="M136 314h20l-4 16h-12z"/><path class="b-lantern" d="M324 314h20l-4 16h-12z"/>
    <path class="b-awning" d="M104 420 L376 420 L400 456 L80 456 Z"/>
    <path class="b-strip2" d="M124 420 L146 420 L130 456 L104 456 Z M176 420 L198 420 L186 456 L160 456 Z M228 420 L250 420 L242 456 L216 456 Z M280 420 L302 420 L296 456 L270 456 Z M332 420 L354 420 L352 456 L326 456 Z"/>
    <rect class="b-dark" x="122" y="456" width="236" height="94"/>
    <rect class="b-interior" x="134" y="468" width="212" height="76"/>
    <rect class="b-wood" x="134" y="516" width="212" height="28"/>
    <rect class="b-wood" x="150" y="484" width="180" height="34" rx="3"/>
    <circle class="b-glow" cx="168" cy="480" r="7"/><circle class="b-glow" cx="200" cy="482" r="6"/><circle class="b-glow" cx="232" cy="480" r="7"/><circle class="b-glow" cx="264" cy="482" r="6"/><circle class="b-glow" cx="296" cy="480" r="7"/>
    <rect class="b-trim" x="112" y="456" width="10" height="94"/><rect class="b-trim" x="358" y="456" width="10" height="94"/>
    <rect class="b-wood" x="100" y="516" width="18" height="26" rx="3"/><rect class="b-wood" x="362" y="516" width="18" height="26" rx="3"/>
    <rect class="b-walk" x="0" y="548" width="480" height="42"/><rect class="b-road" x="0" y="590" width="480" height="30"/>
  </svg>`,
  TH: `<svg class="ds-building-svg" viewBox="0 0 480 620" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <ellipse class="b-shadow" cx="240" cy="562" rx="190" ry="16"/>
    <rect class="b-wall" x="92" y="170" width="296" height="380" rx="2"/>
    <rect class="b-wall2" x="92" y="170" width="296" height="46"/>
    <path class="b-roof" d="M80 170 L106 132 H374 L400 170 Z"/>
    <path class="b-roofdark" d="M106 132 H374 L384 146 H96 Z"/>
    <rect class="b-trim" x="112" y="242" width="64" height="100"/><circle class="b-trim" cx="144" cy="242" r="32"/><rect class="b-window" x="120" y="250" width="48" height="84"/><circle class="b-window" cx="144" cy="250" r="24"/><rect class="b-trim" x="120" y="286" width="48" height="4"/>
    <rect class="b-trim" x="208" y="242" width="64" height="100"/><circle class="b-trim" cx="240" cy="242" r="32"/><rect class="b-window" x="216" y="250" width="48" height="84"/><circle class="b-window" cx="240" cy="250" r="24"/><rect class="b-trim" x="216" y="286" width="48" height="4"/>
    <rect class="b-trim" x="304" y="242" width="64" height="100"/><circle class="b-trim" cx="336" cy="242" r="32"/><rect class="b-window" x="312" y="250" width="48" height="84"/><circle class="b-window" cx="336" cy="250" r="24"/><rect class="b-trim" x="312" y="286" width="48" height="4"/>
    <path class="b-neonline" d="M120 208 H360"/>
    <path class="b-awning" d="M78 388 L402 388 L430 440 L50 440 Z"/>
    <path class="b-strip2" d="M110 388 L132 388 L120 440 L94 440 Z M160 388 L182 388 L172 440 L146 440 Z M210 388 L232 388 L224 440 L198 440 Z M260 388 L282 388 L276 440 L250 440 Z M310 388 L332 388 L328 440 L302 440 Z M360 388 L382 388 L380 440 L354 440 Z"/>
    <circle class="b-lantern" cx="126" cy="446" r="9"/><circle class="b-lantern" cx="354" cy="446" r="9"/>
    <path class="b-dark" d="M104 550 V470 A48 48 0 0 1 200 470 V550 Z"/><path class="b-interior" d="M116 550 V474 A36 36 0 0 1 188 474 V550 Z"/>
    <path class="b-dark" d="M192 550 V470 A48 48 0 0 1 288 470 V550 Z"/><path class="b-interior" d="M204 550 V474 A36 36 0 0 1 276 474 V550 Z"/>
    <path class="b-dark" d="M280 550 V470 A48 48 0 0 1 376 470 V550 Z"/><path class="b-interior" d="M292 550 V474 A36 36 0 0 1 364 474 V550 Z"/>
    <g class="b-glow"><circle cx="150" cy="520" r="5"/><circle cx="240" cy="520" r="5"/><circle cx="330" cy="520" r="5"/><rect x="138" y="528" width="24" height="4" rx="2"/><rect x="228" y="528" width="24" height="4" rx="2"/><rect x="318" y="528" width="24" height="4" rx="2"/></g>
    <rect class="b-walk" x="0" y="550" width="480" height="40"/><rect class="b-road" x="0" y="590" width="480" height="30"/>
  </svg>`,
  VN: `<svg class="ds-building-svg" viewBox="0 0 480 620" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <ellipse class="b-shadow" cx="240" cy="562" rx="150" ry="15"/>
    <rect class="b-wall" x="128" y="150" width="224" height="400"/>
    <rect class="b-wall2" x="128" y="150" width="224" height="100"/>
    <path class="b-roof" d="M118 152 L140 112 H340 L362 152 Z"/>
    <path class="b-roofdark" d="M140 112 H340 L348 126 H132 Z"/>
    <rect class="b-trim" x="150" y="160" width="52" height="44"/><rect class="b-window" x="156" y="166" width="40" height="32"/>
    <rect class="b-trim" x="214" y="160" width="52" height="44"/><rect class="b-window" x="220" y="166" width="40" height="32"/>
    <rect class="b-trim" x="278" y="160" width="52" height="44"/><rect class="b-window" x="284" y="166" width="40" height="32"/>
    <rect class="b-dark" x="116" y="204" width="248" height="6"/>
    <g class="b-wood"><rect x="120" y="210" width="5" height="40"/><rect x="168" y="210" width="5" height="40"/><rect x="216" y="210" width="5" height="40"/><rect x="264" y="210" width="5" height="40"/><rect x="312" y="210" width="5" height="40"/><rect x="355" y="210" width="5" height="40"/><rect x="116" y="246" width="248" height="6"/></g>
    <rect class="b-trim" x="146" y="276" width="56" height="86"/><rect class="b-window" x="154" y="284" width="40" height="70"/>
    <rect class="b-trim" x="212" y="276" width="56" height="86"/><rect class="b-window" x="220" y="284" width="40" height="70"/>
    <rect class="b-trim" x="278" y="276" width="56" height="86"/><rect class="b-window" x="286" y="284" width="40" height="70"/>
    <path class="b-awning" d="M118 396 H362 L380 430 H100 Z"/>
    <rect class="b-dark" x="140" y="430" width="200" height="120"/>
    <rect class="b-interior" x="150" y="442" width="180" height="108"/>
    <rect class="b-wood" x="150" y="510" width="180" height="40"/>
    <rect class="b-trim" x="230" y="442" width="8" height="108"/>
    <g class="b-glow"><circle cx="176" cy="466" r="6"/><circle cx="290" cy="466" r="6"/><rect x="200" y="454" width="76" height="12" rx="3"/></g>
    <path class="b-trim" d="M102 250v22M378 250v34M92 330v20M388 330v30" fill="none" stroke-width="2"/>
    <ellipse class="b-lantern" cx="102" cy="280" rx="13" ry="17"/><ellipse class="b-lantern" cx="378" cy="292" rx="12" ry="16"/><ellipse class="b-lantern" cx="92" cy="356" rx="11" ry="15"/><ellipse class="b-lantern" cx="388" cy="366" rx="11" ry="15"/>
    <rect class="b-walk" x="0" y="550" width="480" height="40"/><rect class="b-road" x="0" y="590" width="480" height="30"/>
  </svg>`,
  JP: `<svg class="ds-building-svg" viewBox="0 0 480 620" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <ellipse class="b-shadow" cx="240" cy="562" rx="188" ry="16"/>
    <rect class="b-wall" x="108" y="200" width="264" height="350"/>
    <rect class="b-dark" x="108" y="200" width="264" height="16"/>
    <path class="b-roof" d="M60 210 L110 148 H370 L420 210 Z"/>
    <path class="b-roofdark" d="M110 148 H370 L382 166 H98 Z"/>
    <path class="b-line" d="M84 190H396M72 204H408M140 156L126 204M190 156L182 204M240 156V204M290 156L298 204M340 156L354 204"/>
    <rect class="b-wood" x="120" y="222" width="240" height="120" rx="2"/>
    <rect class="b-window" x="132" y="234" width="216" height="70"/>
    <g class="b-dark"><rect x="146" y="234" width="5" height="70"/><rect x="164" y="234" width="5" height="70"/><rect x="182" y="234" width="5" height="70"/><rect x="200" y="234" width="5" height="70"/><rect x="218" y="234" width="5" height="70"/><rect x="236" y="234" width="5" height="70"/><rect x="254" y="234" width="5" height="70"/><rect x="272" y="234" width="5" height="70"/><rect x="290" y="234" width="5" height="70"/><rect x="308" y="234" width="5" height="70"/><rect x="326" y="234" width="5" height="70"/></g>
    <rect class="b-wood" x="108" y="340" width="264" height="210"/>
    <rect class="b-dark" x="126" y="360" width="228" height="160"/>
    <rect class="b-interior" x="136" y="370" width="208" height="146"/>
    <rect class="b-strip1" x="196" y="356" width="24" height="64"/><rect class="b-strip1" x="224" y="356" width="24" height="64"/><rect class="b-strip1" x="252" y="356" width="24" height="64"/><rect class="b-strip1" x="280" y="356" width="24" height="64"/>
    <rect class="b-dark" x="192" y="350" width="116" height="6" rx="3"/>
    <path class="b-trim" d="M140 330v24M340 330v24" fill="none" stroke-width="3"/>
    <ellipse class="b-lantern" cx="140" cy="366" rx="18" ry="24"/><ellipse class="b-lantern" cx="340" cy="366" rx="18" ry="24"/>
    <rect class="b-dark" x="130" y="356" width="20" height="4"/><rect class="b-dark" x="330" y="356" width="20" height="4"/>
    <rect class="b-trim" x="120" y="440" width="56" height="74"/><rect class="b-window" x="128" y="448" width="40" height="58"/>
    <rect class="b-trim" x="304" y="440" width="56" height="74"/><rect class="b-window" x="312" y="448" width="40" height="58"/>
    <rect class="b-wood" x="136" y="448" width="4" height="58"/><rect class="b-wood" x="152" y="448" width="4" height="58"/><rect class="b-wood" x="320" y="448" width="4" height="58"/><rect class="b-wood" x="336" y="448" width="4" height="58"/>
    <rect class="b-stone" x="122" y="538" width="236" height="14" rx="2"/>
    <rect class="b-walk" x="0" y="552" width="480" height="38"/><rect class="b-road" x="0" y="590" width="480" height="30"/>
  </svg>`,
  KR: `<svg class="ds-building-svg" viewBox="0 0 480 620" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <ellipse class="b-shadow" cx="240" cy="562" rx="190" ry="16"/>
    <rect class="b-stone" x="100" y="222" width="280" height="330" rx="2"/>
    <rect class="b-wall2" x="100" y="222" width="280" height="44"/>
    <path class="b-roof" d="M52 224 Q96 206 118 152 Q180 132 240 128 Q300 132 362 152 Q384 206 428 224 L410 242 Q372 224 344 198 H136 Q108 224 70 242 Z"/>
    <path class="b-roofdark" d="M118 152 Q180 132 240 128 Q300 132 362 152 L350 168 Q298 150 240 148 Q182 150 130 168 Z"/>
    <path class="b-line" d="M90 212 Q140 190 168 160 M390 212 Q340 190 312 160"/>
    <rect class="b-wood" x="112" y="268" width="256" height="26"/>
    <rect class="b-dark" x="112" y="304" width="256" height="196"/>
    <rect class="b-trim" x="122" y="316" width="112" height="138" rx="3"/><rect class="b-window" x="128" y="322" width="100" height="126"/>
    <rect class="b-trim" x="246" y="316" width="112" height="138" rx="3"/><rect class="b-window" x="252" y="322" width="100" height="126"/>
    <rect class="b-glow" x="150" y="280" width="180" height="6" rx="3"/>
    <path class="b-trim" d="M136 250v14M344 250v14" fill="none" stroke-width="2"/>
    <circle class="b-lantern" cx="136" cy="272" r="10"/><circle class="b-lantern" cx="344" cy="272" r="10"/>
    <rect class="b-wall2" x="100" y="500" width="280" height="42"/>
    <rect class="b-dark" x="112" y="510" width="256" height="10"/>
    <rect class="b-stone" x="86" y="542" width="308" height="12" rx="3"/>
    <rect class="b-walk" x="0" y="554" width="480" height="36"/><rect class="b-road" x="0" y="590" width="480" height="30"/>
  </svg>`
};
function dsBuildingSvg(code) { return DS_BUILDINGS[code] || DS_BUILDINGS.MY; }

function dsSignName(r, code) {
  return String(r.name || "").replace(/\([^)]*\)/g, " ").replace(/\s+/g, " ").trim();
}
function dsSignSub(code) {
  const sub = { TH: "อาหารฮาลาล", KR: "할랄 푸드", JP: "ハラール", VN: "QUÁN HALAL" }[code];
  return sub ? `<span class="ds-sign-sub">${sub}</span>` : "";
}
function dsSignFontClass(r) {
  return /warung|heritage|kopi|restoran|restaurant|kitchen|house|bistro|dining|corp|cafe/i.test(String(r.name || "")) ? "font-heritage" : "font-street";
}
function dsSignLenClass(r, code) {
  const n = dsSignName(r, code || dsCode(r.country)).length;
  return n > 25 ? " sign-long" : n > 17 ? " sign-mid" : "";
}

/* ================= Mini isometric shop art for the map ================= */
function dsMiniSvg(code) {
  const extras = {
    MY: `<path class="mi-awning" d="M12 66 H68 L72 76 H8 Z"/><path class="mi-stripe" d="M22 66 H30 L28 76 H18 Z M42 66 H50 L48 76 H38 Z"/><circle class="mi-glow" cx="18" cy="88" r="2.5"/><circle class="mi-glow" cx="64" cy="84" r="2.5"/>`,
    ID: `<path class="mi-roof" d="M6 56 Q24 42 36 30 H72 Q84 44 112 40 L64 56 Z"/><rect class="mi-wood" x="20" y="66" width="40" height="5"/><circle class="mi-glow" cx="34" cy="88" r="2.5"/><circle class="mi-glow" cx="50" cy="88" r="2.5"/>`,
    TH: `<path class="mi-awning" d="M10 64 H70 L74 74 H6 Z"/><rect class="mi-sign" x="20" y="58" width="40" height="11" rx="2"/><circle class="mi-glow" cx="32" cy="86" r="5"/><circle class="mi-glow" cx="52" cy="86" r="5"/>`,
    VN: `<rect class="mi-sign" x="44" y="44" width="8" height="26" rx="1"/><rect class="mi-awning" d="M12 70 H68 L72 78 H8 Z"/><circle class="mi-lantern" cx="15" cy="60" r="4"/><circle class="mi-lantern" cx="69" cy="58" r="4"/>`,
    JP: `<path class="mi-roof" d="M2 58 L16 40 H64 L114 44 L64 58 Z"/><path class="mi-strip1" d="M29 70 H55 V94 H29 Z"/><rect class="mi-dark" x="41" y="70" width="2" height="24"/><circle class="mi-lantern" cx="14" cy="64" r="4"/><circle class="mi-lantern" cx="70" cy="62" r="4"/>`,
    KR: `<path class="mi-roof" d="M4 56 Q20 48 28 32 H76 Q84 48 114 46 L64 58 Z"/><rect class="mi-glow" x="22" y="58" width="40" height="4" rx="2"/><circle class="mi-glow" cx="33" cy="86" r="5"/><circle class="mi-glow" cx="51" cy="86" r="5"/>`
  };
  return `<svg viewBox="0 0 120 118" preserveAspectRatio="xMidYMax meet" aria-hidden="true">
    <ellipse class="mi-ground" cx="60" cy="106" rx="48" ry="11"/>
    <path class="mi-side" d="M64 56 L108 38 V86 L64 104 Z"/>
    <rect class="mi-front" x="16" y="54" width="48" height="50" rx="1"/>
    <path class="mi-roof" d="M14 54 L52 30 L108 38 L64 56 Z"/>
    <path class="mi-roof2" d="M52 30 L108 38 L104 44 L52 36 Z"/>
    <rect class="mi-sign" x="20" y="58" width="40" height="12" rx="1.5"/>
    <rect class="mi-window" x="22" y="78" width="16" height="18" rx="1"/>
    <rect class="mi-glow" x="43" y="78" width="15" height="18" rx="1"/>
    <path class="mi-window" d="M72 62 L100 50 V66 L72 78 Z"/>
    <path class="mi-dark" d="M16 54 H64" stroke-width="2"/>
    ${extras[code] || extras.MY}
  </svg>`;
}

/* ================= Dishes, images, badges ================= */
function dsPriceNum(v, fallback) {
  const n = parseFloat(String(v == null ? "" : v).replace(/[^0-9.]/g, ""));
  return (isFinite(n) && n > 0) ? n : fallback;
}
function dsDishImage(r, idx) {
  if (idx === 0 && r.cover_image) return r.cover_image;
  const same = ALL_RESTAURANTS.filter(x => x.country === r.country && x.cover_image && x.cover_image !== r.cover_image);
  if (same.length) {
    const seed = String(r.id || r.name || "x").split("").reduce((a, c) => a + c.charCodeAt(0), 0);
    return same[(seed + idx * 3) % same.length].cover_image;
  }
  const any = ALL_RESTAURANTS.filter(x => x.cover_image && x.cover_image !== r.cover_image);
  return any.length ? any[idx % any.length].cover_image : (r.cover_image || "");
}
function dsDishes(r) {
  const meta = dsMeta(r.country);
  const base = Number(r.avg_price_rm) || 12;
  const notes = ["Halal Certified", "Chef's Special", "House Favourite"];
  return meta.dishes.map((name, i) => {
    const price = Math.round((base + (i === 0 ? 0 : i === 1 ? 2 : 1)) * 100) / 100;
    return {
      name,
      price,
      labelShort: `RM ${Number.isInteger(price) ? price.toFixed(0) : price.toFixed(2)}`,
      labelLong: `RM ${price.toFixed(2)}`,
      note: notes[i] || "Halal Certified",
      image: dsDishImage(r, i)
    };
  });
}
function dsOpenLabel(r) { return isOpenNow(r.hours) ? "Open Now" : "Closed"; }
function dsHoursEnd(r) {
  const m = String(r.hours || "").match(/-\s*(\d{1,2}):(\d{2})/);
  if (!m) return "Late";
  let h = parseInt(m[1], 10);
  const ampm = h >= 12 ? "PM" : "AM";
  h = h % 12 || 12;
  return `${h}${ampm}`;
}
function dsMiniBadge(r) {
  const rating = Number(r.rating || 4.8).toFixed(1);
  const reels = (r.featured_reels || []).length;
  if (dsState.time === "night" && reels > 0) return `🔥 ${reels} TikTok • ${isOpenNow(r.hours) ? "Open" : "Till " + dsHoursEnd(r)}`;
  return `★ ${rating} • 0% Fee`;
}

/* ================= Street view rendering ================= */
function dsCountryBadge(r) {
  const meta = dsMeta(r.country);
  const city = String(r.city || r.village || r.country || "").split("&")[0].trim();
  return `${meta.flag} ${r.country} • ${city}`;
}
const DS_FACADE_TONES = [
  { hue: 0, sat: 1.03, bright: 1.02 },
  { hue: -11, sat: 1.02, bright: 1.03 },
  { hue: 15, sat: 0.96, bright: 1.0 },
  { hue: -23, sat: 0.95, bright: 0.99 },
  { hue: 25, sat: 1.0, bright: 1.03 }
];
function dsPreviewCardHTML(r, i, d) {
  const idAttr = escAttr(dsId(r));
  const rating = Number(r.rating || 4.8).toFixed(1);
  const reels = (r.featured_reels || []).length;
  const tiktok = reels > 0 ? reels * 400000 : 1200000;
  const tiktokLabel = tiktok >= 1000000 ? (tiktok / 1000000).toFixed(1) + "M" : Math.round(tiktok / 1000) + "K";
  return `<div class="ds-shop-card">
    <div class="ds-card-row">
      <img class="ds-card-thumb" src="${escAttr(d.image)}" alt="${escAttr(d.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
      <div class="ds-card-copy">
        <div class="ds-card-title" title="${escAttr(r.name)}">${esc(d.name)} • ${esc(d.labelShort || ('RM ' + Number(d.price).toFixed(2)))}</div>
        <div class="ds-card-badge">🔥 ${tiktokLabel} TikTok &nbsp;★ ${rating} • 0% Fee &nbsp;✅ Halal Certified</div>
      </div>
    </div>
    <button class="ds-enter-btn" type="button" data-id="${idAttr}" onclick="dsOpenShop(this.dataset.id)">Enter Shop →</button>
  </div>`;
}
function dsStreetSignHTML(r, code) {
  return `<div class="ds-signboard theme-${code} ${dsSignFontClass(r)}${dsSignLenClass(r, code)}" title="${escAttr(r.name)}"><span class="ds-signboard-name">${esc(dsSignName(r, code))}</span>${dsSignSub(code)}</div>`;
}
function renderStreetView(list) {
  const row = document.getElementById("street-view");
  if (!row) return;
  if (!list.length) { row.innerHTML = ""; return; }
  row.innerHTML = list.map((r, i) => {
    const id = dsId(r), code = dsCode(r.country);
    const dishes = dsDishes(r);
    const shopImg = `assets/shop-my-${(i % 3) + 1}.png`;
    return `<article class="shophouse theme-${code}" data-shop-id="${escAttr(id)}" aria-label="${escAttr(r.name)}" style="background-image:url('${shopImg}')">
      <div class="ds-shop-sign">${dsStreetSignHTML(r, code)}</div>
      <div class="ds-shop-cards">
        ${dsPreviewCardHTML(r, 0, dishes[0])}
      </div>
    </article>`;
  }).join("");
  dsSyncStreetNodes();
}

/* ================= Map view rendering ================= */
function dsMiniHTML(r, node) {
  const id = dsId(r), code = dsCode(r.country);
  const active = id === dsState.activeId ? " active" : "";
  const short = String(r.name || "").length > 22 ? String(r.name).slice(0, 21) + "…" : String(r.name || "");
  return `<div class="ds-mini theme-${code}${active}" data-shop-id="${escAttr(id)}" style="left:${node.x}px;top:${node.y}px" role="button" tabindex="0" aria-label="${escAttr(r.name)}" onclick="dsMiniClick(this.dataset.shopId)" onkeydown="if(event.key==='Enter'){dsMiniClick(this.dataset.shopId);}">
    <span class="ds-mini-glow" aria-hidden="true"></span>
    <span class="ds-mini-ring" aria-hidden="true"></span>
    <span class="ds-mini-art">${dsMiniSvg(code)}</span>
    <span class="ds-mini-float"><b>${esc(short)}</b><em>${esc(dsMiniBadge(r))}</em><button class="ds-mini-enter" type="button" data-id="${escAttr(id)}" onclick="event.stopPropagation();dsOpenShop(this.dataset.id)">Enter →</button></span>
  </div>`;
}
function dsMapGroundSvg(w, h, raw) {
  const pad = 300;
  const minX = Math.min.apply(null, raw.map(n => n.rx));
  const maxX = Math.max.apply(null, raw.map(n => n.rx));
  const minY = Math.min.apply(null, raw.map(n => n.ry));
  const maxY = Math.max.apply(null, raw.map(n => n.ry));
  const sx = pad - minX, sy = pad - minY;
  const rows = Math.max.apply(null, raw.map(n => n.row)) + 1;
  const cols = Math.max.apply(null, raw.map(n => n.col)) + 1;
  const slope = 135 / 190;
  const roads = [];
  const x1r = minX - pad * 2, x2r = maxX + pad * 2;
  for (let k = -2; k <= rows + 2; k++) {
    const c = 270 * (k + 0.5);
    const y1 = slope * x1r + c + sy, y2 = slope * x2r + c + sy;
    const d = `M${(x1r + sx).toFixed(1)} ${y1.toFixed(1)} L${(x2r + sx).toFixed(1)} ${y2.toFixed(1)}`;
    roads.push(`<path class="m-road-band" stroke-width="56" d="${d}"/><path class="m-road-mid" d="${d}"/>`);
  }
  for (let k = -2; k <= cols + 2; k++) {
    const c = 270 * (k + 0.5);
    const y1 = -slope * x1r + c + sy, y2 = -slope * x2r + c + sy;
    const d = `M${(x1r + sx).toFixed(1)} ${y1.toFixed(1)} L${(x2r + sx).toFixed(1)} ${y2.toFixed(1)}`;
    roads.push(`<path class="m-road-band" stroke-width="56" d="${d}"/><path class="m-road-mid" d="${d}"/>`);
  }
  const parks = [];
  const lampDots = [];
  const treeDots = [];
  raw.forEach((n, i) => {
    if (i % 3 === 0) {
      const px = n.rx + sx + 95, py = n.ry + sy + 68;
      parks.push(`<path class="m-park" d="M${px} ${py - 26} L${px + 46} ${py} L${px} ${py + 26} L${px - 46} ${py} Z"/>`);
    }
    if (i % 2 === 0) {
      const lx = n.rx + sx + 190, ly = n.ry + sy - 135;
      lampDots.push(`<circle class="m-lamp" cx="${lx}" cy="${ly}" r="4"/>`);
      treeDots.push(`<circle class="m-tree" cx="${lx + 22}" cy="${ly + 18}" r="8"/>`);
    }
  });
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">
    <rect class="m-base" width="${w}" height="${h}"/>
    ${parks.join("")}
    ${roads.join("")}
    ${lampDots.join("")}
    ${treeDots.join("")}
  </svg>`;
}
/* ================= Real animated map (OpenStreetMap tiles + photo pins) ================= */
const DS_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const DS_MAP_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';
function dsShopLatLng(r) {
  let lat = Number(r && r.lat), lng = Number(r && r.lng);
  if (!isFinite(lat) || !isFinite(lng) || (lat === 0 && lng === 0)) {
    const fb = DS_MAP_FALLBACK[r && r.country] || DS_MAP_FALLBACK.Malaysia;
    lat = fb[0]; lng = fb[1];
  }
  return [lat, lng];
}
function dsMapGroups(list) {
  const map = new Map();
  list.forEach(r => {
    const ll = dsShopLatLng(r);
    const key = ll[0].toFixed(5) + "," + ll[1].toFixed(5);
    if (!map.has(key)) map.set(key, { key, lat: ll[0], lng: ll[1], items: [], marker: null, iconId: null });
    map.get(key).items.push(r);
  });
  return Array.from(map.values());
}
function dsPinIcon(shown, group, isActive, gi) {
  const id = dsId(shown);
  const count = group.items.length;
  const short = String(shown.name || "").length > 24 ? String(shown.name).slice(0, 23) + "…" : String(shown.name || "");
  const rating = Number(shown.rating || 4.8).toFixed(1);
  const img = shown.cover_image || "";
  const delay = (-((gi * 0.45 + 0.35) % 3.2)).toFixed(2);
  const label = (dsState.time === "night" && count === 1 && (shown.featured_reels || []).length) ? `🔥 ${shown.featured_reels.length} TikTok` : `★ ${rating} • 0% Fee`;
  const html = `<div class="ds-photo-pin${isActive ? " active" : ""}" data-shop-id="${escAttr(id)}" title="${escAttr(shown.name)}" style="--pin-delay:${delay}s">
    <span class="ds-pin-ring" aria-hidden="true"></span>
    <span class="ds-pin-photo"><img src="${escAttr(img)}" alt="${escAttr(shown.name)}" loading="eager" draggable="false" onerror="this.style.visibility='hidden'" /><span class="ds-pin-star" aria-hidden="true">★</span></span>
    <span class="ds-pin-tip" aria-hidden="true"></span>
    ${count > 1 ? `<span class="ds-pin-count" aria-label="${count} shops at this location">+${count - 1}</span>` : ""}
    ${isActive ? `<span class="ds-pin-float"><b>${esc(short)}</b><em>${esc(label)}</em><button class="ds-pin-enter" type="button" data-id="${escAttr(id)}" onclick="event.stopPropagation();dsOpenShop(this.dataset.id)">Enter →</button></span>` : ""}
  </div>`;
  return L.divIcon({ className: "ds-marker-host", html, iconSize: [112, 112], iconAnchor: [56, 104] });
}
function dsInitRealMap() {
  const el = document.getElementById("dsRealMap");
  if (!el || typeof L === "undefined") return null;
  if (dsRealMap) return dsRealMap;
  dsRealMap = L.map(el, { zoomControl: false, attributionControl: true, minZoom: 3, maxZoom: 19, zoomSnap: 0.5, wheelPxPerZoomLevel: 100 });
  dsRealMap.attributionControl.setPrefix(false);
  dsTileDay = L.tileLayer(DS_TILE_URL, { maxZoom: 19, attribution: DS_MAP_ATTR });
  dsTileDay.addTo(dsRealMap);
  L.control.zoom({ position: "topright" }).addTo(dsRealMap);
  dsMarkerLayer = L.layerGroup().addTo(dsRealMap);
  /* Keep the glow above the tiles but below the photo pins and controls. */
  const glow = document.querySelector(".ds-map-glow");
  if (glow) { const mapPane = dsRealMap.getPane("overlayPane") && dsRealMap.getPane("overlayPane").parentNode; if (mapPane) mapPane.appendChild(glow); }
  return dsRealMap;
}
function dsApplyMapTheme() {
  /* Day and night use the same real map. CSS filters restyle the tiles. */
}
function dsUpdateMapActive(opts) {
  opts = opts || {};
  if (!dsRealMap) return;
  dsMarkerState.groups.forEach((g, gi) => {
    if (!g.marker) return;
    const activeItem = g.items.find(r => dsId(r) === dsState.activeId) || null;
    const iconId = activeItem ? dsId(activeItem) : "";
    if (g.iconId === iconId) return;
    g.iconId = iconId;
    const shown = activeItem || g.items[0];
    g.marker.setIcon(dsPinIcon(shown, g, !!activeItem, gi));
    g.marker.setZIndexOffset(activeItem ? 1000 : 0);
  });
  if (opts.pan) dsPanToActive(opts.smooth);
}
function dsActiveGroup() {
  return dsMarkerState.groups.find(g => g.items.some(r => dsId(r) === dsState.activeId)) || dsMarkerState.groups[0] || null;
}
function dsPanToActive(smooth) {
  const g = dsActiveGroup();
  if (!dsRealMap || !g) return;
  const zoom = Math.max(dsRealMap.getZoom(), 15.5);
  if (Math.abs(dsRealMap.getZoom() - zoom) > 0.2) dsRealMap.setView([g.lat, g.lng], zoom, { animate: smooth !== false, duration: 0.45 });
  else dsRealMap.panTo([g.lat, g.lng], { animate: smooth !== false, duration: 0.45 });
}
function dsFitMap() {
  const groups = dsMarkerState.groups;
  if (!dsRealMap || !groups.length) return;
  dsRealMap.invalidateSize();
  if (groups.length === 1) {
    dsRealMap.setView([groups[0].lat, groups[0].lng], 16.5, { animate: false });
    return;
  }
  const bounds = L.latLngBounds(groups.map(g => [g.lat, g.lng]));
  dsRealMap.fitBounds(bounds, { paddingTopLeft: [46, 128], paddingBottomRight: [46, 220], maxZoom: 17, animate: false });
}
function dsShowRealMap(initial) {
  if (!dsRealMap) return;
  dsRealMap.invalidateSize();
  dsApplyMapTheme();
  if (initial || dsState._mapShownKey !== dsMarkerState.key) {
    dsState._mapShownKey = dsMarkerState.key;
    dsFitMap();
    dsUpdateMapActive({});
  } else {
    dsPanToActive(false);
  }
}
function dsRecenterMap(smooth) {
  if (!dsRealMap || currentView !== "discover") return;
  dsRealMap.invalidateSize();
  if (smooth) dsPanToActive(true);
  else dsShowRealMap(true);
}
function renderMapView(list) {
  const map = dsInitRealMap();
  if (!map) return;
  const key = list.map(dsId).join("|");
  if (!list.length) {
    dsMarkerLayer.clearLayers();
    dsMarkerState = { groups: [], key: "empty" };
    dsState._mapShownKey = "";
    return;
  }
  dsApplyMapTheme();
  if (key === dsMarkerState.key) { dsUpdateMapActive({}); return; }
  dsMarkerLayer.clearLayers();
  const groups = dsMapGroups(list);
  groups.forEach((g, gi) => {
    const marker = L.marker([g.lat, g.lng], {
      icon: dsPinIcon(g.items[0], g, false, gi), keyboard: true, riseOnHover: true, title: g.items[0].name || "Halal shop"
    });
    marker.on("click", () => {
      const active = g.items.find(r => dsId(r) === dsState.activeId);
      if (!active) {
        const pick = g.items[0];
        activateShop(dsId(pick), { scrollStrip: true, scrollStreet: dsState.mode === "street", mapSmooth: true, behavior: "smooth" });
      } else {
        dsOpenShop(dsId(active));
      }
    });
    marker.addTo(dsMarkerLayer);
    g.marker = marker;
  });
  dsMarkerState = { groups, key };
  dsState._mapShownKey = "";
  dsUpdateMapActive({});
  if (currentView === "discover" && dsState.mode === "map") dsShowRealMap(true);
}

/* ================= Bottom signboard strip ================= */
function renderSignboardStrip(list) {
  const strip = document.getElementById("dsStrip");
  if (!strip) return;
  if (!list.length) { strip.innerHTML = ""; return; }
  strip.innerHTML = list.map(r => {
    const id = dsId(r), active = id === dsState.activeId ? " active" : "";
    const rating = Number(r.rating || 4.8).toFixed(1);
    const metaLine = `★ ${rating} • 0% Fee`;
    return `<div class="ds-strip-card${active}" data-shop-id="${escAttr(id)}" role="button" tabindex="0" onclick="dsStripClick(this.dataset.shopId)" onkeydown="if(event.key==='Enter'){dsStripClick(this.dataset.shopId);}">
      <img class="ds-strip-thumb" src="${escAttr(r.cover_image || "")}" alt="${escAttr(r.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
      <div class="ds-strip-info"><div class="ds-strip-title">${esc(r.name)}</div><div class="ds-strip-meta">${esc(metaLine)}</div></div>
      <button class="ds-strip-enter" type="button" data-id="${escAttr(id)}" onclick="event.stopPropagation();dsOpenShop(this.dataset.id)">Enter →</button>
    </div>`;
  }).join("");
}

/* ================= Sync: active shop across street, strip, map ================= */
function dsSyncStreetNodes() {
  const row = document.getElementById("street-view");
  if (!row) return;
  const nodes = Array.from(row.querySelectorAll(".shophouse"));
  const n = nodes.length;
  if (!n) return;
  let activeIdx = nodes.findIndex(el => el.dataset.shopId === dsState.activeId);
  if (activeIdx < 0) activeIdx = 0;
  nodes.forEach((el, idx) => {
    const k = idx - activeIdx;
    el.dataset.k = String(k);
    el.style.setProperty("--k", String(k));
    el.classList.toggle("active", k === 0);
    el.setAttribute("aria-hidden", k >= 0 && k <= 2 ? "false" : "true");
  });
  const stage = document.getElementById("dsStage");
  if (stage) {
    const progress = n > 1 ? activeIdx / (n - 1) : 0.5;
    stage.style.setProperty("--street-pan", ((0.5 - progress) * 6).toFixed(2) + "%");
    stage.dataset.streetIndex = String(activeIdx + 1);
    stage.dataset.streetTotal = String(n);
  }
  const prev = document.querySelector(".ds-arrow-prev");
  const next = document.querySelector(".ds-arrow-next");
  if (prev) prev.disabled = activeIdx <= 0;
  if (next) next.disabled = activeIdx >= n - 1;
}
function dsScrollStreetToActive() { dsSyncStreetNodes(); }
function dsScrollStripToActive(behavior) {
  const strip = document.getElementById("dsStrip");
  const id = dsState.activeId;
  if (!strip || !id || !strip.clientWidth) return;
  const card = Array.from(strip.children).find(el => el.dataset.shopId === id);
  if (!card) return;
  dsState._supStrip = true;
  const left = card.offsetLeft - (strip.clientWidth - card.offsetWidth) / 2;
  strip.scrollTo({ left: Math.max(0, left), behavior: behavior || "auto" });
  setTimeout(() => { dsState._supStrip = false; }, 420);
}
function dsNearestByCenter(container, selector) {
  const cards = Array.from(container.querySelectorAll(selector));
  if (!cards.length) return null;
  const cr = container.getBoundingClientRect();
  const mid = cr.left + cr.width / 2;
  let best = null, bd = Infinity;
  cards.forEach(el => {
    const r = el.getBoundingClientRect();
    const d = Math.abs((r.left + r.right) / 2 - mid);
    if (d < bd) { bd = d; best = el.dataset.shopId || null; }
  });
  return best;
}
function writeActiveShopUI(opts) {
  opts = opts || {};
  const id = dsState.activeId;
  dsSyncStreetNodes();
  document.querySelectorAll("#dsStrip .ds-strip-card").forEach(el => el.classList.toggle("active", el.dataset.shopId === id));
  updateDiscoverHeader();
  dsUpdateMapActive({ pan: !!opts.mapSmooth, smooth: true });
  if (opts.scrollStrip) dsScrollStripToActive(opts.behavior);
}
function activateShop(id, opts) {
  if (!id || !dsState.list.some(r => dsId(r) === id)) return;
  dsState.activeId = id;
  writeActiveShopUI(opts || {});
}
function dsStepShop(delta) {
  const n = dsState.list.length;
  if (!n) return;
  const idx = dsState.list.findIndex(r => dsId(r) === dsState.activeId);
  const next = idx + delta;
  if (next < 0 || next >= n) return;
  activateShop(dsId(dsState.list[next]), { scrollStrip: true, mapSmooth: true, behavior: "smooth" });
}
function dsStripClick(id) { activateShop(id, { scrollStrip: true, mapSmooth: true, behavior: "smooth" }); }
function dsMiniClick(id) {
  if (id === dsState.activeId) { dsOpenShop(id); return; }
  activateShop(id, { scrollStreet: dsState.mode === "street", scrollStrip: true, mapSmooth: true, behavior: "smooth" });
}

/* ================= Mode toggle + menu sheet + clock ================= */
function dsSetMode(mode) {
  if (mode !== "street" && mode !== "map") return;
  dsState.mode = mode;
  const stage = document.getElementById("dsStage");
  if (stage) stage.dataset.mode = mode;
  document.querySelectorAll(".ds-toggle-btn").forEach(b => b.classList.toggle("active", b.dataset.mode === mode));
  if (mode === "map") {
    requestAnimationFrame(() => {
      dsScrollStripToActive("auto");
      dsShowRealMap(false);
    });
  } else {
    dsScrollStreetToActive("auto");
  }
}
function dsToggleSheet(force) {
  const sheet = document.getElementById("dsSheet");
  if (!sheet) return;
  dsState.sheetOpen = typeof force === "boolean" ? force : !sheet.classList.contains("open");
  sheet.classList.toggle("open", dsState.sheetOpen);
}
function dsCloseSheet() { dsState.sheetOpen = false; const sheet = document.getElementById("dsSheet"); if (sheet) sheet.classList.remove("open"); }
function dsClearFilters() {
  activeFilters = new Set();
  const input = document.getElementById("searchInput");
  if (input) input.value = "";
  syncFilterChips();
  renderAll();
  showToast("Filters cleared.");
}

function dsBind() {
  if (dsState.bound) return;
  dsState.bound = true;
  const street = document.getElementById("street-view");
  const strip = document.getElementById("dsStrip");
  let cRaf = null;
  if (street) {
    let tx = 0, ty = 0, tracking = false;
    street.addEventListener("touchstart", e => {
      if (e.touches.length !== 1 || (e.target.closest && e.target.closest("button"))) { tracking = false; return; }
      tracking = true; tx = e.touches[0].clientX; ty = e.touches[0].clientY;
    }, { passive: true });
    street.addEventListener("touchend", e => {
      if (!tracking) return;
      tracking = false;
      const t = e.changedTouches[0];
      if (!t) return;
      const dx = t.clientX - tx, dy = t.clientY - ty;
      if (Math.abs(dx) > 44 && Math.abs(dx) > Math.abs(dy) * 1.35) dsStepShop(dx < 0 ? 1 : -1);
    }, { passive: true });
    street.addEventListener("touchcancel", () => { tracking = false; }, { passive: true });
  }
  if (strip) {
    strip.addEventListener("scroll", () => {
      if (dsState._supStrip) return;
      cancelAnimationFrame(cRaf);
      cRaf = requestAnimationFrame(() => {
        const id = dsNearestByCenter(strip, ".ds-strip-card");
        if (id && id !== dsState.activeId) {
          dsState.activeId = id;
          writeActiveShopUI({ scrollStreet: dsState.mode === "street", mapSmooth: true, behavior: "smooth" });
        }
      });
    }, { passive: true });
  }
  window.addEventListener("resize", () => { if (currentView === "discover") dsRecenterMap(false); });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") {
      if (dsState.insideId) dsCloseInside();
      else if (dsState.sheetOpen) dsCloseSheet();
      return;
    }
    if (currentView === "discover" && dsState.mode === "street" && !dsState.insideId && !dsState.sheetOpen) {
      const tag = (e.target && e.target.tagName) || "";
      if (/INPUT|SELECT|TEXTAREA/.test(tag)) return;
      if (e.key === "ArrowRight") { e.preventDefault(); dsStepShop(1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); dsStepShop(-1); }
    }
  });
  document.addEventListener("click", e => {
    const sheet = document.getElementById("dsSheet");
    if (dsState.sheetOpen && sheet && !sheet.contains(e.target) && !e.target.closest(".ds-menu-btn")) dsCloseSheet();
  });
}
function dsOnDiscoverShown() {
  dsBind();
  dsPreloadStreetArt();
  dsCloseSheet();
  dsApplyTheme();
  dsStartClock();
  dsSetMode(dsState.mode);
  const stage = document.getElementById("dsStage");
  if (stage) stage.dataset.mode = dsState.mode;
  document.querySelectorAll(".ds-toggle-btn").forEach(b => b.classList.toggle("active", b.dataset.mode === dsState.mode));
}

/* ================= Inside-the-Shop screen ================= */
function dsOpenShop(id) {
  const r = dsFindShop(id);
  if (!r) return;
  const sid = dsId(r);
  dsState.insideId = sid;
  dsState.insideDishes = dsDishes(r);
  if (!dsState.cart[sid]) dsState.cart[sid] = [0, 0, 0];
  if (dsState.list.some(x => dsId(x) === sid) && dsState.activeId !== sid) {
    dsState.activeId = sid;
    writeActiveShopUI({ scrollStrip: true, scrollStreet: dsState.mode === "street", mapSmooth: true, behavior: "smooth" });
  }
  const box = document.getElementById("insideShop");
  if (!box) return;
  box.innerHTML = dsInsideHTML(r);
  box.classList.add("show");
  document.body.classList.add("ds-modal-open");
  dsUpdateCartBar();
  const scroller = box.querySelector(".ds-inside-scroll");
  if (scroller) scroller.scrollTop = 0;
}
function dsCloseInside() {
  const box = document.getElementById("insideShop");
  if (box) { box.classList.remove("show"); box.innerHTML = ""; }
  dsState.insideId = null;
  document.body.classList.remove("ds-modal-open");
}
function dsInsideHTML(r) {
  const code = dsCode(r.country);
  const meta = dsMeta(r.country);
  const dishes = dsState.insideDishes;
  const rating = Number(r.rating || 4.8).toFixed(1);
  const reviews = Number(r.reviews_count || 0);
  const reels = Array.isArray(r.featured_reels) ? r.featured_reels.slice(0, 4) : [];
  const reelCards = [];
  reels.forEach(reel => {
    const vid = tiktokVideoId(reel.tiktok_url || "");
    const ttUrl = reel.tiktok_url || `https://www.tiktok.com/search?q=${encodeURIComponent((reel.dish_name || r.name) + " review")}`;
    reelCards.push(`<div class="ds-ireel">
      <img src="${escAttr(reel.thumbnail_url || r.cover_image || "")}" alt="${escAttr(reel.dish_name || r.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
      ${vid ? `<button class="ds-ireel-play" type="button" data-vid="${escAttr(vid)}" onclick="dsPlayReel(this)" title="Play TikTok video">▶</button>` : `<a class="ds-ireel-play" href="${escAttr(ttUrl)}" target="_blank" rel="noopener" title="Find on TikTok">▶</a>`}
      <div class="ds-ireel-grad"><b>${esc(reel.creator || "LamanNiaga pick")}</b><span>${esc(reel.dish_name || r.name)}${reel.dish_price ? " • " + esc(reel.dish_price) : ""}</span></div>
    </div>`);
  });
  for (let i = reels.length; i < 2 && i < dishes.length; i++) {
    const d = dishes[i];
    reelCards.push(`<div class="ds-ireel">
      <img src="${escAttr(d.image)}" alt="${escAttr(d.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
      <div class="ds-ireel-grad"><b>Halal pick</b><span>${esc(d.name)} • ${esc(d.labelShort)}</span></div>
    </div>`);
  }
  reelCards.push(`<button class="ds-ireel-submit" type="button" onclick="dsCloseInside();openTikTokModal();"><span>＋</span>Submit a TikTok Review</button>`);

  const dishRows = dishes.map((d, i) => `<div class="ds-dish">
    <img src="${escAttr(d.image)}" alt="${escAttr(d.name)}" loading="lazy" onerror="this.style.visibility='hidden'" />
    <div class="ds-dish-main">
      <b>${esc(d.name)} — ${esc(d.labelLong)}</b>
      <span>${esc(d.note)} • 0% Commission</span>
      <div class="ds-dish-ctl"><button type="button" aria-label="Fewer" onclick="dsQty(${i},-1)">−</button><span id="dsQty${i}">0</span><button type="button" aria-label="More" onclick="dsQty(${i},1)">+</button></div>
    </div>
    <div class="ds-dish-side"><button class="ds-order-btn" type="button" onclick="dsOrderDish(${i})">Order Direct</button></div>
  </div>`).join("");

  const city = r.village || r.city || r.country || "";
  return `<article class="ds-inside theme-${code}" role="dialog" aria-modal="true" aria-label="${escAttr(r.name)}">
    <header class="ds-inside-top">
      <button class="ds-inside-backbtn" type="button" onclick="dsCloseInside()">← Back to ${dsState.mode === "map" ? "Map" : "Street"}</button>
      <span class="ds-inside-loc">${meta.flag} ${esc(city)}</span>
      <button class="ds-inside-share" type="button" onclick="dsShareShop()">Share ↗</button>
    </header>
    <div class="ds-inside-scroll">
      <div class="ds-hang-sign">
        <div class="ds-hang-board"><h2 class="${dsSignFontClass(r)}">${esc(r.name)}</h2></div>
        <span class="ds-open-pill">${dsOpenLabel(r).toUpperCase()} • ${esc(r.hours || "Hours not listed")}</span>
      </div>
      <div class="ds-inside-rating">★ ${esc(rating)} (${esc(reviews)} reviews) • Halal Certified • 0% Commission</div>
      <section class="ds-inside-sec">
        <h3>🎵 Viral TikTok Reviews</h3>
        <div class="ds-inside-reels">${reelCards.join("")}</div>
      </section>
      <section class="ds-inside-sec">
        <h3>🍽️ Chef's Recommended Dishes</h3>
        <div class="ds-dish-list">${dishRows}</div>
      </section>
      <div class="ds-inside-note">${esc(meta.style.replace(/&amp;/g, "&"))} • Order direct from this shop. LamanNiaga takes 0% commission.</div>
    </div>
    <footer class="ds-group-bar">
      <div class="ds-cart-sum"><span class="ds-cart-ico">🛒</span><span><b id="dsCartCount">0 Items</b><small id="dsCartTotal">RM 0.00</small></span></div>
      <button class="ds-group-btn" type="button" onclick="dsGroupOrder()">Jom Order Sekali (Group Order) →</button>
    </footer>
  </article>`;
}
function dsPlayReel(btn) {
  const vid = btn.getAttribute("data-vid");
  const card = btn.closest(".ds-ireel");
  if (!vid || !card) return;
  if (card.querySelector("iframe")) return;
  const img = card.querySelector("img");
  if (img) img.style.visibility = "hidden";
  btn.style.display = "none";
  const grad = card.querySelector(".ds-ireel-grad");
  if (grad) grad.style.display = "none";
  const frame = document.createElement("iframe");
  frame.src = tiktokPlayerUrl(vid, true);
  frame.allow = "autoplay; encrypted-media; fullscreen; picture-in-picture";
  frame.setAttribute("allowfullscreen", "");
  frame.title = "TikTok video";
  card.appendChild(frame);
}
function dsCartQty(r) {
  const sid = dsId(r);
  if (!dsState.cart[sid]) dsState.cart[sid] = [0, 0, 0];
  return dsState.cart[sid];
}
function dsQty(idx, delta) {
  const r = dsFindShop(dsState.insideId);
  if (!r) return;
  const q = dsCartQty(r);
  const dishes = dsState.insideDishes;
  const max = dishes.length;
  for (let i = 0; i < max; i++) if (typeof q[i] !== "number") q[i] = 0;
  q[idx] = Math.max(0, Math.min(99, (q[idx] || 0) + delta));
  const el = document.getElementById("dsQty" + idx);
  if (el) el.textContent = String(q[idx]);
  dsUpdateCartBar();
}
function dsCartTotals(r) {
  const q = dsCartQty(r);
  let count = 0, total = 0;
  dsState.insideDishes.forEach((d, i) => { const n = q[i] || 0; count += n; total += n * d.price; });
  return { count, total };
}
function dsUpdateCartBar() {
  const r = dsFindShop(dsState.insideId);
  if (!r) return;
  const t = dsCartTotals(r);
  const cEl = document.getElementById("dsCartCount"), tEl = document.getElementById("dsCartTotal");
  if (cEl) cEl.textContent = `${t.count} ${t.count === 1 ? "Item" : "Items"}`;
  if (tEl) tEl.textContent = `RM ${t.total.toFixed(2)}`;
}
function dsOrderLines(r) {
  const q = dsCartQty(r);
  const lines = [];
  dsState.insideDishes.forEach((d, i) => {
    const n = q[i] || 0;
    if (n > 0) lines.push(`• ${n}× ${d.name} — RM ${(d.price * n).toFixed(2)}`);
  });
  return lines;
}
function dsJoinUrl(base, qs) {
  if (!base) return "";
  return base + (base.indexOf("?") === -1 ? "?" : "&") + qs;
}
function dsOrderDish(idx) {
  const r = dsFindShop(dsState.insideId);
  if (!r) return;
  const q = dsCartQty(r);
  if (!q[idx]) { dsQty(idx, 1); }
  const d = dsState.insideDishes[idx];
  const qty = dsCartQty(r)[idx] || 1;
  const t = dsCartTotals(r);
  const msg = `Hi ${r.name}, I want to order via LamanNiaga.io (0% commission):\n\n${dsOrderLines(r).join("\n")}\n\nTotal: RM ${t.total.toFixed(2)}`;
  if (r.is_active_client && r.storefront_url) {
    window.location.href = dsJoinUrl(r.storefront_url, `dish=${encodeURIComponent(d.name)}&qty=${qty}`);
    return;
  }
  if (r.whatsapp) {
    window.open(`https://wa.me/${encodeURIComponent(r.whatsapp)}?text=${encodeURIComponent(msg)}`, "_blank", "noopener");
    return;
  }
  const gmaps = r.google_maps_url || `https://www.google.com/maps?q=${r.lat},${r.lng}`;
  window.open(gmaps, "_blank", "noopener");
}
function dsCopyText(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(text).catch(() => {}); return true; }
  } catch (e) {}
  try {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
    return true;
  } catch (e) { return false; }
}
function dsGroupOrder() {
  const r = dsFindShop(dsState.insideId);
  if (!r) return;
  const t = dsCartTotals(r);
  if (!t.count) { showToast("Add a dish first to start a group order."); return; }
  const lines = dsOrderLines(r);
  const msg = `Jom Order Sekali (Group Order) via LamanNiaga.io — 0% commission\nShop: ${r.name}\n\n${lines.join("\n")}\n\nTotal: RM ${t.total.toFixed(2)}\n\nPlease confirm my order. Thank you!`;
  if (r.whatsapp) {
    window.open(`https://wa.me/${encodeURIComponent(r.whatsapp)}?text=${encodeURIComponent(msg)}`, "_blank", "noopener");
    return;
  }
  if (r.is_active_client && r.storefront_url) {
    window.location.href = dsJoinUrl(r.storefront_url, `group_order=1&items=${encodeURIComponent(lines.join(" | "))}`);
    return;
  }
  dsCopyText(msg);
  showToast("Group order copied. Send it to the shop to confirm.");
}
function dsShareShop() {
  const r = dsFindShop(dsState.insideId);
  if (!r) return;
  const url = location.origin + location.pathname + "#discover";
  const text = `${r.name} on LamanNiaga.io — ${dsAreaLabel()}`;
  if (navigator.share) {
    navigator.share({ title: r.name, text, url }).catch(() => {});
    return;
  }
  dsCopyText(`${text} — ${url}`);
  showToast("Shop link copied.");
}
