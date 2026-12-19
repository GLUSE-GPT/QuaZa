import os, sqlite3, hashlib, secrets, hmac, time, logging, uuid
import httpx
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from fastapi import FastAPI, Request, Header
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=os.environ.get('LOG_LEVEL','INFO').upper(), format='%(asctime)s %(levelname)s %(name)s %(message)s')
log=logging.getLogger('quaza.getkey')
SECRET=os.environ.get('GETKEY_SECRET','').strip()
if SECRET and len(SECRET) < 32:
    raise RuntimeError('GETKEY_SECRET phải có tối thiểu 32 ký tự.')
DB=Path(os.environ.get('DB_PATH','/var/data/getkeys.sqlite3'))
BASE_URL=os.environ.get('PUBLIC_BASE_URL','').rstrip('/')
LINK4M_API_TOKEN=os.environ.get('LINK4M_API_TOKEN','').strip()
LINK4M_API_URL='https://link4m.co/api-shorten/v2'
REWARD=max(1,int(os.environ.get('KEY_REWARD_POINTS','10')))
TZ=ZoneInfo('Asia/Ho_Chi_Minh')
app=FastAPI(title='QuaZa AI Premium Get Key', version='13.0.0')

def now(): return datetime.now(TZ)
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def conn():
    if not SECRET: raise RuntimeError('GETKEY_SECRET chưa được cấu hình')
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=25); c.row_factory=sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA synchronous=FULL'); c.execute('PRAGMA busy_timeout=25000')
    c.executescript('''
    CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER NOT NULL,expires_at INTEGER NOT NULL,device_hash TEXT,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS keys(key TEXT PRIMARY KEY,user_id INTEGER NOT NULL,points INTEGER NOT NULL,created_at TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'issued',redeem_id TEXT UNIQUE,redeemed_at TEXT,confirmed_at TEXT);
    CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,day TEXT NOT NULL,session_hash TEXT NOT NULL UNIQUE,key TEXT NOT NULL UNIQUE,device_hash TEXT,created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_claims_day ON claims(user_id,day);
    CREATE TABLE IF NOT EXISTS request_nonces (nonce TEXT PRIMARY KEY, expires_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS rate_limits (
        bucket TEXT NOT NULL, key_hash TEXT NOT NULL, window_start INTEGER NOT NULL, hits INTEGER NOT NULL,
        PRIMARY KEY(bucket,key_hash,window_start)
    );
    CREATE INDEX IF NOT EXISTS idx_rate_limits_window ON rate_limits(window_start);
    ''')
    # Additive migrations preserve databases from the earlier Get Key Server.
    key_cols={r['name'] for r in c.execute('PRAGMA table_info(keys)')}
    for name,decl in [('status',"TEXT NOT NULL DEFAULT 'issued'"),('redeem_id','TEXT'),('confirmed_at','TEXT')]:
        if name not in key_cols: c.execute(f'ALTER TABLE keys ADD COLUMN {name} {decl}')
    claim_cols={r['name'] for r in c.execute('PRAGMA table_info(claims)')}
    for name,decl in [('session_hash','TEXT'),('device_hash','TEXT'),('created_at','TEXT')]:
        if name not in claim_cols: c.execute(f'ALTER TABLE claims ADD COLUMN {name} {decl}')
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_claims_session_hash ON claims(session_hash) WHERE session_hash IS NOT NULL')
    if 'redeemed_at' in key_cols: c.execute("UPDATE keys SET status='confirmed' WHERE redeemed_at IS NOT NULL AND status='issued'")
    c.commit()
    return c
