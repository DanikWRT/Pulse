"""Per-diary collections. Links reference events and never copy photos."""
import json,re,uuid
import ritm,journal
from datetime import datetime,timedelta
from treatment import require,Invalid

def init(c):
    ritm.gallery(c)
    c.execute('''create table if not exists watches(
        id text primary key,name text not null,normalized text unique not null)''')
    c.execute('''create table if not exists watch_events(
        watch text not null references watches(id) on delete cascade,
        event text not null references events(id) on delete cascade,
        images text,primary key(watch,event))''')
    c.execute('create index if not exists watch_event_id on watch_events(event)')

def norm(s):
    return ' '.join(s.casefold().replace('ё','е').split())

def catalog(c):
    init(c)
    items={key:dict(id=key,name=name,links={}) for key,name in c.execute('select id,name from watches order by rowid desc')}
    for key,event,photos in c.execute('select watch,event,images from watch_events'):
        items[key]['links'][event]=json.loads(photos) if photos else None
    return list(items.values())

def name_of(c,key):
    row=c.execute('select name from watches where id=?',(key,)).fetchone()
    require(row,'Наблюдение не найдено. Обновите список.')
    return row[0]

def link(c,key,event,photos=None):
    row=c.execute('select e.source,length(s.photo)>0 from events e join sources s on s.id=e.source where e.id=?',(event,)).fetchone()
    require(row,'Событие больше недоступно.')
    if photos is not None:
        require(isinstance(photos,list) and len(photos)<=11,'Проверьте выбранные фото.')
        allowed={'/photo/'+row[0]} if row[1] else set()
        allowed.update('/photo/event/'+k for k, in c.execute('select id from event_images where event=?',(event,)))
        require(all(p in allowed for p in photos),'Состав фотографий изменился. Обновите список.')
    c.execute('insert or replace into watch_events values(?,?,?)',(key,event,None if photos is None else json.dumps(photos)))

def attach_source(c,key,source):
    init(c)
    name=name_of(c,key)
    for event, in c.execute('select id from events where source=?',(source,)).fetchall():link(c,key,event)
    return name

def perform(c,a):
    init(c)
    op=a['op']
    key=a.get('id')
    if op=='list':return dict(items=catalog(c))
    if op!='create':name=name_of(c,key)
    if op in ('create','rename'):
        name=' '.join(a['name'].split()).strip(' «»"')
        require(0<len(name)<=64,'Название должно содержать от 1 до 64 символов.')
        require(not c.execute('select id from watches where normalized=? and id!=?',(norm(name),key if op=='rename' else '')).fetchone(),'Наблюдение с таким названием уже есть.')
        if op=='create':
            key=str(uuid.uuid4())
            c.execute('insert into watches values(?,?,?)',(key,name,norm(name)))
        else:c.execute('update watches set name=?,normalized=? where id=?',(name,norm(name),key))
    elif op=='remove':c.execute('delete from watches where id=?',(key,))
    elif op=='link':
        require(0<len(a['entries'])<=500,'Выберите от 1 до 500 записей.')
        for e in a['entries']:link(c,key,e['event'],e.get('photos'))
    elif op=='unlink':c.execute('delete from watch_events where watch=? and event=?',(key,a['event']))
    else:raise Invalid('Неизвестное действие')
    return dict(id=key,name=name)

