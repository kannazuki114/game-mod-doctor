"""僵尸毁灭工程（Project Zomboid, Steam AppID 108600）适配器。"""

import re
from codecs import BOM_UTF8
from pathlib import Path

from models import Changes, Context, Mod, Report

APPID = "108600"
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_CONFIG_BYTES = 5 * 1024 * 1024
MAX_LOGS = 20

# 仅以下结构性或配置歧义问题阻断写入；incompatible 警告仍允许通过启停修复。
BLOCKING_ISSUES = {
    "wrong_appid",
    "profile_selection",
    "config_read",
    "config_entry",
    "unknown_entry",
    "duplicate_entry",
    "ambiguous_mod",
    "manifest_read",
}

MODS_BLOCK_RE = re.compile(
    r"(?ms)^([ \t]*mods\b[ \t]*(?:\r?\n[ \t]*)?\{)([^{}]*?)((?:^[ \t]*|(?<=\{)[ \t]*)\})(?=[ \t]*(?:\r?\n|$))"
)


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _has_link_between(base: Path, target: Path) -> bool:
    """检查从 target 向上到 base（含）路径链中是否存在符号链接或目录联接。"""
    cur = target
    while True:
        if _is_link(cur):
            return True
        if cur == base or cur.parent == cur:
            break
        cur = cur.parent
    return False


def _user_dir(ctx: Context) -> Path:
    return (Path(ctx.user) if ctx.user else Path.home() / "Zomboid").absolute()


def _split_ids(value: str) -> list[str]:
    """按逗号或分号拆分 Mod ID 列表，清洗前导反斜杠与首尾空白并保序去重。"""
    items = []
    for raw in re.split(r"[,;]", value):
        cleaned = raw.strip().lstrip("\\").strip()
        if cleaned:
            items.append(cleaned)
    return list(dict.fromkeys(items))


def _find_child_dir(parent: Path, name: str) -> Path | None:
    exact = parent / name
    if exact.is_dir() and not _is_link(exact):
        return exact
    target = name.casefold()
    try:
        for child in sorted(parent.iterdir()):
            if child.name.casefold() == target and child.is_dir() and not _is_link(child):
                return child
    except OSError:
        return None
    return None


def _find_mod_info(folder: Path) -> Path | None:
    exact = folder / "mod.info"
    if exact.is_file() and not _is_link(exact):
        return exact
    try:
        for child in sorted(folder.iterdir()):
            if child.name.casefold() == "mod.info" and child.is_file() and not _is_link(child):
                return child
    except OSError:
        return None
    return None


def _find_variants(mod_dir: Path) -> list[Path]:
    """按 B42 优先顺序收集同一 Mod 目录下的全部 mod.info 变体。"""
    variants = []
    for sub in ("42", "42.0", "common"):
        subdir = _find_child_dir(mod_dir, sub)
        if subdir:
            info = _find_mod_info(subdir)
            if info:
                variants.append(info)
    root_info = _find_mod_info(mod_dir)
    if root_info:
        variants.append(root_info)
    return variants


def _parse_mod_info(
    info_path: Path, mod_dir: Path, variants: list[Path], source: str, workshop_id: str = ""
) -> Mod:
    if _is_link(info_path):
        raise ValueError("拒绝读取符号链接清单")
    if info_path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("mod.info 超出 2 MB 大小限制")
    text = info_path.read_text(encoding="utf-8-sig")

    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = {
        "require": [],
        "loadafter": [],
        "loadbefore": [],
        "incompatible": [],
    }
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", ";", "--")) or "=" not in stripped:
            continue
        raw_key, _, raw_val = stripped.partition("=")
        key = raw_key.strip().casefold()
        val = raw_val.strip()
        if key in lists:
            lists[key].extend(_split_ids(val))
        elif key != "poster":
            # 容忍重复 poster= 行；标量字段保留最新非空值。
            if val or key not in scalars:
                scalars[key] = val

    mod_id = scalars.get("id", "").strip().lstrip("\\").strip() or mod_dir.name
    name = scalars.get("name", "").strip() or mod_id
    version = scalars.get("modversion", "").strip() or scalars.get("version", "").strip()

    metadata: dict = {"variants": [str(p) for p in variants]}
    if workshop_id:
        metadata["workshop_id"] = workshop_id
    if scalars.get("versionmin", "").strip():
        metadata["version_min"] = scalars["versionmin"].strip()
    if scalars.get("versionmax", "").strip():
        metadata["version_max"] = scalars["versionmax"].strip()
    incompatible = list(dict.fromkeys(lists["incompatible"]))
    if incompatible:
        metadata["incompatible"] = incompatible

    return Mod(
        id=mod_id,
        name=name,
        path=mod_dir,
        version=version,
        requires=list(dict.fromkeys(lists["require"])),
        before=list(dict.fromkeys(lists["loadbefore"])),
        after=list(dict.fromkeys(lists["loadafter"])),
        source=source,
        metadata=metadata,
    )


