"""Tests for platform detection, macOS/Windows path resolution and app discovery."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from zzoclean import scanner, uninstaller
from zzoclean.platform_linux import LinuxPlatform
from zzoclean.platform_mac import MacPlatform
from zzoclean.platform_win import WinPlatform, entries_to_apps
from zzoclean.platforms import get_platform
from tests.helpers import age_tree, make_bundle, make_launch_agent, write


class PlatformFactoryTests(unittest.TestCase):
    def test_get_platform_mocked(self):
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIsInstance(get_platform(home="/tmp/x"), MacPlatform)
        with mock.patch.object(sys, "platform", "win32"):
            p = get_platform(home=r"C:\Users\x")
            self.assertIsInstance(p, WinPlatform)
            self.assertTrue(p.is_windows)
        with mock.patch.object(sys, "platform", "linux"):
            self.assertIsInstance(get_platform(home="/tmp/x"), LinuxPlatform)

    def test_explicit_name(self):
        self.assertEqual(get_platform("darwin", home="/tmp/a").name, "darwin")
        self.assertEqual(get_platform("win32", home=r"C:\Users\a").name, "win32")
        self.assertEqual(get_platform("freebsd", home="/tmp/a").name, "linux")


class MacPlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "Users", "pouya")
        os.makedirs(self.home)
        self.platform = MacPlatform(home=self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def _p(self, *parts):
        return os.path.join(self.home, *parts)

    def test_target_resolution_uses_home(self):
        ids = {t.id: t for t in self.platform.targets()}
        for expected in ["mac_user_caches", "mac_user_logs", "mac_trash", "mac_browser_safari",
                         "mac_browser_chrome", "mac_dev_npm", "mac_dev_pnpm", "mac_dev_yarn",
                         "mac_dev_pip", "mac_dev_uv", "mac_dev_cargo", "mac_dev_brew",
                         "mac_xcode_derived", "mac_dev_gradle", "mac_dev_docker_logs"]:
            self.assertIn(expected, ids)
        self.assertEqual(ids["mac_user_caches"].paths, [self._p("Library", "Caches")])
        self.assertEqual(ids["mac_trash"].paths, [self._p(".Trash")])
        self.assertIn(self._p(".cargo", "registry", "cache"), ids["mac_dev_cargo"].paths)
        self.assertIn(self._p("Library", "Developer", "Xcode", "DerivedData"),
                      ids["mac_xcode_derived"].paths)
        # browser + tool caches that live inside ~/Library/Caches are excluded
        # from the broad user-caches target to avoid double counting
        excl = ids["mac_user_caches"].exclude
        self.assertIn(self._p("Library", "Caches", "com.apple.Safari"), excl)
        self.assertIn(self._p("Library", "Caches", "Google"), excl)
        self.assertIn(self._p("Library", "Caches", "pip"), excl)

    def test_scan_no_double_counting(self):
        write(self._p("Library", "Caches", "AppA", "cache.bin"), b"a" * 1000)
        write(self._p("Library", "Caches", "com.apple.Safari", "Cache.db"), b"s" * 2000)
        write(self._p("Library", "Caches", "Google", "Chrome", "Default", "cache.bin"), b"c" * 300)
        write(self._p("Library", "Caches", "pip", "http.bin"), b"p" * 500)
        write(self._p("Library", "Logs", "app.log"), b"l" * 100)
        write(self._p("Library", "Logs", "DiagnosticReports", "crash.ips"), b"d" * 50)
        write(self._p(".npm", "_cacache", "blob"), b"n" * 400)
        write(self._p(".Trash", "old.bin"), b"t" * 30)
        write(self._p("Projects", "demo", "node_modules", "pkg", "index.js"), b"m" * 600)
        age_tree(self._p("Projects", "demo", "node_modules"), 10)
        write(self._p("Projects", "demo", "src", "app.js"), b"j" * 10)

        report = scanner.scan_all(self.platform, include_projects=True,
                                  project_roots=[self._p("Projects")], timeout=30)
        by_id = {t["id"]: t for t in report["targets"]}

        self.assertEqual(by_id["mac_user_caches"]["bytes"], 1000)
        self.assertEqual(by_id["mac_user_caches"]["items"], 1)
        self.assertEqual(by_id["mac_browser_safari"]["bytes"], 2000)
        self.assertEqual(by_id["mac_browser_chrome"]["bytes"], 300)
        self.assertNotIn("project:" + self._p("Projects", "demo", "src"), by_id)
        proj_id = "project:" + self._p("Projects", "demo", "node_modules")
        self.assertIn(proj_id, by_id)
        self.assertEqual(by_id[proj_id]["bytes"], 600)
        self.assertEqual(by_id[proj_id]["group"], "projects")
        self.assertEqual(by_id["mac_user_logs"]["bytes"], 100)  # DiagnosticReports is excluded
        self.assertEqual(by_id["mac_diagnostics"]["bytes"], 50)
        self.assertEqual(by_id["mac_dev_npm"]["bytes"], 400)
        self.assertEqual(by_id["mac_trash"]["bytes"], 30)
        # total equals the sum of unique files
        self.assertEqual(report["totals"]["bytes"], 1000 + 2000 + 300 + 500 + 100 + 50 + 400 + 30 + 600)

    def test_backup_clean_chrome_counts_exactly(self):
        write(self._p("Library", "Caches", "Google", "Chrome", "Default", "cache.bin"), b"c" * 300)
        report = scanner.scan_all(self.platform, include_projects=False, timeout=30)
        by_id = {t["id"]: t for t in report["targets"]}
        self.assertEqual(by_id["mac_browser_chrome"]["bytes"], 300)
        self.assertEqual(by_id["mac_user_caches"]["bytes"], 0)
        self.assertEqual(by_id["mac_user_caches"]["items"], 0)

    def test_list_apps_reads_info_plist(self):
        apps_dir = os.path.join(self.tmp.name, "Applications")
        make_bundle(apps_dir, "Fake App", "com.example.fakeapp", "1.2.3", body=b"x" * 128)
        make_bundle(os.path.join(self.home, "Applications"), "UserTool", "com.example.usertool", "0.1")
        plat = MacPlatform(home=self.home, app_roots=[apps_dir, self._p("Applications")])
        apps = plat.list_apps()
        by_name = {a["name"]: a for a in apps}
        self.assertIn("Fake App", by_name)
        self.assertIn("UserTool", by_name)
        fake = by_name["Fake App"]
        self.assertEqual(fake["bundle_id"], "com.example.fakeapp")
        self.assertEqual(fake["version"], "1.2.3")
        self.assertTrue(fake["path"].endswith("Fake App.app"))
        self.assertGreater(fake["size"], 0)
        self.assertEqual(fake["source"], "system")
        self.assertEqual(by_name["UserTool"]["source"], "user")

    def test_leftovers_for_bundle(self):
        app = {"name": "Fake App", "bundle_id": "com.example.fakeapp", "path": "/Applications/Fake App.app"}
        cache = write(self._p("Library", "Caches", "com.example.fakeapp", "c.bin"), b"x" * 200)
        prefs = write(self._p("Library", "Preferences", "com.example.fakeapp.plist"), b"p" * 50)
        support_name = write(self._p("Library", "Application Support", "Fake App", "data.db"), b"d" * 80)
        container = write(self._p("Library", "Containers", "com.example.fakeapp", "Data", "x"), b"c" * 30)
        logs = write(self._p("Library", "Logs", "com.example.fakeapp", "log.txt"), b"l" * 20)
        agent = make_launch_agent(self._p("Library", "LaunchAgents", "com.example.fakeapp.helper.plist"),
                                  "com.example.fakeapp.helper")
        unrelated = write(self._p("Library", "Caches", "com.other.app", "z"), b"z" * 10)

        items = self.platform.leftovers_for(app)
        paths = {i["path"]: i for i in items}
        cache_dir = os.path.dirname(cache)
        self.assertIn(cache_dir, paths)
        self.assertEqual(paths[cache_dir]["confidence"], "certain")
        self.assertIn(prefs, paths)
        self.assertIn(self._p("Library", "Containers", "com.example.fakeapp"), paths)
        self.assertIn(os.path.dirname(logs), paths)
        self.assertIn(agent, paths)
        self.assertIn(os.path.dirname(support_name), paths)
        self.assertEqual(paths[os.path.dirname(support_name)]["confidence"], "name")
        self.assertNotIn(unrelated, paths)

        enriched = uninstaller.app_leftovers(self.platform, app)
        sizes = {l["path"]: l["size"] for l in enriched}
        self.assertEqual(sizes[cache_dir], 200)
        self.assertEqual(sizes[prefs], 50)

    def test_orphan_leftovers(self):
        apps_dir = os.path.join(self.tmp.name, "Applications")
        make_bundle(apps_dir, "Installed App", "com.example.installed")
        plat = MacPlatform(home=self.home, app_roots=[apps_dir])
        installed = plat.list_apps()
        write(self._p("Library", "Caches", "com.example.installed", "c"), b"x" * 100)
        orphan_cache = write(self._p("Library", "Caches", "com.orphan.gone", "c"), b"o" * 300)
        orphan_prefs = write(self._p("Library", "Preferences", "com.orphan.gone.plist"), b"p" * 40)
        write(self._p("Library", "Caches", "com.apple.Safari", "s"), b"a" * 10)
        write(self._p("Library", "Application Support", "Google", "stuff"), b"g" * 10)
        write(self._p("Library", "Caches", "com.example.installed.helper", "h"), b"h" * 10)

        found = uninstaller.find_orphans(plat, installed)
        paths = {f["path"]: f for f in found["files"]}
        orphan_cache_dir = os.path.dirname(orphan_cache)
        self.assertIn(orphan_cache_dir, paths)
        self.assertEqual(paths[orphan_cache_dir]["size"], 300)
        self.assertIn(orphan_prefs, paths)
        self.assertEqual(paths[orphan_prefs]["identifier"], "com.orphan.gone")
        joined = " ".join(paths.keys())
        self.assertNotIn("com.example.installed", joined)
        self.assertNotIn("com.apple.Safari", joined)
        self.assertNotIn("Application Support/Google", joined)

    def test_startup_items(self):
        make_launch_agent(self._p("Library", "LaunchAgents", "com.example.agent.plist"),
                          "com.example.agent", "/usr/bin/true")
        items = self.platform.startup_items()
        labels = {i["label"]: i for i in items}
        self.assertIn("com.example.agent", labels)
        self.assertEqual(labels["com.example.agent"]["scope"], "user_agent")
        self.assertIn("/usr/bin/true", labels["com.example.agent"]["program"])


class WindowsPlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.home = os.path.join(base, "Users", "Pouya")
        self.local = os.path.join(self.home, "AppData", "Local")
        self.roaming = os.path.join(self.home, "AppData", "Roaming")
        self.programdata = os.path.join(base, "ProgramData")
        self.programfiles = os.path.join(base, "Program Files")
        self.windir = os.path.join(base, "Windows")
        self.temp = os.path.join(self.local, "Temp")
        self.env = {
            "USERPROFILE": self.home,
            "LOCALAPPDATA": self.local,
            "APPDATA": self.roaming,
            "PROGRAMDATA": self.programdata,
            "PROGRAMFILES": self.programfiles,
            "PROGRAMFILES(X86)": os.path.join(base, "Program Files (x86)"),
            "WINDIR": self.windir,
            "SYSTEMDRIVE": base,
            "TEMP": self.temp,
        }
        for d in (self.home, self.local, self.roaming, self.programdata, self.programfiles,
                  self.windir, self.temp, os.path.join(self.local, "Microsoft", "Windows", "Explorer")):
            os.makedirs(d, exist_ok=True)
        self.platform = WinPlatform(home=self.home, env=self.env)

    def tearDown(self):
        self.tmp.cleanup()

    def test_targets_paths_and_globs(self):
        targets = {t.id: t for t in self.platform.targets()}
        self.assertEqual(targets["win_temp"].paths, [self.temp])
        self.assertEqual(targets["win_recycle_bin"].paths,
                         [os.path.join(self.tmp.name, "$Recycle.Bin")])
        write(os.path.join(self.temp, "a.tmp"), b"t" * 120)
        write(os.path.join(self.local, "Google", "Chrome", "User Data", "Default", "Cache", "c_1"), b"c" * 250)
        write(os.path.join(self.local, "Google", "Chrome", "User Data", "Profile 2", "Code Cache", "js", "x"), b"k" * 70)
        write(os.path.join(self.local, "Microsoft", "Edge", "User Data", "Default", "Cache", "e"), b"e" * 50)
        write(os.path.join(self.local, "pip", "Cache", "w.whl"), b"p" * 300)
        write(os.path.join(self.local, "NuGet", "v3-cache", "resp"), b"u" * 60)
        write(os.path.join(self.home, ".gradle", "caches", "g.jar"), b"g" * 70)
        write(os.path.join(self.home, ".nuget", "packages", "n.nupkg"), b"n" * 80)
        write(os.path.join(self.local, "Docker", "log", "d.log"), b"d" * 40)
        write(os.path.join(self.local, "Microsoft", "Windows", "WER", "ReportArchive", "r"), b"w" * 20)
        write(os.path.join(self.local, "Microsoft", "Windows", "Explorer", "thumbcache_96.db"), b"h" * 10)

        # rebuild targets so glob-expanded browser paths are picked up
        plat = WinPlatform(home=self.home, env=self.env)
        targets = {t.id: t for t in plat.targets()}
        self.assertEqual(len([p for p in targets["win_browser_chrome"].paths if os.path.basename(p) == "Cache"]), 1)
        self.assertEqual(len([p for p in targets["win_browser_chrome"].paths if os.path.basename(p) == "Code Cache"]), 1)
        self.assertEqual(targets["win_thumbnails"].kind, "files")
        self.assertTrue(any(p.endswith("thumbcache_96.db") for p in targets["win_thumbnails"].paths))

        report = scanner.scan_all(plat, include_projects=False, timeout=30)
        by_id = {t["id"]: t for t in report["targets"]}
        self.assertEqual(by_id["win_temp"]["bytes"], 120)
        self.assertEqual(by_id["win_browser_chrome"]["bytes"], 250 + 70)
        self.assertEqual(by_id["win_browser_edge"]["bytes"], 50)
        self.assertEqual(by_id["win_dev_pip"]["bytes"], 300)
        self.assertEqual(by_id["win_dev_nuget_http"]["bytes"], 60)
        self.assertEqual(by_id["win_dev_gradle"]["bytes"], 70)
        self.assertEqual(by_id["win_dev_nuget"]["bytes"], 80)
        self.assertEqual(by_id["win_dev_docker_logs"]["bytes"], 40)
        self.assertEqual(by_id["win_error_reports"]["bytes"], 20)
        self.assertEqual(by_id["win_thumbnails"]["bytes"], 10)

    def test_project_roots(self):
        roots = self.platform.project_roots()
        self.assertIn(os.path.join(self.home, "Projects"), roots)
        self.assertIn(os.path.join(self.home, "source", "repos"), roots)

    def test_entries_to_apps_and_leftovers(self):
        app_dir = os.path.join(self.programfiles, "Fake App")
        write(os.path.join(app_dir, "fake.exe"), b"x" * 300)
        entries = [
            {"name": "Fake App", "version": "2.0", "publisher": "FakeCorp",
             "install_location": app_dir, "uninstall_string": "C:\\Program Files\\Fake App\\uninst.exe",
             "estimated_size_kb": 100, "registry_key": "HKLM\\...\\FakeApp", "hive": "HKLM"},
            {"name": "Windows SDK", "system_component": True, "install_location": ""},
            {"name": "Update for Fake", "install_location": ""},
        ]
        plat = WinPlatform(home=self.home, env=self.env, registry_entries=entries)
        apps = plat.list_apps()
        self.assertEqual(len(apps), 1)
        app = apps[0]
        self.assertEqual(app["name"], "Fake App")
        self.assertEqual(app["publisher"], "FakeCorp")
        self.assertEqual(app["size"], 300)  # measured from install folder
        self.assertEqual(app["source"], "registry")

        roaming_dir = write(os.path.join(self.roaming, "Fake App", "settings.json"), b"s" * 40)
        local_dir = write(os.path.join(self.local, "Fake App", "cache.bin"), b"c" * 20)
        shortcut = write(os.path.join(self.roaming, "Microsoft", "Windows", "Start Menu",
                                      "Programs", "Fake App.lnk"), b"l" * 5)
        write(os.path.join(self.local, "OtherApp", "x"), b"o" * 10)
        items = plat.leftovers_for(app)
        paths = {i["path"] for i in items}
        self.assertIn(os.path.dirname(roaming_dir), paths)
        self.assertIn(os.path.dirname(local_dir), paths)
        self.assertIn(shortcut, paths)
        self.assertNotIn(os.path.join(self.local, "OtherApp"), paths)
        # generic / system names are never matched
        self.assertEqual(plat.leftovers_for({"name": "Microsoft", "publisher": "Microsoft"}), [])

    def test_orphan_leftovers_and_registry_orphans(self):
        installed = [{"name": "Installed App", "path": os.path.join(self.local, "Programs", "Installed App")}]
        write(os.path.join(self.local, "Programs", "Installed App", "app.exe"), b"i" * 10)
        ghost = write(os.path.join(self.local, "GhostApp", "left.bin"), b"g" * 30)
        write(os.path.join(self.local, "Microsoft", "Edge", "x"), b"m" * 10)
        write(os.path.join(self.roaming, "Bogus\\Dir"), b"b" * 10)
        entries = [{"name": "Gone App", "install_location": os.path.join(self.programfiles, "Gone App"),
                    "registry_key": "HKLM\\...\\GoneApp", "hive": "HKLM",
                    "uninstall_string": "uninst.exe"}]
        plat = WinPlatform(home=self.home, env=self.env, registry_entries=entries)
        found = uninstaller.find_orphans(plat, installed)
        paths = {f["path"] for f in found["files"]}
        self.assertIn(os.path.dirname(ghost), paths)
        self.assertNotIn(os.path.join(self.local, "Microsoft"), paths)
        self.assertNotIn(os.path.join(self.roaming, "Bogus\\Dir"), paths)
        self.assertEqual(len(found["registry"]), 1)
        self.assertEqual(found["registry"][0]["name"], "Gone App")

    def test_startup_items(self):
        startup_dir = os.path.join(self.roaming, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")
        write(os.path.join(startup_dir, "Auto.lnk"), b"l" * 5)
        plat = WinPlatform(home=self.home, env=self.env,
                           run_entries=[{"name": "RunThing", "command": "C:\\thing.exe --run",
                                         "key": "HKCU\\...\\Run", "scope": "user_run"}])
        items = plat.startup_items()
        labels = {i["label"]: i for i in items}
        self.assertIn("RunThing", labels)
        self.assertEqual(labels["RunThing"]["scope"], "user_run")
        self.assertIn("Auto.lnk", labels)
        self.assertEqual(labels["Auto.lnk"]["scope"], "user_startup")


if __name__ == "__main__":
    unittest.main()
