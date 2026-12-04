# ==============================================================================
# Stage 1: Builder - Install runtime Python dependencies cleanly
# ==============================================================================
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Copy packaging metadata and application source required by hatchling
COPY pyproject.toml README.md ./
COPY app ./app

# Install runtime dependencies into an isolated prefix for clean copying
RUN pip install --no-cache-dir --prefix=/install .

# ==============================================================================
# Stage 2: Runtime - Minimal, non-root production image
# ==============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/usr/local/bin:$PATH" \
    SERVER_HOST="0.0.0.0" \
    SERVER_PORT="8000"

# Create a dedicated unprivileged user and group
RUN groupadd --system appuser && \
    useradd --system --gid appuser --create-home appuser

WORKDIR /app

# Copy installed Python packages and executables from builder
COPY --from=builder /install /usr/local

# Copy application source
COPY --chown=appuser:appuser app ./app

# Switch to unprivileged user
USER appuser

EXPOSE 8000

# Built-in container health check using Python stdlib (no curl attack surface)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

# Run Uvicorn directly as PID 1 so SIGTERM triggers graceful ASGI lifespan shutdown
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
