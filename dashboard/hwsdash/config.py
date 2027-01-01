"""Settings, all from environment variables. They're explained in .env.example."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    api_key: str
    demo: bool
    password: str
    heater: str
    db_path: Path
    retention_days: int


def load() -> Settings:
    def env(name: str, default: str = "") -> str:
        return os.environ.get(name, "").strip() or default

    demo = env("HWS_DEMO").lower() in ("1", "true", "yes", "on")
    settings = Settings(
        host=env("HWS_HOST"),
        port=int(env("HWS_PORT", "6053")),
        api_key=env("HWS_API_KEY"),
        demo=demo,
        password=os.environ.get("DASH_PASSWORD", ""),
        heater=env("HWS_HEATER", "iStore 270 L"),
        db_path=Path(env("HWS_DATA_DIR", "/data")) / ("hws-demo.db" if demo else "hws.db"),
        retention_days=int(env("HWS_RETENTION_DAYS", "365")),
    )
    if not demo and not settings.host:
        raise SystemExit(
            "HWS_HOST is empty. Put the board's address in dashboard/.env, or HWS_DEMO=1 for a made-up heater."
        )
    return settings
