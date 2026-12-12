"""End-to-end tests use synthetic installations only."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doctor import execute
from recovery import fingerprint


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "game"
        self.root.mkdir()
        self.state = self.base / "state"
        self.user = self.base / "user"
        self.args = [
            "--root",
            str(self.root),
            "--state",
            str(self.state),
            "--user",
            str(self.user),
            "--steam",
            str(self.base / "empty"),
        ]
        p = patch("doctor.check_processes")
        self.check = p.start()
        self.addCleanup(p.stop)

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(data, str):
            data = json.dumps(data)
        path.write_text(data, encoding="utf8")
        return path

    def cmd(self, game, action, *extra):
        return execute([action, "--game", game, *self.args, *extra])

    def change(self, game, *extra):
        plan = self.cmd(game, "plan", *extra)
        return self.cmd(game, "apply", *extra, "--confirm", plan["digest"])["transaction"]

    def spec(self, game):
        data = {"name": "Doctor.Test", "key": "apple", "target": "Data/Objects"}
        for role, a, b in [("base", 1, 1), ("left", 2, 1), ("right", 1, 3)]:
            record = (
                f'<Items><Item identifier="apple" a="{a}" b="{b}"/></Items>'
                if game == "barotrauma"
                else {"apple": {"a": a, "b": b}}
            )
            data[role] = str(self.write(role, record))
        data["sha256"] = hashlib.sha256(Path(data["base"]).read_bytes()).hexdigest()
        return str(self.write("spec.json", data))

    def test_barotrauma_patch_and_restore(self):
        cfg = self.write(
            "config_player.xml",
            "<Config><contentpackages><regularpackages/></contentpackages></Config>",
        )
        before = cfg.read_bytes()
        op = self.change("barotrauma", "--patch", self.spec("barotrauma"))
        self.assertEqual(self.cmd("barotrauma", "scan")["active"], ["local:Doctor.Test"])
        self.assertFalse(self.cmd("barotrauma", "scan")["stale_patches"])
        self.write("left", "<Items/>")
        self.assertEqual(self.cmd("barotrauma", "scan")["stale_patches"][0]["name"], "Doctor.Test")
        self.cmd("barotrauma", "restore", "--transaction", op)
        self.assertEqual(cfg.read_bytes(), before)
        self.assertFalse((self.root / "LocalMods/Doctor.Test").exists())
        self.assertFalse(self.cmd("barotrauma", "scan")["stale_patches"])

    def test_stardew_managed_export_and_unmanaged_install(self):
        self.write(
            "Mods/CP/manifest.json", {"UniqueID": "Pathoschild.ContentPatcher", "Version": "2.7.2"}
        )
        spec = self.spec("stardew")
        op = self.change("stardew", "--patch", spec)
        self.assertIn("Doctor.Test", self.cmd("stardew", "scan")["active"])
        self.cmd("stardew", "restore", "--transaction", op)
        self.assertFalse((self.root / "Mods/Doctor.Test").exists())
        self.write("Mods/vortex.deployment.json", {})
        with self.assertRaises(ValueError):
            self.cmd("stardew", "plan", "--patch", spec)
        output = self.cmd("stardew", "export-patch", "--patch", spec)
        self.assertFalse(output["deployed"])
        self.assertTrue((output["exported"] / "manifest.json").exists())
        self.assertFalse((self.root / "Mods/Doctor.Test").exists())

    def test_stardew_manifest_and_runtime(self):
        self.write(
            "Mods/CP/manifest.json", '{ "UniqueId":"A.Mod", // note\n"Name":"https://a.example", }'
        )
        log = self.user / "ErrorLogs/SMAPI-latest.txt"
        log.parent.mkdir(parents=True)
        log.write_text(
            "[13:17:15 INFO SMAPI] Loaded 1 mods:\n[13:17:16 INFO SMAPI] Loaded 3 content packs:\n"
        )
        out = self.cmd("stardew", "scan")
        self.assertEqual(out["active"], ["A.Mod"])
        self.assertEqual(out["log"]["loaded_counts"], {"mods": 1, "content packs": 3})
        op = self.change("stardew", "--disable", "A.Mod")
        self.assertTrue((self.root / "Mods/.CP").is_dir())
        self.cmd("stardew", "restore", "--transaction", op)
        self.assertTrue((self.root / "Mods/CP").is_dir())

    def test_sts2_dependency_and_rollback(self):
        self.write("mods/A/A.json", {"id": "A"})
        self.write("mods/B/B.json", {"id": "B", "dependencies": [{"id": "A"}]})
        cfg = self.user / "steam/123/settings.save"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(
            json.dumps(
                {
                    "other": 1,
                    "mod_settings": {
                        "mods_enabled": True,
                        "mod_list": [
                            {"id": m, "source": "local", "is_enabled": True} for m in ["B", "A"]
                        ],
                    },
                }
            )
        )
        before = cfg.read_bytes()
        with self.assertRaises(ValueError):
            self.cmd("sts2", "plan", "--disable", "A")
        op = self.change("sts2")
        self.assertEqual(self.cmd("sts2", "scan")["active"], ["A", "B"])
        self.cmd("sts2", "restore", "--transaction", op)
        self.assertEqual(cfg.read_bytes(), before)

    def test_busy_game(self):
        self.write("mods/B/B.mod", "data")
        cfg = self.write("data/mods.cfg", "B.mod\n")
        self.check.side_effect = RuntimeError("busy")
        with self.assertRaises(RuntimeError):
            self.change("kenshi", "--disable", "B.mod")
        self.assertTrue(cfg.read_bytes())
        self.assertFalse(self.state.exists())

    def test_no_auto_apply_when_original_changes_at_commit(self):
        self.write("mods/B/B.mod", "data")
        cfg = self.write("data/mods.cfg", "B.mod\n")
        self.check.side_effect = lambda _: self.write("mods/B/B.mod", "changed")
        with self.assertRaises((RuntimeError, ValueError)):
            self.change("kenshi", "--disable", "B.mod")
        self.assertEqual(cfg.read_text(), "B.mod\n")

    def test_template_does_not_claim_missing_requirement(self):
        self.write(
            "Mods/Framework/ContentPackTemplate/manifest.json",
            {"UniqueID": "YourName.Test", "Dependencies": [{"UniqueID": "YourName.Dummy"}]},
        )
        report = self.cmd("stardew", "scan")
        self.assertNotIn("missing", report["issue_counts"])
        self.assertIn("template", report["issue_counts"])

    def test_ambiguous_patch_ref(self):
        self.write(
            "config_player.xml",
            "<Config><contentpackages><regularpackages/></contentpackages></Config>",
        )
        spec = self.spec("barotrauma")
        for label in ("base", "left", "right"):
            p = self.root / label
            p.write_text(
                p.read_text().replace("identifier=", 'texture="%ModDir%/test.png" identifier=')
            )
        data = json.loads(Path(spec).read_bytes())
        data["sha256"] = hashlib.sha256((self.root / "base").read_bytes()).hexdigest()
        self.write("spec.json", data)
        with self.assertRaises(ValueError):
            self.cmd("barotrauma", "plan", "--patch", spec)

    def test_profile_scope_and_master_toggle(self):
        for account in ["111", "222"]:
            cfg = self.user / "steam" / account / "settings.save"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(
                json.dumps(
                    {
                        "mod_settings": {
                            "mods_enabled": False,
                            "mod_list": [
                                {"id": m, "source": "local", "is_enabled": True} for m in ["A", "B"]
                            ],
                        }
                    }
                )
            )
        for m in ["A", "B"]:
            self.write(f"mods/{m}/{m}.json", {"id": m})
        operation = ["--profile", "111", "--enable", "A"]
        plan = self.cmd("sts2", "plan", *operation)
        self.assertEqual(plan["unchecked"], ["B"])
        txn = self.change("sts2", *operation)
        self.assertFalse(self.cmd("sts2", "history", "--profile", "222")["transactions"])
        with self.assertRaises(ValueError):
            self.cmd("sts2", "restore", "--profile", "222", "--transaction", txn)
        with self.assertRaises(ValueError):
            self.cmd("sts2", "restore", "--transaction", txn)
        self.cmd("sts2", "restore", "--profile", "111", "--transaction", txn)

    def test_manager_takeover_and_state_location(self):
        self.write("Mods/Test/manifest.json", {"UniqueID": "A"})
        op = self.change("stardew", "--disable", "A")
        self.write("Mods/vortex.deployment.json", {})
        with self.assertRaises(ValueError):
            self.cmd("stardew", "restore", "--transaction", op)
        self.assertTrue((self.root / "Mods/.Test").exists())
        with self.assertRaises(ValueError):
            self.cmd("stardew", "scan", "--export", "--state", str(self.root / "Mods/Doctor"))
        self.assertFalse((self.root / "Mods/Doctor").exists())

    def test_same_game_different_install(self):
        self.write("mods/Test/Test.mod", "test")
        self.write("data/mods.cfg", "Test.mod")
        self.change("kenshi", "--disable", "Test.mod")
        other = self.base / "other"
        other.mkdir()
        self.assertFalse(self.cmd("kenshi", "history", "--root", str(other))["transactions"])

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_junction(self):
        link = self.base / "junction"
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "New-Item -ItemType Junction -Path $env:GMD_LINK -Target $env:GMD_ROOT | Out-Null",
            ],
            check=True,
            env={**os.environ, "GMD_LINK": str(link), "GMD_ROOT": str(self.root)},
        )
        self.assertTrue(link.is_junction())
        with self.assertRaises(ValueError):
            fingerprint(link / "file")
