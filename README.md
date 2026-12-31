<div align="center">
  <img src="https://raw.githubusercontent.com/VoidElle/hass-open-ecovacs/main/assets/banner.png" alt="Open Ecovacs for Home Assistant: rooms, live view, patrol and more for the DEEBOT T50 PRO OMNI" width="100%">
  <h1>Open Ecovacs</h1>
  <p><em>Home Assistant Ecovacs integration with extra features for the DEEBOT T50 PRO OMNI Gen3</em></p>
  <a href="https://github.com/VoidElle/hass-open-ecovacs/blob/main/custom_components/ecovacs/manifest.json"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVoidElle%2Fhass-open-ecovacs%2Fmain%2Fcustom_components%2Fecovacs%2Fmanifest.json&query=%24.version&label=version&style=flat-square" alt="version"></a>
  <a href="https://github.com/VoidElle/hass-open-ecovacs/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue?style=flat-square" alt="license"></a>
  <br>
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-Custom-orange?style=flat-square&logo=home-assistant-community-store" alt="HACS"></a>
  <a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-%E2%89%A52026.12-41BDF5?style=flat-square&logo=home-assistant" alt="Home Assistant"></a>
  <a href="https://github.com/VoidElle/hass-open-ecovacs"><img src="https://img.shields.io/badge/IoT%20class-Cloud%20Push-green?style=flat-square" alt="IoT class"></a>
  <a href="https://github.com/VoidElle/hass-open-ecovacs/stargazers"><img src="https://img.shields.io/github/stars/VoidElle/hass-open-ecovacs?style=flat-square" alt="stars"></a>
  <a href="https://github.com/VoidElle/hass-open-ecovacs/commits"><img src="https://img.shields.io/github/last-commit/VoidElle/hass-open-ecovacs?style=flat-square" alt="last commit"></a>
</div>

> **Disclaimer:** this is an unofficial, community-developed project. It is not affiliated with, endorsed by, or supported by ECOVACS. All product names and trademarks are the property of their respective owners. Use at your own risk, especially with commands that move the robot.

