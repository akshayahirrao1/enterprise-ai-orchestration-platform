# Deployment & Container Operations Guide

This document explains how the **Enterprise AI Orchestration Platform** is packaged into a container, configured across environments, deployed, monitored, upgraded, and rolled back.

---

## 1. How the Container Starts

The application uses a **two-stage `Dockerfile`** (`python:3.12-slim`):

1. **Stage 1 (`builder`)**: Copies `pyproject.toml`, `README.md`, and `app/`, then installs runtime dependencies into `/install`. Build tools and pip caches stay isolated in this stage.
2. **Stage 2 (`runtime`)**:
   - Creates a non-root system user (`appuser`).
   - Copies only `/install` and `app/` into `/app`.
   - Switches to `USER appuser` (least-privilege security).
   - Runs `uvicorn app.main:app --host 0.0.0.0 --port 8000` directly as **PID 1**.
   - Running Uvicorn directly (without a shell wrapper) ensures `SIGTERM` signals from Docker/Kubernetes reach the ASGI lifespan handler for clean, graceful shutdown.

### Health Checks
Docker periodically executes a lightweight Python stdlib check against `/health`:
```bash
python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"
```
* **Liveness (`/health`)**: Confirms the FastAPI event loop is responsive.
* **Readiness (`/health/ready`)**: Confirms downstream dependencies (LLM Gateway) are reachable.

---

## 2. How Environment Variables Are Supplied

Secrets are **never baked into the Docker image** (`.dockerignore` explicitly excludes `.env` and `.env.*`). Instead, variables are injected at container runtime in order of precedence:

1. **Docker Compose `environment:` block** (highest explicit override in `docker-compose.yml` / `docker-compose.prod.yml`).
2. **Runtime `.env` file** (`env_file: path: .env, required: false` in `docker-compose.yml`).
3. **Host/Platform Secret Manager** (e.g. GitHub Secrets, AWS Secrets Manager, Cloud Run env vars).

### Production Safety Guardrails
When `APP_ENV=production`:
- `Settings` (`app/config/settings.py`) **refuses to boot** if `DEBUG=true`.
- `Settings` **refuses to boot** if `SECRET_KEY` is shorter than 32 characters or still uses a dev/example placeholder.
- `docker-compose.prod.yml` enforces `${SECRET_KEY:?...}` so Compose fails immediately if no secret is supplied.
- Swagger `/docs` and `/redoc` endpoints are automatically disabled in production.

---

## 3. How the API Becomes Reachable

1. **Inside the container**: Uvicorn binds to `0.0.0.0:8000` (all network interfaces inside the container namespace).
2. **Docker Port Mapping**: `docker-compose.yml` maps `${SERVER_PORT:-8000}:8000`, forwarding host traffic on port `8000` to container port `8000` over the `ai-platform-net` bridge network.
3. **In Production**: A reverse proxy / load balancer (Nginx, Traefik, AWS ALB, or Cloud Run ingress) terminates TLS (HTTPS) and proxies traffic to container port `8000` with `--proxy-headers` enabled.

### Local Quick Start

#### Option A: Fast Local Mode (Mock LLM, zero GPU required)
```bash
docker compose up -d --build
curl http://localhost:8000/health
```

#### Option B: Local LLM Inference (with Ollama container)
```bash
DEFAULT_LLM_PROVIDER=ollama docker compose --profile local-llm up -d --build
# Pull model once inside the Ollama container:
docker exec -it ai-orchestrator-ollama ollama pull llama3.2:3b
curl http://localhost:8000/health/ready
```

#### Option C: Production Hardened Local Simulation
```bash
# Supply a strong >=32 char SECRET_KEY
export SECRET_KEY="replace-with-a-real-32-plus-character-random-secret"
export DEFAULT_LLM_PROVIDER="mock"
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```
*(In PowerShell: `$env:SECRET_KEY="replace-with-a-real-32-plus-character-random-secret"`)*

---

## 4. How Logs Are Viewed

All logs stream to `stdout`/`stderr` following 12-Factor App principles.

```bash
# Follow live API logs
docker compose logs -f api

# View last 100 lines with timestamps
docker compose logs --tail=100 -t api

# Filter logs for a specific request correlation ID
docker compose logs api | grep "req-live-test-001"
```

In `docker-compose.prod.yml`, Docker's `json-file` driver enforces log rotation (`max-size: 10m`, `max-file: 3`) to prevent container logs from filling host disk space.

---

## 5. How a New Version Is Deployed

Always tag releases with immutable version tags (e.g., semantic version `v0.2.0` or Git SHA `sha-fb320d8`) rather than overwriting `:latest` blindly.

```bash
# 1. Build and tag the new release image
docker build -t enterprise-ai-orchestrator:v0.2.0 .

# 2. (Cloud Registry) Push to GHCR / Docker Hub / ECR
docker tag enterprise-ai-orchestrator:v0.2.0 ghcr.io/<org>/enterprise-ai-orchestrator:v0.2.0
docker push ghcr.io/<org>/enterprise-ai-orchestrator:v0.2.0

# 3. Deploy the new version
APP_VERSION=v0.2.0 docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d api

# 4. Verify health & smoke test
curl -f http://localhost:8000/health
curl -f http://localhost:8000/health/ready
```

---

## 6. How Rollback Works

If a newly deployed version fails health checks or shows elevated errors:

1. **Pin the previous known-good tag** (`v0.1.0`):
   ```bash
   APP_VERSION=v0.1.0 docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d api
   ```
2. **Verify recovery**:
   ```bash
   docker compose ps
   curl -f http://localhost:8000/health
   ```
3. Because images are immutable and tagged per release, rolling back takes seconds without rebuilding from source.

---

## 7. Cloud Deployment Target (First Real Deployment)

This containerized service is ready for single-command deployment on managed container platforms:

- **Google Cloud Run**:
  ```bash
  gcloud run deploy ai-orchestrator \
    --source . \
    --port 8000 \
    --set-env-vars APP_ENV=production,DEBUG=false,DEFAULT_LLM_PROVIDER=mock \
    --set-secrets SECRET_KEY=ai-orchestrator-secret:latest
  ```
- **Render / Railway / Fly.io / AWS App Runner**: Point directly at the root `Dockerfile`, expose port `8000`, configure health check path `/health`, and supply `APP_ENV=production`, `DEBUG=false`, and `SECRET_KEY`.
