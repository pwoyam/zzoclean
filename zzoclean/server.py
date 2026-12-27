"""Flask web server for zzoClean: local-only UI + JSON API.

Security model (same as zzoDrive):
* binds to 127.0.0.1 by default (see ``run.py``)
* rejects requests whose ``Host`` is not a loopback / private address
* rejects cross-origin state-changing requests (Origin/Referer check)
* every destructive API requires ``confirm: true`` and a non-dry-run request
* all paths pass through :mod:`zzoclean.safety` inside cleaner/analyzer/uninstaller
"""
from __future__ import annotations

import ipaddress
import os
import re
import threading
import time
import uuid
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, render_template, request, url_for

from . import __version__, about, analyzer, cleaner, config, i18n, scanner, uninstaller
from .platform_base import humanize_status, within_path
from .platforms import get_platform
from .scanner import ARTIFACT_RISK
from .safety import UnsafePathError

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "localhost.localdomain"}
_HERE = os.path.dirname(os.path.abspath(__file__))
_APP_CACHE_TTL = 15.0


def _hostname_of(value: str) -> str:
    """Extract hostname from a Host header or URL."""
    if not value:
        return ""
    if "://" in value:
        try:
            return (urlparse(value).hostname or "").lower()
        except ValueError:
            return ""
    value = value.strip()
    if value.startswith("["):
        return value[1:].split("]", 1)[0].lower()
    return value.split(":")[0].lower()


def is_local_host(host: str) -> bool:
    name = _hostname_of(host or "")
    if not name:
        return False
    if name in _LOCAL_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(name)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def _resolve_path(plat, raw: str) -> str:
    """Resolve ``~`` and expand a user supplied path against the platform home."""
    raw = (raw or "").strip().strip('"')
    if not raw or raw == "~":
        return plat.home
    if raw.startswith("~/"):
        return os.path.normpath(os.path.join(plat.home, *raw[2:].split("/")))
    return os.path.normpath(raw)


