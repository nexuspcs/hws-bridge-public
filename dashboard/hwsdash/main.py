"""The web side: the page, live updates, the history and the sign-in.

Run:  uvicorn hwsdash.main:app --host 0.0.0.0 --port 8095
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import html
import logging
import secrets
import time
from itertools import pairwise
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config, slots
from .clock import TZ_NAME, local, now_local
from .demo import DemoLink
from .device import EspLink, Hub
from .store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("hwsdash")

STATIC = Path(__file__).parent / "static"
COOKIE = "hws_session"
SIGNED_IN_FOR = 90 * 86400
HEARTBEAT = 10  # seconds. A page that hears nothing for longer than QUIET in app.js takes the line as dead
SENSORS = ["tank_top", "tank_bottom", "outside_air", "setpoint"]  # what the graph shows, by its name in the firmware
SWITCHES = ["compressor", "booster"]  # the board sends these only when they change

settings = config.load()
store = Store(settings.db_path, settings.retention_days)
hub = Hub(store, settings.demo, auth=bool(settings.password))
page = (STATIC / "index.html").read_text()
page = page.replace("{{tz}}", html.escape(TZ_NAME)).replace("{{heater}}", html.escape(settings.heater))


# ------------------------------------------------------------- sign-in ----
def _secret() -> bytes:
    path = settings.db_path.parent / ".session_secret"
    if not path.exists():
        path.write_bytes(secrets.token_bytes(32))
        path.chmod(0o600)
    return hashlib.sha256(path.read_bytes() + settings.password.encode()).digest()  # a new password signs everybody out


SECRET = _secret()


def _sign(until: int) -> str:
    return hmac.new(SECRET, str(until).encode(), hashlib.sha256).hexdigest()


def _signed_in(cookie: str | None) -> bool:
    if not settings.password:
        return True
    until, _, signature = (cookie or "").partition(".")
    return until.isdigit() and int(until) > time.time() and hmac.compare_digest(signature, _sign(int(until)))


# ----------------------------------------------------------------- app ----
async def _every(seconds: float, job) -> None:
    while True:
        try:
            await asyncio.to_thread(job)
        except Exception:
            log.exception("%s failed", job.__name__)
        await asyncio.sleep(seconds)


def remember() -> None:
    if hub.link["connected"]:
        hub.remember()


def prune() -> None:
    if n := store.prune():
        log.info("Deleted %d readings older than %d days", n, settings.retention_days)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    if not settings.password:
        log.warning("DASH_PASSWORD is empty, so anybody on your network can see this page")
    hub.recall()
    link = DemoLink(hub) if settings.demo else EspLink(hub, settings.host, settings.port, settings.api_key)
    log.info("%s. Times are in %s", "A made-up heater" if settings.demo else f"The board at {settings.host}", TZ_NAME)
    tasks = [asyncio.create_task(job) for job in (link.run(), _every(6 * 3600, prune), _every(300, remember))]
    yield
    remember()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    store.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# what somebody who hasn't signed in may see
OPEN = {"/login", "/healthz"} | {
    f"/static/{f}" for f in ("login.css", "login.js", "view.js", "favicon.svg", "icon-180.png")
}


@app.middleware("http")
async def sign_in_first(request: Request, call_next):
    path = request.url.path
    if path not in OPEN and not _signed_in(request.cookies.get(COOKIE)):
        if path.startswith("/api/"):
            return JSONResponse({"error": "Not signed in"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
    )
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
async def index():
    return HTMLResponse(page)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "connected": hub.link["connected"], "demo": settings.demo}


@app.get("/login")
async def login_page():
    return FileResponse(STATIC / "login.html") if settings.password else RedirectResponse("/", status_code=303)


@app.post("/login")
async def login(request: Request):
    given = str((await request.form()).get("password", ""))
    if settings.password and hmac.compare_digest(given.encode(), settings.password.encode()):
        until = int(time.time()) + SIGNED_IN_FOR
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, f"{until}.{_sign(until)}", max_age=SIGNED_IN_FOR, httponly=True, samesite="lax")
        return response
    await asyncio.sleep(1.5)  # slows down guessing
    return RedirectResponse("/login?bad=1", status_code=303)


@app.post("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response


@app.get("/api/state")
async def api_state():
    return hub.snapshot()


@app.get("/api/history")
async def api_history(start: int, end: int):
    """What the graph shows from start to end, in unix seconds: averages, or the saved readings themselves for a short time."""
    end = min(end, int(time.time()))
    if not slots.SHORTEST <= end - start <= slots.LONGEST:
        return JSONResponse(
            {"error": "start and end must be 10 minutes to a year apart, and not in the future"}, status_code=400
        )

    def read() -> dict:
        size = slots.size(end - start)
        edges = slots.edges(start, end, size) if size else None
        data = store.history(SENSORS, SWITCHES, edges[0] if edges else start, end, edges)
        data["first"] = first = store.first(SENSORS)
        if edges:  # a row for every slot since the first reading there is, known or not
            data["times"] = [t for t, stop in pairwise(edges) if first is not None and stop > first]
        return data | {"start": edges[0] if edges else start, "end": end, "bucket": size}

    return await asyncio.to_thread(read)


@app.get("/api/export.csv")
def api_export():
    """Every saved reading. On is 1 and off is 0."""

    def lines():
        yield f"Time ({TZ_NAME}),Reading,Value\r\n"
        for rows in store.everything():
            yield "".join(
                f"{local(ts):%Y-%m-%d %H:%M:%S},{name.replace('_', ' ').capitalize()},{round(value, 3):.12g}\r\n"
                for ts, name, value in rows
            )

    name = f"hot-water-{now_local():%Y-%m-%d}.csv"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8", headers=headers)


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    # A browser lets any website open a line like this one, so check that it's our own page that's asking.
    origin = websocket.headers.get("origin")
    if origin and urlsplit(origin).netloc != websocket.headers.get("host"):
        log.warning("Turned away a page from %s. If that's your own proxy, let it pass the Host header on", origin)
        await websocket.close()
        return
    await websocket.accept()
    if not _signed_in(websocket.cookies.get(COOKIE)):
        await websocket.close(code=4401)  # the page goes to the sign-in when it sees this
        return
    q = hub.subscribe()
    try:
        await websocket.send_json(hub.snapshot())
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), HEARTBEAT)
            except TimeoutError:
                if not hub.has(q):  # it fell too far behind and was dropped: start it afresh
                    await websocket.close()
                    return
                msg = {"type": "still here"}
            await websocket.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.unsubscribe(q)
