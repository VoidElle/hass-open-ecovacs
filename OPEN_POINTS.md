# Open points

What is left, as of 2026-12-31, version `1.2.1`. Remove a point when it is
done and record the result in the [README](README.md). Numbers in brackets are
the features of its table.

Anything that moves the robot, starts the station, opens the video or changes a
setting needs the owner's yes, and the owner next to the robot if it moves.

## 1. To try on the robot

Built and tested only with a simulated robot.

| What | How to check |
|------|--------------|
| Settings (4, 8-10, 12-14, 16-18, 24-30) | Change each from Home Assistant, compare in the app, set it back. Also the other way: does a change in the app show up by itself? |
| Video settings (31-33) | Do the three selects appear without an open video? Does the quality change the video in Home Assistant, which uses another connection than the app? |
| Patrol (36) | Start, pause, stop, return to base. State during it: idle or paused, then docked |
| Go to a point (35) | First a point the app has saved, then another one: only saved ones were seen to be accepted |
| Room sequence (6) | Saving one is tried and shown by the app. Reset it with `[]`. Does the attribute `room_sequence` follow a change in the app? Do a room cleaning and one of the whole home follow the order? The job lists its rooms in `onCleanDataUpdate_V3` |
| Number of passes (5) | Set 2, clean one room: does it clean twice? |
| Drive (38) | Backward and turns. Forward and stop work |
| Return to base (39) | Not recorded as tried |
| Returning to wash the mop | During a cleaning with the mop: does the vacuum show returning, then docked, then cleaning? The message of the robot was seen, the new state not yet |
| Rooms unfinished | Stop a cleaning halfway, compare with the app, then clean the missing rooms: do they go away? Are rooms left over gone after midnight? |
| Zone cleaning | One small zone: check corner order and coordinates against the map. Format from another model |
| Map of the last cleaning | Does the image appear after a cleaning? If not, see the debug log for a refused host |
| Rooms left | A cleaning of several rooms. Seen only with one |
| Position sensors | Unit assumed to be mm |
| Photo card (34) | Save a photo on a computer, Android and iOS (17 or later). Known only from the source of the apps |
| Water flow (3) | Is 0-50 the scale of the app? |

## 2. To find out

- **The robot is not heard in the voice call (37).** You are heard. The companion
  app without HTTPS is ruled out as the cause. Test:
  1. Set only `custom_components.ecovacs.live_view_webrtc` to debug, not
     `deebot_client`.
  2. Open the camera dialog and press the microphone.
  3. Turn the speaker icon off and on, silent mode off, volume up, phone to the
     ear, while somebody speaks near the robot.
  4. Read the last `Answer:` line of the log, and repeat in a desktop browser.

  | Result | Meaning |
  |--------|---------|
  | Heard at the ear, or after toggling the speaker | The phone, nothing to fix here |
  | `audio sendonly` or `sendrecv`, heard only on the desktop | Playback of the phone or app |
  | `audio sendonly` or `sendrecv`, silent everywhere | The robot sends nothing or silence: check the received bytes in `chrome://webrtc-internals` |
  | `recvonly`, `inactive`, `port 0` or no audio | The robot does not send sound in this session: the offer or the call needs work |

- **Work mode resets.** After every cleaning the robot goes back to "vacuum and
  mop", also when started from the app, so it is not this integration. No setting
  for it was found. An Ecovacs FAQ (id 1786, no model named) says that attaching
  the mop pads selects it. Not known: when exactly. Workaround: set the select
  again after the cleaning.
- **Station busy or cleaning paused.** What does the app do with a patrol then? We
  refuse it, for the hours of drying too. If the app allows it while drying, allow
  it here (`async_start_video_job` in `drive.py`).
- **Resuming a paused patrol or point.** The command was not seen: press resume in
  the app with debug logging on. Until then start is refused.
- **Automatic emptying "manual" (23).** Turning it on in the app sent `frequency`
  "manual", which `deebot-client` does not know. Possible effect, not reproduced:
  the entities do not follow that change.
- **Night vision light (17) and cleaning solution (30).** That `workMode` and
  `setCfState` are these features follows only from the order of the toggles.

To capture a command: debug logging of `deebot_client` on, change one thing in the
app, search the log for `set` or `clean_V2`, logging off. **That log holds ids, a
hash of the video PIN and temporary credentials**: never share or commit it.

## 3. To build

- **Scenarios.** `getQuickCommand` lists them, the fields of an entry are not
  known: read it from a robot with a saved scenario. Then a select and a button.
- **Pets and stain detection.** The robot reports the settings, the set commands
  were not seen.
- **TURN server** for networks without a direct connection. The app uses its own
  signalling over MQTT (`iceStart.call`, `iceOffer`, `iceCandidate`,
  `iceStop.call`) with STUN and TURN, a possible way.
- Optional: furniture and carpets on the map, a local fallback through Matter.
- When `deebot-client` PR #2118 is released: it returns the room outlines, then
  `rooms.py` can go.

## 4. Known defects

None was reproduced.

1. Entities of the official integration only log a command the robot refuses.
2. `deebot-client` #2028: a `setWashInfo` without `interval` raises in the library.
   The app sends such commands, so the log shows errors; our values are not
   affected.
3. `live_view_webrtc.py`: an unanswered `setAudioCallState` is not retried.
4. `live_view_runtime.py`, `close_webrtc`: a quick reopen does not wait for the old
   session to end.
5. `drive.py`: the repeated stop is not cancelled by start or return to base.
6. A cleaning of the whole home that recharges in the station may not be noticed
   when a patrol is started.

## Not planned

AI hosting (15, no command to the robot), schedules (Home Assistant automations do
it), editing the map and no-go zones (set once in the app).
