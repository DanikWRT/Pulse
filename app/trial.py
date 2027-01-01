"""Short-lived Telegram sessions for a loopback-only Quick Tunnel origin."""
import json,re,secrets,time,threading
from http.cookies import SimpleCookie
from pathlib import Path
import members,accounts,telegram_bot

file=Path('/run/pulse-tunnel.url')
lock=threading.Lock()
codes={}
sessions={}
failures=[]
cookie='__Host-pulse-trial'

def origin():
    try:
        if not 0<=time.time()-file.stat().st_mtime<14400:return
        url=file.read_text().strip()
        if re.fullmatch(r'https://[a-z0-9-]+\.trycloudflare\.com',url):return url
    except OSError:pass

def identity(p):
    return (p['chat'],p['session'],p.get('parent'),p.get('since'),p.get('member'))

def issue(p,url):
    with lock:
        now=time.time()
        for k,(end,_,who) in list(codes.items()):
            if end<=now or who[0]==p['chat']:del codes[k]
        while True:
            code='%010d'%secrets.randbelow(10**10)
            if code not in codes:break
        codes[code]=(now+300,url,identity(p))
        return f'Pulse · {url}/\nКод входа на 5 минут\n{code}\nВводите только на сайте выше. Никому не передавайте код.'

def authorize(h,post):
    url=origin()
    if not url or h.headers.get('Host')!=url[8:] or h.headers.get('X-Forwarded-Proto')!='https':return h.reply({},403)
    if post and (h.headers.get('Origin')!=url or h.headers.get('X-Ritm')!='1' or h.headers.get('Transfer-Encoding')):return h.reply({},403)
    path=h.path
    if post and path=='/trial-login':
        n=int(h.headers.get('Content-Length',0))
        if not 0<n<=64:return h.reply({},400)
        code=h.rfile.read(n).decode('ascii').strip()
        with lock:
            now=time.time()
            failures[:]=[t for t in failures if t>now-60]
            if len(failures)>=30:return h.reply({},429)
            entry=codes.pop(code,None)
            if not entry or entry[0]<=now or entry[1]!=url:
                failures.append(now)
                return h.reply({},401)
            token=secrets.token_urlsafe(32)
            sessions[token]=(now+14400,url,entry[2])
        h.trial_cookie=token
        return h.reply({})
    jar=SimpleCookie(h.headers.get('Cookie',''))
    token=jar[cookie].value if cookie in jar else ''
    with lock:
        for k,(end,site,_) in list(sessions.items()):
            if end<=time.time() or site!=url:del sessions[k]
        entry=sessions.get(token)
        if post and path=='/logout':
            sessions.pop(token,None)
            h.trial_cookie=''
            return h.reply({})
    cfg=telegram_bot.load() or {}
    p=members.find(cfg,entry[2][0]) if entry and cfg.get('token') else None
    if not p or identity(p)!=entry[2]:
        if not post and path=='/':
            bot=cfg.get('bot','')
            if not re.fullmatch(r'[A-Za-z0-9_]+',bot):return h.reply({},503)
            return h.reply((Path(__file__).with_name('trial.html').read_text('utf-8-sig').replace('__BOT__',bot)).encode())
        return h.reply({},401)
    h.profile=dict(p,bot=members.namespace(cfg)) if p.get('member') else {}
    h.scope=accounts.digest(p['member'].encode())[:24] if h.profile else 'owner'
    if h.headers.get('X-Diary',h.scope)!=h.scope:return h.reply({},401)
    if path=='/auth-info':return h.reply(dict(guest=True,bot=cfg['bot'],providers=[]))
    if post:
        if path not in '/observations /telegram /treatment /spoken /voice /save /parse /edit /delete /rx-read /rx-save /daily /history /scan /discover /ask-history'.split():return h.reply({},403)
    elif path not in ('/','/feed','/status') and not path.startswith('/photo/'):return h.reply({},403)
    return True
