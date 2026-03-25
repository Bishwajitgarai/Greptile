from pydantic import BaseModel

class OnboardRequest(BaseModel):
    repo_url: str

class OnboardResponse(BaseModel):
    status: str
    message: str
