"""Connected: the page on the screen reports in every 5 seconds (the watchdog repairs it when it stops)."""

from __future__ import annotations

import datetime as dt

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from .const import SIGNAL_SCREEN
from .entity import CastingEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([Connected(entry)])


class Connected(CastingEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "connected")
        self._last: bool | None = None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_SCREEN.format(self.entry.entry_id), self._upd))
        self.async_on_remove(async_track_time_interval(self.hass, self._upd, dt.timedelta(seconds=5)))

    @callback
    def _upd(self, *_) -> None:
        if self.obj.alive != self._last:
            self._last = self.obj.alive
            self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return self.obj.alive
