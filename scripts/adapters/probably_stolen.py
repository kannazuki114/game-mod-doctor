"""Probably Stolen (深空当铺), Steam app 4348910. Read-only diagnostics.

Mod activation and trust approvals are guarded by the game's signed trust store
(modTrust / modTrustMac), so this adapter never mutates game settings.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from models import Context, Mod, Report

VALID_ROOT_TAGS = {"modmanifest", "manifest", "mod"}
VALID_ID_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*$")
HIGH_PRIV_CAPS = {
    "process-start",
    "reflection-external",
    "steam-auth",
    "steam-account",
    "threads",
    "filesystem",
    "network",
}


def _find_child(node: ET.Element, tag_lower: str) -> ET.Element | None:
    for child in node:
        if child.tag.lower() == tag_lower:
            return child
    return None


def _child_text(node: ET.Element, tag_lower: str) -> str:
    el = _find_child(node, tag_lower)
    return (el.text or "").strip() if el is not None else ""


def _resolve_user_dir(ctx: Context) -> Path:
    if ctx.user:
        return ctx.user
    company, product = "Questing Goose Studio", "Probably Stolen"
    app_info = ctx.root / "Probably Stolen_Data/app.info"
    if app_info.is_file():
        try:
            lines = [x.strip() for x in app_info.read_text("utf-8-sig", errors="replace").splitlines() if x.strip()]
            if len(lines) >= 2:
                company, product = lines[0], lines[1]
        except OSError:
            pass
    return Path.home() / "AppData/LocalLow" / company / product


def _read_playerprefs_order(company: str, product: str) -> list[str]:
    """Best-effort read-only lookup of Unity PlayerPrefs modOrder on Windows."""
    if os.name != "nt":
        return []
    import winreg

    key_path = rf"Software\{company}\{product}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            count = winreg.QueryInfoKey(key)[1]
            for idx in range(count):
                name, val, _ = winreg.EnumValue(key, idx)
                if name.lower().startswith("modorder"):
                    if isinstance(val, bytes):
                        raw = val.decode("utf-8", errors="ignore").rstrip("\x00").strip()
                    elif isinstance(val, str):
                        raw = val.strip()
                    else:
                        continue
                    if not raw:
                        return []
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, list):
                            return [str(x).strip() for x in parsed if str(x).strip()]
                    except ValueError:
                        return [x.strip() for x in re.split(r"[\r\n,;|]+", raw) if x.strip()]
    except OSError:
        return []
    return []


def _load_trust_list(user_dir: Path) -> dict:
    path = user_dir / "mod-trust-list.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _check_trust_list(report: Report, mod: Mod, trust_data: dict) -> None:
    if not trust_data:
        return
    blocked_ids = set()
    blocked_ws = set()
    for field in ("blocked", "blockedMods", "blocked_mods"):
        for item in trust_data.get(field) or []:
            if isinstance(item, str):
                blocked_ids.add(item.casefold())
            elif isinstance(item, dict):
                mid = item.get("id") or item.get("modId")
                if mid:
                    blocked_ids.add(str(mid).casefold())
                wid = item.get("workshopId") or item.get("workshop")
                if wid:
                    blocked_ws.add(str(wid))
    for field in ("blockedWorkshopItems", "blocked_workshop_items"):
        for item in trust_data.get(field) or []:
            blocked_ws.add(str(item))
    ws_id = str(mod.metadata.get("workshop_id", ""))
    if mod.id.casefold() in blocked_ids or (ws_id and ws_id in blocked_ws):
        report.issue(
            "trust_list_blocked",
            f"{mod.id} 命中官方本地信任列表封禁记录（mod-trust-list.json）",
            mod.path,
            "error",
        )


def _game_managed_dlls(root: Path) -> set[str]:
    managed = root / "Probably Stolen_Data/Managed"
    if not managed.is_dir():
        return set()
    return {p.name.casefold() for p in managed.glob("*.dll") if p.is_file()}


def _parse_manifest(
    report: Report,
    folder: Path,
    manifest_path: Path,
    source: str,
    game_dlls: set[str],
) -> Mod | None:
    try:
        root = ET.parse(manifest_path).getroot()
    except (OSError, ET.ParseError) as exc:
        report.issue("manifest", f"manifest.xml 解析失败: {exc}", manifest_path, "error")
        return None
    if root.tag.lower() not in VALID_ROOT_TAGS:
        report.issue("manifest", f"非常规根标签 <{root.tag}>", manifest_path, "warning")

    mod_id = _child_text(root, "id")
    if not mod_id:
        mod_id = folder.name
        report.issue("invalid_id", "manifest.xml 缺少 <ID>，回退使用目录名", manifest_path, "warning")
    elif not VALID_ID_RE.fullmatch(mod_id):
        report.issue("invalid_id", f"非官方规范 Mod ID: {mod_id}", manifest_path, "warning")

    name = _child_text(root, "name") or mod_id
    version = _child_text(root, "modversion") or _child_text(root, "version")
    author = _child_text(root, "author")

    game_versions: list[str] = []
    gv_el = _find_child(root, "gameversions")
    if gv_el is not None:
        game_versions = [(c.text or "").strip() for c in gv_el if (c.text or "").strip()]

    requires: list[str] = []
    pre_el = _find_child(root, "prerequisites")
    if pre_el is not None:
        for child in pre_el:
            dep = (child.text or child.attrib.get("id") or child.attrib.get("ID") or "").strip()
            if dep and dep not in requires:
                requires.append(dep)

    assemblies_el = _find_child(root, "assemblies")
    declared_assemblies: list[str] = []
    if assemblies_el is None:
        report.issue(
            "missing_assemblies_decl",
            f"{mod_id} 缺少 <Assemblies> 节点，游戏原生 ModLoader 可能拒绝启用",
            manifest_path,
            "warning",
        )
    else:
        for child in assemblies_el:
            asm = (child.text or "").strip().replace("\\", "/")
            if asm:
                declared_assemblies.append(asm)

    # 校验声明的 DLL 存在性与游戏本体同名冲突
    declared_rel_cf: set[str] = set()
    folder_resolved = folder.resolve()
    for asm in declared_assemblies:
        candidate = (folder / asm).resolve()
        if not candidate.is_relative_to(folder_resolved):
            report.issue("invalid_assembly_path", f"{mod_id} 声明了越界程序集路径: {asm}", manifest_path, "error")
            continue
        rel = candidate.relative_to(folder_resolved).as_posix().casefold()
        declared_rel_cf.add(rel)
        if not candidate.is_file():
            report.issue("missing_assembly_file", f"{mod_id} 声明的程序集缺失: {asm}", manifest_path, "error")
        if candidate.name.casefold() in game_dlls:
            report.issue(
                "game_assembly_collision",
                f"{mod_id} 夹带与游戏本体同名的程序集 {candidate.name}，将被 ModLoader 拒绝启用",
                candidate,
                "error",
            )

    # 校验文件夹内未在 <Assemblies> 声明的多余 DLL
    actual_dlls: list[Path] = []
    for base, dirs, files in os.walk(folder):
        here = Path(base)
        dirs[:] = sorted(d for d in dirs if not (here / d).is_symlink() and not (here / d).is_junction())
        for fn in sorted(files):
            if fn.lower().endswith(".dll"):
                actual_dlls.append(here / fn)

    unlisted: list[str] = []
    for dll_path in actual_dlls:
        rel_posix = dll_path.relative_to(folder).as_posix()
        if rel_posix.casefold() not in declared_rel_cf:
            unlisted.append(rel_posix)
        if dll_path.name.casefold() in game_dlls and rel_posix.casefold() not in declared_rel_cf:
            report.issue(
                "game_assembly_collision",
                f"{mod_id} 目录含与游戏本体同名的程序集 {dll_path.name}",
                dll_path,
                "error",
            )
    if unlisted:
        report.issue(
            "unlisted_dll",
            f"{mod_id} 存在未在 <Assemblies> 中声明的 DLL（游戏会拒绝启用或忽略加载）: {', '.join(unlisted[:5])}",
            folder,
            "warning",
        )

    caps_el = _find_child(root, "capabilities")
    capabilities: list[str] = []
    if caps_el is None:
        report.issue(
            "missing_capabilities_decl",
            f"{mod_id} 缺少 <Capabilities> 节点（无权限时也须显式声明 <Capabilities />）",
            manifest_path,
            "warning",
        )
    else:
        for child in caps_el:
            cap = (child.text or "").strip()
            if cap:
                capabilities.append(cap)

    high_caps = [c for c in capabilities if c.lower() in HIGH_PRIV_CAPS]
    if high_caps:
        report.issue(
            "high_privilege_capability",
            f"{mod_id} 声明了敏感权限: {', '.join(high_caps)}（启用前请确认作者可信）",
            manifest_path,
            "info",
        )

    metadata = {
        "author": author,
        "game_versions": game_versions,
        "assemblies": declared_assemblies,
        "capabilities": capabilities,
    }
    if source == "steam_workshop":
        metadata["workshop_id"] = folder.name

    return Mod(
        id=mod_id,
        name=name,
        path=folder,
        version=version,
        requires=requires,
        after=list(requires),
        active=None,
        source=source,
        metadata=metadata,
    )


def scan(ctx: Context) -> Report:
    r = Report(ctx)
    r.writable = False
    user_dir = _resolve_user_dir(ctx)
    r.logs = [p for p in (user_dir / "Player.log", user_dir / "Player-prev.log") if p.is_file()]
    trust_data = _load_trust_list(user_dir)
    game_dlls = _game_managed_dlls(ctx.root)

    seen_local_ids: set[str] = set()
    scan_roots: list[tuple[Path | None, str]] = [(ctx.root / "Mods", "local"), (ctx.workshop, "steam_workshop")]
    for base, source in scan_roots:
        if not base or not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if not entry.is_dir() or entry.is_symlink() or entry.is_junction():
                continue
            manifest_path = next(
                (p for p in entry.iterdir() if p.is_file() and p.name.lower() == "manifest.xml"),
                None,
            )
            if manifest_path is None:
                if any(entry.glob("*.dll")):
                    r.issue("missing_manifest", f"目录 {entry.name} 含 DLL 但缺少 manifest.xml", entry, "warning")
                continue
            mod = _parse_manifest(r, entry, manifest_path, source, game_dlls)
            if not mod:
                continue
            key_cf = mod.id.casefold()
            if source == "local":
                seen_local_ids.add(key_cf)
            elif key_cf in seen_local_ids:
                r.issue(
                    "local_overrides_workshop",
                    f"{mod.id} 同时存在于本地 Mods/ 与工坊目录；游戏原生规则为本地副本优先",
                    mod.path,
                    "info",
                )
            _check_trust_list(r, mod, trust_data)
            r.mods.append(mod)

    # 仅在未指定 --user（真实本机模式）时尝试只读探查 PlayerPrefs modOrder
    prefs_order = _read_playerprefs_order(user_dir.parent.name, user_dir.name) if not ctx.user else []
    if prefs_order:
        by_id: dict[str, Mod] = {}
        for m in r.mods:
            # 扫描顺序为先本地 Mods/ 后工坊，保留先出现的本地副本优先
            by_id.setdefault(m.id.casefold(), m)
        for mid in prefs_order:
            mod = by_id.get(mid.casefold())
            if mod:
                mod.active = True
                r.active.append(mod.id)
        for mod in r.mods:
            if mod.active is None:
                mod.active = False

    r.notes.append(
        "深空当铺采用带 HMAC 签名校验的原生信任层（modTrust / modTrustMac），本适配器保持只读诊断。"
        "本地 Mods/ 副本优先于创意工坊；实际启用与拦截详情请核对游戏内模组界面及 Player.log 的 [ModLoader]/[ModSteamGuard] 记录。"
    )
    if not r.active:
        r.notes.append("未在注册表读到 modOrder 启用列表（可能尚未在本机启动或未保存排序），当前展示全部已发现候选 Mod。")
    return r
