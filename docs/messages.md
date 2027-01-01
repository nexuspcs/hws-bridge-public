# What the heater says

This is what my heater says on the plug its Wi-Fi dongle uses. Other owners worked most of it out, and it matched mine number for number.

## The line

- RS485, 9600 baud, 8 data bits, no parity, 1 stop bit
- Modbus RTU
- On my plug: red is 12 volts, black is ground, white is A, yellow is B. Green and yellow is earth, and I don't use it

The controller sends all of this by itself, with or without a dongle. Nobody has to ask.

## The messages

There are three kinds, 189 bytes each, and mine sends 4 or 5 messages every 10 seconds. Each one is a "write 90 registers" message (function 16) to address 99. The high byte comes first, and a CRC-16/MODBUS checksum is at the end, low byte first.

| Starts with | Registers | Holds |
|---|---|---|
| `63 10 07 D1 00 5A B4` | 2001 to 2090 | Live readings, what's running, faults |
| `63 10 03 E9 00 5A B4` | 1001 to 1090 | Settings |
| `63 10 04 43 00 5A B4` | 1091 to 1180 | Settings and timers |

![One message taken apart. Three of its numbers are the air outside, the bottom and the top of the tank.](images/one-message.svg)

The numbers in the drawing are made up. Mine puts eight `FE` bytes in front of every message. After it's switched on, it sends only `FE` bytes for about 42 seconds, so the firmware says "Garbled" until the first real message. That's normal.

## The registers this code reads

A temperature is (number - 60) / 2, in degrees.

| Register | What it is |
|---|---|
| 1011 | On or off. On doesn't mean that it's heating |
| 1012 | Mode: 0 Intelligent, 2 Eco, 3 Hybrid, 4 High demand, 7 Vacation, 8 Boost. I've only seen Eco |
| 1104 | The target temperature |
| 1133 | Which timers are on. Bits 0 and 1 are the on and off time of Timer 1, bits 2 and 3 those of Timer 2 |
| 1134 to 1141 | Timer 1's on hour, on minute, off hour, off minute, then the same for Timer 2 |
| 2019 | The air outside |
| 2020 | The bottom of the tank |
| 2021 | The top of the tank |
| 2050 | Bit 8 is the heat pump, bit 9 the booster |
| 2085 | Faults, one bit each |

- **The timers are the best proof that you're reading it right.** 62 degrees could be anything. Your own odd hours and minutes, all in a row, can't be luck.
- **The tank's numbers flicker** between two of the sensor's steps, 62.5 and 64.0 on mine, while the heater's own display stands still. `steady()` in `hws_listen.h` takes that out. A shower still shows within seconds.
- **The timers go by the heater's own clock,** and mine loses time.

## If yours doesn't match

Leave it on for 10 minutes and save the log.

- `RAW` is a message it knows.
- `HEARD` is everything it heard while it says "Garbled", with the pause before each message.
- `OTHER` is any other proper message. With a dongle plugged in alongside, that's the dongle.
- `JUNK` is what was left over.

Then change one thing on the heater's own buttons, a timer's minute for example, and see which number moves. The numbers that drift while the tank heats up are the temperatures.

**Don't post a log that was recorded with the maker's dongle plugged in.** The dongle's own key for the maker's cloud can be in it.
