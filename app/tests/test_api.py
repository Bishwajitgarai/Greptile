import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.server.main import app

client = TestClient(app)

def test_read_index():
    """Verify that the static index.html is served."""
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]

@patch("app.server.main.chat_with_codebase")
def test_chat_api_success(mock_chat):
    """Test standard chat functionality with valid inputs."""
    mock_chat.return_value = "This is a mock response from Gemini LLM."
    
    response = client.post(
        "/api/chat",
        json={
            "query": "How does the Session.request work?",
            "selected_repos": [{"repo_url": "https://github.com/psf/requests.git", "branch": "main"}]
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "This is a mock response from Gemini LLM."

@patch("app.server.main.chat_with_codebase")
def test_chat_api_empty_repos(mock_chat):
    """Test validation when no repositories are provided."""
    mock_chat.return_value = "Please select at least one workspace repository from the sidebar to query."
    
    response = client.post(
        "/api/chat",
        json={
            "query": "Who are you?",
            "selected_repos": []
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert "workspace repository" in data["answer"]

def test_websocket_missing_repo_url():
    """Test websocket validation for missing repo_url payload."""
    with client.websocket_connect("/ws/onboard") as websocket:
        websocket.send_json({"branch": "main"}) # missing repo_url field
        data = websocket.receive_json()
        assert data["type"] == "error"
        assert "repo_url is required" in data["message"]

from unittest.mock import AsyncMock, MagicMock
from app.services.database import get_db

@patch("app.server.main.aioredis.from_url", new_callable=AsyncMock)
@patch("app.server.main.process_repo_task")
def test_websocket_onboard_routing(mock_process, mock_redis):
    """Ensure websocket correctly invokes the celery processing layer."""
    app.dependency_overrides[get_db] = lambda: MagicMock()
    
    mock_pubsub = AsyncMock()
    mock_pubsub.get_message.return_value = {
        "type": "message",
        "data": '{"type": "success"}'
    }
    mock_conn = AsyncMock()
    mock_conn.pubsub.return_value = mock_pubsub
    mock_redis.return_value = mock_conn

    with client.websocket_connect("/ws/onboard") as websocket:
        websocket.send_json({"repo_url": "https://github.com/psf/requests.git", "branch": "test-branch"})
        
        data = websocket.receive_json()
        
        assert mock_process.delay.called
        args, _ = mock_process.delay.call_args
        assert args[1] == "https://github.com/psf/requests.git"
        assert args[2] == "test-branch"
        
    app.dependency_overrides.clear()

def test_chat_service_logic():
    from unittest.mock import MagicMock
    from app.models.document import DocumentChunk
    
    db_mock = MagicMock()
    mock_doc = DocumentChunk(repo_url="x", branch="main", file_path="main.py", content="def test(): pass")
    db_mock.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [mock_doc]
    
    with patch("app.services.chat.GoogleGenerativeAIEmbeddings") as mock_embeddings, \
         patch("app.services.chat.ChatGoogleGenerativeAI") as mock_llm:
        
        mock_embeddings.return_value.embed_query.return_value = [0.1, 0.2]
        mock_llm_instance = mock_llm.return_value
        mock_llm_instance.invoke.return_value.content = "This is a codebase answer."
        
        from app.services.chat import chat_with_codebase
        from app.schemas.chat import RepoSelection
        selected = [RepoSelection(repo_url="x", branch="main")]
        
        response = chat_with_codebase("what?", selected, db_mock)
        
        assert response == "This is a codebase answer."
        assert mock_llm_instance.invoke.called

def test_ingestion_worker_routine():
    from unittest.mock import MagicMock, mock_open
    from app.services.ingestion import process_repo_task
    
    db_mock = MagicMock()
    job_mock = MagicMock()
    db_mock.query.return_value.filter.return_value.first.return_value = job_mock
    
    with patch("app.services.ingestion.SessionLocal", return_value=db_mock), \
         patch("app.services.ingestion.update_job_progress"), \
         patch("app.services.ingestion.tempfile.mkdtemp", return_value="/tmp/test"), \
         patch("app.services.ingestion.Repo.clone_from"), \
         patch("app.services.ingestion.os.walk", return_value=[("/tmp/test", [], ["code.py"])]), \
         patch("builtins.open", mock_open(read_data="import os")), \
         patch("app.services.ingestion.GoogleGenerativeAIEmbeddings") as mock_embeddings, \
         patch("app.services.ingestion.DocumentChunk"):
         
        mock_embed_instance = mock_embeddings.return_value
        mock_embed_instance.embed_documents.return_value = [[0.5] * 768]
        
        process_repo_task.run("test-job-id", "url", "main")
        
        assert mock_embed_instance.embed_documents.called
        args, _ = mock_embed_instance.embed_documents.call_args
        assert args[0] == ["import os"]
