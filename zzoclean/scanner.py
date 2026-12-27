"""Scanner: measures every cleanup target without deleting anything."""
from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .platform_base import BasePlatform, CleanTarget
from .safety import SafetyPolicy, UnsafePathError

# Rebuildable project artifacts (searched inside the project roots).
ARTIFACT_RISK = {
    "node_modules": "safe",
    ".venv": "safe",
    "__pycache__": "safe",
    ".pytest_cache": "safe",
    ".mypy_cache": "safe",
    ".ruff_cache": "safe",
    ".tox": "safe",
    ".next": "safe",
    ".nuxt": "safe",
    ".svelte-kit": "safe",
    ".parcel-cache": "safe",
    ".turbo": "safe",
    "target": "moderate",
    "dist": "moderate",
    "build": "moderate",
}

_DEPLOY_KEY_NAMES = {
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk",
    "server.key", "private.key", ".env.production",
}
_DEPLOY_KEY_SUFFIXES = (".pem", ".key", ".p12", ".pfx")

_SKIP_DIR_NAMES = {".git", "Library", "AppData", "System Volume Information", "$Recycle.Bin"}


@dataclass
class TargetScan:
    target: CleanTarget
    exists: bool = False
    bytes: int = 0
    files: int = 0
    items: int = 0
    denied: int = 0
    skipped: bool = False
    skip_reason: str = ""

    @property
    def partial(self) -> bool:
        return self.denied > 0

    def to_dict(self) -> dict:
        d = self.target.to_dict()
        d.update({
            "exists": self.exists,
            "bytes": self.bytes,
            "files": self.files,
            "items": self.items,
            "denied": self.denied,
            "partial": self.partial,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
        })
        return d


# ------------------------------------------------------------------ sizing --

def is_excluded(path: str, excludes: Iterable[str]) -> bool:
    """True if *path* equals or lives inside one of *excludes*."""
    np = os.path.normpath(path)
    for ex in excludes or ():
        e = os.path.normpath(ex)
        if np == e:
            return True
        try:
            if os.path.commonpath([np, e]) == e:
                return True
        except ValueError:
            continue
    return False


def dir_size(path: str, exclude: Optional[Iterable[str]] = None,
             timeout: Optional[float] = None, min_age_days: int = 0,
             deadline: Optional[float] = None):
    """Measure a file or directory tree without following symlinks.

    Returns ``(bytes, files, denied)``.  ``denied > 0`` means the scan was
    partial (permission error or timeout).
    """
    excludes = list(exclude or [])
    if deadline is None and timeout:
        deadline = time.monotonic() + timeout
    size = 0
    files = 0
    denied = 0
    try:
        st = os.lstat(path)
    except OSError:
        return 0, 0, 1
    if stat.S_ISLNK(st.st_mode):
        return 0, 1, 0
    if not stat.S_ISDIR(st.st_mode):
        if min_age_days and (time.time() - st.st_mtime) < min_age_days * 86400:
            return 0, 0, 0
        return int(st.st_size), 1, 0

    stack = [path]
    cutoff = (time.time() - min_age_days * 86400) if min_age_days else None
    while stack:
        if deadline is not None and time.monotonic() > deadline:
            denied += 1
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
                    if is_excluded(entry.path, excludes):
                        continue
                    if entry.is_symlink():
                        files += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if cutoff is not None:
                            try:
                                if entry.stat(follow_symlinks=False).st_mtime > cutoff:
                                    continue
                            except OSError:
                                denied += 1
                                continue
                        stack.append(entry.path)
                    else:
                        st = entry.stat(follow_symlinks=False)
                        if cutoff is not None and st.st_mtime > cutoff:
                            continue
                        size += int(st.st_size)
                        files += 1
                except OSError:
                    denied += 1
        finally:
            try:
                it.close()
            except Exception:
                pass
    return size, files, denied


# ------------------------------------------------------------------ scan ---

def _remaining(deadline: Optional[float]) -> Optional[float]:
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())


