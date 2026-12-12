"""饥荒联机版（Don't Starve Together, AppID 322330）只读深度诊断适配器。"""

from dataclasses import dataclass, field
from pathlib import Path

import discovery
from models import Context, Mod, Report

APPID = "322330"
MAX_FILE_BYTES = 2_000_000

MODINFO_FIELDS = {
    "name",
    "version",
    "api_version",
    "api_version_dst",
    "priority",
    "dst_compatible",
    "all_clients_require_mod",
    "client_only_mod",
    "server_only_mod",
}
BOOL_FIELDS = {
    "dst_compatible",
    "all_clients_require_mod",
    "client_only_mod",
    "server_only_mod",
}
NUM_FIELDS = {"api_version", "api_version_dst", "priority"}
BLOCK_START_KW = {"if", "for", "while", "do", "function"}
EXPR_STOP_KW = {
    "then",
    "else",
    "elseif",
    "end",
    "do",
    "local",
    "return",
    "if",
    "for",
    "while",
    "repeat",
    "until",
    "function",
}
BINARY_OPS = {
    "and",
    "or",
    "..",
    "+",
    "-",
    "*",
    "/",
    "%",
    "^",
    "==",
    "~=",
    "<",
    ">",
    "<=",
    ">=",
}
UNARY_OR_OPEN = {"not", "#", "-", "(", "[", "{", ",", ".", ":"}
LANG_CODES = {
    "zh",
    "zhr",
    "cht",
    "chs",
    "en",
    "tc",
    "sc",
    "ru",
    "ko",
    "jp",
    "ja",
    "fr",
    "de",
    "es",
    "pt",
    "pl",
    "it",
}
ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    '"': '"',
    "'": "'",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
}


@dataclass
class _ClusterState:
    label: str
    path: Path
    master_file: Path
    caves_file: Path
    master_enabled: list[str] = field(default_factory=list)
    caves_enabled: list[str] = field(default_factory=list)
    master_ok: bool = False
    caves_ok: bool = False
    master_present: bool = False
    caves_present: bool = False


def _read_text(path: Path) -> str:
    """安全读取文本文件，限制体积并兼容 UTF-8 BOM 与 GB18030。"""
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("配置文件超过 2 MB")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


def _read_long_bracket(text: str, pos: int) -> tuple[str, int] | None:
    """读取 Lua 长括号块 [[...]] 或 [=[...]=]。"""
    n = len(text)
    if pos >= n or text[pos] != "[":
        return None
    j = pos + 1
    while j < n and text[j] == "=":
        j += 1
    if j >= n or text[j] != "[":
        return None
    eq = j - pos - 1
    start = j + 1
    closing = "]" + "=" * eq + "]"
    end = text.find(closing, start)
    if end == -1:
        content = text[start:]
        next_pos = n
    else:
        content = text[start:end]
        next_pos = end + len(closing)
    if content.startswith("\r\n"):
        content = content[2:]
    elif content.startswith("\n"):
        content = content[1:]
    return content, next_pos


def _read_quoted_string(text: str, pos: int) -> tuple[str, int]:
    """读取 Lua 单引号或双引号字符串。"""
    quote = text[pos]
    n = len(text)
    i = pos + 1
    out: list[str] = []
    while i < n:
        ch = text[i]
        if ch == quote:
            return "".join(out), i + 1
        if ch in ("\r", "\n"):
            return "".join(out), i
        if ch == "\\":
            if i + 1 >= n:
                return "".join(out), i + 1
            nxt = text[i + 1]
            if nxt == "\r" and i + 2 < n and text[i + 2] == "\n":
                out.append("\n")
                i += 3
            elif nxt in ("\r", "\n"):
                out.append("\n")
                i += 2
            elif nxt in ESCAPES:
                out.append(ESCAPES[nxt])
                i += 2
            elif nxt == "z":
                i += 2
                while i < n and text[i] in " \t\r\n":
                    i += 1
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out), i


