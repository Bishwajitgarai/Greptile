from sqlalchemy import Column, String, Integer, Enum, DateTime, Boolean
from sqlalchemy.sql import func
import enum
import uuid
from app.models.base import Base

class JobStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()), index=True)
    repo_url = Column(String, nullable=False)
    branch = Column(String, nullable=False)
    status = Column(Enum(JobStatus), default=JobStatus.PENDING, nullable=False)
    progress_message = Column(String, nullable=True)
    progress_percent = Column(Integer, default=0)
    is_deleted = Column(Boolean, default=False, server_default="false", nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
