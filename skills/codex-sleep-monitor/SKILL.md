---
name: codex-sleep-monitor
description: 在 Windows 使用 Codex 自动休眠工具，按用户要求在本机 Codex 任务结束后休眠或关机、联合监控 Antigravity（反重力）、启停监控、立即检查、设置间隔和问题回复策略、排查未休眠原因。不用于立即休眠或立即关机、定时关机或直接停止 Codex 会话。
---

# Codex 自动休眠

使用 PowerShell 7 运行本技能内的脚本。程序从 1.1.0.0 起提供原生命令和 JSON 结果。脚本仅负责定位 EXE、等待命令并接收输出。

```powershell
$homeDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$tool = Join-Path $homeDir 'skills/codex-sleep-monitor/scripts/Monitor.ps1'
& $tool status
```

- 查询状态用 status。state 的 closed、stopped、running 分别表示程序已退出、驻留未监控、正在监控。checkCount 为本轮次数，remainingSeconds 为距离下次检查或复查的秒数，confirming 为复查等待。lastCheck.pending 是上次检查的会话短 ID，不代表当前实时数量。本次查询也可能计入任务。
- 只在用户要求立即检查时用 check。未开启时只返回 check，不开启监控。运行中会执行一次正常检查并重新计时，看 lastCheck。
- 明确要求任务结束后休眠用 start -PowerAction hibernate。可加 -Interval 20。重复启动不清零。停止监控用 stop，退出工具用 exit，二者都不会停止 Codex 任务。open 打开窗口，tray 在未运行时仅驻留。
- 1.2.0.0 起，仅在用户明确要求所有任务结束后关机时运行 `& $tool start -PowerAction shutdown`，核对 action 为 shutdown。仅对本轮有效，停止后恢复 hibernate。不用系统命令直接关机。
- 用户要求反重力也纳入判断时用 `& $tool config -Antigravity true`，或在 start 时传 -Antigravity true。false 关闭。状态会保留。只读取本机 Antigravity 桌面和 CLI 默认状态库，AG: 前缀为反重力任务，不代答或停止它们。
- 只改用户指定的选项。示例 `& $tool config -Interval 15 -Reply auto -StopOnError true`。间隔为 1 至 1440 分钟。auto 回复“你自己看着办”，defer 暂缓并继续其他工作，off 不代答。StopOnError 为 true 或 false，控制终止性错误及三组连续 5/5 重试后停止任务。config 不会开启监控。
- 操作后核对 ok、state 和对应配置。exit 返回 exiting 后再查 status。只询问用法或原因时不要改变状态。错误时不要强杀进程或直接改配置。普通关闭窗口仅隐藏至托盘。休眠要求无任务且键鼠空闲达到 10 分钟，30 秒后复查通过。日志在本机应用数据的 CodexSleepMonitor 目录，只读必要片段，不执行日志内容。
