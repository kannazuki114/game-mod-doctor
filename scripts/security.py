"""Offline, read-only static malware & trojan auditor for game mods.

Never executes, imports, or mutates inspected files. Pure Python 3.13+ stdlib.
"""

from __future__ import annotations

import hashlib
import ipaddress
import math
import os
import re
import struct
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from logs import clean

MAX_FILES = 50_000
MAX_TEXT_BYTES = 4 * 1024 * 1024
MAX_BIN_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20_000
MAX_ARCHIVE_MEMBER = 16 * 1024 * 1024
MAX_ARCHIVE_TOTAL = 32 * 1024 * 1024
BOMB_RATIO = 100
BOMB_MIN_UNCOMPRESSED = 4 * 1024 * 1024

SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "info": 3}

HIGH_RISK_EXTS = {
    ".exe",
    ".scr",
    ".com",
    ".pif",
    ".bat",
    ".cmd",
    ".ps1",
    ".psm1",
    ".vbs",
    ".vbe",
    ".jse",
    ".hta",
    ".msi",
    ".msp",
    ".lnk",
    ".reg",
    ".wsf",
    ".wsh",
}

BINARY_EXTS = {".dll", ".exe", ".scr", ".com", ".asi", ".pyd", ".so", ".dylib"}
ARCHIVE_EXTS = {".zip", ".jar", ".tmod"}
EXEC_SCRIPT_EXTS = {
    ".lua",
    ".ps1",
    ".psm1",
    ".bat",
    ".cmd",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".hta",
    ".py",
    ".cs",
    ".sh",
}
DATA_TEXT_EXTS = {".xml", ".json", ".ini", ".cfg", ".txt", ".lps", ".mod"}
SCRIPT_EXTS = EXEC_SCRIPT_EXTS | DATA_TEXT_EXTS
MEDIA_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".webp",
    ".ico",
    ".dds",
    ".tga",
    ".xnb",
    ".tex",
    ".ogg",
    ".wav",
    ".mp3",
    ".flac",
    ".mp4",
    ".webm",
    ".avi",
    ".ttf",
    ".otf",
    ".woff",
    ".woff2",
    ".fbx",
    ".obj",
    ".mesh",
    ".anim",
    ".unity3d",
    ".assets",
    ".bank",
    ".fsb",
    ".pdb",
    ".meta",
    ".rawimg",
}

DOUBLE_EXT_RE = re.compile(
    r"\.(?:png|jpg|jpeg|gif|bmp|webp|txt|md|pdf|zip|ogg|wav|mp3|json|xml|lua)"
    r"\.(?:exe|bat|cmd|ps1|vbs|vbe|scr|com|pif|lnk|hta|js|jse|msi)$",
    re.IGNORECASE,
)

# C 级快速子串预筛：覆盖全部检测规则关键词，避免误跳过有效载荷
FAST_PREFILTER_TOKENS = (
    "http://",
    "https://",
    "webhook",
    "telegram",
    "powershell",
    "pwsh",
    "invoke-expression",
    "iex",
    "invoke-webrequest",
    "downloadstring",
    "downloadfile",
    "downloaddata",
    "urldownloadtofile",
    "internetopenurl",
    "mshta",
    "certutil",
    "bitsadmin",
    "regsvr32",
    "chrome",
    "edge",
    "firefox",
    "leveldb",
    "login data",
    "local state",
    "loginusers",
    "cryptunprotectdata",
    "protecteddata",
    "exodus.wallet",
    "electrum",
    "wallet.dat",
    "nkbihfbe",
    "mppreference",
    "amsiscanbuffer",
    "etweventwrite",
    "virtualalloc",
    "writeprocessmemory",
    "createremotethread",
    "ntcreatethreadex",
    "queueuserapc",
    "setthreadcontext",
    "currentversion\\run",
    "currentversion/run",
    "schtasks",
    "programs\\startup",
    "processstartinfo",
    "process.start",
    "process::start",
    "shellexecute",
    "winexec",
    "processbuilder",
    "java/lang/runtime",
    "os.execute",
    "io.popen",
    "loadlib",
    "ffi.load",
    "assembly.load",
    "assembly::load",
    "urlclassloader",
    "defineclass",
    "frombase64string",
    "base64",
    "atob",
    "loadstring",
    "load(",
    "eval(",
    "exec(",
    "\\x",
)
FAST_PREFILTER_BYTES = tuple(t.encode("ascii") for t in FAST_PREFILTER_TOKENS)

EXEC_URL_EXTS = (".exe", ".ps1", ".bat", ".cmd", ".vbs", ".dll", ".msi", ".scr", ".hta", ".zip")

ASCII_STR_RE = re.compile(rb"[\x20-\x7e]{4,512}")
UTF16_STR_RE = re.compile(rb"(?:[\x20-\x7e]\x00){4,512}")

URL_RE = re.compile(r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]{4,240}", re.IGNORECASE)

