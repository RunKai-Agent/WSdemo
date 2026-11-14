import sqlite3
from fastapi import APIRouter,HTTPException
from backend.s9 import jobs
router=APIRouter()

def invoke(fn,*args,**kwargs):
 try:return fn(*args,**kwargs)
 except sqlite3.OperationalError:raise HTTPException(503,'数据库繁忙，请稍后重试')
 except LookupError as exc:raise HTTPException(404,str(exc))
 except ValueError as exc:raise HTTPException(409,str(exc))

@router.post('/api/cases/{case_id}/screen/jobs',status_code=202)
def create(case_id:str):
 job=invoke(jobs.create,case_id)
 return invoke(jobs.get,case_id,job)

@router.get('/api/cases/{case_id}/screen/jobs/latest')
def latest(case_id:str):return invoke(jobs.latest,case_id)

@router.get('/api/cases/{case_id}/screen/jobs/{job_id}')
def status(case_id:str,job_id:str):return invoke(jobs.get,case_id,job_id)

@router.get('/api/cases/{case_id}/screen/jobs/{job_id}/result')
def result(case_id:str,job_id:str):
 row=invoke(jobs.get,case_id,job_id,include_result=True)
 if not row['result_available']:raise HTTPException(409,'任务未完成或材料已变化')
 result=row['result']
 from backend.tools.operator_details import present
 if result.get('assessment'):result['presentation']=present(result)
 return result

@router.post('/api/cases/{case_id}/screen/jobs/{job_id}/cancel')
def cancel(case_id:str,job_id:str):return invoke(jobs.cancel,case_id,job_id)

@router.post('/api/cases/{case_id}/screen/jobs/{job_id}/resume',status_code=202)
def resume(case_id:str,job_id:str):return invoke(jobs.resume,case_id,job_id)


@router.get('/api/cases/{case_id}/screen/jobs/{job_id}/groups')
def groups(case_id:str,job_id:str,offset:int=0,limit:int=50):return invoke(jobs.groups_progress,case_id,job_id,offset,limit)
