# tModLoader · 1281930

`--user` 指向 `Documents/My Games/Terraria/tModLoader` 用户目录。核心配置文件为 `Mods/enabled.json`（UTF-8 字符串数组，按 Mod 内部名记录已启用项）。

## 扫描与多版本工坊

- 本地模组位于 `user/Mods/*.tmod`；工坊模组位于 `<workshop>/<itemid>/**/*.tmod`。
- 同一工坊目录下常并存多个历史版本子目录（如 `2022.7`、`2025.6`、`2026.1`），按路径版本号选取最新 `.tmod` 作为主包，其余旧版本记入 `other_versions`。
- 若存在 `<itemid>/workshop.json`，将 `Tags` 与 `SteamEntryId` 并入元数据供核查。
- 同时存在同内部名的本地与工坊实例时记为歧义只读，须先由玩家确认来源再修改配置。
- `enabled.json` 仅支持常规 JSON 数组，损坏或包含未知条目、重复条目时保持只读并报告对应问题。

## 依赖、顺序与日志

- 解析 `.tmod` 二进制 `Info` 块中的 `modReferences`（含 `@最低版本`）、`weakReferences`、`sortAfter`、`sortBefore`、`side` 与 `tMLVersion`。
- `enabled.json` 仅支持可逆启停，不要通过调整数组顺序强排；tModLoader 运行时根据 `modReferences` 与 `sortBefore`/`sortAfter` 自动决定实际加载顺序。
- 启用需要前置的模组时结合 `--with-requirements` 补全 `modReferences`，同时核对目标版本是否满足最低要求。
- 排错日志读取游戏根目录 `tModLoader-Logs/*.log`（如 `client.log`、`server.log`、`Launch.log`），不要追踪用户目录下的 `Logs.lnk` 快捷方式。
- 核对日志中的 `Loading Mod:` 记录、缺失前置、最低版本、`tMLVersion` 与双端侧别（`Both`/`Client`/`Server`/`NoSync`）定位加载失败或联机不同步。
- 应用启停变更前须确认 `tModLoader.exe` 与 `Terraria.exe` 均已退出，并保留事务 ID 以便回退。
