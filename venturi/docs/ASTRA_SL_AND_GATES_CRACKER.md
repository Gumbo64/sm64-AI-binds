# US v135 gate replay and SL 100c

**No faster 120-star finish verified.** The unchanged control passed Frame-0 verification with 120 stars at 127489 and Grand Star at 128777, final camera flags 4. The movie has one trailing input. A win requires Grand Star strictly before 128777. No VI claim.

## What the timer changes

Frames count consumed inputs. Each row starts from a separate power-on replay checkpoint of the v135 US movie, immediately after returning to the castle. Only the diagnostic copy of gGlobalTimer changes. The sweep covers every integer from −22 through 0 inclusive. A pass requires matching level, area, star count and course masks throughout, camera bit 2 set throughout and matching action, coins, position, velocity and camera flags at the endpoint. The JSON also records the first difference in every sampled field. All zero-offset controls matched.

| Visit | Reference frames | Passing timer offsets |
|---|---|---|
| BoB 100c | 23405–26174 | All 23 |
| THI 100c | 94300–96895 | −20, −19, −16, −15, −12, −11, −8, −7, −4, −3, 0 |
| SL 100c | 100626–102381 | 0 only |
| WDW in route order | 105828–107177–107931–108554–109350–111439–112209 | All 23 for each of six visits |
| RR 100c including Toad | 112209–115067 | All 23 |
| TTC 100c | 120030–121768 | All 23 |

For BoB, WDW, RR and TTC only the timer differed in the sampled state at −22. The results assume the incumbent RNG and prior history at each boundary. The live prefix failed in SL, so no continuous −22 run reached WDW with the required stars. THI at −22 first changed Mario position and velocity at 96197 (Mario slot 57), action and RNG at 96299, coins at 96428 and stars at 96660. Wind slots 72 and 24 differed at 96299. Proximity alone cannot establish causation.

## SL sequence

Frame numbers here use incumbent coordinates. Subtract 22 for the undelayed k42 replay.

* **100626** — The real prefix at 100604 has RNG 0x4c91 versus 0xb03f. At SL entry 101012 the seeds are 0x5d78 and 0x8ffb. Slot 38 (bhvCirclingAmp, 0x7fa630) already differs in position. This is a separate effect from timer phase.
* **101014** — With only the timer shifted by −22 the first RNG difference coincides with snow particle count 10 versus 5 (0x8b47 versus 0x8298). Mario is at (5535, 2012, 443) with velocity (−2, −12, 0) on both sides. No active object differed in behavior, action or XYZ. US headless gSnowParticleCount is at 0xb09e80. In envfx_snow.c, envfx_update_snowflake_count adds five flakes when the low six timer bits are zero. First snow and RNG differences occur at 101013 for −21, 101012 for −20 and 101056 for −19 through −1. At −22, slot 47 (bhvFlyGuy, 0x7fbb50) switches to action 1 versus 0 at 101019.
* **101538** — Slot 96 is a Moneybag (0x7fac30) on the reference and a Koopa shell (0x7f9220) on the live splice. Pool slots are reused. At 101650 the reference, timer-only −22, live −22 and banked dupe have respectively 29, 12, 15 and 29 active Moneybags. These are instantaneous counts.
* **101653** — The reference has five moving yellow coins (0x7fa2f0), including slot 146. All three alternatives have zero and reach five at 101654. The dupe restores the count without restoring the pop timing.
* **101664** — Reference 11 coins versus 10 for all three alternatives. Nearest active moving coins are slot 94 at 65.86 units on the reference, 137 at 132.53 for timer-only, 99 at 143.09 for live and 106 at 100.37 for the dupe, measured from reference Mario. These are post-step observations. At −20 the first coin mismatch occurs at 101665. At −21 position already differs at 101661.
* **102045** — Live and timer-only −22 first change Mario position, velocity and action. The reference has action 0x03000881 versus 0x04000471. The 90th star fails at 102047. At 102381 the reference has returned to L6A2 with 91 stars. The live splice remains in SL with 89 stars and 49 coins. The banked dupe plus unchanged suffix has 67 coins.

## Controller-only experiments

Inserting 0–22 neutral inputs before reference input index 100983 (SL act select) tested every net offset. All 23 finished the SL window on 89 stars. In delay order the endpoint coin counts were

```text
49 23 27 18 21 15 17 29 25 23 25 28 20 28 44 11 31 52 18 33 16 46 20
```

