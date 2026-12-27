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
- **Settings that only the app had**: cleaning speed, mop washing method,
  drying duration, edge mopping, obstacle sensitivity, do not disturb, voice
  assistant and automatic firmware update. Entities only appear for what the
  robot answers.
- **More settings of the app**: cleaning along the floor direction, extreme
  passage (off means the app's anti-jam passage), carpets first, fine carpet
  cleaning, carpet recognition sensitivity, night vision fill light, dust collection power, forced operation without
  water, mop auto-wash frequency, energy saving charging and cleaning solution
  dosing. The commands were
  seen from the app, but none of these entities was tried on a real robot, and
  the meaning of several values is inferred (see
  [APP_FEATURES.md](APP_FEATURES.md)). A change made in the app shows up only
  if the robot reports it on its own, otherwise after a reload or the action
  `homeassistant.update_entity`.
  The former "mop wash temperature" select is the washing method: automations
  that use its old options `cold`, `warm`, `hot` or `max` have to be changed.
- **Current room**: a sensor with the name of the room the robot is in, unknown
  outside of all rooms.
- **Job**: sensors for the progress of the cleaning and of the mop washing and
  for the rooms left, and one for the firmware of the station.
- **Video settings** of the app: video quality (HD, SD), video light and
  recording reminder. Not tried from Home Assistant; the robot was only seen to
  answer the quality while the video of the app was open.
- **Room sequence** (T50 only): the action `ecovacs.set_room_sequence` saves in
  the robot the order of the rooms, like the app. `rooms` is a list of room ids
  (see the `rooms` attribute of the vacuum); left out rooms are not part of the
  sequence and `[]` removes it. Not tried from Home Assistant, the saved
  sequence is not shown, and whether cleanings started here follow it is not
  known.
- **Go to point and patrol** (T50 only): the action `ecovacs.go_to_point` with
  `x` and `y` in map coordinates and a patrol button. **Both move the robot**
  and were not tried from Home Assistant; only points the app itself lists were
  seen to work. Use them first while you stand next to the robot. Meanwhile the
  vacuum shows idle or paused. Pause, stop and return to base apply. A paused
  one cannot be resumed from Home Assistant. Both are refused while the robot
  cleans, returns, is paused or in error, or the station washes, empties or
  dries: stop the cleaning first. A running point or patrol is stopped first.
- **Buttons** to stop washing or drying the mop.
- **Drive**: buttons for short moves, each
  followed by an automatic stop. Only forward was tried on a real robot: about
  25 cm per press, about 50 cm when it leaves the station.
  Use them only while you stand next to the robot, away from stairs. If Home
  Assistant or the network fails after a move, no stop is sent.
- **Distance from station**: a diagnostic sensor, disabled by default.
- **Zone cleaning** (T50 only): the action `ecovacs.clean_zone` cleans
  rectangles `[x1, y1, x2, y2]` in map coordinates. The format comes from
  another model: not tried on a real T50, coordinates not checked against its
  map.
- **Last cleaning map**: an image, which appears once the Ecovacs cloud returns
  a map of a past cleaning. Not tried on a real robot.
- **Robot position**: diagnostic sensors, disabled by default, unit assumed to
  be mm. Not tried on a real robot.
- **Errors of the station**, such as a full dirty water tank, and error
  descriptions in Italian.
- **Live view** (optional): enter the video PIN of the Ecovacs app in the
  options of the integration. The needed library is only installed then. The
  browser connects to the robot itself (WebRTC) and Home Assistant only passes
  the signalling on, so the delay is small. Works on the T50 PRO OMNI Gen3, also
  over a mobile network, without a TURN server.
  The camera of the robot runs only while the video is open. A second browser
  takes the video over from the first.
  Because the video does not pass through Home Assistant, the still picture of
  the camera (also for snapshots) is an empty one: set a dashboard card to the
  "live" camera view to see the video in it.
- **Microphone** of the live view: with its button you talk through the robot,
  like the voice call of the app. The button is only in the more-info dialog of
  the camera and needs HTTPS and the preview feature "Two-way audio" of Home
  Assistant. The sound of the robot is not heard yet.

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
