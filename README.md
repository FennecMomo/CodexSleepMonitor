# Codex 自动休眠

Windows 单用户工具。使用 Python 3.14 创建虚拟环境后运行以下 PowerShell 命令。

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/pythonw App.py start
```

省略 start 只打开窗口。传入 stop 可关闭监控窗口。最小化继续运行，关闭结束本轮。重复开启会恢复现有窗口。

间隔支持 1 到 1440 分钟，输入后回车或移开焦点应用并重计时。设置写入 interval.txt。初检、定时、手动、复查和出错的检查都计入本轮次数。手动检查也重置间隔。会话数为上次检查结果。每次开始清零。

沿用旧版当前用户 .codex 下的会话写锁和任务日志判断逻辑。待处理任务或读取异常会推迟休眠。无任务且键鼠空闲达到 600 秒后再等 30 秒复查。通过后调用 shutdown /h。不会修改 Windows 电源计划。其他电脑、独立后台进程和未写入本地记录的任务无法检测。依赖内部格式，升级 Codex 后建议核对日志。

运行 .venv/Scripts/python test_window.py 执行隔离窗口测试。休眠入口由模拟函数替代。
