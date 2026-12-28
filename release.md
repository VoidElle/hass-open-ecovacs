# hass-open-ecovacs 1.0.0

First release. The official Ecovacs integration of Home Assistant 2026.12.3,
plus additions for the **DEEBOT T50 PRO OMNI Gen3** (class `npwtuz`).

## Highlights ✨

- **Login** works again, done the way the current app does it
  ([core#194725](https://github.com/home-assistant/core/issues/194725)).
- **Room cleaning**, also through `vacuum.clean_area`, and the room sequence.
- **Live view** (WebRTC) with microphone, drive buttons and a photo card.
- **Go to a point** and **patrol**.
- **Settings of the app**: mop washing and drying, carpets, do not disturb,
  energy saving charging, video and more.
- **Sensors** for current room, progress and robot position, plus station errors
  and Italian error descriptions.

## Before you install ⚠️

- Back up Home Assistant. This integration replaces the official one.
- Requires Home Assistant 2026.12 or later.
- Try drive, patrol and go to a point while you stand next to the robot, away
  from stairs. If Home Assistant or the network fails after a drive move, no stop
  is sent.

## Install 📦

Add `https://github.com/VoidElle/hass-open-ecovacs` in HACS as a custom
repository of type *Integration*, download it and restart Home Assistant.

## Known limits 🚧

- Few of the added features were tried from Home Assistant on the real robot.
- Zone cleaning and the map of the last cleaning were not tried on a T50.
- Live view has no TURN server: a network that allows no direct connection gets
  no video. You are heard through the microphone, the robot is not.
- Scenarios, schedules and map editing are not included.

The full comparison with the app is in the [README](https://github.com/VoidElle/hass-open-ecovacs#readme).

## Upgrading from a development version

The select "mop wash temperature" of versions before 2026.12.3.17 is now the
washing method: change automations that use `cold`, `warm`, `hot` or `max`.
