# 以撒的结合 · 250900

Steam 工坊订阅项由游戏自动同步到游戏根目录 `<root>/mods/<dir>_<id>`，适配器以一级子目录名作为唯一 Mod ID，并从 `metadata.xml` 提取 `<name>`、`<directory>`、`<id>`、`<version>` 与 `<tag id="..."/>`。若 `ctx.workshop` 存在尚未同步到 `mods/` 的工坊项，记录为 `source="download"`，须先启动游戏同步后再启用。

各 Mod 目录下的 `disable.it` 文件用于可逆启停：停用时写入空的 `disable.it`，启用时事务性删除 `disable.it`（备份原文件以支持 `restore` 回退），不管理加载顺序。

默认按 `Binding of Isaac Repentance+`、`Binding of Isaac Repentance`、`Binding of Isaac Afterbirth+`、`Binding of Isaac Rebirth` 的顺序探测 `Documents/My Games` 下首个含 `options.ini` 或 `log.txt` 的用户目录；存在多个含 `options.ini` 的版本目录时需用 `--user` 指定实际使用的版本。

排查和启停前核对 `user/options.ini` 中的 `EnableMods` 总开关：为 `0` 时游戏会禁用全部 Mod，需在游戏 Mods 菜单按 `Tab` 或将 `EnableMods` 改回 `1`。运行时异常、资源覆盖与 Mod 更新记录对照 `user/log.txt`。
