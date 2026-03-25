from sqlalchemy.orm import Session
from typing import List
from app.models.document import DocumentChunk
from app.schemas.chat import RepoSelection
from langchain_google_genai import GoogleGenerativeAIEmbeddings, ChatGoogleGenerativeAI
from app.core.config import settings

def chat_with_codebase(query: str, selected_repos: List[RepoSelection], db: Session) -> str:
    if not selected_repos:
        return "Please select at least one workspace repository from the sidebar to query."
        
    embeddings_model = GoogleGenerativeAIEmbeddings(
        google_api_key=settings.GEMINI_API_KEY,
        model=settings.EMBEDDING_MODEL,
        task_type="retrieval_query"
    )
    query_vector = embeddings_model.embed_query(query)
    
    conditions = []
    for sel in selected_repos:
        repo_url = sel.repo_url
        branch = sel.branch
        conditions.append((DocumentChunk.repo_url == repo_url) & (DocumentChunk.branch == branch) & (DocumentChunk.is_deleted == False))
    
    from sqlalchemy import or_
    filter_condition = or_(*conditions)
    
    results = db.query(DocumentChunk).filter(filter_condition).order_by(
        DocumentChunk.embedding.cosine_distance(query_vector)
    ).limit(15).all()
    
    if not results:
        return "No relevant code found in the selected workspaces. Empty or unindexed repository."
    
    context_texts = []
    for doc in results:
        node_display = f" | {doc.node_type.upper()} {doc.node_name}" if doc.node_name else ""
        summary_display = f"AI Summary: {doc.ai_summary}\n" if doc.ai_summary else ""
        context_texts.append(f"File: {doc.file_path}{node_display}\n{summary_display}Code:\n{doc.content}")
        
    context = "\n\n---\n\n".join(context_texts)
    
    prompt = f"""You are an elite principal software engineer assisting with a codebase.
Analyze the following code snippets and answer the user's question clearly. 
If the answer is not present in the snippets, explain what you infer but mention that the exact code isn't in context.

Code Context:
{context}

Question:
{query}

Answer using beautiful markdown format (e.g. bold keywords, codeblocks if needed). Gracefully cite file paths."""
    
    llm = ChatGoogleGenerativeAI(
        model=settings.CHAT_MODEL,
        google_api_key=settings.GEMINI_API_KEY,
        temperature=0.2
    )
    
    response = llm.invoke(prompt)
    return response.content
