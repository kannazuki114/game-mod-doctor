# 暗黑地牢 1 · 262060

检查本地 mods 和工坊的 project.xml，结合 PublishedFileId、TargetBuild、资源相对路径和 app.log 定位覆盖。--user 可指定含 profile_* 的 remote 目录。每个战役可以使用不同 Mod 顺序。persist.game.json 可能是二进制，禁止当作普通 JSON 读写。读取游戏内调序截图、导出清单或玩家提供的当前顺序后再判断加载优先项。重名图像、共用本地化文件和汉化覆盖不直接判定为故障。仅给出有来源的顺序建议。
