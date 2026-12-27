"""Shared fixtures for zzoClean tests."""
from __future__ import annotations

import os
import plistlib
import time


def write(path: str, data=b"x", age_days: float = 0.0) -> str:
    """Write *data* to *path*, creating parent folders, and backdate mtime."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    if age_days:
        ts = time.time() - age_days * 86400
        os.utime(path, (ts, ts))
    return path


def age_tree(path: str, days: float) -> None:
    """Backdate mtime of *path* and everything under it."""
    ts = time.time() - days * 86400
    for root, dirs, files in os.walk(path, topdown=False):
        for name in files + dirs:
            try:
                os.utime(os.path.join(root, name), (ts, ts))
            except OSError:
                pass
    try:
        os.utime(path, (ts, ts))
    except OSError:
        pass


def make_bundle(app_dir: str, name: str, bundle_id: str, version: str = "1.0.0",
                body: bytes = b"binary") -> str:
    """Create a minimal macOS ``.app`` bundle."""
    path = os.path.join(app_dir, name + ".app")
    info = {
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleIdentifier": bundle_id,
        "CFBundleShortVersionString": version,
        "CFBundleExecutable": name,
    }
    os.makedirs(os.path.join(path, "Contents", "MacOS"), exist_ok=True)
    with open(os.path.join(path, "Contents", "Info.plist"), "wb") as fh:
        plistlib.dump(info, fh)
    with open(os.path.join(path, "Contents", "MacOS", name), "wb") as fh:
        fh.write(body)
    return path


def make_launch_agent(path: str, label: str, program: str = "/usr/bin/true") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        plistlib.dump({"Label": label, "ProgramArguments": [program], "RunAtLoad": True}, fh)
    return path
