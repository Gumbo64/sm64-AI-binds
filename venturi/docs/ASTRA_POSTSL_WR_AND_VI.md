# Post-SL US timing and JP save dialogs

## JP 120 stars

The canonical JP output reached Grand Star at **129176** with 120 stars, cf=4, RNG 0xfcfb and global timer 129177. Both the input and output passed Frame-0 verification at that same frame. The deterministic libmupen64plus pair measured **268142 → 268096 VIs (−46)** with one neutral boot poll, separate fresh EEPROM homes, `"deterministic": true` and `"gt_alignment_ok": true`. Only three polls changed cost.

The table uses zero-based input indices from `vi_save_skip.py`. Visit names follow the save event. The earlier menu can belong to the preceding visit.

| Visit | Menu stick Y edits | Right tap | Save poll | VIs | Delta |
|---|---|---|---|---|---|
| V068 THI | 92249–92252 | 92605 | 92610 | 17 → 2 | −15 |
| V086 RR | 112670–112673 | 113104 | 113109 | 17 → 2 | −15 |
| V099 BitS | 126320–126323 | 127977 | 127982 | 18 → 2 | −16 |

In `ingame_menu.c`, Down and Right both set index 2 in `handle_menu_scrolling`. The previous course menu closed on option 3 while holding Down. The shared hold index persisted until the final page of dialog 14. The only selectable poll was five inputs before the save. A neutral pad immediately before that poll did nothing because the game was still scrolling text and did not sample the menu stick.

The fix moves the last Down edges earlier and releases Y on confirmation. It then sends Right on that selectable poll. The tool checks the previous menu still closed on option 3 and verifies the two windows separately. The original local patterns remain available if that edit fails.

An independent full replay compared every fingerprint, including the edit windows. All course menu choices matched. Only MarioState bytes 2, 35 and 37 differed on each Right tap (input, intended magnitude and intended yaw). They matched again on the next frame. All 15 changes were stick edits. Buttons, input count, RNG, timer, camera flags, level and area matched throughout. The only remaining saves were the two Save & Quit warps at 2791 and 39090 and the forced save at 54635.

### Reproduction

