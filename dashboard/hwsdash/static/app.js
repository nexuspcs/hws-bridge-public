/* The page. No build step, no dependencies, and nothing in it can change anything on the heater. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const SVGNS = "http://www.w3.org/2000/svg";
// Every time on the page is in the heater's time zone (TZ in .env), wherever the viewer is.
const ZONE = document.documentElement.dataset.tz;
const KNOWN = new Set(["tank_top", "tank_bottom", "setpoint", "outside_air", "power", "compressor", "booster", "mode", "fault", "heater_timer_1", "heater_timer_2"]);

const S = {
  entities: {},      // name in the firmware -> reading
  link: { connected: false },
  demo: false,
  history: null,
  showAir: false,
};
try { S.showAir = localStorage.getItem("hws-air") === "1"; } catch (e) { /* private window: default */ }

/* ------------------------------------------------------------ helpers */
function el(tag, attrs = {}, text) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else n.setAttribute(k, v);
  }
  if (text !== undefined) n.textContent = text;
  return n;
}
function svg(tag, attrs = {}, text) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text !== undefined) n.textContent = text;
  return n;
}
const num = (v) => typeof v === "number" && isFinite(v);

function fmtNum(v, dec = 1) {
  if (!num(v)) return "–";
  return v.toLocaleString("en-AU", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}
function fmtEntity(e) {
  if (!e || e.state === null || e.state === undefined) return "–";
  if (e.kind === "binary_sensor") return e.state ? "On" : "Off";
  if (num(e.state)) {
    if (e.id === "uptime") return fmtDuration(e.state);
    const dec = e.decimals ?? (Number.isInteger(e.state) ? 0 : 1);
    return fmtNum(e.state, dec) + (e.unit ? " " + e.unit : "");
  }
  return String(e.state);
}
function fmtDuration(s) {
  s = Math.max(0, Math.floor(s));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d} d ${h} h`;
  if (h) return `${h} h ${m} min`;
  if (m) return `${m} min`;
  return `${s} s`;
}
function fmtClock(ts) {
  return new Date(ts * 1000).toLocaleTimeString("en-AU", { timeZone: ZONE, hour: "numeric", minute: "2-digit" });
}
const _parts = new Intl.DateTimeFormat("en-AU", {
  timeZone: ZONE, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit",
});
// What the clock on the wall says at a unix time in seconds.
function parts(ts) {
  const o = {};
  for (const p of _parts.formatToParts(new Date(ts * 1000))) o[p.type] = p.value;
  return { y: +o.year, mo: +o.month, d: +o.day, h: +o.hour % 24, mi: +o.minute };
}
function dayKey(ts) { const p = parts(ts); return `${p.y}-${p.mo}-${p.d}`; }
function zoneName() {                                 // "Sydney time (AEDT)"
  const p = new Intl.DateTimeFormat("en-AU", { timeZone: ZONE, timeZoneName: "short" }).formatToParts(new Date());
  const short = (p.find((x) => x.type === "timeZoneName") || {}).value;
  return `${ZONE.split("/").pop().replaceAll("_", " ")} time${short ? ` (${short})` : ""}`;
}
function fmtAgo(ts) {
  if (!ts) return "";
  const s = Date.now() / 1000 - ts;
  if (s < 15) return "just now";
  if (s < 90) return `${Math.round(s)} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  return `at ${fmtClock(ts)}`;
}
// Since when: "2:52 pm" today, then the day too. Short, for the pill at the top: just the day.
function fmtSince(ts, short = false) {
  const now = Date.now() / 1000, day = dayKey(ts);
  if (day === dayKey(now)) return fmtClock(ts);
  const name = day === dayKey(now - 86400) ? "yesterday"
    : new Date(ts * 1000).toLocaleDateString("en-AU", { timeZone: ZONE, weekday: "short", day: "numeric", month: "short" }).replace(",", "");
  return short ? name : `${name}, ${fmtClock(ts)}`;
}
/* ------------------------------------------------------------ socket */
// The dashboard says something at least every 10 seconds. Nothing for QUIET, and the line is dead, even if the browser hasn't
// noticed: the phone was asleep, or went from Wi-Fi to 5G. Without this the page could go on showing old readings as live.
const QUIET = 25000;
let ws, wsDelay = 1000, wsAgain, heard = 0;
function connect() {
  clearTimeout(wsAgain);
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const line = ws = new WebSocket(`${proto}://${location.host}/ws`);
  heard = Date.now();
  line.onopen = () => { wsDelay = 1000; };
  line.onmessage = (ev) => { heard = Date.now(); handle(JSON.parse(ev.data)); };
  line.onclose = (ev) => {
    if (line !== ws) return;  // a dead one we've already replaced
    if (ev.code === 4401) { location.href = "/login"; return; }
    lostDashboard();
    wsAgain = setTimeout(connect, wsDelay);
    wsDelay = Math.min(wsDelay * 2, 15000);
  };
}
function lostDashboard() {
  S.link = { ...S.link, connected: false, dashboardDown: true };
  renderLink();
}
function checkLine(quiet = QUIET) {
  if (!ws || ws.readyState === WebSocket.CLOSED || Date.now() - heard < quiet) return;
  const dead = ws;
  lostDashboard();
  connect();
  dead.close();
}
setInterval(checkLine, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkLine(12000); });

function handle(msg) {
  if (msg.type === "snapshot") {
    S.demo = msg.demo; S.link = msg.link;
    document.querySelectorAll("[data-signout]").forEach((f) => (f.hidden = !msg.auth));
    S.entities = Object.fromEntries(msg.entities.map((e) => [e.id, e]));
    renderAll();
    loadHistory();
    const t = S.entities.tank_top, age = t && num(t.state) && t.updated ? Date.now() - t.updated * 1000 : -1;
    if (age >= 0 && age < 10000) synced(age);          // so the wheel is there from the start, and as far round as it should be
  } else if (msg.type === "state") {
    const e = S.entities[msg.id];
    if (!e) return;
    e.state = msg.state; e.updated = S.link.last_seen = msg.ts;
    if (e.id === "tank_top") synced();
    renderSoon();
  } else if (msg.type === "link") {
    S.link = msg.link;
    renderAll();
  }
}

let raf = 0;
function renderSoon() {
  if (raf) return;
  raf = requestAnimationFrame(() => { raf = 0; renderAll(); });
}

/* ------------------------------------------------------------ render */
function renderAll() {
  renderLink();
  renderBanner();
  renderTank();
  renderNow();
  renderTimers();
  renderBoard();
  renderOther();
}

