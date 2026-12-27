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

## Status (2026-12-27, version 2026.12.3.16)

Checked against the code only, not on the robot. "Seen" = recorded as seen on
the real T50; "read" = only the read was answered.

| # | Status | Where, or plan | Seen |
|---|--------|----------------|------|
| 1 | to build | `get/setCleanPreference {"enable"}` in `deebot-client`; app meaning not confirmed | no |
| 2 | done | vacuum fan speed | no |
| 3 | done, scale not verified | `number.water_amount` 0-50 | no |
| 4 | done | select cleaning speed | read |
| 5 | partial | `number.clean_count` (disabled by default); effect on room jobs not verified | no |
| 6 | partial | order only per call (`clean_segments`); saved sequence needs capture | per call |
| 7 | done | `switch.continuous_cleaning` (disabled by default) | no |
| 8 | done | switch and two times | read |
| 9 | capture | no command found | no |
| 10 | capture | no command found | no |
| 11 | done | `switch.carpet_auto_fan_boost` (disabled by default) | no |
| 12 | capture | no command found | no |
| 13 | capture | no command found | no |
| 14 | capture | no command found | no |
| 15 | capture | no command found | no |
| 16 | done, mapping not verified | `switch.true_detect` (disabled by default), obstacle sensitivity | read |
| 17 | capture | `getFillLight` answers; set command not seen | read |
| 18 | partial | select mop extension; not confirmed to be TruEdge | read |
| 19 | done | `switch.child_lock` (disabled by default) | no |
| 20 | done | station button | no |
| 21 | done | station button and stop | no |
| 22 | done | station button and stop | no |
| 23 | partial | switch and select auto empty; options "auto"/"smart" not matched to the app's | no |
| 24 | capture | no command found | no |
| 25 | capture | no command found | no |
| 26 | capture | field of `getWashInfo`, meaning not known | read |
| 27 | partial | `number.mop_wash_interval`; "per room" is probably `roomwise` in `getWashInfo` | read |
| 28 | done | select drying duration | read |
| 29 | capture | `getChargeTime` answers; set command not seen | read |
| 30 | capture | only the lifespan sensor exists | no |
| 31 | capture | no command found; may be only in the app's own video signalling | no |
| 32 | capture | `getFillLight`; `setFillLight` exists on another model, payload unknown | read |
| 33 | capture | `getVideoRemind`; set command not seen | read |
| 34 | to build (dashboard) | grab the frame in the browser; the camera snapshot is empty | no |
| 35 | capture | candidate `clean_V2` `mapPoint` from another model | no |
| 36 | capture | no command found | no |
| 37 | partial | microphone works, sound of the robot not heard | to robot only |
| 38 | done | drive buttons | forward and stop |
| 39 | done | vacuum return to base | not recorded |

Totals: 14 done, 6 partial, 2 to build, 17 need a capture.

## Bugs found by reading the code (none reproduced)

1. `select.wash_temperature`: the meaning of `mode` comes from another model and
   may be wrong on the T50 (possibly feature 26).
2. Entities of the official integration only log a command the robot refuses.
3. `deebot-client` #2028: `setWashInfo` without `interval` raises in the library.
4. `live_view_webrtc.py`: an unanswered `setAudioCallState` is not retried.
5. `live_view_runtime.py` `close_webrtc`: a quick reopen does not wait for the
   old session to end.
6. `drive.py`: the repeated stop is not cancelled by start or return to base.

## Plan

1. With the owner next to the robot: try return to base, backward and turns.
2. One capture session by the owner: turn on debug logging of `deebot_client`,
   change one app setting at a time, search the log for `set` commands, download
   the diagnostics for the wash settings. The log holds secrets: never share it,
   turn logging off afterwards.
3. Wash frequency select (27), auto empty labels (23), clean preference (1).
4. Captured settings, one commit each.
5. Photo and controls over the video (34, dashboard), then go to point and
   patrol (35, 36), which move the robot.
