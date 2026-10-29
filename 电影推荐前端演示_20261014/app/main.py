"""Local interactive prototype. Identity selection is a demo, not authentication."""
import json
import os
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import engine as e

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')
p = Path(os.getenv('DATABASE_PATH','data/memory.db'))
DB_PATH = p if p.is_absolute() else ROOT / p

@contextmanager
def connection():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        with db: yield db
    finally: db.close()

def initialize_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connection() as db:
        db.executescript((ROOT/'app'/'schema.sql').read_text(encoding='utf-8'))
        db.executescript(e.SCHEMA)

@asynccontextmanager
async def lifespan(app):
    initialize_database()
    yield

app = FastAPI(title='映迹 · 对话记忆交互原型',version='0.2.0',lifespan=lifespan)
app.mount('/static',StaticFiles(directory=ROOT/'frontend'),name='static')

class SessionInput(BaseModel):
    continue_session_id: str | None = None
class MessageInput(BaseModel):
    content: str = Field(min_length=1,max_length=2000)
    request_id: str = Field(min_length=1,max_length=100)
class FactInput(BaseModel):
    session_id: str
    kind: str
    target: str
    predicate: str
class StatusInput(BaseModel):
    status: Literal['active','paused']

class ExtractInput(BaseModel):
    session_id: str
    content: str = Field(min_length=1,max_length=2000)

class ExtractedFact(BaseModel):
    kind: str
    target: str
    predicate: str

class BatchFactInput(BaseModel):
    session_id: str
    source: str = Field(min_length=1,max_length=2000)
    facts: list[ExtractedFact] = Field(min_length=1,max_length=30)

def session(db,user,sid):
    result=e.rows(db,'SELECT * FROM v1_sessions WHERE id=? AND user_id=?',(sid,user))
    if not result: raise HTTPException(404,'会话不存在')
    return result[0]
def fact(db,user,mid):
    result=e.rows(db,'SELECT * FROM v1_memories WHERE id=? AND user_id=?',(mid,user))
    if not result: raise HTTPException(404,'记忆不存在')
    return result[0]

@app.get('/api/health')
def health():
    with connection() as db: count=db.execute('SELECT COUNT(*) FROM v1_memories').fetchone()[0]
    return dict(status='ok',database='sqlite',memory_count=count,mode='demo',model_connected=False,stage='interactive-prototype')

@app.get('/api/v1/{user}/state')
def state(user: Literal['demo','guest']):
    with connection() as db:
        return dict(memories=e.memories(db,user),sessions=e.rows(db,'SELECT * FROM v1_sessions WHERE user_id=? ORDER BY created_at DESC',(user,)),changes=e.rows(db,'SELECT * FROM v1_changes WHERE user_id=? ORDER BY id DESC LIMIT 30',(user,)),movies=e.MOVIES,genres=e.GENRES)

@app.post('/api/v1/{user}/sessions')
def new_session(user: Literal['demo','guest'],body: SessionInput):
    with connection() as db:
        task=session(db,user,body.continue_session_id)['task_id'] if body.continue_session_id else None
        return e.create_session(db,user,task)

@app.get('/api/v1/{user}/sessions/{sid}')
def get_session(user: Literal['demo','guest'],sid:str,last_n:int | None = Query(default=None,ge=1,le=200)):
    with connection() as db:
        s=session(db,user,sid)
        if last_n is None:
            messages=e.rows(db,'SELECT * FROM v1_messages WHERE session_id=? AND user_id=? ORDER BY rowid',(sid,user))
        else:
            # A demo turn is a user/assistant pair. Bound the query before decoding payloads.
            messages=e.rows(db,'SELECT * FROM v1_messages WHERE session_id=? AND user_id=? ORDER BY rowid DESC LIMIT ?',(sid,user,last_n*2+1))
            has_more=len(messages)>last_n*2
            messages=list(reversed(messages[:last_n*2]))
        for m in messages: m['payload']=json.loads(m['payload'])
        result=dict(session=s,messages=messages)
        if last_n is not None: result['has_more']=has_more
        return result

@app.post('/api/v1/{user}/sessions/{sid}/messages')
def message(user: Literal['demo','guest'],sid:str,body:MessageInput):
    if not body.content.strip(): raise HTTPException(422,'请输入消息')
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        try: return e.chat(db,user,session(db,user,sid),body.content.strip(),body.request_id)
        except ValueError as exc: raise HTTPException(422,str(exc))

@app.delete('/api/v1/{user}/sessions/{sid}')
def delete_session(user: Literal['demo','guest'],sid:str):
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        current=session(db,user,sid)
        # Keep saved facts and their original source text, without dangling message links.
        db.execute('UPDATE v1_memories SET source_id=NULL WHERE user_id=? AND source_id IN (SELECT id FROM v1_messages WHERE user_id=? AND session_id=?)',(user,user,sid))
        db.execute('DELETE FROM v1_messages WHERE user_id=? AND session_id=?',(user,sid))
        db.execute('DELETE FROM v1_sessions WHERE user_id=? AND id=?',(user,sid))
        shared=db.execute('SELECT 1 FROM v1_sessions WHERE user_id=? AND task_id=?',(user,current['task_id'])).fetchone()
        if not shared:
            db.execute("UPDATE v1_memories SET status='expired',updated_at=? WHERE user_id=? AND task_id=? AND kind='temporary' AND status IN ('active','paused')",(e.now(),user,current['task_id']))
        return dict(ok=True)

