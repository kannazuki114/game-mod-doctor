"""VPet Simulator, Steam app 1920960."""

import os
import re
from collections import defaultdict
from pathlib import Path

from models import Context, Mod, Report

_APPID = "1920960"
_MAX_TEXT_BYTES = 8 * 1024 * 1024
_LPS_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*#")
_SETTING_LIST_RE = re.compile(r"^(onmod|passmod)(?:[:#|]+(.*))?$", re.IGNORECASE)


def _is_link(path: Path) -> bool:
    """安全判断路径是否为符号链接或目录联接，遇到权限异常时按不可信处理。"""
    try:
        return path.is_symlink() or path.is_junction()
    except OSError:
        return True


def _read_text(path: Path) -> str:
    """读取 LinePutScript 文本文件，兼容 UTF-8 BOM、UTF-16 与 GB18030。"""
    if path.stat().st_size > _MAX_TEXT_BYTES:
        raise ValueError(f"文件超过大小上限: {path.name}")
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if b"\x00" in raw:
        raise ValueError("检测到无效空字节，文件可能已损坏")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030")


def _parse_lps_fields(text: str) -> dict[str, str]:
    """解析 LinePutScript 字段（key#value:|），支持同段多字段与跨行拼接。"""
    fields: dict[str, str] = {}
    buf = ""

    def flush(chunk: str) -> None:
        piece = chunk.strip()
        if not piece or "#" not in piece:
            return
        key, _, value = piece.partition("#")
        name = key.strip().casefold()
        if name:
            fields[name] = value.strip()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if buf:
            # 上一行未闭合但当前行明显为新字段时，先结算缓冲区避免字段粘连。
            if "#" in buf and _LPS_KEY_RE.match(line.lstrip()):
                for chunk in buf.split(":|"):
                    flush(chunk)
                buf = line
            else:
                buf = f"{buf}\n{line}"
        else:
            buf = line
        if ":|" in buf:
            *done, rest = buf.split(":|")
            for chunk in done:
                flush(chunk)
            buf = rest if rest.strip() else ""
    if buf:
        for chunk in buf.split(":|"):
            flush(chunk)
    return fields


def _has_dll(folder: Path, errors: list[OSError]) -> bool:
    """递归检测模组目录（含子目录）是否存在 .dll 插件文件。"""
    for base, dirs, files in os.walk(folder, onerror=errors.append):
        here = Path(base)
        dirs[:] = sorted(name for name in dirs if not _is_link(here / name))
        for name in files:
            if name.casefold().endswith(".dll") and not _is_link(here / name):
                return True
    return False


def _collect_logs(root: Path, report: Report) -> list[Path]:
    """收集游戏根目录下的 *.log 与 check.txt 日志文件。"""
    try:
        if not root.is_dir():
            return []
        entries = sorted(root.iterdir(), key=lambda p: p.name.casefold())
    except OSError as exc:
        report.issue("log_scan", str(exc), root)
        return []
    logs: list[Path] = []
    seen: set[Path] = set()
    for path in entries:
        try:
            if _is_link(path) or not path.is_file():
                continue
            if path.suffix.casefold() == ".log" or path.name.casefold() == "check.txt":
                resolved = path.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    logs.append(path)
        except OSError as exc:
            report.issue("log_scan", str(exc), path)
    return logs


def _parse_setting(text: str) -> tuple[list[str], set[str], bool]:
    """提取 Setting.lps 中的 onmod 列表与 passmod 放行名称集合（小写）。"""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if lines and stripped[0] in (":", "|"):
            lines[-1] += stripped
        else:
            lines.append(stripped)

    onmod: list[str] = []
    passmod: set[str] = set()
    has_onmod = False
    for line in lines:
        match = _SETTING_LIST_RE.match(line)
        if not match:
            continue
        kind = match.group(1).casefold()
        rest = match.group(2) or ""
        items = [item.strip() for item in re.split(r"[:|]+", rest) if item.strip()]
        if kind == "onmod":
            has_onmod = True
            onmod.extend(items)
        else:
            passmod.update(item.casefold() for item in items)
    return onmod, passmod, has_onmod


