# College Scorecard Outcomes API
# Python 3.12 slim + uvicorn. The SQLite dataset ships in data/ and the app
# opens it read-only, so the container needs no volumes or build steps.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first (layer cache): requirements change far less than code.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY data/ ./data/

# Run as non-root; the app only reads the DB.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Hosts (Fly.io, Render) inject $PORT; default 8000 for local docker runs.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
