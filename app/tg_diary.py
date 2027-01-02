"""Ordered inbox for the paired owner. Media and model calls never hold the bot lock."""
import base64, json, re, secrets, subprocess, threading, time, urllib.request
from contextlib import closing
from datetime import datetime
import journal
import members
import ritm as r
import speech,tg_doses,tg_split
import diary_questions as questions
import treatment as t

wake=threading.Event()
import observations,tg_history,tg_pills,tg_parts,tg_lookup,tg_package

HELP=('Сфотографируйте одну упаковку для добавления в справочник без отметки приёма. Для нескольких ракурсов отправьте альбом и /album.\n/drafts — неподтверждённые препараты (30 дней)\n/pills — открытые приёмы за сегодня и вчера\n/watch — мои наблюдения и команды для записи.\nОтправьте текст, голосовое до 3 минут или фото с подписью или без неё. '
      'К альбому до 10 фото пришлите следом голосовое или текст. /album — разобрать без пояснения. Пример: «Выпил 250 мл воды». '
      'На вопрос можно ответить голосом или текстом в течение 15 минут.\n'
      'Спросите голосом или текстом «Что я сегодня ел?» или «Сколько воды выпил?».\n'
      '/today — сводка за день\n/drinks — напитки и алкоголь\n/water — вода\n/food — еда\n/meds — лекарства\n'
      '/ask вопрос — спросить о дневнике\n'
      '/web — вход на сайт для участников\n'
      '/zone — изменить часовой пояс\n'
      '/cancel — сбросить уточнение\n/new — начать новую запись\n/help — подсказка. '
      'Для отмены записи нажмите кнопку под ответом.')

def init(c):
    c.executescript('''
    create table if not exists tg_inbox(
      session text,mid integer,payload text,source text,answer text,done integer default 0,
      primary key(session,mid));
    create table if not exists tg_question(session text primary key,expires real,body text);
    ''')

def clear(c):
    tg_doses.setup(c)
    tg_lookup.setup(c)
    c.execute('delete from tg_cards')
    c.execute('delete from tg_choices')
    c.execute('delete from tg_inbox')
    c.execute('delete from tg_question')

def enqueue(cfg,msg):
    chat=msg.get('chat',{})
    if not cfg.get('chat') or chat.get('type')!='private' or chat.get('id')!=cfg['chat'] or msg.get('from',{}).get('id')!=cfg['chat']:return
    if msg.get('date',0)<int(cfg['since']) or not msg.get('message_id'):return
    data={k:msg[k] for k in ('date','text','caption','voice','photo','document','media_group_id') if k in msg}
    if not any(k in data for k in ('text','voice','photo','document')):return
    with closing(members.database(cfg)) as c,c:
        c.execute('insert or ignore into tg_inbox(session,mid,payload) values(?,?,?)',
                  (cfg['session'],msg['message_id'],json.dumps(data)))
    wake.set()

def fetch(bot,cfg,media):
    limit=5_000_000
    t.require(media.get('file_size',0)<=limit,'Файл больше 5 МБ. Отправьте меньший файл.')
    info=bot.call(cfg,'getFile',file_id=media['file_id'])
    path=info['file_path']
    r.check(re.fullmatch(r'[a-zA-Z0-9_./-]+',path) and '..' not in path)
    with urllib.request.urlopen('https://api.telegram.org/file/bot'+cfg['token']+'/'+path,timeout=25) as f:
        data=f.read(limit+1)
    t.require(0<len(data)<=limit,'Не удалось загрузить файл до 5 МБ.')
    return data

def decode_voice(raw):
    t.require(raw.startswith(b'OggS'),'Отправьте голосовое сообщение Telegram.')
    pcm=subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','pipe','-f','ogg',
        '-i','pipe:0','-vn','-t','181','-ar','16000','-ac','1','-f','s16le','pipe:1'],
        input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20,check=True).stdout
    t.require(0<len(pcm)<=180*32000,'Запишите голосовое до 3 минут.')
    text=r.transcribe(pcm).decode().strip()
    t.require(text,'Не расслышал. Повторите голосом или напишите текст.')
    return text

