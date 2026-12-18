"""Associate entities with the household or the card subentry."""

from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.util import slugify

from . import DOMAIN


class LibraryEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, entry, sid, key, name, domain):
        self.lib = entry.runtime_data
        self.sid = sid
        owner = self.lib.accounts[sid].name if sid else "Household"
        uid = f"{entry.entry_id}_{sid or 'household'}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, uid)}, name=f"{owner} Library")
        self._attr_unique_id = f"{uid}_{key}"
        self._attr_name = name
        self.entity_id = f"{domain}.{slugify(owner)}_library_{key}"

    @property
    def available(self):
        return self.lib.ready(self.sid)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.lib.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda: self.lib.listeners.discard(self.async_write_ha_state))

    async def async_update(self):
        await self.lib.refresh(self.sid)
