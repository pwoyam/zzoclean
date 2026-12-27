"""Tests for the Flask server and its JSON API."""
import os
import tempfile
import unittest
from unittest import mock

from zzoclean.platform_mac import MacPlatform
from zzoclean.server import create_app
from tests.helpers import age_tree, make_bundle, make_launch_agent, write


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = self.tmp.name
        self.home = os.path.join(base, "Users", "pouya")
        os.makedirs(self.home)
        self.apps_dir = os.path.join(base, "Applications")
        make_bundle(self.apps_dir, "Fake App", "com.example.fakeapp", "1.2.3", body=b"x" * 512)
        cfg_dir = os.path.join(base, "cfg")
        patcher = mock.patch.dict(os.environ, {"ZZOCLEAN_HOME": cfg_dir})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.platform = MacPlatform(home=self.home, app_roots=[self.apps_dir])
        self.flushed = []
        self.revealed = []
        self.platform.flush_dns = lambda elevate=False: (
            self.flushed.append(elevate) or {"ok": True, "message": "flushed", "steps": []}
        )
        self.platform.reveal = lambda p: (self.revealed.append(p) or True)

        # --- sample filesystem
        self.cache_file = write(self._p("Library", "Caches", "AppA", "c.bin"), b"c" * 1000)
        self.safari = write(self._p("Library", "Caches", "com.apple.Safari", "Cache.db"), b"s" * 500)
        self.log = write(self._p("Library", "Logs", "app.log"), b"l" * 100)
        self.doc = write(self._p("Documents", "report.pdf"), b"d" * 400)
        self.download_big = write(self._p("Downloads", "big.bin"), b"B" * 300)
        self.app_leftover = write(self._p("Library", "Caches", "com.example.fakeapp", "x.bin"), b"a" * 200)
        self.app_prefs = write(self._p("Library", "Preferences", "com.example.fakeapp.plist"), b"p" * 30)
        self.orphan_dir = self._p("Library", "Caches", "com.orphan.gone")
        self.orphan_file = write(os.path.join(self.orphan_dir, "o.bin"), b"o" * 250)
        self.agent = make_launch_agent(self._p("Library", "LaunchAgents", "com.example.agent.plist"),
                                       "com.example.agent")

        self.app = create_app(platform_factory=lambda: self.platform)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def _p(self, *parts):
        return os.path.join(self.home, *parts)

    def post(self, url, body=None, **kw):
        return self.client.post(url, json=body if body is not None else {}, **kw)


class PageAndSecurityTests(ServerTestCase):
    def test_index_renders_ui(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("zzoClean", html)
        self.assertIn("window.I18N", html)
        self.assertIn("window.APP", html)
        self.assertIn("macOS", html)
        self.assertIn('href="#i-clean"', html)
        self.assertIn("data-view=\"clean\"", html)
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")

    def test_static_assets_served(self):
        for path in ["/static/js/app.js", "/static/css/style.css"]:
            res = self.client.get(path)
            try:
                self.assertEqual(res.status_code, 200, path)
                self.assertGreater(len(res.get_data()), 1000)
            finally:
                res.close()

    def test_language_switch_persian(self):
        res = self.client.get("/lang/fa")
        self.assertEqual(res.status_code, 302)
        cookie = res.headers.get("Set-Cookie", "")
        self.assertIn("lang=fa", cookie)
        self.client.set_cookie("lang", "fa")
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn('dir="rtl"', page)
        self.assertIn('window.LANG = "fa"', page)
        self.assertIn("تمیز کردن", page)
        self.assertIn("نمای کلی", page)
        res2 = self.client.get("/lang/zz")
        self.assertIn("lang=en", res2.headers.get("Set-Cookie", ""))

    def test_foreign_host_is_rejected(self):
        res = self.client.get("/api/health", headers={"Host": "evil.example.com"})
        self.assertEqual(res.status_code, 403)
        res2 = self.client.get("/", base_url="http://evil.example.com")
        self.assertEqual(res2.status_code, 403)

    def test_cross_origin_post_blocked(self):
        res = self.post("/api/clean", {"targets": ["mac_user_caches"], "dry_run": True},
                        headers={"Origin": "http://evil.example.com"})
        self.assertEqual(res.status_code, 403)
        res2 = self.post("/api/clean", {"targets": ["mac_user_caches"], "dry_run": True},
                         headers={"Origin": "http://localhost"})
        self.assertEqual(res2.status_code, 200)

    def test_api_cache_headers(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.headers.get("Cache-Control"), "no-store")

    def test_unknown_api_route_returns_json(self):
        res = self.client.get("/api/does-not-exist")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.get_json()["code"], "not_found")

    def test_method_not_allowed(self):
        res = self.client.get("/api/clean")
        self.assertEqual(res.status_code, 405)


