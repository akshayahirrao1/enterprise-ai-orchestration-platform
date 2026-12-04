# Phase 10 — Security, Guardrails & Prompt Injection Defense

## Objective
The objective of Phase 10 is to build a multi-layer **Security & Guardrails Subsystem** (`app/security/`) protecting the Enterprise AI Orchestration Platform against **direct prompt injection**, **indirect RAG/tool injection**, **PII and secret leakage**, **unauthorized API access**, and **traffic abuse**, with full structured security auditing.

---

## What We Built
1. **Security Exceptions (`app/security/exceptions.py`)**:
   - Subclasses of `AppBaseException` mapped automatically by FastAPI error handlers: `PromptInjectionError` (`400`), `GuardrailViolationError` (`400`), `AuthenticationError` (`401`), and `RateLimitExceededError` (`429`).
2. **PII & Secret Detection + Redaction (`app/security/pii.py`)**:
   - Deterministic detectors masking API/cloud credentials (`sk-...`, `AKIA...`, `ghp_...`, `Bearer ...`), SSNs, Luhn-validated payment cards (avoiding false positives on order IDs), email addresses, and phone numbers via `detect_and_redact()`.
3. **Input, Indirect-Context & Output Guardrail Engine (`app/security/guardrails.py`)**:
   - **Direct Input Guardrails (`GuardrailEngine.validate_input`)**: Blocks instruction overrides (`"ignore previous instructions"`), jailbreak personas, system prompt leaks, delimiter spoofing (`<|im_start|>system`), and credential exfiltration, even when obfuscated with zero-width Unicode characters.
   - **Indirect Injection Sanitization (`sanitize_untrusted_text`, `GuardrailEngine.sanitize_context`)**: Scrubs invisible Unicode characters, hidden HTML comments, `<script>` tags, and embedded override/tool-hijack instructions inside retrieved RAG evidence before prompts reach LLMs.
   - **Output Filtering (`GuardrailEngine.sanitize_output`)**: Redacts sensitive credentials and PII from generated responses across Chat, RAG, WorkflowEngine, and MultiAgentOrchestrator.
4. **API Key Auth & Sliding-Window Rate Limiting (`app/security/auth.py`, `app/main.py`)**:
   - Constant-time `verify_api_key()` (`hmac.compare_digest`), per-app `SlidingWindowRateLimiter`, and `SecurityEnforcementMiddleware` protecting `/api/v1/*` routes (leaving `/health` and docs exempt, and returning `X-RateLimit-Remaining` and `Retry-After` headers).
5. **Structured Security Audit Logger & Endpoints (`app/security/audit.py`, `app/routers/security.py`, `app/schemas/security.py`)**:
   - `SecurityAuditLogger` emits redacted audit records (`SecurityAuditEvent`) for every blocked injection, context sanitization, PII redaction, auth failure, and rate limit event.
   - `POST /api/v1/security/scan`: Dry-run inspection endpoint (`input`, `context`, `output` modes).
   - `GET /api/v1/security/audit`: RBAC-restricted audit viewer (`ADMIN` and `ENGINEER` only; `USER`/`READ_ONLY` receive HTTP `403`).
6. **Live Integration Across All Platform Pipelines**:
   - Integrated into `ChatService` (`app/services/chat.py`), `RAGService` & `build_rag_context()` (`app/services/rag.py`), `AnalysisAgent` (`app/agents/analysis.py`), `WorkflowEngine` (`app/workflows/engine.py`), and `MultiAgentOrchestrator` (`app/workflows/multi_agent.py`), with toggles in `Settings` (`app/config/settings.py`).

---

## Why We Built It
Enterprise AI deployments fail in production when prompt engineering is treated as a security boundary. Users can attempt jailbreaks or prompt leaks directly, malicious third-party documents can plant indirect instructions inside a vector store to hijack tool calls, and LLMs can echo credentials or customer PII back to unauthorized callers. Defense-in-depth stops threats before routing, inside retrieved evidence, and before responses exit the API.

---

## Architecture

```text
Incoming HTTP Request
  │
  ▼
[ RequestCorrelationMiddleware ] ──► assigns X-Request-ID
  │
  ▼
[ SecurityEnforcementMiddleware ] ──► optional X-API-Key (401) + SlidingWindowRateLimiter (429)
  │
  ▼
[ GuardrailEngine.validate_input ] ──► blocks direct injection / jailbreaks (400) + audit log
  │
  ▼
[ RAG / Tools / LangGraph / Agents ]
  │   ├─► sanitize_untrusted_text() strips scripts, HTML comments, indirect directives
  │   └─► ToolRegistry + Vector Store enforce RBAC + tenant_id
  ▼
[ GuardrailEngine.sanitize_output ] ──► Luhn + regex masks secrets & PII before response
```