def create_app(platform_factory=None) -> Flask:
    app = Flask(
        __name__,
        template_folder=os.path.join(_HERE, "web", "templates"),
        static_folder=os.path.join(_HERE, "web", "static"),
        static_url_path="/static",
    )
    app.secret_key = os.environ.get("ZZOCLEAN_SECRET") or uuid.uuid4().hex
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    app.config["JSON_SORT_KEYS"] = False

    factory = platform_factory or get_platform
    state = {
        "lock": threading.Lock(),
        "targets": {},
        "apps": None,
        "apps_key": None,
        "apps_at": 0.0,
    }

    def plat():
        return factory()

    def _json(data, status: int = 200):
        resp = jsonify(data)
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def _err(message: str, status: int = 400, code: str = ""):
        return _json({"error": message, "code": code or message}, status)

    def _body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def _effective_roots(platform_obj, cfg) -> list[str]:
        roots = cfg.get("project_roots")
        if roots:
            return list(roots)
        return list(platform_obj.project_roots())

    def _apps(platform_obj, force: bool = False) -> list[dict]:
        key = (platform_obj.name, platform_obj.home)
        now = time.time()
        with state["lock"]:
            if (not force and state["apps"] is not None and state["apps_key"] == key
                    and now - state["apps_at"] < _APP_CACHE_TTL):
                return state["apps"]
        apps = uninstaller.list_apps(platform_obj)
        with state["lock"]:
            state["apps"] = apps
            state["apps_key"] = key
            state["apps_at"] = time.time()
        return apps

    def _find_app(apps: list[dict], app_id: str):
        for a in apps:
            if a.get("id") == app_id:
                return a
        return None

    def _project_target(platform_obj, cfg, tid: str):
        path = tid[len("project:"):]
        if not path:
            return None
        path = os.path.normpath(path)
        roots = _effective_roots(platform_obj, cfg)
        if not any(within_path(path, r) and os.path.normpath(path) != os.path.normpath(r) for r in roots):
            return None
        if os.path.islink(path) or not os.path.isdir(path):
            return None
        base = os.path.basename(path)
        if base not in ARTIFACT_RISK:
            if base not in ("venv", "env") or not os.path.isfile(os.path.join(path, "pyvenv.cfg")):
                return None
            base = "venv"
        risk = ARTIFACT_RISK.get(base, "moderate")
        return scanner.CleanTarget(
            id=tid, name=base, group="projects", paths=[path], kind="tree",
            risk=risk, icon="package", description=os.path.basename(os.path.dirname(path)),
            source="project",
        )

    def _resolve_targets(platform_obj, cfg, ids: list[str]):
        with state["lock"]:
            cached = dict(state["targets"])
        builtin = {t.id: t for t in platform_obj.targets()}
        out, unknown, seen = [], [], set()
        for tid in ids:
            if not isinstance(tid, str) or tid in seen:
                continue
            seen.add(tid)
            target = cached.get(tid) or builtin.get(tid)
            if target is None and tid.startswith("project:"):
                target = _project_target(platform_obj, cfg, tid)
            if target is None:
                unknown.append(tid)
                continue
            out.append(target)
        return out, unknown

    # --------------------------------------------------------- middleware --

    @app.before_request
    def _security_checks():
        if not is_local_host(request.host):
            if request.path.startswith("/api/"):
                return _err("forbidden host", 403)
            return "Forbidden host", 403
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
            if origin:
                if not is_local_host(origin):
                    return _err("cross-origin request blocked", 403)
        return None

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    # ------------------------------------------------------------- i18n ---

    @app.context_processor
    def _inject():
        lang = i18n.get_lang(request)
        return {
            "lang": lang,
            "is_rtl": lang == "fa",
            "t": lambda key: i18n.t(lang, key),
            "strings": i18n.all_strings(lang),
            "about": about.as_dict(),
            "version": __version__,
        }

    @app.route("/lang/<code>")
    def set_lang(code):
        if code not in ("en", "fa"):
            code = "en"
        target = "/"
        ref = request.referrer
        if ref:
            try:
                parsed = urlparse(ref)
                if parsed.hostname and _hostname_of(request.host) == parsed.hostname.lower():
                    target = parsed.path or "/"
                    if parsed.query:
                        target += "?" + parsed.query
            except ValueError:
                pass
        resp = redirect(target)
        resp.set_cookie("lang", code, max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resp

    @app.route("/")
    def index():
        p = plat()
        return render_template(
            "index.html",
            platform_name=p.name,
            platform_label=p.label,
            platform_home=p.home,
            platform_is_win=p.is_windows,
        )

    # -------------------------------------------------------------- API ---

    @app.route("/api/health")
    def api_health():
        p = plat()
        return _json({"ok": True, "version": __version__, "platform": p.name, "label": p.label})

    @app.route("/api/overview")
    def api_overview():
        p = plat()
        info = humanize_status(p.status())
        history = config.read_history(limit=20)
        last_clean = next(
            (h for h in history if h.get("action") in ("clean", "uninstall", "analyze-clean") and not h.get("dry_run")),
            None,
        )
        info["last_clean"] = last_clean
        return _json(info)

    @app.route("/api/scan")
    def api_scan():
        p = plat()
        cfg = config.load()
        group = request.args.get("group") or None
        include_projects = cfg.get("include_projects", True) and request.args.get("projects", "1") != "0"
        report = scanner.scan_all(
            p,
            whitelist=cfg.get("whitelist") or [],
            include_projects=include_projects,
            project_roots=_effective_roots(p, cfg),
            project_min_age_days=cfg.get("project_min_age_days", 7),
            only_group=group,
            timeout=90.0,
        )
        with state["lock"]:
            for entry in report["targets"]:
                state["targets"][entry["id"]] = scanner.target_from_report(entry)
        return _json(report)

    @app.route("/api/clean", methods=["POST"])
    def api_clean():
        body = _body()
        ids = body.get("targets")
        dry_run = body.get("dry_run", True)
        if not isinstance(dry_run, bool):
            dry_run = bool(dry_run)
        mode = body.get("mode", "trash")
        if mode not in ("trash", "permanent"):
            return _err("invalid mode", 400, "invalid_mode")
        if not dry_run and body.get("confirm") is not True:
            return _err("confirmation required", 400, "confirmation_required")

        p = plat()
        cfg = config.load()

        if ids is None:
            if not dry_run:
                return _err("targets are required for a real clean", 400, "targets_required")
            targets = scanner.build_targets(
                p,
                include_projects=cfg.get("include_projects", True),
                project_roots=_effective_roots(p, cfg),
                project_min_age_days=cfg.get("project_min_age_days", 7),
                deadline=time.monotonic() + 90.0,
            )
            with state["lock"]:
                for t in targets:
                    state["targets"][t.id] = t
            report = cleaner.clean(targets, p, whitelist=cfg.get("whitelist") or [],
                                   dry_run=True, mode=mode, timeout=180.0)
            return _json(report)

        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            return _err("targets must be a non-empty list of ids", 400, "invalid_targets")
        if len(ids) > 500:
            return _err("too many targets", 400, "too_many_targets")

        targets, unknown = _resolve_targets(p, cfg, ids)
        if not targets:
            return _err("no valid targets", 400, "no_valid_targets")

        report = cleaner.clean(
            targets, p, whitelist=cfg.get("whitelist") or [],
            dry_run=dry_run, mode=mode, target_ids=[t.id for t in targets],
            timeout=180.0, record_history=True,
        )
        report["unknown_targets"] = unknown
        return _json(report)

    @app.route("/api/analyze")
    def api_analyze():
        raw = request.args.get("path") or ""
        p = plat()
        path = _resolve_path(p, raw)
        if path in ("/", "\\") or re.match(r"^[A-Za-z]:[\\/]?$", path):
            return _err("refusing to analyze a filesystem root", 400, "root_path")
        try:
            result = analyzer.analyze_path(
                path, largest_n=15, largest_min_size=5 * 1024 * 1024, timeout=25.0,
            )
        except FileNotFoundError:
            return _err("path not found", 404, "not_found")
        result["home"] = p.home
        return _json(result)

    @app.route("/api/analyze/clean", methods=["POST"])
    def api_analyze_clean():
        body = _body()
        root = body.get("root")
        paths = body.get("paths")
        dry_run = body.get("dry_run", True)
        mode = body.get("mode", "trash")
        if mode not in ("trash", "permanent"):
            return _err("invalid mode", 400, "invalid_mode")
        if not isinstance(root, str) or not root.strip():
            return _err("root is required", 400, "root_required")
        if not isinstance(paths, list) or not paths or not all(isinstance(x, str) and x.strip() for x in paths):
            return _err("paths must be a non-empty list", 400, "invalid_paths")
        if not dry_run and body.get("confirm") is not True:
            return _err("confirmation required", 400, "confirmation_required")
        p = plat()
        cfg = config.load()
        root_resolved = _resolve_path(p, root)
        try:
            report = analyzer.clean_analyzed_paths(
                paths, root_resolved, p, whitelist=cfg.get("whitelist") or [],
                mode=mode, dry_run=bool(dry_run), record_history=True,
            )
        except UnsafePathError as exc:
            return _err(str(exc), 400, "unsafe_root")
        return _json(report)

    @app.route("/api/apps")
    def api_apps():
        p = plat()
        return _json({"apps": _apps(p), "platform": p.name})

    @app.route("/api/apps/leftovers", methods=["POST"])
    def api_app_leftovers():
        body = _body()
        app_id = body.get("app_id")
        if not isinstance(app_id, str) or not app_id:
            return _err("app_id is required", 400, "app_id_required")
        p = plat()
        app = _find_app(_apps(p), app_id)
        if app is None:
            return _err("app not found", 404, "not_found")
        leftovers = uninstaller.app_leftovers(p, app)
        return _json({"app": app, "leftovers": leftovers})

    @app.route("/api/uninstall", methods=["POST"])
    def api_uninstall():
        body = _body()
        app_id = body.get("app_id")
        requested = body.get("leftovers") or []
        dry_run = body.get("dry_run", True)
        mode = body.get("mode", "trash")
        if mode not in ("trash", "permanent"):
            return _err("invalid mode", 400, "invalid_mode")
        if not isinstance(app_id, str) or not app_id:
            return _err("app_id is required", 400, "app_id_required")
        if not isinstance(requested, list) or not all(isinstance(x, str) for x in requested):
            return _err("leftovers must be a list of paths", 400, "invalid_leftovers")
        if not dry_run and body.get("confirm") is not True:
            return _err("confirmation required", 400, "confirmation_required")

        p = plat()
        cfg = config.load()
        app = _find_app(_apps(p), app_id)
        if app is None:
            return _err("app not found", 404, "not_found")
        allowed = {os.path.normpath(l["path"]) for l in uninstaller.app_leftovers(p, app, with_size=False)}
        selected, rejected = [], []
        for raw in requested:
            norm = os.path.normpath(str(raw))
            if norm in allowed and norm not in selected:
                selected.append(norm)
            else:
                rejected.append(str(raw))
        if rejected:
            return _json({"error": "some leftovers are not recognised for this app", "code": "invalid_leftovers",
                          "rejected": rejected}, 400)
        report = uninstaller.uninstall(
            p, app, selected, whitelist=cfg.get("whitelist") or [],
            mode=mode, dry_run=bool(dry_run), record_history=True,
        )
        if not dry_run and report.get("app_removed"):
            _apps(p, force=True)
        return _json(report)

    @app.route("/api/leftovers")
    def api_leftovers():
        p = plat()
        result = uninstaller.find_orphans(p, _apps(p))
        return _json(result)

    @app.route("/api/leftovers/clean", methods=["POST"])
    def api_leftovers_clean():
        body = _body()
        paths = body.get("paths")
        dry_run = body.get("dry_run", True)
        mode = body.get("mode", "trash")
        if mode not in ("trash", "permanent"):
            return _err("invalid mode", 400, "invalid_mode")
        if not isinstance(paths, list) or not paths or not all(isinstance(x, str) for x in paths):
            return _err("paths must be a non-empty list", 400, "invalid_paths")
        if not dry_run and body.get("confirm") is not True:
            return _err("confirmation required", 400, "confirmation_required")
        p = plat()
        cfg = config.load()
        known = {os.path.normpath(f["path"]) for f in uninstaller.find_orphans(p, _apps(p), with_size=False)["files"]}
        selected, rejected = [], []
        for raw in paths:
            norm = os.path.normpath(str(raw))
            if norm in known and norm not in selected:
                selected.append(norm)
            else:
                rejected.append(str(raw))
        if rejected:
            return _json({"error": "some paths are not known orphan leftovers", "code": "invalid_leftovers",
                          "rejected": rejected}, 400)
        report = uninstaller.clean_leftovers(
            p, selected, whitelist=cfg.get("whitelist") or [],
            mode=mode, dry_run=bool(dry_run), record_history=True,
        )
        return _json(report)

    @app.route("/api/flush-dns", methods=["POST"])
    def api_flush_dns():
        body = _body()
        elevate = bool(body.get("elevate", False))
        p = plat()
        result = p.flush_dns(elevate=elevate)
        return _json(result)

    @app.route("/api/startup")
    def api_startup():
        p = plat()
        return _json({"items": p.startup_items(), "platform": p.name})

    @app.route("/api/history")
    def api_history():
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            limit = 100
        limit = max(1, min(500, limit))
        return _json({"history": config.read_history(limit=limit)})

    @app.route("/api/history/clear", methods=["POST"])
    def api_history_clear():
        config.clear_history()
        return _json({"ok": True})

    @app.route("/api/settings", methods=["GET", "POST"])
    def api_settings():
        p = plat()
        if request.method == "GET":
            cfg = config.load()
            return _json({
                "whitelist": cfg.get("whitelist") or [],
                "project_roots": cfg.get("project_roots"),
                "project_roots_effective": _effective_roots(p, cfg),
                "default_project_roots": list(p.project_roots()),
                "project_min_age_days": cfg.get("project_min_age_days", 7),
                "include_projects": cfg.get("include_projects", True),
            })

        body = _body()
        current = config.load()
        changes = {}
        if "whitelist" in body:
            wl = body.get("whitelist")
            if not isinstance(wl, list) or not all(isinstance(x, str) for x in wl):
                return _err("whitelist must be a list of paths", 400, "invalid_whitelist")
            policy = p.safety_policy()
            cleaned = []
            for raw in wl:
                raw = raw.strip()
                if not raw:
                    continue
                norm = policy.normalize(raw)
                if not policy.is_absolute(norm) or policy.is_root(norm):
                    return _err("whitelist path must be absolute: %s" % raw, 400, "invalid_whitelist")
                if norm not in cleaned:
                    cleaned.append(norm)
            changes["whitelist"] = cleaned
        if "project_roots" in body:
            roots = body.get("project_roots")
            if roots is None:
                changes["project_roots"] = None
            else:
                if not isinstance(roots, list) or not all(isinstance(x, str) for x in roots):
                    return _err("project_roots must be a list of paths", 400, "invalid_project_roots")
                policy = p.safety_policy()
                cleaned = []
                for raw in roots:
                    raw = raw.strip()
                    if not raw:
                        continue
                    norm = policy.normalize(raw)
                    if not policy.is_absolute(norm) or policy.is_root(norm):
                        return _err("project root must be absolute: %s" % raw, 400, "invalid_project_roots")
                    if policy.is_hard_protected(norm):
                        return _err("project root cannot be a protected folder: %s" % raw, 400, "invalid_project_roots")
                    if norm not in cleaned:
                        cleaned.append(norm)
                changes["project_roots"] = cleaned or None
        if "project_min_age_days" in body:
            try:
                days = int(body.get("project_min_age_days"))
            except (TypeError, ValueError):
                return _err("project_min_age_days must be a number", 400, "invalid_age")
            if days < 0 or days > 3650:
                return _err("project_min_age_days out of range", 400, "invalid_age")
            changes["project_min_age_days"] = days
        cfg = config.save({**current, **changes})
        return _json({
            "ok": True,
            "whitelist": cfg.get("whitelist") or [],
            "project_roots": cfg.get("project_roots"),
            "project_roots_effective": _effective_roots(p, cfg),
            "project_min_age_days": cfg.get("project_min_age_days", 7),
        })

    @app.route("/api/reveal", methods=["POST"])
    def api_reveal():
        body = _body()
        raw = body.get("path")
        if not isinstance(raw, str) or not raw.strip():
            return _err("path is required", 400, "path_required")
        p = plat()
        path = _resolve_path(p, raw)
        if not os.path.exists(path):
            return _err("path not found", 404, "not_found")
        ok = bool(p.reveal(path))
        return _json({"ok": ok, "path": path})

    @app.errorhandler(404)
    def _not_found(_exc):
        if request.path.startswith("/api/"):
            return _err("not found", 404, "not_found")
        return "Not found", 404

    @app.errorhandler(405)
    def _method_not_allowed(_exc):
        if request.path.startswith("/api/"):
            return _err("method not allowed", 405, "method_not_allowed")
        return "Method not allowed", 405

    @app.errorhandler(413)
    def _too_large(_exc):
        return _err("request body too large", 413, "too_large")

    return app


# WSGI entry point used by run.py / waitress
app = None


def get_app() -> Flask:
    global app
    if app is None:
        app = create_app()
    return app
