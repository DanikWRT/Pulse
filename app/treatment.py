from datetime import datetime,timedelta,date,timezone
from decimal import Decimal
import re,uuid,json
import ritm as r
import journal

class Invalid(Exception):pass
def require(cond,msg='Проверьте данные приёма'):
    if not cond:raise Invalid(msg)
def num(x):
    v=str(x).strip().replace(',','.')
    require(re.fullmatch(r'\d{1,7}(?:\.\d{1,5})?',v) and Decimal(v)>0,'Введите положительное количество')
    return Decimal(v)
def fmt(v):
    return format(v.normalize(),'f')
def clean(s,n=90):
    require(isinstance(s,str) and 0<len(s.strip())<=n)
    return s.strip()
def norm(s):return ' '.join(s.casefold().replace('ё','е').split())
def uid():return str(uuid.uuid4())
def timecheck(t):
    require(isinstance(t,str) and re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d',t),'Укажите время в формате ЧЧ:ММ')
    return t
def daycheck(s):return date.fromisoformat(s).isoformat()
def now(tz):return datetime.now(tz).strftime('%Y-%m-%dT%H:%M')
def init():
    with r.db() as c:
        schema(c)

def schema(c):
    c.executescript('''
        create table if not exists routine(id integer primary key check(id=1), body text not null);
        create table if not exists meds(id text primary key,name text,form text,ingredient text,mg text,alias text,active integer default 1);
        create table if not exists courses(id text primary key,med text references meds(id),start text,finish text,tz text,important int,notes text);
        create table if not exists slots(id text primary key,course text references courses(id),day text,at text,original text,qty text,skipped int default 0,unique(course,day,at));
        create index if not exists day_slot on slots(day);
        create table if not exists doses(event text primary key references events(id) on delete cascade,med text references meds(id),slot text unique references slots(id),qty text,mg text);
        ''')
def rows(c,q,args=()):
    cur=c.execute(q,args)
    return [dict(zip([d[0] for d in cur.description],line)) for line in cur]
def one(c,q,args):
    result=rows(c,q,args);require(result,'Запись не найдена');return result[0]
def meds(c):return rows(c,'select * from meds where active=1 order by name')
SPECIAL=('Внутривенно · мл','Внутримышечно · мл','Мазь · г','Крем · г','Мазь · нанесение','Крем · нанесение')
def strength(m):
    if m['form'] in SPECIAL[-2:]:return '0'
    return fmt(num(m['mg']))
def inventory(c,a):
    name=clean(a['name']);alias=clean(a['alias']) if a.get('alias','').strip() else ''
    require(a['form'] in ['таблетка','капсула','пилюля','пакетик','мл','капля','единица',*SPECIAL])
    require(all(norm(name)!=norm(m['name']) for m in meds(c)),'Такое название уже есть. Укажите отличающуюся дозировку в названии.')
    mid=uid()
    c.execute('insert into meds values(?,?,?,?,?,?,1)',(mid,name,a['form'],clean(a['ingredient']),strength(a),alias))
    return dict(id=mid)
def course(c,a,tz):
    mid=a['med'];one(c,'select id from meds where active=1 and id=?',(mid,))
    start,finish=[daycheck(a[k]) for k in ('start','finish')]
    n=(date.fromisoformat(finish)-date.fromisoformat(start)).days+1
    require(1<=n<=730,'Даты должны идти по порядку, максимум 730 дней')
    require(not c.execute('select 1 from courses where med=? and start<=? and finish>=?',(mid,finish,start)).fetchone(),'Эти даты пересекаются с действующим курсом')
    times=a['times'];require(1<=len(times)<=12)
    require(len({timecheck(t['time']) for t in times})==len(times),'Время приёма повторяется')
    if one(c,'select form from meds where id=?',(mid,))['form'] in SPECIAL[-2:]:
        require(all(num(t['qty'])==1 for t in times),'Отметьте каждое нанесение отдельно')
    plan=uid()
    c.execute('insert into courses values(?,?,?,?,?,?,?)',(plan,mid,start,finish,tz.key,int(bool(a['important'])),str(a.get('notes',''))[:300]))
    c.executemany('insert into slots values(?,?,?,?,?,?,0)',((uid(),plan,str(date.fromisoformat(start)+timedelta(days=i)),t['time'],t['time'],fmt(num(t['qty']))) for i in range(n) for t in times))
    return dict(id=plan)
def routine(c):
    row=c.execute('select body from routine where id=1').fetchone()
    return json.loads(row[0]) if row else {}

def save_routine(c,a):
    values=a['values']
    clean={}
    for key in ('breakfast','lunch','dinner','bed','before','after'):
        v=values.get(key,'')
        if v=='':continue
        if key in ('before','after'):
            require(isinstance(v,str) and re.fullmatch('[0-9]{1,3}',v) and 1<=int(v)<=720,'Укажите интервал от 1 до 720 минут.')
            clean[key]=str(int(v))
        else:clean[key]=timecheck(v)
    c.execute('insert or replace into routine values(1,?)',(json.dumps(clean),))
    return clean

def board(c,day,tz):
    day=daycheck(day)
    plans=rows(c,'select * from courses order by start desc')
    for p in plans:
        p['today']=now(journal.zone(p['tz']))[:10]
        p['counts']=one(c,'''select count(*) total,count(d.event) taken,coalesce(sum(s.skipped),0) skipped,
        count(case when s.day<? and not s.skipped and d.event is null then 1 end) missing
        from slots s left join doses d on d.slot=s.id where s.course=?''',(p['today'],p['id']))
    entries=rows(c,'''select s.*,p.med,p.tz,p.important,p.notes,d.event,d.qty actual,d.mg,e.source,json_extract(e.body,'$.at') logged
    from slots s join courses p on p.id=s.course left join doses d on d.slot=s.id left join events e on e.id=d.event where s.day=? order by s.at''',(day,))
    for s in entries:
        z=journal.zone(s['tz']);current=now(z)
        s['status']='taken' if s['event'] else 'skip' if s['skipped'] else 'missed' if s['day']<current[:10] else 'due' if s['day']+'T'+s['at']<=current else 'later'
        if s['logged']:s['logged']=journal.convert(s['logged'],journal.UTC,z)
    totals={}
    for mid,mg,stamp in c.execute("select d.med,case when d.mg='0' then d.qty else d.mg end,json_extract(e.body,'$.at') from doses d join events e on e.id=d.event"):
        if journal.convert(stamp,journal.UTC,tz)[:10]==day:totals[mid]=totals.get(mid,Decimal(0))+Decimal(mg)
    return dict(routine=routine(c),meds=meds(c),plans=plans,slots=entries,totals={k:fmt(v) for k,v in totals.items()})
def record(c,a,tz,precision="точно",*,live_slot=False):
    mid=a['med'];m=one(c,'select * from meds where id=? and active=1',(mid,))
    qty=num(a['qty']);application=m['form'] in SPECIAL[-2:]
    if application:require(qty==1,'Одно нанесение за отметку')
    mg=Decimal(0) if application else num(m['mg'])*qty
    stamp=a['at'];require(stamp and stamp<=now(tz),'Фактическое время не может быть в будущем')
    slot=a.get('slot') or None
    if slot:
        s=one(c,'select s.*,p.tz,p.med from slots s join courses p on p.id=s.course where s.id=?',(slot,))
        require(s['med']==mid and not s['skipped'] and not c.execute('select 1 from doses where slot=?',(slot,)).fetchone(),'Этот приём уже закрыт')
        z=journal.zone(s['tz'])
        if live_slot:
            local=journal.convert(s['day']+'T'+s['at'],z,tz)
            previous=(datetime.fromisoformat(stamp)-timedelta(days=1)).date().isoformat()
            require(previous<=local[:10] and local<=stamp and num(s['qty'])==qty,'Обновите список приёмов')
        else:require(s['day']==journal.convert(stamp,tz,z)[:10],'Приём можно отметить только за соответствующую дату плана')
    else:
        for p in rows(c,'select * from courses where med=?',(mid,)):
            d=journal.convert(stamp,tz,journal.zone(p['tz']))[:10]
            require(not p['start']<=d<=p['finish'],'На эту дату есть план. Выберите конкретный приём.')
    title=m['name']+' · '+fmt(qty)+' × '+m['mg']+' мг = '+fmt(mg)+' мг · '+m['ingredient']
    if application:title=m['name']+' · '+m['form']+' · '+m['ingredient']
    elif m['form'] in SPECIAL:title=m['form']+' · '+title
    e=r.validate(dict(title=title,kind='Лекарство',value=None,at=stamp,end='',precision=precision,zone=''))
    eid=uid();source=str(uuid.UUID(a['source']))
    require(not c.execute('select 1 from sources where id=?',(source,)).fetchone(),'Запись уже сохранена')
    mode='голос + LLM' if a.get('spoken') else 'ручной'
    c.execute('insert into sources values(?,?,?,?,?,?,?)',(source,str(a.get('text') or title)[:4000],'',now(journal.UTC)+'Z',datetime.now(timezone.utc).isoformat(),mode,r.model if a.get('spoken') else ''))
    c.execute('insert into events values(?,?,?,null)',(eid,source,journal.encode(e,tz)))
    c.execute('insert into doses values(?,?,?,?,?)',(eid,mid,slot,fmt(qty),fmt(mg)))
    if a.get('waterMl') is not None:
        water=r.validate(dict(title='Вода при приёме препарата',kind='Вода',value=a['waterMl'],estimated=a.get('waterEstimated',False),at=stamp,end='',precision=precision,zone=''))
        c.execute('insert into events values(?,?,?,null)',(uid(),source,journal.encode(water,tz)))
        title+='\nВода · '+('≈ ' if water['estimated'] else '')+str(water['value'])+' мл'
    return dict(title=title,source=source)
def retrospective(c,a):
    plan=one(c,'select * from courses where id=?',(a['course'],))
    z=journal.zone(plan['tz'])
    first,last=map(daycheck,(a['first'],a['last']))
    require(first<=last,'Проверьте диапазон дат')
    slots=rows(c,'''select id,day,at,qty from slots where course=? and day between ? and ?
        and day||'T'||at<=? and skipped=0 and not exists(select 1 from doses where slot=slots.id)
        order by day,at''',(plan['id'],first,last,now(z)))
    if a['op']=='past-preview':return dict(slots=slots)
    available={s['id']:s for s in slots}
    require(a['selected'],'Выберите приёмы')
    for s in a['selected']:
        require(available.pop(s['id'],None)==s,'План изменился. Обновите список.')
        record(c,dict(med=plan['med'],slot=s['id'],qty=s['qty'],at=s['day']+'T'+s['at'],
                      text='Внесено задним числом по расписанию',source=uid()),z,'примерно')
    return dict(count=len(a['selected']))

def diary_csv(c,a,tz):
    import csv,io
    reader=csv.reader(io.StringIO(a['csv'].lstrip('\ufeff')),delimiter=';',strict=True)
    require(next(reader,[])==['дата','время','тип','описание','значение','область'],'Проверьте заголовок CSV')
    seen={x[0] for x in c.execute('select body from events')}
    result=[];duplicates=0
    for i,row in enumerate(reader,2):
        if not row:continue
        require(i<=2001,'До 2000 строк за раз')
        try:
            day,t,k,title,v,area=[x.strip() for x in row]
            stamp=daycheck(day)+'T'+timecheck(t)
            require(stamp<=now(tz) and k!='Лекарство')
            e=r.validate(dict(kind=k,title=title,zone=area,at=stamp,end='',precision='точно',value=int(v) if v else None))
            body=journal.encode(e,tz)
        except Exception:raise Invalid(f'Строка {i}. Проверьте поля и дату. Препараты вносите через план.')
        if body in seen:
            duplicates+=1
            continue
        seen.add(body);result.append(e)
        if a['op']=='csv-save':
            src=uid()
            c.execute('insert into sources values(?,?,?,?,?,?,?)',(src,title,'',now(journal.UTC)+'Z',datetime.now(timezone.utc).isoformat(),'ручной',''))
            c.execute('insert into events values(?,?,?,null)',(uid(),src,body))
    return dict(items=result,duplicates=duplicates)

def perform(c,a,tz):
    op=a['op']
    if op=='routine':return routine(c)
    if op=='board':return board(c,a['day'],tz)
    c.execute('begin immediate')
    if op=='save-routine':return save_routine(c,a)
    if op in ('past-preview','past-save'):return retrospective(c,a)
    if op in ('csv-preview','csv-save'):return diary_csv(c,a,tz)
    if op=='med':return inventory(c,a)
    if op=='course':return course(c,a,tz)
    if op=='take':return record(c,a,tz)
    if op=='archive':
        require(not c.execute('select 1 from courses where med=?',(a['id'],)).fetchone(),'Сначала отмените будущие приёмы. Справочник хранит историю.')
        c.execute('update meds set active=0 where id=?',(a['id'],));return {}
    if op=='stop':
        p=one(c,'select * from courses where id=?',(a['id'],))
        first=daycheck(a['from'])
        require(first>=now(journal.zone(p['tz']))[:10] and first<=p['finish'])
        require(not c.execute('select 1 from slots s left join doses d on d.slot=s.id where s.course=? and day>=? and (s.skipped=1 or d.event is not null)',(a['id'],first)).fetchone(),'В этот период есть закрытые приёмы. Выберите более позднюю дату.')
        c.execute('delete from slots where course=? and day>=?',(a['id'],first))
        if first<=p['start']:c.execute('delete from courses where id=?',(a['id'],))
        else:c.execute('update courses set finish=? where id=?',(str(date.fromisoformat(first)-timedelta(days=1)),a['id']))
        return {}
    if op=='undo':
        c.execute('delete from events where source=?',(a['source'],))
        c.execute('delete from sources where id=?',(a['source'],))
        return {}
    return change_slot(c,a)

def change_slot(c,a):
    op=a['op']
    s=one(c,'select s.*,p.tz from slots s join courses p on p.id=s.course where s.id=?',(a['id'],))
    require(not c.execute('select 1 from doses where slot=?',(s['id'],)).fetchone(),'Уже отмечено')
    if op in ('skip','restore'):
        c.execute('update slots set skipped=? where id=?',(int(op=='skip'),s['id']))
    elif op=='move':
        t=timecheck(a['time'])
        require(not s['skipped'] and s['day']+'T'+t>=now(journal.zone(s['tz'])),'Выберите время в пределах этого дня, не в прошлом')
        require(not c.execute('select 1 from slots where day=? and course=? and at=?',(s['day'],s['course'],t)).fetchone(),'Это время уже занято')
        c.execute('update slots set at=? where id=?',(t,s['id']))
    else:raise Invalid('Неизвестное действие')
    return {}
def factors(c,tz):
    result={}
    # A missing check-in is unknown. A confirmed skip contributes zero.
    for m in rows(c,'select * from meds'):
        days={}
        sql='''select s.day,s.at,p.tz,s.skipped,case when d.mg='0' then d.qty else d.mg end mg,json_extract(e.body,'$.at') logged
        from slots s join courses p on s.course=p.id
        left join doses d on d.slot=s.id left join events e on e.id=d.event where p.med=?'''
        for x in rows(c,sql,(m['id'],)):
            planned=journal.convert(x['day']+'T'+x['at'],journal.zone(x['tz']),tz)[:10]
            actual=journal.convert(x['logged'],journal.UTC,tz)[:10] if x['logged'] else planned
            if actual!=planned:
                days.setdefault(planned,[]).append(None)
                days.setdefault(actual,[]).append(None)
            else:days.setdefault(actual,[]).append(float(x['mg']) if x['mg'] else 0 if x['skipped'] else None)
        complete={date.fromisoformat(k):sum(v) for k,v in days.items() if None not in v}
        if complete:result['Приём · '+m['name']+' · '+m['ingredient']+(', нанесений' if m['form'] in SPECIAL[-2:] else ', мг')]=complete
    return result
init()
