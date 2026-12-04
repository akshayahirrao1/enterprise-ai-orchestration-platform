# Phase 2 — Docker and First Real Deployment

## Objective
The objective of Phase 2 is to containerize the Phase 1 FastAPI AI Service for reproducible local development, production hardening, and cloud deployment. This includes a multi-stage `Dockerfile`, `.dockerignore`, Docker Compose orchestration (`docker-compose.yml` and `docker-compose.prod.yml`), container health checks, production configuration guardrails, and operational deployment/rollback documentation.

---

## What We Built
1. **Production-Hardened Multi-Stage `Dockerfile`**:
   - Two-stage build (`python:3.12-slim`) separating build-time package installation (`builder`) from the minimal runtime image (`runtime`).
   - Non-root execution under unprivileged `appuser`.
   - Built-in Python stdlib `HEALTHCHECK` polling `GET /health` without needing `curl`.
   - Direct `uvicorn` PID 1 `CMD` so `SIGTERM` triggers clean ASGI `lifespan` shutdown.
2. **`.dockerignore`**:
   - Excludes `.git/`, `.venv/`, `__pycache__/`, `.env`, `.env.*`, `tests/`, `docs/`, and local logs/databases to minimize build context size and guarantee secrets are never baked into container images.
3. **Docker Compose Configurations**:
   - `docker-compose.yml`: Local development stack exposing port `8000`, optional `.env` loading, API healthcheck, and an optional `local-llm` profile running `ollama/ollama:latest` with persistent `ollama_data` volume.
   - `docker-compose.prod.yml`: Production override enforcing `APP_ENV=production`, `DEBUG=false`, required `SECRET_KEY`, multi-worker Uvicorn (`--workers 2 --proxy-headers`), read-only root filesystem (`read_only: true` + `/tmp` tmpfs), `no-new-privileges:true`, CPU/memory resource limits, and JSON log rotation (`max-size: 10m`, `max-file: 3`).
4. **Application Production Hardening**:
   - `app/config/settings.py`: Added `validate_production_settings` (`@model_validator(mode="after")`) refusing startup if `APP_ENV=production` is paired with `DEBUG=true` or an insecure/short `SECRET_KEY`.
   - `app/main.py`: Wired `settings.log_level` to Python logging and disabled `/docs` and `/redoc` automatically in production when `debug=False`.
5. **Deployment & Operations Documentation**:
   - `docs/deployment.md`: Step-by-step guide covering container startup, environment injection, networking, log inspection, versioned deployments, rollbacks, and cloud deployment commands.
6. **Phase 2 Verification Tests**:
   - `tests/unit/test_phase2_docker.py`: 8 tests validating Docker files, multi-stage/non-root rules, Compose YAML schemas, production secret validation, and Swagger disabling in production.

---

## Why We Built It
"Works on my machine" breaks immediately when moving from local Python virtual environments to staging or cloud servers. Containerizing Phase 1 early provides:
- **Environment Parity**: Identical Python runtime (`3.12-slim`) and dependencies across developer laptops, CI runners, and production servers.
- **Security Isolation**: Non-root container user, read-only root filesystem in production, and startup refusal if insecure dev secrets are left configured.
- **Zero-Downtime Operations**: Docker health checks and immutable version tags enable safe rolling deployments and instant rollbacks.

---

## Architecture

```text
Host / Load Balancer (Port 8000)
          │
          ▼
┌──────────────────────────────────────────────────────────┐
│ Docker Bridge Network: ai-platform-net                   │
│                                                          │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Container: ai-orchestrator-api                     │  │
│  │ User: appuser (non-root) | PID 1: uvicorn          │  │
│  │ FS: read-only (prod) + /tmp tmpfs                  │  │
│  │ Healthcheck: GET http://127.0.0.1:8000/health      │  │
│  └────────────────────────┬───────────────────────────┘  │
│                           │ (optional --profile local-llm)
│                           ▼                              │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Container: ai-orchestrator-ollama (Port 11434)     │  │
│  │ Volume: ollama_data -> /root/.ollama               │  │
│  └────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────┘
```

