# Composite VI measurements

The new JP movie scores **268,096 VIs** at Grand Star first hit **129,176**. It saves 46 VIs against v135 and ties the pre-existing v136 movie with 11 changed stick samples instead of 15. No US batch beat 267,163 VIs.

The canonical movie, its neutral-boot twin and the full deterministic score with verification log are in `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/` with stem `jp_astra_cf4_120star_129176_268096vi_11stick`. Canonical SHA-256 is `f92b8fbc5fc65ed7d8c3e535ea9ab84a1b1bcbca42b0144837087e4a0eb1a82d`.

## Reference rankings

The viewer caches live under `/workspaces/sm64-combined/sm64-viewer/frontend/public/delta/` in this checkout. Both SHA-256 values matched the v135 movies in shared notes. A fresh JP trace also reproduced all 100 visit durations exactly. The US reference has 128,779 inputs and reaches Grand Star at 128,778. The JP file has 129,176 inputs and reaches Grand Star at 129,176. Its final global timer is 129,177.

Lag is `dur_vis - 2 * dur_frames`, including load and transition costs. The rankings exclude SL and CCM by exact course name and break ties by visit ID. Each row compares ranks independently.

| Rank | US visit | Inputs | VIs | Lag | JP visit | Inputs | VIs | Lag |
|---:|---|---:|---:|---:|---|---:|---:|---:|
| 1 | V029 DDD | 4399 | 9250 | 452 | V029 DDD | 4413 | 9300 | 474 |
| 2 | V000 VCutM | 2684 | 5602 | 234 | V000 VCutM | 2619 | 5470 | 232 |
| 3 | V055 JRB | 1586 | 3354 | 182 | V055 JRB | 1586 | 3354 | 182 |
| 4 | V064 TTM | 2794 | 5713 | 125 | V036 HMC | 2538 | 5228 | 152 |
| 5 | V070 THI | 2595 | 5305 | 115 | V064 TTM | 2809 | 5741 | 123 |
| 6 | V036 HMC | 2465 | 5037 | 107 | V068 THI | 1264 | 2651 | 123 |
| 7 | V023 BBH | 1842 | 3790 | 106 | V071 THI | 2716 | 5546 | 114 |
| 8 | V052 SSL | 2536 | 5174 | 102 | V032 DDD | 1505 | 3116 | 106 |
| 9 | V073 THI | 1630 | 3360 | 100 | V023 BBH | 1907 | 3919 | 105 |
| 10 | V032 DDD | 1505 | 3109 | 99 | V052 SSL | 2547 | 5196 | 102 |
| 11 | V051 SSL | 723 | 1545 | 99 | V067 TTM | 561 | 1224 | 102 |
| 12 | V054 SSL | 1756 | 3611 | 99 | V086 RR | 2883 | 5867 | 101 |
| 13 | V072 THI | 1191 | 2480 | 98 | V099 BitS | 3020 | 6141 | 101 |
| 14 | V062 TTM | 1095 | 2287 | 97 | V072 THI | 1591 | 3282 | 100 |
| 15 | V035 BitFS | 2890 | 5875 | 95 | V051 SSL | 723 | 1545 | 99 |
| 16 | V048 LLL | 2233 | 4561 | 95 | V054 SSL | 1679 | 3457 | 99 |
| 17 | V031 DDD | 1392 | 2877 | 93 | V073 THI | 1191 | 2479 | 97 |
| 18 | V044 LLL | 887 | 1867 | 93 | V030 DDD | 1392 | 2880 | 96 |
| 19 | V063 TTM | 1181 | 2453 | 91 | V062 TTM | 1095 | 2286 | 96 |
| 20 | V017 BoB | 870 | 1829 | 89 | V035 BitFS | 2901 | 5897 | 95 |

## Reproduction

Run from `venturi/`. The first command prints the ranking. The second reproduces the JP C batch and automatically rescores the strictly faster subsets. Choose a fresh output name. The donor is the existing v136 menu-only movie, which changes 15 stick samples across three visits.

```bash
W=/workspaces/sm64-combined
P=$W/sm64-binds/python/.venv/bin/python
D=$W/sm64-viewer/frontend/public/delta
S=$W/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
"$P" tools/vi_composite_mine.py "$D/vi_us_vi.json"
"$P" tools/vi_composite_mine.py "$D/vi_jp_vi.json" \
  --movie "$S/jp_v135_cf4_120star_129176_nosave_WR.m64" \
  --donor "$S/jp_v136_astra_cf4_120star_129176_268096vi.m64" \
  --tap V030:43908:C_UP \
  --out "$S/astra_jp_reproduction.m64"
"$P" tools/test_vi_composite_mine.py
```

Each explicit tap uses a zero-based input index. A leading minus on a button clears just that bit. For automatic placement, `--auto C_UP --lead 60` fills the batch from the top 20 by counting 3–5 VI polls, then targets 60 inputs before the median such poll in each visit. This avoids ranking large transition stalls as camera opportunities. Automatic taps may slide past cutscenes using the existing `lag_postprocess.wasm_candidates` logic. Explicit taps must land exactly. Added camera presses can require compensating stick changes through the end of the visit.

The miner checks every input from power-on against the original WASM replay. It compares raw action, position, velocity, forward and slide speed, coins, stars, RNG, global timer, level, area and camera flags. It rejects any mismatch, including signed zero. Both movies must pass `venturi_cli.py verify --expect-stars 120 --expect-grand-star` for the selected ROM. Grand Star must arrive at least as early. The final camera flag must be 4.

