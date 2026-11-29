"""Buttons: show the home view now (screen), fetch photos now (source), test ring (doorbell)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import KIND, KIND_DOORBELL, KIND_SCREEN, KIND_SOURCE
from .entity import CastingEntity

KEYS = {KIND_SCREEN: ("cast_home", "mdi:cast"), KIND_SOURCE: ("refresh", "mdi:image-sync"),
        KIND_DOORBELL: ("test_ring", "mdi:doorbell")}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([Action(entry)])


class Action(CastingEntity, ButtonEntity):
    def __init__(self, entry: ConfigEntry) -> None:
        self.kind = entry.data.get(KIND)
        key, icon = KEYS[self.kind]
        super().__init__(entry, key)
        self._attr_icon = icon

    async def async_press(self) -> None:
        if self.kind == KIND_SCREEN:
            await self.obj.go_home()
        elif self.kind == KIND_SOURCE:
            await self.obj.sync()
        else:
            await self.obj.ring()
