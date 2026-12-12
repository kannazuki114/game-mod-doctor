# 饥荒联机版 · 322330

当前适配器为只读深度诊断模式，不修改 `modoverrides.lua` 或 `modsettings.lua`。默认读取游戏目录 `mods/*` 与 Steam 工坊目录，并以用户目录（`Klei/DoNotStarveTogether`，支持回退或 `--user` 切换至 `DoNotStarveTogetherBetaBranch`）中的集群配置与日志核对实际启用状态。存在多个存档集群或账号目录时，通过 `--profile Cluster_1` 或 `--profile <账号目录>/Cluster_1` 指定目标集群；未指定且存在多集群时 `active` 留空，仅做全局问题排查。

本地模组 ID 取目录名，工坊模组 ID 统一映射为 `workshop-<工坊ID>` 与配置键一致。纯文本解析 `modinfo.lua` 顶层字段：`name`、`version`、`api_version`（联机版现行通常为 `10`）、`priority`（数值越大越先加载，默认 `0`）、`dst_compatible`、`all_clients_require_mod`、`client_only_mod`、`server_only_mod`。若 `dst_compatible = false` 触发 `incompatible_dst` 告警；工坊目录仅含 `*_legacy.bin` 旧版归档时无法读取明文信息。同时核查 `mods/modsettings.lua` 是否存在未注释的 `ForceEnableMod("...")` 强制加载项（会绕过存档配置生效）。

`Cluster_*/Master/modoverrides.lua` 与 `Cluster_*/Caves/modoverrides.lua`（含 `<userid>/Cluster_*` 结构）仅按各模组表块一级字段提取 `enabled = true/false`，不受内部 `configuration_options` 干扰。若同一集群同时具备地上 `Master` 与洞穴 `Caves` 分片，任意非 `client_only_mod` 模组仅在一侧启用或另一侧缺失配置均会触发 `shard_mismatch` 告警——未同步开启服务端/全员必装模组常导致下洞穴或返回地面时掉线、提示模组不匹配。

日志排查结合客户端与分片服务端交叉定位：`client_log.txt` 与 `client_chat_log.txt` 记录客户端 UI、渲染与联机握手异常；各集群 `Master/server_log.txt` 与 `Caves/server_log.txt` 记录世界加载、`ModIndex` 装载清单及服务器 `LUA ERROR stack traceback:` 首个崩溃堆栈。修改任何存档模组列表后应确保地上与洞穴配置同步，并在重进存档后复查对应分片日志时间与首错。
