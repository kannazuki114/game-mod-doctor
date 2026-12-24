"""Command line entrypoint for Game Mod Doctor. Stdout is JSON."""

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

import knowledge
import recovery
import security
from adapters import (
    barotrauma,
    darkest,
    dst,
    elin,
    generic,
    isaac,
    kenshi,
    noita,
    probably_stolen,
    stardew,
    stellaris,
    sts,
    sts2,
    tmodloader,
    vpet,
    zomboid,
)
from diagnostics import asset_overlaps, diagnose, older
from discovery import PROCESSES, discover, managers, resolve
from load_order import arrange, closure, index, isolation
from logs import analyze
from models import Changes
from patches import plan_patch

ADAPTERS = {
    "barotrauma": barotrauma,
    "darkest": darkest,
    "dst": dst,
    "elin": elin,
    "generic": generic,
    "isaac": isaac,
    "kenshi": kenshi,
    "noita": noita,
    "probably_stolen": probably_stolen,
    "stardew": stardew,
    "stellaris": stellaris,
    "sts": sts,
    "sts2": sts2,
    "tmodloader": tmodloader,
    "vpet": vpet,
    "zomboid": zomboid,
}
READONLY_GAMES = {"darkest", "elin", "generic", "dst", "stellaris", "vpet", "probably_stolen"}
UNORDERED_GAMES = {"stardew", "tmodloader", "isaac"}
STATE = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local/share")) / "GameModDoctor"


def arguments(argv):
    p = argparse.ArgumentParser(description="Game Mod Doctor · Windows / Python 3.13+")
    p.add_argument(
        "action",
        choices=[
            "discover",
            "scan",
            "audit",
            "plan",
            "apply",
            "restore",
            "history",
            "remember",
            "bisect",
            "record",
            "export-patch",
        ],
    )
    p.add_argument("--game", default="")
    for flag in ["root", "steam", "workshop", "user", "log", "previous", "patch", "order", "path"]:
        p.add_argument("--" + flag, type=Path)
    p.add_argument("--profile", default="")
    p.add_argument("--state", type=Path, default=STATE)
    for flag in ["enable", "disable", "keep", "suspect"]:
        p.add_argument("--" + flag, action="append", default=[])
    p.add_argument("--before", nargs=2, action="append", default=[], metavar=("FIRST", "SECOND"))
    p.add_argument("--with-requirements", action="store_true")
    for flag in ["deep", "full", "export", "audit"]:
        p.add_argument("--" + flag, action="store_true")
    p.add_argument("--only-active", action="store_true")
    for flag in ["source", "note", "confirm", "transaction"]:
        p.add_argument("--" + flag, default="")
    args = p.parse_args(argv)
    if args.action == "audit":
        if bool(args.game) == bool(args.path):
            raise ValueError("audit 需要指定 --game 或 --path 其中之一")
    elif args.action != "discover" and not args.game:
        raise ValueError("需要 --game 游戏名、别名或 AppID")
    args.state = args.state.absolute()
    return args


def context(args, games):
    name = args.game
    profile = args.state / "profiles" / (knowledge.digest(name.casefold()) + ".json")
    if not args.root and profile.is_file():
        saved = json.loads(profile.read_bytes())
        if not any(str(g["root"]).casefold() == saved["root"].casefold() for g in games):
            if saved["game"] != "generic":
                raise ValueError("已记录的游戏路径有变，需要重新选择 --root")
            args.root = Path(saved["root"])
        if not args.user and saved.get("user"):
            args.user = Path(saved["user"])
        if not args.workshop and saved.get("workshop"):
            args.workshop = Path(saved["workshop"])
        args.profile = args.profile or saved.get("profile", "")
    ctx = resolve(name, games, args.root)
    if args.workshop:
        ctx.workshop = args.workshop.absolute()
    if args.user:
        ctx.user = args.user.absolute()
    ctx.profile = args.profile
    if ctx.game == "sts2":
        configs = sts2.configs_for(ctx)
        if len(configs) == 1:
            ctx.profile = configs[0].parent.name
        elif args.action in ("history", "restore", "remember"):
            raise ValueError("需用 --profile 选择唯一的 Steam 账号目录")
    return ctx


