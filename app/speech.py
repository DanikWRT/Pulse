from treatment import *
def question(q):return dict(question=q)
def find_quantity(text,form):
    t=norm(text)
    if re.search(r'\b(мг|мкг|миллиграм\w*|грамм\w*)\b',t):return None
    t=re.sub(r'\b\d{1,2}:\d\d\b','',t)
    t=re.sub(r'(?<=\d),(?=\d)','.',t)
    for pattern,val in [(r'\b(?:половин\w*|полтаблетки|пол|половинк\w*)\b|1/2','0.5'),(r'\bчетверт\w*\b|1/4','0.25'),(r'\b(?:одна|одну|один|одно)\b','1'),(r'\b(?:две|два)\b','2'),(r'\bтри\b','3'),(r'\bполтор[аы]\b','1.5')]:
        t=re.sub(pattern,val,t)
    vals=re.findall(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])',t)
    if len(vals)!=1:return None
    leftover=re.sub(r'\b(?:принял[аи]?|выпил[аи]?|таблет\w*|пилюл\w*|капсул\w*|штук\w*|сейчас|шт|доз\w*|единиц\w*|пакетик\w*)\b|\d+(?:\.\d+)?|[\s,!.?—-]','',t)
    if leftover:return None
    if form in ('капля','мл','пакетик'):return None
    if ('капсул' in t and form!='капсула') or ('таблет' in t and form!='таблетка'):return None
    if float(vals[0]) not in (.25,.5,1,1.5,2,3):return None
    return vals[0]
def route(c,a,tz):
    text=clean(a['text'],4000)
    stamp=a['now'];datetime.strptime(stamp,'%Y-%m-%dT%H:%M')
    original=norm(text.split('\n')[0]);answers=text.split('\n')[1:]
    if re.search(r'\b(?:отмен[аи]|отменить|не записывай)\b',norm(text.split('\n')[-1])):return dict(cancel=True)
    matches=[]
    for m in meds(c):
        for phrase in [m['name'],m['alias']]:
            if phrase and re.search(r'(?<!\w)'+re.escape(norm(phrase))+r'(?!\w)',original):
                matches.append((m,norm(phrase)));break
    if len(matches)>1:return dict(manual='Распознано несколько препаратов. Отметьте каждый отдельно в плане.')
    if matches:
        m,name=matches[0]
        if m['form'] in SPECIAL:return dict(manual='Проверьте форму и количество в плане лечения. Автоматическая отметка отключена для этой формы.')
        if re.search(r'\b(?:не|нет|забыл\w*|планирую|завтра|вчера|выпью|пропус\w*|перен\w*|нужно|надо|утром|вечером|потом|через|или|после|назад)\b|\d:\d|\?',original):
            return dict(manual='Не отмечаю приём автоматически. Выберите дату и действие в плане.')
        tail=original.replace(name,' ').strip(' ,.—-')
        if re.search(r'[/]|(?:\d+\s*(?:и|или|до)\s*\d+)',tail.replace('1/2','').replace('1/4','')):
            return dict(manual='Проверьте количество в плане.')
        if re.search(r'\b(?:вод\w*|съел\w*|болит|также|ещ[её]|и)\b',tail):return dict(manual='Запишите лекарство отдельно от остальных событий.')
        qty=find_quantity(tail,m['form'])
        if not qty and answers:
            qty=find_quantity(answers[0],m['form']);answers=answers[1:]
        if not qty:
            if '\n' in text or m['form'] in ('капля','мл','пакетик'):return dict(manual='Укажите количество вручную в плане лечения.')
            return question(m['name']+' · Сколько единиц вы уже приняли? Назовите количество, например «одну» или «половину».')
        if m['form']!='таблетка' and float(qty)%1:return dict(manual='Дробное количество для этой формы требует ручной проверки.')
        slots=[];has_plan=False
        for p in rows(c,'select * from courses where med=?',(m['id'],)):
            z=journal.zone(p['tz']);day=journal.convert(stamp,tz,z)[:10]
            if p['start']<=day<=p['finish']:
                has_plan=True
                slots+=rows(c,'''select s.* from slots s left join doses d on d.slot=s.id
                where s.day=? and s.course=? and d.event is null and not s.skipped order by at''',(day,p['id']))
        if has_plan and not slots:return dict(manual='Все приёмы за день уже закрыты. Новую дозу не добавляю.')
        choice=None
        if slots:
            if len(slots)>1:
                if not answers:return question('К какому времени плана относится приём? Назовите номер. '+' · '.join(str(i+1)+' — '+s['at'] for i,s in enumerate(slots)))
                t=norm(answers[-1]).strip(' .!')
                idx={'первый':1,'первое':1,'один':1,'второй':2,'второе':2,'два':2,'третий':3,'третье':3,'три':3}.get(t,int(t) if t.isdecimal() else 0)
                if not 1<=idx<=len(slots):return dict(manual='Выберите время вручную.')
                choice=slots[idx-1]
            else:choice=slots[0]
            if num(choice['qty'])!=num(qty):return dict(manual='Количество отличается от плана. Укажите фактическое количество в карточке приёма.')
        if c.execute("select 1 from doses d join events e on e.id=d.event where d.med=? and abs((julianday(json_extract(e.body,'$.at'))-julianday(?))*1440)<15",(m['id'],journal.convert(stamp,tz,journal.UTC)+'Z')).fetchone():
            return dict(manual='За последние 15 минут уже есть похожая отметка. Проверьте ленту.')
        return dict(dose=dict(med=m['id'],slot=choice['id'] if choice else None,qty=qty,at=stamp,source=a['source'],spoken=True,text=text))
    if re.search(r'\b(?:укол\w*|внутривенн\w*|внутримышечн\w*|мазь|крем|таблет\w*|капсул\w*|лекарств\w*|препарат\w*|мг|пилюл\w*)\b',original):
        return dict(manual='Нет однозначного совпадения со справочником. Добавьте препарат или укажите его короткое название.')
    result=r.parse(text,a.get('pic',''),stamp,a.get('prefs',{}),interactive=True)
    if isinstance(result,dict):return result
    if any(e['kind']=='Лекарство' for e in result):return dict(manual='Выберите препарат в справочнике. Дозировка по названию не определяется.')
    if any(not e['at'] for e in result):return question('Когда это было? Укажите день и время.')
    if any(e['kind']=='Вода' and e['value'] is None for e in result):
        names=[str(v['name'])+' · '+str(v['ml'])+' мл' for v in a.get('prefs',{}).get('vessels',[])[:20]]
        return question('Сколько воды вы выпили? Назовите выпитый объём в мл или уточните ёмкость. '+' / '.join(names)[:240])
    if any(e['kind']=='Заметка' for e in result) and not answers:return question('Что именно нужно записать? Можно уточнить или сказать «отмена».')
    return dict(events=result)
