# US v135 SL 100-coin timer inversion

**0 of 22 negative offsets cleared SL in these tests.** No faster Grand Star or new recording. The reference passed an independent power-on CLI replay with 120 stars at 127489 and Grand Star first hit at 128777. The k42 prefix passed the 89-star check at 100490 and ends at 100604. A failed splice here does not rule out other controller inputs.

## What changed

The [previous sweep](ASTRA_SL_AND_GATES_CRACKER.md) inserted neutral inputs at index 100983. At −4 that let act select accept an earlier press. By reference frame 101012 Mario was at (5517, 1760, 443), 11 movement frames ahead. Inserting the wait **before input 100994** preserved (5539, 2024, 443) across all 22 offsets. The k42 entry seed was 0x5d78 except at −20 (0x3f87). The BoB −4 prefix provided a second test with the incumbent castle RNG 0xb03f instead of k42's 0x4c91.

The timer does not shift every first burst by one frame. At −12 the first pop still occurred at 101653. At −1 there was already a pop at 101623. Only −22 first diverged at 101014, when 10 flakes consumed 25 calls versus 5 consuming 10. At −4 the first difference was at 101056, with 10 calls instead of 25. A total RNG delta combines snow and object activity.

## Offset ledger

Frames count consumed inputs. Let R be v135 and K the 100604-input k42 prefix. The exact baseline recipe in every row is `K + R[100626:100994] + neutral × wait + R[100994:]`, with zero-based half-open input slices. Each wait spends part of the 22-frame lead before the course. Only the −22 row spends none. All checks use the original return deadline 102381 plus the net offset. A pass requires L6A2, 91 stars, the same star masks and timer phase requested, with camera bit 4 retained from the join. Every fresh power-on k42 replay remained in L10A1 on 89 stars with camera bit 4 set. No RAM writes were used in these replays.

The middle columns isolate the **timer only** in a diagnostic copy of R at 100626. First RNG and snow-count differences coincide. Δ14 is the single-frame snow call difference at 101014. Snow and total are signed cumulative call differences from 101012 through 101652 inclusive. Bags gives the first difference in active Moneybag count within 101450–101730. Pop means the first recorded Moneybag pop. Coin means the first coin-count mismatch. The last two columns are controller-only k42 results. The hex seed is the required state at 101628 for the observed k42 call schedule through 101652 and six calls before a hypothetical pop at 101653.

| dgt | Wait | First RNG | Δ14 | Snow | Total | Bags | Pop | Coin | Required seed | K coins | SL pass |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---|
| -1 | 21 | 101056 | 0 | -74 | -70 | 101623 | 101623 | 101664 | 0xc5a9 | 18 | No |
| -2 | 20 | 101056 | 0 | -170 | -236 | 101626 | 101654 | 101664 | 0x3d68 | 33 | No |
| -3 | 19 | 101056 | 0 | -287 | -302 | 101627 | 101653 | 101664 | 0xd869 | 25 | No |
| -4 | 18 | 101056 | 0 | -409 | -438 | 101626 | 101654 | 101664 | 0x3ce3 | 28 | No |
| -5 | 17 | 101056 | 0 | -484 | -557 | 101626 | 101655 | 101664 | 0xc5e1 | 14 | No |
| -6 | 16 | 101056 | 0 | -596 | -640 | 101626 | 101654 | 101664 | 0x3ce3 | 33 | No |
| -7 | 15 | 101056 | 0 | -678 | -692 | 101627 | 101653 | 101664 | 0x16f5 | 53 | No |
| -8 | 14 | 101056 | 0 | -755 | -751 | 101624 | 101624 | 101664 | 0xebd0 | 32 | No |
| -9 | 13 | 101056 | 0 | -886 | -931 | 101626 | 101654 | 101664 | 0xa823 | 31 | No |
| -10 | 12 | 101056 | 0 | -979 | -1066 | 101626 | 101654 | 101664 | 0xfe38 | 42 | No |
| -11 | 11 | 101056 | 0 | -1101 | -1230 | 101623 | 101654 | 101664 | 0x7886 | 27 | No |
| -12 | 10 | 101056 | 0 | -1214 | -1231 | 101626 | 101653 | 101664 | 0xa823 | 34 | No |
| -13 | 9 | 101056 | 0 | -1314 | -1405 | 101626 | 101655 | 101664 | 0x8a17 | 30 | No |
| -14 | 8 | 101056 | 0 | -1416 | -1451 | 101626 | 101654 | 101664 | 0x4334 | 31 | No |
| -15 | 7 | 101056 | 0 | -1477 | -1634 | 101626 | 101655 | 101664 | 0x93f4 | 43 | No |
| -16 | 6 | 101056 | 0 | -1623 | -1690 | 101626 | 101654 | 101664 | 0xe5e4 | 20 | No |
| -17 | 5 | 101056 | 0 | -1730 | -1780 | 101626 | 101654 | 101664 | 0x27c4 | 16 | No |
| -18 | 4 | 101056 | 0 | -1822 | -1883 | 101626 | 101654 | 101664 | 0x92e4 | 14 | No |
| -19 | 3 | 101056 | 0 | -1916 | -1983 | 101626 | 101654 | 101664 | 0xc5c9 | 30 | No |
| -20 | 2 | 101012 | 10 | 4503 | 4497 | 101627 | 101653 | 101665 | 0x59fb | 31 | No |
| -21 | 1 | 101013 | 10 | 4380 | 4281 | 101626 | 101655 | 101664 | 0x9d5e | 14 | No |
| -22 | 0 | 101014 | 15 | 4257 | 4210 | 101626 | 101654 | 101664 | 0x6e3d | 49 | No |

