"""Darkest Dungeon 1. Never infer a save's active mods from downloads."""

from xml.etree import ElementTree as ET

from diagnostics import asset_overlaps
from discovery import steam_path
from models import Mod, Report


def scan(ctx):
    r = Report(ctx)
    for directory, source in [(ctx.root / "mods", "local"), (ctx.workshop, "workshop")]:
        if not directory:
            continue
        for manifest in sorted(directory.glob("*/project.xml")):
            try:
                project = ET.parse(manifest).getroot()
                key = project.findtext("PublishedFileId", "").strip()
                if not key or key == "0":
                    key = manifest.parent.name
                name = project.findtext("Title") or key
                version = ".".join(
                    project.findtext("Version" + part, "0") for part in ("Major", "Minor")
                )
                r.mods.append(
                    Mod(
                        key,
                        name,
                        manifest.parent,
                        version,
                        source=source,
                        metadata={"target_build": project.findtext("TargetBuild", "")},
                    )
                )
            except (OSError, ET.ParseError, ValueError) as exc:
                r.issue("manifest", str(exc), manifest)
    r.logs = [f for f in [ctx.root / "app.log", ctx.root / "app.log.bak"] if f.is_file()]
    roots = [ctx.user] if ctx.user else list((steam_path() / "userdata").glob("*/262060/remote"))
    profiles = [p for d in roots for p in d.glob("profile_*/persist.game.json")]
    r.notes.append(
        f"发现 {len(profiles)} 个档案。启用状态与顺序随存档变化，须核对游戏内列表。"
        "二进制存档只读，同名资源仅供核查。"
    )
    asset_overlaps(r)
    return r
