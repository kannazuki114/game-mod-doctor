"""Slay the Spire 2, Steam app 2868840."""

import json
import os
from codecs import BOM_UTF8
from pathlib import Path

from models import Changes, Context, Mod, Report


def _manifest(path, source):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or "id" not in data:
        return None
    key = data["id"]
    if not isinstance(key, str) or not key.strip():
        raise ValueError("无效模组 ID")
    mod = Mod(
        key,
        str(data.get("name") or key),
        path.parent,
        str(data.get("version") or ""),
        source=source,
        metadata={"min_game_version": data.get("min_game_version", "")},
    )
    for dep in data.get("dependencies") or []:
        name = dep.get("id") if isinstance(dep, dict) else dep
        if not isinstance(name, str) or not name.strip():
            raise ValueError("无法识别依赖")
        mod.requires.append(name)
        mod.after.append(name)
        if isinstance(dep, dict) and dep.get("min_version"):
            mod.minimum[name] = str(dep["min_version"])
        if isinstance(dep, dict) and dep.get("version"):
            mod.metadata.setdefault("dependency_versions", {})[name] = str(dep["version"])
    return mod


def _settings(raw):
    data = json.loads(raw)
    settings = data["mod_settings"]
    rows = settings["mod_list"]
    if not isinstance(settings["mods_enabled"], bool) or not isinstance(rows, list):
        raise TypeError("无法识别 mod_settings")
    for row in rows:
        if (
            not isinstance(row["id"], str)
            or not row["id"].strip()
            or not isinstance(row["source"], str)
            or not row["source"]
            or not isinstance(row["is_enabled"], bool)
        ):
            raise ValueError("无法识别 mod_list 条目")
    return data, settings, rows


def configs_for(ctx):
    user = (
        ctx.user or Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "SlayTheSpire2"
    )
    return [
        p
        for p in sorted((user / "steam").glob("*/settings.save"))
        if p.parent.name.isdecimal() and (not ctx.profile or p.parent.name == ctx.profile)
    ]


def scan(ctx: Context) -> Report:
    r = Report(ctx)
    if ctx.appid and str(ctx.appid) != "2868840":
        r.issue("wrong_appid", "杀戮尖塔 2 的 Steam AppID 应为 2868840")
        return r
    user = (
        ctx.user or Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "SlayTheSpire2"
    )
    r.logs = sorted((user / "logs").glob("godot*.log"))
    r.notes.append("active_mods.json 只反映运行时状态。配置顺序仍可能被依赖或启动管理器调整。")
    installed = {}
    paths = set()
    for base, source in ((ctx.root / "mods", "local"), (ctx.workshop, "steam_workshop")):
        if not base:
            continue
        for pattern in ("*.json", "*/*.json", "*/*/*.json"):
            for path in sorted(base.glob(pattern)):
                if path.resolve() in paths or path.name.casefold() in {
                    "config.json",
                    "active_mods.json",
                }:
                    continue
                paths.add(path.resolve())
                try:
                    mod = _manifest(path, source)
                except (OSError, ValueError, TypeError) as exc:
                    r.issue("manifest_read", str(exc), path)
                    continue
                if mod:
                    if source == "steam_workshop":
                        mod.metadata["workshop_id"] = path.relative_to(base).parts[0]
                    if mod.id.casefold() in installed:
                        r.issue("ambiguous_mod", mod.id, path)
                    installed[mod.id.casefold()] = mod
                    r.mods.append(mod)
    configs = configs_for(ctx)
    if len(configs) != 1:
        r.issue(
            "profile_selection",
            f"匹配 {len(configs)} 个账号，请指定唯一 Steam 账号目录名",
            user / "steam",
        )
        return r
    r.config = configs[0]
    try:
        _, settings, rows = _settings(r.config.read_bytes())
    except (OSError, KeyError, ValueError, TypeError) as exc:
        r.issue("config_read", str(exc), r.config)
        return r
    seen = set()
    for row in rows:
        key = row["id"].casefold()
        mod = installed.get(key)
        if key in seen:
            r.issue("duplicate_entry", row["id"], r.config)
        seen.add(key)
        if not mod or mod.id != row["id"]:
            r.issue("unknown_entry", row["id"], r.config)
        elif (row["source"] == "steam_workshop") != (mod.source == "steam_workshop"):
            r.issue("source_mismatch", row["id"], r.config)
        elif sum(m.id.casefold() == key for m in r.mods) == 1:
            mod.active = settings["mods_enabled"] and row["is_enabled"]
        if settings["mods_enabled"] and row["is_enabled"]:
            r.active.append(row["id"])
    if not settings["mods_enabled"]:
        r.notes.append("mods_enabled 总开关已关闭，当前无启用模组。")
    r.writable = not r.issues
    return r


def plan(report: Report, order: list[str]) -> Changes:
    mods = {m.id: m for m in report.mods}
    enabled = set(order)
    if not report.writable or len(enabled) != len(order) or not enabled <= mods.keys():
        raise ValueError("STS2 配置或目标列表存在歧义")
    cfg = report.config
    raw = cfg.read_bytes()
    data, settings, rows = _settings(raw)
    by_id = {row["id"]: row for row in rows}
    for key in order:
        if key not in by_id:
            if mods[key].source != "steam_workshop":
                raise ValueError(f"请先在游戏中登记本地模组来源 {key}")
            by_id[key] = {"id": key, "source": "steam_workshop"}
    for key, row in by_id.items():
        row["is_enabled"] = key in enabled
    settings["mod_list"] = [by_id[key] for key in order] + [
        row for row in rows if row["id"] not in enabled
    ]
    settings["mods_enabled"] = bool(order)
    prefix = BOM_UTF8 if raw.startswith(BOM_UTF8) else b""
    return Changes(files={cfg: prefix + json.dumps(data, ensure_ascii=False, indent=2).encode()})