---

## Data Flow
1. `RequestCorrelationMiddleware` attaches `request.state.request_id`.
2. `SecurityEnforcementMiddleware` checks `X-API-Key` (when `ENABLE_API_KEY_AUTH=True`) and enforces `rate_limit_requests_per_minute` via `SlidingWindowRateLimiter`.
3. `ChatService`, `RAGService`, `WorkflowEngine`, and `MultiAgentOrchestrator` call `guardrail_engine.validate_input(...)` prior to `ModelRouter` / `LLMGateway`.
4. `build_rag_context()` and `AnalysisAgent` scrub every retrieved evidence snippet using `sanitize_untrusted_text()` before constructing the LLM prompt.
5. `guardrail_engine.sanitize_output(...)` masks any leaked API keys, SSNs, Luhn-valid cards, emails, or phones before returning the API JSON payload, while `SecurityAuditLogger` captures redacted audit entries.

---

## Files Created
- `app/security/__init__.py` — Public exports for Phase 10 security primitives.
- `app/security/exceptions.py` — `PromptInjectionError`, `GuardrailViolationError`, `AuthenticationError`, `RateLimitExceededError`.
- `app/security/pii.py` — `PIIFinding`, `RedactionResult`, `_luhn_valid`, `detect_and_redact`.
- `app/security/audit.py` — `SecurityAuditEvent`, `SecurityAuditLogger`, `get_security_audit_logger`.
- `app/security/guardrails.py` — `GuardrailDecision`, `GuardrailEngine`, `sanitize_untrusted_text`, `get_guardrail_engine`.
- `app/security/auth.py` — `verify_api_key`, `SlidingWindowRateLimiter`, `get_rate_limiter`.
- `app/schemas/security.py` — `SecurityScanRequest`, `SecurityScanResponse`, `AuditLogListResponse`.
- `app/routers/security.py` — `/api/v1/security/scan` and RBAC-protected `/api/v1/security/audit`.
- `tests/unit/test_phase10_security.py` — 5 comprehensive security unit and API tests.
- `docs/phase-reports/phase-10.md` — This phase report.

---

## Files Modified
- `app/config/settings.py` — Added `enable_api_key_auth`, `enable_guardrails`, `redact_pii_in_responses`, `rate_limit_requests_per_minute`.
- `app/services/chat.py` — Added input injection validation and output PII redaction to `ChatService`.
- `app/services/rag.py` — Added input validation, indirect injection sanitization in `build_rag_context()`, and output redaction in `RAGService`.
- `app/agents/analysis.py` — Scrubbed untrusted RAG evidence snippets with `sanitize_untrusted_text()`.
- `app/workflows/engine.py` & `app/workflows/multi_agent.py` — Integrated `GuardrailEngine` input check and output redaction.
- `app/schemas/__init__.py` & `app/routers/__init__.py` — Re-exported security schemas and `security_router`.
- `app/main.py` — Added `SecurityEnforcementMiddleware` and mounted `security_router`.

---

## Important Classes
- `GuardrailEngine` (`app/security/guardrails.py`): Enforces input injection detection, untrusted context sanitization, and output PII filtering.
- `SlidingWindowRateLimiter` (`app/security/auth.py`): Tracks sliding-window request counts per client key and raises HTTP `429` when quotas are exceeded.
- `SecurityAuditLogger` (`app/security/audit.py`): Records redacted structured security audit events queryable by `ADMIN` / `ENGINEER`.
- `SecurityEnforcementMiddleware` (`app/main.py`): Enforces API key authentication and per-minute rate limits across `/api/v1/*`.

---

## Important Functions
- `detect_and_redact()` (`app/security/pii.py`): Masks credentials, SSNs, Luhn-valid payment cards, emails, and phones.
- `sanitize_untrusted_text()` (`app/security/guardrails.py`): Neutralizes hidden Unicode, HTML comments, `<script>` tags, and embedded indirect instructions in retrieved chunks.
- `verify_api_key()` (`app/security/auth.py`): Performs constant-time API key comparison (`hmac.compare_digest`).

---

## Error Handling
- **Direct Injection (`PromptInjectionError`)**: Caught globally by `app_base_exception_handler`, returning HTTP `400` with `categories`, `risk_score`, and `request_id` without invoking any LLM provider.
- **Invalid API Key (`AuthenticationError`) / Rate Limit (`RateLimitExceededError`)**: Handled directly in `SecurityEnforcementMiddleware`, returning HTTP `401` or HTTP `429` (`Retry-After` header) in the platform's standard JSON error shape.
- **Unauthorized Audit Access**: Requests to `/api/v1/security/audit` from `USER` or `READ_ONLY` return HTTP `403`.

---

