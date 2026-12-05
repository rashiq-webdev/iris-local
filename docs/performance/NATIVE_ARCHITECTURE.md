# Native architecture (the video worker is built; everything else is design)

Python stays the authority for permissions, sessions, intelligence and orchestration. Rust workers are supervised child
processes, the same pattern as `jarvis_core/video_worker.py`: one worker per viewer session, started and stopped by
Python, speaking length-prefixed messages on stdin and stdout. The existing Python worker stays as the fallback, and the
existing frame protocol is reused so Android decoding is unchanged. High-bandwidth media does not cross more than one
process boundary.

## The video worker as built (`native/crates/jarvis-video`, `jarvis-video worker`)

    jarvis-video worker <monitor> <profile> [--identify-output] [--parent-pid N]

The parent is `jarvis_core/video_stream.VideoSession`, which starts it when the setting below selects it
(`--parent-pid` is the server's own process id, `--identify-output` is passed exactly when the Python worker would get
it). The worker is a drop-in replacement for the Python worker's **protocol**, nothing more.

**Requests** (stdin, one JSON object per line, at most 4096 bytes): `{"op":"next","key":bool}` (a missing `key` is
false), `{"op":"profile","name":p}`, `{"op":"stop"}`. Anything else (malformed JSON, nested values, an unknown op, a
non-boolean `key`, an unknown profile, an over-long line, invalid UTF-8) is answered with
`{"type":"error","message":"bad request: ..."}` and the worker exits with code 2. Unknown extra fields with scalar values
are tolerated (a newer parent).

**Replies** (stdout, one per `next`): 4-byte big-endian header length, JSON header with `size`, payload; written and
flushed as one unit.

- `{"type":"frame","key","codec" (keyframes),"w","h","encoder":"mf-intel-qsv" (or mf-nvidia, mf-amd, mf-hardware),
  "capture":"dxgi","capture_target" (only with --identify-output),"ms","timing_ms":{capture,convert_scale,change_check,
  encode}}` plus an Annex B access unit. Keyframes carry SPS and PPS and the `avc1.PPCCLL` codec string made by the same
  rule as `video_stream.codec_string` (checked against the Python function in the tests). `key` is the truth about the
  bitstream (an IDR); a requested keyframe that the encoder did not produce is an error, as is an IDR without SPS/PPS.
- `{"type":"idle","timing_ms":{...}}`: the desktop did not change and nothing is owed. Nothing is encoded for an
  unchanged desktop: the signal is Desktop Duplication's own (`LastPresentTime == 0` means only the pointer moved; such a
  frame now still counts when the pointer would be drawn differently, see Mouse pointer), no CPU comparison of pixels. An idle reply waits up to one frame interval, so a parent that re-asks at once does not spin.
- `{"type":"idle","reopen":true}`: capture was lost (see below); the next frame is a keyframe.
- `{"type":"error","message"}`: the worker will exit.

**Pacing and flow.** One frame in flight: the worker answers a request when asked and the parent acknowledges (it asks
again). Frames are spaced at the profile's rate by waiting before acquiring (the period is max(interval, work)); the
1 ms Windows timer is requested because the default 15.6 ms tick caps 60 fps. **Profiles** are the table of
`video_stream.PROFILES` (checked equal by a Python test through `jarvis-video profiles`); sizes are
`video_stream.scaled_size` exactly (checked on a grid through `jarvis-video sizes`). The `profile` op takes effect at
the next `next`: a new GPU scaler and a new encoder session, and that frame is a keyframe at the new size. Scaling is
done by the D3D11 video processor on the GPU; the compressed bitstream is the only thing that reaches the CPU.

**Forced keyframes on a still desktop.** The picture that was last encoded is kept as a GPU-side copy (one
`CopyResource`, never read back). `key:true` or a profile change with no new desktop frame converts that copy again and
encodes it as a keyframe. A new capture's first picture is taken even if the desktop did not present.

**Keyframe owed on every open.** Every newly opened capture (first open, or a reopen after a loss) sets the
keyframe flag, as the Python worker does, so the first frame after it is a keyframe whatever the parent asked.

**Lazy open.** The capture opens on the first `next`, like the Python worker, so malformed-input and exit behaviour need
no display.

