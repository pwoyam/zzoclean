"""Local configuration and clean-history storage for zzoClean.

Everything lives in ``~/.zzoclean`` (override with ``ZZOCLEAN_HOME``):

* ``config.json``  — whitelist (protected paths), project scan roots, options
* ``history.jsonl`` — one JSON record per clean / uninstall run
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

DEFAULT_PROJECT_MIN_AGE_DAYS = 7
MAX_HISTORY_ITEMS = 500

_LOCK = threading.Lock()

DEFAULT_SETTINGS = {
    "whitelist": [],            # extra paths the user never wants cleaned
    "project_roots": None,      # null -> platform defaults
    "project_min_age_days": DEFAULT_PROJECT_MIN_AGE_DAYS,
    "include_projects": True,
}


def config_dir() -> Path:
    override = os.environ.get("ZZOCLEAN_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".zzoclean"


def config_path() -> Path:
    return config_dir() / "config.json"


def history_path() -> Path:
    return config_dir() / "history.jsonl"


def _ensure_dir() -> None:
    config_dir().mkdir(parents=True, exist_ok=True)


def load() -> dict:
    """Return the current settings merged over defaults."""
    data = dict(DEFAULT_SETTINGS)
    path = config_path()
    try:
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update({k: v for k, v in raw.items() if k in DEFAULT_SETTINGS})
    except (OSError, ValueError):
        pass
    if not isinstance(data.get("whitelist"), list):
        data["whitelist"] = []
    if not isinstance(data.get("project_roots"), (list, type(None))):
        data["project_roots"] = None
    try:
        data["project_min_age_days"] = max(0, int(data.get("project_min_age_days", DEFAULT_PROJECT_MIN_AGE_DAYS)))
    except (TypeError, ValueError):
        data["project_min_age_days"] = DEFAULT_PROJECT_MIN_AGE_DAYS
    data["include_projects"] = bool(data.get("include_projects", True))
    return data


def save(data: dict) -> dict:
    merged = dict(DEFAULT_SETTINGS)
    merged.update({k: v for k, v in (data or {}).items() if k in DEFAULT_SETTINGS})
    with _LOCK:
        _ensure_dir()
        tmp = config_path().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, config_path())
    return merged


def get(key: str, default=None):
    return load().get(key, default)


def update(**changes) -> dict:
    data = load()
    data.update(changes)
    return save(data)


def get_whitelist() -> list[str]:
    return list(load().get("whitelist") or [])


def add_whitelist(path: str) -> list[str]:
    path = str(path).strip()
    data = load()
    wl = list(data.get("whitelist") or [])
    if path and path not in wl:
        wl.append(path)
    data["whitelist"] = wl
    save(data)
    return wl


def remove_whitelist(path: str) -> list[str]:
    data = load()
    wl = [p for p in (data.get("whitelist") or []) if p != path]
    data["whitelist"] = wl
    save(data)
    return wl


# ---------------------------------------------------------------- history ---

def append_history(record: dict) -> dict:
    """Append a record to ``history.jsonl`` (never raises on I/O problems)."""
    item = dict(record)
    item.setdefault("ts", time.time())
    try:
        with _LOCK:
            _ensure_dir()
            with history_path().open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return item


def read_history(limit: int = 100) -> list[dict]:
    """Return up to *limit* most recent history records (newest first)."""
    path = history_path()
    if not path.is_file():
        return []
    records: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    records.append(rec)
    except OSError:
        return []
    records.reverse()
    return records[: max(1, int(limit))]


def clear_history() -> None:
    try:
        history_path().unlink()
    except OSError:
        pass
