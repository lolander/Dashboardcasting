"""Notification texts in Home Assistant's language (English when the language is not covered)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

LANGS = ("en", "sv", "nb", "da", "fi", "de", "fr", "es", "it", "nl", "pl", "pt")

T: dict[str, tuple[str, ...]] = {
    "screen_failed": (
        "{name}: the screen could not be repaired after 3 attempts. Trying again in 30 minutes.",
        "{name}: skärmen gick inte att laga efter 3 försök. Försöker igen om 30 minuter.",
        "{name}: skjermen kunne ikke repareres etter 3 forsøk. Prøver igjen om 30 minutter.",
        "{name}: skærmen kunne ikke repareres efter 3 forsøg. Prøver igen om 30 minutter.",
        "{name}: näyttöä ei saatu korjattua 3 yrityksellä. Yritetään uudelleen 30 minuutin kuluttua.",
        "{name}: Der Bildschirm konnte nach 3 Versuchen nicht repariert werden. Neuer Versuch in 30 Minuten.",
        "{name} : l'écran n'a pas pu être réparé après 3 tentatives. Nouvel essai dans 30 minutes.",
        "{name}: no se pudo reparar la pantalla tras 3 intentos. Se volverá a intentar en 30 minutos.",
        "{name}: impossibile riparare lo schermo dopo 3 tentativi. Nuovo tentativo tra 30 minuti.",
        "{name}: het scherm kon na 3 pogingen niet worden hersteld. Nieuwe poging over 30 minuten.",
        "{name}: nie udało się naprawić ekranu po 3 próbach. Kolejna próba za 30 minut.",
        "{name}: não foi possível reparar o ecrã após 3 tentativas. Nova tentativa dentro de 30 minutos.",
    ),
    "source_failed": (
        "{name} has not answered for {hours} h ({error}). The screens keep showing the {count} photos already downloaded.",
        "{name} har inte svarat på {hours} h ({error}). Skärmarna visar de {count} bilder som redan är nedladdade.",
        "{name} har ikke svart på {hours} t ({error}). Skjermene viser de {count} bildene som allerede er lastet ned.",
        "{name} har ikke svaret i {hours} t ({error}). Skærmene viser de {count} billeder, der allerede er hentet.",
        "{name} ei ole vastannut {hours} tuntiin ({error}). Näytöt näyttävät jo ladatut {count} kuvaa.",
        "{name} antwortet seit {hours} h nicht ({error}). Die Bildschirme zeigen die {count} bereits geladenen Fotos.",
        "{name} ne répond plus depuis {hours} h ({error}). Les écrans affichent les {count} photos déjà téléchargées.",
        "{name} no responde desde hace {hours} h ({error}). Las pantallas muestran las {count} fotos ya descargadas.",
        "{name} non risponde da {hours} h ({error}). Gli schermi mostrano le {count} foto già scaricate.",
        "{name} reageert al {hours} u niet ({error}). De schermen tonen de {count} foto's die al gedownload zijn.",
        "{name} nie odpowiada od {hours} h ({error}). Ekrany pokazują {count} już pobranych zdjęć.",
        "{name} não responde há {hours} h ({error}). Os ecrãs mostram as {count} fotos já transferidas.",
    ),
    "source_back": (
        "{name} works again: {count} photos.",
        "{name} fungerar igen: {count} bilder.",
        "{name} virker igjen: {count} bilder.",
        "{name} virker igen: {count} billeder.",
        "{name} toimii taas: {count} kuvaa.",
        "{name} funktioniert wieder: {count} Fotos.",
        "{name} fonctionne de nouveau : {count} photos.",
        "{name} vuelve a funcionar: {count} fotos.",
        "{name} funziona di nuovo: {count} foto.",
        "{name} werkt weer: {count} foto's.",
        "{name} znów działa: {count} zdjęć.",
        "{name} voltou a funcionar: {count} fotos.",
    ),
}


def text(hass: HomeAssistant, key: str, **kw) -> str:
    lang = (hass.config.language or "en").lower()
    lang = {"no": "nb", "nn": "nb"}.get(lang.split("-")[0], lang.split("-")[0])
    i = LANGS.index(lang) if lang in LANGS else 0
    return T[key][i].format(**kw)
