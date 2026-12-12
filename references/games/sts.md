# 杀戮尖塔 · 646570

配置来自 `%LOCALAPPDATA%/ModTheSpire/mod_lists.json` 的 `lists` 字段，默认选中 `defaultList` 指向的列表，可用 `--user` 指定配置目录、用 `--profile` 切换列表名称（目标列表不存在时标为不可写）。

扫描游戏目录 `mods/*.jar` 与工坊目录 `*/*.jar`，通过 `zipfile` 读取不区分大小写匹配的 `ModTheSpire.json`。以 `.jar` 文件名作为模组 ID 并严格对齐 `mod_lists.json`，将 `dependencies` 中的 `modid` 映射到唯一 `.jar` 后加入前置与顺序约束；找不到时保留原 `modid` 触发缺失告警，映射多个 `.jar`、同名多来源冲突、列表重复项或未知 `.jar` 时只读诊断。

`modid` 为 `modthespire` 的启动器本体会被自动排除并在提示中标注已跳过，不可作为普通 Mod 停用。排错优先核对游戏根目录 `sendToDevs/logs/SlayTheSpire.log` 与 `SlayTheSpire.log` 的载入日志与异常栈。
