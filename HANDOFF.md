# Handoff

State of the project for whoever continues it, a person or a coding agent. Read it before you start and update it in the same commit as your change.

Last update: 2026-12-27, version `2026.12.3.21`.

## In short

`custom_components/ecovacs` is the official Ecovacs integration of Home Assistant 2026.12.3 plus: the current login, room cleaning on the T50 PRO OMNI Gen3 (`npwtuz`), settings only the app had, station errors, Italian error texts and a live view. It keeps the domain `ecovacs`, so it replaces the official one without touching devices and entities.

## Who does what

| Agent | For |
|-------|-----|
| [`robot`](agents/robot.md) | Commands, settings, entities, translations |
| [`live-view`](agents/live-view.md) | Camera, video session, audio, driving |
| [`upstream`](agents/upstream.md) | New Home Assistant versions, login, releases |

Work that touches several areas: start with the agent of the main one and read the rules of the others.

## Where it stopped (2026-12-27)

- The owner's Home Assistant runs `2026.12.3.17` (since about 20:41 on 2026-12-27); he updates and restarts it himself. All its new entities appeared with values that match the robot. Only read: no setting was changed from Home Assistant yet. To check there, since `2026.12.3.15`: the switch "Chiamata vocale" has to be gone and the microphone button of the video still has to start the call. Zone cleaning, last cleaning map and position sensors of `2026.12.3.16` were not tried.
- `2026.12.3.17` added the settings captured from the app (features 9, 10, 12-14, 17, 23-27, 29, 30 of [APP_FEATURES.md](APP_FEATURES.md)). Still to check with the owner: that changing them works and whether a change in the app is pushed. `select.wash_temperature` kept its id but is now the washing method with other options: no automation or script uses it, a card of his dashboard still calls it "Temperatura acqua".
- `2026.12.3.18` fixes an entity that stayed away when the robot pushed only some values before its first answer, and removes the serial number of the station from the diagnostics. Pushed, not installed.
- `2026.12.3.19` (with `2026.12.3.20`, which sends pause and stop with all the fields of the app) adds video quality, video light, recording reminder, `ecovacs.go_to_point` and a patrol button (features 31-33, 35, 36), and follows the robot state "video". Pushed, not installed, nothing tried from Home Assistant. To try with the owner next to the robot: the three selects (also with no video open, and whether the quality changes our live view), then point, patrol, pause, stop, return to base. Start on a paused point or patrol is refused: no resume command is known.
- `2026.12.3.21` adds `ecovacs.set_room_sequence` (feature 6) and refuses go to point and patrol while the robot or station works, also with the state unknown; a running point or patrol is stopped before the next one. During a cleaning this matches the app (seen on the robot: it asks to end the cleaning first); with a paused cleaning or a busy station, mop drying included, it is our choice. The switch extreme passage is the whole feature 10 (off = anti-jam passage). Pushed, not installed, nothing tried from Home Assistant. To try with the owner: save a sequence (it changes a setting), compare in the app, reset with an empty list; whether room and whole home cleanings follow it is not known.
- His dashboard is not in this repo. It now has the drive buttons under the video and explanatory texts above unclear controls. Those texts describe how such robots usually work, they were not checked against the T50, and the pages were not seen rendered.
- The drive buttons are enabled by default only for new installations: Home Assistant keeps the state of entities it already knows. The owner's were enabled by hand.
- Debug logging of `deebot_client` was still **on** on 2026-12-27 at 20:42 (an earlier note said it was off: the warning level seen was the one of the integration `ecovacs`, not of the library). Remind the owner to turn it off. The debug log holds ids of the robot and the account, a hash of the video PIN and temporary AWS credentials: never share or commit it.

## Open points

Parity with the app, feature by feature, with bugs and plan: [APP_FEATURES.md](APP_FEATURES.md).

In the order that makes most sense:

