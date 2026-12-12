"""Barotrauma regular packages in UI order, highest priority first."""

import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from models import Changes, Mod, Report


def attrs(node):
    return {k.lower(): v for k, v in node.attrib.items()}


def split(values):
    return [v.strip().casefold() for v in values.split(",") if v.strip()]


def dependencies(report, declarations):
    for mod, dep in declarations:
        ids, names = split(dep.get("ids", "")), split(dep.get("names", ""))
        matches = [
            m
            for m in report.mods
            if m.source != "download"
            and (m.id.casefold() in ids or set(names).intersection(m.metadata["names"]))
        ]
        enabled = [m for m in matches if m.active]
        options = enabled or matches
        if len(options) == 1:
            key = options[0].id
        elif enabled:
            report.issue("multiple-dependencies", str(dep), mod.path)
            continue
        elif dep.get("steamappids"):
            report.issue("check-dlc", str(dep), mod.path)
            continue
        else:
            key = "|".join(ids + names) or "unknown-dependency"
        if dep.get("isoptional", "false").lower() != "true":
            mod.requires.append(key)
        direction = dep.get("order", "").lower()
        if direction == "above":
            mod.before.append(key)
        elif direction == "below":
            mod.after.append(key)


def inspect_items(report, mod, package, seen):
    for entry in package.iter():
        if entry.tag.lower() != "item":
            continue
        ref = attrs(entry).get("file", "").replace("\\", "/")
        if not ref.lower().startswith("%moddir%/"):
            continue
        path = (mod.path / ref[9:]).resolve()
        if not path.is_relative_to(mod.path.resolve()) or path.suffix.lower() != ".xml":
            continue
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError) as exc:
            report.issue("item-xml", str(exc), path)
            continue
        overrides = {
            item for group in root.iter() if group.tag.lower() == "override" for item in group.iter()
        }
        for item in root.iter():
            key = attrs(item).get("identifier", "").casefold()
            if item.tag.lower() != "item" or not key:
                continue
            override = item in overrides
            if key in seen and seen[key][0] != mod.id:
                other, prev = seen[key]
                report.issue(
                    "item-override" if override or prev else "item-duplicate",
                    f"{key}: {other} / {mod.id}",
                    path,
                    "info" if override or prev else "warning",
                )
            seen[key] = mod.id, override


def scan(ctx):
    report = Report(ctx)
    user = (
        ctx.user
        or Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        / "Daedalic Entertainment GmbH/Barotrauma"
    )
    report.logs = [
        p
        for folder in (ctx.root, user, ctx.root / "logs", user / "logs")
        for pattern in ("*.log", "crashreport*.txt", "*LuaCs*.txt")
        for p in folder.glob(pattern)
    ]
    report.config = ctx.root / "config_player.xml"
    folders = [(ctx.root / "LocalMods", "local"), (user / "WorkshopMods/Installed", "installed")]
    if ctx.workshop:
        folders.append((ctx.workshop, "download"))
    declarations, packages, installed = [], {}, set()
    for base, source in folders:
        for file in sorted(base.glob("*/filelist.xml")):
            folder = file.parent
            if source == "download" and folder.name in installed:
                continue
            try:
                package = ET.parse(file).getroot()
                if package.tag.lower() != "contentpackage":
                    raise ValueError("expected contentpackage")
            except (OSError, ValueError, ET.ParseError) as exc:
                report.issue("filelist", str(exc), file)
                continue
            data = attrs(package)
            if source == "installed":
                installed.add(folder.name)
            name = data.get("name") or folder.name
            key = "local:" + folder.name if source == "local" else folder.name
            mod = Mod(
                key,
                name,
                folder,
                data.get("modversion", ""),
                active=False,
                source=source,
                metadata={
                    "core": data.get("corepackage", "false").lower() == "true",
                    "names": [name.casefold(), *split(data.get("altnames", ""))],
                    "gameversion": data.get("gameversion", ""),
                },
            )
            report.mods.append(mod)
            if source == "download":
                continue
            packages[file.resolve()] = (mod, package)
            declarations.extend((mod, attrs(n)) for n in package if n.tag.lower() == "dependency")
    try:
        config = ET.parse(report.config).getroot()
        groups = config.findall("./contentpackages/regularpackages")
        if len(groups) != 1:
            raise ValueError("expected one regularpackages group")
        seen = {}
        for child in groups[0]:
            if child.tag != "package" or set(child.attrib) != {"path"} or len(child):
                raise ValueError("unsupported package entry")
            file = (ctx.root / child.attrib["path"].replace("\\", "/")).resolve()
            if file not in packages:
                raise ValueError(f"unknown package {file}")
            mod, package = packages[file]
            if mod.active or mod.metadata["core"]:
                raise ValueError(f"duplicate or core package {file}")
            mod.active = True
            report.active.append(mod.id)
            inspect_items(report, mod, package, seen)
        report.writable = not ctx.profile
    except (OSError, ValueError, ET.ParseError) as exc:
        report.issue("config", str(exc), report.config, "error")
    dependencies(report, declarations)
    report.notes.append("列表上方优先。download 仅为 Steam 下载副本，须由游戏安装后启用。")
    return report


def plan(report, order):
    mods = {m.id: m for m in report.mods if m.source != "download" and not m.metadata.get("core")}
    if (
        not report.writable
        or len(order) != len(set(order))
        or not set(order) <= mods.keys()
        or len({m.id.casefold() for m in report.mods}) != len(report.mods)
    ):
        raise ValueError("invalid or ambiguous regular package selection")
    original = report.config.read_bytes()
    pattern = rb"<regularpackages\s*(?:/>|>.*?</regularpackages\s*>)"
    spans = list(re.finditer(pattern, original, re.DOTALL))
    if len(spans) != 1:
        raise ValueError("unsupported regularpackages XML")
    block = ET.fromstring(
        spans[0].group(), parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    )
    comments, pending = {}, []
    for node in block:
        if node.tag is ET.Comment:
            pending.append(node)
        else:
            comments[(report.ctx.root / node.get("path")).resolve()] = pending
            pending = []
    group = ET.Element("regularpackages")
    for key in order:
        mod = mods[key]
        file = mod.path / "filelist.xml"
        for comment in comments.get(file.resolve(), []):
            group.append(comment)
        ref = file.relative_to(report.ctx.root) if mod.source == "local" else file
        ET.SubElement(group, "package", path=ref.as_posix())
    group.extend(pending)
    ET.indent(group, level=2)
    start, end = spans[0].span()
    result = original[:start] + ET.tostring(group, encoding="utf-8") + original[end:]
    ET.fromstring(result)
    return Changes({report.config: result})
