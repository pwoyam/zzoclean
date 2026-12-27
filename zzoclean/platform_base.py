"""Platform abstraction shared by macOS, Windows and (as a bonus) Linux.

Each operating system module (``platform_mac.py``, ``platform_win.py``,
``platform_linux.py``) subclasses :class:`BasePlatform` and describes:

* the cleanup targets (paths, groups, risk levels)
* installed apps + their leftover locations
* startup items
* trash handling / DNS flush / reveal-in-file-manager
* live system health (psutil)
"""
from __future__ import annotations

import glob as _glob
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Iterable, Optional

from . import __version__
from .safety import SafetyPolicy
from .util import human_size, unique_destination


@dataclass
class CleanTarget:
    """One selectable cleanup item shown in the UI / CLI."""

    id: str
    name: str                              # English display name (i18n key: target.<id>)
    group: str                             # system | app_cache | logs | trash | browser | developer | projects
    paths: list[str] = field(default_factory=list)
    kind: str = "contents"                 # contents | tree | files
    exclude: list[str] = field(default_factory=list)
    risk: str = "safe"                     # safe | moderate
    min_age_days: int = 0
    description: str = ""
    icon: str = "folder"
    source: str = "builtin"                # builtin | project

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "name_key": "target.%s" % self.id,
            "group": self.group,
            "group_key": "group.%s" % self.group,
            "paths": list(self.paths),
            "kind": self.kind,
            "exclude": list(self.exclude),
            "risk": self.risk,
            "min_age_days": self.min_age_days,
            "description": self.description,
            "icon": self.icon,
            "source": self.source,
        }


class BasePlatform:
    name = "linux"
    label = "Linux"
    is_windows = False
    supports_orphans = True

    def __init__(self, home: Optional[str] = None, env: Optional[dict] = None):
        self.home = os.path.abspath(os.path.expanduser(home)) if home else os.path.expanduser("~")
        self.env = dict(os.environ)
        if env:
            self.env.update({k: v for k, v in env.items() if v is not None})

    # ------------------------------------------------------------ paths ---

    def join(self, *parts) -> str:
        cleaned = [str(p).strip("/\\") if i else str(p) for i, p in enumerate(parts) if str(p)]
        if not cleaned:
            return ""
        out = cleaned[0]
        for part in cleaned[1:]:
            out = os.path.join(out, part)
        return os.path.normpath(out)

    def expand_paths(self, raw_paths: Iterable[str]) -> list[str]:
        """Expand glob patterns and drop duplicates while preserving order."""
        out, seen = [], set()
        for raw in raw_paths:
            raw = str(raw)
            matches = sorted(_glob.glob(raw)) if _glob.has_magic(raw) else [raw]
            for m in matches:
                m = os.path.normpath(m)
                if m not in seen:
                    seen.add(m)
                    out.append(m)
        return out

    # -------------------------------------------------------- description --

    def safety_policy(self, whitelist: Optional[Iterable[str]] = None) -> SafetyPolicy:
        return SafetyPolicy(
            platform=self.name,
            home=self.home,
            env=getattr(self, "env", None),
            whitelist=whitelist,
        )

    def project_roots(self) -> list[str]:
        return []

    def app_roots(self) -> list[str]:
        return []

    def library_roots(self) -> list[str]:
        """Folders where application leftovers are allowed to live."""
        return []

    def trash_dir(self) -> str:
        raise NotImplementedError

    def targets(self) -> list[CleanTarget]:
        return []

    # -------------------------------------------------------------- trash --

    def move_to_trash(self, path: str) -> str:
        trash = self.trash_dir()
        os.makedirs(trash, exist_ok=True)
        dest = unique_destination(trash, os.path.basename(path.rstrip("/\\")), is_windows=self.is_windows)
        shutil.move(path, dest)
        return dest

    # -------------------------------------------------------------- apps ---

    def list_apps(self) -> list[dict]:
        return []

    def leftovers_for(self, app: dict) -> list[str]:
        return []

    def orphan_leftovers(self, installed: list[dict]) -> list[dict]:
        return []

    def is_app_path(self, path: str) -> bool:
        ap = os.path.abspath(path)
        for root in self.app_roots():
            r = os.path.abspath(root)
            try:
                if os.path.commonpath([ap, r]) == r and ap != r:
                    return True
            except ValueError:
                continue
        return False

    # ----------------------------------------------------------- startup ---

    def startup_items(self) -> list[dict]:
        return []

    # ----------------------------------------------------------- utilities -

    def run_command(self, args: list[str], timeout: int = 20) -> dict:
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
            return {
                "ok": proc.returncode == 0,
                "code": proc.returncode,
                "args": list(args),
                "stdout": (proc.stdout or "").strip()[:500],
                "stderr": (proc.stderr or "").strip()[:500],
            }
        except FileNotFoundError:
            return {"ok": False, "code": 127, "args": list(args), "stdout": "", "stderr": "command not found"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "code": -1, "args": list(args), "stdout": "", "stderr": "timed out"}
        except OSError as exc:
            return {"ok": False, "code": -1, "args": list(args), "stdout": "", "stderr": str(exc)}

    def flush_dns(self, elevate: bool = False) -> dict:
        return {"ok": False, "message": "not supported", "steps": []}

    def reveal(self, path: str) -> bool:
        return False

    # ------------------------------------------------------------ health ---

    def status(self) -> dict:
        """Live system health snapshot (CPU / memory / disk / uptime)."""
        info = {
            "platform": self.name,
            "platform_label": self.label,
            "version": __version__,
            "home": self.home,
            "hostname": os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", ""),
            "cpu": {"percent": 0.0, "count": os.cpu_count() or 0, "load": []},
            "memory": {"total": 0, "used": 0, "available": 0, "percent": 0.0},
            "disk": {"total": 0, "used": 0, "free": 0, "percent": 0.0, "mount": self.home},
            "disks": [],
            "uptime_seconds": 0,
            "uptime": "",
            "health_score": 100,
            "health_label": "excellent",
        }
        try:
            import psutil
        except ImportError:
            return info
        try:
            info["cpu"]["count"] = psutil.cpu_count(logical=True) or info["cpu"]["count"]
            info["cpu"]["percent"] = round(psutil.cpu_percent(interval=0.05), 1)
            try:
                info["cpu"]["load"] = [round(x, 2) for x in os.getloadavg()]
            except (OSError, AttributeError):
                pass
            vm = psutil.virtual_memory()
            info["memory"] = {
                "total": int(vm.total),
                "used": int(vm.total - vm.available),
                "available": int(vm.available),
                "percent": round(vm.percent, 1),
            }
        except Exception:
            pass
        try:
            anchor = self.home if os.path.exists(self.home) else "/"
            du = psutil.disk_usage(anchor)
            info["disk"] = {
                "total": int(du.total),
                "used": int(du.used),
                "free": int(du.free),
                "percent": round(du.percent, 1),
                "mount": anchor,
            }
            disks = []
            seen = set()
            for part in psutil.disk_partitions(all=False):
                if part.mountpoint in seen:
                    continue
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                except (PermissionError, OSError):
                    continue
                seen.add(part.mountpoint)
                disks.append({
                    "device": part.device,
                    "mount": part.mountpoint,
                    "fstype": part.fstype,
                    "total": int(usage.total),
                    "used": int(usage.used),
                    "free": int(usage.free),
                    "percent": round(usage.percent, 1),
                })
            info["disks"] = disks
        except Exception:
            pass
        try:
            import psutil as _ps
            boot = _ps.boot_time()
            up = max(0, int(time.time() - boot))
            info["uptime_seconds"] = up
            days, rem = divmod(up, 86400)
            hours, rem = divmod(rem, 3600)
            mins = rem // 60
            parts = []
            if days:
                parts.append("%dd" % days)
            if hours:
                parts.append("%dh" % hours)
            parts.append("%dm" % mins)
            info["uptime"] = " ".join(parts)
        except Exception:
            pass
        score, label = _health_score(
            info["cpu"].get("percent", 0),
            info["memory"].get("percent", 0),
            info["disk"].get("percent", 0),
        )
        info["health_score"] = score
        info["health_label"] = label
        return info


