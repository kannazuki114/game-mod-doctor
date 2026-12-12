import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from adapters import barotrauma, stardew
from models import Context
from patches import plan_patch


class Fixtures(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ctx = Context("barotrauma", self.root, self.root / "downloads", self.root / "user")

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf8")
        return path

    def spec(self, texts):
        spec = {"name": "Test.Merge", "key": "apple"}
        for label, data in zip(("base", "left", "right"), texts, strict=True):
            spec[label] = str(self.put(label, data))
        spec["sha256"] = hashlib.sha256(Path(spec["base"]).read_bytes()).hexdigest()
        return spec

    def baro(self):
        self.put(
            "config_player.xml",
            '<config x="1"><contentpackages><corepackage path="Content/ContentPackages/Vanilla.xml"/><regularpackages><!--One--><package path="LocalMods/One/filelist.xml"/></regularpackages></contentpackages></config>',
        )
        self.put(
            "Content/ContentPackages/Vanilla.xml",
            '<contentpackage gameversion="1.13.5.0" corepackage="true"/>',
        )
        self.put(
            "LocalMods/One/filelist.xml",
            '<contentpackage name="One"><Dependency ids="123" order="Above" isoptional="true"/></contentpackage>',
        )
        for folder in ("user/WorkshopMods/Installed", "downloads"):
            self.put(
                folder + "/123/filelist.xml",
                '<contentpackage name="Two" steamworkshopid="123"><Dependency names="One" order="Below"/></contentpackage>',
            )
        return barotrauma.scan(self.ctx)

    def test_order(self):
        r = self.baro()
        self.assertEqual(len(r.mods), 2)
        mods = {m.id: m for m in r.mods}
        self.assertEqual(mods["local:One"].before, ["123"])
        self.assertEqual(mods["123"].after, ["local:One"])
        self.assertEqual(mods["123"].requires, ["local:One"])
        change = barotrauma.plan(r, ["local:One", "123"])
        r.config.write_bytes(change.files[r.config])
        self.assertIn("<!--One-->", r.config.read_text())
        self.assertIn('x="1"', r.config.read_text())
        self.assertEqual(barotrauma.scan(self.ctx).active, ["local:One", "123"])

    def test_item(self):
        r = self.baro()
        spec = self.spec(
            [
                f'<Items><Item identifier="apple" a="{a}" b="{b}"/></Items>'
                for a, b in [(1, 1), (2, 1), (1, 3)]
            ]
        )
        changes = plan_patch(r, spec)
        for path, data in changes.files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.assertEqual(barotrauma.scan(self.ctx).active, ["local:Test.Merge", "local:One"])
        self.assertTrue(any(b'a="2" b="3"' in data for data in changes.files.values()))

    def smapi(self):
        self.ctx.game = "stardew"
        self.put("Mods/CP/manifest.json", '{"UniqueID":"Pathoschild.ContentPatcher","Version":"2.7.2"}')
        self.put(
            "Mods/Group/.Pack/manifest.json",
            '{"UniqueID":"Other.Pack","ContentPackFor":{"UniqueID":"Pathoschild.ContentPatcher","MinimumVersion":"2.0.0"}}',
        )
        return stardew.scan(self.ctx)

    def test_moves(self):
        r = self.smapi()
        self.assertEqual(r.active, ["Pathoschild.ContentPatcher"])
        src, dst = stardew.plan(r, r.active + ["Other.Pack"]).moves[0]
        self.assertEqual(dst.name, "Pack")
        src.rename(dst)
        pack = next(m for m in stardew.scan(self.ctx).mods if m.id == "Other.Pack")
        self.assertTrue(pack.active)
        self.assertEqual(pack.minimum["Pathoschild.ContentPatcher"], "2.0.0")
        self.put("Mods/Group/Pack/child/manifest.json", '{"UniqueID":"Nested"}')
        with self.assertRaises(ValueError):
            stardew.plan(stardew.scan(self.ctx), r.active)

    def test_fields(self):
        r = self.smapi()
        spec = self.spec(
            [json.dumps({"apple": {"a": a, "b": b, "c": 4}}) for a, b in [(1, 1), (2, 1), (1, 3)]]
        )
        spec["target"] = "Data/Objects"
        files = plan_patch(r, spec).files
        patch = json.loads(files[self.root / "Mods/Test.Merge/content.json"])
        self.assertEqual(patch["Changes"][0]["Fields"], {"apple": {"a": 2, "b": 3}})
        Path(spec["right"]).write_text('{"apple":{"a":9,"b":1,"c":4}}')
        with self.assertRaises(ValueError):
            plan_patch(r, spec)
        spec["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "sha256"):
            plan_patch(r, spec)