def verify_signed_request(c, request: Request, body: bytes) -> bool:
    """Verify bot-to-server HMAC; timestamp and one-time nonce prevent replay."""
    if not SECRET:
        return False
    ts = request.headers.get('X-GetKey-Timestamp', '')
    nonce = request.headers.get('X-GetKey-Nonce', '')
    supplied = request.headers.get('X-GetKey-Signature', '').lower()
    if not ts.isdigit() or not (16 <= len(nonce) <= 128) or len(supplied) != 64:
        return False
    stamp = int(ts)
    if abs(int(time.time()) - stamp) > 60:
        return False
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = '\n'.join(('POST', request.url.path, ts, nonce, body_hash))
    expected = hmac.new(SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied, expected):
        return False
    try:
        c.execute('DELETE FROM request_nonces WHERE expires_at < ?', (int(time.time()),))
        c.execute('INSERT INTO request_nonces(nonce,expires_at) VALUES(?,?)', (nonce, stamp + 120))
    except sqlite3.IntegrityError:
        return False
    return True

def allow_rate(c, bucket: str, identity: str, limit: int, window_seconds: int=60) -> bool:
    # Persistent, atomic fixed-window limiter. Store only a digest of client identity.
    stamp=int(time.time()); start=stamp-(stamp % window_seconds); key_hash=digest(identity)
    c.execute('DELETE FROM rate_limits WHERE window_start < ?', (start-window_seconds*2,))
    row=c.execute('SELECT hits FROM rate_limits WHERE bucket=? AND key_hash=? AND window_start=?',
                  (bucket,key_hash,start)).fetchone()
    if row and int(row['hits']) >= limit: return False
    c.execute('INSERT INTO rate_limits(bucket,key_hash,window_start,hits) VALUES(?,?,?,1) '
              'ON CONFLICT(bucket,key_hash,window_start) DO UPDATE SET hits=hits+1',
              (bucket,key_hash,start))
    return True

def client_identity(request: Request) -> str:
    # Do not trust X-Forwarded-For supplied by arbitrary clients.
    return request.client.host if request.client else 'unknown'
def err(msg,status=400): return JSONResponse({'ok':False,'error':msg},status_code=status)
class SessionIn(BaseModel): user_id:int=Field(gt=0); device_id:str|None=Field(default=None,max_length=128)
class ClaimIn(BaseModel): token:str=Field(min_length=20,max_length=256); device_id:str|None=Field(default=None,max_length=128)
class RedeemIn(BaseModel): user_id:int=Field(gt=0); key:str=Field(min_length=14,max_length=14,pattern=r'^QUAZA-[A-F0-9]{8}$')
class ConfirmIn(BaseModel): user_id:int=Field(gt=0); key:str=Field(min_length=14,max_length=14,pattern=r'^QUAZA-[A-F0-9]{8}$'); redeem_id:str=Field(min_length=12,max_length=128)