def _tokenize_lua(text: str) -> list[tuple[str, str]]:
    """纯词法扫描 Lua 源码，剥离注释且不执行任何代码。"""
    tokens: list[tuple[str, str]] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "-" and i + 1 < n and text[i + 1] == "-":
            bracket = _read_long_bracket(text, i + 2) if i + 2 < n and text[i + 2] == "[" else None
            if bracket is not None:
                i = bracket[1]
            else:
                nl = text.find("\n", i + 2)
                i = n if nl == -1 else nl + 1
            continue
        if ch in ('"', "'"):
            val, i = _read_quoted_string(text, i)
            tokens.append(("str", val))
            continue
        if ch == "[":
            bracket = _read_long_bracket(text, i)
            if bracket is not None:
                tokens.append(("str", bracket[0]))
                i = bracket[1]
                continue
            tokens.append(("sym", "["))
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            j = i
            if text[i : i + 2].lower() == "0x":
                j += 2
                while j < n and text[j] in "0123456789abcdefABCDEF":
                    j += 1
            else:
                has_dot = False
                while j < n and (text[j].isdigit() or (text[j] == "." and not has_dot)):
                    if text[j] == ".":
                        if j + 1 < n and text[j + 1] == ".":
                            break
                        has_dot = True
                    j += 1
                if j < n and text[j] in "eE":
                    k = j + 1
                    if k < n and text[k] in "+-":
                        k += 1
                    if k < n and text[k].isdigit():
                        while k < n and text[k].isdigit():
                            k += 1
                        j = k
            tokens.append(("num", text[i:j]))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            tokens.append(("id", text[i:j]))
            i = j
            continue
        two = text[i : i + 2]
        if two in ("==", "~=", "<=", ">=", ".."):
            tokens.append(("sym", two))
            i += 2
            continue
        tokens.append(("sym", ch))
        i += 1
    return tokens


def _parse_number(raw: str) -> int | float | None:
    try:
        if raw.lower().startswith("0x"):
            return int(raw, 16)
        if "." in raw or "e" in raw or "E" in raw:
            val = float(raw)
            return int(val) if val.is_integer() else val
        return int(raw)
    except ValueError:
        return None


def _strip_outer_parens(expr: list[tuple[str, str]]) -> list[tuple[str, str]]:
    while len(expr) >= 2 and expr[0] == ("sym", "(") and expr[-1] == ("sym", ")"):
        depth = 0
        matched = True
        for idx, tok in enumerate(expr):
            if tok == ("sym", "("):
                depth += 1
            elif tok == ("sym", ")"):
                depth -= 1
                if depth == 0 and idx < len(expr) - 1:
                    matched = False
                    break
        if not matched or depth != 0:
            break
        expr = expr[1:-1]
    return expr


def _eval_modinfo_field(key: str, expr: list[tuple[str, str]]):
    expr = _strip_outer_parens(expr)
    if not expr:
        return None
    if key in BOOL_FIELDS:
        if expr == [("id", "true")]:
            return True
        if expr == [("id", "false")]:
            return False
        return None
    if key in NUM_FIELDS:
        if len(expr) == 1 and expr[0][0] == "num":
            return _parse_number(expr[0][1])
        if len(expr) == 2 and expr[0] in (("sym", "-"), ("sym", "+")) and expr[1][0] == "num":
            val = _parse_number(expr[1][1])
            if val is None:
                return None
            return -val if expr[0][1] == "-" else val
        if len(expr) == 1 and expr[0][0] == "str":
            return _parse_number(expr[0][1].strip())
        return None
    # 字符串字段（name / version）
    if len(expr) == 1:
        if expr[0][0] == "str":
            return expr[0][1]
        if expr[0][0] == "num":
            return expr[0][1]
    if all(
        (idx % 2 == 0 and tok[0] in ("str", "num")) or (idx % 2 == 1 and tok == ("sym", ".."))
        for idx, tok in enumerate(expr)
    ):
        return "".join(tok[1] for idx, tok in enumerate(expr) if idx % 2 == 0)
    # 兼容本地化表达式（如 locale == "zh" and "中文" or "English" / ChooseTranslationTable）
    candidates: list[str] = []
    for idx, (kind, val) in enumerate(expr):
        if kind != "str":
            continue
        prev = expr[idx - 1] if idx > 0 else None
        if prev in (("sym", "=="), ("sym", "~=")):
            continue
        cleaned = val.strip()
        if cleaned and cleaned.casefold() not in LANG_CODES:
            candidates.append(cleaned)
    if not candidates:
        return None
    if key == "name":
        non_ascii = [c for c in candidates if not c.isascii()]
        return non_ascii[0] if non_ascii else candidates[0]
    return candidates[0]