def _iter_mod_dirs(ctx: Context, user: Path, r: Report):
    """产出 (mod_dir, source, workshop_id)，同时兼容本地 mods 与工坊子目录。"""
    local_roots = [user / "mods", Path(ctx.root).absolute() / "mods"]
    for base in local_roots:
        if not base.is_dir() or _is_link(base):
            continue
        try:
            children = sorted(base.iterdir())
        except OSError as exc:
            r.issue("manifest_read", str(exc), base)
            continue
        for mod_dir in children:
            if mod_dir.is_dir() and not _is_link(mod_dir):
                yield mod_dir, "local", ""

    if ctx.workshop and ctx.workshop.is_dir() and not _is_link(ctx.workshop):
        try:
            items = sorted(ctx.workshop.iterdir())
        except OSError as exc:
            r.issue("manifest_read", str(exc), ctx.workshop)
            return
        for item_dir in items:
            if not item_dir.is_dir() or _is_link(item_dir):
                continue
            mods_root = _find_child_dir(item_dir, "mods")
            if not mods_root:
                continue
            try:
                submods = sorted(mods_root.iterdir())
            except OSError as exc:
                r.issue("manifest_read", str(exc), mods_root)
                continue
            for mod_dir in submods:
                if mod_dir.is_dir() and not _is_link(mod_dir):
                    yield mod_dir, "steam_workshop", item_dir.name


