"""Persistent per-profile medication drafts. No external model or agent access to diary."""
import json,re,html,secrets,threading,urllib.request,urllib.parse,time
from contextlib import closing
import treatment as t,speech,journal,members,tg_package

wake=threading.Event()
ROOT='https://www.vidal.ru/drugs/'
FORMS={'таблетка':r'таб(?:л)?\.|таблетка','капсула':r'капс?\.|капсула'}
def setup(c):
    c.execute('''create table if not exists tg_cards(
        code text primary key,session text,created real,status text,version integer,body text)''')
    c.execute('delete from tg_cards where created<?',(time.time()-30*86400,))

def allowed(name):
    return bool(re.fullmatch(r'[а-яa-z][а-яa-z0-9-]{1,28}(?: [а-яa-z0-9-]{1,20}){0,2}',name)) and not re.search(
        r'\b(?:таблет\w*|капсул\w*|лекарств\w*|голов\w*|бол\w*|выпил\w*|принял\w*|вод[аыу])\b',name)

def draft(c,cfg,data):
    name=data.get('heardName','').strip(' .,!«»"')
    if not allowed(name):return
    if any(speech.match_name(m,name) or speech.sound_match(m,name,name) for m in t.meds(c)):return
    text=t.norm(data['text'])
    tail,stamp=speech.parse_when(text.replace(name,'',1),data['now'],journal.zone(data['zone']))
    if not stamp or name not in text:return
    form='капсула' if 'капсул' in tail else 'таблетка' if 'таблет' in tail else ''
    tail=re.sub(r'^я\s+','',tail)
    qty=speech.find_quantity(tail,form) if form else None
    if not qty and re.fullmatch(r'(?:(?:я )?(?:принял[а]?|выпил[а]?) )?(таблетку|капсулу)(?: (?:принял[а]?|выпил[а]?))?',tail):qty='1'
    body=dict(name=name,form=form,qty=qty,stamp=stamp,zone=data['zone'],cards=[],watch=data.get('watch'))
    explicit=form or re.search(r'\b(?:выпил[аи]?|принял[аи]?)\b',t.norm(data.get('reported',text)))
    return dict(code=secrets.token_hex(6),body=body,status='queued' if explicit and not cfg.get('member') else 'manual')

def save(c,session,card):
    setup(c)
    c.execute('insert into tg_cards values(?,?,?,?,0,?)',(card['code'],session,time.time(),card['status'],json.dumps(card['body'])))
    wake.set()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def fetch(url):
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with client.open(url,timeout=9) as f:return f.read(2000000).decode('utf8','replace')

def extract(source,url,wanted):
    source=re.sub(r'(?is)<(script|style)\b.*?</\1>','',source)
    text=' '.join(html.unescape(re.sub('<[^>]*>',' ',source)).replace('®','').split())
    name=text.split(' инструкция по применению')[0].strip()
    if not 2<=len(name)<=55:return []
    cards=[]
    for form,unit in FORMS.items():
        if wanted and form!=wanted:continue
        for match in re.finditer(r'\b1 (?:'+unit+r')\s+([а-яёa-z][а-яёa-z0-9 ()\-]{1,85}?)\s+(\d+(?:[.,]\d+)?)\s*мг\b',text,re.I):
            ingredient,mg=match.groups()
            if re.match(r'\s*(?:\+|/|[а-яёa-z][^.:;]{0,50}\d+\s*мг)',text[match.end():match.end()+70],re.I):continue
            if re.search('вспомогател|оболочк',ingredient,re.I):continue
            cards.append(dict(name=name,ingredient=ingredient,form=form,mg=mg,url=url))
    return cards

def lookup(body):
    q=body['name']+' '+{'таблетка':'таблетки','капсула':'капсулы'}.get(body['form'],'')+' действующее вещество состав site:vidal.ru'
    uri='http://127.0.0.1:8888/search?'+urllib.parse.urlencode(dict(q=q,format='json',language='ru-RU'))
    hits=json.loads(fetch(uri))['results']
    found=[];seen=set()
    from difflib import SequenceMatcher
    for hit in hits[:6]:
        url=hit.get('url','')
        if not re.fullmatch(re.escape(ROOT)+r'[a-zA-Z0-9_-]+',url) or url in seen:continue
        seen.add(url)
        try:cards=extract(fetch(url),url,body['form'])
        except Exception:continue
        for item in cards:
            name=t.norm(item['name'])
            if SequenceMatcher(None,name,body['name']).ratio()<.73:continue
            if any(all(item[k]==x[k] for k in ('name','mg','form','ingredient')) for x in found):continue
            found.append(item)
        if len(found)>=4:break
    return sorted(found,key=lambda x:t.norm(x['name'])!=body['name'])[:4]

