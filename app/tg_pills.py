"""Live, profile-bound shortcuts for reporting doses already taken."""
import hashlib,hmac,json
from datetime import datetime,timedelta
import journal,treatment as t

OPEN=dict(text='💊 Открытые приёмы',callback_data='pills:list')

def key(cfg,s):
    fields=[s[k] for k in ('id','day','at','med','qty','form','mg','name','tz')]
    return hmac.new(cfg['session'].encode(),json.dumps(fields).encode(),'sha256').hexdigest()[:32]

def available(c,cfg):
    zone=journal.zone(cfg['zone'])
    stamp=t.now(zone)
    today=datetime.fromisoformat(stamp).date()
    yesterday=str(today-timedelta(days=1))
    items=[]
    for s in t.rows(c,'''select s.*,p.med,p.tz,m.name,m.form,m.mg from slots s
            join courses p on s.course=p.id join meds m on m.id=p.med
            left join doses d on s.id=d.slot
            where d.event is null and not s.skipped and m.active and s.day between date(?,'-3 days') and date(?,'+2 days')''',(str(today),str(today))):
        local=journal.convert(s['day']+'T'+s['at'],journal.zone(s['tz']),zone)
        if yesterday<=local[:10] and local<=stamp:
            items.append((local,s))
    return stamp,sorted(items,key=lambda pair:pair[0],reverse=True)

def menu(c,cfg,page=0):
    stamp,items=available(c,cfg)
    page=max(0,min(page,(len(items)-1)//12))
    rows=[]
    for local,s in items[page*12:page*12+12]:
        day='Сегодня' if local[:10]==stamp[:10] else 'Вчера'
        label=f"{day} {local[11:]} · {s['name'][:38]} · {s['qty']} × {s['form']}"
        rows.append([dict(text=label,callback_data='pills:take'+key(cfg,s))])
    nav=[]
    if page:nav.append(dict(text='‹ Назад',callback_data='pills:p'+str(page-1)))
    nav.append(dict(text='Обновить',callback_data='pills:p'+str(page)))
    if (page+1)*12<len(items):nav.append(dict(text='Дальше ›',callback_data='pills:p'+str(page+1)))
    rows.append(nav)
    text=('💊 Открытые приёмы · '+cfg['zone']+'\n'+
          ('Нажмите только если уже приняли указанное количество. Запишу время нажатия. Вчерашние позиции показаны для учёта, это не совет восполнять пропуск.'
           if items else 'За вчера и сегодня нет прошедших приёмов без отметки.'))
    return text,dict(inline_keyboard=rows)

def action(bot,cfg,c,op,msg):
    page=0
    receipt=''
    if op.startswith('take'):
        stamp,items=available(c,cfg)
        s=next((s for local,s in items if key(cfg,s)==op[4:]),None)
        t.require(s,'Приём уже закрыт или изменён. Обновите список.')
        z=journal.zone(cfg['zone'])
        utc=journal.convert(stamp,z,journal.UTC)+'Z'
        t.require(not c.execute("""select 1 from doses d join events e on d.event=e.id where d.med=?
            and abs(unixepoch(json_extract(e.body,'$.at'))-unixepoch(?))<900""",(s['med'],utc)).fetchone(),
            'Рядом с этим временем уже есть отметка. Проверьте /meds.')
        t.record(c,dict(med=s['med'],slot=s['id'],qty=s['qty'],at=stamp,source=t.uid(),
                       text='Telegram · отметка по кнопке'),z,live_slot=True)
        c.commit()
        bot.changed(cfg)
        receipt='✅ '+s['name']+' · '+stamp.replace('T',' ')
    elif op!='list':
        t.require(op.startswith('p') and op[1:].isdigit())
        page=int(op[1:])
    text,markup=menu(c,cfg,page)
    c.commit()
    try:
        if op=='list':bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text=text,reply_markup=markup)
        else:bot.call(cfg,'editMessageText',chat_id=cfg['chat'],message_id=msg['message_id'],
                      text=(receipt+'\n' if receipt else '')+text,reply_markup=markup)
    except bot.Failed:pass
    return receipt or 'Открытые приёмы'
