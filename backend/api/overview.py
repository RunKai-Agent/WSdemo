from fastapi import APIRouter,HTTPException,Query
from backend.overview import service
router=APIRouter()
def invoke(fn,*args):
 try:return fn(*args)
 except LookupError:raise HTTPException(404,'项目或比较记录不存在。')
 except service.Changed as exc:raise HTTPException(409,str(exc))
 except Exception:raise HTTPException(503,'总览暂时无法加载，请稍后刷新。') from None
@router.get('/api/cases/{case_id}/overview')
def overview(case_id:str,offset:int=Query(0,ge=0),limit:int=Query(5,ge=1,le=10)):
 return invoke(service.overview,case_id,offset,limit)
@router.get('/api/cases/{case_id}/overview/quotes/{ref}')
def quote_rows(case_id:str,ref:str,snapshot_ref:str,offset:int=Query(0,ge=0),limit:int=Query(10,ge=1,le=10)):
 return invoke(service.rows,case_id,ref,snapshot_ref,offset,limit)