function renderLink() {
  const pill = $("#link-pill"), txt = $("#link-text");
  const L = S.link;
  renderSync();
  if (L.dashboardDown) { pill.dataset.state = "offline"; txt.textContent = "Dashboard reconnecting…"; }
  else if (S.demo) { pill.dataset.state = "demo"; txt.textContent = "Made-up data"; }
  else if (L.connected) { pill.dataset.state = "live"; txt.textContent = "Live"; }
  else { pill.dataset.state = "offline"; txt.textContent = L.since ? `Offline since ${fmtSince(L.since, true)}` : "Board offline"; }
}

/* The little wheel by "Live". The board sends its readings every 10 seconds: the wheel fills up at an even pace, and starts
   again when the tank's reading is in. It waits, full, for one that's late. */
let syncTurn = null, syncAt = 0, syncGaps = [];
function synced(age = 0) {                             // age: how many ms ago that reading came in
  const now = performance.now() - age, gap = now - syncAt;
  if (syncAt && gap > 2000 && gap < 30000) syncGaps = [...syncGaps, gap].slice(-3);
  syncAt = now;
  const usual = syncGaps.length === 3 ? [...syncGaps].sort((a, b) => a - b)[1] : 10000;  // the demo sends every 5
  if (syncTurn) syncTurn.cancel();
  syncTurn = matchMedia("(prefers-reduced-motion: reduce)").matches ? null
    : $("#sync-fill").animate([{ strokeDashoffset: 20.42 }, { strokeDashoffset: 0 }], { duration: Math.round(usual / 1000) * 1000, fill: "forwards" });
  if (syncTurn) syncTurn.currentTime = age;
  renderSync();
}
function renderSync() {
  $("#sync").hidden = !(syncAt && (S.demo || S.link.connected));
}

function renderBanner() {
  const b = $("#banner"), top = S.entities.tank_top;
  let kind = "", text = null;
  if (S.demo) {
    kind = "warn";
    text = ["Made-up data. ", "Set HWS_DEMO=0 in .env to see the real heater."];
  } else if (!S.link.connected && !S.link.dashboardDown) {
    kind = "bad";
    text = ["No live readings right now. ", "The board at the heater isn't answering."
      + (top && num(top.state) && top.updated ? ` These numbers are from ${fmtSince(top.updated)}.` : "")];
  } else if (S.link.connected && !(top && num(top.state))) {
    const bus = S.entities.heater_bus;
    text = ["Waiting for the heater. ", `The board is here, but it hasn't heard a temperature yet.${bus && bus.state ? ` It says: ${bus.state}.` : ""}`];
  }
  b.hidden = !text;
  if (!text) return;
  b.dataset.kind = kind;
  b.replaceChildren(el("strong", {}, text[0]), document.createTextNode(text[1]));
}

function setReadout(node, e) {
  node.replaceChildren();
  if (!e || !num(e.state)) { node.textContent = "–"; return; }
  node.append(document.createTextNode(fmtNum(e.state, 1)), el("span", { class: "unit" }, "°C"));
}

const ICONS = {
  on: '<circle cx="7" cy="7" r="5" fill="currentColor"/>',
  off: '<circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" stroke-width="1.5"/>',
  warn: '<path d="M7 1.5 13 12.5H1z" fill="currentColor"/>',
};
function statusItem(tone, icon, label) {
  const li = el("li");
  li.dataset.tone = tone;
  const ic = svg("svg", { class: "icon", viewBox: "0 0 14 14", "aria-hidden": "true" });
  ic.innerHTML = ICONS[icon]; // static markup only, never data
  li.append(ic, document.createTextNode(label));
  return li;
}

/* The water's colour, by its temperature: the page's blue for cold, its orange for hot, and brighter shades of both on the way, with
   no white and no purple between them. They change over between 47.5 and 48: the sensors read in half degrees, so a tank that's
   the same all over is blue or orange, never a mix. blend() makes it smooth down the tank. Worked out in OKLab, where equal steps
   look equal. */
const _lin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const _gam = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
function toLab([r, g, b]) {
  [r, g, b] = [r, g, b].map((c) => _lin(c / 255));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
    s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
}
function toRgb([L, a, b]) {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s].map((c) => Math.round(255 * Math.min(1, Math.max(0, _gam(Math.max(0, c))))));
}
const darkMode = matchMedia("(prefers-color-scheme: dark)");
let waterScale = null;
darkMode.addEventListener("change", () => { waterScale = null; renderTank(); });
function makeWaterScale() {
  const css = getComputedStyle(document.documentElement);
  const rgb = (name) => { const h = css.getPropertyValue(name).trim(); return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)); };
  const paper = rgb("--surface"), soft = (c) => toLab(c.map((v, i) => v * 0.42 + paper[i] * 0.58));   // the two ends: as strong as they always were
  const blue = soft(rgb("--series-bottom")), orange = soft(rgb("--series-top"));
  const shade = (c, light, colour) => [light, c[1] * colour, c[2] * colour];
  return darkMode.matches
    ? [[20, blue], [34, shade(blue, 0.53, 1.45)], [47.5, shade(blue, 0.61, 1.65)], [47.75, [0.56, 0.015, 0.01]], [48, shade(orange, 0.52, 1.15)], [51, shade(orange, 0.56, 1.35)],
      [57, shade(orange, 0.64, 1.75)], [60, shade(orange, 0.56, 1.4)], [63, orange]]
    : [[20, blue], [34, shade(blue, 0.76, 1.5)], [47.5, shade(blue, 0.69, 1.95)], [47.75, [0.70, 0.015, 0.01]], [48, shade(orange, 0.69, 1.7)], [51, shade(orange, 0.72, 1.75)],
      [57, shade(orange, 0.77, 1.7)], [60, shade(orange, 0.82, 1.3)], [63, orange]];
}
function waterLab(t) {
  const scale = (waterScale ??= makeWaterScale());
  t = Math.min(63, Math.max(20, t));
  const i = Math.max(1, scale.findIndex(([at]) => at >= t)), [a, from] = scale[i - 1], [b, to] = scale[i], k = (t - a) / (b - a);
  return from.map((v, j) => v + (to[j] - v) * k);
}
const labColour = (c) => `rgb(${toRgb(c).join(" ")})`, waterColour = (t) => labColour(waterLab(t));
/* Each height runs into the ones beside it, 14 stops (49 of the tank's 196) each way, so orange turns into blue slowly wherever they
   meet. A plain mix of the two is purple: so each side keeps its own hue until it has faded out. */
