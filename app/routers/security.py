"""
Security API Router exposing dry-run guardrail/PII scanning and RBAC-protected audit logs.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, status

from app.exceptions.handlers import AppBaseException
from app.schemas.security import (
    AuditLogListResponse,
    SecurityScanRequest,
    SecurityScanResponse,
)
from app.security import (
    GuardrailEngine,
    SecurityAuditLogger,
    get_guardrail_engine,
    get_security_audit_logger,
)
from app.tools.base import Role

router = APIRouter(prefix="/api/v1/security", tags=["Security"])

_AUDIT_ALLOWED_ROLES: frozenset[Role] = frozenset({"ADMIN", "ENGINEER"})


@router.post("/scan", response_model=SecurityScanResponse, summary="Scan Text With Guardrails")
async def security_scan_endpoint(
    http_request: Request,
    payload: SecurityScanRequest,
    guardrails: Annotated[GuardrailEngine, Depends(get_guardrail_engine)],
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
    x_user_id: Annotated[str, Header(alias="X-User-ID")] = "anonymous",
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> SecurityScanResponse:
    """Inspect text for prompt injection, indirect context hijacking, or PII/secret leaks."""
    request_id = (
        x_request_id
        or getattr(http_request.state, "request_id", None)
        or f"sec-{uuid.uuid4().hex[:12]}"
    )

    if payload.mode == "context":
        clean_text, cats = guardrails.sanitize_context(payload.text, request_id=request_id)
        if payload.redact_pii:
            out_dec = guardrails.sanitize_output(
                clean_text,
                redact_pii=True,
                request_id=request_id,
                user_id=x_user_id,
                role=x_user_role,
            )
            return SecurityScanResponse(
                allowed=True,
                blocked=False,
                risk_score=0.5 if cats else out_dec.risk_score,
                categories=sorted(set(cats + out_dec.categories)),
                matched_rules=[],
                sanitized_text=out_dec.sanitized_text,
                pii_redactions=out_dec.pii_redactions,
            )
        return SecurityScanResponse(
            allowed=True,
            blocked=False,
            risk_score=0.5 if cats else 0.0,
            categories=cats,
            matched_rules=[],
            sanitized_text=clean_text,
            pii_redactions=0,
        )

    if payload.mode == "output":
        dec = guardrails.sanitize_output(
            payload.text,
            redact_pii=payload.redact_pii,
            request_id=request_id,
            user_id=x_user_id,
            role=x_user_role,
        )
        return SecurityScanResponse(**dec.model_dump())

    dec = guardrails.validate_input(
        payload.text,
        raise_on_block=False,
        redact_pii=payload.redact_pii,
        request_id=request_id,
        user_id=x_user_id,
        role=x_user_role,
    )
    return SecurityScanResponse(**dec.model_dump())


@router.get("/audit", response_model=AuditLogListResponse, summary="List Security Audit Events")
async def security_audit_endpoint(
    audit_logger: Annotated[SecurityAuditLogger, Depends(get_security_audit_logger)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    x_user_role: Annotated[Role, Header(alias="X-User-Role")] = "USER",
) -> AuditLogListResponse:
    """Return recent security audit events (ADMIN and ENGINEER roles only)."""
    if x_user_role not in _AUDIT_ALLOWED_ROLES:
        raise AppBaseException(
            f"Role '{x_user_role}' is not authorized to view security audit logs.",
            status_code=status.HTTP_403_FORBIDDEN,
            details={"role": x_user_role},
        )
    events = audit_logger.list_events(limit=limit)
    return AuditLogListResponse(count=len(events), events=events)
