"""Per-card and household sensors."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory

from .entity import LibraryEntity
from .model import reading

SENSORS = {
    "loans": "Books on loan",
    "overdue": "Books overdue",
    "due_soon": "Books due soon",
    "next_return": "Next return date",
    "last_update": "Last successful update",
}


async def async_setup_entry(hass, entry, async_add_entities):
    for sid in (None, *entry.subentries):
        async_add_entities([LibrarySensor(entry, sid, k) for k in SENSORS], config_subentry_id=sid)


class LibrarySensor(LibraryEntity, SensorEntity):
    _unrecorded_attributes = frozenset({"books", "accounts"})

    def __init__(self, entry, sid, key):
        super().__init__(entry, sid, key, SENSORS[key], "sensor")
        self.key = key
        if key == "next_return":
            self._attr_device_class = SensorDeviceClass.DATE
        if key == "last_update":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def snapshot(self):
        if self.key == "last_update":
            stamps = {a.name: a.updated for a in self.lib.selected(self.sid).values()}
            value = min(stamps.values()) if stamps and all(stamps.values()) else None
            return value, {} if self.sid else {
                "accounts": {n: t.isoformat() if t else None for n, t in stamps.items()}
            }
        return reading(
            self.key,
            self.lib.items(self.sid),
            self.lib.today,
            self.lib.entry.options.get("days", 7),
            self.sid is None,
        )

    @property
    def available(self):
        if self.key == "last_update":
            return self.native_value is not None
        return super().available

    @property
    def native_value(self):
        return self.snapshot()[0]

    @property
    def extra_state_attributes(self):
        return self.snapshot()[1] if self.available else {}
