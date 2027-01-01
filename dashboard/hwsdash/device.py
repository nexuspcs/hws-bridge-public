"""The line to the board, over ESPHome's own API. It only reads: nothing in here can send anything.

The board says what it has (see firmware/hws-bridge-listen.yaml), and everything it has shows up on the page. The page
knows where to put the readings by their names, and lists whatever it doesn't know under "Other readings".
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from dataclasses import asdict, dataclass
from typing import Any

from aioesphomeapi import ZERO_NOISE_PSK, APIClient

from .store import Store

log = logging.getLogger("hwsdash.device")

KINDS = {"SensorInfo": "sensor", "BinarySensorInfo": "binary_sensor", "TextSensorInfo": "text_sensor"}
DIAGNOSTIC = {"wifi_signal", "uptime", "esphome_version"}
NOT_SAVED = {"uptime"}
TANK = {"tank_top", "tank_bottom"}

# A board that loses its power can't say goodbye. All there is to go by is that it has gone quiet. It normally says
# something every 5 to 10 seconds. So: quiet for PING seconds, and it's asked whether it's still there. No answer for 4.5
# times that long (the library's rule), and it's offline. That's about 30 seconds after a power cut.
PING = 5
RETRY = 15  # the longest wait, in seconds, before trying again while it's offline


@dataclass
class Entity:
    key: int
    id: str
    name: str
    kind: str
    unit: str = ""
    decimals: int | None = None
    diagnostic: bool = False
    state: Any = None
    updated: float | None = None


class Hub:
    """What's known right now. Tells every open page about changes, and saves the history."""

    def __init__(self, store: Store, demo: bool = False, **about: Any) -> None:
        self.store = store
        self.demo = demo
        self.about = about  # goes to the page as it is
        self.entities: dict[str, Entity] = {}
        self._by_key: dict[int, Entity] = {}
        self.link: dict[str, Any] = {
            "connected": False,
            "since": None,
            "last_seen": None,
            "error": None,
            "name": "",
            "version": "",
        }
        self._pages: set[asyncio.Queue] = set()

    # --- pages ----------------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._pages.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._pages.discard(q)

    def has(self, q: asyncio.Queue) -> bool:
        return q in self._pages

    def _tell(self, msg: dict) -> None:
        for q in list(self._pages):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                self._pages.discard(q)

    def snapshot(self) -> dict:
        return {
            "type": "snapshot",
            "demo": self.demo,
            "link": self.link,
            "entities": [asdict(e) for e in self.entities.values()],
        } | self.about

    # --- the board ------------------------------------------------------
    def set_link(self, **kw: Any) -> None:
        was, connected = self.link["connected"], kw.get("connected")
        if connected is not None and connected != was:
            kw.setdefault("since", time.time())
        if connected:
            self.store.came_back(time.time())
        lost = connected is False and was
        if lost:
            self.store.went_offline(kw["since"])
        self.link.update(kw)
        if lost:
            self.remember()
        self._tell({"type": "link", "link": self.link})

    def set_entities(self, entities: list[Entity]) -> None:
        self.entities = {e.id: e for e in entities}
        self._by_key = {e.key: e for e in entities}
        self._tell(self.snapshot())

    def set_state(self, key: int, value: Any, ts: float | None = None) -> None:
        e = self._by_key.get(key)
        if e is None:
            return
        now = ts or time.time()
        e.state, e.updated = value, now
        self.link["last_seen"] = now
        self._tell({"type": "state", "id": e.id, "state": value, "ts": now})
        if value is None or e.id in NOT_SAVED:
            return
        self._save(e, now)
        # ESPHome sends on and off only when they change. While the tank's own readings keep coming, they're still true, so
        # save them too. Not with just any message: if the heater goes quiet, the board keeps its last on and off.
        if e.id in TANK:
            for other in self.entities.values():
                if other.kind == "binary_sensor":
                    self._save(other, now)

    def _save(self, e: Entity, now: float) -> None:
        if e.kind == "sensor" and isinstance(e.state, (int, float)):
            self.store.record(e.id, float(e.state), int(now))
        elif e.kind == "binary_sensor" and isinstance(e.state, bool):
            self.store.record(e.id, float(e.state), int(now), once=True)

    # A restart of the dashboard while the board is off mustn't forget what it last said. Then the page would look as if the
    # heater had no timers.
    def remember(self) -> None:
        if self.demo or not self.link["last_seen"]:
            return
        self.store.remember(json.dumps({"link": self.link, "entities": [asdict(e) for e in self.entities.values()]}))

    def recall(self) -> None:
        raw = None if self.demo else self.store.remembered()
        if not raw:
            return
        try:
            old = json.loads(raw)
            entities = [Entity(**e) for e in old["entities"]]
            heard = old["link"]["last_seen"]
            self.link.update(last_seen=heard, since=heard, name=old["link"]["name"], version=old["link"]["version"])
        except (ValueError, KeyError, TypeError) as exc:  # written by another version
            log.warning("Couldn't use what the board last said: %s", exc)
            return
        self.entities = {e.id: e for e in entities}


