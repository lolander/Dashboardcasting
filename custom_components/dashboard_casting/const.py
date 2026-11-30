"""Constants for Dashboard Casting."""

from __future__ import annotations

DOMAIN = "dashboard_casting"
VERSION = "1.3.1"
STATIC_URL = "/dashboard_casting_static"
CARD_URL = f"{STATIC_URL}/dashboard-casting-card.js"
CARD_TYPE = "dashboard-casting-card"
SIGNAL_SCREEN = f"{DOMAIN}_screen_{{}}"  # .format(entry_id)
SIGNAL_PHOTOS = f"{DOMAIN}_photos"
CAST_APP = "Home Assistant Lovelace"

# Entry kinds
KIND = "kind"
KIND_SCREEN = "screen"
KIND_SOURCE = "source"
KIND_DOORBELL = "doorbell"

# Screen options
CONF_PLAYER = "media_player"
CONF_NAME = "name"
CONF_DASHBOARD = "dashboard"
CONF_VIEW = "view"
CONF_IDLE = "idle"  # frame | clock | none
CONF_IDLE_AFTER = "idle_after"  # minutes
CONF_PRESENCE = "presence"
CONF_HOLD = "hold"
CONF_NIGHT = "night"  # none | clock | off
CONF_NIGHT_WHEN = "night_when"  # sun | time
CONF_NIGHT_FROM = "night_from"
CONF_NIGHT_TO = "night_to"
CONF_NIGHT_LIGHTS = "night_lights"
CONF_NIGHT_DELAY = "night_delay"  # seconds the lights must have been off
CONF_NIGHT_TEXT = "night_text"  # entity whose state is shown under the night clock
CONF_CLOCK_COLOR = "clock_color"
CONF_KEEP_ON = "keep_on"
CONF_SOURCES = "sources"
CONF_SECONDS = "seconds"
CONF_SHUFFLE = "shuffle"
CONF_KEN_BURNS = "ken_burns"  # slow zoom and pan on the photos
CONF_WEATHER = "weather"
CONF_BROWSER_MOD = "browser_mod_id"
CONF_NOTIFY = "notify"
CONF_ADD_CARD = "add_card"
CONF_SCREEN_VOLUME = "screen_volume"  # the screen's own volume by day, % (empty: left alone)
CONF_SCREEN_VOLUME_NIGHT = "screen_volume_night"  # …and at night, % (empty: the day volume)
CONF_VOLUME_FROM = "volume_night_from"
CONF_VOLUME_TO = "volume_night_to"

IDLE_OPTIONS = ("frame", "clock", "none")
NIGHT_OPTIONS = ("none", "clock", "off")
NIGHT_WHEN_OPTIONS = ("sun", "time")
MODES = ("dashboard", "frame", "clock", "off")

SCREEN_DEFAULTS = {
    CONF_DASHBOARD: "lovelace",
    CONF_IDLE: "frame",
    CONF_IDLE_AFTER: 3,
    CONF_PRESENCE: [],
    CONF_HOLD: [],
    CONF_NIGHT: "none",
    CONF_NIGHT_WHEN: "sun",
    CONF_NIGHT_FROM: "23:00:00",
    CONF_NIGHT_TO: "06:00:00",
    CONF_NIGHT_LIGHTS: [],
    CONF_NIGHT_DELAY: 30,
    CONF_CLOCK_COLOR: "#6b6b6b",
    CONF_KEEP_ON: True,
    CONF_SOURCES: [],
    CONF_SECONDS: 20,
    CONF_SHUFFLE: True,
    CONF_KEN_BURNS: False,
    CONF_VOLUME_FROM: "21:00:00",
    CONF_VOLUME_TO: "07:00:00",
}

# Photo sources
CONF_SOURCE_TYPE = "source_type"
CONF_URL = "url"
CONF_PATH = "path"
CONF_API_KEY = "api_key"
CONF_ALBUM = "album"
CONF_MEDIA_ID = "media_content_id"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_REFRESH = "refresh"  # minutes
CONF_MAX_PHOTOS = "max_photos"
CONF_NOTIFY_AFTER = "notify_after"  # hours a source may fail before the phones are told
SOURCE_TYPES = ("icloud", "google_photos", "folder", "immich", "synology", "media_source", "webdav")
SOURCE_DEFAULTS = {CONF_REFRESH: 30, CONF_MAX_PHOTOS: 1000, CONF_NOTIFY_AFTER: 6}
MAX_WIDTH = 1280  # larger photos are scaled down: Nest Hub Max is 1280×800, and big photos run the screens out of memory

# Doorbells
CONF_TRIGGER = "trigger"
CONF_EVENT_TYPE = "event_type"
CONF_CAMERA = "camera"
CONF_SCREENS = "screens"
CONF_DURATION = "duration"  # seconds
CONF_CHIME = "chime"  # play a chime on the screens
CONF_VOLUME = "volume"  # chime volume by day, %
CONF_VOLUME_NIGHT = "volume_night"  # chime volume at night, %
CONF_QUIET_FROM = "quiet_from"
CONF_QUIET_TO = "quiet_to"
DOORBELL_DEFAULTS = {CONF_EVENT_TYPE: "", CONF_SCREENS: [], CONF_DURATION: 120, CONF_CHIME: True, CONF_VOLUME: 90,
                     CONF_VOLUME_NIGHT: 40, CONF_QUIET_FROM: "21:00:00", CONF_QUIET_TO: "07:00:00"}
