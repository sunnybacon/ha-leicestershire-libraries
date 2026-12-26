"""Leicestershire Libraries."""

import asyncio
from datetime import timedelta
from random import randint

from homeassistant.const import Platform
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_utc_time_change
from homeassistant.util import dt as dt

from .client import Client, InvalidLogin, failure_reason
from .model import DEFAULT_HOURS, UK, poll_hours, scheduled_hour
from .services import register_actions

DOMAIN = "leicestershire_libraries"
MANUAL_COOLDOWN = timedelta(seconds=30)
POLL_FRESHNESS = timedelta(minutes=15)
PLATFORMS = [Platform.SENSOR, Platform.BUTTON, Platform.CALENDAR]


class Account:
    def __init__(self, sub):
        self.name = sub.title
        self.client = Client(sub.data["username"], sub.data["password"])
        self.items = ()
        self.updated = None
        self.ok = False
        self.blocked = False
        self.failures = 0
        self.last_failure = None
        self.last_failure_reason = None
        self.attempt = None
        self.busy = False
        self.uncertain = set()

    def failed(self, error):
        """Retain the last failure across recovery, without keeping the exception."""
        self.ok = False
        self.failures += 1
        self.last_failure = dt.utcnow()
        self.last_failure_reason = failure_reason(error)
        if isinstance(error, InvalidLogin):
            self.blocked = True

    def store(self, items):
        """Keep ambiguous submissions flagged while the same loan remains due."""
        if self.uncertain:
            self.uncertain.intersection_update((b["record_id"], b["due_date"]) for b in items)
            for book in items:
                if (book["record_id"], book["due_date"]) in self.uncertain:
                    book.update(
                        renewal_decision="needs_checking", renewal_reason="unverified_attempt"
                    )
        self.items = items
        self.ok = True
        self.failures = 0
        self.updated = dt.utcnow()


class Library:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.subs = dict(entry.subentries)
        self.accounts = {k: Account(v) for k, v in self.subs.items()}
        self.listeners = set()
        self.lock = asyncio.Lock()
        self.today = dt.utcnow().astimezone(UK).date()
        self.closed = False
        self.cancel_poll = None

    def notify(self):
        if not self.closed:
            for listener in tuple(self.listeners):
                listener()

    def selected(self, key):
        return {key: self.accounts[key]} if key else self.accounts

    def ready(self, key):
        accounts = self.selected(key)
        return bool(accounts) and all(a.ok for a in accounts.values())

    def items(self, key):
        return {a.name: a.items for a in self.selected(key).values()}

    async def tick(self, now):
        today = now.astimezone(UK).date()
        if today != self.today:
            self.today = today
            self.notify()
        if self.closed or not scheduled_hour(now, self.entry.options.get("hours", DEFAULT_HOURS)):
            return
        # Give on-the-hour renewal automations a head start on the shared lock.
        delay = randint(5, 900)

        async def poll(when):
            self.cancel_poll = None
            # Options can change while a scheduled poll is waiting.
            if self.closed or when >= now + timedelta(hours=1):
                return
            if scheduled_hour(now, self.entry.options.get("hours", DEFAULT_HOURS)):
                await self.refresh(None, scheduled=True)

        self.cancel_poll = async_call_later(self.hass, delay, poll)

    async def refresh(self, key, scheduled=False):
        try:
            await self._refresh_accounts(key, scheduled)
        finally:
            # Publish idle even on cancellation. Keep the busy indication across cards.
            self.notify()

    async def _refresh_accounts(self, key, scheduled):
        cutoff = dt.utcnow() - POLL_FRESHNESS if scheduled else None
        for sid, a in self.selected(key).items():
            if self.closed or a.blocked or a.busy:
                continue
            if not scheduled and a.attempt and dt.utcnow() - a.attempt < MANUAL_COOLDOWN:
                continue
            a.busy = True
            try:
                async with self.lock:
                    if self.closed:
                        return
                    # A renewal may have finished while we waited for the lock.
                    if cutoff and a.ok and a.updated and a.updated >= cutoff:
                        continue
                    if a.blocked:
                        continue
                    a.attempt = dt.utcnow()
                    self.notify()
                    try:
                        items = await self.hass.async_add_executor_job(a.client.fetch)
                    except Exception as error:
                        a.failed(error)
                        if a.blocked and not self.closed:
                            ir.async_create_issue(
                                self.hass,
                                DOMAIN,
                                "login_" + sid,
                                is_fixable=False,
                                severity=ir.IssueSeverity.ERROR,
                                translation_key="login",
                                translation_placeholders={"name": a.name},
                            )
                    else:
                        a.store(items)
                        if not self.closed:
                            ir.async_delete_issue(self.hass, DOMAIN, "login_" + sid)
                    self.notify()
                    if len(self.accounts) > 1:
                        await asyncio.sleep(2)
            finally:
                a.busy = False


async def changed(hass, entry):
    lib = entry.runtime_data
    if lib.subs != dict(entry.subentries):
        for sid in lib.subs.keys() - entry.subentries.keys():
            ir.async_delete_issue(hass, DOMAIN, "login_" + sid)
        await hass.config_entries.async_reload(entry.entry_id)
    else:
        lib.notify()


async def async_setup(hass, config):
    register_actions(hass, DOMAIN)
    return True


async def async_setup_entry(hass, entry):
    hours = poll_hours(entry.options.get("hours", DEFAULT_HOURS))
    if entry.options.get("hours", DEFAULT_HOURS) != hours:
        hass.config_entries.async_update_entry(entry, options={**entry.options, "hours": hours})
    lib = entry.runtime_data = Library(hass, entry)
    entry.async_on_unload(entry.add_update_listener(changed))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_utc_time_change(hass, lib.tick, minute=0, second=0))
    entry.async_create_background_task(
        hass, lib.refresh(None, scheduled=True), "library_initial_read"
    )
    return True


async def async_unload_entry(hass, entry):
    success = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if success:
        entry.runtime_data.closed = True
        if entry.runtime_data.cancel_poll:
            entry.runtime_data.cancel_poll()
    return success


async def async_remove_entry(hass, entry):
    for sid in entry.subentries:
        ir.async_delete_issue(hass, DOMAIN, "login_" + sid)
