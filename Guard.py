"""只控制本机共享 App Server 已加载的活动轮次。"""
import ctypes
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from contextlib import closing
import psutil
from websockets.sync.client import connect
from Monitor import home, base, db, log, snapshot

descriptor = Path(os.environ['LOCALAPPDATA'])/'FurtherAgent/CodexShared/desktop.json'
answers = ('暂缓这个问题，等后续处理。请继续其他不依赖此问题的工作。','你自己看着办','')
sensitive = re.compile(r'授权|审批|批准|密码|密钥|验证码|凭据|支付|转账|删除|覆盖|发布|permission|approv|password|secret|token|credential|payment|delete',re.I)
retry = re.compile(r'retrying response stream turn_id=([\w-]+) request=Sampling retries=(\d+) max_retries=5 ')


def endpoint():
    if not descriptor.is_file():
        return None
    d=json.loads(descriptor.read_text('utf-8-sig'))
    if Path(d['home']).resolve()!=home.resolve():
        return None
    for k in ('server','desktop'):
        proc=psutil.Process(d[k])
        if abs(proc.create_time()-(d[k+'Time']-621355968000000000)/1e7)>.001:
            return None
        if k=='server' and proc.name().lower()!='codex.exe':
            return None
        session=ctypes.c_ulong()
        current=ctypes.c_ulong()
        for pid,out in [(proc.pid,session),(os.getpid(),current)]:
            if not ctypes.windll.kernel32.ProcessIdToSessionId(pid,ctypes.byref(out)):
                return None
        if session.value!=current.value:
            return None
    port=int(d['port'])
    if 1024<=port<=65535:
        return f'ws://127.0.0.1:{port}'


def ordinary(q):
    return (not q.get('isSecret') and bool(q.get('question') or q.get('title'))
            and not sensitive.search(json.dumps(q,ensure_ascii=False)))


def pending(items):
    # 只处理最后一次用户输入之后仍未回答的问题。
    for item in reversed(items):
        if item['type'] in ('userMessage','steeringUserMessage'):
            return
        if item['type']=='agentMessage' and item.get('questions') and item.get('id'):
            yield item


def advance(count,body,turn):
    match=retry.search(body)
    if not match or match[1]!=turn:
        return count
    if not re.search(r'error_kind="(?:stream|timeout|request_timeout)"',body):
        return 0
    n=int(match[2])
    return count+1 if n==count%5+1 else int(n==1)


