"""Generate separate data-only patches. The caller stages all output transactionally."""

import copy
import hashlib
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from adapters import barotrauma
from models import Changes, Mod


def _read(spec):
    files = []
    for role in ("base", "left", "right"):
        path = Path(spec[role])
        if not path.is_absolute() or not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("补丁输入必须为不超过 32 MiB 的绝对文件路径")
        files.append(path.read_bytes())
    if hashlib.sha256(files[0]).hexdigest() != spec["sha256"].lower():
        raise ValueError("base sha256 不一致")
    return files


def _merge(base, left, right):
    if not all(isinstance(x, dict) and x.keys() == base.keys() for x in (base, left, right)):
        raise ValueError("只合并现有字段，新增或删除字段需单独判断")
    updates = {}
    for name, old in base.items():
        a, b = left[name], right[name]
        if not type(old) is type(a) is type(b):
            raise ValueError(f"{name} 类型不一致")
        if a == old and b == old:
            continue
        if a != old and b != old and a != b:
            raise ValueError(f"互斥字段: {name}")
        if not isinstance(old, (str, int, float, bool)):
            raise TypeError(f"非标量字段: {name}")
        updates[name] = b if a == old else a
    if not updates:
        raise ValueError("没有可合并的改动")
    return updates


def _item(data, key):
    matches = [
        item
        for item in ET.fromstring(data).iter()
        if item.tag.casefold() == "item" and item.get("identifier", "").casefold() == key.casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"必须恰有一个完整的 Item: {key}")
    return matches[0]


def _baro(report, name, key, data):
    items = [_item(d, key) for d in data]
    base = items[0]
    for other in items[1:]:
        if (other.text or "").strip() != (base.text or "").strip() or (
            [ET.tostring(n) for n in other] != [ET.tostring(n) for n in base]
        ):
            raise ValueError("子节点差异须人工合并")
    delta = _merge(*(item.attrib for item in items))
    if {"identifier", "variantof"} & {k.lower() for k in delta}:
        raise ValueError("不能改写标识或继承关系")
    base.attrib.update(delta)
    if "%moddir%" in ET.tostring(base, encoding="unicode").casefold():
        raise ValueError("原包相对资源路径在独立目录中会失效，需先核实资源来源")
    xml = ET.Element("Override")
    xml.append(base)
    folder = report.ctx.root / "LocalMods" / name
    if folder.exists():
        raise ValueError("独立补丁目录已存在")
    attributes = {"name": name, "corepackage": "false", "modversion": "1.0.0"}
    core = report.ctx.root / "Content/ContentPackages/Vanilla.xml"
    if core.exists():
        version = ET.parse(core).getroot().get("gameversion")
        if version:
            attributes["gameversion"] = version
    manifest = ET.Element("contentpackage", attributes)
    ET.SubElement(manifest, "Item", file="%ModDir%/Items.xml")
    amended = copy.copy(report)
    patch = Mod("local:" + name, name, folder)
    amended.mods = report.mods + [patch]
    files = {
        folder / "Items.xml": ET.tostring(xml, encoding="utf-8", xml_declaration=True),
        folder / "filelist.xml": ET.tostring(manifest, encoding="utf-8", xml_declaration=True),
    }
    files.update(barotrauma.plan(amended, [patch.id, *report.active]).files)
    return Changes(files)


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _stardew(report, name, key, data, target):
    cp = [m for m in report.mods if m.id.casefold() == "pathoschild.contentpatcher" and m.active]
    if len(cp) != 1 or not re.match(r"^2\.", cp[0].version):
        raise ValueError("需要唯一已启用的 Content Patcher 2.x")
    if not re.fullmatch(r"Data/[\w/-]+", target) or any(not s for s in target.split("/")):
        raise ValueError("仅支持 Data/ 下的单个数据资产")
    docs = [json.loads(d) for d in data]
    if not all(isinstance(x, dict) and key in x for x in docs):
        raise ValueError("需要三个完整资产字典中的同一条记录")
    fields = _merge(*(doc[key] for doc in docs))
    if any("{{" in str(v) for v in [key, *fields.keys(), *fields.values()]):
        raise ValueError("不能安全处理动态令牌")
    root = report.ctx.root / "Mods" / name
    if root.exists():
        raise ValueError("独立补丁目录已存在")
    manifest = {
        "Name": name,
        "UniqueID": name,
        "Author": "Game Mod Doctor",
        "Version": "1.0.0",
        "Description": "Local compatibility patch for " + target,
        "ContentPackFor": {"UniqueID": cp[0].id, "MinimumVersion": "2.0.0"},
    }
    content = {
        "Format": "2.0.0",
        "Changes": [{"Action": "EditData", "Target": target, "Fields": {key: fields}}],
    }
    return Changes({root / "content.json": _json(content), root / "manifest.json": _json(manifest)})


def plan_patch(report, spec):
    if not report.writable:
        raise ValueError("当前配置仅支持分析，禁止直接部署")
    name, key = spec["name"], spec["key"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,45}\.[A-Za-z0-9_-]{1,45}", name) or not key:
        raise ValueError("需有效的 Author.Name 补丁 ID 和非空记录键")
    if any(m.id.casefold() in {name.casefold(), "local:" + name.casefold()} for m in report.mods):
        raise ValueError("补丁 ID 重复")
    data = _read(spec)
    if report.ctx.game == "barotrauma":
        return _baro(report, name, key, data)
    if report.ctx.game == "stardew":
        return _stardew(report, name, key, data, spec["target"])
    raise ValueError("此游戏尚未验证独立补丁格式")