def _resolve_config(ctx: Context, user: Path) -> tuple[Path | None, str | None]:
    profile = (ctx.profile or "").strip()
    if not profile:
        return (user / "mods/default.txt").absolute(), None

    rel = Path(profile.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        return None, f"无效的存档 profile 路径: {profile}"

    saves = user / "Saves"
    if not saves.is_dir() or _is_link(saves):
        return None, "未找到 Saves 存档目录"

    # 若以 mods.txt 结尾则直接拼接，否则视为存档目录拼入 /mods.txt。
    direct = saves / rel if rel.name.casefold() == "mods.txt" else saves / rel / "mods.txt"
    if not _has_link_between(saves, direct) and direct.is_file():
        return direct.absolute(), None

    matches: list[Path] = []
    seen_real: set[Path] = set()
    target_norm = rel.as_posix().casefold()
    for pattern in ("*/mods.txt", "*/*/mods.txt"):
        try:
            found = sorted(saves.glob(pattern))
        except OSError:
            continue
        for candidate in found:
            if _has_link_between(saves, candidate) or not candidate.is_file():
                continue
            rel_dir = candidate.parent.relative_to(saves).as_posix().casefold()
            if candidate.parent.name.casefold() == target_norm or rel_dir == target_norm:
                real = candidate.resolve()
                if real not in seen_real:
                    seen_real.add(real)
                    matches.append(candidate.absolute())

    if len(matches) == 1:
        return matches[0], None
    return None, f"Saves 下匹配到 {len(matches)} 个 mods.txt，请指定唯一的存档路径或名称"


def roots_for(ctx: Context) -> list[Path]:
    """返回允许写入配置修改的父目录列表，供 doctor.py 事务沙盒校验使用。"""
    if ctx.appid and str(ctx.appid) != APPID:
        raise ValueError("僵尸毁灭工程的 Steam AppID 应为 108600")
    cfg, err = _resolve_config(ctx, _user_dir(ctx))
    if err or cfg is None:
        raise ValueError(err or "无法确定僵尸毁灭工程配置文件路径")
    return [cfg.parent]


def _parse_mods_block(text: str) -> tuple[re.Match[str], list[tuple[str, str]], str]:
    """精确解析唯一的 mods { ... } 块，返回匹配对象、条目列表及已有缩进。"""
    matches = list(MODS_BLOCK_RE.finditer(text))
    if len(matches) != 1:
        raise ValueError(f"配置文件应精确包含 1 个 mods 块，实际匹配 {len(matches)} 个")
    match = matches[0]
    body = match.group(2)
    if "{" in body or "}" in body:
        raise ValueError("mods 块内部存在意外花括号，拒绝解析或写入")

    entries: list[tuple[str, str]] = []
    indent = ""
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        if "=" not in stripped:
            raise ValueError(f"无法识别的 mods 块行: {stripped[:120]}")
        key, _, val = stripped.partition("=")
        if key.strip().casefold() != "mod":
            raise ValueError(f"mods 块包含未知字段: {stripped[:120]}")
        raw_entry = val.strip()
        if raw_entry.endswith(","):
            raw_entry = raw_entry[:-1].strip()
        norm = raw_entry.lstrip("\\").strip()
        if not norm:
            raise ValueError(f"mods 块包含空 Mod ID: {stripped[:120]}")
        if not indent:
            indent = line[: len(line) - len(line.lstrip(" \t"))]
        entries.append((raw_entry, norm))

    return match, entries, indent or "\t"


def _collect_logs(user: Path) -> list[Path]:
    candidates: list[Path] = []
    console = user / "console.txt"
    if console.is_file() and not _is_link(console):
        candidates.append(console)

    logs_dir = user / "Logs"
    if logs_dir.is_dir() and not _is_link(logs_dir):
        try:
            log_files = [
                p
                for p in sorted(logs_dir.glob("*.txt"))
                if p.is_file() and not _is_link(p)
            ]
        except OSError:
            log_files = []
        dated = []
        for p in log_files:
            try:
                dated.append((p.stat().st_mtime_ns, p.name, p))
            except OSError:
                continue
        dated.sort(key=lambda row: (row[0], row[1]), reverse=True)
        candidates.extend(row[2] for row in dated[:MAX_LOGS])

    sortable = []
    for p in candidates:
        try:
            sortable.append((p.stat().st_mtime_ns, p.name, p))
        except OSError:
            continue
    sortable.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in sortable]


