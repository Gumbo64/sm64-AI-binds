# US TTC inverse launch and ascent measurements

## Result

No new record. The v135 US baseline passed Frame-0 verification at Grand Star
**128,777**, with 120 stars and one trailing input. No candidate was placed in
shared notes. All seed and geometry substitutions below are diagnostic only.

The v135 input SHA-256 is
`15061939f8588e763f61448793122614a928c23026c5a7cd7398fd7756516fc0`.
The four IL filenames and diagnostic seeds come from `tools/ttc_pendulum_probe.py`.
Frame F means state after F inputs. IL pad 3 aligns to K = a1 − 17.

## Continuous US WASM census

Each row starts from the unedited v135 snapshot at K. Only the diagnostic
entry RNG changes. The IL inputs stay fixed. The first filter admits (42,0)
and (42,5). The second requires acceleration 13 and combined delay at most 5.
The roll column requires 4573 at the IL's fixed +122 launch. Contact requires
the IL action and exact float32 XYZ at +135 or +148. The star column counts
the expected star total at the IL grab frame among timing survivors.

| Visit | a1 | Entries | First filter | Timing | Roll | Contact | Star | Grab |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| S5 | 123983 | 65114 | 11108 | 3842 | 117 | 2 | 1 | +201 |
| S2 | 123381 | 65114 | 11064 | 3790 | 223 | 1 | 1 | +174 |
| S1 | 122792 | 65114 | 11195 | 3797 | 110 | 13 | 1 | +157 |
| S4 | 122079 | 65114 | 11222 | 3864 | 234 | 20 | 1 | +283 |

The only on-time entries in the screened branch were the original IL seeds.
These raw seed values are diagnostic witnesses. The last column uses the
cube call for S1/S4 and the last pre-contact cog call for S2/S5. Call offsets
within those IL frames were 5 at +40, 2 at +128 and 3 at +113 respectively.
The offsets change with the earlier objects' draw costs.

| IL | K | Before draw 1 | Before draw 2 | Before gate draw |
|---|---|---|---|---|
| S5 | 0x8783 | 0x44dd | 0x939b | 0xe803 |
| S2 | 0x012d | 0x6ab9 | 0xeeb7 | 0x2ae0 |
| S1 | 0x1c38 | 0xd9f5 | 0xb687 | 0x193d |
| S4 | 0xf926 | 0x5271 | 0xa0fd | 0x3ce2 |

S5's two contact entries were 0x8783 and 0xf7ea. Only 0x8783 collected
the star on time. Its pre-call pendulum seeds were 0x44dd and 0x939b.
The live K index was 26119 and the IL index was 35153, a gap of 9034 RNG
calls. Changing in-level inputs also changes the schedule. The counts do
not bound the results of other input sequences.

## Why the three seeds need object state

* `bhvTTCPendulum` at slot 11 consumes a draw for acceleration (42 if the
  result is divisible by 3, otherwise 13), then one for the delay branch.
  Odd means zero. Even consumes a third draw and gives 5 + floor(30u/65536).
  At +63, slots 8–10 draw first. At +99+d1 only earlier fast pendulums with
  that same delay redraw. The GPU advances by their variable call costs and
  checks the predicted fields against every recorded first and eligible
  second draw. The 42/13 law permits +117 and +122 within the requested
  limit. +120 would require a delay sum of 3. +117 misses the fixed IL input
  timing. The 42/42 branch has a different roll sequence and is excluded.
* All four ILs use `bhvTTCRotatingSolid` (0x7fc100), slot 5 at
  (−1314, −2892, 1353). Its +40 draw gives 5 + 20(u mod 7). Dwell 65
  puts the cube five 1200-unit steps into its second turn at +135, roll
  22384. The live S5 and S2 forced-launch comparisons already had this
  phase, hiding the earlier condition. S1 and S4 diverged here. Transferring
  slot 5 alone restored those contacts.
* At +148 S5 and S2 depend on `bhvTTCCog` (0x7fc200), slot 31 at
  (954, −1627, −1448). Speed approaches the target by 50 per active update.
  On arrival it draws 200(u mod 7) times the sign from the next draw
  (positive at or above 32767). The current speed advances yaw. The pause
  freezes +136 through +138. The S5 IL last redraw is +113 at yaw 14800,
  speed 800, with 32 updates left. S2 is +128 at yaw 28800, speed 0, with
  17 updates left. Both draw −1000, reaching yaw 14000 and 21150 respectively.
  The last-draw inverse excludes targets that redraw again before contact.
  An exhaustive one-frame yaw sweep accepted 276/4096 bins for S5 and
  1/4096 for S2.
* Transferring only slot 31 into the forced S5 replay matched +148 but
  diverged at +149. Transferring slots 31 and 32 together postponed divergence
  to +178. With just the first gate transferred, S2 diverged at +173, S1 at
  +148 and S4 at +173. These are separate contact constraints.

The decomp sources are the US `sm64-port/src/game/behaviors/ttc_*.inc.c`
files for pendulum, rotating solid and cog, plus `obj_behaviors_2.c` and
`src/engine/behavior_script.c`. Slot numbers are specific to these snapshots.

## Live steering

On a temporary input-only S5 IL splice, `midlevel-0f mine` with step 1,
`walkdust,stick1,wiggle2` and transfer rows found two hub shifts (±4 calls)
in [123840,123966), one shift in [124022,124045), and none in
[124046,124081). The later +122 window on this failed splice had left TTC
and was discarded. Replaying the banks produced six distinct +62 seeds.

Composing individual walkdust sites through the existing `midlevel_0f`
replay composer retained nine distinct +62 states, all cf=4. Only index
26438 gave (42,0), followed by (42,0). No IL launch survived. The composer
deduplicates by RNG, so these trials cannot rule out other movement states.
The next useful test would be to vary the earlier S2 exit while preserving
the S2 star and measure reachable K states before attempting another splice.

## Reproduction from venturi

```bash
B=/workspaces/sm64-combined
P=$B/sm64-binds/python/.venv/bin/python
G=$B/sm64-AI-binds/backbone/.venv/bin/python
W=$B/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
D=$(mktemp -d)
T=tools/gpu_matrix/ttc_inverse_trace.py
S=tools/gpu_matrix/ttc_inverse_launch_screen.py
python3 tools/venturi_cli.py verify "$W" --rom us --expect-stars 120 --expect-grand-star
"$P" "$T" "$W" "$D"
"$P" "$T" "$W" "$D" --yaw
"$P" "$T" "$W" "$D" --steering
for star in S5 S2 S1 S4; do
  "$P" "$T" "$W" "$D" --census "$star" --workers 8
  "$G" "$S" --verify "$D" --census "$D/$star.csv" --out "$D/$star.npz"
done
OMP_NUM_THREADS=2 "$G" tools/gpu_matrix/test_ttc_inverse_launch_screen.py
```

The RTX 4080 matched all 65,114 independent draws for each of +21 (cog),
+40 (cube), +63 and +99 (pendulum), plus both 4096-bin contact sweeps.
These are isolated transition checks. The trajectory and collision oracle
is US WASM. The GPU does not simulate the entire level from an entry seed.

The NPZ stores raw pre-call seed sets `first_d`, `second_d`, allowed delay
`pairs`, and gate sets keyed by star. S1/S4 use the cube draw. S2/S5 use
the final cog draw conditional on the listed IL state, and also need the cube.
The local Cartesian products describe independent call sites. The optional
`joint` rows are (K seed, pre-draw 1 seed, pre-draw 2 seed) for actual
contact matches. A K seed identifies the full geometry history for fixed
pads. There is no single history-independent pre-ascent seed.