def roots(ctx):
    if ctx.game in READONLY_GAMES:
        raise ValueError("该适配器只读")
    adapter = ADAPTERS.get(ctx.game)
    if adapter and hasattr(adapter, "roots_for"):
        return adapter.roots_for(ctx)
    if ctx.game == "sts2":
        configs = sts2.configs_for(ctx)
        if len(configs) != 1:
            raise ValueError("账号配置已变化")
        return [configs[0].parent]
    if ctx.game == "kenshi":
        return [ctx.root / "data"]
    if ctx.game == "stardew":
        return [ctx.root / "Mods"]
    if ctx.game == "barotrauma":
        return [ctx.root]
    raise ValueError("该适配器只读")


def scope(ctx):
    return ctx.game + "-" + knowledge.location(ctx)


def check_restore(ctx, journal):
    if journal["game"] != scope(ctx):
        raise ValueError("事务与当前游戏或档案不符")
    if ctx.game == "stardew" and stardew.managed(ctx.root / "Mods"):
        raise ValueError("目标已由 Vortex 管理，请先检查其部署状态")
    if ctx.game == "sts2" and journal["files"] != [str(roots(ctx)[0] / "settings.save")]:
        raise ValueError("目标与所选账号不符")
    check_processes(ctx.game)


def check_processes(game):
    if os.name != "nt":
        raise ValueError("本版只在 Windows 上应用配置")
    tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
    output = subprocess.run(
        [str(tasklist), "/fo", "csv", "/nh"], capture_output=True, timeout=15, check=True
    ).stdout.decode("mbcs", errors="replace")
    processes = {row[0].casefold() for row in csv.reader(output.splitlines()) if len(row) >= 5}
    if not processes:
        raise RuntimeError("无法确认游戏进程是否在运行")
    busy = processes.intersection(
        p.casefold() for p in [*PROCESSES.get(game, []), "ModOrganizer.exe", "Vortex.exe"]
    )
    if busy:
        raise RuntimeError("游戏或管理器运行中: " + ", ".join(sorted(busy)))


def summary(report, args, valid, stale):
    ctx = report.ctx
    issues = sorted(report.issues, key=lambda row: {"error": 0, "warning": 1}.get(row["severity"], 2))
    if ctx.game in ("darkest", "generic"):
        status = "unknown"
    elif ctx.game == "stardew":
        status = "candidate"
    elif ctx.game in ("dst", "probably_stolen"):
        status = "configured" if (report.active or report.config) else "unknown"
    else:
        status = "configured"
    result = dict(
        game=ctx.game,
        root=ctx.root,
        appid=ctx.appid,
        build=ctx.build,
        activation_basis=status,
        config=report.config,
        discovered=len(report.mods),
        active=report.active,
        active_count=len(report.active),
        writable=report.writable,
        notes=report.notes,
        issue_counts=Counter(i["code"] for i in issues),
        issues=issues if args.full else issues[:25],
        sources=Counter(m.source for m in report.mods),
        rules=valid,
        stale_rules=stale,
        **managers(ctx),
    )
    if args.full or args.export:
        result.update(mods=[asdict(m) for m in report.mods], issues=issues)
    if ctx.game == "sts2" and report.config:
        runtime = report.config.parents[2] / "active_mods.json"
        if runtime.exists():
            try:
                snapshot = json.loads(runtime.read_bytes())
                result["runtime"] = {
                    "complete": snapshot.get("complete") is True,
                    "game_version": snapshot.get("gameVersion"),
                    "started": snapshot.get("startedAtUtc"),
                    "assemblies": len(snapshot.get("assemblies") or []),
                }
            except (OSError, ValueError, AttributeError, TypeError):
                result["notes"].append("运行时清单不可用，请核对本次启动日志。")
    logs = sorted(
        {p for p in report.logs if p.is_file()}, key=lambda p: p.stat().st_mtime_ns, reverse=True
    )
    result["available_logs"] = logs[:10]
    target = args.log or (logs[0] if logs else None)
    if target:
        result["log"] = analyze(target, report.mods, args.previous)
        result["log"]["modified_ns"] = target.stat().st_mtime_ns
        if ctx.game == "sts2":
            ids = result["log"]["workshop_ids"]
            by_folder = {
                m.metadata["workshop_id"]: m.id for m in report.mods if m.source == "steam_workshop"
            }
            if (
                ids
                and all(i in by_folder for i in ids)
                and len(ids) == result["log"]["loaded_counts"].get("mods")
            ):
                result["log"]["workshop_order_matches"] = [
                    by_folder.get(i) for i in ids
                ] == report.active
    elif args.previous:
        raise ValueError("请指定 --log 当前日志")
    return result


