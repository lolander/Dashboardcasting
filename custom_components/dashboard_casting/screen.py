"""One cast screen (e.g. a Nest Hub): keeps the home view on it, shows the photo frame or night clock when idle,
repairs a dead page, shows other views for a while and shows the camera when someone rings."""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import secrets
from collections.abc import AsyncIterator
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    CAST_APP, CONF_BROWSER_MOD, CONF_CLOCK_COLOR, CONF_DASHBOARD, CONF_HOLD, CONF_IDLE, CONF_IDLE_AFTER, CONF_KEEP_ON,
    CONF_NAME, CONF_SCREEN_VOLUME, CONF_SCREEN_VOLUME_NIGHT, CONF_VOLUME_FROM, CONF_VOLUME_TO, CONF_NIGHT, CONF_NIGHT_DELAY, CONF_NIGHT_FROM, CONF_NIGHT_LIGHTS, CONF_NIGHT_TEXT, CONF_NIGHT_TO,
    CONF_NIGHT_WHEN, CONF_NOTIFY, CONF_PLAYER, CONF_PRESENCE, CONF_KEN_BURNS, CONF_SECONDS, CONF_SHUFFLE, CONF_SOURCES, CONF_VIEW,
    CONF_WEATHER, DOMAIN, SCREEN_DEFAULTS, SIGNAL_SCREEN, VERSION,
)

from .texts import text

_LOGGER = logging.getLogger(__name__)
REPAIR_PAUSES = (2, 5, 10, 30)  # minutes to wait after each round of 3 failed repairs
PULSE_TIMEOUT = dt.timedelta(seconds=15)
OFF_STATES = ("off", "unavailable", "unknown")


def _parse_time(val: str) -> dt.time:
    try:
        return dt.time.fromisoformat(str(val)[:8])
    except ValueError:
        return dt.time(0, 0)


