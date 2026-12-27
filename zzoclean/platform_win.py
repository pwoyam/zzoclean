"""Windows platform implementation for zzoClean."""
from __future__ import annotations

import glob as _glob
import ntpath
import os
import re
import subprocess
from typing import Iterable, Optional

from .platform_base import BasePlatform, CleanTarget, subtract_overlaps
from .safety import SafetyPolicy

_NATIVE_WIN = os.name == "nt"

_SYSTEM_APPDATA_DIRS = {
    "microsoft", "packages", "programs", "temp", "temporary internet files",
    "connecteddevicesplatform", "crashdumps", "docker", "pub", "publishers",
    "virtualstore", "history", "inetcache", "tiledatalayer", "comms", "pbr",
    "peerdistcache", "squirreltemp", "nuget", "pip", "pnpm", "yarn", "uv",
    "go-build", "npm-cache", "nvidia", "nvidia corporation", "amd", "intel",
    "google", "mozilla", "placeholdertilelogofolder", "d3dscache", "iconcache",
    "thumbcache", "application data", "low", "elevateddiagnostics",
    "windows", "common files", "desktop.ini", "microsoft edge", "packages",
}

_SYSTEM_PROGRAMDATA_DIRS = {
    "microsoft", "package cache", "windows defender", "windows", "usOshared".lower(),
    "nvidia corporation", "amd", "intel", "apple", "google", "mozilla", "docker",
    "chocolatey", "nuget", "package management", "microsoft update health tools",
}

_SYSTEM_NAMES = {"microsoft", "windows", "system", "update", "security", "common"}


def _reg_query(key, name, default=""):
    try:
        import winreg
        value, _ = winreg.QueryValueEx(key, name)
        return value
    except Exception:
        return default


def _read_uninstall_registry() -> list[dict]:
    """Read the Windows ``Uninstall`` registry keys (native Windows only)."""
    entries: list[dict] = []
    try:
        import winreg
    except ImportError:
        return entries
    hives = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKCU"),
    ]
    views = [winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY]
    seen = set()
    for hive, subkey, hive_name in hives:
        for view in views:
            try:
                root = winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with root:
                idx = 0
                while True:
                    try:
                        child_name = winreg.EnumKey(root, idx)
                    except OSError:
                        break
                    idx += 1
                    full = subkey + "\\" + child_name
                    if (hive_name, full.lower()) in seen:
                        continue
                    try:
                        with winreg.OpenKey(hive, full, 0, winreg.KEY_READ | view) as child:
                            name = _reg_query(child, "DisplayName")
                            if not name:
                                continue
                            entry = {
                                "name": str(name),
                                "version": str(_reg_query(child, "DisplayVersion", "")),
                                "publisher": str(_reg_query(child, "Publisher", "")),
                                "install_location": str(_reg_query(child, "InstallLocation", "")),
                                "uninstall_string": str(_reg_query(child, "UninstallString", "")),
                                "display_icon": str(_reg_query(child, "DisplayIcon", "")),
                                "estimated_size_kb": int(_reg_query(child, "EstimatedSize", 0) or 0),
                                "registry_key": full,
                                "hive": hive_name,
                                "system_component": bool(_reg_query(child, "SystemComponent", 0)),
                                "parent_key": str(_reg_query(child, "ParentKeyName", "")),
                            }
                    except OSError:
                        continue
                    seen.add((hive_name, full.lower()))
                    entries.append(entry)
    return entries


def entries_to_apps(entries: Iterable[dict], with_size: bool = True) -> list[dict]:
    """Convert raw registry uninstall entries to zzoClean app records."""
    from .scanner import dir_size

    apps = []
    for entry in entries:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        low = name.lower()
        if entry.get("system_component") or entry.get("parent_key"):
            continue
        if low.startswith(("update for", "security update", "hotfix for")):
            continue
        loc = str(entry.get("install_location") or "").strip().strip('"')
        if loc and loc.endswith("\\"):
            loc = loc.rstrip("\\")
        size = int(entry.get("estimated_size_kb") or 0) * 1024
        files = 0
        partial = False
        if loc and os.path.isdir(loc) and with_size:
            measured, files, denied = dir_size(loc, timeout=3.0)
            if measured:
                size = measured
            partial = denied > 0
        apps.append({
            "id": (loc or entry.get("registry_key") or name),
            "path": loc,
            "name": name,
            "bundle_id": "",
            "version": str(entry.get("version") or ""),
            "publisher": str(entry.get("publisher") or ""),
            "size": size,
            "files": files,
            "size_partial": partial,
            "source": "registry",
            "registry_key": entry.get("registry_key", ""),
            "hive": entry.get("hive", ""),
            "uninstall_string": str(entry.get("uninstall_string") or ""),
            "platform": "win32",
        })
    apps.sort(key=lambda a: (-a["size"], a["name"].lower()))
    return apps