Each score uses `vi_scorer.py score --backend mupen --lead 1`, a blank EEPROM home, RandomizeInterrupt disabled, HLE RSP, null graphics and 240 extra polls. No savestate is written. This measures main-CPU lag only. A changed unedited visit invalidates the batch even when the total improves. Removing any neutral or slower visits triggers another full replay and score. The tool exports only a strictly improving subset, its full JSON and a neutral-boot twin. Score the canonical file with one lead poll. The twin already contains that poll.

To reproduce the 11-input variant from v135 alone, replace the donor argument with `--menu V068:92252:92610:4 --menu V086:112673:113109:4 --menu V099:126323:127982:3`. Keep the neutral V030 probe for the four-visit screen. The miner drops it before final scoring.

## Verified JP subset

The three JP menu edits were present in shared notes before this run. I removed the neutral V030 tap from batch C and checked the resulting movie byte for byte against `jp_v136_astra_cf4_120star_129176_268096vi.m64`. Separate full scores of that movie and the new 11-input variant gave identical measurements for all 100 visits. The score and verification log are in the adjacent `.composite-score.json`. The existing `-mupen64plus.m64` twin also matched the expected header increments and neutral input.

| Visit | Menu close | Dialog save avoided | Inputs | v135 VIs | Subset VIs | Δ VIs |
|---|---:|---:|---:|---:|---:|---:|
| V068 THI | 92252 | 92610 | 1264 | 2651 | 2636 | −15 |
| V086 RR | 112673 | 113109 | 2883 | 5867 | 5852 | −15 |
| V099 BitS | 126323 | 127982 | 3020 | 6141 | 6125 | −16 |
| Other 97 visits | | | 122009 | 253483 | 253483 | 0 each |
| **Total** | | | **129176** | **268142** | **268096** | **−46** |

All three JP movies reach Grand Star at 129,176 with 120 stars from power-on, zero RAM edits, RNG `0xfcfb`, GT 129,177 and final `cf=4`. The full score reports `deterministic=true`, `gt_alignment_ok=true` and `fresh_eeprom=true`. The US reference reaches Grand Star at 128,778 with RNG `0xe553` and final `cf=4`.

### Camera-mode caveat

Both references already clear bit 4 at several points. These half-open intervals give the WASM states after F inputs with that bit clear.

| ROM | Boot | Inside V029 | V039 through V044 |
|---|---|---|---|
| US | [0, 170) | [39476, 42242) | [58980, 63258) |
| JP | [0, 170) | [39644, 42411) | [59266, 63546) |

All scored probes preserved the original flags on every frame. The early V029 probes landed inside a pre-existing clear interval. I excluded them from promotion. The miner now additionally requires bit 4 set immediately before and after every changed input and checks both live level IDs against snow. All 11 new and 15 prior menu changes pass that requirement. Continuous bit 4 across the entire movie would require changing both reference trajectories.

## Batch log

The table shows VI deltas versus v135. A dash means untouched with zero change. JP batches include the three menu skips above. All other visits had zero delta. C-right and C-up denote camera taps, with any stick compensation performed by the existing converter.

| Batch | V029 | V030 | V031 | V032 | V033 | V068 | V086 | V099 | Total VIs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| US A | +210 | — | +129 | +78 | 0 | — | — | — | 267580 |
| US B | 0 | — | 0 | +1 | 0 | — | — | — | 267164 |
| JP A | +207 | −1 unedited | — | 0 | — | −15 | −15 | −16 | 268302 |
| JP B | +10 | −1 | — | — | — | −15 | −15 | −16 | 268105 |
| JP C | — | 0 | — | — | — | −15 | −15 | −16 | 268096 |
| JP D (subset) | — | — | — | — | — | −15 | −15 | −16 | 268096 |
| JP E | — | 0 | — | — | — | −15 | −15 | −16 | 268096 |
| JP F | +5 | −1 unedited | — | 0 | — | −15 | −15 | −16 | 268100 |
| JP 11-input subset | — | — | — | — | — | −15 | −15 | −16 | 268096 |

US A used C-right at 41523, 45242, 46634 and 48409. US B used C-up at 41713, 45512, 46714 and 48139. JP A used C-right at 41691 and C-up at 46614. JP B used C-up at 41881 and 43908. JP C retained only the 43908 tap with the menu edits. JP E cleared C-down at 44485. JP F used C-up at 41723 and 46684. All input indices are zero-based.

JP A changed V030 even though its inputs were untouched. JP B appeared to save one VI there, but JP C showed that removing the V029 edit erased the apparent gain. Deterministic replay does not guarantee independence across a visit boundary. The full subset replay is essential.

Two further camera-button removals failed the WASM comparison at input 47043 (JP) and 48383 (US). The V036 hub probe at 53330 had no exact C-up conversion. None of these reached scoring. No camera gain survived all checks.

## Menu timing

The v135 menus already have a down edge two inputs before closing. A second down at close leaves the stick held. Moving the two down edges earlier allows a neutral close and a fresh right input five samples before the later save dialog would write EEPROM. The menu variant preserves all buttons and all input counts. For V068 and V086, the first edge can move to four samples before close, retaining the existing second edge. Trying the same timing on V099 diverged at input 126325. Starting three samples before close worked there.
