"""How the chart divides time. Each point on it is the average over one slot."""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import pairwise

from .clock import TZ

MOST = 480  # slots on one chart
SHORTEST, LONGEST = 600, 366 * 86400
AS_SAVED = 2 * 3600 + 60  # up to this long, the chart shows the saved readings themselves
SIZES = [60, 120, 180, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400]


def size(seconds: int) -> int:
    """Seconds in a slot for a chart this long. 0: no slots, show every reading."""
    if seconds <= AS_SAVED:
        return 0
    return next((s for s in SIZES if seconds / s <= MOST), SIZES[-1])


def edges(start: int, end: int, size: int) -> list[int]:
    """Where the slots begin, and where the last one ends, by the clock on the wall: a day runs from midnight to midnight, and
    has 23 or 25 hours when daylight saving changes."""
    if size <= 3600:
        out = list(range(start // size * size, end, size))
    else:
        out = []
        day = datetime.fromtimestamp(start, TZ).date()
        while not out or out[-1] < end:
            for h in range(0, 24, size // 3600):
                out.append(int(datetime(day.year, day.month, day.day, h, tzinfo=TZ).timestamp()))
            day += timedelta(days=1)
        out = [t for t, after in pairwise([*out, out[-1] + size]) if after > start and t < end]
    return [*out, max(end, out[-1] + 1)]
