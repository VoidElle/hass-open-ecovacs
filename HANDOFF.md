# Handoff

State of the project for whoever continues it, a person or a coding agent. Read it before you start and update it in the same commit as your change.

Last update: 2026-12-27, version `2026.12.3.15`.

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

- `2026.12.3.15` is pushed. When this was written the owner's Home Assistant did not run it yet: he updates and restarts it himself. After that the switch "Chiamata vocale" has to be gone and the microphone button of the video still has to start the call.
- His dashboard is not in this repo. It now has the drive buttons under the video and explanatory texts above unclear controls. Those texts describe how such robots usually work, they were not checked against the T50, and the pages were not seen rendered.
- The drive buttons are enabled by default only for new installations: Home Assistant keeps the state of entities it already knows. The owner's were enabled by hand.
- Debug logging of `deebot_client` was on in his Home Assistant. That log holds ids of the robot and the account, a hash of the video PIN and temporary AWS credentials: never share or commit it, and remind him to turn it off.

## Open points

In the order that makes most sense:

1. **State after a restart**: `getCleanInfo_V2` of the T50 answers `idle` during a room cleaning, so after a restart of Home Assistant the robot showed idle and `start` could begin a whole-home cleaning. `getWorkState` replaces it since 2026.12.3.8. Seen on the robot: both answers, and `start` refused during the mop wash of a room cleaning. After a restart in the middle of a room cleaning, with this version, the robot shows cleaning and `start` is refused. Not proven: that this was the cause of the whole-home cleaning the owner first reported.
2. **Work mode resets**: the owner sees that after every cleaning the robot goes back to "vacuum and mop", also when it was started from the Ecovacs app, so it is not caused by the integration. No setting to turn it off was found: not in `deebot-client` 18.9.0 (`setWorkMode` only takes `mode`), not in the Ecovacs FAQ, no known report. An Ecovacs FAQ (id 1786, no model named) says attaching the mop pads switches to the default "vacuum and mop"; whether that is the cause here is not verified. Workaround: set the work mode select again after the cleaning. Not known: when exactly the robot resets it.
3. **Scenarios** of the app. First read `getQuickCommand` from a robot with a saved scenario: the fields of an entry are not known. Then a select and a start button.
4. **Zone cleaning**: an action with rectangles, `freeClean` type 3. The coordinates have to be checked against the map first.
5. **Map of the last cleaning** as an image: `deebot-client` has it in `CleanLogEvent` (`image_url`).
6. Optional: read the key of the Ecovacs app in `login2.py` from `deebot_client.authentication` instead of holding a copy. It is public, not a leak.
7. **Current room sensor**: works on the robot (it followed a cleaning of one room and the way back). `deebot-client` PR #2118 would return the outlines, then `rooms.py` can go.
8. Optional: robot position as sensors, furniture and carpets on the map, a local fallback through Matter.
9. Commands not known yet, although the robot reports the settings: pets, carpets first, stain detection.
10. Seen from the app in the debug log of `deebot_client` (2026-12-27), not used here. Answers of the T50, set commands not seen: `getFillLight` `{"level":1,"videoMode":2,"workMode":1}` (light of the camera), `getVideoRemind` `{"state":3,"supports":"1,2,3"}` (probably the announcement when the video opens), `getChargeTime` `{"enable":0,"start":"22:0","end":"8:0"}` (off-peak charging), `getNextSched` (a list, empty so far: the fields of an entry are not known). To learn a set command: change the setting in the app and search the log for its name.
11. The app does not use Kinesis for the video, but its own signalling through MQTT (`iceStart.call`, `iceOffer`, `iceCandidate`, `iceStop.call`), with STUN and TURN servers and a data channel. A possible way if Kinesis fails, or to get TURN.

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
