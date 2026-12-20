FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app/backend

# Separate dependency and source layers for reproducible, cached builds.
COPY backend/requirements*.txt ./
RUN python -m venv /opt/venv && \
    pip install -r requirements.txt && \
    pip install -r requirements-ai.txt && \
    pip install -r requirements-queue.txt && \
    pip install -r requirements-auth.txt && \
    pip install -r requirements-cloud.txt && \
    pip check

RUN groupadd --gid 10001 ledger && \
    useradd --uid 10001 --gid 10001 --create-home ledger
COPY --chown=10001:10001 backend/ ./
RUN mkdir -p /app/storage/documents /app/data && \
    chown -R 10001:10001 /app/storage /app/data /app/backend
USER 10001:10001

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
