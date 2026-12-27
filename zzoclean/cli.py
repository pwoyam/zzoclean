"""Command line interface for zzoClean.

Examples::

    zzoclean scan
    zzoclean clean --dry-run
    zzoclean clean --yes
    zzoclean analyze ~/Downloads
    zzoclean uninstall --list
    zzoclean status
    zzoclean ui
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import webbrowser

from . import __version__, about, analyzer, cleaner, config, i18n, scanner, uninstaller
from .platform_base import humanize_status
from .platforms import get_platform
from .util import human_size, iso_time


# ------------------------------------------------------------------ output --

def _use_color() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(text: str, code: str) -> str:
    if not _use_color():
        return text
    return "\033[%sm%s\033[0m" % (code, text)


def _bold(s): return _c(s, "1")
def _dim(s): return _c(s, "2")
def _green(s): return _c(s, "32")
def _yellow(s): return _c(s, "33")
def _red(s): return _c(s, "31")
def _blue(s): return _c(s, "36")


def _print_table(headers, rows, right_align=None):
    right_align = set(right_align or ())
    widths = [len(str(h)) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    line = "  ".join(
        (str(h).rjust(widths[i]) if i in right_align else str(h).ljust(widths[i]))
        for i, h in enumerate(headers)
    )
    print(_bold(line))
    print(_dim("  ".join("-" * w for w in widths)))
    for row in rows:
        print("  ".join(
            (str(c).rjust(widths[i]) if i in right_align else str(c).ljust(widths[i]))
            for i, c in enumerate(row)
        ))


def _target_name(target: dict) -> str:
    if target.get("source") == "project":
        parent = target.get("description") or ""
        return "%s (%s)" % (target.get("name", ""), parent) if parent else target.get("name", "")
    return target.get("name", target.get("id", ""))


def _load_config():
    return config.load()


def _make_targets(platform_obj, cfg, include_projects=True, group=None, timeout=120.0):
    targets = scanner.build_targets(
        platform_obj,
        include_projects=include_projects and cfg.get("include_projects", True),
        project_roots=(cfg.get("project_roots") or platform_obj.project_roots()),
        project_min_age_days=cfg.get("project_min_age_days", 7),
        deadline=time.monotonic() + timeout,
    )
    if group:
        targets = [t for t in targets if t.group == group]
    return targets


def _ask_yes(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        answer = input(prompt + " [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


# --------------------------------------------------------------- commands --

def cmd_scan(args) -> int:
    p = get_platform()
    cfg = _load_config()
    targets = _make_targets(p, cfg, include_projects=not args.no_projects,
                            group=args.group, timeout=args.timeout)
    if args.json:
        report = scanner.scan_all(
            p, whitelist=cfg.get("whitelist") or [], targets=targets,
            timeout=args.timeout, only_group=args.group,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    policy = p.safety_policy(cfg.get("whitelist") or [])
    deadline = time.monotonic() + args.timeout
    rows = []
    total_bytes = total_items = total_files = 0
    group_totals = {}
    for target in targets:
        s = scanner.scan_target(target, policy, deadline=deadline)
        if s.skipped:
            continue
        total_bytes += s.bytes
        total_items += s.items
        total_files += s.files
        gt = group_totals.setdefault(target.group, [0, 0, 0])
        gt[0] += s.bytes
        gt[1] += s.items
        gt[2] += s.files
        if s.bytes == 0 and s.items == 0:
            continue
        name = target.name if target.source != "project" else "%s (%s)" % (target.name, target.description)
        rows.append([
            target.group, name, "{:,}".format(s.items), human_size(s.bytes),
            "partial" if s.partial else "", s.bytes,
        ])

    print()
    print(_bold("  zzoClean — Disk Cleanup Preview") + "  " + _dim("(%s · %s)" % (p.label, p.home)))
    print()
    if not rows:
        print("  " + _dim("Nothing to clean was found."))
        print()
        return 0
    rows.sort(key=lambda r: -r[5])
    _print_table(["GROUP", "TARGET", "ITEMS", "SIZE", ""], [r[:5] for r in rows], right_align={2, 3})
    print()
    print("  " + _bold("Total: %s  ·  %s items  ·  %s files" % (
        human_size(total_bytes), "{:,}".format(total_items), "{:,}".format(total_files))))
    print("  " + _dim("Preview only — nothing was deleted. Run `zzoclean clean --dry-run` or `zzoclean ui`."))
    print()
    return 0


def _size_to_bytes(text: str) -> float:
    try:
        return float(str(text).split()[0])
    except Exception:
        return 0.0


def cmd_clean(args) -> int:
    p = get_platform()
    cfg = _load_config()
    targets = _make_targets(p, cfg, include_projects=not args.no_projects,
                            group=args.group, timeout=args.timeout)
    policy = p.safety_policy(cfg.get("whitelist") or [])
    deadline = time.monotonic() + args.timeout

    selected_ids = None
    if args.target:
        selected_ids = list(dict.fromkeys(args.target))
        have = {t.id for t in targets}
        # allow project ids that were not discovered again (validate below)
        targets = [t for t in targets if t.id in selected_ids]
        known = {t.id for t in targets}
        missing = [tid for tid in selected_ids if tid not in known]
        if missing:
            print(_red("  Unknown target id(s): " + ", ".join(missing)), file=sys.stderr)
            print(_dim("  Run `zzoclean scan` to list valid target ids."), file=sys.stderr)
            return 2
    else:
        # only targets that actually contain something
        nonempty = [t for t in targets if not scanner.scan_target(t, policy, deadline=deadline).skipped]
        targets = nonempty

    mode = "permanent" if args.permanent else "trash"
    if args.dry_run:
        report = cleaner.clean(
            targets, p, whitelist=cfg.get("whitelist") or [],
            dry_run=True, mode=mode, target_ids=selected_ids, timeout=args.timeout,
        )
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        rows = []
        for r in report["targets"]:
            if r.get("skipped") or r["items"] == 0:
                continue
            rows.append([r["group"], _target_name(r), "{:,}".format(r["items"]),
                         human_size(r["bytes"]), r.get("mode", mode),
                         "partial" if r.get("denied") else ""])
        print()
        print(_bold("  zzoClean — Clean Preview (dry run)"))
        print()
        if not rows:
            print("  " + _dim("Nothing to clean was found."))
            print()
            return 0
        _print_table(["GROUP", "TARGET", "ITEMS", "SIZE", "MODE", ""], rows, right_align={2, 3})
        t = report["totals"]
        print()
        print("  " + _bold("Would free: %s  ·  %s items  ·  %s files" % (
            human_size(t["bytes"]), "{:,}".format(t["items"]), "{:,}".format(t["files"]))))
        print("  " + _dim("Preview only — nothing was deleted."))
        print()
        return 0

    # real clean: show preview first, then ask for confirmation
    preview = cleaner.clean(
        targets, p, whitelist=cfg.get("whitelist") or [],
        dry_run=True, mode=mode, target_ids=selected_ids, timeout=args.timeout,
    )
    t = preview["totals"]
    if t["items"] == 0:
        if args.json:
            print(json.dumps(preview, ensure_ascii=False, indent=2))
        else:
            print(_green("  Nothing to clean was found."))
        return 0
    if not args.json:
        print()
        print(_bold("  About to clean:"))
        for r in preview["targets"]:
            if r.get("skipped") or r["items"] == 0:
                continue
            print("    • %-36s %8s  (%s items, %s)" % (
                _target_name(r)[:36], human_size(r["bytes"]), "{:,}".format(r["items"]),
                r.get("mode", mode),
            ))
        print()
        print("  " + _bold("Total: %s  ·  %s items  ·  mode: %s" % (
            human_size(t["bytes"]), "{:,}".format(t["items"]),
            "permanent" if mode == "permanent" else "move to Trash")))
        if mode == "permanent":
            print("  " + _yellow("Permanent deletion cannot be undone."))
    if not args.yes:
        if args.json:
            print("  Use --yes with --json to confirm a real clean.", file=sys.stderr)
            return 2
        if not _ask_yes("  Proceed?"):
            print(_dim("  Cancelled. Nothing was deleted."))
            return 1
    report = cleaner.clean(
        targets, p, whitelist=cfg.get("whitelist") or [],
        dry_run=False, mode=mode, target_ids=selected_ids, timeout=args.timeout,
        record_history=True,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    rt = report["totals"]
    print()
    print(_green(_bold("  Cleanup complete — %s %s  ·  %s items" % (
        "moved to Trash:" if mode == "trash" else "reclaimed:",
        human_size(rt["bytes"]), "{:,}".format(rt["items"])))))
    if report.get("errors"):
        print(_yellow("  %d issue(s) encountered:" % len(report["errors"])))
        for e in report["errors"][:8]:
            print(_dim("    - %s: %s" % (e.get("target"), e.get("error"))))
    print()
    return 0


def cmd_analyze(args) -> int:
    p = get_platform()
    raw = args.path or "~"
    path = p.home if raw in ("~", "") else os.path.normpath(os.path.expanduser(raw))
    try:
        result = analyzer.analyze_path(path, largest_n=args.large, timeout=args.timeout)
    except FileNotFoundError:
        print(_red("  Path not found: %s" % path), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print()
    print(_bold("  zzoClean — Disk Analyzer"))
    print("  " + _dim(result["path"]))
    print()
    print("  Total: %s  ·  %s files  ·  %s folders  ·  %s" % (
        _bold(human_size(result["total_size"])), "{:,}".format(result["files"]),
        "{:,}".format(result["dirs"]),
        _green("complete") if result["scan_status"] == "complete" else _yellow("partial"),
    ))
    print()
    if result["entries"]:
        rows = []
        for e in result["entries"][: args.top]:
            rows.append([
                "DIR " if e["is_dir"] else "FILE",
                e["name"][:44], human_size(e["size"]), "%.1f%%" % e.get("percent", 0.0),
            ])
        _print_table(["TYPE", "NAME", "SIZE", "SHARE"], rows, right_align={2, 3})
    else:
        print("  " + _dim("This folder is empty."))
    if result["largest_files"]:
        print()
        print(_bold("  Largest files"))
        for f in result["largest_files"][: args.large]:
            print("    %10s  %s" % (human_size(f["size"]), f["path"]))
    print()
    return 0


def _match_app(apps, query):
    q = query.strip().lower()
    for a in apps:
        if a["name"].lower() == q or a.get("bundle_id", "").lower() == q or a.get("path", "").lower() == q:
            return a
    matches = [a for a in apps if q in a["name"].lower() or q in a.get("bundle_id", "").lower()
               or q in a.get("publisher", "").lower()]
    if len(matches) == 1:
        return matches[0]
    return matches if len(matches) > 1 else None


def cmd_uninstall(args) -> int:
    p = get_platform()
    cfg = _load_config()
    apps = uninstaller.list_apps(p)

    if args.leftovers:
        orphans = uninstaller.find_orphans(p, apps)
        if args.json:
            print(json.dumps(orphans, ensure_ascii=False, indent=2))
            return 0
        print()
        print(_bold("  Orphaned leftovers"))
        print()
        if not orphans["files"]:
            print("  " + _dim("No orphaned leftovers found."))
            print()
            return 0
        rows = []
        for f in orphans["files"]:
            rows.append([f.get("kind", ""), f.get("identifier", "")[:38], human_size(f.get("size", 0)),
                         f.get("confidence", ""), f.get("path", "")])
        _print_table(["KIND", "IDENTIFIER", "SIZE", "CONFIDENCE", "PATH"], rows, right_align={2})
        print()
        print("  " + _dim("Total: %s in %d leftover item(s)" % (
            human_size(orphans["total_bytes"]), len(orphans["files"]))))
        print()
        return 0

    if not args.app:
        if args.json:
            print(json.dumps({"apps": apps}, ensure_ascii=False, indent=2))
            return 0
        print()
        print(_bold("  Installed applications") + "  " + _dim("(%d)" % len(apps)))
        print()
        if not apps:
            print("  " + _dim("No applications found."))
            print()
            return 0
        rows = []
        for a in apps[: args.limit]:
            rows.append([a["name"][:40], a.get("version", "")[:14], human_size(a.get("size", 0)),
                         a.get("bundle_id", "")[:34]])
        _print_table(["NAME", "VERSION", "SIZE", "IDENTIFIER"], rows, right_align={2})
        print()
        print("  " + _dim("Uninstall one with: zzoclean uninstall --app \"App Name\" --dry-run"))
        print()
        return 0

    match = _match_app(apps, args.app)
    if match is None:
        print(_red("  No application matched: %s" % args.app), file=sys.stderr)
        return 1
    if isinstance(match, list):
        print(_yellow("  More than one application matched:"))
        for a in match[:12]:
            print("    - %s  (%s)" % (a["name"], a.get("bundle_id") or a.get("path")))
        return 2
    app = match
    leftovers = uninstaller.app_leftovers(p, app)
    summary = {
        "app": {k: app.get(k) for k in ("name", "path", "bundle_id", "version", "publisher", "size")},
        "leftovers": leftovers,
        "leftover_bytes": sum(l["size"] for l in leftovers),
    }
    if args.dry_run:
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        print()
        print(_bold("  Uninstall preview: %s" % app["name"]))
        print("    App        : %s  (%s)" % (app.get("path") or "-", human_size(app.get("size", 0))))
        if leftovers:
            print("    Leftovers  : %d item(s), %s" % (len(leftovers), human_size(summary["leftover_bytes"])))
            for l in leftovers[:20]:
                print("      - %-8s %9s  %s" % (l.get("kind", ""), human_size(l["size"]), l["path"]))
        else:
            print("    Leftovers  : none found")
        print()
        print("  " + _dim("Preview only — nothing was removed."))
        print()
        return 0

    mode = "permanent" if args.permanent else "trash"
    total = app.get("size", 0) + summary["leftover_bytes"]
    if not args.yes:
        print()
        print(_bold("  Remove %s and %d leftover item(s)?" % (app["name"], len(leftovers))))
        print("  Path: %s" % (app.get("path") or "-"))
        print("  Total: %s  ·  mode: %s" % (human_size(total),
                                            "permanent" if mode == "permanent" else "move to Trash"))
        if not _ask_yes("  Proceed?"):
            print(_dim("  Cancelled. Nothing was removed."))
            return 1
    report = uninstaller.uninstall(
        p, app, [l["path"] for l in leftovers],
        whitelist=cfg.get("whitelist") or [], mode=mode, dry_run=False, record_history=True,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print()
    if report.get("app_removed"):
        print(_green(_bold("  Uninstalled %s — %s (%d item(s))" % (
            app["name"], human_size(report["totals"]["bytes"]), report["totals"]["items"]))))
    else:
        print(_yellow("  Application folder was not removed: %s" % (report.get("app_error") or "unknown")))
        if report.get("uninstall_string"):
            print(_dim("  Official uninstaller: %s" % report["uninstall_string"]))
    if report.get("errors"):
        for e in report["errors"][:8]:
            print(_dim("    - %s: %s" % (e.get("path"), e.get("error"))))
    print()
    return 0 if report.get("app_removed") or report["totals"]["items"] else 1


def cmd_status(args) -> int:
    p = get_platform()
    info = humanize_status(p.status())
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    c = info["cpu"]
    m = info["memory"]
    d = info["disk"]
    score = info["health_score"]
    score_txt = (_green(str(score)) if score >= 85 else _yellow(str(score)) if score >= 60 else _red(str(score)))
    print()
    print(_bold("  zzoClean — System Health"))
    print("  %s  ·  %s  ·  %s" % (p.label, info.get("hostname", ""), d.get("mount", "")))
    print()
    print("  Health   %s / 100  (%s)" % (score_txt, info.get("health_label", "")))
    print("  CPU      %5.1f%%  (%s cores)" % (c.get("percent", 0), c.get("count", 0)))
    print("  Memory   %5.1f%%  (%s used of %s)" % (
        m.get("percent", 0), m.get("used_human", "-"), m.get("total_human", "-")))
    print("  Disk     %5.1f%%  (%s free of %s)" % (
        d.get("percent", 0), d.get("free_human", "-"), d.get("total_human", "-")))
    print("  Uptime   %s" % info.get("uptime", "-"))
    if info.get("disks"):
        print()
        print(_bold("  Disks"))
        for disk in info["disks"]:
            print("    %-22s %6.1f%%  %s free of %s" % (
                disk.get("mount", ""), disk.get("percent", 0),
                disk.get("free_human", "-"), disk.get("total_human", "-")))
    print()
    return 0


def cmd_flush_dns(args) -> int:
    p = get_platform()
    res = p.flush_dns(elevate=args.elevate)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    print(("  " + _green(res.get("message", "Done"))) if res.get("ok")
          else ("  " + _yellow(res.get("message", "Failed"))))
    return 0 if res.get("ok") else 1


def cmd_startup(args) -> int:
    p = get_platform()
    items = p.startup_items()
    if args.json:
        print(json.dumps({"items": items}, ensure_ascii=False, indent=2))
        return 0
    print()
    print(_bold("  Startup items") + "  " + _dim("(%s, read-only)" % p.label))
    print()
    if not items:
        print("  " + _dim("No startup items found."))
        print()
        return 0
    rows = [[i.get("scope", ""), i.get("label", "")[:36], i.get("program", "")[:56] or i.get("path", "")]
            for i in items]
    _print_table(["SCOPE", "NAME", "PROGRAM"], rows)
    print()
    return 0


def cmd_history(args) -> int:
    if args.clear:
        config.clear_history()
        print("  History cleared.")
        return 0
    records = config.read_history(limit=args.limit)
    if args.json:
        print(json.dumps({"history": records}, ensure_ascii=False, indent=2))
        return 0
    print()
    print(_bold("  Clean history"))
    print()
    if not records:
        print("  " + _dim("No history yet."))
        print()
        return 0
    rows = []
    for r in records:
        action = r.get("action", "")
        targets = r.get("targets") or []
        detail = ", ".join(dict.fromkeys(t.get("name", t.get("id", "")) for t in targets))[:50]
        rows.append([
            iso_time(r.get("ts")), action, human_size(r.get("bytes", 0)),
            "{:,}".format(r.get("items", 0)), r.get("mode", ""), detail,
        ])
    _print_table(["WHEN", "ACTION", "SIZE", "ITEMS", "MODE", "TARGETS"], rows, right_align={2, 3})
    print()
    return 0


def find_free_port(host: str = "127.0.0.1", start: int = 8787, tries: int = 50) -> int:
    for offset in range(tries):
        port = start + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port found")


def launch_ui(host: str = "127.0.0.1", port: int = 8787, open_browser: bool = True,
              platform_factory=None) -> None:
    """Start the local web UI (used by ``zzoclean ui`` and ``run.py``)."""
    from .server import create_app

    app = create_app(platform_factory=platform_factory)
    actual_port = find_free_port(host if host != "0.0.0.0" else "127.0.0.1", port)
    url = "http://%s:%d" % ("127.0.0.1" if host == "0.0.0.0" else host, actual_port)
    print()
    print("=" * 60)
    print("   🧹  zzoClean v%s is starting" % __version__)
    print("=" * 60)
    print()
    print("  URL  : %s" % url)
    print("  Note : local access only (127.0.0.1)")
    print()
    print("  Stop : press Ctrl+C (or close this window)")
    print()

    if open_browser:
        def _open():
            time.sleep(1.2)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    try:
        try:
            from waitress import serve
            serve(app, host=host, port=actual_port, threads=8)
        except ImportError:
            app.run(host=host, port=actual_port, debug=False, use_reloader=False, threaded=True)
    except KeyboardInterrupt:
        print("\n👋 Bye!")


# ------------------------------------------------------------------ parser --

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zzoclean",
        description="Cross-platform Mac & Windows system cleaner, disk analyzer and app uninstaller.",
    )
    parser.add_argument("--version", action="version", version="zzoClean %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    p_scan = sub.add_parser("scan", help="scan cleanup targets and show reclaimable space")
    p_scan.add_argument("--json", action="store_true", help="machine readable JSON")
    p_scan.add_argument("--group", help="only scan one group (system, logs, trash, browser, developer, projects …)")
    p_scan.add_argument("--no-projects", action="store_true", help="skip project build folders")
    p_scan.add_argument("--timeout", type=float, default=120.0)
    p_scan.set_defaults(func=cmd_scan)

    p_clean = sub.add_parser("clean", help="preview (--dry-run) or perform a cleanup")
    p_clean.add_argument("--dry-run", action="store_true", help="preview only, delete nothing")
    p_clean.add_argument("--permanent", action="store_true", help="delete permanently instead of moving to Trash")
    p_clean.add_argument("--target", action="append", help="target id to clean (can be repeated)")
    p_clean.add_argument("--group", help="only clean one group")
    p_clean.add_argument("--no-projects", action="store_true", help="skip project build folders")
    p_clean.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p_clean.add_argument("--json", action="store_true")
    p_clean.add_argument("--timeout", type=float, default=120.0)
    p_clean.set_defaults(func=cmd_clean)

    p_analyze = sub.add_parser("analyze", help="disk space analyzer")
    p_analyze.add_argument("path", nargs="?", default="~", help="folder to analyze (default: home)")
    p_analyze.add_argument("--json", action="store_true")
    p_analyze.add_argument("--large", type=int, default=15, help="how many largest files to show")
    p_analyze.add_argument("--top", type=int, default=25, help="how many folder entries to show")
    p_analyze.add_argument("--timeout", type=float, default=30.0)
    p_analyze.set_defaults(func=cmd_analyze)

    p_un = sub.add_parser("uninstall", help="list apps, find leftovers, or uninstall an app")
    p_un.add_argument("--list", action="store_true", help="list installed applications (default)")
    p_un.add_argument("--leftovers", action="store_true", help="list orphaned leftover folders")
    p_un.add_argument("--app", help="application name / bundle id / path to uninstall")
    p_un.add_argument("--dry-run", action="store_true", help="preview only")
    p_un.add_argument("--permanent", action="store_true", help="delete permanently instead of moving to Trash")
    p_un.add_argument("--yes", action="store_true")
    p_un.add_argument("--json", action="store_true")
    p_un.add_argument("--limit", type=int, default=200)
    p_un.set_defaults(func=cmd_uninstall)

    p_status = sub.add_parser("status", help="live system health (CPU, memory, disk, uptime)")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=cmd_status)

    p_dns = sub.add_parser("flush-dns", help="flush the DNS resolver cache")
    p_dns.add_argument("--elevate", action="store_true", help="ask for administrator rights if needed (macOS)")
    p_dns.add_argument("--json", action="store_true")
    p_dns.set_defaults(func=cmd_flush_dns)

    p_start = sub.add_parser("startup", help="list startup items (read-only)")
    p_start.add_argument("--json", action="store_true")
    p_start.set_defaults(func=cmd_startup)

    p_hist = sub.add_parser("history", help="show clean history")
    p_hist.add_argument("--json", action="store_true")
    p_hist.add_argument("--limit", type=int, default=30)
    p_hist.add_argument("--clear", action="store_true")
    p_hist.set_defaults(func=cmd_history)

    p_ui = sub.add_parser("ui", help="start the macOS-style local web UI")
    p_ui.add_argument("--port", type=int, default=8787)
    p_ui.add_argument("--host", default="127.0.0.1")
    p_ui.add_argument("--no-browser", action="store_true")
    p_ui.set_defaults(func=lambda a: (launch_ui(a.host, a.port, not a.no_browser), 0)[1])

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    if getattr(args, "limit", None) is None:
        args.limit = 200
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n👋 Bye!")
        return 130


if __name__ == "__main__":
    sys.exit(main())
