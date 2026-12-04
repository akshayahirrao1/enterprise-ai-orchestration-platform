"""
Time and Date Lookup Tool supporting UTC, UTC±HH:MM offsets, and IANA timezones.
"""

import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from app.tools.base import BaseTool, ErrorBehavior, Role, ToolContext

_UTC_OFFSET_RE = re.compile(r"^UTC([+-])(\d{2}):(\d{2})$", re.IGNORECASE)


def _resolve_timezone(tz_name: str) -> tzinfo:
    if tz_name.upper() == "UTC":
        return UTC
    offset_match = _UTC_OFFSET_RE.match(tz_name)
    if offset_match:
        sign, hours_s, mins_s = offset_match.groups()
        hours, mins = int(hours_s), int(mins_s)
        if hours > 23 or mins > 59:
            raise ValueError(f"Invalid UTC offset '{tz_name}'.")
        delta = timedelta(hours=hours, minutes=mins)
        return timezone(delta if sign == "+" else -delta)
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone '{tz_name}'.") from exc


class TimeDateInput(BaseModel):
    timezone_name: str = Field(
        default="UTC",
        min_length=1,
        max_length=64,
        description="Timezone name: 'UTC', 'UTC+05:30', or IANA zone like 'America/New_York'",
    )


class TimeDateOutput(BaseModel):
    timezone: str
    iso_timestamp: str
    date: str
    time: str
    day_of_week: str
    unix_epoch: int


class TimeDateTool(BaseTool):
    """Returns current date and time information for a requested timezone."""

    name = "time_date"
    description = "Get the current date, time, day of week, and UTC/IANA timestamp."
    input_schema = TimeDateInput
    output_schema = TimeDateOutput
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    timeout_seconds = 2.0
    error_behavior: ErrorBehavior = "return_error"

    async def run(self, validated_input: BaseModel, context: ToolContext) -> TimeDateOutput:
        assert isinstance(validated_input, TimeDateInput)
        tz_name = validated_input.timezone_name.strip()
        tz = _resolve_timezone(tz_name)

        now = datetime.now(tz)
        return TimeDateOutput(
            timezone=tz_name,
            iso_timestamp=now.isoformat(),
            date=now.strftime("%Y-%m-%d"),
            time=now.strftime("%H:%M:%S"),
            day_of_week=now.strftime("%A"),
            unix_epoch=int(now.timestamp()),
        )
