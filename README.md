# 🖼️ Dashboard Casting for Nest Hub

> **For Google Nest Hub, Nest Hub Max and other Google Cast screens** (for example Chromecast with Google TV).
> It does not work with Amazon Echo Show or other screens without Google Cast.

A Home Assistant integration that turns Google Nest Hubs and other Google Cast screens into wall dashboards. It keeps
the dashboard on the screen, shows a **photo frame** when nobody uses it, shows a **dim clock or turns the screen off
at night**, and brings up the **doorbell camera** when someone rings.

Everything is set up in the UI. The UI follows Home Assistant's language: English, Svenska, Norsk, Dansk, Suomi,
Deutsch, Français, Español, Italiano, Nederlands, Polski and Português. Other languages fall back to English.

## What it does

- **Keeps the dashboard on the screen.** It casts the dashboard and view you choose. A card on that view sends a
  heartbeat back to Home Assistant. If the heartbeat stops (after a restart, a network drop or the screen falling back
  to its own clock), the screen is cast again.
  - If a screen can't be repaired three times in a row, it waits 30 minutes before trying again. You can choose a
    phone to be told about it.
- **Photo frame.** After the chosen number of minutes without a touch, the screen shows photos, with an optional
  weather corner. A touch brings the dashboard back.
  - Presence sensors keep the dashboard on while someone is in the room.
  - "Keep the dashboard while on" entities hold it as well, for example while a recipe is open.
- **Night.** After sunset, or between two times, and only when the chosen lights have been off for a while, the
  screen shows a dim clock or turns off. Under the clock you can show the state of any entity, for example the next
  alarm.
- **Volume (optional).** Each screen can have its own volume by day and at night. It is put back when the screen
  is cast to, when night starts and ends, and just before a doorbell rings, so the chime is always as loud as you chose.
- **Doorbells.** When a doorbell (any entity: `event`, `binary_sensor` and so on) rings, the chosen screens show its
  camera for the chosen time and play a chime. The chime has one volume by day and another during quiet hours.
- **Dark theme** on the screen through [browser_mod](https://github.com/thomasloven/hass-browser_mod) (optional).

## Photo sources

Photos are copied into Home Assistant, so the frame keeps working without internet. A screen can combine several
sources.

| Source | Needs |
|---|---|
| Shared iCloud album | The album's link, with *Public Website* turned on |
| Shared Google Photos album | The album's share link |
| A folder in Home Assistant (local) | A folder, for example `/media/photo-frame` |
| Immich | The server address, an API key and an album |
| Synology Photos | The [Synology DSM](https://www.home-assistant.io/integrations/synology_dsm/) integration |
| Nextcloud / WebDAV | A share link or a WebDAV folder, with optional user name and password |
| Any Home Assistant media source | For example Jellyfin, Plex or DLNA, as a `media-source://…` folder |

## Installation

1. In HACS, open ⋮ → **Custom repositories**, add `https://github.com/lolander/Dashboardcasting` and choose the type
   **Integration**.
2. Install **Dashboard Casting** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Dashboard Casting** and choose what to add:
   - **A screen:** the cast screen, the dashboard and view, the photo frame, night and volume settings. Then add the card to that view:
     ```yaml
     type: custom:dashboard-casting-card
     screen: media_player.kitchen_display
     ```
     Or tick *Add the Dashboard Casting card to this view for me*. That is done once, when you save: the card is added
     to the end of the view and the box is cleared. Cards already in the view are never changed, and panel views are
     left for you.
   - **A photo source:** one of the sources above.
   - **A doorbell:** the doorbell entity, its camera and the screens that should show it.

Add the integration again for every screen, source and doorbell. All settings can be changed later under
**Configure**.

## Entities

Each screen gets:

- `select` **Showing:** dashboard, photo frame, clock or off;
- `switch` **Automatic:** turns the automatic switching and repairs on or off for that screen;
- `binary_sensor` **Connected:** on while the card on the screen sends its heartbeat;
- `button` **Show home view**.

Each photo source gets a `sensor` with the number of photos and a **Fetch photos now** button. Each doorbell gets a
**Test ring** button.

## Services

| Service | Does |
|---|---|
| `dashboard_casting.show_view` | Shows another dashboard view on one or more screens for a while (default 120 s), for example a camera or a guest Wi-Fi QR code |
| `dashboard_casting.home` | Sends the screens back to their home view |
| `dashboard_casting.refresh_photos` | Fetches new photos from every source now |

## License

MIT
