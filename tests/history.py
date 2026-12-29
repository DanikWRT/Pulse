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
print('history OK')