def intended(report, args, edges):
    if args.order:
        if args.enable or args.disable:
            raise ValueError("--order 与启停参数互斥")
        order = json.loads(args.order.read_bytes())
        if not isinstance(order, list) or not all(isinstance(x, str) and x for x in order):
            raise ValueError("--order 应为完整启用列表的 JSON 字符串数组")
    else:
        if set(args.enable) & set(args.disable) or not set(args.disable) <= set(report.active):
            raise ValueError("停用项无效或与启用项重复")
        order = [k for k in report.active if k not in args.disable]
        order.extend(k for k in args.enable if k not in order)
    if args.with_requirements:
        required = closure(report, order)
        if required & {x.casefold() for x in args.disable}:
            raise ValueError("停用项仍被其他 Mod 依赖")
        order.extend(m.id for m in report.mods if m.id.casefold() in required and m.id not in order)
    if any(x not in order or y not in order for x, y in args.before):
        raise ValueError("--before 两端都需出现在目标列表")
    if report.ctx.game in UNORDERED_GAMES:
        if args.before or (
            args.order and set(order) == set(report.active) and order != report.active
        ):
            msg = (
                "SMAPI 自行管理顺序，只支持启停"
                if report.ctx.game == "stardew"
                else f"{report.ctx.game} 由加载器或游戏自行管理顺序，只支持启停"
            )
            raise ValueError(msg)
        groups = index(report)
        keys = [s.casefold() for s in order]
        if len(set(keys)) != len(keys):
            raise ValueError("列表含重复 ID")
        rank = set(keys)
        for key in keys:
            if len(groups[key]) != 1:
                raise ValueError(f"找不到唯一 Mod: {key}")
            for dep in groups[key][0].requires:
                if dep.casefold() not in rank:
                    raise ValueError(f"{groups[key][0].id} 需要先启用 {dep}")
        result = [groups[key][0].id for key in keys]
    else:
        result = arrange(report, order, edges)
    selected = {m.id.casefold(): m for m in report.mods if m.id in result}
    for mod in selected.values():
        for dep, version in mod.minimum.items():
            other = selected.get(dep.casefold())
            if other and older(other.version, version) is True:
                raise ValueError(f"{mod.id} 需要 {dep} >= {version}")
    return result


def generate(report, adapter, args, edges):
    if not report.writable:
        raise ValueError("当前配置只读或有歧义，请查看 scan 结果")
    if args.patch:
        if args.enable or args.disable or args.order or args.before or args.with_requirements:
            raise ValueError("补丁与启停、排序分开处理")
        spec = json.loads(args.patch.read_bytes())
        changes = plan_patch(report, spec)
        if report.ctx.game == "barotrauma":
            order = ["local:" + spec["name"], *report.active]
        else:
            order = [*report.active, spec["name"]]
        return changes, order, spec
    order = intended(report, args, edges)
    if order == report.active:
        return Changes(), order, None
    changes = adapter.plan(report, order)
    return changes, order, None


