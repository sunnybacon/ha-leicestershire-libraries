"""Local calculations shared by sensors and calendar."""

from datetime import timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
DAY = timedelta(days=1)
POLL_HOURS = (2, 3, 4, 6, 8, 12, 24)
DEFAULT_HOURS = POLL_HOURS[0]


def poll_hours(value):
    """Round legacy intervals up so upgrades never increase polling frequency."""
    return next(hours for hours in POLL_HOURS if hours >= int(value))


def scheduled_hour(now, hours):
    """Anchor each day's slots to 06:00 UK time, including on clock changes."""
    local = now.astimezone(UK)
    return local.minute == 0 and 6 <= local.hour < 22 and (local.hour - 6) % hours == 0


def books(accounts, today):
    result = []
    for name, items in accounts.items():
        for item in items:
            due = item["due_date"]
            result.append(
                dict(
                    item,
                    account=name,
                    due_date=due.isoformat(),
                    days_remaining=(due - today).days,
                    overdue=due < today,
                )
            )
    return sorted(result, key=lambda b: (b["due_date"], b["title"].casefold(), b["account"]))


def reading(key, accounts, today, threshold, household):
    rows = books(accounts, today)
    attrs = {}
    if key == "overdue":
        rows = [b for b in rows if b["overdue"]]
    elif key == "due_soon":
        rows = [b for b in rows if 0 <= b["days_remaining"] <= threshold]
        attrs["threshold_days"] = threshold
    elif key == "next_return":
        rows = [b for b in rows if b["due_date"] == rows[0]["due_date"]]
        attrs.update(
            days_remaining=rows[0]["days_remaining"] if rows else None,
            book_count=len(rows),
        )
    if household:
        attrs["accounts"] = {name: sum(b["account"] == name for b in rows) for name in accounts}
        if key == "loans":
            attrs["account_count"] = len(accounts)
    else:
        for b in rows:
            del b["account"]
    state = len(rows)
    if key == "next_return":
        from datetime import date

        state = date.fromisoformat(rows[0]["due_date"]) if rows else None
        rows = [
            {"account": b["account"], "title": b["title"]} if household else b["title"]
            for b in rows
        ]
    return state, dict(attrs, books=rows)


def grouped(accounts, today):
    from datetime import date

    for iso, group in groupby(books(accounts, today), key=lambda b: b["due_date"]):
        rows = list(group)
        lines = []
        for name in accounts:
            titles = [b["title"] for b in rows if b["account"] == name]
            if titles:
                lines.append(f"{name} ({len(titles)})")
                lines.extend("• " + title for title in titles)
        count = len(rows)
        yield (
            date.fromisoformat(iso),
            f"{count} library book{'s' if count != 1 else ''} due",
            "\n".join(lines),
        )