def picture(bot,cfg,msg):
    if 'photo' in msg:
        choices=[v for v in msg['photo'] if max(v['width'],v['height'])<=1600]
        media=max(choices,key=lambda p:p['width']*p['height']) if choices else msg['photo'][0]
    else:media=msg['document']
    raw=fetch(bot,cfg,media)
    t.require(raw.startswith(b'\xff\xd8') and raw.endswith(b'\xff\xd9') and len(raw)<=4200000,
              'Отправьте изображение как обычное фото Telegram.')
    return 'data:image/jpeg;base64,'+base64.b64encode(raw).decode()

def med_label(i,m):
    return str(i+1)+' · '+m['name'][:50]+' · '+m['mg']+' мг · '+m['form']

def prepare(bot,cfg,c,msg):
    row=c.execute('select body from tg_question where session=? and expires>?',(cfg['session'],time.time())).fetchone()
    previous=json.loads(row[0]) if row else {}
    if msg.get('text','').strip()=='/retry':
        msg=previous.get('retry')
        previous=previous.get('context',{})
        if not msg:return dict(reply='Нет сообщения для повтора. Перешлите исходное сообщение.')
    elif 'retry' in previous:previous={}
    stage=['загрузить файл']
    try:return interpret(bot,cfg,c,msg,stage,previous)
    except t.Invalid:raise
    except Exception as err:
        tg_history.note(error=stage[0]+' · '+type(err).__name__)
        print('Telegram diary:',stage[0],type(err).__name__,flush=True)
        return dict(reply='Не удалось '+stage[0]+'. Ничего не записано. /retry — повторить в течение 15 минут. /cancel — отменить.',
                    pending=dict(retry=msg,context=previous,buttons=['/retry','/cancel']))

