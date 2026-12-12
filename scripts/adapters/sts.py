"""杀戮尖塔 1（ModTheSpire），Steam AppID 646570。"""

import json
import os
import zipfile
import zlib
from codecs import BOM_UTF8
from collections import defaultdict
from pathlib import Path

from models import Changes, Context, Mod, Report


def user_dir(ctx: Context) -> Path:
    """返回 ModTheSpire 用户配置目录。"""
    return ctx.user or (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "ModTheSpire"
    )


def roots_for(ctx: Context) -> list[Path]:
    """返回允许事务写入的配置根目录列表。"""
    return [user_dir(ctx)]


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _find_manifest(zf: zipfile.ZipFile) -> zipfile.ZipInfo | None:
    """在 JAR 根目录查找不区分大小写的 ModTheSpire.json。"""
    fallback = None
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/").lstrip("./")
        if name == "ModTheSpire.json":
            return info
        if name.casefold() == "modthespire.json" and fallback is None:
            fallback = info
    return fallback


def _read_jar_manifest(jar: Path) -> tuple[dict, list[str]]:
    with zipfile.ZipFile(jar) as zf:
        entry = _find_manifest(zf)
        if entry is None:
            raise ValueError("JAR 中缺少 ModTheSpire.json")
        data = json.loads(zf.read(entry).decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("ModTheSpire.json 必须为 JSON 对象")
    raw_modid = data.get("modid")
    if raw_modid is not None and not isinstance(raw_modid, str):
        raise ValueError("modid 必须为字符串")
    raw_deps = data.get("dependencies")
    if raw_deps is None:
        raw_deps = []
    if not isinstance(raw_deps, list):
        raise ValueError("dependencies 必须为列表")
    deps = []
    seen = set()
    for dep in raw_deps:
        if not isinstance(dep, str) or not dep.strip():
            raise ValueError("无法识别依赖条目")
        clean = dep.strip()
        if clean.casefold() not in seen:
            seen.add(clean.casefold())
            deps.append(clean)
    return data, deps


def _read_lists(raw: bytes, profile: str = "") -> tuple[dict, dict, str, list[str]]:
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("mod_lists.json 必须为 JSON 对象")
    lists = data.get("lists")
    if not isinstance(lists, dict):
        raise ValueError("mod_lists.json 缺少有效的 lists 对象")
    target = profile or data.get("defaultList")
    if not isinstance(target, str) or not target:
        raise ValueError("无法确定目标 Mod 列表名称")
    if target not in lists:
        raise KeyError(f"未找到指定列表: {target}")
    entries = lists[target]
    if not isinstance(entries, list) or any(
        not isinstance(item, str) or not item.strip() for item in entries
    ):
        raise ValueError(f"列表 {target} 必须为非空字符串数组")
    return data, lists, target, entries


def scan(ctx: Context) -> Report:
    """扫描杀戮尖塔 1 本地/工坊 Mod 与 ModTheSpire 配置文件。"""
    r = Report(ctx)
    if ctx.appid and str(ctx.appid) != "646570":
        r.issue("wrong_appid", "杀戮尖塔 1 的 Steam AppID 应为 646570")
        return r
    r.config = user_dir(ctx) / "mod_lists.json"
    r.logs = [
        p
        for p in (ctx.root / "sendToDevs/logs/SlayTheSpire.log", ctx.root / "SlayTheSpire.log")
        if _is_file(p)
    ]
    installed: dict[str, list[Mod]] = defaultdict(list)
    modid_map: dict[str, list[str]] = defaultdict(list)
    pending_deps: list[tuple[Mod, list[str]]] = []
    skipped_launchers: list[str] = []
    seen_paths: set[Path] = set()
    sources = [(ctx.root / "mods", "*.jar", "local")]
    if ctx.workshop:
        sources.append((ctx.workshop, "*/*.jar", "steam_workshop"))
    for base, pattern, source in sources:
        try:
            candidates = sorted(base.glob(pattern))
        except OSError as exc:
            r.issue("scan_read", str(exc), base)
            continue
        for jar in candidates:
            try:
                if not jar.is_file():
                    continue
                resolved = jar.resolve()
                if resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                data, deps = _read_jar_manifest(jar)
            except (
                OSError,
                EOFError,
                RuntimeError,
                zipfile.BadZipFile,
                zipfile.LargeZipFile,
                zlib.error,
                UnicodeError,
                ValueError,
                TypeError,
            ) as exc:
                r.issue("manifest_read", str(exc), jar)
                continue
            modid = (data.get("modid") or "").strip()
            if modid.casefold() == "modthespire":
                skipped_launchers.append(jar.name)
                continue
            raw_name = data.get("name")
            name = (
                raw_name.strip() if isinstance(raw_name, str) else str(raw_name or "").strip()
            ) or modid or jar.stem
            metadata = {
                "modid": modid,
                "mts_version": str(data.get("mts_version") or "").strip(),
                "sts_version": str(data.get("sts_version") or "").strip(),
            }
            if source == "steam_workshop":
                metadata["workshop_id"] = jar.relative_to(base).parts[0]
            mod = Mod(
                jar.name,
                name,
                jar,
                str(data.get("version") or "").strip(),
                source=source,
                metadata=metadata,
            )
            key = jar.name.casefold()
            if key in installed:
                r.issue("ambiguous_mod", f"{jar.name} 存在多个来源", jar)
            installed[key].append(mod)
            if modid:
                bucket = modid_map[modid.casefold()]
                if jar.name not in bucket:
                    bucket.append(jar.name)
            pending_deps.append((mod, deps))
            r.mods.append(mod)
    if skipped_launchers:
        r.notes.append(
            f"已跳过 ModTheSpire 启动器本身（{', '.join(skipped_launchers)}），启动器不可作为普通 Mod 停用。"
        )
    for mod, deps in pending_deps:
        for dep_id in deps:
            targets = modid_map.get(dep_id.casefold(), [])
            if len(targets) == 1:
                mod.requires.append(targets[0])
                mod.after.append(targets[0])
            elif not targets:
                mod.requires.append(dep_id)
            else:
                r.issue(
                    "ambiguous_dependency",
                    f"{mod.id} 的依赖 {dep_id} 对应多个 .jar: {', '.join(targets)}",
                    mod.path,
                )
    try:
        raw = r.config.read_bytes()
        _, _, target, entries = _read_lists(raw, ctx.profile)
    except KeyError as exc:
        r.issue("profile_selection", exc.args[0] if exc.args else str(exc), r.config, "error")
        return r
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        r.issue("config_read", str(exc), r.config, "error")
        return r
    r.notes.append(f"当前使用列表: {target}。")
    seen_entries: set[str] = set()
    for item in entries:
        key = item.casefold()
        matches = installed.get(key, [])
        if key in seen_entries:
            r.issue("duplicate_entry", item, r.config)
        seen_entries.add(key)
        if not matches or all(m.id != item for m in matches):
            r.issue("unknown_entry", item, r.config)
        r.active.append(item)
    for mod in r.mods:
        if len(installed[mod.id.casefold()]) == 1:
            mod.active = mod.id.casefold() in seen_entries
    r.writable = not r.issues
    return r


def plan(report: Report, order: list[str]) -> Changes:
    """生成仅更新目标 Mod 列表的 mod_lists.json 变更计划。"""
    mods = {m.id: m for m in report.mods}
    if (
        not report.writable
        or not report.config
        or len(set(order)) != len(order)
        or len({x.casefold() for x in order}) != len(order)
        or len({m.id.casefold() for m in report.mods}) != len(report.mods)
        or not set(order) <= mods.keys()
    ):
        raise ValueError("杀戮尖塔配置或目标列表存在歧义")
    cfg = report.config
    raw = cfg.read_bytes()
    data, lists, target, _ = _read_lists(raw, report.ctx.profile)
    lists[target] = list(order)
    prefix = BOM_UTF8 if raw.startswith(BOM_UTF8) else b""
    return Changes(files={cfg: prefix + json.dumps(data, ensure_ascii=False, indent=2).encode()})
