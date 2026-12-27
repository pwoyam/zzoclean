"""Tests for app uninstaller and orphan-leftover cleaning."""
import os
import tempfile
import unittest
from unittest import mock

from zzoclean import config, uninstaller
from zzoclean.platform_mac import MacPlatform
from tests.helpers import make_bundle, write


class UninstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "Users", "pouya")
        os.makedirs(self.home)
        cfg_dir = os.path.join(self.tmp.name, "cfg")
        patcher = mock.patch.dict(os.environ, {"ZZOCLEAN_HOME": cfg_dir})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.apps_dir = os.path.join(self.tmp.name, "Applications")
        self.app_bundle = make_bundle(self.apps_dir, "Fake App", "com.example.fakeapp", "2.1.0",
                                      body=b"x" * 512)
        self.platform = MacPlatform(home=self.home, app_roots=[self.apps_dir])

        self.leftovers = {
            "cache": write(self._p("Library", "Caches", "com.example.fakeapp", "c.bin"), b"c" * 200),
            "prefs": write(self._p("Library", "Preferences", "com.example.fakeapp.plist"), b"p" * 50),
            "container": write(self._p("Library", "Containers", "com.example.fakeapp", "Data", "d"), b"d" * 30),
            "name_support": write(self._p("Library", "Application Support", "Fake App", "db.sqlite"), b"s" * 80),
        }
        self.app = self.platform.list_apps()[0]

    def _p(self, *parts):
        return os.path.join(self.home, *parts)

    def test_list_apps(self):
        apps = uninstaller.list_apps(self.platform)
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["name"], "Fake App")
        self.assertEqual(apps[0]["bundle_id"], "com.example.fakeapp")
        self.assertGreater(apps[0]["size"], 512)

    def test_leftovers_are_detected_with_sizes(self):
        items = uninstaller.app_leftovers(self.platform, self.app)
        by_path = {os.path.basename(i["path"]): i for i in items}
        self.assertIn("com.example.fakeapp", by_path)  # dirs share basename; check paths instead
        paths = {i["path"]: i for i in items}
        cache_dir = os.path.dirname(self.leftovers["cache"])
        self.assertEqual(paths[cache_dir]["size"], 200)
        self.assertEqual(paths[cache_dir]["confidence"], "certain")
        self.assertEqual(paths[self.leftovers["prefs"]]["size"], 50)
        name_dir = os.path.dirname(self.leftovers["name_support"])
        self.assertEqual(paths[name_dir]["confidence"], "name")

    def test_dry_run_preview_changes_nothing(self):
        leftover_paths = [os.path.dirname(self.leftovers["cache"]),
                          os.path.dirname(self.leftovers["name_support"])]
        size = self.app["size"]
        rep = uninstaller.uninstall(self.platform, self.app, leftover_paths, dry_run=True, mode="trash")
        self.assertTrue(rep["dry_run"])
        self.assertTrue(rep["app_removed"])
        self.assertTrue(os.path.exists(self.app_bundle))
        self.assertTrue(os.path.exists(self.leftovers["cache"]))
        self.assertEqual(rep["totals"]["bytes"], size + 200 + 80)
        self.assertEqual(rep["totals"]["items"], 3)
        self.assertFalse(rep["history_logged"])
        self.assertEqual(config.read_history(), [])

    def test_real_uninstall_moves_app_and_selected_leftovers_to_trash(self):
        cache_dir = os.path.dirname(self.leftovers["cache"])
        prefs = self.leftovers["prefs"]
        support_dir = os.path.dirname(self.leftovers["name_support"])
        rep = uninstaller.uninstall(self.platform, self.app, [cache_dir, prefs],
                                    dry_run=False, mode="trash")
        self.assertTrue(rep["app_removed"])
        self.assertFalse(os.path.exists(self.app_bundle))
        self.assertFalse(os.path.exists(cache_dir))
        self.assertFalse(os.path.exists(prefs))
        # leftovers that were not selected are kept
        self.assertTrue(os.path.exists(support_dir))
        trash = os.listdir(os.path.join(self.home, ".Trash"))
        self.assertIn("Fake App.app", trash)
        self.assertIn("com.example.fakeapp", trash)
        self.assertIn("com.example.fakeapp.plist", trash)
        history = config.read_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["action"], "uninstall")
        self.assertEqual(history[0]["app"], "Fake App")
        self.assertEqual(history[0]["targets"][0]["group"], "uninstall")

    def test_refuses_app_outside_app_folders(self):
        evil_dir = os.path.join(self.home, "Documents", "Evil.app")
        write(os.path.join(evil_dir, "Contents", "x"), b"e" * 20)
        evil = {"name": "Evil", "path": evil_dir, "bundle_id": "com.evil.app"}
        dry = uninstaller.uninstall(self.platform, evil, [], dry_run=True)
        self.assertFalse(dry["app_removed"])
        self.assertIn("outside", dry["app_error"])
        real = uninstaller.uninstall(self.platform, evil, [], dry_run=False, mode="trash")
        self.assertFalse(real["app_removed"])
        self.assertTrue(os.path.exists(evil_dir))

    def test_tampered_leftover_is_refused(self):
        ssh = write(self._p(".ssh", "id_rsa"), b"KEY" * 10)
        docs = write(self._p("Documents", "important.pdf"), b"PDF")
        rep = uninstaller.uninstall(self.platform, self.app, [ssh, docs], dry_run=False, mode="trash")
        self.assertTrue(os.path.exists(ssh))
        self.assertTrue(os.path.exists(docs))
        self.assertEqual(len(rep["errors"]), 2)
        self.assertFalse(rep["leftovers"][0]["ok"])

    def test_whitelisted_leftover_is_refused(self):
        cache_dir = os.path.dirname(self.leftovers["cache"])
        rep = uninstaller.uninstall(self.platform, self.app, [cache_dir],
                                    whitelist=[cache_dir], dry_run=False, mode="trash")
        self.assertTrue(os.path.exists(cache_dir))
        self.assertTrue(rep["errors"])

    def test_clean_orphan_leftovers(self):
        orphan = write(self._p("Library", "Caches", "com.orphan.gone", "x"), b"o" * 300)
        ssh = write(self._p(".ssh", "id_rsa"), b"K")
        orphans = uninstaller.find_orphans(self.platform)
        self.assertIn(os.path.dirname(orphan), {f["path"] for f in orphans["files"]})

        dry = uninstaller.clean_leftovers(self.platform, [os.path.dirname(orphan), ssh], dry_run=True)
        self.assertEqual(dry["totals"]["bytes"], 300)
        self.assertEqual(len(dry["errors"]), 1)
        self.assertTrue(os.path.exists(orphan))

        real = uninstaller.clean_leftovers(self.platform, [os.path.dirname(orphan)], dry_run=False, mode="trash")
        self.assertEqual(real["totals"]["items"], 1)
        self.assertFalse(os.path.exists(os.path.dirname(orphan)))
        self.assertTrue(os.path.exists(ssh))
        self.assertTrue(real["history_logged"])
        self.assertEqual(config.read_history()[0]["action"], "clean")

    def test_app_without_install_location(self):
        rep = uninstaller.uninstall(self.platform, {"name": "Ghost", "path": ""}, [], dry_run=True)
        self.assertFalse(rep["app_removed"])
        self.assertEqual(rep["app_error"], "no_install_location")

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            uninstaller.uninstall(self.platform, self.app, [], mode="bogus")
        with self.assertRaises(ValueError):
            uninstaller.clean_leftovers(self.platform, [], mode="bogus")


if __name__ == "__main__":
    unittest.main()
