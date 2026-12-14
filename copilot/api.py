import os
import secrets
from contextlib import asynccontextmanager
from uuid import UUID
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
import httpx
from .store import PostgresStore, Conflict, NotFound
from .diagnosis import SapClient
from .workflow import Copilot, build_graph

class Investigation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    order_id: str=Field(min_length=1,max_length=80,pattern=r'^[A-Za-z0-9_-]+$')

class Review(BaseModel):
    model_config=ConfigDict(extra='forbid')
    approved: StrictBool
    reviewer: str=Field(min_length=1,max_length=120)
    reason: str=Field(min_length=1,max_length=1000)
    @field_validator('reviewer','reason')
    @classmethod
    def nonblank(cls,v):
        if not v.strip(): raise ValueError('Must not be blank')
        return v.strip()


def create_app(service=None, reviewer_key=None):
    @asynccontextmanager
    async def lifespan(app):
        if service is not None:
            app.state.service=service
            app.state.reviewer_key=reviewer_key
            yield
            return
        from langgraph.checkpoint.postgres import PostgresSaver
        dsn=os.environ['DATABASE_URL']; key=os.environ['REVIEWER_KEY']
        if not key.strip(): raise RuntimeError('REVIEWER_KEY must be nonempty')
        store=PostgresStore(dsn); store.setup()
        with PostgresSaver.from_conn_string(dsn) as saver, httpx.Client(base_url=os.environ['SAP_URL'],timeout=3.0) as client:
            saver.setup()
            app.state.service=Copilot(store,build_graph(store,SapClient(client),saver))
            app.state.reviewer_key=key
            yield
    app=FastAPI(title='Order Exception Copilot',version='1.0.0',lifespan=lifespan)
    @app.get('/health')
    def health(): return {'status':'ok'}
    @app.post('/cases',status_code=201)
    def start(body:Investigation,request:Request):
        return request.app.state.service.start(body.order_id)
    @app.get('/cases/{case_id}')
    def get(case_id:UUID,request:Request):
        try: return request.app.state.service.store.get(str(case_id))
        except NotFound: raise HTTPException(404,'Case not found')
    @app.post('/cases/{case_id}/review')
    def review(case_id:UUID,body:Review,request:Request,x_reviewer_key:str=Header(default='')):
        key=request.app.state.reviewer_key
        if not key or not secrets.compare_digest(x_reviewer_key.encode(),key.encode()):
            raise HTTPException(403,'Reviewer authorization required')
        try: return request.app.state.service.review(str(case_id),body.model_dump())
        except NotFound: raise HTTPException(404,'Case not found')
        except Conflict as e: raise HTTPException(409,str(e))
    return app

app=create_app()
