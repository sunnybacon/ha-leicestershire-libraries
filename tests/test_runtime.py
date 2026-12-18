"""Exercise the integration against Home Assistant using in-memory accounts."""

import importlib.util
from datetime import timedelta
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
