# Noita · 881100

读取并管理用户目录下的 `save00/mod_config.xml`。`--user` 指向 `AppData/LocalLow/Nolla_Games_Noita`，多存档槽位时用 `--profile` 切换目录名（如 `save01`、`save02`）。配置按 XML 中 `<Mod>` 从上到下的顺序加载，靠后条目可覆盖靠前条目的同名资源或追加 Lua 脚本。

本地模组扫描游戏根目录 `mods/*/mod.xml`（文件夹名对应配置中的 `name`，且 `workshop_item_id="0"`）；工坊模组扫描对应 Steam 工坊目录下的 `*/mod.xml`，并读取同目录 `mod_id.txt` 作为逻辑名以对齐配置中的 `name` 属性。工坊模组若缺少 `mod_id.txt` 或与本地同名，则结合数字目录名 `workshop_item_id` 消歧。

解析 `mod.xml` 中的 `name`、`description`、`tags` 与 `request_no_api_restrictions`，以及可选 `compatibility.xml` 的 `version_built_with`。其中 `request_no_api_restrictions="1"` 表示模组请求解除 Lua 沙箱限制（允许访问本地文件系统或执行不安全 API），排错及启用来源不明的模组时需重点核实该权限提示。

修改 `mod_config.xml` 时保留既有条目的 `settings_fold_open` 等属性与未启用历史记录，仅调整启用状态与列表顺序；若配置缺失、XML 损坏、存在重复条目或配置中启用了未发现的模组（`unknown_entry`），自动设为只读。运行时诊断核对游戏根目录下的 `logger.txt` 中的加载次序、Lua 报错与崩退上下文。
