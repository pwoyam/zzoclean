"""Platform factory: pick the right OS implementation."""
from __future__ import annotations

import sys


def get_platform(name: str | None = None, **kwargs):
    """Return the platform object for *name* (defaults to ``sys.platform``).

    Recognises ``darwin`` → macOS, ``win32``/``cygwin``/``msys`` → Windows and
    everything else → Linux fallback.  Extra keyword arguments are forwarded to
    the platform constructor (used by tests to point at a fake home).
    """
    plat = (name or sys.platform or "").lower()
    if plat.startswith("darwin"):
        from .platform_mac import MacPlatform
        return MacPlatform(**kwargs)
    if plat.startswith("win") or plat.startswith("cygwin") or plat.startswith("msys"):
        from .platform_win import WinPlatform
        return WinPlatform(**kwargs)
    from .platform_linux import LinuxPlatform
    return LinuxPlatform(**kwargs)
