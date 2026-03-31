# Multi-stage production Build
# ──────────────────────────

# Stage 1: Build & Dependencies
FROM python:3.11-slim as builder

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --prefix=/install -r requirements.txt

# Stage 2: Final Image
FROM python:3.11-slim

WORKDIR /app
COPY --from=builder /install /usr/local
COPY . .

# Security: Run as non-root
RUN useradd -m appuser && \
    chown -R appuser:appuser /app
USER appuser

# Persistence volume
VOLUME ["/app/data"]

# API Port
EXPOSE 7860
# Dashboard Port
EXPOSE 8501

# Healthcheck
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:7860/health || exit 1

# Default command starts the API
ENTRYPOINT ["python", "main.py"]