---

## Data Flow
1. **Image Build**: `docker build` runs Stage 1 (`builder`) to install packages from `pyproject.toml` into `/install`, then copies only `/install` and `app/` into Stage 2 (`runtime`).
2. **Container Boot**: Docker injects runtime environment variables (`APP_ENV`, `SECRET_KEY`, `DEFAULT_LLM_PROVIDER`) and starts `uvicorn app.main:app` as `appuser`.
3. **Startup Validation**: `Settings.validate_production_settings()` checks safety invariants before FastAPI finishes starting.
4. **Health Probe**: Docker periodically polls `GET /health`; once HTTP 200 is returned, the container transitions to `healthy`.
5. **Graceful Shutdown**: On `docker stop` or deployment update, Docker sends `SIGTERM` directly to PID 1 (`uvicorn`), executing the FastAPI `lifespan` teardown block before exiting.

---

## Files Created
- `.dockerignore` — Build context exclusions preventing secrets and caches from entering the image.
- `Dockerfile` — Multi-stage, non-root production container definition with Python health check.
- `docker-compose.yml` — Local development Compose configuration with optional `local-llm` Ollama profile.
- `docker-compose.prod.yml` — Hardened production Compose override (read-only FS, log rotation, resource limits, multi-worker).
- `docs/deployment.md` — Operational deployment, logging, upgrade, and rollback guide.
- `tests/unit/test_phase2_docker.py` — Automated verification of Docker artifacts and production settings guardrails.
- `docs/phase-reports/phase-2.md` — This phase report.

---

## Files Modified
- `app/config/settings.py` — Added `validate_production_settings` model validator enforcing `DEBUG=False` and strong `SECRET_KEY` in production.
- `app/main.py` — Configured dynamic `settings.log_level` and automatically disabled `/docs` and `/redoc` in non-debug production mode.

---

## Important Classes
- `Settings` (`app/config/settings.py`): Now enforces production configuration invariants via Pydantic `@model_validator(mode="after")`.

---

## Important Functions
- `Settings.validate_production_settings()` (`app/config/settings.py`): Validates that `APP_ENV == "production"` never boots with `debug=True` or placeholder/short `secret_key`.
- `create_app()` (`app/main.py`): Applies configured log levels and disables public OpenAPI documentation endpoints in production.

---

## Error Handling
- **Missing Production Secret in Compose**: `docker-compose.prod.yml` uses `${SECRET_KEY:?SECRET_KEY must be provided in production}` to abort startup before launching the container.
- **Unsafe Production Configuration**: `Settings` raises a Pydantic `ValidationError` at boot if `DEBUG=true` or an insecure `SECRET_KEY` is passed with `APP_ENV=production`.
- **Container Unresponsiveness**: `HEALTHCHECK` fails after 3 consecutive failed probes (`timeout=5s`, `interval=30s`), flagging the container `unhealthy` for orchestrator restart.

---

## Tests
- **Unit Test Suite**: `.\.venv\Scripts\python.exe -m pytest tests/unit -v`
  - **Result**: **33 passed in 0.22s** (25 existing Phase 0/1 tests + 8 new Phase 2 tests).
- **Docker Compose CLI Validation**:
  - `docker compose config --quiet` -> Passed (`dev compose config OK`)
  - `docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet` -> Passed (`prod compose config OK`)
- **Note on Container Build/Run**: Docker Desktop engine was not running in the host environment during Phase 2 generation (`dockerDesktopLinuxEngine` pipe unavailable), so live `docker build` and `docker compose up` execution remain to be run once Docker Desktop is started.

---