const BLEND = 14, blendBy = Array.from({ length: 2 * BLEND + 1 }, (_, i) => 1 + Math.cos((Math.PI * (i - BLEND)) / (BLEND + 1)));
function blend(temps) {
  const labs = temps.map(waterLab), all = blendBy.reduce((x, y) => x + y), [, oa, ob] = waterLab(63), [, ba, bb] = waterLab(20);
  return temps.map((_, i) => {
    const c = [0, 0, 0];
    blendBy.forEach((w, j) => labs[Math.min(labs.length - 1, Math.max(0, i + j - BLEND))].forEach((v, n) => { c[n] += (v * w) / all; }));
    c[1] = Math.min(c[1], 0.003 + c[2] * (c[2] < 0 ? ba / bb : oa / ob));
    return labColour(c);
  });
}
// A stop every 3.5 down the tank, and then on below it: what comes down ahead of the water when the page opens.
// Only two sensors: between them it's worked out, evenly. Above the top one and below the bottom one: as warm as the nearest.
const waterStops = Array.from({ length: 57 }, (_, i) => svg("stop", { offset: i / 56 })), frontStops = Array.from({ length: 47 }, (_, i) => svg("stop", { offset: i / 46 }));
$("#water").replaceChildren(...waterStops);
$("#front").replaceChildren(...frontStops);
function renderWater(top, bottom) {
  const a = top && num(top.state) ? top.state : bottom && num(bottom.state) ? bottom.state : 48;
  const b = bottom && num(bottom.state) ? bottom.state : a;
  const temps = waterStops.map((_, i) => a + (b - a) * Math.min(1, Math.max(0, (i - 8) / 40)));
  const ahead = frontStops.slice(1).map((_, i) => b + Math.min(0, 20 - b) * Math.min(1, Math.max(0, (i - BLEND) / 18)));
  const colours = blend([...temps, ...ahead]);
  [...waterStops, ...frontStops.slice(1)].forEach((s, i) => { s.style.stopColor = colours[i]; });
  frontStops[0].style.stopColor = colours[56];
  // the first reading: the colours are there at once, above the tank, and then they come down
  const tank = $("#tank");
  if (tank.classList.contains("filled") || !(top && num(top.state))) return;
  getComputedStyle(waterStops[0]).stopColor;
  $("#tank-water").getBoundingClientRect();
  tank.classList.add("filled");
}

function renderTank() {
  const E = S.entities, top = E.tank_top, bottom = E.tank_bottom, air = E.outside_air, fault = E.fault;
  const off = E.power && E.power.state === false, tank = $("#tank"), list = $("#status-list");
  setReadout($("#v-top"), top);
  setReadout($("#v-bottom"), bottom);
  $("#r-air").hidden = $("#air-line").hidden = !air;
  setReadout($("#v-air"), air);
  setReadout($("#air-line strong"), air);
  tank.classList.toggle("empty", !(top && num(top.state)));
  tank.classList.toggle("running", !!(E.compressor && E.compressor.state && !off));
  tank.classList.toggle("boosting", !!(E.booster && E.booster.state));
  renderWater(top, bottom);
  list.replaceChildren();
  if (off) list.append(statusItem("idle", "off", "Heater off"));
  if (E.compressor && E.compressor.state !== null) list.append(E.compressor.state ? statusItem("good", "on", "Heat pump running") : statusItem("idle", "off", "Heat pump idle"));
  if (E.booster && E.booster.state) list.append(statusItem("warn", "on", "Booster on"));
  if (fault && fault.state && fault.state !== "None") list.append(statusItem("bad", "warn", `Fault: ${fault.state}`));
  const heard = Math.max(top?.updated || 0, bottom?.updated || 0);
  $("#updated").textContent = heard ? `Updated ${fmtAgo(heard)}` : "";
}

function renderNow() {
  const E = S.entities;
  for (const id of ["power", "setpoint", "compressor", "booster", "mode"]) {
    const e = E[id];
    $(`#n-${id}`).textContent = e && num(e.state) ? `${fmtNum(e.state, e.state % 1 ? 1 : 0)} °C` : fmtEntity(e) || "–";
  }
  const is = (id, state) => E[id] && E[id].state === state;
  $("#h-power").textContent = is("power", false) ? "No heating until it's switched on again" : "";
  $("#h-compressor").textContent = is("compressor", false) && is("power", true) ? "Starts by itself when the water has cooled down enough" : "";
  $("#h-booster").textContent = is("booster", true) ? "Heating with the element" : "";
}

/* ------------------------------------------------------------ the heater's own timers */
function renderTimers() {
  const list = $("#timer-list"), timers = [1, 2].map((n) => [n, S.entities[`heater_timer_${n}`]]).filter(([, e]) => e);
  list.replaceChildren(...timers.map(([n, e]) => {
    const m = /^(\d\d:\d\d) to (\d\d:\d\d), (.+)$/.exec(e.state || ""), li = el("li", m && m[3] === "off" ? { class: "off" } : {}), line = el("div");
    line.append(el("span", { class: "timer-time" }, m ? `${m[1]} to ${m[2]}` : "–"), el("span", { class: "timer-what" }, `Timer ${n}`));
    li.append(line, el("div", { class: "timer-meta" }, !m ? "Not heard from the heater yet"
      : { on: `Turns the heater on at ${m[1]} and off at ${m[2]}`, off: "Switched off" }[m[3]] || `The heater ${m[3]}`));
    return li;
  }));
  // Never just leave them out: no timers here looks like no timers in the heater.
  const offline = !S.demo && !S.link.connected;
  $("#timer-hint").textContent = offline && !timers.length ? "They can't be seen right now. Whatever is set in the heater keeps running there."
    : offline ? `From ${fmtSince(S.link.last_seen)}. The heater runs them by itself all the same.`
    : "The heater runs these itself, every day, by its own clock.";
  $("#foot-tz").textContent = `Times are in ${zoneName()}.`;
}

/* ------------------------------------------------------------ the board */
function strength(dbm) {
  return dbm >= -60 ? "strong" : dbm >= -70 ? "good" : dbm >= -78 ? "fair" : "weak";
}
function renderBoard() {
  const dl = $("#board"), L = S.link, E = S.entities, live = S.demo || L.connected;
  const add = (k, v) => dl.append(el("dt", {}, k), el("dd", {}, v));
  const now = (e) => (live ? fmtEntity(e) : "–");      // old news once the board has gone quiet
  dl.replaceChildren();
  add("Connection", S.demo ? "Made up" : L.connected ? `Live since ${fmtSince(L.since)}` : "Offline");
  if (!live && !L.dashboardDown && L.error) add("Reason", L.error);
  if (E.wifi_signal) add("Wi-Fi signal", live && num(E.wifi_signal.state) ? `${fmtNum(E.wifi_signal.state, 0)} dBm, ${strength(E.wifi_signal.state)}` : "–");
  if (E.uptime) add("Up for", now(E.uptime));
  if (L.version) add("ESPHome", L.version);
  if (L.last_seen) add("Last message", fmtAgo(L.last_seen));
  for (const e of Object.values(E)) {                  // and whatever else the firmware says about itself, like "Heater bus"
    if (e.diagnostic && !["wifi_signal", "uptime", "esphome_version"].includes(e.id)) add(e.name, now(e));
  }
}

