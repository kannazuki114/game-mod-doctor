import json
import tempfile
import unittest
from pathlib import Path

from adapters import generic
from diagnostics import diagnose
from discovery import discover, resolve
from load_order import arrange, isolation
from logs import analyze
from models import Context, Mod, Report


class CoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ctx = Context("generic", self.root)
        self.r = Report(self.ctx)

    def mod(self, key, **kw):
        self.r.mods.append(Mod(key, key, self.root / key, **kw))
        self.r.active.append(key)

    def test_missing_disabled_duplicate_and_minimum(self):
        self.mod("A", requires=["absent", "B", "C"], minimum={"C": "2.0"})
        self.mod("C", version="1.9")
        self.r.mods.extend(
            [
                Mod("B", "B", self.root / "b", active=False),
                Mod("D", "D", self.root / "d"),
                Mod("D", "dup", self.root / "d2"),
            ]
        )
        diagnose(self.r)
        self.assertTrue(
            {"missing", "disabled", "duplicate", "version"} <= {i["code"] for i in self.r.issues}
        )

    def test_order_and_cycle(self):
        self.mod("A", after=["C"])
        self.mod("B")
        self.mod("C")
        self.assertEqual(arrange(self.r, self.r.active), ["B", "C", "A"])
        self.r.mods[-1].after.append("A")
        with self.assertRaisesRegex(ValueError, "A.*C|C.*A"):
            arrange(self.r, self.r.active)

    def test_isolation_keeps_dependencies(self):
        self.mod("framework")
        self.mod("A", requires=["framework"])
        self.mod("B", requires=["framework"])
        rounds = isolation(self.r, ["framework"])
        self.assertEqual(len(rounds), 2)
        self.assertTrue(all("framework" in x for x in rounds))
        self.assertEqual(set(rounds[0] + rounds[1]), set(self.r.active))

    def test_unknown_and_dependent_not_dropped(self):
        self.mod("A", requires=["B"])
        self.mod("B")
        with self.assertRaises(ValueError):
            arrange(self.r, ["A"])
        with self.assertRaises(ValueError):
            arrange(self.r, ["A", "unknown"])

    def test_log_dedupe_and_compare(self):
        old, new = self.root / "old.log", self.root / "Player.log"
        old.write_text("Error: inherited problem\n")
        new.write_text(
            "Error: inherited problem\n[Error: Quartz] MissingMethodException: start\n  at Quartz.Foo()\n[Error: Quartz] MissingMethodException: start\n"
        )
        self.mod("Quartz")
        result = analyze(new, self.r.mods, old)
        self.assertEqual(result["new_count"], 1)
        self.assertEqual(result["events"][1]["count"], 2)
        self.assertIn("Quartz", result["events"][1]["candidates"])

    def test_multiple_libraries(self):
        root, lib = self.root / "Steam", self.root / "游戏目录"
        (root / "steamapps").mkdir(parents=True)
        (root / "steamapps/libraryfolders.vdf").write_text(
            '"path" "' + lib.as_posix() + '"', encoding="utf8"
        )
        (lib / "steamapps/common/Kenshi").mkdir(parents=True)
        (lib / "steamapps/appmanifest_233860.acf").write_text(
            '"appid" "233860" "name" "Kenshi" "installdir" "Kenshi"'
        )
        result = discover(root)
        self.assertEqual(resolve("剑士", result).root, lib / "steamapps/common/Kenshi")
        self.assertEqual(resolve("233860", result).game, "kenshi")

    def test_large_log_startup_and_tail(self):
        log = self.root / "godot.log"
        with log.open("w", encoding="utf8") as f:
            f.write("Loaded Mods: 1\nLoaded Mods: 47\nRegistered Mods: 60\nMod List:\n")
            f.write("  * Example (1.0) workshopId=12345\n  * Other workshopId=67890\n")
            f.write("[ModLaunchManager] deferred loading finished: 47 loaded.\n")
            f.write("info\n" * 650000)
            f.write("ERROR: test crash\n")
        output = analyze(log, [])
        self.assertEqual(output["loaded_counts"]["mods"], 47)
        self.assertEqual(output["loaded_counts"]["registered"], 60)
        self.assertEqual(output["workshop_ids"], ["12345", "67890"])
        self.assertEqual(output["events"][-1]["message"], "ERROR: test crash")

    def test_smapi_skips_and_secrets(self):
        log = self.root / "smapi.txt"
        log.write_text(
            "[00:47:20 ERROR SMAPI]  - A because you have multiple copies of this mod installed.\n"
            "[00:47:20 ERROR SMAPI]  - B because it requires mods which aren't installed.\n"
            "Error: Authorization: Bearer privateToken\n"
        )
        output = analyze(log, [])
        self.assertEqual(output["skipped_reasons"], {"duplicates": 1, "requirements": 1})
        self.assertNotIn("privateToken", str(output))

    def test_generic_readonly_and_invalid(self):
        a = self.root / "Mods/first"
        a.mkdir(parents=True)
        (a / "manifest.json").write_text(
            json.dumps({"id": "one", "name": "A", "dependencies": ["required"]})
        )
        b = self.root / "Mods/bad"
        b.mkdir()
        (b / "manifest.json").write_text("{")
        report = generic.scan(self.ctx)
        self.assertFalse(report.writable)
        self.assertIn("one", [m.id for m in report.mods])
        self.assertFalse(report.active)
        self.assertTrue(report.issues)

    def test_workshop_binary_package_and_nested_manifest(self):
        ws = self.root / "workshop"
        for folder in ("123/Data", "456/mods/nested"):
            (ws / folder).mkdir(parents=True)
        (ws / "123/package.bin").write_bytes(b"opaque")
        (ws / "456/mods/nested/mod.info").write_text("id=known\nname=Named")
        self.ctx.workshop = ws
        report = generic.scan(self.ctx)
        self.assertEqual(sorted(m.id for m in report.mods), ["123", "known"])
        self.assertTrue(all(m.active is None for m in report.mods))
        self.assertFalse(report.writable)