class WinPlatform(BasePlatform):
    name = "win32"
    label = "Windows"
    is_windows = True

    def __init__(self, home: Optional[str] = None, env: Optional[dict] = None,
                 trash_dir: Optional[str] = None,
                 registry_entries: Optional[list[dict]] = None,
                 run_entries: Optional[list[dict]] = None,
                 app_roots: Optional[list[str]] = None):
        merged_env = dict(os.environ)
        if env:
            merged_env.update({k: v for k, v in env.items() if v is not None})
        if home is None:
            for k, v in merged_env.items():
                if k.lower() == "userprofile" and v:
                    home = v
                    break
        super().__init__(home=home, env=merged_env)
        self._trash_dir = trash_dir
        self._registry_entries = registry_entries
        self._run_entries = run_entries
        self._app_roots = app_roots
        self._native = _NATIVE_WIN

    # ------------------------------------------------------------ paths ---

    def join(self, *parts) -> str:
        flat: list[str] = []
        for i, p in enumerate(parts):
            p = str(p)
            if not p:
                continue
            if i == 0:
                flat.append(p)
            else:
                flat.extend([seg for seg in re.split(r"[\\/]+", p) if seg])
        if not flat:
            return ""
        if self._native:
            return ntpath.normpath(ntpath.join(*flat))
        return os.path.normpath(os.path.join(*flat))

    def _e(self, key: str, default: str = "") -> str:
        want = key.lower()
        for k, v in self.env.items():
            if k.lower() == want and v:
                return str(v)
        return default

    @property
    def appdata(self) -> str:
        return self.join(self._e("APPDATA", self.join(self.home, "AppData", "Roaming")))

    @property
    def localappdata(self) -> str:
        return self.join(self._e("LOCALAPPDATA", self.join(self.home, "AppData", "Local")))

    @property
    def programdata(self) -> str:
        return self.join(self._e("PROGRAMDATA", r"C:\ProgramData"))

    @property
    def program_files(self) -> str:
        return self.join(self._e("PROGRAMFILES", r"C:\Program Files"))

    @property
    def program_files_x86(self) -> str:
        return self.join(self._e("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))

    @property
    def windir(self) -> str:
        return self.join(self._e("WINDIR", self._e("SystemRoot", r"C:\Windows")))

    @property
    def temp_dir(self) -> str:
        return self.join(self._e("TEMP", self._e("TMP", self.join(self.localappdata, "Temp"))))

    @property
    def system_drive(self) -> str:
        return self._e("SYSTEMDRIVE", "C:")

    def _recycle_bin(self) -> str:
        sd = self.system_drive
        if re.match(r"^[A-Za-z]:$", sd):
            return sd + "\\$Recycle.Bin"
        return self.join(sd, "$Recycle.Bin")

    def trash_dir(self) -> str:
        return self._trash_dir or self.join(self.localappdata, "ZZOCleanTrash")

    def app_roots(self) -> list[str]:
        if self._app_roots is not None:
            return list(self._app_roots)
        return [
            self.program_files, self.program_files_x86,
            self.join(self.localappdata, "Programs"),
        ]

    def project_roots(self) -> list[str]:
        return [
            self.join(self.home, "Projects"),
            self.join(self.home, "source", "repos"),
            self.join(self.home, "dev"),
            self.join(self.home, "code"),
            self.join(self.home, "repos"),
            self.join(self.home, "GitHub"),
            self.join(self.home, "workspace"),
        ]

    def library_roots(self) -> list[str]:
        return [
            self.appdata,
            self.localappdata,
            self.join(self.localappdata, "Programs"),
            self.join(self.appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
        ]

    # ---------------------------------------------------------- targets ---

    def targets(self) -> list[CleanTarget]:
        la = self.localappdata
        ra = self.appdata
        pd = self.programdata
        targets: list[CleanTarget] = []

        targets.append(CleanTarget(
            id="win_temp", name="Temporary files", group="system", paths=[self.temp_dir],
            kind="contents", risk="safe", icon="cache",
            description="User temporary files (%TEMP%). Files in use are skipped.",
        ))
        targets.append(CleanTarget(
            id="win_crash_dumps", name="Crash dumps", group="system",
            paths=[self.join(la, "CrashDumps")], kind="contents", risk="safe", icon="alert",
            description="Application crash dump files.",
        ))
        targets.append(CleanTarget(
            id="win_inet_cache", name="Windows internet cache", group="system",
            paths=[self.join(la, "Microsoft", "Windows", "INetCache"),
                   self.join(la, "Microsoft", "Windows", "Temporary Internet Files")],
            kind="contents", risk="safe", icon="globe",
            description="WinINet / Internet Explorer cache used by Windows.",
        ))
        targets.append(CleanTarget(
            id="win_thumbnails", name="Thumbnail cache", group="system",
            paths=self.expand_paths([
                self.join(la, "Microsoft", "Windows", "Explorer", "thumbcache_*.db"),
                self.join(la, "Microsoft", "Windows", "Explorer", "iconcache_*.db"),
            ]),
            kind="files", risk="safe", icon="image",
            description="Explorer thumbnail and icon cache databases.",
        ))
        targets.append(CleanTarget(
            id="win_error_reports", name="Windows error reports", group="logs",
            paths=[self.join(la, "Microsoft", "Windows", "WER", "ReportArchive"),
                   self.join(la, "Microsoft", "Windows", "WER", "ReportQueue")],
            kind="contents", risk="safe", icon="doc",
            description="Windows Error Reporting archives (per-user).",
        ))
        targets.append(CleanTarget(
            id="win_recycle_bin", name="Recycle Bin", group="trash",
            paths=[self._recycle_bin()], kind="contents", risk="moderate", icon="trash",
            description="Files currently in the Recycle Bin. This cannot be undone.",
        ))

        # --- browsers (per-profile cache folders)
        browser_specs = {
            "win_browser_chrome": ("Google Chrome cache", [la], ["Google", "Chrome", "User Data"]),
            "win_browser_edge": ("Microsoft Edge cache", [la], ["Microsoft", "Edge", "User Data"]),
            "win_browser_brave": ("Brave cache", [la], ["BraveSoftware", "Brave-Browser", "User Data"]),
            "win_browser_chromium": ("Chromium cache", [la], ["Chromium", "User Data"]),
            "win_browser_vivaldi": ("Vivaldi cache", [la], ["Vivaldi", "User Data"]),
        }
        for tid, (name, bases, parts) in browser_specs.items():
            paths = []
            for base in bases:
                profile_root = self.join(base, *parts)
                for cache_name in ("Cache", "Code Cache", "GPUCache"):
                    paths.extend(
                        self.expand_paths([self.join(profile_root, "*", cache_name)])
                    )
            targets.append(CleanTarget(
                id=tid, name=name, group="browser", paths=paths, kind="contents",
                risk="safe", icon="globe",
                description="Browser cache files (history and passwords are kept).",
            ))
        targets.append(CleanTarget(
            id="win_browser_firefox", name="Firefox cache", group="browser",
            paths=self.expand_paths([
                self.join(la, "Mozilla", "Firefox", "Profiles", "*", "cache2"),
            ]),
            kind="contents", risk="safe", icon="globe",
            description="Firefox cache files (profiles and passwords are kept).",
        ))
        targets.append(CleanTarget(
            id="win_browser_opera", name="Opera cache", group="browser",
            paths=[self.join(ra, "Opera Software", "Opera Stable", "Cache"),
                   self.join(la, "Opera Software", "Opera Stable", "Cache")],
            kind="contents", risk="safe", icon="globe",
            description="Opera cache files.",
        ))

        # --- developer caches
        targets.extend([
            CleanTarget(
                id="win_dev_npm", name="npm cache", group="developer",
                paths=[self.join(ra, "npm-cache", "_cacache"),
                       self.join(ra, "npm-cache", "_logs"),
                       self.join(la, "npm-cache", "_cacache"),
                       self.join(la, "npm-cache", "_logs"),
                       self.join(self.home, ".npm", "_cacache")],
                kind="contents", risk="safe", icon="package",
                description="npm package cache — rebuilt automatically on next install.",
            ),
            CleanTarget(
                id="win_dev_pnpm", name="pnpm store", group="developer",
                paths=[self.join(la, "pnpm", "store"), self.join(self.home, ".pnpm-store")],
                kind="contents", risk="moderate", icon="package",
                description="pnpm content-addressable store.",
            ),
            CleanTarget(
                id="win_dev_yarn", name="Yarn cache", group="developer",
                paths=[self.join(la, "Yarn", "Cache"), self.join(la, "Yarn", "Berry", "cache"),
                       self.join(self.home, ".yarn", "berry", "cache")],
                kind="contents", risk="safe", icon="package",
                description="Yarn package cache.",
            ),
            CleanTarget(
                id="win_dev_pip", name="pip cache", group="developer",
                paths=[self.join(la, "pip", "Cache")],
                kind="contents", risk="safe", icon="package",
                description="Python wheel cache used by pip.",
            ),
            CleanTarget(
                id="win_dev_uv", name="uv cache", group="developer",
                paths=[self.join(la, "uv", "cache")],
                kind="contents", risk="safe", icon="package",
                description="uv Python package cache.",
            ),
            CleanTarget(
                id="win_dev_cargo", name="Cargo registry cache", group="developer",
                paths=[self.join(self.home, ".cargo", "registry", "cache")],
                kind="contents", risk="safe", icon="package",
                description="Downloaded Rust crate archives.",
            ),
            CleanTarget(
                id="win_dev_gradle", name="Gradle caches", group="developer",
                paths=[self.join(self.home, ".gradle", "caches")],
                kind="contents", risk="moderate", icon="package",
                description="Gradle dependency cache (re-downloaded when needed).",
            ),
            CleanTarget(
                id="win_dev_nuget_http", name="NuGet HTTP cache", group="developer",
                paths=[self.join(la, "NuGet", "v3-cache")],
                kind="contents", risk="safe", icon="package",
                description="NuGet HTTP response cache.",
            ),
            CleanTarget(
                id="win_dev_nuget", name="NuGet packages cache", group="developer",
                paths=[self.join(self.home, ".nuget", "packages")],
                kind="contents", risk="moderate", icon="package",
                description="Global NuGet package folder (restored again on build).",
            ),
            CleanTarget(
                id="win_dev_go", name="Go build cache", group="developer",
                paths=[self.join(la, "go-build")],
                kind="contents", risk="safe", icon="package",
                description="Compiled Go package cache.",
            ),
            CleanTarget(
                id="win_dev_docker_logs", name="Docker Desktop logs", group="developer",
                paths=[self.join(la, "Docker", "log")],
                kind="contents", risk="safe", icon="cpu",
                description="Docker Desktop logs.",
            ),
        ])

        subtract_overlaps(targets)
        return targets

    # -------------------------------------------------------------- apps ---

    def _registry(self) -> list[dict]:
        if self._registry_entries is not None:
            return list(self._registry_entries)
        if self._native:
            return _read_uninstall_registry()
        return []

    def list_apps(self) -> list[dict]:
        entries = self._registry()
        apps = entries_to_apps(entries)
        known_paths = {os.path.normcase(os.path.normpath(a["path"])) for a in apps if a.get("path")}
        # apps in %LOCALAPPDATA%\Programs that are not in the registry
        programs_root = self.join(self.localappdata, "Programs")
        if os.path.isdir(programs_root):
            from .scanner import dir_size
            try:
                children = sorted(os.scandir(programs_root), key=lambda e: e.name.lower())
            except OSError:
                children = []
            for child in children:
                if not child.is_dir(follow_symlinks=False) or child.is_symlink():
                    continue
                norm = os.path.normcase(os.path.normpath(child.path))
                if norm in known_paths:
                    continue
                size, files, denied = dir_size(child.path, timeout=3.0)
                apps.append({
                    "id": child.path, "path": child.path, "name": child.name,
                    "bundle_id": "", "version": "", "publisher": "",
                    "size": size, "files": files, "size_partial": denied > 0,
                    "source": "folder", "registry_key": "", "hive": "",
                    "uninstall_string": "", "platform": "win32",
                })
        apps.sort(key=lambda a: (-a.get("size", 0), a["name"].lower()))
        return apps

    def leftovers_for(self, app: dict) -> list[dict]:
        name = str(app.get("name") or "").strip()
        publisher = str(app.get("publisher") or "").strip()
        install_loc = str(app.get("path") or "").strip()
        if len(name) < 3:
            return []
        low_name = name.lower()
        if low_name in _SYSTEM_NAMES:
            return []
        en = _glob.escape(name)
        ep = _glob.escape(publisher) if len(publisher) >= 3 else ""

        patterns: list[tuple[str, str]] = []
        for base, kind in ((self.appdata, "roaming"), (self.localappdata, "local")):
            patterns.append((self.join(base, name), kind))
            patterns.append((self.join(base, en) + "*", kind))
            if ep:
                patterns.append((self.join(base, publisher, name), kind))
        patterns += [
            (self.join(self.programdata, name), "programdata"),
            (self.join(self.programdata, en) + "*", "programdata"),
            (self.join(self.appdata, "Microsoft", "Windows", "Start Menu", "Programs", en) + "*.lnk", "shortcut"),
            (self.join(self.programdata, "Microsoft", "Windows", "Start Menu", "Programs", en) + "*.lnk", "shortcut"),
        ]
        if install_loc:
            parent = ntpath.dirname(install_loc) if self._native else os.path.dirname(install_loc)
            for base, kind in ((self.appdata, "roaming"), (self.localappdata, "local")):
                if parent and self._same_path(parent, base):
                    patterns.append((self.join(base, name), kind))

        out: dict[str, dict] = {}
        app_norm = self._norm(install_loc) if install_loc else ""
        for pattern, kind in patterns:
            for match in sorted(_glob.glob(pattern)):
                norm = os.path.normpath(match)
                if not os.path.lexists(norm):
                    continue
                if app_norm and self._norm(norm) == app_norm:
                    continue
                base_name = os.path.basename(norm).lower()
                if base_name in _SYSTEM_NAMES or base_name in _SYSTEM_APPDATA_DIRS and low_name in ("microsoft",):
                    continue
                confidence = "certain" if publisher and self._norm(publisher) in self._norm(norm) and len(publisher) >= 3 else "name"
                prev = out.get(norm)
                if prev is None or (prev["confidence"] == "name" and confidence == "certain"):
                    out[norm] = {"path": norm, "kind": kind, "confidence": confidence}
        return list(out.values())

    def orphan_leftovers(self, installed: list[dict], with_size: bool = True) -> list[dict]:
        from .scanner import dir_size

        names: set[str] = set()
        paths: set[str] = set()
        for app in installed:
            n = str(app.get("name") or "").strip().lower()
            if n:
                names.add(n)
                names.update(tok for tok in re.split(r"[\s\-_\.]+", n) if len(tok) >= 4)
            if app.get("path"):
                paths.add(self._norm(app["path"]))

        def matched(dir_name: str) -> bool:
            low = dir_name.lower()
            if low in names:
                return True
            if any(low in n or n in low for n in names if len(n) >= 4):
                return True
            return False

        results: list[dict] = []
        roots = [
            (self.appdata, "roaming", _SYSTEM_APPDATA_DIRS),
            (self.localappdata, "local", _SYSTEM_APPDATA_DIRS),
            (self.join(self.localappdata, "Programs"), "programs", set()),
            (self.programdata, "programdata", _SYSTEM_PROGRAMDATA_DIRS),
        ]
        for root, kind, ignore in roots:
            if not os.path.isdir(root) or os.path.islink(root):
                continue
            try:
                entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in entries:
                if not entry.is_dir(follow_symlinks=False) or entry.is_symlink():
                    continue
                low = entry.name.lower()
                if low in ignore or low.startswith(".") or low.startswith("$"):
                    continue
                if matched(entry.name):
                    continue
                if self._norm(entry.path) in paths:
                    continue
                size, files = 0, 0
                if with_size:
                    size, files, _ = dir_size(entry.path, timeout=2.0)
                results.append({
                    "path": os.path.normpath(entry.path),
                    "identifier": entry.name,
                    "kind": kind,
                    "size": size,
                    "files": files,
                    "risk": "moderate",
                    "confidence": "possible",
                })
        return results

    def registry_orphans(self, installed: list[dict]) -> list[dict]:
        """Uninstall registry entries whose install folder no longer exists."""
        out = []
        seen_paths = {self._norm(a.get("path", "")) for a in installed if a.get("path")}
        for entry in self._registry():
            loc = str(entry.get("install_location") or "").strip().strip('"')
            if not loc:
                continue
            if not os.path.isdir(loc) and self._norm(loc) not in seen_paths:
                if str(entry.get("system_component")) == "True" or entry.get("parent_key"):
                    continue
                out.append({
                    "name": entry.get("name", ""),
                    "registry_key": entry.get("registry_key", ""),
                    "hive": entry.get("hive", ""),
                    "uninstall_string": entry.get("uninstall_string", ""),
                })
        return out

    @staticmethod
    def _norm(p: str) -> str:
        return os.path.normcase(os.path.normpath(str(p)))

    def _same_path(self, a: str, b: str) -> bool:
        if not a or not b:
            return False
        return self._norm(a) == self._norm(b)

    # ----------------------------------------------------------- startup ---

    def startup_items(self) -> list[dict]:
        items: list[dict] = []
        run_entries = self._run_entries
        if run_entries is None:
            run_entries = self._native_run_entries()
        for entry in run_entries or []:
            items.append({
                "label": entry.get("name", ""),
                "name": entry.get("name", ""),
                "path": entry.get("key", ""),
                "scope": entry.get("scope", "user_run"),
                "program": entry.get("command", ""),
                "run_at_load": None,
            })
        startup_dirs = [
            (self.join(self.appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup"), "user_startup"),
            (self.join(self.programdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup"), "machine_startup"),
        ]
        for directory, scope in startup_dirs:
            if not os.path.isdir(directory):
                continue
            try:
                names = sorted(os.listdir(directory))
            except OSError:
                continue
            for name in names:
                if name.lower() == "desktop.ini":
                    continue
                items.append({
                    "label": name,
                    "name": os.path.splitext(name)[0],
                    "path": os.path.join(directory, name),
                    "scope": scope,
                    "program": "",
                    "run_at_load": None,
                })
        return items

    def _native_run_entries(self) -> list[dict]:
        if not self._native:
            return []
        out = []
        try:
            import winreg
        except ImportError:
            return out
        specs = [
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "user_run"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "machine_run"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "machine_run"),
        ]
        for hive, subkey, scope in specs:
            try:
                with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                    idx = 0
                    while True:
                        try:
                            n, v, _ = winreg.EnumValue(key, idx)
                        except OSError:
                            break
                        idx += 1
                        out.append({"name": n, "command": str(v), "key": subkey, "scope": scope})
            except OSError:
                continue
        return out

    # --------------------------------------------------------- utilities ---

    def flush_dns(self, elevate: bool = False) -> dict:
        step = self.run_command(["ipconfig", "/flushdns"])
        return {
            "ok": bool(step.get("ok")),
            "message": "DNS cache flushed" if step.get("ok") else "Could not flush the DNS cache",
            "steps": [step],
        }

    def reveal(self, path: str) -> bool:
        if not os.path.exists(path):
            return False
        if self._native:
            try:
                subprocess.Popen(["explorer", "/select,", path])
                return True
            except OSError:
                return False
        return False

    def move_to_trash(self, path: str) -> str:
        """Send a file to the Recycle Bin (native Windows), else move to trash dir."""
        if self._native:
            try:
                from send2trash import send2trash  # type: ignore
                send2trash(path)
                return "recycle-bin"
            except Exception:
                pass
            try:
                import ctypes
                from ctypes import wintypes
                class SHFILEOPSTRUCTW(ctypes.Structure):
                    _fields_ = [
                        ("hwnd", wintypes.HWND),
                        ("wFunc", wintypes.UINT),
                        ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR),
                        ("fFlags", ctypes.c_ushort),
                        ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR),
                    ]
                fo = SHFILEOPSTRUCTW()
                fo.wFunc = 3  # FO_DELETE
                fo.pFrom = os.path.abspath(path) + "\0\0"
                fo.fFlags = 0x0040 | 0x0010 | 0x0400  # ALLOWUNDO | NOCONFIRMATION | NOERRORUI
                rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(fo))
                if rc == 0:
                    return "recycle-bin"
            except Exception:
                pass
            raise OSError("could not move to Recycle Bin: %s" % path)
        return super().move_to_trash(path)

    def safety_policy(self, whitelist: Optional[Iterable[str]] = None) -> SafetyPolicy:
        env = dict(self.env)
        env.setdefault("PROGRAMDATA", self.programdata)
        env.setdefault("PROGRAMFILES", self.program_files)
        env.setdefault("WINDIR", self.windir)
        env.setdefault("APPDATA", self.appdata)
        env.setdefault("LOCALAPPDATA", self.localappdata)
        return SafetyPolicy(platform="win32", home=self.home, env=env, whitelist=whitelist)
