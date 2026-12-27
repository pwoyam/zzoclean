"""Small shared helpers."""
from __future__ import annotations

import os
import time


def human_size(num, precision: int = 1) -> str:
    """Format *num* bytes as a human readable string (e.g. ``2.4 GB``)."""
    try:
        n = float(num or 0)
    except (TypeError, ValueError):
        n = 0.0
    negative = n < 0
    n = abs(n)
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    idx = 0
    while n >= 1024 and idx < len(units) - 1:
        n /= 1024.0
        idx += 1
    if idx == 0:
        out = "%d B" % int(n)
    elif n >= 100:
        out = "%.0f %s" % (n, units[idx])
    else:
        out = ("%." + str(precision) + "f %s") % (n, units[idx])
    return ("-" + out) if negative else out


def unique_destination(directory: str, name: str, is_windows: bool = False) -> str:
    """Return a non-existing path inside *directory* for *name*."""
    join = os.path.join
    base, ext = os.path.splitext(name)
    candidate = join(directory, name)
    counter = 2
    while os.path.lexists(candidate):
        candidate = join(directory, "%s (%d)%s" % (base, counter, ext))
        counter += 1
    return candidate


def now_ts() -> float:
    return time.time()


def iso_time(ts=None) -> str:
    t = time.time() if ts is None else float(ts)
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def parse_bool(value, default=False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y")
