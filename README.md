# Limusic für Home Assistant

Eine Home-Assistant-Integration (HACS), die deiner Limusic-Gruppe (Device-Link) als weiteres Gerät beitritt. Du siehst, was gerade läuft, und kannst die Wiedergabe steuern.

*English: a custom integration that joins your Limusic device-link group as one more device, shows what plays and controls it.*

## Was du bekommst

| Entität | Zweck |
| --- | --- |
| `media_player.limusic` | Titel, Interpret, Cover, Dauer, Position, Play/Pause, Weiter/Zurück, Seek, Lautstärke, Shuffle, Repeat. Als „Quelle" wählst du das Gerät, auf dem die Musik laufen soll. |
| `select.limusic_playback_device` | Dasselbe Gerät-Umschalten als eigene Auswahl (nimmt die Wiedergabe auf das gewählte Gerät mit). |
| `sensor.limusic_active_device` | Welches Gerät gerade spielt (oder zuletzt gespielt hat). |

Der Media Player zeigt die kommenden Titel im Attribut `upcoming`.

Home Assistant spielt selbst **keine** Musik. Die Steuerbefehle gehen immer an das Gerät, das gerade spielt. Spielt keines, steht der Player auf „Leerlauf" und Befehle bleiben wirkungslos (der Relay antwortet `no_player`, sichtbar im Attribut `last_error`).

## Installation über HACS

1. HACS → ⋮ → **Benutzerdefinierte Repositories** → URL `https://github.com/CallMeYuuuu/limusic-haos-integration`, Kategorie **Integration**.
2. **Limusic** installieren und Home Assistant neu starten.

Ohne HACS: den Ordner `custom_components/limusic` nach `config/custom_components/limusic` kopieren.

## Einrichtung

1. In Home Assistant: **Einstellungen → Geräte & Dienste → Integration hinzufügen → Limusic**.
2. Öffne Limusic auf einem Gerät, das schon in der Gruppe ist: **Settings › Devices › Link another device**. Es zeigt einen Code, der etwa zwei Minuten gilt.
3. Gib den Code in Home Assistant ein.
   - Nutzt die Gruppe einen eigenen Server, gib `CODE@host` ein oder trage den Server im zweiten Feld ein, zum Beispiel `sync.example.com` oder `ws://10.0.20.102:8080`.
   - Ein Host ohne Schema wird zu `wss://host/ws`, wie in den Apps.
4. Home Assistant erscheint danach in der Geräteliste von Limusic als „Home Assistant". Dort kannst du es wie jedes andere Gerät trennen.

Wird die Gruppe getrennt, fragt Home Assistant nach einem neuen Code (Reparatur-Hinweis).

## Grenzen

- Die Gruppe fasst höchstens 8 Geräte, Home Assistant zählt mit.
- Das Protokoll kennt keinen Albumnamen.
- Lokale Dateien eines Geräts erscheinen mit Titel und Interpret, aber ohne Cover.
- Suchen, Durchsuchen und Titel an die Gruppe schicken (`play_media`) gibt es noch nicht.
- Die Lautstärke wird nach dem Setzen aus Home Assistant angezeigt. Ändert jemand sie am Gerät selbst, kommt das nur an, wenn das Gerät sie an die Gruppe meldet.

## Entwicklung

```
pip install aiohttp pytest pytest-asyncio ruff
pytest
```

Die Tests laufen gegen einen Fake-Relay und brauchen kein Home Assistant. Das Protokoll steht in `crates/listen-protocol` des Limusic-Repos.

## Lizenz

GPL-3.0, siehe [LICENSE](LICENSE). Änderungen und darauf aufbauende Versionen müssen ebenfalls unter der GPL-3.0 offen bleiben.
