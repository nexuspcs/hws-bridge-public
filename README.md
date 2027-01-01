# HWS bridge

Reads a heat pump water heater through the plug its Wi-Fi dongle uses, with an ESP32 and an RS485 module. No cloud, and the heater never gets opened.

![With the dongle, the heater talks to the maker's cloud and the maker's app. With my board, it talks to my board, my server and my page.](docs/images/how-it-fits.svg)

The maker's app for my water heater kept saying "Offline" while the heater was on and hot. It turned out that the heater says everything about itself on that plug, all the time, to whoever is listening. So I built a board that listens.

This is the listening part: the firmware, its tests and the wiring.

## What it shows

- The temperature at the top and the bottom of the tank, the target, and the air outside
- Whether it's on, whether the heat pump or the booster is running, and the mode
- The heater's own two timers
- Faults, in words

You see all of it on the board's own page at `http://hws-bridge.local`. It's a normal ESPHome board, so Home Assistant should find it by itself too. I haven't tried that, because I use a page of my own.

Every 10 seconds it also says in plain words how the wiring is doing:

| It says | It means |
|---|---|
| Good | It's reading messages |
| Quiet | Nothing on the line |
| Swapped | The two data wires are the wrong way round |
| Stuck low | The module has no power, or a wire is off |
| Garbled | There's data, but nothing it knows |

When something you've just soldered doesn't work, "Swapped" can save you an evening.

## Will it work with yours?

I've tried it on one heater, mine. It's a 270 litre heat pump, and I'm not naming it here. Yours may well speak the same language if its dongle hangs on a plug outside the case with five wires: 12 volts, ground, two for data and earth.

The firmware will tell you. If it says "Good" and the temperatures match the heater's own display, it does. If it says "Garbled" and your wiring is right, the log holds a recording of what your heater says instead. What mine says is in [docs/messages.md](docs/messages.md).

## Before you start

- **Never open the heater.** There's mains power in it, and many have a flammable refrigerant. If the only way in is through the case, stop there.
- **Turn it off at the switchboard** before you plug or unplug anything.
- **Measure before you wire.** Another heater can have 12 volts on another pin.
- **Keep the maker's dongle in one piece,** so you can always go back.
- This is what I did, not a guide. It's unofficial, it has nothing to do with the maker, and I don't know what they'd say about the warranty.

## How to use it

1. Build the rehearsal on a breadboard: [docs/build.md](docs/build.md). A second RS485 module plays the heater, so a mistake at the desk costs you a jumper wire.
2. Copy `secrets.example.yaml` to `secrets.yaml` and fill it in.
3. `esphome run hws-bridge-rehearsal.yaml`, and wait for "Good".
4. `esphome run hws-bridge-selftest.yaml`, and wait for "69 of 69".
5. `esphome run hws-bridge-listen.yaml`, take the second module off, and go to the heater.

It needs [ESPHome](https://esphome.io) 2026.12 or newer.

## What's in here

| File | What it is |
|---|---|
| `hws-bridge-listen.yaml` | For the heater. It only ever listens |
| `hws-bridge-rehearsal.yaml` | For the desk, with a pretend heater |
| `hws-bridge-selftest.yaml` | For the desk. 69 checks, then random messages until you unplug it |
| `hws-bridge.yaml` | What they share: Wi-Fi, clock, the board's own page |
| `hws_listen.h` | The part that understands the heater |
| `hws_selftest.h` | The 69 checks |
| `tests/` | The same code, tested on a computer |
| `docs/` | The wiring, and what the messages mean |

## What isn't in here

**Sending.** My own board also turns the heater on and off and sets its timers. I've left that code out. A wrong number in the wrong place can change the settings that keep the water safe, and I've only tried it on one heater.

**My dashboard.** It comes here once it's finished.

## Tests

`tests/run.sh` needs nothing but `g++`. It plays the line bit by bit, with the wires swapped, a lead off, a bad joint and a dongle talking in between, and checks what the code says about each.

## Who did what

I used Claude as a tool on this one, to help write and debug the code and to plan the wiring. The idea, the decisions, the soldering and the testing at the heater were mine.

## Credit

Other owners of similar heaters had already recorded the messages, worked out most of what the numbers mean, and published it. Without them this would have taken a lot longer. I can't link them here without naming the heater.

The firmware stands on [ESPHome](https://esphome.io).

## Licence

[MIT](LICENSE). Use it at your own risk.
