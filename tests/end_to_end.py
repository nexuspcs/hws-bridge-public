#!/usr/bin/env python3
"""The whole chain on one computer: a pretend heater, the real listening firmware and the real dashboard.

The firmware is built for this computer instead of the ESP32. Only the pins and the Wi-Fi are different from what goes on
the board. Every reading is checked twice: the way Home Assistant would read it, and in the dashboard. And the firmware must
never say a word to the heater.

  pip install -r requirements.txt -r dashboard/requirements.txt
  python3 tests/end_to_end.py        a few minutes, most of it building

Linux or macOS.
"""

import asyncio
import base64
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tty
import urllib.request

from aioesphomeapi import ZERO_NOISE_PSK, APIClient, APIConnectionError

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORK = pathlib.Path(tempfile.mkdtemp(prefix="hws-bridge-"))
LINE = pathlib.Path(f"/tmp/hws-bridge-line-{os.getpid()}")  # ESPHome wants it one folder deep
API, WEB = 16053, 18096
KEY = base64.b64encode(os.urandom(32)).decode()

# Takes the place of firmware/hws-bridge.yaml, which is all about the ESP32 and the Wi-Fi.
COMPUTER = f"""
esphome:
  name: hws-bridge
  friendly_name: HWS bridge
host:
api:
  port: {API}
  encryption:
    key: {KEY}
logger:
"""


def raw(celsius):
    return int(celsius * 2 + 60)


def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc.to_bytes(2, "little")


class Heater(threading.Thread):
    """Talks the way an iStore 270 L does: 9600 baud, eight FE bytes, then 189 bytes. All the numbers are made up."""

    def __init__(self):
        super().__init__(daemon=True)
        self.end, board = os.openpty()
        tty.setraw(self.end)
        tty.setraw(board)
        LINE.symlink_to(os.ttyname(board))
        self.does = "talks"
        self.numbers = {1011: 1, 1012: 2, 1104: raw(60), 2019: raw(24), 2020: raw(55), 2021: raw(58.5)}
        self.numbers |= dict(zip(range(1133, 1142), (0b0011, 6, 15, 9, 45, 22, 0, 23, 30), strict=True))

    def run(self):
        while True:
            for first in (1001, 1091, 2001):
                if self.does == "talks":
                    numbers = (self.numbers.get(r, 0) for r in range(first, first + 90))
                    message = bytes([99, 16, first >> 8, first & 255, 0, 90, 180])
                    message += b"".join(n.to_bytes(2, "big") for n in numbers)
                    self.say(b"\xfe" * 8 + message + crc16(message))
                elif self.does == "mumbles":
                    self.say(bytes(range(1, 120)))
                time.sleep(0.6)

    def say(self, data):
        for i in range(0, len(data), 12):
            os.write(self.end, data[i : i + 12])
            time.sleep(12 * 10 / 9600)

    def was_told(self):
        os.set_blocking(self.end, False)
        try:
            return os.read(self.end, 1000)
        except BlockingIOError:
            return b""


def build(name, computer):
    here = WORK / name
    here.mkdir()
    for header in (ROOT / "firmware").glob("*.h"):
        shutil.copy(header, here)
    (here / "hws-bridge.yaml").write_text(computer)
    text = (ROOT / "firmware/hws-bridge-listen.yaml").read_text()
    for what, instead in (
        (r"  rx_pin: GPIO20.*\n", f"  port: {LINE}\n"),
        (
            r"  - platform: gpio\n    id: rs485_dir\n    pin: GPIO10.*\n",
            "  - platform: template\n    id: rs485_dir\n    type: binary\n    write_action: []\n",
        ),
    ):
        text, times = re.subn(what, instead, text)
        assert times == 1, f"{what!r} is in the listening firmware {times} times"
    (here / "listen.yaml").write_text(text)
    print(f"building the one {name}", flush=True)
    done = subprocess.run(["esphome", "compile", "listen.yaml"], cwd=here, capture_output=True, text=True)
    if done.returncode:
        sys.exit(done.stdout[-4000:] + done.stderr[-4000:])
    return next(p for p in here.rglob("program") if p.is_file())


class Running:
    """The firmware and the dashboard."""

    def __init__(self):
        self.processes = {}

    def start(self, name, *command, **more):
        log = (WORK / f"{name}.txt").open("a")
        self.processes[name] = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, **more)

    def stop(self, name):
        process = self.processes.pop(name)
        process.kill()
        process.wait()

    def firmware(self, program):
        self.start("firmware", program, env=os.environ | {"HOME": str(WORK)})  # that's where it keeps a key it's given

    def dashboard(self, key):
        settings = {"HWS_HOST": "127.0.0.1", "HWS_PORT": str(API), "HWS_API_KEY": key, "HWS_DEMO": ""}
        command = f"-m uvicorn hwsdash.main:app --port {WEB} --log-level warning".split()
        env = os.environ | settings | {"HWS_DATA_DIR": str(WORK / "data")}
        self.start("dashboard", sys.executable, *command, cwd=ROOT / "dashboard", env=env)


