"""tModLoader, Steam app 1281930."""

import io
import json
import os
import re
import stat
import struct
import zlib
from collections import defaultdict
from pathlib import Path

import discovery
from models import Changes, Context, Mod, Report

_LIST_TAGS = frozenset(
    {
        "dllReferences",
        "modReferences",
        "weakReferences",
        "sortAfter",
        "sortBefore",
        "buildIgnores",
    }
)
_STR_TAGS = frozenset(
    {
        "author",
        "version",
        "displayName",
        "homepage",
        "description",
        "eacPath",
        "modSource",
        "buildVersion",
        "side",
    }
)
_FLAG_TAGS = frozenset(
    {
        "noCompile",
        "!hideCode",
        "!hideResources",
        "includeSource",
        "includePDB",
        "playableOnPreview",
        "translationMod",
    }
)
_ALL_TAGS = _LIST_TAGS | _STR_TAGS | _FLAG_TAGS
_SIDE_ENUM = {0: "Both", 1: "Client", 2: "Server", 3: "NoSync"}
_MAX_INFO_BYTES = 16 * 1024 * 1024


def _user_dir(ctx: Context) -> Path:
    """解析 tModLoader 用户目录。"""
    return ctx.user or (discovery.documents_path() / "My Games/Terraria/tModLoader")


def roots_for(ctx: Context) -> list[Path]:
    """返回允许事务性写入的目录白名单。"""
    return [_user_dir(ctx) / "Mods"]


