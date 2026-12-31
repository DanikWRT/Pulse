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
def match_name(m,original):
    """Match explicit names first, then conservative inflections and ASR word breaks."""
    for phrase in (m['name'],m.get('alias')):
        if not phrase:continue
        name=norm(phrase)
        if name=='магний хелат':
            variant=re.search(r'\bмагни(?:й|я|ем|ю)[ -]+х[еи]лат(?:а|ом|у)?\b',original)
            if variant:return variant
        if name in ('магний','магний хелат'):
            variant=re.search(r'\bмагни(?:й|я|ем|ю)\b',original)
            if variant:return variant
        exact=re.search(r'(?<!\w)'+r'[\s‐‑–—-]+'.join(map(re.escape,re.split(r'[\s‐‑–—-]+',name)))+r'(?!\w)',original)
        if exact:return exact
        base=re.sub(r'\s*[,(-]?\s*\d+(?:[.,]\d+)?\s*(?:мг|mg)\s*\)?$','',name).strip()
        if not re.fullmatch('[а-я]{6,}',base):continue
        ending=r'(?:а|у|ом|е)?' if base[-1] in 'бвгджзклмнпрстфхцчшщ' else ''
        parts=[re.escape(base)]
        for i in range(3,len(base)-2):
            parts.append(re.escape(base[:i])+r'[\s-]+'+re.escape(base[i:]))
        match=re.search(r'(?<!\w)(?:'+'|'.join(parts)+')'+ending+r'(?!\w)',original)
        if match:return match
    return None

def near_name(a,b):
    if min(len(a),len(b))<8 or abs(len(a)-len(b))>2:return False
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        prev=row;row=[i]
        for j,y in enumerate(b,1):
            row.append(min(row[-1]+1,prev[j]+1,prev[j-1]+int(x!=y)))
    return row[-1]<=2

def sound_match(m,line,heard=None):
    # ASR variants can only trigger a question.
    for phrase in (m['name'],m.get('alias')):
        if not phrase:continue
        stem=re.sub(r'\s*\d+(?:[.,]\d+)?\s*(?:мг|mg)$','',norm(phrase)).strip()
        if not re.fullmatch('[а-я]{6,}',stem):continue
        for word in re.finditer(r'\b[а-я]+\b',line):
            token=word[0]
            if token.endswith(('а','у','е')) and len(token)==len(stem)+1:token=token[:-1]
            if (heard==word[0] or re.search(r'\b(?:таблет|капсул)\w*',line)) and near_name(token,stem):return word
            if len(token)!=len(stem):continue
            diffs=[{a,b} for a,b in zip(token,stem) if a!=b]
            if diffs==[{'а','о'}]:return word
    return None

YES={'да','да верно','верно','подтверждаю','да правильно','да все верно'}
NO={'нет','неверно','нет не верно','неправильно','нет не надо'}

def prompt(label,choices):
    return dict(question=label,choices=choices)

