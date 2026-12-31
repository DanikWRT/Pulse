"""Short-lived buttons for doses the sender reports having taken."""
import json,re,secrets,time
from datetime import datetime
import journal,speech,treatment as t

def setup(c):
    c.execute('create table if not exists tg_choices(code text primary key,session text,mid integer,expires integer,body text)')
    c.execute('delete from tg_choices where expires<=?',(time.time(),))

def propose(c,data,tz):
    text=speech.norm(data['text']).strip(' .!')
    if '\n' in data['text'] or not re.match(r'^(?:я )?(?:выпил[аи]?|принял[аи]?)\b',text):return
    if re.search(r'\b(?:не|нет|или|через|завтра|пропустил|потом|нужно|планирую|забыл)\b|\?',text):return
    line,stamp=speech.parse_when(text,data['now'],tz)
    if not stamp:return
    line=re.sub(r'^(?:я )?(?:выпил[аи]?|принял[аи]?)\s+','',line)
    line=re.sub(r'\b(?:сейчас|сегодня)\b','',line).strip()
    unit=re.search(r'\s+по\s+(?:1|одной|одному)(?:\s+(?:шт|штуке|таблетке|капсуле))?$',line)
    if unit:line=line[:unit.start()]
    names=re.split(r'\s*,\s*(?:и\s+)?|\s+и\s+',line)
    if not 1<=len(names)<=10:return
    inventory=t.meds(c)
    chosen=[]
    for name in names:
        matches=[]
        for m in inventory:
            match=speech.match_name(m,name)
            if match and match.span()==(0,len(name)):matches.append(m)
        if len(matches)!=1:
            if len(names)==1:return
            chosen.append((name,None))
        elif all(other!=matches[0] for _,other in chosen):chosen.append((name,matches[0]))
    if not any(m for _,m in chosen):return
    options=[]
    notices=[]
    utc=journal.convert(stamp,tz,journal.UTC)+'Z'
    for name,m in chosen:
        if not m or m['form'] in t.SPECIAL:
            notices.append(name[:70]+' · уточните отдельно')
            continue
        detail=data.get('units',{}).get(name)
        quantity=speech.find_quantity(detail,m['form']) if detail else None
        if detail and not quantity:
            notices.append(m['name']+' · уточните количество или форму')
            continue
        if c.execute("""select 1 from doses d join events e on d.event=e.id where d.med=?
            and abs(unixepoch(json_extract(e.body,'$.at'))-unixepoch(?))<900""",(m['id'],utc)).fetchone():
            notices.append(m['name']+' · уже есть отметка рядом с этим временем')
            continue
        slots=[]
        for s in t.rows(c,"""select s.*,p.tz from slots s join courses p on p.id=s.course
            left join doses d on s.id=d.slot where p.med=? and not s.skipped and d.event is null
            and s.day between date(?,'-1 day') and date(?,'+1 day')""",(m['id'],utc,utc)):
            z=journal.zone(s['tz'])
            if s['day']!=journal.convert(stamp,tz,z)[:10]:continue
            local=journal.convert(s['day']+'T'+s['at'],z,tz)
            diff=(datetime.fromisoformat(local)-datetime.fromisoformat(stamp)).total_seconds()/60
            if quantity and t.num(s['qty'])!=t.num(quantity):continue
            if diff>120 or unit and t.num(s['qty'])!=1:continue
            if unit and 'таблетке' in unit[0] and m['form']!='таблетка':continue
            if unit and 'капсуле' in unit[0] and m['form']!='капсула':continue
            slots.append((abs(diff),dict(slot=s['id'],med=m['id'],day=s['day'],tz=s['tz'],at=s['at'],qty=s['qty'],
                name=m['name'],form=m['form'],mg=m['mg'],clock=local[-5:])))
        if not slots:notices.append(m['name']+' · нет подходящего открытого приёма за этот день до указанного времени или в ближайшие 2 ч')
        options.extend(o for _,o in sorted(slots,key=lambda x:x[0]))
    if not options:
        if len(names)>1:return dict(reply='\n'.join(notices)+'\nНичего не записано.',clear=True)
        return
    offer=dict(units=data.get('units',{}),request=data['text'],reference=data['now'],code=secrets.token_urlsafe(12),stamp=stamp,zone=tz.key,options=options,notices=notices,done={})
    return dict(reply=message(offer),offer=offer,clear=True)

