"""Helpers shared by the model modules (timestamps, CHECK constraint text)."""
from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc)


def utcnow_naive():
    """Current UTC time without tzinfo, for the older columns stored as naive UTC (replaces deprecated datetime.utcnow)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _in(col: str, values) -> str:
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"
