---
name: robot
description: Expert agent for robot commands, settings and entities of the Open Ecovacs integration. Use when working on room cleaning, new settings, scenarios, zones, station errors, translations, or anything in commands.py, extras.py, errors.py, vacuum.py, entity.py, select.py, switch.py, time.py, button.py, sensor.py or the deebot-client library.
---

# Robot commands, settings and entities

The integration lives in `custom_components/ecovacs/` and is the official Home Assistant one plus changes. Models, events and the cloud connection come from `deebot-client` (pinned in `manifest.json`), not from this repo.

Protocol: JSON commands over the Ecovacs cloud (HTTPS), pushed messages over MQTT. Reference robot: DEEBOT T50 PRO OMNI Gen3, class `npwtuz`, firmware 1.20.0; its profile is `deebot_client/hardware/npwtuz.py`.

---

## Where a change goes

1. **`deebot-client` has a capability for it**: add an entity description to the official platform file (see `voice_assistant` and `auto_update` in `switch.py`).
2. **It has none**: add a `Setting` in `extras.py` and an entity based on `EcovacsExtraEntity`.
3. **It has one that is wrong for this robot**: build the command in `commands.py` and branch on the class (see `needs_free_clean`).

Keep the diff to the official files small: everything there has to be merged again with every Home Assistant release.

## Module map

| File | Role | Origin |
|------|------|--------|
| `commands.py` | `RawCommand` (any name, keeps the answer), `async_execute` (raises on refusal), `free_clean_rooms`, `free_clean_zones`, `stop_station_action` | new |
| `extras.py` | `Setting`, `SETTINGS`, `DeviceExtras`: probe, cache and change the settings `deebot-client` lacks; `station_errors` | new |
| `rooms.py` | Room outlines from `MapInfoEvent` and the room around a position, for the `current_room` sensor | new |
| `drive.py` | `Driver`: short moves, always followed by `stop`, and when they are allowed; the same for point and patrol (`async_start_video_job`) | new |
| `image.py` | Official map plus the map of the last cleaning (`CleanLogEvent.image_url`): HTTPS from Ecovacs hosts only, PNG or JPEG, no credentials sent. Whether the server needs them is **not verified** | changed |
| `errors.py` | `describe_error`: Italian texts for error codes, English from `deebot-client` otherwise | new |
| `time.py` | Do not disturb start and end | new |
| `entity.py` | Official bases plus `EcovacsExtraEntity`, `EcovacsLiveViewEntity`, `async_add_extra_entities` | changed |
| `controller.py` | Login, devices, creates one `DeviceExtras` per vacuum **before** `device.initialize` | changed |
| `vacuum.py`, `select.py`, `switch.py`, `button.py`, `sensor.py` | Official entities plus ours | changed |

---

## Commands

Send with `RawCommand` through `async_execute(device, command)`. It raises a translated `HomeAssistantError`: `command_rejected` when the robot answered with a code, `command_no_answer` when it did not. Never use a bare `device.execute_command` for something the user asked for: `deebot-client` only logs a refusal.

| Purpose | Command | Problems on `npwtuz` |
|---------|---------|-------------------|
| Clean rooms 5 then 6 | `clean_V2 {"act":"start","content":{"type":"freeClean","value":"1,5;1,6"}}` | |
| Clean rooms the official way | `clean_V2` with type `spotArea` | **Refused**: `20011 unknown type` |
| Stop washing / drying the mop | `stationAction {"act":4,"type":4}` / `{"act":4,"type":2}` | |
| Clean a rectangle | `freeClean` with value `3,null,<x1>,<y1>,<x2>,<y2>`, can be joined with rooms by `;` | From a T90S. Action `ecovacs.clean_zone`. **Not verified** on `npwtuz`, nor against the map |
| Start a scenario | `clean_V2 {"act":"start","content":{"type":"qcClean","value":"<id>"}}`, list with `getQuickCommand {"type":"1,2"}` | From a T90S, not implemented. The list is `[{"mid": …, "array": […]}]`; **the fields of a saved scenario are not known**, so read them from a robot that has one first |
| Go to a point | `clean_V2 {"act":"start","content":{"type":"mapPoint","value":"X,Y"},"router":"plan"}` | Seen from the app with a point of `getMapPoint`. Action `ecovacs.go_to_point`, **not tried** |
| Patrol | `clean_V2 {"act":"start","content":{"type":"patrol","value":"","count":"","donotClean":"","total":""},"router":"plan","mode":"","bdTaskID":"<ms + 3 chars>"}` | Button `patrol`, **not tried** |
| Pause / stop of both | The command of patrol with `"act":"pause"` or `"stop"` and `"type":""` | As the app sends it, **not tried**. No resume command known |
| Save the room sequence | `setMapSet_V2 {"mid":"<map id>","subsets":[{"index":N,"type":"ar","act":"mod","mssid":"<room id>"}, …]}`, every room of the map, `index` position from 1, 0 = not in the sequence | As the app sends it (answered `0`). Action `ecovacs.set_room_sequence`, tried: the app shows the order. The robot then pushes `onMapSet_V2` with the new positions, which the attribute `room_sequence` (`vacuum.py`) follows; it is read once per map with `getMapSet_V2`. `getMapSet_V2 {"mid","type":"ar"}` answers `subsets` compressed, 10 strings per room: [0] id, [1] name, [4] position, "0" = none; `deebot-client` reads id and name only. Whether `freeClean` or a whole home cleaning follows the sequence is not known |
| Drive | `move {"act":"forward"\|"backward"\|"SpinLeft"\|"SpinRight"\|"stop"}` | Answers `ok`. **Even `stop` made the docked robot leave its station**. Without a stop a move lasts about 4 s. A stop sent while the robot leaves the station is lost. Buttons in `drive.py` |

