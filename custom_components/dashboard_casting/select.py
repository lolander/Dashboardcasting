"""What the screen shows: dashboard, photo frame, night clock or off."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import MODES, SIGNAL_SCREEN
from .entity import CastingEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([ModeSelect(entry)])


class ModeSelect(CastingEntity, SelectEntity):
    _attr_options = list(MODES)
    _attr_icon = "mdi:monitor-dashboard"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "mode")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_SCREEN.format(self.entry.entry_id), self._upd))

    @callback
    def _upd(self) -> None:
        self.async_write_ha_state()

    @property
    def current_option(self) -> str:
        return self.obj.mode

    @property
    def extra_state_attributes(self):
        return {"night": self.obj.night(), "media_player": self.obj.player}

    async def async_select_option(self, option: str) -> None:
        self.obj.set_mode(option)