def interpret(bot,cfg,c,msg,stage,previous):
    text=(msg.get('text') or msg.get('caption') or '').strip()
    command=text.split(' ',1)[0].split('@')[0].lower()
    if command in ('/help','/start'):return dict(reply=HELP)
    if command in ('/cancel','/new') or text.lower() in ('отмена','отменить'):
        return dict(reply='Уточнение сброшено. Можно отправить новую запись.',clear=True)
    if msg.get('media_group_id') and ('photo' in msg or 'document' in msg):
        group=msg['media_group_id']
        same=previous.get('album')==group
        files=previous.get('files',[]) if same else []
        t.require(len(files)<10,'В альбоме может быть до 10 фото.')
        pending=dict(album=group,files=files+[msg],buttons=['/album','/cancel'])
        if previous.get('watch') and (same or previous.get('awaitEntry')):pending['watch']=previous['watch']
        return dict(pending=pending,reply='' if same else 'Получаю альбом. Пришлите описание голосом или текстом в течение 15 минут. /album — разобрать с подписью или без описания. /cancel — отменить.')
    if command=='/album' and not previous.get('album'):return dict(reply='Сначала отправьте фотографии одним альбомом.')
    if text.startswith('/') and command not in ('/album','/watch') and command not in questions.COMMANDS and command!='/ask':return dict(reply=HELP)
    photo='photo' in msg or 'document' in msg
    if 'voice' in msg:
        t.require(msg['voice'].get('duration',0)<=180,'Запишите голосовое до 3 минут.')
        audio=fetch(bot,cfg,msg['voice'])
        stage[0]='распознать голосовое сообщение'
        tg_history.note(audio=audio)
        text=decode_voice(audio)
        tg_history.note(transcript=text[:8000])
    if text.lower().strip(' .!') in ('отмена','отменить'):return dict(reply='Отменено.',clear=True)
    watch=previous.get('watch')
    instruction=observations.voice(c,text,previous,journal.zone(cfg.get('zone','UTC')),msg['date'])
    if photo and isinstance(instruction,dict) and instruction.get('pending',{}).get('awaitEntry'):
        return dict(reply=instruction['reply'],pending=dict(album='single',files=[{**msg,'caption':''}],
                    watch=instruction['pending']['watch'],buttons=['/album','/cancel']))
    if isinstance(instruction,dict):return instruction
    if instruction:
        watch,text=instruction
        if not previous.get('album'):previous={}
    plan={}
    if not photo and not command.startswith('/') and (not previous or previous.get('awaitEntry')) and not previous.get('album'):
        t.require(len(text)<=4000,'Слишком длинная запись.')
        stage[0]='разделить сообщение на события в Qwen'
        plan=tg_split.split(text)
    if previous:tg_history.note(continuation=True)
    if plan:tg_history.note(intent=plan.get('intent'))
    if not photo and (not watch or command=='/ask') and questions.route_question(text,plan.get('intent'),bool(previous)):
        if command=='/ask' and not text.partition(' ')[2].strip():return dict(reply=HELP)
        try:
            answer=questions.answer(c,text,msg['date'],journal.zone(cfg.get('zone','UTC')))
            if len(answer)>3450:answer=answer[:3400]+'\nОтвет сокращён. Уточните период или откройте Pulse.'
            return dict(reply=answer)
        except Exception:
            return dict(reply='Не удалось получить ответ. Записи не менялись. Попробуйте /today или уточните вопрос.')
    if plan.get('intent')=='unclear':
        return dict(reply='Уточните, что уже произошло. Ничего не записано.')
    if previous.get('album') and not photo:
        files=previous['files']
        z=cfg.get('zone','UTC')
        captions=[f['caption'] for f in files if f.get('caption')]
        if command!='/album':captions.append(text)
        stamp=datetime.fromtimestamp(files[0]['date'],journal.zone(z)).strftime('%Y-%m-%dT%H:%M')
        data=dict(text=' '.join(captions).strip() or 'Опиши альбом как одно наблюдение.',source=t.uid(),now=stamp,zone=z,
                  pic='',albumFiles=files,prefs=cfg.get('prefs',{}))
    elif previous and not photo and not previous.get('awaitEntry'):
        data=previous.copy()
        data['text']+='\n'+text.replace('\n',' ')
    else:
        z=cfg.get('zone','UTC')
        stamp=datetime.fromtimestamp(msg['date'],journal.zone(z)).strftime('%Y-%m-%dT%H:%M')
        pic=picture(bot,cfg,msg) if photo else ''
        data=dict(text=text.replace('\n',' ') or 'Запиши, что видно на фото. Если это еда, опиши блюдо.',
                  source=t.uid(),now=stamp,zone=z,pic=pic,prefs=cfg.get('prefs',{}))
    if watch:data['watch']=watch
    if 'voice' in msg:data['voice']=True
    t.require(len(data['text'])<=4000,'Слишком длинная запись. Разделите её на части.')
    tz=journal.zone(data['zone'])
    stage[0]='разобрать запись с помощью Qwen'
    remaining=data.pop('remaining',[])
    if (data.get('partial') or (plan.get('intent')=='log' and not plan.get('meds'))) and not (
            watch and observations.norm(text).strip(' .!') in ('есть','нет')):
        prepared,issues=tg_parts.prepare(c,data,tz)
        return tg_parts.queue(prepared,issues+remaining,data)
    split=tg_split.separate(c,data,tz,plan)
    if split and split.get('reply'):return split
    if split:tg_history.note(medicine=data['text'][:600],at=data['now'],zone=data['zone'])
    cards=[]
    if split and split.get('blocked'):
        prepared=dict(clear=True,reply='Препараты не отмечены. Уточните фактический приём отдельно.')
    else:
        if split:
            for phrase,name in plan.get('meds',[])[:10]:
                candidate=data if data.get('heardName') else dict(data,heardName=name,text=phrase,reported=phrase)
                card=tg_lookup.draft(c,cfg,candidate)
                if card:cards.append(card)
        if cards and len(cards)==len(plan['meds']):
            prepared=dict(clear=True)
        else:prepared=finish(bot,cfg,c,msg,stage,data,tz,text,watch)
        if cards:
            prepared['cards']=cards
            prompt='Пришлю карточку.' if all(x['status']=='manual' for x in cards) else 'Проверю название и форму через интернет-поиск.'
            prepared['reply']=(prepared.get('reply','')+'\n'+prompt+' Время сохранено. Черновики · /drafts').strip()
    if split and split.get('side'):
        prepared['side']=split['side']
        if prepared.get('reply'):
            prepared['reply']='По препаратам · '+prepared['reply']
    return tg_parts.queue(prepared,(split or {}).get('issues',[])+remaining,data)

