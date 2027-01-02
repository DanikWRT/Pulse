"""Shared Telegram transport with private, invite-only diaries."""
import json, os, re, secrets, threading, time, urllib.request
from datetime import datetime, timedelta
from contextlib import closing
import ritm as r
import treatment as t
import journal,tg_diary,members,tg_doses,tg_pills,tg_lookup

path=r.data/'telegram.json'
lock=threading.RLock()
wake=threading.Event()
health=''
revision=secrets.token_hex(8)

def load():
    return json.loads(path.read_text('utf8')) if path.exists() else {}

def store(cfg):
    tmp=path.with_suffix('.tmp')
    with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w',encoding='utf8') as f:
        json.dump(cfg,f)
    os.replace(tmp,path)

class Failed(Exception):pass

def call(cfg,method,**payload):
    url='https://api.telegram.org/bot'+cfg['token']+'/'+method
    req=urllib.request.Request(url,json.dumps(payload).encode(),{'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=12) as res:body=json.load(res)
        if body.get('ok'):return body['result']
    except Exception:pass
    raise Failed('Telegram недоступен. Проверьте сеть и токен отдельного бота.')

def init():
    with closing(r.db()) as c,c:
        members.init(c)
        init_diary(c)
        ids=c.execute('select member from tg_members').fetchall()
    for ident, in ids:
        with closing(members.database(dict(member=ident,session=ident))) as db,db:
            t.schema(db)
            init_diary(db)

def init_diary(c):
    c.execute('create table if not exists daily(day text primary key,fried integer check(fried in (0,1)))')
    tg_diary.init(c)
    c.execute('''create table if not exists tg_sent(
        code text primary key,slot text unique,stamp text,msg integer,session text)''')

revisions={}
def changed(cfg):
    global revision
    if cfg.get('member'):revisions[cfg['member']]=secrets.token_hex(8)
    else:revision=secrets.token_hex(8)

def member_settings(profile,a):
    key=profile['member']
    if a['op']=='revision':
        with closing(r.db()) as c:
            saved=c.execute('select prefs from tg_preferences where member=?',(key,)).fetchone()
        return dict(revision=revisions.setdefault(key,secrets.token_hex(8)),zone=profile['zone'],prefs=json.loads(saved[0]) if saved else {})
    t.require(a['op'] in ('status','preferences','test'),'Настройки владельца недоступны.')
    cfg=load()
    connected=bool(cfg and members.namespace(cfg)==profile['bot'])
    if a['op']=='test':
        t.require(connected,'Бот отключён.')
        call(cfg,'sendMessage',chat_id=profile['chat'],text='Pulse · проверка связи с вашим дневником.')
    if a['op']=='preferences':
        prefs=a.get('prefs',{})
        t.require(isinstance(prefs,dict) and len(prefs.get('vessels',[]))<=20)
        for name in ('glass','cup','sip'):
            if name in prefs:t.require(type(prefs[name]) is int and 1<=prefs[name]<=3000)
        vessels=prefs.get('vessels',[])
        t.require(type(vessels) is list and all(isinstance(v,dict) and isinstance(v.get('name'),str)
                  and 0<len(v['name'])<=32 and type(v.get('ml')) is int and 1<=v['ml']<=20000 for v in vessels))
        profile['zone']=journal.zone(a['zone']).key
        with closing(r.db()) as c,c:
            c.execute('update tg_members set zone=? where member=?',(profile['zone'],key))
            c.execute('insert or replace into tg_preferences values(?,?)',(key,json.dumps(prefs)))
        changed(profile)
    return dict(guest=True,zone=profile['zone'],bot=cfg.get('bot') if connected else None,connected=connected)

def settings(a):
    global health
    op=a['op']
    if op=='revision':return dict(revision=revision)
    if op=='weekly-preview':
        import weekly
        cfg=load()
        t.require(cfg.get('chat'),'Сначала подключите Telegram.')
        tz=journal.zone(cfg['zone'])
        with closing(r.db()) as c:
            return dict(report=weekly.build(c,tz,datetime.now(tz).date()-timedelta(days=1)))
    if op=='history':
        import tg_history
        return tg_history.read(load(),a)
    if op=='setup':
        token=a['token'].strip()
        t.require(re.fullmatch(r'[0-9]{5,16}:[a-zA-Z0-9_-]{25,100}',token),'Проверьте токен BotFather.')
        cfg=dict(token=token)
        me=call(cfg,'getMe')
        t.require(not call(cfg,'getWebhookInfo')['url'],'Этот бот уже подключён к другому сервису. Создайте отдельного бота.')
        cfg.update(bot=me['username'],session=secrets.token_hex(12))
    with lock:
        current=load()
        if op=='setup':
            t.require(not current,'Сначала отключите прежнего бота.')
            current=cfg
            health=''
        invitation=None
        if op in ('invite','revoke-invites'):
            t.require(current.get('chat'),'Сначала подключите свой личный чат к Pulse.')
            if op=='invite':invitation=members.invite(current)
            else:members.revoke(current)
        if op=='disconnect':
            if current:members.revoke(current)
            path.unlink(missing_ok=True)
            with closing(r.db()) as c,c:
                c.execute('delete from tg_sent')
                tg_diary.clear(c)
            health=''
            return {}
        if op in ('setup','link'):
            t.require(current and not current.get('chat'))
            current.update(link=secrets.token_urlsafe(24),expires=time.time()+600,pending=None)
            store(current)
            wake.set()
        if op in ('approve','preferences'):
            zone=journal.zone(a.get('zone','UTC')).key
            prefs=a.get('prefs',{})
            t.require(isinstance(prefs,dict) and len(prefs.get('vessels',[]))<=20)
            current.update(zone=zone,prefs=prefs)
            if op=='preferences':
                t.require(current.get('chat'))
                store(current)
        if op=='approve':
            pending=current.get('pending')
            t.require(pending and pending['id']==a.get('id') and current['expires']>time.time(),'Ссылка устарела. Создайте новую.')
            t.require(not members.find(current,pending['id']),'У этого чата уже есть дневник.')
            current.update(chat=pending['id'],since=time.time(),pending=None,link='')
            store(current)
            wake.set()
        if op=='weekly':
            import weekly
            t.require(current.get('chat') and type(a.get('enabled')) is bool)
            if a['enabled']:
                current['weekly']=current.get('weekly') or weekly.next_date(datetime.now(journal.zone(current['zone'])))
            else:current.pop('weekly',None)
            store(current)
        if op=='test':
            t.require(current.get('chat'))
            call(current,'sendMessage',chat_id=current['chat'],text='Pulse · проверка связи. Уведомления подключены.')
        active=current.get('expires',0)>time.time()
        return dict(weekly=current.get('weekly'),invitation=invitation,members=members.count(current),zone=current.get("zone","UTC"),bot=current.get('bot'),connected=bool(current.get('chat')),error=health,
                    pending=current.get('pending') if active else None,
                    link=current.get('link') if active else None)

def get_slot(c,sid):
    rows=t.rows(c,'''select s.*,p.med,p.tz,p.important,m.name,m.form,m.mg,d.event,
        json_extract(e.body,'$.at') logged from slots s join courses p on p.id=s.course
        join meds m on p.med=m.id left join doses d on d.slot=s.id left join events e on e.id=d.event
        where s.id=?''',(sid,))
    return rows[0] if rows else None

def state(s,stamp):
    if not s:return 'Приём удалён из плана'
    if s['event']:return '✅ Принято · '+journal.convert(s['logged'],journal.UTC,journal.zone(s['tz'])).replace('T',' ')
    if s['skipped']:return 'Пропущено'
    if s['at']!=stamp:return 'Перенесено на '+s['at']
    if s['day']!=t.now(journal.zone(s['tz']))[:10]:return 'День завершён · без отметки'
    return ''

def title(s):
    if not s:return 'Pulse'
    return ('⚑ Важный приём\n' if s['important'] else '')+s['name']+' · '+s['qty']+' × '+s['form']+(
        ' · '+s['mg']+' мг на единицу' if s['mg']!='0' else '')+'\n'+s['day']+' · '+s['at']+' · '+s['tz']

def keyboard(code,menu='main',slot=None,now=None):
    def btn(label,action):return dict(text=label,callback_data=code+':'+action)
    back=btn('Назад','main')
    if menu=='delay':
        rows=[]
        for prefix,base,tag in [('План',slot['day']+'T'+slot['at'],'p'),('Сейчас',now,'n')]:
            buttons=[]
            for n in (15,30,60):
                new=(datetime.fromisoformat(base)+timedelta(minutes=n)).isoformat()[:16]
                if new[:10]==slot['day'] and new>now:
                    buttons.append(btn(f"{prefix} +{n} → {new[-5:]}",tag+str(n)+'_'+new[-5:]))
            if buttons:rows.extend([[button] for button in buttons])
        rows.append([back])
    elif menu=='confirm':rows=[[btn('Подтвердить пропуск','skip'),back]]
    else:rows=[[btn('✅ Принял по плану','take')],[btn('Перенести','delay'),btn('Пропустить','confirm')]]
    if menu=='main':rows.append([tg_pills.OPEN])
    return dict(inline_keyboard=rows)

def action(cfg,q):
    global revision
    msg=q.get('message',{})
    chat=msg.get('chat',{})
    if not cfg.get('chat') or chat.get('type')!='private' or chat.get('id')!=cfg['chat'] or q['from']['id']!=cfg['chat']:
        return 'Нет доступа'
    code,_,op=q.get('data','').partition(':')
    if code=='undo':
        with closing(members.database(cfg)) as c,c:result=tg_diary.undo(c,cfg['session'],op)
        changed(cfg)
        try:call(cfg,'editMessageText',chat_id=cfg['chat'],message_id=msg['message_id'],text=result,reply_markup=dict(inline_keyboard=[]))
        except Failed:pass
        return result
    with closing(members.database(cfg)) as c,c:
        c.execute('begin immediate')
        if code=='card':
            import sys
            answer=tg_lookup.action(sys.modules[__name__],cfg,c,op)
            if op.rsplit(':',1)[-1] not in ('edit','search','rename'):
                try:call(cfg,'editMessageText',chat_id=cfg['chat'],message_id=msg['message_id'],text=answer,reply_markup=dict(inline_keyboard=[]))
                except Failed:pass
            return answer
        if code=='pills':
            import sys
            return tg_pills.action(sys.modules[__name__],cfg,c,op,msg)
        if code=='dose':
            import sys
            return tg_doses.select(sys.modules[__name__],cfg,c,op,msg)
        rows=t.rows(c,'select * from tg_sent where code=? and msg=? and session=?',(code,msg.get('message_id'),cfg['session']))
        if not rows:return 'Уведомление устарело'
        row=rows[0];s=get_slot(c,row['slot'])
        status=state(s,row['stamp'])
        if status:return status
        tz=journal.zone(s['tz']);now=t.now(tz)
        t.require(s['day']+'T'+s['at']<=now,'Время ещё не наступило')
        if op in ('main','delay','confirm'):
            c.commit()
            call(cfg,'editMessageReplyMarkup',chat_id=cfg['chat'],message_id=row['msg'],reply_markup=keyboard(code,op,s,now))
            return ''
        if op=='take':
            t.record(c,dict(med=s['med'],slot=s['id'],qty=s['qty'],at=now,source=t.uid(),text='Telegram · принято по плану'),tz)
            result='Приём записан · '+now[-5:]
        elif op=='skip':
            t.change_slot(c,dict(op='skip',id=s['id']))
            result='Пропуск отмечен'
        elif op in ('15','30','60') or re.fullmatch(r'[pn](15|30|60)_\d\d:\d\d',op):
            if '_' in op:
                delta,clock=op.split('_')
                new=datetime.fromisoformat(s['day']+'T'+clock)
                if delta[0]=='p':t.require(new==datetime.fromisoformat(s['day']+'T'+s['at'])+timedelta(minutes=int(delta[1:])))
            else:new=datetime.fromisoformat(s['day']+'T'+s['at'])+timedelta(minutes=int(op))
            t.require(new.date().isoformat()==s['day'],'Перенос возможен только в пределах дня.')
            clock=new.strftime('%H:%M')
            journal.convert(new.isoformat(),tz,journal.UTC)
            t.change_slot(c,dict(op='move',id=s['id'],time=clock))
            result='Перенесено на '+clock
        else:return 'Неизвестное действие'
    changed(cfg)
    return result

def handle(cfg,update):
    q=update.get('callback_query')
    msg=q.get('message',{}) if q else update.get('message',{})
    chat=msg.get('chat',{})
    uid=chat.get('id')
    if not uid or chat.get('type')!='private' or uid!=(q or msg).get('from',{}).get('id'):return
    profile=members.find(cfg,uid)
    if q:
        try:
            if q.get('data','').startswith('join:'):
                _,code,idx=q['data'].split(':')
                t.require(idx.isdigit() and int(idx)<len(members.ZONES))
                profile=members.register(cfg,uid,code,members.ZONES[int(idx)])
                answer='Дневник создан'
                call(cfg,'sendMessage',chat_id=uid,text='Ваш дневник готов · '+profile['zone']+'\n'+tg_diary.HELP)
            elif profile:answer=action(profile,q)
            else:answer='Нет доступа'
        except t.Invalid as ex:answer=str(ex)
        except Exception:answer='Проверьте состояние в Pulse.'
        if profile and not q.get('data','').startswith('join:'):
            import tg_history
            tg_history.button(profile,q,answer)
        call(cfg,'answerCallbackQuery',callback_query_id=q['id'],text=answer)
        return
    text=msg.get('text','').strip()
    if (cfg.get('link') and cfg['expires']>time.time() and text=='/start '+cfg['link']):
        if profile:
            call(cfg,'sendMessage',chat_id=uid,text='К этому чату уже привязан дневник. Переключение отключено.')
            return
        cfg.update(link='',pending=dict(id=uid,name=msg['from'].get('first_name','')[:64]))
        store(cfg)
        call(cfg,'sendMessage',chat_id=uid,text='Вернитесь в Pulse и подтвердите подключение этого чата.')
    elif profile:
        import sys
        try:
            if tg_lookup.handle(sys.modules[__name__],profile,msg):return
        except t.Invalid as err:
            call(profile,'sendMessage',chat_id=uid,text=str(err))
            return
        if text.split('@')[0] in ('/pills','💊 Открытые приёмы'):
            with closing(members.database(profile)) as c:body,markup=tg_pills.menu(c,profile)
            call(cfg,'sendMessage',chat_id=uid,text=body,reply_markup=markup)
            return
        if text in ('/online','/start online','/web'):
            import trial
            url=trial.origin()
            if url or text!='/web':
                call(cfg,'sendMessage',chat_id=uid,protect_content=True,disable_web_page_preview=True,
                     text=trial.issue(profile,url) if url else 'Временный доступ сейчас выключен.')
                return
        if text in ('/web','/start web'):
            if not profile.get('member'):
                call(cfg,'sendMessage',chat_id=uid,text='Для владельца доступны вход по паролю, QR или коду с другого устройства.')
                return
            import accounts
            pin=accounts.web_code(profile)
            call(cfg,'sendMessage',chat_id=uid,protect_content=True,
                 text='Вход в ваш дневник Pulse\n'+accounts.origin+'/\n\nОдноразовый код · '+pin+
                 '\n\nВведите его на странице входа в течение 5 минут. Не сообщайте его другим людям. Сайт доступен внутри сети сервера.')
        elif text.split(' ',1)[0]=='/zone':
            call(cfg,'sendMessage',chat_id=uid,text=members.set_zone(profile,text))
            changed(profile)
        else:tg_diary.enqueue(profile,msg)
    elif text=='/start' or text.startswith('/start '):
        members.welcome(call,cfg,uid,text.partition(' ')[2])



def sync(cfg):
    if not cfg.get('chat'):return
    with closing(members.database(cfg)) as c:
        for row in t.rows(c,'select * from tg_sent where session=?',(cfg['session'],)):
            s=get_slot(c,row['slot'])
            status=state(s,row['stamp'])
            if not status:continue
            try:
                call(cfg,'editMessageText',chat_id=cfg['chat'],message_id=row['msg'],
                     text=title(s)+'\n'+status,reply_markup=dict(inline_keyboard=[]))
            except Failed:pass
            with c:c.execute('delete from tg_sent where code=?',(row['code'],))
        for zone, in c.execute('select distinct tz from courses').fetchall():
            tz=journal.zone(zone);now=t.now(tz)
            ids=c.execute('''select s.id from slots s join courses p on s.course=p.id
                where p.tz=? and s.day=? and s.at<=? and not s.skipped
                and not exists(select 1 from doses where slot=s.id)
                and not exists(select 1 from tg_sent where slot=s.id) order by s.at''',(zone,now[:10],now[-5:])).fetchall()
            for sid, in ids:
                s=get_slot(c,sid)
                if not s or state(s,s['at']) or s['at']>now[-5:]:continue
                due=datetime.fromisoformat(s['day']+'T'+s['at']).replace(tzinfo=tz).timestamp()
                if due<int(cfg['since']//60)*60 or not 0<=time.time()-due<3600:continue
                code=secrets.token_urlsafe(16)
                sent=call(cfg,'sendMessage',chat_id=cfg['chat'],text=title(s),reply_markup=keyboard(code))
                with c:c.execute('insert into tg_sent values(?,?,?,?,?)',(code,sid,s['at'],sent['message_id'],cfg['session']))

def worker():
    global health
    while True:
        try:
            with lock:cfg=load()
            if not cfg:
                wake.wait(30);wake.clear();continue
            with lock:
                latest=load()
                if latest.get('session')!=cfg['session']:continue
                for profile in members.profiles(latest):
                    try:sync(profile)
                    except Failed:
                        if not profile.get('member'):raise
            updates=call(cfg,'getUpdates',offset=cfg.get('offset',0),timeout=4,allowed_updates=['message','callback_query'])
            with lock:
                current=load()
                if current.get('session')!=cfg['session']:continue
                for update in updates:
                    try:handle(current,update)
                    finally:
                        current['offset']=update['update_id']+1
                        store(current)
                health=''
        except Exception:
            health='Нет связи с ботом. Проверьте токен и сеть. Повторяю подключение.'
            wake.wait(15);wake.clear()

def start():
    init()
    threading.Thread(target=tg_diary.worker,daemon=True,name='pulse-inbox').start()
    threading.Thread(target=worker,daemon=True,name='pulse-telegram').start()
    threading.Thread(target=tg_lookup.worker,daemon=True,name='pulse-drug-lookup').start()
    import weekly
    threading.Thread(target=weekly.worker,daemon=True,name='pulse-weekly').start()