class Screen:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, data: dict) -> None:
        self.hass = hass
        self.entry = entry
        self.data = data  # hass.data[DOMAIN]
        self.conf = {**SCREEN_DEFAULTS, **entry.data, **entry.options}
        self.player: str = self.conf[CONF_PLAYER]
        self.id = entry.entry_id
        self.name = self.conf.get(CONF_NAME) or self.player
        self.mode = "dashboard"
        self.enabled = True
        self.touched = dt_util.utcnow()
        self.pulse: dt.datetime | None = None
        self.temp_until: dt.datetime | None = None
        self.doorbell: dict | None = None
        self._busy = False
        self._repairing = False
        self._reloads = 0  # page reloads for an outdated card, at most 2 per start
        self._unsubs: list[CALLBACK_TYPE] = []
        self._listeners: set[Callable[[dict], None]] = set()
        self._tasks: set[asyncio.Task] = set()
        self._started = dt_util.utcnow()
        self._last_cast: dt.datetime | None = None
        self._pause_until: dt.datetime | None = None  # after 3 failed repairs: wait before trying again
        self._failed_rounds = 0  # rounds of 3 failed repairs in a row (reset when the page reports in)
        self._vol_period: str | None = None  # "day" or "night" once the volume for it has been set

    # ---- life cycle
    async def async_start(self) -> None:
        watch = [self.player, "sun.sun", *self._list(CONF_NIGHT_LIGHTS), *self._list(CONF_PRESENCE), *self._list(CONF_HOLD)]
        self._unsubs.append(async_track_state_change_event(self.hass, list(dict.fromkeys(watch)), self._changed))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, dt.timedelta(seconds=10)))
        self.mode = self.idle_mode()

    async def async_stop(self) -> None:
        for u in self._unsubs:
            u()
        for t in list(self._tasks):
            t.cancel()

    def _task(self, coro) -> None:
        t = self.hass.async_create_background_task(coro, f"{DOMAIN} {self.name}")
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    def _list(self, key: str) -> list[str]:
        v = self.conf.get(key) or []
        return [v] if isinstance(v, str) else list(v)

    # ---- the card on the screen
    def subscribe(self, cb: Callable[[dict], None]) -> Callable[[], None]:
        self._listeners.add(cb)
        cb(self.card_state())
        return lambda: self._listeners.discard(cb)

    def card_state(self) -> dict:
        photos = []
        for sid in self._list(CONF_SOURCES):
            src = self.data["sources"].get(sid)
            if src:
                photos += [f"/api/{DOMAIN}/photo/{sid}/{n}" for n in src.photos]
        door = None
        if self.doorbell:
            door = {k: self.doorbell[k] for k in ("camera", "chime", "volume", "id")}
        return {
            "mode": self.mode, "photos": photos, "seconds": int(self.conf.get(CONF_SECONDS) or 20),
            "shuffle": bool(self.conf.get(CONF_SHUFFLE, True)), "ken_burns": bool(self.conf.get(CONF_KEN_BURNS, False)), "weather": self.conf.get(CONF_WEATHER) or None,
            "clock_color": self.conf.get(CONF_CLOCK_COLOR) or "#6b6b6b", "night_text": self.conf.get(CONF_NIGHT_TEXT) or None,
            "doorbell": door, "name": self.name,
        }

    @callback
    def push(self) -> None:
        st = self.card_state()
        for cb in list(self._listeners):
            cb(st)
        async_dispatcher_send(self.hass, SIGNAL_SCREEN.format(self.id))

    @callback
    def on_pulse(self, version: str | None = None) -> None:
        first = self.pulse is None
        self.pulse = dt_util.utcnow()
        self._failed_rounds = 0
        self._pause_until = None
        just_cast = bool(self._last_cast and dt_util.utcnow() - self._last_cast < dt.timedelta(seconds=30))
        if version != VERSION and self._reloads < 2 and not self._repairing and not self._busy and not just_cast:
            # The page still runs a card from before an update (cast pages survive restarts): load it again.
            self._reloads += 1
            self._repairing = True
            self._task(self._reload_page(version))
        elif (first and self._last_cast is None and not self._repairing and not self._busy
              and not self.doorbell and not self.temp_until):
            # The page was cast before Home Assistant (or this integration) started. Such a page can keep
            # showing the photos but miss taps, so load it again once.
            self._reloads += 1
            self._repairing = True
            self._task(self._reload_page(version, stale=True))
        if first or not self.data["store"].get("pulse", {}).get(self.id):
            self.data["store"].setdefault("pulse", {})[self.id] = True
            self.data["save"]()
            async_dispatcher_send(self.hass, SIGNAL_SCREEN.format(self.id))

    @property
    def alive(self) -> bool:
        return bool(self.pulse and dt_util.utcnow() - self.pulse < PULSE_TIMEOUT)

    @callback
    def on_tap(self) -> None:
        """Someone touched the photo frame, the night clock or the doorbell view on the screen."""
        self.touched = dt_util.utcnow()
        if self.doorbell:
            self.doorbell = None
        if self.mode in ("frame", "clock"):
            self.mode = "dashboard"
        self.push()

    @callback
    def set_mode(self, mode: str) -> None:
        if mode == "dashboard":
            self.touched = dt_util.utcnow()
        self.mode = mode
        self.push()
        if mode == "off":
            self._task(self._quiet_off())
        elif self._state_of(self.player) in OFF_STATES:
            self._task(self.cast_home())

    # ---- what the screen should show
    def _state_of(self, eid: str) -> str:
        st = self.hass.states.get(eid)
        return st.state if st else "unavailable"

    def _since(self, eid: str) -> dt.timedelta:
        st = self.hass.states.get(eid)
        return dt_util.utcnow() - st.last_changed if st else dt.timedelta(days=1)

    def night(self) -> bool:
        if self.conf.get(CONF_NIGHT) in (None, "none"):
            return False
        if self.conf.get(CONF_NIGHT_WHEN) == "time":
            now = dt_util.now().time()
            a, b = _parse_time(self.conf.get(CONF_NIGHT_FROM)), _parse_time(self.conf.get(CONF_NIGHT_TO))
            dark = (a <= now < b) if a <= b else (now >= a or now < b)
        else:
            dark = self._state_of("sun.sun") == "below_horizon"
        if not dark:
            return False
        delay = dt.timedelta(seconds=int(self.conf.get(CONF_NIGHT_DELAY) or 0))
        return all(self._state_of(e) == "off" and self._since(e) >= delay for e in self._list(CONF_NIGHT_LIGHTS))

    def idle_mode(self) -> str:
        if self.night():
            if self.conf.get(CONF_NIGHT) == "clock":
                return "clock"
            if self.conf.get(CONF_NIGHT) == "off":
                return "off"
        return {"frame": "frame", "clock": "clock"}.get(self.conf.get(CONF_IDLE), "dashboard")

    def _quiet_for(self) -> dt.timedelta:
        """How long nobody has used the screen: since the last touch, and since presence/hold entities went off."""
        now = dt_util.utcnow()
        quiet = now - self.touched
        for e in [*self._list(CONF_PRESENCE), *self._list(CONF_HOLD)]:
            if self._state_of(e) == "on":
                return dt.timedelta(0)
            quiet = min(quiet, self._since(e))
        return quiet

    @callback
    def _changed(self, event: Event) -> None:
        self.hass.async_create_task(self.evaluate())

    async def _tick(self, _now=None) -> None:
        await self.evaluate()
        # Day and night volume: set when the period changes (and once after start).
        period = self._volume_period()
        if period != self._vol_period and not self._busy:
            st = self.hass.states.get(self.player)
            if st is not None and st.state not in ("unavailable", "unknown"):
                self._vol_period = period
                await self.apply_volume()

    # ---- the screen's own volume
    def _volume_period(self) -> str:
        now = dt_util.now().time()
        a, b = _parse_time(self.conf.get(CONF_VOLUME_FROM)), _parse_time(self.conf.get(CONF_VOLUME_TO))
        night = (a <= now < b) if a <= b else (now >= a or now < b)
        return "night" if night else "day"

    def wanted_volume(self) -> float | None:
        """The chosen volume right now (0–1), or None when the screen's volume is left alone."""
        day = self.conf.get(CONF_SCREEN_VOLUME)
        night = self.conf.get(CONF_SCREEN_VOLUME_NIGHT)
        pct = night if self._volume_period() == "night" and night not in (None, "") else day
        if pct in (None, ""):
            return None
        return max(0.0, min(1.0, float(pct) / 100))

    async def apply_volume(self) -> None:
        """Put the screen back on its chosen volume (if one is chosen and it differs)."""
        want = self.wanted_volume()
        st = self.hass.states.get(self.player)
        if want is None or st is None or st.state in ("unavailable", "unknown"):
            return
        now = st.attributes.get("volume_level")
        if now is not None and abs(float(now) - want) < 0.01:
            return
        try:
            async with asyncio.timeout(5):  # never hold up a doorbell for a screen that doesn't answer
                await self._call("media_player", "volume_set", {"entity_id": self.player, "volume_level": round(want, 2)})
        except TimeoutError:
            _LOGGER.debug("Volume on %s timed out", self.player)

    async def evaluate(self) -> None:
        if not self.enabled or self._busy:
            return
        now = dt_util.utcnow()
        if self.doorbell and now >= self.doorbell["until"]:
            self.doorbell = None
            self.push()
        if self.temp_until:
            if now < self.temp_until:
                return
            self.temp_until = None
            self.touched = now
            self.mode = "dashboard"
            await self.cast_home()
            return
        st = self.hass.states.get(self.player)
        if st is None:
            return
        target = self.idle_mode()
        app = st.attributes.get("app_name")
        # The Nest's cast port can hang (the media player turns unavailable) while the page on the screen still runs
        # and sends its pulse. The photo frame and night clock are shown by the card on that page, so keep switching.
        page_only = st.state in ("unavailable", "unknown") and self.alive
        if target == "off" and page_only:
            target = {"frame": "frame", "clock": "clock"}.get(self.conf.get(CONF_IDLE), "clock")  # can't turn it off now
        if target == "off":
            if st.state not in OFF_STATES and app == CAST_APP and self.mode != "dashboard":
                self.mode = "off"
                self.push()
                await self._quiet_off()
            elif self.mode == "dashboard" and self._quiet_for() >= dt.timedelta(minutes=int(self.conf[CONF_IDLE_AFTER])):
                self.mode = "off"
                self.push()
                await self._quiet_off()
            return
        if st.state == "off":
            recent = self._last_cast and now - self._last_cast < dt.timedelta(minutes=1)
            if self.conf.get(CONF_KEEP_ON, True) and self._since(self.player) >= dt.timedelta(minutes=1) and not recent:
                self.mode = target
                await self.cast_home()
            return
        if app != CAST_APP and not page_only:
            return  # music, a timer, Google's own screens: leave it alone
        new = self.mode
        if self.mode == "off":
            new = target
        elif self.mode == "dashboard":
            if target != "dashboard" and self._quiet_for() >= dt.timedelta(minutes=int(self.conf[CONF_IDLE_AFTER])):
                new = target
        elif self.mode != target:
            new = target
        if new != self.mode:
            self.mode = new
            self.push()
        if not page_only:
            await self._watchdog(st)

    # ---- casting
    async def _call(self, domain: str, service: str, data: dict) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("%s.%s on %s: %s", domain, service, self.player, err)

    @contextlib.asynccontextmanager
    async def _muted(self) -> AsyncIterator[None]:
        """Mute while casting (no connection sound) and put back exactly the mute state the screen had.

        Only mutes when the player reports is_volume_muted as False: a screen that is already muted, or whose
        state cannot be read, is left alone.
        """
        st = self.hass.states.get(self.player)
        mute = st is not None and st.attributes.get("is_volume_muted") is False
        if mute:
            await self._call("media_player", "volume_mute", {"entity_id": self.player, "is_volume_muted": True})
        try:
            yield
        finally:
            if mute:
                await self._call("media_player", "volume_mute", {"entity_id": self.player, "is_volume_muted": False})

    async def quiet_cast(self, dashboard: str, view: str) -> None:
        """Show a dashboard view without Google's connection sound (muted for a few seconds)."""
        self._busy = True
        self._last_cast = dt_util.utcnow()
        try:
            async with self._muted():
                await self._call("cast", "show_lovelace_view", {"entity_id": self.player,
                                 "dashboard_path": dashboard or "lovelace", "view_path": str(view)})
                await asyncio.sleep(5)
                await self.apply_volume()
            bm = self.conf.get(CONF_BROWSER_MOD)
            if bm and self.hass.services.has_service("browser_mod", "set_theme"):
                await self._call("browser_mod", "set_theme", {"browser_id": [bm], "theme": "auto", "dark": "dark"})
        finally:
            self._busy = False
        self.push()

    async def cast_home(self) -> None:
        await self.quiet_cast(self.conf.get(CONF_DASHBOARD) or "lovelace", self.conf.get(CONF_VIEW) or "0")

    async def _quiet_off(self) -> None:
        self._busy = True
        try:
            async with self._muted():
                await self._call("media_player", "turn_off", {"entity_id": self.player})
                await asyncio.sleep(4)
        finally:
            self._busy = False

    async def show_view(self, dashboard: str, view: str, seconds: int) -> None:
        """Show another view for a while (e.g. a camera or the guest Wi-Fi), then the home view again."""
        self.temp_until = dt_util.utcnow() + dt.timedelta(seconds=seconds)
        await self.quiet_cast(dashboard, view)

    async def go_home(self) -> None:
        self.temp_until = None
        self.doorbell = None
        self.touched = dt_util.utcnow()
        self.mode = "dashboard"
        await self.cast_home()

    async def ring(self, camera: str | None, seconds: int, volume: float) -> None:
        """Someone rang: show the camera on top of everything for a while."""
        st = self.hass.states.get(self.player)
        if self.temp_until:
            self.temp_until = None
        await self.apply_volume()  # so the chime is as loud as chosen, whatever the screen was set to
        self.doorbell = {"camera": camera, "chime": volume > 0, "volume": round(volume, 2), "id": secrets.token_hex(4),
                         "until": dt_util.utcnow() + dt.timedelta(seconds=seconds)}
        if st is None or st.state in OFF_STATES or st.attributes.get("app_name") != CAST_APP:
            if self.mode == "off":
                self.mode = "dashboard"
                self.touched = dt_util.utcnow()
            await self.cast_home()
        self.push()

    # ---- watchdog: a cast page that lost Home Assistant (e.g. after a restart) is cast again
    def _pulse_expected(self) -> bool:
        return bool(self.data["store"].get("pulse", {}).get(self.id))

    async def _watchdog(self, st) -> None:
        if self._repairing or self.alive or not self._pulse_expected() or self.temp_until:
            return
        now = dt_util.utcnow()
        if self._pause_until and now < self._pause_until:
            return
        if now - self._started < dt.timedelta(seconds=45):
            return  # give the screens a moment after Home Assistant started
        if now - st.last_changed < dt.timedelta(seconds=20) or (self._last_cast and now - self._last_cast < dt.timedelta(seconds=60)):
            return  # just cast or changed on purpose: give the page time to start
        if self.pulse and now - self.pulse < dt.timedelta(seconds=15):
            return
        self._repairing = True
        self._task(self._repair())

    async def _repair(self) -> None:
        try:
            for attempt in range(1, 4):
                st = self.hass.states.get(self.player)
                if not st or st.state in OFF_STATES or st.attributes.get("app_name") != CAST_APP or self.alive:
                    return
                _LOGGER.info("%s lost Home Assistant, casting the home view again (attempt %s)", self.name, attempt)
                self.hass.bus.async_fire("logbook_entry", {"name": "Dashboard Casting", "entity_id": self.player,
                                                           "message": f"lost Home Assistant – casting again ({attempt})",
                                                           "domain": DOMAIN})
                async with self._muted():  # restored after the new cast, which then leaves the mute alone
                    await self._call("media_player", "turn_off", {"entity_id": self.player})
                    await asyncio.sleep(4)
                    await self.cast_home()
                for _ in range(30):
                    await asyncio.sleep(1)
                    if self.alive:
                        return
            # Wait longer each round: after a power cut the network and router often need a few minutes.
            wait = REPAIR_PAUSES[min(self._failed_rounds, len(REPAIR_PAUSES) - 1)]
            self._failed_rounds += 1
            self._pause_until = dt_util.utcnow() + dt.timedelta(minutes=wait)
            target = self.conf.get(CONF_NOTIFY)
            if target and "." in target and wait == REPAIR_PAUSES[-1]:
                dom, svc = target.split(".", 1)
                await self._call(dom, svc, {"title": "📺 Dashboard Casting",
                                            "message": text(self.hass, "screen_failed", name=self.name)})
        finally:
            self._repairing = False

    async def _reload_page(self, version: str | None, stale: bool = False) -> None:
        try:
            if stale:
                _LOGGER.info("%s still shows a page from before the start: loading it again", self.name)
            else:
                _LOGGER.info("%s runs card %s, Dashboard Casting is %s: loading the page again", self.name,
                             version or "< 1.2.0", VERSION)
            async with self._muted():
                await self._call("media_player", "turn_off", {"entity_id": self.player})
                await asyncio.sleep(4)
                await self.cast_home()
        finally:
            self._repairing = False

    def info(self) -> dict[str, Any]:
        return {"mode": self.mode, "alive": self.alive, "night": self.night(), "enabled": self.enabled}
