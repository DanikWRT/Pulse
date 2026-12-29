from datetime import datetime,timezone,date,timedelta
from zoneinfo import ZoneInfo
import re,json,statistics,collections
UTC=timezone.utc
def zone(name):
    if not name or len(name)>80:raise ValueError()
    return ZoneInfo(name)
def convert(s,src,dst):
    if not s:return ''
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:d=d.replace(tzinfo=src)
    result=d.astimezone(dst)
    if result.astimezone(src).replace(tzinfo=None)!=d.replace(tzinfo=None):raise ValueError()
    return result.strftime('%Y-%m-%dT%H:%M')
def encode(e,tz):
    b=e.copy()
    for f in ('at','end'):
        if e[f]:b[f]=convert(e[f],tz,UTC)+'Z'
    b['_tz']=tz.key
    return json.dumps(b,ensure_ascii=False)
def decode(s,tz):
    b=json.loads(s)
    if b.pop('_tz',None):
        for f in ('at','end'):
            if b[f]:b[f]=convert(b[f],UTC,tz)
    return b
class Calendar:
    def __init__(self,c,tz):self.c=c;self.tz=tz
    def execute(self,q,*args):
        if q=='select body from events':
            return [(json.dumps(e),) for e in self.items()]
        return self.c.execute(q,*args)
    def items(self):
        if not hasattr(self,'cache'):self.cache=[decode(s,self.tz) for s, in self.c.execute('select body from events')]
        return self.cache
def enrich(e,text,now,prefs,single):
    if not e.get('at') and not re.search(r'вчера|позавчера|на прошл|раньше|не помню когда|утром|вечером|днём|назад',text.lower()):
        e['at']=now;e['precision']='точно'
    if e.get('at') and e.get('precision')=='неизвестно':e['precision']='точно' if e['at']==now else 'примерно'
    if e.get('kind') in ('Сон','Пробуждение','Самочувствие') and not e.get('state'):
        note=e['title'].casefold()
        if 'не ' not in note:
            if re.search('разбит|плохо|ужасно',note):e['state']='плохо'
            elif re.search('отлично|хорошо|бодрым',note):e['state']='хорошо'
    if e.get('kind')=='Вода':
        line=(text if single else str(e.get('title',''))).lower()
        m=re.search(r'(\d+(?:[.,]\d+)?)\s*(мл|миллилитр\w*|л(?:итр\w*)?)\b',line)
        unit=next((k for k,p in [('sip','глот'),('glass','стакан'),('cup','чаш|круж')] if re.search(p,line)),None)
        factor=0.5 if re.search(r'половин|полстакан|полчаш|полкруж|пол-|1/2',line) else .25 if 'четверть' in line else 1
        if m and (single or factor!=1) and not re.search(r'из\s+\d+\s*(мл|л).*выпил\s+\d+',line):
            amount=float(m[1].replace(',','.'))*(1000 if m[2].startswith('л') else 1)
            if factor!=1 and re.search(r'(из\s+\d+|пол[а-я]*\s+литра)',line):factor=1
            e['value']=round(amount*factor)
            e['estimated']=factor!=1 or bool(re.search('примерно|около',line))
        elif unit and not m:
            count=re.search(r'(\d+|два|две|три|четыре|пять)\s*(?:глот|стакан|чаш|круж)',line)
            n=1 if not count else int(count[1]) if count[1].isdigit() else {'два':2,'две':2,'три':3,'четыре':4,'пять':5}[count[1]]
            v=int(prefs.get(unit,{'sip':15,'glass':250,'cup':200}[unit]))
            if not 1<=v<=3000:raise ValueError()
            e['value']=max(1,round(v*factor*n));e['estimated']=True
    if e.get('kind')=='Еда':
        e['foods']=e.get('foods') or []
        if not isinstance(e['foods'],list):raise ValueError()
        if 'жарен' in e['title'].lower() and 'не жарен' not in e['title'].lower() and 'жареное' not in e['foods']:e['foods'].append('жареное')
    else:e.pop('foods',None)
    return e

