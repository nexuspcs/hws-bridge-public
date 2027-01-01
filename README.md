# HWS bridge

**My iStore 270 L heat pump water heater, read straight from its own plug. No cloud, no app, and the heater never gets opened.**

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
[![Lint](../../actions/workflows/lint.yml/badge.svg)](../../actions/workflows/lint.yml)
[![ESPHome 2026.12 or newer](https://img.shields.io/badge/ESPHome-2026.12%2B-1d1d1d)](https://esphome.io)
[![For the ESP32-C3](https://img.shields.io/badge/board-ESP32--C3-c0392b)](docs/build.md)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-2b6cb0)](LICENSE)

<p align="center"><img src="docs/images/board.jpg" width="720" alt="A homemade circuit board on a stone bench. A small black ESP32 board, a blue RS485 module with an orange and a yellow wire, and a power converter with a silver capacitor sit on an orange board full of holes."></p>

The iStore app kept saying "Offline" while the heater was on and hot. It turned out that the heater says everything about itself on the plug its Wi-Fi dongle uses, all the time, to whoever is listening. So I built a board that listens, and a page that shows what it hears. The board is a small ESP32 and an RS485 module with [ESPHome](https://esphome.io) on it. The page runs in Docker on a computer at home.

How I got there, with the photos and everything that went wrong, is [on my blog](https://coatesy.au/blog/heat-pump-hot-water-esp32).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.png">
    <img src="docs/images/dashboard-light.png" width="720" alt="The page on a computer. A drawing of the tank is orange at the top and blue at the bottom, next to its two temperatures. Below it, a graph of the last 24 hours shows each shower as a dip.">
  </picture>
  <br><em>The page, with made-up data. Somebody has just had a shower.</em>
</p>

**Jump to:** [Will it work with yours?](#will-it-work-with-yours) | [Before you start](#before-you-start) | [Get it running](#get-it-running) | [How it works](#how-it-works) | [Credits](#who-worked-it-out-first)

## What you get

| Reading | What it is |
|---|---|
| **Tank top**, **Tank bottom** | The water, in degrees |
| **Setpoint**, **Outside air** | The target, and the air around the heater |
| **Power**, **Mode** | Whether it's switched on, and Eco, Hybrid and so on |
| **Compressor**, **Booster** | Whether the heat pump or the element is heating right now |
| **Heater timer 1**, **Heater timer 2** | The heater's own timers, like "06:15 to 09:45, on" |
| **Fault** | In words, with the heater's own code |
| **Heater bus** | How the wiring is doing, in plain words |

[The dashboard](docs/dashboard.md) shows all of it and keeps the history. You can do without it, because the readings are on the board's own page at `http://hws-bridge.local` too. It's a normal ESPHome device, so Home Assistant should find it by itself. I haven't tried that, because I use the dashboard.

Every 10 seconds the board also sums up what it heard, in one line of its log.

```
Good: 4 messages in 10 s. Tank top 58.5, bottom 55.0, air 24.0
| setpoint 60.0, power on, mode Eco | heat pump off, booster off | faults: None
```

**Heater bus** is there for the moment when something you've just soldered doesn't work:

| It says | It means |
|---|---|
| Good | It's reading messages |
| Quiet | Nothing on the line |
| Swapped | The two data wires are the wrong way round |
| Stuck low | The module has no power, or a wire is off |
| Garbled | There's data, but nothing it knows |

What to do about each one is in [docs/troubleshooting.md](docs/troubleshooting.md).

## Will it work with yours?

| Heater | Does it work? |
|---|---|
| iStore 270 L, the R290 one | **Yes.** That's mine |
| EvoHeat EVO270 | Not tried. It reads [a recording from one](https://github.com/tjhowse/evoheat_modbus) without trouble |
| Tesy Aquathermica Pro | Not tried. It reads [recordings from one](https://github.com/arnkit/tesy-bwwp-ha) too |
| Another one | Maybe, if its dongle hangs on a plug outside the case with five wires: 12 volts, ground, two for data and earth |

The firmware tells you within a minute. If it says "Good" and the temperatures match the heater's own display, it works. If it says "Garbled" and your wiring is right, the log holds a recording of what your heater says instead. [Tell me either way](../../issues/new/choose), and I'll put it in this table.

This is what mine looks like. The plug was wrapped in black tape.

| The display | The plug, with the dongle's half in red |
|---|---|
| <img src="docs/images/the-display.jpg" width="480" alt="The heater's own display with raindrops on its silver frame. On a bright blue screen it says 61.5 degrees in big numbers, with a Wi-Fi symbol and six buttons."> | <img src="docs/images/the-plug.jpg" width="270" alt="A black plug and a red plug joined together, with five coloured wires going into each of them."> |

## Before you start

- **Never open the heater.** There's mains power in it, and its refrigerant is propane. If the only way in is through the case, stop there.
- **Turn it off at the switchboard** before you plug or unplug anything. No soldering iron and no flame anywhere near it.
- **Measure before you wire.** Another heater can have 12 volts on another pin.
- **Keep the dongle in one piece,** so you can always go back.
- This is what I did, and you do it at your own risk. I don't know what iStore would say about the warranty.

## Get it running

**1. Build it.** [docs/build.md](docs/build.md) has the parts and every wire, hole by hole. Start on a breadboard.

**2. Put the firmware on.** There are two ways.

*Ready-made, nothing to install.* Download the file from [Releases](../../releases) and flash it from your browser. The steps are on the release. It has no password in it and none on its page.

*Build it yourself, with your own passwords.* This is the one I'd pick, because you can rehearse at your desk first. A second RS485 module plays the heater, so a mistake costs you a jumper wire.

```bash
git clone https://github.com/nexuspcs/hws-bridge-public
cd hws-bridge-public
pip install -r requirements.txt
cd firmware
cp secrets.example.yaml secrets.yaml      # fill it in
esphome run hws-bridge-rehearsal.yaml     # at the desk: wait for "Good"
esphome run hws-bridge-selftest.yaml      # at the desk: wait for "69 of 69"
esphome run hws-bridge-listen.yaml        # the one for the heater
```

**3. Plug it in and look at Heater bus.** After it's switched on, the heater needs the better part of a minute before it says anything useful.

**4. Start the dashboard,** if you want the history and the graph. It needs Docker on a computer that's always on.

```bash
cd ../dashboard
cp .env.example .env                      # fill it in
docker compose up -d --build
```

Then open that computer's address with `:8095` behind it. You can try the page before you build anything, with a made-up heater. [docs/dashboard.md](docs/dashboard.md) shows how.

## How it works

![With the dongle, the heater talks to the maker's cloud and the maker's app. With my board, the readings go from the heater to the board, the dashboard and the page, and nothing goes back.](docs/images/how-it-fits.svg)

The heater's controller sends three long messages over and over, 9600 baud Modbus on two wires. Each one is 90 numbers with a checksum. The board picks the messages out of whatever else is on the line, checks them and turns the numbers into readings. It never sends anything, and the wiring makes sure of that too.

![One message taken apart. Three of its numbers are the air outside, the bottom and the top of the tank.](docs/images/one-message.svg)

Every number I know, and who found it: [docs/messages.md](docs/messages.md).

## What's in here

| Folder | What's in it |
|---|---|
| [`firmware/`](firmware) | What goes on the ESP32 |
| [`dashboard/`](dashboard) | The page and its history, in Python, with no framework on the page itself |
| [`docs/`](docs) | [The build](docs/build.md), [the dashboard](docs/dashboard.md), [the messages](docs/messages.md) and [what to do when something isn't right](docs/troubleshooting.md) |
| [`tests/`](tests) | Everything GitHub runs before a change counts |

There are four firmwares, and they share most of their code.

| In [`firmware/`](firmware) | What it is |
|---|---|
| [`hws-bridge-listen.yaml`](firmware/hws-bridge-listen.yaml) | For the heater. It only ever listens |
| [`hws-bridge-ready-made.yaml`](firmware/hws-bridge-ready-made.yaml) | The same one without any passwords, for the Releases page |
| [`hws-bridge-rehearsal.yaml`](firmware/hws-bridge-rehearsal.yaml) | For the desk, with a pretend heater |
| [`hws-bridge-selftest.yaml`](firmware/hws-bridge-selftest.yaml) | For the desk. 69 checks, then random messages until you unplug it |
| [`hws-bridge.yaml`](firmware/hws-bridge.yaml) | What they share: the board, Wi-Fi, its own page |
| [`hws_listen.h`](firmware/hws_listen.h) | The part that understands the heater |
| [`hws_selftest.h`](firmware/hws_selftest.h) | The 69 checks |
| [`secrets.example.yaml`](firmware/secrets.example.yaml) | Copy it to `secrets.yaml` for your own passwords |

**What isn't in here:** my own board also turns the heater on and off and sets its timers, and my own page has the buttons for it. I've left that out. A wrong number in the wrong place can change the settings that keep the water safe, and I've only tried it on one heater.

What's new goes in the [changelog](CHANGELOG.md).

## Tests

GitHub runs all of this whenever the code changes:

- The line played back bit by bit, with the wires swapped, a lead off, a bad joint and a dongle talking in between
- A minute of random rubbish, to see whether anything can crash it
- A pretend heater, the whole firmware and the dashboard together, with the power cut in between
- The page in Chrome and in Safari's engine, on a computer and on phones, with a mouse and with fingers
- The history, worked out a second time by a much simpler piece of code and compared
- All four firmwares built for the real chip, and once a month with the newest ESPHome

A release goes through the same tests first. `tests/run.sh` does the quick ones on your own computer. How to help, and how a release gets made: [CONTRIBUTING.md](CONTRIBUTING.md).

## Who worked it out first

I didn't find the language, these people did. None of their code is in here, but without what they published this would have taken a lot longer.

- **Steve61** has the same iStore 270 L and read it with an ESP32 on the yellow and white wires before I did. His [posts in the Home Assistant forum](https://community.home-assistant.io/t/implementation-of-aqua-temp-controller/230400/163) show that it works without opening the case. The [whole thread](https://community.home-assistant.io/t/implementation-of-aqua-temp-controller/230400) is worth reading.
- **[echopin664/EVO270-1-HWS](https://github.com/echopin664/EVO270-1-HWS)** had an EvoHeat on an ESP32 early on, with the wiring diagram and a list of the numbers.
- **[tjhowse/evoheat_modbus](https://github.com/tjhowse/evoheat_modbus)** recorded what an EvoHeat sends by itself.
- **[sjtrny/esphome-hw211](https://github.com/sjtrny/esphome-hw211)** is an ESPHome component for these controllers, with every number in English.
- **[Darksplat/EVOHeat-EVO270-ESP32-Modbus](https://github.com/Darksplat/EVOHeat-EVO270-ESP32-Modbus)** controls two EvoHeat heaters locally, and only sends what's been tested on them.
- **[arnkit/tesy-bwwp-ha](https://github.com/arnkit/tesy-bwwp-ha)** listens to a Tesy with the newer controller, and published recordings.

Want to keep the dongle and not solder anything? These go through the maker's cloud: [kungbernard](https://github.com/kungbernard/istore-ha), [Phill360](https://github.com/Phill360/istore-ha) and [bakerboy908](https://github.com/bakerboy908/istore-ha) for Home Assistant, and [jc21](https://community.hubitat.com/t/release-istore-hot-water-heat-pump-app-and-driver/166644) for Hubitat.

The firmware stands on [ESPHome](https://esphome.io). The dashboard uses ESPHome's own [Python library](https://github.com/esphome/aioesphomeapi) to read the board, and [FastAPI](https://fastapi.tiangolo.com) for the rest.

## Who did what

I used Claude as a tool on this one, to help write and debug the code and to plan the wiring. The idea, the decisions, the soldering and the testing at the heater were mine.

## Licence

[MIT](LICENSE). Use it at your own risk.

This is unofficial. iStore and the other names belong to their owners, and I have nothing to do with any of them.
