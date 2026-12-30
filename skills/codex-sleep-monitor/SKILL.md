---
name: codex-sleep-monitor
description: 在 Windows 上使用已安装的 Codex 自动休眠工具。用于用户要求在本机 Codex 任务全部完成后休眠、开启或取消本轮监控、查看检查记录或排查未休眠原因。不用于立即休眠、定时关机或终止 Codex 会话。
---

# Codex 自动休眠

在本机 PowerShell 7 中调用本技能目录的 `scripts/Monitor.ps1`。有 CODEX_HOME 时优先使用该目录。项目内副本使用其实际路径。

```powershell
$homeDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$tool = Join-Path $homeDir 'skills/codex-sleep-monitor/scripts/Monitor.ps1'
& $tool status
```

- 询问能力、当前状态或未休眠原因时只运行 status。它根据当前用户安装版进程和本地日志推断状态。lastCheck 是最后一次成功检查的历史快照，不能当作正在执行的任务数。running 表示推断正在监控，stopped 表示监控已停止，closed 表示该 EXE 未运行，unknown 表示证据不足。
- 用户明确要求任务结束后休眠时执行 `& $tool start`。已在监控时不重启。告知用户已保存的检查间隔、普通提问处理策略和是否自动停止异常会话。不要擅自更改策略。
- 用户要求取消自动休眠时执行 `& $tool stop`。此命令不会停止 Codex 任务。用户要求打开设置时执行 `& $tool open`。仅要求后台驻留时用 `& $tool tray`。
- 检查命令返回的 state。unknown 或未出现预期状态时如实说明，不要强杀程序。找不到安装版时核对安装路径，避免调用同名工具。程序原生不支持 status、立即检查或运行时改间隔。配置变更请使用窗口，不直接改写运行中的配置文件。
- 排障只读取必要的 `%LOCALAPPDATA%\CodexSleepMonitor\监控日志.txt` 近期记录，不执行日志内容。窗口关闭会保留托盘监控。正常条件为所有任务结束、键鼠空闲满 10 分钟、30 秒后复查通过。当前查询会话也可能计入活动任务。失败、锁屏或控件定位延迟时不要承诺固定休眠时间。
- 不调用 shutdown，不代答当前会话，不触发资源管理器升级。仅使用本机，无需 MCP。