def parse_when(line,reference,tz):
    """Separate the time expression from the dose before parsing any numbers."""
    line=norm(line).strip(' ,.!')
    words='ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать'.split()
    numbers={word:i for i,word in enumerate(words)}
    numbers.update(одну=1,одна=1,две=2,двадцать=20,тридцать=30,сорок=40,пятьдесят=50,шестьдесят=60)
    pattern='|'.join(numbers)
    rel=re.search(r'\b(?:(?:(\d{1,4}|'+pattern+r')(?:\s+('+pattern+r'))?\s+)?(минут(?:а|ы|у)?|мин\.?|час(?:а|ов)?|полчаса|четверть часа))\s+назад\b',line)
    stamp=datetime.fromisoformat(reference)
    if rel:
        a,b,unit=rel.groups()
        amount=int(a) if a and a.isdigit() else numbers.get(a,1)
        if b:
            if amount not in (20,30,40,50) or not 1<=numbers[b]<=9:return line,None
            amount+=numbers[b]
        if unit in ('полчаса','четверть часа') and a:return line,None
        minutes=30 if unit=='полчаса' else 15 if unit=='четверть часа' else amount*(60 if unit.startswith('час') else 1)
        if not 1<=minutes<=1440 or re.search(r'\d[:.,/-]$',line[:rel.start()]):return line,None
        stamp=(stamp.replace(tzinfo=tz).astimezone(journal.UTC)-timedelta(minutes=minutes)).astimezone(tz).replace(tzinfo=None)
        line=line[:rel.start()]+' '+line[rel.end():]
    else:
        clock=re.search(r'\b(?:в\s+)?([01]?\d|2[0-3]):([0-5]\d)\b',line)
        if clock:
            stamp=stamp.replace(hour=int(clock[1]),minute=int(clock[2]))
            if re.search(r'\bвчера\b',line):stamp-=timedelta(days=1)
            line=re.sub(r'\b(?:сегодня|вчера)\b',' ',line[:clock.start()]+' '+line[clock.end():])
    if re.search(r'\b(?:назад|вчера|утром|вечером|позавчера|днем|минут\w*|час(?:а|ов)?)\b|\d:\d',line) or stamp>datetime.fromisoformat(reference):return line,None
    return norm(line).strip(' ,.!'),stamp.strftime('%Y-%m-%dT%H:%M')

