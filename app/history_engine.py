from datetime import date,timedelta,datetime
import json,re,statistics

def compare(c,a):
    target=date.fromisoformat(a['date'])
    window=int(a['window'])
    lag=int(a['lag'])
    factor=a['factor']
    if window not in (7,14) or lag not in (0,7,14) or factor not in ('fried','sleep','rest'):raise ValueError()
    focus=a['focus'].strip().casefold()[:80]
    values={}; cases=set(); controls=set(); mentions=set()
    missing_time=0
    for row in c.execute('select body from events'):
        e=json.loads(row[0]);k=e['kind']
        if not e['at']:
            if k in ('Еда','Симптом','Сон','Пробуждение'):missing_time+=1
            continue
        d=date.fromisoformat(e['at'][:10])
        text=(e['title']+' '+e['zone']+' '+(e.get('symptom') or '')).casefold()
        if k=='Симптом' and focus and focus in text:
            if e['value']==0 or e.get('state')=='нет':controls.add(d)
            elif e.get('state')=='есть' or e['value'] is not None and e['value']>0:cases.add(d)
        if k=='Еда' and re.search('жарен|жарил|жарил|фритюр',text):mentions.add(d)
        if factor=='sleep' and k=='Сон' and e['end']:
            h=(datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['at'])).total_seconds()/3600
            day=date.fromisoformat(e['end'][:10])
            if 0<h<=24:values[day]=max(values.get(day,0),h)
        if factor=='rest' and k=='Пробуждение' and e['value'] is not None:
            values.setdefault(d,[]).append(e['value'])
    if factor=='rest':values={d:statistics.mean(v) for d,v in values.items()}
    if factor=='fried':
        values={date.fromisoformat(d):v for d,v in c.execute('select day,fried from daily where fried is not null')}
    def span(anchor):
        end=anchor-timedelta(days=1+lag)
        dates=[end-timedelta(days=i) for i in reversed(range(window))]
        nums=[values[d] for d in dates if d in values]
        ok=len(nums)*5>=4*window
        return dict(start=str(dates[0]),end=str(end),n=len(nums),ok=ok,
            avg=round(statistics.mean(nums),2) if ok else None,
            days=[dict(date=str(d),value=round(values[d],2) if d in values else None,mention=d in mentions) for d in dates])
    recent=span(target);prior=span(target-timedelta(days=window))
    controls-=cases
    candidates=[]
    for group,ds in [('episode',cases),('zero',controls)]:
        for d in ds:
            if d>target or (group=='episode' and any(d-timedelta(days=i) in cases for i in range(1,window+lag+1))):continue
            if group=='zero' and any(abs((d-x).days)<=lag+window for x in cases):continue
            p=span(d)
            if p['ok']:candidates.append((d,group,p['avg']))
    selected=[]
    for d,g,v in sorted(candidates,reverse=True):
        if all(abs((d-date.fromisoformat(x['date'])).days)>=window+lag+1 for x in selected):
            selected.append(dict(date=str(d),group=g,avg=v))
    groups=[[x['avg'] for x in selected if x['group']==g] for g in ('episode','zero')]
    ready=all(len(g)>=3 for g in groups) and recent['ok'] and prior['ok']
    return dict(recent=recent,prior=prior,series=selected,missing=missing_time,ready=ready,
        means=[round(statistics.mean(g),2) for g in groups] if ready else None)
