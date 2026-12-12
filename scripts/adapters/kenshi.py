"""Kenshi launcher configuration. Binary FCS records are out of scope."""

from codecs import BOM_UTF8

from models import Changes, Context, Mod, Report


def scan(ctx: Context) -> Report:
    r = Report(ctx, config=ctx.root / "data/mods.cfg")
    r.logs = [
        p
        for p in (
            ctx.root / "kenshi.log",
            ctx.root / "kenshi_info.log",
            ctx.root / "Ogre.log",
            *sorted((ctx.root / "logs").glob("*.log")),
        )
        if p.is_file()
    ]
    r.notes.append("按 .mod 文件名识别，未解析二进制 FCS 记录及内部依赖。")
    installed = {}
    paths = set()
    for base, source in ((ctx.root / "mods", "local"), (ctx.workshop, "workshop")):
        if not base:
            continue
        for path in sorted(base.glob("*/*.mod")):
            if not path.is_file() or path.resolve() in paths:
                continue
            paths.add(path.resolve())
            key = path.name.casefold()
            if key in installed:
                r.issue("ambiguous_mod", f"{path.name} 存在多个来源", path)
            installed[key] = path.name
            r.mods.append(Mod(path.name, path.stem, path.parent, source=source))
    try:
        lines = r.config.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        r.issue("config_read", str(exc), r.config)
        return r
    seen = set()
    for line in lines:
        key = line.strip().casefold()
        if not key:
            continue
        if key not in installed or key in seen:
            r.issue("unknown_or_duplicate_entry", line, r.config)
        seen.add(key)
        r.active.append(installed.get(key, line.strip()))
    for mod in r.mods:
        mod.active = mod.id.casefold() in seen
    r.writable = not r.issues
    return r


def plan(report: Report, order: list[str]) -> Changes:
    if (
        not report.writable
        or len(set(order)) != len(order)
        or not set(order) <= {m.id for m in report.mods}
    ):
        raise ValueError("Kenshi 配置或目标列表存在歧义")
    cfg = report.config
    raw = cfg.read_bytes()
    newline = b"\r\n" if b"\r\n" in raw or b"\n" not in raw else b"\n"
    prefix = BOM_UTF8 if raw.startswith(BOM_UTF8) else b""
    return Changes(files={cfg: prefix + b"".join(name.encode() + newline for name in order)})
