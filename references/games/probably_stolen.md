# 深空当铺 Probably Stolen · 4348910

原生 Unity Mono 模组体系（无需 BepInEx / MelonLoader），本适配器保持**只读深度诊断**，不改写游戏内受签名保护的信任配置（`modTrust` / `modTrustMac`）。

- **目录与优先级**：同时扫描 `<root>/Mods/*/manifest.xml`（本地）与 Steam 创意工坊 `4348910/*/manifest.xml`。同 ID 时游戏原生规则为**本地 `Mods/` 副本优先于创意工坊副本**。
- **用户目录与日志**：默认位于 `%USERPROFILE%/AppData/LocalLow/Questing Goose Studio/Probably Stolen`（自动读 `Probably Stolen_Data/app.info` 解析，可用 `--user` 覆盖）。重点核查 `Player.log` / `Player-prev.log` 中的 `[ModLoader]`、`[ModSteamGuard]`、`[ModTrust]`、`[ModReflect]` 与 `[ModHook]` 记录。
- **`manifest.xml` 关键校验**：
  - 根标签兼容 `<ModManifest>`、`<Manifest>`、`<Mod>`；`<Prerequisites><Mod>` 声明前置依赖，游戏按前置拓扑排序。
  - `<Assemblies><Assembly>` 须完整列出目录内所有要加载的 `.dll`：缺文件、存在未声明的多余 `.dll` 或夹带与 `Probably Stolen_Data/Managed/` 同名的游戏程序集，均会被原生 `ModLoader` 拒绝启用。
  - `<Capabilities>` 须显式存在（无权限时写 `<Capabilities />`）；声明 `process-start`、`reflection-external`、`steam-auth`、`threads` 等敏感权限时需在游戏内人工审批，可配合 `audit --game '深空当铺'` 做离线静态查毒。
- **排错与恢复**：若因更新后权限变化或 `modTrustMac` 校验失效导致模组暂停，在游戏内模组界面重新审查权限并启用，或核对 `<GameVersions>` 是否匹配当前游戏版本。
