"""
Async-safe Correlation & Distributed Trace Context using contextvars.
"""

import re
import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass

_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")

_request_id_var: ContextVar[str] = ContextVar("request_id", default="")
_trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")
_span_id_var: ContextVar[str] = ContextVar("span_id", default="")
_user_id_var: ContextVar[str] = ContextVar("user_id", default="anonymous")
_role_var: ContextVar[str] = ContextVar("role", default="USER")
_tenant_id_var: ContextVar[str] = ContextVar("tenant_id", default="default")


@dataclass
class ContextTokens:
    request_id: Token[str]
    trace_id: Token[str]
    span_id: Token[str]
    user_id: Token[str]
    role: Token[str]
    tenant_id: Token[str]


def new_trace_id() -> str:
    return uuid.uuid4().hex


def new_span_id() -> str:
    return uuid.uuid4().hex[:16]


def parse_traceparent(header_value: str | None) -> tuple[str | None, str | None]:
    """Parse W3C traceparent header (`00-<trace_id>-<parent_span_id>-<flags>`)."""
    if not header_value:
        return None, None
    match = _TRACEPARENT_RE.match(header_value.strip().lower())
    if not match:
        return None, None
    return match.group(1), match.group(2)


def bind_context(
    *,
    request_id: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    user_id: str | None = None,
    role: str | None = None,
    tenant_id: str | None = None,
) -> ContextTokens:
    """Bind observability fields for the current async execution context."""
    return ContextTokens(
        request_id=_request_id_var.set(
            request_id if request_id is not None else _request_id_var.get()
        ),
        trace_id=_trace_id_var.set(trace_id if trace_id is not None else _trace_id_var.get()),
        span_id=_span_id_var.set(span_id if span_id is not None else _span_id_var.get()),
        user_id=_user_id_var.set(user_id if user_id is not None else _user_id_var.get()),
        role=_role_var.set(role if role is not None else _role_var.get()),
        tenant_id=_tenant_id_var.set(tenant_id if tenant_id is not None else _tenant_id_var.get()),
    )


def reset_context(tokens: ContextTokens) -> None:
    """Restore previous contextvars state after exiting a span or request scope."""
    _request_id_var.reset(tokens.request_id)
    _trace_id_var.reset(tokens.trace_id)
    _span_id_var.reset(tokens.span_id)
    _user_id_var.reset(tokens.user_id)
    _role_var.reset(tokens.role)
    _tenant_id_var.reset(tokens.tenant_id)


def get_context() -> dict[str, str]:
    """Return active correlation and trace identifiers."""
    return {
        "request_id": _request_id_var.get(),
        "trace_id": _trace_id_var.get(),
        "span_id": _span_id_var.get(),
        "user_id": _user_id_var.get(),
        "role": _role_var.get(),
        "tenant_id": _tenant_id_var.get(),
    }
