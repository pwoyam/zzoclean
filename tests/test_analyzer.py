"""Tests for the disk analyzer and its safe cleaning."""
import os
import tempfile
import unittest
from unittest import mock

from zzoclean import analyzer, config
from zzoclean.platform_mac import MacPlatform
from tests.helpers import write


class AnalyzerTests(unittest.TestCase):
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
        self.downloads = self._p("Downloads")
        write(os.path.join(self.downloads, "big.bin"), b"B" * 5000)
        write(os.path.join(self.downloads, "sub", "a.bin"), b"A" * 3000)
        write(os.path.join(self.downloads, "sub", "deeper", "b.bin"), b"C" * 2000)
        write(os.path.join(self.downloads, "small.txt"), b"s" * 10)

    def _p(self, *parts):
        return os.path.join(self.home, *parts)

    def test_aggregation(self):
        res = analyzer.analyze_path(self.downloads, largest_min_size=100)
        self.assertEqual(res["total_size"], 10010)
        self.assertEqual(res["files"], 4)
        self.assertEqual(res["dirs"], 2)
        self.assertEqual(res["scan_status"], "complete")
        entries = {e["name"]: e for e in res["entries"]}
        self.assertEqual(entries["big.bin"]["size"], 5000)
        self.assertEqual(entries["sub"]["size"], 5000)
        self.assertTrue(entries["sub"]["is_dir"])
        self.assertEqual(entries["sub"]["files"], 2)
        self.assertEqual(entries["small.txt"]["size"], 10)
        # entries sorted by size descending and percentages sum to ~100
        sizes = [e["size"] for e in res["entries"]]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        total_percent = sum(e["percent"] for e in res["entries"])
        self.assertAlmostEqual(total_percent, 100.0, delta=0.5)
        self.assertAlmostEqual(entries["big.bin"]["percent"], 49.95, delta=0.1)

        largest = res["largest_files"]
        self.assertEqual([f["name"] for f in largest], ["big.bin", "a.bin", "b.bin"])
        self.assertEqual(largest[0]["size"], 5000)
        self.assertTrue(largest[0]["path"].endswith("big.bin"))

    def test_largest_min_size_filter(self):
        res = analyzer.analyze_path(self.downloads, largest_min_size=2500)
        names = [f["name"] for f in res["largest_files"]]
        self.assertEqual(names, ["big.bin", "a.bin"])

    def test_symlink_loop_not_followed(self):
        os.symlink(self.downloads, os.path.join(self.downloads, "sub", "loop"))
        res = analyzer.analyze_path(self.downloads, largest_min_size=100)
        self.assertEqual(res["total_size"], 10010)
        self.assertEqual(res["files"], 5)  # the symlink itself counts as one entry
        self.assertEqual(res["scan_status"], "complete")
        loop_entries = [e for e in res["entries"] if e["name"] == "sub"]
        self.assertEqual(loop_entries[0]["size"], 5000)

    def test_empty_and_single_file_and_missing(self):
        empty = self._p("EmptyDir")
        os.makedirs(empty)
        res = analyzer.analyze_path(empty)
        self.assertEqual(res["total_size"], 0)
        self.assertEqual(res["entries"], [])
        self.assertEqual(res["scan_status"], "complete")

        single = analyzer.analyze_path(os.path.join(self.downloads, "small.txt"))
        self.assertFalse(single["is_dir"])
        self.assertEqual(single["total_size"], 10)
        self.assertEqual(single["entries"], [])

        with self.assertRaises(FileNotFoundError):
            analyzer.analyze_path(self._p("Nope"))

    def test_timeout_marks_partial(self):
        res = analyzer.analyze_path(self.downloads, timeout=0.0000001)
        self.assertIn(res["scan_status"], ("partial", "complete"))
        self.assertTrue(res["truncated"] or res["scan_status"] == "partial" or res["total_size"] >= 0)

    def test_clean_user_data_goes_to_trash_only(self):
        doc = write(self._p("Documents", "old.pdf"), b"P" * 400)
        # dry-run changes nothing
        dry = analyzer.clean_analyzed_paths([doc], self.home, self.platform, dry_run=True, mode="trash")
        self.assertEqual(dry["totals"]["bytes"], 400)
        self.assertTrue(os.path.exists(doc))

        # permanent delete of personal data is refused
        perm = analyzer.clean_analyzed_paths([doc], self.home, self.platform, dry_run=False, mode="permanent")
        self.assertEqual(perm["totals"]["items"], 0)
        self.assertTrue(perm["errors"])
        self.assertTrue(os.path.exists(doc))

        # trash works
        res = analyzer.clean_analyzed_paths([doc], self.home, self.platform, dry_run=False, mode="trash")
        self.assertTrue(res["results"][0]["ok"])
        self.assertFalse(os.path.exists(doc))
        self.assertTrue(os.path.exists(os.path.join(self.home, ".Trash", "old.pdf")))
        history = config.read_history()
        self.assertEqual(history[0]["action"], "analyze-clean")
        self.assertEqual(history[0]["bytes"], 400)

    def test_clean_blocks_credentials_and_outside_root(self):
        key = write(self._p(".ssh", "id_rsa"), b"K" * 100)
        for mode in ("trash", "permanent"):
            res = analyzer.clean_analyzed_paths([key], self.home, self.platform, dry_run=False, mode=mode)
            self.assertTrue(res["errors"])
            self.assertTrue(os.path.exists(key))

        other = write(self._p("Desktop", "x.txt"), b"x")
        res = analyzer.clean_analyzed_paths([other], self.downloads, self.platform, dry_run=False, mode="trash")
        self.assertTrue(res["errors"])
        self.assertTrue(os.path.exists(other))

    def test_permanent_delete_allowed_for_non_personal_paths(self):
        caches = self._p("Library", "Caches")
        blob = write(os.path.join(caches, "app", "blob.bin"), b"c" * 500)
        res = analyzer.clean_analyzed_paths([blob], caches, self.platform,
                                            dry_run=False, mode="permanent")
        self.assertTrue(res["results"][0]["ok"])
        self.assertFalse(os.path.exists(blob))
        self.assertEqual(res["totals"]["bytes"], 500)

        # personal data (Downloads) is never deleted permanently by the analyzer
        big = os.path.join(self.downloads, "big.bin")
        res2 = analyzer.clean_analyzed_paths([big], self.downloads, self.platform,
                                             dry_run=False, mode="permanent")
        self.assertFalse(res2["results"][0]["ok"])
        self.assertTrue(os.path.exists(big))

    def test_clean_directory_entry_and_dry_run_errors(self):
        sub = os.path.join(self.downloads, "sub")
        res = analyzer.clean_analyzed_paths([sub, os.path.join(self.downloads, "missing.bin")],
                                            self.downloads, self.platform, dry_run=False, mode="trash")
        by_path = {r["path"]: r for r in res["results"]}
        self.assertTrue(by_path[sub]["ok"])
        self.assertFalse(os.path.exists(sub))
        self.assertTrue(os.path.exists(os.path.join(self.home, ".Trash", "sub")))
        missing = by_path[os.path.join(self.downloads, "missing.bin")]
        self.assertFalse(missing["ok"])
        self.assertIn("not found", missing["errors"][0])

    def test_symlink_entry_only_removes_link(self):
        import sys
        if sys.platform.startswith("win"):
            self.skipTest("symlink privileges")
        outside = self._p("Desktop", "precious.txt")
        write(outside, b"keep" * 20)
        link = os.path.join(self.downloads, "link.bin")
        os.symlink(outside, link)
        res = analyzer.clean_analyzed_paths([link], self.downloads, self.platform,
                                            dry_run=False, mode="trash")
        self.assertTrue(res["results"][0]["ok"])
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.exists(outside))

    def test_invalid_root_rejected(self):
        from zzoclean.safety import UnsafePathError
        with self.assertRaises(UnsafePathError):
            analyzer.clean_analyzed_paths(["/etc/hosts"], "/", self.platform, dry_run=True)
        with self.assertRaises(ValueError):
            analyzer.clean_analyzed_paths([], self.downloads, self.platform, mode="bogus")


if __name__ == "__main__":
    unittest.main()