def _is_link(path: Path) -> bool:
    """检测路径是否为符号链接或 Windows 重解析点。"""
    try:
        info = path.lstat()
    except OSError:
        return False
    return bool(
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _read_exact(stream: io.BufferedIOBase | io.BytesIO, n: int) -> bytes:
    """从二进制流精确读取 n 个字节，不足则抛出 EOFError。"""
    if n < 0:
        raise ValueError("读取字节数不能为负数")
    data = stream.read(n)
    if len(data) != n:
        raise EOFError("二进制流意外截断")
    return data


def _read_7bit(stream: io.BufferedIOBase | io.BytesIO) -> int:
    """读取 .NET BinaryWriter 风格的 7-bit 变长整数。"""
    val = 0
    shift = 0
    for _ in range(5):
        byte = _read_exact(stream, 1)[0]
        val |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return val
        shift += 7
    raise ValueError("无效的 7-bit 变长整数")


def _read_string(stream: io.BufferedIOBase | io.BytesIO, limit: int) -> str:
    """读取带 7-bit 长度前缀的 UTF-8 字符串。"""
    length = _read_7bit(stream)
    if length < 0 or length > limit:
        raise ValueError("字符串长度越界")
    return _read_exact(stream, length).decode("utf-8")


def _looks_like_tag_boundary(buf: bytes, pos: int) -> bool:
    """探测偏移处是否为 Info 流结束符或合法已知 Tag。"""
    if pos == len(buf):
        return True
    if pos > len(buf):
        return False
    if buf[pos] == 0:
        return True
    probe = io.BytesIO(buf[pos : pos + 64])
    try:
        return _read_string(probe, 64) in _ALL_TAGS
    except (EOFError, ValueError, UnicodeError):
        return False


def _parse_info(info_bytes: bytes) -> dict:
    """解析 .tmod 内嵌 Info 二进制 Tag-Value 流，遇未知 Tag 或越界立即安全停止。"""
    info: dict = {}
    stream = io.BytesIO(info_bytes)
    size = len(info_bytes)
    while stream.tell() < size:
        try:
            tag = _read_string(stream, size - stream.tell())
            if not tag:
                break
            if tag in _LIST_TAGS:
                items = []
                while True:
                    val = _read_string(stream, size - stream.tell())
                    if not val:
                        break
                    items.append(val)
                info[tag] = items
            elif tag == "side":
                pos = stream.tell()
                if pos >= size:
                    break
                first = info_bytes[pos]
                if first in _SIDE_ENUM:
                    # 兼容老版本 1 字节枚举与新版本长度前缀字符串
                    if _looks_like_tag_boundary(info_bytes, pos + 1):
                        stream.seek(pos + 1)
                        info["side"] = _SIDE_ENUM[first]
                        continue
                    if first > 0 and _looks_like_tag_boundary(info_bytes, pos + 1 + first):
                        info["side"] = _read_string(stream, size - pos)
                        continue
                    stream.seek(pos + 1)
                    info["side"] = _SIDE_ENUM[first]
                    continue
                info["side"] = _read_string(stream, size - pos)
            elif tag in _STR_TAGS:
                info[tag] = _read_string(stream, size - stream.tell())
            elif tag in _FLAG_TAGS:
                info[tag] = True
            else:
                break
        except (EOFError, ValueError, UnicodeError):
            break
    return info


def _parse_tmod(path: Path, source: str) -> Mod:
    """解析 .tmod 头部与 Info 元数据并构造 Mod 对象。"""
    file_size = path.stat().st_size
    with path.open("rb") as stream:
        if _read_exact(stream, 4) != b"TMOD":
            raise ValueError("缺少 TMOD 文件头魔数")
        tml_version = _read_string(stream, file_size)
        _read_exact(stream, 20 + 256 + 4)  # 跳过 SHA1(20)、签名(256)与数据长度(4)
        mod_name = _read_string(stream, file_size)
        if not mod_name.strip():
            raise ValueError("模组内部名为空")
        mod_ver = _read_string(stream, file_size)
        count = struct.unpack("<i", _read_exact(stream, 4))[0]
        if count < 0 or count * 9 > file_size:
            raise ValueError(f"无效的文件条目数: {count}")
        offset = 0
        info_entry = None
        for _ in range(count):
            fname = _read_string(stream, file_size)
            ulen, clen = struct.unpack("<ii", _read_exact(stream, 8))
            if ulen < 0 or clen < 0:
                raise ValueError(f"无效的文件块长度: {fname}")
            if fname == "Info" and info_entry is None:
                info_entry = (offset, ulen, clen)
            offset += clen
        info: dict = {}
        if info_entry is not None:
            rel_off, ulen, clen = info_entry
            if ulen > _MAX_INFO_BYTES or clen > _MAX_INFO_BYTES:
                raise ValueError("Info 数据块过大")
            data_start = stream.tell()
            if data_start + rel_off + clen > file_size:
                raise EOFError("Info 数据块越界")
            stream.seek(data_start + rel_off)
            chunk = _read_exact(stream, clen)
            if ulen == clen:
                info_bytes = chunk
            else:
                dec = zlib.decompressobj(-15)
                info_bytes = dec.decompress(chunk, _MAX_INFO_BYTES)
                if len(info_bytes) >= _MAX_INFO_BYTES and dec.unconsumed_tail:
                    raise ValueError("Info 解压后超出上限")
                if not dec.eof:
                    raise zlib.error("Info deflate 流不完整")
            info = _parse_info(info_bytes)

    display = (info.get("displayName") or "").strip() or mod_name
    version = mod_ver.strip() or (info.get("version") or "").strip()
    meta: dict = {}
    if tml_version:
        meta["tMLVersion"] = tml_version
    for key in ("author", "side", "buildVersion", "homepage", "modSource"):
        if info.get(key):
            meta[key] = info[key]
    for key in ("weakReferences", "dllReferences"):
        if info.get(key):
            meta[key] = list(info[key])
    for key in _FLAG_TAGS:
        if info.get(key):
            meta[key] = True

    mod = Mod(mod_name, display, path, version, source=source, metadata=meta)
    for ref in info.get("modReferences", ()):
        dep, sep, min_ver = ref.partition("@")
        dep = dep.strip()
        if not dep:
            continue
        if dep not in mod.requires:
            mod.requires.append(dep)
        if sep and min_ver.strip():
            mod.minimum[dep] = min_ver.strip()
    for dep in info.get("sortAfter", ()):
        name = dep.split("@", 1)[0].strip()
        if name and name not in mod.after:
            mod.after.append(name)
    for dep in info.get("sortBefore", ()):
        name = dep.split("@", 1)[0].strip()
        if name and name not in mod.before:
            mod.before.append(name)
    return mod


def _part_ver(part: str) -> tuple[int, tuple[int, ...]]:
    """提取路径目录段中的版本号元组，确保排序键同构可比。"""
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+)*)", part.strip())
    if match:
        return (1, tuple(int(n) for n in match.group(1).split(".")))
    return (0, tuple(int(n) for n in re.findall(r"\d+", part)))


def _tmod_sort_key(item_dir: Path, path: Path) -> tuple:
    """生成按路径版本号降序选取主包的排序键。"""
    rel = path.relative_to(item_dir)
    return (tuple(_part_ver(part) for part in rel.parts[:-1]), rel.as_posix())


def _iter_tmods(root: Path) -> list[Path]:
    """安全遍历工坊条目目录下的 .tmod 文件，不追踪任何链接。"""
    found = []
    if not root.is_dir() or _is_link(root):
        return found
    for current, dirs, files in os.walk(root):
        folder = Path(current)
        dirs[:] = sorted(d for d in dirs if not _is_link(folder / d))
        for name in sorted(files):
            if name.lower().endswith(".tmod"):
                candidate = folder / name
                if candidate.is_file() and not _is_link(candidate):
                    found.append(candidate)
    return found


