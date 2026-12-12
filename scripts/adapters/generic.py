"""Conservative, read-only fallback for arbitrary game directories."""

import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

from discovery import doorstop_bepinex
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
    "info.ini",
    "mod.xml",
    "workshop.json",
    "descriptor.mod",
    "modthespire.json",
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
        data = {}
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";", "[")) or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            val = v.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            data[k] = val
    if not isinstance(data, dict):
        raise TypeError("清单不是对象")
    return {str(k).lower().strip(): v for k, v in data.items()}


def parse_mod(path, source):
    m = read_manifest(path)
    key = next(
        (
            m[k]
            for k in [
                "uniqueid",
                "modid",
                "id",
                "packageid",
                "publishedfileid",
                "steamworkshopid",
                "remote_file_id",
            ]
            if m.get(k) not in (None, "") and (not isinstance(m[k], str) or m[k].strip())
        ),
        path.parent.name,
    )
    if isinstance(key, str):
        key = key.strip()
    name = m.get("displayname") or m.get("name") or m.get("title") or path.parent.name
    deps = m.get("dependencies", m.get("require", []))
    if isinstance(deps, str):
        deps = deps.split(",")
    required = []
    for d in deps if isinstance(deps, list) else []:
        if isinstance(d, dict):
            lower = {str(dk).lower(): dv for dk, dv in d.items()}
            if lower.get("isrequired", lower.get("required")) is False:
                continue
            d = lower.get("id") or lower.get("uniqueid") or lower.get("modid")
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
    doorstop_dir = doorstop_bepinex(ctx.root)
    if doorstop_dir:
        roots.append((doorstop_dir / "plugins", "bepinex_doorstop"))
    if not any(folder.is_dir() for folder, _ in roots):
        roots.append((ctx.root, "provided"))
    visited = set()
    for folder, source in roots:
        if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
            continue
        folder_key = folder.resolve()
        if folder_key in visited:
            continue
        visited.add(folder_key)
        packages = set()
        start = len(r.mods)
        for base, dirs, files in os.walk(folder):
            here = Path(base)
            dirs[:] = sorted(
                x for x in dirs if not (here / x).is_junction() and not (here / x).is_symlink()
            )
            raw_files = files
            # 忽略 Unity 等引擎生成的 .meta 伴随文件，避免误作杂项或空残留。
            files = [f for f in sorted(raw_files) if not f.lower().endswith(".meta")]
            if source == "workshop" and here == folder:
                packages = {name for name in dirs if name.isdecimal()}
            if len(here.relative_to(folder).parts) >= (2 if source == "provided" else 4):
                dirs.clear()
            fn = next((f for f in files if f.lower() in MANIFESTS), None)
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
                if files or not raw_files:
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
    seen_logs = set()

    def add_log(path: Path):
        if not path.is_file() or path.is_symlink() or path.is_junction():
            return
        key = path.resolve()
        if key not in seen_logs:
            seen_logs.add(key)
            r.logs.append(path)

    for root in filter(None, (ctx.root, ctx.user)):
        for folder in (root, root / "logs", root / "BepInEx", root / "MelonLoader/Logs"):
            if folder.is_dir() and not folder.is_symlink() and not folder.is_junction():
                for x in sorted(folder.iterdir()):
                    if x.suffix.lower() == ".log" or x.name.lower() in [
                        "console.txt",
                        "output_log.txt",
                    ]:
                        add_log(x)
        for extra in (
            root / "MelonLoader/Latest.log",
            root / "Player.log",
            root / "output_log.txt",
        ):
            add_log(extra)
    if doorstop_dir:
        add_log(doorstop_dir / "LogOutput.log")
    if (ctx.root / "DontLoadModsList.txt").is_file():
        r.notes.append("检测到 DontLoadModsList.txt 禁用清单，通用模式未自动套用该清单。")
    r.notes.append("通用模式只读。清单中出现的 Mod 仅代表已发现，是否启用须核对当前配置或运行日志。")
    return r
