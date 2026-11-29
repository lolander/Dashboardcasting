// Dashboard Casting card: put it in a screen's home view (`type: custom:dashboard-casting-card`, `screen: media_player.x`).
// On the cast screen it draws the photo frame, the night clock and the doorbell camera on top of the dashboard,
// tells Home Assistant when someone touches the screen and reports in every 5 s (the watchdog repairs dead pages).
// In browsers and phones it shows nothing (set `preview: true` to see it there too).

const CARD_VERSION = new URL(import.meta.url).searchParams.get("v") || "";
const CAST_ORIGIN = "https://cast.home-assistant.io";
const WAITING = {
  en: "Waiting for photos…", sv: "Väntar på bilder…", nb: "Venter på bilder…", da: "Venter på billeder…",
  fi: "Odotetaan kuvia…", de: "Warte auf Fotos…", fr: "En attente de photos…", es: "Esperando fotos…",
  it: "In attesa di foto…", nl: "Wachten op foto's…", pl: "Czekam na zdjęcia…", pt: "À espera de fotos…",
};

class DashboardCastingCard extends HTMLElement {
  setConfig(config) {
    if (!config.screen) throw new Error("screen: media_player.… is required");
    this._cfg = config;
  }

  getCardSize() { return 0; }

  get _active() {
    return location.origin === CAST_ORIGIN || this._cfg.preview === true;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._active) { this.style.display = "none"; return; }
    if (!this._ram) this._build();
    if (!this._sub) this._subscribe();
    this._weather();
    this._nightText();
  }

  connectedCallback() {
    if (this._ram && !this._ram.isConnected) document.body.appendChild(this._ram);
  }

  disconnectedCallback() {
    if (this._ram) this._ram.remove();
  }

  // ---- connection to the integration
  async _subscribe() {
    this._sub = true;
    try {
      this._unsub = await this._hass.connection.subscribeMessage((st) => this._apply(st),
        { type: "dashboard_casting/subscribe", screen: this._cfg.screen });
    } catch (e) {
      this._sub = false;
      console.warn("dashboard-casting-card:", e && e.message);
      setTimeout(() => this._hass && this._subscribe(), 30000);
      return;
    }
    if (!this._pulse) {
      const beat = () => this._hass.connection.sendMessagePromise({ type: "dashboard_casting/pulse", screen: this._cfg.screen, version: CARD_VERSION }).catch(() => {});
      beat();
      this._pulse = setInterval(beat, 5000);
    }
  }

  // Slow zoom and pan (optional): a new random direction for every photo, lasting until the next one has faded in.
  _kenBurns(pic) {
    pic.getAnimations().forEach((a) => a.cancel());
    // Its own compositor layer only while it moves: a big layer per photo runs small screens out of memory.
    pic.style.willChange = "";
    if (!this._st || !this._st.ken_burns || !pic.animate) return;
    pic.style.willChange = "transform";
    const ms = ((this._st.seconds || 20) + 3) * 1000;
    const r = () => (Math.random() * 2 - 1) * 3; // up to ±3 % of the screen
    const zoomIn = Math.random() < 0.5;
    const a = `scale(${zoomIn ? 1.08 : 1.18}) translate(${r()}%, ${r()}%)`;
    const b = `scale(${zoomIn ? 1.18 : 1.08}) translate(${r()}%, ${r()}%)`;
    pic.animate([{ transform: a }, { transform: b }], { duration: ms, easing: "linear", fill: "forwards" });
  }

  _tap() {
    this._localHide = true;
    this._render();
    this._hass.connection.sendMessagePromise({ type: "dashboard_casting/tap", screen: this._cfg.screen }).catch(() => {});
  }

  _apply(st) {
    const first = !this._st;
    const old = this._st || {};
    this._st = st;
    this._localHide = false;
    if (first || JSON.stringify(old.photos) !== JSON.stringify(st.photos)) { this._queue = []; this._list = st.photos || []; }
    if (first || old.seconds !== st.seconds) {
      clearInterval(this._slide);
      this._slide = setInterval(() => this._showing === "frame" && this._next(), (st.seconds || 20) * 1000);
    }
    const door = st.doorbell;
    if (door && door.id !== (old.doorbell || {}).id && door.chime) this._chime(door.volume);
    this._clockEl.style.color = st.clock_color || "#6b6b6b";
    this._render();
    this._weather(true);
  }

  // ---- drawing
  _build() {
    this.style.display = "none";
    this._ram = document.createElement("div");
    this._ram.style.cssText = "position:fixed;inset:0;z-index:10000;display:none";
    document.body.appendChild(this._ram);
    const r = this._ram.attachShadow({ mode: "open" });
    r.innerHTML = `
      <style>
        :host { all: initial; }
        .layer { position: fixed; inset: 0; display: none; background: #000; overflow: hidden; cursor: pointer;
                 font-family: 'Poppins', Roboto, sans-serif; color: #fff; }
        .layer.on { display: block; }
        .slide { position: absolute; inset: 0; opacity: 0; transition: opacity 2s ease-in-out; overflow: hidden; }
        .slide.on { opacity: 1; }
        .back { position: absolute; inset: -40px; background-size: cover; background-position: center; filter: blur(30px) brightness(.55); }
        .pic { position: absolute; inset: 0; background-size: contain; background-repeat: no-repeat; background-position: center; }
        .pic.fill { background-size: cover; }
        .time { position: absolute; left: 32px; bottom: 26px; text-shadow: 0 1px 12px rgba(0,0,0,.6); pointer-events: none; }
        .hm { font-size: 64px; font-weight: 300; line-height: 1; font-variant-numeric: tabular-nums; }
        .date { font-size: 20px; font-weight: 300; opacity: .9; margin-top: 6px; }
        .wx { position: absolute; right: 32px; bottom: 26px; text-align: right; text-shadow: 0 1px 12px rgba(0,0,0,.6); pointer-events: none; }
        .wx[hidden] { display: none; }
        .now { display: flex; align-items: center; justify-content: flex-end; gap: 12px; font-size: 64px; font-weight: 300;
               line-height: 1; font-variant-numeric: tabular-nums; }
        .now ha-icon { --mdc-icon-size: 56px; }
        .fc { font-size: 20px; font-weight: 300; opacity: .9; margin-top: 6px; }
        .empty { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #aaa; font-size: 20px; }
        .empty[hidden] { display: none; }
        .clock { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-weight: 300;
                 font-size: min(34vw, 62vh); font-variant-numeric: tabular-nums; user-select: none; }
        .ntext { position: absolute; left: 0; right: 0; bottom: 6vh; text-align: center; font-weight: 300; font-size: 4.2vh; opacity: .8; }
        .cam { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
      </style>
      <div class="layer" id="frame">
        <div class="slide" id="a"><div class="back"></div><div class="pic"></div></div>
        <div class="slide" id="b"><div class="back"></div><div class="pic"></div></div>
        <div class="empty" id="empty" hidden></div>
        <div class="time"><div class="hm" id="hm"></div><div class="date" id="date"></div></div>
        <div class="wx" id="wx" hidden><div class="now"><ha-icon id="wi"></ha-icon><span id="wt"></span></div><div class="fc" id="wf"></div></div>
      </div>
      <div class="layer" id="night"><div class="clock" id="clock"></div><div class="ntext" id="ntext"></div></div>
      <div class="layer" id="door"><img class="cam" id="cam" alt=""></div>`;
    this._r = r;
    this._slides = [r.getElementById("a"), r.getElementById("b")];
    this._cur = 0;
    this._queue = [];
    this._list = [];
    this._clockEl = r.getElementById("clock");
    for (const id of ["frame", "night", "door"]) r.getElementById(id).addEventListener("click", () => this._tap());
    this._tick();
    setInterval(() => this._tick(), 5000);
    this._hideBrowserModIcon();
  }

  _base() {
    const a = this._hass && this._hass.auth && this._hass.auth.data;
    return ((a && a.hassUrl) || location.origin).replace(/\/$/, "");
  }

  get _lang() {
    return (this._hass && this._hass.locale && this._hass.locale.language) || this._hass?.language || "en";
  }

  _render() {
    const st = this._st || {};
    const door = !!st.doorbell && !this._localHide;
    const want = door ? "door" : this._localHide ? "none" : st.mode === "frame" ? "frame" : st.mode === "clock" ? "night" : "none";
    const r = this._r;
    for (const id of ["frame", "night", "door"]) r.getElementById(id).classList.toggle("on", id === want);
    this._ram.style.display = want === "none" ? "none" : "block";
    this._ram.style.zIndex = want === "door" ? "10002" : "10000";
    const was = this._showing;
    this._showing = want;
    if (want === "frame" && was !== "frame") this._next();
    if (want === "door") this._camera(); else clearInterval(this._camTimer);
    r.getElementById("empty").hidden = (this._list || []).length > 0;
    r.getElementById("empty").textContent = WAITING[this._lang.split("-")[0]] || WAITING.en;
  }

  _tick() {
    const now = new Date();
    const hm = now.toLocaleTimeString(this._lang, { hour: "2-digit", minute: "2-digit" });
    const d = now.toLocaleDateString(this._lang, { weekday: "long", day: "numeric", month: "long" });
    if (!this._r) return;
    this._r.getElementById("hm").textContent = hm;
    this._r.getElementById("date").textContent = d.charAt(0).toUpperCase() + d.slice(1);
    this._clockEl.textContent = hm;
    this._nightText();
  }

  _nightText() {
    const id = this._st && this._st.night_text;
    const el = this._r && this._r.getElementById("ntext");
    if (!el) return;
    const s = id && this._hass.states[id];
    el.textContent = s && !["unknown", "unavailable"].includes(s.state) ? s.state : "";
  }

  _nextUrl() {
    if (!this._list.length) return null;
    if (!this._queue.length) {
      this._queue = [...this._list];
      if (this._st.shuffle !== false) {
        for (let i = this._queue.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [this._queue[i], this._queue[j]] = [this._queue[j], this._queue[i]];
        }
      }
    }
    return this._queue.shift();
  }

  async _next() {
    const path = this._nextUrl();
    if (!path) return;
    let url;
    try {
      // The photos need a login: ask Home Assistant for a short-lived signed address for this photo.
      const signed = await this._hass.callWS({ type: "auth/sign_path", path, expires: 3600 });
      url = this._base() + signed.path;
    } catch (e) {
      return; // try again with the next photo
    }
    const img = new Image();
    img.onload = () => {
      const nxt = this._slides[1 - this._cur];
      const old = this._slides[this._cur];
      const pic = nxt.querySelector(".pic");
      pic.classList.toggle("fill", img.naturalWidth / img.naturalHeight >= 1.3); // landscape fills, portrait fits
      pic.style.backgroundImage = `url("${url}")`;
      this._kenBurns(pic);
      nxt.querySelector(".back").style.backgroundImage = `url("${url}")`;
      nxt.classList.add("on");
      old.classList.remove("on");
      this._cur = 1 - this._cur;
      // Let go of the previous photo once it has faded out, so only one photo is kept decoded.
      clearTimeout(this._free);
      this._free = setTimeout(() => {
        if (old.classList.contains("on")) return;
        const p = old.querySelector(".pic");
        p.getAnimations().forEach((a) => a.cancel());
        p.style.willChange = "";
        p.style.backgroundImage = "none";
        old.querySelector(".back").style.backgroundImage = "none";
      }, 2500);
    };
    img.onerror = () => { this._list = this._list.filter((u) => u !== path); };
    img.src = url;
  }

  _camera() {
    const cam = this._st.doorbell && this._st.doorbell.camera;
    const el = this._r.getElementById("cam");
    const load = () => {
      const s = cam && this._hass.states[cam];
      const pic = s && s.attributes.entity_picture;
      if (pic) el.src = `${this._base()}${pic}${pic.includes("?") ? "&" : "?"}_=${Date.now()}`;
    };
    load();
    clearInterval(this._camTimer);
    this._camTimer = setInterval(load, 2000);
  }

  _chime(volume) {
    try {
      const a = new Audio(`${this._base()}/dashboard_casting_static/chime.wav`);
      a.volume = Math.max(0, Math.min(1, volume ?? 0.8));
      a.play().catch(() => {});
    } catch (e) { /* no sound on this screen */ }
  }

  // ---- weather in the corner of the photo frame (Home Assistant's own words for the conditions)
  _weather(force) {
    const id = this._st && this._st.weather;
    const box = this._r && this._r.getElementById("wx");
    if (!box) return;
    const w = id && this._hass.states[id];
    if (!w || w.attributes.temperature == null) { box.hidden = true; return; }
    if (!force && w === this._wNow) return;
    this._wNow = w;
    if (this._wSub !== id) {
      this._wSub = id;
      this._hass.connection.subscribeMessage((m) => { this._forecast = m.forecast || []; this._weather(true); },
        { type: "weather/subscribe_forecast", entity_id: id, forecast_type: "daily" }).catch(() => {});
    }
    const night = this._hass.states["sun.sun"] && this._hass.states["sun.sun"].state === "below_horizon";
    const name = (c) => (c && this._hass.localize && this._hass.localize(`component.weather.entity_component._.state.${c}`)) || "";
    this._r.getElementById("wi").setAttribute("icon", DashboardCastingCard.icon(w.state, night));
    this._r.getElementById("wt").textContent = `${Math.round(w.attributes.temperature)}°`;
    const now = new Date();
    const tomorrow = now.getHours() >= 18;
    const day = new Date(now);
    if (tomorrow) day.setDate(day.getDate() + 1);
    const f = (this._forecast || []).find((x) => new Date(x.datetime).toDateString() === day.toDateString());
    const parts = [];
    if (f && f.temperature != null) {
      if (tomorrow) {
        const word = new Intl.RelativeTimeFormat(this._lang, { numeric: "auto" }).format(1, "day");
        parts.push(`${word.charAt(0).toUpperCase() + word.slice(1)} ${name(f.condition).toLowerCase()}`.trim());
      } else if (name(w.state)) parts.push(name(w.state));
      parts.push(f.templow != null ? `${Math.round(f.temperature)}° / ${Math.round(f.templow)}°` : `${Math.round(f.temperature)}°`);
      if (f.precipitation >= 0.5) parts.push(`${(Math.round(f.precipitation * 10) / 10).toLocaleString(this._lang)} mm`);
    } else if (name(w.state)) parts.push(name(w.state));
    this._r.getElementById("wf").textContent = parts.join(" · ");
    box.hidden = false;
  }

  static icon(s, night) {
    const m = {
      "clear-night": "weather-night", cloudy: "weather-cloudy", exceptional: "alert-circle-outline", fog: "weather-fog",
      hail: "weather-hail", lightning: "weather-lightning", "lightning-rainy": "weather-lightning-rainy",
      partlycloudy: night ? "weather-night-partly-cloudy" : "weather-partly-cloudy", pouring: "weather-pouring",
      rainy: "weather-rainy", snowy: "weather-snowy", "snowy-rainy": "weather-snowy-rainy",
      sunny: night ? "weather-night" : "weather-sunny", windy: "weather-windy", "windy-variant": "weather-windy-variant",
    }[s];
    return `mdi:${m || "weather-cloudy"}`;
  }

  // browser_mod shows a "tap here" icon on screens nobody has touched; the cast screens don't need it.
  _hideBrowserModIcon() {
    if (location.origin !== CAST_ORIGIN || document.getElementById("dc-hide-bm")) return;
    const s = document.createElement("style");
    s.id = "dc-hide-bm";
    s.textContent = ".browser-mod-require-interaction { display: none !important; }";
    document.head.appendChild(s);
  }
}

if (!customElements.get("dashboard-casting-card")) customElements.define("dashboard-casting-card", DashboardCastingCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "dashboard-casting-card", name: "Dashboard Casting",
  description: "Photo frame, night clock and doorbell camera for a cast screen (put it in the screen's home view)",
});
