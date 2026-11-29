"""Photo sources. Each source keeps a local copy of its photos, so the frame keeps working without internet.

Types: shared iCloud album, shared Google Photos album, a local folder, Immich, Synology Photos (through
Home Assistant's Synology DSM integration), any Home Assistant media source, and Nextcloud/WebDAV.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import io
import json
import logging
import re
import urllib.parse
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Awaitable, Callable
from xml.etree import ElementTree

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ALBUM, CONF_API_KEY, CONF_MAX_PHOTOS, CONF_MEDIA_ID, CONF_NOTIFY, CONF_NOTIFY_AFTER, CONF_PASSWORD, CONF_PATH, CONF_SOURCE_TYPE, CONF_URL,
    CONF_USERNAME, DOMAIN, MAX_WIDTH,
)

from .texts import text

_LOGGER = logging.getLogger(__name__)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")
TIMEOUT = aiohttp.ClientTimeout(total=60)
UA = {"User-Agent": "Mozilla/5.0 (HomeAssistant dashboard_casting)"}


@dataclass
class Item:
    key: str  # stable id → file name
    date: str  # for sorting (ISO or anything sortable), newest first
    fetch: Callable[[], Awaitable[bytes]]


class SourceError(Exception):
    """A source could not be read (shown in the log and the source's status)."""


def _safe(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()[:20]


def _shrink(data: bytes) -> bytes:
    """Scale large photos down and fix the rotation (Pillow comes with Home Assistant)."""
    try:
        from PIL import Image, ImageOps  # noqa: PLC0415
    except ImportError:
        return data
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        if max(img.size) <= MAX_WIDTH and img.format == "JPEG":
            return data
        img.thumbnail((MAX_WIDTH, MAX_WIDTH))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=85)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - not an image Pillow understands: keep it as it is
        return data


class PhotoSource:
    def __init__(self, hass: HomeAssistant, entry_id: str, conf: dict) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.conf = conf
        self.folder = Path(hass.config.path(DOMAIN, entry_id))
        self.photos: list[str] = []  # file names, newest first
        self.status = "waiting"
        self.after_sync: Callable[[], None] | None = None
        self._lock = asyncio.Lock()
        self._failing_since: dt.datetime | None = None  # first failed sync in a row
        self._alerted = False  # the phones were told that the source fails

    @property
    def session(self) -> aiohttp.ClientSession:
        return async_get_clientsession(self.hass)

    async def async_load(self) -> None:
        def _read() -> list[str]:
            try:
                return json.loads((self.folder / "index.json").read_text())["photos"]
            except (OSError, ValueError, KeyError):
                return []

        self.photos = await self.hass.async_add_executor_job(_read)
        await self.hass.async_add_executor_job(self._shrink_cached)

    def _shrink_cached(self) -> None:
        """Scale down photos cached by an earlier version with a larger size limit (once; small ones are skipped)."""
        for name in self.photos:
            path = self.folder / name
            try:
                data = path.read_bytes()
                small = _shrink(data)
                if small is not data:
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(small)
                    tmp.replace(path)
            except OSError:
                continue

    # ---- the different kinds of sources
    async def _items(self) -> list[Item]:
        kind = self.conf.get(CONF_SOURCE_TYPE)
        if kind == "icloud":
            return await self._icloud()
        if kind == "google_photos":
            return await self._google()
        if kind == "folder":
            return await self._folder()
        if kind == "immich":
            return await self._immich()
        if kind in ("synology", "media_source"):
            return await self._media_source()
        if kind == "webdav":
            return await self._webdav()
        raise SourceError(f"unknown source type {kind}")

    async def _get(self, url: str, **kw) -> bytes:
        async with self.session.get(url, timeout=TIMEOUT, **kw) as r:
            r.raise_for_status()
            return await r.read()

    # iCloud: shared album with "Public Website" (old sharedstreams links and new photos.icloud.com links)
    async def _icloud(self) -> list[Item]:
        link = str(self.conf.get(CONF_URL) or "").strip()
        if "/shared/album/" in link:
            return await self._icloud_new(link.rstrip("/").split("/shared/album/")[1].split("?")[0].split("#")[0])
        m = re.search(r"#([A-Za-z0-9]+)", link) or re.search(r"([A-Za-z0-9]{10,})\s*$", link)
        if not m:
            raise SourceError("could not read the album link")
        token = m.group(1).split(";")[0]
        b62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        n = 0
        for c in token[1] if token[0] == "A" else token[1:3]:
            n = n * 62 + b62.index(c)
        host = f"p{n:02d}-sharedstreams.icloud.com"

        async def post(path: str, data: dict) -> tuple[int, dict]:
            async with self.session.post(f"https://{host}/{token}/sharedstreams/{path}", data=json.dumps(data),
                                         headers={"Content-Type": "text/plain", **UA}, timeout=TIMEOUT) as r:
                try:
                    return r.status, await r.json(content_type=None)
                except ValueError:
                    return r.status, {}

        status, data = await post("webstream", {"streamCtag": None})
        if status == 330:
            host = data.get("X-Apple-MMe-Host") or host
            status, data = await post("webstream", {"streamCtag": None})
        if status != 200:
            raise SourceError(f"iCloud answered {status} (is the album's public website turned on?)")
        chosen: dict[str, tuple[str, str]] = {}
        for p in data.get("photos", []):
            if p.get("mediaAssetType") == "video":
                continue
            der = sorted((d for d in (p.get("derivatives") or {}).values() if d.get("checksum")),
                         key=lambda d: int(d.get("width") or 0))
            if der:
                fit = [d for d in der if int(d.get("width") or 0) <= MAX_WIDTH] or der[:1]
                chosen[p["photoGuid"]] = (fit[-1]["checksum"], p.get("dateCreated", ""))
        urls: dict[str, str] = {}
        guids = list(chosen)
        for i in range(0, len(guids), 25):
            status, res = await post("webasseturls", {"photoGuids": guids[i:i + 25]})
            if status != 200:  # a missing batch must not look like deleted photos
                raise SourceError(f"iCloud answered {status} for the photo addresses")
            for g in guids[i:i + 25]:
                it = (res.get("items") or {}).get(chosen[g][0])
                if it:
                    urls[g] = f"https://{it['url_location']}{it['url_path']}"
        return [Item(g, chosen[g][1], (lambda u=u: self._get(u))) for g, u in urls.items()]

    async def _icloud_new(self, short: str) -> list[Item]:
        ck = "database/1/com.apple.photos.cloud/production"
        base = {"remapEnums": "true", "getCurrentSyncToken": "true", "sharing_url_key": short}
        hdr = {"Content-Type": "text/plain", "Origin": "https://photos.icloud.com", **UA}

        async def post(url: str, data: dict) -> dict:
            async with self.session.post(url, data=json.dumps(data), headers=hdr, timeout=TIMEOUT) as r:
                r.raise_for_status()
                return await r.json(content_type=None)

        res = (await post(f"https://ckdatabasews.icloud.com/{ck}/public/records/resolve?{urllib.parse.urlencode(base)}",
                          {"shortGUIDs": [{"value": short}]}))["results"][0]
        if "anonymousPublicAccess" not in res:
            raise SourceError("the album is not public (turn on the public link)")
        anon, zone = res["anonymousPublicAccess"], res["zoneID"]
        url = f"{anon['databasePartition']}/{ck}/shared/records/query?" + urllib.parse.urlencode(
            {**base, "publicAccessAuthToken": anon["token"]})
        out: dict[str, Item] = {}
        marker = None
        for _ in range(100):
            q = {"query": {"recordType": "CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted",
                           "filterBy": [{"fieldName": "direction", "comparator": "EQUALS",
                                         "fieldValue": {"value": "DESCENDING", "type": "STRING"}}]},
                 "zoneID": zone, "resultsLimit": 200}
            if marker:
                q["continuationMarker"] = marker
            ans = await post(url, q)
            for r in ans.get("records", []):
                if r.get("recordType") != "CPLMaster":
                    continue
                f = r.get("fields", {})
                kind = (f.get("itemType", {}).get("value") or "").lower()
                if any(x in kind for x in ("movie", "mpeg", "video")):
                    continue
                res_ = next((f[k]["value"] for k in ("resJPEGMedRes", "resJPEGFullRes")
                             if f.get(k, {}).get("value", {}).get("downloadURL")), None)
                if not res_ and "jpeg" in (f.get("resOriginalFileType", {}).get("value") or ""):
                    res_ = f.get("resOriginalRes", {}).get("value")
                if not res_:
                    continue
                link = res_["downloadURL"].replace("${f}", "photo.jpg")
                key = re.sub(r"[^A-Za-z0-9]", "_", r["recordName"])
                out[key] = Item(key, str(f.get("originalCreationDate", {}).get("value", 0)).zfill(16),
                                (lambda u=link: self._get(u)))
            marker = ans.get("continuationMarker")
            if not marker:
                break
        return list(out.values())

    # Google Photos: shared album link (photos.app.goo.gl/… or photos.google.com/share/…), no sign-in
    async def _google(self) -> list[Item]:
        link = str(self.conf.get(CONF_URL) or "").strip()
        async with self.session.get(link, headers=UA, timeout=TIMEOUT, allow_redirects=True) as r:
            r.raise_for_status()
            page = await r.text()
        seen: dict[str, None] = {}
        for m in re.finditer(r'"(https://lh3\.googleusercontent\.com/pw/[A-Za-z0-9_\-]{40,})"', page):
            seen.setdefault(m.group(1), None)
        if not seen:
            raise SourceError("no photos found – is it a shared album link?")
        n = len(seen)
        return [Item(_safe(u), str(n - i).zfill(6), (lambda u=u: self._get(f"{u}=w{MAX_WIDTH}-h{MAX_WIDTH}", headers=UA)))
                for i, u in enumerate(seen)]

    # A folder in Home Assistant (/media/…, a mounted network share, …)
    async def _folder(self) -> list[Item]:
        root = Path(str(self.conf.get(CONF_PATH) or "").strip())
        if not root.is_absolute() or not self.hass.config.is_allowed_path(str(root)):
            raise SourceError(f"{root} is not an allowed folder (add it to allowlist_external_dirs or use /media)")

        def _scan() -> list[tuple[str, float]]:
            if not root.is_dir():
                raise SourceError(f"{root} does not exist")
            return [(str(p), p.stat().st_mtime) for p in root.rglob("*")
                    if p.suffix.lower() in IMAGE_EXT and p.is_file() and not any(x.startswith(".") for x in p.parts)]

        files = await self.hass.async_add_executor_job(_scan)
        return [Item(_safe(f), f"{m:017.3f}", (lambda f=f: self.hass.async_add_executor_job(Path(f).read_bytes)))
                for f, m in files]

    # Immich: server URL, API key and an album
    async def _immich(self) -> list[Item]:
        base = str(self.conf.get(CONF_URL) or "").rstrip("/")
        hdr = {"x-api-key": str(self.conf.get(CONF_API_KEY) or ""), "Accept": "application/json"}
        album = str(self.conf.get(CONF_ALBUM) or "").strip()
        async with self.session.get(f"{base}/api/albums/{album}", headers=hdr, timeout=TIMEOUT) as r:
            if r.status in (401, 403):
                raise SourceError("Immich refused the API key")
            r.raise_for_status()
            data = await r.json()
        out = []
        for a in data.get("assets") or []:
            if a.get("type") != "IMAGE":
                continue
            url = f"{base}/api/assets/{a['id']}/thumbnail?size=preview"
            out.append(Item(a["id"], a.get("fileCreatedAt") or "", (lambda u=url: self._get(u, headers=hdr))))
        return out

    # Any media source in Home Assistant (Synology Photos, Immich, local media, Jellyfin, Plex, DLNA, …)
    async def _media_source(self) -> list[Item]:
        from homeassistant.components import media_source  # noqa: PLC0415

        start = str(self.conf.get(CONF_MEDIA_ID) or "").strip()
        if not start.startswith("media-source://"):
            raise SourceError("choose a media folder")
        found: list[tuple[str, str]] = []

        async def walk(cid: str, depth: int) -> None:
            if depth > 3 or len(found) >= int(self.conf.get(CONF_MAX_PHOTOS) or 1000):
                return
            node = await media_source.async_browse_media(self.hass, cid)
            for child in node.children or []:
                mtype = str(child.media_content_type or "")
                if child.can_expand and not mtype.startswith("image"):
                    await walk(child.media_content_id, depth + 1)
                elif mtype.startswith("image") or str(child.media_class) == "image":
                    found.append((child.media_content_id, child.title or ""))

        await walk(start, 0)
        try:
            base = get_url(self.hass, allow_external=False)
        except NoURLAvailableError:
            base = "http://127.0.0.1:8123"

        async def fetch(cid: str) -> bytes:
            res = await media_source.async_resolve_media(self.hass, cid, None)
            url = res.url if res.url.startswith("http") else f"{base}{res.url}"
            return await self._get(url)

        return [Item(_safe(cid), str(len(found) - i).zfill(6), (lambda c=cid: fetch(c))) for i, (cid, _) in enumerate(found)]

    # Nextcloud / WebDAV: a public share link (https://cloud.example.com/s/TOKEN) or a WebDAV folder URL
    async def _webdav(self) -> list[Item]:
        url = str(self.conf.get(CONF_URL) or "").strip().rstrip("/")
        user, pw = str(self.conf.get(CONF_USERNAME) or ""), str(self.conf.get(CONF_PASSWORD) or "")
        m = re.match(r"(https?://.+?)/(?:index\.php/)?s/([A-Za-z0-9]+)$", url)
        if m:  # Nextcloud/ownCloud public share
            url, user = f"{m.group(1)}/public.php/webdav", m.group(2)
        auth = aiohttp.BasicAuth(user, pw) if user else None
        body = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:getcontenttype/><d:getlastmodified/>'
                "<d:resourcetype/></d:prop></d:propfind>")
        origin = re.match(r"https?://[^/]+", url).group(0)
        out: list[Item] = []

        async def listdir(folder: str, depth: int) -> None:
            async with self.session.request("PROPFIND", folder + "/", data=body, auth=auth, timeout=TIMEOUT,
                                            headers={"Depth": "1", "Content-Type": "application/xml"}) as r:
                if r.status in (401, 403):
                    raise SourceError("the WebDAV server refused the sign-in")
                r.raise_for_status()
                xml = await r.text()
            ns = {"d": "DAV:"}
            me = urllib.parse.urlparse(folder + "/").path
            for resp in ElementTree.fromstring(xml).findall("d:response", ns):
                href = resp.findtext("d:href", default="", namespaces=ns)
                path = urllib.parse.urlparse(href).path
                if path.rstrip("/") == me.rstrip("/"):
                    continue
                prop = resp.find("d:propstat/d:prop", ns)
                is_dir = prop is not None and prop.find("d:resourcetype/d:collection", ns) is not None
                full = origin + path
                if is_dir:
                    if depth < 2:
                        await listdir(full.rstrip("/"), depth + 1)
                    continue
                ctype = (prop.findtext("d:getcontenttype", default="", namespaces=ns) if prop is not None else "")
                if not (ctype.startswith("image/") or path.lower().endswith(IMAGE_EXT)):
                    continue
                mod = prop.findtext("d:getlastmodified", default="", namespaces=ns) if prop is not None else ""
                try:
                    when = parsedate_to_datetime(mod).isoformat() if mod else ""
                except (TypeError, ValueError):
                    when = ""
                out.append(Item(_safe(path), when, (lambda u=full: self._get(u, auth=auth))))

        await listdir(url, 0)
        return out

    # ---- sync to the local copy
    async def sync(self) -> int:
        count = await self._sync()
        await self._watch(self.status == "ok")
        return count

    async def _watch(self, ok: bool) -> None:
        """Tell the chosen phones when the source has failed for the chosen hours, and when it works again."""
        targets = [t for t in (self.conf.get(CONF_NOTIFY) or []) if isinstance(t, str) and "." in t]
        now = dt_util.utcnow()
        if ok:
            if self._alerted and targets:
                await self._send(targets, text(self.hass, "source_back", name=self._name, count=len(self.photos)))
            self._failing_since, self._alerted = None, False
            return
        self._failing_since = self._failing_since or now
        hours = int(self.conf.get(CONF_NOTIFY_AFTER) or 6)
        if targets and not self._alerted and now - self._failing_since >= dt.timedelta(hours=hours):
            self._alerted = True
            await self._send(targets, text(self.hass, "source_failed", name=self._name, hours=hours,
                                           error=self.status, count=len(self.photos)))

    @property
    def _name(self) -> str:
        return str(self.conf.get("name") or self.entry_id)

    async def _send(self, targets: list[str], message: str) -> None:
        for t in targets:
            dom, svc = t.split(".", 1)
            try:
                await self.hass.services.async_call(dom, svc, {"title": "🖼️ Dashboard Casting", "message": message},
                                                    blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not notify %s: %s", t, err)

    async def _sync(self) -> int:
        async with self._lock:
            try:
                items = await self._items()
            except SourceError as err:
                self.status = str(err)
                _LOGGER.warning("Photo source %s: %s", self.conf.get("name") or self.entry_id, err)
                return len(self.photos)
            except Exception as err:  # noqa: BLE001
                self.status = f"error: {err}"
                _LOGGER.warning("Photo source %s could not be read: %s", self.conf.get("name") or self.entry_id, err)
                return len(self.photos)
            if not items and self.photos:
                # An empty answer is far more often a hiccup at the source than an emptied album:
                # keep the photos we have instead of wiping the frame.
                self.status = "the source returned no photos – keeping the ones already here"
                _LOGGER.warning("Photo source %s returned no photos; keeping %d local photos",
                                self.conf.get("name") or self.entry_id, len(self.photos))
                return len(self.photos)
            items.sort(key=lambda i: i.date, reverse=True)
            items = items[: int(self.conf.get(CONF_MAX_PHOTOS) or 1000)]
            await self.hass.async_add_executor_job(lambda: self.folder.mkdir(parents=True, exist_ok=True))
            have = set(await self.hass.async_add_executor_job(lambda: [p.name for p in self.folder.glob("*.jpg")]))
            want = {f"{_safe(i.key)}.jpg": i for i in items}
            sem = asyncio.Semaphore(4)

            async def get(name: str, item: Item) -> None:
                async with sem:
                    try:
                        data = await item.fetch()
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.debug("Could not fetch a photo: %s", err)
                        return
                data = await self.hass.async_add_executor_job(_shrink, data)
                tmp = self.folder / f".{name}.tmp"

                def _write() -> None:
                    tmp.write_bytes(data)
                    tmp.replace(self.folder / name)

                await self.hass.async_add_executor_job(_write)

            await asyncio.gather(*(get(n, i) for n, i in want.items() if n not in have))

            def _finish() -> list[str]:
                for gone in have - set(want):
                    (self.folder / gone).unlink(missing_ok=True)
                present = {p.name for p in self.folder.glob("*.jpg")}
                photos = [n for n in want if n in present]
                (self.folder / "index.json").write_text(json.dumps({"photos": photos}))
                return photos

            before = self.photos
            self.photos = await self.hass.async_add_executor_job(_finish)
            self.status = "ok"
        if self.after_sync and self.photos != before:
            self.after_sync()
        return len(self.photos)

    async def remove_cache(self) -> None:
        import shutil  # noqa: PLC0415

        await self.hass.async_add_executor_job(lambda: shutil.rmtree(self.folder, ignore_errors=True))
