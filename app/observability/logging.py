"""
Structured JSON Logging bound to request/trace contextvars with PII redaction.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

from app.observability.context import get_context
from app.security.pii import detect_and_redact


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON enriched with correlation and trace IDs."""

    def format(self, record: logging.LogRecord) -> str:
        ctx = get_context()
        raw_msg = record.getMessage()
        safe_msg = detect_and_redact(raw_msg).redacted_text if raw_msg else ""

        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": safe_msg,
        }
        for key in ("request_id", "trace_id", "span_id", "user_id", "role", "tenant_id"):
            val = ctx.get(key)
            if val:
                payload[key] = val

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, separators=(",", ":"))


def configure_logging(*, level: str = "INFO", json_format: bool = True) -> None:
    """Apply structured JSON formatting (or readable text) across application loggers."""
    root = logging.getLogger()
    log_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(log_level)

    if not json_format:
        return

    formatter = JsonLogFormatter()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        root.addHandler(handler)
    else:
        for handler in root.handlers:
            handler.setFormatter(formatter)
