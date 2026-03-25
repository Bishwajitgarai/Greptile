import os
import shutil
import tempfile
import json
import redis
import hashlib
import time
from celery.exceptions import Retry
from git import Repo

# Langchain
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_core.documents import Document as LangchainDocument
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.celery_app import celery_app
from app.core.config import settings
from app.models.document import DocumentChunk
from app.models.job import IngestionJob, JobStatus
from app.services.database import SessionLocal

# Sync Redis client for worker updates
redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

def update_job_progress(db, job: IngestionJob, message: str, percent: int = None, status: JobStatus = None, is_error: bool = False):
    if percent is not None:
        job.progress_percent = percent
    if status is not None:
        job.status = status
        
    job.progress_message = message
    db.commit()
    
    msg_type = "error" if is_error else ("success" if status == JobStatus.COMPLETED else "progress")
    payload = {
        "type": msg_type,
        "message": message,
        "progress": job.progress_percent,
        "status": job.status.value,
        "repo_url": job.repo_url,
        "branch": job.branch
    }
    redis_client.publish(f"job-{job.id}", json.dumps(payload))

@celery_app.task(bind=True, max_retries=3, default_retry_delay=10)
def process_repo_task(self, job_id: str, repo_url: str, branch: str):
    """Clones a github repo, parses code, creates embeddings, and updates Postgres/Redis state sequentially."""
    db = SessionLocal()
    job = db.query(IngestionJob).filter(IngestionJob.id == job_id).first()
    
    if not job:
        db.close()
        return

    update_job_progress(db, job, "Creating temporary directory...", 0, JobStatus.RUNNING)
    repo_hash = hashlib.md5(f"{repo_url}_{branch}".encode('utf-8')).hexdigest()
    storage_dir = os.path.join("/app/storage", repo_hash)
    
    try:
        if os.path.exists(storage_dir):
            update_job_progress(db, job, f"Fetching latest changes for {repo_url} (branch: {branch})...", 5)
            repo = Repo(storage_dir)
            repo.remotes.origin.pull()
        else:
            update_job_progress(db, job, f"Cloning repository {repo_url} (branch: {branch})...", 5)
            os.makedirs(storage_dir, exist_ok=True)
            Repo.clone_from(repo_url, storage_dir, branch=branch)
        
        update_job_progress(db, job, "Reading code files...", 10)
        
        documents = []
        for root, dirs, files in os.walk(storage_dir):
            if '.git' in root or '__pycache__' in root:
                continue
            for file in files:
                if file.endswith(('.py', '.md', '.txt', '.js', '.html', '.css', '.json', '.yml', '.cpp', '.c', '.h', '.go', '.rs', '.java')):
                    file_path = os.path.join(root, file)
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            content = f.read()
                        
                        relative_path = os.path.relpath(file_path, storage_dir)
                        documents.append(LangchainDocument(
                            page_content=content,
                            metadata={"source": relative_path, "repo": repo_url, "branch": branch}
                        ))
                    except Exception:
                        pass
                        
        update_job_progress(db, job, f"Found {len(documents)} code files. Splitting into text chunks...", 20)
        
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        chunks = text_splitter.split_documents(documents)
        total_chunks = len(chunks)
        
        update_job_progress(db, job, f"Created {total_chunks} chunk segments. Starting Vector ML processing...", 30)
        
        # Deployed dynamic upgrade to text-embedding-004 due to embedding-001 deprecation cycle 
        embeddings_model = GoogleGenerativeAIEmbeddings(
            google_api_key=settings.GEMINI_API_KEY,
            model=settings.EMBEDDING_MODEL,
            task_type="retrieval_document"
        )
        
        batch_size = 20
        total_embedded = 0
        
        for i in range(0, total_chunks, batch_size):
            batch = chunks[i:i+batch_size]
            valid_batch = [c for c in batch if c.page_content.strip()]
            if not valid_batch:
                continue
                
            texts_to_embed = [c.page_content for c in valid_batch]
            
            retry_count = 0
            while retry_count < 5:
                try:
                    # Since we are running natively sync on the Celery Worker, no thread dispatches are required
                    vectors = embeddings_model.embed_documents(texts_to_embed)
                    break
                except Exception as embed_err:
                    if "429" in str(embed_err) or "RESOURCE_EXHAUSTED" in str(embed_err) or "quota" in str(embed_err).lower():
                        retry_count += 1
                        update_job_progress(db, job, f"API Rate limit hit. Sleeping 30s... (Retry {retry_count}/5)", status=JobStatus.RUNNING)
                        time.sleep(30)
                    else:
                        raise embed_err
            else:
                raise Exception("Persistent API Exhaustion after 5 retries. Aborting task natively.")
            
            for j, chunk in enumerate(valid_batch):
                doc_chunk = DocumentChunk(
                    repo_url=repo_url,
                    branch=branch,
                    file_path=chunk.metadata.get("source"),
                    content=chunk.page_content,
                    embedding=vectors[j]
                )
                db.add(doc_chunk)
            
            db.commit()
            total_embedded += len(valid_batch)
            
            progress_percent = 30 + int((total_embedded / total_chunks) * 70)
            update_job_progress(db, job, f"Embedded {total_embedded}/{total_chunks} chunks...", progress_percent)
            
        # Completion event
        update_job_progress(db, job, f"Successfully ingested repo: {repo_url} on branch '{branch}'.", 100, JobStatus.COMPLETED)
        
    except Exception as e:
        # Detect transient failures and trigger explicit Celery retry mechanism
        try:
            self.retry(exc=e)
        except Retry as retry_exc:
            update_job_progress(db, job, f"Network delay, retrying task... ({str(e)})", status=JobStatus.RUNNING)
            raise retry_exc
            
        update_job_progress(db, job, f"Ingestion failed: {str(e)}", status=JobStatus.FAILED, is_error=True)
    finally:
        db.close()