@app.post('/api/session')
async def create_session(body:SessionIn,request:Request):
    token=secrets.token_urlsafe(32); exp=int(time.time())+900; th=digest(token)
    device=digest(body.device_id) if body.device_id else None
    c=conn()
    try:
        c.execute('BEGIN IMMEDIATE')
        if not verify_signed_request(c, request, await request.body()): c.rollback(); return err('Chữ ký xác thực không hợp lệ hoặc đã được sử dụng.',403)
        if not allow_rate(c,'session',client_identity(request)+':'+str(body.user_id),10,60): c.rollback(); return err('Quá nhiều yêu cầu tạo phiên. Vui lòng thử lại sau.',429)
        c.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',(th,body.user_id,exp,device,now().isoformat())); c.commit()
    finally: c.close()
    base=BASE_URL or str(request.base_url).rstrip('/')
    destination=f'{base}/#token={token}'
    if not LINK4M_API_TOKEN:
        return err('Máy chủ chưa cấu hình LINK4M_API_TOKEN. Admin cần thêm API token trong Environment.',503)
    request_id=uuid.uuid4().hex[:12]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0), follow_redirects=True) as client:
            response=await client.get(LINK4M_API_URL,params={'api':LINK4M_API_TOKEN,'url':destination})
        if response.status_code < 200 or response.status_code >= 300:
            log.error('link4m_failure request_id=%s http_status=%s',request_id,response.status_code)
            return err(f'Link4m đang phản hồi HTTP {response.status_code}. Mã hỗ trợ: {request_id}',502)
        try:
            payload=response.json()
        except ValueError:
            log.error('link4m_invalid_json request_id=%s http_status=%s',request_id,response.status_code)
            return err(f'Link4m trả dữ liệu không hợp lệ. Mã hỗ trợ: {request_id}',502)
        short_url=payload.get('shortenedUrl') if isinstance(payload,dict) else None
        provider_status=payload.get('status') if isinstance(payload,dict) else None
        if provider_status!='success' or not isinstance(short_url,str):
            # Log only safe metadata; never log the API token or full provider response.
            log.error('link4m_rejected request_id=%s provider_status=%s response_fields=%s',request_id,str(provider_status)[:40],','.join(sorted(payload.keys())) if isinstance(payload,dict) else 'non_object')
            return err(f'Link4m từ chối tạo link. Kiểm tra API token/quota. Mã hỗ trợ: {request_id}',502)
        from urllib.parse import urlparse
        parsed=urlparse(short_url)
        if parsed.scheme!='https' or parsed.hostname not in ('link4m.com','www.link4m.com','link4m.co','www.link4m.co','link4m.org','www.link4m.org'):
            log.error('link4m_bad_host request_id=%s host=%s',request_id,parsed.hostname or 'missing')
            return err(f'Link4m trả về tên miền không được hỗ trợ. Mã hỗ trợ: {request_id}',502)
        log.info('link4m_created request_id=%s host=%s',request_id,parsed.hostname)
        return {'ok':True,'url':short_url,'expires_in':900,'provider':'Link4m','request_id':request_id}
    except httpx.TimeoutException:
        log.error('link4m_timeout request_id=%s',request_id)
        return err(f'Link4m phản hồi quá chậm. Mã hỗ trợ: {request_id}',502)
    except httpx.RequestError as exc:
        log.error('link4m_network_error request_id=%s error_type=%s',request_id,type(exc).__name__)
        return err(f'Không kết nối được Link4m. Mã hỗ trợ: {request_id}',502)
    except Exception as exc:
        log.exception('session_creation_error request_id=%s error_type=%s',request_id,type(exc).__name__)
        return err(f'Lỗi máy chủ khi tạo phiên. Mã hỗ trợ: {request_id}',500)

@app.get('/',response_class=HTMLResponse)
async def home(request:Request):
    # Session token is carried in the URL fragment, never in the HTTP request URL/logs.
    headers={'Referrer-Policy':'no-referrer','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY'}
    return HTMLResponse(PAGE.replace('@@TOKEN@@','').replace('@@ERROR@@',''), headers=headers)