function renderOther() {
  const others = Object.values(S.entities).filter((e) => !KNOWN.has(e.id) && !e.diagnostic).sort((a, b) => a.name.localeCompare(b.name));
  $("#other-wrap").hidden = !others.length;
  $("#other").replaceChildren(...others.flatMap((e) => [el("dt", {}, e.name), el("dd", {}, fmtEntity(e))]));
}

/* ------------------------------------------------------------ history */
const HOUR = 3600, DAY = 86400, SHORTEST = 600;       // seconds
const SPANS = { "1h": HOUR, "6h": 6 * HOUR, "24h": DAY, "7d": 7 * DAY, "30d": 30 * DAY, "90d": 90 * DAY, "1y": 365 * DAY };
// What the chart shows. end null: up to now, and it moves along. A reload every minute changes nothing here.
const V = { range: "24h", span: DAY, end: null };
const clock = () => Date.now() / 1000;
const view = () => { const end = V.end ?? clock(); return [end - V.span, end]; };
function earliest(span) {
  const first = S.history && S.history.first, now = clock();
  return Math.min(first ?? now, now - span);
}
function setView(start, end) {
  const now = clock(), span = Math.min(SPANS["1y"], Math.max(SHORTEST, end - start));
  end = (start + end) / 2 + span / 2;
  end = Math.max(end, earliest(span) + span);
  V.span = span;
  V.end = end >= now - span * 0.003 ? null : end;
}
function zoomAt(factor, t) {                           // t stays where it is on the chart
  const [a, b] = view(), span = Math.min(SPANS["1y"], Math.max(SHORTEST, V.span * factor)), share = (t - a) / (b - a);
  setView(t - share * span, t + (1 - share) * span);
}

let histTimer, loads = 0, yLock = null;                // yLock: the scale holds still while fingers are moving the chart
async function loadHistory() {
  clearTimeout(histTimer);
  const turn = ++loads, [start, end] = view();
  histTimer = setTimeout(loadHistory, 60000);
  $("#chart").classList.add("loading");
  try {
    const r = await fetch(`/api/history?start=${Math.floor(start)}&end=${Math.floor(end)}`);
    if (r.status === 401) { location.href = "/login"; return; }
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const got = await r.json();
    if (turn !== loads) return;                        // moved on since: a newer one is on its way
    S.history = got;
    yLock = null;
    drawChart();
    renderTable();
    if (V.end !== null) clearTimeout(histTimer);       // the past doesn't change
  } catch (e) {
    /* keep the previous frame */
  } finally {
    if (turn === loads) $("#chart").classList.remove("loading");
  }
}
function loadSoon() { loads++; clearTimeout(histTimer); histTimer = setTimeout(loadHistory, 200); }
function moved() { drawSoon(); loadSoon(); }

const SERIES = [
  // fixed order: bottom = categorical slot 1, top = slot 2
  { role: "tank_bottom", name: "Tank bottom", short: "Bottom", cls: "s-bottom", cssVar: "--series-bottom" },
  { role: "tank_top", name: "Tank top", short: "Top", cls: "s-top", cssVar: "--series-top" },
  // off until asked for: it stretches the scale, which flattens the tank's lines
  { role: "outside_air", name: "Outside air", short: "Air", cls: "s-air", cssVar: "--series-air", only: () => S.showAir },
];

function niceStep(span, target) {
  const raw = span / target;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 2.5, 5, 10]) if (raw <= m * p) return m * p;
  return 10 * p;
}

const inWords = (ts, opts) => new Date(ts * 1000).toLocaleString("en-AU", { timeZone: ZONE, ...opts });
const fmtDay = (ts) => inWords(ts, { weekday: "short", day: "numeric", month: "short" }).replace(",", "");
// Ticks on the clock on the wall, at least `least` seconds apart. Days are found one by one, so daylight saving changes
// land correctly (one day is 23 or 25 hours long).
function timeTicks(start, end, least) {
  const ticks = [];
  const hours = [1, 2, 3, 6, 12].find((h) => h * HOUR >= least);
  const mins = [1, 2, 5, 10, 15, 30].find((m) => m * 60 >= least);
  if (mins || hours) {
    const step = mins ? mins * 60 : HOUR;
    for (let t = Math.ceil(start / step) * step; t <= end; t += step) {
      const p = parts(t);
      if (!mins && p.h % hours) continue;
      ticks.push([t, p.h === 0 && p.mi === 0 ? inWords(t, { weekday: "short", day: "numeric" }).replace(",", "")
        : inWords(t, p.mi ? { hour: "numeric", minute: "2-digit" } : { hour: "numeric" })]);
    }
    return ticks;
  }
  const days = [1, 2, 5, 7, 14].find((d) => d * DAY >= least), months = [1, 2, 3, 6].find((m) => m * 30 * DAY >= least) || 12;
  const midnight = (t) => { const p = parts(t); return t - p.h * HOUR - p.mi * 60 - (t % 60); };
  for (let t = midnight(Math.floor(start) + 30 * HOUR); t <= end; t = midnight(t + 30 * HOUR)) {
    const p = parts(t);
    if (days ? (Date.UTC(p.y, p.mo - 1, p.d) / 864e5) % days : p.d !== 1 || (p.mo - 1) % months) continue;
    ticks.push([t, !days ? inWords(t, { month: "short" }) : days === 1 && end - start <= 8 * DAY ? inWords(t, { weekday: "short", day: "numeric" }).replace(",", "")
      : inWords(t, { day: "numeric", month: "short" })]);
  }
  return ticks;
}

/* What's in S.history. A short time: every saved reading, each standing until the next (bucket 0). Longer: averages, one for each
   slot. A time in H.times without a value is one when the board was offline. */