def dated(c,o,tail,tz,stamp):
    m=re.fullmatch(r'привяжи (фото|запись) за (сегодня|вчера|позавчера|\d{2}\.\d{2}\.\d{4})(?:[ ,:]+(.+))?',norm(tail))
    if not m:return dict(reply='Скажите «Наблюдение '+o['name']+', привяжи фото за вчера» или укажите дату ДД.ММ.ГГГГ.')
    days={'сегодня':0,'вчера':1,'позавчера':2}
    if m[2] in days:day=datetime.fromtimestamp(stamp,tz).date()-timedelta(days=days[m[2]])
    else:
        try:day=datetime.strptime(m[2],'%d.%m.%Y').date()
        except ValueError:return dict(reply='Проверьте дату.')
    found=[]
    for event,body in c.execute('''select e.id,e.body from events e join sources s on s.id=e.source
        where ?=0 or length(s.photo)>0 or exists(select 1 from event_images where event=e.id)''',(int(m[1]=='фото'),)):
        b=journal.decode(body,tz)
        if (b.get('at') or '')[:10]==day.isoformat() and norm(m[3] or '') in norm(b['title']+' '+b['zone']):
            found.append((event,b['title']))
    if not found:return dict(reply='За эту дату совпадений нет. Ничего не привязано.')
    if len(found)>1:return dict(reply='Совпадений · '+str(len(found))+'. Повторите команду, добавив после даты слово из описания или участок тела. Можно выбрать записи на сайте.')
    return bind(o,*found[0])

def bind(o,event,title):
    if event in o['links']:return dict(reply='Эта запись уже привязана к «'+o['name']+'».',clear=True)
    return dict(watchOp=dict(op='link',id=o['id'],entries=[dict(event=event)]),label=title,clear=True)

def voice(c,text,previous,tz,stamp):
    """Return a command to commit with the inbox receipt, or a scoped entry."""
    line=text.strip(' .!«»"')
    create=re.fullmatch(r'(?:создай|создать|добавь)\s+(?:новое\s+)?наблюдение[ ,:«"]+(.+)',line,re.I)
    if create:return dict(watchOp=dict(op='create',name=create[1]),clear=True)
    if norm(line) in ('/watch','мои наблюдения','покажи мои наблюдения','список наблюдений'):
        items=catalog(c)
        summary='\n'.join(o['name']+' · '+str(len(o['links'])) for o in items)
        return dict(reply=(summary[:2600] or 'Наблюдений пока нет.')+'\n«Создай наблюдение Кожа»\n«Наблюдение Кожа, на спине нет покраснения»\n«Привяжи последнюю запись к наблюдению Кожа»\n«Наблюдение Кожа, привяжи фото за вчера, плечо»')
    last=re.fullmatch(r'(?:привяжи|добавь) последн(?:юю|ее|ий) (запись|событие|фото|снимок|фотографию) (?:к наблюдению|в наблюдение)[ ,:«"]+(.+)',line,re.I)
    start=re.fullmatch(r'(?:(?:добавь|запиши)\s+в\s+)?(?:наблюдение|/watch)[ ,:«"]+(.+)',line,re.I)
    if not start and not last:return None
    body=(last[2] if last else start[1]).replace('»','').replace('"','')
    for o in sorted(catalog(c),key=lambda x:-len(x['name'])):
        match=re.match(re.escape(norm(o['name']))+r'(?=$|[\s.,:;!—-])',norm(body))
        if not match:continue
        tail=' '.join(body.split())[match.end():].lstrip(' ,:;.!—-')
        if not last and norm(tail).startswith('привяжи ') and 'последн' not in norm(tail):
            return dated(c,o,tail,tz,stamp)
        if last or norm(tail) in ('привяжи последнюю запись','привяжи последнее фото'):
            if last and tail:break
            photo=norm(last[1]) not in ('запись','событие') if last else 'фото' in tail
            row=c.execute('''select e.id,e.body from events e join sources s on s.id=e.source
                where ?=0 or length(s.photo)>0 or exists(select 1 from event_images where event=e.id)
                order by s.received desc,e.rowid desc limit 1''',(int(photo),)).fetchone()
            if not row:return dict(reply='Подходящей записи нет.')
            event,title=row[0],json.loads(row[1])['title']
            return bind(o,event,title)
        if not tail:return dict(reply='Что добавить в «'+o['name']+'»? Ответьте голосом или текстом.',pending={**(previous if previous.get('album') else {}),'watch':o['id'],'awaitEntry':True})
        return o['id'],tail
    return dict(reply='Не нашёл название. Скажите «Мои наблюдения» или «Создай наблюдение Кожа».')
