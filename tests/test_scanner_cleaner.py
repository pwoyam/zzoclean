"""Tests for scanner + cleaner: preview, deletion, safety, project artifacts, history."""
import os
import tempfile
import time
import unittest
from unittest import mock

from zzoclean import cleaner, config, scanner
from zzoclean.platform_base import CleanTarget
from zzoclean.platform_mac import MacPlatform
from tests.helpers import age_tree, write


class ScannerCleanerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "Users", "pouya")
        os.makedirs(self.home)
        cfg_dir = os.path.join(self.tmp.name, "cfg")
        patcher = mock.patch.dict(os.environ, {"ZZOCLEAN_HOME": cfg_dir})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.platform = MacPlatform(home=self.home)
        self.caches = self._p("Library", "Caches")
        self.logs = self._p("Library", "Logs")
        self.trash = self._p(".Trash")

    def _p(self, *parts):
        return os.path.join(self.home, *parts)

    # ----------------------------------------------------------- basics ----

    def test_scan_reports_exact_bytes_items_files(self):
        write(os.path.join(self.caches, "AppA", "a.bin"), b"a" * 1000)
        write(os.path.join(self.caches, "AppA", "b.bin"), b"b" * 500)
        write(os.path.join(self.caches, "AppB", "c.bin"), b"c" * 250)
        write(os.path.join(self.caches, "single.tmp"), b"s" * 30)
        write(os.path.join(self.logs, "app.log"), b"l" * 70)

        report = scanner.scan_all(self.platform, include_projects=False)
        by_id = {t["id"]: t for t in report["targets"]}
        caches = by_id["mac_user_caches"]
        self.assertEqual(caches["bytes"], 1000 + 500 + 250 + 30)
        self.assertEqual(caches["files"], 4)
        self.assertEqual(caches["items"], 3)  # AppA, AppB, single.tmp
        self.assertEqual(by_id["mac_user_logs"]["bytes"], 70)
        self.assertEqual(report["totals"]["bytes"], 1780 + 70)

    def test_dry_run_changes_nothing(self):
        f = write(os.path.join(self.caches, "AppA", "a.bin"), b"a" * 1000)
        write(os.path.join(self.caches, "AppA", "b.bin"), b"b" * 500)
        targets = [t for t in self.platform.targets() if t.id == "mac_user_caches"]

        report = cleaner.clean(targets, self.platform, dry_run=True, mode="permanent")
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["totals"]["bytes"], 1500)
        self.assertEqual(report["totals"]["items"], 1)
        self.assertTrue(os.path.exists(f))
        self.assertEqual(config.read_history(), [])
        self.assertFalse(report["history_logged"])

        # a dry-run with no target ids previews every built target
        full = cleaner.clean(self.platform.targets(), self.platform, dry_run=True, mode="trash")
        self.assertEqual(full["totals"]["bytes"], 1500)

    def test_permanent_clean_removes_contents_and_keeps_root(self):
        write(os.path.join(self.caches, "AppA", "a.bin"), b"a" * 1000)
        write(os.path.join(self.caches, "AppA", "sub", "b.bin"), b"b" * 500)
        write(os.path.join(self.caches, "com.apple.Safari", "Cache.db"), b"s" * 300)
        targets = [t for t in self.platform.targets() if t.id == "mac_user_caches"]

        report = cleaner.clean(targets, self.platform, dry_run=False, mode="permanent")
        self.assertEqual(report["totals"]["bytes"], 1500)
        self.assertEqual(report["totals"]["items"], 1)
        self.assertTrue(os.path.isdir(self.caches))
        self.assertFalse(os.path.exists(os.path.join(self.caches, "AppA")))
        # excluded browser cache was not touched
        self.assertTrue(os.path.exists(os.path.join(self.caches, "com.apple.Safari", "Cache.db")))
        self.assertTrue(report["history_logged"])

        history = config.read_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["action"], "clean")
        self.assertEqual(history[0]["bytes"], 1500)
        self.assertEqual(history[0]["targets"][0]["id"], "mac_user_caches")

    def test_trash_mode_moves_children_to_trash(self):
        f1 = write(os.path.join(self.caches, "AppA", "a.bin"), b"a" * 1000)
        f2 = write(os.path.join(self.caches, "single.tmp"), b"s" * 30)
        targets = [t for t in self.platform.targets() if t.id == "mac_user_caches"]

        report = cleaner.clean(targets, self.platform, dry_run=False, mode="trash")
        self.assertEqual(report["targets"][0]["mode"], "trash")
        self.assertEqual(report["totals"]["bytes"], 1030)
        self.assertFalse(os.path.exists(f1))
        self.assertFalse(os.path.exists(f2))
        moved = os.listdir(self.trash)
        self.assertIn("AppA", moved)
        self.assertIn("single.tmp", moved)

    def test_trash_target_is_always_permanent(self):
        old = write(os.path.join(self.trash, "old.bin"), b"t" * 80)
        targets = [t for t in self.platform.targets() if t.id == "mac_trash"]
        report = cleaner.clean(targets, self.platform, dry_run=False, mode="trash")
        self.assertEqual(report["targets"][0]["mode"], "permanent")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isdir(self.trash))

    def test_clean_only_selected_target_ids(self):
        write(os.path.join(self.caches, "AppA", "a.bin"), b"a" * 100)
        logf = write(os.path.join(self.logs, "app.log"), b"l" * 50)
        targets = self.platform.targets()
        report = cleaner.clean(targets, self.platform, dry_run=False, mode="permanent",
                               target_ids=["mac_user_logs"])
        self.assertEqual(len(report["targets"]), 1)
        self.assertEqual(report["targets"][0]["id"], "mac_user_logs")
        self.assertFalse(os.path.exists(logf))
        self.assertTrue(os.path.exists(os.path.join(self.caches, "AppA", "a.bin")))
        self.assertEqual(report["missing_targets"], [])

    # ----------------------------------------------------------- safety ----

    def test_symlink_inside_target_is_not_followed(self):
        outside = os.path.join(self.tmp.name, "outside")
        secret = write(os.path.join(outside, "secret.txt"), b"important" * 10)
        os.makedirs(self.caches, exist_ok=True)
        link = os.path.join(self.caches, "link_to_outside")
        os.symlink(outside, link)
        write(os.path.join(self.caches, "normal.tmp"), b"n" * 20)

        targets = [t for t in self.platform.targets() if t.id == "mac_user_caches"]
        preview = cleaner.clean(targets, self.platform, dry_run=True, mode="permanent")
        self.assertEqual(preview["totals"]["items"], 2)

        report = cleaner.clean(targets, self.platform, dry_run=False, mode="permanent")
        self.assertFalse(os.path.lexists(link))
        self.assertFalse(os.path.exists(os.path.join(self.caches, "normal.tmp")))
        self.assertTrue(os.path.exists(secret))
        self.assertEqual(report["errors"], [])

    def test_cleaner_refuses_protected_target(self):
        os.makedirs(self.caches, exist_ok=True)
        doc = write(self._p("Documents", "thesis.docx"), b"d" * 100)
        evil = CleanTarget(id="evil", name="evil", group="system",
                           paths=[self._p("Documents")], kind="contents")
        report = cleaner.clean([evil], self.platform, dry_run=False, mode="permanent")
        self.assertEqual(report["totals"]["bytes"], 0)
        self.assertTrue(report["errors"])
        self.assertTrue(os.path.exists(doc))

        ssh = write(self._p(".ssh", "id_rsa"), b"k" * 50)
        evil2 = CleanTarget(id="evil2", name="evil2", group="system",
                            paths=[self._p(".ssh")], kind="contents")
        report2 = cleaner.clean([evil2], self.platform, dry_run=False, mode="permanent")
        self.assertTrue(report2["errors"])
        self.assertTrue(os.path.exists(ssh))

        evil3 = CleanTarget(id="evil3", name="evil3", group="system",
                            paths=[self.caches], kind="tree")
        report3 = cleaner.clean([evil3], self.platform, dry_run=False, mode="permanent")
        self.assertTrue(report3["errors"])
        self.assertTrue(os.path.isdir(self.caches))

    def test_whitelist_is_respected(self):
        keep = write(os.path.join(self.caches, "keep", "a.bin"), b"k" * 100)
        gone = write(os.path.join(self.caches, "other", "b.bin"), b"o" * 60)
        targets = [t for t in self.platform.targets() if t.id == "mac_user_caches"]
        wl = [os.path.join(self.caches, "keep")]
        scan_before = scanner.scan_all(self.platform, whitelist=wl, include_projects=False)
        by_id = {t["id"]: t for t in scan_before["targets"]}
        self.assertEqual(by_id["mac_user_caches"]["bytes"], 60)

        report = cleaner.clean(targets, self.platform, whitelist=wl, dry_run=False, mode="permanent")
        self.assertTrue(os.path.exists(keep))
        self.assertFalse(os.path.exists(gone))
        self.assertEqual(report["totals"]["bytes"], 60)
        self.assertEqual(report["errors"], [])

    def test_min_age_filter(self):
        old = write(os.path.join(self.caches, "old.tmp"), b"o" * 100, age_days=10)
        new = write(os.path.join(self.caches, "new.tmp"), b"n" * 40)
        target = CleanTarget(id="aged", name="Aged", group="app_cache", paths=[self.caches],
                             kind="contents", min_age_days=7)
        preview = cleaner.clean([target], self.platform, dry_run=True, mode="permanent")
        self.assertEqual(preview["totals"]["bytes"], 100)
        self.assertEqual(preview["totals"]["items"], 1)
        report = cleaner.clean([target], self.platform, dry_run=False, mode="permanent")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        self.assertEqual(report["totals"]["bytes"], 100)

    # ------------------------------------------------- project artifacts ---

    def test_find_project_artifacts(self):
        projects = self._p("Projects")
        nm = os.path.join(projects, "app", "node_modules")
        write(os.path.join(nm, "pkg", "index.js"), b"m" * 600)
        age_tree(nm, 10)
        venv = os.path.join(projects, "app", ".venv")
        write(os.path.join(venv, "pyvenv.cfg"), b"home = /usr/bin")
        write(os.path.join(venv, "lib", "x.py"), b"v" * 100)
        age_tree(venv, 12)
        pyc = os.path.join(projects, "app", "__pycache__")
        write(os.path.join(pyc, "mod.cpython-312.pyc"), b"p" * 50)
        age_tree(pyc, 9)
        write(os.path.join(projects, "app", "src", "main.py"), b"c" * 20)

        fresh = os.path.join(projects, "fresh", "node_modules")
        write(os.path.join(fresh, "pkg", "i.js"), b"f" * 100)
        age_tree(fresh, 1)  # too fresh

        secret = os.path.join(projects, "secret", "node_modules")
        write(os.path.join(secret, ".git", "config"), b"[core]")
        write(os.path.join(secret, "pkg.js"), b"s" * 10)
        age_tree(secret, 30)

        keys = os.path.join(projects, "keys", "node_modules")
        write(os.path.join(keys, "id_rsa"), b"-----KEY-----")
        age_tree(keys, 30)

        plain_venv = os.path.join(projects, "notvenv", "venv")
        write(os.path.join(plain_venv, "README.txt"), b"not a venv")
        age_tree(plain_venv, 30)

        rust_target = os.path.join(projects, "rustapp", "target")
        write(os.path.join(rust_target, "debug", "app"), b"r" * 200)
        age_tree(rust_target, 11)

        artifacts = scanner.find_project_artifacts([projects], min_age_days=7)
        by_path = {a.paths[0]: a for a in artifacts}
        self.assertIn(nm, by_path)
        self.assertEqual(by_path[nm].name, "node_modules")
        self.assertEqual(by_path[nm].source, "project")
        self.assertEqual(by_path[nm].id, "project:" + nm)
        self.assertEqual(by_path[nm].description, "app")
        self.assertEqual(by_path[nm].kind, "tree")
        self.assertIn(venv, by_path)
        self.assertEqual(by_path[venv].name, ".venv")
        self.assertIn(pyc, by_path)
        self.assertIn(rust_target, by_path)
        self.assertEqual(by_path[rust_target].risk, "moderate")
        self.assertNotIn(fresh, by_path)
        self.assertNotIn(secret, by_path)
        self.assertNotIn(keys, by_path)
        self.assertNotIn(plain_venv, by_path)

    def test_clean_project_artifacts_permanently(self):
        projects = self._p("Projects")
        nm = os.path.join(projects, "app", "node_modules")
        write(os.path.join(nm, "pkg", "index.js"), b"m" * 600)
        age_tree(nm, 10)
        keep = write(os.path.join(projects, "app", "src", "main.py"), b"c" * 20)

        report = scanner.scan_all(self.platform, include_projects=True,
                                  project_roots=[projects], project_min_age_days=7)
        by_id = {t["id"]: t for t in report["targets"]}
        self.assertIn("project:" + nm, by_id)
        self.assertEqual(by_id["project:" + nm]["bytes"], 600)

        targets = [scanner.target_from_report(e) for e in report["targets"]
                   if e["id"] == "project:" + nm]
        result = cleaner.clean(targets, self.platform, dry_run=False, mode="permanent")
        self.assertEqual(result["totals"]["bytes"], 600)
        self.assertFalse(os.path.exists(nm))
        self.assertTrue(os.path.exists(keep))

    def test_project_artifacts_skipped_when_disabled(self):
        projects = self._p("Projects")
        nm = os.path.join(projects, "app", "node_modules")
        write(os.path.join(nm, "pkg", "index.js"), b"m" * 600)
        age_tree(nm, 10)
        report = scanner.scan_all(self.platform, include_projects=False,
                                  project_roots=[projects])
        ids = [t["id"] for t in report["targets"]]
        self.assertNotIn("project:" + nm, ids)


if __name__ == "__main__":
    unittest.main()
