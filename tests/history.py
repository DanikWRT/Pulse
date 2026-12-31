import sys,sqlite3,json
sys.path.insert(0,'app')
from history_engine import *
db=sqlite3.connect(':memory:')
db.executescript('create table events(body text);create table daily(day text primary key,fried integer)')
t=date(2026,12,29)
def day(n):return (t-timedelta(days=n)).isoformat()
def put(k,n,v):
    db.execute('insert into events values(?)',(json.dumps(dict(kind=k,title='живот',zone='',value=v,at=day(n)+'T01:00',end=day(n)+'T07:00' if k=='Сон' else '')),))
a=dict(date=day(0),lag=7,window=7,focus='живот',factor='sleep')
def run():return compare(db,a)
assert not run()['ready']
for n in range(170):put('Сон',n,None)
for n in [0,30,60]:put('Симптом',n,5)
for n in [90,120,150]:put('Симптом',n,0)
assert run()['ready'] and run()['means']==[6,6]
assert run()['recent']['start']==day(14) and run()['recent']['end']==day(8)
put('Симптом',1,5)
assert len(run()['series'])==6
db.execute("delete from events where json_extract(body,'$.at') between ? and ?",(day(14),day(7)))
assert run()['recent']['n']==0 and not run()['ready']
a['factor']='fried'
for n in range(8,14):db.execute('insert into daily values(?,?)',(day(n),n%2))
assert run()['recent']['avg']==0.5 and not run()['ready']
# A visual signal is distinct from self-reported symptoms. Missing data cannot serve as controls.
import journal
days=[t-timedelta(days=i*10) for i in range(6)]
visual={'demo':{d:int(i%2==0) for i,d in enumerate(days)}}
series=[dict(kind='Еда',value=None,at=(d-timedelta(days=k)).isoformat()+'T12:00',
             foods=['a' if i%2==0 else 'b']) for i,d in enumerate(days) for k in (1,2,3)]
def rank(data):return [0]
report=journal.discover(series,t,rank,visual=visual)
assert report['ranked'] and report['results'][0]['n']==[3,3] and report['results'][0]['outcome']=='demo'
assert not journal.discover(series[1:],t,rank,visual=visual)['results']
print('history OK')
