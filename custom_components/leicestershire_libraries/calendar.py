"""One all-day event per return date."""

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.exceptions import HomeAssistantError

from .entity import LibraryEntity
from .model import DAY, UK, grouped


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Returns(entry, None, "returns", "Returns", "calendar")])


class Returns(LibraryEntity, CalendarEntity):
    _attr_supported_features = 0
    _unrecorded_attributes = frozenset({"description"})

    def events(self):
        for day, title, body in grouped(self.lib.items(None), self.lib.today):
            yield CalendarEvent(
                start=day,
                end=day + DAY,
                summary=title,
                description=body,
                uid=f"returns-{day.isoformat()}",
            )

    @property
    def event(self):
        if not self.available:
            return None
        return next((e for e in self.events() if e.start >= self.lib.today), None)

    async def async_get_events(self, hass, start_date, end_date):
        if not self.available:
            raise HomeAssistantError("Loan data unavailable")
        return [
            e
            for e in self.events()
            if datetime.combine(e.start, datetime.min.time(), UK) < end_date
            and datetime.combine(e.end, datetime.min.time(), UK) > start_date
        ]
