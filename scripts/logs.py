"""Bounded, sanitised evidence from a single run and optional baseline."""

import re
from collections import Counter
from pathlib import Path

ERROR = re.compile(
    r"\b(?:errors?|fatal|crash(?:ed)?|fail(?:ed|ure)?|(?:\w+\.)*\w*exception|"
    r"could not (?:find|load|resolve)|missing (?:method|dependency|assembly|mods?)|"
    r"incompatible|patch operation .*failed|skipped mods|"
    r"modexception|stack trace|exception in thread|lua error|error\s*:\s*general|"
    r"trust check failed|activation refused|stopped by modsteamguard|undeclared capabilities)\b|"
    r"\[ModSteamGuard\]\s+Blocked|\[(?:Error|Fatal)\s*:|\[ERROR\]|\bERR:|错误|崩溃|加载失败|缺少依赖",
    re.IGNORECASE,
)
SAFE = re.compile(
    r"(?i)\b(?:no errors?|0 errors?|errors?:?\s*0|error\s+code\s*[:=]\s*0|post-crash check)\b"
)
TIME = re.compile(r"^\s*(?:\[?\d{4}[-/]\d\d[-/]\d\d[ T])?\[?\d\d?:\d\d:\d\d(?:[.,]\d+)?\]?\s*")
SECRETS = re.compile(
    r"(?i)(?:bearer\s+\S+|(?:api[_-]?key|token|cookie|password|authorization)\s*[:=].*)"
)
USER = re.compile(r"(?i)([a-z]:[\\/]users[\\/])[^\\/ ]+")
STEAM = re.compile(r"\b7656119\d{10}\b")
ADDR = re.compile(r"0x[0-9a-fA-F]{5,}")
FRAME = re.compile(r"^\s*(?:at |Caused by:|---> |[A-Za-z_.<>+]+\s*[:(])")


def clean(line):
    line = SECRETS.sub("[redacted]", line)
    line = USER.sub(r"\1<user>", line)
    return STEAM.sub("<steam-id>", line.strip())[:420]


def startup_summary(text):
    counts = {
        kind.lower(): int(n)
        for n, kind in re.findall(r"\bLoaded (\d+) (mods|content packs):", text, re.IGNORECASE)
    }
    for kind, pattern in [
        ("mods", r"(?im)^Loaded Mods:\s*(\d+)"),
        ("registered", r"(?im)^Registered Mods:\s*(\d+)"),
        ("mods", r"(?i)deferred loading finished:\s*(\d+) loaded"),
    ]:
        matches = re.findall(pattern, text)
        if matches:
            counts[kind] = int(matches[-1])
    ps_matches = re.findall(r"\[ModLoader\] === (\d+) mod\(s\) registered, (\d+) enabled ===", text)
    if ps_matches:
        reg_n, en_n = ps_matches[-1]
        counts["registered"] = int(reg_n)
        counts["mods"] = int(en_n)
    if "mods" not in counts:
        isaac_mods = {m.strip() for m in re.findall(r"Updating mod '([^']+)'", text) if m.strip()}
        if isaac_mods:
            counts["mods"] = len(isaac_mods)
    ps_matches = re.findall(r"\[ModLoader\] === (\d+) mod\(s\) registered, (\d+) enabled ===", text)
    if ps_matches:
        reg_n, en_n = ps_matches[-1]
        counts["registered"] = int(reg_n)
        counts["mods"] = int(en_n)
    if "mods" not in counts:
        bepinex_plugins = {
            m.strip() for m in re.findall(r"Loading \[([^\]]+)\]", text) if m.strip()
        }
        if bepinex_plugins:
            counts["bepinex_plugins"] = len(bepinex_plugins)
        tml_mods = {
            m.strip() for m in re.findall(r"Loading Mod:\s*([^\r\n]+)", text) if m.strip()
        }
        if tml_mods:
            counts["tml_mods"] = len(tml_mods)
    ids = []
    if "Mod List:" in text:
        section = text.rsplit("Mod List:", 1)[-1].lstrip()
        for row in section.splitlines():
            if not row.lstrip().startswith("* "):
                break
            match = re.search(r"workshopId=(\d+)", row)
            if match:
                ids.append(match[1])
    skips = Counter()
    reasons = {
        "multiple copies": "duplicates",
        "requires mods": "requirements",
        "none of them are manifest.json": "no_manifest",
        "empty folder": "empty",
    }
    for reason in re.findall(r"(?im)ERROR\s+SMAPI\]\s*-\s*.+? because ([^\r\n]+)", text):
        skips[next((v for k, v in reasons.items() if k in reason.lower()), "other")] += 1
    return {"loaded_counts": counts, "workshop_ids": ids, "skipped_reasons": dict(skips)}


def collect(path):
    size = path.stat().st_size
    limit = 3 * 1024 * 1024
    with path.open("rb") as stream:
        header = stream.read(min(1024 * 1024, size - limit)) if size > limit else b""
        stream.seek(max(size - limit, 0))
        data = stream.read(limit)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", "replace")
    elif data[:300].count(b"\x00") > 20:
        text = data.decode("utf-16-le", "replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            text = data.decode("gb18030", "replace")
    events = {}
    startup = startup_summary(header.decode("utf-8", "replace") + "\n" + text)
    lines = text.splitlines()
    for pos, raw in enumerate(lines):
        line = clean(raw)
        if not ERROR.search(line) or SAFE.search(line):
            continue
        key = ADDR.sub("<address>", TIME.sub("", line))
        if key in events:
            events[key]["count"] += 1
        elif len(events) < 500:
            frames = [clean(x) for x in lines[pos + 1 : pos + 6] if FRAME.match(x)][:3]
            events[key] = {"message": line, "line": pos + 1, "frames": frames, "count": 1}
    return events, size > limit, startup


def analyze(path, mods, previous=None):
    events, tail, startup = collect(Path(path))
    prior = collect(Path(previous))[0] if previous else {}
    tokens = {
        m.id: [
            s.casefold()
            for s in (m.id, m.name, m.path.stem)
            if isinstance(s, str) and len(s) >= 4 and not s.isdigit()
        ]
        for m in mods
    }
    sample = []
    for key, event in list(events.items())[:40]:
        lowered = (event["message"] + " " + " ".join(event["frames"])).casefold()
        candidates = [mid for mid, words in tokens.items() if any(word in lowered for word in words)]
        sample.append(
            {**event, "candidates": candidates[:8], "new": key not in prior if previous else None}
        )
    return dict(
        path=str(path),
        tail_only=tail,
        signatures=len(events),
        events=sample,
        **startup,
        capped=len(events) >= 500,
        new_count=len(set(events) - set(prior)) if previous else None,
        previous=str(previous) if previous else None,
    )