def finish(bot,cfg,c,msg,stage,data,tz,text,watch):
    if watch and not data.get('albumFiles') and not data['pic'] and observations.norm(data['text']).strip(' .!') in ('есть','нет'):
        name=observations.name_of(c,watch)
        state=observations.norm(data['text']).strip(' .!')
        result=dict(events=[dict(kind='Симптом',title=name+' · '+state,symptom=name,state=state,
                    value=0 if state=='нет' else None,zone='',at=data['now'],end='',precision='точно')])
    elif data.get('albumFiles'):
        stage[0]='загрузить альбом'
        pictures=[picture(bot,cfg,f) for f in data['albumFiles']]
        if not watch:
            stage[0]='проверить фото упаковки'
            package=tg_package.prepare(c,cfg,data,pictures)
            if package:return package
        stage[0]='разобрать альбом с помощью Qwen'
        parsed=r.parse(data['text'],pictures,data['now'],data['prefs'],interactive=True)
        if isinstance(parsed,dict):result=parsed
        else:
            symptoms=[e for e in parsed if e['kind']=='Симптом']
            if len(symptoms)>1:
                if len({e['at'] for e in symptoms})>1 or len({e.get('state') for e in symptoms})>1:
                    return dict(reply='На снимках разные состояния или время. Уточните один симптом для всего альбома или отправьте /cancel.',pending=data)
                first=symptoms[0]
                first['title']=' · '.join(dict.fromkeys(e['title'] for e in symptoms))[:500]
                first['zone']=', '.join(dict.fromkeys(e['zone'] for e in symptoms if e['zone']))[:80]
                parsed=[first]+[e for e in parsed if e['kind']!='Симптом']
            (symptoms or parsed)[0]['photos']=pictures
            result=dict(events=parsed)
    elif data['pic']:
        if not watch:
            stage[0]='проверить фото упаковки'
            package=tg_package.prepare(c,cfg,data,[data['pic']])
            if package:return package
            stage[0]='разобрать запись с помощью Qwen'
        parsed=r.parse(data['text'],data['pic'],data['now'],data['prefs'],interactive=True)
        result=parsed if isinstance(parsed,dict) else dict(events=parsed)
    elif data.get('selectMed'):
        options=data['selectMed']
        answer=speech.norm(text).strip(' .!')
        answer={'один':'1','первый':'1','два':'2','второй':'2','три':'3','третий':'3'}.get(answer,answer)
        idx=next((i for i,x in enumerate(options) if answer in (speech.norm(x[0]),str(i+1))),None)
        if idx is None:
            data['buttons']=[x[0] for x in options]
            result=dict(question='Выберите номер препарата или отправьте /cancel.',choices=data['buttons'])
        else:
            label,ident=options[idx]
            med=next((m for m in speech.meds(c) if m['id']==ident),None)
            if not med or label!=med_label(idx,med):return dict(reply='Справочник изменился. Повторите запись.',clear=True)
            data.pop('selectMed')
            data['chosenMed']=ident
            initial=speech.norm(data['text'].split('\n')[0]).strip(' .!')
            initial,_=speech.parse_when(initial,data['now'],tz)
            drink=re.search(r'\bзапил[аи]?\s+.*\bвод(?:ы|у|ой|ою|а)\b.*$',initial)
            if drink:
                prefix=initial[:drink.start()].rstrip(' ,.')
                prefix=re.sub(r'\s+и$','',prefix)
                qty=re.fullmatch(r'(?:я )?(?:(?:принял[а]?|выпил[а]?) )?(?:[а-я-]+ )?((?:одну|1|две|2|половину|0[,.]5) (?:таблетк[уи]|капсул[уы]))(?: [а-я-]+)?(?: (?:принял[а]?|выпил[а]?))?',prefix)
                if not qty or re.search(r'\b(?:не|нет|забыл|потом|нужно|завтра|или|буду|надо)\b|\?',initial):
                    return dict(reply='Повторите название, количество и объём воды одной фразой. Ничего не записано.',clear=True)
                data['explicitUnit']=' '+qty[1]+' '+drink[0]
            unit=re.fullmatch(r'(?:я )?(?:принял[а]?|выпил[а]?) (?:одну|1) (таблетку|капсулу) [а-я-]+',initial)
            if unit and med['form']==unit[1][:-1]+'а':
                data['explicitUnit']=' одну '+unit[1]
            data['text']=med['name']
            result=speech.selected(c,data,tz)
    elif data.get('chosenMed'):result=speech.selected(c,data,tz)
    else:
        offer=tg_doses.propose(c,data,tz)
        if offer:return offer
        result=speech.route(c,data,tz)
        if result.get('manual','').startswith(('Не нашёл препарат','Выберите препарат в справочнике')):
            options=[[med_label(i,m),m['id']] for i,m in enumerate(m for m in speech.meds(c) if m['form'] not in speech.SPECIAL)]
            if options and len(options)<=30:
                original=speech.norm(data['text'].split('\n')[0])
                _,stamp=speech.parse_when(original,data['now'],tz)
                if not stamp:return dict(reply='Не удалось определить время. Уточните время и препарат одной фразой.',clear=True)
                data['now']=stamp
                data['selectMed']=options
                result=dict(question='Какой препарат вы уже приняли? Выберите кнопку или номер. Затем уточним количество и время. Если приёма не было — /cancel.\n'+'\n'.join(x[0] for x in options)[:2200],choices=[x[0] for x in options])
    if 'voice' in msg:
        for key in ('manual','question'):
            if result.get(key):result[key]='Я услышал «'+text[:350]+'».\n'+result[key]
    if result.get('cancel'):return dict(reply='Отменено.',clear=True)
    if result.get('manual'):return dict(reply=result['manual'],clear=True)
    if result.get('events'):
        events=result['events']
        if any(e['kind']=='Лекарство' for e in events):
            return dict(reply='Для препаратов откройте план лечения в Pulse. По фото приём не отмечаю.',clear=True)
        if any(not e['at'] for e in events):result=dict(question='Когда это было?')
        elif any(e['kind']=='Вода' and e['value'] is None for e in events):result=dict(question='Сколько воды вы выпили?')
    if result.get('question'):
        if not data['pic'] and data['text'].count('\n')>=12:
            return dict(reply='Не удалось уточнить запись. Отправьте её заново одной фразой.',clear=True)
        data['buttons']=result.get('choices',[])
        return dict(reply=result['question']+'\nОтветьте текстом или голосом. /cancel — отменить.',pending=data)
    return dict(data=data,result=result,clear=True)

