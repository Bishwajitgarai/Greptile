FROM python:3.11-slim

# Install system dependencies required for psycopg2, git repo cloning, and uv
RUN apt-get update && apt-get install -y \
    libpq-dev \
    gcc \
    git \
    curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install uv
RUN pip install uv

# Copy dependency definitions
COPY pyproject.toml uv.lock* ./

# Install dependencies directly into the system python environment
RUN uv pip install --system -r pyproject.toml

# Copy the application code
COPY . .

# Expose port 9009
EXPOSE 9009

# Start FastAPI server
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "9009"]
