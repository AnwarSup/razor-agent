# Production Dockerfile — multi-stage, non-root, minimal image
# Stage 1: Build
FROM python:3.11-slim AS builder

WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY razor/ razor/

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir --prefix=/install ".[api,all]"

# Stage 2: Production
FROM python:3.11-slim AS production

LABEL maintainer="Razor Agent Team"
LABEL description="Provider-agnostic autonomous execution runtime"
LABEL version="0.1.0"

# Security: non-root user
RUN groupadd -r razor && useradd -r -g razor -d /home/razor -s /sbin/nologin razor \
    && mkdir -p /home/razor/.razor /var/lib/razor \
    && chown -R razor:razor /home/razor /var/lib/razor

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application
WORKDIR /app
COPY razor/ razor/
COPY pyproject.toml ./

# Environment defaults
ENV RAZOR_HOME=/var/lib/razor \
    RAZOR_DB_PATH=/var/lib/razor/razor.db \
    RAZOR_CACHE_DIR=/var/lib/razor/cache \
    RAZOR_LOG_DIR=/var/lib/razor/logs \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Volumes for persistent data
VOLUME ["/var/lib/razor"]

# Health check
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import httpx; r=httpx.get('http://localhost:8000/health'); exit(0 if r.status_code==200 else 1)" || exit 1

EXPOSE 8000

USER razor

CMD ["python", "-m", "uvicorn", "razor.api.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
