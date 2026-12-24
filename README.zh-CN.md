# Game Mod Doctor · 游戏模组排错与静态查毒

[English](README.md) | **简体中文** | [日本語](README.ja.md) | [한국어](README.ko.md)

面向 **Google Antigravity**（兼容 [Agent Skills](https://agentskills.io/) 开放规范）的游戏 Mod 诊断、依赖排序、可逆事务修复与纯离线藏毒排查技能。全程基于 **Python 3.13+ 标准库** 实现，零第三方运行依赖。

## 核心能力

- **只读取证与依赖诊断（`discover`、`scan`）**
  - 支持跨盘多 Steam 库自动发现（含跨库工坊目录回退）与 Windows 重定向“文档”目录定位。
  - 严格区分下载目录、实际安装、配置启用与当次运行日志，自动定位缺失前置、未启用依赖、版本不符、重复实例、排序环路以及首个致命报错。
- **可逆事务化修改与回滚（`plan`、`apply`、`history`、`restore`、`bisect`、`record`）**
  - 所有配置变更强制执行“先预览摘要 `plan`，核对无误后再 `apply --confirm <digest>`”，修改前校验游戏/管理器运行进程与文件指纹，并将备份与撤销日志落盘于 `%LOCALAPPDATA%\GameModDoctor`，支持随时按事务 ID 完整恢复。
  - 内置依赖闭包的二分隔离试跑（`bisect`）与跨轮版本/日志比对（`record` / `history`）。
- **纯离线藏毒/木马静态排查（`audit`、`scan --audit`）**
  - 严格只读静态分析：绝不执行、不导入、不自动删除目标文件，跳过符号链接/联接点，内置单文件大小与高压缩比 Zip Bomb 防护。
  - 覆盖伪装双扩展名、媒体/数据文件内藏 `MZ`/`PE` 魔数头、PE/.NET 程序集（同步提取 ASCII/UTF-8 与 UTF-16LE `#US` 用户字符串堆）、`.zip` / `.jar`（`.class` 常量池）/ `.tmod`（内嵌 `.dll`）归档载荷、Lua/Shell 脚本及 Noita 沙箱解除标记。
  - 按 `critical` / `high` / `medium` / `info` 分层输出脱敏证据、文件 SHA-256 及 VirusTotal 公开哈希查询链接（严禁上传本地文件），并内置高危样本联动逆向反编译复核指引。
- **独立无损兼容补丁（`--patch`、`export-patch`）**
  - 不改写游戏本体与原 Mod，支持生成潜渊症物品 XML 标量合并补丁与星露谷 Content Patcher 2.x 独立内容包。

## 支持的游戏

### 15 款专用适配器

| 游戏 | Steam AppID | 适配级别 | 核心能力 |
| --- | --- | --- | --- |
| **潜渊症 (Barotrauma)** | `602960` | 只读 + 可逆读写 | `config_player.xml` 普通包排序、启停与物品 XML 补丁 |
| **剑士 (Kenshi)** | `233860` | 只读 + 可逆读写 | `data/mods.cfg` 排序与启停 |
| **杀戮尖塔 2 (Slay the Spire 2)** | `2868840` | 只读 + 可逆读写 | 分 Steam 账号 `settings.save`、总开关、依赖与 Godot 日志核查 |
| **星露谷物语 (Stardew Valley)** | `413150` | 只读 + 可逆启停 | SMAPI `manifest.json`、点号前缀启停（自动保护 Vortex 托管目录）、Content Patcher 导出 |
| **泰拉瑞亚 tModLoader** | `1281930` | 只读 + 可逆启停 | 纯标准库 `.tmod` `Info` 二进制依赖解析、多版本工坊主包选取、`enabled.json` 启停 |
| **杀戮尖塔 1 (Slay the Spire)** | `646570` | 只读 + 可逆读写 | ModTheSpire `mod_lists.json` 多列表读写、`.jar` `ModTheSpire.json` 依赖映射 |
| **僵尸毁灭工程 (Project Zomboid)** | `108600` | 只读 + 可逆读写 | B41/B42 `mod.info` 变体去重、`default.txt` 与存档 `mods.txt` 块级无损写回 |
| **以撒的结合 (The Binding of Isaac)** | `250900` | 只读 + 可逆启停 | `metadata.xml`、Repentance/Repentance+ `options.ini` 总开关检测、`disable.it` 事务启停 |
| **Noita** | `881100` | 只读 + 可逆读写 | `mod.xml` / `mod_id.txt` / `compatibility.xml`、分槽位 `mod_config.xml` 排序与启停 |
| **暗黑地牢 1 (Darkest Dungeon)** | `262060` | 深度只读诊断 | `project.xml`、资源覆盖排查、二进制存档只读保护 |
| **Elin** | `2135150` | 深度只读诊断 | `package.xml` `loadPriority`、`loadorder.txt`、BepInEx 与 Unity 日志 |
| **饥荒联机版 (Don't Starve Together)** | `322330` | 深度只读诊断 | 纯词法解析 `modinfo.lua`、`Master`/`Caves` `modoverrides.lua` 双分片一致性校验 |
| **群星 (Stellaris)** | `281990` | 深度只读诊断 | `dlc_load.json` 与 `.mod` 幽灵路径检测、下方覆盖顺序、`replace_path` 冲突排查 |
| **虚拟桌宠模拟器 (VPet)** | `1920960` | 深度只读诊断 | `info.lps` 与 `Setting.lps`（`onmod`/`passmod`）、未放行代码 DLL 告警 |
| **深空当铺 (Probably Stolen)** | `4348910` | 深度只读诊断 | 原生 Unity `manifest.xml`、前置依赖、`<Assemblies>` DLL 与本体同名冲突、`<Capabilities>` 权限与 `[ModLoader]`/`[ModSteamGuard]` 日志 |

### 增强通用模式（`generic`）
- 对其他任意 Steam 或自定义目录游戏提供保守只读分析，自动识别 `BepInEx`（含通过 `doorstop_config.ini` 挂载的工坊版 BepInEx）、`MelonLoader`、`info.ini`、`manifest.json`、`mod.xml`、`workshop.json` 及常见日志。

## 安装方式（Google Antigravity）

### 全局技能（推荐）
将本仓库克隆或复制到 Antigravity 个人全局技能目录：

```powershell
git clone https://github.com/kannazuki114/game-mod-doctor.git "$env:USERPROFILE\.gemini\config\skills\game-mod-doctor"
```

Antigravity 会在下一轮对话自动加载 `~/.gemini/config/skills/game-mod-doctor/SKILL.md`（同步适用于 Antigravity App、Antigravity CLI 与 Antigravity IDE），可直接用自然语言提问或输入 `/game-mod-doctor` 显式调用。

### 项目级技能
若仅需在单个项目生效，放入 `<项目根目录>/.agents/skills/game-mod-doctor/` 即可。

## 快速上手（Windows PowerShell）

需 **Windows** 与 **Python 3.13+**（`py -3`），运行命令时请始终附加 `-B` 避免在技能目录生成 `__pycache__`。

```powershell
$doctor = Join-Path $env:USERPROFILE '.gemini\config\skills\game-mod-doctor\scripts\doctor.py'

# 1. 列出本机已安装的 Steam 游戏
py -3 -B $doctor discover

# 2. 只读扫描（检查依赖、加载顺序与最新运行日志）
py -3 -B $doctor scan --game 'tmodloader'

# 3. 离线静态查毒（扫描整款游戏，或安装前直接审查压缩包/文件夹）
py -3 -B $doctor audit --game '杀戮尖塔1'
py -3 -B $doctor audit --path 'D:\Downloads\suspect-mod.zip'

# 4. 预览并应用可逆修复，或查看历史事务回滚
$preview = py -3 -B $doctor plan --game 'kenshi' --before 'Base.mod' 'Patch.mod' | ConvertFrom-Json
if ($LASTEXITCODE -eq 0) {
    py -3 -B $doctor apply --game 'kenshi' --before 'Base.mod' 'Patch.mod' --confirm $preview.digest
}
py -3 -B $doctor history --game 'kenshi'
```

## 目录结构

```text
game-mod-doctor/
├── SKILL.md                  # Antigravity 技能主清单与工作流入口
├── references/
│   ├── diagnosis.md          # 诊断取证、日志分析与本机规则手册
│   ├── repair.md             # 可逆事务修改、恢复与二分试跑手册
│   ├── security.md           # 藏毒静态排查、哈希核验与逆向复核手册
│   └── games/                # 15 份分游戏专用排查文档
└── scripts/
    ├── doctor.py             # CLI 主入口（UTF-8 JSON 输出）
    ├── discovery.py          # 多库 Steam 与 Windows 文档目录发现
    ├── diagnostics.py        # 依赖、版本、重复实例与资源重名检测
    ├── load_order.py         # 稳定拓扑排序与二分依赖闭包
    ├── logs.py               # 有界、自动脱敏的日志分析器
    ├── security.py           # 纯离线多载体静态安全审计引擎
    ├── recovery.py           # 指纹校验事务引擎与自动回滚
    ├── patches.py            # 独立 XML / Content Patcher 补丁生成
    ├── knowledge.py          # 版本作用域本机规则与历史记录
    ├── models.py             # 共享数据契约
    └── adapters/             # 15 款专用游戏适配器 + 通用适配器
```

## 安全与隐私原则

- **默认只读**：`discover`、`scan`、`audit` 不会改写任何游戏配置或存档。
- **拒绝静默写入**：`apply` 必须匹配最新 `plan` 摘要、通过进程空闲检测与文件指纹核验后才允许落盘。
- **离线零上传**：静态查毒全程在本地完成，绝不向任何第三方服务上传玩家本地文件、日志或账号信息。