def scan(ctx: Context) -> Report:
    """扫描 tModLoader 本地与工坊模组、enabled.json 及日志。"""
    r = Report(ctx)
    if ctx.appid and str(ctx.appid) != "1281930":
        r.issue("wrong_appid", "tModLoader 的 Steam AppID 应为 1281930")
        return r

    user = _user_dir(ctx)
    mods_dir = user / "Mods"
    r.config = mods_dir / "enabled.json"
    r.notes.append("enabled.json 仅控制启停；实际加载顺序由 tModLoader 按 .tmod 内部声明自动排序。")

    # 只读取游戏根目录 tModLoader-Logs 下的 .log，不追踪 user/Logs.lnk
    log_dir = ctx.root / "tModLoader-Logs"
    if log_dir.is_dir() and not _is_link(log_dir):
        r.logs = [p for p in sorted(log_dir.glob("*.log")) if p.is_file() and not _is_link(p)]

    installed: dict[str, list[Mod]] = defaultdict(list)
    seen_paths: set[Path] = set()

    def register(mod: Mod) -> None:
        key = mod.id.casefold()
        if key in installed:
            r.issue("ambiguous_mod", mod.id, mod.path)
        installed[key].append(mod)
        r.mods.append(mod)

    if mods_dir.is_dir() and not _is_link(mods_dir):
        for path in sorted(mods_dir.glob("*.tmod")):
            if not path.is_file() or _is_link(path):
                continue
            resolved = path.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                register(_parse_tmod(path, "local"))
            except (OSError, ValueError, UnicodeError, struct.error, zlib.error) as exc:
                r.issue("mod_read", str(exc), path)

    if ctx.workshop and ctx.workshop.is_dir() and not _is_link(ctx.workshop):
        for item_dir in sorted(ctx.workshop.iterdir()):
            if not item_dir.is_dir() or _is_link(item_dir):
                continue
            tmods = _iter_tmods(item_dir)
            if not tmods:
                continue
            ranked = sorted(tmods, key=lambda p: _tmod_sort_key(item_dir, p), reverse=True)
            main_tmod = ranked[0]
            resolved = main_tmod.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                mod = _parse_tmod(main_tmod, "steam_workshop")
            except (OSError, ValueError, UnicodeError, struct.error, zlib.error) as exc:
                r.issue("mod_read", str(exc), main_tmod)
                continue
            mod.metadata["workshop_id"] = item_dir.name
            if len(ranked) > 1:
                mod.metadata["other_versions"] = [
                    p.relative_to(item_dir).as_posix() for p in ranked[1:]
                ]
            wjson = item_dir / "workshop.json"
            if wjson.is_file() and not _is_link(wjson):
                try:
                    wdata = json.loads(wjson.read_text(encoding="utf-8-sig"))
                    if not isinstance(wdata, dict):
                        raise TypeError("workshop.json 应为 JSON 对象")
                    if "Tags" in wdata:
                        mod.metadata["Tags"] = wdata["Tags"]
                    if "SteamEntryId" in wdata:
                        mod.metadata["SteamEntryId"] = wdata["SteamEntryId"]
                except (OSError, UnicodeError, ValueError, TypeError) as exc:
                    r.issue("workshop_meta", str(exc), wjson)
            register(mod)

    if _is_link(mods_dir) or _is_link(r.config):
        r.issue("config_read", "配置文件路径包含符号链接或重解析点", r.config)
        return r
    try:
        if r.config.stat().st_size > _MAX_INFO_BYTES:
            raise ValueError("配置文件过大")
        raw_cfg = json.loads(r.config.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        r.issue("config_read", str(exc), r.config)
        return r
    if not isinstance(raw_cfg, list) or not all(isinstance(x, str) and x.strip() for x in raw_cfg):
        r.issue("config_read", "enabled.json 应为非空字符串数组", r.config)
        return r

    seen_active: set[str] = set()
    for entry in raw_cfg:
        key = entry.casefold()
        if key in seen_active:
            r.issue("duplicate_entry", entry, r.config)
        seen_active.add(key)
        matches = installed.get(key, [])
        if not matches or all(m.id != entry for m in matches):
            r.issue("unknown_entry", entry, r.config)
        elif len(matches) == 1:
            matches[0].active = True
        r.active.append(entry)

    for mod in r.mods:
        if len(installed[mod.id.casefold()]) > 1:
            mod.active = None
        elif mod.active is None:
            mod.active = False

    if ctx.profile:
        r.issue("profile_unsupported", "tModLoader 不支持指定 --profile 多档案")
    r.writable = not r.issues
    return r


def plan(report: Report, order: list[str]) -> Changes:
    """生成写入 enabled.json 的变更计划。"""
    mods = {m.id: m for m in report.mods}
    if (
        not report.writable
        or not report.config
        or not all(isinstance(x, str) for x in order)
        or len(order) != len({x.casefold() for x in order})
        or not set(order) <= mods.keys()
        or len({m.id.casefold() for m in report.mods}) != len(report.mods)
    ):
        raise ValueError("tModLoader 配置或目标列表存在歧义")
    return Changes({report.config: (json.dumps(order, ensure_ascii=False, indent=2) + "\n").encode()})