def save(c,session,mid,prepared):
    if prepared.get('clear'):c.execute('delete from tg_question where session=?',(session,))
    if 'pending' in prepared:
        c.execute('insert or replace into tg_question values(?,?,?)',(session,time.time()+900,json.dumps(prepared['pending'],ensure_ascii=False)))
    for card in prepared.get('cards',[]):tg_lookup.save(c,session,card)
    receipt=''
    extraSource=None
    if prepared.get('side'):
        side=prepared['side']
        if 'data' in side:
            extra=side['data']
            extra.update(mode='голос + LLM' if extra.get('voice') else 'LLM',events=side['result']['events'])
            r.save_events(c,extra,journal.zone(extra['zone']))
            extraSource=extra['source']
            receipt='✅ '+' · '.join(e['title']+(' · '+str(e['value'])+' мл' if e['kind'] in ('Вода','Напиток','Алкоголь') and e['value'] else '') for e in extra['events'])[:600]
            if side['result'].get('notice'):receipt+='\n'+side['result']['notice'][:250]
        else:receipt=side['warning']
    if 'offer' in prepared:
        tg_doses.setup(c)
        o=prepared['offer']
        if receipt:o.update(receipt=receipt,extraSource=extraSource)
        c.execute('insert into tg_choices values(?,?,?,?,?)',(o['code'],session,mid,time.time()+900,json.dumps(o)))
    source=None
    answer=prepared.get('reply')
    if 'watchOp' in prepared:
        info=observations.perform(c,prepared['watchOp'])
        answer=('Привязано · '+prepared['label'] if 'label' in prepared else 'Создано наблюдение')+' · '+info['name']
    if 'data' in prepared:
        data=prepared['data'];result=prepared['result'];source=data['source']
        tz=journal.zone(data['zone'])
        if 'dose' in result:
            dose=result['dose']
            title=t.record(c,dose,tz)['title']
            lines=[dose['at'].replace('T',' ')+' · '+part for part in title.split('\n')]
        else:
            data.update(mode='голос + LLM' if data.get('voice') else 'LLM',events=result['events'])
            r.save_events(c,data,tz)
            lines=[]
            for e in data['events']:
                value=e['value']
                unit={'Вода':' мл','Напиток':' мл','Алкоголь':' мл','Симптом':'/10','Самочувствие':'/5','Пробуждение':'/5'}.get(e['kind'],'')
                amount='' if value is None else ' · '+('≈ ' if e.get('estimated') else '')+str(value)+unit
                lines.append(e['at'].replace('T',' ')+(' → '+e['end'].replace('T',' ') if e['end'] else '')+
                             ' · '+e['kind']+' · '+e['title']+amount)
        answer='✅ Записано · '+str(len(lines))+' · '+data['zone']+'\n'+'\n'.join(lines)
        if data.get('watch'):
            name=observations.attach_source(c,data['watch'],source) if 'dose' in result else observations.name_of(c,data['watch'])
            answer='Наблюдение «'+name+'»\n'+answer
        if result.get('notice'):answer+='\n'+result['notice']
    if 'data' in prepared and prepared.get('followup'):
        answer=answer[:2400]+'\n'+prepared['followup']
    if receipt:answer=receipt+'\n'+answer
    if extraSource:
        if source:
            c.execute('update events set source=? where source=?',(source,extraSource))
            c.execute('delete from sources where id=?',(extraSource,))
        else:source=extraSource
    c.execute('update tg_inbox set source=?,answer=?,payload=null where session=? and mid=?',(source,answer[:3500],session,mid))