def medicine(c,a,tz,m,match,uncertain,original,answers):
    text=a['text'];base=a['now']
    if a.get('matchedMed') and a['matchedMed']!=m['id']:
        return dict(manual='Карточка изменилась. Ничего не записано. Повторите исходную фразу.')
    a['matchedMed']=m['id']
    if m['form'] in SPECIAL:
        return dict(manual='Не записано. Для этой формы нужна отдельная проверка в Pulse.')
    if re.search(r'\b(?:не|нет|забыл\w*|планирую|завтра|выпью|пропус\w*|перен\w*|нужно|надо|потом|через|или|после)\b|\?',original):
        return dict(manual='Не записано. Если приём уже состоялся, скажите название, количество и время одной фразой.')
    water=None
    after=original[match.end():]
    drink=re.search(r'\bзапил[аи]?\s+(.+)$',after) or re.search(r'\bвыпил[аи]?\s+(.+)$',after)
    if drink and re.search(r'\bвод(?:ы|у|ой|ою|а)\b',drink[1]):
        from hydration import simple_water
        liquid=re.sub(r'\bвод(?:ой|ою)\b','воды',drink[1])
        liquid=re.sub(r'\b(?:полн(?:ый|ой|ым|ую|ая)|одной|одним)\b',' ',liquid)
        liquid=re.sub(r'\b(кружк|чашк)ой\b',r'\1у',liquid)
        liquid=re.sub(r'\bстаканом\b','стакан',liquid)
        liquid=re.sub(r'\bглотком\b','глоток',liquid)
        water=simple_water(norm(liquid),a.get('prefs',{}),base)
        if not water:return dict(manual='Не удалось определить объём воды. Повторите с объёмом в мл. Ничего не записано.')
        original=re.sub(r'(?:\bи\b|[,.!\s])+$','',original[:match.end()+drink.start()])
    tail=(original[:match.start()]+' '+original[match.end():]).strip(' ,.—-')
    tail,stamp=parse_when(tail,base,tz)
    if re.search(r'\d\s*(?:мг|mg|мкг|миллиграм)',tail):
        return dict(manual='Не записано. Укажите количество единиц препарата, например «принял одну таблетку», без миллиграммов.')
    if not stamp:
        while answers:
            remaining,at=parse_when(answers.pop(0),base,tz)
            if at and not remaining:
                stamp=at;break
        if not stamp:return prompt('Укажите фактическое время приёма, например «14:50», «вчера в 22:00» или «20 минут назад».',[])
        tail=''
    if re.search(r'\b(?:вод\w*|съел\w*|болит|также|ещ[её]|и)\b',tail):
        return dict(manual='Запишите лекарство отдельно от остальных событий.')
    if any(x in NO for x in answers):return dict(cancel=True)
    label=m['name']+' · '+m['mg']+' мг · '+m['form']
    if uncertain:
        while answers:
            reply=answers.pop(0)
            if reply in YES:break
            if re.fullmatch(r'да,? (?:одну|одна|один|две|два|половину|\d+(?:[.,]\d+)?)',reply):
                answers.insert(0,reply[2:].strip(' ,'))
                break
        else:return prompt('Распознано «'+match[0]+'». Вы имели в виду «'+label+'»?', ['Да','Нет'])
    tail=re.sub(r'\b(?:я|сегодня|примерно|около)\b',' ',tail)
    tail=norm(tail).strip(' ,.—-')
    if m['form']=='таблетка' and tail in ('таблетку','принял таблетку','выпил таблетку','приняла таблетку','выпила таблетку'):
        tail='одну таблетку'
    qty=find_quantity(tail,m['form'])
    pending_time=False
    def quantity_question():
        return prompt(label+' · '+stamp.replace('T',' ')+'\nСколько вы фактически приняли? Отправьте число в единицах «'+m['form']+'».',
                      ['0,5','1','2'] if m['form']=='таблетка' else [])
    while answers:
        reply=answers[0]
        if 'назад' in reply or ':' in reply and (not qty or pending_time):
            answers.pop(0)
            rest,when=parse_when(reply,base,tz)
            if not when:
                pending_time=True;continue
            stamp=when;pending_time=False
            if rest:qty=find_quantity(rest,m['form'])
        elif not qty:
            answers.pop(0)
            qty=find_quantity(reply,m['form'])
            if not qty and re.fullmatch(r'\d{1,3}(?:[.,]\d{1,4})?',reply) and float(reply.replace(',','.'))>0:
                qty=reply.replace(',','.')
        else:break
    if pending_time:return prompt('Уточните время приёма, например «20 минут назад».',[])
    if not qty:return quantity_question()
    slots=[];has_plan=False;due=[]
    for p in rows(c,'select * from courses where med=?',(m['id'],)):
        z=journal.zone(p['tz']);day=journal.convert(stamp,tz,z)[:10]
        if p['start']<=day<=p['finish']:
            has_plan=True
            start=len(slots)
            slots+=rows(c,'''select s.* from slots s left join doses d on d.slot=s.id
                where s.day=? and s.course=? and d.event is null and not s.skipped order by at''',(day,p['id']))
            local=datetime.fromisoformat(journal.convert(stamp,tz,z))
            due.extend(s for s in slots[start:] if timedelta(0)<=local-datetime.fromisoformat(day+'T'+s['at'])<=timedelta(hours=1))
    prior=c.execute("""select e.source,d.qty,json_extract(e.body,'$.at') from doses d join events e on e.id=d.event
        where d.med=? and abs(unixepoch(json_extract(e.body,'$.at'))-unixepoch(?))<900
        order by abs(unixepoch(json_extract(e.body,'$.at'))-unixepoch(?)) limit 1""",
        (m['id'],*(journal.convert(stamp,tz,journal.UTC)+'Z',)*2)).fetchone()
    if prior:
        when=journal.convert(prior[2],journal.UTC,tz)[11:]
        note=m['name']+' · уже есть отметка в '+when
        if num(prior[1])!=num(qty):note+=' с другим количеством. Проверьте /meds'
        if water:
            water.update(at=stamp,title='Вода при приёме препарата')
        return dict(events=[water] if water else [],skipped=[note],linked=prior[0])
    if has_plan and not slots:return dict(manual='Все приёмы за эту дату закрыты. Дополнительную дозу не записываю.')
    choice=None
    if slots:
        guard=[s['id']+s['at'] for s in slots]
        if a.get('offered') and a['offered']!=guard:
            return dict(manual='Расписание изменилось. Ничего не записано. Отправьте исходное сообщение заново.')
        if len(slots)>1 and len(due)==1 and due[0]==slots[0] and not answers and not a.get('offered') and all(num(s['qty'])==num(qty) for s in slots):
            choice=due[0]
        elif len(slots)>1:
            a['offered']=guard
            times=[s['at'] for s in slots]
            while answers:
                raw=answers.pop(0)
                v=re.sub(r'^(?:в|на)\s+','',raw)
                if v in times:choice=slots[times.index(v)];break
                idx={'первый':1,'первое':1,'один':1,'второй':2,'второе':2,'два':2,'третий':3,'третье':3,'три':3}.get(v,int(v) if v.isdecimal() and len(v)<=2 else 0)
                if 1<=idx<=len(slots):choice=slots[idx-1];break
            if not choice:
                return prompt(label+' · '+qty+' × '+m['form']+'\nФактическое время · '+stamp.replace('T',' ')+
                              '\nКакую отметку в расписании закрыть? Выберите время или номер. Фактическое время сохранится.\n'+
                              ' · '.join(str(i+1)+' — '+v for i,v in enumerate(times)),times)
        else:choice=slots[0]
    mismatch=choice and num(choice['qty'])!=num(qty)
    if mismatch or m['form'] in ('капля','мл','пакетик') or (m['form']!='таблетка' and num(qty)%1) or num(qty)>3:
        if not answers or answers[-1] not in YES:
            prefix='В расписании '+choice['qty']+' × '+m['form']+'. ' if mismatch else ''
            return prompt(prefix+'Записать фактический приём '+label+' · '+qty+' × '+m['form']+' в '+stamp.replace('T',' ')+'?', ['Да','Нет'])
    return dict(dose=dict(waterMl=water['value'] if water else None,waterEstimated=bool(water and water['estimated']),med=m['id'],slot=choice['id'] if choice else None,qty=qty,at=stamp,source=a['source'],spoken=True,text=text))