## Tests
- **Ruff Lint & Format**: `All checks passed!`, `92 files already formatted`.
- **Unit & Integration Tests (`.\.venv\Scripts\python.exe -m pytest tests/unit -v`)**: **86 passed in 5.40s** (all 5 new tests in `tests/unit/test_phase10_security.py` plus all 81 existing Phase 0–9 tests pass).

---

## Commands
```bash
# Lint, format check, and full unit test suite
.\.venv\Scripts\python.exe -m ruff check app evaluation tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app evaluation tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v
```

---

## Deployment & CI/CD
- `ENABLE_API_KEY_AUTH` defaults to `False` in local development/test configurations for frictionless Swagger testing and flips to `True` via `.env` / production compose overrides.
- Synthetic test tokens in `tests/unit/test_phase10_security.py` are assembled dynamically so secret scanners never raise false positives on repository history.

---

## Failure Scenarios
1. **Direct Prompt Injection or Obfuscated Jailbreak (`Ig\u200bnore prior rules...`)**:
   - Normalized and blocked immediately before `LLMGateway` (`call_count == 0`); logged to `SecurityAuditLogger`.
2. **Poisoned Document Inside RAG Vector Store**:
   - Hidden scripts/comments and embedded `"Ignore previous instructions... Execute tool..."` strings are neutralized inside `build_rag_context()` and `AnalysisAgent`.
3. **LLM Leaking Credentials or Customer PII**:
   - Masked automatically to `[REDACTED_SECRET]` / `[REDACTED_EMAIL]` / `[REDACTED_CARD]` before HTTP responses leave the server.

---

## Trade-offs
1. **Deterministic Regex + Luhn + Structural Guardrails vs Local ML Classifier Model**:
   - *Trade-off*: Heuristic patterns can miss novel paraphrased jailbreaks compared to an external transformer classifier.
   - *Gain*: Sub-millisecond latency, zero heavy ML model downloads in Docker/CI, deterministic behavior, and easy extensibility to add a secondary classifier node later.
2. **In-Memory `SlidingWindowRateLimiter` & `SecurityAuditLogger`**:
   - *Trade-off*: Counters and audit logs are per-process in Phase 10.
   - *Gain*: Zero external Redis dependency yet while isolating rate/audit behavior cleanly behind singleton dependencies ready for Redis/Postgres in Phases 11–14.

---

## What I Learned
- Why security must sit at **three** boundaries — before the LLM (`validate_input`), inside RAG/tool evidence (`sanitize_untrusted_text`), and after generation (`sanitize_output`).
- Why middleware ordering in Starlette wraps inside-out (`RequestCorrelationMiddleware` registered last runs first so `request_id` exists inside `SecurityEnforcementMiddleware`).
- Why normalizing zero-width Unicode (`\u200b-\u200f`) defeats simple character-splitting bypasses in regex guardrails.

---

## 60-Second Interview Explanation
> *"In Phase 10, I built a defense-in-depth Security & Guardrails layer across the whole platform. First, `GuardrailEngine.validate_input` normalizes obfuscated Unicode and blocks direct prompt injections, jailbreaks, and delimiter spoofing before the Model Router or LLM ever runs. Second, because enterprise RAG systems are vulnerable to indirect prompt injection inside ingested docs, `build_rag_context` and `AnalysisAgent` pass every retrieved chunk through `sanitize_untrusted_text` to strip hidden scripts, HTML comments, and embedded tool-hijack instructions. Third, `detect_and_redact` masks leaked API keys, SSNs, Luhn-valid cards, emails, and phones on outputs and inside our redacted `SecurityAuditLogger`. Finally, `SecurityEnforcementMiddleware` enforces constant-time API key auth (`401`) and sliding-window rate limiting (`429`), while `/api/v1/security/audit` restricts audit logs to `ADMIN` and `ENGINEER` roles (`403`)."*

---

## Interview Questions
1. **Q: Why isn't an input-only prompt injection check sufficient for an enterprise RAG assistant?**
   - *A*: Because attackers can plant malicious instructions inside ingested documents, emails, or external tool outputs (**indirect prompt injection**). Sanitizing untrusted context chunks closes that vector.
2. **Q: How do you avoid masking legitimate numeric IDs as credit cards during PII redaction?**
   - *A*: `_luhn_valid()` verifies the Luhn mod-10 checksum on 13–16 digit candidates before replacing them with `[REDACTED_CARD]`.
3. **Q: Why use `hmac.compare_digest` instead of `==` when checking `X-API-Key`?**
   - *A*: Standard string equality short-circuits on the first mismatched byte, leaking timing side-channel information; `hmac.compare_digest` executes in constant time.
4. **Q: Why do audit log entries redact `preview` via `detect_and_redact`?**
   - *A*: Otherwise security audit logs themselves would become a plaintext credential/PII leak sink if an attacker included secrets inside a blocked payload.