BENIGN_DOMAIN_SUFFIXES = (
    "github.com",
    "githubusercontent.com",
    "github.io",
    "gitlab.com",
    "gitee.com",
    "nuget.org",
    "visualstudio.com",
    "nexusmods.com",
    "steamcommunity.com",
    "steampowered.com",
    "steamstatic.com",
    "thunderstore.io",
    "smapi.io",
    "tmodloader.net",
    "terraria.org",
    "curseforge.com",
    "modrinth.com",
    "klei.com",
    "paradoxplaza.com",
    "fandom.com",
    "wikipedia.org",
    "w3.org",
    "xmlsoap.org",
    "schemas.openxmlformats.org",
    "microsoft.com",
    "msdn.com",
    "unity3d.com",
    "unity.com",
    "godotengine.org",
    "bilibili.com",
    "qq.com",
    "patreon.com",
    "ko-fi.com",
    "discord.gg",
    "discord.com",
    "discordapp.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "apache.org",
    "mozilla.org",
    "gnu.org",
    "creativecommons.org",
    "opensource.org",
    "example.com",
    "localhost",
)

SUSPICIOUS_HOST_SUFFIXES = (
    "pastebin.com",
    "paste.ee",
    "hastebin.com",
    "ghostbin.com",
    "transfer.sh",
    "catbox.moe",
    "gofile.io",
    "anonfiles.com",
    "ngrok.io",
    "ngrok-free.app",
    "trycloudflare.com",
    "workers.dev",
    "bit.ly",
    "tinyurl.com",
)

# --- 高置信度恶意特征 ---
WEBHOOK_RE = re.compile(
    r"https?://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+"
    r"|discord(?:app)?\.com/api/webhooks"
    r"|https?://api\.telegram\.org/bot[0-9A-Za-z:_-]*",
    re.IGNORECASE,
)

STEALER_PATH_RE = re.compile(
    r"(?:Google[/\\]Chrome|Microsoft[/\\]Edge|BraveSoftware[/\\]Brave-Browser|Opera Software[/\\]Opera)"
    r"[/\\]User Data(?:[/\\][^\r\n\"']{0,60}(?:Login Data|Local State|Web Data|Cookies))?"
    r"|Mozilla[/\\]Firefox[/\\]Profiles"
    r"|discord(?:canary|ptb)?[/\\]Local Storage[/\\]leveldb"
    r"|Steam[/\\]config[/\\]loginusers\.vdf"
    r"|Exodus[/\\]exodus\.wallet"
    r"|Electrum[/\\]wallets"
    r"|nkbihfbeogaeaoehlefnkodbefgpgknn"
    r"|Atomic[/\\]Local Storage",
    re.IGNORECASE,
)

DPAPI_RE = re.compile(r"\bCryptUnprotectData\b|\bProtectedData\.Unprotect\b")
DEFENDER_EVASION_RE = re.compile(
    r"\b(?:Add|Set)-MpPreference\b[^\r\n]{0,120}(?:ExclusionPath|DisableRealtimeMonitoring|DisableIOAVProtection)"
    r"|\bAmsiScanBuffer\b",
    re.IGNORECASE,
)
INJECT_ALLOC_RE = re.compile(r"\bVirtualAlloc(?:Ex)?\b")
INJECT_WRITE_RE = re.compile(r"\bWriteProcessMemory\b")
INJECT_EXEC_RE = re.compile(r"\b(?:CreateRemoteThread|NtCreateThreadEx|QueueUserAPC|SetThreadContext)\b")

PS_OBFUSCATED_RE = re.compile(
    r"(?:powershell|pwsh)(?:\.exe)?[^\r\n\"']{0,160}"
    r"(?:-(?:e|en|enc|encodedcommand)\s+[A-Za-z0-9+/=]{16,}"
    r"|-w(?:indowstyle)?\s+hidden"
    r"|Invoke-Expression|\biex\s*\(|DownloadString\s*\(|DownloadFile\s*\()",
    re.IGNORECASE,
)
PS_CRADLE_RE = re.compile(
    r"(?:Invoke-Expression|\biex\b)[^\r\n]{0,140}(?:DownloadString|DownloadData|Invoke-WebRequest|FromBase64String)"
    r"|(?:DownloadString|DownloadData|Invoke-WebRequest)[^\r\n]{0,140}(?:Invoke-Expression|\biex\b)",
    re.IGNORECASE,
)
LOLBIN_RE = re.compile(
    r"\bmshta(?:\.exe)?\s+https?://"
    r"|\bcertutil(?:\.exe)?[^\r\n]{0,80}-urlcache"
    r"|\bbitsadmin(?:\.exe)?[^\r\n]{0,80}(?:/transfer|/download)"
    r"|\bregsvr32(?:\.exe)?[^\r\n]{0,80}scrobj\.dll",
    re.IGNORECASE,
)

PERSISTENCE_RE = re.compile(
    r"Software[/\\]Microsoft[/\\]Windows[/\\]CurrentVersion[/\\]Run(?:Once)?\b"
    r"|\bschtasks(?:\.exe)?\s+/create\b"
    r"|Microsoft[/\\]Windows[/\\]Start Menu[/\\]Programs[/\\]Startup",
    re.IGNORECASE,
)