def discover(events,until,rank,meds=None):
    # All dated records, aggregated per local calendar day. Missing is never zero.
    factors=collections.defaultdict(dict);outcomes=collections.defaultdict(dict)
    meals=collections.defaultdict(set);water=collections.Counter();dates=set()
    undated=0
    for e in events:
        k=e['kind'];v=e['value']
        if not e['at']:undated+=1;continue
        d=date.fromisoformat(e['at'][:10])
        if d>until:continue
        dates.add(d)
        if k=='Сон' and e['end']:
            hours=(datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['at'])).total_seconds()/3600
            day=date.fromisoformat(e['end'][:10])
            if 0<hours<=24 and day<=until:factors['Сон, ч'][day]=max(hours,factors['Сон, ч'].get(day,0))
        if k=='Еда':
            for tag in e.get('foods',[]):
                if tag.strip():meals[d].add(tag.strip().casefold())
        if k=='Вода' and v:water[d]+=v
        state=e.get('state','')
        if k=='Сон' and state in ('плохо','хорошо'):
            day=date.fromisoformat((e['end'] or e['at'])[:10])
            if day<=until:factors['Плохой сон, % отмеченных ночей'][day]=100*int(state=='плохо')
        if k in ('Пробуждение','Самочувствие') and v is None and state in ('плохо','хорошо'):
            factors[k+' · плохо, % дней'][d]=100*int(state=='плохо')
            outcomes[k][d]=max(outcomes[k].get(d,0),int(state=='плохо'))
        if k=='Симптом' and (v is not None or state in ('есть','нет')):
            if v is None:v=int(state=='есть')
            name=(e.get('symptom') or e['zone'] or e['title']).strip().casefold()
            outcomes[name][d]=max(outcomes[name].get(d,0),v)
        if k in ('Самочувствие','Пробуждение') and v:
            factors[k+' /5'][d]=v
            if v!=3:outcomes[k][d]=max(outcomes[k].get(d,0),int(v<=2))
    factors['Записано воды, мл']=dict(water)
    factors.update(meds or {})
    tags=collections.Counter(t for s in meals.values() for t in s)
    for t,n in tags.most_common(40):
        if n>=3:factors['Упоминание «'+t+'», % дней с едой']={d:100*int(t in s) for d,s in meals.items()}
    tests=0;found=[]
    for name,obs in outcomes.items():
        positives=sorted(d for d,x in obs.items() if x)
        controls=sorted(d for d,x in obs.items() if x==0)
        if min(len(positives),len(controls))<3:continue
        for width,lag in [(3,0),(7,0),(7,7),(7,14),(14,0),(14,7)]:
            radius=width+lag
            cases=[d for i,d in enumerate(positives) if not i or (d-positives[i-1]).days>radius]
            zeros=[d for d in controls if all(abs((d-x).days)>radius for x in positives)]
            if min(len(cases),len(zeros))<3:continue
            for factor,series in factors.items():
                if len(series)<width*4:continue
                groups=[]
                for days in (cases,zeros):
                    valid=[]
                    for d in days:
                        if valid and (d-valid[-1][0]).days<=radius:continue
                        values=[series[d-timedelta(days=i)] for i in range(lag+1,lag+width+1) if d-timedelta(days=i) in series]
                        if len(values)*5>=4*width:valid.append((d,statistics.mean(values),len(values)))
                    groups.append(valid)
                if min(map(len,groups))<3:continue
                tests+=1
                av=[statistics.mean(x[1] for x in g) for g in groups]
                diff=av[0]-av[1]
                threshold=15 if '%' in factor else 200 if factor.startswith('Записано') else .5
                if abs(diff)<threshold:continue
                support=sum((x[1]-av[1])*diff>0 for x in groups[0])
                if support*3<len(groups[0])*2:continue
                found.append(dict(factor=factor,outcome=name,width=width,lag=lag,means=[round(v,2) for v in av],n=list(map(len,groups)),support=support,score=abs(diff)/threshold,days=[[str(x[0]) for x in g] for g in groups]))
    unique={}
    for x in sorted(found,key=lambda z:-z['score']):unique.setdefault((x['factor'],x['outcome']),x)
    candidates=list(unique.values())[:15]
    selected=False
    if candidates:
        try:
            order=rank([{k:v for k,v in x.items() if k not in ('days','score')} for x in candidates])
            if not isinstance(order,list) or not order or not all(type(i)==int and 0<=i<len(candidates) for i in order):raise ValueError()
            candidates=[candidates[i] for i in dict.fromkeys(order+list(range(len(candidates))))]
            selected=True
        except Exception:pass
    return dict(records=len(events),days=len(dates),start=str(min(dates)) if dates else '',end=str(max(dates)) if dates else '',undated=undated,meals=len(meals),tests=tests,ranked=selected,results=candidates[:5],outcomes=len(outcomes),factors=sum(bool(x) for x in factors.values()))