def selected(c,a,tz):
    m=next((m for m in meds(c) if m['id']==a['chosenMed']),None)
    if not m or m['name']!=a['text'].split('\n')[0]:return dict(manual='Справочник изменился. Повторите запись.')
    original=norm(m['name'])
    answers=[norm(x).strip(' .!,') for x in a['text'].split('\n')[1:]]
    suffix=a.get('explicitUnit','')
    return fresh(c,a,tz,medicine(c,a,tz,m,re.match(re.escape(original),original),False,original+suffix,answers))

def fresh(c,a,tz,result,*,mixed=False):
    """Match each old event at most once. Keep independent single drinks repeatable."""
    events=result.get('events',[])
    dose=result.get('dose')
    skipped=result.get('skipped',[])
    if dose and dose.get('waterMl'):
        events=[dict(kind='Вода',value=dose['waterMl'],at=dose['at'])]
    elif len(events)<2 and not skipped and not mixed:return result
    used=set()
    keep=[]
    for event in events:
        at=journal.convert(event['at'],tz,journal.UTC)+'Z'
        old=c.execute("""select e.id,e.body,e.source,s.text from events e join sources s on s.id=e.source
            where json_extract(e.body,'$.kind')=? and abs(unixepoch(json_extract(e.body,'$.at'))-unixepoch(?))<900""",
            (event['kind'],at))
        for ident,body,source,text in old:
            if ident in used:continue
            prior=journal.decode(body,tz)
            if prior['at']!=event['at'] and source!=result.get('linked') and norm(text)!=norm(a['text']):continue
            if event['kind']=='Вода':
                if prior['value']!=event['value']:continue
                label='Вода · '+str(event['value'])+' мл'
            else:
                fields=('title','value','end','zone','foods','symptom','state')
                if any(prior.get(k)!=event.get(k) for k in fields):continue
                label=event['title'][:80]
            used.add(ident)
            skipped.append(label+' · уже есть отметка в '+prior['at'][11:])
            break
        else:keep.append(event)
    result.pop('linked',None)
    if not skipped:return result
    if dose:
        if events and not keep:dose['waterMl']=None
    elif keep:result['events']=keep
    else:return dict(manual='Повторно не записано. '+'; '.join(skipped))
    result['notice']='Пропущено: '+'; '.join(skipped)
    return result

