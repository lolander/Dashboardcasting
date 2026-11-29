"""Dashboard Casting: Home Assistant dashboards on cast screens (Nest Hub & co) with a photo frame,
night clock, watchdog and doorbell camera.

Three kinds of entries: screens, photo sources and doorbells. The card (dashboard-casting-card) sits in each
screen's home view and draws the photo frame, the night clock and the doorbell camera on top of it.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from pathlib import Path

import voluptuous as vol
from aiohttp import web

from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CARD_TYPE, CARD_URL, CONF_ADD_CARD, CONF_DASHBOARD, CONF_PLAYER, CONF_REFRESH, CONF_SOURCES, CONF_VIEW, DOMAIN,
    KIND, KIND_DOORBELL, KIND_SCREEN, KIND_SOURCE, SIGNAL_PHOTOS, SOURCE_DEFAULTS, STATIC_URL, VERSION,
)
from .doorbell import Doorbell
from .screen import Screen
from .sources import PhotoSource

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = {
    KIND_SCREEN: [Platform.SELECT, Platform.SWITCH, Platform.BINARY_SENSOR, Platform.BUTTON],
    KIND_SOURCE: [Platform.SENSOR, Platform.BUTTON],
    KIND_DOORBELL: [Platform.BUTTON],
}
NAME_RE = re.compile(r"^[0-9a-f]{20}\.jpg$")


async def _data(hass: HomeAssistant) -> dict:
    """Shared state, the card resource, the photo view, websocket commands and services (once).

    All entries are set up at the same time after a restart: the lock makes sure only one creates the shared state.
    """
    lock = hass.data.setdefault(f"{DOMAIN}_lock", asyncio.Lock())
    async with lock:
        if DOMAIN in hass.data:
            return hass.data[DOMAIN]
        return await _create(hass)


async def _create(hass: HomeAssistant) -> dict:
    store = Store(hass, 1, f"{DOMAIN}.state")
    saved = (await store.async_load()) or {}
    saved.pop("photo_token", None)  # photos are served to logged-in users only (signed paths), no shared token
    data: dict = {"screens": {}, "sources": {}, "doorbells": {}, "store": saved}
    data["save"] = lambda: store.async_delay_save(lambda: data["store"], 5)
    data["save"]()
    hass.data[DOMAIN] = data

    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "www"), True)])
    hass.http.register_view(PhotoView())
    for cmd in (ws_subscribe, ws_pulse, ws_tap):
        websocket_api.async_register_command(hass, cmd)
    _register_services(hass)

    async def _resource(_=None) -> None:
        await _ensure_resource(hass)

    if hass.state is CoreState.running:
        hass.async_create_task(_resource())
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _resource)
    return data


def _screen_by_player(hass: HomeAssistant, player: str) -> Screen | None:
    for s in hass.data.get(DOMAIN, {}).get("screens", {}).values():
        if s.player == player:
            return s
    return None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = await _data(hass)
    kind = entry.data.get(KIND)
    if kind == KIND_SOURCE:
        src = PhotoSource(hass, entry.entry_id, {**SOURCE_DEFAULTS, **entry.data, **entry.options})
        await src.async_load()
        data["sources"][entry.entry_id] = src
        entry.runtime_data = src

        @callback
        def _changed() -> None:
            for s in data["screens"].values():
                if entry.entry_id in s._list(CONF_SOURCES):
                    s.push()
            async_dispatcher_send(hass, SIGNAL_PHOTOS)

        src.after_sync = _changed

        async def _sync(_=None) -> None:
            await src.sync()
            async_dispatcher_send(hass, SIGNAL_PHOTOS)

        minutes = max(5, int(src.conf.get(CONF_REFRESH) or 30))
        entry.async_on_unload(async_track_time_interval(hass, _sync, dt.timedelta(minutes=minutes)))
        hass.async_create_background_task(_sync(), f"{DOMAIN} first sync")
    elif kind == KIND_SCREEN:
        screen = Screen(hass, entry, data)
        data["screens"][entry.entry_id] = screen
        entry.runtime_data = screen
        await screen.async_start()
        entry.async_on_unload(screen.async_stop)
        if entry.options.get(CONF_ADD_CARD) or entry.data.get(CONF_ADD_CARD):
            # A one-time action: clear the option first (before the update listener below exists), then add the card.
            hass.config_entries.async_update_entry(
                entry, data={k: v for k, v in entry.data.items() if k != CONF_ADD_CARD},
                options={k: v for k, v in entry.options.items() if k != CONF_ADD_CARD})
            hass.async_create_task(_add_card(hass, screen))
    elif kind == KIND_DOORBELL:
        bell = Doorbell(hass, entry, data)
        data["doorbells"][entry.entry_id] = bell
        entry.runtime_data = bell
        await bell.async_start()
        entry.async_on_unload(bell.async_stop)
    else:
        return False
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS[kind])
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    kind = entry.data.get(KIND)
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS.get(kind, []))
    if ok:
        data = hass.data.get(DOMAIN, {})
        for key in ("screens", "sources", "doorbells"):
            data.get(key, {}).pop(entry.entry_id, None)
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if entry.data.get(KIND) == KIND_SOURCE:
        await PhotoSource(hass, entry.entry_id, dict(entry.data)).remove_cache()


# ---- the photos (logged-in users only: the card loads them through signed paths from auth/sign_path)
class PhotoView(HomeAssistantView):
    url = f"/api/{DOMAIN}/photo/{{source}}/{{name}}"
    name = f"api:{DOMAIN}:photo"

    async def get(self, request: web.Request, source: str, name: str) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        data = hass.data.get(DOMAIN) or {}
        src = data.get("sources", {}).get(source)
        if src is None or not NAME_RE.match(name) or name not in src.photos:
            raise web.HTTPNotFound
        path = src.folder / name
        if not await hass.async_add_executor_job(path.is_file):
            raise web.HTTPNotFound
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400", "Content-Type": "image/jpeg"})


# ---- websocket commands for the card (allowed for every logged-in user, also the cast user)
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe", vol.Required("screen"): str})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    screen = _screen_by_player(hass, msg["screen"])
    if screen is None:
        connection.send_error(msg["id"], "not_found", f"{msg['screen']} is not set up in Dashboard Casting")
        return

    @callback
    def _send(state: dict) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], state))

    connection.subscriptions[msg["id"]] = screen.subscribe(_send)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/pulse", vol.Required("screen"): str,
                                  vol.Optional("version"): str})
@callback
def ws_pulse(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    screen = _screen_by_player(hass, msg["screen"])
    if screen:
        screen.on_pulse(msg.get("version"))
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/tap", vol.Required("screen"): str})
@callback
def ws_tap(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    screen = _screen_by_player(hass, msg["screen"])
    if screen:
        screen.on_tap()
    connection.send_result(msg["id"])


# ---- services
def _register_services(hass: HomeAssistant) -> None:
    def _screens(call: ServiceCall) -> list[Screen]:
        players = cv.ensure_list(call.data.get("screen"))
        return [s for p in players if (s := _screen_by_player(hass, p))]

    async def show_view(call: ServiceCall) -> None:
        for s in _screens(call):
            hass.async_create_task(s.show_view(call.data["dashboard"], call.data["view"], int(call.data.get("seconds", 120))))

    async def home(call: ServiceCall) -> None:
        for s in _screens(call):
            hass.async_create_task(s.go_home())

    async def refresh(call: ServiceCall) -> None:
        for src in hass.data[DOMAIN]["sources"].values():
            hass.async_create_task(src.sync())

    screen_schema = {vol.Required("screen"): cv.entity_ids}
    hass.services.async_register(DOMAIN, "show_view", show_view, schema=vol.Schema({
        **screen_schema, vol.Required("dashboard"): cv.string, vol.Required("view"): cv.string,
        vol.Optional("seconds", default=120): vol.All(vol.Coerce(int), vol.Range(min=5, max=86400))}))
    hass.services.async_register(DOMAIN, "home", home, schema=vol.Schema(screen_schema))
    hass.services.async_register(DOMAIN, "refresh_photos", refresh)


# ---- the card as a dashboard resource, and in each screen's home view
def _lovelace(hass: HomeAssistant):
    return hass.data.get("lovelace")


async def _ensure_resource(hass: HomeAssistant) -> None:
    ll = _lovelace(hass)
    resources = getattr(ll, "resources", None) if ll is not None else None
    if resources is None and isinstance(ll, dict):
        resources = ll.get("resources")
    if resources is None or not hasattr(resources, "async_create_item"):
        _LOGGER.warning("Add %s?v=%s as a dashboard resource (JavaScript module)", CARD_URL, VERSION)
        return
    if not getattr(resources, "loaded", True):
        await resources.async_load()
        resources.loaded = True
    url = f"{CARD_URL}?v={VERSION}"
    for item in resources.async_items():
        if str(item.get("url", "")).split("?")[0] == CARD_URL:
            if item.get("url") != url:
                await resources.async_update_item(item["id"], {"res_type": "module", "url": url})
            return
    await resources.async_create_item({"res_type": "module", "url": url})


async def _add_card(hass: HomeAssistant, screen: Screen) -> None:
    """Add the card to the end of the screen's home view, once, when the user asked for it in the setup.

    Cards already in the view are never changed or moved; panel views (one card only) are left for the user.
    """
    ll = _lovelace(hass)
    dashboards = getattr(ll, "dashboards", None) if ll is not None else None
    if dashboards is None and isinstance(ll, dict):
        dashboards = ll.get("dashboards")
    if not dashboards:
        return
    path = screen.conf.get(CONF_DASHBOARD) or "lovelace"
    dash = dashboards.get(None if path == "lovelace" else path)
    if dash is None:
        return
    try:
        cfg = await dash.async_load(False)
    except Exception:  # noqa: BLE001 - YAML dashboards or no config yet
        _LOGGER.warning("Add `type: custom:%s` with `screen: %s` to %s/%s yourself", CARD_TYPE, screen.player, path,
                        screen.conf.get(CONF_VIEW))
        return
    views = cfg.get("views") or []
    want = str(screen.conf.get(CONF_VIEW) or "0")
    view = next((v for v in views if str(v.get("path")) == want), None)
    if view is None and want.isdigit() and int(want) < len(views):
        view = views[int(want)]
    if view is None:
        return
    text = str(view)
    if f"custom:{CARD_TYPE}" in text and screen.player in text:
        return
    card = {"type": f"custom:{CARD_TYPE}", "screen": screen.player}
    if view.get("type") == "panel" and view.get("cards"):
        _LOGGER.warning("%s/%s is a panel view: add `type: custom:%s` with `screen: %s` to it yourself", path, want,
                        CARD_TYPE, screen.player)
        return
    if view.get("type") == "sections":
        sections = view.setdefault("sections", [{"type": "grid", "cards": []}])
        sections[-1].setdefault("cards", []).append(card)
    else:
        view.setdefault("cards", []).append(card)
    await dash.async_save(cfg)
    _LOGGER.info("Added the Dashboard Casting card to %s/%s", path, want)
