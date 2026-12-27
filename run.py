#!/usr/bin/env python3
"""
zzoClean launcher.

Run this file without arguments to start the app:
  - verifies dependencies
  - starts the local web server
  - opens your browser automatically

You can also pass CLI commands, e.g. ``python3 run.py scan --dry-run`` is not
needed — use ``python3 -m zzoclean scan`` or the installed ``zzoclean`` command.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))


def _check_deps() -> None:
    missing = []
    try:
        import flask  # noqa: F401
    except ImportError:
        missing.append("flask")
    try:
        import psutil  # noqa: F401
    except ImportError:
        missing.append("psutil")
    if missing:
        print()
        print("=" * 60)
        print("  Missing dependencies:", ", ".join(missing))
        print("=" * 60)
        print()
        print("  Please install them first:")
        print()
        print(f"    {sys.executable} -m pip install -r requirements.txt")
        print()
        print("  Or run the installer:")
        print()
        print("    macOS / Linux :  bash install.sh")
        print("    Windows       :  install.bat")
        print()
        sys.exit(1)


def main() -> None:
    # Allow `python3 run.py --port 9000 --no-browser`
    args = sys.argv[1:]
    port = int(os.environ.get("ZZOCLEAN_PORT", "8787"))
    open_browser = True
    if "--no-browser" in args:
        open_browser = False
    if "--port" in args:
        try:
            port = int(args[args.index("--port") + 1])
        except (IndexError, ValueError):
            pass
    if "--version" in args:
        from zzoclean import __version__
        print("zzoClean %s" % __version__)
        return
    if args and args[0] not in ("--port", "--no-browser", "--host"):
        # forward CLI commands: `python3 run.py scan` etc.
        _check_deps()
        from zzoclean.cli import main as cli_main
        sys.exit(cli_main(args))

    _check_deps()
    from zzoclean.cli import launch_ui
    launch_ui(host="127.0.0.1", port=port, open_browser=open_browser)


if __name__ == "__main__":
    main()
