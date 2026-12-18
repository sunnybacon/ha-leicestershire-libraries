"""Manual refresh controls."""

from homeassistant.components.button import ButtonEntity

from .entity import LibraryEntity


async def async_setup_entry(hass, entry, async_add_entities):
    for sid in (None, *entry.subentries):
        async_add_entities(
            [Refresh(entry, sid, "refresh", "Refresh", "button")],
            config_subentry_id=sid,
        )


class Refresh(LibraryEntity, ButtonEntity):
    _attr_icon = "mdi:refresh"

    @property
    def available(self):
        return any(not a.blocked for a in self.lib.selected(self.sid).values())

    async def async_press(self):
        await self.lib.refresh(self.sid)