`freeClean` has no number of passes. The robot probably uses its own clean count setting (not verified).

Codes: `0` ok, `20003` command not supported, `20011` unknown type, `20012` value out of range (meaning from `deebot-client`).

### State "video"
During go to point and patrol `onWorkState` has `robotState.state` `video` and `videoState.type` `mappointing` or `patrolling`, which `deebot-client` does not handle. `DeviceExtras` reports idle or paused (`video_job`), and idle again when the robot says so afterwards. Other `videoState` types are ignored. While `video_job`: vacuum pause and stop send the commands above, return to base stops first as the app does, start on a paused job is refused, driving is refused unless paused.

Point and patrol are refused (`async_start_video_job` in `drive.py`) when the state is unknown, the robot cleans, returns, is paused or in error, a room or zone cleaning runs or is paused, or the station works. During a point or patrol the new one is allowed, with a stop sent first. In the app (seen on the T50) a patrol during a room cleaning asks to end the cleaning, then sends the stop above and about 0.1 s later the patrol start; the robot went straight to `patrolling`, with no idle message. The app was not seen with a paused cleaning or a busy station: refusing then is our choice.

### Start during a room cleaning
`start` with type `auto` replaces a running room cleaning with one of the whole home, and the robot shows `docked` while it washes the mop for that job. So `DeviceExtras` follows `onWorkState` (`cleanState.type` `freeClean`) and `vacuum.start` then raises `room_cleaning_running`, or sends `resume` if paused. An accepted room command counts for 60 s without a message, and an `idle` in that time is ignored as it may be late. Forgotten on another job, on idle, on stop, on return to base and offline. Verified on `npwtuz`, also that `start` is refused during the mop wash.

When the robot goes back to wash the mop in the middle of a job, `stationState.state` is `goWashing` while `robotState.state` stays `cleaning` (seen on `npwtuz`). `deebot-client` 18.9.0 does not know it and drops the message, so `DeviceExtras` reports `returning`, or paused. It can go once the library maps it.

`onWorkState` is only pushed on a change, so after a restart the state has to be asked for. `getCleanInfo_V2`, which `deebot-client` uses for `npwtuz`, answers `idle` in the middle of a `freeClean` job (seen while `getWorkState` said `cleaning` and `washing`). `with_work_state` in `commands.py` replaces it with `GetWorkState`, whose answer goes through the same path as a pushed `onWorkState`. It can go once the profile in `deebot-client` uses `getWorkState`.

## Settings (`extras.py`)