def export_patch(report, args):
    # Produce inert files outside the game for e.g. a Vortex-managed SMAPI install.
    from dataclasses import replace

    if report.ctx.game != "stardew" or not args.patch:
        raise ValueError("export-patch 适用于星露谷独立内容包")
    spec = json.loads(args.patch.read_bytes())
    changes = plan_patch(replace(report, writable=True), spec)
    base = args.state / "patches" / uuid4().hex
    folder = base / spec["name"]
    for path, data in changes.files.items():
        if path.name not in {"content.json", "manifest.json"}:
            raise ValueError("补丁文件名异常")
        knowledge.store(base, spec["name"], path.stem, json.loads(data))
    knowledge.store(
        args.state, "patches", base.name, {"spec": spec, "date": knowledge.now(), "exported": folder}
    )
    return {"exported": folder, "deployed": False}


def preview(report, changes, order, spec, stamps, env):
    snapshot = recovery.snapshot(changes)
    evidence = {
        str(p): (None if buf is None else hashlib.sha256(buf).hexdigest())
        for p, buf in changes.files.items()
    }
    inputs = (
        {k: hashlib.sha256(Path(spec[k]).read_bytes()).hexdigest() for k in ("base", "left", "right")}
        if spec
        else {}
    )
    digest = knowledge.digest(
        [
            asdict(report.ctx),
            env,
            stamps,
            report.active,
            order,
            snapshot,
            evidence,
            changes.moves,
            inputs,
            spec,
        ]
    )
    result = {
        "digest": digest,
        "previous": report.active,
        "order": order,
        "files": list(changes.files),
        "moves": changes.moves,
        "enable": [k for k in order if k not in report.active],
        "disable": [k for k in report.active if k not in order],
    }
    deletes = [str(p) for p, buf in changes.files.items() if buf is None]
    if deletes:
        result["deletes"] = deletes
    if spec:
        result["patch_inputs"] = inputs
    if report.ctx.game == "sts2" and changes.files:
        old = json.loads(report.config.read_bytes())["mod_settings"]
        result["global_enabled"] = [old["mods_enabled"], bool(order)]
        result["unchecked"] = [
            x["id"] for x in old["mod_list"] if x["is_enabled"] and x["id"] not in order
        ]
    return result, snapshot


