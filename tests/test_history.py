#!/usr/bin/env python3
"""The dashboard's history: what gets saved, and how it's read back. All made-up readings.

  pip install -r dashboard/requirements.txt
  python3 tests/test_history.py

The last part works everything out a second time, second by second, without any cleverness, and compares.
"""

import pathlib
import random
import sys
import tempfile
import types
from itertools import pairwise

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))
from hwsdash import device, slots, store  # noqa: E402
from hwsdash.device import Entity, Hub  # noqa: E402
from hwsdash.store import Store  # noqa: E402

SENSORS, SWITCHES = ["tank_top", "tank_bottom", "outside_air"], ["compressor", "booster"]
START = 1_800_000_000 // 86400 * 86400  # a made-up day
clock = types.SimpleNamespace(now=START)
store.time = device.time = types.SimpleNamespace(time=lambda: clock.now)
failed = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        failed.append(what)


def new_store():
    return Store(pathlib.Path(tempfile.mkdtemp()) / "history.db", 365)


class Board:
    """Sends what the real one does: temperatures every 10 seconds, on and off only when they change."""

    def __init__(self):
        self.store = new_store()
        self.hub = Hub(self.store, demo=True)
        self.now = {"tank_top": 60.0, "tank_bottom": 55.0, "outside_air": 20.0, "compressor": False, "booster": False}
        self.heater = True
        self.connect()

    def connect(self):
        self.hub.set_entities(
            [Entity(i, e, e, "sensor" if e in SENSORS else "binary_sensor") for i, e in enumerate(self.now, 1)]
        )
        self.hub.set_link(connected=True)
        self.sent = {}
        self.on = True
        self.say()

    def drop(self):
        self.hub.set_link(connected=False, since=self.hub.link["last_seen"])
        self.on = False

    def say(self):
        for e in self.hub.entities.values():
            value = self.now[e.id]
            if e.kind == "sensor":
                self.hub.set_state(e.key, value if self.heater else None, clock.now)
            elif self.sent.get(e.id) != value:
                self.sent[e.id] = value
                self.hub.set_state(e.key, value, clock.now)

    def run(self, seconds, **change):
        self.now.update(change)
        if self.on and change:
            self.say()
        for _ in range(seconds // 10):
            clock.now += 10
            if self.on:
                self.say()

    def saved(self, name):
        return self.store._db.execute(
            "SELECT ts, value FROM readings WHERE entity = ? ORDER BY ts, rowid", (name,)
        ).fetchall()

    def history(self, hours=24, bucket=180):
        return history(self.store, clock.now - hours * 3600, clock.now, bucket)


def history(saved, start, end, bucket):
    """What the page gets."""
    edges = slots.edges(start, end, bucket)
    return saved.history(SENSORS, SWITCHES, edges[0], end, edges) | {"start": edges[0], "end": end}


print("the bars for the heat pump and the booster")
b = Board()
b.run(3600)
began = clock.now
b.run(3300, compressor=True)
check(b.history()["on"]["compressor"] == [[began, clock.now]], "55 minutes on is a bar of 55 minutes, up to now")
on = [t for t, v in b.saved("compressor") if v == 1]
longest = max(after - t for t, after in pairwise(on))
check(len(on) >= 11 and longest <= 310, f"saved every 5 minutes while it runs ({len(on)} times)")
stopped = clock.now
b.run(1800, compressor=False)
check(b.history()["on"]["compressor"] == [[began, stopped]], "and it ends when the heat pump stops")

b = Board()
b.run(600, compressor=True)
gone = clock.now
b.drop()
b.run(120)
back = clock.now
b.connect()
b.run(600)
check(
    b.history(1)["on"]["compressor"] == [[gone - 600, gone + 1], [back, clock.now]],
    "two minutes offline: the bar stops and starts again",
)
b.heater = False  # a board on a desk keeps its last on and off, and says nothing about it
n, quiet = len(b.saved("compressor")), clock.now
b.run(3600)
check(
    len(b.saved("compressor")) == n and b.history(2)["on"]["compressor"][-1][1] <= quiet + 10,
    "the heater goes quiet, the board doesn't: nothing is made up",
)

b = Board()
b.run(600, booster=True)
b.run(10, booster=False)
b.run(600, booster=True)
on = b.history(1)["on"]["booster"]
check(len(on) == 2 and on[1][0] - on[0][1] == 10, "off for only 10 seconds: that's in it too")

print("readings that don't change")
b = Board()
b.run(6 * 3600)
for hours, bucket in ((1, 60), (6, 60), (24, 180)):
    h = b.history(hours, bucket)
    want = len(range(max(h["start"], b.saved("tank_top")[0][0] // bucket * bucket), clock.now, bucket))
    check(
        all(len(h["series"][e]) == want for e in SENSORS + SWITCHES),
        f"{bucket // 60}-minute slots: none missing out of {want}",
    )
b.drop()
off = clock.now
b.run(1800)
b.connect()
b.run(1800)
h = b.history(2, 60)
missing = sorted(set(range(h["start"], clock.now, 60)) - {t for t, _ in h["series"]["tank_top"]})
check(
    len(missing) >= 28 and all(off - 60 < t < off + 1800 for t in missing),
    f"half an hour offline: {len(missing)} slots are missing, no others",
)

print("after a restart of the dashboard")
s = new_store()
hub = Hub(s)
hub.set_entities([Entity(1, "heater_timer_1", "Heater timer 1", "text_sensor")])
hub.set_link(connected=True, name="HWS bridge", version="1")
hub.set_state(1, "06:15 to 09:45, on")
hub.remember()
again = Hub(s)
again.recall()
check(
    again.entities["heater_timer_1"].state == "06:15 to 09:45, on" and not again.link["connected"],
    "it still knows what the board last said, and that it's old",
)
s.remember('{"from": "another version"}')
fresh = Hub(s)
fresh.recall()
check(fresh.entities == {}, "something it can't read is left alone")

print("against a slow and simple way of working it out, second by second")


def by_hand(saved, name, start, end, bucket, now):
    def get(e):
        return saved._db.execute("SELECT ts, value FROM readings WHERE entity = ? ORDER BY ts, rowid", (e,)).fetchall()

    every = sorted({t for e in SENSORS + SWITCHES for t, _ in get(e)})
    heard = set()
    for a, z in zip(every, [*every[1:], None], strict=True):
        if z is None:
            z = now if now - a <= 360 else a + 10
        elif z - a > 360:
            z = a + 10
        heard.update(range(a, z))
    for a, z in saved._db.execute("SELECT start, stop FROM offline"):
        heard.difference_update(range(a, z or now + 999))
    at = dict(get(name))  # the last one in a second wins
    alone = set()
    if name in SENSORS:  # longer than 6 minutes without a new one: only its first 10 seconds count
        for a, z in zip(sorted(at), [*sorted(at)[1:], now], strict=True):
            stop = next((t for t in range(a, z) if t not in heard), z)
            if stop - a > 360:
                alone.update(range(a + 10, z))
    rows, value = {}, None
    for t in range(min(every), end):
        value = at.get(t, value if t in heard else None)
        if value is not None and t in heard and t not in alone and t >= start:
            rows.setdefault(t // bucket * bucket, []).append(value)
    return {t: sum(v) / len(v) for t, v in rows.items()}


random.seed(1)
count = 0
for turn in range(12):
    clock.now = START + turn * 7
    b = Board()
    for _ in range(40):
        dice = random.random()
        if dice < 0.12 and b.on:
            b.drop()
            b.run(random.choice([20, 90, 400, 2400]))
            b.connect()
        elif dice < 0.2:
            b.heater = not b.heater
        b.run(
            random.choice([10, 20, 60, 300, 900]),
            tank_top=random.choice([50.0, 50.5, 62.0]),
            tank_bottom=random.choice([20.0, 21.5]),
            compressor=random.random() < 0.5,
            booster=random.random() < 0.3,
        )
    bucket = random.choice([60, 180, 600])
    a = START + random.choice([0, 3000, 7000])
    z = random.choice([clock.now, max(a + 1000, clock.now - 2000)])
    h = history(b.store, a, z, bucket)
    for name in SENSORS + SWITCHES:
        want, got = by_hand(b.store, name, h["start"], h["end"], bucket, clock.now), dict(h["series"][name])
        count += len(want)
        if set(want) != set(got) or any(abs(want[t] - got[t]) > 0.001 for t in want):
            check(False, f"turn {turn}, {name}: {len(want)} slots by hand, {len(got)} from the dashboard")
check(count > 1000, f"{count} slots compared")

sys.exit(f"{len(failed)} failed" if failed else print("all passed"))
