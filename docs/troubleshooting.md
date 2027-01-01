# When something isn't right

Look at **Heater bus** first. It's on the board's page and on the dashboard, and in the log every 10 seconds.

## What Heater bus says

| It says | What to do |
|---|---|
| **Quiet** | Is the heater on at the wall? Are all three wires pushed right in, and is the plug in until it clicks? |
| **Swapped** | Yellow and white are the wrong way round. Heater off at the switchboard, swap them at the module |
| **Stuck low** | Try the same swap. No change? The module has no 5 volts, or the RO wire is off |
| **Garbled,** in the first minute | Normal after you switch the heater on. Mine only sends start-up bytes for 42 seconds |
| **Garbled,** and it stays | A bad joint, no ground, or a wrong resistor. If all of them check out, your heater may talk differently. [What to do then](messages.md#if-yours-doesnt-match) |
| **Good,** but the readings are blank | The live message hasn't come in yet. Give it 10 seconds |
| **Good,** with some damaged | A few are fine. A lot of them means a long or loose wire |

Heater off at the switchboard before you touch any of its wires. Every time.

## The board

**It isn't on the Wi-Fi.** It only does 2.4 GHz. If it can't get on, it opens its own hotspot after a minute and a half: "HWS bridge fallback" with your `ap_password`, or "HWS bridge" without one if you flashed the ready-made file. Join it with your phone and pick your network.

**It drops off now and then.** These small boards have a weak antenna. Mine reads about -83 dBm near an access point and still holds on. Turn the board so that its antenna points away from metal, or try another 2.4 GHz channel.

**`hws-bridge.local` doesn't open.** Some networks don't pass that name on. Look up the board's address in your router and use that.

**Its page wants a password.** The user is `admin`, and the password is `web_password` from your `secrets.yaml`. The ready-made file has none.

**Your computer doesn't see it over USB.** Use a cable that carries data, not only power. Still nothing? Hold BOOT while you plug it in.

**Never plug in USB while the board runs on the heater's 12 volts.** Take the ESP32 out of its sockets first.

## The dashboard

**"No live readings right now."** Look further down the page, on the card called "The board". Next to "Reason" it says what's in the way. If there's no answer, check that `HWS_HOST` in `dashboard/.env` is still the board's address, and that your router lets this computer talk to it on port 6053. The dashboard keeps trying by itself.

**"The key is wrong."** `HWS_API_KEY` in `dashboard/.env` has to be exactly the `api_key` you built the firmware with. Run `docker compose up -d` after you've changed it.

**"The board wants a key", and you flashed the ready-made file.** A Home Assistant on your network has given the board a key of its own. [Why, and what to do](dashboard.md#with-home-assistant-too).

**The times are off by a few hours.** Put your time zone into `TZ` in `dashboard/.env`.

## The heater

**Its timers fire at the wrong time.** They go by the heater's own clock, and mine loses time. Set the clock on the heater's own display.

**It's on, but neither the heat pump nor the booster runs.** That's normal while the tank is hot. Mine starts again about 11 degrees below the target.