@app.post('/api/claim')
async def claim(body:ClaimIn,request:Request):
    if not body.token: return err('Thiếu mã phiên.',401)
    th=digest(body.token); device=digest(body.device_id) if body.device_id else None; c=conn()
    try:
        c.execute('BEGIN IMMEDIATE')
        if not allow_rate(c,'claim_ip',client_identity(request),60,60): c.rollback(); return err('Quá nhiều yêu cầu từ mạng này. Vui lòng thử lại sau.',429)
        if not allow_rate(c,'claim',th,10,60): c.rollback(); return err('Quá nhiều lần thử nhận key từ phiên này.',429)
        s=c.execute('SELECT * FROM sessions WHERE token_hash=?',(th,)).fetchone()
        if not s or s['expires_at']<int(time.time()): c.rollback(); return err('Phiên đã hết hạn. Hãy lấy link mới.',401)
        if s['device_hash'] and (not device or not hmac.compare_digest(s['device_hash'],device)): c.rollback(); return err('Phiên đã được liên kết với trình duyệt khác.',403)
        if not s['device_hash'] and device: c.execute('UPDATE sessions SET device_hash=? WHERE token_hash=?',(device,th))
        # Retry cùng phiên luôn trả lại key cũ, không tiêu thêm lượt.
        old=c.execute('SELECT key FROM claims WHERE session_hash=?',(th,)).fetchone()
        if old:
            k=c.execute('SELECT points FROM keys WHERE key=?',(old['key'],)).fetchone(); used=c.execute('SELECT COUNT(*) n FROM claims WHERE user_id=? AND day=?',(s['user_id'],now().date().isoformat())).fetchone()['n']
            c.commit(); return {'ok':True,'key':old['key'],'points':k['points'],'used':used,'remaining':max(0,5-used),'reused':True}
        day=now().date().isoformat(); used=c.execute('SELECT COUNT(*) n FROM claims WHERE user_id=? AND day=?',(s['user_id'],day)).fetchone()['n']
        if used>=5: c.rollback(); return err('Bạn đã dùng hết 5 lượt nhận key hôm nay. Hãy quay lại sau 00:00.',429)
        key='QUAZA-'+secrets.token_hex(4).upper()
        c.execute('INSERT INTO keys(key,user_id,points,created_at,status) VALUES(?,?,?,?,?)',(key,s['user_id'],REWARD,now().isoformat(),'issued'))
        c.execute('INSERT INTO claims(user_id,day,session_hash,key,device_hash,created_at) VALUES(?,?,?,?,?,?)',(s['user_id'],day,th,key,device,now().isoformat()))
        c.commit(); return {'ok':True,'key':key,'points':REWARD,'used':used+1,'remaining':4-used,'reused':False}
    except sqlite3.IntegrityError: c.rollback(); return err('Không thể tạo key, vui lòng thử lại.',409)
    except Exception: c.rollback(); return err('Máy chủ bận, vui lòng thử lại.',500)
    finally: c.close()

@app.post('/api/redeem')
async def redeem(body:RedeemIn,request:Request):
    key=body.key.strip().upper(); c=conn()
    try:
        c.execute('BEGIN IMMEDIATE')
        if not verify_signed_request(c, request, await request.body()): c.rollback(); return err('Chữ ký xác thực không hợp lệ hoặc đã được sử dụng.',403)
        if not allow_rate(c,'redeem',str(body.user_id),30,60): c.rollback(); return err('Quá nhiều yêu cầu đổi key.',429)
        row=c.execute('SELECT * FROM keys WHERE key=?',(key,)).fetchone()
        if not row: c.rollback(); return err('Key không tồn tại.',404)
        if row['user_id']!=body.user_id: c.rollback(); return err('Key này thuộc tài khoản Telegram khác.',403)
        if row['status']=='confirmed':
            c.commit(); return {'ok':True,'status':'confirmed','redeem_id':row['redeem_id'],'points':row['points'],'key':key,'already_confirmed':True}
        rid=row['redeem_id'] or secrets.token_urlsafe(18)
        c.execute("UPDATE keys SET status='pending',redeem_id=?,redeemed_at=COALESCE(redeemed_at,?) WHERE key=?",(rid,now().isoformat(),key))
        c.commit(); return {'ok':True,'status':'pending','redeem_id':rid,'points':row['points'],'key':key}
    except Exception: c.rollback(); return err('Lỗi máy chủ, có thể thử lại an toàn.',500)
    finally: c.close()

@app.post('/api/confirm')
async def confirm(body:ConfirmIn,request:Request):
    c=conn()
    try:
        c.execute('BEGIN IMMEDIATE')
        if not verify_signed_request(c, request, await request.body()): c.rollback(); return err('Chữ ký xác thực không hợp lệ hoặc đã được sử dụng.',403)
        if not allow_rate(c,'confirm',str(body.user_id),30,60): c.rollback(); return err('Quá nhiều yêu cầu xác nhận.',429)
        row=c.execute('SELECT * FROM keys WHERE key=?',(body.key.strip().upper(),)).fetchone()
        if not row: c.rollback(); return err('Key không tồn tại.',404)
        if row['user_id']!=body.user_id or row['redeem_id']!=body.redeem_id: c.rollback(); return err('Thông tin giao dịch không khớp.',403)
        if row['status']=='confirmed': c.commit(); return {'ok':True,'status':'confirmed','already_confirmed':True}
        if row['status']!='pending': c.rollback(); return err('Key chưa ở trạng thái pending.',409)
        c.execute("UPDATE keys SET status='confirmed',confirmed_at=? WHERE key=?",(now().isoformat(),body.key.strip().upper()))
        c.commit(); return {'ok':True,'status':'confirmed'}
    except Exception: c.rollback(); return err('Không thể xác nhận, hãy retry.',500)
    finally: c.close()

