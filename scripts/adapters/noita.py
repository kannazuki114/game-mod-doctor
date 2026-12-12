"""Noita (Steam 881100) 模组扫描、诊断与 mod_config.xml 可逆排序及启停。"""

from codecs import BOM_UTF8
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from models import Changes, Context, Mod, Report

APPID = "881100"
MAX_XML_BYTES = 5_000_000


def _user_dir(ctx: Context) -> Path:
    return Path(ctx.user) if ctx.user else (Path.home() / "AppData/LocalLow/Nolla_Games_Noita")


def _save_dir(ctx: Context) -> Path:
    user = _user_dir(ctx)
    profile = ctx.profile or "save00"
    if Path(profile).name != profile or profile in (".", ".."):
        raise ValueError(f"无效存档槽位: {profile}")
    return user / profile


def roots_for(ctx: Context) -> list[Path]:
    """返回允许事务写入的目录列表。"""
    return [_save_dir(ctx)]


def _read_xml(path: Path) -> ET.Element:
    if path.stat().st_size > MAX_XML_BYTES:
        raise ValueError("XML 文件超出大小限制")
    return ET.fromstring(path.read_text("utf-8-sig"))


def _attrs(node: ET.Element) -> dict[str, str]:
    return {k.lower(): v for k, v in node.attrib.items()}


def _read_mod_id(folder: Path, report: Report) -> str:
    id_file = folder / "mod_id.txt"
    if not id_file.is_file():
        return ""
    try:
        for line in id_file.read_text("utf-8-sig").splitlines():
            text = line.strip()
            if text:
                return text
    except (OSError, UnicodeError) as exc:
        report.issue("mod_id", str(exc), id_file)
    return ""


def _read_compatibility(folder: Path, report: Report) -> str:
    compat_file = folder / "compatibility.xml"
    if not compat_file.is_file():
        return ""
    try:
        root = _read_xml(compat_file)
    except (OSError, UnicodeError, ET.ParseError, ValueError) as exc:
        report.issue("compatibility", str(exc), compat_file)
        return ""
    attrs = _attrs(root)
    return (attrs.get("version_built_with") or root.findtext("version_built_with") or "").strip()


def _parse_entry(file: Path, source: str, report: Report) -> dict:
    root = _read_xml(file)
    if root.tag.lower() != "mod":
        raise ValueError("mod.xml 根节点应为 Mod")
    data = _attrs(root)
    folder = file.parent
    workshop_id = folder.name if source == "steam_workshop" else ""
    raw_mod_id = _read_mod_id(folder, report) if source == "steam_workshop" else folder.name
    logical = raw_mod_id or folder.name
    display_name = (data.get("name") or "").strip() or logical
    tags = [t.strip() for t in data.get("tags", "").split(",") if t.strip()]
    no_api_restrictions = data.get("request_no_api_restrictions", "0").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    metadata = {
        "config_name": logical,
        "description": (data.get("description") or "").strip(),
        "request_no_api_restrictions": no_api_restrictions,
        "tags": tags,
        "version_built_with": _read_compatibility(folder, report),
    }
    if source == "steam_workshop":
        metadata["workshop_item_id"] = workshop_id
    return {
        "source": source,
        "folder": folder,
        "logical": logical,
        "has_mod_id": bool(raw_mod_id),
        "workshop_id": workshop_id,
        "display_name": display_name,
        "version": (data.get("version") or "").strip(),
        "metadata": metadata,
    }


