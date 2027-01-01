#!/usr/bin/env python3
"""The dashboard's page in real browsers, with the made-up heater.

  pip install -r dashboard/requirements.txt -r requirements-dev.txt
  playwright install chromium webkit
  python3 tests/test_page.py         under two minutes

WebKit is the engine inside Safari. Without it, that part is left out.
"""

import csv
import datetime
import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo
from itertools import pairwise

from playwright.sync_api import Error, sync_playwright
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:18097"
ZONE = zoneinfo.ZoneInfo("Australia/Sydney")
HOUR, DAY = 3600, 86400
failed = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what, flush=True)
    if not ok:
        failed.append(what)


def get(path):
    with urllib.request.urlopen(URL + path, timeout=20) as r:
        return r.read().decode()


def code(path, **given):
    """What it answers with, and nothing else."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_):
            return None

    data = urllib.parse.urlencode(given).encode() if given else None
    try:
        return urllib.request.build_opener(Stay).open(URL + path, data, timeout=5).status
    except urllib.error.HTTPError as e:
        return e.code


def serve(data, **env):
    settings = {"HWS_DEMO": "1", "HWS_DATA_DIR": str(data), "TZ": ZONE.key, "HWS_HEATER": "Test & <heater>"}
    command = f"-m uvicorn hwsdash.main:app --port {URL.rsplit(':', 1)[1]} --log-level warning".split()
    env = os.environ | settings | {"DASH_PASSWORD": ""} | env
    process = subprocess.Popen([sys.executable, *command], cwd=ROOT / "dashboard", env=env)
    for _ in range(300):  # until the made-up fortnight is saved and the demo is going
        try:
            if json.loads(get("/healthz"))["connected"]:
                return process
        except OSError:
            pass
        time.sleep(0.2)
    process.terminate()
    sys.exit("the dashboard didn't start")


def line(origin):
    """The first thing it says on its live line to a page from there, or what it answers with."""
    try:
        with connect(URL.replace("http", "ws") + "/ws", origin=origin) as ws:
            return json.loads(ws.recv(5))["type"]
    except InvalidStatus as e:
        return e.response.status_code


class Graph:
    def __init__(self, page):
        self.p, self.errors = page, []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.goto(URL)
        page.wait_for_selector("#chart .s-top", state="attached", timeout=15000)
        page.locator("#chart").scroll_into_view_if_needed()
        page.wait_for_timeout(300)

    def js(self, what):
        return self.p.evaluate(what)

    def view(self):
        return self.js("view()")

    def span(self):
        return self.js("V.span")

    def box(self):
        return self.p.locator("#chart-svg .hit").bounding_box()

    def time_at(self, x):
        b, (start, end) = self.box(), self.view()
        return start + (x - b["x"]) / b["width"] * (end - start)

    def settled(self):
        """Until the finer readings are in and drawn. The page waits 0.2 seconds before it asks for them."""
        self.p.wait_for_timeout(350)
        end = time.time() + 8
        while time.time() < end and self.js(
            "document.querySelector('#chart').classList.contains('loading') || chartRaf !== 0"
        ):
            self.p.wait_for_timeout(50)

    def press(self, sel):
        self.p.click(sel)
        self.settled()


def server(data):
    print("the server")
    now = int(time.time())
    db = sqlite3.connect(data / "hws-demo.db")

    def ask(start, end):
        return json.loads(get(f"/api/history?start={start}&end={end}"))

    got, hour_ago = ask(now - HOUR, now), now - HOUR
    saved = "SELECT ts, value FROM readings WHERE entity = 'tank_top' AND ts BETWEEN ? AND ? ORDER BY ts, rowid"
    saved = [list(r) for r in db.execute(saved, (hour_ago, got["end"]))]
    check(
        got["bucket"] == 0 and len(saved) > 8 and got["series"]["tank_top"] == saved,
        f"an hour: the {len(saved)} saved readings themselves",
    )
    spans = {"6h": 6 * HOUR, "24h": DAY, "7d": 7 * DAY, "30d": 30 * DAY, "90d": 90 * DAY, "1y": 365 * DAY}
    sizes = {name: ask(now - s, now)["bucket"] for name, s in spans.items()}
    check(list(sizes.values()) == [60, 180, 1800, 7200, 21600, DAY], f"longer: averages {sizes}")
    days = [datetime.datetime.fromtimestamp(t, ZONE) for t in ask(now - 365 * DAY, now)["times"]]
    check(all(f"{t:%H:%M}" == "00:00" for t in days), "a year: each day from midnight to midnight on the wall")
    bad = [(now, now), (now - 60, now), (now - 400 * DAY, now), (now + HOUR, now + 2 * HOUR)]
    check(
        [code(f"/api/history?start={a}&end={b}") for a, b in bad] == [400] * 4,
        "too short, too long or in the future: refused",
    )
    rows = list(csv.reader(io.StringIO(get("/api/export.csv"))))
    there = db.execute("SELECT ts, entity, value FROM readings ORDER BY rowid").fetchmany(len(rows) - 1)
    want = [
        [
            f"{datetime.datetime.fromtimestamp(ts, ZONE):%Y-%m-%d %H:%M:%S}",
            e.replace("_", " ").capitalize(),
            str(round(v, 3)).removesuffix(".0"),
        ]
        for ts, e, v in there
    ]
    check(
        rows[0] == ["Time (Australia/Sydney)", "Reading", "Value"] and len(rows) > 10000 and rows[1:] == want,
        f"the download has all {len(want)} readings",
    )
    orders = ["/api/command", "/api/timers", "/api/state", "/api/history", "/ws", "/"]
    check({code(path, value="1") for path in orders} <= {404, 405}, "there's nothing it takes orders with")
    pages = [line(origin) for origin in (URL, None, "https://example.com", "null")]
    check(
        pages == ["snapshot", "snapshot", 403, 403], f"its own page gets the readings, another website doesn't {pages}"
    )


def readings(g):
    p = g.p
    state = {e["id"]: e["state"] for e in json.loads(get("/api/state"))["entities"]}
    check(p.inner_text(".sub") == "Test & <heater>", "the heater's name from the settings, as plain text")
    shown = {k: p.inner_text(f"#n-{k}") for k in ("setpoint", "mode", "booster", "compressor")}
    check(
        shown["setpoint"] == "60 °C"
        and shown["mode"] == "Eco"
        and shown["compressor"] == ("On" if state["compressor"] else "Off"),
        f"right now: {shown}",
    )
    check(
        "06:15 to 21:45" in p.inner_text("#timer-list") and "Switched off" in p.inner_text("#timer-list"),
        "both of the heater's timers",
    )
    check(
        "Good: 4 messages" in p.inner_text("#board") and "strong" in p.inner_text("#board"),
        "what the board says about itself",
    )
    check(
        "Sydney time" in p.inner_text("#foot-tz") and p.locator("#other-wrap").is_hidden(),
        "the time zone, and nothing left over",
    )
    check(p.locator("input, select, [role=switch]").count() == 0, "nothing to switch or fill in")


def mouse(g):
    p, b = g.p, g.box()

    def x(share):
        return b["x"] + share * b["width"]

    y = b["y"] + b["height"] / 3
    want = [g.time_at(x(0.3)), g.time_at(x(0.5))]
    p.mouse.move(x(0.3), y)
    p.mouse.down()
    p.mouse.move(x(0.5), y, steps=6)
    check(p.locator("#chart-svg .pick").get_attribute("visibility") == "visible", "the part being picked is marked")
    p.mouse.up()
    g.settled()
    got = g.view()
    check(
        all(abs(a - b) < 240 for a, b in zip(want, got, strict=True)) and g.js("S.history.bucket") == 60,
        "dragging across a part zooms into it, and finer readings come",
    )
    g.js("loadHistory()")
    g.settled()
    check(g.view() == got, "the reload every minute leaves the zoom alone")
    p.mouse.move(x(0.5), y)
    t, before = g.time_at(x(0.5)), g.span()
    pinch = f"{{ctrlKey: true, deltaY: -40, clientX: {x(0.5)}, clientY: {y}, bubbles: true, cancelable: true}}"
    g.js(f"document.querySelector('#chart-svg .hit').dispatchEvent(new WheelEvent('wheel', {pinch}))")
    g.settled()
    check(
        0.6 < g.span() / before < 0.75 and abs(g.time_at(x(0.5)) - t) < 120,
        "a pinch on the trackpad zooms in on the spot",
    )
    was, scrolled = g.view(), g.js("scrollY")
    p.mouse.wheel(0, -200)
    p.wait_for_timeout(400)
    check(g.view() == was and g.js("scrollY") < scrolled, "scrolling over the graph still scrolls the page")
    p.locator("#chart").scroll_into_view_if_needed()
    g.press("#earlier")
    check(abs(g.view()[1] - was[0]) < 2, "the arrow goes to just before")
    g.press("#later")
    check(all(abs(a - b) < 2 for a, b in zip(g.view(), was, strict=True)), "and back again")
    g.press("#to-now")
    now = g.span() == DAY and abs(g.view()[1] - time.time()) < 5
    check(now and p.locator("#to-now").is_disabled() and p.locator("#later").is_disabled(), "back to now")
    p.locator("#chart-svg .hit").focus()
    p.keyboard.press("ArrowLeft")
    p.keyboard.press("ArrowLeft")
    tip = p.inner_text("#tip")
    check("Tank top" in tip and "Heat pump" in tip, "the arrow keys read values")
    p.keyboard.press("Escape")
    check(p.locator("#tip").is_hidden(), "Escape puts them away")
    for name, span in (("1h", HOUR), ("1y", 365 * DAY)):
        g.press(f'[data-range="{name}"]')
        check(g.span() == span and p.locator("#chart-empty").is_hidden(), f"{name}: {p.inner_text('#when')}")
    g.press('[data-range="24h"]')
    p.click("#table-toggle")
    n = p.locator("#table tbody tr").count()
    check(n == g.js("S.history.times.length") and n > 470, f"the table has a row for each of the {n} points")
    empty = g.js(
        "[...document.querySelectorAll('#table tbody tr')].filter((r) => r.cells[1].textContent === '–').length"
    )
    check(7 <= empty <= 9, f"and a dash only while the board was offline for 25 minutes ({empty} rows)")
    p.click("#table-toggle")
    with p.expect_download() as d:
        p.click("#export")
    check(d.value.suggested_filename.startswith("hot-water-"), "the download starts from the link")


def fingers(g, context):
    """Chrome's own touches, so the browser decides what scrolls the page and what doesn't."""
    p, cdp, b = g.p, context.new_cdp_session(g.p), g.box()

    def touch(kind, *points):
        points = [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    def slide(a, b, steps=10, wait=0):
        touch("touchStart", *a)
        p.wait_for_timeout(wait)
        for k in range(1, steps + 1):
            touch(
                "touchMove",
                *[(x + (u - x) * k / steps, y + (v - y) * k / steps) for (x, y), (u, v) in zip(a, b, strict=True)],
            )
            p.wait_for_timeout(16)
        touch("touchEnd")
        g.settled()

    def x(share):
        return b["x"] + share * b["width"]

    y = b["y"] + 60
    check(p.locator("#tip").is_hidden() and "Top" in p.inner_text("#reading"), "the readings are above the graph")
    now = p.inner_text("#reading")
    touch("touchStart", (x(0.3), y))
    touch("touchEnd")
    p.wait_for_timeout(100)
    tapped = p.inner_text("#reading")
    check(tapped != now and p.locator("#tip").is_hidden(), "a tap reads that spot, without a box over the graph")
    slide([(x(0.3), y)], [(x(0.7), y)], wait=450)
    check(
        p.inner_text("#reading") != tapped and g.span() == DAY and g.js("V.end") is None,
        "holding and sliding reads along, and nothing moves",
    )
    top, was = g.js("scrollY"), g.view()
    slide([(x(0.5), y + 60)], [(x(0.5), y - 140)])
    check(g.js("scrollY") > top + 100 and abs(g.view()[1] - was[1]) < 30, "a finger down the graph scrolls the page")
    g.js(f"scrollTo(0, {top})")
    p.wait_for_timeout(300)
    was = g.view()
    slide([(x(0.3), y)], [(x(0.6), y)])
    moved = (was[0] - g.view()[0]) / DAY
    check(
        0.2 < moved < 0.33 and g.js("scrollY") == top,
        f"a finger sideways moves it to earlier ({moved:.2f} of a day for 0.3 of the width)",
    )
    was = g.span()
    slide([(x(0.4), y), (x(0.6), y)], [(x(0.2), y), (x(0.8), y)])
    check(0.25 < g.span() / was < 0.45, f"two fingers apart zoom in (to {g.span() / was:.2f})")
    check(g.js("visualViewport.scale") == 1, "and the page itself doesn't zoom")
    was = g.span()
    slide([(x(0.2), y), (x(0.8), y)], [(x(0.4), y), (x(0.6), y)])
    check(g.span() / was > 2, "together zoom out")
    g.press("#to-now")
    check(g.span() == DAY and g.js("V.end") is None, "back to now")


def fits(g, what):
    page = "document.documentElement.scrollWidth <= innerWidth"
    box = "document.querySelector('#reading').scrollWidth <= document.querySelector('#reading').clientWidth"
    between = """(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
      return [...document.querySelectorAll('#when span')].map((e) => e.getBoundingClientRect())
        .every((e) => e.left >= r('#earlier').right && e.right <= r('#later').left) })()"""
    check(
        g.js(page) and g.js(box) and g.js(between), f"nothing sticks out, and the date fits between the arrows ({what})"
    )


def looks(g, phone=False):
    for name in ("1h", "6h", "7d", "30d", "90d", "1y", "24h"):
        g.press(f'[data-range="{name}"]')
        fits(g, name)
    if phone:
        small = g.js("""[...document.querySelectorAll('#range button, .moves button, #export, #table-toggle')]
          .filter((e) => e.getBoundingClientRect().height < 43.5).map((e) => e.id || e.textContent)""")
        check(not small, f"every button is 44 high {small}")


def label(g):
    """The word Setpoint keeps clear of the temperatures, with the top of the tank half a degree or a degree off it."""
    g.press('[data-range="1h"]')
    touching = g.js("""(() => { const H = S.history, was = H.held, flat = (v) => [[H.start, H.end, v]];
      const box = (s) => document.querySelector("#chart " + s).getBoundingClientRect();
      const hit = [0.5, 1, -0.5].filter((over) => {
        H.held = { ...was, setpoint: flat(62), tank_top: flat(62 + over), tank_bottom: flat(58 + over) };
        drawChart();
        const word = box(".ref-label");
        return [".s-top", ".s-bottom"].map(box).some((l) => l.bottom >= word.top + 2 && l.top <= word.bottom - 2);
      });
      H.held = was; drawChart(); return hit })()""")
    check(not touching, f"no temperature runs through the word Setpoint {touching}")
    g.press('[data-range="24h"]')


def colours(g):
    def lab(temperatures):
        return g.js(f"{temperatures}.map((t) => toLab(waterColour(t).match(/\\d+/g).map(Number)))")

    seen = lab([20, 30, 40, 45, 50, 55, 60, 62.5])
    apart = min(100 * sum((a - b) ** 2 for a, b in zip(x, y, strict=True)) ** 0.5 for x, y in pairwise(seen))
    check(apart > 2, f"20, 30, 40, 45, 50, 55, 60 and 62.5 degrees all look different ({apart:.1f} or more)")
    every = [20 + i / 2 for i in range(87)]
    odd = [
        t
        for t, (_, a, b) in zip(every, lab(every), strict=True)
        if (a * a + b * b) ** 0.5 < 0.045 or (a > 0 and b < 0.02)
    ]
    check(not odd, f"every half degree from 20 to 63: nothing white, grey or purple {odd}")
    jump, mixed = g.js("""(() => { let jump = 0; const mixed = [], stops = [...waterStops, ...frontStops];
      for (let top = 20; top <= 63; top += 1) for (let bottom = 20; bottom <= top; bottom += 1) {
        renderWater({ state: top }, { state: bottom });
        const labs = stops.map((s) => toLab(s.style.stopColor.match(/\\d+/g).map(Number)));
        labs.forEach((c, i) => {
          if (i) jump = Math.max(jump, Math.hypot(...c.map((v, n) => v - labs[i - 1][n])));
          if (c[1] > 0.005 && c[2] < -0.01) mixed.push([top, bottom, i]);
        });
      }
      renderTank(); return [100 * jump, mixed] })()""")
    check(
        jump < 3 and not mixed,
        f"orange turns into blue smoothly, and not through purple, in 990 tanks ({jump:.1f} at most) {mixed[:5]}",
    )


def waits(page):
    """What the page shows when there's no heater, or no board."""
    print("when something's missing")
    g = Graph(page)
    g.js("""(() => { S.demo = false; S.link = { connected: true, since: 1, last_seen: 1 };
      for (const e of Object.values(S.entities)) e.state = null; S.entities.heater_bus.state = 'Garbled: data, but no good messages'; renderAll(); })()""")
    banner = page.inner_text("#banner")
    check(
        "Waiting for the heater" in banner and "Garbled" in banner and page.inner_text("#n-power") == "–",
        f"no readings yet: {banner}",
    )
    g.js(
        "S.link = { connected: false, since: clock() - 3600, last_seen: clock() - 3600, error: 'No answer' }; renderAll()"
    )
    check(
        "No live readings" in page.inner_text("#banner") and page.inner_text("#link-text").startswith("Offline since"),
        "the board is off",
    )
    check(
        "runs them by itself" in page.inner_text("#timer-hint") and "No answer" in page.inner_text("#board"),
        "and it says that the timers still run, and why it's off",
    )
    g.js("S.entities = {}; renderAll()")
    check(
        "can't be seen right now" in page.inner_text("#timer-hint"),
        "nothing known at all: it doesn't look as if there were no timers",
    )
    check(not g.errors, f"no errors {g.errors}")


