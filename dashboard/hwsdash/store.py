"""The history, in SQLite.

One narrow table: when, which reading, and its value. On is 1 and off is 0. To keep the file small, a reading is saved when
it changes or once every KEEPALIVE seconds, and a temperature never more often than every MIN_GAP seconds. On and off are
always saved, because the board sends each change only once.

Reading it back, a value stands until the next one. But it never stands through a time when nothing was heard from the
heater: the board was offline (the table `offline`), or no reading came for HOLD seconds.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

MIN_GAP = 30  # seconds between writes for one entity
KEEPALIVE = 300  # write unchanged values at least this often
HOLD = KEEPALIVE + 60  # longer than this between two readings, and nothing was heard in between
BEAT = 10  # the board sends its readings this often: how long the last one before a silence stands


class Store:
    def __init__(self, path: Path, retention_days: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS readings (ts INTEGER NOT NULL, entity TEXT NOT NULL, value REAL NOT NULL)"
        )
        self._db.execute("CREATE INDEX IF NOT EXISTS readings_entity_ts ON readings(entity, ts)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS last_heard (one INTEGER PRIMARY KEY CHECK (one = 1), body TEXT NOT NULL)"
        )
        # no stop: it still is
        self._db.execute("CREATE TABLE IF NOT EXISTS offline (start INTEGER NOT NULL, stop INTEGER)")
        self._db.commit()
        self._lock = threading.Lock()
        # The chart reads through a line of its own, so that a long range never holds up what's being saved.
        self._reader = sqlite3.connect(path, check_same_thread=False)
        self._read_lock = threading.Lock()
        self._last: dict[str, tuple[int, float]] = {}
        self._retention = retention_days * 86400

    def close(self) -> None:
        """Puts the last few readings into the one file, so a copy of it is complete."""
        with self._read_lock, self._lock:
            self._reader.close()
            self._db.close()

    def is_empty(self) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM readings LIMIT 1").fetchone() is None

    def remember(self, body: str) -> None:
        """What the board last said, all of it. One row, written over each time."""
        with self._lock:
            self._db.execute(
                "INSERT INTO last_heard VALUES (1, ?) ON CONFLICT(one) DO UPDATE SET body = excluded.body", (body,)
            )
            self._db.commit()

    def remembered(self) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT body FROM last_heard").fetchone()
        return row[0] if row else None

    def record(self, entity: str, value: float, ts: int | None = None, once: bool = False) -> None:
        """once: the board sends this only when it changes (on/off), so a change that isn't written now never will be."""
        now = int(ts if ts is not None else time.time())
        prev = self._last.get(entity)
        if prev is not None:
            prev_ts, prev_val = prev
            if value == prev_val:
                if now - prev_ts < KEEPALIVE:
                    return
            elif not once and now - prev_ts < MIN_GAP:
                return
        self._last[entity] = (now, value)
        with self._lock:
            self._db.execute(
                "INSERT INTO readings(ts, entity, value) VALUES (?, ?, ?)",
                (now, entity, float(value)),
            )
            self._db.commit()

    def went_offline(self, heard: float) -> None:
        """The board was last heard at `heard`."""
        with self._lock:
            if self._db.execute("SELECT 1 FROM offline WHERE stop IS NULL").fetchone() is None:
                self._db.execute("INSERT INTO offline(start, stop) VALUES (?, NULL)", (int(heard) + 1,))
                self._db.commit()

    def came_back(self, ts: float) -> None:
        self._last.clear()  # write everything again, so the history knows straight away how things are now
        with self._lock:
            self._db.execute("UPDATE offline SET stop = MAX(start, ?) WHERE stop IS NULL", (int(ts),))
            self._db.commit()

    def first(self, entities: list[str]) -> int | None:
        """When the oldest saved reading of any of these is from."""
        with self._read_lock:
            found = [
                self._reader.execute("SELECT MIN(ts) FROM readings WHERE entity = ?", (e,)).fetchone()[0]
                for e in entities
            ]
        return min((ts for ts in found if ts is not None), default=None)

    def history(
        self, sensors: list[str], switches: list[str], start: int, end: int, edges: list[int] | None = None
    ) -> dict:
        """What was saved between start and end.

        With edges: an average over time for each slot from one edge to the next. A slot is missing only if nothing is known
        about any of it. Without: the saved readings themselves, and in "held" from when to when each value stood.
        "on" has the exact times at which each switch was on. Sensors are sent all the time, switches only when they change.
        """
        now = int(time.time())
        end = min(end, now)
        rows, alive = self._read(sensors, switches, start, end, now)
        out: dict = {"series": {}, "on": {}}
        if edges is None:
            out["held"] = {}
            # a row for every reading, and one for each time the board went quiet
            times = {ts for r in rows.values() for ts, _ in r if start <= ts <= end}
            times.update(b for _, b in alive if start <= b < end)
            out["times"] = sorted(times)
        for ent, r in rows.items():
            held = _held(r, alive, now, HOLD if ent in sensors else None)
            if edges is None:
                out["series"][ent] = [[ts, v] for ts, v in r if start <= ts <= end]
                out["held"][ent] = [[max(a, start), min(b, end), v] for a, b, v in held if a <= end and b > start]
            else:
                out["series"][ent] = _averages(held, edges)
            if ent in switches:
                out["on"][ent] = _on(held, start, end)
        return out

    def _read(self, sensors: list[str], switches: list[str], start: int, end: int, now: int):
        rows: dict[str, list[tuple[int, float]]] = {}
        with self._read_lock:
            for ent in sensors + switches:
                rows[ent] = self._reader.execute(
                    "SELECT ts, value FROM readings WHERE entity = ? AND ts BETWEEN ? AND ? ORDER BY ts, rowid",
                    (ent, start - HOLD, end + HOLD),
                ).fetchall()
            for ent in switches:  # how it was when the range began: it may have been switched long before
                before = self._reader.execute(
                    "SELECT ts, value FROM readings WHERE entity = ? AND ts < ? ORDER BY ts DESC, rowid DESC LIMIT 1",
                    (ent, start - HOLD),
                ).fetchone()
                if before:
                    rows[ent].insert(0, before)
            first = min((r[0][0] for r in rows.values() if r), default=start)
            heard: set[int] = set()
            if first < start - HOLD:  # was anything heard all the way from there?
                for ent in sensors:
                    heard.update(
                        ts
                        for (ts,) in self._reader.execute(
                            "SELECT ts FROM readings WHERE entity = ? AND ts BETWEEN ? AND ?",
                            (ent, first, start - HOLD),
                        )
                    )
            offline = self._reader.execute(
                "SELECT start, COALESCE(stop, ?) FROM offline WHERE start <= ? AND COALESCE(stop, ?) >= ? ORDER BY start",
                (now + HOLD, end, now + HOLD, first),
            ).fetchall()
        for r in rows.values():
            heard.update(ts for ts, _ in r)
        return rows, _alive(sorted(heard), offline, now)

    def everything(self, size: int = 5000):
        """Every saved reading in the order it was saved, a few thousand at a time."""
        with self._read_lock:
            last = self._reader.execute("SELECT MAX(rowid) FROM readings").fetchone()[0] or 0
        at = 0
        while at < last:
            with self._read_lock:
                rows = self._reader.execute(
                    "SELECT rowid, ts, entity, value FROM readings WHERE rowid > ? AND rowid <= ? ORDER BY rowid LIMIT ?",
                    (at, last, size),
                ).fetchall()
            if not rows:
                return
            at = rows[-1][0]
            yield [r[1:] for r in rows]

    def prune(self) -> int:
        cutoff = int(time.time()) - self._retention
        with self._lock:
            cur = self._db.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
            self._db.execute("DELETE FROM offline WHERE stop < ?", (cutoff,))
            self._db.commit()
            return cur.rowcount


