"""macOS platform implementation for zzoClean."""
from __future__ import annotations

import glob as _glob
import os
import plistlib
import re
import time
from typing import Iterable, Optional

from .platform_base import BasePlatform, CleanTarget, subtract_overlaps

# Reverse-DNS style bundle identifier: at least three dot separated segments.
_BUNDLE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+){2,}$")

_SYSTEM_PREFIXES = (
    "com.apple.", "org.cups.", "com.openssh.", "org.xquartz.", "com.oracle.java",
    "org.python.", "com.github.GitHubClient", "com.pwoyam.zzoclean", "dev.zzoclean",
)

_BROWSER_CACHE_DIRS = {
    "mac_browser_safari": [
        ("Caches", "com.apple.Safari"),
    ],
    "mac_browser_chrome": [
        ("Caches", "Google", "Chrome"),
        ("Caches", "com.google.Chrome"),
    ],
    "mac_browser_firefox": [
        ("Caches", "Firefox"),
        ("Caches", "org.mozilla.firefox"),
    ],
    "mac_browser_edge": [
        ("Caches", "com.microsoft.edgemac"),
        ("Caches", "com.microsoft.Edge"),
    ],
    "mac_browser_brave": [
        ("Caches", "BraveSoftware"),
        ("Caches", "com.brave.Browser"),
    ],
    "mac_browser_arc": [
        ("Caches", "company.thebrowser.Browser"),
    ],
    "mac_browser_opera": [
        ("Caches", "com.operasoftware.Opera"),
    ],
    "mac_browser_vivaldi": [
        ("Caches", "Vivaldi"),
    ],
}

_BROWSER_NAMES = {
    "mac_browser_safari": "Safari cache",
    "mac_browser_chrome": "Google Chrome cache",
    "mac_browser_firefox": "Firefox cache",
    "mac_browser_edge": "Microsoft Edge cache",
    "mac_browser_brave": "Brave cache",
    "mac_browser_arc": "Arc cache",
    "mac_browser_opera": "Opera cache",
    "mac_browser_vivaldi": "Vivaldi cache",
}

_DEPLOY_KEY_NAMES = {
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk",
    ".env.production", "server.key", "private.key",
}

DEFAULT_PROJECT_ROOTS = [
    "Projects", "Developer", "dev", "code", "Code", "repos", "src", "GitHub",
    "github", "workspace", "WebstormProjects", "AndroidStudioProjects",
    "PycharmProjects",
]