1. **Work mode resets**: the owner sees that after every cleaning the robot goes back to "vacuum and mop", also when it was started from the Ecovacs app, so it is not caused by the integration. No setting to turn it off was found: not in `deebot-client` 18.9.0 (`setWorkMode` only takes `mode`), not in the Ecovacs FAQ, no known report. An Ecovacs FAQ (id 1786, no model named) says attaching the mop pads switches to the default "vacuum and mop"; whether that is the cause here is not verified. Workaround: set the work mode select again after the cleaning. Not known: when exactly the robot resets it.
2. **Scenarios** of the app. First read `getQuickCommand` from a robot with a saved scenario: the fields of an entry are not known. Then a select and a start button.
3. **Zone cleaning**, built in 2026.12.3.16 (`ecovacs.clean_zone`, `freeClean` type 3), not tried: the format comes from another model. Check corner order and coordinates against the map, with the owner next to the robot.
4. **Map of the last cleaning**, built in 2026.12.3.16 as an image from `CleanLogEvent.image_url`, not tried. Not known: whether the T50 returns a URL, on which host (only `ecouser.net` and `ecovacs.com` are accepted, others are logged at debug), and whether the download needs authentication (none is sent).
5. **Current room sensor**: works on the robot (it followed a cleaning of one room and the way back). `deebot-client` PR #2118 would return the outlines, then `rooms.py` can go.
6. Optional: furniture and carpets on the map, a local fallback through Matter. The position sensors are built in 2026.12.3.16, not tried (unit mm assumed).
7. Commands not known yet: pets and stain detection (the robot reports the settings), resuming a paused go to point or patrol.
8. Seen from the app, not used here: `getNextSched` (a list, empty so far: the fields of an entry are not known), `getMapPoint` `{"mid": <map id>}` (saved points; meaning of their `status` not known). To learn a set command: change the setting in the app and search the log for its name. Possible bug, not reproduced: the app sent `setAutoEmpty` `frequency` "manual", unknown to `deebot-client`.
9. The app does not use Kinesis for the video, but its own signalling through MQTT (`iceStart.call`, `iceOffer`, `iceCandidate`, `iceStop.call`), with STUN and TURN servers and a data channel. A possible way if Kinesis fails, or to get TURN.

**Partly tried on the real robot:**
- **Driving** (`drive.py`): forward was tried on the real robot. Outside the station `stop` works, a press moves it about 25 cm. From the station the stop was lost while it was leaving: it went on for another metre and stopped by itself after about 4 s. Since 2026.12.3.14 the stop is repeated until `onWorkState` no longer says `moving`, and `onChargeState` `isCharging` 0 ends the docked state, which `deebot-client` ignores. Seen on the robot: it now stops 53 cm away and shows idle. Not tried: backward and turns.
- **Sensors of the running job**: cleaning and mop wash progress advance on the robot, the drying value was always 0. "Rooms left" was only seen in a cleaning of one room: check it with several.

**Live view** (`live_view_webrtc.py`): the browser connects to the robot itself. The owner tried it on the real robot with 2026.12.3.9, also over 4G: the video works with much less delay than the MJPEG camera it replaced, which is removed since 2026.12.3.10. Open:
- **Sound of the robot is not heard** on the phone, not important to the owner. The other direction works: the microphone button starts the voice call (`setAudioCallState`), the robot confirms it and plays the voice. The speaker icon is shown, so an audio track arrives. Not checked yet, in this order: (1) the phone: muted again after the video restarts, silent mode, sound on the earpiece; (2) Home Assistant opened over plain HTTP in the companion app: the app then sends the microphone in a second WebRTC session, and here a second session replaces the one of the video, so nobody plays the sound. The fix would be to serve two; (3) the robot sends nothing. For (3) set `custom_components.ecovacs.live_view_webrtc` to debug: it logs kind, direction and port 0 of each media of offer and answer. Ask the owner whether he uses the app or a browser, HTTPS or not, and whether the picture freezes while he talks.
- There is no TURN server: a network that does not allow a direct connection gets no video.

Not planned: schedules (Home Assistant automations do it), editing the map and no-go zones (set once in the app).

## Decisions that stand

- Start from the official code and add only what is wanted, one commit per change. No merge with other forks.
- The live view runs exactly while somebody watches: no switch, no button before the video, no time limit.
- Entities appear only for what the robot answers.
- Errors of the robot reach the user, they are not only logged.
- Changing a `unique_id` is not allowed.

## Never without a clear yes from the owner

- Sending a command that moves the robot, starts the station or changes a setting on the real robot. `move` with `stop` looked harmless and made the docked robot leave its station.
- Opening the live view: it is a camera in a home.
- Restarting Home Assistant.

Never at all: typing, asking for or logging passwords, verification codes or the video PIN. The options of the config entry hold the PIN in plain text, so do not dump them.

## Working on it

```bash
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check . && python -m pytest
```

The tests start a real Home Assistant core with a simulated robot (`tests/conftest.py`) and contact nobody. `pytest-homeassistant-custom-component` is not used, it had no release for this version.

## Before you hand over

- [ ] Checks above pass
- [ ] `version` in `manifest.json` raised, if the integration changed
- [ ] `README.md`, this file and the agent of the area updated
- [ ] New sources credited in `NOTICE`
- [ ] No personal data in the diff (the repo is public)
- [ ] The owner knows what to install and what to try
