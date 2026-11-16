"""Prevent user writes racing an active demo preparation task."""
import sqlite3
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from backend.db import db
from .service import guard

async def protect_preparing_demo(request,call_next):
 if request.method in ('GET','HEAD','OPTIONS'):return await call_next(request)
 parts=request.url.path.strip('/').split('/');case_id=None
 try:
  if len(parts)>=3 and parts[:2]==['api','cases']:
   case_id=parts[2]
   if len(parts)>=4 and parts[3]=='demo':return await call_next(request)
  elif len(parts)>=3 and parts[0]=='api' and parts[1] in ('files','finding-versions'):
   table='files' if parts[1]=='files' else 'case_finding_versions'
   with db() as c:row=c.execute(f'SELECT case_id FROM {table} WHERE id=?',(parts[2],)).fetchone()
   case_id=row[0] if row else None
  if case_id:guard(case_id)
 except HTTPException as exc:return JSONResponse({'detail':exc.detail},status_code=exc.status_code)
 except sqlite3.OperationalError:return JSONResponse({'detail':'数据库暂时繁忙，请稍后重试。'},status_code=503)
 return await call_next(request)