def display(code,version,b,status):
    def btn(label,action):return dict(text=label,callback_data=f'card:{code}:{version}:{action}')
    if b.get('package'):return tg_package.display(b,status,btn)
    lines=['Распознано «'+b['name']+'» · '+b['stamp'].replace('T',' ')+' · '+b['zone'],
           'Количество · '+(b['qty'] or 'уточните через «Изменить»')]
    rows=[]
    for i,x in enumerate(b['cards']):
        lines+=['',f"{i+1}. {x['name']} · {x['form']} · {x['mg']} мг",x['ingredient'],x.get('url') or 'Ваш вариант']
        if b['qty']:rows.append([btn('Сохранить и отметить №'+str(i+1),str(i))])
    if not b['cards']:
        lines.append('Не удалось подтвердить состав. Заполните карточку по упаковке.' if status!='manual' else 'Можно заполнить вручную или отправить название и форму в интернет-поиск.')
    lines.append('Сверьте название, форму и мг на одну единицу с упаковкой. Пока не записано.')
    rows.append([btn('Изменить','edit'),btn('Исправить название','rename')])
    rows.append([btn('Отменить','cancel')])
    if not b['cards']:rows.append([btn('Искать по названию','search')])
    return '\n'.join(lines),dict(inline_keyboard=rows)

def send(bot,cfg,code,version,b,status):
    text,markup=display(code,version,b,status)
    bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text=text,reply_markup=markup,disable_web_page_preview=True)

def get(c,cfg,code):
    setup(c)
    row=c.execute('select version,body,status from tg_cards where session=? and code=?',(cfg['session'],code)).fetchone()
    t.require(row,'Черновик уже закрыт или истёк.')
    return row[0],json.loads(row[1]),row[2]

def action(bot,cfg,c,op):
    code,v,act=op.split(':')
    version,b,status=get(c,cfg,code)
    t.require(str(version)==v,'Карточка изменилась. Откройте /drafts.')
    if act=='rename':
        c.commit()
        bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text=f'Название {code}:{v}\nОтветьте только названием с упаковки. Повторю поиск по названию и форме. Дата и количество сохранятся.',
                 reply_markup=dict(force_reply=True))
        return 'Введите название'
    if act=='edit' and b.get('package'):
        x=b['cards'][0] if b.get('edited') else b['package']
        template=' | '.join([b['name'] if not b.get('edited') else x['name'],x['form'] or 'форма',x['mg'] or 'мг',x['ingredient'] or 'вещество'])
        c.commit()
        bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text=f'Карточка {code}:{v}\nОтветьте одной строкой. Название | форма | мг на единицу | действующее вещество\n'+template,
                 reply_markup=dict(force_reply=True))
        return 'Введите данные с упаковки'
    if act=='edit':
        x=b['cards'][0] if b['cards'] else b
        template=' | '.join([x['name'],x['form'] or 'форма',x.get('mg','мг'),x.get('ingredient','вещество'),b['qty'] or 'количество'])
        c.commit()
        bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text=f'Карточка {code}:{v}\nОтветьте на это сообщение одной строкой. Название | форма | мг на единицу | вещество | сколько принято\n'+template,
                 reply_markup=dict(force_reply=True))
        return 'Введите данные с упаковки'
    if act=='search':
        b.pop('edited',None)
        c.execute("update tg_cards set status='queued',version=version+1 where code=?",(code,))
        c.commit();wake.set()
        return 'Ищу в справочнике'
    if act=='cancel':answer='Черновик удалён'
    elif b.get('package'):
        t.require(act.isdigit() and int(act)<len(b['cards']))
        card=b['cards'][int(act)]
        t.require(b.get('edited') or not tg_package.comparison(b,card),'Сверьте данные через «Изменить».')
        t.inventory(c,dict(card,alias=''))
        answer='✅ В справочнике · '+tg_package.describe(card)+'\nПриём не отмечен.'
    else:
        t.require(act.isdigit() and int(act)<len(b['cards']) and b['qty'])
        card=b['cards'][int(act)]
        t.require(not any(speech.match_name(m,t.norm(card['name'])) for m in t.meds(c)),
                  'Уже есть в справочнике. Проверьте /meds.')
        mid=t.inventory(c,dict(card,alias=''))['id']
        result=t.record(c,dict(med=mid,at=b['stamp'],source=t.uid(),qty=b['qty'],text='Подтверждено в Telegram · '+card['name']),journal.zone(b['zone']))
        if b.get('watch'):
            import observations
            observations.attach_source(c,b['watch'],result['source'])
        answer='✅ '+result['title']+' · '+b['stamp'].replace('T',' ')
    c.execute('delete from tg_cards where code=?',(code,))
    c.commit()
    bot.changed(cfg)
    return answer