function seriesPoints(role) {
  return (S.history && S.history.series && S.history.series[role]) || [];
}
function reader() {
  const H = S.history, at = new Map(H.times.map((t, i) => [t, i])), maps = {};
  const stop = (t) => H.times[at.get(t) + 1] ?? H.end;
  const map = (role) => (maps[role] ??= new Map(seriesPoints(role)));
  return {
    at, stop,
    middle: (t) => (H.bucket ? (t + stop(t)) / 2 : t),  // where a slot's average is drawn
    value(role, t) {
      const v = map(role).get(t);
      if (v !== undefined || H.bucket) return v;
      const held = ((H.held && H.held[role]) || []).find(([a, b]) => a <= t && t < b);
      return held && held[2];
    },
  };
}
// When a row is from: a moment, or a slot.
function fmtSlot(t, stop) {
  const size = S.history.bucket;
  if (!size) return `${fmtDay(t)}, ${inWords(t, { hour: "numeric", minute: "2-digit", second: "2-digit" })}`;
  if (size < HOUR) return `${fmtDay(t)}, ${fmtClock(t)}`;
  if (size >= DAY) return `${fmtDay(t)}, the day's average`;
  return `${fmtDay(t)}, ${inWords(t, { hour: "numeric" })} to ${inWords(stop, { hour: "numeric" })}`;
}
// Part of a slot on is never rounded to "Off" or "On".
function onShare(v) { return v >= 1 ? "On" : v <= 0 ? "Off" : `${Math.min(99, Math.max(1, Math.round(v * 100)))}% on`; }

function renderWhen() {
  const [a, b] = view(), phone = HWSView.phone();
  let from, to;
  const long = V.span > 8 * DAY;
  if (long) {
    const year = parts(a).y !== parts(b).y && V.span > 200 * DAY ? { year: "numeric" } : {};
    [from, to] = [a, b].map((t) => inWords(t, { day: "numeric", month: "short", ...year }));
  } else if (phone && V.span > 2 * DAY) {
    [from, to] = [a, b].map(fmtDay);
  } else if (!phone && dayKey(a) === dayKey(b)) {
    from = `${fmtDay(a)},`;
    to = `${fmtClock(a)} to ${fmtClock(b)}`;
  } else {
    const day = (t) => (phone ? inWords(t, { day: "numeric", month: "short" }) : fmtDay(t));
    [from, to] = [a, b].map((t) => `${day(t)}, ${fmtClock(t)}`);
    if (dayKey(a) === dayKey(b)) to = fmtClock(b);
  }
  if (!from.endsWith(",")) from += " to";
  $("#when").replaceChildren(el("span", {}, from), document.createTextNode(" "), el("span", {}, to));
  $("#later").disabled = V.end === null;
  $("#to-now").disabled = V.end === null && V.span === SPANS[V.range];
  $("#earlier").disabled = a <= earliest(V.span) + 1;
  for (const x of $("#range").children) x.setAttribute("aria-checked", String(Math.abs(SPANS[x.dataset.range] / V.span - 1) < 0.001));
}

// These stay when the chart is drawn again, so a finger, the mouse or the keyboard never loses its hold.
const plot = svg("g"), pick = svg("rect", { class: "pick", visibility: "hidden" });
const hit = svg("rect", { class: "hit", tabindex: "0", "aria-label": "Chart. Use left and right arrow keys to read values." });
$("#chart-svg").append(plot, pick, hit);
let G = null;                                          // the chart as last drawn: where things are
let mark = null;                                       // the time being read, or null

