"""Application uninstaller and orphaned-leftover finder."""
from __future__ import annotations

import os
import time
from typing import Iterable, Optional

from . import config
from .cleaner import _entry_size, remove_entry
from .platform_base import BasePlatform
from .safety import UnsafePathError


def list_apps(platform: BasePlatform) -> list[dict]:
    return platform.list_apps()


def app_leftovers(platform: BasePlatform, app: dict, with_size: bool = True) -> list[dict]:
    """Leftover files/folders tied to *app*, with sizes."""
    from .scanner import dir_size

    raw = platform.leftovers_for(app) or []
    out = []
    seen = set()
    for item in raw:
        path = os.path.normpath(item["path"])
        if path in seen or not os.path.lexists(path):
            continue
        seen.add(path)
        size, files = 0, 0
        if with_size:
            if os.path.isdir(path) and not os.path.islink(path):
                size, files, _ = dir_size(path, timeout=2.0)
            else:
                try:
                    size = os.lstat(path).st_size
                    files = 1
                except OSError:
                    pass
        else:
            files = 1
        out.append({
            "path": path,
            "kind": item.get("kind", "support"),
            "confidence": item.get("confidence", "name"),
            "size": size,
            "files": files,
            "exists": True,
        })
    out.sort(key=lambda x: (-x["size"], x["path"].lower()))
    return out


def find_orphans(platform: BasePlatform, installed: Optional[list[dict]] = None,
                 with_size: bool = True) -> dict:
    """Find leftover folders that belong to no installed application."""
    if installed is None:
        installed = platform.list_apps()
    files = platform.orphan_leftovers(installed, with_size=with_size) or []
    files.sort(key=lambda x: (-x.get("size", 0), x.get("identifier", "").lower()))
    registry = []
    reg_fn = getattr(platform, "registry_orphans", None)
    if callable(reg_fn):
        try:
            registry = reg_fn(installed)
        except Exception:
            registry = []
    return {"files": files, "registry": registry, "total_bytes": sum(f.get("size", 0) for f in files)}


def uninstall(platform: BasePlatform, app: dict, leftovers: Optional[Iterable[str]] = None, *,
              whitelist: Optional[Iterable[str]] = None,
              mode: str = "trash", dry_run: bool = True,
              record_history: bool = True) -> dict:
    """Preview (dry-run) or perform removal of an app and its leftovers.

    The application bundle is validated to live inside the platform's app
    folders; each leftover must live inside an allowed Library/AppData folder
    (see :meth:`SafetyPolicy.check_leftover_path`).
    """
    if mode not in ("trash", "permanent"):
        raise ValueError("mode must be 'trash' or 'permanent'")
    policy = platform.safety_policy(whitelist)
    started = time.time()

    app_path = str(app.get("path") or "")
    app_name = str(app.get("name") or app_path or "application")
    app_valid = False
    app_error = ""
    app_bytes = 0

    if app_path and os.path.lexists(app_path):
        try:
            policy.check_app_path(app_path, platform.app_roots())
            app_valid = True
        except UnsafePathError as exc:
            app_error = str(exc)
        if app_valid:
            app_bytes = _entry_size(app_path)
    elif not app_path:
        app_error = "no_install_location"

    leftover_set = []
    for raw in leftovers or []:
        norm = os.path.normpath(str(raw))
        if norm in leftover_set:
            continue
        if app_path and norm == os.path.normpath(app_path):
            continue
        leftover_set.append(norm)

    leftover_results = []
    errors = []
    totals = {"bytes": 0, "items": 0, "files": 0}

    # ---- dry-run: only validate and measure
    if dry_run:
        if app_valid:
            totals["bytes"] += app_bytes
            totals["items"] += 1
            totals["files"] += 1
        for path in leftover_set:
            item = {"path": path, "ok": False, "bytes": 0, "files": 0, "errors": []}
            if not os.path.lexists(path):
                item["errors"].append("not found")
                leftover_results.append(item)
                continue
            try:
                policy.check_leftover_path(path, platform.library_roots())
            except UnsafePathError as exc:
                item["errors"].append(str(exc))
                errors.append({"path": path, "error": str(exc)})
                leftover_results.append(item)
                continue
            size = _entry_size(path)
            item.update({"ok": True, "bytes": size, "files": 1})
            totals["bytes"] += size
            totals["items"] += 1
            totals["files"] += 1
            leftover_results.append(item)
        return {
            "action": "uninstall",
            "platform": platform.name,
            "dry_run": True,
            "mode": mode,
            "app": {"name": app_name, "path": app_path, "bundle_id": app.get("bundle_id", ""),
                    "version": app.get("version", ""), "publisher": app.get("publisher", "")},
            "app_removed": bool(app_valid),
            "app_bytes": app_bytes if app_valid else 0,
            "app_error": app_error,
            "leftovers": leftover_results,
            "totals": totals,
            "errors": errors,
            "started_at": started,
            "history_logged": False,
        }

    # ---- real uninstall
    app_removed = False
    if app_valid:
        freed, files, errs = remove_entry(app_path, mode=mode, platform=platform)
        if errs:
            for e in errs:
                errors.append({"path": app_path, "error": e})
        if freed or files or not errs:
            app_removed = True
            totals["bytes"] += freed
            totals["files"] += files
            totals["items"] += 1

    for path in leftover_set:
        item = {"path": path, "ok": False, "bytes": 0, "files": 0, "errors": []}
        if not os.path.lexists(path):
            item["errors"].append("not found")
            leftover_results.append(item)
            continue
        try:
            policy.check_leftover_path(path, platform.library_roots())
        except UnsafePathError as exc:
            item["errors"].append(str(exc))
            errors.append({"path": path, "error": str(exc)})
            leftover_results.append(item)
            continue
        freed, files, errs = remove_entry(path, mode=mode, platform=platform)
        item.update({"ok": not errs, "bytes": freed, "files": files, "errors": errs})
        totals["bytes"] += freed
        totals["files"] += files
        if not errs or freed or files:
            totals["items"] += 1
        for e in errs:
            errors.append({"path": path, "error": e})
        leftover_results.append(item)

    report = {
        "action": "uninstall",
        "platform": platform.name,
        "dry_run": False,
        "mode": mode,
        "app": {"name": app_name, "path": app_path, "bundle_id": app.get("bundle_id", ""),
                "version": app.get("version", ""), "publisher": app.get("publisher", "")},
        "app_removed": app_removed,
        "app_bytes": app_bytes if app_removed else 0,
        "app_error": app_error,
        "leftovers": leftover_results,
        "totals": totals,
        "errors": errors,
        "started_at": started,
        "uninstall_string": app.get("uninstall_string", ""),
        "history_logged": False,
    }
    if record_history and (app_removed or totals["items"]):
        config.append_history({
            "action": "uninstall",
            "ts": started,
            "platform": platform.name,
            "dry_run": False,
            "mode": mode,
            "bytes": totals["bytes"],
            "files": totals["files"],
            "items": totals["items"],
            "app": app_name,
            "targets": [{
                "id": app_path or app_name, "name": app_name, "group": "uninstall",
                "bytes": totals["bytes"], "files": totals["files"], "items": totals["items"],
                "mode": mode, "leftovers": [l["path"] for l in leftover_results if l["ok"]],
            }],
            "errors": len(errors),
        })
        report["history_logged"] = True
    return report


