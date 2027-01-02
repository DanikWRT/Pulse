"""Independent validation, targeted repairs and a queue of unresolved facts."""
import json
import ritm as r,journal,speech,treatment as t

PROMPT="""
Для составной фразы приоритетен следующий протокол, даже если ранее указано вернуть только question.
Верни {"events":[...],"issues":[{"fragment":"дословный спорный фрагмент","question":"вопрос только о нём"}]}.
Все ясные события обязательно помести в events, даже если другое требует вопроса. В каждом событии добавь поле fragment с его дословным фрагментом.
Не повторяй одно событие в обоих массивах. Если объём воды не назван и нет ёмкости, это только issues.
Время и контекст исходной фразы общие, если не сказано иначе. Не превращай предположения и планы в действия.
Если это ответ на уточнение, исправляй только указанный фрагмент. Не добавляй других фактов."""

def clean(value):
    return ' '.join(value.casefold().replace('ё','е').split())

def event(item,fragment,now,prefs):
    e=dict(item)
    e.pop('fragment',None)
    if not e.get('state'):e.pop('state',None)
    if e.get('kind')!='Симптом' or not e.get('symptom'):e.pop('symptom',None)
    if e.get('kind')=='Лекарство':raise ValueError('med')
    if not e.get('at') and e.get('precision')=='неизвестно':raise ValueError('time')
    return r.validate(journal.enrich(e,fragment,now,prefs,True))

def collect(obj,p,text,now,prefs):
    raw=obj.get('events',[])
    issues=obj.get('issues',[])
    if not isinstance(raw,list) or not isinstance(issues,list) or not 1<=len(raw)+len(issues)<=30:
        raise ValueError('events and issues required')
    valid=[];pending=[];bad=[]
    def anchor(x):
        f=x.get('fragment','') if isinstance(x,dict) else ''
        if isinstance(f,str) and f.strip() and clean(f) in clean(text):return f.strip()
        return ''
    def ask(f,q):
        if not any(clean(f)==clean(x['text']) for x in pending):
            pending.append(dict(text=f,question=q[:240],now=now))
    def accept(x,f):
        e=event(x,f,now,prefs)
        if e['kind']=='Вода' and e['value'] is None:
            ask(f,'Сколько воды вы выпили?')
        elif not e['at']:ask(f,'Когда это было?')
        elif e not in valid:valid.append(e)
    for x in raw:
        f=anchor(x)
        if not f:
            title=x.get('title') if isinstance(x,dict) else None
            f=text if len(raw)==1 and not issues else str(title or 'Событие')[:250]
        if '\n' in text and len(raw)==1:f=text
        try:accept(x,f)
        except (ValueError,TypeError,KeyError,AttributeError,AssertionError,OverflowError):
            bad.append((f,x))
    for x in issues:
        if not isinstance(x,dict):continue
        f=anchor(x)
        if not f:
            if not valid and not bad:f=text
            else: f='Неясная часть сообщения'
        question=str(x.get('question') or 'Что именно записать?')
        ask(f,question)
    for i,(f,x) in enumerate(bad):
        if isinstance(x,dict) and x.get('kind')=='Лекарство':
            ask(f,'Какой препарат вы приняли и сколько?')
            continue
        try:
            if i>=3:raise ValueError()
            fix=dict(p,messages=[p['messages'][0],dict(role='user',content=json.dumps(
                dict(original=text,fragment=f,invalid=x),ensure_ascii=False)),
                dict(role='user',content='Ошибка проверки типа, времени или полей. Исправь только invalid по исходной фразе. Верни один объект в events, без других событий. При нехватке фактов верни question.')])
            out=json.loads(r.chat('Исправление события',fix,timeout=35))['choices'][0]['message']['content']
            repaired=json.loads(out[out.index('{'):out.rindex('}')+1])
            if repaired.get('question'):ask(f,str(repaired['question']))
            else:
                fixed,=repaired['events']
                accept(fixed,f)
        except Exception:ask(f,'Уточните только эту часть.')
    if not valid and not pending:raise ValueError()
    return dict(events=valid,issues=pending)

def parse(data,tz):
    text=data['text']
    parsed=r.parse(text,'',data['now'],data['prefs'],interactive='parts')
    if isinstance(parsed,list):parsed=dict(events=parsed)
    items=parsed.get('events',[])
    issues=parsed.get('issues',[])
    if parsed.get('question'):issues.append(dict(text=text,question=parsed['question'],now=data['now']))
    for e in items[:]:
        try:journal.encode(e,tz)
        except (ValueError,OverflowError):
            items.remove(e)
            issues.append(dict(text=e['title'],question='Уточните дату и время.',now=data['now']))
    return items,issues

def prepare(c,data,tz):
    items,issues=parse(data,tz)
    prepared=dict(clear=True)
    if items:
        result=speech.fresh(c,data,tz,dict(events=items))
        if result.get('events'):prepared.update(data=data,result=result)
        else:prepared['reply']=result.get('manual','Уже записано.')
    return prepared,issues

def queue(prepared,issues,data):
    if not issues:return prepared
    if 'pending' in prepared:
        prepared['pending']['remaining']=issues
        return prepared
    item,*rest=issues
    pending=dict(text=item['text'],now=item['now'],zone=data['zone'],source=t.uid(),prefs=data['prefs'],
                 pic='',partial=True,remaining=rest)
    if data.get('watch'):pending['watch']=data['watch']
    question='«'+item['text'][:160]+'» · '+item['question']+'\nОтветьте голосом или текстом. /cancel — отменить уточнения.'
    prepared['pending']=pending
    prepared['followup']=question
    if 'data' not in prepared:prepared['reply']=((prepared.get('reply') or '')+'\n'+question).strip()
    return prepared
