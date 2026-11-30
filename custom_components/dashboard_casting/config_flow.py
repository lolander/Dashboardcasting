"""Set-up in the UI: add a screen, a photo source or a doorbell. Everything can be changed later under Configure."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_ADD_CARD, CONF_SCREEN_VOLUME, CONF_SCREEN_VOLUME_NIGHT, CONF_VOLUME_FROM, CONF_VOLUME_TO, CONF_ALBUM, CONF_API_KEY, CONF_BROWSER_MOD, CONF_CAMERA, CONF_CHIME, CONF_CLOCK_COLOR,
    CONF_DASHBOARD, CONF_DURATION, CONF_EVENT_TYPE, CONF_HOLD, CONF_IDLE, CONF_IDLE_AFTER, CONF_KEEP_ON,
    CONF_MAX_PHOTOS, CONF_MEDIA_ID, CONF_NAME, CONF_NIGHT, CONF_NIGHT_DELAY, CONF_NIGHT_FROM, CONF_NIGHT_LIGHTS,
    CONF_NIGHT_TEXT, CONF_NIGHT_TO, CONF_NIGHT_WHEN, CONF_KEN_BURNS, CONF_NOTIFY, CONF_NOTIFY_AFTER, CONF_PASSWORD, CONF_PATH, CONF_PLAYER,
    CONF_PRESENCE, CONF_REFRESH, CONF_SCREENS, CONF_SECONDS, CONF_SHUFFLE, CONF_SOURCE_TYPE, CONF_SOURCES,
    CONF_TRIGGER, CONF_URL, CONF_USERNAME, CONF_VIEW, CONF_WEATHER, CONF_VOLUME, CONF_VOLUME_NIGHT, CONF_QUIET_FROM,
    CONF_QUIET_TO, DOMAIN, DOORBELL_DEFAULTS, IDLE_OPTIONS, KIND,
    KIND_DOORBELL, KIND_SCREEN, KIND_SOURCE, NIGHT_OPTIONS, NIGHT_WHEN_OPTIONS, SCREEN_DEFAULTS, SOURCE_DEFAULTS,
    SOURCE_TYPES,
)

S = selector


def _sel(options, key: str, multiple: bool = False, mode=S.SelectSelectorMode.DROPDOWN) -> S.SelectSelector:
    return S.SelectSelector(S.SelectSelectorConfig(options=list(options), translation_key=key, multiple=multiple, mode=mode))


def _num(lo: float, hi: float, step: float = 1, unit: str | None = None) -> S.NumberSelector:
    cfg: dict[str, Any] = {"min": lo, "max": hi, "step": step, "mode": S.NumberSelectorMode.BOX}
    if unit:
        cfg["unit_of_measurement"] = unit
    return S.NumberSelector(S.NumberSelectorConfig(**cfg))


def _ent(domain: str | list[str] | None = None, multiple: bool = False) -> S.EntitySelector:
    cfg: dict[str, Any] = {"multiple": multiple}
    if domain:
        cfg["domain"] = domain
    return S.EntitySelector(S.EntitySelectorConfig(**cfg))


def _opt(key: str, c: dict):
    return vol.Optional(key, description={"suggested_value": c.get(key)})


def _entries(hass: HomeAssistant, kind: str) -> list[S.SelectOptionDict]:
    return [S.SelectOptionDict(value=e.entry_id, label=e.title)
            for e in hass.config_entries.async_entries(DOMAIN) if e.data.get(KIND) == kind]


def _as_list(v) -> list[str]:
    return [x for x in (v if isinstance(v, list) else [v]) if x]


def _notify_options(hass: HomeAssistant) -> list[S.SelectOptionDict]:
    return [S.SelectOptionDict(value=f"notify.{s}", label=s) for s in sorted(hass.services.async_services_for_domain("notify"))
            if s not in ("notify", "send_message", "persistent_notification")]


def _dashboards(hass: HomeAssistant) -> list[S.SelectOptionDict]:
    ll = hass.data.get("lovelace")
    dashes = getattr(ll, "dashboards", None) if ll is not None else None
    if dashes is None and isinstance(ll, dict):
        dashes = ll.get("dashboards")
    out = [S.SelectOptionDict(value="lovelace", label="Overview (lovelace)")]
    for path, dash in (dashes or {}).items():
        if path:
            title = (getattr(dash, "config", None) or {}).get("title") or path
            out.append(S.SelectOptionDict(value=path, label=f"{title} ({path})"))
    return out


async def _views(hass: HomeAssistant, dashboard: str) -> list[S.SelectOptionDict]:
    ll = hass.data.get("lovelace")
    dashes = getattr(ll, "dashboards", None) if ll is not None else None
    if dashes is None and isinstance(ll, dict):
        dashes = ll.get("dashboards")
    dash = (dashes or {}).get(None if dashboard == "lovelace" else dashboard)
    try:
        cfg = await dash.async_load(False) if dash else {}
    except Exception:  # noqa: BLE001
        cfg = {}
    out = []
    for i, v in enumerate(cfg.get("views") or []):
        value = str(v.get("path") or i)
        out.append(S.SelectOptionDict(value=value, label=f"{v.get('title') or value} ({value})"))
    return out or [S.SelectOptionDict(value="0", label="0")]


class _Steps:
    hass: HomeAssistant
    _c: dict
    _section = False  # Configure on a screen: each part of the menu saves on its own

    async def _finish(self, title: str) -> ConfigFlowResult:  # pragma: no cover
        raise NotImplementedError

    # ---------------- screens
    async def async_step_screen(self, user_input: dict | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not self.hass.states.get(user_input[CONF_PLAYER]):
                errors[CONF_PLAYER] = "not_found"
            else:
                for k in (CONF_NOTIFY, CONF_BROWSER_MOD):
                    if not user_input.get(k):
                        self._c.pop(k, None)
                self._c.update(user_input)
                return await self.async_step_view()
        c = self._c
        bm_default = c.get(CONF_BROWSER_MOD) or ("CAST" if self.hass.services.has_service("browser_mod", "set_theme")
                                                 and not c.get(CONF_PLAYER) else None)
        schema = vol.Schema({
            vol.Required(CONF_PLAYER, default=c.get(CONF_PLAYER, vol.UNDEFINED)): S.EntitySelector(
                S.EntitySelectorConfig(domain="media_player", integration="cast")),
            vol.Required(CONF_NAME, default=c.get(CONF_NAME, "")): S.TextSelector(),
            vol.Required(CONF_DASHBOARD, default=c.get(CONF_DASHBOARD, "lovelace")): S.SelectSelector(
                S.SelectSelectorConfig(options=_dashboards(self.hass), mode=S.SelectSelectorMode.DROPDOWN)),
            _opt(CONF_NOTIFY, c): S.SelectSelector(S.SelectSelectorConfig(options=_notify_options(self.hass),
                                                                          custom_value=True)),
            vol.Optional(CONF_BROWSER_MOD, description={"suggested_value": bm_default}): S.TextSelector(),
        })
        return self.async_show_form(step_id="screen", data_schema=schema, errors=errors)

    async def async_step_view(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._c.update(user_input)
            if self._section:
                return await self._finish(self._c.get(CONF_NAME) or self._c[CONF_PLAYER])
            return await self.async_step_idle()
        c = self._c
        views = await _views(self.hass, c[CONF_DASHBOARD])
        default = c.get(CONF_VIEW) if c.get(CONF_VIEW) in [v["value"] for v in views] else views[0]["value"]
        schema = vol.Schema({
            vol.Required(CONF_VIEW, default=default): S.SelectSelector(S.SelectSelectorConfig(options=views, custom_value=True)),
            vol.Required(CONF_ADD_CARD, default=False): S.BooleanSelector(),  # one-time action, cleared after it ran
        })
        return self.async_show_form(step_id="view", data_schema=schema)

    async def async_step_idle(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if not user_input.get(CONF_WEATHER):
                self._c.pop(CONF_WEATHER, None)
            user_input[CONF_IDLE_AFTER] = int(user_input[CONF_IDLE_AFTER])
            user_input[CONF_SECONDS] = int(user_input[CONF_SECONDS])
            self._c.update(user_input)
            if self._section:
                return await self._finish(self._c.get(CONF_NAME) or self._c[CONF_PLAYER])
            return await self.async_step_night()
        c = {**SCREEN_DEFAULTS, **self._c}
        schema = vol.Schema({
            vol.Required(CONF_IDLE, default=c[CONF_IDLE]): _sel(IDLE_OPTIONS, "idle", mode=S.SelectSelectorMode.LIST),
            vol.Required(CONF_IDLE_AFTER, default=c[CONF_IDLE_AFTER]): _num(1, 120, 1, "min"),
            vol.Optional(CONF_SOURCES, default=c.get(CONF_SOURCES, [])): S.SelectSelector(
                S.SelectSelectorConfig(options=_entries(self.hass, KIND_SOURCE), multiple=True)),
            vol.Required(CONF_SECONDS, default=c[CONF_SECONDS]): _num(5, 600, 5, "s"),
            vol.Required(CONF_SHUFFLE, default=c[CONF_SHUFFLE]): S.BooleanSelector(),
            vol.Required(CONF_KEN_BURNS, default=c[CONF_KEN_BURNS]): S.BooleanSelector(),
            _opt(CONF_WEATHER, c): _ent("weather"),
            vol.Optional(CONF_PRESENCE, default=c.get(CONF_PRESENCE, [])): _ent("binary_sensor", True),
            vol.Optional(CONF_HOLD, default=c.get(CONF_HOLD, [])): _ent(None, True),
            vol.Required(CONF_KEEP_ON, default=c[CONF_KEEP_ON]): S.BooleanSelector(),
        })
        return self.async_show_form(step_id="idle", data_schema=schema)

    async def async_step_night(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if not user_input.get(CONF_NIGHT_TEXT):
                self._c.pop(CONF_NIGHT_TEXT, None)
            user_input[CONF_NIGHT_DELAY] = int(user_input[CONF_NIGHT_DELAY])
            self._c.update(user_input)
            if self._section:
                return await self._finish(self._c.get(CONF_NAME) or self._c[CONF_PLAYER])
            return await self.async_step_volume()
        c = {**SCREEN_DEFAULTS, **self._c}
        schema = vol.Schema({
            vol.Required(CONF_NIGHT, default=c[CONF_NIGHT]): _sel(NIGHT_OPTIONS, "night", mode=S.SelectSelectorMode.LIST),
            vol.Required(CONF_NIGHT_WHEN, default=c[CONF_NIGHT_WHEN]): _sel(NIGHT_WHEN_OPTIONS, "night_when"),
            vol.Required(CONF_NIGHT_FROM, default=c[CONF_NIGHT_FROM]): S.TimeSelector(),
            vol.Required(CONF_NIGHT_TO, default=c[CONF_NIGHT_TO]): S.TimeSelector(),
            vol.Optional(CONF_NIGHT_LIGHTS, default=c.get(CONF_NIGHT_LIGHTS, [])): _ent(["light", "switch", "input_boolean"], True),
            vol.Required(CONF_NIGHT_DELAY, default=c[CONF_NIGHT_DELAY]): _num(0, 3600, 5, "s"),
            _opt(CONF_NIGHT_TEXT, c): _ent(),
            vol.Required(CONF_CLOCK_COLOR, default=c[CONF_CLOCK_COLOR]): S.TextSelector(),
        })
        return self.async_show_form(step_id="night", data_schema=schema)

    async def async_step_volume(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            for k in (CONF_SCREEN_VOLUME, CONF_SCREEN_VOLUME_NIGHT):
                if user_input.get(k) in (None, ""):
                    self._c.pop(k, None)
                    user_input.pop(k, None)
                else:
                    user_input[k] = int(user_input[k])
            self._c.update(user_input)
            return await self._finish(self._c.get(CONF_NAME) or self._c[CONF_PLAYER])
        c = {**SCREEN_DEFAULTS, **self._c}
        schema = vol.Schema({
            _opt(CONF_SCREEN_VOLUME, c): _num(0, 100, 1, "%"),
            _opt(CONF_SCREEN_VOLUME_NIGHT, c): _num(0, 100, 1, "%"),
            vol.Required(CONF_VOLUME_FROM, default=c[CONF_VOLUME_FROM]): S.TimeSelector(),
            vol.Required(CONF_VOLUME_TO, default=c[CONF_VOLUME_TO]): S.TimeSelector(),
        })
        return self.async_show_form(step_id="volume", data_schema=schema)

    # ---------------- photo sources
    async def async_step_source(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._c.update(user_input)
            return await getattr(self, f"async_step_src_{user_input[CONF_SOURCE_TYPE]}")()
        schema = vol.Schema({vol.Required(CONF_SOURCE_TYPE, default=self._c.get(CONF_SOURCE_TYPE, "icloud")):
                             _sel(SOURCE_TYPES, "source_type", mode=S.SelectSelectorMode.LIST)})
        return self.async_show_form(step_id="source", data_schema=schema)

    def _src_common(self, c: dict) -> dict:
        c = {**SOURCE_DEFAULTS, **c}
        return {
            vol.Required(CONF_NAME, default=c.get(CONF_NAME, "")): S.TextSelector(),
            vol.Required(CONF_REFRESH, default=c[CONF_REFRESH]): _num(5, 1440, 5, "min"),
            vol.Required(CONF_MAX_PHOTOS, default=c[CONF_MAX_PHOTOS]): _num(10, 10000, 10),
            vol.Optional(CONF_NOTIFY, default=_as_list(c.get(CONF_NOTIFY))): S.SelectSelector(S.SelectSelectorConfig(
                options=_notify_options(self.hass), multiple=True, custom_value=True)),
            vol.Required(CONF_NOTIFY_AFTER, default=c[CONF_NOTIFY_AFTER]): _num(1, 72, 1, "h"),
        }

    async def _src_done(self, step: str, fields: dict, user_input: dict | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            for k in (CONF_REFRESH, CONF_MAX_PHOTOS, CONF_NOTIFY_AFTER):
                if k in user_input:
                    user_input[k] = int(user_input[k])
            if CONF_REFRESH in user_input:  # the shared fields are on this step: an empty phone list means "off"
                user_input[CONF_NOTIFY] = _as_list(user_input.get(CONF_NOTIFY))
            trial = {**self._c, **user_input}
            from .sources import PhotoSource  # noqa: PLC0415

            try:
                items = await PhotoSource(self.hass, "test", trial)._items()
                if not items:
                    errors["base"] = "no_photos"
            except Exception as err:  # noqa: BLE001
                errors["base"] = "cannot_read"
                placeholders["error"] = str(err)[:200]
            if not errors:
                self._c.update(user_input)
                return await self._finish(self._c[CONF_NAME])
        schema = vol.Schema({**fields, **self._src_common({**self._c, **(user_input or {})})})
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors, description_placeholders=placeholders)

    async def async_step_src_icloud(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._src_done("src_icloud", {vol.Required(CONF_URL, default=self._c.get(CONF_URL, "")): S.TextSelector(
            S.TextSelectorConfig(type=S.TextSelectorType.URL))}, user_input)

    async def async_step_src_google_photos(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._src_done("src_google_photos", {vol.Required(CONF_URL, default=self._c.get(CONF_URL, "")): S.TextSelector(
            S.TextSelectorConfig(type=S.TextSelectorType.URL))}, user_input)

    async def async_step_src_folder(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._src_done("src_folder", {vol.Required(CONF_PATH, default=self._c.get(CONF_PATH, "/media/")): S.TextSelector()},
                                    user_input)

    async def async_step_src_webdav(self, user_input: dict | None = None) -> ConfigFlowResult:
        c = self._c
        return await self._src_done("src_webdav", {
            vol.Required(CONF_URL, default=c.get(CONF_URL, "")): S.TextSelector(S.TextSelectorConfig(type=S.TextSelectorType.URL)),
            _opt(CONF_USERNAME, c): S.TextSelector(),
            _opt(CONF_PASSWORD, c): S.TextSelector(S.TextSelectorConfig(type=S.TextSelectorType.PASSWORD)),
        }, user_input)

    async def async_step_src_media_source(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._src_done("src_media_source", {vol.Required(
            CONF_MEDIA_ID, default=self._c.get(CONF_MEDIA_ID, "media-source://media_source/local/")): S.TextSelector()}, user_input)

    async def async_step_src_synology(self, user_input: dict | None = None) -> ConfigFlowResult:
        albums = await self._browse("media-source://synology_dsm", 2)
        if not albums and user_input is None:
            return self.async_abort(reason="no_synology")
        return await self._src_done("src_synology", {vol.Required(CONF_MEDIA_ID, default=self._c.get(CONF_MEDIA_ID, vol.UNDEFINED)):
                                                     S.SelectSelector(S.SelectSelectorConfig(options=albums))}, user_input)

    async def _browse(self, root: str, depth: int) -> list[S.SelectOptionDict]:
        from homeassistant.components import media_source  # noqa: PLC0415

        out: list[S.SelectOptionDict] = []

        async def walk(cid: str, label: str, d: int) -> None:
            try:
                node = await media_source.async_browse_media(self.hass, cid)
            except Exception:  # noqa: BLE001
                return
            for ch in node.children or []:
                if ch.can_expand:
                    name = f"{label} / {ch.title}" if label else ch.title
                    out.append(S.SelectOptionDict(value=ch.media_content_id, label=name))
                    if d < depth:
                        await walk(ch.media_content_id, name, d + 1)

        await walk(root, "", 1)
        return out

    async def async_step_src_immich(self, user_input: dict | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            base = user_input[CONF_URL].rstrip("/")
            try:
                async with async_get_clientsession(self.hass).get(
                        f"{base}/api/albums", headers={"x-api-key": user_input[CONF_API_KEY]},
                        timeout=aiohttp.ClientTimeout(total=20)) as r:
                    if r.status in (401, 403):
                        errors["base"] = "invalid_auth"
                    else:
                        r.raise_for_status()
                        self._albums = [S.SelectOptionDict(value=a["id"], label=f"{a.get('albumName')} ({a.get('assetCount', '?')})")
                                        for a in await r.json()]
            except Exception:  # noqa: BLE001
                errors.setdefault("base", "cannot_connect")
            if not errors:
                self._c.update({CONF_URL: base, CONF_API_KEY: user_input[CONF_API_KEY]})
                return await self.async_step_src_immich_album()
        c = self._c
        schema = vol.Schema({
            vol.Required(CONF_URL, default=c.get(CONF_URL, "http://")): S.TextSelector(S.TextSelectorConfig(type=S.TextSelectorType.URL)),
            vol.Required(CONF_API_KEY, default=c.get(CONF_API_KEY, "")): S.TextSelector(S.TextSelectorConfig(type=S.TextSelectorType.PASSWORD)),
        })
        return self.async_show_form(step_id="src_immich", data_schema=schema, errors=errors)

    async def async_step_src_immich_album(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._src_done("src_immich_album", {vol.Required(CONF_ALBUM, default=self._c.get(CONF_ALBUM, vol.UNDEFINED)):
                                                         S.SelectSelector(S.SelectSelectorConfig(options=getattr(self, "_albums", [])))},
                                    user_input)

    # ---------------- doorbells
    async def async_step_doorbell(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if not user_input.get(CONF_CAMERA):
                self._c.pop(CONF_CAMERA, None)
            for k in (CONF_DURATION, CONF_VOLUME, CONF_VOLUME_NIGHT):
                user_input[k] = int(user_input[k])
            self._c.update(user_input)
            return await self._finish(self._c[CONF_NAME])
        c = {**DOORBELL_DEFAULTS, **self._c}
        schema = vol.Schema({
            vol.Required(CONF_NAME, default=c.get(CONF_NAME, "")): S.TextSelector(),
            vol.Required(CONF_TRIGGER, default=c.get(CONF_TRIGGER, vol.UNDEFINED)): _ent(["event", "binary_sensor"]),
            _opt(CONF_EVENT_TYPE, c): S.TextSelector(),
            _opt(CONF_CAMERA, c): _ent("camera"),
            vol.Required(CONF_SCREENS, default=c.get(CONF_SCREENS, [])): S.SelectSelector(
                S.SelectSelectorConfig(options=_entries(self.hass, KIND_SCREEN), multiple=True)),
            vol.Required(CONF_DURATION, default=c[CONF_DURATION]): _num(10, 900, 5, "s"),
            vol.Required(CONF_CHIME, default=c[CONF_CHIME]): S.BooleanSelector(),
            vol.Required(CONF_VOLUME, default=c[CONF_VOLUME]): S.NumberSelector(S.NumberSelectorConfig(
                min=0, max=100, step=5, unit_of_measurement="%", mode=S.NumberSelectorMode.SLIDER)),
            vol.Required(CONF_VOLUME_NIGHT, default=c[CONF_VOLUME_NIGHT]): S.NumberSelector(S.NumberSelectorConfig(
                min=0, max=100, step=5, unit_of_measurement="%", mode=S.NumberSelectorMode.SLIDER)),
            vol.Required(CONF_QUIET_FROM, default=c[CONF_QUIET_FROM]): S.TimeSelector(),
            vol.Required(CONF_QUIET_TO, default=c[CONF_QUIET_TO]): S.TimeSelector(),
        })
        return self.async_show_form(step_id="doorbell", data_schema=schema)


class DashboardCastingFlow(_Steps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._c: dict = {}

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["add_screen", "add_source", "add_doorbell"])

    async def async_step_add_screen(self, user_input=None) -> ConfigFlowResult:
        self._c = {KIND: KIND_SCREEN}
        return await self.async_step_screen()

    async def async_step_add_source(self, user_input=None) -> ConfigFlowResult:
        self._c = {KIND: KIND_SOURCE}
        return await self.async_step_source()

    async def async_step_add_doorbell(self, user_input=None) -> ConfigFlowResult:
        if not _entries(self.hass, KIND_SCREEN):
            return self.async_abort(reason="no_screens")
        self._c = {KIND: KIND_DOORBELL}
        return await self.async_step_doorbell()

    async def _finish(self, title: str) -> ConfigFlowResult:
        if self._c[KIND] == KIND_SCREEN:
            await self.async_set_unique_id(f"screen_{self._c[CONF_PLAYER]}")
            self._abort_if_unique_id_configured()
        kind = self._c.pop(KIND)
        return self.async_create_entry(title=title, data={KIND: kind}, options=self._c)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DashboardCastingOptions()


class DashboardCastingOptions(_Steps, OptionsFlow):
    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        self._c = {**self.config_entry.options}
        kind = self.config_entry.data.get(KIND)
        if kind == KIND_SCREEN:
            self._section = True
            return self.async_show_menu(step_id="init", menu_options=["screen", "idle", "night", "volume"])
        if kind == KIND_SOURCE:
            return await getattr(self, f"async_step_src_{self._c.get(CONF_SOURCE_TYPE, 'icloud')}")()
        return await self.async_step_doorbell()

    async def _finish(self, title: str) -> ConfigFlowResult:
        self.hass.config_entries.async_update_entry(self.config_entry, title=title)
        return self.async_create_entry(data=self._c)
