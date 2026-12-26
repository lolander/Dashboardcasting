"""A doorbell: when it rings, the chosen screens show its camera on top of everything."""

from __future__ import annotations

import datetime as dt
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CAMERA, CONF_CHIME, CONF_DURATION, CONF_EVENT_TYPE, CONF_QUIET_FROM, CONF_QUIET_TO, CONF_SCREENS, CONF_TRIGGER,
    CONF_VOLUME, CONF_VOLUME_NIGHT, DOORBELL_DEFAULTS,
)


def _t(val: str) -> dt.time:
    try:
        return dt.time.fromisoformat(str(val)[:8])
    except ValueError:
        return dt.time(0, 0)


_LOGGER = logging.getLogger(__name__)


class Doorbell:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, data: dict) -> None:
        self.hass = hass
        self.data = data
        self.conf = {**DOORBELL_DEFAULTS, **entry.data, **entry.options}
        self._unsub: CALLBACK_TYPE | None = None

    async def async_start(self) -> None:
        self._unsub = async_track_state_change_event(self.hass, [self.conf[CONF_TRIGGER]], self._changed)

    async def async_stop(self) -> None:
        if self._unsub:
            self._unsub()

    @callback
    def _changed(self, event: Event) -> None:
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or new.state in ("unavailable", "unknown"):
            return
        if old is None or old.state == "unavailable":
            return  # restored at start or came back online: nobody rang
        eid = self.conf[CONF_TRIGGER]
        if eid.startswith("event."):
            if new.state == old.state:
                return  # only the attributes changed
            when = dt_util.parse_datetime(new.state)
            if when is None or abs((dt_util.utcnow() - when).total_seconds()) > 30:
                return  # an old press replayed (restart, reconnect), not a ring now
            want = str(self.conf.get(CONF_EVENT_TYPE) or "").strip()
            if want and new.attributes.get("event_type") != want:
                return
        elif new.state != "on" or (old is not None and old.state == "on"):
            return
        self.hass.async_create_task(self.ring())

    def volume(self) -> float:
        """Chime volume (0–1): quieter between the chosen night hours."""
        now = dt_util.now().time()
        a, b = _t(self.conf.get(CONF_QUIET_FROM)), _t(self.conf.get(CONF_QUIET_TO))
        night = (a <= now < b) if a <= b else (now >= a or now < b)
        pct = self.conf.get(CONF_VOLUME_NIGHT if night else CONF_VOLUME)
        return max(0.0, min(1.0, float(pct if pct is not None else 80) / 100))

    async def ring(self) -> None:
        vol = self.volume() if self.conf.get(CONF_CHIME, True) else 0.0
        for sid in self.conf.get(CONF_SCREENS) or []:
            screen = self.data["screens"].get(sid)
            if screen:
                self.hass.async_create_task(
                    screen.ring(self.conf.get(CONF_CAMERA), int(self.conf.get(CONF_DURATION) or 120), vol))
