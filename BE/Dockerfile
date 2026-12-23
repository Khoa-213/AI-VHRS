# AI-VHRS backend image. Build context = BE/
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_MMAP_THRESHOLD_=131072 \
    MALLOC_TRIM_THRESHOLD_=131072
# glibc (2026-12-01, Render "exceeded memory limit"): OT-1 recovery allocates ~175 MB of large image arrays and frees them,
# but glibc kept the freed memory per worker thread (one arena per thread, mmap threshold raised on the fly), so the
# 512 MB instance grew with every photo until it restarted. Arrays over 128 KB are now always mmapped (returned to the
# system when freed) and at most two arenas exist.

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

RUN useradd --system --create-home appuser && chown -R appuser /app
USER appuser

# Render injects $PORT. One worker on purpose: the rate limiter keeps its counters in memory.
# The database is migrated first (app/db/migrate.py); when that fails the server does not start and Render keeps the old version.
EXPOSE 10000
CMD ["sh", "-c", "python -m app.db.migrate && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1"]