def message(o):
    return '\n'.join(['Фактическое время · '+o['stamp'].replace('T',' ')+' · '+o['zone'],
        'Отметьте только то, что уже приняли. На кнопках время и количество из плана.']+o['notices']+list(o['done'].values()))

def can_take_all(o):
    options=o['options']
    return (bool(o.get('request')) and not o['done'] and not o['notices']
            and len(options)>=2 and len({s['med'] for s in options})==len(options))

def markup(o):
    rows=[]
    for i,s in enumerate(o['options']):
        if s['med'] in o['done']:continue
        label=f"{s['name']} · {s['clock']} · {s['qty']} × {s['form']}"
        rows.append([dict(text=label,callback_data='dose:'+o['code']+':'+str(i))])
    if can_take_all(o):
        rows.append([dict(text='✅ Принял всё',callback_data='dose:'+o['code']+':all')])
    if o.get('extraSource') and all(s['med'] in o['done'] for s in o['options']):rows.append([dict(text='Отменить другие записи',callback_data='undo:'+o['extraSource'])])
    if any(s['med'] not in o['done'] for s in o['options']):rows.append([dict(text='Завершить выбор',callback_data='dose:'+o['code']+':end')])
    return dict(inline_keyboard=rows)

def select(bot,cfg,c,op,msg):
    setup(c)
    code,idx=op.split(':')
    row=c.execute('select body from tg_choices where code=? and session=?',(code,cfg['session'])).fetchone()
    t.require(row,'Выбор завершён или устарел')
    o=json.loads(row[0])
    selected=[]
    if idx=='all':
        stale='План или отметки изменились. Ничего не добавлено. Отправьте фразу заново.'
        t.require(can_take_all(o),stale)
        fresh=propose(c,dict(text=o['request'],now=o['reference'],units=o.get('units',{})),journal.zone(o['zone']))
        latest=(fresh or {}).get('offer')
        t.require(latest and can_take_all(latest) and latest['stamp']==o['stamp']
                  and latest['options']==o['options'],stale)
        selected=o['options']
    elif idx!='end':
        t.require(idx.isdecimal() and int(idx)<len(o['options']))
        selected=[o['options'][int(idx)]]
    for s in selected:
        t.require(s['med'] not in o['done'],'Этот препарат уже отмечен')
        actual=bot.get_slot(c,s['slot'])
        t.require(actual and not actual['event'] and not actual['skipped'] and
                  all(actual[k]==s[k] for k in ('med','day','at','tz','qty','form','mg','name')),
                  'План изменился. Отправьте фразу заново.')
        zone=journal.zone(o['zone'])
        utc=journal.convert(o['stamp'],zone,journal.UTC)+'Z'
        t.require(not c.execute("""select 1 from doses d join events e on d.event=e.id where d.med=?
            and abs(unixepoch(json_extract(e.body,'$.at'))-unixepoch(?))<900""",(s['med'],utc)).fetchone(),'Приём уже отмечен рядом с этим временем')
        t.record(c,dict(med=s['med'],qty=s['qty'],slot=s['slot'],at=o['stamp'],source=t.uid(),text='Telegram · подтверждено по расписанию'),zone)
        o['done'][s['med']]='✓ '+s['name']+' · '+s['qty']+' × '+s['form']+' · план '+s['clock']
    keyboard=markup(o) if idx!='end' else dict(inline_keyboard=[])
    if idx=='end' or all(s['med'] in o['done'] for s in o['options']):
        c.execute('delete from tg_choices where code=?',(code,))
        if o.get('extraSource'):keyboard=markup(dict(o,options=[]))
        body='\n'.join(['Выбор завершён · '+o['stamp'].replace('T',' ')]+o['notices']+list(o['done'].values()))
    else:
        body=message(o)
        c.execute('update tg_choices set body=? where code=?',(json.dumps(o),code))
    if o.get('receipt'):body=o['receipt']+'\n'+body
    c.commit()
    bot.changed(cfg)
    try:bot.call(cfg,'editMessageText',chat_id=cfg['chat'],message_id=msg['message_id'],text=body,reply_markup=keyboard)
    except bot.Failed:pass
    if idx=='all':return 'Записано · '+str(len(selected))+' · '+o['stamp'][-5:]
    return 'Выбор завершён' if idx=='end' else 'Записано · '+o['stamp'][-5:]