@app.post('/api/v1/{user}/memories')
def add_memory(user: Literal['demo','guest'],body:FactInput):
    with connection() as db:
        s=session(db,user,body.session_id)
        try:
            e.validate_fact(body.kind,body.target,body.predicate)
            mid,action=e.save_fact(db,user,s,body.kind,body.target,body.predicate,'用户在记忆管理页手动添加')
            return dict(id=mid,action=action)
        except ValueError as exc: raise HTTPException(422,str(exc))

@app.post('/api/v1/{user}/memories/extract')
def extract_memories(user: Literal['demo','guest'],body:ExtractInput):
    with connection() as db:
        session(db,user,body.session_id)
        facts=[]
        for kind,target,predicate in e.extract(body.content,[]):
            try: e.validate_fact(kind,target,predicate)
            except ValueError: continue
            facts.append(dict(kind=kind,target=target,predicate=predicate,content=e.description(kind,target,predicate)))
        return dict(facts=facts)

@app.post('/api/v1/{user}/memories/batch')
def save_extracted_memories(user: Literal['demo','guest'],body:BatchFactInput):
    with connection() as db:
        s=session(db,user,body.session_id)
        extracted=set(e.extract(body.source,[]))
        try:
            # Validate the entire selection before writing any memory.
            for f in body.facts:
                e.validate_fact(f.kind,f.target,f.predicate)
                if (f.kind,f.target,f.predicate) not in extracted:
                    raise ValueError('输入已变化，请重新提取记忆后保存')
            saved=[]
            for f in body.facts:
                mid,action=e.save_fact(db,user,s,f.kind,f.target,f.predicate,body.source)
                saved.append(dict(id=mid,action=action))
            return dict(saved=saved)
        except ValueError as exc: raise HTTPException(422,str(exc))

@app.put('/api/v1/{user}/memories/{mid}')
def edit_memory(user: Literal['demo','guest'],mid:str,body:FactInput):
    with connection() as db:
        old=fact(db,user,mid); s=session(db,user,body.session_id)
        try: e.validate_fact(body.kind,body.target,body.predicate)
        except ValueError as exc: raise HTTPException(422,str(exc))
        db.execute("UPDATE v1_memories SET status='retracted',updated_at=? WHERE id=?",(e.now(),mid))
        e.change(db,user,mid,'retracted')
        fid,action=e.save_fact(db,user,s,body.kind,body.target,body.predicate,'用户在记忆管理页手动修正',correction=True)
        return dict(id=fid,action=action)

@app.patch('/api/v1/{user}/memories/{mid}')
def status_memory(user: Literal['demo','guest'],mid:str,body:StatusInput):
    with connection() as db:
        old=fact(db,user,mid)
        if old['status'] not in ('active','paused'): raise HTTPException(409,'历史或过期记忆不能恢复，请新增明确的偏好')
        if body.status=='active':
            conflicts=e.rows(db,"SELECT id FROM v1_memories WHERE user_id=? AND kind=? AND target=? AND task_id IS ? AND status='active' AND id!=?",(user,old['kind'],old['target'],old['task_id'],mid))
            if conflicts: raise HTTPException(409,'已有同类有效记忆，请先停用或修改它')
            if old['expires_at'] and old['expires_at']<=e.now(): raise HTTPException(409,'临时条件已经过期')
        db.execute('UPDATE v1_memories SET status=?,updated_at=? WHERE id=?',(body.status,e.now(),mid));e.change(db,user,mid,body.status)
        return dict(ok=True)

@app.delete('/api/v1/{user}/memories/{mid}')
def delete_memory(user: Literal['demo','guest'],mid:str):
    with connection() as db:
        fact(db,user,mid)
        db.execute('DELETE FROM v1_memories WHERE id=?',(mid,))
        # Erase derived message copies and request caches. Raw user chat is explicitly retained.
        for m in e.rows(db,"SELECT * FROM v1_messages WHERE user_id=? AND role='assistant'",(user,)):
            payload=json.loads(m['payload'])
            if mid in payload.get('used_memory_ids',[]) or any(c['id']==mid for c in payload.get('memory_changes',[])):
                db.execute("UPDATE v1_messages SET content='这条回答引用的记忆已被删除，原推荐依据已清除。',payload='{}' WHERE id=?",(m['id'],))
        for req in e.rows(db,'SELECT * FROM v1_requests WHERE user_id=?',(user,)):
            result=json.loads(req['result'])
            if mid in result.get('used_memory_ids',[]) or any(c['id']==mid for c in result.get('memory_changes',[])):
                db.execute('UPDATE v1_requests SET result=? WHERE user_id=? AND request_id=?',(json.dumps(dict(reply='原操作引用的记忆已删除。',recommendations=[],used_memory_ids=[],memory_changes=[])),user,req['request_id']))
        db.execute('DELETE FROM v1_changes WHERE memory_id=?',(mid,));e.change(db,user,mid,'deleted')
        return dict(ok=True,scope='记忆正文与派生推荐依据已删除；原始用户聊天保留，不会重新提取')

@app.post('/api/lab/run')
def run_lab():
    from .checks import run_checks
    return run_checks()

@app.get('/',include_in_schema=False)
def home(): return FileResponse(ROOT/'frontend'/'index.html')
