"""A made-up heater, so the page can be tried without one: HWS_DEMO=1."""

from __future__ import annotations

import asyncio
import math
import random
import time
from dataclasses import replace
from typing import Any

from .clock import local
from .device import Entity, Hub

ENTITIES = [
    Entity(1, "tank_top", "Tank top", "sensor", "°C", 1),
    Entity(2, "tank_bottom", "Tank bottom", "sensor", "°C", 1),
    Entity(3, "setpoint", "Setpoint", "sensor", "°C", 0),
    Entity(4, "outside_air", "Outside air", "sensor", "°C", 1),
    Entity(5, "power", "Power", "binary_sensor"),
    Entity(6, "compressor", "Compressor", "binary_sensor"),
    Entity(7, "booster", "Booster", "binary_sensor"),
    Entity(8, "mode", "Mode", "text_sensor"),
    Entity(9, "fault", "Fault", "text_sensor"),
    Entity(10, "heater_timer_1", "Heater timer 1", "text_sensor"),
    Entity(11, "heater_timer_2", "Heater timer 2", "text_sensor"),
    Entity(12, "heater_bus", "Heater bus", "text_sensor", diagnostic=True),
    Entity(13, "wifi_signal", "WiFi signal", "sensor", "dBm", 0, diagnostic=True),
    Entity(14, "uptime", "Uptime", "sensor", "s", 0, diagnostic=True),
    Entity(15, "esphome_version", "ESPHome version", "text_sensor", diagnostic=True),
]
SETPOINT = 60.0
ON, OFF = "06:15", "21:45"  # its Timer 1
VERSION = "2026.12.2 (made up)"


def half(celsius: float) -> float:
    return round(celsius * 2) / 2  # the heater counts in half degrees


class Tank:
    """Cools down slowly, loses hot water to showers, and gets heated up again."""

    def __init__(self) -> None:
        self.top, self.bottom, self.air = 58.0, 46.0, 22.0
        self.power, self.compressor, self.booster = True, False, False
        self.showers: list[tuple[float, float]] = []  # from when to when
        self._day = None

    def _plan(self, t: float) -> None:
        now = local(t)
        if now.date() == self._day:
            return
        self._day = now.date()
        midnight = t - (now.hour * 3600 + now.minute * 60 + now.second)
        for hour, minutes in ((7, 10), (7.6, 7), (19.5, 15), (21, 5)):
            start = midnight + hour * 3600 + random.uniform(-1800, 1800)
            self.showers.append((start, start + minutes * 60 * random.uniform(0.7, 1.3)))
        self.showers = [s for s in self.showers if s[1] > t - 86400]

    def step(self, t: float, seconds: float) -> None:
        self._plan(t)
        now = local(t)
        self.air = 19 + 6 * math.sin((now.hour + now.minute / 60 - 9) / 24 * 2 * math.pi)
        self.top -= (self.top - self.air) * 0.000004 * seconds
        self.bottom -= (self.bottom - self.air) * 0.000006 * seconds
        if any(start <= t < end for start, end in self.showers):
            self.bottom -= 0.022 * seconds
            self.top -= 0.004 * seconds
        self.power = ON <= f"{now:%H:%M}" < OFF
        # the bottom ends a few degrees cooler, and a small tolerance keeps it from starting again at once
        if self.compressor:
            self.compressor = self.power and (self.bottom < SETPOINT - 3.5 or self.top < SETPOINT - 0.2)
        else:
            self.compressor = self.power and (self.top < SETPOINT - 6 or self.bottom < SETPOINT - 18)
        self.booster = self.booster and self.power
        if self.compressor:
            self.bottom += 13 / 3600 * seconds
            self.top += 4 / 3600 * seconds
        if self.booster:
            self.top += 18 / 3600 * seconds
            self.booster = self.top < SETPOINT - 0.1
        self.top = min(self.top, SETPOINT)
        self.bottom = max(min(self.bottom, SETPOINT - 3), 12.0)
        if self.bottom > self.top:
            self.top = self.bottom = (self.top + self.bottom) / 2


class DemoLink:
    """Looks like EspLink from the outside."""

    def __init__(self, hub: Hub) -> None:
        self.hub, self.tank, self.started = hub, Tank(), time.time()

    def _values(self, t: float) -> dict[str, Any]:
        return {
            "tank_top": half(self.tank.top),
            "tank_bottom": half(self.tank.bottom),
            "setpoint": SETPOINT,
            "outside_air": half(self.tank.air),
            "power": self.tank.power,
            "compressor": self.tank.compressor,
            "booster": self.tank.booster,
            "mode": "Eco",
            "fault": "None",
            "heater_timer_1": f"{ON} to {OFF}, on",
            "heater_timer_2": "22:00 to 23:30, off",
            "heater_bus": "Good: 4 messages in 10 s",
            "wifi_signal": float(round(-52 + random.uniform(-3, 3))),
            "uptime": float(int(t - self.started)),
            "esphome_version": VERSION,
        }

    def _say(self, hub: Hub, t: float) -> None:
        """The way the board does it: sensors every time, the rest only when it changes."""
        for name, value in self._values(t).items():
            e = hub.entities[name]
            if name == "wifi_signal" and t % 60 >= 10 and e.state is not None:  # once a minute
                continue
            if e.kind == "sensor" or e.state != value:
                hub.set_state(e.key, value, t)

    def _past(self, days: int = 14) -> None:
        """Two weeks of history, saved by the same code as the real thing. The board was offline twice, and the booster ran
        three times."""
        if not self.hub.store.is_empty():
            return
        now = time.time()
        t = now - days * 86400
        gone = [(now - 5 * 86400, now - 5 * 86400 + 7 * 3600), (now - 9 * 3600, now - 9 * 3600 + 25 * 60)]
        four = now - (local(now).hour * 60 + local(now).minute - 16 * 60) % 1440 * 60  # the last time it was 4 pm
        boosts = [four - 9 * 86400, four - 2 * 86400, four]
        self.tank.showers.append((now - 45 * 60, now - 31 * 60))  # so there's something going on when the page opens
        past = None
        while t < now:
            self.tank.step(t, 10)
            if boosts and t >= boosts[0]:
                boosts.pop(0)
                self.tank.top = min(self.tank.top, SETPOINT - 12)
                self.tank.booster = True
            if any(a <= t < b for a, b in gone):
                if past:
                    past.store.went_offline(t - 10)
                    past = None
            else:
                if past is None:
                    past = Hub(self.hub.store, demo=True)
                    past.store.came_back(t)
                    past.set_entities([replace(e) for e in ENTITIES])
                self._say(past, t)
            t += 10

    async def run(self) -> None:
        await asyncio.to_thread(self._past)
        self.hub.set_entities([replace(e) for e in ENTITIES])
        self.hub.set_link(connected=True, error=None, name="HWS bridge", version=VERSION)
        last = time.time()
        while True:
            now = time.time()
            self.tank.step(now, (now - last) * 6)  # six times as fast, so there's something to see
            last = now
            self._say(self.hub, now)
            await asyncio.sleep(5)
