# What the heater says

This is what my iStore 270 L says on the plug its Wi-Fi dongle uses. Other owners worked most of it out, and it matched mine number for number. [Who found what](#who-found-what) is at the end.

## The line

- RS485, 9600 baud, 8 data bits, no parity, 1 stop bit
- Modbus RTU
- Red is 12 volts, black is ground, white is A, yellow is B. Green and yellow is earth, and I don't use it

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
| 2085 | Faults, one bit each. Their names are in [`hws_listen.h`](../firmware/hws_listen.h) |

- **The timers are the best proof that you're reading it right.** 62 degrees could be anything. Your own odd hours and minutes, all in a row, can't be luck.
- **The tank's numbers flicker** between two of the sensor's steps, 62.5 and 64.0 on mine, while the heater's own display stands still. `steady()` in `hws_listen.h` takes that out. A shower still shows within seconds.
- **The timers go by the heater's own clock,** and mine loses time.

## More that's in there

This code doesn't use these yet. They're all temperatures or states, and nothing here is for changing.

| Register | What it is |
|---|---|
| 1106 | How far the bottom of the tank has to fall below the target before the heat pump starts again. Mine says 11 degrees, and it does start at 51 when the target is 62 |
| 2015 | On or off again. It changes a few seconds before 1011 does |
| 2022, 2023, 2028 | The cold coil, the gas going into the compressor and the gas coming out |
| 2051 | Bit 0 is "target reached", bit 1 "dongle online", bit 2 defrosting |

## If yours doesn't match

Leave it on for 10 minutes and save the log.

- `RAW` is a message it knows.
- `HEARD` is everything it heard while it says "Garbled", with the pause before each message.
- `OTHER` is any other proper message. With a dongle plugged in alongside, that's the dongle.
- `JUNK` is what was left over.

Then change one thing on the heater's own buttons, a timer's minute for example, and see which number moves. The numbers that drift while the tank heats up are the temperatures.

**Don't post a log that was recorded with the maker's dongle plugged in.** The dongle's own key for the maker's cloud can be in it.

## Who found what

| What | Who |
|---|---|
| The iStore 270 L can be read on its yellow and white wires, without opening it. Both tank temperatures work | Steve61, in the [Home Assistant forum](https://community.home-assistant.io/t/implementation-of-aqua-temp-controller/230400/163) |
| White is A and yellow is B | The wiring diagram in [echopin664/EVO270-1-HWS](https://github.com/echopin664/EVO270-1-HWS). [sjtrny](https://github.com/sjtrny/esphome-hw211) and [Darksplat](https://github.com/Darksplat/EVOHeat-EVO270-ESP32-Modbus) have it too |
| It talks by itself, and what the three messages look like | Recordings by [tjhowse](https://github.com/tjhowse/evoheat_modbus) from an EvoHeat and [arnkit](https://github.com/arnkit/tesy-bwwp-ha) from a Tesy |
| What the registers mean | The maker's list, in English in [sjtrny/esphome-hw211](https://github.com/sjtrny/esphome-hw211). The newer controller's own ones, like 2015 and 2028, in [arnkit/tesy-bwwp-ha](https://github.com/arnkit/tesy-bwwp-ha/blob/main/docs/registers.md) |
| The eight `FE` bytes, the 42 seconds, the flicker, and everything that says "mine" | Me, on my own heater |

Two controllers speak this language: an older one called HW211 and a newer one called PC1006. Mine looks like the newer one. Both use the same numbers for everything this code reads.