class MacPlatform(BasePlatform):
    name = "darwin"
    label = "macOS"
    is_windows = False

    def __init__(self, home: Optional[str] = None, env: Optional[dict] = None,
                 app_roots: Optional[list[str]] = None,
                 trash_dir: Optional[str] = None):
        super().__init__(home=home, env=env)
        self._app_roots = app_roots
        self._trash_dir = trash_dir

    # ------------------------------------------------------------ paths ---

    def lib(self, *parts) -> str:
        return os.path.join(self.home, "Library", *parts)

    def trash_dir(self) -> str:
        return self._trash_dir or os.path.join(self.home, ".Trash")

    def app_roots(self) -> list[str]:
        if self._app_roots is not None:
            return list(self._app_roots)
        return ["/Applications", os.path.join(self.home, "Applications")]

    def project_roots(self) -> list[str]:
        return [os.path.join(self.home, name) for name in DEFAULT_PROJECT_ROOTS]

    def library_roots(self) -> list[str]:
        return [
            self.lib("Caches"),
            self.lib("Application Support"),
            self.lib("Preferences"),
            self.lib("Preferences", "ByHost"),
            self.lib("Logs"),
            self.lib("Containers"),
            self.lib("Group Containers"),
            self.lib("Saved Application State"),
            self.lib("WebKit"),
            self.lib("HTTPStorages"),
            self.lib("Application Scripts"),
            self.lib("LaunchAgents"),
        ]

    # ---------------------------------------------------------- targets ---

    def targets(self) -> list[CleanTarget]:
        H = self.home
        lib = self.lib
        targets: list[CleanTarget] = []

        # --- System / user caches & logs
        targets.append(CleanTarget(
            id="mac_user_caches", name="User app caches", group="app_cache",
            paths=[lib("Caches")], kind="contents", risk="safe", icon="cache",
            description="Caches created by applications in ~/Library/Caches.",
        ))
        targets.append(CleanTarget(
            id="mac_user_logs", name="User logs", group="logs",
            paths=[lib("Logs")], kind="contents", risk="safe", icon="doc",
            description="Application log files in ~/Library/Logs.",
        ))
        targets.append(CleanTarget(
            id="mac_diagnostics", name="Diagnostic reports", group="logs",
            paths=[lib("Logs", "DiagnosticReports")], kind="contents", risk="safe",
            icon="alert", description="Crash and diagnostic reports.",
        ))
        targets.append(CleanTarget(
            id="mac_saved_state", name="Saved application state", group="system",
            paths=[lib("Saved Application State")], kind="contents", risk="safe",
            icon="window", description="Window restore snapshots created by macOS.",
        ))
        targets.append(CleanTarget(
            id="mac_trash", name="Trash", group="trash",
            paths=[os.path.join(H, ".Trash")], kind="contents", risk="moderate",
            icon="trash", description="Files currently in the Trash. This cannot be undone.",
        ))

        # --- Browsers
        for tid, parts_list in _BROWSER_CACHE_DIRS.items():
            targets.append(CleanTarget(
                id=tid, name=_BROWSER_NAMES[tid], group="browser",
                paths=[lib(*parts) for parts in parts_list], kind="contents",
                risk="safe", icon="globe",
                description="Browser cache files (history and passwords are kept).",
            ))

        # --- Developer caches
        targets.extend([
            CleanTarget(
                id="mac_dev_npm", name="npm cache", group="developer",
                paths=[os.path.join(H, ".npm", "_cacache"), os.path.join(H, ".npm", "_logs")],
                kind="contents", risk="safe", icon="package",
                description="npm package cache — rebuilt automatically on next install.",
            ),
            CleanTarget(
                id="mac_dev_pnpm", name="pnpm store", group="developer",
                paths=[lib("pnpm", "store"), os.path.join(H, ".pnpm-store"),
                       os.path.join(H, ".local", "share", "pnpm", "store")],
                kind="contents", risk="moderate", icon="package",
                description="pnpm content-addressable store.",
            ),
            CleanTarget(
                id="mac_dev_yarn", name="Yarn cache", group="developer",
                paths=[lib("Caches", "Yarn"), os.path.join(H, ".yarn", "berry", "cache")],
                kind="contents", risk="safe", icon="package",
                description="Yarn package cache.",
            ),
            CleanTarget(
                id="mac_dev_pip", name="pip cache", group="developer",
                paths=[lib("Caches", "pip"), os.path.join(H, ".cache", "pip")],
                kind="contents", risk="safe", icon="package",
                description="Python wheel cache used by pip.",
            ),
            CleanTarget(
                id="mac_dev_uv", name="uv cache", group="developer",
                paths=[lib("Caches", "uv"), os.path.join(H, ".cache", "uv")],
                kind="contents", risk="safe", icon="package",
                description="uv Python package cache.",
            ),
            CleanTarget(
                id="mac_dev_cargo", name="Cargo registry cache", group="developer",
                paths=[os.path.join(H, ".cargo", "registry", "cache")],
                kind="contents", risk="safe", icon="package",
                description="Downloaded Rust crate archives.",
            ),
            CleanTarget(
                id="mac_dev_brew", name="Homebrew cache", group="developer",
                paths=[lib("Caches", "Homebrew")], kind="contents", risk="safe",
                icon="package", description="Downloaded Homebrew bottles and formulae.",
            ),
            CleanTarget(
                id="mac_dev_go", name="Go build cache", group="developer",
                paths=[lib("Caches", "go-build"), os.path.join(H, ".cache", "go-build")],
                kind="contents", risk="safe", icon="package",
                description="Compiled Go package cache.",
            ),
            CleanTarget(
                id="mac_dev_gradle", name="Gradle caches", group="developer",
                paths=[os.path.join(H, ".gradle", "caches")],
                kind="contents", risk="moderate", icon="package",
                description="Gradle dependency cache (re-downloaded when needed).",
            ),
            CleanTarget(
                id="mac_dev_cocoapods", name="CocoaPods cache", group="developer",
                paths=[lib("Caches", "CocoaPods")], kind="contents", risk="safe",
                icon="package", description="CocoaPods spec and pod caches.",
            ),
            CleanTarget(
                id="mac_dev_docker_logs", name="Docker Desktop logs", group="developer",
                paths=[lib("Containers", "com.docker.docker", "Data", "log"),
                       lib("Containers", "com.docker.docker", "Data", "Library", "Logs")],
                kind="contents", risk="safe", icon="cpu",
                description="Docker Desktop container logs.",
            ),
            CleanTarget(
                id="mac_xcode_derived", name="Xcode DerivedData", group="developer",
                paths=[lib("Developer", "Xcode", "DerivedData"),
                       lib("Developer", "CoreSimulator", "Caches")],
                kind="contents", risk="safe", icon="hammer",
                description="Xcode build intermediates, indexes and simulator caches.",
            ),
        ])

        subtract_overlaps(targets)
        return targets

    # -------------------------------------------------------------- apps ---

    def _iter_bundles(self, root: str, max_depth: int = 2):
        root = os.path.abspath(root)
        if not os.path.isdir(root) or os.path.islink(root):
            return
        stack = [(root, 0)]
        while stack:
            current, depth = stack.pop()
            try:
                entries = sorted(os.scandir(current), key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False) and entry.name.lower().endswith(".app"):
                        yield entry.path
                    elif entry.is_dir(follow_symlinks=False) and depth < max_depth - 1 and entry.name.lower() not in ("contents", "frameworks", "resources"):
                        stack.append((entry.path, depth + 1))
                except OSError:
                    continue

    @staticmethod
    def _read_bundle_info(app_path: str) -> dict:
        info = {}
        plist_path = os.path.join(app_path, "Contents", "Info.plist")
        try:
            with open(plist_path, "rb") as fh:
                data = plistlib.load(fh)
            if isinstance(data, dict):
                info = data
        except (OSError, ValueError, plistlib.InvalidFileException):
            info = {}
        stem = os.path.basename(app_path)
        if stem.lower().endswith(".app"):
            stem = stem[:-4]
        name = info.get("CFBundleDisplayName") or info.get("CFBundleName") or stem
        return {
            "name": str(name),
            "bundle_id": str(info.get("CFBundleIdentifier") or ""),
            "version": str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""),
            "executable": str(info.get("CFBundleExecutable") or ""),
        }

    def list_apps(self) -> list[dict]:
        from .scanner import dir_size

        apps: list[dict] = []
        seen = set()
        user_apps_dir = os.path.abspath(os.path.join(self.home, "Applications"))
        for root in self.app_roots():
            for path in self._iter_bundles(root):
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                meta = self._read_bundle_info(path)
                size, files, denied = dir_size(path, timeout=4.0)
                try:
                    modified = os.path.getmtime(path)
                except OSError:
                    modified = 0
                apps.append({
                    "id": path,
                    "path": path,
                    "name": meta["name"],
                    "bundle_id": meta["bundle_id"],
                    "version": meta["version"],
                    "size": size,
                    "files": files,
                    "size_partial": denied > 0,
                    "modified": modified,
                    "source": "user" if os.path.abspath(path).startswith(user_apps_dir + os.sep) else "system",
                    "platform": "darwin",
                })
        apps.sort(key=lambda a: (-a["size"], a["name"].lower()))
        return apps

    def leftovers_for(self, app: dict) -> list[dict]:
        """Return candidate leftover paths for a macOS app bundle."""
        bid = (app.get("bundle_id") or "").strip()
        name = (app.get("name") or "").strip()
        app_path = app.get("path") or ""
        lib = self.lib
        candidates: list[tuple[str, str]] = []  # (pattern, kind)

        if bid:
            eb = _glob.escape(bid)
            candidates += [
                (lib("Caches", bid), "cache"),
                (lib("Caches", eb) + ".*", "cache"),
                (lib("Application Support", bid), "support"),
                (lib("Application Support", eb) + ".*", "support"),
                (lib("Preferences", bid + ".plist"), "preferences"),
                (lib("Preferences", "ByHost", eb) + ".*.plist", "preferences"),
                (lib("Logs", bid), "logs"),
                (lib("Containers", bid), "container"),
                (lib("Containers", eb) + ".*", "container"),
                (lib("Group Containers", bid), "container"),
                (lib("Group Containers", "*." + eb), "container"),
                (lib("Saved Application State", bid + ".savedState"), "state"),
                (lib("WebKit", bid), "web"),
                (lib("HTTPStorages", bid), "web"),
                (lib("HTTPStorages", eb) + ".*", "web"),
                (lib("Application Scripts", bid), "scripts"),
                (lib("Application Scripts", eb) + ".*", "scripts"),
                (lib("LaunchAgents", eb) + "*.plist", "launch_agent"),
            ]
        if name and len(name) >= 2:
            en = _glob.escape(name)
            candidates += [
                (lib("Application Support", name), "support"),
                (lib("Application Support", en) + ".*", "support"),
                (lib("Caches", name), "cache"),
                (lib("Logs", name), "logs"),
            ]

        out: dict[str, dict] = {}
        app_real = os.path.realpath(app_path) if app_path else ""
        for pattern, kind in candidates:
            for match in sorted(_glob.glob(pattern)):
                norm = os.path.normpath(match)
                real = os.path.realpath(norm)
                if not os.path.lexists(norm):
                    continue
                if real == app_real or app_real.startswith(real + os.sep):
                    continue
                confidence = "certain" if bid and bid.lower() in os.path.basename(norm).lower() else "name"
                prev = out.get(norm)
                if prev is None or (prev["confidence"] == "name" and confidence == "certain"):
                    out[norm] = {"path": norm, "kind": kind, "confidence": confidence}
        return list(out.values())

    def orphan_leftovers(self, installed: list[dict], with_size: bool = True) -> list[dict]:
        from .scanner import dir_size

        ids = set()
        for app in installed:
            bid = (app.get("bundle_id") or "").strip().lower()
            if bid:
                ids.add(bid)
        # also consider bundle ids found in LaunchAgents as alive
        for path in _glob.glob(self.lib("LaunchAgents", "*.plist")):
            try:
                with open(path, "rb") as fh:
                    data = plistlib.load(fh)
                label = str(data.get("Label") or "").lower()
                if label:
                    ids.add(label)
            except Exception:
                pass

        def matched(ident: str) -> bool:
            low = ident.lower()
            if low.startswith(_SYSTEM_PREFIXES):
                return True
            for bid in ids:
                if low == bid or low.startswith(bid + ".") or bid.startswith(low + "."):
                    return True
            return False

        specs = [
            (self.lib("Caches"), "cache", True),
            (self.lib("Application Support"), "support", True),
            (self.lib("Logs"), "logs", True),
            (self.lib("Containers"), "container", True),
            (self.lib("WebKit"), "web", True),
            (self.lib("HTTPStorages"), "web", True),
            (self.lib("Saved Application State"), "state", False),
            (self.lib("Preferences"), "preferences", False),
        ]
        results: list[dict] = []
        seen = set()
        for root, kind, is_dir in specs:
            if not os.path.isdir(root) or os.path.islink(root):
                continue
            try:
                entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in entries:
                name = entry.name
                if kind == "preferences":
                    if not name.endswith(".plist"):
                        continue
                    ident = name[:-6]
                elif kind == "state":
                    if not name.endswith(".savedState"):
                        continue
                    ident = name[:-11]
                else:
                    if not entry.is_dir(follow_symlinks=False) or entry.is_symlink():
                        continue
                    ident = name
                    # strip version suffix like "com.foo.Bar.1234" only for matching
                if not _BUNDLE_ID_RE.match(ident):
                    continue
                if _is_system_bundle(ident) or matched(ident):
                    continue
                norm = os.path.normpath(entry.path)
                if norm in seen:
                    continue
                seen.add(norm)
                size, files = 0, 0
                if with_size:
                    if entry.is_dir(follow_symlinks=False):
                        size, files, _ = dir_size(norm, timeout=2.0)
                    else:
                        try:
                            size = entry.stat(follow_symlinks=False).st_size
                            files = 1
                        except OSError:
                            pass
                results.append({
                    "path": norm,
                    "identifier": ident,
                    "kind": kind,
                    "size": size,
                    "files": files,
                    "risk": "safe" if kind in ("cache", "logs", "state") else "moderate",
                    "confidence": "likely",
                })
        return results

    # ----------------------------------------------------------- startup ---

    def startup_items(self) -> list[dict]:
        specs = [
            (self.lib("LaunchAgents"), "user_agent"),
            ("/Library/LaunchAgents", "system_agent"),
            ("/Library/LaunchDaemons", "daemon"),
        ]
        items: list[dict] = []
        for directory, scope in specs:
            if not os.path.isdir(directory):
                continue
            try:
                names = sorted(os.listdir(directory))
            except OSError:
                continue
            for name in names:
                if not name.endswith(".plist"):
                    continue
                path = os.path.join(directory, name)
                label = name[:-6]
                program = ""
                run_at_load = None
                try:
                    with open(path, "rb") as fh:
                        data = plistlib.load(fh)
                    if isinstance(data, dict):
                        label = str(data.get("Label") or label)
                        args = data.get("ProgramArguments") or []
                        if isinstance(args, list) and args:
                            program = " ".join(str(a) for a in args)
                        if not program:
                            program = str(data.get("Program") or "")
                        run_at_load = data.get("RunAtLoad")
                except Exception:
                    pass
                items.append({
                    "label": label,
                    "name": name[:-6],
                    "path": path,
                    "scope": scope,
                    "program": program,
                    "run_at_load": bool(run_at_load) if run_at_load is not None else None,
                })
        return items

    # --------------------------------------------------------- utilities ---

    def flush_dns(self, elevate: bool = False) -> dict:
        steps = [self.run_command(["dscacheutil", "-flushcache"])]
        steps.append(self.run_command(["killall", "-HUP", "mDNSResponder"]))
        ok = any(s.get("ok") for s in steps)
        if not steps[1].get("ok") and elevate:
            script = 'do shell script "dscacheutil -flushcache; killall -HUP mDNSResponder" with administrator privileges'
            steps.append(self.run_command(["osascript", "-e", script], timeout=120))
            ok = steps[-1].get("ok")
        message = "DNS cache flushed" if ok else "Could not flush mDNSResponder (administrator password required)"
        return {"ok": bool(ok), "message": message, "steps": steps}

    def reveal(self, path: str) -> bool:
        if not os.path.exists(path):
            return False
        return bool(self.run_command(["open", "-R", path]).get("ok"))


def _is_system_bundle(ident: str) -> bool:
    low = ident.lower()
    return low.startswith(_SYSTEM_PREFIXES) or low in ("com.apple", "org.cups")
