"""Disk space analyzer: folder/file size breakdown, largest files, safe clean."""
from __future__ import annotations

import heapq
import os
import stat
import time
from typing import Iterable, Optional

from . import config
from .cleaner import _entry_size, remove_entry
from .platform_base import BasePlatform
from .safety import SafetyPolicy, UnsafePathError


def _scan_subtree(root: str, deadline: Optional[float],
                  heap: list, largest_n: int, largest_min_size: int):
    """Return ``(size, files, dirs, denied, truncated)`` for *root* (no symlink follow)."""
    size = 0
    files = 0
    dirs = 0
    denied = 0
    truncated = False
    try:
        st = os.lstat(root)
    except OSError:
        return 0, 0, 0, 1, False
    if stat.S_ISLNK(st.st_mode):
        return 0, 1, 0, 0, False
    if not stat.S_ISDIR(st.st_mode):
        size = int(st.st_size)
        _push_largest(heap, largest_n, largest_min_size, root, size)
        return size, 1, 0, 0, False
    stack = [root]
    while stack:
        if deadline is not None and time.monotonic() > deadline:
            truncated = True
            break
        current = stack.pop()
        try:
            it = os.scandir(current)
        except OSError:
            denied += 1
            continue
        try:
            for entry in it:
                try:
                    if entry.is_symlink():
                        files += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        dirs += 1
                        stack.append(entry.path)
                    else:
                        est = entry.stat(follow_symlinks=False)
                        size += int(est.st_size)
                        files += 1
                        _push_largest(heap, largest_n, largest_min_size, entry.path, int(est.st_size))
                except OSError:
                    denied += 1
        finally:
            try:
                it.close()
            except Exception:
                pass
    return size, files, dirs, denied, truncated


def _record_file(path: str, st: os.stat_result, heap: list, largest_n: int, largest_min_size: int):
    size = int(st.st_size)
    _push_largest(heap, largest_n, largest_min_size, path, size)
    return size, 1, 0


def _push_largest(heap: list, largest_n: int, largest_min_size: int, path: str, size: int):
    if largest_n <= 0 or size < largest_min_size:
        return
    item = (size, path)
    if len(heap) < largest_n:
        heapq.heappush(heap, item)
    elif size > heap[0][0]:
        heapq.heapreplace(heap, item)


def analyze_path(path: str, *, policy: Optional[SafetyPolicy] = None,
                 largest_n: int = 15, largest_min_size: int = 1024 * 1024,
                 timeout: float = 30.0, max_entries: int = 400) -> dict:
    """Analyze *path*: immediate children sizes + largest files below it."""
    norm = os.path.abspath(os.path.expanduser(path))
    if not os.path.lexists(norm):
        raise FileNotFoundError(norm)
    if policy is not None:
        # read-only analysis is allowed anywhere below filesystem root
        if os.path.normpath(norm) in ("/", "\\"):
            raise UnsafePathError("refusing to analyze filesystem root")

    started = time.time()
    deadline = (time.monotonic() + timeout) if timeout else None
    heap: list = []
    entries: list[dict] = []
    total = 0
    total_files = 0
    total_dirs = 0
    denied = 0
    truncated = False

    try:
        root_st = os.lstat(norm)
    except OSError as exc:
        raise FileNotFoundError(str(exc))
    if stat.S_ISLNK(root_st.st_mode) or not stat.S_ISDIR(root_st.st_mode):
        size = int(root_st.st_size) if stat.S_ISREG(root_st.st_mode) else 0
        _push_largest(heap, largest_n, largest_min_size, norm, size)
        return {
            "path": norm,
            "name": os.path.basename(norm) or norm,
            "is_dir": False,
            "total_size": size,
            "files": 1,
            "dirs": 0,
            "entries": [],
            "largest_files": [{"name": os.path.basename(norm), "path": norm, "size": size}],
            "scan_status": "complete",
            "truncated": False,
            "analyzed_at": started,
        }

    try:
        it = os.scandir(norm)
        children = list(it)
        it.close()
    except OSError as exc:
        return {
            "path": norm,
            "name": os.path.basename(norm) or norm,
            "is_dir": True,
            "total_size": 0,
            "files": 0,
            "dirs": 0,
            "entries": [],
            "largest_files": [],
            "scan_status": "unavailable",
            "truncated": False,
            "error": str(exc),
            "analyzed_at": started,
        }

    for entry in children:
        if deadline is not None and time.monotonic() > deadline:
            truncated = True
            break
        if len(entries) >= max_entries:
            truncated = True
            break
        try:
            if entry.is_symlink():
                entries.append({
                    "name": entry.name, "path": entry.path, "size": 0,
                    "is_dir": False, "is_symlink": True, "files": 1, "dirs": 0,
                })
                total_files += 1
                continue
            if entry.is_dir(follow_symlinks=False):
                size, files, dirs, d_denied, d_trunc = _scan_subtree(
                    entry.path, deadline, heap, largest_n, largest_min_size)
                total += size
                total_files += files
                total_dirs += dirs + 1
                denied += d_denied
                truncated = truncated or d_trunc
                entries.append({
                    "name": entry.name, "path": entry.path, "size": size,
                    "is_dir": True, "is_symlink": False, "files": files, "dirs": dirs,
                })
            else:
                est = entry.stat(follow_symlinks=False)
                size = int(est.st_size)
                total += size
                total_files += 1
                _push_largest(heap, largest_n, largest_min_size, entry.path, size)
                entries.append({
                    "name": entry.name, "path": entry.path, "size": size,
                    "is_dir": False, "is_symlink": False, "files": 1, "dirs": 0,
                    "modified": est.st_mtime,
                })
        except OSError:
            denied += 1

    for e in entries:
        e["percent"] = round((e["size"] / total * 100.0), 1) if total else 0.0
    entries.sort(key=lambda e: (-e["size"], e["name"].lower()))

    largest_files = []
    for size, fpath in sorted(heap, key=lambda x: -x[0]):
        try:
            modified = os.lstat(fpath).st_mtime
        except OSError:
            modified = 0
        largest_files.append({
            "name": os.path.basename(fpath), "path": fpath,
            "size": size, "modified": modified,
        })

    status = "complete" if (denied == 0 and not truncated) else "partial"
    return {
        "path": norm,
        "name": os.path.basename(norm) or norm,
        "is_dir": True,
        "total_size": total,
        "files": total_files,
        "dirs": total_dirs,
        "entries": entries,
        "largest_files": largest_files,
        "scan_status": status,
        "truncated": truncated,
        "denied": denied,
        "duration": round(time.time() - started, 3),
        "analyzed_at": started,
    }


