"""Elin stores user order separately from the manifest's initial priority."""

from pathlib import Path
from xml.etree import ElementTree as ET

from models import Mod, Report


def scan(ctx):
    r = Report(ctx)
    user = ctx.user or Path.home() / "AppData/LocalLow/Lafrontier/Elin"
    r.logs = [
        p
        for p in (user / "Player.log", user / "Player-prev.log", ctx.root / "BepInEx/LogOutput.log")
        if p.is_file()
    ]
    lookup = {}
    for base, source in [(ctx.root / "Package", "local"), (ctx.workshop, "workshop")]:
        if not base:
            continue
        for file in sorted(base.glob("*/package.xml")):
            try:
                root = ET.parse(file).getroot()
                key = (root.findtext("id") or file.parent.name).strip()
                priority = int(root.findtext("loadPriority") or "0")
                mod = Mod(
                    key,
                    root.findtext("title") or key,
                    file.parent,
                    root.findtext("version") or "",
                    source=source,
                    metadata={"loadPriority": priority, "builtin": root.findtext("builtin", "false")},
                )
                lookup[file.parent.resolve()] = mod
                r.mods.append(mod)
            except (OSError, ValueError, ET.ParseError) as exc:
                r.issue("manifest", str(exc), file)
    r.config = ctx.root / "loadorder.txt"
    try:
        for row in r.config.read_text("utf-8-sig").splitlines():
            if not row.strip():
                continue
            location, _, flag = row.rpartition(",")
            mod = lookup.get((ctx.root / location.strip()).resolve())
            if not mod or flag.strip() not in {"0", "1"} or mod.active is not None:
                r.issue("unknown_entry", row[:160], r.config)
                continue
            mod.active = flag.strip() == "1"
            if mod.active:
                r.active.append(mod.id)
    except OSError as exc:
        r.issue("config", str(exc), r.config)
    r.notes.append("loadPriority 是初始排序提示，实际顺序核对 loadorder.txt 和启动日志。")
    return r