def _health_score(cpu: float, mem: float, disk: float) -> tuple[int, str]:
    """Combine CPU, memory and disk usage into a 0-100 health score."""
    score = 100.0
    if cpu > 95:
        score -= 30
    elif cpu > 85:
        score -= 18
    elif cpu > 70:
        score -= 10
    elif cpu > 50:
        score -= 4
    if mem > 95:
        score -= 30
    elif mem > 85:
        score -= 18
    elif mem > 70:
        score -= 8
    elif mem > 55:
        score -= 3
    if disk > 97:
        score -= 35
    elif disk > 92:
        score -= 22
    elif disk > 85:
        score -= 12
    elif disk > 75:
        score -= 5
    score = int(max(0, min(100, round(score))))
    if score >= 85:
        label = "excellent"
    elif score >= 70:
        label = "good"
    elif score >= 50:
        label = "fair"
    else:
        label = "needs attention"
    return score, label


def humanize_status(info: dict) -> dict:
    """Add human-readable size fields to a status dict (for CLI/UI)."""
    out = dict(info)
    mem = dict(out.get("memory") or {})
    for k in ("total", "used", "available"):
        if k in mem:
            mem[k + "_human"] = human_size(mem[k])
    out["memory"] = mem
    disk = dict(out.get("disk") or {})
    for k in ("total", "used", "free"):
        if k in disk:
            disk[k + "_human"] = human_size(disk[k])
    out["disk"] = disk
    disks = []
    for d in out.get("disks") or []:
        d2 = dict(d)
        for k in ("total", "used", "free"):
            if k in d2:
                d2[k + "_human"] = human_size(d2[k])
        disks.append(d2)
    out["disks"] = disks
    return out


def _norm_join_norm(p: str) -> str:
    return os.path.normpath(str(p))


def within_path(child: str, parent: str) -> bool:
    """Host-native path containment check (no symlink resolution)."""
    c, p = _norm_join_norm(child), _norm_join_norm(parent)
    if c == p:
        return True
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:
        return False


def subtract_overlaps(targets: list[CleanTarget]) -> list[CleanTarget]:
    """Prevent double counting: exclude paths owned by another target.

    A ``contents`` target such as ``~/Library/Caches`` would also include the
    browser or pip cache folders that are reported as their own targets.  Any
    path that belongs to another target and lives inside a contents target is
    added to that target's ``exclude`` list (and skipped by scanner/cleaner).
    """
    for target in targets:
        if target.kind != "contents":
            continue
        extra: list[str] = []
        roots = [_norm_join_norm(p) for p in target.paths]
        for other in targets:
            if other is target:
                continue
            for p in other.paths:
                np = _norm_join_norm(p)
                for root in roots:
                    if within_path(np, root) and np != root:
                        # exclude the *top-level child* of root that holds the other
                        # target, so the broad target can never delete it wholesale
                        try:
                            rel = os.path.relpath(np, root)
                        except ValueError:
                            continue
                        top = rel.split(os.sep)[0]
                        if not top or top in (".", ".."):
                            continue
                        child = os.path.normpath(os.path.join(root, top))
                        if child not in extra:
                            extra.append(child)
        merged = list(target.exclude)
        for e in extra:
            if e not in merged:
                merged.append(e)
        target.exclude = merged
    return targets
