import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doctor import execute


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.game = self.base / "game"
        self.state = self.base / "state"
        self.opts = ["--root", str(self.game), "--game", "kenshi", "--state", str(self.state)]
        for name in "ABC":
            folder = self.game / "mods" / name
            folder.mkdir(parents=True)
            (folder / (name + ".mod")).write_bytes(b"test")
        self.cfg = self.game / "data/mods.cfg"
        self.cfg.parent.mkdir()
        self.cfg.write_bytes(b"A.mod\nB.mod\n")
        busy = patch("doctor.check_processes")
        busy.start()
        self.addCleanup(busy.stop)

    def cmd(self, action, *args):
        return execute([action, *self.opts, *args])

    def test_no_mutation_without_digest(self):
        self.cmd("scan")
        plan = self.cmd("plan", "--enable", "C.mod")
        self.assertFalse(self.state.exists())
        self.assertEqual(plan["order"], ["A.mod", "B.mod", "C.mod"])
        with self.assertRaises(ValueError):
            self.cmd("apply", "--enable", "C.mod")
        with self.assertRaises(ValueError):
            self.cmd("apply", "--disable", "A.mod", "--confirm", plan["digest"])
        self.assertEqual(self.cfg.read_bytes(), b"A.mod\nB.mod\n")

    def test_apply_and_restore(self):
        actions = ["--before", "B.mod", "A.mod"]
        digest = self.cmd("plan", *actions)["digest"]
        row = self.cmd("apply", *actions, "--confirm", digest)
        self.assertEqual(self.cfg.read_bytes(), b"B.mod\nA.mod\n")
        self.assertEqual(self.cmd("history")["transactions"][0]["id"], row["transaction"])
        self.cmd("restore", "--transaction", row["transaction"])
        self.assertEqual(self.cfg.read_bytes(), b"A.mod\nB.mod\n")

    def test_stale_evidence(self):
        digest = self.cmd("plan", "--disable", "B.mod")["digest"]
        self.cfg.write_bytes(b"A.mod\nC.mod\nB.mod\n")
        with self.assertRaises(ValueError):
            self.cmd("apply", "--disable", "B.mod", "--confirm", digest)
        self.assertEqual(self.cfg.read_bytes(), b"A.mod\nC.mod\nB.mod\n")

    def test_rules_and_isolation(self):
        self.cmd("remember", "--before", "B.mod", "A.mod", "--source", "fixture verification")
        self.assertEqual(self.cmd("plan")["order"], ["B.mod", "A.mod"])
        self.assertEqual(len(self.cmd("bisect")["groups"]), 2)
        (self.game / "mods/B/B.mod").write_bytes(b"changed")
        self.assertEqual(self.cmd("plan")["order"], ["A.mod", "B.mod"])
        self.assertTrue(self.cmd("scan")["stale_rules"])

    def test_unknown_game(self):
        self.opts[3] = "another game"
        r = self.cmd("scan")
        self.assertEqual(r["game"], "generic")
        with self.assertRaises(ValueError):
            self.cmd("apply", "--confirm", "fake")

    def test_profile_reuse_and_record(self):
        self.opts[3] = "Custom Unknown Game"
        self.cmd("remember", "--source", "tested in a fixture")
        out = execute(["scan", "--game", self.opts[3], "--state", str(self.state)])
        self.assertEqual(out["root"], self.game)
        self.cmd("record", "--note", "startup failed")
        self.assertEqual(self.cmd("history")["records"][0]["note"], "startup failed")