The 1–8 frame trades all failed. The best count was 52 at −5. Even net zero retained a different RNG history. Earlier waits at 100750 interfered with the castle menu.

The hub bank (100816–100946, stride 4) preserved 1024 of 1296 trials and produced no distinct RNG shift. The stock absorber tested 8101 edits from this window through the coin divergence. Its top ten failed the first coin check. The shorter 101545–101628 bank preserved 1338 of 1636 trials and yielded 68 distinct deltas. RTX 4080 MITM returned a two-site prediction for the dupe seed 0xbce3 (stick X +1 at 101553 and 101555). Exact replay gave 0x62af and **10 bags**. The GPU prediction, 33 CPU MITM proposals and the top ten of 1932 absorber trials failed at 101642. On the dupe itself, 104 trials before the first burst yielded one distinct delta and no GPU match to 0xc2c7. A useful next checkpoint is the first five-coin burst with the correct bag population, before optimizing pickup drift. Seed deltas alone proved unreliable.

The banked single-cutscene return at 102428 is 47 frames behind. Splicing there against 102381 diverged in position at 103014 and ended on 91 stars. The v126 RR 105-star splice at 114826 against 114829 began about 309 units away, changed action at 114827 and missed star 106 at 114948. The full suffix ended on 105 stars.

The read-only US DAG contained 1573 edges, 135 chunks and zero seed census rows. Only V089 and V098 had negative post-SL edge deltas against its own baseline. The V089 negative edges start at cf0. The V098 source master_us_120star_wr_128787 has a byte-identical input suffix from 124474 to the incumbent from 124465. The v113 WDW 111256 prefix's last 100 inputs align at 111255 on v135, already one frame behind. The screen covered likely joins. Other combinations remain untested.

## Reproduction from venturi/

Use a new output directory for each run. The driver delegates perturbations and composition to midlevel_0f and gpu_0f_mitm. It uses direct host CUDA and spawned WASM workers. Snow camera taps are input diagnostics only. No VI scoring or sidecar calls are involved.

```bash
W=/workspaces/sm64-combined
B=$W/sm64-AI-binds
S=$B/venturi/runs/ds_swarm/shared_notes
P=$W/sm64-binds/python/.venv/bin/python
G=$B/backbone/.venv/bin/python
R=$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
K=$S/us_v119_m22f_cf4_89star_100604_VERIFIED.m64
A=tools/gpu_matrix/auto_gate_cracker.py
mkdir -p runs/gate-check
export PYTHONDONTWRITEBYTECODE=1 TMPDIR=$PWD/runs/gate-check
export TRITON_CACHE_DIR=$TMPDIR/triton CUDA_CACHE_PATH=$TMPDIR/cuda XDG_CACHE_HOME=$TMPDIR/cache
"$P" tools/gpu_matrix/test_auto_gate_cracker.py
python3 tools/venturi_cli.py verify "$R" --rom us --expect-stars 120 --expect-grand-star
"$P" "$A" census "$R" > runs/gate-check/census.jsonl
"$P" "$A" delays "$R" "$K" > runs/gate-check/delays.jsonl
nice -n 10 "$P" "$A" run "$R" "$K" --join 100626 --at 101650 \
  --targets 0xa83d 0xbce3 --window 83 --gpu-python "$G" --out runs/gate-check/burst
nice -n 10 "$P" "$A" run "$R" "$K" --join 100626 --at 100968 \
  --window 130 --step 4 --gpu-python "$G" --out runs/gate-check/hub
nice -n 10 "$P" "$A" run "$R" "$S/seed_k42_30bags_101628.m64" \
  --join 101650 --at 101653 --window 3 --step 1 --lookahead 16 \
  --gpu-python "$G" --out runs/gate-check/dupe
```

The census has fixed v135 visit boundaries. Only this command modifies a diagnostic timer copy. It writes JSON only. The run command retains the prefix up to --cut (default all), then takes reference inputs from --join. Use --wait-at 100983 --delay N for a single SL delay. The first --at is a reference checkpoint. Subsequent stages use the frame before the next failure. Omit --gpu-python for CPU MITM. The default stage limit is three.

Each stage records trace.json with first differences in candidate coordinates and nearby changed slots. A stage accepts only a controller edit that clears the checked window without action, zone, coin, star, mask or camera-track failure or drift above 25 units. It then replays the whole suffix. The solver stops at an unresolved stage (exit 1). Intermediate input files are diagnostic. A final 120-star Grand Star state with cf4 triggers a separate Frame-0 CLI replay. Only its Grand Star first_hit counts.
