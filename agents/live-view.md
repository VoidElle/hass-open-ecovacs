---
name: live-view
description: Expert agent for the live view (robot camera) of the Ecovacs (Open) integration. Use when working on camera.py, live_view.py, live_view_client.py, live_view_runtime.py, the video PIN, AWS Kinesis or WebRTC, sessions, two-way audio or driving the robot from the video.
---

# Live view

Optional: without a PIN in the options there is no camera entity and `websockets` is not installed. The video is confirmed on a DEEBOT T50 PRO OMNI Gen3, also over a mobile network without TURN; the microphone too, the sound of the robot is not. Read [HANDOFF.md](../HANDOFF.md) first for the current state.

---

## Flow

```
browser -- websocket API --> camera.py -- LiveViewRuntime -- LiveViewWebRTCSession -- AWS Kinesis (wss) --> robot
   |                                              (signalling only)                                           |
   `------------------------------ WebRTC video and audio, not through Home Assistant -----------------------'
```

1. `controller.async_setup_live_view` installs `LIVE_VIEW_REQUIREMENTS` and imports `live_view_runtime`. A failure is logged and only the camera is missing.
2. The frontend sends its offer to `EcovacsWebRTCCamera`, which calls `runtime.async_open_webrtc`. A session before it, of another browser, is closed: one per robot.
3. Session: `async_start_watch` (PIN as `md5("eco_" + pin)`, returns temporary Kinesis credentials) -> `async_send_app_ping` (wakes the camera) -> signalling websocket -> the offer of the browser, unchanged.
4. Answer and candidates of the robot go to the browser, candidates that arrive early are held back until the answer. No answer within `ANSWER_TIMEOUT` (30 s) or `GO_AWAY` ends the session with an error. A closed signalling websocket after the answer does not.
5. While it is open: the ping every `KEEP_ALIVE_SECONDS` (35). The frontend unsubscribing (`close_webrtc_session`) stops it at once. There is no retry: the user opens the video again.

## Module map

| File | Role |
|------|------|
| `camera.py` | Camera entity, passes offer, candidates and close to the runtime, serves the photo card |
| `photo_card.js` | Dashboard card that saves a frame of the video in the browser |
| `live_view_runtime.py` | One per config entry: robot records, the open session of each robot, diagnostics |
| `live_view_webrtc.py` | One browser session: watch start, pings and signalling |
| `live_view.py` | Protocol: signed requests of the app and of Kinesis, message helpers |
| `live_view_client.py` | Device list of the app, needed for fields `deebot-client` lacks |

`live_view.py` was taken over from ECOVACS Live View (MIT). Keep how it builds its requests: it imitates the Android app and the robot is strict about it. Put behaviour in the runtime or the session.

Before 2026.12.3.10 a second way existed: Home Assistant was the WebRTC peer (`aiortc`) and served MJPEG. It was removed because of its delay; the git history has it, with the offer of the Android app, should the robot ever refuse the offer of a browser.

## Rules

- **Only viewers start the camera.** No start on setup, on a still image (`async_camera_image`) or from a timer. The owner asked for no switch and no time limit.
- The offer of the browser is passed on as it is: its codec numbers have to stay its own.
- Never import `live_view*.py` at the top of a module that is always loaded, and never add `LIVE_VIEW_REQUIREMENTS` to `manifest.json`: a failed installation would take the robot down.
- Never log or return the PIN, credentials, signed URLs, SDP or candidates. `websockets` logs them at debug level, hence its own logger; errors are logged by type only. The PIN is redacted in `diagnostics.py`, but the **options of the config entry hold it in plain text**: do not read them with a tool.
- Opening the stream turns on a camera in somebody's home: ask before testing on a real robot.

## Not done

### Sound and microphone
Facts from the source of the frontend: dashboard cards always play muted; sound and the microphone button exist only in the more-info dialog; the button also needs the camera capability `two_way_audio` (declared), the preview feature "Two-way audio" and HTTPS. 
The app only has sound after "Voice call" is pressed. It then sends `setAudioCallState {"state": 1, "clientId": "<session id>"}` to the robot, and `{"state": 0}` to end it (seen in the debug log of `deebot_client`, which also receives the commands of the app). `LiveViewWebRTCSession._call` does the same with the Kinesis client ID after the answer, but only when the browser sends its microphone (`audio sendrecv`): the owner does not want the microphone of the robot on just for watching, and the frontend does not tell when the viewer unmutes. There was a switch for it in 2026.12.3.13 and .14, removed as the microphone button does the same. Confirmed on the robot: the voice of the user is heard there.

To see what the robot agrees to, enable debug logging of `custom_components.ecovacs.live_view_webrtc`: offer and answer are summed up per media (kind, direction, port 0).

**Companion app without HTTPS** (source of frontend 20261125.7 and of the apps, 2026-12-27): when `window.isSecureContext` is false and the app says `hasCameraMicrophoneStream`, the frontend keeps the video and asks the app to send the microphone in a second WebRTC session of the same camera, audio `sendonly`, without video. Such an offer is refused (`is_microphone_only`): served, it closed the session of the video, and no voice call started. Talking there would need two viewers on the robot, not known to work. Over HTTPS the player of the frontend closes its session and opens a new one with audio `sendrecv`, which is the path confirmed on the robot, so this second session is not why the owner does not hear the robot.

### Photo
The still picture is an idle one and Home Assistant never gets a frame, so `photo_card.js` (`custom:ecovacs-photo-card`, option `entity`) draws the `<video>` of the `ha-web-rtc-player` of that camera on a canvas and downloads it as JPEG. It depends on that element name, its `entityid` property and open shadow roots: check them after a frontend update. The more-info dialog covers the dashboard, so the video has to be a card with the live view on the same dashboard view.

`camera.py` adds the file with `add_extra_js_url`, once per run; a page already open needs a reload. Saving is a `blob:` link with `download` and **no `target`**: WebKit downloads a blob link only with a target frame, else the iOS app (its web view does not decide navigation actions) would open a window. The Android app fetches the blob after the click (hence the late revoke) and names the file itself. `navigator.share` needs HTTPS, not used. Read in the source, not tried in a browser or an app.

### Driving
The buttons are in `drive.py`, see `robot`. Without a `stop` a `move` lasts about 4 s, and a `stop` sent while the robot leaves its station is lost. Test only with the owner next to the robot, away from stairs.
