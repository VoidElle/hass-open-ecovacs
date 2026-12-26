---
name: live-view
description: Expert agent for the live view (robot camera) of the Ecovacs (Open) integration. Use when working on camera.py, live_view.py, live_view_client.py, live_view_runtime.py, the video PIN, AWS Kinesis or WebRTC, reconnects, viewers, two-way audio or driving the robot from the video.
---

# Live view

Optional: without a PIN in the options there is no camera entity and no video library is installed. Confirmed on a DEEBOT T50 PRO OMNI Gen3. Read [HANDOFF.md](../HANDOFF.md) first for the current state.

---

## Flow

```
browser -- MJPEG --> camera.py -- LiveViewRuntime -- LiveViewManager -- EcovacsLiveViewSession
                                                                          |  signalling: AWS Kinesis (wss)
                                                                          `- video: WebRTC (H.264), robot <-> Home Assistant
```

1. `controller.async_setup_live_view` installs `LIVE_VIEW_REQUIREMENTS` and imports `live_view_runtime`. A failure is logged and only the camera is missing.
2. `camera.handle_async_mjpeg_stream` counts viewers: the first one calls `runtime.start`, the last one leaving stops it after `_LAST_VIEWER_GRACE_SECONDS` (10).
3. `runtime._async_run` starts the session, waits until it ends, starts it again. `_RETRY_DELAYS` (5, 30, 60, 300 s) apply to failures in a row, then it gives up until the video is opened again, so that a wrong PIN is not sent forever.
4. `LiveViewManager.start`: `async_start_watch` (PIN as `md5("eco_" + pin)`, returns temporary Kinesis credentials) -> `async_send_app_ping` (wakes the camera) -> session -> first picture within 30 s.
5. While it runs: the ping every `KEEP_ALIVE_SECONDS` (35); no new picture for `STALL_SECONDS` (20) counts as ended.

## Module map

| File | Role |
|------|------|
| `camera.py` | Camera entity, viewers, MJPEG stream |
| `live_view_runtime.py` | One per config entry: robot records, keeps the wanted sessions running |
| `live_view.py` | Protocol: signed requests, Kinesis signalling, SDP rewriting, `LiveViewManager` |
| `live_view_client.py` | Device list of the app, needed for fields `deebot-client` lacks |

`live_view.py` was taken over from ECOVACS Live View (MIT). Keep the protocol part (offer rewriting, Opus and candidate handling) as it is: it imitates the Android app and the robot is strict about it. Put behaviour in the runtime or the manager.

## Rules

- **Only viewers start the camera.** No start on setup, on a still image (`async_camera_image`) or from a timer. The owner asked for no switch and no time limit.
- A viewer that stops reading must be dropped (`_WRITE_TIMEOUT_SECONDS`), otherwise the camera of a sleeping phone would stay on.
- Never import `live_view*.py` or `aiortc` at the top of a module that is always loaded, and never add `LIVE_VIEW_REQUIREMENTS` to `manifest.json`: `google-crc32c` has no wheel for Home Assistant on a Raspberry Pi, and a failed installation would take the robot down.
- Never log or return the PIN, credentials, signed URLs or SDP. The PIN is redacted in `diagnostics.py`, but the **options of the config entry hold it in plain text**: do not read them with a tool.
- Opening the stream turns on a camera in somebody's home: ask before testing on a real robot.

## Not done

### Two-way audio
Do not transcode in Home Assistant. Let the browser connect to the robot directly and only pass the signalling on:
- Implement `async_handle_async_webrtc_offer`, `async_on_webrtc_candidate`, `close_webrtc_session` and `_async_get_webrtc_client_configuration` (STUN/TURN servers from `_ice_servers`) in the camera. The Nest integration is the model.
- The frontend already offers `sendrecv` audio and has a microphone button.
- Open questions: whether the robot accepts the offer of a browser (until now only the rewritten one of the Android app is proven), and the browser only allows the microphone over HTTPS.
- Keep the MJPEG way as a fallback.

### Driving
`move` is accepted by the T50, but nobody knows yet whether one command is a step or lasts until `stop`, nor whether `stop` stops it. It made the robot leave its station. Test only with the owner next to the robot, away from stairs.