function drawChart() {
  const svgEl = $("#chart-svg"), H = S.history;
  if (!H || !H.times) return;
  renderWhen();
  const [start, end] = view(), R = reader();
  const W = Math.max(280, $("#chart").clientWidth), HT = svgEl.getBoundingClientRect().height || 280;
  svgEl.setAttribute("viewBox", `0 0 ${W} ${HT}`);
  plot.replaceChildren();
  const stripRows = [["compressor", "Heat pump"], ["booster", "Booster"]].filter(([r]) => H.on && H.on[r]);

  const lines = SERIES.filter((s) => seriesPoints(s.role).length && (!s.only || s.only()));
  const airBtn = $("#air-toggle");
  airBtn.hidden = !seriesPoints("outside_air").length;
  airBtn.textContent = S.showAir ? "Hide air temperature" : "Show air temperature";
  airBtn.setAttribute("aria-pressed", String(S.showAir));
  const hasSp = seriesPoints("setpoint").length > 0;
  renderLegend(lines, hasSp);

  // Sizes below are in the page's own units: u is 1 on a computer. A phone gets bigger letters, so more room for them.
  const u = HWSView.unit(), phone = HWSView.phone();
  const narrow = phone || W / u < 520;
  const rowH = (phone ? 38 : narrow ? 30 : 18) * u;
  const M = phone ? { l: 40 * u, r: 54 * u, t: 12 * u, b: 28 * u + stripRows.length * rowH }
    : { l: 34 * u, r: (narrow ? 52 : 92) * u, t: 10 * u, b: 22 * u + stripRows.length * rowH };
  const pw = W - M.l - M.r, ph = HT - M.t - M.b;
  const x = (t) => M.l + ((t - start) / (end - start)) * pw;

  // each line as pieces: [[time, value], ...], broken where the board was offline
  const pieces = (role) => {
    const out = [];
    let prev = null;
    if (H.bucket) {
      for (const [t, v] of seriesPoints(role)) {
        const i = R.at.get(t);
        if (prev === null || i !== prev + 1) out.push([]);
        out[out.length - 1].push([R.middle(t), v]);
        prev = i;
      }
    } else {
      for (const [a, b, v] of (H.held && H.held[role]) || []) {
        if (a !== prev) out.push([]);
        out[out.length - 1].push([a, v], [b, v]);
        prev = b;
      }
    }
    return out;
  };
  const drawn = Object.fromEntries([...lines.map((s) => s.role), "setpoint"].map((r) => [r, pieces(r)]));
  const inView = (role) => drawn[role].flat().filter(([t]) => t >= start && t <= end);
  const shown = Object.keys(drawn).flatMap(inView);
  $("#chart-empty").hidden = shown.length > 0;

  let lo, hi, step;
  if (yLock) ({ lo, hi, step } = yLock);
  else {
    lo = Infinity; hi = -Infinity;
    for (const [, v] of shown) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    if (!isFinite(lo)) { lo = 20; hi = 70; }
    const pad = Math.max(2, (hi - lo) * 0.08);
    step = niceStep(hi - lo + 2 * pad, 5);
    lo = Math.floor((lo - pad) / step) * step;
    hi = Math.ceil((hi + pad) / step) * step;
  }
  const y = (v) => M.t + (1 - (v - lo) / (hi - lo)) * ph;

  // grid + y axis
  for (let v = lo; v <= hi + 1e-9; v += step) {
    plot.append(svg("line", { class: "gridline", x1: M.l, x2: M.l + pw, y1: y(v), y2: y(v) }));
    plot.append(svg("text", { x: M.l - 6 * u, y: y(v) + (phone ? 5 : 3.5) * u, "text-anchor": "end" }, `${fmtNum(v, step % 1 ? 1 : 0)}°`));
  }
  plot.append(svg("line", { class: "baseline", x1: M.l, x2: M.l + pw, y1: M.t + ph, y2: M.t + ph }));
  const minGap = (phone ? 56 : narrow ? 52 : 58) * u;
  for (const [t, lab] of timeTicks(start, end, ((end - start) * minGap) / pw)) {
    plot.append(svg("text", { x: x(t), y: M.t + ph + (phone ? 20 : 15) * u, "text-anchor": "middle" }, lab));
  }

  const clip = svg("clipPath", { id: "plot-clip" });
  clip.append(svg("rect", { x: M.l, y: M.t - 4 * u, width: pw + 2 * u, height: ph + 8 * u }));
  const inside = svg("g", { "clip-path": "url(#plot-clip)" });
  plot.append(clip, inside);
  // h0: a reading all by itself is a dot
  const pathFor = (role) => drawn[role].map((pts) => `M${pts.map(([t, v]) => `${x(t).toFixed(1)},${y(v).toFixed(1)}`).join("L")}h0`).join("");

  // setpoint reference (dashed, secondary ink), under the data lines
  if (hasSp) {
    inside.append(svg("path", { class: "ref", d: pathFor("setpoint") }));
    const sp = inView("setpoint");
    if (sp.length) {                                    // where the line starts, or ending where it ends if there's no room
      const at = x(sp[0][0]) + 4 * u, fits = at + 90 * u < M.l + pw;
      // above its line, or below it when a temperature runs through the words there and not below
      const from = fits ? at : M.l + pw - 90 * u, Y = y(sp[0][1]), high = (phone ? 17 : 13) * u;
      const busy = (a, b) => lines.some((s) => drawn[s.role].some((pts) => pts.some(([t, v], i) => {
        const [t0, v0] = pts[Math.max(0, i - 1)];
        return x(t) >= from && x(t0) <= from + 90 * u && Math.max(y(v), y(v0)) >= a && Math.min(y(v), y(v0)) <= b;
      })));
      const below = busy(Y - 5 * u - high, Y - 2 * u) && !busy(Y + 2 * u, Y + 5 * u + high);
      plot.append(svg("text", { class: "ref-label", x: fits ? at : M.l + pw, y: below ? Y + high + 2 * u : Y - 5 * u, "text-anchor": fits ? "start" : "end" }, `Setpoint ${fmtNum(sp[sp.length - 1][1], 0)}°`));
    }
  }

  // data lines
  const ends = [];
  for (const s of lines) {
    inside.append(svg("path", { class: `series ${s.cls}`, d: pathFor(s.role) }));
    const pts = inView(s.role), saved = H.bucket ? [] : seriesPoints(s.role).filter(([t]) => t >= start && t <= end);
    if (saved.length && pw / saved.length >= 7 * u) {  // room to show each saved reading
      for (const [t, v] of saved) inside.append(svg("circle", { class: `saved ${s.cls}`, cx: x(t), cy: y(v), r: (phone ? 3.5 : 2.75) * u }));
    }
    if (pts.length) ends.push({ s, y: y(pts[pts.length - 1][1]), v: pts[pts.length - 1][1] });
  }
  // direct end labels, only when they sit well apart (otherwise the legend carries identity)
  const apart = ends.every((a, i) => ends.every((b, k) => k <= i || Math.abs(a.y - b.y) >= (phone ? 19 : 16) * u));
  if (apart) {
    for (const e of ends) {
      const label = narrow ? `${fmtNum(e.v, 1)}°` : `${e.s.short} ${fmtNum(e.v, 1)}°`;
      plot.append(svg("text", { class: "end-label", x: M.l + pw + 6 * u, y: e.y + (phone ? 6 : 4) * u }, label));
    }
  }

  // on/off strips under the axis
  stripRows.forEach(([role, label], i) => {
    const sy = M.t + ph + (phone ? 50 : narrow ? 38 : 24) * u + i * rowH;
    const bar = { height: (phone ? 12 : 8) * u, rx: 2 * u };
    plot.append(svg("rect", { class: "strip-bg", x: M.l, y: sy, width: pw, ...bar }));
    for (const [from, to] of H.on[role]) {             // the exact times, not averages
      const x0 = Math.max(M.l, x(from)), x1 = Math.min(M.l + pw, x(to));
      if (x1 > M.l && x0 < M.l + pw) plot.append(svg("rect", { class: "strip-on", x: x0, y: sy, width: Math.max(1.5 * u, x1 - x0), ...bar }));
    }
    if (narrow) plot.append(svg("text", { x: M.l, y: sy - (phone ? 6 : 4) * u }, label));
    else plot.append(svg("text", { x: M.l + pw + 6 * u, y: sy + 7.5 * u }, label));
  });

  // what's being read: crosshair, dots, and the readings in a box by the mouse, or above the chart on a phone
  const hoverG = svg("g", { visibility: "hidden" });
  const cross = svg("line", { class: "cross", y1: M.t, y2: M.t + ph });
  const dots = lines.map((s) => {
    const c = svg("circle", { class: "hover-dot", r: (phone ? 6 : 4.5) * u });
    c.style.fill = `var(${s.cssVar})`;
    return { s, c };
  });
  hoverG.append(cross, ...dots.map((d) => d.c));
  plot.append(hoverG);
  for (const [k, v] of Object.entries({ x: M.l, y: M.t, width: pw, height: HT - M.t })) hit.setAttribute(k, v);

  const times = H.times.filter((t) => R.middle(t) >= start && R.middle(t) <= end);
  const all = [
    ...[...lines].reverse().map((s) => ({ name: s.name, short: s.short, color: s.cssVar, text: (t) => [R.value(s.role, t), (v) => fmtNum(v, 1)] })),
    ...(hasSp ? [{ name: "Setpoint", short: "Setpoint", dashed: true, text: (t) => [R.value("setpoint", t), (v) => fmtNum(v, 0)] }] : []),
    ...stripRows.map(([role, label]) => ({ name: label, short: label, onOff: true, text: (t) => [R.value(role, t), onShare] })),
  ];
  const read = (o, t, unit) => { const [v, f] = o.text(t); return v === undefined ? "–" : f(v) + (o.onOff ? "" : unit); };
  const key = (o) => {
    const k = el("span", { class: "lk" + (o.dashed ? " dash" : "") });
    if (o.color) k.style.background = `var(${o.color})`;
    return k;
  };
  const tip = $("#tip"), box = $("#reading");
  const paint = () => {
    const on = mark !== null && times.includes(mark), t = on ? mark : times[times.length - 1];
    hoverG.setAttribute("visibility", on ? "visible" : "hidden");
    tip.hidden = !on || phone;
    if (on) {
      const cx = x(R.middle(t));
      cross.setAttribute("x1", cx); cross.setAttribute("x2", cx);
      for (const { s, c } of dots) {
        const v = R.value(s.role, t);
        c.setAttribute("visibility", v === undefined ? "hidden" : "visible");
        if (v !== undefined) { c.setAttribute("cx", cx); c.setAttribute("cy", y(v)); }
      }
      if (!phone) {
        tip.replaceChildren(el("div", { class: "tip-time" }, fmtSlot(t, R.stop(t))), ...all.map((o) => {
          const r = el("div", { class: "tip-row" });
          r.append(el("strong", {}, read(o, t, " °C")), key(o), el("span", {}, o.name));
          return r;
        }));
        let left = cx + 14 * u;
        if (left + tip.offsetWidth > W) left = cx - tip.offsetWidth - 14 * u;
        tip.style.left = `${Math.max(0, left)}px`;
        tip.style.top = `${M.t}px`;
      }
    }
    if (phone) {
      box.replaceChildren(el("div", { class: "read-time" }, t === undefined ? "No readings here" : fmtSlot(t, R.stop(t))), ...all.map((o) => {
        const r = el("div", { class: "read" + (o.onOff ? " right" : "") });
        if (!o.onOff) r.append(key(o));
        r.append(el("span", {}, o.short), el("strong", {}, t === undefined ? "–" : read(o, t, "°").replace("% on", "%")));
        return r;
      }));
    }
  };
  G = { start, end, left: M.l, pw, lo, hi, step, times, paint, at: (px) => start + ((px - M.l) / pw) * (end - start), middle: R.middle, top: M.t, ph };
  paint();
}
let chartRaf = 0;
function drawSoon() { if (!chartRaf) chartRaf = requestAnimationFrame(() => { chartRaf = 0; drawChart(); }); }

