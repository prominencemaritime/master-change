#src/date_formatter.py
from datetime import timedelta


def duration_hours(hours: float) -> str:
    """Format a number of hours as e.g. '1d 2h 30m' (seconds shown only when present)."""
    td = timedelta(hours=float(hours))
    minutes, seconds = divmod(td.seconds, 60)
    whole_hours, minutes = divmod(minutes, 60)

    parts = []
    if td.days:
        parts.append(f"{td.days}d")
    if whole_hours:
        parts.append(f"{whole_hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds:
        parts.append(f"{seconds}s")

    return " ".join(parts)