def _collect_expr_end(tokens: list[tuple[str, str]], start: int) -> int:
    """确定顶层赋值右值表达式的结束索引（不包含停止位置）。"""
    n = len(tokens)
    i = start
    sub_depth = 0
    while i < n:
        kind, val = tokens[i]
        if kind == "sym" and val in ("(", "{", "["):
            sub_depth += 1
            i += 1
            continue
        if kind == "sym" and val in (")", "}", "]"):
            if sub_depth == 0:
                break
            sub_depth -= 1
            i += 1
            continue
        if sub_depth == 0 and i > start:
            if (kind, val) in (("sym", ";"), ("sym", ",")):
                break
            if kind == "id" and val in EXPR_STOP_KW:
                break
            prev_kind, prev_val = tokens[i - 1]
            is_binary = (kind == "id" and val in ("and", "or")) or (
                kind == "sym" and val in BINARY_OPS
            )
            is_postfix = kind == "sym" and val in (".", ":", "(", "[")
            prev_expects_rhs = (
                prev_val in BINARY_OPS or prev_val in UNARY_OR_OPEN
            )
            if not is_binary and not is_postfix and not prev_expects_rhs:
                break
        i += 1
    return i


def _parse_modinfo(path: Path) -> dict[str, object]:
    """纯文本解析 modinfo.lua 顶层字段，忽略注释与 configuration_options 嵌套表。"""
    tokens = _tokenize_lua(_read_text(path))
    fields: dict[str, object] = {}
    brace_depth = 0
    block_stack: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        kind, val = tokens[i]
        prev = tokens[i - 1] if i > 0 else None
        is_member = prev in (("sym", "."), ("sym", ":"))
        if brace_depth == 0 and kind == "id" and not is_member:
            if val in BLOCK_START_KW:
                block_stack.append("func" if val == "function" else "block")
            elif val == "end" and block_stack:
                block_stack.pop()
        if (
            brace_depth == 0
            and "func" not in block_stack
            and kind == "id"
            and val in MODINFO_FIELDS
            and prev not in (("sym", "."), ("sym", ":"), ("id", "local"))
            and i + 1 < n
            and tokens[i + 1] == ("sym", "=")
        ):
            end = _collect_expr_end(tokens, i + 2)
            parsed = _eval_modinfo_field(val, tokens[i + 2 : end])
            if parsed is not None:
                fields[val] = parsed
            i = end
            continue
        if kind == "sym" and val in ("{", "(", "["):
            brace_depth += 1
        elif kind == "sym" and val in ("}", ")", "]"):
            brace_depth = max(0, brace_depth - 1)
        i += 1
    return fields


