"""Simulated Telegram transport, real SQLite and treatment operations."""
from unittest.mock import patch
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import telegram_bot as bot
import treatment as t
import ritm as r
import journal

def check(temp,guest_browser):
    import trial
    log=[]
    def api(cfg,method,**payload):
        log.append((method,payload))
        if method=='getMe':return dict(username='pulse_demo_bot')
        if method=='getWebhookInfo':return dict(url='')
        return dict(message_id=len(log))
    now=datetime(2026,1,1,12,tzinfo=timezone.utc)
    import tg_split
    real_split=tg_split.split
    with patch.object(tg_split,'split',return_value={}),patch.object(trial,'file',Path(temp)/'trial.url'),patch.object(r,'call',side_effect=AssertionError("unexpected network")),patch.object(bot,'path',Path(temp)/'test-bot.json'),patch.object(bot,'call',api),patch.object(bot.time,'time',side_effect=lambda:now.timestamp()),patch.object(t,'now',lambda z:now.astimezone(z).strftime('%Y-%m-%dT%H:%M')):
        bot.init()
        info=bot.settings(dict(op='setup',token='123456:'+'x'*35))
        assert not info['connected'] and 'token' not in info
        cfg=bot.load()
        msg=dict(chat=dict(type='private',id=43),text='/start '+info['link'])
        msg['from']=dict(id=43,first_name='Test')
        bot.handle(cfg,dict(message=msg))
        assert not cfg.get('chat')
        bot.settings(dict(op='approve',id=43))
        cfg=bot.load()
        with closing(r.db()) as c,c:
            for i in range(4):
                mid=t.inventory(c,dict(name='Test bot '+str(i),alias='',form='таблетка',ingredient='Test',mg='10'))['id']
                t.course(c,dict(med=mid,start='2026-01-01',finish='2026-01-01',times=[dict(time='12:00',qty='1')],important=False),journal.zone('UTC'))
            c.commit()
            bot.sync(cfg);bot.sync(cfg)
            sent=t.rows(c,'select * from tg_sent')
            assert len(sent)==4 and sum(method=='sendMessage' for method,_ in log)==5
            def press(i,key,user=43):
                q=dict(data=sent[i]['code']+':'+key,message=dict(chat=msg['chat'],message_id=sent[i]['msg']))
                q['from']=dict(id=user)
                return bot.action(cfg,q)
            assert press(0,'take',99)=='Нет доступа'
            assert 'записан' in press(0,'take')
            assert 'Принято' in press(0,'take')
            assert 'пропуск' in press(1,'skip').lower()
            now=now.replace(minute=10)
            press(2,'delay')
            menu=str(log[-1][1]['reply_markup'])
            assert 'План +30 → 12:30' in menu and 'Сейчас +30 → 12:40' in menu
            assert '12:30' in press(2,'p30_12:30')
            assert 'Перенесено' in press(2,'take')
            t.perform(c,dict(op='skip',id=sent[3]['slot']),journal.zone('UTC'))
            c.commit()
            assert 'Пропущено' in press(3,'take')
            assert bot.get_slot(c,sent[0]['slot'])['event']
            assert bot.get_slot(c,sent[1]['slot'])['skipped']
            assert bot.get_slot(c,sent[2]['slot'])['at']=='12:30'
            bot.sync(cfg)
            assert sum(method=='editMessageText' for method,_ in log)==4
            assert not t.rows(c,'select * from tg_sent')
            now=now.replace(minute=30)
            bot.sync(cfg)
            assert len(t.rows(c,'select * from tg_sent'))==1
        import tg_diary as diary
        bot.settings(dict(op='preferences',zone='Europe/Moscow',prefs=dict(glass=320)))
        cfg=bot.load()
        def send(mid,**payload):
            user=payload.pop('user',43)
            msg=dict(chat=dict(type='private',id=user),date=int(now.timestamp()),message_id=mid,**payload)
            msg['from']=dict(id=user)
            bot.handle(cfg,dict(message=msg))
            return diary.process(bot,cfg)
        import weekly
        assert weekly.next_date(datetime(2026,1,5,8,59))=='2026-01-05'
        assert weekly.next_date(datetime(2026,1,5,9))=='2026-01-12'
        with patch.object(weekly,'next_date',return_value='2026-01-05'):
            assert bot.settings(dict(op='weekly',enabled=True))['weekly']=='2026-01-05'
        stamp=datetime(2026,1,5,9,tzinfo=journal.zone(bot.load()['zone'])).timestamp()
        assert not weekly.due(dict(bot.load(),member='guest'),stamp)
        n=len(log)
        weekly.tick(bot,stamp-1)
        assert len(log)==n
        with patch.object(bot,'call',side_effect=bot.Failed('offline')):
            try:weekly.tick(bot,stamp)
            except bot.Failed:pass
            else:raise AssertionError()
        assert bot.load()['weekly']=='2026-01-05'
        weekly.tick(bot,stamp+86400)
        weekly.tick(bot,stamp+86410)
        assert len(log)==n+1 and log[-1][1]['chat_id']==43 and log[-1][1]['protect_content']
        assert 'мало данных' in log[-1][1]['text'] and bot.load()['weekly']=='2026-01-12'
        assert not bot.settings(dict(op='weekly',enabled=False))['weekly']
        print('Weekly owner report OK')
        assert not send(100,text='Выпил стакан воды',user=77)
        assert send(101,text='Выпил стакан воды')
        reply=log[-1][1]
        assert '320 мл' in reply['text'] and '15:30' in reply['text'],reply
        assert not send(101,text='Выпил стакан воды')
        undo=reply['reply_markup']['inline_keyboard'][0][0]['callback_data']
        q=dict(data=undo,message=dict(chat=msg['chat'],message_id=201))
        q['from']=dict(id=43)
        assert bot.action(cfg,q)=='Запись отменена'
        assert 'недоступна' in bot.action(cfg,q)
        def mock_parse(text,pic,stamp,prefs,interactive):
            assert interactive
            if pic:
                return [dict(kind='Еда',title='По фото, предположительно · завтрак',at=stamp,end='',precision='точно',value=None,zone='')]
            if '\n' not in text:return dict(question='Где болит?')
            return [dict(kind='Симптом',title='Боль',at=stamp,end='',precision='точно',value=3,zone='Спина')]
        with patch.object(diary.tg_package,'scan',return_value=dict(kind='other')),patch.object(r,'parse',mock_parse),patch.object(diary,'fetch',return_value=b'\xff\xd8test\xff\xd9'):
            assert send(102,text='Болит')
            assert 'Где болит?' in log[-1][1]['text']
            now=now.replace(minute=35)
            with patch.object(diary,'decode_voice',return_value='Спина'):
                assert send(103,voice=dict(file_id='fake',duration=2))
                assert '15:30' in log[-1][1]['text']
            assert send(104,photo=[dict(file_id='fake',width=500,height=500)],caption='Завтрак')
            assert 'завтрак' in log[-1][1]['text']
            assert send(105,text='Болит')
            assert send(106,text='/cancel')
            with closing(r.db()) as c:
                assert not c.execute('select * from tg_question').fetchone()
                assert c.execute("select length(photo) from sources where text='Завтрак'").fetchone()[0]>0
                assert not c.execute('select 1 from tg_inbox where done=0').fetchone()
        assert send(107,text='/help') and '/cancel' in log[-1][1]['text']
        import tg_history
        history=bot.settings(dict(op='history'))['items']
        audio_entry=next(item for item in history if item['mid']==103)
        assert audio_entry['transcript']=='Спина' and audio_entry['saved']==['Симптом']
        assert audio_entry['audio'] and audio_entry['delivered']
        assert tg_history.read(cfg,dict(audio=audio_entry['id']))['audio']
        assert not tg_history.read(dict(cfg,session='different'),dict(audio=audio_entry['id']))['audio']
        assert not tg_history.read(dict(cfg,member='guest'),{})['items']
        assert not any('file_id' in str(item) or cfg['token'] in str(item) for item in history)
        import time as clock
        with patch.object(clock,'time',return_value=clock.time()+tg_history.WEEK+1):
            tg_history.cleanup()
            assert not tg_history.read(cfg,{})['items']
        print('Telegram diary OK')

        import json
        with closing(r.db()) as c:
            def snapshot():
                return tuple(c.execute('select count(*) from '+name).fetchone()[0] for name in ('sources','events','doses','slots'))
            baseline=snapshot()
            assert send(108,text='Что я сегодня ел?')
            assert 'завтрак' in log[-1][1]['text'] and 'reply_markup' not in log[-1][1]
            assert send(109,text='Какие препараты я уже принял и какие ещё осталось принять')
            summary=log[-1][1]['text']
            assert 'Отмечено' in summary and 'без отметки' in summary and 'Пропущено' in summary and '15:30' in summary,summary
            with patch.object(diary,'fetch',return_value=b'fake'),patch.object(diary,'decode_voice',return_value='Сколько воды сегодня выпил'):
                assert send(110,voice=dict(file_id='fake',duration=2))
                assert 'Вода' in log[-1][1]['text'] and 'reply_markup' not in log[-1][1]
            with patch.object(r,'call',return_value=json.dumps(dict(choices=[dict(message=dict(content='Ответ по дневнику'))])).encode()) as model:
                assert send(111,text='Как я себя чувствовал за последние 7 дней?')
                assert 'Ответ по дневнику' in log[-1][1]['text']
                prompt=model.call_args.args[1]['messages'][1]['content']
                assert 'Спина' in prompt and 'base64' not in prompt
            with patch.object(r,'call',side_effect=TimeoutError()):
                assert send(112,text='/ask Как менялся сон?')
                assert 'Записи не менялись' in log[-1][1]['text']
            trace=tg_history.read(cfg,{})['items']
            assert trace[0]['modelError'].endswith('TimeoutError')
            assert trace[1]['calls'][0]['content']=='Ответ по дневнику'
            assert not tg_history.read(cfg,dict(clear=True))['items']
            assert send(113,text='/today')
            assert 'Еда' in log[-1][1]['text'] and 'Вода' in log[-1][1]['text']
            assert snapshot()==baseline
            assert send(114,text='Выпил стакан воды')
            assert send(115,text='/water')
            assert '320 мл' in log[-1][1]['text'],log[-1][1]['text']
        example='После тренировки ноет плечо, там где обычно тянет когда поднимаю руку.'
        with patch.object(tg_split,'split',return_value=dict(intent='log')),patch.object(r,'parse',return_value=[
                dict(kind='Симптом',title='Тянет плечо',at='2026-01-01T15:00',end='',precision='точно',value=None,zone='Плечо')]),patch.object(diary.questions,'answer') as answer:
            with closing(r.db()) as sample:prepared=diary.interpret(bot,cfg,sample,dict(text=example,date=int(now.timestamp())),[''],{})
            assert prepared['result']['events'][0]['kind']=='Симптом'
            answer.assert_not_called()
        assert diary.questions.route_question('Когда я ел?', 'log')
        assert diary.questions.route_question('Сколько воды сегодня выпил', 'log')
        assert diary.questions.route_question('Прошлый месяц', 'question')
        assert not diary.questions.route_question('Когда встал, всё прошло', 'log')
        import diary_rag as rag
        with closing(r.db()) as sample,patch.object(rag,'encode',side_effect=lambda xs:[rag.vector.pack(1,*([0]*383)) for x in xs]):
            assert rag.sync(sample)>0 and rag.sync(sample)==0
            k=sample.execute('select event from rag_vectors limit 1').fetchone()[0]
            sample.execute('update events set body=body where id=?',(k,))
            assert not sample.execute('select 1 from rag_vectors where event=?',(k,)).fetchone()
            sample.rollback()
            sample.execute('delete from events where id=?',(k,))
            assert not sample.execute('select 1 from rag_vectors where event=?',(k,)).fetchone()
            sample.rollback()
            items=rag.entries(sample,journal.zone('UTC'))
            with patch.object(r,'chat',return_value=json.dumps(dict(choices=[dict(message=dict(content='{"ids":[0,999999]}'))]))):
                assert rag.retrieve(sample,items,'поиск')==([0],True)
            assert 'rank' in rag.context(items,[0],limit=500)[0]
        dated='05.03.2025 лёг в 01:15, встал в 08:15'
        def classifier(parts):
            return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(intent='log',parts=parts))))]))
        with patch.object(r,'chat',return_value=classifier([dict(kind='other',text='лёг в 01:15'),dict(kind='other',text='встал в 08:15')])):
            assert real_split(dated)['other']==[dated]
        with patch.object(r,'chat',return_value=classifier([dict(kind='med',name='выдуманный',text='принял выдуманный')])):
            try:real_split(dated)
            except ValueError:pass
            else:raise AssertionError('unverified medicine')
        print('Read-only diary questions OK')
        assert not diary.questions.is_question('В 8:00 это было, прошло когда встал',True)
        assert not diary.questions.is_question('Запиши, когда я встал, болела голова')
        assert diary.questions.is_question('Когда я ел?',True)
        assert diary.questions.is_question('Сколько воды сегодня выпил',True)
        with patch.object(r,'parse',mock_parse):
            assert send(516,text='Болит')
            assert send(517,text='В 08:00, когда встал, прошло')
            assert 'Записано' in log[-1][1]['text']
        def mock_images(text,pics,stamp,prefs,interactive):
            assert len(pics)==2 and pics[0]!=pics[1] and 'плечо' in text
            return [dict(kind='Симптом',title='Покраснение',zone=zone,at=stamp,end='',precision='точно',value=None) for zone in ['Плечо','Спина']]
        with patch.object(diary,'fetch',side_effect=lambda bot,cfg,m:b'\xff\xd8\xff'+m['file_id'].encode()+b'\xff\xd9'),patch.object(diary,'decode_voice',return_value='Наблюдение Тестовая серия, плечо и спина'),patch.object(r,'parse',mock_images):
            assert send(5100,text='Создай наблюдение Тестовая серия')
            assert 'Создано' in log[-1][1]['text'],log[-1]
            assert send(518,media_group_id='demo',photo=[dict(file_id='a',width=500,height=500)])
            assert '/album' in log[-1][1]['text']
            before=len(log)
            assert send(519,media_group_id='demo',photo=[dict(file_id='b',width=500,height=500)])
            assert len(log)==before
            assert send(520,voice=dict(file_id='v',duration=5))
            assert 'Записано · 1' in log[-1][1]['text'],log[-1]
            with closing(r.db()) as c:
                assert c.execute('select count(*) from event_images i join events e on e.id=i.event join tg_inbox t on t.source=e.source where t.mid=520').fetchone()[0]==2
                import observations
                assert len(observations.catalog(c)[0]['links'])==1
            assert send(5101,text='Наблюдение Тестовая серия, нет')
            assert 'Записано' in log[-1][1]['text'],log[-1]
            assert send(5102,text='Привяжи последнюю запись к наблюдению Тестовая серия')
            assert 'уже привязана' in log[-1][1]['text'],log[-1]
            assert send(5103,text='Создай наблюдение Второе')
            assert send(5110,text='Наблюдение Второе, привяжи запись за сегодня')
            assert 'Совпадений' in log[-1][1]['text'],log[-1]
            assert send(5104,text='Наблюдение Второе, привяжи запись за сегодня, Тестовая серия')
            assert 'Привязано' in log[-1][1]['text'],log[-1]
        print('Album and voice OK')

        import members
        def private(uid,text,mid=1):
            return {'message':{'chat':{'type':'private','id':uid},'from':{'id':uid},'message_id':mid,'date':int(now.timestamp()),'text':text}}
        def start_guest(uid):
            invite=bot.settings(dict(op='invite'))['invitation']
            assert len(invite)<64
            bot.handle(cfg,private(uid,'/start '+invite))
            join=log[-1][1]['reply_markup']['inline_keyboard'][0][1]['callback_data']
            assert len(join.encode())<=64
            def click(user):
                query={'id':'demo','data':join,'message':private(user,'')['message'],'from':{'id':user}}
                bot.handle(cfg,dict(callback_query=query))
            click(uid+100)
            assert members.find(cfg,uid+100) is None
            click(uid)
            assert members.find(cfg,uid)['zone']=='Europe/Moscow'
            bot.handle(cfg,private(uid+200,'/start '+invite))
            assert not members.find(cfg,uid+200) and 'reply_markup' not in log[-1][1]
            return members.find(cfg,uid)
        bot.handle(cfg,private(95,'/start'))
        assert members.find(cfg,95) is None
        expired=bot.settings(dict(op='invite'))['invitation']
        with patch.object(bot.time,'time',return_value=now.timestamp()+86401):
            assert not members.claim(cfg,90,expired)
        unused=bot.settings(dict(op='invite'))['invitation']
        bot.settings(dict(op='revoke-invites'))
        assert not members.claim(cfg,88,unused)
        alice=start_guest(50)
        bob=start_guest(51)
        assert len(members.profiles(cfg))==3
        def guest(profile,text,mid):
            bot.handle(cfg,private(profile['chat'],text,mid))
            assert diary.process(bot,profile)
            assert log[-1][1]['chat_id']==profile['chat']
            return log[-1][1]
        recorded=guest(alice,'Выпил 680 мл воды',2)
        key=recorded['reply_markup']['inline_keyboard'][0][0]['callback_data']
        guest(bob,'Выпил 155 мл воды',2)
        assert '680 мл' in guest(alice,'/water',3)['text']
        assert '155 мл' in guest(bob,'/water',3)['text']
        assert send(116,text='/water') and '320 мл' in log[-1][1]['text']
        bot.handle(cfg,{'callback_query':{'id':'other','data':key,'message':private(51,'')['message'],'from':{'id':51}}})
        assert '680 мл' in guest(alice,'/water',4)['text']
        assert 'Test bot' not in guest(alice,'/meds',5)['text']
        bot.handle(cfg,private(50,'/zone Asia/Almaty',6))
        assert members.find(cfg,50)['zone']=='Asia/Almaty'
        assert members.find(cfg,51)['zone']=='Europe/Moscow'
        assert bot.settings(dict(op='status'))['members']==2
        print('Private invitation and isolation OK')

        import re
        import accounts
        with patch.object(bot.time,'time',side_effect=None,return_value=datetime.now(timezone.utc).timestamp()):
            web=guest_browser()
            other=guest_browser()
            bot.handle(cfg,private(50,'/web',7))
            pin=re.search(r'\b[0-9]{8}\b',log[-1][1]['text'])[0]
            web('web-login',dict(code=pin),204)
            other('web-login',dict(code=pin),403)
            assert web('auth-info')['guest']
            assert [x['value'] for x in web('feed')]==[680]
            web('pair',{},403)
            web('register',{},403)
            web('telegram',dict(op='invite'),400)
            web('telegram',dict(op='disconnect'),400)
            bot.handle(cfg,private(51,'/start web',8))
            other('web-login',dict(code=re.search(r'\b[0-9]{8}\b',log[-1][1]['text'])[0]),204)
            assert [x['value'] for x in other('feed')]==[155]
            event=dict(kind='Вода',title='Вода',at='2026-01-01T10:00',end='',precision='точно',value=100,zone='')
            photo=t.uid()
            web('save',dict(source=photo,mode='ручной',text='test',pic='data:image/jpeg;base64,/9j/2Q==',now=event['at'],events=[event]))
            assert web('photo/'+photo)==b'\xff\xd8\xff\xd9'
            other('photo/'+photo,status=404)
            angle='data:image/jpeg;base64,/9j/2Q=='
            symptom=dict(event,kind='Симптом',zone='Живот',symptom='вздутие',title='Вздутия нет',state='нет',value=0)
            src=t.uid()
            web('save',dict(source=src,mode='ручной',text='test',now=event['at'],events=[
                dict(symptom,photos=[angle]*2),dict(event,kind='Стул',title='Обычный',value=None,state='есть')]))
            batch=[x for x in web('feed') if x['source']==src]
            a,b=sorted(batch,key=lambda x:len(x['photos']),reverse=True)
            assert not b['photos'] and a['state']=='нет' and a['value']==0
            x,y=a['photos']
            assert x!=y and web(x[1:])==b'\xff\xd8\xff\xd9'
            other(x[1:],status=404)
            key=web('observations',dict(op='create',name='Пример'))['id']
            cmd=dict(op='link',id=key,entries=[dict(event=a['id'],photos=[x])])
            other('observations',cmd,400)
            web('observations',cmd)
            web('observations',dict(op='link',id=key,entries=[dict(event=b['id'],photos=[x])]),400)
            assert web('observations',dict(op='list'))['items'][0]['links']=={a['id']:[x]}
            review=dict(op='review',id=key)
            other('observations',review,400)
            assert web('observations',review)['total']==0
            earlier=t.uid()
            web('save',dict(source=earlier,mode='ручной',text='test',now=event['at'],watch=key,events=[
                dict(symptom,at='2025-12-30T12:15',photos=[angle]),
                dict(symptom,zone='Спина',photos=[angle])]))
            import photo_review
            def vision(endpoint,payload,timeout):
                content=payload['messages'][1]['content']
                assert len([p for p in content if p['type']=='image_url'])==2
                return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(
                    reason='ok',red='less',area='same',spots='unknown',texture='unknown'))))]))
            with patch.object(r,'call',side_effect=vision) as model:
                with closing(members.database(alice)) as c:result=photo_review.review(c,key,journal.zone('UTC'))
                assert result['done'] and result['ignored']==1 and result['total']==1,result
                assert result['rows'][0]['changes']['Краснота']=='less' and not result['stats']['tests']
                assert web('observations',review)==result and model.call_count==1
            web('treatment',dict(op='undo',source=earlier))
            assert not web('observations',review)['rows']
            web('edit',dict(id=a['id'],event=dict(symptom,photos=[x]*2)),400)
            web('edit',dict(id=a['id'],event=dict(symptom,photos=[angle]*11)),400)
            web('edit',dict(id=a['id'],event=dict(symptom,photos=[x,angle])))
            web(y[1:],status=404)
            assert web(x[1:])==b'\xff\xd8\xff\xd9'
            web('treatment',dict(op='undo',source=src))
            web(x[1:],status=404)
            assert len(web('feed'))==2 and len(other('feed'))==1
            web('daily',dict(date='2026-01-01',fried=1))
            webmed=web('treatment',dict(op='med',name='Web fixture',alias='',form='таблетка',ingredient='Макет',mg='10'))
            board=dict(op='board',day='2026-01-01')
            assert len(web('treatment',board)['meds'])==1 and not other('treatment',board)['meds']
            web('treatment',dict(op='course',med=webmed['id'],start='2026-01-01',finish='2026-01-01',
                                 times=[dict(time='12:35',qty='1')],important=False))
            with patch.object(bot.time,'time',return_value=now.timestamp()):
                bot.sync(alice)
                payload=log[-1][1]
                assert payload['chat_id']==50 and 'Web fixture' in payload['text']
                button=payload['reply_markup']['inline_keyboard'][0][0]['callback_data']
                callback=dict(data=button,message=dict(chat=dict(type='private',id=50),message_id=len(log)))
                callback['from']=dict(id=50)
                assert 'записан' in bot.action(alice,callback)
            assert web('treatment',board)['slots'][0]['event']
            assert not other('treatment',board)['slots']
            assert web('telegram',dict(op='preferences',zone='Asia/Almaty',prefs=dict(glass=275)))['guest']
            assert members.find(cfg,50)['prefs']['glass']==275
            assert not members.find(cfg,51)['prefs']
            web('revoke',{})
            web('logout',b'',204)
            web('feed',status=401)
            assert len(other('feed'))==1
        assert '780 мл' in guest(alice,'/water',9)['text']
        with closing(members.database(bob)) as c,c:
            demo=t.inventory(c,dict(name='Демотрин',form='таблетка',ingredient='Макет',alias='',mg='100'))['id']
            t.course(c,dict(med=demo,start='2026-01-01',finish='2026-01-01',important=False,
                            times=[dict(time='09:00',qty='1'),dict(time='15:00',qty='1'),dict(time='19:00',qty='1')]),journal.zone('Europe/Moscow'))
        assert 'Демотрин' in guest(bob,'Я принял дематрин двадцать минут назад.',40)['text']
        now=now.replace(minute=37)
        qty_prompt=guest(bob,'Да',41)
        assert 'Сколько' in qty_prompt['text'] and 'keyboard' in qty_prompt['reply_markup']
        selection=guest(bob,'1',42)
        assert '15:15' in selection['text'] and 'расписании' in selection['text']
        receipt=guest(bob,'15:00',43)
        assert '15:15' in receipt['text'] and 'Записано' in receipt['text'],receipt
        with closing(members.database(bob)) as c:
            slots=t.board(c,'2026-01-01',journal.zone('Europe/Moscow'))['slots']
            assert slots[1]['logged']=='2026-01-01T15:15'
            assert not slots[0]['event'] and not slots[2]['event']
        assert 'Повторно не записано' in guest(bob,'Принял таблетку Демотрин 20 минут назад',44)['text']
        assert 'расписании' in guest(bob,'Принял таблетку Демотрин',45)['text']
        assert '/cancel' in guest(bob,'не понял',46)['text']
        assert 'сброшено' in guest(bob,'/cancel',47)['text']
        assert 'Демотрин' in guest(bob,'Принял таблетку икс 20 минут назад',48)['text']
        ask=guest(bob,'1',49)['text']
        assert 'Сколько' in ask and '15:17' in ask,ask
        assert 'Повторно не записано' in guest(bob,'1',50)['text']
        with patch.object(r,'parse',side_effect=TimeoutError):
            assert '/retry' in guest(bob,'На обед суп',52)['text']
        with patch.object(r,'parse',return_value=dict(question='Уточните состав')) as parse:
            assert 'состав' in guest(bob,'/retry',53)['text']
            assert parse.call_args.args[0]=='На обед суп'
        guest(bob,'/cancel',54)
        with closing(members.database(bob)) as c,c:
            salt=t.inventory(c,dict(name='Магний хелат',form='таблетка',ingredient='Макет',alias='магний',mg='50'))['id']
            t.course(c,dict(med=salt,start='2026-01-01',finish='2026-01-01',important=False,
                            times=[dict(time='15:00',qty='1'),dict(time='21:00',qty='1')]),journal.zone('Europe/Moscow'))
        combo=guest(bob,'Я принял 1 таблетку магния хилат и запил полной кружкой воды.',55)
        assert '200 мл' in combo['text'] and '50 мг' in combo['text'],combo
        with closing(members.database(bob)) as c,c:
            source=c.execute('select source from tg_inbox where mid=55').fetchone()[0]
            assert c.execute('select count(*) from events where source=?',(source,)).fetchone()[0]==2
            diary.undo(c,bob['session'],source)
            assert not c.execute('select 1 from doses where med=?',(salt,)).fetchone()
            assert not c.execute('select 1 from events where source=?',(source,)).fetchone()
        with closing(members.database(bob)) as c,c:
            demo_med=t.inventory(c,dict(name='НЕОБУТИН',form='таблетка',ingredient='Макет',alias='',mg='200'))['id']
        import hydration
        assert hydration.simple_water('половиной стакана воды',dict(glass=320),'2026-01-01T10:00')['value']==160
        with patch.object(r,'parse',side_effect=AssertionError('unexpected model call')):
            ans=guest(bob,'необудит 1 таблетку выпил, запил половиной стакана воды',551)['text']
            assert 'Вы имели в виду' in ans,ans
            ans=guest(bob,'Да',552)['text']
            assert '125 мл' in ans and '200 мг' in ans,ans
        with closing(members.database(bob)) as c,c:
            diary.undo(c,bob['session'],c.execute('select source from tg_inbox where mid=552').fetchone()[0])
            c.execute('update meds set active=0 where id=?',(demo_med,))
        both='Принял одну таблетку магния хелат, запил полной кружкой воды.'
        assert '50 мг' in guest(bob,'Принял одну таблетку магния',56)['text']
        now=now.replace(minute=40)
        partial=guest(bob,both,57)['text']
        assert 'Записано · 1' in partial and '200 мл' in partial and 'Пропущено: Магний' in partial,partial
        assert 'Повторно не записано' in guest(bob,both,58)['text']
        def undo_mid(mid):
            with closing(members.database(bob)) as c,c:
                source=c.execute('select source from tg_inbox where mid=?',(mid,)).fetchone()[0]
                diary.undo(c,bob['session'],source)
                return c.execute('select count(*) from doses where med=?',(salt,)).fetchone()[0]
        with patch.object(r,'parse',return_value=[dict(kind='Еда',title='Яблоко',at='2026-01-01T15:40',end='',precision='точно',value=None,zone='')]) as parsed:
            apple=guest(bob,'Принял одну таблетку магния и съел яблоко',65)['text']
            assert 'Яблоко' in apple and 'Пропущено: Магний' in apple,apple
            assert 'магния' not in parsed.call_args.args[0]
        assert undo_mid(57)==1
        assert undo_mid(56)==0
        guest(bob,'Выпил 200 мл воды',59)
        reverse=guest(bob,both,60)['text']
        assert 'Записано · 1' in reverse and '50 мг' in reverse and 'Пропущено: Вода' in reverse,reverse
        assert undo_mid(60)==0
        for mid in (61,62):assert 'Записано' in guest(bob,'Глоток воды',mid)['text']
        def event(kind,title,value=None):
            return dict(kind=kind,title=title,value=value,at='2026-01-01T15:40',precision='точно',end='',zone='')
        with patch.object(r,'parse',return_value=[event('Вода','Выпил воды',200),event('Еда','Суп')]):
            partial=guest(bob,'Съел суп и выпил воды',63)['text']
            assert 'Записано · 1' in partial and 'Суп' in partial and 'Пропущено: Вода' in partial,partial
            assert 'Повторно не записано' in guest(bob,'Съел суп и выпил воды',64)['text']
        with closing(members.database(bob)) as c,c:
            for name,clock in [('Тест-Альфа','16:00'),('Примерин Бета','17:40'),('Третий','17:41')]:
                mid=t.inventory(c,dict(name=name,form='таблетка',ingredient='Макет',alias='',mg='10'))['id']
                t.course(c,dict(med=mid,start='2026-01-01',finish='2026-01-01',important=False,
                                times=[dict(time=clock,qty='1')]),journal.zone('Europe/Moscow'))
        offer=guest(bob,'Выпил тест альфа и примерин бета и третий по 1 шт',66)
        buttons=offer['reply_markup']['inline_keyboard']
        assert len(buttons)==3 and '16:00' in buttons[0][0]['text'] and '17:40' in buttons[1][0]['text'],offer
        now=now.replace(minute=47)
        for i in [0,1]:
            q=dict(data=buttons[i][0]['callback_data'],message=dict(chat=dict(type='private',id=bob['chat']),message_id=888))
            q['from']=dict(id=bob['chat'])
            assert '15:40' in bot.action(bob,q)
            try:bot.action(bob,q)
            except t.Invalid:pass
            else:raise AssertionError('duplicate choice')
        assert not any('Принял всё' in row[0]['text'] for row in buttons)
        with closing(members.database(bob)) as c,c:
            group=[]
            for name in ['Проба Один','Проба Два']:
                ident=t.inventory(c,dict(name=name,form='таблетка',ingredient='Макет',alias='',mg='10'))['id']
                group.append(ident)
                t.course(c,dict(med=ident,start='2026-01-01',finish='2026-01-01',important=False,
                                times=[dict(time='16:00',qty='1')]),journal.zone('Europe/Moscow'))
        phrase='Принял проба один и проба два'
        with closing(members.database(bob)) as c:
            import tg_doses
            late=tg_doses.propose(c,dict(text=phrase,now='2026-01-01T21:05'),journal.zone('Europe/Moscow'))
            assert tg_doses.can_take_all(late['offer'])
            mismatch=tg_doses.propose(c,dict(text=phrase,now='2026-01-01T21:05',units={'проба один':'2 таблетки'}),journal.zone('Europe/Moscow'))
            assert len(mismatch['offer']['options'])==1 and not tg_doses.can_take_all(mismatch['offer'])
        def split_reply(endpoint,payload,timeout):
            parts=[dict(kind='med',name=n,text='Принял '+n) for n in ['проба один','проба два']]
            parts.append(dict(kind='other',text='запил половиной стакана воды'))
            return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(intent='log',parts=parts))))]))
        with patch.object(diary.tg_split,'split',real_split),patch.object(r,'call',side_effect=split_reply):
            mixed=guest(bob,phrase+', запил половиной стакана воды',670)
            assert '125 мл' in mixed['text'] and 'Принял всё' in str(mixed),mixed
            undo_mid(670)
        with closing(members.database(bob)) as c:
            data=dict(now='2026-01-02T10:00',text='Вчера в 19:45 принял проба один и проба два')
            plan=tg_split.spans(data['text'],[dict(kind='other',text='Вчера в 19:45 принял'),
                dict(kind='med',text='проба один',name='проба один'),dict(kind='med',text='проба два',name='проба два')])
            tg_split.separate(c,data,journal.zone('Europe/Moscow'),plan)
            assert data['now']=='2026-01-01T19:45',data
        group_buttons=guest(bob,phrase,67)['reply_markup']['inline_keyboard']
        q['data']=next(row[0]['callback_data'] for row in group_buttons if 'Принял всё' in row[0]['text'])
        def refused():
            try:bot.action(bob,q)
            except t.Invalid:return
            raise AssertionError('stale batch accepted')
        with closing(members.database(bob)) as c,c:
            slot=c.execute('select s.id,s.course from slots s join courses p on p.id=s.course where p.med=?',(group[1],)).fetchone()
            extra=t.uid()
            c.execute("insert into slots values(?,?,'2026-01-01','16:30','16:30','1',0)",(extra,slot[1]))
        refused()
        assert 'Принял всё' not in str(guest(bob,phrase,68))
        with closing(members.database(bob)) as c,c:c.execute('delete from slots where id=?',(extra,))
        real_record=t.record
        def fail_second(c,a,zone):
            if a['med']==group[1]:raise t.Invalid('test')
            return real_record(c,a,zone)
        with patch.object(t,'record',fail_second):refused()
        with closing(members.database(bob)) as c:
            assert not c.execute('select 1 from doses where med in (?,?)',group).fetchone()
        now=now.replace(minute=49)
        assert '2 · 15:47' in bot.action(bob,q)
        refused()
        with closing(members.database(bob)) as c:
            assert c.execute('select count(*) from doses where med in (?,?)',group).fetchone()[0]==2
        print('Telegram all doses OK')
        print('Telegram medicine dialog OK')
        import trial,portal,threading,http.client
        url='https://demo.trycloudflare.com'
        with patch.object(trial,'origin',return_value=url),portal.ThreadingHTTPServer(('127.0.0.1',0),portal.Trial) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            def visit(path,body=None,cookie='',status=200):
                conn=http.client.HTTPConnection(*srv.server_address,timeout=4)
                conn.request('POST' if body is not None else 'GET',path,body,{'Host':url[8:],'Origin':url,'X-Forwarded-Proto':'https','X-Ritm':'1','Cookie':cookie})
                res=conn.getresponse()
                data=res.read()
                assert res.status==status,(path,res.status,data[:60])
                return res.getheader('Set-Cookie','').split(';')[0],data
            try:
                visit('/feed',status=401)
                assert b'pulse_demo_bot' in visit('/')[1]
                for person in (alice,bot.load()):
                    code=trial.issue(person,url).splitlines()[2]
                    key=visit('/trial-login',code)[0]
                    assert key
                    visit('/trial-login',code,status=401)
                    visit('/feed',cookie=key)
                    visit('/telegram','{"op":"disconnect"}',key,400 if person.get('member') else 403)
                    visit('/logout','',key)
                    visit('/feed',cookie=key,status=401)
            finally:srv.shutdown()
        import tg_pills,tg_lookup,tg_parts
        cfg=bot.load()
        z=journal.zone(cfg['zone'])
        now=datetime(2026,1,3,2,15,tzinfo=z)
        with closing(r.db()) as c,c:
            key=t.inventory(c,dict(name='Тест ночной',form='таблетка',ingredient='Макет',alias='',mg='10'))['id']
            t.course(c,dict(med=key,start='2026-01-02',finish='2026-01-03',important=False,times=[dict(time='21:00',qty='1')]),z)
            body,menu=tg_pills.menu(c,cfg)
            choices=[x[0] for x in menu['inline_keyboard'] if 'Тест ночной' in x[0]['text']]
            assert len(choices)==1 and 'Вчера' in choices[0]['text'],choices
        def tap(action):
            return bot.action(cfg,dict(data=action,message=dict(chat=msg['chat'],message_id=299),**{'from':dict(id=cfg['chat'])}))
        now=now.replace(minute=29)
        assert '02:29' in tap(choices[0]['callback_data'])
        try:tap(choices[0]['callback_data'])
        except t.Invalid:pass
        else:raise AssertionError('duplicate night click')
        with closing(r.db()) as c:
            assert t.board(c,'2026-01-03',z)['totals'][key]=='10'
            assert next(x for x in t.board(c,'2026-01-03',z)['slots'] if x['med']==key)['status']=='later'
            assert next(x for x in t.board(c,'2026-01-02',z)['slots'] if x['med']==key)['logged']=='2026-01-03T02:29'
        print('Night buttons OK')
        def respond(obj):return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(obj,ensure_ascii=False)))]))
        fruit=dict(kind='Еда',title='Яблоко',at='2026-01-03T02:29',end='',precision='точно',value=None,zone='',foods=['яблоко'])
        drink=dict(kind='Вода',title='Вода',at=fruit['at'],end='',precision='точно',value=225,zone='',fragment='225 мл')
        sample=dict(events=[dict(fruit,fragment='Съел яблоко')],issues=[dict(fragment='выпил воды',question='Сколько воды?')])
        with patch.object(tg_split,'split',return_value=dict(intent='log')),patch.object(r,'chat',side_effect=[respond(sample),respond(dict(events=[drink]))]):
            assert send(710,text='Съел яблоко, выпил воды')
            assert 'Яблоко' in log[-1][1]['text'] and 'Сколько воды' in log[-1][1]['text'],log[-1]
            now=now.replace(minute=35)
            assert send(711,text='225 мл')
            assert '225 мл' in log[-1][1]['text'] and '02:29' in log[-1][1]['text'],log[-1]
        with closing(r.db()) as c:
            assert c.execute('select count(*) from events e join tg_inbox i on i.source=e.source where i.mid in (710,711)').fetchone()[0]==2
        with patch.object(r,'chat',side_effect=[respond(dict(events=[fruit,dict(drink,value='x',at='bad')])),respond(dict(events=[drink]))]):
            result=r.parse('Съел яблоко и выпил воды 225 мл','',fruit['at'],{},interactive='parts')
            assert len(result['events'])==2,result
        print('Partial parsing and targeted repair OK')
        plan=dict(intent='log',meds=[('я выпил таблетку макетофарм','макетофарм')],other=[])
        with patch.object(tg_split,'split',return_value=plan):
            assert send(712,text='Я выпил таблетку макетофарм')
            assert '/drafts' in log[-1][1]['text'],log[-1]
        example='Макетофарм инструкция по применению 1 таб. демовещество 10 мг Вспомогательные вещества'
        cards=tg_lookup.extract(example,tg_lookup.ROOT+'demo','таблетка')
        assert len(cards)==1
        with patch.object(tg_lookup,'lookup',return_value=cards):tg_lookup.task(bot,cfg)
        keyboard=log[-1][1]['reply_markup']['inline_keyboard']
        code=keyboard[0][0]['callback_data']
        assert 'Сохранить' in keyboard[0][0]['text'],keyboard
        rename=next(b['callback_data'] for row in keyboard for b in row if b['callback_data'].endswith(':rename'))
        tap(rename)
        def respond_card(text):
            return tg_lookup.handle(bot,cfg,dict(text=text,reply_to_message=log[-1][1]))
        assert respond_card('Макетофарм')
        with patch.object(tg_lookup,'lookup',return_value=cards):tg_lookup.task(bot,cfg)
        keyboard=log[-1][1]['reply_markup']['inline_keyboard']
        tap(next(b['callback_data'] for row in keyboard for b in row if b['callback_data'].endswith(':edit')))
        assert respond_card('Макетофарм | таблетка | 10 | демовещество | 1')
        try:tap(code)
        except t.Invalid:pass
        else:raise AssertionError('stale version')
        code=log[-1][1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
        now=now.replace(day=4)
        assert '2026-01-03 02:35' in tap(code)
        try:tap(code)
        except t.Invalid:pass
        else:raise AssertionError('duplicate draft')
        with closing(r.db()) as c:
            med=next(m for m in t.meds(c) if m['name']=='Макетофарм')
            assert t.board(c,'2026-01-03',z)['totals'][med['id']]=='10'
        print('Delayed medication confirmation OK')
        package=dict(kind='package',name='Фототест',form='таблетка',mg='25',ingredient='Макет',single=True,composition='Макет 25 мг')
        match=dict(name='Фототест',form='таблетка',mg='25',ingredient='Макет',url=tg_lookup.ROOT+'demo')
        def counts():
            with closing(r.db()) as c:
                return [c.execute('select count(*) from '+table).fetchone()[0] for table in ('events','doses','courses','meds')]
        old=counts()
        with patch.object(diary,'fetch',return_value=b'\xff\xd8test\xff\xd9'),patch.object(r,'chat',return_value=respond(package)):
            assert send(713,photo=[dict(file_id='fake',width=500,height=500)])
            assert 'Приём не отмечен' in log[-1][1]['text'],log[-1]
        with patch.object(tg_lookup,'lookup',return_value=[dict(match,mg='50'),match]):tg_lookup.task(bot,cfg)
        buttons=log[-1][1]['reply_markup']['inline_keyboard']
        assert 'Расхождение' in log[-1][1]['text'] and 'Сохранить в справочник №2' in buttons[0][0]['text']
        save=buttons[0][0]['callback_data']
        try:tap(save[:-1]+'0')
        except t.Invalid:pass
        else:raise AssertionError('conflict accepted')
        assert counts()==old
        assert 'В справочнике' in tap(save)
        assert counts()==old[:3]+[old[3]+1]
        with patch.object(diary,'fetch',return_value=b'\xff\xd8test\xff\xd9'),patch.object(r,'chat',return_value=respond(package)):
            assert send(714,photo=[dict(file_id='fake',width=500,height=500)])
            assert 'Уже есть' in log[-1][1]['text']
        assert counts()==old[:3]+[old[3]+1]
        print('Photo inventory only OK')

        print('Trial access OK')
        print('Telegram web login and two-way sync OK')

        bot.settings(dict(op='disconnect'))
        assert not bot.path.exists()
    print('Telegram simulation OK')
