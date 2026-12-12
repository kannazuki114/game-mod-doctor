# 僵尸毁灭工程 · 108600

`--user` 指向 `Zomboid` 用户目录（默认 `~/Zomboid`）。默认读取 `mods/default.txt`；指定 `--profile` 时在 `Saves/` 下按相对路径或存档名唯一匹配 `mods.txt`，匹配多个或无匹配时保持只读。仅重写 `mods { ... }` 块内容，完整保留 `VERSION`、`maps { ... }` 块、原 BOM 与换行格式。

## B41 / B42 清单与变体

同时扫描 `user/mods`、游戏根目录 `mods` 与工坊 `<workshop>/<itemid>/mods/<mod_dir>`。同一 `<mod_dir>` 下存在多个 `mod.info` 变体时按 `42/mod.info` → `42.0/mod.info` → `common/mod.info` → 根 `mod.info` 优先采用其一，并将全部路径记入 `metadata.variants`，不拆分为重复实例。

- `id` 缺失时回退目录名；`require`、`loadAfter`、`loadBefore`、`incompatible` 按逗号或分号分隔并清洗前导 `\` 与首尾空白。
- `require` 只保证前置存在，`loadAfter` / `loadBefore` 约束加载顺序；双方已启用且存在 `incompatible` 声明时触发警告。
- B42 配置中常见的 `mod = \ModID,` 条目在比对时自动去除前导 `\` 匹配 Mod ID，写回时保留既有条目的原写法。
- `versionMin`、`versionMax` 记入 `metadata`，容忍 `mod.info` 重复 `poster=` 行并忽略空行与注释。

对照 `user/console.txt` 与 `user/Logs/*.txt` 最新日志排查 Lua 报错、缺失前置、地图冲突与加载失败。