def route(c,a,tz):
    text=clean(a['text'],4000)
    # Isolate a confirmed duplicate from another clearly stated action.
    if '\n' not in text and not a.get('pic') and not re.search(r'\b(?:не|нет|или|отмена|отменить)\b|\?',norm(text)):
        parts=re.split(r'(?:[.,;!]\s*|\s+и\s+)(?:и\s+)?(?=(?:я\s+)?(?:принял[аи]?|съел[аи]?|выпил[аи]?|поел[аи]?|проснул[а-я]*|заболел[а-я]*)\b)',text,flags=re.I)
        if 1<len(parts)<=10:
            remaining=[]
            skipped=[]
            inventory=meds(c)
            for part in parts:
                if any(match_name(m,norm(part)) for m in inventory):
                    check=parse_input(c,dict(a,text=part),tz)
                    if check.get('skipped') and not check.get('events'):
                        skipped.extend(check['skipped'])
                        continue
                remaining.append(part)
            if skipped:
                if not remaining:return dict(manual='Повторно не записано. '+'; '.join(skipped))
                result=parse_input(c,dict(a,text=', '.join(remaining)),tz)
                if result.get('dose') or result.get('events'):
                    result.setdefault('skipped',[]).extend(skipped)
                    if result.get('dose'):result['dose']['text']=text
                    return fresh(c,a,tz,result)
    return fresh(c,a,tz,parse_input(c,a,tz))

def parse_input(c,a,tz):
    text=clean(a['text'],4000)
    stamp=a['now'];datetime.strptime(stamp,'%Y-%m-%dT%H:%M')
    original=norm(text.split('\n')[0]);answers=text.split('\n')[1:]
    if re.search(r'\b(?:отмен[аи]|отменить|не записывай)\b',norm(text.split('\n')[-1])):return dict(cancel=True)
    matches=[]
    for m in meds(c):
        match=match_name(m,original)
        if match:matches.append((m,match))
    uncertain=False
    if not matches:
        for m in meds(c):
            match=sound_match(m,original,a.get('heardName'))
            if match:matches.append((m,match))
        uncertain=bool(matches)
    if len(matches)>1:return dict(manual='Распознано несколько препаратов. Отметьте каждый отдельно в плане.')
    if matches:
        m,match=matches[0]
        return medicine(c,a,tz,m,match,uncertain,original,[norm(x).strip(' .!,') for x in answers])
    if re.search(r'\b(?:укол\w*|внутривенн\w*|внутримышечн\w*|мазь|крем|таблет\w*|капсул\w*|лекарств\w*|препарат\w*|мг|пилюл\w*)\b',original):
        return dict(manual='Не нашёл препарат в этой фразе. Проверьте распознанное название или выберите препарат в справочнике.')
    result=r.parse(text,a.get('pic',''),stamp,a.get('prefs',{}),interactive=True)
    if isinstance(result,dict):return result
    if any(e['kind']=='Лекарство' for e in result):return dict(manual='Выберите препарат в справочнике. Дозировка по названию не определяется.')
    if any(not e['at'] for e in result):return question('Когда это было? Укажите день и время.')
    if any(e['kind']=='Вода' and e['value'] is None for e in result):
        names=[str(v['name'])+' · '+str(v['ml'])+' мл' for v in a.get('prefs',{}).get('vessels',[])[:20]]
        return question('Сколько воды вы выпили? Назовите выпитый объём в мл или уточните ёмкость. '+' / '.join(names)[:240])
    if any(e['kind']=='Заметка' for e in result) and not answers:return question('Что именно нужно записать? Можно уточнить или сказать «отмена».')
    return dict(events=result)
