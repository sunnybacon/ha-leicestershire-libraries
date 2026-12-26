"""One household, with a subentry for each independently authenticated card."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import slugify

from . import DOMAIN
from .client import Client, InvalidLogin
from .model import DEFAULT_HOURS, POLL_HOURS, poll_hours

MASK = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))


class LibraryFlow(config_entries.ConfigFlow, domain=DOMAIN):
    async def async_step_user(self, user_input=None):
        self._async_abort_entries_match({})
        if user_input is not None:
            return self.async_create_entry(title="Leicestershire Libraries", data={})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry):
        return {"account": AccountFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return Settings()


class Settings(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**user_input, "hours": poll_hours(user_input["hours"])}
            )
        current = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "hours", default=str(current.get("hours", DEFAULT_HOURS))
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[str(h) for h in POLL_HOURS],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required("days", default=current.get("days", 7)): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=21)
                    ),
                }
            ),
        )


class AccountFlow(config_entries.ConfigSubentryFlow):
    async def async_step_user(self, user_input=None):
        return await self.form(user_input, None)

    async def async_step_reconfigure(self, user_input=None):
        return await self.form(user_input, self._get_reconfigure_subentry())

    async def form(self, data, old):
        entry = self._get_entry()
        errors = {}
        if data:
            name = data["name"].strip()
            card = "".join(data["username"].split())
            pin = data["password"]
            if not name or not card or not pin:
                errors["base"] = "invalid_auth"
            elif slugify(name) in ("", "household") or any(
                slugify(sub.title) == slugify(name)
                or sub.data["username"].casefold() == card.casefold()
                for sub in entry.subentries.values()
                if sub != old
            ):
                errors["base"] = "duplicate"
            else:
                try:
                    await self.hass.async_add_executor_job(Client(card, pin).fetch)
                except InvalidLogin:
                    errors["base"] = "invalid_auth"
                except Exception:
                    errors["base"] = "cannot_connect"
                else:
                    credentials = {"username": card, "password": pin}
                    if old:
                        return self.async_update_and_abort(entry, old, title=name, data=credentials)
                    return self.async_create_entry(title=name, data=credentials)
        return self.async_show_form(
            step_id="reconfigure" if old else "user",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("name", default=old.title if old else ""): str,
                    vol.Required("username"): MASK,
                    vol.Required("password"): MASK,
                }
            ),
        )