/* Mouse: point to read, drag across a part to zoom into it. Trackpad: pinch. Finger: tap to read, or hold and slide; drag sideways
   to move; pinch to zoom. Up and down still scrolls the page (touch-action in style.css). */
const fingers = new Map();
let act = null;
const px = (ev) => ev.clientX - $("#chart-svg").getBoundingClientRect().left;
function readAt(at) {
  if (!G || !G.times.length) return;
  const t = G.at(at), times = G.times;
  let lo = 0, hi = times.length - 1;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (G.middle(times[mid]) < t) lo = mid + 1; else hi = mid; }
  if (lo > 0 && Math.abs(G.middle(times[lo - 1]) - t) < Math.abs(G.middle(times[lo]) - t)) lo--;
  mark = times[lo];
  G.paint();
}
function unread() { mark = null; if (G) G.paint(); }
function grab() { yLock = { lo: G.lo, hi: G.hi, step: G.step }; }
function drawPick() {
  const on = act && act.kind === "pick" && Math.abs(act.to - act.from) >= 8;
  pick.setAttribute("visibility", on ? "visible" : "hidden");
  if (on) for (const [k, v] of Object.entries({ x: Math.min(act.from, act.to), width: Math.abs(act.to - act.from), y: G.top, height: G.ph })) pick.setAttribute(k, v);
  return on;
}
hit.addEventListener("pointerdown", (ev) => {
  if (ev.button || !G) return;
  hit.setPointerCapture(ev.pointerId);
  const at = px(ev);
  if (ev.pointerType === "mouse") { act = { kind: "pick", from: at, to: at }; return; }
  fingers.set(ev.pointerId, at);
  if (act) clearTimeout(act.hold);
  if (fingers.size === 1) {
    const mine = act = { kind: "touch", from: at, view: view() };
    mine.hold = setTimeout(() => { if (act === mine) { mine.kind = "read"; readAt(mine.from); } }, 350);
  } else if (fingers.size === 2) {
    grab();
    const [a, b] = [...fingers.values()].sort((m, n) => m - n);
    act = { kind: "pinch", a: G.at(a), b: G.at(Math.max(b, a + 20)) };   // the times under the two fingers: they stay there
  }
});
hit.addEventListener("pointermove", (ev) => {
  if (!G) return;
  const at = px(ev);
  if (ev.pointerType === "mouse") {
    if (act && act.kind === "pick") { act.to = Math.min(G.left + G.pw, Math.max(G.left, at)); if (drawPick()) { unread(); return; } }
    readAt(at);
    return;
  }
  if (!fingers.has(ev.pointerId) || !act) return;
  fingers.set(ev.pointerId, at);
  if (act.kind === "touch" && Math.abs(at - act.from) > 8) { clearTimeout(act.hold); act.kind = "pan"; act.from = at; grab(); }
  if (act.kind === "read") readAt(at);
  else if (act.kind === "pan") {
    const by = ((act.from - at) / G.pw) * (act.view[1] - act.view[0]);
    setView(act.view[0] + by, act.view[1] + by);
    moved();
  } else if (act.kind === "pinch") {
    const [a, b] = [...fingers.values()].sort((m, n) => m - n);
    const span = ((act.b - act.a) / Math.max(20, b - a)) * G.pw;
    const kept = Math.min(SPANS["1y"], Math.max(SHORTEST, span));
    const start = (act.a + act.b) / 2 - (((a + b) / 2 - G.left) / G.pw) * kept;
    setView(start, start + kept);
    moved();
  }
});
function lift(ev, done) {
  const was = act;
  fingers.delete(ev.pointerId);
  if (!was) return;
  clearTimeout(was.hold);
  act = null;
  if (was.kind === "pick") {
    drawPick();
    if (done && Math.abs(was.to - was.from) >= 8) {
      const [a, b] = [was.from, was.to].sort((m, n) => m - n).map(G.at);
      setView(a, b);
      unread();
      moved();
    }
  } else if (was.kind === "touch" && done) {
    const before = mark;
    readAt(was.from);
    if (mark === before) unread();                     // tapped the same spot again: put it away
  } else if (was.kind === "pinch" && fingers.size === 1) {
    act = { kind: "pan", from: [...fingers.values()][0], view: view() };
  }
}
hit.addEventListener("pointerup", (ev) => lift(ev, true));
hit.addEventListener("pointercancel", (ev) => lift(ev, false));
hit.addEventListener("pointerleave", (ev) => { if (ev.pointerType === "mouse" && !act) unread(); });
// A browser that has started to scroll or zoom the page can't be stopped any more, so this has to come early.
$("#chart").addEventListener("touchmove", (ev) => {
  if (ev.cancelable && (ev.touches.length > 1 || (act && act.kind !== "touch"))) ev.preventDefault();
}, { passive: false });
$("#chart").addEventListener("wheel", (ev) => {
  if (!ev.ctrlKey || !G) return;                       // how a browser passes on a pinch on the trackpad. Anything else scrolls the page
  ev.preventDefault();
  grab();
  zoomAt(Math.exp(Math.max(-50, Math.min(50, ev.deltaY)) / 100), G.at(Math.min(G.left + G.pw, Math.max(G.left, px(ev)))));
  moved();
}, { passive: false });
// Safari on a Mac has its own way of saying the same.
let pinchFrom = 1;
for (const type of ["gesturestart", "gesturechange", "gestureend"]) {
  $("#chart").addEventListener(type, (ev) => {
    ev.preventDefault();
    if (fingers.size || !G) return;                    // an iPhone sends these too, along with the fingers
    if (type === "gesturechange") { grab(); zoomAt(pinchFrom / ev.scale, G.at(Math.min(G.left + G.pw, Math.max(G.left, px(ev))))); moved(); }
    pinchFrom = type === "gesturechange" ? ev.scale : 1;
  }, { passive: false });
}
hit.addEventListener("focus", () => { if (mark === null && G && hit.matches(":focus-visible")) { mark = G.times[G.times.length - 1] ?? null; G.paint(); } });
hit.addEventListener("blur", unread);
hit.addEventListener("keydown", (ev) => {
  if (!G) return;
  const by = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
  if (by) {
    const i = G.times.indexOf(mark);
    mark = G.times[i < 0 ? G.times.length - 1 : Math.max(0, Math.min(G.times.length - 1, i + by))] ?? null;
    G.paint();
    ev.preventDefault();
  } else if (ev.key === "Escape") { act = null; drawPick(); unread(); }
});

