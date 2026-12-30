"""只读跟踪 Codex 当前轮次。历史投影可能滞后，操作前重新核对正在写的文件。"""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import json
import re
from Monitor import db, snapshot

sensitive = re.compile(
    r'授权|权限|审批|批准|密码|密钥|验证码|凭据|支付|转账|删除|覆盖|发布|允许|令牌|付款|转账|发送邮件|'
    r'permission|approv|password|secret|token|credential|payment|delete|authorize|overwrite|publish', re.I)
retry = re.compile(r'retrying response stream turn_id=([\w-]+) request=Sampling retries=(\d+) max_retries=5 ')
boundary = re.compile(rb'"type":"(?:task_started|task_complete|turn_aborted)"')


def ordinary(q):
    return (not q.get('isSecret') and bool(q.get('title') or q.get('question'))
            and not sensitive.search(json.dumps(q, ensure_ascii=False)))


def advance(count, body, turn):
    hit = retry.search(body)
    if not hit or hit[1] != turn:
        return count
    if not re.search(r'error_kind="(?:stream|timeout|request_timeout)"', body):
        return 0
    n = int(hit[2])
    return count + 1 if n == count % 5 + 1 else int(n == 1)


def latest_offset(f):
    end = f.seek(0, 2)
    tail = b''
    while end:
        size = min(end, 1 << 20)
        end -= size
        f.seek(end)
        data = f.read(size) + tail
        first = data.find(b'\n') + 1 if end else 0
        if end and not first:
            tail = data
            continue
        for hit in reversed(list(boundary.finditer(data, first))):
            pos = data.rfind(b'\n', 0, hit.start()) + 1
            if b'"type":"event_msg"' in data[pos:hit.start()]:
                return end + pos
        tail = data[:first]
    return 0


class Session:
    def __init__(self, tid, path):
        self.tid = tid
        self.path = Path(path)
        self.offset = None
        self.reset(None)

    def reset(self, turn):
        self.turn = turn
        self.questions = {}
        self.receipts = {}
        self.anchors = []
        self.fatal = False
        self.count = self.progress = 0
        self.ended = None

    def feed(self, event, stamp):
        kind = event.get('type')
        turn = event.get('turn_id')
        if kind == 'task_started':
            self.reset(turn)
            return
        if not self.turn or turn and turn != self.turn:
            return
        if kind in ('task_complete', 'turn_aborted'):
            self.ended = kind
            self.questions.clear()
            return
        if self.ended:
            return
        if kind == 'error' and event.get('will_retry', event.get('willRetry')) is False:
            self.fatal = True
        if kind != 'item_completed' or event.get('thread_id', self.tid) != self.tid:
            return
        it = event['item']
        typ = it['type']
        if typ == 'Error':
            if it.get('willRetry', it.get('will_retry')) is False:
                self.fatal = True
            return
        self.count = 0
        self.progress = int(datetime.fromisoformat(stamp).timestamp()*1e9)
        if typ not in ('UserMessage','AgentMessage','SteeringUserMessage'):
            return
        for part in it.get('content') or it.get('input') or []:
            text = part.get('text','').strip()
            if typ != 'AgentMessage' and text.startswith('<send_user_message_question_reply>'):
                try:
                    replies = json.loads(text.split('>',1)[1].rsplit('</',1)[0])
                    for reply in replies:
                        method, item, i = json.loads(reply['questionItemId'])
                        if method == 'request_user_input_async':
                            self.questions.pop((item,i), None)
                            self.receipts[item,i] = reply['answer']
                except (KeyError, TypeError, ValueError):
                    self.questions.clear()
                continue
            if typ != 'AgentMessage':
                self.questions.clear()
            self.anchors.extend(s.strip() for s in text.splitlines() if 6 <= len(s.strip()) <= 500)
            self.anchors = self.anchors[-12:]
        qs = it.get('questions')
        if typ == 'AgentMessage' and qs and it.get('id') and all(map(ordinary,qs)):
            for i,q in enumerate(qs):
                self.questions[it['id'], i] = q.get('title') or q['question']

    def refresh(self):
        with self.path.open('rb') as f:
            if self.offset is None or f.seek(0,2) < self.offset:
                self.reset(None)
                self.offset = latest_offset(f)
            f.seek(self.offset)
            for raw in f:
                if not raw.endswith(b'\n'):
                    raise ValueError('记录写入中')
                if b'"type":"event_msg"' in raw[:160]:
                    row = json.loads(raw)
                    if row['type'] == 'event_msg':
                        self.feed(row['payload'], row['timestamp'])
                self.offset += len(raw)
        return bool(self.turn and not self.ended)


def records():
    with closing(db('state_5.sqlite')) as con:
        for tid in sorted(snapshot()):
            row = con.execute("select rollout_path,coalesce(nullif(name,''),title) from threads where id=? and archived=0",
                              (tid,)).fetchone()
            if row and row[0] and row[1]:
                yield tid, row[0], row[1]


def unique(tid, title, path):
    with closing(db('state_5.sqlite')) as con:
        rows = con.execute("select id,rollout_path from threads where archived=0 and coalesce(nullif(name,''),title)=? limit 2",
                           (title,)).fetchall()
    return rows == [(tid, str(path))] and tid in snapshot()
