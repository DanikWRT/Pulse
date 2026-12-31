"""Resolve consumed water separately from container capacity."""
import re

def volume(text,prefs):
    line=text.lower().replace('ё','е').replace('½',' половина ').replace('¼',' четверть ').strip()
    line=re.sub(r'(?<=\d),(?=\d)','.',line)
    line=re.sub(r'\bпол[- ]?литра\b','0.5 л',line)
    line=re.sub(r'\bполтора\s+литра','1.5 л',line)
    line=re.sub(r'\bдва\s+литра','2 л',line)
    line=re.sub(r'\b(?:один\s+)?литр\b(?!а)',lambda m:'1 л' if not re.search(r'\d\s*$',line[:m.start()]) else 'л',line)
    line=re.sub(r'\bпол[- ]?(?=бутыл|стакан|круж|чаш|термос|банк)','половина ',line)
    line=re.sub(r'(?<![\d/])одн[ау]\s+','1 ',line)
    line=re.sub(r'\bдвухлитров\w*','2 л',line)
    line=re.sub(r'\bполуторалитров\w*','1.5 л',line)
    line=re.sub(r'\bлитров(?:ую|ой|ая|ые|ых)\b','1 л',line)
    line=re.sub(r'\b(?:три|четыре|пять)\s+литр\w*',lambda m:{'три':'3','четыре':'4','пять':'5'}[m[0].split()[0]]+' л',line)
    line=re.sub(r'\b(1/2|1/3|1/4|3/4)\b',lambda m:{'1/2':'половина','1/3':'треть','1/4':'четверть','3/4':'три четверти'}[m[0]],line)
    measures=list(re.finditer(r'(?<![\d./])(\d+(?:\.\d+)?)\s*(мл|миллилитр\w*|л(?:итр\w*)?)\b',line))
    approx=bool(re.search('примерно|около|где-то',line))
    def amount(m):return float(m[1])*(1000 if m[2].startswith('л') else 1)
    if len(measures)>1:
        if len(measures)==2 and re.search(r'\bиз\b',line[measures[0].end():measures[1].start()]):
            return round(amount(measures[0])),approx
        return None,True
    if '\n' in line and measures and measures[0].start()>line.rfind('\n'):
        if not re.search('половин|четверт|треть',line):return round(amount(measures[0])),approx
    if re.search(r'остат|остал|допил|непол|почти|несколько|чуть',line):return None,True
    factor=1
    for pattern,value in [(r'три четверти|3/4',.75),(r'половин|1/2',.5),(r'четверт|1/4',.25),(r'треть|1/3',1/3)]:
        if re.search(pattern,line):factor=value;break
    words={'два':2,'две':2,'три':3,'четыре':4,'пять':5,'полтора':1.5,'полторы':1.5}
    vessels=[(r'глот\w*',prefs.get('sip',15)),(r'стакан\w*',prefs.get('glass',250)),(r'(?:чаш|круж)\w*',prefs.get('cup',200))]
    for item in prefs.get('vessels',[])[:20]:
        name=item['name'].lower().replace('ё','е').strip()
        if not name or len(name)>32:continue
        pattern=re.escape(name)
        for stem in ('бутылк','кружк','чашк','банк','фляг','термос','стакан'):
            if name.startswith(stem):
                first=name.split()[0]
                pattern=re.escape(stem)+r'[а-я]*'+re.escape(name[len(first):])
                break
        vessels.append((pattern,item['ml']))
    hits=[]
    for pattern,ml in vessels:
        match=re.search(r'(?<!\w)(?:([0-9]+(?:\.[0-9]+)?|два|две|три|четыре|пять|полтора|полторы)\s+)?('+pattern+r')(?!\w)',line)
        if match:
            n=match[1] or '1'
            hits.append((len(match[2]),int(ml),words[n] if n in words else float(n)))
    count=1
    if hits:
        best=max(x[0] for x in hits)
        sizes={(v,n) for k,v,n in hits if k==best}
        count=max(hits)[2]
    generic=re.search(r'(?<!\w)(\d+|две|два|три|четыре|пять|полторы|полтора)\s+(?:бутыл|фляг|термос|бан[ок])',line)
    if generic:count=words.get(generic[1]) or int(generic[1])
    if measures:
        m=measures[0]
        if re.search(r'\bиз\b',line[m.end():]):return round(amount(m)),approx
        if re.search(r'\bиз\b',line[:m.start()]) and factor==1:return None,True
        if re.search(r'глот',line):return None,True
        return round(amount(m)*factor*count),approx or factor!=1
    if re.search(r'бутыл|фляг|термос|банк',line) and (not hits or best<=8):
        matches=[int(v['ml']) for v in prefs.get('vessels',[])[:20]
                 if any(k in line and k in v['name'].lower() for k in ('бутыл','фляг','термос','банк'))]
        if len(set(matches))>1:return None,True
        if len(set(matches))==1:return round(matches[0]*count*factor),True
    if hits and len(sizes)==1:
        ml,count=sizes.pop()
        if not 1<=ml<=20000:raise ValueError()
        return max(1,round(ml*count*factor)),True
    return None,True


