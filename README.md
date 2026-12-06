# ipixel-bridge

Keep an **iPixel Color** Bluetooth LED panel connected and drive it over HTTP: text, images,
GIFs, a gallery of animated effects (plenty of them festive), a Christmas countdown, a
playlist that runs by itself, WLED-style JSON and realtime UDP input.

The panels are cheap, bright and flexible, but they only speak Bluetooth LE, and only to one
device at a time. The command line tools connect, send and disconnect, which takes a few
seconds every time. ipixel-bridge holds the connection open on a small Linux box (a Raspberry
Pi is plenty), reconnects by itself when the panel drops or is switched off and on again, and
puts a simple HTTP API and a web page in front of it.

- **Effects** are rendered on the bridge as seamless GIF loops, uploaded once and then played
  by the panel itself, so they are smooth however busy Bluetooth is.
- **Text** uses the panel's own renderer, so it scrolls smoothly and takes a fraction of a
  second to send.
- **Live frames** (from the API or from WLED-compatible senders) are streamed as fast as the
  panel accepts them, which is about five a second.
- **The rotation** cycles through effects, the countdown, the clock, text and your own
  pictures, with date windows (12-01 to 12-26, say), time windows and quiet hours.

It was written for and tested on a 96 × 16 panel (type 1, advertising as `LED_BLE_xxxxxxxx`).
Everything is sized from what the panel reports, so other sizes should work too. If you try
another size or type, please [open an issue](https://github.com/hmerrett/ipixel-bridge/issues)
with what `ipixel-bridge scan` and `GET /api/status` report, whether it worked or not.

## What the hardware can do

Measured on a 96 × 16 panel from a Raspberry Pi with BlueZ 5.66. The full numbers and how
they were taken are in [docs/benchmarks.md](docs/benchmarks.md).

| | |
|---|---|
| Connecting | about 0.5 s, then 514-byte writes at a 15 ms connection interval |
| A command and its acknowledgement | 25–30 ms |
| Whole frames as PNG | about 5–6 a second at best; the panel needs roughly 160 ms per frame |
| `set_pixel` | about 33 pixels a second; sent any faster, the panel silently drops them |
| GIF playback | as encoded: a loop of 100 frames at 100 ms takes 10 s |
| GIF upload | about 36 KB/s; an 800-frame, 157 KB GIF was accepted |
| Native text | about 1 KB, acknowledged within 0.2 s |

So proper animation is realistic, but as GIF loops the panel plays itself rather than as a
stream of frames. Streaming works for slow-changing things (a dashboard, an ambient effect
from LedFx) at five frames a second.

## Installing

You need Linux with BlueZ and systemd, and Python 3.10 or later with the `venv` module.
Nothing is installed system-wide: the Python packages go into a virtual environment inside the
project folder.

1. Close the phone app completely (the panel only accepts one connection).
2. Clone this repository onto the machine and run the installer as root:

   ```bash
   git clone https://github.com/hmerrett/ipixel-bridge.git
   cd ipixel-bridge
   sudo ./deploy/install.sh
   ```

   It creates `.venv`, installs the package into it, writes `config.toml` from
   `config.example.toml` and links `ipixel-bridge.service` into systemd.
3. Find your panel's address and put it in `config.toml` under `[panel]`:

   ```bash
   .venv/bin/ipixel-bridge scan
   ```

4. `sudo systemctl restart ipixel-bridge`, then open `http://<machine>:9616/`.

Logs go to the journal: `journalctl -u ipixel-bridge -f`. To update, `git pull` and run the
installer again; it keeps your `config.toml`.

To run it by hand instead: `.venv/bin/ipixel-bridge serve --config config.toml`, or
`--address AA:BB:CC:DD:EE:FF` with no config at all.

### Docker

A `Dockerfile` and `docker-compose.example.yml` are included. The container needs the host's
D-Bus socket to reach BlueZ and host networking for the UDP ports:

```bash
docker compose -f docker-compose.example.yml up -d --build
```

Bluetooth from inside a container depends on the host (AppArmor in particular). The container
route has not been tested against a panel yet; systemd is the tested one.

### Trying it without a panel

`ipixel-bridge serve --demo` uses a simulated panel, which is handy for working on the web page
or trying the API.

## The web page

Everything the API does, from a phone or a laptop: what the panel is showing (with a live
preview), power and brightness, text and notifications, the countdown, the effect gallery with
every setting, image and GIF uploads, the clock, the rotation editor and the link statistics.

## The API

Requests can send JSON, a form or query parameters. Every response is JSON:
`{"ok": true, "result": ...}` or `{"ok": false, "error": "..."}`. `GET /api` lists every route.

If `http.token` is set, anything that changes the panel needs `Authorization: Bearer <token>`
(or `?token=`). Reading the status and previews stays open.

Anything shown by hand pauses the rotation for `general.manual_hold` seconds (five minutes by
default). Add `"hold": 60` to choose, `0` to pause until resumed or `-1` to stop the rotation.

| Method and path | What it does |
|---|---|
| `GET /api/status` | Link, panel, what is showing, rotation and countdown |
| `GET /api/preview` | What the panel is showing, as a PNG or GIF |
| `POST /api/text` | `text`, `colour`, `background`, `animation` (`scroll_left`, `scroll_right`, `static`, `blink`, `fade`, `snowflake`), `speed` (1–100), `rainbow` (0–9). Add `effect` to draw the text over an effect instead |
| `POST /api/notify` | Show text (or `effect` with `params`) for `duration` seconds, then carry on as before |
| `POST /api/image` | An image or GIF as the body or a `file` form field. `fit` (`contain`, `cover`, `stretch`), `background`, `save=1` and `name` to keep it in the media folder |
| `GET /api/effects` | Every effect with its parameters |
| `POST /api/effects/{name}` | Show an effect; parameters go in `params` or at the top level |
| `GET /api/effects/{name}/preview.gif` | Render without showing it; `scale` 1–8 and any parameters |
| `POST /api/countdown` | `style` (`card` or `phrase`) plus the countdown parameters |
| `POST /api/clock` | The panel's own clock: `style` 0–8, `show_date`, `format_24` |
| `POST /api/brightness` | `level` 0–100 |
| `POST /api/power` | `on` true or false; leave it out to toggle. The rotation waits while the panel is off |
| `POST /api/orientation` | `value` 0–3 |
| `POST /api/pixels` | `pixels`: `[[x, y, "#rrggbb"], ...]`, optional `clear`. Draws on top of the last call. Up to 8 changes go as the panel's own `set_pixel` (about 30 ms each); more go as one picture (about 0.2 s). The reply's `sent_as` says which |
| `POST /api/frame` | Live mode: `width × height × 3` bytes of raw RGB, or any image. The newest frame wins |
| `POST /api/live/stop` | Leave live mode |
| `GET`/`PUT /api/rotation` | Read or replace the rotation (`{"items": [...]}`) |
| `POST /api/rotation/{action}` | `start`, `stop`, `pause` (optional `seconds`), `resume`, `next`, `reset` |
| `GET /api/media`, `POST /api/media/{name}/show`, `DELETE /api/media/{name}` | Saved pictures |
| `POST /api/reconnect` | Skip the reconnect back-off |
| `POST /api/raw` | Advanced: one complete message as `hex`; returns the panel's reply |

Some examples:

```bash
curl -X POST http://pi:9616/api/text -d text="Dinner's ready" -d colour=ffd040
curl -X POST http://pi:9616/api/notify -H 'Content-Type: application/json' \
     -d '{"text": "Someone at the door", "duration": 20}'
curl -X POST http://pi:9616/api/effects/fairy_lights -H 'Content-Type: application/json' \
     -d '{"params": {"mode": "chase", "text": "Merry Christmas"}}'
curl -X POST 'http://pi:9616/api/image?fit=cover&save=1' --data-binary @family.gif
curl -X POST http://pi:9616/api/countdown -d style=card -d unit=sleeps
```

### Home Assistant

```yaml
rest_command:
  led_panel_notify:
    url: http://pi:9616/api/notify
    method: post
    content_type: application/json
    payload: '{"text": "{{ message }}", "duration": {{ duration | default(15) }}}'
```

## Effects

Every effect takes `speed` as well. Colours can be `#rrggbb`, `rrggbb`, `#rgb` or a name
(`red`, `gold`, `ice`...); lists of colours are comma-separated. Anything with `text` draws it
over the effect with an outline so it stays readable.

| Effect | What it is | Parameters |
|---|---|---|
| `snowfall` | Snow drifting down in layers, settling on the ground, with optional text over it. | `flakes`, `wind`, `colour`, `background`, `ground`, `text`, `text_colour` |
| `fairy_lights` | Strings of coloured bulbs that twinkle, chase or alternate. | `mode`, `colours`, `strands`, `spacing`, `background`, `text`, `text_colour` |
| `christmas_trees` | A row of trees with twinkling baubles, glinting stars and falling snow. | `trees`, `colours`, `snow`, `background` |
| `candy_cane` | Scrolling diagonal candy stripes, with optional text. | `colours`, `stripe`, `text`, `text_colour` |
| `fireplace` | A crackling log fire to warm the room. | `logs`, `height` |
| `sleigh` | Father Christmas and his reindeer crossing a starry sky above snowy rooftops. | `reindeer`, `direction`, `stars` |
| `merry_christmas` | Festive text with a glittering fill and snow. Scrolls if it will not fit. | `text`, `style`, `colours`, `snow`, `layout` |
| `baubles` | Shiny baubles swinging gently on their threads. | `count`, `colours`, `background` |
| `starry_night` | Twinkling stars, a shooting star and a cosy cottage in the snow. | `stars`, `cottage` |
| `robin` | A robin hopping about under a sprig of holly while the snow falls. | `snow` |
| `rainbow` | A rainbow sweeping across the panel. | `width`, `angle`, `text`, `text_colour` |
| `plasma` | Smoothly swirling colour. | `palette`, `colours`, `text`, `text_colour` |
| `twinkle` | Pixels fading in and out at random, like stars or fairy lights. | `palette`, `colours`, `density`, `background`, `text`, `text_colour` |
| `matrix` | Green code raining down the panel. | `colour`, `density` |
| `scanner` | A glowing bar sweeping back and forth. | `colour`, `size`, `text`, `text_colour` |
| `colour_wipe` | Colours wiping across one after another. | `palette`, `colours`, `text`, `text_colour` |
| `marquee` | Chasing bulbs round the edge, like a theatre sign, with your text inside. | `palette`, `colours`, `text`, `text_colour` |
| `confetti` | Bursts of colourful confetti. | `palette`, `colours`, `density`, `text`, `text_colour` |
| `fireworks` | Rockets bursting into colour. Good for New Year's Eve. | `palette`, `colours`, `rockets`, `text`, `text_colour` |
| `aurora` | Northern lights rippling across the sky. | `colours`, `text`, `text_colour` |
| `breathe` | The whole panel slowly fading in and out. | `colour`, `text`, `text_colour` |
| `meteor` | Meteors with glowing tails streaking across. | `colour`, `count` |
| `countdown` | A twinkling tree, the number of sleeps left and "until Christmas". After Christmas it counts down to New Year. | `target`, `unit`, `icon`, `number_colour`, `text_colour`, `accent_colour`, `snow`, `date` |
| `countdown_phrase` | One of the cheeky countdown phrases, scrolling past with the number filled in. | `target`, `phrase`, `colour`, `snow`, `step`, `date` |
| `testcard` | Red down the left and green down the right (each two pixels wide), blue along the top and a yellow pixel top left, for checking orientation and colour order. | – |
| `stopwatch` | Counts tenths of a second, for checking GIF timing against a real stopwatch. | `seconds`, `step` |

`ipixel-bridge effects` lists the parameters with their defaults, and
`ipixel-bridge render snowfall -p wind=1 --scale 8` writes a GIF without a panel.

### The countdown

`countdown` shows a tree (or, with `icon=advent`, a different festive picture for every day of
Advent), the number in big digits and "sleeps until Christmas". It says "1 sleep", "Merry
Christmas!" on the day, counts down to New Year from Boxing Day and says "Happy New Year!" on
1 January. `unit` can be `sleeps`, `days` or `nights`, and `date=2026-12-24` previews any day.
`countdown_phrase` scrolls one of a list of cheeky phrases ("Expect turkey-related flatulence
in 20 days.") or your own `phrase` with `{N}` in it.

## The rotation

With no items configured, the rotation is a festive one: the countdown, snow, the scrolling
phrases, the clock, trees, fairy lights, the Advent countdown, the sleigh, the robin, the fire
and the starry night, with "Merry Christmas" from 15 December and fireworks over New Year. The
Christmas items only run from 1 to 26 December; the countdown and clock run all year.

Each item has a `type` (`effect`, `text`, `clock`, `file`, or the shorthand `countdown`), a
`duration` in seconds and, optionally:

- `params`: the effect's parameters
- `between`: `["12-01", "12-26"]`, inclusive, and it may wrap round New Year
- `hours`: `["16:00", "23:00"]`, which may wrap round midnight
- `full_loop`: stretch the duration to whole loops of the animation
- `vary`: a different random seed every time (a different phrase, different snow)
- `enabled`: false to keep an item but skip it
- `title`: what to call it

Edit it in the web page, with `PUT /api/rotation` or under `[rotation]` in `config.toml`.
Changes made through the API are kept in the state file and win over the config;
`POST /api/rotation/reset` goes back to the config (or the built-in rotation).

Quiet hours (`[night]`) switch the panel off or dim it overnight. While the panel is switched off,
by quiet hours or by hand, the rotation waits and sends nothing.

## WLED compatibility

Enough of WLED's JSON API for scripts and apps that switch it on and off, set the brightness,
send text or pick an effect:

- `GET /json`, `/json/state`, `/json/info`, `/json/effects`, `/json/palettes`
- `POST /json/state` with `on` (true, false or `"t"` to toggle), `bri` (0–255), `seg.n` (text,
  in the colour from `seg.col`), `seg.fx` (an effect, by its position in `/json/effects`),
  `seg.i` (individual LEDs, as WLED does it) and `v` to get the state back

With `[realtime] enabled = true`, the panel also accepts pixels over UDP, so xLights, LedFx,
Hyperion and the like should be able to drive it as a 96 × 16 matrix (a test sender at ten
frames a second got 5.7 a second onto the panel; the newest frame always wins):

- DDP on port 4048
- WLED's realtime protocols on port 21324: WARLS, DRGB, DRGBW and DNRGB

Pixels go row by row from the top left (`serpentine = true` if your sender zigzags). Realtime
input pauses the rotation and gives the panel back when the packets stop.

## How it works

The panel's protocol, as worked out by [pypixelcolor](https://github.com/lucagoc/pypixelcolor),
is simple. Every message starts with its length (two bytes, little-endian) and a two-byte
command, goes to characteristic `FA02` in one write and is answered on `FA03` with
`05 00 <command> <status>` (0 busy, 1 next window please, 3 done). Pictures and GIFs go in
12 KiB windows, each with the total size and a CRC-32. `set_pixel` is the only command that is
not acknowledged, and the panel silently drops `set_pixel` writes that arrive too close
together, so the bridge sends each one as a write with response, which paces them.
ipixel-bridge uses pypixelcolor's tables for the device types and its text encoder; the rest is
its own, built on [bleak](https://github.com/hbldh/bleak) and [aiohttp](https://docs.aiohttp.org/).

The bridge keeps one connection open. When it drops, the bridge reconnects with a back-off
and puts the brightness, power and current picture back. The panel stops advertising while
anything is connected to it, so if BlueZ on the same machine is still holding a connection
that a stopped program left behind (after a crash or `kill -9`), the bridge disconnects it
rather than waiting for an advertisement that never comes.

GIFs are encoded with one shared palette, no dithering and no per-frame colour tables, which
keeps them small: the effects come out between 1 and 85 KB. Effects are rendered with Pillow;
a Raspberry Pi 4 renders and encodes all 26 in under 9 seconds, the slowest in about a second,
so they are rendered when needed and kept in a small cache in memory.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ipixel-bridge serve --demo
.venv/bin/python tools/preview.py snowfall sleigh --gifs   # contact sheet and GIFs in ./previews
```

`ipixel-bridge bench --address AA:BB:CC:DD:EE:FF` measures a panel (stop the service first).

## Credits

- [pypixelcolor](https://github.com/lucagoc/pypixelcolor) (MIT), whose protocol work and
  text encoder this builds on
- [Reverse engineering a cheap LED matrix](https://yewolf.fr/blog/reverse-engineering-a-cheap-led-matrix),
  the write-up that started it
- [GNU Unifont](https://unifoundry.com/unifont/) for the larger text, by way of pypixelcolor

## Licence

MIT. See [LICENSE](LICENSE).
