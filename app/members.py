"""Separate Telegram diaries. Only the server selects the database."""
import json, re, secrets, sqlite3, time
from contextlib import closing
import ritm as r
import treatment as t
import journal

def init(c):
    c.executescript('''
    create table if not exists tg_preferences(member text primary key, prefs text not null);
    create table if not exists tg_members(
      bot text, chat integer, member text unique not null, zone text not null, since real not null,
      primary key(bot,chat));
    create table if not exists tg_invites(
      bot text, code text primary key, expires real not null, claimed integer);
    ''')

def namespace(cfg):
    return cfg['token'].split(':',1)[0]

def database(cfg):
    if 'member' not in cfg:
        r.check('parent' not in cfg)
        return r.db()
    ident=cfg['member']
    r.check(re.fullmatch('[a-f0-9]{32}',ident) and cfg['session']==ident)
    db=sqlite3.connect(r.data/('member-'+ident+'.db'),timeout=10)
    db.execute('pragma foreign_keys=on')
    return db

def as_profile(cfg,row):
    chat,member,zone,since=row
    with closing(r.db()) as c:
        stored=c.execute('select prefs from tg_preferences where member=?',(member,)).fetchone()
    return dict(token=cfg['token'],chat=chat,member=member,parent=cfg['session'],
                session=member,zone=zone,since=since,prefs=json.loads(stored[0]) if stored else {})

def profiles(cfg):
    if not cfg:return []
    out=[cfg] if cfg.get('chat') else []
    with closing(r.db()) as c:
        for row in c.execute('select chat,member,zone,since from tg_members where bot=?',(namespace(cfg),)):
            if row[0]!=cfg.get('chat'):out.append(as_profile(cfg,row))
    return out

def find(cfg,chat):
    if not chat:return None
    if chat==cfg.get('chat'):return cfg
    with closing(r.db()) as c:
        row=c.execute('select chat,member,zone,since from tg_members where bot=? and chat=?',(namespace(cfg),chat)).fetchone()
    return as_profile(cfg,row) if row else None

def active(current,profile):
    if current.get('session')!=profile.get('parent',profile['session']):return False
    actual=find(current,profile['chat'])
    return actual is not None and actual['session']==profile['session']

def count(cfg):
    if not cfg:return 0
    with closing(r.db()) as c:
        return c.execute('select count(*) from tg_members where bot=?',(namespace(cfg),)).fetchone()[0]

def invite(cfg):
    code='join_'+secrets.token_urlsafe(24)
    with closing(r.db()) as c,c:
        c.execute('delete from tg_invites where expires<=?',(time.time(),))
        c.execute('insert into tg_invites values(?,?,?,null)',(namespace(cfg),code,time.time()+86400))
    return code

def revoke(cfg):
    with closing(r.db()) as c,c:
        c.execute('delete from tg_invites where bot=?',(namespace(cfg),))

def register(cfg,chat,code,zone):
    import telegram_bot as bot
    with closing(r.db()) as c,c:
        c.execute('begin immediate')
        t.require(chat!=cfg.get('chat') and not find(cfg,chat),'Дневник уже подключён.')
        t.require(c.execute('delete from tg_invites where bot=? and code=? and expires>? and claimed=?',
                  (namespace(cfg),code,time.time(),chat)).rowcount,'Ссылка недействительна или уже использована.')
        row=(chat,secrets.token_hex(16),journal.zone(zone).key,time.time())
        user=as_profile(cfg,row)
        with closing(database(user)) as db,db:
            db.executescript((r.root/'schema.sql').read_text('utf-8-sig'))
            t.schema(db)
            bot.init_diary(db)
        c.execute('insert into tg_members values(?,?,?,?,?)',(namespace(cfg),*row))
    return user

def claim(cfg,chat,code):
    with closing(r.db()) as c,c:
        return c.execute('''update tg_invites set claimed=? where bot=? and code=? and expires>?
                and (claimed is null or claimed=?)''',(chat,namespace(cfg),code,time.time(),chat)).rowcount

ZONES=['Europe/Kaliningrad','Europe/Moscow','Europe/Samara','Asia/Yekaterinburg','Asia/Novosibirsk',
       'Asia/Irkutsk','Asia/Vladivostok','UTC']
LABELS=['Калининград','Москва','Самара','Екатеринбург','Новосибирск','Иркутск','Владивосток','UTC']

def welcome(call,cfg,chat,code):
    if not claim(cfg,chat,code):
        call(cfg,'sendMessage',chat_id=chat,text='Для регистрации нужен действующий личный пригласительный адрес. Запросите его у владельца Pulse.')
        return
    buttons=[dict(text=label,callback_data='join:'+code+':'+str(i)) for i,label in enumerate(LABELS)]
    call(cfg,'sendMessage',chat_id=chat,text=(
        'Добро пожаловать в Pulse! У вас будет отдельный дневник без доступа других участников. '
        'Сообщения проходят через Telegram. Записи и фото хранятся на сервере владельца Pulse. '
        'У администратора сервера есть технический доступ к ним. Для разбора используются распознавание речи и Qwen. '
        'Если согласны, выберите часовой пояс, чтобы создать дневник. Его можно изменить командой /zone.'),
        reply_markup=dict(inline_keyboard=[buttons[i:i+2] for i in range(0,len(buttons),2)]))

def set_zone(cfg,text):
    if not cfg.get('member'):return 'Для основного дневника обновите пояс в настройках Telegram на сайте Pulse.'
    try:zone=journal.zone(text.split(maxsplit=1)[1].strip()).key
    except Exception:return 'Напишите /zone и часовой пояс, например /zone Asia/Almaty. Сейчас · '+cfg['zone']
    with closing(r.db()) as c,c:
        c.execute('update tg_members set zone=? where member=?',(zone,cfg['member']))
    return 'Часовой пояс · '+zone
