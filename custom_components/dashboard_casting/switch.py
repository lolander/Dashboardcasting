"""Automatic control on/off (off = the screen is left alone)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import CastingEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([AutomaticSwitch(entry)])


class AutomaticSwitch(CastingEntity, SwitchEntity, RestoreEntity):
    _attr_icon = "mdi:auto-mode"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "automatic")

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_state()
        if last is not None:
            self.obj.enabled = last.state != "off"

    @property
    def is_on(self) -> bool:
        return self.obj.enabled

    async def async_turn_on(self, **kwargs) -> None:
        self.obj.enabled = True
        self.async_write_ha_state()
        await self.obj.evaluate()

    async def async_turn_off(self, **kwargs) -> None:
        self.obj.enabled = False
        self.async_write_ha_state()
