"""命令行与同一 Windows 用户的 Qt 主线程通信。"""
import ctypes as C
import json
import math
import os
import subprocess
import sys
import time
import hashlib
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtCore import QTimer
from Monitor import base, scan, kernel
from Updates import VERSION, atomic

PIPE = 'CodexSleepMonitor-'+hashlib.sha256(str(base).lower().encode()).hexdigest()[:24]
MODES = ('defer','auto','off')
HELP = 'status [--json] | start [--interval 1..1440] [--action hibernate|shutdown] [--antigravity true|false] | check | config [--interval N] [--antigravity true|false] [--reply defer|auto|off] [--stop-on-error true|false] | stop | exit | open | tray'


def parse(args):
    command,*rest=args
    allowed={'config':{'--reply','--interval','--stop-on-error','--antigravity'},'start':{'--interval','--action','--antigravity'},
             'status':set(),'stop':set(),'exit':set(),'check':set()}
    if command not in allowed or len(rest)%2:
        raise ValueError(HELP)
    options={}
    for k,v in zip(rest[::2],rest[1::2]):
        if k not in allowed[command] or k in options:
            raise ValueError(HELP)
        if k=='--interval' and (not v.isdecimal() or not 1<=int(v)<=1440):
            raise ValueError('interval: 1..1440')
        if k=='--reply' and v not in MODES:
            raise ValueError('reply: defer|auto|off')
        if k=='--action' and v not in ('hibernate','shutdown'):
            raise ValueError('action: hibernate|shutdown')
        if k in ('--antigravity','--stop-on-error') and v not in ('true','false'):
            raise ValueError(k+' true|false')
        options[k]=v
    return command,options


def snapshot(w,live):
    return dict(ok=True,version=VERSION,state=('running' if w.running else 'stopped') if live else 'closed',
        action='shutdown' if w.off_btn.isChecked() else 'hibernate',antigravity=w.ag.isChecked(),
        intervalMinutes=w.interval.value(),reply=MODES[w.mode],stopOnError=w.errors.isChecked(),
        checkCount=int(w.count.text()),checking=w.pending is not None,
        remainingSeconds=max(0,math.ceil(w.deadline-time.monotonic())) if w.running else None,
        confirming=w.running and w.confirm,lastCheck=w.last_check,control=w.watch.status if w.watch else None)


def execute(w,args,live):
    command,opts=parse(args)
    if '--interval' in opts:
        minutes=int(opts['--interval'])
        atomic(base/'interval.txt',minutes)
        w.interval.setValue(minutes)
    if '--reply' in opts or '--stop-on-error' in opts:
        mode=MODES.index(opts.get('--reply',MODES[w.mode]))
        errors=opts.get('--stop-on-error',str(w.errors.isChecked()).lower())=='true'
        atomic(base/'policy.json',[mode,errors])
        if (mode,errors)!=(w.mode,w.errors.isChecked()):
            w.mode=mode
            w.errors.setChecked(errors)
            w.control()
            w.policy_labels()
    if '--antigravity' in opts:
        enabled=opts['--antigravity']=='true'
        atomic(base/'antigravity.json',enabled)
        w.ag.setChecked(enabled)
    if '--action' in opts:
        (w.off_btn if opts['--action']=='shutdown' else w.sleep_btn).setChecked(True)
    if command=='start' and not w.running:
        w.switch()
    if command in ('stop','exit'):
        w.stop()
    if command=='exit' and live:
        QTimer.singleShot(100,w.exit_app)
        return dict(snapshot(w,live),state='exiting')
    if command=='check':
        if w.running:
            if w.pending is None:
                w.manual()
            return None
        busy,secs,warm=scan(w.ag.isChecked())
        return dict(snapshot(w,live),check=dict(pending=busy,idleSeconds=secs,preloaded=warm))
    return snapshot(w,live)


def listen(w):
    server=QLocalServer(w)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    def accept():
        while server.hasPendingConnections():
            sock=server.nextPendingConnection()
            sock.setReadBufferSize(4096)
            sock.disconnected.connect(sock.deleteLater)
            def process(s=sock):
                if not s.canReadLine():
                    return
                s.readyRead.disconnect()
                def finish(result):
                    if s.isOpen():
                        s.write(json.dumps(result).encode()+b'\n')
                        s.disconnectFromServer()
                try:
                    args=json.loads(bytes(s.readLine()))
                    if not isinstance(args,list) or not all(isinstance(x,str) for x in args):
                        raise ValueError()
                    result=execute(w,args,True)
                    if result is not None:
                        finish(result)
                    else:
                        timer=QTimer(s)
                        def done():
                            if w.pending is None:
                                timer.stop()
                                finish(snapshot(w,True))
                        timer.timeout.connect(done)
                        timer.start(100)
                except Exception as exc:
                    finish(dict(ok=False,error=str(exc)))
            sock.readyRead.connect(process)
            if sock.canReadLine():
                process()
    server.newConnection.connect(accept)
    if not server.listen(PIPE):
        raise RuntimeError(server.errorString())
    return server


def remote(args):
    sock=QLocalSocket()
    sock.connectToServer(PIPE)
    if not sock.waitForConnected(250):
        return None
    sock.write(json.dumps(args).encode()+b'\n')
    sock.flush()
    while not sock.canReadLine():
        if not sock.waitForReadyRead(30000) and not sock.canReadLine():
            raise TimeoutError('监控程序未响应')
    return json.loads(bytes(sock.readLine()))


def invoke(args):
    from App import Window
    command,_=parse(args)
    reply=remote(args)
    if reply is not None:
        return reply
    if command=='start':
        cmd=[sys.executable]
        if not getattr(sys,'frozen',False):
            cmd.append(str(base/'App.py'))
        subprocess.Popen(cmd+['--host'],env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1'),
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            close_fds=True,creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(100):
            time.sleep(.15)
            reply=remote(args)
            if reply is not None:
                return reply
        raise TimeoutError('启动监控窗口超时')
    return execute(Window(),args,False)


def run(args):
    path=None
    try:
        args=list(args)
        if '--output' in args:
            i=args.index('--output')
            path=args.pop(i+1)
            args.pop(i)
        if '--json' in args:
            args.remove('--json')
        reply=dict(ok=True,usage=HELP) if args in (['--help'],['-h']) else invoke(args)
    except Exception as exc:
        reply=dict(ok=False,error=str(exc))
    line=json.dumps(reply,ensure_ascii=False)+'\n'
    if path:
        with open(path,'x',encoding='utf8') as out:
            out.write(line)
    elif sys.stdout is not None:
        print(line,end='')
    else:
        kernel.GetStdHandle.restype=C.c_void_p
        handle=kernel.GetStdHandle(-11)
        if not handle or handle==C.c_void_p(-1).value:
            kernel.AttachConsole(-1)
            handle=kernel.GetStdHandle(-11)
        if handle:
            written=C.c_ulong()
            data=line.encode('utf8')
            if not kernel.WriteConsoleW(C.c_void_p(handle),line,len(line),C.byref(written),None):
                kernel.WriteFile(C.c_void_p(handle),data,len(data),C.byref(written),None)
    return 0 if reply.get('ok') else 2
