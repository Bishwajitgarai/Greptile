from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
import asyncio
import json
import subprocess
import redis.asyncio as aioredis

from app.core.config import settings
from app.services.database import get_db
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.ingestion import process_repo_task
from app.services.chat import chat_with_codebase
from app.models.job import IngestionJob
from app.models.document import DocumentChunk
from pydantic import BaseModel

class DeleteWorkspaceRequest(BaseModel):
    repo_url: str
    branch: str

app = FastAPI(title=settings.PROJECT_NAME)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

@app.get("/")
def serve_index():
    return FileResponse("app/static/index.html")

@app.websocket("/ws/onboard")
async def websocket_onboard(websocket: WebSocket, db: Session = Depends(get_db)):
    await websocket.accept()
    
    # Wait for the user connection params
    try:
        data = await websocket.receive_json()
    except WebSocketDisconnect:
        return
        
    repo_url = data.get('repo_url')
    branch = data.get('branch', 'main')
    
    if not repo_url:
        await websocket.send_json({"type": "error", "message": "repo_url is required"})
        await websocket.close()
        return
        
    # Duplicate checking: Ensure only one active job per branch
    existing = db.query(IngestionJob).filter(
        IngestionJob.repo_url == repo_url,
        IngestionJob.branch == branch,
        IngestionJob.is_deleted == False
    ).first()
    
    if existing:
        await websocket.send_json({"type": "error", "message": f"Workspace {repo_url} ({branch}) is already ingested or in-progress."})
        await websocket.close()
        return

    # Inject tracking Job
    job = IngestionJob(repo_url=repo_url, branch=branch, is_deleted=False)
    db.add(job)
    db.commit()
    db.refresh(job)
    
    # Broadcast to Celery Worker
    process_repo_task.delay(job.id, repo_url, branch)
    
    # Establish persistent Redis subscription for realtime frontend updates
    redis_conn = await aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    pubsub = redis_conn.pubsub()
    await pubsub.subscribe(f"job-{job.id}")
    
    try:
        while True:
            try:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message and message['type'] == 'message':
                    payload = json.loads(message['data'])
                    await websocket.send_json(payload)
                    
                    if payload.get("type") in ("success", "error"):
                        break
            except asyncio.TimeoutError:
                pass 
            except Exception:
                # Catch closed socket state internally
                break
                
            # Prevent infinite block loops locally
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        # Expected behavior: the user leaves page but the Celery job queues continue in background natively
        pass
    finally:
        await pubsub.unsubscribe(f"job-{job.id}")
        await redis_conn.close()
        
        try:
            await websocket.close()
        except:
            pass

@app.post("/api/chat", response_model=ChatResponse)
def chat_repo(request: ChatRequest, db: Session = Depends(get_db)):
    try:
        answer = chat_with_codebase(request.query, request.selected_repos, db)
        return ChatResponse(answer=answer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/workspaces")
def get_workspaces(db: Session = Depends(get_db)):
    jobs = db.query(IngestionJob).filter(IngestionJob.is_deleted == False).order_by(IngestionJob.created_at.desc()).all()
    seen = set()
    result = []
    for job in jobs:
        key = (job.repo_url, job.branch)
        if key not in seen:
            seen.add(key)
            result.append({
                "repo_url": job.repo_url, 
                "branch": job.branch,
                "status": job.status.value if hasattr(job.status, "value") else str(job.status),
                "progress": job.progress_percent,
                "job_id": job.id
            })
    return result

@app.delete("/api/workspaces")
def delete_workspace(request: DeleteWorkspaceRequest, db: Session = Depends(get_db)):
    db.query(DocumentChunk).filter(
        DocumentChunk.repo_url == request.repo_url,
        DocumentChunk.branch == request.branch
    ).update({"is_deleted": True})
    
    db.query(IngestionJob).filter(
        IngestionJob.repo_url == request.repo_url,
        IngestionJob.branch == request.branch,
        IngestionJob.is_deleted == False
    ).update({"is_deleted": True})
    
    db.commit()
    return {"message": "Workspace deleted successfully."}

@app.get("/api/branches")
def get_branches(repo_url: str):
    if not repo_url:
        raise HTTPException(status_code=400, detail="repo_url is missing")
    try:
        result = subprocess.check_output(
            ["git", "ls-remote", "--heads", repo_url],
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10
        )
        branches = []
        for line in result.splitlines():
            parts = line.split("refs/heads/")
            if len(parts) > 1:
                branches.append(parts[1].strip())
        return {"branches": branches}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to fetch remote branches: {str(e)}")
