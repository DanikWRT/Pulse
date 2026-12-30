"""Self-contained HTTP checks. No external model or existing diary required."""
import http.cookiejar
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as temp:
    env = {k:v for k,v in os.environ.items() if not k.startswith('RITM_')}
    port = os.getenv('PULSE_TEST_PORT','18993')
    env.update(RITM_DATA=temp, RITM_WEB_PORT=port)
    server = subprocess.Popen([sys.executable,'-B',str(root/'app/portal.py')], env=env)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(path, obj=None, status=200, zone='UTC',browser=None):
        data = obj if obj is None or isinstance(obj,bytes) else json.dumps(obj).encode()
        req = urllib.request.Request('http://127.0.0.1:'+port+'/'+path,data,{'X-Ritm':'1','X-Zone':zone})
        try:
            with (browser or client).open(req,timeout=4) as resp:
                assert resp.status==status
                if path.startswith('photo/'):return resp.read()
                return json.loads(resp.read() or b'null')
        except urllib.error.HTTPError as error:
            if error.code!=status:raise
    try:
        for i in range(60):
            if server.poll() is not None:raise RuntimeError('Server failed')
            try:
                request('feed',status=401)
                break
            except urllib.error.URLError:time.sleep(.1)
        else: raise RuntimeError('Timeout')
        key = (Path(temp)/'access').read_bytes().strip()
        request('login',key,204)
        code = request('pair',{})['code'].encode()
        request('paired',code,204)
        request('paired',code,403)
        event=dict(kind='Вода',title='Тест',at='2026-01-01T22:00',end='',precision='точно',value=125,zone='')
        entry=dict(source=str(uuid.uuid4()),mode='ручной',text='test',now=event['at'],events=[event])
        request('save',entry)
        request('save',entry)
        feed=request('feed',zone='Europe/Moscow')
        assert len(feed)==1 and feed[0]['at']=='2026-01-02T01:00'
        request('treatment',dict(op='undo',source=entry['source']))
        assert not request('feed')
        item=dict(checked=True,med=dict(name='Демо',ingredient='Макет',form='таблетка',mg='100'),
                  plan=True,start='2026-01-01',finish='2026-01-07',notes='',important=False,
                  times=[dict(time='08:00',qty='1'),dict(time='20:00',qty='0.5')])
        batch=dict(batch=str(uuid.uuid4()),zone='UTC',items=[item],reviewed=False)
        request('rx-save',batch,400)
        batch.update(reviewed=True,items=[item,item])
        request('rx-save',batch,400)
        board=dict(op='board',day=item['start'])
        assert not request('treatment',board)['meds']
        batch['items']=[item]
        result=request('rx-save',batch)
        assert result==request('rx-save',batch) and result['slots']==14
        assert not request('feed')
        assert not request('discover',{})['results']
        course=request('treatment',board)['plans'][0]['id']
        args=dict(op='past-preview',course=course,first=item['start'],last=item['finish'])
        slots=request('treatment',args)['slots']
        assert len(slots)==14
        request('treatment',dict(op='skip',id=slots[1]['id']))
        request('treatment',dict(args,op='past-save',selected=slots[:2]),400)
        assert not request('feed')
        selection=[slots[0],slots[3]]
        save=dict(args,op='past-save',selected=selection)
        request('treatment',save)
        request('treatment',save,400)
        assert len(request('treatment',args)['slots'])==11
        assert request('treatment',board)['totals'].popitem()[1]=='100'
        assert all(x['precision']=='примерно' for x in request('feed'))
        csv='дата;время;тип;описание;значение;область\n2025-12-15;08:30;Вода;Стакан;250;'
        assert len(request('treatment',dict(op='csv-preview',csv=csv))['items'])==1
        request('treatment',dict(op='csv-save',csv=csv+'\n2999-02-01;11:00;Вода;Стакан;200;'),400)
        assert len(request('feed'))==2
        request('treatment',dict(op='csv-save',csv=csv))
        assert request('treatment',dict(op='csv-save',csv=csv))['duplicates']==1
        assert len(request('feed'))==3
        for form in ('Внутривенно · мл','Внутримышечно · мл','Мазь · г','Крем · г','Мазь · нанесение','Крем · нанесение'):
            topical=form.endswith('нанесение')
            med=dict(name='Демо '+form,form=form,mg='' if topical else '25',ingredient='Макет',alias='')
            mid=request('treatment',dict(op='med',**med))['id']
            dose=dict(op='take',med=mid,at='2026-01-01T10:00',qty='0.5',source=str(uuid.uuid4()))
            if topical:
                request('treatment',dose,400)
                dose['qty']='1'
            note=request('treatment',dose)['title']
            assert form in note and ('мг' not in note if topical else '12.5 мг' in note)
            assert request('treatment',board)['totals'][mid]==('1' if topical else '12.5')
        sys.path.insert(0,str(root/'app'))
        from hydration import volume
        prefs={'vessels':[dict(name='Бутылка спорт',ml=1000),dict(name='Бутылка дом',ml=2000),dict(name='Термос',ml=600)]}
        for phrase,want in [('полбутылки 2 литра',1000),('полтора литра',1500),('2 бутылки по 0,5 л',1000),
                ('два глотка',30),('половина стакана 250 мл',125),('1/2 стакана',125),('бутылка',None),
                ('половина бутылки спорт',500),('четверть термоса',150),('750 мл',750),('выпил 200 мл из бутылки 2 л',200),
                ('из бутылки 2 л',None),('два стакана',500),('выпил литр воды',1000),('бутылка дом',2000)]:
            assert volume(phrase,prefs)[0]==want,(phrase,volume(phrase,prefs))
        from hydration import simple_water,beverage
        for phrase,kind,ml in [('Два бокала шампанского, 350 мл','Алкоголь',350),
                ('Бокал красного вина','Алкоголь',None),('Выпил водку 50 мл','Алкоголь',50),
                ('Два бокала пива по 300 мл','Алкоголь',600),('Безалкогольное пиво 0,5 л','Напиток',500),
                ('Глоток сока','Напиток',15),('Чашка кофе','Напиток',200),('Две чашки чая, всего 400 мл','Напиток',400),('250 мл минеральной воды','Вода',250)]:
            drink=beverage(dict(event,title=phrase),phrase,prefs,True)
            assert (drink['kind'],drink['value'])==(kind,ml),drink
        assert beverage(dict(event,title='Вода 100 мл'),'Вода 100 мл и вино 150 мл',prefs,False)['kind']=='Вода'
        for line in ('Не выпил стакан воды','Вчера выпил стакан воды','Выпил воды и поел','Выпил бутылку воды','Выпил 2 стакана воды?'):
            assert simple_water(line,prefs,event['at']) is None
        for line,ml in [('Выпил половину бутылки 2 литра воды',1000),('Выпил четверть термоса воды',150),('Выпил 250мл воды',250)]:
            answer=request('spoken',dict(text=line,prefs=prefs,now=event['at']))
            assert answer['events'][0]['value']==ml and answer['events'][0]['at']==event['at']
        os.environ['RITM_DATA']=temp
        from rx_import import clean
        def rx(q):return clean(dict(quote=q),'rx')
        routine=dict(breakfast='08:00',lunch='13:00',dinner='19:00',bed='23:30',after='15')
        request('treatment',dict(op='save-routine',values=routine))
        request('treatment',dict(op='save-routine',values=dict(routine,bed='25:00')),400)
        assert request('treatment',board)['routine']==routine==request('treatment',dict(op='routine'))
        assert rx('Демо за час до сна')['times'][0]['offset']==-60
        assert rx('Демо через 20 минут после ужина')['times'][0]['offset']==20
        assert rx('Демо 3 раза в день до еды')['freq']==3
        assert not rx('Демо за 15-30 минут до завтрака')['times']
        fixed=clean(dict(quote='Демо после завтрака в 09:15',times=[dict(time='09:15')]),'rx')
        assert fixed['times']==[dict(time='09:15',qty='')]
        night=rx('Демо 1/2 таб на ночь 1-3 месяца')
        assert night['duration']==dict(low=1,high=3,unit='months',label='1-3 месяца')
        assert night['times']==[dict(time='',qty='0.5',label='Сон',anchor='bed',offset=0)]
        injection=rx('Демо 2.0 в/м №10')
        assert injection['form']=='Внутримышечно · мл' and injection['count']==10
        assert not any(injection[k] for k in ('mg','freq','days','times'))
        for directions,days in [('после завтрака, обеда, ужина 14 дней','14'),
                                ('за 30 мин до завтрака, обеда, ужина от 4х до 8 недель','56')]:
            draft=rx('Демо 200 мг по 1 таб '+directions)
            assert draft['days']==days and draft['freq']==3,draft
            assert [x['qty'] for x in draft['times']]==['1']*3
            assert not any(x['time'] for x in draft['times'])
            assert [x['anchor'] for x in draft['times']]==['breakfast','lunch','dinner']
            assert all(x['offset']==('after' if days=='14' else -30) for x in draft['times'])
        assert rx('Демо 1 таб через день 14 дней')['complex']
        assert 'duration' not in clean(dict(quote='Демо на 10 дней'),'pack')
        assert not request('telegram',dict(op='status'))['connected']
        request('telegram',dict(op='setup',token='bad'),400)
        sample=dict(op='med',name='Примерин',alias='',form='таблетка',ingredient='Макет',mg='100')
        demo=request('treatment',sample)['id']
        def spoken_test(text):
            return request('spoken',dict(text=text,source=str(uuid.uuid4()),now='2026-01-02T10:00'))
        assert 'question' in spoken_test('примерин')
        for line in ['Принял одну таблетку Примерина','одну таблетку прим ерин','Примерин одна таблетка']:
            assert spoken_test(line)['dose']['med']==demo
        assert 'manual' in spoken_test('Не принял одну таблетку Примерина')
        request('treatment',dict(sample,name='Примерин 200 мг',mg='200'))
        assert 'manual' in spoken_test('одну таблетку Примерина')
        variant=request('treatment',dict(sample,name='Демотрин'))['id']
        typo='Принял таблетку дематрин.'
        assert 'Демотрин' in spoken_test(typo)['question']
        assert spoken_test(typo+'\nДа.')['dose']['med']==variant
        assert spoken_test(typo+'\nНет')['cancel']
        assert 'manual' in spoken_test('Не принял таблетку дематрин')
        assert spoken_test('дематрин\nда\n1')['dose']['qty']=='1'
        assert spoken_test('таблетку демотрин\nдвадцать минут назад\nодну')['dose']['at']=='2026-01-02T09:40'
        assert spoken_test('принял таблетку демотрин 20 минут назад')['dose']['at']=='2026-01-02T09:40'
        assert spoken_test('принял таблетку демотрин в 09:11')['dose']['at']=='2026-01-02T09:11'
        assert spoken_test('принял таблетку демотрин 11 часов назад')['dose']['at']=='2026-01-01T23:00'
        import telegram_checks
        def guest_browser():
            browser=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            return lambda path,obj=None,status=200:request(path,obj,status,browser=browser)
        telegram_checks.check(temp,guest_browser)
        assert not request('auth-info')['guest']
        import gc
        gc.collect()
        request('logout',b'',204)
        request('telegram',dict(op='status'),401)
        request('feed',status=401)
        print('HTTP smoke OK')
    finally:
        server.terminate()
        server.wait(timeout=10)