def handle(bot,cfg,msg):
    text=msg.get('text','').strip()
    parent=msg.get('reply_to_message',{})
    edit=re.match(r'^(?:Карточка|Название) ([a-f0-9]{12}):(\d+)\n',parent.get('text',''))
    if text!='/drafts' and not edit:return False
    with closing(members.database(cfg)) as c,c:
        c.execute('begin immediate')
        setup(c)
        if edit:
            code,v=edit.groups()
            version,b,status=get(c,cfg,code)
            t.require(str(version)==v,'Карточка изменилась. Откройте /drafts.')
            if parent['text'].startswith('Название '):
                name=t.norm(text)
                t.require(allowed(name),'Укажите только название препарата.')
                t.require(not any(speech.match_name(m,name) for m in t.meds(c)),'Препарат уже есть в справочнике. Проверьте /pills.')
                b.update(name=name,cards=[],edited=False)
                c.execute("update tg_cards set body=?,version=version+1,status='queued' where code=?",(json.dumps(b),code))
                c.commit();wake.set()
                bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text='Повторяю поиск · '+name)
                return True
            fields=[x.strip() for x in text.split('|')]
            if b.get('package'):
                t.require(len(fields)==4,'Укажите четыре поля через | без количества принятых таблеток.')
                name,form,mg,ingredient=fields
                b['edited']=True
            else:
                t.require(len(fields)==5,'Укажите пять полей через |. Ответьте на сообщение с шаблоном ещё раз.')
                name,form,mg,ingredient,qty=fields
            t.require(form in FORMS,'Форма должна быть «таблетка» или «капсула».')
            b['cards']=[dict(name=t.clean(name,55),form=form,mg=t.fmt(t.num(mg)),ingredient=t.clean(ingredient))]
            if not b.get('package'):b['qty']=t.fmt(t.num(qty))
            c.execute("update tg_cards set body=?,version=version+1,status='sent' where code=?",(json.dumps(b),code))
            c.commit()
            send(bot,cfg,code,version+1,b,'sent')
        else:
            rows=c.execute('select code,version,body,status from tg_cards where session=? order by created desc limit 10',(cfg['session'],)).fetchall()
            c.commit()
            if not rows:bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text='Нет открытых карточек.')
            for code,v,body,status in rows:send(bot,cfg,code,v,json.loads(body),status)
    return True

def task(bot,cfg):
    with closing(members.database(cfg)) as c:
        with c:setup(c)
        row=c.execute("select code,version,body,status from tg_cards where session=? and status in ('manual','queued','ready') order by created limit 1",(cfg['session'],)).fetchone()
        if not row:return
        code,v,body,status=row
        b=json.loads(body)
        if status=='queued':
            b.pop('edited',None)
            try:b['cards']=lookup(b)
            except Exception:b['cards']=[]
            with c:
                if not c.execute("update tg_cards set body=?,status='ready',version=version+1 where code=? and version=?",(json.dumps(b),code,v)).rowcount:return
            v+=1
        with bot.lock:
            if not members.active(bot.load(),cfg):return
            if not c.execute('select 1 from tg_cards where code=? and version=?',(code,v)).fetchone():return
            send(bot,cfg,code,v,b,status)
            with c:c.execute("update tg_cards set status='sent' where code=? and version=?",(code,v))
    wake.set()

def worker():
    import telegram_bot as bot
    while True:
        wake.clear()
        try:
            for cfg in members.profiles(bot.load()):
                try:task(bot,cfg)
                except Exception:continue
        except Exception:pass
        wake.wait(15)
