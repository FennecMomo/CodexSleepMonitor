import ctypes as C, datetime, json, os, pathlib, sqlite3, subprocess, sys, time, re
from contextlib import closing

Path = pathlib.Path
assets = Path(__file__).resolve().parent
base = (Path(os.environ['LOCALAPPDATA'])/'CodexSleepMonitor'
        if getattr(sys,'frozen',False) else assets)
base.mkdir(parents=True,exist_ok=True)
home = Path.home()/'.codex'
locks = home/'thread-writer-locks'
kernel = C.WinDLL('kernel32', use_last_error=True)
kernel.CreateEventW.restype = C.c_void_p
name = r'Local\CodexHibernateOnce_7E21'
logfile = base/'监控日志.txt'

def log(msg):
    with logfile.open('a',encoding='utf8') as out:
        print(datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),msg,file=out)

def idle():
    info = (C.c_uint32*2)(8,0)
    if not C.windll.user32.GetLastInputInfo(C.byref(info)):
        raise C.WinError()
    return ((kernel.GetTickCount()-info[1]) & 0xffffffff)//1000

def db(file):
    return sqlite3.connect((home/file).as_uri()+'?mode=ro',uri=True)

markers = re.compile(rb'"type":"(task_started|task_complete|turn_aborted|user_message)"')
def last_event(path,tid=None):
    with open(path,'rb') as fh:
        end = fh.seek(0,2)
        tail = b''
        while end:
            size = min(end,1024*1024)
            end -= size
            fh.seek(end)
            lines = (fh.read(size)+tail).split(b'\n')
            tail = lines.pop(0) if end else b''
            for line in reversed(lines):
                if not line: continue
                if not line.endswith(b'}'): raise ValueError('记录正在写入')
                if markers.search(line):
                    row = json.loads(line)
                    if row['type']=='event_msg':
                        data=row['payload']
                        if tid and data['type']=='task_started' and data.get('turn_id'):
                            with closing(db('thread_history_1.sqlite')) as history:
                                state=history.execute(
                                    'select turn_id,status,completed_at from thread_turns where thread_id=? order by rollout_ordinal desc limit 1',
                                    (tid,)).fetchone()
                            if state and state[0]==data['turn_id'] and state[1]=='failed' and state[2]:
                                return 'turn_failed'
                        return data['type']
    raise ValueError('无法识别任务事件')

def snapshot():
    return {p.stem for p in locks.iterdir() if p.name.endswith('.lock') and p.name!='.coordination.lock'}

def scan(antigravity=False):
    ids = snapshot()
    busy = []
    warm = 0
    with closing(db('state_5.sqlite')) as con:
        if not con.execute('select 1 from threads limit 1').fetchone():
            raise ValueError('会话库为空')
        for tid in sorted(ids):
            row = con.execute('select rollout_path from threads where id=?',(tid,)).fetchone()
            if not row:
                # 预加载的空白会话只有初始化日志
                with closing(db('logs_2.sqlite')) as logs:
                    kinds = {r[0] for r in logs.execute('select distinct target from logs where thread_id=?',(tid,))}
                if not kinds or kinds-{'codex_core::shell_snapshot','codex_mcp::connection_manager::tool_catalog','codex_mcp_startup','codex_skills_extension::step_state'}:
                    raise ValueError('未识别会话 '+tid[:13])
                warm += 1
                continue
            if last_event(row[0],tid) not in ('task_complete','turn_aborted','turn_failed'):
                busy.append(tid[:13])
    if snapshot()!=ids: raise ValueError('会话列表变化')
    if antigravity:
        import Antigravity
        try:
            busy.extend(Antigravity.check())
        except Exception as exc:
            raise RuntimeError('Antigravity 会话状态无法确认') from exc
    return busy, idle(), warm

def hibernate():
    subprocess.run([os.path.join(os.environ['SystemRoot'],'System32','shutdown.exe'),'/h'],
                   creationflags=subprocess.CREATE_NO_WINDOW,check=True)


def shutdown():
    subprocess.run([os.path.join(os.environ['SystemRoot'],'System32','shutdown.exe'),'/s','/t','0'],
                   creationflags=subprocess.CREATE_NO_WINDOW,check=True)