def undo(c,session,source):
    c.execute('begin immediate')
    row=c.execute('select mid from tg_inbox where source=? and session=?',(source,session)).fetchone()
    if not row:return 'Запись уже отменена или недоступна'
    t.require(not c.execute('select 1 from events where source=? and edited is not null',(source,)).fetchone(),
              'Запись изменена. Проверьте её в Pulse.')
    c.execute('delete from events where source=?',(source,))
    c.execute('delete from sources where id=?',(source,))
    c.execute('update tg_inbox set source=null,done=1,answer=null where session=? and mid=?',(session,row[0]))
    return 'Запись отменена'

def process(bot,cfg):
    session=cfg['session']
    with closing(members.database(cfg)) as c:
        row=c.execute('select mid,payload,answer,source from tg_inbox where session=? and done=0 order by mid limit 1',(session,)).fetchone()
        if not row:return False
        with tg_history.capture(cfg,row[0],row[1]):
            return process_row(bot,cfg,c,row)

def process_row(bot,cfg,c,row):
    session=cfg['session']
    mid,payload,reply,source=row
    if reply is None:
        try:prepared=prepare(bot,cfg,c,json.loads(payload))
        except t.Invalid as err:prepared=dict(reply=str(err))
        except Exception as exc:
            tg_history.note(error='Разбор · '+type(exc).__name__)
            prepared=dict(reply='Не удалось разобрать сообщение. Ничего не записано. Попробуйте ещё раз.')
        result=prepared.get('result',{})
        status=('Выбор приёма' if prepared.get('offer') else 'Ожидается ответ' if prepared.get('pending')
                else 'Приём' if result.get('dose') else 'События' if result.get('events')
                else 'Наблюдение' if prepared.get('watchOp') else 'Ответ без записи')
        tg_history.note(decision=status)
        with bot.lock:
            if not members.active(bot.load(),cfg):return False
            try:
                with c:
                    c.execute('begin immediate')
                    save(c,session,mid,prepared)
            except t.Invalid as err:
                tg_history.note(error='Сохранение · '+str(err))
                with c:save(c,session,mid,dict(reply=str(err),clear=True))
            except Exception as exc:
                tg_history.note(error='Сохранение · '+type(exc).__name__)
                with c:save(c,session,mid,dict(reply='Не удалось сохранить. Проверьте ленту и план лечения.'))
            reply,source=c.execute('select answer,source from tg_inbox where session=? and mid=?',(session,mid)).fetchone()
            if source or 'watchOp' in prepared:bot.changed(cfg)
    saved=[json.loads(b)['kind'] for b, in c.execute('select body from events where source=?',(source,))] if source else []
    tg_history.note(reply=reply,saved=saved,source=source)
    if reply=='':
        with c:c.execute('update tg_inbox set done=1,answer=null where session=? and mid=?',(session,mid))
        return True
    extra={}
    if source:extra=dict(reply_markup=dict(inline_keyboard=[[dict(text='Отменить запись',callback_data='undo:'+source)]]))
    if reply:
        with c:tg_doses.setup(c)
        offered=c.execute('select body from tg_choices where session=? and mid=?',(session,mid)).fetchone()
        if offered:extra=dict(reply_markup=tg_doses.markup(json.loads(offered[0])))
        pending=c.execute('select body from tg_question where session=? and expires>?',(session,time.time())).fetchone()
        if pending and not offered and not source:
            buttons=json.loads(pending[0]).get('buttons',[])
            if buttons:
                extra=dict(reply_markup=dict(keyboard=[[dict(text=x) for x in buttons[i:i+3]] for i in range(0,len(buttons),3)],
                                            resize_keyboard=True,one_time_keyboard=True))
    if not members.active(bot.load(),cfg):return False
    if reply==HELP:
        extra=dict(reply_markup=dict(keyboard=[[dict(text=tg_pills.OPEN['text'])]],resize_keyboard=True,is_persistent=True))
    markup=extra.get('reply_markup',{})
    if source and not offered:markup['inline_keyboard'].append([tg_pills.OPEN])
    tg_history.note(buttons=[b['text'] for row in markup.get('inline_keyboard',markup.get('keyboard',[])) for b in row],delivered=False)
    bot.call(cfg,'sendMessage',chat_id=cfg['chat'],text=reply,
             reply_parameters=dict(message_id=mid,allow_sending_without_reply=True),**extra)
    tg_history.note(delivered=True)
    with c:c.execute('update tg_inbox set done=1,answer=null where session=? and mid=?',(session,mid))
    return True

def worker():
    import telegram_bot as bot
    while True:
        work=False
        try:
            wake.clear()
            try:tg_history.cleanup()
            except Exception:pass
            for cfg in members.profiles(bot.load()):
                try:
                    if process(bot,cfg):work=True
                    with closing(members.database(cfg)) as c,c:
                        if c.execute('select 1 from tg_question where expires<=?',(time.time(),)).fetchone():
                            c.execute('delete from tg_question where expires<=?',(time.time(),))
                except Exception:continue
        except Exception:pass
        if not work:wake.wait(30)
