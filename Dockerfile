FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MODEL_CACHE=/models DATA_DIR=/app/data
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app app
COPY data data
# Download the embedding and reranker models and build the vector cache at build time.
RUN python -c "from app.retrieval import KnowledgeBase; KnowledgeBase('data', cache_dir='/models')"

RUN useradd --uid 1000 --create-home app && mkdir -p logs && chown -R app /app/logs /models
USER app

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
