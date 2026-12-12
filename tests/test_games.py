import json
import tempfile
import unittest
from pathlib import Path

from adapters import darkest, elin, kenshi, sts2
from models import Context


class GameAdapters(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "game"
        self.ws = self.base / "workshop"
        self.user = self.base / "user"
        for folder in self.root, self.ws, self.user:
            folder.mkdir()

    def put(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, dict):
            data = json.dumps(data)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        return path

    def context(self, game, profile=""):
        return Context(game, self.root, self.ws, self.user, profile)

    def test_kenshi_order_and_disable(self):
        cfg = self.put(self.root / "data/mods.cfg", b"\xef\xbb\xbfA.mod\r\n")
        self.put(self.root / "mods/A/A.mod", "")
        self.put(self.ws / "12/B.mod", "")
        r = kenshi.scan(self.context("kenshi"))
        self.assertEqual(r.active, ["A.mod"])
        self.assertTrue(r.writable)
        self.assertEqual(
            kenshi.plan(r, ["B.mod", "A.mod"]).files[cfg], b"\xef\xbb\xbfB.mod\r\nA.mod\r\n"
        )
        self.assertEqual(kenshi.plan(r, []).files[cfg], b"\xef\xbb\xbf")
        self.assertEqual(cfg.read_bytes(), b"\xef\xbb\xbfA.mod\r\n")

    def test_kenshi_ambiguous(self):
        self.put(self.root / "data/mods.cfg", "A.mod\nmissing.mod\n")
        self.put(self.root / "mods/A/A.mod", "")
        self.put(self.ws / "12/a.mod", "")
        r = kenshi.scan(self.context("kenshi"))
        self.assertFalse(r.writable)
        self.assertTrue(r.issues)

    def setup_sts(self, profile="11"):
        self.put(self.ws / "1/A.json", {"id": "A", "version": "1"})
        self.put(self.ws / "2/B.json", {"id": "B", "dependencies": [{"id": "A", "min_version": "2"}]})
        return self.put(
            self.user / "steam" / profile / "settings.save",
            {
                "volume": 1,
                "mod_settings": {
                    "mods_enabled": True,
                    "other": 3,
                    "mod_list": [
                        {"id": "A", "source": "steam_workshop", "is_enabled": True, "extra": 1},
                        {"id": "B", "source": "steam_workshop", "is_enabled": False},
                    ],
                },
            },
        )

    def test_sts_preserve(self):
        cfg = self.setup_sts()
        self.put(self.user / "active_mods.json", {"mods": ["B"]})
        r = sts2.scan(self.context("sts2"))
        self.assertEqual(r.active, ["A"])
        self.assertEqual(next(m for m in r.mods if m.id == "B").minimum, {"A": "2"})
        data = json.loads(sts2.plan(r, ["B", "A"]).files[cfg])
        self.assertEqual(data["volume"], 1)
        self.assertEqual(data["mod_settings"]["other"], 3)
        rows = data["mod_settings"]["mod_list"]
        self.assertEqual([row["id"] for row in rows], ["B", "A"])
        self.assertTrue(rows[0]["is_enabled"])
        self.assertEqual(rows[1]["extra"], 1)
        self.assertFalse(json.loads(cfg.read_bytes())["mod_settings"]["mod_list"][1]["is_enabled"])
        with self.assertRaises(ValueError):
            sts2.plan(r, ["unknown"])

    def test_sts_profiles_and_global_switch(self):
        self.setup_sts()
        cfg = self.setup_sts("22")
        self.assertFalse(sts2.scan(self.context("sts2")).writable)
        self.assertFalse(sts2.scan(self.context("sts2", "../11")).writable)
        data = json.loads(cfg.read_bytes())
        data["mod_settings"]["mods_enabled"] = False
        self.put(cfg, data)
        r = sts2.scan(self.context("sts2", "22"))
        self.assertEqual(r.active, [])
        self.assertTrue(json.loads(sts2.plan(r, ["A"]).files[cfg])["mod_settings"]["mods_enabled"])

    def test_nested_workshop_and_log(self):
        self.setup_sts()
        self.put(self.ws / "53142/Folder/Nested.json", {"id": "Nested"})
        r = sts2.scan(self.context("sts2"))
        mod = next(m for m in r.mods if m.id == "Nested")
        self.assertEqual(mod.metadata["workshop_id"], "53142")

    def test_sts_broken_config_and_duplicate(self):
        cfg = self.setup_sts()
        self.put(self.ws / "3/A.json", {"id": "A"})
        self.assertFalse(sts2.scan(self.context("sts2")).writable)
        self.put(cfg, "{")
        self.assertFalse(sts2.scan(self.context("sts2")).writable)

    def test_darkest_overlap_binary(self):
        for i in ("1", "2"):
            self.put(self.ws / i / "project.xml", f"<project><Title>{i}</Title></project>")
            self.put(self.ws / i / "heroes/x.info.darkest", i)
        self.put(self.user / "profile_0/persist.game.json", b"\x00\xff")
        self.put(self.root / "app.log", "")
        r = darkest.scan(self.context("darkest"))
        self.assertFalse(r.writable)
        self.assertEqual(len(r.mods), 2)
        self.assertEqual(r.active, [])
        self.assertTrue(any("x.info.darkest" in str(issue) for issue in r.issues))
        self.assertIn(self.root / "app.log", r.logs)

    def test_elin_priority(self):
        self.put(
            self.ws / "42/package.xml",
            "<Meta><title>Name</title><id>mod</id><loadPriority>100</loadPriority></Meta>",
        )
        self.put(self.root / "loadorder.txt", f"{self.ws / '42'},1\n")
        self.put(self.user / "Player.log", "")
        self.put(self.root / "BepInEx/LogOutput.log", "")
        r = elin.scan(self.context("elin"))
        self.assertFalse(r.writable)
        self.assertEqual(r.mods[0].metadata["loadPriority"], 100)
        self.assertEqual(r.active, ["mod"])
        self.assertEqual(len(r.logs), 2)
