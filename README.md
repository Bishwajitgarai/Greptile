# Greptile-like Codebase Chat Engine

A generative AI code search and chat engine, powered by FastAPI, PostgreSQL (`pgvector`), and OpenAI. This project enables you to onboard a Github repository (like `psf/requests`), generate embeddings for its codebase, and interactively chat with the code to understand its structure and logic.

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- An OpenAI API Key (`OPENAI_API_KEY`)

## Setup Instructions

1. **Environment Variables**:
   Create a `.env` file in the root directory:
   ```env
   OPENAI_API_KEY=your_openai_api_key_here
   DATABASE_URL=postgresql://postgres:postgres@db:5432/greptiledb
   ```

2. **Run with Docker Compose**:
   ```bash
   docker-compose up --build
   ```
   The FastAPI server will be available at `http://localhost:8000`.

## API Endpoints

1. **Onboard a Repository (`POST /api/onboard`)**:
   ```bash
   curl -X POST http://localhost:8000/api/onboard \
     -H 'Content-Type: application/json' \
     -d '{"repo_url": "https://github.com/psf/requests.git"}'
   ```
   *(Ingests the repo, creates embeddings, and stores in Postgres)*

2. **Chat (`POST /api/chat`)**:
   ```bash
   curl -X POST http://localhost:8000/api/chat \
     -H 'Content-Type: application/json' \
     -d '{"message": "How does Session handle retries?"}'
   ```
