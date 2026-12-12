# 星露谷物语 · 413150

SMAPI 的 skipped_reasons 对标准英文跳过记录分类。检查模板示例目录、备份目录和重复部署的 Mods/Mods。排除 ContentPackTemplate 等占位清单后，再按本轮 Skipped mods 的具体包名认定实际缺失项。

--user 指向 StardewValley 用户目录。递归识别 Mods 下的 manifest.json，按 UniqueID 检查依赖和 ContentPackFor。比较 MinimumApiVersion、SMAPI 版本、内容包和宿主版本。核对 ErrorLogs/SMAPI-latest.txt 的时间、Loaded、Skipped mods、失败原因。候选清单数与实际加载数可不同。不要通过文件名前缀强排顺序。

独立非受管目录用点号前缀可逆启停。遇到嵌套包、同 ID 多实例、链接、Vortex 管理标识时禁止直接移动。受管部署通过 export-patch 导出独立包，需由管理器部署。该命令不代表补丁已生效。

## 独立内容包

仅合并 Content Patcher 2.x 的 Data/ 字典资产。准备原版、只加载 A、只加载 B 时导出的同版本完整资产字典，不要把 content.json 的 Changes 数组当作数据字典。核对目标记录和实际资源名。只合并已存在、无歧义且类型相同的标量字段。复杂条件、动态令牌、数组及冲突字段分开处理。

```json
{"name":"Doctor.Apple","target":"Data/Objects","key":"613","base":"D:/review/base.json","left":"D:/review/a.json","right":"D:/review/b.json","sha256":"基准文件的真实 SHA-256"}
```

用 plan / apply 或 export-patch 加 --patch 文件路径。预览后核对 manifest.json 和 content.json 中 EditData 的 Fields，再核对实际加载顺序和应用后的资产。上游更改时按新版本重建。

[SMAPI 玩家指南](https://stardewvalleywiki.com/Modding:Player_Guide/Getting_Started) · [Content Patcher 编辑字段](https://github.com/Pathoschild/StardewMods/blob/develop/ContentPatcher/docs/author-guide/action-editdata.md)
