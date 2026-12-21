import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from naukri.storage import Conflict, LocalStore


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "private"
        self.local = LocalStore(self.root)

    def test_claim_replay_and_stale_writer(self):
        store = self.local
        key = "applications/1234.json"
        self.assertEqual(store.get(key), (b"", 0))
        with self.assertRaises(Conflict):
            store.put(key, b"stale", expected=12)
        version = store.put(key, b"pending", expected=0)
        self.assertGreater(version, 0)
        with self.assertRaises(Conflict):
            store.put(key, b"attempt-2", expected=0)
        self.assertEqual(store.get(key), (b"pending", version))
        new = store.put(key, b"confirmed", expected=version)
        self.assertGreater(new, version)
        with self.assertRaises(Conflict):
            store.put(key, b"overwritten", expected=version)
        self.assertEqual(store.get(key), (b"confirmed", new))
        # A new write must invalidate old owners even with identical bytes.
        next_version = store.put(key, b"confirmed")
        self.assertGreater(next_version, new)
        self.assertEqual(store.get(key), (b"confirmed", next_version))
        empty = store.put("empty", b"", expected=0)
        self.assertGreater(empty, 0)
        self.assertEqual(store.get("empty"), (b"", empty))

    def test_invalid_keys_and_versions(self):
        store = self.local
        for key in ("", "../outside", "a/../b", "/absolute", "dir//x", "C:/Windows",
                    "foo\\bar", "text:ads", ".", "aux", "foo/LPT1.txt", "a/b.", ".store.lock"):
            with self.subTest(store=type(store).__name__, key=key):
                with self.assertRaises(ValueError):
                    store.get(key)
                with self.assertRaises(ValueError):
                    store.put(key, b"bad")
        for bad in (-1, True, "1", 1.5):
            with self.assertRaises(ValueError):
                store.put("state", b"bad", expected=bad)
        with self.assertRaises(TypeError):
            store.put("state", "plaintext")

    def test_local_one_owner(self):
        key = "runs/2030-01-01.json"

        def attempt(expected):
            try:
                return LocalStore(self.root).put(key, b"claim", expected)
            except Conflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            for expected in (0, None):
                generation = self.local.get(key)[1] if expected is None else expected
                results = list(workers.map(attempt, [generation] * 2))
                self.assertEqual(results.count(None), 1)
                self.assertIn(self.local.get(key)[1], results)

    def test_local_private_files_and_atomic_failure(self):
        key = "auth/session.json"
        version = self.local.put(key, b"session")
        path = self.root / key
        self.assertEqual(path.read_bytes(), b"session")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        with patch("naukri.storage.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.local.put(key, b"another", expected=version)
        self.assertEqual(self.local.get(key), (b"session", version))
        self.assertEqual(list(path.parent.glob(".pending-*")), [])

    def test_local_symlink_escape(self):
        try:
            (self.root / "redirect").symlink_to(self.root.parent, target_is_directory=True)
        except (NotImplementedError, OSError):
            # Windows can prohibit creating a symlink. Simulate just the
            # redirected path resolution and keep the rest of the I/O real.
            resolve = patch.object(Path, "resolve", return_value=self.root.parent / "escaped")
            resolve.start()
            self.addCleanup(resolve.stop)
        with self.assertRaises(ValueError):
            self.local.put("redirect/escaped", b"data")
        with self.assertRaises(ValueError):
            self.local.get("redirect/escaped")
        self.assertFalse((self.root.parent / "escaped").exists())

    def test_local_clock_rollback(self):
        old = self.local.put("record", b"original")
        future = old + 10_000_000_000
        os.utime(self.root / "record", ns=(future, future))
        before = self.local.get("record")[1]
        after = self.local.put("record", b"new", expected=before)
        self.assertGreater(after, before)
        self.assertEqual(self.local.get("record"), (b"new", after))


if __name__ == "__main__":
    unittest.main()
