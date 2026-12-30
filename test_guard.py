"""隔离的共享服务协议与本地状态测试，不连接用户会话。"""
import json, sqlite3, tempfile, threading
from pathlib import Path
from unittest.mock import patch
from websockets.sync.server import serve
import Guard as g
import Monitor as m

def tests(root):
    tid='thread'
    turn=dict(id='abc',status='inProgress',items=[])
    q={'title':'选择哪种排版？'}
    w=g.Watch(1,True)
    w.active[tid]='abc'
    sent=[]
    w.rpc=lambda method,**args:sent.append((method,args))
    w.send=sent.append
    w.notice(dict(method='item/commandExecution/requestApproval',id=8,params=dict(threadId=tid,turnId='abc')))
    w.handle(tid,turn)
    assert not sent
    assert not g.ordinary(dict(title='是否授权操作？'))
    assert not g.ordinary(dict(question='输入',isSecret=True))
    turn['items']=[dict(type='agentMessage',id='q',questions=[q])]
    w.handle(tid,turn)
    w.handle(tid,turn)
    assert len(sent)==1 and sent[0][0]=='turn/steer' and '你自己看着办' in str(sent)
    assert not list(g.pending(turn['items']+[dict(type='userMessage')]))
    w.notice(dict(method='item/tool/requestUserInput',id=9,params=dict(threadId=tid,turnId='abc',
        itemId='blocking',questions=[dict(id='q',question='配色？')])))
    w.mode=0
    w.handle(tid,turn)
    assert '暂缓' in str(sent[-1]) and sent[-1]['id']==9
    w.notice(dict(method='serverRequest/resolved',params=dict(threadId=tid,requestId=9)))
    assert not w.requests
    w.mode=2
    sent.clear()
    def line(n):
        return f'retrying response stream turn_id=abc request=Sampling retries={n} max_retries=5 error_kind="stream"'
    assert g.advance(0,line(5),'abc')==0
    assert g.advance(3,line(4),'xyz')==3
    w.count['abc']=14
    w.notice(dict(method='item/agentMessage/delta',params=dict(threadId=tid,turnId='abc')))
    assert not w.count['abc']
    for i in range(15):
        w.count['abc']=g.advance(w.count['abc'],line(i%5+1),'abc')
        w.handle(tid,turn)
        assert len(sent)==int(i==14)
    assert sent==[('turn/interrupt',dict(threadId=tid,turnId='abc'))]
    w.active[tid]=turn['id']='next'
    w.notice(dict(method='error',params=dict(threadId=tid,turnId='next',willRetry=True)))
    w.handle(tid,turn)
    assert len(sent)==1
    w.notice(dict(method='error',params=dict(threadId=tid,turnId='next',willRetry=False)))
    w.handle(tid,turn)
    assert sent[-1][1]['turnId']=='next'
    w.cancel.set()
    assert not w.reserve('after-stop')

    history=root/'history.db'
    with sqlite3.connect(history) as c:
        c.execute('create table thread_turns(thread_id,turn_id,status,completed_at,rollout_ordinal)')
        c.execute("insert into thread_turns values('thread','abc','failed',123,1)")
    c.close()
    rollout=root/'events'
    with patch.object(m,'db',lambda _:sqlite3.connect(history)):
        for turn_id,expected in [('abc','turn_failed'),('xyz','task_started')]:
            rollout.write_text(json.dumps(dict(type='event_msg',payload=dict(type='task_started',turn_id=turn_id)),separators=(',',':')))
            assert m.last_event(rollout,tid)==expected

    received=threading.Event()
    def server(ws):
        for raw in ws:
            req=json.loads(raw)
            if 'id' not in req: continue
            method=req['method']
            result={}
            if method=='thread/loaded/list': result={'data':[tid]}
            if method=='thread/read': result={'thread':dict(id=tid,status=dict(type='active'))}
            if method=='thread/turns/list': result={'data':[dict(id='live',status='inProgress',items=turn['items'])]}
            if method=='turn/steer':
                assert req['params']['expectedTurnId']=='live'
                received.set()
            ws.send(json.dumps(dict(id=req['id'],result=result)))
    with serve(server,'127.0.0.1',0) as service:
        threading.Thread(target=service.serve_forever,daemon=True).start()
        url='ws://127.0.0.1:'+str(service.socket.getsockname()[1])
        with patch.object(g,'endpoint',lambda:url),patch.object(g,'snapshot',lambda:{tid}),patch.object(g.Watch,'retries',lambda self:None):
            worker=g.Watch(1,True)
            worker.start()
            assert received.wait(4),worker.status
            worker.cancel.set()
        service.shutdown()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp,patch.object(g,'base',Path(tmp)),patch.object(g,'log',print):
        tests(Path(tmp))
    print('PASS')