## Commands
```bash
# Validate Compose configurations
docker compose config --quiet
docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet

# Run unit tests
.\.venv\Scripts\python.exe -m pytest tests/unit -v

# Build and start local development container (once Docker Desktop is running)
docker compose up -d --build

# Check container health and logs
docker compose ps
docker compose logs -f api
curl http://localhost:8000/health
```

---

## Deployment
Covered in full detail in [`docs/deployment.md`](file:///d:/enterprise_ai_orchestration_platform/docs/deployment.md), including:
- Local Compose startup (`mock` mode and `--profile local-llm` Ollama mode)
- Production Compose override (`docker-compose.prod.yml`)
- Immutable version tagging and rolling updates
- Instant image-tag rollback
- Managed cloud deployment (Google Cloud Run / Render / AWS App Runner)

---

## CI/CD
- `Dockerfile` and `docker-compose.yml` prepare the repository for the GitHub Actions CI/CD pipeline (`docker build` check on PRs and container registry push on `main`).

---

## Failure Scenarios
1. **Deploying Production Image Without `SECRET_KEY`**:
   - *Result*: Blocked twice — first by Compose variable interpolation (`:?`), and second by Pydantic `Settings.validate_production_settings()`.
2. **Container Out-Of-Memory / Log Disk Exhaustion**:
   - *Result*: Mitigated in `docker-compose.prod.yml` via `deploy.resources.limits.memory: 512M` and JSON log rotation (`max-size: 10m`, `max-file: 3`).
3. **Slow Shutdown Dropping In-Flight Requests**:
   - *Result*: Mitigated by executing `uvicorn` directly as PID 1 without a shell wrapper so `SIGTERM` triggers ASGI `lifespan` cleanup immediately.

---

## Trade-offs
1. **Multi-stage `python:3.12-slim` vs `alpine`**:
   - *Trade-off*: `slim` (Debian) produces slightly larger images than `alpine` (~150MB vs ~70MB).
   - *Gain*: Avoids `musl` C compilation failures when adding heavy AI/ML wheels in later phases (`asyncpg`, `numpy`, `qdrant-client`, `sentence-transformers`).
2. **Stdlib Python Healthcheck vs `curl`**:
   - *Trade-off*: Slightly longer `HEALTHCHECK` one-liner in `Dockerfile`.
   - *Gain*: Eliminates installing `curl` and extra OS packages, reducing image size and CVE attack surface.
3. **Optional `local-llm` Compose Profile for Ollama**:
   - *Trade-off*: Developers wanting Ollama inside Compose must pass `--profile local-llm`.
   - *Gain*: Standard `docker compose up` starts the API in seconds on laptops without GPUs or large model downloads.

---

## What I Learned
- Why multi-stage Docker builds shrink runtime images and isolate build dependencies.
- Why running applications as a non-root user (`appuser`) with `read_only: true` and `no-new-privileges` limits blast radius if a container is compromised.
- Why PID 1 signal handling matters for zero-downtime deployments and graceful ASGI shutdowns.
- How Compose overrides (`docker-compose.yml` + `docker-compose.prod.yml`) separate developer ergonomics from production hardening without duplicating service definitions.

---

## 60-Second Interview Explanation
> *"In Phase 2, I containerized our FastAPI AI service for reproducible deployment. I built a two-stage `Dockerfile` on `python:3.12-slim` that installs dependencies in a builder stage and copies only runtime artifacts into a minimal image running as an unprivileged non-root user (`appuser`), with Uvicorn as PID 1 for graceful `SIGTERM` shutdowns and a built-in Python `/health` probe. I separated local development (`docker-compose.yml`, including an optional `--profile local-llm` Ollama service) from production hardening (`docker-compose.prod.yml`, enforcing read-only root filesystem, log rotation, resource limits, and multi-worker Uvicorn). I also added startup guardrails in `Settings` so production refuses to boot with debug enabled or placeholder secrets, validated both Compose configs, and verified 33 unit tests."*

---

## Interview Questions
1. **Q: Why use a multi-stage `Dockerfile` for a Python API?**
   - *A*: Build dependencies (compilers, pip caches, wheel build artifacts) stay in the `builder` stage and never enter the final `runtime` image, reducing image size, speeding up pulls/deployments, and shrinking the security attack surface.
2. **Q: Why run the container as `appuser` instead of `root`?**
   - *A*: Principle of least privilege. If an attacker exploits an application vulnerability or RCE inside the container, running as a non-root user prevents them from modifying system binaries, reading root-owned files, or escalating privileges cleanly.
3. **Q: Why choose `python:3.12-slim` over `alpine` for an AI platform?**
   - *A*: Python AI/data libraries (`numpy`, `pydantic-core`, `asyncpg`, `sentence-transformers`) publish pre-compiled `manylinux` glibc wheels. Alpine uses `musl` libc, forcing slow source compilation or runtime incompatibilities.
4. **Q: Why run `uvicorn` directly in `CMD` array form instead of a shell string?**
   - *A*: Exec-form `CMD ["uvicorn", ...]` runs Uvicorn as PID 1 so Docker's `SIGTERM` signal goes straight to the server for graceful request draining instead of being swallowed by `/bin/sh`.
5. **Q: Why exclude `.env` in `.dockerignore`?**
   - *A*: Baking `.env` into a Docker image embeds secrets into immutable image layers readable by anyone with registry pull access. Configuration and secrets must always be injected at runtime.
6. **Q: How does `docker-compose.prod.yml` prevent container logs from crashing the server?**
   - *A*: It configures the `json-file` logging driver with `max-size: "10m"` and `max-file: "3"`, capping disk usage per container at 30MB.
7. **Q: Why disable `/docs` and `/redoc` in production?**
   - *A*: Exposing interactive Swagger UI publicly reveals internal request schemas, routes, and model parameters to unauthenticated scanners, aiding reconnaissance.
8. **Q: How do you deploy a new version and roll back safely?**
   - *A*: Build and push images tagged with immutable release versions or Git SHAs (e.g., `v0.2.0`), update `APP_VERSION`, and verify `/health` and `/health/ready`. Rollback simply pins `APP_VERSION` back to `v0.1.0` and recreates the container in seconds.
9. **Q: Why use a Docker Compose `profile` for Ollama?**
   - *A*: Pulling and running Ollama weights requires gigabytes of disk/RAM and optional GPU passthrough. Using `profiles: ["local-llm"]` lets CI and lightweight dev run fast with the mock provider while allowing full local LLM runs on demand.
10. **Q: Why validate `SECRET_KEY` and `DEBUG` inside `Settings` when Compose already checks them?**
    - *A*: Defense in depth. Not every deployment uses Docker Compose (e.g., Kubernetes, Cloud Run, or bare-metal Uvicorn). Enforcing the invariant inside `Settings` protects every runtime target.

---

## Understanding Checklist
- [x] I understand how multi-stage Docker builds reduce image size and attack surface.
- [x] I understand why non-root users (`USER appuser`) and `read_only: true` harden containers.
- [x] I understand how environment variables are injected at runtime without baking `.env` into images.
- [x] I understand how Docker health checks monitor `/health` and `/health/ready`.
- [x] I understand how to view logs, deploy a tagged version, and execute an instant rollback.

---

## Known Limitations
- Live `docker build` and `docker compose up` were not executed yet because Docker Desktop's engine daemon was not running on the host machine at the time of implementation.
- Cloud deployment commands are documented in `docs/deployment.md` and ready to run when targeting a live cloud account or registry.

---

## Next Phase
**CI/CD Pipeline (GitHub Actions) & Phase 3 — LLM Gateway Hardening**:
- Add `.github/workflows/ci.yml` for automated linting, type-checking, unit tests, and Docker build validation on every PR.
- Enhance the LLM Gateway with Tenacity retries, structured error metadata, cost/token estimation, and multi-provider fallback support.
