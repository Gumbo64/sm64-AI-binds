# US SL Meadow on k=42

**First 88 coins at f101790.** This misses the strict cutoff by one input. It improves the v132 split by two inputs, with no demonstrated SL exit or full-game gain. Frame F is the state after F inputs. The pad in row F has movie index F−1.

## Evidence

The shared directory is `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/`.

* `astra_k42_inverse_c88_101790_cf4.m64` has SHA-256 `9e7fb79995321bb77ab200170b7e15fea2411b1ccf251d0b3632e7dec8b004f3`. The first 101628 inputs match the seed. The first 101741 match v132. Every button word matches v132. Only sticks changed. Replaying the steering plan produced identical bytes.
* Frame-0 US CLI verification passed with zero RAM edits. The 89th star first hit at f100490. The coin counter separately reads 87 at f101789 and 88 at f101790. The shell is on the ground in L10A1 at (−2440.810, 1121.591, −3395.422), forward speed 57.849, yaw −29617, RNG 0x91ed, cf 5. Every measured harvest frame has cf & 4 set. A second verified prefix, `astra_k42_inverse_c88_101791_cf4.m64`, reaches 88 one tick later.
* `astra_k42_inverse_frames.jsonl.gz` contains every measured row for WR (`r`, 101645–101810), unmodified WR suffix on the seed (`transfer42`, 101628–101880), v132 (`k`, 101628–101792), inverse hops (`inv42b`, same range), and the delivered sweep (`w790`, 101628–101790). Each row includes buttons and axes, camera and intended yaw, Mario position, velocity, forward speed, action, RNG, counts and pool slots. Bag fields include XYZ, vertical speed, action, timer and oMoneybagJumpState. Moving yellow coins with timer 1 are newborns. Parent slots are local to that burst and may be reused.

| First event | v135 WR | v132 k=42 | Delivered |
|---|---:|---:|---:|
| Landing with 29 bags | 101650 | 101628 | 101628 |
| First five-coin burst | 101653 | 101632 | 101632 |
| Burst 27 | 101725 | 101741 | 101741 |
| 88 coins | 101778 | 101792 | 101790 |
| 100 coins | 101943 | | |
| Star 90 | 102047 | | |
| Star 91 | 102267 | | |
| Castle L6A2 | 102381 | | |

The WR verifier reports Grand Star first_hit **128777**, with one trailing input. A 22-input improvement would require 128755 by that convention. The timer trials in [the gate report](ASTRA_SL_AND_GATES_CRACKER.md) start from separate incumbent states. An altered SL exit still needs continuous replay with its own RNG and camera.

## Where the lead goes

Subtract 22 from the WR column to compare aligned states. The WR has 24 bags in hop state 0, four in 1 and one in 4 at landing. All 29 k=42 bags are in state 0. One frame later 27 k=42 bags are in 1 and two in 4. The WR already has one dying bag (action 5). The smaller k=42 horizontal RMS (108.44 versus 111.70) hides a timing difference.

| WR frames inclusive | Stick and A | Observation |
|---|---|---|
| 101645–650 | (−3,−98), A up | Air brake 10.864 → 2.099 at yaw 3900. k=42 lands at 2.124. |
| 101651–664 | Same through 661, (32,−103) at 662, (−7,95) at 663–664 | Turn and accelerate to 15.433. First aligned yaw mismatch at k=42 f101640. First coin discrepancy at f101642, 10 versus 11. |
| 101665–669 | Hold A five ticks, (−7,95) for three, (15,−50) for two | Take off at locked yaw −14559. Speed drops to 11.403. |
| 101670–683 | (15,−50) through 671, (−102,76) through 675, (−44,89) through 681, (−125,102) through 683 | Release at 670 quarters rising speed. A taps at 677 and 683. Touch down at 683 at 10.009 with 21 coins and 15 bags. k=42 has 17 and 19. |
| 101684–700 | (−125,102) through 687, then (28,104). A only at 688, 692, 700 | Second jump locks yaw −6367. Release after one tick. Land at 28.164 with 32 coins and ten bags. k=42 has 22 and 14. |
| 101701–778 | Ground sweep | WR passes (−2432,−3773) at 725, (−2837,−3743) at 737, (−2602,−3266) at 749, (−2050,−3501) at 762 and (−2065,−4335) at 778 in XZ. |

The exact burst frames below omit the common 101000 prefix.

```
WR    653 654 657 660 662 663 664 665 668 669 672 675 679 682 685 688 691 696 699 701 704 707 708 716 719 722 725
k42   632 635 638 639 642 647 650 653 656 659 662 665 668 674 677 679 682 694 695 698 703 706 727 735 736 738 741
```

v132 and WR use identical aligned pads from k=42 landing through f101714. The 21-tick gap before burst 23 includes their first steering difference at f101715. The 109 versus 72 ticks between first and 27th bursts explain the lost lead. Continuing the WR directly gives 63 coins at f101756, 65 at f101789 and 67 at f101880.

