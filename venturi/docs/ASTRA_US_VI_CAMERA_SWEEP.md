# US 120-star camera sweep

The best full replay tied **267,163 VIs**. No edit qualified for export. The VI incumbent has 128,779 inputs and reaches Grand Star at **128,778**. The separate input-frame movie has no qualifying patches to apply.

## Full replay results

Each cell gives the exact change in visit VIs against v135. A dash means the visit was untouched. All untouched visits had zero delta. All four canonical batches passed Frame-0 US verification with 120 stars, Grand Star at 128,778 and final camera flags 4. Each edited visit ended with byte-identical Mario state prefix, RNG, global timer, level, area and camera flags in WASM.

| Visit | Course | Baseline VIs | Excess over 2/input | A | B | C | D |
|---|---|---:|---:|---:|---:|---:|---:|
| V023 | BBH | 3790 | 106 | 0 | — | — | — |
| V029 | DDD | 9250 | 452 | — | +1 | 0 | 0 |
| V031 | DDD | 2877 | 93 | — | 0 | 0 | 0 |
| V032 | DDD | 3109 | 99 | — | 0 | +17 | +1 |
| V033 | DDD | 2678 | 88 | — | 0 | — | 0 |
| V052 | SSL | 5174 | 102 | 0 | 0 | 0 | — |
| V055 | JRB | 3354 | 182 | 0 | — | 0 | — |
| V064 | TTM | 5713 | 125 | 0 | — | — | — |
| V070 | THI | 5305 | 115 | 0 | — | — | — |
| **Full movie** | | **267163** | **9605** | **267163** | **267164** | **267180** | **267164** |

All four full scores used libmupen64plus with HLE RSP, null GFX, one neutral boot poll, a fresh EEPROM home, interrupt randomization disabled and 240 extra polls. The scorer reported deterministic timing and successful GT alignment on all four. This measures main CPU lag. No save states or RAM edits were used for verification.

## Lag locations

The fresh baseline matched the viewer cache at all 128,779 zero-based input indices. Movie SHA-256 is `cf8eebad1f17673f56d0e02474bc6d805abf3f1c9f692afd4b1aae207b3d67d4`. The scan found 37 non-snow visits above 85 excess VIs. The table lists input indices with cost above two, including transitions. The command below prints every poll and cost for all 37 visits.

| Visit | Lag inputs |
|---|---|
| V023 | 29656, 29903, 29919, 29947, 31156 |
| V029 | 41,812 and 41,814–41,848, 41,850–41,859, 41,861–41,862 in the requested window. Eligible later bursts include 42,308, 42,360, 42,669, 42,677–42,687, 42,721 and 42,826. |
| V052 | 71267, 71283, 71311, 71727, 72304, 72389, 73556 |
| V055 | 76131, 76147, 76175, 76250, 76431, 76447, 76475, 76755, 77470 |
| V064 | 87521, 87537, 87565, 88358, 88560, 89081, 89455, 90115 |
| V070 | 94628, 94644, 94672, 95219, 95528, 96894 |

The incumbent has camera bit 4 clear after inputs 39,475 through 42,240 inclusive. This excludes the dense V029 window. Every edit requires that bit on both sides and preserves the original flags throughout replay. SL and CCM are excluded by course and live level. JRB's two three-VI polls occur immediately before entries. Its seven remaining stalls cost 13–42 VIs each. The tested JRB rotations saved nothing.

## Reproduction

Run from `venturi/`. The viewer cache is under `frontend/` in this checkout.

```bash
W=/workspaces/sm64-combined
P=$W/sm64-binds/python/.venv/bin/python
M=$W/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128779_nosave_VI_WR.m64
C=$W/sm64-viewer/frontend/public/delta/vi_us_vi.json
T=$(mktemp -d)
"$P" tools/vi_scorer.py score --backend mupen --rom us --lead 1 --m64 "$M" --lag-spikes --out "$T/base.json"
"$P" tools/vi_camera_lag_mine.py "$M" "$C" --trace "$T/base.json"
"$P" tools/vi_camera_lag_mine.py "$M" "$C" --poll 41812 42308 46965 71727 76755 88560
"$P" tools/vi_camera_lag_mine.py "$M" "$C" --batch 29843:C_LEFT 71717:C_LEFT 76735:C_LEFT 88480:C_LEFT 95488:C_LEFT --out "$T/A.m64"
PYTHONPATH=tools "$P" -m unittest test_vi_camera_lag_mine test_vi_composite_mine
```

The poll command tries 10, 20, 40, 60 and 80 inputs of lead. Output fields are visit, input, button, changed yaw frames and changed samples. Explicit batches accept any lead of 10–80. The converter preserves raw swimming controls and uses the existing exact stick inverter on changed camera yaw. The full replay checks gameplay fingerprints on every input and the complete captured fingerprint at each edited exit. Only a strictly faster subset can be exported after full rescoring.

| Batch | Arguments following `--batch` |
|---|---|
| B | `42288:C_RIGHT 45428:C_UP 46955:C_LEFT 48408:C_RIGHT 72294:C_UP` |
| C | `42300:C_UP 45203:C_UP 46880:C_LEFT 72224:C_RIGHT 76735:C_RIGHT` |

Batch D was an exploratory measurement with `42597:R 45550:C_LEFT 46955:C_RIGHT 48425:C_UP`. The V031 tap preceded the 45,632 spike by 82 inputs because the initial probe used 45,630. The final CLI rejects that tap. It changed neither yaw nor visit duration.

## Additional prefix screens

These measurements stop at the end of V033. Use `--screen` with `--batch` to repeat the comparison. Each column contains the injected input and button followed by the measured VI delta. L, Rgt and U denote C-left, C-right and C-up. R denotes the shoulder button.

| Batch | V029 | V031 | V032 | V033 |
|---|---|---|---|---|
| E | 42255 U 0 | 45428 U 0 | 46909 U +3 | 48418 Rgt 0 |
| F | 42315 U 0 | 45203 U 0 | 46955 U +2 | 48418 Rgt 0 |
| G | 42251 U 0 | 45570 Rgt 0 | 46696 U +2 | 48415 Rgt 0 |
| H | 42319 U 0 | 45428 U 0 | 46574 U +4 | 48408 Rgt 0 |
| I | 42300 Rgt +1 | 45570 R 0 | 46924 U 0 | 48395 Rgt 0 |
| J | 42609 U 0 | 45590 U 0 | 46948 L +1 | 48418 Rgt 0 |
| K | 42589 L 0 | 45610 Rgt 0 | 46945 U 0 | 48388 Rgt 0 |

No screened visit had a negative delta. The measurements cover these specific combinations and do not establish a lower bound on VI time.
