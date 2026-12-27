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

## Status (2026-12-27, version 2026.12.3.18)

Checked against the code only, not on the robot. "Seen" = recorded as seen on
the real T50; "read" = only the read was answered; "built" = made from the app's
commands, not tried on the robot.

| # | Status | Where, or plan | Seen |
|---|--------|----------------|------|
| 1 | done | select work mode (`setWorkMode`): the owner says its options are the ones of the app's preference | yes |
| 2 | done | vacuum fan speed | no |
| 3 | done, scale not verified | `number.water_amount` 0-50 | no |
| 4 | done | select cleaning speed | read |
| 5 | partial | `number.clean_count` (disabled by default); effect on room jobs not verified | no |
| 6 | partial | order only per call (`clean_segments`); saved sequence needs capture | per call |
| 7 | done | `switch.continuous_cleaning` (disabled by default) | no |
| 8 | done | switch and two times | read |
| 9 | built | switch (`floorDirectionClean`) | no |
| 10 | partial | switch extreme passage (`extremePassage`), built; the other switch of the app not seen | no |
| 11 | done | `switch.carpet_auto_fan_boost` (disabled by default) | no |
| 12 | built | switch (`carpetCleaningFirst`) | no |
| 13 | built | switch (`carpetCleaningFine`) | no |
| 14 | built | switch sensitivity (`ultrasonicRecognizeLevel`) | no |
| 15 | not possible | no robot command; the owner: consider it not implementable | no |
| 16 | done, mapping not verified | `switch.true_detect` (disabled by default), obstacle sensitivity | read |
| 17 | built, inferred | switch (`setFillLight` `workMode`) | read |
| 18 | partial | select mop extension; not confirmed to be TruEdge | read |
| 19 | done | `switch.child_lock` (disabled by default) | no |
| 20 | done | station button | no |
| 21 | done | station button and stop | no |
| 22 | done | station button and stop | no |
| 23 | built | switch and select auto empty, "auto" = Standard, "smart" = Alta frequenza | no |
| 24 | built, inferred | select (`setAutoEmpty` `intensity`) | no |
| 25 | built, inferred | switch (`setWashInfo` `dryMop`) | read |
| 26 | built, inferred | select, unique id still `wash_temperature` | read |
| 27 | built, inferred | select frequency; `number.mop_wash_interval` stays | read |
| 28 | done | select drying duration | read |
| 29 | built | switch and two times (`setChargeTime`) | read |
| 30 | built, inferred | switch (`setCfState`); read `getCfState` inferred from the pushed `onCfState` | no |
| 31 | capture | no command found; may be only in the app's own video signalling | no |
| 32 | capture | `getFillLight`; `setFillLight` exists on another model, payload unknown | read |
| 33 | capture | `getVideoRemind`; set command not seen | read |
| 34 | to build (dashboard) | grab the frame in the browser; the camera snapshot is empty | no |
| 35 | capture | candidate `clean_V2` `mapPoint` from another model | no |
| 36 | capture | no command found | no |
| 37 | partial | microphone works, sound of the robot not heard | to robot only |
| 38 | done | drive buttons | forward and stop |
| 39 | done | vacuum return to base | not recorded |

Totals: 15 done, 12 built, 5 partial, 1 to build, 5 need a capture, 1 not possible (15).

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

## Plan

1. With the owner next to the robot: try return to base, backward and turns.
2. One capture session by the owner: turn on debug logging of `deebot_client`,
   change one app setting at a time, search the log for `set` commands, download
   the diagnostics for the wash settings. The log holds secrets: never share it,
   turn logging off afterwards.
3. Try the built settings on the robot (9, 10, 12-14, 17, 23-27, 29).
4. Find the values of the video light (32).
5. Photo and controls over the video (34, dashboard), then go to point and
   patrol (35, 36), which move the robot.

## Captured from the app (2026-12-27, `deebot_client` debug log)

Request data of the app's commands. The mapping to a feature follows the order
in which the owner toggled them; "inferred" ones need a check.

| # | Command | Data |
|---|---------|------|
| 6 | `setMapSet_V2` | `mid`, `subsets` of `type` "ar", `act` "mod", `mssid`, `index` = position in the sequence, 0 = none |
| 7 | `setSwitchState` | `BreakPoint` 0/1 |
| 9 | `setSwitchState` | `floorDirectionClean` 0/1 |
| 10 | `setSwitchState` | `extremePassage` 0/1 (second switch of the app not seen) |
| 11 | `setSwitchState` | `CarpetPressure` 0/1 |
| 12 | `setSwitchState` | `carpetCleaningFirst` 0/1 |
| 13 | `setSwitchState` | `carpetCleaningFine` 0/1 |
| 14 | `setSwitchState` | `ultrasonicRecognizeLevel` 0/1 |
| 17 | `setFillLight` | `level`, `videoMode`, `workMode` 0/1; `workMode` probably the night light, `videoMode` the video light (32), inferred |
| 18 | `setMopExpandState` | `enable` 0/1, inferred |
| 23 | `setAutoEmpty` | `enable`, `frequency` "auto" = Standard, "smart" = Alta frequenza |
| 24 | `setAutoEmpty` | `intensity` 1 standard, 0 silent, inferred |
| 25 | `setWashInfo` | `dryMop` 0/1, inferred |
| 26 | `setWashInfo` | `mode` 0 eco, 1 standard, 2 deep, inferred |
| 27 | `setWashInfo` | `interval` 10/15/25 with `wiseMode` 0; `wiseMode` 1 = per room, inferred |
| 29 | `setChargeTime` | `enable`, `start`, `end` |
| 30 | `setCfState` | `enable` 0/1; the robot pushes `onCfState` `enable`, `error`, `state` |

Switches are read with `getSwitchState` `{"funcs": [names]}`, answered as
`{name: value}`. It also knows `autoMop`.

15: no command seen; the owner thinks it runs on the Ecovacs servers, so it is
probably not possible from Home Assistant. 1: is the work mode, `setWorkMode` `mode`;
no `setCleanPreference` was seen.

Not seen: the second switch of 10, and the streaming features 31-33, 35
and 36.

**Feature 26 shows that `select.wash_temperature` is wrong on the T50**: its
`mode` is the washing method, not a water temperature.
