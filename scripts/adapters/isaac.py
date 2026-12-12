"""The Binding of Isaac: Rebirth / Repentance / Repentance+, Steam app 250900."""

import re
from pathlib import Path
from xml.etree import ElementTree as ET

import discovery
from models import Changes, Context, Mod, Report

APPID = "250900"
MAX_FILE_SIZE = 2_000_000
USER_DIRS = (
    "Binding of Isaac Repentance+",
    "Binding of Isaac Repentance",
    "Binding of Isaac Afterbirth+",
    "Binding of Isaac Rebirth",
)
LOCAL_MARKERS = ("main.lua", "content", "resources", "disable.it")


def _is_link(path: Path) -> bool:
    try:
        return path.is_symlink() or path.is_junction()
    except OSError:
        return False


def _xml_text(root: ET.Element, tag: str) -> str:
    for child in root:
        if child.tag.lower() == tag:
            return (child.text or "").strip()
    return ""


def _parse_metadata(path: Path) -> dict:
    if path.stat().st_size > MAX_FILE_SIZE:
        raise ValueError("metadata.xml 超出 2 MB")
    root = ET.fromstring(path.read_bytes())
    if root.tag.lower() != "metadata":
        raise ValueError("根节点应为 metadata")
    tags = []
    for node in root.iter():
        if node.tag.lower() != "tag":
            continue
        val = next((v for k, v in node.attrib.items() if k.lower() == "id"), "")
        val = (val or node.text or "").strip()
        if val:
            tags.append(val)
    return {
        "name": _xml_text(root, "name"),
        "directory": _xml_text(root, "directory"),
        "workshop_id": _xml_text(root, "id"),
        "version": _xml_text(root, "version"),
        "tags": list(dict.fromkeys(tags)),
    }


def _find_user(ctx: Context, r: Report) -> Path | None:
    if ctx.user:
        return ctx.user
    try:
        my_games = discovery.documents_path() / "My Games"
        if _is_link(my_games) or not my_games.is_dir():
            return None
        candidates, with_ini = [], []
        for name in USER_DIRS:
            folder = my_games / name
            if _is_link(folder) or not folder.is_dir():
                continue
            ini = folder / "options.ini"
            log = folder / "log.txt"
            has_ini = not _is_link(ini) and ini.is_file()
            has_log = not _is_link(log) and log.is_file()
            if has_ini or has_log:
                candidates.append(folder)
            if has_ini:
                with_ini.append(folder)
    except OSError as exc:
        r.issue("user_dir", str(exc), "", "warning")
        return None
    if not candidates:
        return None
    selected = candidates[0]
    if len(with_ini) > 1:
        r.notes.append(
            f"检测到多个含 options.ini 的用户目录，当前使用 {selected}；可用 --user 显式指定。"
        )
    return selected


def _read_options(ini: Path, r: Report) -> None:
    try:
        if _is_link(ini):
            r.issue("config_read", "options.ini 为符号链接或联接点，已跳过", ini)
            return
        if not ini.is_file():
            return
        r.config = ini
        if ini.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("options.ini 超出 2 MB")
        text = ini.read_text("utf-8-sig")
    except (OSError, UnicodeError, ValueError) as exc:
        r.issue("config_read", str(exc), ini)
        return
    enable_mods = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";", "[")) or "=" not in stripped:
            continue
        key, _, val = stripped.partition("=")
        if key.strip().casefold() != "enablemods":
            continue
        val = re.sub(r"\s+[;#].*$", "", val.strip()).strip().strip('"').strip("'")
        enable_mods = val
    if enable_mods == "0":
        r.issue(
            "mods_disabled_globally",
            "options.ini 中 EnableMods=0，游戏内模组总开关已关闭",
            ini,
            "warning",
        )
        r.notes.append("游戏模组总开关（options.ini 中 EnableMods=0）已关闭，请在游戏 Mods 菜单开启。")
    elif enable_mods is not None and enable_mods != "1":
        r.issue("config_read", f"无法识别的 EnableMods 值: {enable_mods}", ini)


def roots_for(ctx: Context) -> list[Path]:
    """返回允许写入或删除 disable.it 的目录列表。"""
    return [ctx.root / "mods"]


