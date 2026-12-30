"""EXE 入口。安装事务及无界面命令优先于 Qt 和单实例转发。"""
import Updates
from Monitor import log

try:
    result = Updates.entry()
    if result is None:
        if len(Updates.sys.argv)==1 or Updates.sys.argv[1] in ('start','tray','open','--host'):
            from SkillSync import install
            install()
        from App import main
        main()
    else:
        raise SystemExit(result)
except Exception as exc:
    log('启动或升级失败 '+type(exc).__name__+' '+str(exc)[:180])
    raise SystemExit(1)