def scan_target(target: CleanTarget, policy: SafetyPolicy,
                deadline: Optional[float] = None) -> TargetScan:
    """Measure the bytes / files / items one target would remove."""
    res = TargetScan(target=target)
    timed_out = False

    def _expired() -> bool:
        nonlocal timed_out
        if deadline is not None and time.monotonic() > deadline:
            timed_out = True
            res.denied += 1
            return True
        return False

    if target.kind == "files":
        for path in target.paths:
            if _expired():
                break
            if not os.path.lexists(path):
                continue
            try:
                policy.check_delete(path, allowed_root=None, profile="cleaner")
            except UnsafePathError as exc:
                res.skip_reason = res.skip_reason or str(exc)
                continue
            if is_excluded(path, target.exclude):
                continue
            try:
                st = os.lstat(path)
            except OSError:
                res.denied += 1
                continue
            if target.min_age_days and (time.time() - st.st_mtime) < target.min_age_days * 86400:
                continue
            res.exists = True
            res.items += 1
            res.files += 1
            if not stat.S_ISLNK(st.st_mode):
                res.bytes += int(st.st_size)
        if res.items == 0 and not res.exists and not res.skip_reason:
            res.skipped = True
            res.skip_reason = "missing"
        return res

    for path in target.paths:
        if _expired():
            break
        if is_excluded(path, target.exclude):
            continue
        try:
            policy.check_target_root(path, target.kind, profile="cleaner")
        except UnsafePathError as exc:
            res.skip_reason = res.skip_reason or str(exc)
            continue
        if not os.path.lexists(path):
            continue
        if os.path.islink(path):
            res.skip_reason = res.skip_reason or "symlink"
            continue
        if target.kind == "tree":
            if policy.is_whitelisted(path):
                continue
            res.exists = True
            res.items += 1
            size, files, denied = dir_size(path, timeout=None, deadline=deadline,
                                           min_age_days=target.min_age_days)
            res.bytes += size
            res.files += files
            res.denied += denied
            continue

        # kind == "contents"
        if not os.path.isdir(path):
            continue
        res.exists = True
        try:
            it = os.scandir(path)
        except OSError:
            res.denied += 1
            continue
        try:
            for entry in it:
                if _expired():
                    break
                try:
                    if is_excluded(entry.path, target.exclude):
                        continue
                    if policy.is_whitelisted(entry.path):
                        continue
                    try:
                        policy.check_delete(entry.path, allowed_root=path, profile="cleaner")
                    except UnsafePathError:
                        continue
                    if target.min_age_days:
                        try:
                            st = entry.stat(follow_symlinks=False)
                            if (time.time() - st.st_mtime) < target.min_age_days * 86400:
                                continue
                        except OSError:
                            res.denied += 1
                            continue
                    if entry.is_symlink():
                        res.items += 1
                        res.files += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        size, files, denied = dir_size(
                            entry.path, exclude=target.exclude, deadline=deadline,
                            min_age_days=target.min_age_days,
                        )
                        res.bytes += size
                        res.files += files
                        res.denied += denied
                        res.items += 1
                    else:
                        st = entry.stat(follow_symlinks=False)
                        res.bytes += int(st.st_size)
                        res.files += 1
                        res.items += 1
                except OSError:
                    res.denied += 1
        finally:
            try:
                it.close()
            except Exception:
                pass
    if res.items == 0 and not res.exists and not res.skip_reason:
        res.skipped = True
        res.skip_reason = "missing"
    return res


# ------------------------------------------------------ project artifacts --

def _artifact_is_protected(path: str) -> bool:
    """Refuse artifacts that look like they hold deployment secrets or git data."""
    try:
        it = os.scandir(path)
    except OSError:
        return True
    try:
        for entry in it:
            name = entry.name
            if name == ".git":
                return True
            low = name.lower()
            if low in _DEPLOY_KEY_NAMES or low.endswith(_DEPLOY_KEY_SUFFIXES):
                return True
            # one more level for nested key files / nested repos
            if entry.is_dir(follow_symlinks=False) and name not in (".git", "node_modules"):
                try:
                    sub = os.scandir(entry.path)
                except OSError:
                    continue
                try:
                    for child in sub:
                        cname = child.name
                        clow = cname.lower()
                        if cname == ".git" or clow in _DEPLOY_KEY_NAMES or clow.endswith(_DEPLOY_KEY_SUFFIXES):
                            return True
                finally:
                    try:
                        sub.close()
                    except Exception:
                        pass
    finally:
        try:
            it.close()
        except Exception:
            pass
    return False


def _is_artifact_dir(path: str, name: str) -> bool:
    if name in ARTIFACT_RISK:
        return True
    if name in ("venv", "env"):
        return os.path.isfile(os.path.join(path, "pyvenv.cfg"))
    return False