The independent BoB prefix cut at 100622 plus 0, 1, 2 or 3 waits gave 41, 55, 27 or 26 coins at offsets −4 through −1. All four failed with 89 stars. Their sampled exit fields matched the corresponding timer-only rows. The read-only US Segment DB and Replay DAG contained negative edges at V015, V029, V031, V036 and V044 before SL against their older baseline. The database uses 7310M and its deltas do not measure improvement against v135. The V015 source led to the BoB test. No tested join reached the point of a full suffix verification.

## The bag count diverges before the pickup

The reference went from 1 to 3 to 5 to 29 active Moneybags over 101625–101628. The timer-only −4 row had 1, 1, 5 and 16. At −1 the lone bag popped at 101623, with 131 non-snow calls that frame versus 37 on the reference. At −22 there were only 12 bags by 101628. Every negative timer-only offset differed in population by 101627. For k42 the first count difference was in 101619–101626. Thus a solver starting at 101628 inherits a different object population even if it can hit the exact RNG.

## Inverting the first pop

The reference has RNG 0x93d6 after 101652. Six calls into the next frame the RNG is 0x45c0 immediately before the first of 15 coin draws. The post-frame value 0xc2c7 is too late. For an observed pre-pop count k, subtract k from the cycle index of 0x45c0 modulo 65114. For an earlier checkpoint also subtract every intervening frame's measured draw count. For example, the timer-only −22 pop at 101654 has k = 4 and needs 0x0484 at 101653 to produce the same draws a frame late. Its parent is already in a different position. Matching draws alone cannot restore pop timing, parent position or subsequent pickup geometry.

The tool records every frame from 100900 to 102400 in reference coordinates. The live traces fold the inserted neutral polls into the menu transition. A private counter page in the pinned diagnostic WASM records non-snow calls and each pop's offset and parent XYZ. Only the timer experiment changes gameplay memory. The CUDA check starts from the measured particles at 101012. The normal snow kernel matched 63,804 active updates across 46 schedules, and the GPU pop-seed routine matched 438 pre-draw seeds. These checks use measured object schedules. They do not predict how changing a seed changes the schedule.

## Controller experiments

* The k42 hub bank at 100816–100968 with stride 4 kept 898 of 1355 edits and produced no nonzero shift. It precedes the wait and applies to all k42 delays.
* The 101552–101652 k42 banks at stride 5 tested 15,950 edits and retained 14,363. The BoB banks at stride 2 tested 7268. Neither set produced an additive one- or two-site match at 101652 for skips 0–15. The observed skips at 101653 were 3, 4 and 6.
* At BoB −1, the 101528–101628 bank retained 3110 of 3606. Targeting reference 0x468f gave 28 predictions and zero exact replays. Inverting the actual shifted schedule instead required 0xc60d at skip 6, a shift of +70. None of the 16 shifted targets had an additive match.
* Moving the BoB −1 checkpoint to 101622, just before the early pop, retained 2133 of 2554 edits. Of 64 MITM predictions, only hit 22 reproduced 0xda59, with seven bags at 101650. Hit 10 yielded 25 bags. Its fresh power-on replay first differed in coins at 101664 and ended with 51 coins, 89 stars and camera bit 4 set. To reproduce, take the BoB cut with three waits. At reference 101486 and 101487 use (0, 110, 8) and (32768, 78, 15). At 101530 and 101531 use (0, 28, 77) and (0, 14, 72). Subtract one for actual input indices.
* A separate BoB −4 pickup check used the stock absorber over 101532–101664 at stride 2. It tested 2445 edits. Among the 32 returned by the worker, the highest coin count at 101720 was 20 versus 42 on R. All ended on 89 stars.
* The early k42 banks used 80 frames at stride 2. Each replayed the first 64 stock MITM proposals through the deadline. Active bag counts at 101650 peaked at 20 versus 29 on R. Six proposals reached 11 coins at 101664. Fresh Frame-0 checks of those six retained camera bit 4, but two had already collected a coin early and none reached 91 stars.

