# Features of the Ecovacs app (T50 PRO OMNI Gen3)

Listed by the owner from the app on 2026-12-27. The names are the app's Italian
labels. Goal: all of them in Home Assistant.

## Robot

1. Preferenza di pulizia
2. Potenza di aspirazione
3. Portata d'acqua o capienza
4. Velocità di pulizia
5. Numero di volte
6. Sequenza
7. Ripresa automatica
8. Non disturbare
9. Pulisci lungo il pavimento
10. Accesso alle zone basse: Passaggio anti-inceppamento, Passaggio estremo
11. Tappeti: Aumento dell'aspirazione sul tappeto
12. Tappeti: Pulizia dei tappeti per prima
13. Tappeti: Pulizia fine dei tappeti
14. Tappeti: Riconoscimento del tappeto (Standard, Sensibilità)
15. Hosting intelligente AI
16. AIVI 3D 3.0
17. Luce supplementare per visione notturna
18. Lavaggio perimetrale TruEdge Adaptive
19. Blocco bambini

## Stazione

20. Svuota cassetta
21. Lavaggio panno
22. Asciugare panno
23. Svuotamento automatico (Standard, Alta frequenza)
24. Potenza di raccolta della polvere (Standard, Silenzioso)
25. Funzionamento forzato senza acqua
26. Metodo di lavaggio dei panni (Eco, Standard, Profonda)
27. Frequenza del lavaggio automatico del mocio (Per stanza, Per tempo: 10, 15, 25 min)
28. Durata dell'asciugatura ad aria calda (2, 3, 4 h)
29. Ricarica a risparmio energetico
30. Aggiunta adeguata della soluzione detergente

## Streaming

31. Qualità (HD, SD)
32. Luce supplementare (Automatico, Disattiva, Sempre accesa)
33. Promemoria stato registrazione video (vocale, luminoso, entrambi)
34. Fotocamera (scatto)
35. Arrivo a comando
36. Perlustrazione
37. Chiamata vocale
38. Movimento (su, destra, giù, sinistra)
39. Torna alla stazione

## Status (2026-12-27, version 2026.12.3.21)

Checked against the code only, not on the robot. "Seen" = recorded as seen on
the real T50; "read" = only the read was answered; "built" = made from the app's
commands, not tried on the robot.

| # | Status | Where, or plan | Seen |
|---|--------|----------------|------|
| 1 | done | select work mode (`setWorkMode`): the owner says its options are the ones of the app's preference | yes |
| 2 | done | vacuum fan speed | no |
| 3 | done, scale not verified | `number.water_amount` 0-50 | no |
| 4 | done | select cleaning speed | read |
| 5 | done, effect on room jobs not verified | `number.clean_count` (disabled by default), `setCleanCount` as the app | no |
| 6 | built | action `ecovacs.set_room_sequence` (`setMapSet_V2`); the current sequence is not shown | no |
| 7 | done | `switch.continuous_cleaning` (disabled by default) | no |
| 8 | done | switch and two times | read |
| 9 | built | switch (`floorDirectionClean`) | no |
| 10 | built | switch extreme passage (`extremePassage`): one choice of two, on = Passaggio estremo, off = Passaggio anti-inceppamento | no |
| 11 | done | `switch.carpet_auto_fan_boost` (disabled by default) | no |
| 12 | built | switch (`carpetCleaningFirst`) | no |
| 13 | built | switch (`carpetCleaningFine`) | no |
| 14 | built | switch sensitivity (`ultrasonicRecognizeLevel`) | no |
| 15 | not possible | no robot command; the owner: consider it not implementable | no |
| 16 | done, mapping not verified | `switch.true_detect` (disabled by default), obstacle sensitivity | read |
| 17 | built, inferred | switch (`setFillLight` `workMode`) | read |
| 18 | done | select mop extension is TruEdge (`setMopExpandState` `enable`) | read |
| 19 | done | `switch.child_lock` (disabled by default) | no |
| 20 | done | station button | no |
| 21 | done | station button and stop | no |
| 22 | done | station button and stop | no |
| 23 | built | switch and select auto empty, "auto" = Standard, "smart" = Alta frequenza | no |
| 24 | built | select (`setAutoEmpty` `intensity`) | no |
| 25 | built | switch (`setWashInfo` `dryMop`) | read |
| 26 | built | select, unique id still `wash_temperature` | read |
| 27 | built | select frequency; `number.mop_wash_interval` stays | read |
| 28 | done | select drying duration | read |
| 29 | built | switch and two times (`setChargeTime`) | read |
| 30 | built, meaning inferred | switch (`setCfState`, read with `getCfState`) | read |
| 31 | built | select video quality (`setVideoStats`), only if `getVideoStats` is answered | read |
| 32 | built | select video light (`setFillLight` `videoMode`) | read |
| 33 | built | select recording reminder (`setVideoRemind`) | read |
| 34 | to build (dashboard) | grab the frame in the browser; the camera snapshot is empty | no |
| 35 | built | action `ecovacs.go_to_point` (`clean_V2` `mapPoint`); moves the robot, refused while the robot or station works | no |
| 36 | built | button patrol (`clean_V2` `patrol`); moves the robot, same refusal | no |
| 37 | partial | microphone works, sound of the robot not heard | to robot only |
| 38 | done | drive buttons | forward and stop |
| 39 | done | vacuum return to base | not recorded |

Totals: 17 done, 19 built, 1 partial (37), 1 to build (34), 1 not possible (15).

## Bugs found by reading the code (none reproduced)

