"""The time zone of everything on the page: TZ in .env, or Sydney."""

from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

TZ_NAME = os.environ.get("TZ") or "Australia/Sydney"
TZ = ZoneInfo(TZ_NAME)


def now_local() -> datetime:
    return datetime.now(TZ)


def local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, TZ)
