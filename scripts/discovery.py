"""Steam libraries and explicit game roots. Discovery never starts a launcher."""

import os
import re
import stat
from pathlib import Path

from models import Context

GAMES = {
    "233860": ("kenshi", "剑士", "Kenshi"),
    "2868840": ("sts2", "杀戮尖塔2", "Slay the Spire 2"),
    "602960": ("barotrauma", "潜渊症", "Barotrauma"),
    "262060": ("darkest", "暗黑地牢", "Darkest Dungeon", "暗黑地牢1", "Darkest Dungeon 1"),
    "2135150": ("elin", "艾琳", "Elin"),
    "413150": ("stardew", "星露谷", "Stardew Valley", "星露谷物语"),
    "1281930": ("tmodloader", "泰拉瑞亚Mod", "泰拉瑞亚模组", "tModLoader", "tml"),
    "646570": ("sts", "杀戮尖塔", "杀戮尖塔1", "Slay the Spire", "Slay the Spire 1"),
    "108600": ("zomboid", "僵尸毁灭工程", "Project Zomboid", "pz"),
    "250900": ("isaac", "以撒的结合", "以撒", "以撒的结合忏悔", "The Binding of Isaac", "The Binding of Isaac: Rebirth"),
    "322330": ("dst", "饥荒联机版", "饥荒", "Don't Starve Together", "Don't Starve"),
    "281990": ("stellaris", "群星", "Stellaris"),
    "881100": ("noita", "Noita", "女巫"),
    "1920960": ("vpet", "桌宠", "虚拟桌宠", "虚拟桌宠模拟器", "VPet", "VPet Simulator"),
    "4348910": ("probably_stolen", "深空当铺", "深空当铺：可能是偷的", "深空当铺可能是偷的", "Probably Stolen"),
}
PROCESSES = {
    "kenshi": ["kenshi_x64.exe", "kenshi_x32.exe", "kenshi.exe", "Kenshi Mod Manager.exe"],
    "sts2": ["SlayTheSpire2.exe", "sts2.exe"],
    "barotrauma": ["Barotrauma.exe", "DedicatedServer.exe", "BarotraumaModAssistant.exe"],
    "stardew": ["Stardew Valley.exe", "StardewModdingAPI.exe"],
    "tmodloader": ["tModLoader.exe", "Terraria.exe"],
    "sts": ["SlayTheSpire.exe"],
    "zomboid": ["ProjectZomboid64.exe", "ProjectZomboid32.exe", "ProjectZomboidServer.exe"],
    "isaac": ["isaac-ng.exe"],
    "dst": [
        "dontstarve_steam_x64.exe",
        "dontstarve_steam.exe",
        "dontstarve_dedicated_server_nullrenderer_x64.exe",
        "dontstarve_dedicated_server_nullrenderer.exe",
    ],
    "stellaris": ["stellaris.exe", "dowser.exe"],
    "noita": ["noita.exe", "noita_dev.exe"],
    "vpet": ["VPet-Simulator.Windows.exe", "VPet.Solution.exe"],
    "probably_stolen": ["Probably Stolen.exe"],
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


def documents_path() -> Path:
    """获取当前用户的文档目录，Windows 下优先读取注册表 Shell 文件夹路径。"""
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                raw = winreg.QueryValueEx(key, "Personal")[0]
            if isinstance(raw, str) and raw.strip():
                expanded = os.path.expandvars(raw.strip())
                if expanded:
                    return Path(expanded)
        except OSError:
            pass
    return Path.home() / "Documents"


def _is_link(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return bool(
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _has_link(path: Path) -> bool:
    return any(_is_link(part) for part in (*reversed(path.parents), path))


def _parse_doorstop_target(text: str) -> str:
    target = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";", "[")) or "=" not in stripped:
            continue
        key, _, val = stripped.partition("=")
        if key.strip().replace("_", "").casefold() != "targetassembly":
            continue
        val = val.strip()
        if val[:1] in ('"', "'") and len(val) >= 2:
            quote = val[0]
            end = val.find(quote, 1)
            val = val[1:end] if end != -1 else val[1:]
        else:
            val = re.sub(r"\s+[;#].*$", "", val).strip()
        target = val.strip()
    return target


def _workshop_item_root(path: Path) -> Path | None:
    parts = [part.casefold() for part in path.parts]
    for i in range(len(parts) - 3):
        if (
            parts[i] == "workshop"
            and parts[i + 1] == "content"
            and parts[i + 2].isascii()
            and parts[i + 2].isdecimal()
            and parts[i + 3].isascii()
            and parts[i + 3].isdecimal()
        ):
            return Path(*path.parts[: i + 4])
    return None


def doorstop_bepinex(root: Path) -> Path | None:
    """解析 doorstop_config.ini 的 targetAssembly 并安全定位其 BepInEx 目录。"""
    root_abs = Path(os.path.abspath(root))
    if _has_link(root_abs):
        return None
    ini = root_abs / "doorstop_config.ini"
    if not ini.is_file() or _is_link(ini):
        return None
    try:
        if ini.stat().st_size > 1_000_000:
            return None
        raw_val = _parse_doorstop_target(ini.read_text("utf-8-sig", errors="replace"))
    except OSError:
        return None
    if not raw_val:
        return None
    raw_target = Path(raw_val.replace("\\", "/"))
    if raw_target.is_absolute():
        cur = Path(os.path.abspath(raw_target))
    else:
        cur = root_abs
        for part in raw_target.parts:
            if part in ("", "."):
                continue
            if part == "..":
                cur = cur.parent
            else:
                cur = cur / part
                if _is_link(cur):
                    return None
    norm_target = Path(os.path.abspath(cur))
    if _has_link(norm_target) or not norm_target.exists():
        return None
    if norm_target.is_relative_to(root_abs) and norm_target != root_abs:
        boundary = root_abs
    else:
        ws_root = _workshop_item_root(norm_target)
        if ws_root is None or norm_target == ws_root:
            return None
        boundary = ws_root
    for parent in norm_target.parents:
        if parent == boundary or not parent.is_relative_to(boundary):
            break
        if parent.name.casefold() == "bepinex" and parent.is_dir() and not _is_link(parent):
            return parent
    sibling = norm_target.parent / "BepInEx"
    if sibling.is_relative_to(boundary) and sibling.is_dir() and not _is_link(sibling):
        return sibling
    return None


def _has_entries(path: Path) -> bool:
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError:
        return False


def discover(steam=None):
    steam = (steam or steam_path()).absolute()
    libraries = [steam]
    vdf = steam / "steamapps/libraryfolders.vdf"
    if vdf.is_file():
        paths = re.findall(
            r'"path"\s*"([^"]+)"', vdf.read_text("utf-8-sig", errors="replace"), re.IGNORECASE
        )
        libraries.extend(Path(x.replace("\\\\", "\\")) for x in paths)
    libraries = [lib for lib in dict.fromkeys(libraries) if lib.is_absolute()]
    games = []
    for library in libraries:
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
            workshop = apps / "workshop/content" / app
            if not _has_entries(workshop):
                for other in libraries:
                    if other == library:
                        continue
                    candidate = other / "steamapps/workshop/content" / app
                    if _has_entries(candidate):
                        workshop = candidate
                        break
            games.append(
                {
                    "game": GAMES.get(app, ("generic",))[0],
                    "appid": app,
                    "name": fields.get("name", sub),
                    "root": str(root),
                    "workshop": str(workshop),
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
    if "BepInEx" not in loaders and doorstop_bepinex(ctx.root):
        loaders.append("BepInEx (Doorstop)")
    if (ctx.root / "mts-launcher.jar").is_file():
        loaders.append("ModTheSpire")
    if (ctx.root / "tModLoader.dll").is_file():
        loaders.append("tModLoader")
    return {"manager_traces_on_pc": result, "loaders_in_game": loaders}
