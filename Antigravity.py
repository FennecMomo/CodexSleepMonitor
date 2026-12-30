"""Only read session metadata from local Antigravity desktop and CLI."""
from contextlib import closing
from pathlib import Path
from datetime import datetime
import sqlite3

ROOT = Path.home()/'.gemini'


def hosts():
    import psutil
    result = {}
    for proc in psutil.process_iter(['name','create_time']):
        name = (proc.info['name'] or '').lower()
        if name in ('antigravity.exe','antigravity ide.exe'):
            kind = 'antigravity'
        elif name in ('agy.exe','antigravity-cli.exe'):
            kind = 'antigravity-cli'
        elif name.startswith('language_server'):
            path = proc.exe().lower()
            if 'antigravity' not in path:
                continue
            kind = 'antigravity-cli' if 'antigravity-cli' in path else 'antigravity'
        else:
            continue
        result[kind] = min(result.get(kind,float('inf')),proc.info['create_time'] or 0)
    return result


def pending(path,started):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as con:
        columns={r[1] for r in con.execute('pragma table_info(conversation_summaries)')}
        waiting='has_waiting_steps' if 'has_waiting_steps' in columns else '0'
        rows=con.execute('select conversation_id,status,not_fully_idle,killed,last_modified_time,'+
                         waiting+' from conversation_summaries')
        busy=[]
        for cid,status,active,killed,stamp,wait in rows:
            if killed:
                continue
            if not active and not wait:
                if status=='CASCADE_RUN_STATUS_IDLE':
                    continue
                # Old imported CLI history can have no run state.
                if status=='' and datetime.fromisoformat(stamp).timestamp()<started:
                    continue
            busy.append('AG:'+cid[:13])
        return busy


def check():
    before=hosts()
    busy=set()
    for kind,started in before.items():
        busy.update(pending(ROOT/kind/'conversation_summaries.db',started))
    if hosts()!=before:
        raise RuntimeError('Antigravity 进程发生变化')
    return sorted(busy)
