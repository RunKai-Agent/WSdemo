"""Single-account demo authentication. Credentials and opaque sessions stay server-side."""
import hashlib,hmac,json,os,secrets,sqlite3,time
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel,Field

router=APIRouter()
COOKIE='biaozheng_session'
ITERATIONS=600_000
ABSOLUTE=8*3600
IDLE=30*60

def enabled():return os.getenv('BIAOZHENG_DEPLOYMENT')=='1' or os.getenv('BIAOZHENG_TESTING')!='1' or os.getenv('BIAOZHENG_FORCE_AUTH')=='1'
def directory():
 from backend.db import database
 return Path(database.DATA_DIR)
def credentials():
 path=directory()/'demo-auth.json'
 try:
  if path.is_symlink() or path.stat().st_mode&0o077:raise ValueError('permissions')
  value=json.loads(path.read_text());algorithm,count,salt,digest=value['password_hash'].split('$')
  if algorithm!='pbkdf2_sha256' or int(count)<ITERATIONS or len(bytes.fromhex(salt))<16 or len(bytes.fromhex(digest))!=32 or not isinstance(value['username'],str) or not value['username'] or not value.get('generation'):raise ValueError('format')
  return value
 except (OSError,ValueError,KeyError):raise RuntimeError('登录未配置，请在服务器运行账号配置命令') from None
def origin():
 value=os.getenv('BIAOZHENG_PUBLIC_ORIGIN','').rstrip('/');url=urlsplit(value)
 local=url.hostname in ('localhost','127.0.0.1','::1') and os.getenv('BIAOZHENG_ALLOW_HTTP_LOCAL')=='1'
 if not url.hostname or url.path or url.query or url.fragment or url.username or (url.scheme!='https' and not (url.scheme=='http' and local)):raise RuntimeError('请配置有效的HTTPS访问地址或明确启用本机隧道地址')
 return value
def connect():
 directory().mkdir(parents=True,exist_ok=True)
 path=directory()/'demo-auth.sqlite'
 if path.is_symlink():raise RuntimeError('invalid_auth_store')
 from backend.db.database import ClosingConnection
 c=sqlite3.connect(path,timeout=10,factory=ClosingConnection);c.row_factory=sqlite3.Row
 os.chmod(path,0o600)
 return c
def initialize():
 if not enabled():return
 credentials();origin()
 with connect() as c:
  c.executescript('CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,csrf TEXT NOT NULL,generation TEXT NOT NULL,created REAL NOT NULL,last_seen REAL NOT NULL);CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY,failures INTEGER NOT NULL,last_at REAL NOT NULL);')
def password_hash(password):
 salt=secrets.token_bytes(16);digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,ITERATIONS)
 return f'pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}'
def verify(password,value):
 _,count,salt,digest=value.split('$');actual=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),int(count))
 return hmac.compare_digest(actual,bytes.fromhex(digest))
def fingerprint(value):return hashlib.sha256(value.encode()).hexdigest()
def session(request):
 raw=request.cookies.get(COOKIE,'')
 if not raw or len(raw)>128:return None
 now=time.time()
 with connect() as c:
  r=c.execute('SELECT * FROM sessions WHERE token=?',(fingerprint(raw),)).fetchone()
  if not r:return None
  if now-r['created']>ABSOLUTE or now-r['last_seen']>IDLE or r['generation']!=credentials()['generation']:
   c.execute('DELETE FROM sessions WHERE token=?',(fingerprint(raw),));return None
  c.execute('UPDATE sessions SET last_seen=? WHERE token=?',(now,r['token']))
  return dict(r)
def check_origin(request):
 if request.headers.get('origin')!=origin():raise HTTPException(403,'请求来源无效')
def sanitize(value):
 private={'instruction','system_prompt','context_json','response_json','normal_explanations','tool_history','actions','system','prompt_template','rules_key','input_rules_key','rule_version','rule_config','agent_engine_version','engine_version','trace'}
 if isinstance(value,dict):return {k:sanitize(v) for k,v in value.items() if k not in private}
 if isinstance(value,list):return [sanitize(v) for v in value]
 return value

class Login(BaseModel):
 username:str=Field(min_length=1,max_length=100)
 password:str=Field(min_length=1,max_length=1024)

