"""Reading Home Assistant's dashboards (Lovelace), across the versions that store them differently."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

DEFAULT = "lovelace"


def lovelace(hass: HomeAssistant) -> Any:
    return hass.data.get("lovelace")


def dashboards(hass: HomeAssistant) -> dict:
    ll = lovelace(hass)
    dashes = getattr(ll, "dashboards", None) if ll is not None else None
    if dashes is None and isinstance(ll, dict):
        dashes = ll.get("dashboards")
    return dashes or {}


def dashboard(hass: HomeAssistant, path: str | None) -> Any:
    """The dashboard with this URL path. The default one is keyed None in older versions and "lovelace" in newer."""
    dashes = dashboards(hass)
    path = path or DEFAULT
    return dashes.get(path) or (dashes.get(None) if path == DEFAULT else None)
