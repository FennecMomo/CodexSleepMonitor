"""普通启动的 Codex。只在存在候选操作时启动有时限的 UIA 工作进程。"""
import ctypes as C
import json
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from Monitor import assets, base, db, log, idle
from Sessions import Session, advance, records, unique

answers = ('暂缓这个问题，等后续处理。请继续其他不依赖此问题的工作。','你自己看着办','')
gate = threading.Lock()
hidden = dict(creationflags=subprocess.CREATE_NO_WINDOW)
worker = assets/'tools/Control-Codex.ps1'


@lru_cache
def shell():
    # 从桌面快捷方式启动时，Codex 内置的 pwsh 可能不在 PATH。
    path = shutil.which('pwsh.exe')
    if path:
        return path
    ps = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    location = subprocess.check_output([str(ps), '-NoProfile','-NonInteractive','-Command',
        '(Get-AppxPackage OpenAI.CodexPrimaryRuntime* | Sort-Object Version -Descending | Select-Object -First 1).InstallLocation'],
        timeout=10, **hidden).decode('mbcs').strip()
    path = Path(location)/'dependencies/native/powershell/pwsh.exe'
    if not location or not path.is_file():
        raise FileNotFoundError('pwsh')
    return str(path)


def locked():
    # WTSINFOEXW Level=1，首个联合体从 8 字节边界开始。
    api = C.windll.wtsapi32
    ptr, size = C.c_void_p(), C.c_uint()
    if not api.WTSQuerySessionInformationW(None,-1,25,C.byref(ptr),C.byref(size)):
        return None
    try:
        if size.value < 20 or C.c_uint.from_address(ptr.value).value != 1:
            return None
        flag = C.c_int.from_address(ptr.value+16).value
        return {0:True,1:False}.get(flag)
    finally:
        api.WTSFreeMemory(ptr)


def input_stamp():
    info = (C.c_uint32*2)(8,0)
    if not C.windll.user32.GetLastInputInfo(C.byref(info)):
        raise C.WinError()
    return info[1]


def dispatch(spec, permit):
    cmd = [shell(),'-NoProfile','-NonInteractive','-File',str(worker)]
    traces = []
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, encoding='utf-8', **hidden) as proc:
        timer = threading.Timer(30,proc.kill)
        timer.daemon = True
        timer.start()
        try:
            print(json.dumps(spec,ensure_ascii=True),file=proc.stdin,flush=True)
            for raw in proc.stdout:
                step = raw.strip()
                if step in ('navigate','write','commit','restore','verify-stop','retry-stop'):
                    print('ok' if permit(step) else 'no',file=proc.stdin,flush=True)
                elif step.isascii() and len(step)<80:
                    traces.append(step)
            if proc.wait()!=0:
                traces.append('worker-error')
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
    return traces


