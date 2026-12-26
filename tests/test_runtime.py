"""Exercise the integration against Home Assistant using in-memory accounts."""

import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, Mock, patch


@skipUnless(importlib.util.find_spec("homeassistant"), "Requires Home Assistant")
class Runtime(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from custom_components.leicestershire_libraries import (
            Library,
            button,
            calendar,
            config_flow,
            sensor,
        )

        self.assertIn("account", config_flow.LibraryFlow.async_get_supported_subentry_types(None))
        subs = {
            k: SimpleNamespace(title=k, data={"username": k, "password": "fake"})
            for k in ("Alpha", "Beta")
        }
        self.entry = SimpleNamespace(entry_id="fixture", subentries=subs, options={})
        self.hass = Mock()
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda f: f())
        self.lib = self.entry.runtime_data = Library(self.hass, self.entry)
        self.delay = self.enterContext(
            patch("custom_components.leicestershire_libraries.randint", return_value=5)
        )
        self.entities = {}
        self.registry = Mock()
        self.registry.async_get_entity_id.return_value = None
        self.enterContext(patch.object(button.er, "async_get", return_value=self.registry))

        def add(entities, **kwargs):
            for entity in entities:
                self.entities[entity.entity_id] = entity

        for platform in (sensor, button, calendar):
            await platform.async_setup_entry(self.hass, self.entry, add)
        self.assertEqual(len(self.entities), 17)
        self.assertEqual(
            [key for key in self.entities if key.startswith("button.")],
            ["button.household_library_refresh"],
        )
        for a in self.lib.accounts.values():
            a.client.fetch = Mock(return_value=())
        self.lib.accounts["Alpha"].client.fetch.return_value = (
            {"title": "Example", "due_date": self.lib.today + timedelta(days=4)},
        )
        for name in ("async_create_issue", "async_delete_issue"):
            self.enterContext(patch("custom_components.leicestershire_libraries.ir." + name))
        self.enterContext(
            patch("custom_components.leicestershire_libraries.asyncio.sleep", new=AsyncMock())
        )

    async def run_slot(self, now):
        with patch("custom_components.leicestershire_libraries.async_call_later") as later:
            await self.lib.tick(now)
            if later.called:
                _, delay, poll = later.call_args.args
                await poll(now + timedelta(seconds=delay))

    async def test_household_refresh_feedback(self):
        button = self.entities["button.household_library_refresh"]
        events = []
        self.lib.listeners.add(lambda: events.append(button.extra_state_attributes))
        self.assertIsNone(button.extra_state_attributes["next_refresh_allowed"])
        with patch("custom_components.leicestershire_libraries.dt.utcnow") as now:
            now.return_value = datetime(2027, 1, 2, 7, tzinfo=UTC)

            async def fetch(fn):
                self.assertTrue(events[-1]["refreshing"])
                await button.async_press()
                now.return_value += timedelta(seconds=4)
                return fn()

            self.hass.async_add_executor_job.side_effect = fetch
            await button.async_press()
            self.assertEqual(self.hass.async_add_executor_job.await_count, 2)
            self.assertTrue(all(event["refreshing"] for event in events[:-1]))
            self.assertFalse(events[-1]["refreshing"])
            self.assertEqual(events[-1]["next_refresh_allowed"], "2027-01-02T07:00:34+00:00")
            await button.async_press()
            self.assertEqual(self.hass.async_add_executor_job.await_count, 2)
            self.lib.accounts["Alpha"].client.fetch.side_effect = TimeoutError()
            now.return_value += timedelta(hours=1)
            await self.lib.refresh(None, scheduled=True)
            self.assertFalse(events[-1]["refreshing"])
            self.assertFalse(self.lib.ready(None))
            self.assertEqual(events[-1]["next_refresh_allowed"], "2027-01-02T08:00:42+00:00")

    async def test_options_and_upgrade(self):
        from unittest.mock import PropertyMock

        from custom_components.leicestershire_libraries import async_setup_entry, config_flow

        self.entry.options = {"hours": 1, "days": 4}
        self.entry.async_on_unload = Mock()
        self.entry.add_update_listener = Mock()
        self.entry.async_create_background_task = Mock(
            side_effect=lambda hass, coro, name: coro.close()
        )
        self.hass.config_entries.async_forward_entry_setups = AsyncMock()
        with patch(
            "custom_components.leicestershire_libraries.async_track_utc_time_change"
        ) as track:
            await async_setup_entry(self.hass, self.entry)
            self.hass.config_entries.async_update_entry.assert_called_once_with(
                self.entry, options={"hours": 2, "days": 4}
            )
            track.assert_called_once_with(
                self.hass, self.entry.runtime_data.tick, minute=0, second=0
            )
        self.entry.options["hours"] = 6
        with patch.object(
            config_flow.Settings, "config_entry", new_callable=PropertyMock, return_value=self.entry
        ):
            flow = config_flow.Settings()
            flow.async_show_form = Mock(side_effect=lambda **kw: kw)
            flow.async_create_entry = Mock(side_effect=lambda **kw: kw)
            schema = (await flow.async_step_init())["data_schema"]
            self.assertEqual(schema({}), {"hours": "6", "days": 4})
            saved = await flow.async_step_init(schema({"hours": "12", "days": 4}))
            self.assertEqual(saved["data"], {"hours": 12, "days": 4})

    async def test_clock_ignores_manual_refresh_and_renewal_checks(self):
        self.entry.options["hours"] = 2
        a = self.lib.accounts["Alpha"]
        with patch("custom_components.leicestershire_libraries.dt.utcnow") as now:
            now.return_value = datetime(2027, 1, 2, 6, 37, tzinfo=UTC)
            await self.lib.refresh(None)
            now.return_value = now.return_value.replace(hour=7, minute=0)
            await self.run_slot(now.return_value)
            a.client.fetch.assert_called_once()
            now.return_value = now.return_value.replace(hour=8)
            a.attempt = now.return_value
            await self.run_slot(now.return_value)
            self.assertEqual(a.client.fetch.call_count, 2)
            await self.lib.refresh(None)
            self.assertEqual(a.client.fetch.call_count, 2)

    async def test_recent_success_per_card_and_manual_override(self):
        a, b = self.lib.accounts.values()
        with patch("custom_components.leicestershire_libraries.dt.utcnow") as now:
            now.return_value = datetime(2027, 1, 2, 6, tzinfo=UTC)
            await self.lib.refresh(None)
            b.failed(TimeoutError())
            now.return_value += timedelta(minutes=15)
            await self.lib.refresh(None, scheduled=True)
            a.client.fetch.assert_called_once()
            self.assertEqual(b.client.fetch.call_count, 2)
            now.return_value += timedelta(seconds=1)
            await self.lib.refresh(None, scheduled=True)
            self.assertEqual(a.client.fetch.call_count, 2)
            self.assertEqual(b.client.fetch.call_count, 2)
            now.return_value += timedelta(seconds=30)
            await self.entities["button.household_library_refresh"].async_press()
            self.assertEqual(a.client.fetch.call_count, 3)
            self.assertEqual(b.client.fetch.call_count, 3)

    async def test_poll_waits_for_in_progress_renewal_check(self):
        from custom_components.leicestershire_libraries.services import renew

        started = asyncio.Event()
        release = asyncio.Event()

        async def execute(fn):
            started.set()
            await release.wait()
            return fn()

        for account in self.lib.accounts.values():
            account.client.overview = Mock(return_value=self.loans_page([("a", 8, "0.00")]))
        self.hass.async_add_executor_job.side_effect = execute
        check = asyncio.create_task(renew(self.lib, {"days_remaining": 1}))
        await asyncio.wait_for(started.wait(), timeout=2)
        asyncio.get_running_loop().call_soon(release.set)
        await self.lib.refresh(None, scheduled=True)
        await check
        for account in self.lib.accounts.values():
            account.client.overview.assert_called_once()
            account.client.fetch.assert_not_called()
            self.assertTrue(account.ok)
            self.assertFalse(account.busy)

    async def test_random_delay_per_slot_and_unload(self):
        from custom_components.leicestershire_libraries import async_unload_entry

        client = self.lib.accounts["Alpha"].client
        start = datetime(2027, 1, 2, 6, tzinfo=UTC)
        self.delay.side_effect = [900, 37]
        with patch("custom_components.leicestershire_libraries.async_call_later") as later:
            await self.lib.tick(start)
            self.delay.assert_called_once_with(5, 900)
            client.fetch.assert_not_called()
            self.assertEqual(later.call_args.args[1], 900)
            await later.call_args.args[2](start + timedelta(minutes=15))
            client.fetch.assert_called_once()
            await self.lib.tick(start + timedelta(hours=1))
            later.assert_called_once()
            await self.lib.tick(start + timedelta(hours=2))
            self.assertEqual(later.call_args.args[1], 37)
            self.hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
            await async_unload_entry(self.hass, self.entry)
            later.return_value.assert_called_once()
            await later.call_args.args[2](start + timedelta(hours=2, seconds=37))
            client.fetch.assert_called_once()

    async def test_quiet_hours_only_skip_clock_ticks(self):
        from custom_components.leicestershire_libraries.services import renew

        client = self.lib.accounts["Alpha"].client
        with patch("custom_components.leicestershire_libraries.dt.utcnow") as now:
            for hour in range(6):
                now.return_value = datetime(2027, 1, 2, hour, tzinfo=UTC)
                await self.run_slot(now.return_value)
            client.fetch.assert_not_called()
            await self.lib.refresh(None, scheduled=True)  # Startup read
            now.return_value += timedelta(minutes=1)
            await self.entities["button.household_library_refresh"].async_press()
            self.assertEqual(client.fetch.call_count, 2)
            client.overview = Mock(return_value=self.loans_page([("a", 1, "0.00")]))
            client.renew_one = Mock(return_value=self.loans_page([("a", 21, "0.00")]))
            result = await renew(self.lib, {"account": "Alpha", "days_remaining": 1})
            self.assertEqual(result["renewed"], 1)
            now.return_value = now.return_value.replace(hour=6, minute=0)
            await self.run_slot(now.return_value)
            self.assertEqual(client.fetch.call_count, 3)

    async def test_scheduled_retry_and_recovery_diagnostics(self):
        from custom_components.leicestershire_libraries.diagnostics import (
            async_get_config_entry_diagnostics,
        )

        a = self.lib.accounts["Alpha"]
        with patch("custom_components.leicestershire_libraries.dt.utcnow") as now:
            now.return_value = datetime(2027, 1, 2, 6, 59, 55, tzinfo=UTC)
            await self.lib.refresh(None, scheduled=True)
            a.client.fetch.side_effect = TimeoutError("private account data")
            now.return_value = now.return_value.replace(hour=8, minute=0, second=0)
            await self.run_slot(now.return_value)
            self.assertEqual(a.client.fetch.call_count, 2)
            await self.lib.refresh("Alpha")
            self.assertEqual(a.client.fetch.call_count, 2)
            now.return_value = now.return_value.replace(hour=10)
            await self.run_slot(now.return_value)
            self.assertEqual(a.client.fetch.call_count, 3)
            report = await async_get_config_entry_diagnostics(self.hass, self.entry)
            first, second = report["accounts"]
            self.assertEqual(first["consecutive_failures"], 2)
            self.assertEqual(first["last_failure_reason"], "timeout")
            self.assertEqual(first["last_failure"], now.return_value.isoformat())
            self.assertEqual(second["consecutive_failures"], 0)
            self.assertFalse(first["available"])
            a.client.fetch.side_effect = None
            now.return_value = now.return_value.replace(hour=12)
            await self.run_slot(now.return_value)
            recovered = await async_get_config_entry_diagnostics(self.hass, self.entry)
            self.assertEqual(a.client.fetch.call_count, 4)
            item = recovered["accounts"][0]
            self.assertEqual(item["consecutive_failures"], 0)
            self.assertTrue(item["available"])
            self.assertEqual(item["last_failure"], first["last_failure"])
            self.assertEqual(item["last_failure_reason"], "timeout")
            self.assertEqual(item["last_success"], now.return_value.isoformat())
            for secret in (
                "private account data",
                "Alpha",
                "Beta",
                "fake",
                "Example",
                "username",
                "password",
            ):
                self.assertNotIn(secret, str([report, recovered]))

    async def test_failed_renewal_refresh_diagnostics(self):
        from custom_components.leicestershire_libraries.services import renew

        a = self.lib.accounts["Alpha"]
        a.client.overview = Mock(side_effect=OSError("private"))
        response = await renew(self.lib, {"account": "Alpha", "days_remaining": 1})
        self.assertTrue(response["needs_checking"])
        self.assertEqual(a.last_failure_reason, "connection_error")
        self.assertEqual(a.failures, 1)

    async def test_update(self):
        await self.entities["button.household_library_refresh"].async_press()
        self.assertEqual(self.entities["sensor.household_library_loans"].native_value, 1)
        self.assertEqual(self.entities["sensor.beta_library_loans"].native_value, 0)
        self.assertEqual(
            self.entities["calendar.household_library_returns"].event.summary, "1 library book due"
        )
        self.entry.options["days"] = 2
        self.assertEqual(self.entities["sensor.alpha_library_due_soon"].native_value, 0)
        await self.lib.refresh(None)
        self.lib.accounts["Alpha"].client.fetch.assert_called_once()
        self.lib.accounts["Beta"].client.fetch.assert_called_once()

    def loans_page(self, records):
        from bs4 import BeautifulSoup

        rows = []
        for rid, days, price in records:
            due = self.lib.today + timedelta(days=days)
            rows.append(f"""<tr id="loan-row-id-{rid}" class="arena-renewal-true">
            <td class="arena-renewal-loan"><span class="arena-record-title">Book {rid}</span>
            <span class="arena-record-id">{rid}</span></td>
            <td class="arena-renewal-status">Remaining renewals 3 Renewal charge £{price}</td>
            <td class="arena-renewal-date">{due.isoformat()}</td></tr>""")
        return BeautifulSoup(
            '<div class="portlet-myLoans"><table class="arena-renewal-table">'
            + "".join(rows)
            + "</table></div>",
            "html.parser",
        )

    async def test_action_registration(self):
        from homeassistant.config_entries import ConfigEntryState

        from custom_components.leicestershire_libraries import async_setup

        self.entry.state = ConfigEntryState.LOADED
        self.hass.config_entries.async_entries.return_value = [self.entry]
        await async_setup(self.hass, {})
        calls = self.hass.services.async_register.call_args_list
        self.assertEqual(
            {c.args[1] for c in calls}, {"renew_book", "renew_account", "renew_household"}
        )
        for a in self.lib.accounts.values():
            a.client.overview = Mock(return_value=self.loans_page([("a", 8, "0.00")]))
            a.client.renew_one = Mock()
        call = next(c for c in calls if c.args[1] == "renew_household")
        payload = call.kwargs["schema"]({"days_remaining": 1})
        result = await call.args[2](SimpleNamespace(data=payload, return_response=True))
        self.assertEqual(result["results"], [])
        for a in self.lib.accounts.values():
            a.client.renew_one.assert_not_called()

    async def test_exact_day_and_fee(self):
        from custom_components.leicestershire_libraries.services import renew

        c = self.lib.accounts["Alpha"].client
        records = [("a", 1, "0.00"), ("b", 1, "1.00"), ("c", 2, "0.00"), ("d", -1, "0.00")]
        c.overview = Mock(return_value=self.loans_page(records))
        c.renew_one = Mock(return_value=self.loans_page(records[1:] + [("a", 21, "0.00")]))
        result = await renew(self.lib, {"account": "Alpha", "days_remaining": 1})
        self.assertEqual(result["renewed"], 1)
        self.assertTrue(result["needs_checking"])
        self.assertEqual(
            [b["reason"] for b in result["results"]], ["date_extended", "charge_applies"]
        )
        c.renew_one.assert_called_once_with(c.overview.return_value, 0)

    async def test_recheck_reordered_batch(self):
        from custom_components.leicestershire_libraries.services import renew

        c = self.lib.accounts["Alpha"].client
        c.overview = Mock(
            return_value=self.loans_page([("a", 1, "0.00"), ("b", 1, "0.00"), ("c", 2, "0.00")])
        )
        second = self.loans_page([("b", 1, "0.00"), ("c", 2, "2.50"), ("a", 21, "0.00")])
        c.renew_one = Mock(
            side_effect=[
                second,
                self.loans_page([("a", 21, "0.00"), ("b", 21, "0.00"), ("c", 2, "2.50")]),
            ]
        )
        result = await renew(self.lib, {"account": "Alpha"})
        self.assertEqual(result["renewed"], 2)
        self.assertEqual(result["results"][-1]["reason"], "charge_applies")
        c.renew_one.assert_called_with(second, 0)

    async def test_no_retry_after_unchanged_date(self):
        from custom_components.leicestershire_libraries.services import renew

        c = self.lib.accounts["Alpha"].client
        c.overview = Mock(return_value=self.loans_page([("a", 1, "0.00")]))
        c.renew_one = Mock(return_value=c.overview.return_value)
        data = {"account": "Alpha", "record_id": "a", "due_date": self.lib.today.isoformat()}
        self.assertTrue((await renew(self.lib, data))["needs_checking"])
        c.renew_one.assert_not_called()
        data["due_date"] = (self.lib.today + timedelta(days=1)).isoformat()
        for _ in range(2):
            self.assertTrue((await renew(self.lib, data))["needs_checking"])
        c.renew_one.assert_called_once()
        self.assertEqual(self.lib.accounts["Alpha"].items[0]["renewal_decision"], "needs_checking")

    async def test_single_account_update(self):
        await self.entities["sensor.alpha_library_loans"].async_update()
        self.lib.accounts["Alpha"].client.fetch.assert_called_once()
        self.lib.accounts["Beta"].client.fetch.assert_not_called()

    async def test_retire_only_account_buttons(self):
        from custom_components.leicestershire_libraries import DOMAIN, button

        self.registry.async_get_entity_id.side_effect = lambda domain, platform, uid: {
            ("button", DOMAIN, "fixture_Alpha_refresh"): "button.renamed",
            ("button", DOMAIN, "fixture_Beta_refresh"): "button.foreign",
        }.get((domain, platform, uid))
        self.registry.async_get.side_effect = {
            "button.renamed": SimpleNamespace(
                config_entry_id="fixture", config_subentry_id="Alpha"
            ),
            "button.foreign": SimpleNamespace(config_entry_id="other", config_subentry_id="Beta"),
        }.get
        await button.async_setup_entry(self.hass, self.entry, Mock())
        self.registry.async_remove.assert_called_once_with("button.renamed")
        self.assertEqual(
            self.entities["button.household_library_refresh"].unique_id, "fixture_household_refresh"
        )

    async def test_login_failure(self):
        from custom_components.leicestershire_libraries.client import InvalidLogin

        failed = self.lib.accounts["Beta"]
        failed.client.fetch.side_effect = InvalidLogin
        await self.lib.refresh(None)
        self.assertFalse(self.lib.ready(None))
        self.assertTrue(self.lib.ready("Alpha"))
        self.assertTrue(failed.blocked)
        failed.attempt = None
        await self.lib.refresh("Beta")
        failed.client.fetch.assert_called_once()