def scan(ctx: Context) -> Report:
    """只读扫描 VPet 本地与工坊模组、Setting.lps 启用/放行状态与日志。"""
    r = Report(ctx, config=ctx.root / "Setting.lps")
    r.writable = False
    r.notes.append("Setting.lps 混排全局桌宠配置，本适配器保持只读诊断，不直接改写 Setting.lps。")
    if ctx.appid and str(ctx.appid) != _APPID:
        r.issue("wrong_appid", f"虚拟桌宠模拟器 VPet 的 Steam AppID 应为 {_APPID}")
        return r

    r.logs = _collect_logs(ctx.root, r)

    seen_paths: set[Path] = set()
    by_name: dict[str, list[Mod]] = defaultdict(list)
    for base, source in ((ctx.root / "mod", "local"), (ctx.workshop, "steam_workshop")):
        if not base:
            continue
        try:
            if not base.is_dir():
                continue
            candidates = sorted(base.glob("*/info.lps"))
        except OSError as exc:
            r.issue("mod_scan", str(exc), base)
            continue
        for path in candidates:
            try:
                if _is_link(path) or not path.is_file():
                    continue
                resolved = path.resolve()
                if resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                fields = _parse_lps_fields(_read_text(path))
            except (OSError, UnicodeError, ValueError) as exc:
                r.issue("manifest_read", str(exc), path)
                continue

            mod_dir = path.parent
            mod_id = fields.get("vupmod", "").strip() or mod_dir.name
            dll_errors: list[OSError] = []
            has_dll = _has_dll(mod_dir, dll_errors)
            for exc in dll_errors:
                r.issue("mod_dir_read", str(exc), mod_dir)

            metadata = {
                "author": fields.get("author", "").strip(),
                "ver": fields.get("ver", "").strip(),
                "gamever": fields.get("gamever", "").strip(),
                "itemid": fields.get("itemid", "").strip(),
                "intro": fields.get("intro", "").strip(),
                "has_dll": has_dll,
                "core": source == "local" and mod_dir.name.casefold() == "0000_core",
            }
            if source == "steam_workshop":
                metadata["workshop_id"] = mod_dir.name

            mod = Mod(
                id=mod_id,
                name=mod_id,
                path=mod_dir,
                version=metadata["ver"],
                source=source,
                metadata=metadata,
            )
            key = mod.id.casefold()
            if key in by_name:
                first = by_name[key][0]
                r.issue(
                    "ambiguous_mod",
                    f"vupmod 逻辑名大小写重复（{first.id} 与 {mod.id}），Setting.lps 按名称匹配会互相覆盖",
                    path,
                )
            by_name[key].append(mod)
            r.mods.append(mod)

    try:
        onmod, passmod, has_onmod = _parse_setting(_read_text(r.config))
    except (OSError, UnicodeError, ValueError) as exc:
        r.issue("config_read", str(exc), r.config)
        return r

    if not has_onmod:
        r.notes.append("Setting.lps 未包含 onmod 配置行，视为当前未启用外部 Mod。")

    seen_active: set[str] = set()
    seen_unknown: set[str] = set()
    for entry in onmod:
        key = entry.casefold()
        matches = by_name.get(key)
        if not matches:
            if key in seen_unknown:
                r.issue("duplicate_entry", f"onmod 中重复出现未知模组: {entry}", r.config)
                continue
            seen_unknown.add(key)
            r.issue("unknown_entry", f"onmod 中的模组未在本地或工坊目录找到: {entry}", r.config)
            r.active.append(entry)
            continue
        if key in seen_active:
            r.issue("duplicate_entry", f"onmod 中重复出现模组: {entry}", r.config)
            continue
        seen_active.add(key)
        r.active.append(matches[0].id)

    for mod in r.mods:
        mod.active = mod.id.casefold() in seen_active
        if mod.active and mod.metadata.get("has_dll") is True and mod.id.casefold() not in passmod:
            r.issue(
                "unapproved_code_mod",
                f"{mod.id} 包含 .dll 插件但未在 passmod 中放行；需在游戏内授权放行该代码 Mod，否则脚本功能不会生效",
                mod.path,
            )

    return r