The official [Ecovacs integration](https://www.home-assistant.io/integrations/ecovacs)
of Home Assistant 2026.12.3 (upstream), plus our own implementations that bring
it as close as possible to the Ecovacs app for one robot: the **DEEBOT T50 PRO
OMNI Gen3** (class `npwtuz`).

> [!NOTE]
> It has the same domain as the official integration and replaces it: devices,
> entities, dashboards and automations stay as they are. Other robots keep what
> the official integration gives them; the additions were made for the T50 and
> appear on another model only if it answers the same commands.

## Why a fork 🍴

- **Login**: the official integration cannot get the verification code any more
  ([core#194725](https://github.com/home-assistant/core/issues/194725)).
- **Missing features**: much of what the Ecovacs app does with the T50 PRO OMNI
  Gen3 is not in the official integration, such as cleaning single rooms, the
  live view, patrol and many settings.

A custom integration with the same domain can deliver both now, without losing
devices, entities, dashboards or automations.

## Compared with the app 📱

The 39 features of the app, as listed on a T50 PRO OMNI Gen3. Most additions
were built from the commands the app sends to that robot. **Few of them were
tried from Home Assistant yet**, so the table says what is known:

- **Upstream**: comes from the official integration. Not separately tried here,
  unless noted.
- **Added**: built here. The robot reports the value, or accepted the command
  from the app. Changing it from Home Assistant was not tried.
- **Added, tried**: also used from Home Assistant on the real robot.

| # | Feature of the app | In Home Assistant | State |
|---|--------------------|-------------------|-------|
| 1 | Cleaning preference (vacuum, mop, both) | select work mode | Upstream, tried |
| 2 | Suction power | fan speed of the vacuum | Upstream |
| 3 | Water flow | number, 0 to 50 | Upstream; scale not compared with the app |
| 4 | Cleaning speed | select | Added |
| 5 | Number of passes | number | Upstream; effect on room cleaning not known |
| 6 | Room sequence | action `ecovacs.set_room_sequence`, and the attribute `room_sequence` of the vacuum | Saving is added, tried; showing it is added |
| 7 | Resume automatically | switch continuous cleaning | Upstream |
| 8 | Do not disturb | switch and two times | Added |
| 9 | Clean along the floor direction | switch | Added |
| 10 | Low areas: anti-jam or extreme passage | switch extreme passage, off is anti-jam | Added |
| 11 | Carpets: more suction | switch | Upstream |
| 12 | Carpets first | switch | Added |
| 13 | Fine carpet cleaning | switch | Added |
| 14 | Carpet recognition: standard or sensitive | switch sensitivity | Added |
| 15 | AI hosting | none | Not possible: no command to the robot was seen |
| 16 | AIVI 3D obstacle detection | switch, and select sensitivity | Upstream, sensitivity added |
| 17 | Night vision light | switch | Added; meaning of the value inferred |
| 18 | TruEdge edge mopping | select | Added |
| 19 | Child lock | switch | Upstream |
| 20 | Empty the dustbin | button | Upstream |
| 21 | Wash the mop | button, and one to stop | Upstream, stop added |
| 22 | Dry the mop | button, and one to stop | Upstream, stop added |
| 23 | Automatic emptying | switch and select frequency | Upstream |
| 24 | Dust collection power | select | Added |
| 25 | Forced operation without water | switch | Added |
| 26 | Mop washing method | select eco, standard, deep | Added |
| 27 | Mop washing frequency | select per room, 10, 15 or 25 min | Added |
| 28 | Drying duration | select 2, 3 or 4 h | Added |
| 29 | Energy saving charging | switch and two times | Added |
| 30 | Cleaning solution dosing | switch | Added |
| 31 | Video quality | select HD, SD | Added; effect on the video in Home Assistant not known |
| 32 | Video light | select | Added |
| 33 | Recording reminder | select voice, light, both | Added |
| 34 | Photo | dashboard card | Added, tried |
| 35 | Go to a point | action `ecovacs.go_to_point` | Added, tried; moves the robot |
| 36 | Patrol | button | Added, tried; moves the robot, cannot be resumed after a pause |
| 37 | Voice call | microphone button of the live view | Added, tried: you are heard, the robot is not |
| 38 | Move | drive buttons | Added; only forward and stop tried |
| 39 | Return to the station | return to base | Upstream |

Some of these entities are disabled by default. What is left to do is in
[OPEN_POINTS.md](OPEN_POINTS.md).

Not in Home Assistant: scenarios, schedules (use automations), and editing the
map, no-go zones and carpets.

## What else it adds ✨

- **Login** the way the current app does it. The official integration cannot get
  the verification code any more
  ([core#194725](https://github.com/home-assistant/core/issues/194725)).
- **Cleaning single rooms** of the T50, also through `vacuum.clean_area`. While
  such a cleaning runs, start does not replace it with one of the whole home: it
  shows an error, or resumes it if paused (resuming not verified on the robot).
  Cleaning single rooms is tried on the T50.
- **Live view** with little delay: the browser connects to the robot itself
  (WebRTC). Works on the T50, also over a mobile network.
- **Returning to wash the mop**: the vacuum shows returning, not cleaning, while
  it goes back to its station in the middle of a cleaning.
- **Rooms unfinished**: a sensor with the rooms the cleanings of today ended
  without finishing, such as after a pause that lasted too long. Its attributes
  `vacuum` and `mop` hold the room ids, `last_interrupted` the time the last
  cleaning was cut short. A later cleaning that does the work clears them, and so
  does midnight.
- **Sensors**: current room, progress of cleaning and mop washing, rooms left,
  station firmware, distance from the station, robot position.
- **Errors**: those of the station, such as a full dirty water tank, and
  descriptions in Italian. A command refused by the robot is shown as an error,
  except by entities of the official integration, which only log it.
- **Zone cleaning** and the **map of the last cleaning**: built, not tried on a
  T50.

Entities for the added settings appear only if the robot answers them. A change
made in the app shows up when the robot reports it, otherwise after a reload or
the action `homeassistant.update_entity`.

## Installation 📦

> [!WARNING]
> Back up Home Assistant first.

### Via HACS (Recommended) ⭐

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=VoidElle&repository=hass-open-ecovacs&category=integration)

Or add `https://github.com/VoidElle/hass-open-ecovacs` in HACS as a custom
repository of type *Integration*, then download it. Restart Home Assistant.

### Manual Installation 🔧

Copy `custom_components/ecovacs` to the `custom_components` folder of your
configuration. Restart Home Assistant.

To go back to the official integration, delete the folder and restart.

The select "mop wash temperature" of versions before 2026.12.3.17 is now the
washing method: automations with its old options `cold`, `warm`, `hot` or `max`
have to be changed.

## Use 🚀

### Commands that move the robot 🕹️

> [!CAUTION]
> Try drive, patrol and go to a point first **while you stand next to the robot,
> away from stairs**. If Home Assistant or the network fails after a drive move,
> no stop is sent.

- **Drive**: each press is a short move with an automatic stop, about 25 cm
  forward, about 50 cm when it leaves the station.
- **Go to a point**: `x` and `y` in map coordinates. Only points saved by the app
  were seen to work.
- **Patrol and go to a point** are refused while the robot cleans, returns, is
  paused or in error, and while the station washes, empties or dries (drying
  takes hours). Stop a cleaning first; the app asks for the same. Meanwhile the
  vacuum shows idle or paused. Stop and return to base work after a pause too.

```yaml
action: ecovacs.go_to_point
target:
  entity_id: vacuum.robot
data:
  x: -1500
  y: 200
```

### Room sequence and zones 🧹

`rooms` holds room ids, listed in the `rooms` attribute of the vacuum. Rooms left
out are not part of the sequence, `[]` removes it. Whether cleanings started from
Home Assistant follow it is not known.

```yaml
action: ecovacs.set_room_sequence
target:
  entity_id: vacuum.robot
data:
  rooms: [5, 6, 2]
```

`ecovacs.clean_zone` cleans rectangles `[x1, y1, x2, y2]` in map coordinates. Its
format comes from another model.

### Live view, microphone and photo 📹

Enter the video PIN of the app in the options of the integration. The needed
library is only installed then. The camera of the robot runs only while the video
is open, and a second browser takes the video over from the first. There is no
TURN server: a network that allows no direct connection gets no video.

The video does not pass through Home Assistant, so the still picture of the
camera, also for snapshots, is an empty one. Set a dashboard card to the "live"
camera view.

- **Microphone**: only in the more-info dialog of the camera. It needs HTTPS, also
  in the companion app, and the preview feature "Two-way audio" of Home Assistant.
- **Photo**: a card that saves the current frame as a JPEG. It needs the playing
  video on the same dashboard view. Reload the page once after the update.

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: camera.robot_live_view
    camera_view: live
  - type: custom:ecovacs-photo-card
    entity: camera.robot_live_view
```

## Development 🛠️

The branch `upstream` holds unmodified copies of the official integration, `main`
is that plus our changes. For a new Home Assistant version, import it there and
merge it into `main` (see [agents/upstream.md](agents/upstream.md)).

    pip install -r requirements_test.txt
    python -m pytest

The tests use a simulated robot. The folder `agents` holds instructions for coding
agents.

## Credits 🙏

- [Home Assistant `ecovacs` integration](https://github.com/home-assistant/core/tree/2026.12.3/homeassistant/components/ecovacs)
  (Apache-2.0): the base of this integration.
- [deebot-client](https://github.com/DeebotUniverse/client.py): the library that
  talks to the robot.
- [ha-ecovacs-mower](https://github.com/nord-/ha-ecovacs-mower) (GPL-3.0) and
  [its fork by Dogfight84](https://github.com/Dogfight84/ha-ecovacs-mower): the
  new login.
- [ha-ecovacs-t90s](https://github.com/basschoren/ha-ecovacs-t90s) (Apache-2.0):
  commands, extras and live view.
- [ECOVACS Live View](https://github.com/imcdo17-cyber/home-assistant-ecovacs-live)
  (MIT): live view.

## Licence 📄

GPL-3.0-or-later. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