Run from the worktree's `venturi/` directory. The shared directory contains the canonical output, the corresponding `-mupen64plus.m64` twin and the paired JSON report. Score the canonical movie because the harness supplies its own boot poll.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
N=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
J=$N/jp_v135_cf4_120star_129176_nosave_WR.m64
O=$N/jp_v136_astra_cf4_120star_129176_268096vi.m64
T=$(mktemp -d)
"$P" tools/vi_save_skip.py self-test
"$P" tools/vi_save_skip.py apply --rom jp --m64 "$J" --out "$T/jp.m64" --score --json "$T/pair.json"
cmp "$T/jp.m64" "$O"
python3 tools/venturi_cli.py verify "$O" --rom jp --expect-stars 120 --expect-grand-star
```

Canonical SHA-256 is `51816a6036644295df2febd5d9d4405b6ec984ac1ae156556fbd3a988451404f`. The custom paired score and final tool output used byte-identical movies.

## US 120 stars

The US incumbent passed Frame-0 verification at **128777**. No tested edit beat it. US frame numbers below are states after F inputs.

```bash
U=$N/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
C=$N/us_v135_ttc_star116_m1f_cand.m64
python3 tools/venturi_cli.py verify "$U" --rom us --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$C" --rom us --expect-stars 116
```

The TTC prefix passed at 122952 in FALL_AFTER_STAR_GRAB. Appending incumbent inputs after state 122953 gave the following timing. The full splice failed verification with 116 stars. The loss happens before downstream RNG or timer offsets matter.

| Movie | Grab | Grab Y | Dance starts at Y = −1453 | L6A2 |
|---|---|---|---|---|
| Incumbent | 122953 | −1338.76 | 122956 | 123070 |
| Prefix with shifted suffix | 122952 | −1281.98 | 122964 | 123078 |

### Exit and hub audit

A WASM trace followed actions, position, buttons, stick, dialog state, menu and selector timers, play mode, level, area, stars, camera and RNG. Every course menu below closed with the previous timer at 111 (the code requires >110). Every listed selector advanced from 11 to 12 on confirmation (requires ≥11). Fade marks play mode 4. Level changes precede playable control. The selector column gives the confirmation state in the next course.

| Star | Grab | L6A2 | Menu close | Fade | Next level | Selector |
|---|---|---|---|---|---|---|
| 97 | 107061 | 107177 | 107333 | 107351 | 107428 | 107455 |
| 98 | 107814 | 107931 | 108087 | 108106 | 108183 | 108210 |
| 99 | 108441 | 108554 | 108710 | 108729 | 108806 | 108833 |
| 100 | 109237 | 109350 | 109506 | 109525 | 109602 | 109629 |
| 102 | 111323 | 111439 | 111595 | 111613 | 111690 | 111717 |
| 103 | 112093 | 112209 | 112365 | 112876 | 112953 | 112980 |
| 106 | 114951 | 115067 | 115235 | 115263 | 115340 | 115367 |
| 107 | 116010 | 116125 | 116293 | 116321 | 116398 | 116425 |
| 108 | 116750 | 116870 | 117038 | 117066 | 117143 | 117170 |
| 109 | 117612 | 117727 | 117895 | 117923 | 118000 | 118027 |
| 110 | 118602 | 118719 | 118887 | 118915 | 118992 | 119019 |
| 111 | 119279 | 119397 | 119565 | 119641 | 119718 | 119745 |
| 112 | 119914 | 120030 | 120190 | 120220 | 120297 | 120324 |
| 114 | 121655 | 121768 | 121928 | 121958 | 122035 | 122062 |
| 115 | 122366 | 122481 | 122641 | 122671 | 122748 | 122775 |
| 116 | 122953 | 123070 | 123230 | 123260 | 123337 | 123364 |
| 117 | 123559 | 123672 | 123832 | 123862 | 123939 | 123966 |
| 118 | 124187 | 124303 | 124463 | 124570 | 124573 | — |
| 119 | 125662 | 125778 | 125946 | 126199 | 126202 | — |

The preceding SL menu closed at 105983. No-exit grabs occurred at 111183 (101), 112681 (104 in the hub), 114829 (105), 121538 (113) and 127489 (120). The regular RR reentries each took 28 frames from menu close to fade. The repeated TTC clock entries took 30. The WMotR return led to the upstairs door at 126033, idle at 126080, stair BLJs and the warp action at 126179. The BitS dialog opened at 127572, advanced at 127584 and 127593 and cleared at 127602. Pipe warp began at 127647 and L34 loaded at 127670.

Fixed input-deletion diagnostics exposed several dependencies. Shortening the RR walk by one frame caused a wall rebound. Dropping the walk input at 124504 missed the WMotR wall kick. Removing idle at 126116 carried the old facing direction into the stair approach and failed full verification at 119 stars. Jumping one frame earlier at the stair top landed on the upper floor. Advancing the BitS pipe dive by one input produced a jump kick. These checks do not establish a movement optimum.

### Bowser 3

Dialog 93 advanced at 127862, 127871 and 127880. Dialog 163 advanced at 128504, 128513, 128522, 128531 and 128540. Every press came immediately after the dialog became selectable. Releases were at 128000, 128141 and 128287 with prior yaw velocities +3867, +3858 and −3864. All barely exceeded the throw speed multiplier threshold of 90 before scaling (absolute yaw velocity ≥3858). Advancing the third release one frame lost the ending.

The final NPC dialog started at 128483 and control returned at 128774. The Grand Star was at Y=507. Mario jumped to Y=327.003, ground-pounded to Y=347.003 and entered the Grand Star action on 128777. A simple walk toward the center missed the defeated Bowser dialog trigger. Further work should check the throw trajectory and dialog approach together. A valid US improvement still requires a zero-edit power-on replay reaching Grand Star by 128776 with 120 stars and cf & 4 set.