def _collect_mods(ctx: Context, report: Report) -> None:
    raw_entries = []
    paths = set()
    for base, source in ((Path(ctx.root) / "mods", "local"), (ctx.workshop, "steam_workshop")):
        if not base:
            continue
        base_path = Path(base)
        try:
            files = sorted(base_path.glob("*/mod.xml"))
        except OSError as exc:
            report.issue("scan", str(exc), base_path)
            continue
        for file in files:
            try:
                resolved = file.resolve()
                if not file.is_file() or resolved in paths:
                    continue
                paths.add(resolved)
                raw_entries.append(_parse_entry(file, source, report))
            except (OSError, UnicodeError, ET.ParseError, ValueError) as exc:
                report.issue("manifest", str(exc), file)

    local_counts = Counter(e["logical"].casefold() for e in raw_entries if e["source"] == "local")
    all_counts = Counter(e["logical"].casefold() for e in raw_entries)
    used_ids: set[str] = set()

    for entry in raw_entries:
        logical = entry["logical"]
        wid = entry["workshop_id"]
        if entry["source"] == "local":
            mod_id = logical
            if local_counts[mod_id.casefold()] > 1:
                report.issue("ambiguous_mod", f"本地模组 ID 存在大小写冲突: {mod_id}", entry["folder"])
        else:
            conflict = logical.casefold() in local_counts or all_counts[logical.casefold()] > 1
            if not entry["has_mod_id"]:
                mod_id = f"workshop:{wid}" if conflict else wid
            elif conflict:
                mod_id = f"{logical}:{wid}"
            else:
                mod_id = logical
            if mod_id.casefold() in used_ids:
                report.issue("ambiguous_mod", f"模组 ID 存在歧义: {mod_id}", entry["folder"])
        used_ids.add(mod_id.casefold())
        report.mods.append(
            Mod(
                id=mod_id,
                name=entry["display_name"],
                path=entry["folder"],
                version=entry["version"],
                active=False,
                source=entry["source"],
                metadata=entry["metadata"],
            )
        )


def _match_index(mods: list[Mod]) -> tuple[dict[str, Mod], dict[str, Mod], dict[str, Mod]]:
    workshop_by_wid = {}
    local_exact = {}
    local_fold = {}
    for mod in mods:
        if mod.source == "steam_workshop":
            wid = mod.metadata.get("workshop_item_id")
            if wid:
                workshop_by_wid[wid] = mod
        elif mod.source == "local":
            local_exact[mod.id] = mod
            local_fold.setdefault(mod.id.casefold(), mod)
    return workshop_by_wid, local_exact, local_fold


def _match_config_elem(
    elem: ET.Element,
    workshop_by_wid: dict[str, Mod],
    local_exact: dict[str, Mod],
    local_fold: dict[str, Mod],
) -> tuple[str, str, str, Mod | None]:
    if elem.tag.lower() != "mod":
        raise ValueError(f"mod_config.xml 包含非 Mod 元素: <{elem.tag}>")
    attrs = _attrs(elem)
    enabled = attrs.get("enabled", "").strip()
    if enabled not in {"0", "1"}:
        raise ValueError(f"mod_config.xml 条目缺少有效 enabled 属性: {attrs.get('name', '')}")
    name = attrs.get("name", "").strip()
    wid = (attrs.get("workshop_item_id") or "0").strip() or "0"
    if wid != "0":
        return enabled, name, wid, workshop_by_wid.get(wid)
    if not name:
        raise ValueError("mod_config.xml 本地条目缺少 name 属性")
    mod = local_exact.get(name) or local_fold.get(name.casefold())
    return enabled, name, wid, mod