def _parse_modoverrides(path: Path) -> tuple[dict[str, bool], list[str]]:
    """精准解析 modoverrides.lua 每个 Mod 表块一级字段中的 enabled 状态。"""
    tokens = _tokenize_lua(_read_text(path))
    if not tokens:
        return {}, []
    root_idx = next((idx for idx, tok in enumerate(tokens) if tok == ("sym", "{")), None)
    if root_idx is None:
        raise ValueError("modoverrides.lua 缺少根配置表")
    entries: dict[str, bool] = {}
    duplicates: list[str] = []
    depth = 1
    i = root_idx + 1
    n = len(tokens)
    while i < n and depth >= 1:
        tok = tokens[i]
        if tok == ("sym", "{"):
            depth += 1
            i += 1
            continue
        if tok == ("sym", "}"):
            depth -= 1
            i += 1
            continue
        if depth == 1:
            mod_id: str | None = None
            after_eq = -1
            if (
                i + 4 < n
                and tok == ("sym", "[")
                and tokens[i + 1][0] == "str"
                and tokens[i + 2] == ("sym", "]")
                and tokens[i + 3] == ("sym", "=")
            ):
                mod_id = tokens[i + 1][1]
                after_eq = i + 4
            elif i + 2 < n and tok[0] == "id" and tokens[i + 1] == ("sym", "="):
                mod_id = tok[1]
                after_eq = i + 2
            if mod_id is not None and after_eq < n and tokens[after_eq] == ("sym", "{"):
                enabled_val = False
                j = after_eq + 1
                depth = 2
                while j < n and depth >= 2:
                    cur = tokens[j]
                    if cur == ("sym", "{"):
                        depth += 1
                        j += 1
                        continue
                    if cur == ("sym", "}"):
                        depth -= 1
                        j += 1
                        continue
                    if (
                        depth == 2
                        and cur == ("id", "enabled")
                        and tokens[j - 1] not in (("sym", "."), ("sym", ":"))
                        and j + 2 < n
                        and tokens[j + 1] == ("sym", "=")
                        and tokens[j + 2][0] == "id"
                        and tokens[j + 2][1] in ("true", "false")
                    ):
                        enabled_val = tokens[j + 2][1] == "true"
                    j += 1
                if mod_id in entries and mod_id not in duplicates:
                    duplicates.append(mod_id)
                entries[mod_id] = enabled_val
                i = j
                continue
        i += 1
    return entries, duplicates


def _parse_modsettings(path: Path) -> list[str]:
    """提取 mods/modsettings.lua 中未注释的 ForceEnableMod 调用目标。"""
    tokens = _tokenize_lua(_read_text(path))
    forced: list[str] = []
    for i in range(len(tokens) - 3):
        if (
            tokens[i] == ("id", "ForceEnableMod")
            and tokens[i + 1] == ("sym", "(")
            and tokens[i + 2][0] == "str"
            and tokens[i + 3] in (("sym", ")"), ("sym", ","))
        ):
            name = tokens[i + 2][1].strip()
            if name and name not in forced:
                forced.append(name)
    return forced


def _resolve_user_dir(ctx: Context, report: Report) -> Path:
    """解析饥荒联机版用户配置目录，支持正式版与 Beta 分支回退提示。"""
    if ctx.user:
        if not ctx.user.is_dir():
            report.issue("user_dir_missing", f"指定的用户目录不存在: {ctx.user}", ctx.user)
        return ctx.user
    klei = discovery.documents_path() / "Klei"
    primary = klei / "DoNotStarveTogether"
    beta = klei / "DoNotStarveTogetherBetaBranch"
    if primary.is_dir():
        if beta.is_dir():
            report.notes.append(
                "同时检测到测试分支目录 DoNotStarveTogetherBetaBranch，如需切换请指定 --user。"
            )
        return primary
    if beta.is_dir():
        report.notes.append(
            "未找到常规用户目录 DoNotStarveTogether，已自动回退到测试分支目录 DoNotStarveTogetherBetaBranch。"
        )
        return beta
    report.notes.append(
        "未找到 Klei 用户目录 DoNotStarveTogether（或 Beta 分支目录），未读取集群启用配置与运行日志，可通过 --user 指定。"
    )
    return primary