def password(data, browser):
    print("with a password")
    process = serve(data, DASH_PASSWORD="made-up")
    try:
        paths = ("/api/export.csv", "/api/history?start=1&end=9999", "/api/state", "/", "/static/app.js")
        check([code(p) for p in paths] == [401, 401, 401, 303, 303], "nothing to see without signing in")
        page = browser.new_page()
        page.goto(URL)
        page.fill("#pw", "wrong")
        page.click("button")
        page.wait_for_selector("#bad:visible")
        check(page.url.endswith("/login?bad=1"), "the wrong one is turned away")
        page.fill("#pw", "made-up")
        page.click("button")
        page.wait_for_selector("#chart .s-top", state="attached")
        check(page.inner_text("h1") == "Hot water", "the right one opens the page")
        process.terminate()
        process.wait()
        process = serve(data, DASH_PASSWORD="another")
        page.wait_for_url("**/login", timeout=40000)
        check(True, "a new password signs an open page out")
    finally:
        process.terminate()
        process.wait()


data = pathlib.Path(tempfile.mkdtemp())
process = serve(data)
try:
    server(data)
    with sync_playwright() as play:
        chrome = play.chromium.launch()
        browsers = [("Chrome", chrome)]
        try:
            browsers.append(("Safari's engine", play.webkit.launch()))
        except Error:
            print("Safari's engine isn't here, so that part is left out: playwright install webkit")
            if os.environ.get("CI"):
                failed.append("no Safari")
        for name, browser in browsers:
            for shade in ("dark", "light"):
                print(f"a computer, {name}, {shade}")
                g = Graph(browser.new_page(viewport={"width": 1180, "height": 800}, color_scheme=shade))
                if shade == "dark":
                    readings(g)
                    mouse(g)
                looks(g)
                colours(g)
                label(g)
                check(not g.errors, f"no errors {g.errors}")
        for name, browser in browsers:
            for device in ("iPhone SE (3rd gen)", "iPhone 15"):
                print(f"{device}, {name}")
                context = browser.new_context(**play.devices[device])
                g = Graph(context.new_page())
                looks(g, phone=True)
                label(g)
                if browser is chrome:
                    fingers(g, context)
                check(not g.errors, f"no errors {g.errors}")
        waits(chrome.new_page(viewport={"width": 1180, "height": 800}))
        process.terminate()
        process.wait()
        password(data, chrome)
finally:
    process.terminate()

if failed:
    sys.exit("FAILED: " + ", ".join(failed))
print("all passed")
