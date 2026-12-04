"""
Phase 10 Security, Guardrails, PII Redaction, Auth/Rate Limiting, and Audit Logging.
"""

from app.security.audit import SecurityAuditEvent, SecurityAuditLogger, get_security_audit_logger
from app.security.auth import SlidingWindowRateLimiter, get_rate_limiter, verify_api_key
from app.security.exceptions import (
    AuthenticationError,
    GuardrailViolationError,
    PromptInjectionError,
    RateLimitExceededError,
)
from app.security.guardrails import (
    GuardrailDecision,
    GuardrailEngine,
    get_guardrail_engine,
    sanitize_untrusted_text,
)
from app.security.pii import PIIFinding, RedactionResult, detect_and_redact

__all__ = [
    "AuthenticationError",
    "GuardrailDecision",
    "GuardrailEngine",
    "GuardrailViolationError",
    "PIIFinding",
    "PromptInjectionError",
    "RateLimitExceededError",
    "RedactionResult",
    "SecurityAuditEvent",
    "SecurityAuditLogger",
    "SlidingWindowRateLimiter",
    "detect_and_redact",
    "get_guardrail_engine",
    "get_rate_limiter",
    "get_security_audit_logger",
    "sanitize_untrusted_text",
    "verify_api_key",
]