def _build_mod(
    mod_id: str, folder: Path, modinfo: Path, source: str, report: Report
) -> Mod | None:
    try:
        fields = _parse_modinfo(modinfo)
    except (OSError, UnicodeError, ValueError) as exc:
        report.issue("manifest_read", str(exc), modinfo)
        return None
    name = str(fields.get("name") or "").strip() or mod_id
    version = str(fields.get("version") or "").strip()
    metadata: dict[str, object] = {}
    for key in (
        "api_version",
        "api_version_dst",
        "priority",
        "dst_compatible",
        "all_clients_require_mod",
        "client_only_mod",
        "server_only_mod",
    ):
        if key in fields:
            metadata[key] = fields[key]
    if "api_version" not in metadata and "api_version_dst" in metadata:
        metadata["api_version"] = metadata["api_version_dst"]
    mod = Mod(mod_id, name, folder, version, source=source, metadata=metadata)
    if metadata.get("dst_compatible") is False:
        report.issue(
            "incompatible_dst",
            f"{mod.id} ({mod.name}) 声明 dst_compatible = false，不兼容饥荒联机版",
            modinfo,
        )
    return mod


def _iter_subdirs(
    base: Path, seen_paths: set[Path], dir_issue: str, report: Report
) -> list[Path]:
    """安全列举直接子目录，跳过符号链接、联接点与已访问路径。"""
    if not base.is_dir():
        return []
    try:
        entries = sorted(base.iterdir(), key=lambda p: p.name.casefold())
    except OSError as exc:
        report.issue(dir_issue, str(exc), base)
        return []
    result: list[Path] = []
    for folder in entries:
        try:
            if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
                continue
            resolved = folder.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
        except OSError as exc:
            report.issue("manifest_read", str(exc), folder)
            continue
        result.append(folder)
    return result


def _scan_mods(ctx: Context, report: Report) -> None:
    """扫描游戏本地 mods 目录与 Steam 工坊目录下的模组。"""
    seen_paths: set[Path] = set()
    for folder in _iter_subdirs(ctx.root / "mods", seen_paths, "mods_dir_read", report):
        modinfo = folder / "modinfo.lua"
        if not modinfo.is_file():
            continue
        mod = _build_mod(folder.name, folder, modinfo, "local", report)
        if mod:
            report.mods.append(mod)

    legacy_count = 0
    if ctx.workshop:
        for folder in _iter_subdirs(ctx.workshop, seen_paths, "workshop_dir_read", report):
            mod_id = f"workshop-{folder.name}"
            modinfo = folder / "modinfo.lua"
            if modinfo.is_file():
                mod = _build_mod(mod_id, folder, modinfo, "workshop", report)
                if mod:
                    report.mods.append(mod)
                continue
            try:
                has_legacy = any(
                    p.is_file() and p.name.casefold().endswith("_legacy.bin")
                    for p in folder.iterdir()
                )
            except OSError as exc:
                report.issue("manifest_read", str(exc), folder)
                continue
            if has_legacy:
                legacy_count += 1
                report.mods.append(
                    Mod(mod_id, mod_id, folder, source="workshop", metadata={"legacy_bin": True})
                )
    if legacy_count:
        report.notes.append(
            f"发现 {legacy_count} 个旧版 *_legacy.bin 工坊归档模组，旧版归档格式无法直接读取明文 modinfo.lua。"
        )


def _discover_clusters(user: Path, report: Report) -> list[tuple[str, Path]]:
    """发现 user/Cluster_* 及 user/<userid>/Cluster_* 目录。"""
    if not user.is_dir():
        return []
    clusters: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    try:
        top_entries = sorted(user.iterdir(), key=lambda p: p.name.casefold())
    except OSError as exc:
        report.issue("user_dir_read", str(exc), user)
        return []
    for entry in top_entries:
        try:
            if not entry.is_dir() or entry.is_symlink() or entry.is_junction():
                continue
            if entry.name.startswith("Cluster_"):
                resolved = entry.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    clusters.append((entry.name, entry))
                continue
            if entry.name.casefold() in {"backup", "client_save", "logs"}:
                continue
            sub_entries = sorted(entry.iterdir(), key=lambda p: p.name.casefold())
        except OSError as exc:
            report.issue("user_dir_read", str(exc), entry)
            continue
        for sub in sub_entries:
            try:
                if not sub.is_dir() or sub.is_symlink() or sub.is_junction():
                    continue
                if sub.name.startswith("Cluster_"):
                    resolved = sub.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        clusters.append((f"{entry.name}/{sub.name}", sub))
            except OSError as exc:
                report.issue("user_dir_read", str(exc), sub)
    return clusters


