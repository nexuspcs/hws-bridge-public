#!/usr/bin/env python3
"""The real listening firmware, built for a computer, on a pretend serial line with a pretend heater at the other end.

Only the pins, the Wi-Fi and the encryption are different from what goes on the ESP32. The test connects the way Home
Assistant does and checks every reading, and that the firmware never says a word to the heater.

  pip install -r requirements.txt
  python3 tests/end_to_end.py        a few minutes, nearly all of it building

Linux or macOS.
"""

import asyncio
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

import aioesphomeapi

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORK = pathlib.Path(tempfile.mkdtemp(prefix="hws-bridge-"))
LINE = pathlib.Path(f"/tmp/hws-bridge-line-{os.getpid()}")        # ESPHome wants it one folder deep
PORT = 16053

# Takes the place of firmware/hws-bridge.yaml, which is all about the ESP32 and the Wi-Fi.
COMPUTER = f"""
esphome:
  name: hws-bridge
  friendly_name: HWS bridge
host:
api:
  port: {PORT}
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


def build():
    for header in (ROOT / "firmware").glob("*.h"):
        shutil.copy(header, WORK)
    (WORK / "hws-bridge.yaml").write_text(COMPUTER)
    text = (ROOT / "firmware/hws-bridge-listen.yaml").read_text()
    for what, instead in (
        (r"  rx_pin: GPIO20.*\n", f"  port: {LINE}\n"),
        (r"  - platform: gpio\n    id: rs485_dir\n    pin: GPIO10.*\n",
         "  - platform: template\n    id: rs485_dir\n    type: binary\n    write_action: []\n"),
    ):
        text, times = re.subn(what, instead, text)
        assert times == 1, f"{what!r} is in the listening firmware {times} times"
    (WORK / "listen.yaml").write_text(text)
    print("building", flush=True)
    done = subprocess.run(["esphome", "compile", "listen.yaml"], cwd=WORK, capture_output=True, text=True)
    if done.returncode:
        sys.exit(done.stdout[-4000:] + done.stderr[-4000:])
    return next(p for p in WORK.rglob("program") if p.is_file())


class Board:
    """What Home Assistant would show."""

    def __init__(self):
        self.shows, self.names, self.failed = {}, {}, 0
        self.client = aioesphomeapi.APIClient("127.0.0.1", PORT, None)

    async def connect(self):
        for _ in range(40):
            try:
                await self.client.connect(login=True)
                break
            except aioesphomeapi.APIConnectionError:
                await asyncio.sleep(0.5)
        self.names = {e.key: e.name for e in (await self.client.list_entities_services())[0]}
        self.client.subscribe_states(self.update)

    def update(self, state):
        if state.key in self.names:
            self.shows[self.names[state.key]] = None if getattr(state, "missing_state", False) else state.state

    async def check(self, what, seconds=45, **expected):
        expected = {name.replace("_", " "): value for name, value in expected.items()}

        def right(name, value):
            now = self.shows.get(name)
            return str(now).startswith(value) if isinstance(value, str) else now == value

        end = time.monotonic() + seconds
        while time.monotonic() < end and not all(right(*e) for e in expected.items()):
            await asyncio.sleep(0.2)
        wrong = {name: self.shows.get(name) for name, value in expected.items() if not right(name, value)}
        self.failed += bool(wrong)
        print(f"  {'FAIL' if wrong else 'ok  '}  {what}" + (f": it shows {wrong}" if wrong else ""), flush=True)


async def test(heater):
    board = Board()
    await board.connect()
    await board.check(
        "every reading arrives",
        Tank_top=58.5, Tank_bottom=55.0, Setpoint=60.0, Outside_air=24.0, Power=True, Compressor=False, Booster=False,
        Mode="Eco", Fault="None", Heater_timer_1="06:15 to 09:45, on", Heater_timer_2="22:00 to 23:30, off",
        Heater_bus="Good: ",
    )
    heater.numbers |= {2020: raw(41), 2021: raw(50), 2050: 1 << 8}
    await board.check("somebody has a shower, the heat pump starts", Tank_bottom=41.0, Tank_top=50.0, Compressor=True)
    heater.numbers |= {2050: 1 << 9, 2085: 1 << 8}
    await board.check("the booster, and a fault", Booster=True, Compressor=False, Fault="E01 high pressure")
    heater.numbers |= {1011: 0, 2050: 0, 2085: 0}
    await board.check("switched off at its own buttons", Power=False, Booster=False, Fault="None")
    heater.does = "mumbles"
    await board.check("nothing but rubbish on the line", Heater_bus="Garbled")
    heater.does = "nothing"
    await board.check("the line goes quiet", Heater_bus="Quiet")
    heater.does = "talks"
    await board.check("and it's back", Heater_bus="Good: ", Power=False, Tank_top=50.0)
    told = heater.was_told()
    board.failed += bool(told)
    print(f"  FAIL  it told the heater {told.hex()}" if told else "  ok    it never said a word to the heater")
    await board.client.disconnect()
    return board.failed


def main():
    program = build()
    heater = Heater()
    heater.start()
    with (WORK / "log.txt").open("w") as log:
        firmware = subprocess.Popen([program], stdout=log, stderr=log)
        try:
            failed = asyncio.run(test(heater))
        finally:
            firmware.terminate()
            firmware.wait()
            LINE.unlink()
    if failed:
        print((WORK / "log.txt").read_text()[-3000:])
        sys.exit(f"{failed} failed. Everything is still in {WORK}")
    shutil.rmtree(WORK)
    print("all passed")


if __name__ == "__main__":
    main()