def clean_leftovers(platform: BasePlatform, paths: Iterable[str], *,
                    whitelist: Optional[Iterable[str]] = None,
                    mode: str = "trash", dry_run: bool = True,
                    record_history: bool = True) -> dict:
    """Clean orphaned leftover folders (validated against Library/AppData roots)."""
    if mode not in ("trash", "permanent"):
        raise ValueError("mode must be 'trash' or 'permanent'")
    policy = platform.safety_policy(whitelist)
    started = time.time()
    results = []
    errors = []
    total_bytes = 0
    total_files = 0
    total_items = 0

    for raw in paths:
        path = os.path.normpath(str(raw))
        item = {"path": path, "ok": False, "bytes": 0, "files": 0, "errors": []}
        if not os.path.lexists(path):
            item["errors"].append("not found")
            errors.append({"path": path, "error": "not found"})
            results.append(item)
            continue
        try:
            policy.check_leftover_path(path, platform.library_roots())
        except UnsafePathError as exc:
            item["errors"].append(str(exc))
            errors.append({"path": path, "error": str(exc)})
            results.append(item)
            continue
        size = _entry_size(path)
        if dry_run:
            item.update({"ok": True, "bytes": size, "files": 1})
            total_bytes += size
            total_files += 1
            total_items += 1
            results.append(item)
            continue
        freed, files, errs = remove_entry(path, mode=mode, platform=platform)
        item.update({"ok": not errs, "bytes": freed, "files": files, "errors": errs})
        total_bytes += freed
        total_files += files
        if not errs or freed or files:
            total_items += 1
        for e in errs:
            errors.append({"path": path, "error": e})
        results.append(item)

    report = {
        "action": "clean-leftovers",
        "platform": platform.name,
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
            "action": "clean",
            "ts": started,
            "platform": platform.name,
            "dry_run": False,
            "mode": mode,
            "bytes": total_bytes,
            "files": total_files,
            "items": total_items,
            "targets": [{
                "id": r["path"], "name": os.path.basename(r["path"]), "group": "leftovers",
                "bytes": r["bytes"], "files": r["files"], "items": 1 if r["ok"] else 0,
                "mode": mode,
            } for r in results if r["ok"]],
            "errors": len(errors),
        })
        report["history_logged"] = True
    return report