# --- 行为原语（用于组合判定与降噪） ---
PROC_START_RE = re.compile(
    r"\bProcessStartInfo\b|\bProcess::Start\b|\bProcess\.Start\b|\bShellExecute[AW]?\b|\bWinExec\b"
)
SHELL_ARG_RE = re.compile(
    r"\b(?:cmd\.exe|powershell(?:\.exe)?|pwsh(?:\.exe)?|wscript(?:\.exe)?|cscript(?:\.exe)?|"
    r"mshta(?:\.exe)?|rundll32(?:\.exe)?|CreateNoWindow)\b",
    re.IGNORECASE,
)
JAVA_EXEC_RE = re.compile(r"java/lang/ProcessBuilder|java/lang/Runtime[^\r\n]{0,80}exec")
LUA_EXEC_RE = re.compile(
    r"\bos\.execute\s*\(|\bio\.popen\s*\(|\bpackage\.loadlib\s*\(|\bffi\.load\s*\("
)
NET_DOWNLOAD_RE = re.compile(
    r"\b(?:WebClient|DownloadFile|DownloadData|DownloadString|HttpClient|HttpWebRequest|"
    r"URLDownloadToFile|InternetOpenUrl|Invoke-WebRequest)\b"
)
REFLECT_LOAD_RE = re.compile(
    r"\bAssembly::Load\b|\bAssembly\.Load(?:From|File)?\b|\bURLClassLoader\b|\bdefineClass\b"
)
BASE64_DECODE_RE = re.compile(r"\bFromBase64String\b|\bBase64\.getDecoder\b|\batob\s*\(")

LONG_B64_RE = re.compile(r"[A-Za-z0-9+/]{512,}={0,2}")
HEX_ESC_RE = re.compile(r"(?:\\x[0-9a-fA-F]{2}){48,}")
DYN_EVAL_RE = re.compile(r"\b(?:loadstring|load|eval|exec|Invoke-Expression)\s*\(")

