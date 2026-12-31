"""Short-lived owner diagnostics, outside the backed-up journal."""
import base64,contextvars,hashlib,json,re,sqlite3,time
from contextlib import contextmanager,closing
import ritm as r

WEEK=7*86400
current=contextvars.ContextVar('tg_diagnostics',default=None)
next_cleanup=0

def owner(cfg):
    if not cfg or 'member' in cfg or 'parent' in cfg or not cfg.get('chat'):return None
    return hashlib.sha256(cfg['session'].encode()).hexdigest()

@contextmanager
def database():
    path=r.data/'telegram-history.sqlite'
    with closing(sqlite3.connect(path,timeout=2)) as c,c:
        path.chmod(0o600)
        c.execute('pragma secure_delete=on')
        c.execute('''create table if not exists messages(
            id integer primary key autoincrement,scope text,created real,body text,voice blob)''')
        c.execute('create index if not exists expiry on messages(created)')
        yield c

def cleanup():
    global next_cleanup
    now=time.time()
    if now<next_cleanup:return
    with database() as c:c.execute('delete from messages where created<=?',(now-WEEK,))
    next_cleanup=now+300

def note(**fields):
    entry=current.get()
    if entry is not None:entry.update(fields)

def model(stage,raw):
    entry=current.get()
    if entry is None:return
    try:
        text=json.loads(raw)['choices'][0]['message']['content']
        if not isinstance(text,str):raise ValueError()
    except Exception:text='Нет текстового ответа модели'
    entry['calls'].append(dict(stage=stage,content=text[:24000],truncated=len(text)>24000))

def persist(scope,body,voice=None):
    if not scope:return
    try:
        with database() as c:
            c.execute('insert into messages(scope,created,body,voice) values(?,?,?,?)',
                      (scope,time.time(),json.dumps(body,ensure_ascii=False),voice))
    except Exception as exc:print('Telegram history:',type(exc).__name__,flush=True)

@contextmanager
def capture(cfg,mid,payload):
    scope=owner(cfg)
    msg=json.loads(payload) if payload else {}
    text=msg.get('text') or msg.get('caption') or ''
    if not scope or re.match(r'^/(?:start|web|online|login|invite)\b',text.strip(),re.I):
        yield
        return
    entry=dict(mid=mid,sent=msg.get('date'),text=text[:4096],calls=[],
        kind='Повтор отправки' if not payload else 'Голос' if 'voice' in msg else
        'Фото' if 'photo' in msg or 'document' in msg else 'Текст')
    token=current.set(entry)
    try:yield
    except Exception as exc:
        note(error=type(exc).__name__)
        raise
    finally:
        current.reset(token)
        audio=entry.pop('audio',None)
        persist(scope,entry,audio)

def button(cfg,q,answer):
    msg=q.get('message',{})
    data=q.get('data','')
    label=next((b.get('text','') for row in msg.get('reply_markup',{}).get('inline_keyboard',[])
                for b in row if b.get('callback_data')==data),'Кнопка')
    persist(owner(cfg),dict(kind='Кнопка',mid=msg.get('message_id'),text=label[:150],
            parent=msg.get('reply_to_message',{}).get('message_id'),reply=answer,calls=[]))

def read(cfg,args):
    scope=owner(cfg)
    if not scope:return dict(items=[])
    with database() as c:
        now=time.time()
        c.execute('delete from messages where created<=?',(now-WEEK,))
        if args.get('clear') is True:
            c.execute('delete from messages where scope=?',(scope,))
            return dict(items=[])
        if 'audio' in args:
            row=c.execute('select voice from messages where scope=? and id=?',(scope,int(args['audio']))).fetchone()
            return dict(audio=base64.b64encode(row[0]).decode() if row and row[0] else '')
        return dict(items=[dict(id=i,created=stamp,audio=bool(audio),**json.loads(body))
            for i,stamp,body,audio in c.execute('''select id,created,body,voice is not null from messages
            where scope=? and id<? order by id desc limit 25''',(scope,int(args.get('before',2**63-1))))])
