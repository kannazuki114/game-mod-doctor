import json
import tempfile
import unittest
from pathlib import Path

from models import Changes
from recovery import apply, fingerprint, history, restore, snapshot


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root, self.state = base / "游戏", base / "state"
        self.src, self.dst = self.root / "Mod", self.root / ".Mod"
        self.src.mkdir(parents=True)
        (self.src / "file").write_bytes(b"content")
        self.config = self.root / "order.txt"
        self.config.write_bytes(b"original\r\n")
        self.patch = self.root / "patch" / "nested" / "new"
        self.changes = Changes({self.config: b"changed", self.patch: b"new"}, [(self.src, self.dst)])

    def run_apply(self, verify=lambda: None):
        return apply(self.state, "demo", self.changes, snapshot(self.changes), [self.root], verify)

    def check_original(self):
        self.assertEqual(self.config.read_bytes(), b"original\r\n")
        self.assertTrue(self.src.is_dir())
        self.assertFalse(self.dst.exists())
        self.assertFalse(self.patch.exists())

    def test_restore_and_preserve_unowned_file(self):
        txn = self.run_apply()
        self.assertEqual(self.config.read_bytes(), b"changed")
        self.assertTrue(self.dst.is_dir())
        other = self.patch.parent / "other"
        other.write_text("mine")
        restore(self.state, txn, [self.root])
        self.check_original()
        self.assertEqual(other.read_text(), "mine")
        self.config.write_bytes(b"later")
        restore(self.state, txn, [self.root])
        self.assertEqual(self.config.read_bytes(), b"later")
        self.assertEqual(history(self.state, "demo")[0]["status"], "restored")
        self.assertFalse(history(self.state, "other"))

    def test_stale_input(self):
        expected = snapshot(self.changes)
        (self.src / "file").write_bytes(b"new content")
        with self.assertRaises((RuntimeError, ValueError)):
            apply(self.state, "demo", self.changes, expected, [self.root], lambda: None)
        self.check_original()

    def test_verify_rollback(self):
        def fail():
            self.assertTrue(self.dst.is_dir())
            self.assertEqual(self.patch.read_bytes(), b"new")
            raise ValueError("bad verification")

        with self.assertRaisesRegex(ValueError, "bad verification"):
            self.run_apply(fail)
        self.check_original()
        self.assertFalse(self.patch.parents[1].exists())
        self.assertEqual(history(self.state, "demo")[0]["status"], "rolled_back")

    def test_interruption_and_partial_restore(self):
        def crash():
            raise SystemExit()

        with self.assertRaises(SystemExit):
            self.run_apply(crash)
        row = history(self.state, "demo")[0]
        self.assertEqual(row["status"], "prepared")
        self.patch.unlink()
        restore(self.state, row["id"], [self.root])
        self.check_original()

    def test_undo_conflict_is_preflighted(self):
        txn = self.run_apply()
        (self.dst / "file").write_bytes(b"user edit")
        with self.assertRaises((RuntimeError, ValueError)):
            restore(self.state, txn, [self.root])
        self.assertEqual(self.config.read_bytes(), b"changed")
        self.assertTrue(self.patch.exists())

    def test_lock_reentrancy(self):
        def nested():
            with self.assertRaises((RuntimeError, OSError)):
                restore(self.state, history(self.state, "demo")[0]["id"], [self.root])

        self.run_apply(nested)

    def test_outside_and_invalid_paths(self):
        for path in (self.root.parent / "other", self.root / ".." / "other", self.root):
            self.changes = Changes({path: b"no"})
            with self.assertRaises((ValueError, OSError)):
                self.run_apply()
        with self.assertRaises(ValueError):
            restore(self.state, "../other", [self.root])

    def test_journal_cannot_expand_roots(self):
        txn = self.run_apply()
        journal = self.state / "backups" / txn / "journal.json"
        data = json.loads(journal.read_bytes())
        outside = self.root.parent / "outside"
        outside.mkdir()
        data["created_dirs"].append(str(outside))
        journal.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            restore(self.state, txn, [self.root])
        self.assertTrue(outside.exists())
        self.assertTrue(self.dst.exists())

    def test_links(self):
        link = self.src / "link"
        try:
            link.symlink_to(self.config)
        except OSError:
            # Windows may lack SeCreateSymbolicLinkPrivilege. Exercise the other alias guard.
            link.hardlink_to(self.config)
        with self.assertRaises(ValueError):
            fingerprint(self.src)