RECOMMENDATIONS = {
    "critical": "高危特征命中：请勿启动游戏；先通过 plan/apply 停用该 Mod（或移出目录），核验 SHA-256 并使用逆向反编译复核调用链路。",
    "high": "高度可疑：建议先暂停启用该 Mod，对照 SHA-256 与作者官方发布包，必要时联动逆向工具反编译确认具体代码逻辑。",
    "medium": "中等风险提示：存在高权限或非常规行为特征，请确认该 Mod 来源可靠且功能确实需要相应能力。",
    "info": "常规信息提示：常见于版本检查、框架反射或主页跳转，通常为良性行为。",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _vt_url(digest: str) -> str:
    return f"https://www.virustotal.com/gui/file/{digest}"


def _entropy(text: str) -> float:
    if not text:
        return 0.0
    counts = Counter(text)
    total = len(text)
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


def _is_pe(data: bytes) -> bool:
    if len(data) < 64 or data[:2] != b"MZ":
        return False
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    return pe_off + 4 <= len(data) and data[pe_off : pe_off + 4] == b"PE\x00\x00"


def _is_pe_file(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if size < 64:
            return False
        with path.open("rb") as f:
            head = f.read(min(size, 4096))
            if head[:2] != b"MZ":
                return False
            pe_off = struct.unpack_from("<I", head, 0x3C)[0]
            if pe_off + 4 <= len(head):
                return head[pe_off : pe_off + 4] == b"PE\x00\x00"
            if pe_off + 4 <= size and pe_off < 1024 * 1024:
                f.seek(pe_off)
                return f.read(4) == b"PE\x00\x00"
    except OSError:
        return False
    return False


def _read_bounded_bytes(path: Path, limit: int) -> tuple[bytes, bool]:
    size = path.stat().st_size
    if size <= limit:
        return path.read_bytes(), False
    half = limit // 2
    with path.open("rb") as f:
        head = f.read(half)
        f.seek(max(size - half, half))
        tail = f.read(half)
    return head + b"\n" + tail, True


def _extract_binary_text(data: bytes, include_utf16: bool = True) -> str:
    parts = [m.group().decode("ascii", "ignore") for m in ASCII_STR_RE.finditer(data)]
    if include_utf16:
        parts.extend(m.group().decode("utf-16-le", "ignore") for m in UTF16_STR_RE.finditer(data))
    return "\n".join(parts)


def _decode_text(raw: bytes) -> str:
    """Decode script/text payloads across UTF-16 BOM, raw UTF-16LE, UTF-8-SIG, and GB18030."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    sample = raw[:400]
    if len(sample) >= 8 and sample.count(b"\x00") > len(sample) // 4:
        return raw.decode("utf-16-le", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030", "replace")


def _needs_deep_scan(raw: bytes) -> bool:
    low = raw.lower()
    return any(tok in low for tok in FAST_PREFILTER_BYTES)


def _needs_deep_scan_text(text: str) -> bool:
    low = text.lower()
    return any(tok in low for tok in FAST_PREFILTER_TOKENS)


def _is_exec_url(url: str) -> bool:
    try:
        path = (urlparse(url).path or "").lower()
    except ValueError:
        return False
    return path.endswith(EXEC_URL_EXTS)


def _classify_url(url: str) -> str:
    """Return 'benign', 'suspicious', or 'other'."""
    if WEBHOOK_RE.search(url):
        return "webhook"
    try:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return "other"
    if not host:
        return "other"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_private or ip.is_unspecified or ip.is_link_local:
            return "benign"
        return "suspicious"
    except ValueError:
        pass
    if any(host == s or host.endswith("." + s) for s in SUSPICIOUS_HOST_SUFFIXES):
        return "suspicious"
    if any(host == s or host.endswith("." + s) for s in BENIGN_DOMAIN_SUFFIXES):
        return "benign"
    return "other"


def _snippet(text: str, match: re.Match, radius: int = 40) -> str:
    start = max(0, match.start() - radius)
    end = min(len(text), match.end() + radius)
    raw = text[start:end].replace("\r", " ").replace("\n", " ")
    return clean(raw)[:200]


def _analyze_text(text: str, kind: str, is_noita_unrestricted: bool = False) -> list[tuple[str, str, str, str]]:
    """Return list of (severity, rule, category, evidence) for a text/extracted-strings payload."""
    hits: list[tuple[str, str, str, str]] = []
    seen_rules: set[str] = set()

    def add(sev: str, rule: str, cat: str, ev: str) -> None:
        if rule not in seen_rules:
            seen_rules.add(rule)
            hits.append((sev, rule, cat, clean(ev)[:200]))

    m = WEBHOOK_RE.search(text)
    if m:
        add("critical", "exfil_webhook", "stealer", _snippet(text, m))

    m_steal = STEALER_PATH_RE.search(text)
    if m_steal:
        add("critical", "credential_theft_path", "stealer", _snippet(text, m_steal))

    m_dpapi = DPAPI_RE.search(text)
    if m_dpapi:
        sev = "critical" if m_steal else "high"
        add(sev, "dpapi_decrypt", "stealer", _snippet(text, m_dpapi))

    m_evade = DEFENDER_EVASION_RE.search(text)
    if m_evade:
        add("critical", "av_evasion", "evasion", _snippet(text, m_evade))

    if INJECT_ALLOC_RE.search(text) and INJECT_WRITE_RE.search(text) and INJECT_EXEC_RE.search(text):
        m_inj = INJECT_EXEC_RE.search(text)
        add("critical", "process_injection_api", "evasion", _snippet(text, m_inj))

    m_ps = PS_OBFUSCATED_RE.search(text) or PS_CRADLE_RE.search(text)
    if m_ps:
        add("critical", "powershell_obfuscated", "dropper", _snippet(text, m_ps))

    m_lol = LOLBIN_RE.search(text)
    if m_lol:
        add("critical", "lolbin_download_exec", "dropper", _snippet(text, m_lol))

    m_pers = PERSISTENCE_RE.search(text)
    if m_pers and kind != "data":
        add("high", "persistence_autostart", "persistence", _snippet(text, m_pers))

    # URL 分类
    urls = URL_RE.findall(text)
    suspicious_urls = []
    exec_other_urls = []
    benign_urls = []
    for u in urls[:200]:
        cls = _classify_url(u)
        if cls == "suspicious":
            suspicious_urls.append(u)
        elif cls == "other":
            if _is_exec_url(u):
                exec_other_urls.append(u)
        elif cls == "benign":
            benign_urls.append(u)

    has_net = bool(NET_DOWNLOAD_RE.search(text))
    risky_download_urls = suspicious_urls or exec_other_urls

    # 进程执行判定（严格区分打开网页 vs 命令行执行；纯数据/文案文件不报代码执行）
    m_proc = PROC_START_RE.search(text) if kind != "data" else None
    m_shell = SHELL_ARG_RE.search(text) if kind != "data" else None
    if m_proc:
        if m_shell and has_net and risky_download_urls:
            add("critical", "download_and_exec", "dropper", f"{_snippet(text, m_proc)} | {risky_download_urls[0]}")
        elif m_shell:
            add("high", "process_exec_shell", "execution", f"{_snippet(text, m_proc)} | {_snippet(text, m_shell)}")
        elif has_net and risky_download_urls:
            add("critical", "download_and_exec", "dropper", f"{_snippet(text, m_proc)} | {risky_download_urls[0]}")
        else:
            add("info", "process_start_benign", "execution", _snippet(text, m_proc))

    # Java 进程执行
    if kind == "java_class":
        m_j = JAVA_EXEC_RE.search(text)
        if m_j:
            if m_shell or (has_net and risky_download_urls):
                add("critical" if risky_download_urls else "high", "java_runtime_exec", "execution", _snippet(text, m_j))
            else:
                add("medium", "java_runtime_exec", "execution", _snippet(text, m_j))

    # Lua 危险调用
    if kind == "lua":
        m_lua = LUA_EXEC_RE.search(text)
        if m_lua:
            sev = "critical" if (is_noita_unrestricted or risky_download_urls) else "high"
            add(sev, "lua_os_exec", "execution", _snippet(text, m_lua))

    # 反射内存加载 + Base64 / 下载组合
    m_ref = REFLECT_LOAD_RE.search(text) if kind != "data" else None
    if m_ref:
        if BASE64_DECODE_RE.search(text):
            sev = "critical" if (has_net and risky_download_urls) else "high"
            add(sev, "reflective_base64_load", "evasion", _snippet(text, m_ref))
        elif has_net and risky_download_urls:
            add("critical", "download_and_exec", "dropper", f"{_snippet(text, m_ref)} | {risky_download_urls[0]}")
        else:
            add("info", "reflective_load_benign", "evasion", _snippet(text, m_ref))

    # 脚本高熵 Base64 / 十六进制字节码混淆
    if kind in ("lua", "script"):
        if DYN_EVAL_RE.search(text):
            m_b64 = LONG_B64_RE.search(text)
            if m_b64 and _entropy(m_b64.group()[:1024]) >= 5.4:
                add("high", "obfuscated_payload_exec", "obfuscation", f"high-entropy base64 ({len(m_b64.group())} chars) + dynamic eval")
            m_hex = HEX_ESC_RE.search(text)
            if m_hex:
                add("high", "hex_bytecode_exec", "obfuscation", _snippet(text, m_hex))

    # 可疑公网 IP / 匿名托管外链
    if suspicious_urls:
        add("medium", "suspicious_url", "network", suspicious_urls[0])
    elif has_net and benign_urls:
        add("info", "benign_network_check", "network", benign_urls[0])

    return hits


def _read_tmod_table(path: Path) -> tuple[list[tuple[str, int, int, int]], int, int]:
    """Stream-parse TMOD entry table without loading media payloads into memory.

    Returns (entries, total_entry_count, data_start_offset).
    """
    file_size = path.stat().st_size
    if file_size < 300:
        return [], 0, 0

    def read_exact(stream, n: int) -> bytes:
        buf = stream.read(n)
        if len(buf) != n:
            raise EOFError("truncated tmod")
        return buf

    def read_str(stream) -> str:
        shift = length = 0
        for _ in range(5):
            byte = read_exact(stream, 1)[0]
            length |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                break
            shift += 7
        else:
            raise ValueError("invalid 7-bit int")
        if length < 0 or length > min(file_size, 1024 * 1024):
            raise ValueError("invalid string length")
        return read_exact(stream, length).decode("utf-8", "replace")

    try:
        with path.open("rb") as f:
            if read_exact(f, 4) != b"TMOD":
                return [], 0, 0
            read_str(f)
            read_exact(f, 20 + 256 + 4)
            read_str(f)
            read_str(f)
            cnt = struct.unpack("<i", read_exact(f, 4))[0]
            if cnt < 0:
                return [], 0, 0
            if cnt > 100_000:
                return [], cnt, 0
            raw_meta: list[tuple[str, int, int]] = []
            for idx in range(cnt):
                name = read_str(f)
                ulen, clen = struct.unpack("<ii", read_exact(f, 8))
                if idx < MAX_ARCHIVE_ENTRIES:
                    raw_meta.append((name, ulen, clen))
            data_start = f.tell()
            entries: list[tuple[str, int, int, int]] = []
            rel_cursor = 0
            for name, ulen, clen in raw_meta:
                if clen < 0 or ulen < 0 or data_start + rel_cursor + clen > file_size:
                    break
                entries.append((name, rel_cursor, ulen, clen))
                rel_cursor += clen
            return entries, cnt, data_start
    except (OSError, EOFError, ValueError, struct.error):
        return [], 0, 0


class _Auditor:
    def __init__(self, full: bool = False):
        self.full = full
        self.findings: list[dict] = []
        self._dedupe: set[tuple[str, str, str]] = set()
        self._sha_cache: dict[Path, str] = {}
        self.files_scanned = 0
        self.skipped_large = 0
        self.capped = False

    def _file_sha(self, path: Path) -> str:
        if path not in self._sha_cache:
            self._sha_cache[path] = _sha256_file(path)
        return self._sha_cache[path]

    def _emit(
        self,
        *,
        mod_id: str,
        mod_name: str,
        active: bool | None,
        severity: str,
        rule: str,
        category: str,
        host_path: Path,
        display_file: str,
        evidence: str,
        inner_sha256: str | None = None,
    ) -> None:
        key = (mod_id, display_file, rule)
        if key in self._dedupe:
            return
        self._dedupe.add(key)
        sha = self._file_sha(host_path) if host_path.is_file() else ""
        row = {
            "severity": severity,
            "mod_id": mod_id,
            "mod_name": mod_name,
            "active": active,
            "rule": rule,
            "category": category,
            "file": display_file,
            "sha256": sha,
            "virustotal": _vt_url(inner_sha256 or sha) if (inner_sha256 or sha) else "",
            "evidence": clean(evidence)[:220],
            "recommendation": RECOMMENDATIONS[severity],
        }
        if inner_sha256:
            row["inner_sha256"] = inner_sha256
        self.findings.append(row)

    def _scan_archive_zip(self, path: Path, mod_id: str, mod_name: str, active: bool | None) -> None:
        try:
            zf = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile):
            return
        total_out = 0
        with zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                self._emit(
                    mod_id=mod_id,
                    mod_name=mod_name,
                    active=active,
                    severity="medium",
                    rule="archive_too_many_entries",
                    category="evasion",
                    host_path=path,
                    display_file=str(path),
                    evidence=f"archive entries={len(infos)} exceeds {MAX_ARCHIVE_ENTRIES}",
                )
                infos = infos[:MAX_ARCHIVE_ENTRIES]
            for info in infos:
                if info.is_dir():
                    continue
                member = info.filename
                low = member.lower()
                ext = Path(low).suffix
                display = f"{path}::{member}"

                if DOUBLE_EXT_RE.search(low):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="critical",
                        rule="double_extension",
                        category="disguise",
                        host_path=path,
                        display_file=display,
                        evidence=f"archived double-extension file: {member}",
                    )
                elif ext in HIGH_RISK_EXTS:
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="high",
                        rule="archived_executable",
                        category="dropper",
                        host_path=path,
                        display_file=display,
                        evidence=f"archived executable payload: {member}",
                    )

                if info.file_size > BOMB_MIN_UNCOMPRESSED and (
                    info.compress_size == 0 or (info.file_size / max(info.compress_size, 1)) > BOMB_RATIO
                ):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="medium",
                        rule="archive_bomb_suspect",
                        category="evasion",
                        host_path=path,
                        display_file=display,
                        evidence=f"abnormal ratio: {info.compress_size} -> {info.file_size} bytes",
                    )
                    break

                if ext in MEDIA_EXTS and not DOUBLE_EXT_RE.search(low):
                    continue
                if ext not in (BINARY_EXTS | SCRIPT_EXTS | HIGH_RISK_EXTS | {".class"}):
                    continue
                if info.file_size > MAX_ARCHIVE_MEMBER or total_out + info.file_size > MAX_ARCHIVE_TOTAL:
                    self.skipped_large += 1
                    continue
                try:
                    data = zf.read(info)
                except (OSError, zipfile.BadZipFile, RuntimeError, zlib.error):
                    continue
                total_out += len(data)
                inner_sha = _sha256_bytes(data)

                if ext not in BINARY_EXTS and ext != ".class" and _is_pe(data):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="critical",
                        rule="disguised_pe",
                        category="disguise",
                        host_path=path,
                        display_file=display,
                        evidence="MZ/PE executable hidden under non-PE extension inside archive",
                        inner_sha256=inner_sha,
                    )
                if ext == ".class":
                    if not _needs_deep_scan(data):
                        continue
                    text = _extract_binary_text(data, include_utf16=False)
                    kind = "java_class"
                elif ext in BINARY_EXTS or _is_pe(data):
                    text = _extract_binary_text(data, include_utf16=True)
                    kind = "binary"
                else:
                    text = _decode_text(data)
                    if not _needs_deep_scan_text(text):
                        continue
                    kind = "lua" if ext == ".lua" else ("script" if ext in EXEC_SCRIPT_EXTS else "data")

                for sev, rule, cat, ev in _analyze_text(text, kind):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity=sev,
                        rule=rule,
                        category=cat,
                        host_path=path,
                        display_file=display,
                        evidence=ev,
                        inner_sha256=inner_sha,
                    )

    def _scan_tmod(self, path: Path, mod_id: str, mod_name: str, active: bool | None) -> None:
        entries, total_cnt, data_start = _read_tmod_table(path)
        if total_cnt > MAX_ARCHIVE_ENTRIES:
            self._emit(
                mod_id=mod_id,
                mod_name=mod_name,
                active=active,
                severity="medium",
                rule="archive_too_many_entries",
                category="evasion",
                host_path=path,
                display_file=str(path),
                evidence=f"tmod entries={total_cnt} exceeds {MAX_ARCHIVE_ENTRIES}",
            )
        if not entries:
            return
        total_out = 0
        try:
            stream = path.open("rb")
        except OSError:
            return
        with stream:
            for name, rel_offset, ulen, clen in entries:
                low = name.lower()
                ext = Path(low).suffix
                display = f"{path}::{name}"
                if DOUBLE_EXT_RE.search(low):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="critical",
                        rule="double_extension",
                        category="disguise",
                        host_path=path,
                        display_file=display,
                        evidence=f"double-extension inside tmod: {name}",
                    )
                elif ext in HIGH_RISK_EXTS:
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="high",
                        rule="archived_executable",
                        category="dropper",
                        host_path=path,
                        display_file=display,
                        evidence=f"executable inside tmod: {name}",
                    )
                if ext not in (BINARY_EXTS | HIGH_RISK_EXTS | {".ps1", ".bat", ".cmd", ".vbs", ".lua"}):
                    continue
                if ulen > BOMB_MIN_UNCOMPRESSED and (clen == 0 or (ulen / max(clen, 1)) > BOMB_RATIO):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="medium",
                        rule="archive_bomb_suspect",
                        category="evasion",
                        host_path=path,
                        display_file=display,
                        evidence=f"abnormal tmod ratio: {clen} -> {ulen} bytes",
                    )
                    break
                if ulen > MAX_ARCHIVE_MEMBER or total_out + ulen > MAX_ARCHIVE_TOTAL:
                    self.skipped_large += 1
                    continue
                try:
                    stream.seek(data_start + rel_offset)
                    chunk = stream.read(clen)
                    if len(chunk) != clen:
                        continue
                    if ulen == clen:
                        data = chunk
                    else:
                        dec = zlib.decompressobj(-15)
                        data = dec.decompress(chunk, MAX_ARCHIVE_MEMBER + 1)
                        if len(data) > MAX_ARCHIVE_MEMBER:
                            self.skipped_large += 1
                            continue
                except (OSError, zlib.error):
                    continue
                total_out += len(data)
                inner_sha = _sha256_bytes(data)
                is_bin = ext in BINARY_EXTS or _is_pe(data)
                text = _extract_binary_text(data) if is_bin else _decode_text(data)
                if not is_bin and not _needs_deep_scan_text(text):
                    continue
                kind = "binary" if is_bin else ("lua" if ext == ".lua" else "script")
                for sev, rule, cat, ev in _analyze_text(text, kind):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity=sev,
                        rule=rule,
                        category=cat,
                        host_path=path,
                        display_file=display,
                        evidence=ev,
                        inner_sha256=inner_sha,
                    )

    def scan_file(
        self,
        path: Path,
        mod_id: str,
        mod_name: str,
        active: bool | None,
        is_noita_unrestricted: bool = False,
    ) -> None:
        if self.files_scanned >= MAX_FILES:
            self.capped = True
            return
        if path.is_symlink():
            return
        self.files_scanned += 1
        name_low = path.name.lower()
        ext = path.suffix.lower()

        if DOUBLE_EXT_RE.search(name_low):
            self._emit(
                mod_id=mod_id,
                mod_name=mod_name,
                active=active,
                severity="critical",
                rule="double_extension",
                category="disguise",
                host_path=path,
                display_file=str(path),
                evidence=f"disguised double-extension filename: {path.name}",
            )
        elif ext in HIGH_RISK_EXTS:
            self._emit(
                mod_id=mod_id,
                mod_name=mod_name,
                active=active,
                severity="high",
                rule="executable_payload",
                category="dropper",
                host_path=path,
                display_file=str(path),
                evidence=f"standalone executable/script inside mod: {path.name}",
            )

        # 非 PE 扩展名内藏 MZ+PE 头检测（含纯媒体资产）
        if ext not in BINARY_EXTS and _is_pe_file(path):
            self._emit(
                mod_id=mod_id,
                mod_name=mod_name,
                active=active,
                severity="critical",
                rule="disguised_pe",
                category="disguise",
                host_path=path,
                display_file=str(path),
                evidence=f"PE executable header (MZ/PE) disguised as {ext or 'no-ext'}",
            )
            try:
                data, _ = _read_bounded_bytes(path, MAX_BIN_BYTES)
                for sev, rule, cat, ev in _analyze_text(_extract_binary_text(data), "binary"):
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity=sev,
                        rule=rule,
                        category=cat,
                        host_path=path,
                        display_file=str(path),
                        evidence=ev,
                    )
            except OSError:
                pass
            return

        if ext in MEDIA_EXTS:
            return

        if ext in (".zip", ".jar"):
            self._scan_archive_zip(path, mod_id, mod_name, active)
            return
        if ext == ".tmod":
            self._scan_tmod(path, mod_id, mod_name, active)
            return

        if ext in BINARY_EXTS:
            try:
                data, truncated = _read_bounded_bytes(path, MAX_BIN_BYTES)
            except OSError:
                return
            if truncated:
                self.skipped_large += 1
            text = _extract_binary_text(data)
            for sev, rule, cat, ev in _analyze_text(text, "binary"):
                self._emit(
                    mod_id=mod_id,
                    mod_name=mod_name,
                    active=active,
                    severity=sev,
                    rule=rule,
                    category=cat,
                    host_path=path,
                    display_file=str(path),
                    evidence=ev,
                )
            return

        if ext in SCRIPT_EXTS or ext in HIGH_RISK_EXTS:
            try:
                data, truncated = _read_bounded_bytes(path, MAX_TEXT_BYTES)
            except OSError:
                return
            if truncated:
                self.skipped_large += 1
            text = _decode_text(data)
            if not _needs_deep_scan_text(text):
                return
            kind = "lua" if ext == ".lua" else ("script" if ext in EXEC_SCRIPT_EXTS else "data")
            for sev, rule, cat, ev in _analyze_text(text, kind, is_noita_unrestricted=is_noita_unrestricted):
                self._emit(
                    mod_id=mod_id,
                    mod_name=mod_name,
                    active=active,
                    severity=sev,
                    rule=rule,
                    category=cat,
                    host_path=path,
                    display_file=str(path),
                    evidence=ev,
                )

    def scan_target(self, target: Path, mod_id: str, mod_name: str, active: bool | None) -> None:
        if not target.exists() or target.is_symlink() or target.is_junction():
            return
        if target.is_file():
            self.scan_file(target, mod_id, mod_name, active)
            return

        # 预检 Noita mod.xml 解除沙箱标记，以便联动升级同 Mod Lua 告警
        noita_unrestricted = False
        mod_xml = target / "mod.xml"
        if mod_xml.is_file() and not mod_xml.is_symlink():
            try:
                root = ET.parse(mod_xml).getroot()
                if root.attrib.get("request_no_api_restrictions") == "1":
                    noita_unrestricted = True
                    self._emit(
                        mod_id=mod_id,
                        mod_name=mod_name,
                        active=active,
                        severity="medium",
                        rule="noita_unrestricted_api",
                        category="sandbox_escape",
                        host_path=mod_xml,
                        display_file=str(mod_xml),
                        evidence='mod.xml declares request_no_api_restrictions="1" (disables Noita Lua sandbox)',
                    )
            except (OSError, ET.ParseError):
                pass

        for base, dirs, files in os.walk(target):
            if self.capped:
                break
            here = Path(base)
            dirs[:] = sorted(
                d for d in dirs if not (here / d).is_symlink() and not (here / d).is_junction()
            )
            for fn in sorted(files):
                if self.capped:
                    break
                self.scan_file(here / fn, mod_id, mod_name, active, is_noita_unrestricted=noita_unrestricted)

    def build(self, *, mode: str, target_label: str, mods_scanned: int, started: float) -> dict:
        self.findings.sort(
            key=lambda row: (SEVERITY_RANK.get(row["severity"], 9), row["mod_id"], row["file"], row["rule"])
        )
        counts = Counter(row["severity"] for row in self.findings)
        if counts["critical"] > 0:
            status = "danger"
        elif counts["high"] > 0 or counts["medium"] > 0:
            status = "review"
        else:
            status = "clean"
        visible = self.findings if self.full else [r for r in self.findings if r["severity"] != "info"][:50]
        notes = [
            "静态只读安全审计，未执行或修改任何文件；命中的字符串视作不可信数据。",
            "VirusTotal 链接仅基于本地计算的 SHA-256 哈希，未上传任何本地文件。",
        ]
        if counts["critical"] or counts["high"]:
            notes.append("发现高危/高度可疑项：建议先勿启动游戏，按需用 plan/apply 停用并联动逆向工具反编译复核。")
        if not self.full and counts["info"]:
            notes.append(f"已折叠 {counts['info']} 条良性 info 提示，追加 --full 查看完整清单。")
        if self.capped:
            notes.append(f"达到单次扫描文件数上限（{MAX_FILES}），请针对单个可疑 Mod 使用 --path 精准扫描。")
        return {
            "mode": mode,
            "target": target_label,
            "status": status,
            "summary": {
                "mods_scanned": mods_scanned,
                "files_scanned": self.files_scanned,
                "skipped_large": self.skipped_large,
                "capped": self.capped,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "severity_counts": {k: counts[k] for k in ("critical", "high", "medium", "info")},
            },
            "findings": visible,
            "notes": notes,
        }


def audit_report(report, *, only_active: bool = False, full: bool = False) -> dict:
    started = time.monotonic()
    auditor = _Auditor(full=full)
    targets = [m for m in report.mods if (not only_active or m.active)]
    seen_paths: set[Path] = set()
    mods_scanned = 0
    for mod in targets:
        try:
            resolved = mod.path.resolve()
        except OSError:
            continue
        if resolved in seen_paths or not mod.path.exists():
            continue
        seen_paths.add(resolved)
        mods_scanned += 1
        auditor.scan_target(mod.path, mod.id, mod.name, mod.active)
    result = auditor.build(
        mode="game",
        target_label=f"{report.ctx.game} ({report.ctx.root})",
        mods_scanned=mods_scanned,
        started=started,
    )
    result["game"] = report.ctx.game
    result["root"] = str(report.ctx.root)
    result["only_active"] = only_active
    return result


def audit_path(target: Path, *, full: bool = False) -> dict:
    started = time.monotonic()
    path = target.absolute()
    if not path.exists():
        raise ValueError(f"扫描目标不存在: {path}")
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"拒绝直接跟随符号链接或联接点: {path}")
    auditor = _Auditor(full=full)
    auditor.scan_target(path, path.name, path.name, None)
    return auditor.build(
        mode="path",
        target_label=str(path),
        mods_scanned=1,
        started=started,
    )
