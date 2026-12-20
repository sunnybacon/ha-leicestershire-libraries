"""Explicit, serialised free renewals. Polling never invokes these actions."""

import asyncio
from functools import partial

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt

from .client import InvalidLogin, parse_dates
from .model import UK

TEXT = vol.All(str, vol.Length(min=1))
ACCOUNT = {vol.Required("account"): TEXT}
WINDOW = {
    vol.Optional("days_remaining"): vol.All(
        vol.Coerce(str), vol.Match(r"^[0-9]{1,2}$"), vol.Coerce(int), vol.Range(min=0, max=21)
    )
}
SCHEMAS = {
    "renew_book": vol.Schema(
        {**ACCOUNT, vol.Required("record_id"): TEXT, vol.Required("due_date"): TEXT}
    ),
    "renew_account": vol.Schema({**ACCOUNT, **WINDOW}),
    "renew_household": vol.Schema(WINDOW),
}


def register_actions(hass, domain):
    async def handle(call):
        entries = hass.config_entries.async_entries(domain)
        if len(entries) != 1 or entries[0].state != ConfigEntryState.LOADED:
            raise ServiceValidationError("A loaded library household is required")
        result = await renew(entries[0].runtime_data, call.data)
        return result if call.return_response else None

    for name, schema in SCHEMAS.items():
        hass.services.async_register(
            domain, name, handle, schema=schema, supports_response=SupportsResponse.OPTIONAL
        )


def record(account, book=None, outcome="needs_checking", reason="unavailable", new_date=None):
    result = {"account": account.name, "outcome": outcome, "reason": reason}
    if book:
        result.update(
            title=book["title"], record_id=book["record_id"], due_date=book["due_date"].isoformat()
        )
    if new_date:
        result["new_due_date"] = new_date.isoformat()
    return result


def snapshot(page, account):
    items = parse_dates(page, details=True)
    account.store(items)
    return items


async def process(lib, account, data, results):
    execute = lib.hass.async_add_executor_job
    client = account.client
    account.attempt = dt.utcnow()
    try:
        page = await execute(client.overview)
        books = snapshot(page, account)
    except InvalidLogin as error:
        account.failed(error)
        results.append(record(account, reason="sign_in_required"))
        return
    except Exception as error:
        account.failed(error)
        results.append(record(account, reason="refresh_failed"))
        return

    today = dt.utcnow().astimezone(UK).date()
    lib.today = today
    window = lib.entry.options.get("days", 7)
    exact = data.get("days_remaining")
    if "record_id" in data:
        targets = [b for b in books if b["record_id"] == data["record_id"]]
        if len(targets) != 1 or targets[0]["due_date"].isoformat() != data["due_date"]:
            results.append(record(account, reason="missing_or_changed_loan"))
            return
    else:
        targets = [
            b
            for b in books
            if 0 <= (b["due_date"] - today).days <= window
            and (exact is None or (b["due_date"] - today).days == exact)
        ]

    targets.sort(key=lambda b: b["due_date"])
    for position, target in enumerate(targets):
        key = (target["record_id"], target["due_date"])
        if lib.closed or dt.utcnow().astimezone(UK).date() != today:
            results.append(record(account, target, reason="session_changed"))
            continue
        if key in account.uncertain:
            results.append(record(account, target, reason="unverified_attempt"))
            continue
        if not 0 <= (target["due_date"] - today).days <= window:
            results.append(record(account, target, "skipped", "outside_window"))
            continue
        if target["renewal_decision"] != "renewable":
            results.append(
                record(account, target, target["renewal_decision"], target["renewal_reason"])
            )
            continue
        matches = [(i, b) for i, b in enumerate(books) if b["record_id"] == key[0]]
        if (
            len(matches) != 1
            or matches[0][1]["title"] != target["title"]
            or matches[0][1]["due_date"] != key[1]
        ):
            results.append(record(account, target, reason="missing_or_changed_loan"))
            continue
        index, current = matches[0]
        if current["renewal_decision"] != "renewable":
            results.append(
                record(account, current, current["renewal_decision"], current["renewal_reason"])
            )
            continue
        account.uncertain.add(key)
        try:
            page = await execute(partial(client.renew_one, page, index))
            books = snapshot(page, account)
        except Exception as error:
            # A lost response is not proof of a failed transaction. Stop this batch.
            account.failed(error)
            results.append(record(account, target, reason="unverified_attempt"))
            results.extend(
                record(account, b, reason="batch_stopped") for b in targets[position + 1 :]
            )
            return
        updated = [b for b in books if b["record_id"] == key[0]]
        if (
            len(updated) != 1
            or updated[0]["title"] != target["title"]
            or updated[0]["due_date"] <= key[1]
        ):
            results.append(record(account, target, reason="unverified_attempt"))
            results.extend(
                record(account, b, reason="batch_stopped") for b in targets[position + 1 :]
            )
            return
        results.append(record(account, target, "renewed", "date_extended", updated[0]["due_date"]))
        if position + 1 < len(targets):
            await asyncio.sleep(1)


async def renew(lib, data):
    accounts = [
        a for a in lib.accounts.values() if "account" not in data or a.name == data["account"]
    ]
    if not accounts or ("account" in data and len(accounts) != 1):
        raise ServiceValidationError("Select a configured account by its exact display name")
    if data.get("days_remaining", 0) > lib.entry.options.get("days", 7):
        raise ServiceValidationError("Requested days exceed the configured due-soon window")
    results = []
    async with lib.lock:
        for account in accounts:
            if lib.closed or account.blocked:
                results.append(
                    record(account, reason="sign_in_required" if account.blocked else "unavailable")
                )
                continue
            await process(lib, account, data, results)
            lib.notify()
    return {
        "results": results,
        "renewed": sum(r["outcome"] == "renewed" for r in results),
        "needs_checking": any(r["outcome"] == "needs_checking" for r in results),
    }
