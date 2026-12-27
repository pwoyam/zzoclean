"""Tests for zzoClean's safety guardrails."""
import os
import tempfile
import unittest

from zzoclean.safety import SafetyPolicy, UnsafePathError


class PosixSafetyTests(unittest.TestCase):
    def setUp(self):
        self.policy = SafetyPolicy("darwin", home="/Users/pouya",
                                   whitelist=["/Users/pouya/Library/Caches/keep"])

    def assertDenied(self, path, **kw):
        with self.assertRaises(UnsafePathError, msg=path):
            self.policy.check_delete(path, **kw)

    def test_protected_system_and_user_paths(self):
        for path in [
            "/System/Library/CoreServices", "/Applications/Foo.app", "/Library/Frameworks",
            "/usr/bin/python3", "/etc/hosts", "/private/var/db", "/Volumes/Drive/x",
            "/Users/pouya/Documents/a.txt", "/Users/pouya/Desktop/a.txt",
            "/Users/pouya/Downloads/a.dmg", "/Users/pouya/Pictures/a.png",
            "/Users/pouya/Library/Keychains/login.keychain-db",
            "/Users/pouya/Library/Mail/mailbox", "/Users/pouya/Library/Messages/chat.db",
            "/Users/pouya/.ssh/id_rsa", "/Users/pouya/.aws/credentials",
            "/Users/pouya/.gnupg/private-keys-v1.d", "/Users/pouya/.config/app",
            "/Users/pouya/.password-store/site.gpg",
        ]:
            self.assertDenied(path, profile="cleaner")

    def test_roots_and_home_refused(self):
        for path in ["/", "/Users", "/Users/pouya", "/Users/pouya/Library",
                     "/Users/pouya/Library/Caches"]:
            self.assertDenied(path, profile="cleaner")

    def test_darwin_temp_dir_allowed_but_other_var_paths_blocked(self):
        if os.name == "nt":
            self.skipTest("macOS POSIX /var/folders paths are not used on a Windows host")
        # macOS puts per-user temp dirs (tempfile.gettempdir) under /var/folders
        self.policy.check_delete(
            "/var/folders/ab/xyz/T/home/Library/Caches/app/cache.bin",
            allowed_root="/var/folders/ab/xyz/T/home/Library/Caches", profile="cleaner")
        self.policy.check_delete(
            "/private/var/folders/ab/xyz/T/home/Library/Logs/app.log",
            allowed_root="/private/var/folders/ab/xyz/T/home/Library/Logs", profile="cleaner")
        # the /var/folders root itself and real system locations stay protected
        for path in ["/var/folders", "/var/folders2/x", "/var/db/x",
                     "/private/var/db/x", "/var/log/system.log", "/private/var/root/x"]:
            self.assertDenied(path, profile="cleaner")
        # contents of the temp root can be previewed, removing the root cannot
        self.policy.check_target_root("/var/folders", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root("/var/folders", "tree")

    def test_allows_cache_children_and_trash(self):
        ok = self.policy.check_delete(
            "/Users/pouya/Library/Caches/com.example.app/cache.db",
            allowed_root="/Users/pouya/Library/Caches", profile="cleaner")
        self.assertTrue(ok.endswith("cache.db"))
        self.policy.check_delete("/Users/pouya/.Trash/file.txt",
                                 allowed_root="/Users/pouya/.Trash", profile="cleaner")
        self.policy.check_delete("/Users/pouya/Library/Logs/app.log",
                                 allowed_root="/Users/pouya/Library/Logs", profile="cleaner")

    def test_target_roots(self):
        # contents of protected root are allowed; removing the root itself is not
        self.policy.check_target_root("/Users/pouya/Library/Caches", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root("/Users/pouya/Library/Caches", "tree")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root("/Users/pouya/Documents", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root("/Users/pouya/Library", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root("/", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root("relative/path", "contents")

    def test_relative_and_traversal_paths(self):
        self.assertDenied("relative/path", profile="cleaner")
        self.assertDenied("/Users/pouya/Library/Caches/../../Documents/x",
                          allowed_root="/Users/pouya/Library/Caches", profile="cleaner")

    def test_allowed_root_boundary(self):
        self.assertDenied("/Users/pouya/Library/Logs/app.log",
                          allowed_root="/Users/pouya/Library/Caches", profile="cleaner")
        self.assertDenied("/Users/pouya/Library/Caches",
                          allowed_root="/Users/pouya/Library/Caches", profile="cleaner")
        # prefix trap: Caches2 must not count as inside Caches
        self.assertDenied("/Users/pouya/Library/Caches2/x",
                          allowed_root="/Users/pouya/Library/Caches", profile="cleaner")

    def test_whitelist(self):
        self.assertDenied("/Users/pouya/Library/Caches/keep",
                          allowed_root="/Users/pouya/Library/Caches")
        self.assertDenied("/Users/pouya/Library/Caches/keep/sub/file",
                          allowed_root="/Users/pouya/Library/Caches")
        # deleting an ancestor of a whitelisted path is refused too
        self.assertDenied("/Users/pouya/Library/Caches/keep", profile="cleaner", allowed_root=None)
        self.policy.check_delete("/Users/pouya/Library/Caches/other/file",
                                 allowed_root="/Users/pouya/Library/Caches", profile="cleaner")

    def test_analyzer_profile_user_data_only_in_trash(self):
        self.policy.check_delete("/Users/pouya/Documents/report.pdf",
                                 allowed_root="/Users/pouya/Documents",
                                 profile="analyzer", mode="trash")
        with self.assertRaises(UnsafePathError):
            self.policy.check_delete("/Users/pouya/Documents/report.pdf",
                                     allowed_root="/Users/pouya/Documents",
                                     profile="analyzer", mode="permanent")
        for cred in ["/Users/pouya/.ssh/id_rsa", "/Users/pouya/Library/Keychains/a",
                     "/System/Library/x", "/Applications/Foo.app"]:
            with self.assertRaises(UnsafePathError, msg=cred):
                self.policy.check_delete(cred, profile="analyzer", mode="trash")

    def test_analyzer_outside_root_blocked(self):
        with self.assertRaises(UnsafePathError):
            self.policy.check_delete("/Users/pouya/Desktop/x",
                                     allowed_root="/Users/pouya/Documents", profile="analyzer")

    def test_app_and_leftover_checks(self):
        ok = self.policy.check_app_path("/Applications/Foo.app", ["/Applications"])
        self.assertTrue(ok)
        with self.assertRaises(UnsafePathError):
            self.policy.check_app_path("/Users/pouya/Documents/Foo.app", ["/Applications"])
        with self.assertRaises(UnsafePathError):
            self.policy.check_app_path("/Applications", ["/Applications"])
        lib_roots = ["/Users/pouya/Library/Caches", "/Users/pouya/Library/Preferences"]
        self.policy.check_leftover_path("/Users/pouya/Library/Caches/com.foo.bar", lib_roots)
        with self.assertRaises(UnsafePathError):
            self.policy.check_leftover_path("/Users/pouya/Documents/Foo", lib_roots)
        with self.assertRaises(UnsafePathError):
            self.policy.check_leftover_path("/Users/pouya/Library/Keychains/x",
                                            lib_roots + ["/Users/pouya/Library/Keychains"])
        with self.assertRaises(UnsafePathError):
            self.policy.check_leftover_path("/Library/Preferences/com.foo.plist", lib_roots)


class WindowsSafetyTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "LOCALAPPDATA": r"C:\Users\Pouya\AppData\Local",
            "APPDATA": r"C:\Users\Pouya\AppData\Roaming",
            "PROGRAMDATA": r"C:\ProgramData",
            "PROGRAMFILES": r"C:\Program Files",
            "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
            "WINDIR": r"C:\Windows",
            "SYSTEMDRIVE": "C:",
            "TEMP": r"C:\Users\Pouya\AppData\Local\Temp",
        }
        self.policy = SafetyPolicy("win32", home=r"C:\Users\Pouya", env=self.env)

    def test_windows_protected_paths(self):
        for path in [
            r"C:\Windows\System32\drivers\etc\hosts", r"C:\Windows",
            r"C:\Program Files\App\a.exe", r"C:\Program Files (x86)\App\a.exe",
            r"C:\ProgramData\Microsoft\Windows\Start Menu", r"C:\Users\Pouya\Documents\a.docx",
            r"C:\Users\Pouya\Desktop\a.txt", r"C:\Users\Pouya\Downloads\a.exe",
            r"C:\Users\Pouya\.ssh\id_rsa",
            r"C:\Users\Pouya\AppData\Roaming\Microsoft\Credentials\cred",
            "C:\\", "C:", r"C:\Users\Pouya", r"C:\Users\Pouya\AppData\Local\Temp",
            r"C:\Users\Pouya\AppData\Local", r"C:\Users\Pouya\AppData",
        ]:
            with self.assertRaises(UnsafePathError, msg=path):
                self.policy.check_delete(path, profile="cleaner")

    def test_windows_allows_temp_and_recycle_children(self):
        self.policy.check_delete(r"C:\Users\Pouya\AppData\Local\Temp\abc.tmp",
                                 allowed_root=r"C:\Users\Pouya\AppData\Local\Temp",
                                 profile="cleaner")
        self.policy.check_delete(r"C:\$Recycle.Bin\S-1-5-21-123\file.txt",
                                 allowed_root=r"C:\$Recycle.Bin", profile="cleaner")
        self.policy.check_delete(r"C:\Users\Pouya\AppData\Local\Google\Chrome\User Data\Default\Cache\f_1",
                                 allowed_root=r"C:\Users\Pouya\AppData\Local\Google\Chrome\User Data\Default\Cache",
                                 profile="cleaner")
        # case-insensitive containment
        self.assertTrue(self.policy.is_within(r"c:\users\pouya\appdata\local\temp\x",
                                               r"C:\Users\Pouya\AppData\Local\Temp"))

    def test_windows_target_roots(self):
        self.policy.check_target_root(r"C:\Users\Pouya\AppData\Local\Temp", "contents")
        self.policy.check_target_root(r"C:\$Recycle.Bin", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root(r"C:\Users\Pouya\AppData\Local\Temp", "tree")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root(r"C:\Windows", "contents")
        with self.assertRaises(UnsafePathError):
            self.policy.check_target_root(r"C:\Users\Pouya\AppData\Local", "contents")

    def test_reserved_names_and_relative(self):
        with self.assertRaises(UnsafePathError):
            self.policy.check_delete(r"C:\Users\Pouya\AppData\Local\Temp\CON", profile="cleaner")
        with self.assertRaises(UnsafePathError):
            self.policy.check_delete(r"AppData\Local\Temp\x", profile="cleaner")


class SymlinkSafetyTests(unittest.TestCase):
    def test_symlink_escape_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            root = os.path.join(home, "Library", "Caches")
            outside = os.path.join(tmp, "outside")
            os.makedirs(root)
            os.makedirs(outside)
            secret = os.path.join(outside, "secret.txt")
            with open(secret, "w") as fh:
                fh.write("do not touch")
            link = os.path.join(root, "evil")
            os.symlink(outside, link)

            policy = SafetyPolicy("darwin", home=home)
            # deleting the symlink entry itself is fine (only the link is removed)
            policy.check_delete(link, allowed_root=root, profile="cleaner")
            # but walking through the link is not
            with self.assertRaises(UnsafePathError):
                policy.check_delete(os.path.join(link, "secret.txt"),
                                    allowed_root=root, profile="cleaner")
            self.assertFalse(policy._realpath_inside(os.path.join(link, "secret.txt"), root))

    def test_real_within_allows_normal_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            root = os.path.join(home, "Library", "Caches")
            os.makedirs(os.path.join(root, "app"))
            child = os.path.join(root, "app", "cache.bin")
            with open(child, "wb") as fh:
                fh.write(b"x")
            policy = SafetyPolicy("darwin", home=home)
            policy.check_delete(child, allowed_root=root, profile="cleaner")


if __name__ == "__main__":
    unittest.main()