def _entity(info: Any) -> Entity | None:
    kind = KINDS.get(type(info).__name__)
    if kind is None:  # a button, for example. This page only reads
        return None
    name = info.object_id or re.sub(r"[^a-z0-9_-]", "_", info.name.lower())  # "Tank top" is tank_top
    category = getattr(getattr(info, "entity_category", None), "name", "")
    return Entity(
        key=info.key,
        id=name,
        name=info.name,
        kind=kind,
        unit=getattr(info, "unit_of_measurement", "") or "",
        decimals=getattr(info, "accuracy_decimals", None) if kind == "sensor" else None,
        diagnostic=category in ("DIAGNOSTIC", "CONFIG") or name in DIAGNOSTIC,
    )


def _value(state: Any) -> Any:
    value = None if getattr(state, "missing_state", False) else getattr(state, "state", None)
    return None if isinstance(value, float) and math.isnan(value) else value


def in_words(exc: BaseException, host: str, key: str) -> str:
    """Why it can't be reached, for the page."""
    name, text = type(exc).__name__, str(exc)
    if name == "EncryptionPlaintextAPIError":
        return (
            "The board was built without encryption. It needs encryption: under api:, the way it is in hws-bridge.yaml"
        )
    if "Encryption" in name and not key:
        return (
            "The board wants a key. Put api_key from secrets.yaml into HWS_API_KEY. If it's the ready-made firmware, Home "
            "Assistant has given it a key of its own"
        )
    if "Encryption" in name:
        return "The key is wrong. HWS_API_KEY has to be the same as api_key in secrets.yaml"
    if "Errno 111" in text or "refused" in text.lower():
        return f"{host} refused the connection. Maybe the board is just restarting"
    if "Errno 113" in text or "Errno 101" in text or "unreachable" in text.lower():
        return (
            f"{host} can't be reached. Is the board on, and does your router let this computer talk to it on port 6053?"
        )
    if isinstance(exc, TimeoutError) or "Timeout" in name or "timed out" in text.lower():
        return f"No answer from {host}. Is the board on, and on the Wi-Fi?"
    if "Resolve" in name:
        return f"Nothing on this network is called {host}. Try its IP address"
    return f"{name}: {text[:160]}" if text else name


class EspLink:
    """Keeps one connection to the board, for ever."""

    def __init__(self, hub: Hub, host: str, port: int, api_key: str) -> None:
        self.hub, self.host, self.port, self.key = hub, host, port, api_key

    async def run(self) -> None:
        delay = PING
        said = None  # the last reason in the log: a board that's off all week shouldn't fill it
        while True:
            stopped = asyncio.Event()

            async def on_stop(_expected: bool, stopped: asyncio.Event = stopped) -> None:
                stopped.set()

            # a board that hasn't been given a key yet takes one that's all zeros
            key = self.key or ZERO_NOISE_PSK
            client = APIClient(self.host, self.port, None, noise_psk=key, client_info="hws-dashboard", keepalive=PING)
            try:
                await asyncio.wait_for(client.connect(on_stop=on_stop, login=True), 20)
                info = await client.device_info()
                entities = [e for e in map(_entity, (await client.list_entities_services())[0]) if e]
                self.hub.set_entities(entities)
                self.hub.set_link(
                    connected=True, error=None, name=info.friendly_name or info.name, version=info.esphome_version
                )
                log.info("Connected to %s, %d readings", self.host, len(entities))
                delay, said = PING, None
                client.subscribe_states(lambda state: self.hub.set_state(state.key, _value(state)))
                await stopped.wait()
                log.warning("The board stopped answering")
                # offline since it was last heard, not since somebody noticed
                heard = max(self.hub.link["last_seen"] or 0, self.hub.link["since"] or 0)
                self.hub.set_link(connected=False, error="It stopped answering", since=heard)
            except Exception as exc:
                why = in_words(exc, self.host, self.key)
                if why != said:
                    log.warning("No connection: %s. Trying again every %d seconds or so", why, RETRY)
                    said = why
                self.hub.set_link(connected=False, error=why)
            finally:
                with contextlib.suppress(Exception):
                    await client.disconnect(force=True)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RETRY)
