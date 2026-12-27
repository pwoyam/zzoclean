"""Tests for the zzoClean command line interface."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from zzoclean import cli, config
from zzoclean.platform_mac import MacPlatform
from tests.helpers import age_tree, make_bundle, make_launch_agent, write


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = self.tmp.name
        self.home = os.path.join(base, "Users", "pouya")
        os.makedirs(self.home)
        self.apps_dir = os.path.join(base, "Applications")
        make_bundle(self.apps_dir, "Fake App", "com.example.fakeapp", "1.0")
        cfg_dir = os.path.join(base, "cfg")
        patcher = mock.patch.dict(os.environ, {"ZZOCLEAN_HOME": cfg_dir})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.platform = MacPlatform(home=self.home, app_roots=[self.apps_dir])
        self.platform.flush_dns = lambda elevate=False: {"ok": True, "message": "flushed", "steps": []}
        self.cache_file = write(self._p("Library", "Caches", "AppA", "c.bin"), b"c" * 1000)
        self.safari = write(self._p("Library", "Caches", "com.apple.Safari", "Cache.db"), b"s" * 500)
        self.log_file = write(self._p("Library", "Logs", "app.log"), b"l" * 100)
        self.doc = write(self._p("Documents", "report.pdf"), b"d" * 400)
        self.download_big = write(self._p("Downloads", "big.bin"), b"B" * 300)
        write(self._p("Library", "Caches", "com.example.fakeapp", "x.bin"), b"a" * 200)
        write(self._p("Library", "Caches", "com.orphan.gone", "o.bin"), b"o" * 250)
        make_launch_agent(self._p("Library", "LaunchAgents", "com.example.agent.plist"), "com.example.agent")
        nm = self._p("Projects", "demo", "node_modules")
        write(os.path.join(nm, "pkg", "index.js"), b"m" * 600)
        age_tree(nm, 10)

        plat_patcher = mock.patch.object(cli, "get_platform", side_effect=lambda *a, **k: self.platform)
        plat_patcher.start()
        self.addCleanup(plat_patcher.stop)

    def _p(self, *parts):
        return os.path.join(self.home, *parts)

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 0
        return code, out.getvalue(), err.getvalue()

    def test_version_flag(self):
        code, out, _ = self.run_cli(["--version"])
        self.assertEqual(code, 0)
        self.assertIn("zzoClean", out)

    def test_no_command_prints_help(self):
        code, out, _ = self.run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("usage", out.lower())

    def test_scan_json(self):
        code, out, err = self.run_cli(["scan", "--json"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        by_id = {t["id"]: t for t in report["targets"]}
        self.assertEqual(by_id["mac_user_caches"]["bytes"], 1000 + 200 + 250)
        self.assertEqual(by_id["mac_browser_safari"]["bytes"], 500)
        nm_id = "project:" + self._p("Projects", "demo", "node_modules")
        self.assertIn(nm_id, by_id)
        self.assertEqual(by_id[nm_id]["bytes"], 600)

    def test_scan_without_projects(self):
        code, out, _ = self.run_cli(["scan", "--json", "--no-projects"])
        report = json.loads(out)
        self.assertFalse(any(t["id"].startswith("project:") for t in report["targets"]))

    def test_scan_table(self):
        code, out, _ = self.run_cli(["scan"])
        self.assertEqual(code, 0)
        self.assertIn("Disk Cleanup Preview", out)
        self.assertIn("User app caches", out)
        self.assertIn("Preview only", out)

    def test_clean_dry_run(self):
        code, out, _ = self.run_cli(["clean", "--dry-run", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertTrue(report["dry_run"])
        self.assertGreater(report["totals"]["bytes"], 0)
        self.assertTrue(os.path.exists(self.cache_file))
        self.assertTrue(os.path.exists(self.log_file))
        code, out, _ = self.run_cli(["clean", "--dry-run"])
        self.assertIn("Clean Preview (dry run)", out)

    def test_clean_target_permanent_with_yes(self):
        code, out, err = self.run_cli(["clean", "--yes", "--permanent", "--target", "mac_user_caches", "--json"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertFalse(report["dry_run"])
        self.assertFalse(os.path.exists(self.cache_file))
        self.assertTrue(os.path.exists(self.safari))
        self.assertTrue(os.path.exists(self.log_file))
        history = config.read_history()
        self.assertEqual(history[0]["bytes"], 1450)

    def test_clean_without_yes_is_cancelled(self):
        code, out, _ = self.run_cli(["clean", "--permanent", "--target", "mac_user_caches"])
        self.assertEqual(code, 1)
        self.assertIn("Cancelled", out)
        self.assertTrue(os.path.exists(self.cache_file))

    def test_clean_unknown_target(self):
        code, out, err = self.run_cli(["clean", "--dry-run", "--target", "nope"])
        self.assertEqual(code, 2)
        self.assertIn("Unknown target", err)

    def test_clean_trash_mode(self):
        code, out, _ = self.run_cli(["clean", "--yes", "--target", "mac_user_caches", "--json"])
        report = json.loads(out)
        self.assertEqual(report["mode"], "trash")
        self.assertFalse(os.path.exists(self.cache_file))
        self.assertTrue(os.path.exists(os.path.join(self.home, ".Trash", "AppA")))

    def test_clean_project_artifact(self):
        pid = "project:" + self._p("Projects", "demo", "node_modules")
        code, out, err = self.run_cli(["clean", "--dry-run", "--target", pid, "--json"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["totals"]["bytes"], 600)

    def test_analyze_json(self):
        code, out, _ = self.run_cli(["analyze", self._p("Downloads"), "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["total_size"], 300)
        self.assertEqual(data["entries"][0]["name"], "big.bin")

    def test_analyze_table_and_missing(self):
        code, out, _ = self.run_cli(["analyze", self._p("Downloads")])
        self.assertEqual(code, 0)
        self.assertIn("Disk Analyzer", out)
        self.assertIn("big.bin", out)
        code, _, err = self.run_cli(["analyze", self._p("DoesNotExist")])
        self.assertEqual(code, 1)
        self.assertIn("Path not found", err)

    def test_status_json_and_table(self):
        code, out, _ = self.run_cli(["status", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertIn("health_score", data)
        self.assertIn("used_human", data["memory"])
        code, out, _ = self.run_cli(["status"])
        self.assertIn("System Health", out)

    def test_uninstall_list_leftovers_preview_and_real(self):
        code, out, _ = self.run_cli(["uninstall", "--list", "--json"])
        data = json.loads(out)
        self.assertEqual(len(data["apps"]), 1)
        self.assertEqual(data["apps"][0]["name"], "Fake App")

        code, out, _ = self.run_cli(["uninstall", "--leftovers", "--json"])
        orphans = json.loads(out)
        self.assertTrue(any(f["identifier"] == "com.orphan.gone" for f in orphans["files"]))

        code, out, _ = self.run_cli(["uninstall", "--app", "Fake App", "--dry-run", "--json"])
        summary = json.loads(out)
        self.assertEqual(summary["app"]["name"], "Fake App")
        self.assertGreater(summary["leftover_bytes"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.apps_dir, "Fake App.app")))

        code, out, _ = self.run_cli(["uninstall", "--app", "Fake App", "--yes", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertTrue(report["app_removed"])
        self.assertFalse(os.path.exists(os.path.join(self.apps_dir, "Fake App.app")))

    def test_uninstall_unknown_app(self):
        code, _, err = self.run_cli(["uninstall", "--app", "No Such App", "--dry-run"])
        self.assertEqual(code, 1)
        self.assertIn("No application matched", err)

    def test_flush_dns_and_startup_and_history(self):
        code, out, _ = self.run_cli(["flush-dns", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])
        code, out, _ = self.run_cli(["startup", "--json"])
        labels = [i["label"] for i in json.loads(out)["items"]]
        self.assertIn("com.example.agent", labels)
        self.run_cli(["clean", "--yes", "--permanent", "--target", "mac_user_logs"])
        code, out, _ = self.run_cli(["history", "--json"])
        self.assertEqual(json.loads(out)["history"][0]["action"], "clean")
        code, out, _ = self.run_cli(["history"])
        self.assertIn("Clean history", out)
        code, out, _ = self.run_cli(["history", "--clear"])
        self.assertIn("cleared", out)
        self.assertEqual(config.read_history(), [])


if __name__ == "__main__":
    unittest.main()
