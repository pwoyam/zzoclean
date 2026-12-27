"""Cleaner: safely removes scanned targets (dry-run first, Trash or permanent)."""
from __future__ import annotations

import os
import stat
import time
from typing import Iterable, Optional

from . import config
from .platform_base import BasePlatform, CleanTarget
from .safety import SafetyPolicy, UnsafePathError
from .scanner import TargetScan, is_excluded, scan_target

MAX_ERRORS = 50

TRASH_GROUPS = {"trash"}


def _chmod_retry(func, path):
    """Retry a filesystem operation after making the parent writable."""
    try:
        parent = os.path.dirname(path)
        if parent and os.path.isdir(parent):
            os.chmod(parent, os.stat(parent).st_mode | stat.S_IWUSR | stat.S_IXUSR)
            func(path)
            return
    except OSError:
        pass
    raise


def remove_permanently(path: str) -> tuple[int, int, list[str]]:
    """Delete a file, symlink or directory tree without following symlinks.

    Returns ``(bytes_freed, files_removed, errors)``.
    """
    errors: list[str] = []
    freed = 0
    files = 0
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return 0, 0, []
    except OSError as exc:
        return 0, 0, [str(exc)]

    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        try:
            os.unlink(path)
        except FileNotFoundError:
            return 0, 0, []
        except OSError:
            try:
                os.chmod(path, stat.S_IWUSR)
                os.unlink(path)
            except OSError as exc:
                return 0, 0, [str(exc)]
        return (int(st.st_size) if stat.S_ISREG(st.st_mode) else 0), 1, []

    # iterative post-order walk (never follows symlinks)
    stack: list[tuple[str, bool]] = [(path, False)]
    while stack:
        current, visited = stack.pop()
        try:
            cst = os.lstat(current)
        except FileNotFoundError:
            continue
        except OSError as exc:
            errors.append(str(exc))
            continue
        if stat.S_ISLNK(cst.st_mode) or not stat.S_ISDIR(cst.st_mode):
            try:
                os.unlink(current)
                if stat.S_ISREG(cst.st_mode):
                    freed += int(cst.st_size)
                files += 1
            except FileNotFoundError:
                continue
            except OSError:
                try:
                    _chmod_retry(os.unlink, current)
                    if stat.S_ISREG(cst.st_mode):
                        freed += int(cst.st_size)
                    files += 1
                except OSError as exc:
                    errors.append(str(exc))
            continue

        if visited:
            try:
                os.rmdir(current)
            except FileNotFoundError:
                continue
            except OSError:
                try:
                    _chmod_retry(os.rmdir, current)
                except OSError as exc:
                    errors.append(str(exc))
            continue

        # directory: push rmdir marker then its children
        stack.append((current, True))
        try:
            it = os.scandir(current)
        except OSError as exc:
            errors.append(str(exc))
            stack.pop()
            continue
        try:
            for entry in it:
                stack.append((entry.path, False))
        finally:
            try:
                it.close()
            except Exception:
                pass
    return freed, files, errors


def _entry_size(path: str) -> int:
    from .scanner import dir_size
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return int(st.st_size) if stat.S_ISREG(st.st_mode) else 0
    size, _, _ = dir_size(path)
    return size


def remove_entry(path: str, *, mode: str, platform: BasePlatform) -> tuple[int, int, list[str]]:
    """Move *path* to Trash (``mode='trash'``) or delete it permanently."""
    if mode == "trash":
        size = _entry_size(path)
        try:
            platform.move_to_trash(path)
            return size, 1, []
        except FileNotFoundError:
            return 0, 0, []
        except OSError as exc:
            return 0, 0, [str(exc)]
    return remove_permanently(path)