@router.post('/api/auth/login')
def login(body:Login,request:Request):
 if not enabled():raise HTTPException(404)
 check_origin(request);config=credentials();now=time.time();ip=request.client.host if request.client else 'unknown'
 keys=[fingerprint('ip:'+ip),'account']
 with connect() as c:
  c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM attempts WHERE last_at<?',(now-900,));c.execute('DELETE FROM sessions WHERE created<? OR last_seen<?',(now-ABSOLUTE,now-IDLE))
  rows={r['key']:r['failures'] for r in c.execute('SELECT * FROM attempts WHERE key IN (?,?)',keys)}
  if rows.get(keys[0],0)>=5 or rows.get('account',0)>=20:raise HTTPException(429,'登录尝试过多，请15分钟后重试')
  valid=verify(body.password,config['password_hash']) and hmac.compare_digest(body.username.encode(),config['username'].encode())
  if not valid:
   for key in keys:c.execute('INSERT INTO attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET failures=failures+1,last_at=excluded.last_at',(key,now))
   c.commit();raise HTTPException(401,'账号或密码错误')
  for key in keys:c.execute('DELETE FROM attempts WHERE key=?',(key,))
  if request.cookies.get(COOKIE):c.execute('DELETE FROM sessions WHERE token=?',(fingerprint(request.cookies[COOKIE]),))
  raw=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
  c.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',(fingerprint(raw),csrf,config['generation'],now,now))
 response=JSONResponse({'authenticated':True,'username':config['username'],'csrf_token':csrf,'diagnostics':False})
 response.set_cookie(COOKIE,raw,max_age=ABSOLUTE,httponly=True,secure=origin().startswith('https:'),samesite='strict',path='/')
 return response

@router.get('/api/auth/session')
def current(request:Request):
 if not enabled():return {'authenticated':True,'diagnostics':True,'username':'本地测试','csrf_token':''}
 r=session(request)
 if not r:return {'authenticated':False,'diagnostics':False}
 return {'authenticated':True,'username':credentials()['username'],'csrf_token':r['csrf'],'diagnostics':False}

@router.post('/api/auth/logout')
def logout(request:Request):
 with connect() as c:c.execute('DELETE FROM sessions WHERE token=?',(fingerprint(request.cookies.get(COOKIE,'')),))
 response=JSONResponse({'authenticated':False});response.delete_cookie(COOKIE,path='/',secure=origin().startswith('https:'),httponly=True,samesite='strict');return response

async def protect(request,call_next):
 if not enabled():return await call_next(request)
 path=request.url.path
 try:
  expected=urlsplit(origin()).netloc
  if request.headers.get('host')!=expected:return JSONResponse({'detail':'访问地址无效'},status_code=400)
  if path in ('/docs','/redoc','/openapi.json') or any(p.startswith('.') for p in path.split('/') if p) or path.endswith('.map'):return JSONResponse({'detail':'不存在'},status_code=404)
  if path.startswith('/static/') and Path(path).suffix.lower() not in ('.png','.jpg','.jpeg','.svg','.ico','.woff','.woff2'):return JSONResponse({'detail':'不存在'},status_code=404)
  if path.startswith('/workspace/') and not (path.startswith('/workspace/assets/') and Path(path).suffix.lower() in ('.js','.mjs','.css','.png','.jpg','.svg','.ico','.woff','.woff2','.wasm')):return JSONResponse({'detail':'不存在'},status_code=404)
  exempt=path in ('/','/api/auth/login','/api/auth/session') or path.startswith(('/workspace/assets/','/static/'))
  if not exempt:
   r=session(request)
   if not r:return JSONResponse({'detail':'请先登录'},status_code=401)
   request.state.demo_session=r
   if request.method not in ('GET','HEAD','OPTIONS'):
    check_origin(request)
    if not hmac.compare_digest(request.headers.get('x-csrf-token','').encode(),r['csrf'].encode()):raise HTTPException(403,'登录状态已变化，请刷新后重试')
   if (path.startswith('/api/runs/') and ('/models/' in path or '/tools/' in path)) or (path.startswith('/api/reports/') and path.endswith('/snapshot')):return JSONResponse({'detail':'内部诊断不对外提供'},status_code=403)
  response=await call_next(request)
  if path=='/api/health' and response.status_code==200:response=JSONResponse({'status':'ok'})
  elif response.headers.get('content-type','').startswith('application/json'):
   body=b''.join([chunk async for chunk in response.body_iterator]);value=sanitize(json.loads(body));headers={k:v for k,v in response.headers.items() if k.lower() not in ('content-length','content-type')}
   response=JSONResponse(value,status_code=response.status_code,headers=headers)
  response.headers.setdefault('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
  response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff';response.headers['Referrer-Policy']='same-origin';response.headers['X-Frame-Options']='DENY'
  return response
 except HTTPException as exc:return JSONResponse({'detail':exc.detail},status_code=exc.status_code)
 except RuntimeError:return JSONResponse({'detail':'登录服务未正确配置，请联系管理员'},status_code=503)
