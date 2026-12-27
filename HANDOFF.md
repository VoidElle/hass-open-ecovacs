# Handoff

State of the project for whoever continues it, a person or a coding agent. Read it before you start and update it in the same commit as your change.

Last update: 2026-12-27, version `2026.12.3.12`.

## In short

`custom_components/ecovacs` is the official Ecovacs integration of Home Assistant 2026.12.3 plus: the current login, room cleaning on the T50 PRO OMNI Gen3 (`npwtuz`), settings only the app had, station errors, Italian error texts and a live view. It keeps the domain `ecovacs`, so it replaces the official one without touching devices and entities.

## Who does what

| Agent | For |
|-------|-----|
| [`robot`](agents/robot.md) | Commands, settings, entities, translations |
| [`live-view`](agents/live-view.md) | Camera, video session, audio, driving |
| [`upstream`](agents/upstream.md) | New Home Assistant versions, login, releases |

Work that touches several areas: start with the agent of the main one and read the rules of the others.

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
10. Seen from the app in the debug log of `deebot_client` (2026-12-27), not used here. Answers of the T50, set commands not seen: `getWorkProgressReport` `{"clean":21,"dry":0,"wash":0}` (also pushed as `onWorkProgressReport`: progress sensors), `getFillLight` `{"level":1,"videoMode":2,"workMode":1}` (light of the camera), `getVideoRemind` `{"state":3,"supports":"1,2,3"}` (probably the announcement when the video opens), `getChargeTime` `{"enable":0,"start":"22:0","end":"8:0"}` (off-peak charging), `getNextSched`, `getStationInfo` (model and firmware of the station), `getCleanDataUpdate_V3` (rooms of the running job with their status). To learn a set command: change the setting in the app and search the log for its name.
11. The app does not use Kinesis for the video, but its own signalling through MQTT (`iceStart.call`, `iceOffer`, `iceCandidate`, `iceStop.call`), with STUN and TURN servers and a data channel. A possible way if Kinesis fails, or to get TURN.

**Written, only tested with a simulated robot. The entities are disabled by default until they worked on the real one:**
- **Driving** (`drive.py`): find out whether a move is a step or lasts until `stop`, whether `stop` stops it, and what state the robot reports after it left the station. `deebot-client` turns idle into docked if the last state was docked, so the turns, backward and stop may stay refused outside the station. The planned fix is to use the distance from the station (sensor `station_distance`, unit not verified).

**Live view** (`live_view_webrtc.py`): the browser connects to the robot itself. The owner tried it on the real robot with 2026.12.3.9, also over 4G: the video works with much less delay than the MJPEG camera it replaced, which is removed since 2026.12.3.10. Open:
- **Sound and microphone**: since 2026.12.3.11 the "voice call" of the app is started, since 2026.12.3.12 only when the viewer turns the microphone on. Not tried on the robot yet. Before that there was no sound. Sound and the microphone button exist only in the more-info dialog (dashboard cards are always muted), the button also needs HTTPS and the preview feature "Two-way audio". If it still fails there, enable debug logging: `live_view_webrtc` logs the kind, direction and port 0 of each media of offer and answer, which shows what the robot agrees to send and receive.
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