class Watch:
    def __init__(self,mode,stop_errors):
        self.mode=mode
        self.stop_errors=stop_errors
        self.cancel=threading.Event()
        self.status='正在连接共享服务'
        self.seen=set()
        self.active={}
        self.requests={}
        self.count={}
        self.failed=set()
        self.cursor=None
        self.seq=0
        self.progress={}

    def start(self):
        threading.Thread(target=self.run,daemon=True).start()

    def run(self):
        while not self.cancel.is_set():
            try:
                url=endpoint()
                if not url:
                    self.status='未连接共享服务，仅监控休眠'
                else:
                    with connect(url,proxy=None,open_timeout=4,close_timeout=1,max_size=32<<20) as ws:
                        self.session(ws)
            except Exception as exc:
                if not self.cancel.is_set():
                    self.status='共享连接异常，稍后重试'
                    log('会话控制连接异常 '+type(exc).__name__)
            self.cancel.wait(10)

    def send(self,msg):
        if self.cancel.is_set():
            raise InterruptedError()
        self.ws.send(json.dumps(msg,ensure_ascii=False))

    def rpc(self,method,**params):
        self.seq+=1
        self.send(dict(id=self.seq,method=method,params=params))
        until=time.monotonic()+8
        while not self.cancel.is_set():
            msg=json.loads(self.ws.recv(timeout=max(0,until-time.monotonic())))
            if 'method' in msg:
                self.notice(msg)
            elif msg.get('id')==self.seq:
                if 'error' in msg:
                    raise RuntimeError(method)
                return msg['result']
        raise InterruptedError()

    def notice(self,msg):
        p=msg.get('params') or {}
        method=msg['method']
        tid=p.get('threadId')
        if method=='serverRequest/resolved':
            self.requests.pop((tid,p['requestId']),None)
            return
        if tid not in self.active:
            return
        if method=='turn/completed':
            if p['turn']['id']==self.active[tid]:
                self.active.pop(tid)
            return
        turn=p.get('turnId')
        if not turn or self.active[tid]!=turn:
            return
        if method=='error' and p.get('willRetry') is False:
            self.failed.add((tid,turn))
        elif method=='item/tool/requestUserInput' and 'id' in msg:
            self.requests[tid,msg['id']]=p
        elif method in ('item/agentMessage/delta','item/completed','item/started'):
            if self.count.get(turn):
                self.count[turn]=0
            self.progress[turn]=time.time_ns()

    def retries(self):
        with closing(db('logs_2.sqlite')) as con:
            top=con.execute('select max(id) from logs').fetchone()[0] or 0
            if self.cursor is not None:
                for tid,ts,ns,body in con.execute(
                    "select thread_id,ts,ts_nanos,feedback_log_body from logs where id>? and id<=? and target='codex_core::responses_retry' order by id",
                    (self.cursor,top)):
                    turn=self.active.get(tid)
                    if turn and ts*10**9+ns>self.progress.get(turn,0):
                        self.count[turn]=advance(self.count.get(turn,0),body,turn)
            self.cursor=top

    def reserve(self,key):
        # 按题目或轮次去重，不保存问题正文。回执不确定时不重发。
        if self.cancel.is_set() or key in self.seen:
            return False
        with closing(sqlite3.connect(base/'actions.sqlite')) as con:
            con.execute('create table if not exists sent(k text primary key)')
            added=con.execute('insert or ignore into sent values(?)',(key,)).rowcount
            con.commit()
        self.seen.add(key)
        return bool(added)

    def handle(self,tid,turn):
        key=tid,turn['id']
        if self.active.get(tid)!=key[1] or turn['status']!='inProgress':
            return
        fatal=key in self.failed or bool(turn.get('error'))
        if self.stop_errors and (fatal or self.count.get(key[1],0)>=15):
            if self.reserve('stop:'+key[1]):
                self.rpc('turn/interrupt',threadId=tid,turnId=key[1])
                log(tid[:13]+(' 会话错误，已请求停止' if fatal else ' 三组重试耗尽，已请求停止'))
            return
        reply=answers[self.mode]
        if not reply: return
        for (thread,rid),p in list(self.requests.items()):
            if thread!=tid or p['turnId']!=key[1]: continue
            qs=p['questions']
            if qs and all(ordinary(q) for q in qs) and self.reserve(key[1]+':'+p['itemId']):
                self.send(dict(id=rid,result={'answers':{q['id']:{'answers':[reply]} for q in qs}}))
                log(tid[:13]+' 已提交普通问题回复')
            return
        for item in pending(turn.get('items',[])):
            qs=item['questions']
            if not all(ordinary(q) for q in qs) or not self.reserve(key[1]+':'+item['id']):
                continue
            replies=[dict(questionItemId=json.dumps(['request_user_input_async',item['id'],i],separators=(',',':')),
                          question=q['title'],answer=reply) for i,q in enumerate(qs)]
            text='<send_user_message_question_reply>\n'+json.dumps(replies,ensure_ascii=False)+'\n</send_user_message_question_reply>'
            self.rpc('turn/steer',threadId=tid,expectedTurnId=key[1],clientUserMessageId=str(uuid.uuid4()),
                     input=[dict(type='text',text=text,text_elements=[])])
            log(tid[:13]+' 已提交异步问题回复')
            return

    def session(self,ws):
        self.ws=ws
        self.active.clear()
        self.requests.clear()
        self.failed.clear()
        self.progress={}
        self.count.clear()
        self.cursor=None
        self.retries()
        subscribed=set()
        self.rpc('initialize',clientInfo=dict(name='codex_sleep_monitor',version='1.0'),capabilities=dict(experimentalApi=True))
        self.send(dict(method='initialized'))
        while not self.cancel.is_set():
            loaded=set()
            cursor=None
            while True:
                page=self.rpc('thread/loaded/list',cursor=cursor,limit=100)
                loaded.update(page['data'])
                cursor=page.get('nextCursor')
                if not cursor: break
            current=set()
            skipped=0
            local=snapshot()
            for tid in loaded & local:
                try:
                    meta=self.rpc('thread/read',threadId=tid,includeTurns=False)['thread']
                    if meta['id']!=tid or meta['status']['type']!='active': continue
                    page=self.rpc('thread/turns/list',threadId=tid,limit=1,sortDirection='desc',itemsView='summary',deferImages=True)
                    if not page['data']: continue
                    turn=page['data'][0]
                    if turn['status']!='inProgress' or not turn.get('id'): continue
                    current.add(tid)
                    self.active[tid]=turn['id']
                    if tid not in subscribed:
                        self.rpc('thread/resume',threadId=tid,excludeTurns=True)
                        subscribed.add(tid)
                    self.retries()
                    self.handle(tid,turn)
                except RuntimeError as exc:
                    skipped+=1
                    note=(tid,str(exc))
                    if note not in self.seen:
                        log(f'{tid[:13]} 控制请求失败 {exc}')
                        self.seen.add(note)
            for tid in subscribed-current:
                self.active.pop(tid,None)
                self.rpc('thread/unsubscribe',threadId=tid)
                subscribed.remove(tid)
            self.status=f'共享已连接，跟踪 {len(current)} 个活动会话'
            if skipped: self.status+=f'，跳过 {skipped} 个'
            until=time.monotonic()+5
            while time.monotonic()<until and not self.cancel.is_set():
                try: self.notice(json.loads(ws.recv(timeout=.4)))
                except TimeoutError: pass