class Watch:
    def __init__(self,mode,stop_errors):
        self.mode = mode
        self.stop_errors = stop_errors
        self.cancel = threading.Event()
        self.status = '正在检查本地会话'
        self.sessions = {}
        self.cursor = None
        self.delay = {}
        self.seen = set()
        self.typed = set()

    def start(self):
        threading.Thread(target=self.run,daemon=True).start()

    def run(self):
        while not self.cancel.is_set():
            try:
                self.inspect()
            except Exception as exc:
                error = type(exc).__name__
                if error not in self.seen:
                    log('会话控制检查失败 '+error)
                    self.seen.add(error)
                self.status = '会话控制暂不可用，稍后重试'
            self.cancel.wait(5)

    def retries(self):
        with closing(db('logs_2.sqlite')) as con:
            top = con.execute('select max(id) from logs').fetchone()[0] or 0
            if self.cursor is not None:
                for tid,ts,ns,body in con.execute(
                    "select thread_id,ts,ts_nanos,feedback_log_body from logs where id>? and id<=? and target='codex_core::responses_retry' order by id",
                    (self.cursor,top)):
                    s = self.sessions.get(tid)
                    if s and ts*10**9+ns > s.progress and s.turn and not s.ended:
                        s.count = advance(s.count,body,s.turn)
            self.cursor = top

    def inspect(self):
        found = {}
        rows = list(records())
        present = {tid for tid,_,_ in rows}
        self.sessions = {tid:s for tid,s in self.sessions.items() if tid in present}
        for tid,path,title in rows:
            s = self.sessions.get(tid)
            if s is None or s.path != Path(path):
                s = self.sessions[tid] = Session(tid,path)
            try:
                if s.refresh():
                    found[tid] = title
            except (OSError, ValueError):
                continue
        if self.stop_errors:
            self.retries()
        self.status = f'本地监控中，{len(found)} 个活动会话'
        for tid,title in found.items():
            if self.cancel.is_set():
                return
            s = self.sessions[tid]
            if self.stop_errors and (s.fatal or s.count>=15):
                self.perform(s,title,None)
            elif answers[self.mode]:
                for key in list(s.questions):
                    self.perform(s,title,key)

    def reserve(self,key):
        with closing(sqlite3.connect(base/'actions.sqlite')) as con:
            con.execute('create table if not exists sent(k text primary key)')
            added = con.execute('insert or ignore into sent values(?)',(key,)).rowcount
            con.commit()
        self.seen.add(key)
        return bool(added)

    def perform(self,s,title,item):
        turn = s.turn
        key = f'{turn}:{item[0]}:{item[1]}' if item else 'stop:'+turn
        if self.cancel.is_set() or key in self.seen or self.delay.get(key,0)>time.monotonic():
            return
        self.delay[key] = time.monotonic()+30
        # 重启或切换策略后也不再次向已提交的问题写入草稿。
        if (base/'actions.sqlite').exists():
            with closing(sqlite3.connect(base/'actions.sqlite')) as con:
                if con.execute("select 1 from sqlite_master where type='table' and name='sent'").fetchone() and con.execute(
                        'select 1 from sent where k=?',(key,)).fetchone():
                    self.seen.add(key)
                    return
        if idle()<10 and not locked():
            self.status = '检测到键鼠操作，稍后处理'
            self.delay.pop(key,None)
            return
        q = s.questions.get(item) if item else ''
        if item and not q:
            return
        spec = dict(resume=key in self.typed, title=title, question=q, answer=answers[self.mode],
                    anchors=[q] if item else s.anchors)
        if (not spec['anchors'] or not unique(s.tid,title,s.path)
                or (item and list(s.questions.values()).count(q)!=1)):
            self.status = '会话标识不明确，已跳过'
            return
        was_locked = locked()
        stamp = input_stamp()
        def permit(stage):
            # 仅停止允许再试一次。先给落盘和窗口刷新留时间，再核对原轮次。
            if stage=='verify-stop':
                if item or key not in self.seen:
                    return False
                for _ in range(16):
                    if self.cancel.wait(.4) or not s.refresh() or s.turn!=turn:
                        return False
            if locked() != was_locked or (not was_locked and stamp != input_stamp()):
                return False
            if stage=='restore':
                return True
            if self.cancel.is_set() or not unique(s.tid,title,s.path):
                return False
            if not s.refresh() or s.turn != turn:
                return False
            if item:
                if s.questions.get(item)!=q or not answers[self.mode]:
                    return False
            elif not self.stop_errors or not (s.fatal or s.count>=15):
                return False
            if stage=='retry-stop':
                return not item and key in self.seen and self.reserve(key+':retry')
            if stage=='commit':
                return self.reserve(key)
            return True

        with gate:
            if not permit('navigate'):
                return
            traces = dispatch(spec,permit)
            if 'typed' in traces:
                self.typed.add(key)
        action = '回复' if item else ('会话错误停止' if s.fatal else '三组重试停止')
        log(f'{s.tid[:13]} {action} 锁屏={locked()} '+', '.join(traces))
        if 'invoked' not in traces and key not in self.seen:
            self.status = '控件或会话未确认，已跳过'
            return
        for _ in range(15):
            self.cancel.wait(.3)
            s.refresh()
            if self.cancel.is_set() or s.turn!=turn:
                break
            if (s.receipts.get(item)==spec['answer'] if item else s.ended=='turn_aborted'):
                log(f'{s.tid[:13]} 已确认{action}')
                self.status = '已确认'+action
                return
        log(f'{s.tid[:13]} {action}未确认，不重复执行')
        self.status = '操作未确认，请检查日志'