function renderLegend(lines, hasSp) {
  const ul = $("#legend");
  ul.replaceChildren();
  // a legend for two or more series; a single series is named by its end label
  if (lines.length + (hasSp ? 1 : 0) < 2) return;
  for (const s of [...lines].reverse()) {
    const li = el("li");
    const k = svg("svg", { viewBox: "0 0 18 6", "aria-hidden": "true" });
    const l = svg("line", { x1: 1, x2: 17, y1: 3, y2: 3, "stroke-width": 2, "stroke-linecap": "round" });
    l.style.stroke = `var(${s.cssVar})`;
    k.append(l);
    li.append(k, document.createTextNode(s.name));
    ul.append(li);
  }
  if (hasSp) {
    const li = el("li");
    const k = svg("svg", { viewBox: "0 0 18 6", "aria-hidden": "true" });
    const l = svg("line", { x1: 1, x2: 17, y1: 3, y2: 3, "stroke-width": 1.5, "stroke-dasharray": "4 3" });
    l.style.stroke = "var(--ink-2)";
    k.append(l);
    li.append(k, document.createTextNode("Setpoint"));
    ul.append(li);
  }
}

function renderTable() {
  const table = $("#table"), H = S.history;
  if (!H || !H.times) return;
  const phone = HWSView.phone(), R = reader();          // short headings and times there, so every column fits
  const share = H.bucket ? (v) => `${Math.round(v * 100)}%` : onShare;
  const cols = [
    ["tank_top", phone ? "Top" : "Top °C", 1], ["tank_bottom", phone ? "Bottom" : "Bottom °C", 1], ["outside_air", phone ? "Air" : "Air °C", 1],
    ["setpoint", phone ? "Set" : "Setpoint °C", 0],
    ["compressor", phone ? "Pump" : H.bucket ? "Heat pump on" : "Heat pump", -1],
  ].filter(([r]) => seriesPoints(r).length);
  const short = (t) => (!H.bucket ? inWords(t, { hour: "numeric", minute: "2-digit", second: "2-digit" }) : V.span <= DAY ? fmtClock(t)
    : inWords(t, { day: "numeric", month: "short", ...(H.bucket >= DAY ? {} : { hour: "numeric" }), ...(H.bucket < HOUR ? { minute: "2-digit" } : {}) }).replace(" at ", ", "));
  const head = el("tr");
  head.append(el("th", {}, "Time"), ...cols.map(([, label]) => el("th", {}, label)));
  table.tHead.replaceChildren(head);
  const rows = [...H.times].reverse().map((t) => {
    const tr = el("tr");
    tr.append(el("td", {}, phone ? short(t) : fmtSlot(t, R.stop(t))));
    for (const [role, , dec] of cols) {
      const v = R.value(role, t);
      tr.append(el("td", {}, v === undefined ? "–" : dec < 0 ? share(v) : fmtNum(v, dec)));
    }
    return tr;
  });
  table.tBodies[0].replaceChildren(...rows);
}

/* ------------------------------------------------------------ wiring */
$("#range").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-range]");
  if (!b) return;
  const span = SPANS[V.range = b.dataset.range], middle = V.end === null ? null : V.end - V.span / 2;
  if (middle === null) V.span = span;
  else setView(middle - span / 2, middle + span / 2);  // looking at the past: stay there
  yLock = null;
  moved();
});
function step(by) {
  const [a, b] = view();
  setView(a + by * V.span, b + by * V.span);
  yLock = null;
  moved();
}
$("#earlier").addEventListener("click", () => step(-1));
$("#later").addEventListener("click", () => step(1));
$("#to-now").addEventListener("click", () => { V.span = SPANS[V.range]; V.end = null; mark = yLock = null; moved(); });
$("#table-toggle").addEventListener("click", (ev) => {
  const wrap = $("#table-wrap");
  wrap.hidden = !wrap.hidden;
  ev.target.setAttribute("aria-expanded", String(!wrap.hidden));
  ev.target.textContent = wrap.hidden ? "Show as table" : "Hide table";
});
$("#air-toggle").addEventListener("click", () => {
  S.showAir = !S.showAir;
  try { localStorage.setItem("hws-air", S.showAir ? "1" : "0"); } catch (e) { /* private window: this visit only */ }
  yLock = null;
  drawChart();
});
let rz;
const redraw = () => { clearTimeout(rz); rz = setTimeout(drawChart, 80); };
new ResizeObserver(redraw).observe($("#chart"));

// On a phone, the foot of the page can switch to the computer layout and back.
function renderViewBtn() {
  const b = $("#view-btn"), phone = HWSView.phone();
  b.hidden = !HWSView.onPhone;
  b.textContent = phone ? "Show the computer layout" : "Show the phone layout";
  b.onclick = () => { HWSView.choose(phone ? "computer" : "phone"); window.scrollTo(0, 0); };
}
renderViewBtn();
window.addEventListener("hws-view", () => { renderViewBtn(); redraw(); renderTable(); });
setInterval(() => { renderTank(); renderBoard(); }, 15000);

connect();
