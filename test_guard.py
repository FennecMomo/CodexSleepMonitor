"""隔离验证 UIA 调度、日志判定及拒绝路径。"""
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import Guard as g
from Sessions import Session, advance, ordinary
import Monitor as m

def emit(path,kind,**kw):
    obj=dict(timestamp='2026-12-30T01:00:00Z',type='event_msg',payload=dict(type=kind,**kw))
    with path.open('a', encoding='utf8',newline='\n') as f:
        print(json.dumps(obj,separators=(',',':')),file=f)


def run(root):
    f=root/'test'
    emit(f,'task_started',turn_id='old')
    emit(f,'task_complete',turn_id='old')
    emit(f,'task_started',turn_id='t')
    def item(typ,**args):
        emit(f,'item_completed',turn_id='t',item=dict(type=typ,**args))
    item('CommandExecution',exit_code=1)
    item('AgentMessage',id='q',questions=[{'title':'哪一种颜色？'}])
    s=Session('thread',f)
    assert s.refresh() and s.turn=='t' and not s.fatal and len(s.questions)==1
    assert not ordinary(dict(title='是否授权？'))
    assert not ordinary(dict(question='输入',isSecret=True))
    sent=[]
    def fake(spec,permit):
        assert permit('navigate') and permit('write')
        if not permit('commit'): return ['skip cancelled']
        sent.append(spec['answer'])
        data=[dict(questionItemId=json.dumps(['request_user_input_async','q',0]),answer=spec['answer'])]
        item('UserMessage',content=[dict(text='<send_user_message_question_reply>'+json.dumps(data)+'</send_user_message_question_reply>')])
        return ['invoked']
    w=g.Watch(1,True)
    with patch.object(g,'unique',return_value=False),patch.object(g,'dispatch',side_effect=AssertionError):
        w.perform(s,'同名',('q',0))
    w.delay.clear()
    with patch.object(g,'dispatch',fake):
        w.perform(s,'唯一名称',('q',0))
        w.perform(s,'唯一名称',('q',0))
    assert sent==['你自己看着办'] and not s.questions and not g.Watch(1,True).reserve('t:q:0')
    def line(n):
        return f'retrying response stream turn_id=t request=Sampling retries={n} max_retries=5 error_kind="stream"'
    assert advance(0,line(5),'t')==0 and advance(2,line(3),'different')==2
    for i in range(15):
        s.count=advance(s.count,line(i%5+1),'t')
        assert s.count==i+1
    item('AgentMessage',content=[dict(text='正在继续执行任务')])
    s.refresh()
    assert s.count==0
    emit(f,'error',will_retry=True)
    s.refresh()
    assert not s.fatal
    emit(f,'error',will_retry=False)
    s.refresh()
    assert s.fatal
    def stale(spec,permit):
        assert permit('navigate')
        emit(f,'task_started',turn_id='other')
        assert not permit('commit')
        return ['skip cancelled']
    with patch.object(g,'dispatch',stale):
        w.perform(s,'唯一名称',None)
    assert not s.fatal and s.turn=='other'
    emit(f,'item_completed',turn_id='other',item=dict(type='AgentMessage',content=[dict(text='这是下一轮独立任务')]))
    s.refresh()
    s.count=15
    def interrupt(spec,permit):
        assert permit('commit')
        with patch.object(w.cancel,'wait',return_value=False):
            assert permit('verify-stop')
        assert permit('retry-stop')
        assert not permit('retry-stop')
        emit(f,'turn_aborted',turn_id='other')
        assert not permit('verify-stop')
        return ['invoked','retried']
    with patch.object(g,'dispatch',interrupt):
        w.perform(s,'唯一名称',None)
    assert s.ended=='turn_aborted'
    # 模拟用户在提交前换页、输入及取消。
    for event in ['input','unlock','cancel']:
        emit(f,'task_started',turn_id=event)
        emit(f,'item_completed',turn_id=event,item=dict(type='AgentMessage',id='qa',questions=[dict(title='颜色选择？')]))
        s.refresh()
        w=g.Watch(0,False)
        def changed(spec,permit):
            assert permit('write')
            if event=='input': stamp.return_value=3
            if event=='unlock': lock.return_value=False
            if event=='cancel': w.cancel.set()
            assert not permit('commit')
            return ['skip cancelled']
        with patch.object(g,'dispatch',changed), patch.object(g,'input_stamp',return_value=1) as stamp, patch.object(g,'locked',return_value=event=='unlock') as lock:
            w.perform(s,'测试页',('qa',0))
        assert not w.seen

    a,b=root/'a',root/'b'
    for path in [a,b]:
        emit(path,'task_started',turn_id=path.name)
        emit(path,'item_completed',turn_id=path.name,item=dict(type='AgentMessage',id='test',questions=[dict(title='选择'+path.name)]))
    w=g.Watch(1,False)
    with patch.object(g,'records',return_value=[('A',str(a),'页A'),('B',str(b),'页B')]), patch.object(w,'perform') as act:
        w.inspect()
        assert [(x.args[0].turn,x.args[1]) for x in act.call_args_list]==[('a','页A'),('b','页B')]
    with sqlite3.connect(root/'history.db') as c:
        c.execute('create table thread_turns(thread_id,turn_id,status,completed_at,rollout_ordinal)')
        c.execute("insert into thread_turns values('thread','abc','failed',123,1)")
    c.close()
    with patch.object(m,'db',lambda _:sqlite3.connect(root/'history.db')):
        for turn,expected in [('abc','turn_failed'),('xyz','task_started')]:
            emit(f,'task_started',turn_id=turn)
            assert m.last_event(f,'thread')==expected

if __name__=='__main__':
    with TemporaryDirectory() as tmp, patch.object(g,'base',Path(tmp)), patch.object(g,'idle',return_value=300), patch.object(g,'unique',return_value=True), patch.object(g,'log',print):
        run(Path(tmp))
    print('PASS')
