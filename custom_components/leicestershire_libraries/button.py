"""One manual refresh control for the whole household."""

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers import entity_registry as er

from . import DOMAIN
from .entity import LibraryEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Refresh(entry, None, "refresh", "Refresh", "button")])
    # Retire only pre-beta.3 card buttons, even if the user renamed their entity IDs.
    registry = er.async_get(hass)
    for sid in entry.subentries:
        unique_id = f"{entry.entry_id}_{sid}_refresh"
        entity_id = registry.async_get_entity_id("button", DOMAIN, unique_id)
        if entity_id is None:
            continue
        old = registry.async_get(entity_id)
        if old and old.config_entry_id == entry.entry_id and old.config_subentry_id == sid:
            registry.async_remove(entity_id)


class Refresh(LibraryEntity, ButtonEntity):
    _attr_icon = "mdi:refresh"

    @property
    def available(self):
        return any(not a.blocked for a in self.lib.accounts.values())

    async def async_press(self):
        await self.lib.refresh(None)
