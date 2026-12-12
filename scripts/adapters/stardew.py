"""SMAPI discovery and reversible toggling for unmanaged, standalone mods."""

import json
import os
import re
from pathlib import Path

from models import Changes, Mod, Report


def read_json(path):
    # Some SMAPI packages use JSON.NET comments and trailing commas.
    raw = path.read_text("utf-8-sig")
    strings = r'"(?:\\.|[^"\\])*"'

    def keep_string(match):
        return match[0] if match[0].startswith('"') else " "

    raw = re.sub(strings + r"|//[^\r\n]*|/\*.*?\*/", keep_string, raw, flags=re.DOTALL)
    return json.loads(re.sub(strings + r"|,(?=\s*[}\]])", keep_string, raw))


def manifest(path):
    data = {k.lower(): v for k, v in read_json(path).items()}
    key = data["uniqueid"].strip()
    if not key:
        raise ValueError("UniqueID 为空")
    mod = Mod(key, data.get("name") or key, path.parent, str(data.get("version", "")))
    targets = list(data.get("dependencies") or [])
    if data.get("contentpackfor"):
        targets.append(data["contentpackfor"])
        mod.metadata["content_pack_for"] = next(
            v for k, v in targets[-1].items() if k.lower() == "uniqueid"
        )
    for dep in targets:
        dep = {k.lower(): v for k, v in dep.items()}
        name = dep["uniqueid"].strip()
        if dep.get("isrequired", True):
            mod.requires.append(name)
        if dep.get("minimumversion"):
            mod.minimum[name] = str(dep["minimumversion"])
    mod.metadata["min_api"] = data.get("minimumapiversion")
    return mod


def managed(root):
    return any(
        (root / name).exists() for name in ("vortex.deployment.json", "__folder_managed_by_vortex")
    )


def scan(ctx):
    r = Report(ctx)
    user = ctx.user or Path(os.getenv("APPDATA", Path.home() / "AppData/Roaming")) / "StardewValley"
    r.logs = sorted((user / "ErrorLogs").glob("SMAPI*.txt"))
    root = ctx.root / "Mods"
    r.writable = root.is_dir() and not ctx.profile
    if managed(root):
        r.issue("managed", "Vortex 部署目录。启停与补丁请经当前管理器部署。", root, "info")
        r.writable = False
    for current, dirs, files in os.walk(root):
        folder = Path(current)
        dirs[:] = sorted(
            d for d in dirs if not (folder / d).is_symlink() and not (folder / d).is_junction()
        )
        fn = next((f for f in files if f.lower() == "manifest.json"), None)
        if not fn:
            continue
        file = folder / fn
        try:
            mod = manifest(file)
        except (KeyError, OSError, ValueError, TypeError, AttributeError, StopIteration) as exc:
            r.issue("manifest", str(exc), file)
            continue
        mod.active = not any(part.startswith(".") for part in folder.relative_to(root).parts)
        if folder.name.casefold() == "contentpacktemplate" and mod.id.lower().startswith("yourname."):
            r.issue("template", "示例清单含占位符，只作参考", file, "info")
            mod.active = False
            mod.metadata["template"] = True
        if mod.active:
            r.active.append(mod.id)
        r.mods.append(mod)
    r.notes.append("列表表示可供 SMAPI 扫描的候选项。核对 SMAPI-latest.txt 中实际载入和跳过项。")
    return r


def plan(report, order):
    selected = set(order)
    mods = {m.id: m for m in report.mods}
    if not report.writable or len(selected) != len(order) or not selected <= mods.keys():
        raise ValueError("SMAPI 目标列表有歧义，或目录由管理器部署")
    if len({m.id.casefold() for m in report.mods}) != len(report.mods):
        raise ValueError("同 ID 多实例，请先确定来源")
    root = report.ctx.root / "Mods"
    changes = Changes()
    for m in report.mods:
        if m.active == (m.id in selected):
            continue
        if m.metadata.get("template"):
            raise ValueError("示例模板不能作为独立 Mod 启用")
        path = m.path
        if (
            path == root
            or any(p.startswith(".") for p in path.parent.relative_to(root).parts)
            or any(
                other is not m and (other.path in path.parents or path in other.path.parents)
                for other in report.mods
            )
            or any(f.parent != path for f in path.rglob("manifest.json"))
        ):
            raise ValueError(f"拒绝移动嵌套包或整个分组: {path}")
        name = "." + path.name if m.active else path.name[1:]
        if not name or name.startswith("..") or path.with_name(name).exists():
            raise ValueError(f"同名目标已存在或目录名不适用: {path}")
        changes.moves.append((path, path.with_name(name)))
    return changes
