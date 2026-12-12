# 杀戮尖塔 2 · 2868840

长日志核对最后一次 Loaded Mods / Registered Mods、Mod List、deferred loading finished 而非首阶段计数。workshop_order_matches 按工坊 ID 映射，只对完整工坊列表可比较。注意 Test/Beta 分支与“已隔离皮肤提供者”等接管记录。若排序被阻断，单独核对总开关及各项勾选。

--user 指向 SlayTheSpire2 用户目录。多个 Steam 账号时指定 --profile 账号目录名。配置来自 steam/账号/settings.save 的 mod_settings.mod_list 及 mods_enabled 总开关。active_mods.json 只作运行证据，complete 为 false 时不能推断所有 Mod 已加载。

比较来源、id、dependencies、min_version、min_game_version 和当前游戏版本。重复 ID 时核对工坊目录、正式版与测试版、禁用条目，不凭显示名决定保留哪个。修复前检查 global_enabled 和 unchecked，防止改动已有但总开关关闭的勾选。只改变目标顺序和启用标志，保留其他设置。重新启动后复查 Godot 日志，注意旧日志与本轮游戏版本是否一致。
