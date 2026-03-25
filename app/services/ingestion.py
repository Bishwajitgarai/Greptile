import os
import shutil
import tempfile
import json
import redis
import hashlib
import time
import ast
import re
from celery.exceptions import Retry
from git import Repo

# Langchain
from langchain_google_genai import GoogleGenerativeAIEmbeddings, ChatGoogleGenerativeAI
from langchain_core.documents import Document as LangchainDocument
from langchain_text_splitters import RecursiveCharacterTextSplitter, Language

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
        
        update_job_progress(db, job, "Parsing AST graphs from codebase...", 10)
        
        docs_to_embed = []
        
        for root, dirs, files in os.walk(storage_dir):
            if '.git' in root or '__pycache__' in root:
                continue
            for file in files:
                file_path = os.path.join(root, file)
                relative_path = os.path.relpath(file_path, storage_dir)
                
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        source_code = f.read()
                        
                    if file.endswith('.py'):
                        # Python Native Native AST isolation
                        tree = ast.parse(source_code)
                        for node in ast.walk(tree):
                            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                                segment = ast.get_source_segment(source_code, node)
                                if segment:
                                    node_t = "class" if isinstance(node, ast.ClassDef) else "function"
                                    docs_to_embed.append({
                                        "content": segment,
                                        "node_type": node_t,
                                        "node_name": node.name,
                                        "source": relative_path
                                    })
                    elif file.endswith(('.md', '.txt', '.js', '.jsx', '.ts', '.tsx', '.html', '.css', '.json', '.yml', '.cpp', '.c', '.h', '.go', '.rs', '.java')):
                        # Language-Agnostic structural fallback chunking
                        ext = os.path.splitext(file)[1]
                        
                        EXTENSION_MAP = {
                            '.js': Language.JS, '.jsx': Language.JS,
                            '.ts': Language.TS, '.tsx': Language.TS,
                            '.go': Language.GO, '.rs': Language.RUST,
                            '.cpp': Language.CPP, '.c': Language.CPP, '.h': Language.CPP,
                            '.java': Language.JAVA, '.html': Language.HTML
                        }
                        
                        if ext in EXTENSION_MAP:
                            text_splitter = RecursiveCharacterTextSplitter.from_language(
                                language=EXTENSION_MAP[ext], chunk_size=1500, chunk_overlap=200
                            )
                        else:
                            text_splitter = RecursiveCharacterTextSplitter(chunk_size=1500, chunk_overlap=200)
                            
                        chunks = text_splitter.split_text(source_code)
                        for i, chunk in enumerate(chunks):
                            docs_to_embed.append({
                                "content": chunk,
                                "node_type": "structural_chunk",
                                "node_name": f"{file}_segment_{i}",
                                "source": relative_path
                            })
                except Exception:
                    pass
                        
        total_nodes = len(docs_to_embed)
        update_job_progress(db, job, f"Extracted {total_nodes} AST nodes. Generating AI docstrings...", 20)
        
        llm = ChatGoogleGenerativeAI(model=settings.CHAT_MODEL, google_api_key=settings.GEMINI_API_KEY, temperature=0.2)
        batch_size_llm = 5
        
        for i in range(0, total_nodes, batch_size_llm):
            batch = docs_to_embed[i:i+batch_size_llm]
            
            prompt = "Return exactly one sentence summarizing each of the following code snippets. Format your response exactly as: 1. summary...\n2. summary...\n\n"
            for idx, item in enumerate(batch):
                prompt += f"Snippet {idx+1} ({item['node_type']} {item['node_name']}):\n```python\n{item['content'][:800]}\n```\n\n"
                
            retry_count = 0
            while retry_count < 3:
                try:
                    res = llm.invoke(prompt)
                    lines = [line.strip() for line in res.content.split('\n') if re.match(r'^\d+\.', line.strip())]
                    if len(lines) == len(batch):
                        for j, line in enumerate(lines):
                            batch[j]["ai_summary"] = re.sub(r'^\d+\.\s*', '', line)
                        break
                    else:
                        raise ValueError("Mismatch length")
                except Exception as e:
                    if "429" in str(e) or "quota" in str(e).lower():
                        time.sleep(20)
                        retry_count += 1
                    else:
                        for b in batch: b["ai_summary"] = f"{b['node_type']} {b['node_name']}"
                        break
            else:
                 for b in batch: b["ai_summary"] = f"{b['node_type']} {b['node_name']}"
                 
            update_job_progress(db, job, f"Generated docstrings for {min(i+batch_size_llm, total_nodes)}/{total_nodes} nodes...", 20 + int((i/total_nodes)*20))
        
        update_job_progress(db, job, f"Baking {total_nodes} semantic graphs into Vectors...", 40)
        
        # Deployed standard Gemini embedding tier natively.
        embeddings_model = GoogleGenerativeAIEmbeddings(
            google_api_key=settings.GEMINI_API_KEY,
            model=settings.EMBEDDING_MODEL,
            task_type="retrieval_document"
        )
        
        batch_size = 20
        total_embedded = 0
        total_chunks = total_nodes
        
        for i in range(0, total_chunks, batch_size):
            valid_batch = docs_to_embed[i:i+batch_size]
            if not valid_batch:
                continue
                
            # Embed the generated AI summary and signature specifically! (The Greptile advantage)
            texts_to_embed = [f"Name: {c['node_name']}\nType: {c['node_type']}\nSummary: {c.get('ai_summary', '')}" for c in valid_batch]
            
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