def scan(ctx: Context) -> Report:
    r = Report(ctx)
    if ctx.appid and str(ctx.appid) != APPID:
        r.issue("wrong_appid", "僵尸毁灭工程的 Steam AppID 应为 108600", severity="error")
        return r

    user = _user_dir(ctx)
    r.logs = _collect_logs(user)
    r.notes.append(
        "同一 Mod 目录同时存在 B42（42/、42.0/、common/）与 B41（根 mod.info）时优先采用 42/mod.info，"
        "其余变体记入 metadata.variants。"
    )
    r.notes.append(
        "已兼容 B42 配置条目的前导反斜杠（\\）并按去前导 \\ 归一化匹配 Mod ID；写回时保留已有条目原写。"
    )

    seen_dirs: set[Path] = set()
    installed: dict[str, Mod] = {}
    counts: dict[str, int] = {}
    for mod_dir, source, workshop_id in _iter_mod_dirs(ctx, user, r):
        try:
            real_dir = mod_dir.resolve()
        except OSError as exc:
            r.issue("manifest_read", str(exc), mod_dir)
            continue
        if real_dir in seen_dirs:
            continue
        seen_dirs.add(real_dir)

        variants = _find_variants(mod_dir)
        if not variants:
            continue
        chosen = variants[0]
        try:
            mod = _parse_mod_info(chosen, mod_dir, variants, source, workshop_id)
        except (OSError, UnicodeError, ValueError) as exc:
            r.issue("manifest_read", str(exc), chosen)
            continue

        key = mod.id.casefold()
        is_template = (
            source == "local"
            and mod_dir.name.casefold() == "examplemod"
            and key == "examplemod"
        )
        if is_template:
            mod.metadata["template"] = True
            r.mods.append(mod)
            continue
        counts[key] = counts.get(key, 0) + 1
        if key in installed:
            r.issue("ambiguous_mod", f"{mod.id} 存在多个实例", mod_dir)
        else:
            installed[key] = mod
        r.mods.append(mod)

    cfg, err = _resolve_config(ctx, user)
    if err or cfg is None:
        r.issue("profile_selection", err or "无法匹配存档配置", user / "Saves", "error")
        return r
    r.config = cfg

    try:
        if _is_link(cfg) or _is_link(cfg.parent):
            raise ValueError("配置文件或父目录为符号链接，拒绝读取")
        if cfg.stat().st_size > MAX_CONFIG_BYTES:
            raise ValueError("配置文件超出 5 MB 大小限制")
        text = cfg.read_text(encoding="utf-8-sig")
        _, entries, _ = _parse_mods_block(text)
    except (OSError, UnicodeError, ValueError) as exc:
        r.issue("config_read", str(exc), cfg, "error")
        return r

    seen_active: set[str] = set()
    for raw_entry, norm in entries:
        key = norm.casefold()
        mod = installed.get(key)
        if key in seen_active:
            r.issue("duplicate_entry", raw_entry, cfg, "error")
        seen_active.add(key)
        if not mod:
            r.issue("unknown_entry", raw_entry, cfg, "error")
        r.active.append(mod.id if mod else norm)

    for mod in r.mods:
        if mod.metadata.get("template"):
            mod.active = False
            continue
        key = mod.id.casefold()
        if counts.get(key, 0) == 1:
            mod.active = key in seen_active
        elif key not in seen_active:
            mod.active = False

    # 检测两个已启用 Mod 之间声明的 incompatible 冲突，仅提示警告，不阻断写入修复。
    active_by_key = {mod.id.casefold(): mod for mod in r.mods if mod.active is True}
    reported_pairs: set[tuple[str, str]] = set()
    for mod in active_by_key.values():
        src_key = mod.id.casefold()
        for target in mod.metadata.get("incompatible", []):
            dst_key = target.casefold()
            if dst_key == src_key or dst_key not in active_by_key:
                continue
            pair = (min(src_key, dst_key), max(src_key, dst_key))
            if pair in reported_pairs:
                continue
            reported_pairs.add(pair)
            other = active_by_key[dst_key]
            r.issue(
                "incompatible",
                f"{mod.id} 与 {other.id} 存在 incompatible 冲突声明",
                mod.path,
                "warning",
            )

    r.writable = not any(issue["code"] in BLOCKING_ISSUES for issue in r.issues)
    return r


def plan(report: Report, order: list[str]) -> Changes:
    non_tpl = [m for m in report.mods if not m.metadata.get("template")]
    mods = {m.id: m for m in non_tpl}
    folded_order = {x.casefold() for x in order}
    if (
        not report.writable
        or not report.config
        or len(order) != len(set(order))
        or len(folded_order) != len(order)
        or not set(order) <= mods.keys()
        or len({m.id.casefold() for m in non_tpl}) != len(non_tpl)
    ):
        raise ValueError("僵尸毁灭工程配置或目标排序列表存在歧义")

    cfg = report.config
    if _is_link(cfg) or _is_link(cfg.parent):
        raise ValueError("拒绝写入符号链接配置文件")
    raw = cfg.read_bytes()
    if len(raw) > MAX_CONFIG_BYTES:
        raise ValueError("配置文件超出大小限制")

    prefix = BOM_UTF8 if raw.startswith(BOM_UTF8) else b""
    newline_bytes = b"\r\n" if b"\r\n" in raw or b"\n" not in raw else b"\n"
    newline = newline_bytes.decode("ascii")
    text = raw[len(prefix) :].decode("utf-8")

    match, entries, indent = _parse_mods_block(text)
    raw_by_key = {norm.casefold(): raw_entry for raw_entry, norm in entries}

    if order:
        rendered = [
            f"{indent}mod = {raw_by_key.get(mod_id.casefold(), mod_id)},{newline}"
            for mod_id in order
        ]
        new_body = newline + "".join(rendered)
    elif match.group(2) == "":
        new_body = ""
    else:
        new_body = newline

    start, end = match.span(2)
    updated = text[:start] + new_body + text[end:]
    return Changes(files={cfg: prefix + updated.encode("utf-8")})