## Inverse controls and checks

The RTX 4080 audit compares each step with the next WASM observation using the prior camera yaw, ROM trig tables, four quarter steps and the meadow triangle. Float comparisons use the raw 32 bits. All 133 WR steps from 101645 to 101778, 164 v132 steps from 101628 to 101792 and 162 delivered steps from 101628 to 101790 matched position, velocity, forward speed, yaw, intended direction and power, and ground/air state. This check assumes the measured floor, no wind or walls and a normal shell rider. Camera, bag AI, object order and coin physics still come from WASM.

* **Hop test.** Project displacement to the future median action-2 bag onto the fixed air yaw. For horizon h and forward distance d, request acceleration 2(d/h−v)/(h+1), compensate 0.35 drag, divide by 1.5 and pair with lateral distance divided by 10h. Clamp the vector and invert the quadratic stick magnitude. For h=1…12 the predicted bag-frame overlaps were 588, 598, 602, 607, 609, 609, 610, 610, 610, 610, 606, 606. The first maximum (7) still left 14 bags at the second landing with only 18 coins versus 22. Replaying the old tail reached 35 at f101792. Frozen bag tracks cannot predict changed interactions.
* **Pre-pop test.** Stick-only midlevel-0f tested 1200 changes and preserved 1145 under its endpoint test. Twelve retained options produced nine distinct RNG shifts. At the landing seven retained 29 bags, none tighter to two decimals. Two compressed 28 bags to 0.39 RMS. With the WR suffix all twelve scored 44–52 at f101789. No camera mutations or seed pokes.
* **Sweep.** Starting at 58 coins on f101741, project six offsets to the v132 ground heading. The six intervals start at input indices 101741, 101747, 101752, 101755, 101760 and 101770. Plan 1 uses +1152, +256, +1280, −128, +1792 and +2048 yaw units. Convert relative to live camera yaw at full magnitude. The fixed 9⁶ tensor grid uses v132 and straight coasting observations of the root coins, one pickup per tick, oldest first. The estimates omit new spawns and interaction conflicts. In WASM burst 28 occurs at f101748. None of its five coins disappears before the endpoint. The sweep reaches 68 at 760, 72 at 770, 85 at 785, then misses pickups at 787 and 788. Slot 204 is still about 151 units away at 787 against a 137-unit radius. Slot 126 at 784 is already about 134 units away. An earlier inward turn risks losing it.

## Venturi follow-up

Keep the existing `Coins::ShellMeadowSweep` weights (20 below 20 coins and 26 on the relevant 20–99 coin rows of `star120_us.json`). No atlas or Rust changes here. Test a full-speed heading adjustment during the scoop, using a projected pickup one tick ahead and checking the preceding coin still fits. Gate it on the remaining live coin supply and few bags. During hops, score distinct collectible ticks and the landing heading along with bag contact. The five-tick then one-tick A holds are useful test cases. The failed median controller argues against imposing them universally. The delivered split is about 1,012 horizontal units from the WR 88-coin position, so check progress to the next reds before promoting it.

## Reproduction from venturi/

Use a fresh output path for play. Local trace JSON includes geometry and trig tables and should stay outside git.

```bash
w=/workspaces/sm64-combined
d=$w/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
t=$w/sm64-AI-binds/backbone/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
f=tools/gpu_matrix/sl_shell_inverse_planner.py
k=$d/us_v132_m22f_k42_c88_101792_VERIFIED.m64
r=$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
s=$d/seed_k42_30bags_101628.m64
o=$(mktemp -d)
$t tools/gpu_matrix/test_sl_shell_inverse_planner.py
$p $f trace $rom $r 101620 102400 $o/wr.json
$p $f trace $rom $k 101590 101792 $o/k.json
$p $f trace $rom $k 101741 101792 $o/coast.json --coast 101741
$t $f audit 101645 101778 $o/wr.json
$t $f audit 101628 101792 $o/k.json
python3 tools/venturi_cli.py midlevel-0f mine $s --rom us --from 101590 --to 101628 --eval-at 101628 --step 1 --modes stick1,wiggle2 --workers 1 --out $o/bank.json
$p $f trace $rom $s 101628 101880 $o/transfer.json --guide $r --bank $o/bank.json
$t $f hop $o/k.json $o/hop.json
$p $f trace $rom $k 101628 101792 $o/inverse.json --hop $o/hop.json
$t $f sweep $o/k.json $o/coast.json $o/plans.json
$p $f play $rom $k $o/k.json $o/plans.json $o/out.m64 --index 1
python3 tools/venturi_cli.py verify $o/out.m64 --rom us --expect-stars 89
$p $f trace $rom $o/out.m64 101628 101790 $o/live.json
$t $f audit 101628 101790 $o/live.json
```
