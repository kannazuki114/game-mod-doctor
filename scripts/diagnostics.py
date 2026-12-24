"""Find evidence without assuming that ordinary asset overrides are bugs."""

import os
import re
from collections import defaultdict
from pathlib import Path

from load_order import arrange, index


def older(current, minimum):
    values = [str(x).strip().lstrip("vV") for x in (current, minimum)]
    if not all(re.fullmatch(r"\d+(?:\.\d+){0,5}", v) for v in values):
        return None
    a, b = [tuple(int(i) for i in v.split(".")) for v in values]
    return a + (0,) * (6 - len(a)) < b + (0,) * (6 - len(b))


def diagnose(report):
    groups = index(report)
    active = {x.casefold() for x in report.active}
    for key, mods in groups.items():
        if all(m.metadata.get("template") for m in mods):
            continue
        if len(mods) > 1:
            report.issue(
                "duplicate",
                f"{mods[0].id} 有 {len(mods)} 个实例",
                " | ".join(str(m.path) for m in mods),
                "error" if key in active else "warning",
            )
    for mod in report.mods:
        enabled = mod.id.casefold() in active
        if not enabled and mod.active is False:
            continue
        severity = "error" if enabled else "info"
        for dep in mod.requires:
            matches = groups.get(dep.casefold(), [])
            if not matches:
                report.issue("missing", f"{mod.id} → {dep}", mod.path, severity)
            elif enabled and dep.casefold() not in active:
                report.issue("disabled", f"{mod.id} → {dep}", mod.path, severity)
        for key, minimum in mod.minimum.items():
            found = groups.get(key.casefold(), [])
            if len(found) == 1 and key.casefold() in active:
                comparison = older(found[0].version, minimum)
                text = f"{mod.id} 需要 {key} >= {minimum}，当前 {found[0].version or '未知'}"
                if comparison is True:
                    report.issue("version", text, mod.path, severity)
                elif comparison is None:
                    report.issue("unverified_version", text, mod.path, "info")
    if report.active and report.ctx.game not in {"stardew", "tmodloader", "isaac"}:
        try:
            sorted_ids = arrange(report, report.active)
            if sorted_ids != report.active:
                report.issue("order", "现有顺序违反清单声明的约束", report.config or "")
        except ValueError as e:
            report.issue("blocked_order", str(e), report.config or "", "error")


def asset_overlaps(report, limit=100000):
    """Explicit deep scan only. Show relative path collisions; never follow links."""
    assets = defaultdict(set)
    ignore = {
        "manifest.json",
        "mod.json",
        "package.xml",
        "project.xml",
        "filelist.xml",
        "about.xml",
        "mod.info",
        "readme.md",
        "preview.png",
        "thumbs.db",
        "config.json",
    }
    count = 0
    for mod in report.mods:
        if mod.active is False or not mod.path.is_dir():
            continue
        for base, dirs, files in os.walk(mod.path):
            folder = Path(base)
            dirs[:] = [
                n for n in dirs if not (folder / n).is_symlink() and not (folder / n).is_junction()
            ]
            for file in files:
                if file.lower() in ignore or file.lower().endswith((".log", ".bak", ".lnk")):
                    continue
                count += 1
                if count > limit:
                    report.notes.append("资源扫描达到文件上限，仅展示部分结果。")
                    break
                rel = (folder / file).relative_to(mod.path).as_posix().casefold()
                assets[rel].add(mod.id)
            if count > limit:
                break
        if count > limit:
            break
    overlaps = [(key, sorted(ids)) for key, ids in assets.items() if len(ids) > 1]
    if overlaps:
        report.notes.append(f"{len(overlaps)} 个同名相对路径，最多列 50 个。不同命名空间可能互不影响。")
    for key, ids in overlaps[:50]:
        report.issue("asset_overlap", " / ".join(ids), key, "info")