1. Fixed in 2026.12.3.17, not tried: `select.wash_temperature` showed the washing
   method (feature 26) as a water temperature.
2. Entities of the official integration only log a command the robot refuses.
3. `deebot-client` #2028: `setWashInfo` without `interval` raises in the library.
4. `live_view_webrtc.py`: an unanswered `setAudioCallState` is not retried.
5. `live_view_runtime.py` `close_webrtc`: a quick reopen does not wait for the
   old session to end.
6. `drive.py`: the repeated stop is not cancelled by start or return to base.
7. Fixed in 2026.12.3.18: a partial push before the first answer kept an entity
   of one value (`run_without_water`) away until a reload.
8. Fixed in 2026.12.3.18: the diagnostics held the serial number of the station.
9. Possible, not reproduced: turning automatic emptying on in the app sent
   `frequency` "manual", which the `Frequency` enum of `deebot-client` does not
   know.

## Plan

1. With the owner next to the robot: try return to base, backward and turns.
2. Try the built settings on the robot (6, 9, 10, 12-14, 17, 23-27, 29-33). For 6
   also check in the app, then whether room and whole home cleanings follow it.
3. With the owner next to the robot: go to point and patrol (35, 36), pause,
   stop and return to base during them.
4. Photo over the video (34, dashboard).

## Captured from the app (2026-12-27, `deebot_client` debug log)

Request data of the app's commands. The mapping to a feature follows the order
in which the owner toggled them; "inferred" ones need a check. For 24-27 and
31-33 every payload was read again: the order of the app's requests matches the
order of its options (31-33 confirmed by the owner).

| # | Command | Data |
|---|---------|------|
| 5 | `setCleanCount` | `count` 1 or 2, the command of `deebot-client` |
| 6 | `setMapSet_V2` | `mid`, `subsets` with every room: `type` "ar", `act` "mod", `mssid` (string), `index` = position in the sequence, 0 = none. Position read back as element 4 of a room in `getMapSet_V2` |
| 7 | `setSwitchState` | `BreakPoint` 0/1 |
| 9 | `setSwitchState` | `floorDirectionClean` 0/1 |
| 10 | `setSwitchState` | `extremePassage` 1 = Passaggio estremo, 0 = Passaggio anti-inceppamento (one choice of two, confirmed by the owner) |
| 11 | `setSwitchState` | `CarpetPressure` 0/1 |
| 12 | `setSwitchState` | `carpetCleaningFirst` 0/1 |
| 13 | `setSwitchState` | `carpetCleaningFine` 0/1 |
| 14 | `setSwitchState` | `ultrasonicRecognizeLevel` 0/1 |
| 17 | `setFillLight` | `level`, `videoMode`, `workMode` 0/1; `workMode` probably the night light, `videoMode` the video light (32, confirmed) |
| 18 | `setMopExpandState` | `enable` 0/1, sent where 18 was toggled, right after 17. Our select sends the same field, with `level` |
| 23 | `setAutoEmpty` | `enable`, `frequency` "auto" = Standard, "smart" = Alta frequenza |
| 24 | `setAutoEmpty` | `intensity` 1 standard, 0 silent |
| 25 | `setWashInfo` | `dryMop` 0/1; the app sends only the changed field |
| 26 | `setWashInfo` | `mode` 0 eco, 1 standard, 2 deep; only this field |
| 27 | `setWashInfo` | `interval` and `wiseMode`: 10/15/25 with `wiseMode` 0; `wiseMode` 1 = per room |
| 29 | `setChargeTime` | `enable`, `start`, `end` |
| 30 | `setCfState` | `enable` 0/1; `getCfState` answers and `onCfState` pushes `enable`, `error`, `state` |
| 31 | `setVideoStats` | `definition` 1 SD, 0 HD; `getVideoStats` and `onVideoStats` also hold `onLineUsers`. Seen with the app's video open |
| 32 | `setFillLight` | `videoMode` 0 off, 1 always on, 2 automatic, with `level` and `workMode` |
| 33 | `setVideoRemind` | `state` 1 voice, 2 light, 3 both; `getVideoRemind` also answers `supports` |
| 35 | `clean_V2` | `act` "start", `content` `type` "mapPoint", `value` "X,Y", `router` "plan". The point sent was one of `getMapPoint` (`mid`); other points not known to be accepted |
| 36 | `clean_V2` | `content` `type` "patrol", empty `value`, `count`, `donotClean`, `total`; `router` "plan", `mode` "", `bdTaskID` ms timestamp and 3 characters |

Switches are read with `getSwitchState` `{"funcs": [names]}`, answered as
`{name: value}`; all five names used here are answered. It also knows `autoMop`.

35 and 36 are paused and stopped with the command of 36, `act` "pause" or
"stop" and an empty `type`. The app then sends `charge` `act`
"go" to return. Meanwhile `onWorkState` has `robotState` `state` "video" with
`videoState` `type` "mappointing" or "patrolling". No command to resume was seen.

15: no command seen; the owner thinks it runs on the Ecovacs servers, so it is
probably not possible from Home Assistant. 1: is the work mode, `setWorkMode` `mode`;
no `setCleanPreference` was seen.

Our set commands for 5, 10, 14 and 18 use the same command and field as the app.

A patrol during a room cleaning: the app asks to end the cleaning, then sends the
stop of 36 and about 0.1 s later the start; the robot answered `patrolling` with
no idle message in between. With a paused cleaning or a busy station the app was
not seen.

**Feature 26 shows that `select.wash_temperature` is wrong on the T50**: its
`mode` is the washing method, not a water temperature.