ALCOHOL=r'\b(?:алкогол\w*|шампанск\w*|пив[оауе]|пивом|вин[оауе]|вином|вин[ао]м|водк[ауие]|водкой|виски|коньяк\w*|лик[её]р\w*|просекко|сидр[ау]?|текил[ауы]|мартини|бренди|вермут\w*|джин[ау]?|ром[ау]?|настойк[ауи]|бурбон\w*|глинтвейн\w*|игристое|игристого)\b'
OTHER=r'\b(?:ча[йяюем]|кофе|капучино|латте|эспрессо|американо|какао|сок[ауи]?|морс[ау]?|компот[ау]?|лимонад\w*|кефир[ау]?|молок[оау]|квас[ау]?|кол[ауые]|газировк\w*|энергетик\w*|смузи|напито[кч]\w*|тоник[ау]?|айран[ау]?|матча|комбуч\w*|кисель|коктейл\w*)\b'

def drink_kind(line):
    s=line.casefold()
    if re.search(r'\bбезалкогольн\w*|\bбез алкоголя\b|\b0[,.]0\s*%',s):return 'Напиток'
    if re.search(ALCOHOL,s):return 'Алкоголь'
    if re.search(OTHER,s):return 'Напиток'
    if re.search(r'\b(?:вод[ауые]|водой|водичк\w*|минералк\w*)\b',s):return 'Вода'

def beverage(e,text,prefs,single):
    title=e['title']
    line=text if single else title
    kind=drink_kind(line) or drink_kind(title)
    alcohol_free=re.search(r'безалкогольн|без алкоголя|0[,.]0\s*%',line.casefold())
    if kind=='Алкоголь' or (kind=='Напиток' and (e['kind']!='Алкоголь' or alcohol_free)):
        e['kind']=kind
    if e['kind']=='Вода' and kind is None and not re.search(r'глот|стакан|чашк|кружк',line.casefold()):
        e['kind']='Напиток'
    if e['kind']=='Вода':
        e['value'],e['estimated']=volume(line,prefs)
    else:
        ml,est=volume(line,prefs)
        amounts=re.findall(r'(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(мл|л(?:итр\w*)?|миллилитр\w*)\b',line.lower())
        if len(amounts)==1 and not re.search(r'половин|четверт|треть|\bиз\b|1/2|½',line.lower()):
            number,unit=amounts[0]
            ml=round(float(number.replace(',','.'))*(1000 if unit.startswith('л') else 1))
        if not single and not ml and re.fullmatch(r'\s*\d+(?:[.,]\d+)?\s*(?:мл|л)\s*',text.split('\n')[-1]) and '\n' in text:
            ml,est=volume(text.split('\n')[-1],prefs)
        portions=re.search(r'\b(\d+|два|две|три|четыре|пять)\s+(?:бокал|стакан|круж|чаш|бутыл|бан|рюмк)\w*.{0,35}?\bпо\s+(\d+(?:[.,]\d+)?)\s*(мл|л)\b',line.lower())
        if portions:
            count={'два':2,'две':2,'три':3,'четыре':4,'пять':5}.get(portions[1],portions[1])
            ml=round(int(count)*float(portions[2].replace(',','.'))*(1000 if portions[3]=='л' else 1))
        e['value']=ml
        e['estimated']=bool(ml and est)
    return e

def simple_water(text,prefs,stamp):
    """Match only a single water fact without a time, negation or other action."""
    line=text.lower().replace('ё','е').strip().rstrip('.!')
    line=re.sub(r'\bполовин(?:ой|ою)\b','половина',line)
    if drink_kind(line) in ('Алкоголь','Напиток'):return None
    if len(line)>180 or re.search(r'[?:\n]|\b(?:не|нет|или|буду|хочу|через|вчера|завтра|назад|утром|вечером)\b',line):
        return None
    if not re.search(r'\b(?:вод[ауые]|глот(?:ок|ка|ков))\b',line):return None
    if len(re.findall(r'\b(?:стакан|чаш|бутыл|фляг|термос|глот|круж)',line))>1:return None
    rest=line
    for v in prefs.get('vessels',[])[:20]:
        name=v['name'].lower().replace('ё','е').strip()
        if re.fullmatch(r'[а-яa-z0-9 -]{1,32}',name):
            rest=re.sub(r'(?<!\w)'+re.escape(name)+r'(?!\w)',' ',rest)
    allowed=r'я|сейчас|выпил[аи]?|попил[аи]?|вод[ауые]|примерно|около|пол|половин[ауы]?|четверт[ьи]|треть|одну|одна|один|дв[ае]|три|четыре|пять|полтор[аы]|по|из|мл|л|литр[аы]?|литров|миллилитр(?:а|ов)?|глот(?:ок|ка|ков)|(?:пол)?(?:стакан(?:а|ов)?|чашк[аиу]|кружк[аиу]|бутылк[аиу]|термос[а]?|фляг[аиу]|литра)'
    rest=re.sub(r'\b(?:'+allowed+r')\b',' ',rest)
    rest=re.sub(r'(?<=\d)(?:мл|л)\b',' ',rest)
    if not re.fullmatch(r'[\d.,\s/¼½]*',rest):return None
    numbers=re.findall(r'\d+(?:[.,/]\d+)?',rest)
    if len(numbers)>1 and not re.search(r'\b(?:из|по)\b',line):return None
    if numbers and not re.search(r'(?:мл|литр\w*|л|миллилитр\w*)\b',line) and not re.search(r'\d+\s+(?:стакан|бутыл|чаш|глот|термос|круж)',line):
        return None
    ml,estimated=volume(line,prefs)
    if ml is None or not 1<=ml<=20000:return None
    return dict(kind='Вода',title=text.strip(),at=stamp,end='',precision='точно',value=ml,estimated=estimated,zone='')
