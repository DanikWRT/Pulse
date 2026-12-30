"""Simulated Telegram transport, real SQLite and treatment operations."""
from unittest.mock import patch
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import telegram_bot as bot
import treatment as t
import ritm as r
import journal

def check(temp):
    log=[]
    def api(cfg,method,**payload):
        log.append((method,payload))
        if method=='getMe':return dict(username='pulse_demo_bot')
        if method=='getWebhookInfo':return dict(url='')
        return dict(message_id=len(log))
    now=datetime(2026,1,1,12,tzinfo=timezone.utc)
    with patch.object(bot,'path',Path(temp)/'test-bot.json'),patch.object(bot,'call',api),patch.object(bot.time,'time',side_effect=lambda:now.timestamp()),patch.object(t,'now',lambda z:now.astimezone(z).strftime('%Y-%m-%dT%H:%M')):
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
            assert '12:30' in press(2,'30')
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
        bot.settings(dict(op='disconnect'))
        assert not bot.path.exists()
    print('Telegram simulation OK')
