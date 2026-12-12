"""Conservative, read-only fallback for arbitrary game directories."""

import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

from models import Mod, Report

MANIFESTS = {
    "manifest.json",
    "mod.json",
    "modinfo.json",
    "package.xml",
    "about.xml",
    "project.xml",
    "filelist.xml",
    "mod.info",
    "modinfo.xml",
}


def read_manifest(path):
    if path.stat().st_size > 2_000_000:
        raise ValueError("清单超出 2 MB")
    text = path.read_text("utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
    elif path.suffix.lower() == ".xml":
        root = ET.fromstring(text)
        data = dict(root.attrib)
        data.update({c.tag: c.text.strip() for c in root if c.text and c.text.strip() and not len(c)})
    else:
        data = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    if not isinstance(data, dict):
        raise TypeError("清单不是对象")
    return {str(k).lower().strip(): v for k, v in data.items()}


def parse_mod(path, source):
    m = read_manifest(path)
    key = next(
        (
            m[k]
            for k in ["uniqueid", "id", "packageid", "publishedfileid", "steamworkshopid"]
            if m.get(k)
        ),
        path.parent.name,
    )
    name = m.get("name") or m.get("title") or path.parent.name
    deps = m.get("dependencies", m.get("require", []))
    if isinstance(deps, str):
        deps = deps.split(",")
    required = []
    for d in deps if isinstance(deps, list) else []:
        if isinstance(d, dict):
            if d.get("IsRequired", d.get("required")) is False:
                continue
            d = d.get("id") or d.get("UniqueID")
        if isinstance(d, str) and d.strip():
            required.append(d.strip())
    return Mod(
        str(key),
        str(name),
        path.parent,
        str(m.get("version", "")),
        required,
        source=source,
        metadata={"manifest": str(path)},
    )


def scan(ctx):
    r = Report(ctx)
    roots = [
        (ctx.root / n, "local")
        for n in [
            "Mods",
            "mods",
            "LocalMods",
            "BepInEx/plugins",
            "MelonLoader/Mods",
            "Plugins",
            "Content/Paks/~mods",
            "Data/Mods",
        ]
    ]
    if ctx.workshop:
        roots.append((ctx.workshop, "workshop"))
    if not any(folder.is_dir() for folder, _ in roots):
        roots.append((ctx.root, "provided"))
    visited = set()
    for folder, source in roots:
        if not folder.is_dir() or folder in visited:
            continue
        visited.add(folder)
        packages = set()
        start = len(r.mods)
        for base, dirs, files in os.walk(folder):
            here = Path(base)
            dirs[:] = sorted(
                x for x in dirs if not (here / x).is_junction() and not (here / x).is_symlink()
            )
            if source == "workshop" and here == folder:
                packages = {name for name in dirs if name.isdecimal()}
            if len(here.relative_to(folder).parts) >= (2 if source == "provided" else 4):
                dirs.clear()
            fn = next((f for f in sorted(files) if f.lower() in MANIFESTS), None)
            if fn:
                try:
                    mod = parse_mod(here / fn, source)
                    r.mods.append(mod)
                except (TypeError, ValueError, OSError, ET.ParseError) as e:
                    r.issue("manifest", str(e), here / fn)
                dirs.clear()
            elif here == folder and source != "provided":
                for file in files:
                    if file.lower().endswith((".dll", ".pak", ".jar", ".mod")):
                        r.mods.append(Mod(file, file, here / file, source=source))
            elif source != "provided" and not dirs and here.parent == folder:
                r.mods.append(Mod(here.name, here.name, here, source=source))
        if packages:
            for mod in r.mods[start:]:
                parts = mod.path.relative_to(folder).parts
                if parts:
                    packages.discard(parts[0])
            for key in sorted(packages):
                r.mods.append(Mod(key, key, folder / key, source=source, metadata={"opaque": True}))
            if packages:
                r.notes.append(f"{len(packages)} 个工坊项目缺少可解析清单，按工坊 ID 列出。")
    for root in filter(None, (ctx.root, ctx.user)):
        for folder in (root, root / "logs", root / "BepInEx", root / "MelonLoader/Logs"):
            if folder.is_dir():
                r.logs.extend(
                    x
                    for x in folder.iterdir()
                    if x.is_file()
                    and (
                        x.suffix.lower() == ".log"
                        or x.name.lower() in ["console.txt", "output_log.txt"]
                    )
                )
    r.notes.append("通用模式只读。清单中出现的 Mod 仅代表已发现，是否启用须核对当前配置或运行日志。")
    return r
