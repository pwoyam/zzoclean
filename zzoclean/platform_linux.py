"""Linux fallback platform for zzoClean (bonus — primary targets are macOS & Windows)."""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import Optional

from .platform_base import BasePlatform, CleanTarget, subtract_overlaps


class LinuxPlatform(BasePlatform):
    name = "linux"
    label = "Linux"
    is_windows = False

    def __init__(self, home: Optional[str] = None, env: Optional[dict] = None,
                 trash_dir: Optional[str] = None,
                 app_roots: Optional[list[str]] = None):
        super().__init__(home=home, env=env)
        self._trash_dir = trash_dir
        self._app_roots = app_roots

    def trash_dir(self) -> str:
        return self._trash_dir or os.path.join(self.home, ".local", "share", "Trash", "files")

    def app_roots(self) -> list[str]:
        if self._app_roots is not None:
            return list(self._app_roots)
        return ["/usr/share/applications", os.path.join(self.home, ".local", "share", "applications")]

    def project_roots(self) -> list[str]:
        return [os.path.join(self.home, n) for n in (
            "Projects", "Developer", "dev", "code", "Code", "repos", "src",
            "GitHub", "workspace",
        )]

    def library_roots(self) -> list[str]:
        return [
            os.path.join(self.home, ".config"),
            os.path.join(self.home, ".local", "share"),
            os.path.join(self.home, ".cache"),
        ]

    def targets(self) -> list[CleanTarget]:
        H = self.home
        c = lambda *p: os.path.join(H, ".cache", *p)
        targets: list[CleanTarget] = [
            CleanTarget(id="linux_user_cache", name="User cache", group="app_cache",
                        paths=[c()], kind="contents", risk="safe", icon="cache",
                        description="Caches in ~/.cache."),
            CleanTarget(id="linux_trash", name="Trash", group="trash",
                        paths=[os.path.join(H, ".local", "share", "Trash", "files")],
                        kind="contents", risk="moderate", icon="trash",
                        description="Files currently in the Trash."),
            CleanTarget(id="linux_browser_chrome", name="Google Chrome cache", group="browser",
                        paths=[c("google-chrome"), c("google-chrome-beta"), c("google-chrome-unstable")],
                        kind="contents", risk="safe", icon="globe",
                        description="Browser cache files (history and passwords are kept)."),
            CleanTarget(id="linux_browser_chromium", name="Chromium cache", group="browser",
                        paths=[c("chromium")], kind="contents", risk="safe", icon="globe",
                        description="Browser cache files."),
            CleanTarget(id="linux_browser_firefox", name="Firefox cache", group="browser",
                        paths=[c("mozilla", "firefox")], kind="contents", risk="safe", icon="globe",
                        description="Browser cache files."),
            CleanTarget(id="linux_browser_brave", name="Brave cache", group="browser",
                        paths=[c("BraveSoftware")], kind="contents", risk="safe", icon="globe",
                        description="Browser cache files."),
            CleanTarget(id="linux_browser_edge", name="Microsoft Edge cache", group="browser",
                        paths=[c("microsoft-edge")], kind="contents", risk="safe", icon="globe",
                        description="Browser cache files."),
            CleanTarget(id="linux_dev_npm", name="npm cache", group="developer",
                        paths=[os.path.join(H, ".npm", "_cacache"), os.path.join(H, ".npm", "_logs")],
                        kind="contents", risk="safe", icon="package",
                        description="npm package cache."),
            CleanTarget(id="linux_dev_pnpm", name="pnpm store", group="developer",
                        paths=[os.path.join(H, ".local", "share", "pnpm", "store"),
                               os.path.join(H, ".pnpm-store")],
                        kind="contents", risk="moderate", icon="package",
                        description="pnpm content-addressable store."),
            CleanTarget(id="linux_dev_yarn", name="Yarn cache", group="developer",
                        paths=[c("yarn"), os.path.join(H, ".yarn", "berry", "cache")],
                        kind="contents", risk="safe", icon="package",
                        description="Yarn package cache."),
            CleanTarget(id="linux_dev_pip", name="pip cache", group="developer",
                        paths=[c("pip")], kind="contents", risk="safe", icon="package",
                        description="Python wheel cache used by pip."),
            CleanTarget(id="linux_dev_uv", name="uv cache", group="developer",
                        paths=[c("uv")], kind="contents", risk="safe", icon="package",
                        description="uv Python package cache."),
            CleanTarget(id="linux_dev_cargo", name="Cargo registry cache", group="developer",
                        paths=[os.path.join(H, ".cargo", "registry", "cache")],
                        kind="contents", risk="safe", icon="package",
                        description="Downloaded Rust crate archives."),
            CleanTarget(id="linux_dev_gradle", name="Gradle caches", group="developer",
                        paths=[os.path.join(H, ".gradle", "caches")],
                        kind="contents", risk="moderate", icon="package",
                        description="Gradle dependency cache."),
            CleanTarget(id="linux_dev_nuget", name="NuGet packages cache", group="developer",
                        paths=[os.path.join(H, ".nuget", "packages")],
                        kind="contents", risk="moderate", icon="package",
                        description="Global NuGet package folder."),
            CleanTarget(id="linux_dev_go", name="Go build cache", group="developer",
                        paths=[c("go-build")], kind="contents", risk="safe", icon="package",
                        description="Compiled Go package cache."),
        ]
        subtract_overlaps(targets)
        return targets

    def list_apps(self) -> list[dict]:
        """List .desktop launchers (read-only info for the UI demo)."""
        apps = []
        for root in self.app_roots():
            if not os.path.isdir(root):
                continue
            for name in sorted(os.listdir(root)):
                if not name.endswith(".desktop"):
                    continue
                path = os.path.join(root, name)
                info = _parse_desktop(path)
                if not info.get("Name") or info.get("NoDisplay", "").lower() == "true":
                    continue
                apps.append({
                    "id": path, "path": path, "name": info.get("Name", name),
                    "bundle_id": name[:-8], "version": info.get("Version", ""),
                    "size": os.path.getsize(path) if os.path.exists(path) else 0,
                    "files": 1, "size_partial": False,
                    "source": "desktop", "platform": "linux",
                })
        return apps

    def startup_items(self) -> list[dict]:
        items = []
        for directory, scope in ((os.path.join(self.home, ".config", "autostart"), "user_agent"),
                                  ("/etc/xdg/autostart", "system_agent")):
            if not os.path.isdir(directory):
                continue
            for name in sorted(os.listdir(directory)):
                if not name.endswith(".desktop"):
                    continue
                path = os.path.join(directory, name)
                info = _parse_desktop(path)
                items.append({
                    "label": info.get("Name", name[:-8]),
                    "name": os.path.splitext(name)[0],
                    "path": path, "scope": scope,
                    "program": info.get("Exec", ""), "run_at_load": True,
                })
        return items

    def flush_dns(self, elevate: bool = False) -> dict:
        steps = []
        for cmd in (["resolvectl", "flush-caches"], ["systemd-resolve", "--flush-caches"]):
            steps.append(self.run_command(cmd))
            if steps[-1].get("ok"):
                break
        ok = any(s.get("ok") for s in steps)
        return {"ok": ok, "message": "DNS cache flushed" if ok else "Could not flush DNS cache", "steps": steps}

    def reveal(self, path: str) -> bool:
        if not os.path.exists(path):
            return False
        target = path if os.path.isdir(path) else os.path.dirname(path)
        opener = shutil.which("xdg-open")
        if not opener:
            return False
        try:
            subprocess.Popen([opener, target])
            return True
        except OSError:
            return False


def _parse_desktop(path: str) -> dict:
    info = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("[") and info:
                    break
                if "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if k in ("Name", "Exec", "NoDisplay", "Version") and k not in info:
                        info[k] = v.strip()
    except OSError:
        pass
    return info