class ApiTests(ServerTestCase):
    def test_health_and_overview(self):
        h = self.client.get("/api/health").get_json()
        self.assertTrue(h["ok"])
        self.assertEqual(h["platform"], "darwin")
        ov = self.client.get("/api/overview").get_json()
        for key in ("health_score", "health_label", "disk", "memory", "cpu", "uptime", "disks"):
            self.assertIn(key, ov)
        self.assertEqual(ov["platform"], "darwin")
        self.assertIn("free_human", ov["disk"])
        self.assertIsNone(ov["last_clean"])
        self.assertGreater(ov["disk"]["total"], 0)

    def test_scan_endpoint(self):
        res = self.client.get("/api/scan")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        by_id = {t["id"]: t for t in data["targets"]}
        # AppA cache + Fake App leftover + orphan leftover = 1000 + 200 + 250
        self.assertEqual(by_id["mac_user_caches"]["bytes"], 1450)
        self.assertEqual(by_id["mac_user_caches"]["items"], 3)
        self.assertEqual(by_id["mac_user_caches"]["files"], 3)
        self.assertEqual(by_id["mac_browser_safari"]["bytes"], 500)
        self.assertEqual(by_id["mac_user_logs"]["bytes"], 100)
        self.assertTrue(by_id["mac_browser_safari"]["name_key"].startswith("target."))
        # excluded paths present in report for transparency
        self.assertTrue(any(p.endswith("com.apple.Safari") for p in by_id["mac_user_caches"]["exclude"]))
        self.assertGreater(data["totals"]["bytes"], 0)

    def test_scan_with_projects(self):
        nm = self._p("Projects", "demo", "node_modules")
        write(os.path.join(nm, "pkg", "index.js"), b"m" * 600)
        age_tree(nm, 10)
        data = self.client.get("/api/scan").get_json()
        by_id = {t["id"]: t for t in data["targets"]}
        pid = "project:" + nm
        self.assertIn(pid, by_id)
        self.assertEqual(by_id[pid]["bytes"], 600)
        self.assertEqual(by_id[pid]["group"], "projects")

        # forge a project id outside the project roots -> rejected
        bad = self.post("/api/clean", {"targets": ["project:/etc"], "dry_run": True})
        self.assertEqual(bad.status_code, 400)

        # real clean of the project artifact
        res = self.post("/api/clean", {"targets": [pid], "dry_run": False, "confirm": True,
                                       "mode": "permanent"})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(os.path.exists(nm))
        self.assertEqual(res.get_json()["totals"]["bytes"], 600)

    def test_clean_preview_then_real(self):
        ids = ["mac_user_caches"]
        # preview
        dry = self.post("/api/clean", {"targets": ids, "dry_run": True, "mode": "permanent"}).get_json()
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["totals"]["bytes"], 1450)
        self.assertEqual(dry["totals"]["items"], 3)
        self.assertTrue(os.path.exists(self.cache_file))
        self.assertTrue(os.path.exists(self.app_leftover))

        # real without confirmation is refused
        no_confirm = self.post("/api/clean", {"targets": ids, "dry_run": False, "mode": "permanent"})
        self.assertEqual(no_confirm.status_code, 400)
        self.assertEqual(no_confirm.get_json()["code"], "confirmation_required")
        self.assertTrue(os.path.exists(self.cache_file))

        # real with confirmation
        real = self.post("/api/clean", {"targets": ids, "dry_run": False, "confirm": True,
                                        "mode": "permanent"})
        self.assertEqual(real.status_code, 200)
        result = real.get_json()
        self.assertFalse(result["dry_run"])
        self.assertEqual(result["totals"]["bytes"], 1450)
        self.assertFalse(os.path.exists(self.cache_file))
        self.assertTrue(os.path.exists(self.safari))  # excluded browser cache untouched
        self.assertTrue(os.path.exists(self.log))      # other target untouched
        self.assertTrue(result["history_logged"])

        hist = self.client.get("/api/history").get_json()["history"]
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["action"], "clean")
        self.assertEqual(hist[0]["bytes"], 1450)

        ov = self.client.get("/api/overview").get_json()
        self.assertIsNotNone(ov["last_clean"])
        self.assertEqual(ov["last_clean"]["bytes"], 1450)

    def test_clean_validation(self):
        self.assertEqual(self.post("/api/clean", {"targets": ["mac_user_caches"], "mode": "bogus"}).status_code, 400)
        r = self.post("/api/clean", {"dry_run": False, "confirm": True})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["code"], "targets_required")
        self.assertEqual(self.post("/api/clean", {"targets": []}).status_code, 400)
        self.assertEqual(self.post("/api/clean", {"targets": "mac_user_caches"}).status_code, 400)
        self.assertEqual(self.post("/api/clean", {"targets": ["../../etc"]}).status_code, 400)
        self.assertEqual(self.post("/api/clean", {"targets": ["not-a-target"]}).status_code, 400)

    def test_clean_all_preview_without_targets(self):
        res = self.post("/api/clean", {"dry_run": True, "mode": "trash"})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["dry_run"])
        self.assertGreater(data["totals"]["bytes"], 0)
        self.assertTrue(os.path.exists(self.cache_file))

    def test_whitelist_from_settings_protects_cache(self):
        keep_dir = os.path.dirname(self.cache_file)
        res = self.post("/api/settings", {"whitelist": [keep_dir]})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["whitelist"], [keep_dir])

        scan = self.client.get("/api/scan").get_json()
        by_id = {t["id"]: t for t in scan["targets"]}
        self.assertEqual(by_id["mac_user_caches"]["bytes"], 200 + 250)  # AppA protected

        real = self.post("/api/clean", {"targets": ["mac_user_caches"], "dry_run": False,
                                        "confirm": True, "mode": "permanent"}).get_json()
        self.assertTrue(os.path.exists(self.cache_file))
        self.assertEqual(real["totals"]["bytes"], 450)

    def test_analyze_endpoint(self):
        res = self.client.get("/api/analyze?path=~/Downloads")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["total_size"], 300)
        self.assertEqual(data["entries"][0]["name"], "big.bin")
        self.assertEqual(data["home"], self.home)

        # analyze home itself
        home_res = self.client.get("/api/analyze?path=~").get_json()
        names = {e["name"] for e in home_res["entries"]}
        self.assertIn("Downloads", names)
        self.assertIn("Library", names)

        self.assertEqual(self.client.get("/api/analyze?path=~/Nope").status_code, 404)
        self.assertEqual(self.client.get("/api/analyze?path=/").status_code, 400)

    def test_analyze_clean_flow(self):
        root = self._p("Downloads")
        path = self.download_big
        dry = self.post("/api/analyze/clean", {"root": root, "paths": [path], "dry_run": True}).get_json()
        self.assertEqual(dry["totals"]["bytes"], 300)
        self.assertTrue(os.path.exists(path))

        no_confirm = self.post("/api/analyze/clean",
                               {"root": root, "paths": [path], "dry_run": False, "mode": "trash"})
        self.assertEqual(no_confirm.status_code, 400)
        self.assertEqual(no_confirm.get_json()["code"], "confirmation_required")

        real = self.post("/api/analyze/clean", {"root": root, "paths": [path], "dry_run": False,
                                                "confirm": True, "mode": "trash"})
        self.assertEqual(real.status_code, 200)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.exists(os.path.join(self.home, ".Trash", "big.bin")))

        # permanent delete on a document is refused by the analyzer policy
        perm = self.post("/api/analyze/clean", {"root": self.home, "paths": [self.doc],
                                                "dry_run": False, "confirm": True,
                                                "mode": "permanent"}).get_json()
        self.assertFalse(perm["results"][0]["ok"])
        self.assertTrue(os.path.exists(self.doc))

        # validation errors
        self.assertEqual(self.post("/api/analyze/clean", {"paths": [path]}).status_code, 400)
        self.assertEqual(self.post("/api/analyze/clean", {"root": root, "paths": []}).status_code, 400)
        self.assertEqual(self.post("/api/analyze/clean", {"root": root, "paths": [path],
                                                           "mode": "bogus"}).status_code, 400)

    def test_apps_and_uninstall_flow(self):
        apps = self.client.get("/api/apps").get_json()["apps"]
        self.assertEqual(len(apps), 1)
        app = apps[0]
        self.assertEqual(app["name"], "Fake App")

        lo = self.post("/api/apps/leftovers", {"app_id": app["id"]}).get_json()
        lo_paths = {l["path"] for l in lo["leftovers"]}
        self.assertIn(os.path.dirname(self.app_leftover), lo_paths)
        self.assertIn(self.app_prefs, lo_paths)

        self.assertEqual(self.post("/api/apps/leftovers", {"app_id": "nope"}).status_code, 404)
        self.assertEqual(self.post("/api/apps/leftovers", {}).status_code, 400)

        selected = [os.path.dirname(self.app_leftover), self.app_prefs]
        dry = self.post("/api/uninstall", {"app_id": app["id"], "leftovers": selected,
                                           "dry_run": True}).get_json()
        self.assertTrue(dry["dry_run"])
        self.assertTrue(dry["app_removed"])
        self.assertTrue(os.path.exists(app["path"]))

        # tampered leftover rejected
        tampered = self.post("/api/uninstall", {"app_id": app["id"],
                                               "leftovers": [self.doc], "dry_run": True})
        self.assertEqual(tampered.status_code, 400)
        self.assertEqual(tampered.get_json()["code"], "invalid_leftovers")

        # confirmation required
        no_confirm = self.post("/api/uninstall", {"app_id": app["id"], "leftovers": selected,
                                                  "dry_run": False, "mode": "trash"})
        self.assertEqual(no_confirm.status_code, 400)
        self.assertTrue(os.path.exists(app["path"]))

        real = self.post("/api/uninstall", {"app_id": app["id"], "leftovers": selected,
                                            "dry_run": False, "confirm": True, "mode": "trash"})
        self.assertEqual(real.status_code, 200)
        result = real.get_json()
        self.assertTrue(result["app_removed"])
        self.assertFalse(os.path.exists(app["path"]))
        self.assertFalse(os.path.exists(os.path.dirname(self.app_leftover)))
        self.assertFalse(os.path.exists(self.app_prefs))
        cards = self.client.get("/api/apps").get_json()["apps"]
        self.assertEqual(cards, [])
        hist = self.client.get("/api/history").get_json()["history"]
        self.assertEqual(hist[0]["action"], "uninstall")

    def test_leftovers_flow(self):
        res = self.client.get("/api/leftovers")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        paths = {f["path"] for f in data["files"]}
        self.assertIn(self.orphan_dir, paths)
        self.assertEqual(data["total_bytes"], 250)
        self.assertEqual(data["registry"], [])

        dry = self.post("/api/leftovers/clean", {"paths": [self.orphan_dir], "dry_run": True}).get_json()
        self.assertEqual(dry["totals"]["bytes"], 250)
        self.assertTrue(os.path.exists(self.orphan_file))

        tampered = self.post("/api/leftovers/clean", {"paths": [self.doc], "dry_run": True})
        self.assertEqual(tampered.status_code, 400)

        no_confirm = self.post("/api/leftovers/clean", {"paths": [self.orphan_dir], "dry_run": False})
        self.assertEqual(no_confirm.status_code, 400)

        real = self.post("/api/leftovers/clean", {"paths": [self.orphan_dir], "dry_run": False,
                                                  "confirm": True, "mode": "trash"})
        self.assertEqual(real.status_code, 200)
        self.assertFalse(os.path.exists(self.orphan_dir))
        self.assertTrue(os.path.exists(os.path.join(self.home, ".Trash", "com.orphan.gone")))
        self.assertEqual(self.post("/api/leftovers/clean", {"paths": []}).status_code, 400)

    def test_startup_endpoint(self):
        data = self.client.get("/api/startup").get_json()
        labels = {i["label"] for i in data["items"]}
        self.assertIn("com.example.agent", labels)

    def test_history_clear(self):
        self.post("/api/clean", {"targets": ["mac_user_logs"], "dry_run": False,
                                 "confirm": True, "mode": "permanent"})
        self.assertEqual(len(self.client.get("/api/history").get_json()["history"]), 1)
        self.assertEqual(self.post("/api/history/clear").status_code, 200)
        self.assertEqual(self.client.get("/api/history").get_json()["history"], [])

    def test_settings_get_post_validation(self):
        s = self.client.get("/api/settings").get_json()
        self.assertEqual(s["whitelist"], [])
        self.assertIsNone(s["project_roots"])
        self.assertTrue(s["project_roots_effective"])
        self.assertEqual(s["project_min_age_days"], 7)

        wl_path = self._p("Library", "Caches", "keep")
        res = self.post("/api/settings", {"whitelist": [wl_path, " ", wl_path]})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["whitelist"], [wl_path])

        self.assertEqual(self.post("/api/settings", {"whitelist": ["relative/path"]}).status_code, 400)
        self.assertEqual(self.post("/api/settings", {"whitelist": ["/"]}).status_code, 400)
        self.assertEqual(self.post("/api/settings", {"whitelist": "nope"}).status_code, 400)

        roots = [self._p("Projects"), self._p("Developer")]
        res = self.post("/api/settings", {"project_roots": roots})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["project_roots"], roots)

        # protected/user folders cannot be project roots
        self.assertEqual(self.post("/api/settings", {"project_roots": [self._p("Documents")]}).status_code, 400)
        self.assertEqual(self.post("/api/settings", {"project_roots": ["relative"]}).status_code, 400)

        res = self.post("/api/settings", {"project_min_age_days": 3})
        self.assertEqual(res.get_json()["project_min_age_days"], 3)
        self.assertEqual(self.post("/api/settings", {"project_min_age_days": "x"}).status_code, 400)
        self.assertEqual(self.post("/api/settings", {"project_min_age_days": -1}).status_code, 400)

        # back to defaults
        res = self.post("/api/settings", {"project_roots": None})
        self.assertIsNone(res.get_json()["project_roots"])
        s = self.client.get("/api/settings").get_json()
        self.assertEqual(s["whitelist"], [wl_path])

    def test_flush_dns_and_reveal(self):
        res = self.post("/api/flush-dns", {}).get_json()
        self.assertTrue(res["ok"])
        self.assertEqual(self.flushed, [False])
        self.post("/api/flush-dns", {"elevate": True})
        self.assertEqual(self.flushed, [False, True])

        ok = self.post("/api/reveal", {"path": self.cache_file}).get_json()
        self.assertTrue(ok["ok"])
        self.assertEqual(self.revealed, [self.cache_file])
        self.assertEqual(self.post("/api/reveal", {"path": self._p("nope.bin")}).status_code, 404)
        self.assertEqual(self.post("/api/reveal", {}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
