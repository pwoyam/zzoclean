"""Strict safety guardrails for zzoClean.

Every deletion in zzoClean — cleaner, analyzer, uninstaller — has to pass
through :class:`SafetyPolicy`.  The policy is purely lexical (works the same on
macOS and Windows and can be unit-tested on Linux with fake paths) plus a
small real-filesystem symlink check so that no operation can escape an allowed
root through a symbolic link.

Protected layers
----------------
``hard``
    System locations (``/System``, ``/Applications``, ``C:\\Windows`` …),
    personal user data (Documents, Desktop, Downloads, Photos, Mail …) and
    credential stores (``~/.ssh``, Keychains, ``~/.aws`` …).  Nothing inside a
    hard location may ever be deleted by the cleaner.  The analyzer may send
    *user data* to the Trash (never permanently), but never credentials or
    system files.
``protected roots``
    Directories whose *contents* may be cleaned but which must never be
    removed themselves (home, ``~/Library/Caches``, ``%TEMP%`` …).
``whitelist``
    User-defined paths that are treated as hard-protected.
"""
from __future__ import annotations

import ntpath
import os
import posixpath
import re
from typing import Iterable, Optional

__all__ = ["SafetyPolicy", "UnsafePathError"]


class UnsafePathError(Exception):
    """Raised when a path fails the safety policy."""


_WIN_RESERVED = {
    "con", "prn", "aux", "nul",
    *("com%d" % i for i in range(1, 10)),
    *("lpt%d" % i for i in range(1, 10)),
}

_USER_DATA_REL = [
    "Documents", "Desktop", "Downloads", "Pictures", "Music", "Movies",
    "Library/Mail", "Library/Messages", "Library/Safari", "Library/Photos",
    "Library/Calendars", "Library/Contacts", "Library/Reminders",
    "Library/Accounts", "Library/Mobile Documents", "Library/CloudStorage",
    "Library/Application Support/AddressBook",
    "Library/Application Support/com.apple.TCC",
    "Library/Cookies", "Library/Keychains",
    ".ssh", ".gnupg", ".aws", ".kube", ".password-store",
    ".local/share/keyrings", ".config",
]

_WIN_USER_DATA_REL = [
    "Documents", "Desktop", "Downloads", "Pictures", "Music", "Videos",
    "Favorites", "Contacts", "Links", "Saved Games", "OneDrive",
    ".ssh", ".gnupg", ".aws", ".kube", ".password-store",
    r"AppData\Roaming\Microsoft\Crypto",
    r"AppData\Roaming\Microsoft\Protect",
    r"AppData\Roaming\Microsoft\Credentials",
    r"AppData\Local\Microsoft\Credentials",
    r"AppData\Roaming\Microsoft\SystemCertificates",
]

_POSIX_SYSTEM_HARD = [
    "/System", "/Library", "/usr", "/bin", "/sbin", "/etc", "/var",
    "/private/etc", "/private/var", "/Applications", "/opt", "/dev", "/proc",
    "/cores", "/Volumes", "/Network",
]

# macOS puts per-user temporary directories (tempfile.gettempdir()) under
# ``/var/folders``.  That subtree is safe to clean, while the rest of ``/var``
# (``/var/db``, ``/var/log``, ...) stays hard-protected.
_DARWIN_TEMP_ROOTS = ("/var/folders", "/private/var/folders")


def _env(env: dict, key: str, default: str) -> str:
    for k, v in env.items():
        if k.lower() == key.lower() and v:
            return str(v)
    return default


