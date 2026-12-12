# 桌宠 VPet · 1920960

扫描本地 `mod/*/info.lps`（内置 `0000_core` 标记为 `core`）与工坊 `*/info.lps`。`info.lps` 使用 LinePutScript 格式（`key#value:|`），以 `vupmod` 字段作为逻辑名称与 Mod ID（缺失时回退目录名），同时提取 `author`、`ver`、`gamever`、`itemid`、`intro`，并递归检测目录及子目录是否存在 `.dll` 代码插件。`Setting.lps` 按逻辑名不区分大小写匹配，若本地与工坊存在重名或大小写重名会互相覆盖，需核实实际生效目录。

游戏根目录 `Setting.lps` 使用 `onmod:|mod1:|mod2:|` 记录已启用 Mod，使用 `passmod:|mod1:|` 记录已授权执行代码的 Mod 集合。若已启用 Mod 含有 `.dll` 插件但名称未出现在 `passmod` 中，适配器会报告 `unapproved_code_mod`，需引导玩家在游戏内 Mod 管理界面手动授权放行该代码 Mod，否则脚本功能不会生效；若 `onmod` 引用了本地与工坊均未找到的名称，则报告 `unknown_entry`。

收集游戏根目录下的 `*.log` 与 `check.txt` 用于定位运行报错与 `gamever` 兼容性问题。由于 `Setting.lps` 混排桌宠位置、语言、存档路径等全局配置，本适配器严格保持只读诊断，不直接改写 `Setting.lps`；如需启停或授权代码 Mod，请在游戏内设置中操作。