| Offset | Checkpoint | Reference RNG | Exact matches / 64 | Example matching edit | Most exit coins |
|---:|---:|---:|---:|---|---:|
| −22 | 101540 | 0x018b | 25 | 101460 stick Y −1 | 46 |
| −21 | 101533 | 0x198d | 15 | 101465 stick Y −2 | 43 |
| −20 | 101518 | 0x5064 | 18 | 101440 C-down | 50 |

**Partial pickup result at −21.** Use K and one wait as above. Replace reference input 101455 with (0x8000, −11, 70) and 101507 with (0, 44, 59). Those are actual input indices 101434 and 101486. This pair missed the predicted seed but matched coin counts through 101667. It ended on 27 coins. The single wiggle at reference 101499–101500 with pads (0, 66, 55) and (0, 58, 48) matched the predicted seed but lost coin parity at 101665 and ended on 43. The earlier divergence in bag population is the next constraint to address.

## Reproduce from venturi/

Use a new trace directory. The driver uses the stock midlevel_0f worker and MITM. Only replay starts a fresh uninstrumented game per candidate. Its pass flag describes the SL deadline. Any full-run win would still require independent CLI verification.

```bash
W=/workspaces/sm64-combined
B=$W/sm64-AI-binds
P=$W/sm64-binds/python/.venv/bin/python
G=$B/backbone/.venv/bin/python
S=$B/venturi/runs/ds_swarm/shared_notes
R=$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
K=$S/us_v119_m22f_cf4_89star_100604_VERIFIED.m64
M=$S/us_v106_bob_m4f_89star_100970_cf4.m64
A=tools/gpu_matrix/sl_gt_inverse_absorber.py
D=runs/sl-inverse
"$P" tools/gpu_matrix/test_sl_gt_inverse_absorber.py
python3 tools/venturi_cli.py verify "$R" --rom us --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$K" --rom us --expect-stars 89
python3 tools/venturi_cli.py verify "$M" --rom us --expect-stars 89
"$P" "$A" trace "$D" "$R" "$K"
"$G" "$A" gpu "$D"
"$P" "$A" summary "$D" > "$D/summary.jsonl"
"$P" "$A" replay "$D" "$R" "$K"
"$P" "$A" replay "$D" "$R" "$M" --cut 100622
"$P" "$A" solve "$D" "$R" "$K"
"$P" "$A" solve "$D" "$R" "$K" --offset -22 --lo 100816 --at 100968 --stride 4
"$P" "$A" solve "$D" "$R" "$M" --cut 100622 --stride 2
"$P" "$A" solve "$D" "$R" "$M" --cut 100622 --offset -1 --lo 101528 --at 101628 --stride 1
"$P" "$A" solve "$D" "$R" "$M" --cut 100622 --offset -1 --lo 101528 --at 101628 --stride 1 --observed
"$P" "$A" solve "$D" "$R" "$M" --cut 100622 --offset -1 --lo 101482 --at 101622 --stride 2
"$P" "$A" replay "$D" "$R" "$M" --cut 100622 --bank "$D/bank100622_101482_101622_-1.json" --hit 10
"$P" "$A" solve "$D" "$R" "$K" --offset -22 --lo 101460 --at 101540 --stride 2
"$P" "$A" solve "$D" "$R" "$K" --offset -21 --lo 101453 --at 101533 --stride 2
"$P" "$A" solve "$D" "$R" "$K" --offset -20 --lo 101438 --at 101518 --stride 2
"$P" "$A" replay "$D" "$R" "$K" --bank "$D/bank100604_101453_101533_-21.json" --hit 62
```

## Separate VI check

The v135 VI movie and its matching deterministic viewer cache had 182 lag VIs at JRB V055 and 452 at DDD V029. An initial JRB C-up at 76371 failed exact conversion. The DDD input at 41773 failed the camera-mode guard. The following four-visit composite passed the gameplay, camera and Frame-0 checks. With a fresh EEPROM home, one neutral boot poll, timer alignment and `"deterministic": true`, total VIs stayed at 267163. V023, V029, V031 and V055 each changed by 0 VI. No export. This measures one accepted batch.

```bash
C=$W/sm64-viewer/frontend/public/delta/vi_us_vi.json
U=$S/us_v135_cf4_120star_128779_nosave_VI_WR.m64
"$P" tools/vi_composite_mine.py "$C" --movie "$U" --out "$D/vi.m64" \
  --tap V029:42622:C_DOWN --tap V055:76341:C_DOWN \
  --tap V031:45574:C_UP --tap V023:29993:C_UP
```
