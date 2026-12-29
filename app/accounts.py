import time,os,json,hashlib,hmac,secrets,threading
from urllib.parse import urlsplit
from http.cookies import SimpleCookie
import ritm as r
from pathlib import Path
from collections import deque
tls=bool(os.getenv('RITM_TLS_DIR'))
port=int(os.getenv('RITM_WEB_PORT','8905'))
bind=os.getenv('RITM_BIND','127.0.0.1')
host=os.getenv('RITM_HOST',f'{bind}:{port}')
if not tls and (bind!='127.0.0.1' or host!=f'127.0.0.1:{port}'):
    raise RuntimeError('LAN mode requires RITM_TLS_DIR')
origin=('https://' if tls else 'http://')+host
cookie_name='__Host-ritm' if tls else 'ritm-local'
flags=('; Secure' if tls else '')+'; HttpOnly; SameSite=Strict; Path=/'
keyfile=r.data/'access'
if not keyfile.exists():
    with keyfile.open('x') as out:out.write(secrets.token_hex(32)+'\n')
    keyfile.chmod(0o600)
key=keyfile.read_bytes().strip()
if len(key)<32:raise RuntimeError('Invalid access file')
pairing={}
attempts=deque();lock=threading.Lock()
with r.db() as c:
    c.executescript('''create table if not exists owner(id integer primary key check(id=1),name text,salt blob,digest blob);
    create table if not exists sessions(token text primary key,expires integer);
    ''')
c.close()
def hashpw(password,salt):
    return hashlib.scrypt(password.encode(),salt=salt,n=32768,r=8,p=3,maxmem=67108864)
def digest(b):return hashlib.sha256(b).hexdigest()
def route(h,post):
    u=urlsplit(h.path);p=u.path
    cookie=SimpleCookie(h.headers.get('Cookie',''))
    def get(n):return cookie[n].value if n in cookie else ''
    token=digest(get(cookie_name).encode())
    now=int(time.time())
    def start(redirect=False,remember=True):
        t=secrets.token_urlsafe(32)
        with r.db() as c:
            c.execute('delete from sessions where expires<=? or token=?',(now,token))
            c.execute('insert into sessions values(?,?)',(digest(t.encode()),now+(2592000 if remember else 43200)))
        h.send_response(303 if redirect else 204)
        if redirect:h.send_header('Location','/')
        h.send_header('Set-Cookie',cookie_name+'='+t+flags+('; Max-Age=2592000' if remember else ''))
        h.send_header('Cache-Control','no-store');h.end_headers()
    def read(limit):
        n=int(h.headers.get('Content-Length',0));r.check(0<n<=limit)
        return h.rfile.read(n)
    with r.db() as c:
        valid=c.execute('select 1 from sessions where token=? and expires>?',(token,now)).fetchone()
        owner=c.execute('select name,salt,digest from owner').fetchone()
    if p=='/auth-info':
        return h.reply(dict(registered=bool(owner),providers=[]))
    if p=='/logout' and post:
        with r.db() as c:c.execute('delete from sessions where token=?',(token,))
        h.send_response(204);h.send_header('Set-Cookie',cookie_name+'='+flags+'; Max-Age=0');h.end_headers();return
    if post and valid and p=='/pair':
        code=f'{secrets.randbelow(100000000):08d}'
        with lock:
            pairing.clear()
            pairing.update(code=digest(code.encode()),expires=now+300,tries=5,owner=token)
        return h.reply(dict(code=code))
    if post and valid and p=='/revoke':
        with r.db() as c:c.execute('delete from sessions where token<>?',(token,))
        with lock:pairing.clear()
        return h.reply({})
    if post and p in ('/login','/password','/image-login','/paired'):
        with lock:
            while attempts and attempts[0]<now-60:attempts.popleft()
            if len(attempts)>=10:return h.reply(dict(error='Подождите минуту'),429)
            attempts.append(now)
        b=read(100000 if p=='/image-login' else 2048)
        remember=True
        if p=='/paired':
            with lock:
                ok=False
                if pairing and pairing['expires']>now and pairing['tries']>0:
                    pairing['tries']-=1
                    with r.db() as c:live=c.execute('select 1 from sessions where token=? and expires>?',(pairing['owner'],now)).fetchone()
                    ok=bool(live and hmac.compare_digest(digest(b),pairing['code']))
                    if ok:pairing.clear()
        elif p=='/login':ok=hmac.compare_digest(b,key)
        elif p=='/image-login':
            ok=(r.data/'qr.sha256').is_file() and hmac.compare_digest(digest(b),(r.data/'qr.sha256').read_text().strip())
        else:
            a=json.loads(b);remember=a.get('remember',False)
            ok=owner and hmac.compare_digest(hashpw(a['password'],owner[1]),owner[2]) and a['name'].strip()==owner[0]
        if not ok:return h.reply(dict(error='Не удалось войти. Проверьте данные.'),403)
        with lock:attempts.clear()
        return start(remember=remember)
    if not valid:
        if p=='/' and not post:return h.reply((r.root/'login.html').read_bytes())
        return h.reply(dict(error='Войдите заново'),401)
    if p=='/register' and post:
        a=json.loads(read(2048));name=a['name'].strip();pw=a['password']
        if owner or not 2<=len(name)<=64 or not 12<=len(pw)<=256:return h.reply(dict(error='Логин занят или пароль короче 12 символов'),400)
        salt=os.urandom(16)
        with r.db() as c:c.execute('insert into owner values(1,?,?,?)',(name,salt,hashpw(pw,salt)))
        return h.reply(dict(ok=True))
    return True
