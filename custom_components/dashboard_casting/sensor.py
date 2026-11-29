"""Photo source: number of photos (and the status of the last fetch)."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SIGNAL_PHOTOS
from .entity import CastingEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([PhotoCount(entry)])


class PhotoCount(CastingEntity, SensorEntity):
    _attr_icon = "mdi:image-multiple"
    _attr_native_unit_of_measurement = "photos"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "photos")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_PHOTOS, self._upd))

    @callback
    def _upd(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self.obj.photos)

    @property
    def extra_state_attributes(self):
        return {"status": self.obj.status}
