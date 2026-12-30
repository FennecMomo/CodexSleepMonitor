"""只测试元数据及模拟电源命令，禁止执行实际关机。"""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch
import Antigravity as ag
import Monitor
import Cli

with TemporaryDirectory() as temp, patch.object(ag,'ROOT',Path(temp)):
    kind='antigravity'
    d=Path(temp)/kind
    d.mkdir()
    with closing(sqlite3.connect(d/'conversation_summaries.db')) as con:
        con.execute('create table conversation_summaries(conversation_id,status,not_fully_idle,killed,last_modified_time,has_waiting_steps)')
        con.executemany("insert into conversation_summaries values(?,?,?,?,'2026-01-01T00:00:00+00:00',?)",[
            ('finished','CASCADE_RUN_STATUS_IDLE',0,0,0),
            ('stopped','CASCADE_RUN_STATUS_RUNNING',1,1,0),
            ('active','CASCADE_RUN_STATUS_RUNNING',0,0,0),
            ('nested','CASCADE_RUN_STATUS_IDLE',1,0,0),
            ('waiting','CASCADE_RUN_STATUS_IDLE',0,0,1),
            ('unknown','UNRECOGNIZED',0,0,0),
        ])
        con.commit()
    with patch.object(ag,'hosts',return_value={kind:1}):
        assert ag.check()==['AG:active','AG:nested','AG:unknown','AG:waiting']
    with patch.object(ag,'hosts',return_value={'antigravity-cli':1}),patch.object(Monitor,'snapshot',return_value=set()):
        with patch.object(Monitor,'db',side_effect=lambda _:sqlite3.connect(':memory:')) as db:
            def create(_):
                c=sqlite3.connect(':memory:')
                c.execute('create table threads(id)')
                c.execute('insert into threads values(1)')
                return c
            db.side_effect=create
            try:
                Monitor.scan(True)
                raise AssertionError('missing DB must block power action')
            except RuntimeError as exc:
                assert 'Antigravity' in str(exc)
            assert not Monitor.scan(False)[0]
with patch.object(Monitor.subprocess,'run') as run:
    Monitor.shutdown()
    assert run.call_args.args[0][1:]==['/s','/t','0']
    Monitor.hibernate()
    assert run.call_args.args[0][1:]==['/h']
assert Cli.parse(['start','--action','shutdown','--antigravity','true'])[1]['--action']=='shutdown'
for command in [['config','--action','shutdown'],['start','--action','invalid']]:
    try:
        Cli.parse(command)
        raise AssertionError()
    except ValueError: pass
print('PASS')
