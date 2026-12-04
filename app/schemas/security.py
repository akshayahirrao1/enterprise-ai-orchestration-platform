"""
Pydantic schemas for the Phase 10 Security Guardrails & Audit Log API.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.security.audit import SecurityAuditEvent


class SecurityScanRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000, description="Text payload to inspect")
    mode: Literal["input", "context", "output"] = Field(
        default="input",
        description="Inspection mode: input prompt injection, untrusted RAG context, or output PII",
    )
    redact_pii: bool = Field(
        default=True,
        description="Whether to mask detected PII and credentials in sanitized_text",
    )


class SecurityScanResponse(BaseModel):
    allowed: bool
    blocked: bool
    risk_score: float = 0.0
    categories: list[str] = Field(default_factory=list)
    matched_rules: list[str] = Field(default_factory=list)
    sanitized_text: str
    pii_redactions: int = 0


class AuditLogListResponse(BaseModel):
    count: int
    events: list[SecurityAuditEvent] = Field(default_factory=list)