def scan(ctx: Context) -> Report:
    r = Report(ctx)
    if ctx.appid and str(ctx.appid) != APPID:
        r.issue("wrong_appid", f"以撒的结合的 Steam AppID 应为 {APPID}")
        return r

    user = _find_user(ctx, r)
    if user:
        if _is_link(user):
            r.issue("user_dir", "用户目录为符号链接或联接点，已跳过", user)
        else:
            _read_options(user / "options.ini", r)
            log_file = user / "log.txt"
            try:
                if not _is_link(log_file) and log_file.is_file():
                    r.logs.append(log_file)
            except OSError as exc:
                r.issue("log_read", str(exc), log_file)

    mods_dir = ctx.root / "mods"
    writable = False
    ambiguous = False
    deployed_ids: set[str] = set()
    seen_casefold: set[str] = set()

    try:
        mods_is_link = _is_link(mods_dir)
        mods_is_dir = not mods_is_link and mods_dir.is_dir()
    except OSError as exc:
        r.issue("mods_dir", str(exc), mods_dir, "error")
        mods_is_link = False
        mods_is_dir = False

    if mods_is_link:
        r.issue("unsafe_path", "mods 目录为符号链接或联接点，已跳过", mods_dir)
    elif mods_is_dir:
        writable = not ctx.profile
        try:
            entries = sorted(mods_dir.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            r.issue("mods_dir", str(exc), mods_dir, "error")
            entries = []
            writable = False
        for folder in entries:
            try:
                if _is_link(folder) or not folder.is_dir():
                    continue
            except OSError as exc:
                r.issue("mods_dir", str(exc), folder)
                continue

            # 记录已部署目录对应的工坊 ID 后缀，避免重复报告为未同步 download。
            suffix_match = re.search(r"_(\d+)$", folder.name)
            if suffix_match:
                deployed_ids.add(suffix_match.group(1))
            elif folder.name.isdecimal():
                deployed_ids.add(folder.name)

            meta_path = folder / "metadata.xml"
            info = {"name": folder.name, "directory": "", "workshop_id": "", "version": "", "tags": []}
            try:
                if _is_link(meta_path):
                    r.issue("manifest", "metadata.xml 为符号链接或联接点，已跳过", meta_path)
                    continue
                if meta_path.is_file():
                    info = _parse_metadata(meta_path)
                elif not any((folder / marker).exists() for marker in LOCAL_MARKERS):
                    continue
            except (OSError, ValueError, ET.ParseError) as exc:
                r.issue("manifest", str(exc), meta_path)
                continue

            if info["workshop_id"] and info["workshop_id"] != "0":
                deployed_ids.add(info["workshop_id"])

            disable_file = folder / "disable.it"
            try:
                if _is_link(disable_file) or disable_file.is_dir():
                    r.issue("unsafe_disable_marker", "disable.it 不是普通文件", disable_file)
                    ambiguous = True
                    continue
                if disable_file.exists():
                    if disable_file.lstat().st_nlink > 1:
                        r.issue("unsafe_disable_marker", "disable.it 存在硬链接，拒绝修改", disable_file)
                        ambiguous = True
                        continue
                    active = False
                else:
                    active = True
            except OSError as exc:
                r.issue("mod_read", str(exc), disable_file)
                ambiguous = True
                continue

            key = folder.name.casefold()
            if key in seen_casefold:
                r.issue("ambiguous_mod", f"存在大小写重名 Mod 目录: {folder.name}", folder, "error")
                ambiguous = True
            seen_casefold.add(key)

            mod = Mod(
                id=folder.name,
                name=info["name"] or folder.name,
                path=folder,
                version=info["version"],
                active=active,
                source="local",
                metadata={
                    "workshop_id": info["workshop_id"],
                    "directory": info["directory"],
                    "tags": info["tags"],
                },
            )
            r.mods.append(mod)
            if active:
                r.active.append(mod.id)

    try:
        ws_ok = bool(ctx.workshop and not _is_link(ctx.workshop) and ctx.workshop.is_dir())
    except OSError as exc:
        r.issue("workshop_dir", str(exc), ctx.workshop or "")
        ws_ok = False

    if ws_ok:
        try:
            ws_entries = sorted(ctx.workshop.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            r.issue("workshop_dir", str(exc), ctx.workshop)
            ws_entries = []
        has_download = False
        for item_dir in ws_entries:
            try:
                if _is_link(item_dir) or not item_dir.is_dir() or not item_dir.name.isdecimal():
                    continue
            except OSError as exc:
                r.issue("workshop_dir", str(exc), item_dir)
                continue
            item_id = item_dir.name
            if item_id in deployed_ids:
                continue
            info = {
                "name": item_id,
                "directory": "",
                "workshop_id": item_id,
                "version": "",
                "tags": [],
            }
            meta_path = item_dir / "metadata.xml"
            try:
                if not _is_link(meta_path) and meta_path.is_file():
                    parsed = _parse_metadata(meta_path)
                    info["name"] = parsed["name"] or item_id
                    info["directory"] = parsed["directory"]
                    info["workshop_id"] = parsed["workshop_id"] or item_id
                    info["version"] = parsed["version"]
                    info["tags"] = parsed["tags"]
            except (OSError, ValueError, ET.ParseError) as exc:
                r.issue("manifest", str(exc), meta_path)
            if info["workshop_id"] in deployed_ids:
                continue
            if item_id.casefold() in seen_casefold:
                r.issue("ambiguous_mod", f"工坊项 {item_id} 与本地目录重名", item_dir)
                continue
            seen_casefold.add(item_id.casefold())
            r.mods.append(
                Mod(
                    id=item_id,
                    name=info["name"],
                    path=item_dir,
                    version=info["version"],
                    active=False,
                    source="download",
                    metadata={
                        "workshop_id": info["workshop_id"],
                        "directory": info["directory"],
                        "tags": info["tags"],
                    },
                )
            )
            has_download = True
        if has_download:
            r.notes.append("download 仅代表 Steam 工坊下载缓存，须先启动游戏同步到 mods/ 后才可启用。")

    r.writable = writable and not ambiguous
    r.notes.append("以撒通过 mods/ 各子目录下的 disable.it 控制启停，不管理加载顺序。")
    return r


def plan(report: Report, order: list[str]) -> Changes:
    mods = {m.id: m for m in report.mods if m.source != "download"}
    selected = set(order)
    if (
        not report.writable
        or len(selected) != len(order)
        or not selected <= mods.keys()
        or len({m.id.casefold() for m in report.mods}) != len(report.mods)
        or any(m.active is None for m in mods.values())
    ):
        raise ValueError("以撒配置不可写或目标列表存在未知、重复或未同步 Mod")
    files = {}
    for mod in mods.values():
        want_active = mod.id in selected
        marker = mod.path / "disable.it"
        if mod.active and not want_active:
            files[marker] = b""
        elif not mod.active and want_active:
            files[marker] = None
    return Changes(files=files)
