"""Example skill: give the current local date and time.

Claude does not know the current time; this tiny skill shows how to plug in a
tool. Future integrations follow the same pattern.
"""

from datetime import datetime

from . import skill


@skill(
    name="current_datetime",
    description=(
        "Returns the user's current local date and time. "
        "Use it whenever a question depends on today's date or the time."
    ),
)
def current_datetime() -> str:
    now = datetime.now().astimezone()
    return f"{now:%A %d %B %Y, %H:%M} (timezone {now.tzname()}, ISO {now.isoformat()})"