def ask(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{WEB}{path}", timeout=5) as r:
        return json.loads(r.read())


def page():
    """What the dashboard shows, by name. Nothing while it's still starting."""
    try:
        return {e["name"]: e["state"] for e in ask("/api/state")["entities"]}
    except OSError:
        return {}


def link():
    try:
        return ask("/api/state")["link"]
    except OSError:
        return {"connected": None, "error": None}


async def client(key):
    """The way Home Assistant connects."""
    for _ in range(40):
        client = APIClient("127.0.0.1", API, None, noise_psk=key)
        try:
            await client.connect(login=True)
            return client
        except APIConnectionError:
            await asyncio.sleep(0.5)
    sys.exit("the firmware doesn't answer")


class Test:
    def __init__(self):
        self.shows, self.names, self.failed = {}, {}, 0

    async def watch(self, client):
        self.names = {e.key: e.name for e in (await client.list_entities_services())[0]}
        client.subscribe_states(self.update)

    def update(self, state):
        if state.key in self.names:
            self.shows[self.names[state.key]] = None if getattr(state, "missing_state", False) else state.state

    def say(self, ok, what, more=""):
        self.failed += not ok
        print(f"  {'ok  ' if ok else 'FAIL'}  {what}{'' if ok else more}", flush=True)

    async def check(self, what, seconds=45, **expected):
        expected = {name.replace("_", " "): value for name, value in expected.items()}

        def wrong():
            out = {}
            for who, shows in (("Home Assistant", self.shows), ("the dashboard", page())):
                for name, value in expected.items():
                    now = shows.get(name)
                    if not (str(now).startswith(value) if isinstance(value, str) else now == value):
                        out[f"{name} in {who}"] = now
            return out

        end = time.monotonic() + seconds
        while (left := wrong()) and time.monotonic() < end:
            await asyncio.sleep(0.3)
        self.say(not left, what, f": {left}")

    async def until(self, what, seconds, test):
        end = time.monotonic() + seconds
        while not (ok := test()) and time.monotonic() < end:
            await asyncio.sleep(0.5)
        self.say(ok, what)


async def run(t, heater, running, with_key, without):
    running.firmware(with_key)
    running.dashboard(KEY)
    home_assistant = await client(KEY)
    await t.watch(home_assistant)
    await t.check(
        "every reading arrives, in Home Assistant's way and in the dashboard",
        Tank_top=58.5,
        Tank_bottom=55.0,
        Setpoint=60.0,
        Outside_air=24.0,
        Power=True,
        Compressor=False,
        Booster=False,
        Mode="Eco",
        Fault="None",
        Heater_timer_1="06:15 to 09:45, on",
        Heater_timer_2="22:00 to 23:30, off",
        Heater_bus="Good: ",
    )
    heater.numbers |= {2020: raw(41), 2021: raw(50), 2050: 1 << 8}
    await t.check("somebody has a shower, the heat pump starts", Tank_bottom=41.0, Tank_top=50.0, Compressor=True)
    heater.numbers |= {2050: 1 << 9, 2085: 1 << 8}
    await t.check("the booster, and a fault", Booster=True, Compressor=False, Fault="E01 high pressure")
    heater.numbers |= {1011: 0, 2050: 0, 2085: 0}
    await t.check("switched off at its own buttons", Power=False, Booster=False, Fault="None")
    heater.does = "mumbles"
    await t.check("nothing but rubbish on the line", Heater_bus="Garbled")
    heater.does = "nothing"
    await t.check("the line goes quiet", Heater_bus="Quiet")
    heater.does = "talks"
    await t.check("and it's back", Heater_bus="Good: ", Power=False, Tank_top=50.0)

    now = int(time.time())
    history = ask(f"/api/history?start={now - 900}&end={now}")
    runs = {name: len(history["on"][name]) for name in ("compressor", "booster")}
    t.say(
        runs == {"compressor": 1, "booster": 1} and history["series"]["tank_top"],
        "the heat pump and the booster are in the history, once each",
        f": {runs}",
    )
    told = heater.was_told()
    t.say(not told, "the firmware never said a word to the heater", f": {told.hex()}")

    await home_assistant.disconnect()
    running.stop("firmware")
    await t.until("the board loses its power: the dashboard notices", 60, lambda: link()["connected"] is False)
    running.firmware(with_key)
    await t.until("it comes back: so does the dashboard", 60, lambda: link()["connected"])

    running.stop("firmware")
    running.stop("dashboard")
    running.firmware(without)
    running.dashboard("")
    await t.until(
        "a board without a key, like the ready-made one", 60, lambda: link()["connected"] and page()["Power"] is False
    )
    home_assistant = await client(ZERO_NOISE_PSK)
    await home_assistant.noise_encryption_set_key(KEY.encode())
    await t.until(
        "Home Assistant gives it a key: the page says so", 60, lambda: "wants a key" in (link()["error"] or "")
    )


def main():
    with_key = build("with a key", COMPUTER)
    without = build("without", COMPUTER.replace(f"    key: {KEY}\n", ""))
    heater, test, running = Heater(), Test(), Running()
    heater.start()
    try:
        asyncio.run(run(test, heater, running, with_key, without))
    finally:
        for name in list(running.processes):
            running.stop(name)
        LINE.unlink()
    if test.failed:
        for name in ("firmware", "dashboard"):
            print(f"--- {name}\n" + (WORK / f"{name}.txt").read_text()[-3000:])
        sys.exit(f"{test.failed} failed. Everything is still in {WORK}")
    shutil.rmtree(WORK)
    print("all passed")


if __name__ == "__main__":
    main()
