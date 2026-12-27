# Ecovacs (Open)

The official [Ecovacs integration](https://www.home-assistant.io/integrations/ecovacs)
of Home Assistant 2026.12.3, plus what a DEEBOT T50 PRO OMNI Gen3 needs. It
replaces the official integration: it has the same domain, so devices,
entities, dashboards and automations stay as they are.

## What it adds

- **Login** the way the current Ecovacs app does it. The official integration
  cannot get the verification code any more
  ([core#194725](https://github.com/home-assistant/core/issues/194725)).
- **Cleaning single rooms** with the T50 PRO OMNI Gen3 (class `npwtuz`), also
  through the `vacuum.clean_area` action. A command the robot refuses is shown
  as an error.
  While such a cleaning runs, start does not replace it with one of the whole
  home: it shows an error, or resumes it if paused (not yet verified on a
  real robot).
- **Settings that only the app had**: cleaning speed, mop wash temperature,
  drying duration, edge mopping, obstacle sensitivity, do not disturb, voice
  assistant and automatic firmware update. Entities only appear for what the
  robot answers.
- **Current room**: a sensor with the name of the room the robot is in, unknown
  outside of all rooms (not yet verified on a real robot).
- **Buttons** to stop washing or drying the mop.
- **Drive** (experimental, disabled by default): buttons for short moves, each
  followed by an automatic stop. Not tried on a real robot yet: enable them only
  while you stand next to the robot, away from stairs. If Home Assistant or the
  network fails after a move, no stop is sent.
- **Distance from station**: a diagnostic sensor, disabled by default.
- **Errors of the station**, such as a full dirty water tank, and error
  descriptions in Italian.
- **Live view with audio** (experimental, disabled by default): a second camera
  where the browser connects to the robot itself, for less delay, sound and the
  microphone. Needs the video PIN below. Not tried on a real robot yet. The
  microphone also needs HTTPS and the preview feature "Two-way audio" of Home
  Assistant. It does not run together with the normal live view.
- **Live view** (optional): enter the video PIN of the Ecovacs app in the
  options of the integration. The needed libraries are only installed then.
  It runs while the video is open: it starts with the first viewer, connects
  again when it is interrupted, and stops when the last viewer leaves.

## Installation

Back up Home Assistant first. Add this repository as a custom repository of
type *Integration* in HACS, or copy `custom_components/ecovacs` to
the `custom_components` folder of your configuration. Restart Home Assistant.

To go back to the official integration, delete the folder and restart.

## Updating to a new Home Assistant version

The branch `upstream` holds unmodified copies of the official integration.
Import the new version there and merge it into `main`.

## Tests

    pip install -r requirements_test.txt
    python -m pytest

## Development

[HANDOFF.md](HANDOFF.md) has the current state and the open points. The folder
`agents` holds instructions for coding agents.

## Licence and credits

GPL-3.0-or-later. Based on work of the Home Assistant authors (Apache-2.0),
[ha-ecovacs-mower](https://github.com/nord-/ha-ecovacs-mower) (GPL-3.0),
[ha-ecovacs-t90s](https://github.com/basschoren/ha-ecovacs-t90s) (Apache-2.0)
and [ECOVACS Live View](https://github.com/imcdo17-cyber/home-assistant-ecovacs-live)
(MIT). See [NOTICE](NOTICE). Not affiliated with Ecovacs.
