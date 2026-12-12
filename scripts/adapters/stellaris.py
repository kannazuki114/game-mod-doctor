"""Stellaris (281990) 只读诊断适配器。启动器会用 launcher-v2.sqlite 覆盖 dlc_load.json。"""

import json
from collections import defaultdict
from pathlib import Path

import discovery
from models import Context, Mod, Report

APPID = "281990"
MAX_MOD_BYTES = 2 * 1024 * 1024
LOG_NAMES = ("error.log", "game.log", "setup.log", "system.log", "exceptions.log")
LIST_KEYS = {"dependencies", "replace_path", "tags"}


def _read_mod_text(path: Path) -> str:
    if path.stat().st_size > MAX_MOD_BYTES:
        raise ValueError("清单超出 2 MB")
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ValueError("非文本 .mod 文件")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def _tokenize(text: str) -> list[tuple[str, str]]:
    """切分 Paradox 文本格式词法单元，支持引号内转义及引号外 # 注释。"""
    tokens: list[tuple[str, str]] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch == "#":
            end = text.find("\n", i)
            i = n if end == -1 else end + 1
        elif ch in "{=}":
            tokens.append((ch, ch))
            i += 1
        elif ch == '"':
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = text[i]
                # 仅还原 \" 与 \\，保留 Windows 单反斜杠路径中的其他字符
                if c == "\\" and i + 1 < n and text[i + 1] in ('"', "\\"):
                    buf.append(text[i + 1])
                    i += 2
                elif c == '"':
                    closed = True
                    i += 1
                    break
                else:
                    buf.append(c)
                    i += 1
            if not closed:
                raise ValueError("引号未闭合")
            tokens.append(("STR", "".join(buf)))
        else:
            start = i
            while i < n and not text[i].isspace() and text[i] not in '{=}#"':
                i += 1
            tokens.append(("ATOM", text[start:i]))
    return tokens


def _read_block(tokens: list[tuple[str, str]], pos: int) -> tuple[list[str], int]:
    """解析 `{ ... }` 列表块并跳过内部嵌套结构。"""
    items: list[str] = []
    while pos < len(tokens):
        kind, val = tokens[pos]
        if kind == "}":
            return items, pos + 1
        if kind == "{":
            _, pos = _read_block(tokens, pos + 1)
        elif kind in ("STR", "ATOM"):
            if pos + 1 < len(tokens) and tokens[pos + 1][0] == "=":
                pos += 2
                if pos < len(tokens) and tokens[pos][0] == "{":
                    _, pos = _read_block(tokens, pos + 1)
                elif pos < len(tokens) and tokens[pos][0] in ("STR", "ATOM"):
                    pos += 1
            else:
                items.append(val)
                pos += 1
        else:
            raise ValueError(f"块内语法异常: {val}")
    raise ValueError("花括号未闭合")


