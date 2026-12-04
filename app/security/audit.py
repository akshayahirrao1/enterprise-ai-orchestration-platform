"""
Structured Security Audit Logger tracking guardrail blocks, auth failures,
rate limits, and PII redactions.
"""

import logging
from collections import deque
from datetime import UTC, datetime
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from app.security.pii import detect_and_redact

_audit_log = logging.getLogger("security.audit")

SecuritySeverity = Literal["low", "medium", "high", "critical"]
SecurityAction = Literal["blocked", "sanitized", "denied", "allowed"]


class SecurityAuditEvent(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    request_id: str
    event_type: str
    severity: SecuritySeverity
    action: SecurityAction
    user_id: str = "anonymous"
    role: str = "USER"
    tenant_id: str = "default"
    categories: list[str] = Field(default_factory=list)
    detail: str = ""
    preview: str = ""


class SecurityAuditLogger:
    """In-memory bounded audit buffer backed by structured Python logging."""

    def __init__(self, max_events: int = 500) -> None:
        self._events: deque[SecurityAuditEvent] = deque(maxlen=max_events)

    def record(
        self,
        *,
        request_id: str,
        event_type: str,
        severity: SecuritySeverity,
        action: SecurityAction,
        user_id: str = "anonymous",
        role: str = "USER",
        tenant_id: str = "default",
        categories: list[str] | None = None,
        detail: str = "",
        raw_preview: str = "",
    ) -> SecurityAuditEvent:
        """Store a PII-redacted audit record and emit a structured log entry."""
        safe_preview = detect_and_redact(raw_preview[:160]).redacted_text if raw_preview else ""
        event = SecurityAuditEvent(
            request_id=request_id,
            event_type=event_type,
            severity=severity,
            action=action,
            user_id=user_id,
            role=role,
            tenant_id=tenant_id,
            categories=categories or [],
            detail=detail,
            preview=safe_preview,
        )
        self._events.append(event)
        _audit_log.warning(
            "security_audit event=%s severity=%s action=%s request_id=%s role=%s categories=%s",
            event.event_type,
            event.severity,
            event.action,
            event.request_id,
            event.role,
            ",".join(event.categories),
        )
        return event

    def list_events(self, limit: int = 50) -> list[SecurityAuditEvent]:
        """Return most recent audit events (newest first)."""
        capped = max(1, min(limit, len(self._events) or 1))
        return list(reversed(list(self._events)))[:capped]

    def clear(self) -> None:
        self._events.clear()


@lru_cache(maxsize=1)
def get_security_audit_logger() -> SecurityAuditLogger:
    """Return shared singleton SecurityAuditLogger instance."""
    return SecurityAuditLogger()