| Constant | Get / set | Values |
|----------|-----------|--------|
| `CLEANING_SPEED` | `get/setCustomAreaMode` | `sweepMode` 0 standard, 1 deep, 2 quick |
| `WASH_INFO` | `get/setWashInfo` | `mode` washing method 0 eco, 1 standard, 2 deep; `wiseMode` 1 per room, 0 by `interval` 10/15/25 (the T50 reports `wiseMode`; another robot `roomwise`); `dryMop` run without water. Confirmed by the order of the app's requests. Always send `interval` back |
| `DRYING_DURATION` | `get/setDryingDuration` | `duration` 120, 180, 240 minutes |
| `MOP_EXTENSION` | `get/setMopExpandState` | `enable`, `level` 1 standard, 0 extreme |
| `OBSTACLE_SENSITIVITY` | `get/setTrueDetect` | `level` 1 standard, 0 high; keep `enable` |
| `DO_NOT_DISTURB` | `get/setBlock` | `enable`, `start`, `end` as `22:0` |
| `CHARGE_TIME` | `get/setChargeTime` | energy saving charging: `enable`, `start`, `end` (the app sent `22:0` and `22:00`) |
| `FILL_LIGHT` | `get/setFillLight` | `workMode` 0/1 night vision light (inferred), `videoMode` video light 0 off, 1 on, 2 automatic; send the other two fields back |
| `VIDEO_STATS` | `get/setVideoStats` | `definition` 0 HD, 1 SD; also `onLineUsers`. Answer without an open video not verified |
| `VIDEO_REMIND` | `get/setVideoRemind` | recording reminder `state` 1 voice, 2 light, 3 both |
| `AUTO_EMPTY` | `get/setAutoEmpty` | only `intensity` 1 standard, 0 silent, send `enable` and `frequency` back. `frequency` `auto` standard, `smart` high frequency, handled by `deebot-client` |
| `SWITCH_STATES` | `get/setSwitchState` | get `{"funcs": [name]}`, answer and set `{name: 0/1}`: `floorDirectionClean`, `extremePassage`, `carpetCleaningFirst`, `carpetCleaningFine`, `ultrasonicRecognizeLevel`. One setting per name. `extremePassage` is the app's choice between "Passaggio estremo" (1) and "Passaggio anti-inceppamento" (0) |
| `STATION_STATE` | `getStationState` | `content.error` list, read only |
| `WORK_PROGRESS` | `getWorkProgressReport` | `clean`, `wash` in percent, pushed every second while washing. `dry` stays 0 also while drying, so it has no sensor |
| `STATION_INFO` | `getStationInfo` | `wkVer` firmware of the station, `model` |
| `JOB_ROOMS` | `getCleanDataUpdate_V3` | `content`: a room per pass with `id`, `type` 1, `status` 1 waiting, 2 running, 3 done (seen with a job of the whole home). `cleanSet.mode` 1 vacuum, 2 mop; "vacuum, then mop" lists every room twice. A finished job reports the last room done before `content` gets empty, an ended one does not |

The get commands above `DO_NOT_DISTURB` and the last four of the table are answered by the T50. Those of `SWITCH_STATES`, `FILL_LIGHT`, `CHARGE_TIME` and `AUTO_EMPTY` are too: the entities of 2026.12.3.17 show the robot's values. No setting was changed from Home Assistant yet. `getCfState` is answered by the T50 (`enable`, `error`, `state`), as are all five `getSwitchState` names and `getVideoRemind`.

`rooms_unfinished` (`sensor.py`) keeps the work of a job that was not done when it ended, and is restored after a restart of the same day. It starts from zero at midnight, local time; a job that runs over midnight counts for the day it ends. `last_interrupted` changes with every job cut short, also when the rooms stay the same. That mode 0 vacuums and mops at once is inferred.

A cleaning paused for exactly one hour was ended by the robot, without a command (seen once on `npwtuz`, `trigger` 9 in the empty `onCleanDataUpdate_V3`). No setting for it is known.

How it works:
- `async_start` probes every setting in a background task and retries what got no answer. An entity is only added once the robot answered, through `async_when_supported`.
- `DeviceExtras` wraps `device._handle_message` to see pushed messages (`onWashInfo` for `getWashInfo`). This is private API of `deebot-client`: check it with every update of the library.
- Pushes can hold only the changed fields, so `_update` merges.
- `async_set` sends, then reads the value back. The entity shows what the robot reports.
- An entity that sends other fields back names them in `keep`: `_async_set` reads them again first.
- A description with `field` only gets an entity once the robot reports that field. A push may hold only some fields, so only the answer to the get command ends the probing.
- Station code `314` (optional module not installed) is always reported and is ignored.

### Adding a setting
1. `Setting(get, required fields, set)` in `extras.py` and in `SETTINGS`
2. For a choice: an `EcovacsExtraSelectEntityDescription` in `select.py` (`values` maps each option to the fields, `keep` lists the fields to send back unchanged). For on/off: an `EcovacsExtraSwitchEntityDescription` in `switch.py`
3. Icon in `icons.json`, texts in `translations/en.json` and `translations/it.json`
4. The answer in `FakeRobot.settings` (`tests/conftest.py`) and a case in `test_selects`

## Entities

- `position_x`, `position_y` (`sensor.py`, disabled by default) and `last_cleaning_map` are only added once the robot or the cloud sent a value.
- `unique_id` is `<did>_<key>`. Never change an existing key: it would break dashboards and automations.
- Names always come from translations.
- Translation files: 4 spaces, sorted keys, no newline at the end, as in the official build. Other languages fall back to English.

## Rules

- **Never send a command that can move the robot, start the station or change a setting on a real robot without a clear yes from the owner for that command.** No command is harmless by its name, see `move`.
- Reading (`get…`) is fine.
- State what comes from another model as not verified, here and in `README.md`, until it ran on a real robot.
- Take over code only with its credit in `NOTICE`.