def _parse_paradox_mod(path: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    tokens = _tokenize(_read_mod_text(path))
    if not tokens:
        raise ValueError("空的 .mod 文件")
    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = defaultdict(list)
    pos, n = 0, len(tokens)
    while pos < n:
        kind, key = tokens[pos]
        if kind not in ("ATOM", "STR"):
            raise ValueError(f"意外的标记: {key}")
        if pos + 1 >= n or tokens[pos + 1][0] != "=":
            raise ValueError(f"缺少 '=': {key}")
        pos += 2
        if pos >= n:
            raise ValueError(f"缺少键值: {key}")
        vkind, vval = tokens[pos]
        k = key.casefold()
        if vkind == "{":
            block_items, pos = _read_block(tokens, pos + 1)
            lists[k].extend(item for item in block_items if item)
        elif vkind in ("STR", "ATOM"):
            if k in LIST_KEYS:
                if vval:
                    lists[k].append(vval)
            else:
                scalars[k] = vval
            pos += 1
        else:
            raise ValueError(f"无效的键值类型: {vval}")
    if not scalars and not lists:
        raise ValueError("未解析出有效字段")
    return scalars, lists


def _resolve_target(user: Path, raw: str) -> Path:
    target = Path(raw.strip().replace("\\", "/"))
    return target if target.is_absolute() else (user / target)


def _exists_safe(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _resolve_safe(path: Path) -> Path | None:
    try:
        return path.resolve()
    except OSError:
        return None


def _unique_clean(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))


def _read_dlc_load(report: Report, config_path: Path) -> list[str] | None:
    try:
        data = json.loads(config_path.read_bytes().decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise TypeError("dlc_load.json 顶层必须是 JSON 对象")
        enabled = data.get("enabled_mods")
        if not isinstance(enabled, list) or not all(
            isinstance(item, str) and item.strip() for item in enabled
        ):
            raise ValueError("dlc_load.json 缺少有效的 enabled_mods 列表")
        if "disabled_dlcs" in data and not isinstance(data["disabled_dlcs"], list):
            report.issue("config_format", "disabled_dlcs 字段应为数组", config_path)
        return enabled
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        report.issue("config_read", str(exc), config_path, "error")
        return None


def _scan_mod_files(
    report: Report,
    user: Path,
    workshop_resolved: Path | None,
    enabled_keys: set[str],
    has_config: bool,
):
    mod_dir = user / "mod"
    files: list[Path] = []
    try:
        if mod_dir.is_dir():
            files = sorted(
                p for p in mod_dir.iterdir() if p.suffix.casefold() == ".mod" and p.is_file()
            )
    except OSError as exc:
        report.issue("mod_dir_read", str(exc), mod_dir, "error")

    installed: dict[str, Mod] = {}
    records: list[tuple[Mod, Path, list[tuple[str, str, Path | None]], list[str]]] = []
    present: set[str] = set()
    registered_ws_ids: set[str] = set()
    registered_paths: list[Path] = []

    for file in files:
        mod_id = f"mod/{file.name}"
        key = mod_id.casefold()
        present.add(key)
        try:
            scalars, lists = _parse_paradox_mod(file)
        except (OSError, UnicodeError, ValueError) as exc:
            report.issue(
                "manifest_read", str(exc), file, "error" if key in enabled_keys else "warning"
            )
            continue

        declared_targets: list[tuple[str, str, Path | None]] = []
        existing_target: Path | None = None
        first_target: Path | None = None
        for kind in ("path", "archive"):
            if kind not in scalars:
                continue
            raw_val = scalars[kind].strip()
            target = _resolve_target(user, raw_val) if raw_val else None
            declared_targets.append((kind, raw_val, target))
            if target is not None:
                if first_target is None:
                    first_target = target
                if _exists_safe(target):
                    if existing_target is None:
                        existing_target = target
                    resolved = _resolve_safe(target)
                    if resolved is not None:
                        registered_paths.append(resolved)

        mod_path = existing_target or first_target or file
        remote_id = scalars.get("remote_file_id", "").strip()
        if remote_id:
            registered_ws_ids.add(remote_id.casefold())

        in_workshop = False
        if workshop_resolved is not None:
            for _, _, target in declared_targets:
                resolved = _resolve_safe(target) if target is not None else None
                if resolved is not None and resolved.is_relative_to(workshop_resolved):
                    in_workshop = True
                    break

        source = (
            "workshop"
            if (remote_id or file.name.casefold().startswith("ugc_") or in_workshop)
            else "local"
        )
        mod = Mod(
            id=mod_id,
            name=scalars.get("name", "").strip() or file.stem,
            path=mod_path,
            version=scalars.get("version", "").strip(),
            active=False if has_config else None,
            source=source,
            metadata={
                "supported_version": scalars.get("supported_version", "").strip(),
                "remote_file_id": remote_id,
                "replace_path": _unique_clean(lists.get("replace_path", [])),
                "tags": _unique_clean(lists.get("tags", [])),
                "descriptor": str(file),
            },
        )
        if key in installed:
            report.issue("ambiguous_mod", mod_id, file)
        else:
            installed[key] = mod
        report.mods.append(mod)
        records.append((mod, file, declared_targets, _unique_clean(lists.get("dependencies", []))))

    return installed, records, present, registered_ws_ids, registered_paths


def _apply_enabled(
    report: Report, enabled_entries: list[str] | None, installed: dict[str, Mod], present: set[str]
) -> None:
    if enabled_entries is None:
        return
    seen: set[str] = set()
    for raw_entry in enabled_entries:
        norm = raw_entry.strip().replace("\\", "/")
        key = norm.casefold()
        if key in seen:
            report.issue("duplicate_entry", raw_entry, report.config)
            continue
        seen.add(key)
        mod = installed.get(key)
        if mod is not None:
            mod.active = True
            report.active.append(mod.id)
        elif key not in present:
            report.issue("unknown_entry", raw_entry, report.config, "error")


def _check_missing_and_conflicts(
    report: Report,
    installed: dict[str, Mod],
    records: list[tuple[Mod, Path, list[tuple[str, str, Path | None]], list[str]]],
) -> None:
    by_name: dict[str, list[Mod]] = defaultdict(list)
    for mod, _, _, _ in records:
        if mod.name.strip():
            by_name[mod.name.strip().casefold()].append(mod)

    for mod, desc_file, declared_targets, deps in records:
        sev = "error" if mod.active else "warning"
        for kind, raw_val, target in declared_targets:
            if target is None or not _exists_safe(target):
                shown = raw_val or "<空路径>"
                report.issue(
                    "missing_files",
                    f"{mod.id} 的 {kind} 指向不存在的路径 '{shown}'，工坊文件可能已清理或盘符迁移",
                    desc_file,
                    sev,
                )
        for dep_name in deps:
            matches = [m for m in by_name.get(dep_name.casefold(), []) if m is not mod]
            enabled_matches = [m for m in matches if m.active]
            options = enabled_matches or matches
            if len(options) == 1:
                dep_id = options[0].id
                if dep_id not in mod.requires:
                    mod.requires.append(dep_id)
                # Stellaris 下方覆盖上方，因此依赖项必须排在当前 Mod 之前
                if dep_id not in mod.after:
                    mod.after.append(dep_id)
            elif len(options) > 1:
                report.issue(
                    "ambiguous_dependency",
                    f"{mod.id} 的依赖 '{dep_name}' 匹配到多个 Mod: {', '.join(m.id for m in options)}",
                    desc_file,
                    sev,
                )
            else:
                if dep_name not in mod.requires:
                    mod.requires.append(dep_name)
                if dep_name not in mod.after:
                    mod.after.append(dep_name)

    rp_owners: dict[str, list[Mod]] = defaultdict(list)
    rp_labels: dict[str, str] = {}
    for active_id in report.active:
        mod = installed.get(active_id.casefold())
        if mod is None:
            continue
        seen_in_mod: set[str] = set()
        for raw_rp in mod.metadata.get("replace_path", []):
            cleaned = raw_rp.strip().replace("\\", "/").strip("/")
            key = cleaned.casefold()
            if not key or key in seen_in_mod:
                continue
            seen_in_mod.add(key)
            rp_labels.setdefault(key, cleaned)
            rp_owners[key].append(mod)
    for key, owners in rp_owners.items():
        if len(owners) > 1:
            label = rp_labels[key]
            chain = " -> ".join(f"{m.id} ({m.name})" for m in owners)
            report.issue(
                "replace_path_conflict",
                f"多个已启用 Mod 声明了相同的 replace_path '{label}': {chain}（下方后加载方将屏蔽上方内容）",
                label,
                "warning",
            )


def _scan_unregistered_workshop(
    report: Report,
    workshop: Path | None,
    present: set[str],
    registered_ws_ids: set[str],
    registered_paths: list[Path],
) -> None:
    if not workshop:
        return
    try:
        entries = sorted(workshop.iterdir()) if workshop.is_dir() else []
    except OSError as exc:
        report.issue("workshop_read", str(exc), workshop)
        return

    unregistered = 0
    for sub in entries:
        try:
            if not sub.is_dir() or sub.is_symlink() or sub.is_junction():
                continue
            desc = sub / "descriptor.mod"
            if not desc.is_file():
                continue
            sub_resolved = sub.resolve()
        except OSError as exc:
            report.issue("workshop_read", str(exc), sub)
            continue

        if (
            sub.name.casefold() in registered_ws_ids
            or f"mod/ugc_{sub.name}.mod".casefold() in present
            or any(p == sub_resolved or p.is_relative_to(sub_resolved) for p in registered_paths)
        ):
            continue

        try:
            scalars, lists = _parse_paradox_mod(desc)
        except (OSError, UnicodeError, ValueError) as exc:
            report.issue("manifest_read", str(exc), desc)
            continue

        report.mods.append(
            Mod(
                id=sub.name,
                name=scalars.get("name", "").strip() or sub.name,
                path=sub,
                version=scalars.get("version", "").strip(),
                active=False,
                source="download",
                metadata={
                    "supported_version": scalars.get("supported_version", "").strip(),
                    "remote_file_id": scalars.get("remote_file_id", "").strip() or sub.name,
                    "replace_path": _unique_clean(lists.get("replace_path", [])),
                    "tags": _unique_clean(lists.get("tags", [])),
                    "descriptor": str(desc),
                    "unregistered": True,
                },
            )
        )
        unregistered += 1

    if unregistered:
        report.notes.append(
            f"发现 {unregistered} 个已下载但未在 mod/*.mod 登记的工坊目录（source=download），"
            "请运行启动器刷新映射后再检查。"
        )


def scan(ctx: Context) -> Report:
    r = Report(ctx, writable=False)
    if ctx.appid and str(ctx.appid) != APPID:
        r.issue("wrong_appid", "群星 Stellaris 的 Steam AppID 应为 281990", severity="error")
        return r

    user = ctx.user or (discovery.documents_path() / "Paradox Interactive/Stellaris")
    r.config = user / "dlc_load.json"
    r.notes.append(
        "Paradox Launcher 启动时会由 launcher-v2.sqlite 覆盖 dlc_load.json，"
        "因此本适配器只读诊断并输出排序与修复建议，请通过启动器或 Irony Mod Manager 应用变更。"
    )
    r.notes.append("加载顺序为 dlc_load.json 从上到下，下方覆盖上方，依赖项须排在被依赖项之前。")

    logs_dir = user / "logs"
    for name in LOG_NAMES:
        log_path = logs_dir / name
        try:
            if log_path.is_file():
                r.logs.append(log_path)
        except OSError as exc:
            r.issue("log_read", str(exc), log_path)

    enabled_entries = _read_dlc_load(r, r.config)
    enabled_keys = (
        {entry.strip().replace("\\", "/").casefold() for entry in enabled_entries}
        if enabled_entries is not None
        else set()
    )
    workshop_resolved = _resolve_safe(ctx.workshop) if ctx.workshop else None

    installed, records, present, registered_ws_ids, registered_paths = _scan_mod_files(
        r, user, workshop_resolved, enabled_keys, enabled_entries is not None
    )
    _apply_enabled(r, enabled_entries, installed, present)
    _check_missing_and_conflicts(r, installed, records)
    _scan_unregistered_workshop(r, ctx.workshop, present, registered_ws_ids, registered_paths)

    r.writable = False
    return r
