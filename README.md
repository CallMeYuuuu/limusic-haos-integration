<p align="center"><img src="https://raw.githubusercontent.com/CallMeYuuuu/limusic-haos-integration/main/custom_components/limusic/brand/icon.png" alt="Limusic" width="128"></p>

# Limusic for Home Assistant

> **Unofficial.** This is a community project. It is not made, endorsed or supported by the Limusic developers. "Limusic" is the name of their app; its name and icon are used here only to say what this integration works with.

A Home Assistant custom integration (installable with HACS) that joins your Limusic device-link group as one more device. You see what is playing and can control playback from Home Assistant.

## What you get

| Entity | Purpose |
| --- | --- |
| `media_player.limusic` | Title, artist, cover, duration, position, play/pause, next/previous, seek, volume, shuffle, repeat. As the "source" you pick the device the music should play on. |
| `select.limusic_playback_device` | The same device switch as a separate select (moves the playback to the chosen device). |
| `sensor.limusic_active_device` | Which device is playing, or played last. |

The media player lists the upcoming tracks in the `upcoming` attribute.

Home Assistant does **not** play any music itself. Controls always go to the device that is currently playing. If none is playing, the player shows "idle" and commands have no effect (the relay answers `no_player`, visible in the `last_error` attribute).

## Installation with HACS

1. HACS → ⋮ → **Custom repositories** → URL `https://github.com/CallMeYuuuu/limusic-haos-integration`, category **Integration**.
2. Install **Limusic** and restart Home Assistant.

Without HACS: copy the folder `custom_components/limusic` to `config/custom_components/limusic`.

## Setup

1. In Home Assistant: **Settings → Devices & services → Add integration → Limusic**.
2. Open Limusic on a device that is already in the group: **Settings › Devices › Link another device**. It shows a code that is valid for about two minutes.
3. Enter the code in Home Assistant.
   - If the group uses a server of its own, enter `CODE@host`, or put the server in the second field, for example `sync.example.com` or `ws://10.0.20.102:8080`.
   - A host without a scheme becomes `wss://host/ws`, as in the apps.
4. Home Assistant then shows up in Limusic's device list as "Home Assistant". You can unlink it there like any other device.

If the group is unlinked, Home Assistant asks for a new code (repair notice).

## Limits

- A group holds at most 8 devices, and Home Assistant counts as one.
- The protocol has no album name.
- Local files of a device appear with title and artist but without a cover.
- Search, browsing and sending tracks to the group (`play_media`) are not available yet.
- After you set the volume from Home Assistant, that value is shown. A change made on the device itself only arrives if that device reports it to the group.

## Development

```
pip install aiohttp pytest pytest-asyncio ruff
pytest
```

The tests run against a fake relay and do not need Home Assistant. The protocol is defined in `crates/listen-protocol` of the Limusic repository.

## License

GPL-3.0, see [LICENSE](LICENSE). Changes and works based on this code must stay open under the GPL-3.0 as well.