def scan(ctx: Context) -> Report:
    """扫描 Noita 本地、工坊模组及指定槽位的 mod_config.xml。"""
    r = Report(ctx)
    if ctx.appid and str(ctx.appid) != APPID:
        r.issue("wrong_appid", "Noita 的 Steam AppID 应为 881100", severity="error")
        return r

    log_file = Path(ctx.root) / "logger.txt"
    try:
        if log_file.is_file():
            r.logs = [log_file]
    except OSError as exc:
        r.issue("log", str(exc), log_file)

    _collect_mods(ctx, r)

    try:
        save_dir = _save_dir(ctx)
    except ValueError as exc:
        r.issue("config", str(exc), _user_dir(ctx), "error")
        return r
    r.config = save_dir / "mod_config.xml"

    try:
        config_root = _read_xml(r.config)
        if config_root.tag.lower() != "mods":
            raise ValueError("mod_config.xml 根节点应为 Mods")
        workshop_by_wid, local_exact, local_fold = _match_index(r.mods)
        seen_mods: set[str] = set()
        for elem in config_root:
            enabled, name, wid, mod = _match_config_elem(
                elem, workshop_by_wid, local_exact, local_fold
            )
            if mod:
                if mod.id in seen_mods:
                    r.issue("duplicate_entry", mod.id, r.config)
                    continue
                seen_mods.add(mod.id)
                if enabled == "1":
                    mod.active = True
                    r.active.append(mod.id)
            elif enabled == "1":
                label = f"{name} (workshop:{wid})" if wid != "0" and name else (wid if wid != "0" else name)
                r.issue("unknown_entry", label, r.config)
                r.active.append(name or wid)
    except (OSError, UnicodeError, ET.ParseError, ValueError) as exc:
        r.issue("config", str(exc), r.config, "error")
        return r

    unsafe = [m.id for m in r.mods if m.active and m.metadata.get("request_no_api_restrictions")]
    if unsafe:
        r.notes.append(
            "已启用模组请求解除沙箱限制 (request_no_api_restrictions): " + ", ".join(unsafe)
        )
    r.notes.append("mod_config.xml 从上到下依次加载，靠后模组可覆盖靠前条目或追加 Lua 脚本。")

    blocking = {"unknown_entry", "duplicate_entry", "ambiguous_mod"}
    r.writable = not any(i["severity"] == "error" or i["code"] in blocking for i in r.issues)
    return r


def plan(report: Report, order: list[str]) -> Changes:
    """生成重排及启停后的 mod_config.xml 变更计划。"""
    mods = {m.id: m for m in report.mods}
    enabled = set(order)
    if (
        not report.writable
        or not report.config
        or len(enabled) != len(order)
        or not enabled <= mods.keys()
        or len({m.id.casefold() for m in report.mods}) != len(report.mods)
    ):
        raise ValueError("Noita 配置或目标模组列表存在歧义")

    cfg = report.config
    raw = cfg.read_bytes()
    newline = "\r\n" if b"\r\n" in raw or b"\n" not in raw else "\n"
    prefix = BOM_UTF8 if raw.startswith(BOM_UTF8) else b""
    root = ET.fromstring(raw.decode("utf-8-sig"))
    if root.tag.lower() != "mods":
        raise ValueError("mod_config.xml 根节点应为 Mods")

    workshop_by_wid, local_exact, local_fold = _match_index(report.mods)
    existing_by_id: dict[str, dict[str, str]] = {}
    preserved_disabled: list[tuple[str | None, dict[str, str]]] = []
    for elem in root:
        _, _, _, mod = _match_config_elem(elem, workshop_by_wid, local_exact, local_fold)
        attrib = {("enabled" if k.lower() == "enabled" else k): v for k, v in elem.attrib.items()}
        if mod:
            if mod.id in existing_by_id:
                raise ValueError(f"mod_config.xml 存在重复模组条目: {mod.id}")
            existing_by_id[mod.id] = attrib
        preserved_disabled.append((mod.id if mod else None, attrib))

    new_root = ET.Element("Mods")
    for mod_id in order:
        if mod_id in existing_by_id:
            attrib = dict(existing_by_id[mod_id])
            attrib["enabled"] = "1"
        else:
            mod = mods[mod_id]
            attrib = {
                "enabled": "1",
                "name": mod.metadata.get("config_name", mod.id),
                "settings_fold_open": "0",
                "workshop_item_id": mod.metadata.get("workshop_item_id", "0"),
            }
        ET.SubElement(new_root, "Mod", attrib)

    for matched_id, old_attrib in preserved_disabled:
        if matched_id is not None and matched_id in enabled:
            continue
        attrib = dict(old_attrib)
        attrib["enabled"] = "0"
        ET.SubElement(new_root, "Mod", attrib)

    ET.indent(new_root, space="  ")
    text = ET.tostring(new_root, encoding="unicode") + "\n"
    if newline != "\n":
        text = text.replace("\n", newline)
    result = prefix + text.encode("utf-8")
    check_root = ET.fromstring(result.decode("utf-8-sig"))
    if check_root.tag.lower() != "mods":
        raise ValueError("生成的 mod_config.xml 无效")
    return Changes({cfg: result})
