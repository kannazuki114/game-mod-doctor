"""Local, version-scoped evidence. No network access or executable user rules."""

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from recovery import _safe


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")
        ).encode()
    ).hexdigest()


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def stamp(mod):
    # Invalidate unversioned rules after an install or manifest replacement.
    path = mod.path
    targets = [path]
    if path.is_dir():
        targets.extend(
            sorted(
                p
                for p in path.iterdir()
                if p.suffix.lower() in {".mod", ".xml", ".json", ".dll", ".info", ".pck"}
                and p.is_file()
            )
        )
    result = []
    for target in targets:
        try:
            stat = target.stat()
            result.append((str(target), stat.st_size, stat.st_mtime_ns))
        except OSError:
            result.append((str(target), None, None))
    return digest([mod.version, mod.requires, mod.before, mod.after, mod.minimum, result])


def environment(report):
    root = report.ctx.root
    versions = []
    for folder in (root, root / "BepInEx/core", root / "smapi-internal"):
        for file in sorted(folder.glob("*")):
            if file.suffix.lower() in {".exe", ".dll"} and file.is_file():
                s = file.stat()
                versions.append([file.name, s.st_size, s.st_mtime_ns])
    return digest([report.ctx.build, versions])


def location(ctx):
    return digest([ctx.game, str(ctx.root).casefold(), str(ctx.user or ""), ctx.profile])[:24]


def store(state, group, name, value):
    directory = _safe(state / group)
    directory.mkdir(parents=True, exist_ok=True)
    path = _safe(directory / (name + ".json"))
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
        tmp.write(json.dumps(value, ensure_ascii=False, default=str, indent=2).encode())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return str(path)


def remember(state, report, name, pairs, source, stamps, env):
    if not source.strip():
        raise ValueError("请用 --source 记录验证依据")
    ctx = report.ctx
    profile = {
        "game": ctx.game,
        "root": ctx.root,
        "user": ctx.user,
        "workshop": ctx.workshop,
        "profile": ctx.profile,
        "build": ctx.build,
        "source": source,
        "date": now(),
    }
    identity = location(ctx)
    counts = [m.id for m in report.mods]
    entries = []
    for a, b in pairs:
        if a == b or any(counts.count(x) != 1 for x in (a, b)):
            raise ValueError("排序规则需要两个不同且唯一的实际 ID")
        entries.append(
            {
                "before": a,
                "after": b,
                "source": source,
                "date": now(),
                "environment": env,
                "versions": {x: stamps[x] for x in (a, b)},
            }
        )
    for rule in entries:
        store(state, "rules", identity + "-" + digest([rule["before"], rule["after"]])[:20], rule)
    store(state, "profiles", digest(name.casefold()), profile)
    return {"saved_rules": len(entries), "profile": name}


def rules(state, report, stamps, env):
    active, stale = [], []
    for file in (state / "rules").glob(location(report.ctx) + "-*.json"):
        try:
            row = json.loads(file.read_bytes())
            pair = (row["before"], row["after"])
            if row["environment"] == env and all(stamps.get(x) == row["versions"][x] for x in pair):
                active.append(row)
            else:
                stale.append(file.name)
        except (ValueError, KeyError, TypeError, OSError):
            stale.append(file.name)
    return active, stale


def record(state, report, output, note, operation, patch=None):
    if not note.strip():
        raise ValueError("请用 --note 记录本轮结果或基线")
    ctx = report.ctx
    identity = location(ctx)
    filename = identity + "-" + uuid4().hex
    previous = records(state, ctx)
    row = {
        "date": now(),
        "game": ctx.game,
        "build": ctx.build,
        "operation": operation,
        "note": note,
        "active": report.active,
        "versions": {m.id: m.version for m in report.mods},
        "signatures": [e["message"] for e in output.get("log", {}).get("events", [])],
        "transaction": output.get("transaction"),
    }
    old = previous[0] if previous else {}
    if old:
        row["added"] = sorted(set(row["active"]) - set(old["active"]))
        row["removed"] = sorted(set(old["active"]) - set(row["active"]))
        row["updated"] = [
            k for k, v in row["versions"].items() if k in old["versions"] and v != old["versions"][k]
        ]
    if patch:
        entry = {
            "spec": patch,
            "date": row["date"],
            "transaction": row["transaction"],
            "inputs": output["patch_inputs"],
            "environment": environment(report),
            "build": ctx.build,
        }
        store(state, "patches", identity + "-" + digest(patch["name"])[:20], entry)
    return store(state, "history", filename, row)


def records(state, ctx):
    files = sorted(
        (state / "history").glob(location(ctx) + "-*.json"),
        key=lambda f: f.stat().st_mtime_ns,
        reverse=True,
    )
    return [json.loads(f.read_bytes()) for f in files[:10]]


def stale_patches(state, report, env):
    result = []
    active = {m.id for m in report.mods}
    for file in (state / "patches").glob(location(report.ctx) + "-*.json"):
        try:
            row = json.loads(file.read_bytes())
            spec = row["spec"]
            name = spec["name"]
            key = "local:" + name if report.ctx.game == "barotrauma" else name
            if key not in active:
                continue
            mismatches = []
            for role in ("base", "left", "right"):
                source = Path(spec[role])
                if (
                    not source.is_file()
                    or source.stat().st_size > 32 * 1024 * 1024
                    or hashlib.sha256(source.read_bytes()).hexdigest() != row["inputs"][role]
                ):
                    mismatches.append(role)
            if env != row["environment"]:
                mismatches.append("game/loader")
            if mismatches:
                result.append({"name": name, "recheck": mismatches})
        except (KeyError, ValueError, TypeError, OSError):
            result.append({"name": file.name, "recheck": ["unreadable"]})
    return result