def _shard_exists(shard_dir: Path) -> bool:
    try:
        if not shard_dir.is_dir():
            return False
        return any(
            (shard_dir / marker).exists()
            for marker in ("modoverrides.lua", "server.ini", "leveldataoverride.lua", "save")
        )
    except OSError:
        return False


def _lookup_mods(
    mod_id: str, exact_map: dict[str, list[Mod]], fold_map: dict[str, list[Mod]]
) -> list[Mod]:
    return exact_map.get(mod_id) or fold_map.get(mod_id.casefold(), [])


def _inspect_cluster(
    label: str,
    cluster_dir: Path,
    exact_map: dict[str, list[Mod]],
    fold_map: dict[str, list[Mod]],
    report: Report,
) -> _ClusterState:
    master_dir = cluster_dir / "Master"
    caves_dir = cluster_dir / "Caves"
    state = _ClusterState(
        label=label,
        path=cluster_dir,
        master_file=master_dir / "modoverrides.lua",
        caves_file=caves_dir / "modoverrides.lua",
        master_present=_shard_exists(master_dir),
        caves_present=_shard_exists(caves_dir),
    )
    for shard, file_path in (("Master", state.master_file), ("Caves", state.caves_file)):
        if not file_path.is_file():
            continue
        try:
            entries, duplicates = _parse_modoverrides(file_path)
        except (OSError, UnicodeError, ValueError) as exc:
            report.issue("config_read", str(exc), file_path)
            continue
        for dup in duplicates:
            report.issue("duplicate_entry", f"[{label}/{shard}] 重复配置条目: {dup}", file_path)
        enabled = [mid for mid, flag in entries.items() if flag]
        for mid in enabled:
            if not _lookup_mods(mid, exact_map, fold_map):
                report.issue(
                    "missing_mod",
                    f"[{label}/{shard}] 启用了未在本地或工坊目录中找到的模组: {mid}",
                    file_path,
                )
        if shard == "Master":
            state.master_enabled = enabled
            state.master_ok = True
        else:
            state.caves_enabled = enabled
            state.caves_ok = True

    if state.master_present and state.caves_present and (state.master_ok or state.caves_ok):
        master_set = set(state.master_enabled)
        caves_set = set(state.caves_enabled)
        for mid in dict.fromkeys([*state.master_enabled, *state.caves_enabled]):
            in_master = mid in master_set
            in_caves = mid in caves_set
            if in_master == in_caves:
                continue
            matches = _lookup_mods(mid, exact_map, fold_map)
            is_client_only = bool(
                matches and all(m.metadata.get("client_only_mod") is True for m in matches)
            )
            if is_client_only:
                continue
            on_shard, off_shard = ("Master", "Caves") if in_master else ("Caves", "Master")
            report.issue(
                "shard_mismatch",
                f"[{label}] 非纯客户端模组 {mid} 在 {on_shard} 启用，但在 {off_shard} 未启用",
                cluster_dir,
            )
    return state


def _select_clusters(
    clusters: list[_ClusterState], profile: str, user: Path, report: Report
) -> tuple[_ClusterState | None, list[_ClusterState]]:
    if not clusters:
        if user.is_dir():
            report.notes.append("未在用户目录发现 Cluster_* 集群配置。")
        return None, []
    prof = profile.strip().replace("\\", "/").strip("/")
    if prof:
        matched = [c for c in clusters if c.label == prof]
        if not matched:
            matched = [c for c in clusters if c.path.name == prof]
        if not matched:
            matched = [c for c in clusters if "/" in c.label and c.label.split("/", 1)[0] == prof]
        if not matched:
            report.issue("profile_not_found", f"未找到与 --profile '{profile}' 匹配的集群配置", user)
            return None, []
        if len(matched) == 1:
            return matched[0], matched
        names = ", ".join(c.label for c in matched)
        report.notes.append(
            f"匹配到多个集群（{names}），当前 active 留空，请通过 --profile <账号目录>/<集群名> 指定唯一集群。"
        )
        return None, matched
    if len(clusters) == 1:
        return clusters[0], clusters
    summary = ", ".join(
        f"{c.label}(Master:{len(c.master_enabled)}/Caves:{len(c.caves_enabled)})"
        for c in clusters
    )
    report.notes.append(
        f"发现 {len(clusters)} 个集群（{summary}），未指定 --profile，active 留空；可通过 --profile 指定集群名查看具体启用清单。"
    )
    return None, clusters