@app.get('/health')
async def health():
    try:
        c=conn(); c.execute('SELECT 1').fetchone(); c.close()
        return {'ok':True,'service':'QuaZa Get Key','database':'connected','timezone':'Asia/Ho_Chi_Minh'}
    except Exception: return JSONResponse({'ok':False,'database':'error'},status_code=503)

PAGE=r'''<!doctype html><html lang="vi" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#090b18"><meta name="description" content="Cổng nhận key QUAZA AI Premium"><meta name="color-scheme" content="dark light"><title>QUAZA • Premium Key Center</title><style>
:root{color-scheme:dark;--bg:#080b18;--card:#11182beF;--fg:#f7f8ff;--muted:#aeb9d8;--line:#ffffff20;--accent:#9a76ff;--field:#ffffff0b} [data-theme=light]{color-scheme:light;--bg:#eef1ff;--card:#fff;--fg:#17152b;--muted:#626985;--line:#7770a533;--field:#7770a510}*{box-sizing:border-box}body{margin:0;min-height:100vh;padding:22px;display:grid;place-items:center;font-family:Inter,system-ui,Arial;color:var(--fg);background:radial-gradient(ellipse at 18% 0%,#354b9b88,transparent 43%),radial-gradient(ellipse at 90% 75%,#7c269d66,transparent 40%),var(--bg);transition:.3s}.card{width:min(100%,490px);padding:clamp(22px,6vw,34px);border:1px solid var(--line);border-radius:30px;background:var(--card);box-shadow:0 28px 100px #0007;backdrop-filter:blur(22px);animation:rise .55s ease}@keyframes rise{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}.top{display:flex;align-items:center;justify-content:space-between}.logo{width:58px;height:58px;border-radius:19px;display:grid;place-items:center;font-size:29px;background:linear-gradient(135deg,#667aff,#bd59ff);box-shadow:0 8px 32px #866aff66}.theme{border:1px solid var(--line);background:var(--field);color:var(--fg);border-radius:12px;padding:10px 13px}h1{font-size:clamp(25px,6vw,31px);margin:22px 0 8px;letter-spacing:-.8px}.grad{background:linear-gradient(90deg,#8293ff,#d08cff);background-clip:text;color:transparent}.sub{color:var(--muted);line-height:1.65;margin:0 0 24px}.stats{display:flex;gap:11px;margin:22px 0}.stat{flex:1;padding:15px;border-radius:17px;background:var(--field);border:1px solid var(--line)}.stat b{display:block;font-size:22px}.stat small{color:var(--muted)}.btn{width:100%;border:0;border-radius:16px;padding:17px;font-size:16px;font-weight:850;color:white;background:linear-gradient(100deg,#6478ff,#a34dff);cursor:pointer;box-shadow:0 10px 30px #765cff55;transition:.2s}.btn:active{transform:scale(.985)}.btn:disabled{opacity:.6;cursor:wait}.key{display:none;margin-top:18px;padding:18px;border:1px dashed #8f8cff;border-radius:17px;background:#7771ff13;text-align:center}.key strong{display:block;font-size:clamp(20px,5vw,25px);letter-spacing:1px;margin:8px 0 15px;color:#aeb7ff;overflow-wrap:anywhere}.btn:focus-visible,.theme:focus-visible,.copy:focus-visible{outline:3px solid #b7a4ff;outline-offset:3px}.copy{border:1px solid #777cff;color:var(--fg);background:#777cff20;padding:11px 20px;border-radius:11px;font-weight:750}.error{color:#ff829d;margin:13px 0;min-height:20px}.notice{margin-top:17px;color:var(--muted);font-size:13px;line-height:1.7}.footer{text-align:center;color:var(--muted);opacity:.65;font-size:11px;margin-top:25px;letter-spacing:1.3px}@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}.back{display:inline-block;margin-top:13px;color:#aeb7ff;text-decoration:none;font-weight:700}
</style></head><body><main class="card"><div class="top"><div class="logo">✦</div><button class="theme" id="theme" aria-label="Đổi giao diện">☀️ / 🌙</button></div><h1>QuaZa AI <span class="grad">PREMIUM</span></h1><p class="sub">TRUNG TÂM NHẬN KEY • Phiên được liên kết với tài khoản Telegram đã yêu cầu.</p><div class="stats"><div class="stat"><b>5 lượt</b><small>Tối đa mỗi ngày</small></div><div class="stat"><b>@@POINTS@@</b><small>Điểm / key</small></div></div><button class="btn" id="claim">✦ &nbsp; LẤY KEY NGAY</button><div class="error" id="error">@@ERROR@@</div><section class="key" id="result"><small>KEY CỦA BẠN</small><strong id="key"></strong><button class="copy" id="copy">COPY KEY</button><br><a class="back" href="https://t.me/quazaainotification">QUAY LẠI TELEGRAM ↗</a></section><p class="notice">Sau khi nhận key, quay lại bot và nhập <b>/key QUAZA-XXXXXXXX</b>. Mỗi phiên chỉ cấp một key; tải lại trang không tạo key mới.</p><div class="footer">QUAZA AI · PREMIUM KEY CENTER</div></main><script>
const token=new URLSearchParams(location.hash.slice(1)).get('token')||'',btn=document.getElementById('claim'),err=document.getElementById('error');history.replaceState(null,'',location.pathname+location.search);if(!token){err.textContent='Thiếu liên kết phiên. Hãy quay lại Telegram và gửi /getkey để tạo link mới.';btn.disabled=true;}let device=localStorage.getItem('quaza_device_id');if(!device){device=(crypto.randomUUID?crypto.randomUUID():('qz-'+Date.now()+'-'+Math.random().toString(36).slice(2)));localStorage.setItem('quaza_device_id',device)}document.getElementById('theme').onclick=()=>{const e=document.documentElement;e.dataset.theme=e.dataset.theme==='dark'?'light':'dark';localStorage.setItem('quaza_theme',e.dataset.theme)};document.documentElement.dataset.theme=localStorage.getItem('quaza_theme')||'dark';btn.onclick=async()=>{btn.disabled=true;btn.textContent='ĐANG XỬ LÝ...';err.textContent='';try{const r=await fetch('/api/claim',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token,device_id:device})});let d={};try{d=await r.json()}catch{}if(!r.ok||!d.ok)throw Error(d.error||('Máy chủ trả lỗi HTTP '+r.status));if(!d.key)throw Error('Máy chủ chưa trả mã key. Hãy thử lại.');document.getElementById('key').textContent=d.key;document.getElementById('result').style.display='block';btn.textContent=d.reused?'KEY ĐÃ CÓ — LẤY LẠI':'LẤY KEY THÀNH CÔNG ✓';err.textContent='Thành công! Sao chép key và gửi lệnh /key trong bot Telegram.';}catch(e){err.textContent=e.message;btn.textContent='THỬ LẠI';btn.disabled=false}};document.getElementById('copy').onclick=async()=>{const v=document.getElementById('key').textContent;try{await navigator.clipboard.writeText(v);document.getElementById('copy').textContent='ĐÃ COPY ✓'}catch{err.textContent='Không copy tự động được. Hãy nhấn giữ key để sao chép.'}};
</script></body></html>'''.replace('@@POINTS@@',str(REWARD))