class SafetyPolicy:
    """Central deletion policy.

    Parameters
    ----------
    platform:
        ``darwin``, ``win32`` or ``linux`` (aliases accepted).
    home:
        User home directory (absolute).  Defaults to ``Path.home()``.
    env:
        Environment mapping used to locate Windows folders (``WINDIR`` …).
    whitelist:
        Additional user-protected paths.
    """

    def __init__(self, platform: str = "linux", home: Optional[str] = None,
                 env: Optional[dict] = None, whitelist: Optional[Iterable[str]] = None):
        p = (platform or "linux").lower()
        if p in ("darwin", "macos", "mac", "osx"):
            p = "darwin"
        elif p in ("win32", "windows", "win", "nt"):
            p = "win32"
        self.platform = p
        self.windows = p == "win32"
        # Path syntax follows the host too: cross-platform tests emulate macOS
        # with real temporary directories, which are drive paths on a Windows
        # host, so Windows-style paths must stay valid there.
        self.host_windows = os.name == "nt"
        self.nt_paths = self.windows or self.host_windows
        self.mod = ntpath if self.nt_paths else posixpath
        self.env = dict(env or {})
        self.case_insensitive = self.windows

        base_home = os.path.expanduser("~")
        self.home = self.normalize(home or base_home)

        self.whitelist = [
            self.normalize(w) for w in (whitelist or []) if str(w).strip()
        ]

        # ----- system hard-protected subtrees
        if self.windows:
            windir = _env(self.env, "WINDIR", _env(self.env, "SystemRoot", r"C:\Windows"))
            pf = _env(self.env, "PROGRAMFILES", r"C:\Program Files")
            pf86 = _env(self.env, "PROGRAMFILES(X86)", r"C:\Program Files (x86)")
            program_data = _env(self.env, "PROGRAMDATA", r"C:\ProgramData")
            drive = self.home[:3] if re.match(r"^[A-Za-z]:[\\/]", self.home) else "C:\\"
            users_root = self.mod.join(drive, "Users")
            self.system_hard = [
                windir, pf, pf86, program_data,
                self.mod.join(drive, "Recovery"),
                self.mod.join(drive, "Boot"),
                self.mod.join(drive, "EFI"),
            ]
            self.user_data = [
                self.mod.join(self.home, rel) for rel in _WIN_USER_DATA_REL
            ]
            self.credentials = [
                self.mod.join(self.home, rel)
                for rel in (".ssh", ".gnupg", ".aws", ".kube", ".password-store",
                            r"AppData\Roaming\Microsoft\Crypto",
                            r"AppData\Roaming\Microsoft\Protect",
                            r"AppData\Roaming\Microsoft\Credentials",
                            r"AppData\Local\Microsoft\Credentials")
            ]
            drive_roots = {self.mod.normpath(drive + "\\")}
            for candidate in (pf, pf86, program_data, windir, self.home):
                m = re.match(r"^([A-Za-z]:[\\/])", candidate)
                if m:
                    drive_roots.add(self.mod.normpath(m.group(1)))
            self.protected_roots = [
                *drive_roots,
                self.home,
                self.mod.join(self.home, "AppData"),
                self.mod.join(self.home, "AppData", "Roaming"),
                self.mod.join(self.home, "AppData", "Local"),
                self.mod.join(self.home, "AppData", "Local", "Temp"),
                users_root,
                pf, pf86, program_data, windir,
            ]
        else:
            self.system_hard = list(_POSIX_SYSTEM_HARD)
            self.user_data = [
                self.mod.join(self.home, rel) for rel in _USER_DATA_REL
            ]
            self.credentials = [
                self.mod.join(self.home, rel)
                for rel in (".ssh", ".gnupg", ".aws", ".kube", ".password-store",
                            ".local/share/keyrings", ".config",
                            "Library/Keychains", "Library/Cookies")
            ]
            lib = self.mod.join(self.home, "Library")
            self.protected_roots = [
                "/", self.home, "/Users",
                lib,
                self.mod.join(lib, "Caches"),
                self.mod.join(lib, "Application Support"),
                self.mod.join(lib, "Preferences"),
                self.mod.join(lib, "Logs"),
                self.mod.join(lib, "Containers"),
                "/private", "/private/tmp", "/tmp",
            ]
            if p == "darwin":
                # Contents may be cleaned, but never remove the temp root itself.
                self.protected_roots.extend(_DARWIN_TEMP_ROOTS)

        self.system_hard = [self.normalize(p) for p in self.system_hard]
        self.user_data = [self.normalize(p) for p in self.user_data]
        self.credentials = [self.normalize(p) for p in self.credentials]
        self.protected_roots = [self.normalize(p) for p in self.protected_roots]
        self.hard_protected = self._uniq(self.system_hard + self.user_data + self.credentials)

        # Windows also treats specific environment root names as protected roots
        if self.windows:
            for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "USERPROFILE"):
                val = _env(self.env, name, "")
                if val and self.mod.isabs(val):
                    self.protected_roots.append(self.normalize(val))
            self.protected_roots = self._uniq(self.protected_roots)

    # ------------------------------------------------------------ helpers ---

    @staticmethod
    def _uniq(items: Iterable[str]) -> list[str]:
        seen, out = set(), []
        for it in items:
            if it and it not in seen:
                seen.add(it)
                out.append(it)
        return out

    # --------------------------------------------------------- path utils ---

    def normalize(self, path) -> str:
        """Normalise *path* lexically (expand ``~``, resolve ``..``)."""
        if path is None:
            return ""
        s = str(path).strip()
        if not s:
            return ""
        if s == "~":
            s = self.home
        elif s.startswith("~/") or s.startswith("~\\"):
            s = self.mod.join(self.home, s[2:])
        s = self.mod.normpath(s)
        # strip trailing separators except for roots ("/", "C:\")
        if len(s) > 1 and s not in ("/", "\\"):
            stripped = s.rstrip("/\\")
            if stripped and not re.match(r"^[A-Za-z]:$", stripped):
                s = stripped
            elif stripped:
                s = stripped + ("\\" if self.nt_paths else "/")
        if self.case_insensitive:
            s = s.lower()
        return s

    def is_absolute(self, path: str) -> bool:
        if self.nt_paths:
            low = path.lower()
            return (
                bool(re.match(r"^[a-z]:[\\/]", low))
                or low.startswith("\\")
                or low.startswith("/")
            )
        return path.startswith("/")

    def is_root(self, path: str) -> bool:
        p = self.normalize(path)
        if p in ("/", "\\"):
            return True
        return bool(self.nt_paths and re.match(r"^[a-z]:[\\/]?$", p, re.IGNORECASE))

    def is_within(self, child: str, parent: str) -> bool:
        """True if *child* equals *parent* or lives inside it."""
        c, p = self.normalize(child), self.normalize(parent)
        if not c or not p:
            return False
        if c == p:
            return True
        sep = "\\" if self.nt_paths else "/"
        prefix = p if p.endswith(sep) else p + sep
        return c.startswith(prefix)

    def is_strictly_within(self, child: str, parent: str) -> bool:
        return self.normalize(child) != self.normalize(parent) and self.is_within(child, parent)

    def is_inside_any(self, path: str, roots: Iterable[str]) -> bool:
        return any(self.is_within(path, r) for r in roots)

    def is_ancestor_of_any(self, path: str, targets: Iterable[str]) -> bool:
        return any(self.is_strictly_within(t, path) for t in targets)

    # ------------------------------------------------------------ queries ---

    def _is_darwin_temp(self, path: str) -> bool:
        """True for macOS's per-user temporary tree (``/var/folders``)."""
        if self.platform != "darwin" or self.nt_paths:
            return False
        p = self.normalize(path)
        for root in _DARWIN_TEMP_ROOTS:
            if p == root or p.startswith(root + "/"):
                return True
        return False

    def _matches_hard_root(self, path: str, root: str) -> bool:
        if (self.platform == "darwin" and root in ("/var", "/private/var")
                and self._is_darwin_temp(path)):
            return False
        return self.is_within(path, root)

    def is_hard_protected(self, path: str) -> bool:
        """True if *path* is inside (or equals) a hard-protected location."""
        p = self.normalize(path)
        return any(self._matches_hard_root(p, r) for r in self.hard_protected)

    def is_credentials(self, path: str) -> bool:
        p = self.normalize(path)
        return self.is_inside_any(p, self.credentials)

    def is_system(self, path: str) -> bool:
        p = self.normalize(path)
        return any(self._matches_hard_root(p, r) for r in self.system_hard)

    def is_user_data(self, path: str) -> bool:
        p = self.normalize(path)
        return self.is_inside_any(p, self.user_data)

    def is_whitelisted(self, path: str) -> bool:
        p = self.normalize(path)
        for w in self.whitelist:
            if self.is_within(p, w):
                return True
        return False

    def covers_whitelist(self, path: str) -> bool:
        """True if deleting *path* (a tree) would also delete a whitelisted path."""
        p = self.normalize(path)
        return any(self.is_strictly_within(w, p) for w in self.whitelist)

    def is_protected_root(self, path: str) -> bool:
        p = self.normalize(path)
        return p in self.protected_roots

    def is_protected(self, path: str) -> bool:
        """Broad check: hard-protected, protected root, covers whitelist."""
        p = self.normalize(path)
        return (
            self.is_hard_protected(p)
            or self.is_protected_root(p)
            or self.covers_whitelist(p)
            or self.is_ancestor_of_any(p, self.hard_protected)
        )

    # --------------------------------------------------------- validation ---

    def check_target_root(self, root, kind: str = "contents", profile: str = "cleaner") -> str:
        """Validate a cleanup *root* directory.

        ``kind='contents'`` keeps the directory itself and only removes its
        children (so protected roots such as ``~/Library/Caches`` are fine).
        ``kind='tree'`` removes the directory itself.
        """
        r = self.normalize(root)
        if not r:
            raise UnsafePathError("empty path")
        if not self.is_absolute(r):
            raise UnsafePathError("path must be absolute: %s" % root)
        if self.is_root(r):
            raise UnsafePathError("refusing filesystem root: %s" % root)
        if self.is_hard_protected(r) or self.is_ancestor_of_any(r, self.hard_protected):
            raise UnsafePathError("protected location: %s" % root)
        if self.is_whitelisted(r):
            raise UnsafePathError("whitelisted location: %s" % root)
        if kind != "contents" and self.covers_whitelist(r):
            raise UnsafePathError("whitelisted location: %s" % root)
        if profile == "cleaner":
            if kind != "contents":
                if self.is_protected_root(r) or self.is_ancestor_of_any(r, self.protected_roots):
                    raise UnsafePathError("too broad to remove: %s" % root)
        return r

    def check_delete(self, path, allowed_root: Optional[str] = None, *,
                     profile: str = "cleaner", mode: str = "trash") -> str:
        """Validate deleting *path* itself.

        Raises :class:`UnsafePathError` when the path must not be touched.
        Returns the normalised path.
        """
        p = self.normalize(path)
        if not p:
            raise UnsafePathError("empty path")
        if not self.is_absolute(p):
            raise UnsafePathError("path must be absolute: %s" % path)
        if self.is_root(p):
            raise UnsafePathError("refusing filesystem root")
        if self.is_protected_root(p):
            raise UnsafePathError("protected root: %s" % path)
        if self.is_ancestor_of_any(p, self.hard_protected) or self.is_ancestor_of_any(p, self.protected_roots):
            raise UnsafePathError("would remove protected locations: %s" % path)
        if self.is_whitelisted(p) or self.covers_whitelist(p):
            raise UnsafePathError("whitelisted path: %s" % path)

        if self.windows:
            base = self.mod.basename(p).lower()
            if base in _WIN_RESERVED:
                raise UnsafePathError("reserved Windows name: %s" % path)

        if profile == "cleaner":
            if self.is_hard_protected(p):
                raise UnsafePathError("protected location: %s" % path)
        elif profile == "analyzer":
            if self.is_system(p) or self.is_credentials(p):
                raise UnsafePathError("system or credential location: %s" % path)
            if self.is_user_data(p) and mode != "trash":
                raise UnsafePathError("permanent delete of personal data is blocked: %s" % path)
            if self.is_hard_protected(p) and not self.is_user_data(p):
                raise UnsafePathError("protected location: %s" % path)
        elif profile == "uninstaller":
            if self.is_system(p) or self.is_credentials(p):
                # app bundles live in /Applications, which is system_hard:
                # uninstaller calls check_app_path() for that case instead.
                raise UnsafePathError("system or credential location: %s" % path)
        else:
            raise UnsafePathError("unknown profile: %s" % profile)

        if allowed_root is not None:
            root = self.normalize(allowed_root)
            if not self.is_strictly_within(p, root):
                raise UnsafePathError("outside allowed root: %s" % path)
            # symlink-safe: the real path must stay inside the real root
            real = self._realpath_inside(p, root)
            if real is False:
                raise UnsafePathError("symlink escapes allowed root: %s" % path)
        return p

    def check_app_path(self, app_path, app_roots: Iterable[str]) -> str:
        """Validate an application bundle/folder for uninstallation."""
        p = self.normalize(app_path)
        if not p or not self.is_absolute(p):
            raise UnsafePathError("invalid app path")
        if self.is_root(p) or self.is_protected_root(p):
            raise UnsafePathError("protected path: %s" % app_path)
        if self.is_whitelisted(p):
            raise UnsafePathError("whitelisted app: %s" % app_path)
        roots = [self.normalize(r) for r in app_roots]
        if not any(self.is_strictly_within(p, r) for r in roots):
            raise UnsafePathError("app is outside the application folders: %s" % app_path)
        if self._realpath_inside(p, next(r for r in roots if self.is_within(p, r))) is False:
            raise UnsafePathError("symlink escapes application folder: %s" % app_path)
        return p

    def check_leftover_path(self, path, library_roots: Iterable[str]) -> str:
        """Validate an application leftover (must live in a Library data folder)."""
        p = self.normalize(path)
        if not p or not self.is_absolute(p):
            raise UnsafePathError("invalid leftover path")
        if self.is_whitelisted(p) or self.covers_whitelist(p):
            raise UnsafePathError("whitelisted leftover: %s" % path)
        if self.is_credentials(p) or self.is_system(p):
            raise UnsafePathError("system or credential leftover: %s" % path)
        roots = [self.normalize(r) for r in library_roots]
        root = next((r for r in roots if self.is_strictly_within(p, r)), None)
        if root is None:
            raise UnsafePathError("leftover outside allowed Library folders: %s" % path)
        if self._realpath_inside(p, root) is False:
            raise UnsafePathError("symlink escapes Library folder: %s" % path)
        return p

    def check_analyze_root(self, root) -> str:
        """Validate the root path passed to the disk analyzer (read-only)."""
        r = self.normalize(root)
        if not r or not self.is_absolute(r):
            raise UnsafePathError("analyze path must be absolute")
        if self.is_root(r):
            raise UnsafePathError("refusing to analyze filesystem root")
        return r

    # ------------------------------------------------------------- real fs --

    def _realpath_inside(self, path: str, root: str):
        """Return True when the real path is inside root.

        Returns ``False`` when the path (or a component) is a symlink pointing
        outside *root*.  Returns ``True`` when the path does not exist on this
        host filesystem (lexical check only — e.g. mocked Windows paths).
        """
        if self.windows and os.name != "nt":
            return True
        if not os.path.lexists(path) and not os.path.lexists(root):
            return True
        try:
            real_root = os.path.realpath(root)
            # If the target itself is a symlink we only remove the link,
            # which is safe as long as the link entry stays inside the root.
            parent = os.path.realpath(os.path.dirname(path.rstrip("/\\")) or "/")
            real_path = os.path.normpath(os.path.join(parent, os.path.basename(path.rstrip("/\\"))))
            rp = self.normalize(real_path)
            rr = self.normalize(real_root)
            return self.is_within(rp, rr)
        except OSError:
            return False

    def has_symlink_component(self, path, stop_at: Optional[str] = None) -> bool:
        """True if *path* or any component down to *stop_at* is a symlink."""
        if self.windows and os.name != "nt":
            return False
        p = self.normalize(path)
        stop = self.normalize(stop_at) if stop_at else None
        cur = p
        while cur and cur not in ("/", "\\"):
            if stop and not self.is_within(cur, stop):
                break
            try:
                if os.path.islink(cur):
                    return True
            except OSError:
                return True
            parent = self.mod.dirname(cur)
            if parent == cur:
                break
            cur = parent
            if stop and cur == stop:
                try:
                    return os.path.islink(cur)
                except OSError:
                    return True
        return False