**Mouse pointer (`overlay.rs`, `pointer.rs`).** Desktop Duplication frames exclude the pointer, so the worker draws it
on the GPU. Each acquired frame's pointer position, visibility and (when reported) shape (`GetFramePointerShape`) are read
before the frame is released. A shape becomes two tiny immutable BGRA textures (pure conversion in `pointer.rs`, unit
tested): a colour layer drawn with alpha blending and, only for shapes that invert the screen, an invert layer drawn with
the blend `c*(1-dst) + (1-c)*dst` per channel. The worker copies the desktop texture into its own kept copy (it already did
for forced keyframes), draws the pointer onto that copy with a 4-vertex shader pass (HLSL compiled once per capture with the
system d3dcompiler; scissored to the output, so a partly or fully off-output pointer is clipped), and converts that copy.
So the pointer is drawn at desktop size before scaling (like ddagrab `draw_mouse`), nothing is read back, and the kept
copy used for a forced keyframe on a still desktop contains the pointer as last drawn. Position is the image's top-left
(Windows has already subtracted the hot-spot). A pointer-only frame produces an encoded frame only if the drawn state
(position, shape, shown/hidden, on/off output) differs from the last drawn one, and the normal schedule keeps that to the
profile's rate; a still pointer on a still desktop stays idle; moving while hidden or off the output is not a change.
If the shader cannot be built the worker streams without a pointer (stderr note). Shape buffers over 1 MiB or edges over
512 px are refused (no pointer until the shape changes). MONOCHROME and COLOR are exact. MASKED_COLOR: pixels with mask
0 are drawn as the colour; XOR pixels invert the channels whose value is 128 or more and leave the others (exact for
0x00/0xFF channels, approximate otherwise); this was not verified against a real masked-colour cursor. Not verified:
other cursor shapes (hand, resize, busy), several monitors, DPI scaling other than 100 percent, a live
`Visible=false`, a pointer sitting on another monitor.

### Engine selection (Python, `jarvis_core/video_stream.py`)

Setting `video_engine` (`jarvis_core/state.py` DEFAULTS), and the owner acceptance flag `video_engine_native_accepted`
(default false):

| `video_engine` | exe present and capability check passed | what runs |
|---|---|---|
| `python` (default) | any | Python worker, as before |
| `rust` | yes | native worker |
| `rust` | no | Python worker; the reason ("not installed", "failed its capability check") is written to `video-worker.log` |
| `auto` | yes and `video_engine_native_accepted` is true | native worker |
| `auto` | otherwise | Python worker (reason logged) |

`native_worker_path()` looks for `<app>/bin/jarvis-video.exe` (installed layout) then
`<project>/native/target/release/jarvis-video.exe` (development). The one-time capability check (per exe, per process)
runs `jarvis-video profiles` and requires the table to equal `PROFILES`. A session built with `synthetic=True` or extra
worker arguments (tests) is always Python and does not read settings. `session.backend` is `"python"` or `"rust"`, and
the server reports it as one field `backend` in the periodic `stats` message and in the `screen_video_end` audit line.

### Fallback rules

If the native worker returns an `error` reply, dies, or cannot start **before it has delivered any frame** (idle replies
do not count as a frame), `VideoSession.next` kills it and starts the Python worker once per session, with the same
monitor, the viewer's current profile and the **same `--identify-output` flag**, and asks it for a keyframe. The viewer
slot is kept. The audit gets `video_engine / native_fallback` with `kind` (`error`, `exit` or `start`), a short
`reason`, the monitor index and the identify flag; no screen content. After a frame has been delivered an error is not
hidden: it reaches the server exactly as a Python worker error does (the viewer moves to tiles). The capability check only compares the profile table; it does not test duplication or the encoder (the first-frame
fallback covers that). The Python worker is the
existing code and enforces the same identity rules, so a fallback never weakens a check.

### Packaging, the owner's switch, and what was proven on this PC (2026-12-05)

**Packaging.** `scripts/build-release.ps1` builds `jarvis-video` with the same path remapping as the desktop app and sets
`JARVIS_STAGE_NATIVE=1`; `scripts/stage_payload.py` then ships `bin/jarvis-video.exe` plus `bin/jarvis-video.exe.sha256`.
Without that variable nothing is staged (a development build carries the builder's folder names). `native_capable` refuses
an installed exe whose SHA-256 does not match the sidecar, before it runs anything; a development exe has no sidecar.

**The switch.** `GET/POST /api/v1/settings/video-engine` (permission `settings.video_engine`: this PC only, not in safe
mode, confirmed for anything but `python`). Choosing `auto` records the owner's acceptance (`video_engine_native_accepted`).
Settings > General has a "Screen video engine" card that shows which worker a new stream really uses and why.

**Identity (`scripts/native_identity_check.py`).** The server asks for an identified capture target only for the
extended (virtual) monitor. On this PC `\.\DISPLAY1` has two display paths (the panel and a second target), so the rule
"exactly one matching path" cannot give an identity: the Python worker returns no capture target for it either, and the server
would refuse an extended display on it for either engine. The Rust worker applies the same rule but treats it as fatal, which
is stricter. Measured here: Rust, plain mode: keyframe 133,976 bytes then delta frames, `dxgi`, `mf-intel-qsv`, 1920x1080, no
fallback. Identity success for the native worker is therefore NOT proven on this PC; it needs a display where the monitor has
one path (an active extended display) and is an owner test.

**Still open:** Android decode of the native stream (needs the phone), masked-colour cursors, several monitors, DPI scaling.

Requirements for every future worker: versioned messages, payload limits, bounded queues, timeouts and cancellation,
exit when the parent process or the authorised session goes away, exact monitor identity checks, no capture of secure
desktops, and no change to Privacy Mode, lock handling or emergency stop. The video worker implements these; the audio,
input, file and monitoring workers do not exist.
