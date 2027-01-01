# The dashboard

A page with the readings and a history you can zoom into. It runs on a computer at home that's always on, and nothing leaves the house.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/dashboard-dark.png">
  <img src="images/dashboard-light.png" width="720" alt="The page on a computer. A drawing of the tank is orange at the top and blue at the bottom, next to 58 and 44.5 degrees. Below it, a graph of the last 24 hours shows each shower as a dip. All of it is made-up data.">
</picture>

It only reads. There's nothing on the page that changes the heater, and no code behind it that could.

## Try it without a heater

All you need is Docker. This starts it with a made-up heater and two weeks of made-up history.

```bash
git clone https://github.com/nexuspcs/hws-bridge-public
cd hws-bridge-public/dashboard
echo HWS_DEMO=1 > .env
docker compose up -d --build
```

Open `http://localhost:8095`, or that computer's address with `:8095` behind it.

## With your heater

1. Give the board a fixed address in your router.
2. In `dashboard/`, copy `.env.example` to `.env` and fill it in.
3. Run `docker compose up -d --build`.

| In `.env` | What goes there |
|---|---|
| `HWS_HOST` | The board's address, like `192.168.0.50` |
| `HWS_API_KEY` | The same as `api_key` in `firmware/secrets.yaml`. Leave it empty for the ready-made file |
| `DASH_PASSWORD` | A password for the page. If it's empty, anybody on your network can open it |
| `HWS_HEATER` | What it says under the title |
| `TZ` | Your time zone, like `Australia/Perth` |
| `HWS_RETENTION_DAYS` | How many days it keeps, normally 365. A year is roughly 100 MB |
| `HWS_DEMO` | 1 for the made-up heater |

Changed something in there? Run `docker compose up -d` again. For a newer version, run `git pull` first and then the command from step 3.

If it can't reach the board, the card called "The board" says why. So does `docker compose logs`.

## What you can do with it

- **The tank** takes the colours of its temperatures. When somebody has a shower, blue comes up from the bottom.
- **The graph** goes from an hour to a year. Drag across a part of it to zoom in, and hover to read it. On a phone, use two fingers to zoom and one to move sideways, or hold and slide to read.
- **A gap in the graph** means that nothing was heard from the heater. It never draws a line through a time it knows nothing about.
- **Show as table** has the same numbers in rows. **Download all readings** has every one that was ever saved, for a spreadsheet.
- **The timers** are the heater's own. It runs them by itself, by its own clock, whether the board is on or not.
- **On an iPhone,** open it in Safari, press Share and then "Add to Home Screen". It gets its own icon.

If you add a reading of your own to the firmware, it shows up under "Other readings" by itself.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/dashboard-phone-dark.png">
  <img src="images/dashboard-phone-light.png" width="260" alt="The same page on a phone, with the tank first and everything else below it.">
</picture>

## Keep it at home

The history shows when somebody's home and when they have a shower. So don't put this page on the open internet. From outside, use a VPN that goes into your home network, like Tailscale or WireGuard.

The page isn't encrypted on its way through your network, and neither is its password. If you put it behind a proxy of your own with HTTPS, let the proxy pass the `Host` header on, or the live readings won't come.

## With Home Assistant too

The board can talk to both at the same time. I've tried that in the tests and not with a real Home Assistant.

It works with a board that has a key of your own in `secrets.yaml`. The ready-made file has none, so the first Home Assistant that connects gives it one, and then the dashboard can't get in any more. If you want both, build the firmware yourself.

## The saved history

It's one SQLite file in a Docker volume. Starting it again or updating it leaves the file alone. This makes a copy of it:

```bash
docker compose stop
docker compose cp hws-dash:/data/hws.db .
docker compose start
```

`docker compose down -v` deletes it for good.

## Without Docker

The container uses Python 3.13, and so do the tests. In `dashboard/`:

```bash
pip install -r requirements.txt
HWS_DEMO=1 HWS_DATA_DIR=data uvicorn hwsdash.main:app --host 0.0.0.0 --port 8095
```

It doesn't read `.env` by itself this way, so give it the settings in front of the command, like the two here.