def clean_analyzed_paths(paths: Iterable[str], root: str, platform: BasePlatform, *,
                         whitelist: Optional[Iterable[str]] = None,
                         mode: str = "trash", dry_run: bool = True,
                         record_history: bool = True) -> dict:
    """Safely clean items selected inside the analyzed *root*."""
    if mode not in ("trash", "permanent"):
        raise ValueError("mode must be 'trash' or 'permanent'")
    policy = platform.safety_policy(whitelist)
    root_norm = policy.check_analyze_root(root)

    results = []
    errors = []
    total_bytes = 0
    total_files = 0
    total_items = 0
    started = time.time()

    for raw in paths:
        item = {"path": str(raw), "ok": False, "bytes": 0, "files": 0, "errors": []}
        p = policy.normalize(raw)
        if not os.path.lexists(str(raw)):
            item["errors"].append("not found")
            results.append(item)
            errors.append({"path": str(raw), "error": "not found"})
            continue
        try:
            policy.check_delete(raw, allowed_root=root_norm, profile="analyzer", mode=mode)
        except UnsafePathError as exc:
            item["errors"].append(str(exc))
            results.append(item)
            errors.append({"path": str(raw), "error": str(exc)})
            continue

        size = _entry_size(str(raw))
        if dry_run:
            item.update({"ok": True, "bytes": size, "files": 1})
            total_bytes += size
            total_files += 1
            total_items += 1
            results.append(item)
            continue

        freed, files, errs = remove_entry(str(raw), mode=mode, platform=platform)
        item.update({"ok": not errs, "bytes": freed, "files": files, "errors": errs})
        total_bytes += freed
        total_files += files
        if not errs or freed or files:
            total_items += 1
        for e in errs:
            errors.append({"path": str(raw), "error": e})
        results.append(item)

    report = {
        "action": "analyze-clean",
        "platform": platform.name,
        "root": root_norm,
        "dry_run": bool(dry_run),
        "mode": mode,
        "started_at": started,
        "totals": {"bytes": total_bytes, "files": total_files, "items": total_items},
        "results": results,
        "errors": errors,
        "history_logged": False,
    }
    if not dry_run and record_history and total_items:
        config.append_history({
            "action": "analyze-clean",
            "ts": started,
            "platform": platform.name,
            "dry_run": False,
            "mode": mode,
            "bytes": total_bytes,
            "files": total_files,
            "items": total_items,
            "targets": [
                {"id": r["path"], "name": os.path.basename(r["path"]), "group": "analyze",
                 "bytes": r["bytes"], "files": r["files"], "items": 1 if r["ok"] else 0,
                 "mode": mode}
                for r in results if r["ok"]
            ],
            "errors": len(errors),
        })
        report["history_logged"] = True
    return report