def execute(argv=None):
    args = arguments(argv)
    games = discover(args.steam)
    if args.action == "discover":
        return {"games": games}
    if args.action == "audit" and args.path:
        if args.export:
            protected = [args.path.absolute()]
            protected.extend(Path(item[k]) for item in games for k in ("root", "workshop"))
            if any(args.state.resolve().is_relative_to(path.resolve()) for path in protected if path):
                raise ValueError("状态目录必须位于扫描目标、游戏和工坊目录之外")
        output = security.audit_path(args.path, full=args.full)
        if args.export:
            output["report"] = knowledge.store(args.state, "reports", uuid4().hex, output)
        return output
    ctx = context(args, games)
    adapter = ADAPTERS[ctx.game]
    state = args.state
    protected = [ctx.root, ctx.workshop, ctx.user]
    protected.extend(Path(item[k]) for item in games for k in ("root", "workshop"))
    if any(state.resolve().is_relative_to(path.resolve()) for path in protected if path):
        raise ValueError("状态目录必须位于游戏、用户数据和工坊目录之外")
    if args.action in ("history", "restore"):
        transactions = recovery.history(state, scope(ctx))
        if args.action == "history":
            return {"transactions": transactions, "records": knowledge.records(state, ctx)}
        if args.transaction not in {row["id"] for row in transactions}:
            raise ValueError("当前游戏没有指定的事务")
        recovery.restore(state, args.transaction, roots(ctx), lambda row: check_restore(ctx, row))
        return {"restored": args.transaction}
    report = adapter.scan(ctx)
    if args.action == "audit":
        output = security.audit_report(report, only_active=args.only_active, full=args.full)
        if args.export:
            output["report"] = knowledge.store(state, "reports", uuid4().hex, output)
        return output
    diagnose(report)
    if args.deep and ctx.game != "darkest":
        asset_overlaps(report)
    stamps = {m.id: knowledge.stamp(m) for m in report.mods}
    env = knowledge.environment(report)
    valid, stale = knowledge.rules(state, report, stamps, env)
    edges = [(rule["before"], rule["after"]) for rule in valid] + args.before
    if args.action in ("scan", "record"):
        output = summary(report, args, valid, stale)
        if args.audit:
            output["security"] = security.audit_report(report, only_active=args.only_active, full=args.full)
        output["stale_patches"] = knowledge.stale_patches(state, report, env)
        if report.active and ctx.game not in UNORDERED_GAMES:
            try:
                output["suggested_order"] = arrange(report, report.active, edges)
            except ValueError as e:
                output["order_blocker"] = str(e)
        if args.action == "record":
            output["record"] = knowledge.record(state, report, output, args.note, "record")
        if args.export:
            output["report"] = knowledge.store(state, "reports", uuid4().hex, output)
        return output
    if args.action == "remember":
        if args.before and report.active:
            arrange(report, report.active, edges)
        return knowledge.remember(state, report, args.game, args.before, args.source, stamps, env)
    if args.action == "bisect":
        return {"groups": isolation(report, args.keep, args.suspect or None), "original": report.active}
    if args.action == "export-patch":
        return export_patch(report, args)
    changes, order, spec = generate(report, adapter, args, edges)
    output, snapshot = preview(report, changes, order, spec, stamps, env)
    if args.action == "plan":
        return output
    if not args.confirm or args.confirm != output["digest"]:
        raise ValueError("需要对相同参数重新 plan 并用最新 digest 作为 --confirm")
    if not changes.files and not changes.moves:
        return {"changed": False, "order": order}
    check_processes(ctx.game)

    def preflight():
        check_processes(ctx.game)
        pending = [
            row["id"] for row in recovery.history(state, scope(ctx)) if row["status"] == "prepared"
        ]
        if pending:
            raise RuntimeError("存在中断的事务，请先恢复: " + ", ".join(pending))
        current = adapter.scan(ctx)
        if (
            not current.writable
            or current.active != report.active
            or knowledge.environment(current) != env
            or {m.id: knowledge.stamp(m) for m in current.mods} != stamps
        ):
            raise RuntimeError("游戏或模组在预览后发生变化，请重新扫描")
        if spec:
            for role, expected in output["patch_inputs"].items():
                if hashlib.sha256(Path(spec[role]).read_bytes()).hexdigest() != expected:
                    raise RuntimeError("补丁输入在预览后发生变化")

    def verify():
        after = adapter.scan(ctx)
        if not after.writable or (
            sorted(after.active) != sorted(order)
            if ctx.game in UNORDERED_GAMES
            else after.active != order
        ):
            raise ValueError("复读的启用列表与计划不一致")
        if ctx.game not in UNORDERED_GAMES:
            arrange(after, after.active)
        else:
            groups = index(after)
            active_keys = {s.casefold() for s in after.active}
            for key in active_keys:
                if len(groups[key]) != 1:
                    raise ValueError(f"找不到唯一 Mod: {key}")
                for dep in groups[key][0].requires:
                    if dep.casefold() not in active_keys:
                        raise ValueError(f"{groups[key][0].id} 需要先启用 {dep}")
        if spec and ctx.game == "barotrauma" and any(i["code"] == "item-xml" for i in after.issues):
            raise ValueError("物品 XML 未通过验证")

    txn = recovery.apply(state, scope(ctx), changes, snapshot, roots(ctx), verify, preflight)
    output.update(transaction=txn, verified="configuration")
    try:
        knowledge.record(state, adapter.scan(ctx), output, args.note or "配置复读通过", "apply", spec)
    except (OSError, ValueError, KeyError) as exc:
        output["history_warning"] = str(exc)
    return output


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(execute(), ensure_ascii=False, default=str, indent=2))
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        ET.ParseError,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