def find_project_artifacts(roots: Iterable[str], min_age_days: int = 7,
                           max_depth: int = 6, deadline: Optional[float] = None,
                           limit: int = 200) -> list[CleanTarget]:
    """Find stale rebuildable artifacts (node_modules, .venv, __pycache__ …)."""
    found: list[CleanTarget] = []
    seen: set[str] = set()
    cutoff = time.time() - max(0, int(min_age_days)) * 86400

    for root in roots:
        if len(found) >= limit:
            break
        if deadline is not None and time.monotonic() > deadline:
            break
        root = os.path.normpath(str(root))
        if not root or not os.path.isdir(root) or os.path.islink(root):
            continue
        stack = [(root, 0)]
        while stack and len(found) < limit:
            if deadline is not None and time.monotonic() > deadline:
                break
            current, depth = stack.pop()
            try:
                entries = sorted(os.scandir(current), key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                        continue
                    name = entry.name
                    if name in _SKIP_DIR_NAMES:
                        continue
                    if _is_artifact_dir(entry.path, name):
                        norm = os.path.normpath(entry.path)
                        if norm in seen:
                            continue
                        try:
                            mtime = entry.stat(follow_symlinks=False).st_mtime
                        except OSError:
                            continue
                        if mtime > cutoff and min_age_days > 0:
                            continue
                        if _artifact_is_protected(norm):
                            continue
                        seen.add(norm)
                        base = name if name not in ("venv", "env") else "venv"
                        parent_name = os.path.basename(current)
                        found.append(CleanTarget(
                            id="project:" + norm,
                            name=base,
                            group="projects",
                            paths=[norm],
                            kind="tree",
                            risk=ARTIFACT_RISK.get(base, "moderate"),
                            icon="package" if base != "target" and base != "build" else "hammer",
                            description=parent_name,
                            source="project",
                        ))
                        continue
                    # hidden directories (other than artifacts) are not project code
                    if name.startswith("."):
                        continue
                    if depth + 1 <= max_depth:
                        stack.append((entry.path, depth + 1))
                except OSError:
                    continue
    found.sort(key=lambda t: t.paths[0].lower())
    return found


# ------------------------------------------------------------------ report --

def build_targets(platform: BasePlatform, *, include_projects: bool = True,
                  project_roots: Optional[Iterable[str]] = None,
                  project_min_age_days: int = 7,
                  deadline: Optional[float] = None) -> list[CleanTarget]:
    targets = list(platform.targets())
    if include_projects:
        roots = list(project_roots) if project_roots is not None else platform.project_roots()
        if roots:
            targets.extend(find_project_artifacts(
                roots, min_age_days=project_min_age_days, deadline=deadline,
            ))
    return targets


def scan_all(platform: BasePlatform, *, whitelist: Optional[Iterable[str]] = None,
             include_projects: bool = True,
             project_roots: Optional[Iterable[str]] = None,
             project_min_age_days: int = 7,
             only_group: Optional[str] = None,
             timeout: float = 120.0,
             targets: Optional[list[CleanTarget]] = None) -> dict:
    """Scan all targets and return a JSON-friendly report dict."""
    policy = platform.safety_policy(whitelist)
    deadline = time.monotonic() + timeout if timeout else None
    if targets is None:
        targets = build_targets(
            platform, include_projects=include_projects,
            project_roots=project_roots, project_min_age_days=project_min_age_days,
            deadline=deadline,
        )
    if only_group:
        targets = [t for t in targets if t.group == only_group]

    scans: list[TargetScan] = []
    for target in targets:
        scans.append(scan_target(target, policy, deadline=deadline))

    total_bytes = sum(s.bytes for s in scans if not s.skipped)
    total_files = sum(s.files for s in scans if not s.skipped)
    total_items = sum(s.items for s in scans if not s.skipped)
    group_totals: dict[str, dict] = {}
    for s in scans:
        if s.skipped:
            continue
        g = group_totals.setdefault(s.target.group, {"bytes": 0, "files": 0, "items": 0})
        g["bytes"] += s.bytes
        g["files"] += s.files
        g["items"] += s.items
    return {
        "platform": platform.name,
        "platform_label": platform.label,
        "home": platform.home,
        "generated_at": time.time(),
        "targets": [s.to_dict() for s in scans],
        "group_totals": group_totals,
        "totals": {
            "bytes": total_bytes,
            "files": total_files,
            "items": total_items,
            "targets": len(scans),
            "nonempty_targets": sum(1 for s in scans if not s.skipped and s.bytes > 0),
        },
    }


def target_from_report(entry: dict) -> CleanTarget:
    """Rebuild a :class:`CleanTarget` from a scan report entry (for clean APIs)."""
    return CleanTarget(
        id=entry["id"], name=entry.get("name", entry["id"]),
        group=entry.get("group", ""), paths=list(entry.get("paths", [])),
        kind=entry.get("kind", "contents"), exclude=list(entry.get("exclude", [])),
        risk=entry.get("risk", "safe"), min_age_days=int(entry.get("min_age_days", 0) or 0),
        description=entry.get("description", ""), icon=entry.get("icon", "folder"),
        source=entry.get("source", "builtin"),
    )
