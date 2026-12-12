# 潜渊症 · 602960

游戏根目录的 config_player.xml 仅修改 contentpackages 下 regularpackages。核心包保留原状。--user 指向 Daedalic Entertainment GmbH/Barotrauma。检查 LocalMods、WorkshopMods/Installed 和工坊下载副本。download 表示尚未映射到实际安装目录，不可直接启用。

顺序按界面从上到下。Above 是当前包排在依赖目标上方，Below 在下方。只声明必需时不推断顺序。核查一个依赖声明中的替代项、可选项和 DLC。item-override 只表明显式覆盖。对照两个包的 filelist.xml 与实际 Item 节点，检查 identifier、variantof、路径和最终字段。项目解析仅覆盖声明为 %ModDir% 路径的物品 XML。脚本问题另查 LuaCs 日志。

## 生成独立补丁

先确认参与合并的两包正在实际生效。用三份完整 XML（原版、A、B），每份恰好含一个该 identifier 的 Item。对基准文件使用 Get-FileHash -Algorithm SHA256。将以下规格替换为实际绝对路径和小写摘要，保存到游戏外的工作目录。只合并同一既有物品的标量属性，保留完整子树；子节点、继承、字段集或同字段取值冲突需人工决定。检查 %ModDir% 等资源引用在新目录中是否有效，无法确认时不得部署。

```json
{"name":"Doctor.Apple","key":"apple","base":"D:/review/base.xml","left":"D:/review/a.xml","right":"D:/review/b.xml","sha256":"基准文件的真实 SHA-256"}
```

用 plan / apply 加 --patch 文件路径。生成 LocalMods/Doctor.Apple 下的 filelist.xml 和 Items.xml，将 local:Doctor.Apple 放在普通包顶部。检查预览中的新增项和旧顺序。启动后确认无解析错误、覆盖字段符合预期。

[游戏依赖文档](https://regalis11.github.io/BaroModDoc/Intro/ContentPackageDependencies.html) · [XML 继承和覆盖](https://regalis11.github.io/BaroModDoc/Intro/Overrides.html)
