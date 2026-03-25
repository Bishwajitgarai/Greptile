from sqlalchemy import Column, Integer, String, Text, Boolean
from pgvector.sqlalchemy import Vector
from .base import Base
from app.core.config import settings

class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id = Column(Integer, primary_key=True, index=True)
    repo_url = Column(String, index=True)
    branch = Column(String, index=True, default="main")
    file_path = Column(String, index=True)
    node_type = Column(String, index=True, default="file")
    node_name = Column(String, index=True, nullable=True)
    ai_summary = Column(Text, nullable=True)
    content = Column(Text)
    is_deleted = Column(Boolean, default=False, server_default="false", nullable=False, index=True)
    # Configurable dimensionality globally mapped to vector model outputs natively
    embedding = Column(Vector(settings.EMBEDDING_DIMENSION))
