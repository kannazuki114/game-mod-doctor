# 群星 Stellaris · 281990

只读诊断适配器。`--user` 指向 `Paradox Interactive/Stellaris` 用户目录，未指定时自动读取当前系统文档目录。检查用户目录下的 `dlc_load.json`、`mod/*.mod` 与 `logs/`，并对照 Steam 工坊目录（`281990`）检查未登记的订阅目录。

## 只读边界与配置同步

Paradox Launcher（`dowser.exe`）每次启动都会根据 `launcher-v2.sqlite` 中的当前播放集重新生成并覆盖 `dlc_load.json`。直接篡改 `dlc_load.json` 会被启动器写回，因此本适配器强制只读（`writable=false`），仅输出诊断结论与 `suggested_order` 建议顺序。请在 Paradox Launcher 播放集或 Irony Mod Manager 中调整启停与排序。

## 加载顺序与依赖解析

`dlc_load.json` 中的 `enabled_mods` 以 `mod/<文件名>.mod` 为条目按从上到下依次加载，**下方后加载的 Mod 覆盖上方内容**。`.mod` 清单中的 `dependencies` 按 `name`（不区分大小写）匹配其他已登记 Mod，依赖项必须排在当前 Mod 之前（上方）。

## 常见异常排查

- **幽灵路径（`missing_files`）**：`.mod` 声明的 `path=` 或 `archive=` 在磁盘上不存在。常见于 Steam 库迁移盘符后旧 `.mod` 仍指向原路径、退订或清理缓存后残留描述文件，需清理失效 `.mod` 或通过启动器重新拉取映射。
- **无效启用项（`unknown_entry`）**：`dlc_load.json` 启用了不存在的 `mod/*.mod` 文件，需在当前播放集中移除该条目。
- **未登记工坊目录（`source=download`）**：Steam 工坊子目录存在 `descriptor.mod` 但 `user/mod/` 尚无对应 `.mod` 登记，需先运行一次 Paradox Launcher 刷新索引后方可启用。
- **`replace_path` 覆盖冲突（`replace_path_conflict`）**：多个已启用 Mod 声明了相同的 `replace_path`（如 `common/defines`、`events`），下方后加载的 Mod 会屏蔽原版及上方 Mod 在该目录的全部文件。核对冲突列表并酌情使用兼容补丁或 Irony Mod Manager 合并处理。
- **版本与日志核对**：对照各 Mod `metadata.supported_version` 与当前游戏主版本，重点检查 `logs/error.log`（及 `game.log`、`setup.log`、`system.log`、`exceptions.log`）中首次脚本或定义报错与涉及文件；区分无害警告与阻断性加载错误。