def _alive(heard: list[int], offline: list[tuple[int, int]], now: int) -> list[tuple[int, int]]:
    """From when to when the heater was being heard."""
    spans: list[list[int]] = []
    for ts in heard:
        if spans and ts - spans[-1][1] <= HOLD:
            spans[-1][1] = ts
        else:
            spans.append([ts, ts])
    if spans:
        for s in spans:
            s[1] += BEAT
        if now - heard[-1] <= HOLD:
            spans[-1][1] = now
    out = []
    for a, b in spans:
        for off, back in offline:
            if back <= a or off >= b:
                continue
            if off > a:
                out.append((a, off))
            a = max(a, back)
        if a < b:
            out.append((a, b))
    return out


def _held(
    rows: list[tuple[int, float]], alive: list[tuple[int, int]], now: int, hold: int | None
) -> list[tuple[int, int, float]]:
    """(from, to, value) for each saved value: until the next one, or until the heater wasn't heard any more.

    hold: how long a sensor can go without a new value before it's taken as not read.
    """
    out, k = [], 0
    for i, (ts, v) in enumerate(rows):
        while k < len(alive) and alive[k][1] <= ts:
            k += 1
        if k == len(alive) or ts < alive[k][0]:
            continue
        until = min(rows[i + 1][0] if i + 1 < len(rows) else now, alive[k][1])
        if hold is not None and until - ts > hold:
            until = ts + BEAT
        if until > ts:
            out.append((ts, until, v))
    return out


def _averages(held: list[tuple[int, int, float]], edges: list[int]) -> list[list[float]]:
    total, known = [0.0] * len(edges), [0] * len(edges)
    k, last = 0, len(edges) - 1
    for a, b, v in held:
        a, b = max(a, edges[0]), min(b, edges[last])
        while a < b:
            while edges[k + 1] <= a:
                k += 1
            stop = min(b, edges[k + 1])
            total[k] += v * (stop - a)
            known[k] += stop - a
            a = stop
    return [[edges[i], round(total[i] / known[i], 3)] for i in range(last) if known[i]]


def _on(held: list[tuple[int, int, float]], start: int, end: int) -> list[list[int]]:
    out: list[list[int]] = []
    for a, b, v in held:
        a, b = max(a, start), min(b, end)
        if v < 0.5 or a >= b:
            continue
        if out and out[-1][1] == a:
            out[-1][1] = b
        else:
            out.append([a, b])
    return out
