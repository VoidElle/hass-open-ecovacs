# Handoff

State of the project for whoever continues it, a person or a coding agent. Read it before you start and update it in the same commit as your change.

Last update: 2026-12-27, version `2026.12.3.22`.

## In short

`custom_components/ecovacs` is the official Ecovacs integration of Home Assistant 2026.12.3 plus: the current login, room cleaning on the T50 PRO OMNI Gen3 (`npwtuz`), settings only the app had, station errors, Italian error texts and a live view. The goal is to match the Ecovacs app on that robot. It keeps the domain `ecovacs`, so it replaces the official one without touching devices and entities.

| File | Content |
|------|---------|
| [README.md](README.md) | For users: comparison with the app, installation, use |
| [APP_FEATURES.md](APP_FEATURES.md) | The 39 features of the app, status, captured commands |
| [OPEN_POINTS.md](OPEN_POINTS.md) | What is left to try, find out and build, known defects |

## Who does what

| Agent | For |
|-------|-----|
| [`robot`](agents/robot.md) | Commands, settings, entities, translations |
| [`live-view`](agents/live-view.md) | Camera, video session, audio, driving |
| [`upstream`](agents/upstream.md) | New Home Assistant versions, login, releases |

Work that touches several areas: start with the agent of the main one and read the rules of the others.

## Where it stopped (2026-12-27)

- **Installed**: the owner's Home Assistant ran `2026.12.3.17` (read at 20:42). The owner updates and restarts it. All 14 new entities of that version appeared, with values that match the robot. They were only read: no setting was changed from Home Assistant yet.
- **Pushed, not installed, not tried**:

| Version | Change |
|---------|--------|
| `2026.12.3.18` | An entity stayed away when the robot pushed only some values before its first answer. No serial number of the station in the diagnostics |
| `2026.12.3.19`, `.20` | Video quality, video light, recording reminder, go to a point, patrol, robot state "video" (31-33, 35, 36) |
| `2026.12.3.21` | Room sequence (6). Point and patrol refused while the robot or the station works |
| `2026.12.3.22` | Photo card (34). The microphone session of the companion app without HTTPS no longer ends the video |

- **Next**: the owner installs `2026.12.3.22`, then [OPEN_POINTS.md](OPEN_POINTS.md), section 1.
- **Debug logging of `deebot_client` was still on** at 20:52, although the integration `ecovacs` shows the level warning: that is not the level of the library. Remind the owner to turn it off. The log holds ids of the robot and the account, a hash of the video PIN and temporary AWS credentials: never share or commit it.
- The dashboard of the owner is not in this repo. It has the drive buttons under the video and explanatory texts above unclear controls, which were not checked against the T50. The card of `select.wash_temperature` was renamed to "Metodo di lavaggio" on 2026-12-27. The new entities, the patrol button and the photo card are not on it.

## Known from the real robot

- **Room cleaning**, the **current room** sensor and the progress of cleaning and mop washing work. The drying progress was always 0.
- **Driving**: a press moves it about 25 cm forward. A stop sent while it leaves the station is lost, so it is repeated until `onWorkState` no longer says `moving`; it then stops after about 53 cm. `onChargeState` `isCharging` 0 ends the docked state, which `deebot-client` ignores.
- **Live view**: works, also over 4G. The microphone works, the sound of the robot is not heard.
- **Patrol during a cleaning**: the app asks to end the cleaning, then sends stop and right after it the start.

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
