# Benchmarks

How fast can an iPixel Color panel actually be driven over Bluetooth LE?

Measured on 5 and 6 December 2026 with a 96 × 16 panel (type 1, device type `0x84`) and
a Raspberry Pi 4 Model B running Debian 12, BlueZ 5.66 and bleak 3.1.0. Most numbers come
from `ipixel-bridge bench`; the rest from one-off probes written while working out the
protocol, and from looking at the panel. Run the bench yourself with the service stopped:

```bash
ipixel-bridge bench --address AA:BB:CC:DD:EE:FF
```

## The link

| | |
|---|---|
| Scan, connect, discover services and get the first reply | 0.5–1.2 s |
| ATT MTU | 517, so up to 514 bytes per write (the bridge uses 512, the largest attribute value) |
| Connection interval | 15 ms (the panel asks for 7.5–15 ms) |
| A command and its acknowledgement (`set_brightness`) | median 30 ms, 30–48 ms over 20 tries |

BlueZ 5.66 tells bleak the MTU when it exports the characteristic, which can be before the MTU
exchange has finished; bleak then reports 20-byte writes for the whole connection. Uploads at
20 bytes a write are about 25 times slower, so the bridge reads the MTU straight from BlueZ
over D-Bus when it connects.

## Whole frames

Each frame is a PNG upload, sent as soon as the previous one is acknowledged:

| Frame | Size | Frames a second |
|---|---|---|
| One moving bar | 114 bytes | 5.55 |
| Random colours everywhere | 2.8 KB | 4.15 |
| Busier still (probe) | 4.7 KB | 3.6 |

Sending without waiting for the acknowledgement does not help: frames less than about 160 ms
apart are answered with status 0 (busy) and dropped. The limit is the panel decoding and
showing each picture, not Bluetooth, which at 512 bytes per 15 ms interval could carry far
more. So about five frames a second is the ceiling for anything streamed.

## set_pixel

`set_pixel` is the only command the panel does not acknowledge, and it drops writes that
arrive too close together without saying so. These numbers come from drawing a 96-pixel line
at each pace in fun mode, then looking at the panel:

| How each write was sent | Pixels a second | The line on the panel |
|---|---|---|
| Write with response, one at a time | 33 | complete |
| Without response, 30 ms apart | 31 | complete |
| Without response, 20 ms apart | 46 | complete |
| Without response, 10 ms apart | 84 | gaps |
| Without response, 5 ms apart | 148 | gaps |
| Without response, 2 ms apart | 278 | gaps |
| Without response, back to back | about 860 | a few pixels out of each line |

An acknowledged command sent straight after each line was answered within 23–34 ms, so the
panel is not queueing the extra writes; it throws them away. This fits it taking one write
per connection interval (15 ms here). ipixel-bridge sends each `set_pixel` as a write with
response, which paces itself whatever the connection interval: about 33 pixels a second, or
47 s for the whole screen. So `/api/pixels` uses `set_pixel` for up to eight changes (a status
dot, a progress bar creeping along) and sends anything bigger as one picture, in about 0.2 s.

Two more things worth knowing. The panel only draws `set_pixel` in its "fun mode", and turning
fun mode on blanks the screen. Putting several commands in one write does not work either: the
panel only acts on the first.

## GIFs and text

| | |
|---|---|
| 18 KB, 64-frame GIF | 0.63 s to upload (28 KiB/s, mostly per-window latency) |
| Larger GIFs | about 36 KB/s |
| Largest tried | 157 KB, 800 frames: accepted and played |
| Playback speed | as encoded: the `stopwatch` effect (100 frames of 100 ms) loops in 10 s by a phone stopwatch |
| Native text (pypixelcolor's encoder), about 1.1 KB | acknowledged after 173 ms |

## What this means

Smooth animation is entirely realistic, as long as the panel plays it: render a seamless loop,
upload it once as a GIF (a second or two at most) and the panel plays it at full speed with no
further Bluetooth traffic. That is how every effect in ipixel-bridge works. Streaming frames is
fine for things that change a few times a second at most, such as a clock with seconds, a
dashboard or an ambient effect from LedFx. Native text is the quickest thing to send.
