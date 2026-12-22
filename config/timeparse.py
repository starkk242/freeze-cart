from datetime import UTC, datetime


def parse_utc(value):
    """ISO 8601 date-time with a timezone -> aware UTC datetime. Raises ValueError."""
    # fromisoformat accepts any separator character; ISO 8601 only allows T.
    if "T" not in value.upper():
        raise ValueError("not an ISO 8601 date-time")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timezone is required")
    try:
        return parsed.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("date out of range") from exc
