"""Fixed local demo assets and read-only case analytics; no model calls."""
import asyncio,hashlib,io,json,threading
from collections import Counter
from pathlib import Path
from fastapi import APIRouter,HTTPException,UploadFile
from fastapi.responses import FileResponse
from backend.config import ROOT
from backend.db import db
from backend.api import routes,p3,reviews

router=APIRouter()
ASSETS=ROOT/'artifacts/demo'
IMPORT_LOCK=asyncio.Lock()
BACKUP_LOCK=threading.Lock()
WHOLEDEMO_LOT='__whole_project__'


def install(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS demo_cases(demo_key TEXT PRIMARY KEY,case_id TEXT UNIQUE NOT NULL,manifest_hash TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS demo_materials(case_id TEXT NOT NULL,name TEXT NOT NULL,file_id TEXT NOT NULL,origin TEXT NOT NULL,PRIMARY KEY(case_id,name));
    ''')


def manifest():
    try:
        data=json.loads((ASSETS/'manifest.json').read_text(encoding='utf-8'))
        if data['key']!='anonymized-response-v1':raise ValueError()
        for item in data['files']:
            path=ASSETS/item['name']
            if path.name!=item['name'] or path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:
                raise ValueError()
        return data
    except (OSError,ValueError,KeyError,TypeError):
        raise HTTPException(503,'脱敏演示材料尚未准备或完整性检查失败')


@router.get('/api/demo/catalog')
def catalog():
    data=manifest()
    with db() as c:
        install(c)
        row=c.execute('SELECT case_id FROM demo_cases WHERE demo_key=?',(data['key'],)).fetchone()
        case=c.execute('SELECT id,name FROM cases WHERE id=? AND NOT EXISTS (SELECT 1 FROM deleted_cases WHERE case_id=?)',(row['case_id'],row['case_id'])).fetchone() if row else None
    return {'key':data['key'],'title':data['title'],'description':data['description'],'notice':data['source_notice'],'case_id':case['id'] if case else None,'case_name':case['name'] if case else None,
            'files':[{k:x[k] for k in ('name','origin','role')} for x in data['files']],
            'expected':data.get('expected',{}),'downloads':{'docx':'/api/demo/download/docx','text':'/api/demo/download/text','audit':'/api/demo/download/audit'}}


@router.get('/api/demo/download/{format}')
def download(format:str):
    data=manifest()
    names={'docx':'标书_脱敏演示版.docx','text':'标书_脱敏演示版.txt','audit':'脱敏处理记录.json'}
    if format not in names:raise HTTPException(404,'文件不存在')
    path=ASSETS/names[format]
    if path.is_symlink() or not path.is_file():raise HTTPException(404,'文件不存在')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=data.get('exports',{}).get(format,{}).get('sha256'):
        raise HTTPException(409,'脱敏导出文件完整性检查失败')
    return FileResponse(path,filename=names[format])


def backup_once():
    from backend.db import database
    with BACKUP_LOCK:
        folder=Path(database.DATA_DIR)/'backups';folder.mkdir(exist_ok=True)
        target=folder/'before-demo-import.sqlite'
        if target.exists():return
        import sqlite3
        from contextlib import closing
        with db() as source,closing(sqlite3.connect(target)) as dest:
            source.backup(dest)


def bind_lot(case_id,file_id):
    """Demo cases compare within one project-wide lot; bind explicitly, never assume."""
    from backend.api.s8_records import DocumentLot,bind_document_lot
    try:bind_document_lot(case_id,DocumentLot(file_id=file_id,lot_id=WHOLEDEMO_LOT))
    except HTTPException:raise


async def import_item(case_id,item):
    with db() as c:
        old=c.execute('SELECT file_id FROM demo_materials WHERE case_id=? AND name=?',(case_id,item['name'])).fetchone()
    if old:return old['file_id']
    with db() as c:
        row=c.execute('SELECT id FROM files WHERE case_id=? AND name=? AND sha=? ORDER BY rowid DESC LIMIT 1',(case_id,item['name'],item['sha256'])).fetchone()
    if not row:
        raw=(ASSETS/item['name']).read_bytes()
        result=await routes.upload(case_id,[UploadFile(io.BytesIO(raw),filename=item['name'])])
        if result[0].get('error'):raise HTTPException(409,result[0]['error'])
        with db() as c:
            row=c.execute('SELECT id FROM files WHERE case_id=? AND name=? AND sha=? ORDER BY rowid DESC LIMIT 1',(case_id,item['name'],item['sha256'])).fetchone()
    fid=row['id']
    p3.update_role(case_id,fid,p3.MaterialRole(role=item['role'],bidder_id=item['bidder_id'],quote_basis='unit_price' if item['role']=='quote' else None))
    if item['role'] in ('bid','quote'):bind_lot(case_id,fid)
    with db() as c:c.execute('INSERT INTO demo_materials VALUES(?,?,?,?)',(case_id,item['name'],fid,item['origin']))
    return fid


@router.post('/api/demo/import')
async def import_demo():
    async with IMPORT_LOCK:
        data=manifest();backup_once()
        fingerprint=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        with db() as c:
            install(c)
            old=c.execute('SELECT * FROM demo_cases WHERE demo_key=?',(data['key'],)).fetchone()
            alive=bool(old and c.execute('SELECT 1 FROM cases WHERE id=? AND NOT EXISTS (SELECT 1 FROM deleted_cases WHERE case_id=?)',(old['case_id'],old['case_id'])).fetchone())
        if old and not alive:
            with db() as c:c.execute('DELETE FROM demo_cases WHERE demo_key=?',(data['key'],))
            old=None
        if old and old['manifest_hash']!=fingerprint:raise HTTPException(409,'演示材料已变更，请保留旧案件并更新案例版本')
        if old:cid=old['case_id']
        else:
            cid=routes.create({'name':data['title']})['id']
            with db() as c:c.execute('INSERT INTO demo_cases VALUES(?,?,?)',(data['key'],cid,fingerprint))
            routes.set_project_lot_scope(cid,{'mode':'single','lot_id':WHOLEDEMO_LOT})
        for item in data['files']:
            if item['origin']!='synthetic_supplement':await import_item(cid,item)
        from backend.api.p3 import latest_screen
        current=latest_screen(cid)
        if not current['result'] or current['stale']:
            try:p3.run_screen(cid)
            except InterruptedError as exc:raise HTTPException(409,str(exc))
        return {'case_id':cid,'replayed':bool(old),'notice':data['source_notice']}


@router.post('/api/cases/{case_id}/demo/supplement')
async def add_supplement(case_id:str):
    async with IMPORT_LOCK:
        data=manifest()
        with db() as c:
            install(c)
            if not c.execute('SELECT 1 FROM demo_cases WHERE case_id=?',(case_id,)).fetchone():raise HTTPException(404,'不是内置演示案件')
            present=c.execute('SELECT 1 FROM demo_materials WHERE case_id=? AND name=?',(case_id,data['supplement_name'])).fetchone()
        item=next(x for x in data['files'] if x['name']==data['supplement_name'])
        await import_item(case_id,item)
        try:result=p3.run_screen(case_id)
        except InterruptedError as exc:raise HTTPException(409,str(exc))
        return {'material_revision':result['material_revision'],'replayed':bool(present)}


@router.get('/api/cases/{case_id}/analytics')
def analytics(case_id:str):
    """Read-only overview: counts, quote pairs with aligned items, text coverage numbers."""
    from backend.api.p3 import latest_screen
    from backend.s9.results import summary
    latest=latest_screen(case_id)
    result=latest['result'] or {};groups=result.get('results',[])
    with db() as c:
        install(c)
        demo=c.execute('SELECT 1 FROM demo_cases WHERE case_id=?',(case_id,)).fetchone()
        origins={r['file_id']:r['origin'] for r in c.execute('SELECT file_id,origin FROM demo_materials WHERE case_id=?',(case_id,))}
        files={r['id']:{'id':r['id'],'name':r['name'],'role':r['role'],'bidder_id':r['bidder_id']} for r in c.execute('SELECT f.id,f.name,m.role,m.bidder_id FROM files f LEFT JOIN document_metadata m ON m.file_id=f.id WHERE f.case_id=?',(case_id,))}
    findings=reviews.case_findings(case_id)['findings']
    quote_pairs=[];text_pairs=[]
    for group in groups:
        a=files.get(group.get('inputs',{}).get('a'),{});b=files.get(group.get('inputs',{}).get('b'),{})
        contract=summary(group);state=contract.get('state')
        pair={'a':a.get('bidder_id',''),'b':b.get('bidder_id',''),'status':group.get('status'),'state':state,'label':contract.get('label'),'coverage':group.get('coverage',{}),'evidence_ids':group.get('evidence_ids',[])}
        if group.get('tool')=='analyze_quote_pattern':
            metrics=group.get('metrics',{})
            items=[{k:i.get(k) for k in ('key','a_amount','b_amount','a_source','b_source','ratio','difference','unit','a_quantity','b_quantity')} for i in metrics.get('items',[])]
            quote_pairs.append({**pair,'items':items,'ratio_median':metrics.get('ratio_median'),'matched_count':metrics.get('matched_count'),'excluded_entries':metrics.get('excluded_entries'),
                                'patterns':[p for x in group.get('findings_candidates',[]) for p in x.get('patterns',[])]})
        if group.get('tool')=='compare_documents':
            metrics=group.get('metrics',{})
            sides={side:{'raw_coverage':(metrics.get(side) or {}).get('raw_coverage'),'non_template_coverage':(metrics.get(side) or {}).get('non_template_coverage'),'effective_characters':(metrics.get(side) or {}).get('effective_characters')} for side in ('a','b')}
            text_pairs.append({**pair,'sides':sides,'candidate_count':contract.get('candidate_count'),'content_groups':len(result.get('text_content_groups',[]))})
    quote_pairs.sort(key=lambda p:(not bool(p['patterns']),p['a'],p['b']))
    review_counts=Counter()
    for f in findings:
        review_counts['stale' if f['stale'] else (f['reviews'][-1]['decision'] if f['reviews'] else 'pending')]+=1
    return {'case_id':case_id,'material_revision':result.get('material_revision'),'stale':latest['stale'],'is_demo':bool(demo),
            'source_notice':'原文脱敏材料与合成对照情节独立标注；不对原单位作异常判断。' if demo else '',
            'counts':{'materials':len(files),'bidders':len({f['bidder_id'] for f in files.values() if f.get('bidder_id')}),'findings':len(findings),
                      'explained':sum(1 for f in findings if f['status']=='explained' and not f['stale']),'evidence':len({eid for g in groups for eid in g.get('evidence_ids',[])})},
            'material_roles':dict(Counter(f.get('role') or 'unconfirmed' for f in files.values())),
            'material_origins':dict(Counter(origins.get(f['id'],'user_material') for f in files.values())),
            'finding_types':dict(Counter(f['kind'] for f in findings)),'reviews':dict(review_counts),
            'tool_states':dict(Counter(summary(g).get('label') or '未执行' for g in groups)),
            'quote_pairs':quote_pairs,'text_pairs':text_pairs,'warnings':result.get('warnings',[])}
