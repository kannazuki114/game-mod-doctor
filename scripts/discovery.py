"""Steam libraries and explicit game roots. Discovery never starts a launcher."""

import os
import re
from pathlib import Path

from models import Context

GAMES = {
    "233860": ("kenshi", "剑士", "Kenshi"),
    "2868840": ("sts2", "杀戮尖塔2", "Slay the Spire 2"),
    "602960": ("barotrauma", "潜渊症", "Barotrauma"),
    "262060": ("darkest", "暗黑地牢", "Darkest Dungeon", "暗黑地牢1", "Darkest Dungeon 1"),
    "2135150": ("elin", "艾琳", "Elin"),
    "413150": ("stardew", "星露谷", "Stardew Valley", "星露谷物语"),
}
PROCESSES = {
    "kenshi": ["kenshi_x64.exe", "kenshi_x32.exe", "kenshi.exe", "Kenshi Mod Manager.exe"],
    "sts2": ["SlayTheSpire2.exe", "sts2.exe"],
    "barotrauma": ["Barotrauma.exe", "DedicatedServer.exe", "BarotraumaModAssistant.exe"],
    "stardew": ["Stardew Valley.exe", "StardewModdingAPI.exe"],
}
MANAGERS = {
    "Mod Organizer 2": ("LOCALAPPDATA", "ModOrganizer"),
    "Vortex": ("APPDATA", "Vortex"),
    "RimSort": ("LOCALAPPDATA", "RimSort"),
    "r2modman": ("APPDATA", "r2modmanPlus-local"),
}


def normalized(name):
    return re.sub(r"[\s®™_-]+", "", name).casefold()


def known_id(name):
    return next(
        (app for app, aliases in GAMES.items() if normalized(name) in map(normalized, (app, *aliases))),
        "",
    )


def steam_path():
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                return Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
    return Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Steam"


def discover(steam=None):
    steam = (steam or steam_path()).absolute()
    libraries = [steam]
    vdf = steam / "steamapps/libraryfolders.vdf"
    if vdf.is_file():
        paths = re.findall(
            r'"path"\s*"([^"]+)"', vdf.read_text("utf-8-sig", errors="replace"), re.IGNORECASE
        )
        libraries.extend(Path(x.replace("\\\\", "\\")) for x in paths)
    games = []
    for library in dict.fromkeys(libraries):
        if not library.is_absolute():
            continue
        apps = library / "steamapps"
        for manifest in sorted(apps.glob("appmanifest_*.acf")):
            try:
                data = manifest.read_text("utf-8-sig", errors="replace")
            except OSError:
                continue
            fields = {k.lower(): v for k, v in re.findall(r'"(\w+)"\s*"([^"]*)"', data)}
            app = manifest.stem.split("_", 1)[1]
            sub = fields.get("installdir", "")
            if not app.isdigit() or not sub or Path(sub).name != sub or sub == "..":
                continue
            root = apps / "common" / sub
            if not root.is_dir():
                continue
            games.append(
                {
                    "game": GAMES.get(app, ("generic",))[0],
                    "appid": app,
                    "name": fields.get("name", sub),
                    "root": str(root),
                    "workshop": str(apps / "workshop/content" / app),
                    "build": fields.get("buildid", ""),
                }
            )
    return games


def resolve(name, games, root=None):
    appid = known_id(name) or (name if name.isdigit() else "")
    candidates = [
        g
        for g in games
        if (appid and g["appid"] == appid) or (not appid and normalized(g["name"]) == normalized(name))
    ]
    if root:
        root = root.absolute()
        if not root.is_dir():
            raise ValueError("游戏目录不存在")
        candidates = [g for g in candidates if Path(g["root"]) == root]
        if not candidates:
            return Context(GAMES.get(appid, ("generic",))[0], root, appid=appid)
    if len(candidates) != 1:
        raise ValueError("未找到唯一游戏。用 discover 查看安装列表，或指定 --root 与游戏名。")
    info = candidates[0]
    return Context(
        info["game"],
        Path(info["root"]),
        Path(info["workshop"]),
        build=info["build"],
        appid=info["appid"],
    )


def managers(ctx):
    result = [
        name
        for name, (env, sub) in MANAGERS.items()
        if os.environ.get(env) and (Path(os.environ[env]) / sub).is_dir()
    ]
    loaders = [
        folder
        for folder in ["BepInEx", "smapi-internal", "MelonLoader", "UE4SS"]
        if (ctx.root / folder).is_dir()
    ]
    return {"manager_traces_on_pc": result, "loaders_in_game": loaders}
