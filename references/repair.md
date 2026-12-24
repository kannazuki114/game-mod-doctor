# 修改、测试和恢复

## 一次可撤销操作

下列命令使用 SKILL.md 中的 `$doctor`，按 Antigravity 的 Windows PowerShell 5.1 规范执行（始终使用 `-B` 避免字节码缓存，用 `;` 与 `$LASTEXITCODE` 判断状态）。`run_command` 为非交互式环境，先执行 `plan` 并经玩家在对话或 `ask_question` 中确认后，再用相同参数与 `digest` 执行 `apply`。

```powershell
$targetArgs = @('--game','kenshi','--before','Base.mod','Patch.mod')
$preview = py -3 -B $doctor plan @targetArgs | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw $preview.error }
$preview
# 核对 previous、order、enable、disable、files 和 moves 并确认后执行
py -3 -B $doctor apply @targetArgs --confirm $preview.digest
if ($LASTEXITCODE -ne 0) { throw "apply failed" }
```

- 无额外参数时依据清单和本机有效规则稳定排序。可重复使用 `--enable ID`、`--disable ID`、`--before A B`。先核实实际 ID、配置和存档依赖。缺失前置先核实本地唯一实例。确定要启用完整前置链时加 `--with-requirements`。列出会被连带影响的反向依赖。不可用单纯的“删一半”替代依赖检查。
- `--order 路径` 读取完整启用 ID 字符串数组，未列项将停用。先与原集合做差。仅排序时 enable 和 disable 必须均为空。不要把建议顺序误当部分列表。SMAPI、tModLoader 与以撒的结合仅支持启停（由加载器或游戏内部管理顺序）；饥荒联机版、群星、桌宠 VPet 与深空当铺当前为只读深度诊断。拒绝来源冲突、循环、无法识别的目标或游戏正在运行时写入。
- 备份和日志位于 %LOCALAPPDATA%/GameModDoctor。保持相同的游戏、路径、账号及 `--state` 参数。修改前校验指纹与运行进程；配置复读失败时自动回滚。若出现外部修改，停止并保留冲突提示。
- 撤销时用 `history --game 游戏`，按正确的事务 ID 执行 `restore --game 游戏 --transaction ID`，然后重新扫描。prepared 表示上次中断，优先检查并恢复。多轮改动从最近一轮往前恢复。备份失效、文件已被游戏改写、哈希不符或管理器正在部署时，保留两份差异并重新评估。不要强制覆盖新数据。
- 补丁参数用 `--patch 规格.json`，与启停分开。生成后检查清单、版本、目标 ID 和覆盖次序。上游更新后比较原始数据与三方输入，重新生成并验证。禁止重写原 Mod、游戏本体、二进制或已有存档。

## 分组和试跑

1. 先记录原环境和稳定复现步骤。`bisect --game 游戏 --keep 框架ID --suspect ID1 --suspect ID2` 生成两组启用集合；选项可重复，不传 suspect 则划分全部未固定项。检查两组是否遗漏未声明的基础框架、已有存档需要的内容或库依赖。
2. 用户要求实际测试时，在独立档案或测试副本中保存某组 JSON 数组，使用 --order 预览再应用。先验证副本中的 user、root、workshop 都指向预期位置。不能隔离存档时仅测试主菜单启动，涉及读档的复现交由玩家选择测试档案。未获试跑指令时只给出分组。
3. 用游戏或管理器正常入口启动，等到目标阶段，查看本轮新增日志。每轮用 record 记下组别、版本和复现结果。完全退出游戏后恢复测试配置。区分两组都失败（查共同依赖）、各自正常（查跨组交互）、一组失败（缩小该组）。保留最小复现组合及正常对照。
4. 最后恢复原配置并复读，再应用确认过的正式修复。配置通过和游戏运行通过单独报告。