def _collect_logs(user: Path, clusters: list[_ClusterState], report: Report) -> None:
    candidates = [user / "client_log.txt", user / "client_chat_log.txt"]
    for cluster in clusters:
        candidates.append(cluster.path / "Master/server_log.txt")
        candidates.append(cluster.path / "Caves/server_log.txt")
    seen: set[Path] = set()
    for path in candidates:
        try:
            if not path.is_file():
                continue
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in seen:
            seen.add(resolved)
            report.logs.append(path)


def scan(ctx: Context) -> Report:
    """只读扫描饥荒联机版本地/工坊模组、集群配置与运行日志。"""
    r = Report(ctx)
    r.writable = False
    if ctx.appid and str(ctx.appid) != APPID:
        r.issue("wrong_appid", "饥荒联机版的 Steam AppID 应为 322330")
        return r

    user = _resolve_user_dir(ctx, r)
    _scan_mods(ctx, r)

    modsettings = ctx.root / "mods/modsettings.lua"
    if modsettings.is_file():
        try:
            forced = _parse_modsettings(modsettings)
            if forced:
                r.notes.append(
                    f"检测到 mods/modsettings.lua 中存在未注释的 ForceEnableMod 强制启用项: {', '.join(forced)}（会绕过存档 modoverrides.lua 强制加载）。"
                )
        except (OSError, UnicodeError, ValueError) as exc:
            r.issue("config_read", str(exc), modsettings)

    exact_map: dict[str, list[Mod]] = {}
    fold_map: dict[str, list[Mod]] = {}
    for mod in r.mods:
        exact_map.setdefault(mod.id, []).append(mod)
        fold_map.setdefault(mod.id.casefold(), []).append(mod)

    cluster_states = [
        _inspect_cluster(label, cdir, exact_map, fold_map, r)
        for label, cdir in _discover_clusters(user, r)
    ]
    selected, log_clusters = _select_clusters(cluster_states, ctx.profile, user, r)

    if selected:
        r.config = (
            selected.master_file
            if selected.master_file.is_file()
            else (selected.caves_file if selected.caves_file.is_file() else None)
        )
        merged = list(dict.fromkeys([*selected.master_enabled, *selected.caves_enabled]))
        active_list: list[str] = []
        for raw_id in merged:
            matches = _lookup_mods(raw_id, exact_map, fold_map)
            canonical = matches[0].id if len(matches) == 1 else raw_id
            if canonical not in active_list:
                active_list.append(canonical)
        r.active = active_list
        if selected.master_ok or selected.caves_ok:
            active_cf = {mid.casefold() for mid in r.active}
            for mod in r.mods:
                mod.active = mod.id.casefold() in active_cf
            r.notes.append(
                f"已选定集群 {selected.label}（Master 启用 {len(selected.master_enabled)} 项，Caves 启用 {len(selected.caves_enabled)} 项）。"
            )
        else:
            r.notes.append(f"已选定集群 {selected.label}，但未找到有效的 modoverrides.lua。")

    _collect_logs(user, log_clusters if ctx.profile.strip() else cluster_states, r)
    r.notes.append("饥荒联机版适配器当前为只读诊断模式，不自动改写 modoverrides.lua 或 modsettings.lua。")
    r.writable = False
    return r
