from pydantic import BaseModel
from typing import List

class RepoSelection(BaseModel):
    repo_url: str
    branch: str

class ChatRequest(BaseModel):
    query: str
    selected_repos: List[RepoSelection] = []

class ChatResponse(BaseModel):
    answer: str