def clean_target(target: CleanTarget, policy: SafetyPolicy, platform: BasePlatform, *,
                 dry_run: bool = True, mode: str = "trash",
                 deadline: Optional[float] = None) -> dict:
    """Clean (or preview) one target."""
    result = {
        "id": target.id,
        "name": target.name,
        "group": target.group,
        "risk": target.risk,
        "dry_run": bool(dry_run),
        "mode": mode,
        "bytes": 0,
        "files": 0,
        "items": 0,
        "denied": 0,
        "skipped": False,
        "skip_reason": "",
        "errors": [],
    }

    preview: TargetScan = scan_target(target, policy, deadline=deadline)
    if preview.skipped:
        result.update({
            "skipped": True, "skip_reason": preview.skip_reason,
            "bytes": preview.bytes, "files": preview.files, "items": preview.items,
        })
        return result

    effective_mode = "permanent" if (target.group in TRASH_GROUPS) else mode
    result["mode"] = effective_mode
    if dry_run:
        result.update({
            "bytes": preview.bytes, "files": preview.files, "items": preview.items,
            "denied": preview.denied,
        })
        return result

    errors: list[str] = []

    def _error(msg: str):
        if len(errors) < MAX_ERRORS:
            errors.append(msg)

    def _delete(path: str, allowed_root: Optional[str]):
        nonlocal result
        try:
            policy.check_delete(path, allowed_root=allowed_root, profile="cleaner",
                                mode=effective_mode)
        except UnsafePathError as exc:
            _error(str(exc))
            return
        freed, files, errs = remove_entry(path, mode=effective_mode, platform=platform)
        result["bytes"] += freed
        result["files"] += files
        if errs:
            for e in errs:
                _error("%s: %s" % (path, e))
        if not errs or freed or files:
            result["items"] += 1

    if target.kind == "files":
        for path in target.paths:
            if not os.path.lexists(path) or is_excluded(path, target.exclude):
                continue
            if policy.is_whitelisted(path):
                continue
            if target.min_age_days:
                try:
                    if (time.time() - os.lstat(path).st_mtime) < target.min_age_days * 86400:
                        continue
                except OSError:
                    continue
            _delete(path, os.path.dirname(os.path.normpath(path)))
    elif target.kind == "tree":
        for path in target.paths:
            if is_excluded(path, target.exclude) or not os.path.lexists(path):
                continue
            try:
                policy.check_target_root(path, target.kind, profile="cleaner")
                policy.check_delete(path, allowed_root=os.path.dirname(os.path.normpath(path)),
                                    profile="cleaner", mode=effective_mode)
            except UnsafePathError as exc:
                _error(str(exc))
                continue
            freed, files, errs = remove_entry(path, mode=effective_mode, platform=platform)
            result["bytes"] += freed
            result["files"] += files
            result["items"] += 1
            for e in errs:
                _error("%s: %s" % (path, e))
    else:  # contents
        for root in target.paths:
            if is_excluded(root, target.exclude) or not os.path.isdir(root) or os.path.islink(root):
                continue
            try:
                policy.check_target_root(root, target.kind, profile="cleaner")
            except UnsafePathError as exc:
                _error(str(exc))
                continue
            try:
                entries = list(os.scandir(root))
            except OSError as exc:
                result["denied"] += 1
                _error("%s: %s" % (root, exc))
                continue
            for entry in entries:
                if deadline is not None and time.monotonic() > deadline:
                    _error("timeout")
                    break
                path = entry.path
                try:
                    if is_excluded(path, target.exclude):
                        continue
                    if policy.is_whitelisted(path):
                        continue
                    if target.min_age_days:
                        try:
                            st = os.lstat(path)
                            if (time.time() - st.st_mtime) < target.min_age_days * 86400:
                                continue
                        except OSError:
                            continue
                    _delete(path, root)
                except OSError as exc:
                    _error("%s: %s" % (path, exc))

    result["errors"] = errors
    return result


def clean(targets: list[CleanTarget], platform: BasePlatform, *,
          whitelist: Optional[Iterable[str]] = None,
          dry_run: bool = True, mode: str = "trash",
          target_ids: Optional[Iterable[str]] = None,
          timeout: float = 300.0, record_history: bool = True) -> dict:
    """Clean a list of targets.  ``dry_run=True`` never touches the disk."""
    if mode not in ("trash", "permanent"):
        raise ValueError("mode must be 'trash' or 'permanent'")
    policy = platform.safety_policy(whitelist)
    started = time.time()
    deadline = time.monotonic() + timeout if timeout else None

    wanted = None
    if target_ids is not None:
        wanted = list(dict.fromkeys(target_ids))
    selected = [t for t in targets if wanted is None or t.id in wanted]
    missing_ids = []
    if wanted is not None:
        have = {t.id for t in selected}
        missing_ids = [tid for tid in wanted if tid not in have]

    results = []
    errors: list[dict] = []
    for target in selected:
        r = clean_target(target, policy, platform, dry_run=dry_run, mode=mode, deadline=deadline)
        results.append(r)
        for err in r.get("errors", []):
            if len(errors) < MAX_ERRORS:
                errors.append({"target": target.id, "error": err})

    totals = {
        "bytes": sum(r["bytes"] for r in results if not r.get("skipped")),
        "files": sum(r["files"] for r in results if not r.get("skipped")),
        "items": sum(r["items"] for r in results if not r.get("skipped")),
        "targets": len(results),
        "cleaned_targets": sum(1 for r in results if not r.get("skipped") and r["items"] > 0),
    }

    report = {
        "action": "clean",
        "platform": platform.name,
        "dry_run": bool(dry_run),
        "mode": mode,
        "started_at": started,
        "duration": round(time.time() - started, 3),
        "totals": totals,
        "targets": results,
        "errors": errors,
        "missing_targets": missing_ids,
        "history_logged": False,
    }

    if not dry_run and record_history:
        config.append_history({
            "action": "clean",
            "ts": started,
            "platform": platform.name,
            "dry_run": False,
            "mode": mode,
            "bytes": totals["bytes"],
            "files": totals["files"],
            "items": totals["items"],
            "targets": [
                {
                    "id": r["id"], "name": r["name"], "group": r["group"],
                    "bytes": r["bytes"], "files": r["files"], "items": r["items"],
                    "mode": r.get("mode", mode), "errors": len(r.get("errors", [])),
                }
                for r in results if not r.get("skipped") and r["items"] > 0
            ],
            "errors": len(errors),
        })
        report["history_logged"] = True
    return report
