# Fable Beyond-7310M Playbook — Post-SL "Zero-Stitching" Audit (US `128,778f` WR)

Branch `fable/beyond-7310m-atlas-strats` (on `master a684ccc`), 2026-12-13.
Reference: `runs/ds_swarm/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64` (`128,778f`, `-30f` vs `7310M`).

**No new `.m64` is claimed here and no search was launched** (the CPU was reserved). Everything below is
measured by read-only WASM replays of the WR, `7310M` and the four 2026 TTC ILs. Where a result needed a
RAM poke it is marked **DIAGNOSTIC** and is never an output. Reproduce with
`tools/ttc_pendulum_probe.py` (new, section 7).

## 0. Headlines

1. **Post-SL the WR is `7310M` verbatim except two visits.** Level-by-level frame counts from
   `f112,953` on are identical apart from RR:S1 (`544 -> 540f`) and WMotR (`1226 -> 1205f`). Every other
   post-SL visit, hub hop and Bowser 3 is frame-for-frame the 2018-era line.
2. **New: the TTC launch law.** The pendulum next to the TTC spawn (`obj[11]`, pivot `937,-3867,-1041`)
   is the *reflector* of the pedro-spot BLJ launch, so the launch frame of every post-100c TTC star is
   fixed by two random draws: `launch = 117 + delay1 + delay2` (frames after the L14A1 entry). It fits
   8/8 replays exactly (WR `125/124/123/123`, ILs `122/122/122/122`) and is confirmed by pokes.
3. **Two earlier notes are wrong, and the correction makes TTC tractable.** The WR does *not* open on
   slow `13.0` pendulums (it draws `42.0` in all four visits; the old read was taken before the first
   redraw), and the ILs are *not* whole-visit exact-seed needles: with only the two `obj[11]` draws
   forced, all four IL splices run bit-exact at the live seed until `+135` / `+148`.
4. **The draws are re-rollable inside the level.** Mario's walking dust consumes RNG (398/400 seeds give
   different draws for WR pads vs neutral pads), and `midlevel-0f mine --modes walkdust` finds 0f toggle
   sites in the 8 walking frames before the first draw in 7 seconds.
5. **Engine + atlas:** `TTCPendulumAccel` gets a `launch` field (exact pendulum simulation, unit-tested
   against the 8 measured launches); the old 2-value accel field read `2/2/2/2` on every WR visit and
   could not see the frames the ILs gain. `star120_us.json`: dead lenses `41 -> 27`, loops
   `755 (1.00%) -> 742 (0.98%)`, `RngLens` dead/flicker `0/0`, audit PASS.
6. **Bowser 3 is at its floor for the chosen bombs:** a spin-alignment model reproduces the WR's
   `37/37/40f` holds exactly and shows why every alternative bomb loses (section 4).

## 1. Post-SL ledger (measured, WR vs `7310M`)

| Segment (WR frames) | WR | `7310M` | Note |
|---|---:|---:|---|
| RR:100c + S6 `f112,997..115,066` | 2070 | 2070 | RNG needle (`0/32` seeds, first divergence `f113,336`) |
| RR:S2 `f115,384..116,124` | 741 | 741 | carpet-cycle gated (3 proven 1f gates, `REPORT_RR_MACRO_REVOLUTION.md`) |
| RR:S4 `f116,442..116,869` | 428 | 428 | `4/8` seeds |
| RR:S1 `f117,187..117,726` | 540 | 544 | **-4f banked**; 3 pole regrabs = `3 x 12f` forced `GRAB_POLE_SLOW` |
| RR:S3 `f118,044..118,718` | 675 | 675 | `8/8` invariant |
| RR:S5 `f119,036..119,396` | 361 | 361 | `8/8` invariant |
| TTC:S3 `f119,762..120,029` | 268 | 268 | no BLJ ladder |
| TTC:100c + S6 `f120,341..121,767` | 1427 | 1427 | opening already IL-optimal (`(42,0),(13,5)`, launch `+122`) |
| TTC:S4 `f122,079..122,480` | 402 | 402 | launch `+125` (IL `+122`) |
| TTC:S1 `f122,792..123,069` | 278 | 278 | launch `+124` (IL `+122`) |
| TTC:S2 `f123,381..123,671` | 291 | 291 | launch `+123` (IL `+122`) |
| TTC:S5 `f123,983..124,302` | 320 | 320 | launch `+123` (IL `+122`) |
| WMotR `f124,573..125,777` | 1205 | 1226 | **-21f banked**; grab floor tied by 5 runs |
| BitS `f126,202..127,669` | 1468 | 1468 | `8/8` invariant |
| Bowser 3 `f127,670..128,778` | 1109 | 1109 | `8/8` invariant; section 4 |
| Hub hops RR `273f x5`, TTC `267f x5`, `321/270/424f` | = | = | uniform, searched to `+0f` earlier |

Seed-invariance classes are from `REPORT_v100_us_post_sl_map_and_hunt.md` (not re-measured).

## 2. Discovery: the TTC pendulum is a reflector, and it sets the launch frame

Every post-100c TTC star uses the same opening (frames are relative to the first L14A1 frame `a1`;
the pendulum's `oTimer` is `rel + 1`):

| rel | event |
|---|---|
| `+0..+38` | forced spawn fall + landing (`0x1924`, `0x1325`); first controllable frame `+39` |
| `+63` | **draw 1**: `obj[11]` finishes its spawn swing (`6500 -> -6812`, always `13.0`) and redraws accel (`42.0` p=1/3) and delay (`0` p=1/2, else `5..34`) |
| `+63..+80` | dive onto the bob (moving floor `y -4526..-4406`), hop to the static platform `y=-4546` |
| `+81..+98` | long jump into the pedro spot `(505,-4407,-721)`; it arrives with `fv -1.2..-1.5` in every replay |
| `+99+d1` | **draw 2**: the bob reaches its positive extreme (`6796`) and redraws (`13.0` p=2/3) |
| `27f` | BLJ ladder, `fv -1.5 -> -629.6` (one BLJ per 2 frames, x1.475) |
| launch | Mario leaves backwards at `fv -617`, hits the bob as a wall at `(1049,-4411,-1248)` -> `ACT_BACKWARD_AIR_KB`, `fv +598` -> hyperspeed ascent |

The launch only works when the bob is back at **roll `4573`** on its return swing (18 frames into a
`13.0` swing, 10 into a `42.0` one):

```
launch_rel = 99 + delay1 + delay2 + 18      (draw 1 = 42.0, draw 2 = 13.0)   = 117 + d1 + d2
           = 99 + delay1 + delay2 + 10      (42.0 / 42.0)                    = 109 + d1 + d2
```

| Visit | `a1` | draw 1 | draw 2 | predicted | measured launch | landed on spot | star | IL: draws / landed / launch / star |
|---|---|---|---|---:|---:|---:|---:|---|
| TTC:S4 | `f122,079` | `42.0`, 0 | `13.0`, 8 | 125 | **+125** | +99 | +287 | `(42,0),(13,5)` / +95 / +122 / +283 |
| TTC:S1 | `f122,792` | `42.0`, 0 | `13.0`, 7 | 124 | **+124** | +98 | +161 | `(42,0),(13,5)` / +96 / +122 / +157 |
| TTC:S2 | `f123,381` | `42.0`, 6 | `13.0`, 0 | 123 | **+123** | +95 | +178 | `(42,0),(13,5)` / +95 / +122 / +174 |
| TTC:S5 | `f123,983` | `42.0`, 6 | `13.0`, 0 | 123 | **+123** | +95 | +204 | `(42,0),(13,5)` / +93 / +122 / +201 |
| TTC:100c | `f120,341` | `42.0`, 0 | `13.0`, 5 | 122 | **+122** | +95 | n/a | (already the IL configuration) |

So the ILs' `-4/-4/-4/-3` splits as `-3/-2/-1/-1` **at the launch** (pure pendulum draws) plus
`-1/-2/-3/-2` on the ascent.

**Confirmation by poke (DIAGNOSTIC, `ttc_pendulum_probe.py reflect`).** IL pads, IL seed, only the
return-swing draw overwritten at `+99`: Mario still leaves the spot at `+122` in every case (the launch
is input-chosen), but with the bob anywhere else (`13.0`/delay 0, 2, 10; `42.0`/delay 0, 12) he flies
through to `(1443,-4411,-1640)` instead of reflecting and the star is lost. With delay 3 (roll `4066`
at launch) he still reflects, but 108u earlier at `(941,-4407,-1144)`. The usable window is therefore
about roll `4066..4573` (3 frames on a `13.0` swing); only the `4573` frame is proven end to end.

**Why this matters.** The ladder takes 27 frames, so `launch >= landed + 27`. With the best known
landing (`+93`, IL S5) the earliest usable launch is `+120`. Draw outcomes and what they buy:

| draws | launch | landing needed | per-roll probability | status |
|---|---:|---:|---:|---|
| `(42,0),(13,5)` | +122 | <= +95 | 0.19% | IL-proven on all four stars |
| `(42,5),(13,0)` or `(42,0),(42,13)`, ... | +122 | <= +95 | ~0.3% combined | same launch, different bob timing (unexplored) |
| `(42,0),(42,11)` | +120 | <= +93 | 0.09% | needs IL-S5-class landing; unexplored |
| `(42,0),(13,0)` | +117 | <= +90 | **5.6%** | needs a landing 3f faster than any known; unexplored |
| `(42,0),(42,0)` | +109 | <= +82 | 2.8% | physically out of reach (first control is +39) |

A 400-seed census (`ttc_pendulum_probe.py census --stars S5`, DIAGNOSTIC seeds, WR pads) measured
`P(launch <= +117) = 11.7%`, `P(<= +122) = 12.8%`, and 66% of seeds draw a slow first swing.

**The draws are an in-level outcome.** In the same census the RNG is identical for WR pads and neutral
pads at `+40` (400/400) and different at `+62` (398/400): Mario's walking dust burns 4 calls each time
it spawns. `midlevel-0f mine <WR> --rom us --from 124022 --to 124046 --modes stick1,wiggle2,walkdust`
returns 5 sites / 4 distinct RNG shifts with `<= 0.2u` drift in 7s. The hub is not the only lever, which
is why the earlier hub-tap censuses (`0/1432`, `0/205`) found nothing: they kept the WR's in-level pads,
which are tuned to the WR's own two draws.

**What still blocks a verbatim IL splice.** `ttc_pendulum_probe.py force`: IL pads at the live seed with
only the two draws forced reach the spot and launch at `+122` in all four visits, then diverge at a
second random object: S4/S1 at `+135` near `(-1521,-2933,1185)`, S2/S5 at `+148` near
`(961,-1781,-1276)`. So each visit is **two draws + one ascent gate**, not a 65,114-seed needle.

## 3. Engine + atlas changes on this branch

**Engine (`v136`, 3 unit tests, `objective-scattershot` 252 passed / `obrrt-core` 27 passed):**
- `core/src/read.rs`: `Obj::value` of `bhvTTCPendulum` now packs
  `sign(vel) * (accel + 100*delay + 10000*|vel/accel|)`; `|value| % 100` is still the accel.
- `scattershot/src/objectives/lenses120.rs`: `TTCPendulumAccel` gains an optional `launch` field
  (`launch_step`, `launch_base 116`, `launch_max_tier 8`, `reflect_roll 4600`, `launch_min_timer 64`,
  `launch_max_timer 140`). `pendulum_launch_timer()` steps `bhv_ttc_pendulum_update` exactly; the tests
  assert the measured launches (`oTimer 126/125/124/124` WR, `123` ILs). At most 9 values, no grid,
  silent before the first redraw and after `oTimer 140`.

**Atlas (`engine/atlases/star120_us.json`):**
- `TTCPendulumOpening`: `slot 11`, `launch_step 1`.
- `TTCPedroBljLow` (new `Lens`, 120u sphere, `speed_step 8`, <= 13v): gradient across the first 12
  ladder frames, where `TTCBLJLens` (`speed_step 40`) has one bucket.
- TTC directive rule for the post-100c single-star visits (`min_stars 114`, `TTC:6 + TTC:7` owned):
  zero the red-coin/100c directives, down-weight `Platform::Board/Ride` and `Pole::Climb` (measured
  `tried >= 20 / met 0` in four S5 runs), raise `Tech::Blj`, `WallKick::Climb`, `Star::Collect`.
- Removed 14 lenses that have 0 active frames on the WR and belong to no line the route uses
  (`CourtyardChaseYaw`, `Bowser1Fight` (level 30 is never visited), `WFHoot`, 6 `CannonFire`,
  5 `CannonFlight`). The RR/WDW cannon and squish lenses were left in place.

| `audit-atlas` vs the WR | before | after |
|---|---:|---:|
| validation | PASS | PASS |
| root fallthrough | 0f | 0f |
| controllable loops | 755 (1.00%) | 742 (0.98%) |
| non-Stage lenses | 312 | 299 |
| `[DEAD]` | 41 | 27 |
| `[FLICKER]` | 22 | 22 |
| `RngLens` dead / flicker | 0 / 0 | 0 / 0 |

The "after" column was produced with an `atlas_audit` built from this branch (the main checkout's binary
does not know `launch_step`). On the WR the new field takes 2 values (tier 2 before draw 2 in S4/S1,
tier 8 otherwise), +1 bucket in total; an IL-parity state would be tier 7.
**Not done:** the 22 flickering lenses (`RRCarpetNear/Ride`, `RRPoles`, `RRCarpetBlj`, `UpstairsToads`,
`WDWPaintingHeight`, ...) are unchanged.

## 4. Bowser 3: spin-alignment model (floor check, no claim)

`act_holding_bowser` adds at most `0x80` of `angleVel` per frame after 2 dead frames, and the throw
needs `|angleVel| >= 3858` (`swingSpd > 90` -> x2.5). That is 33 hold frames minimum, by which time Mario
has turned `63,488` units. The release yaw must point at the bomb, so with
`d = bomb_dir - grab_yaw`: `hold = 33 + ceil(((d mod 65536) + 2048) / 4096)` (mirror for the other spin).

| Throw | grab pos / yaw | bomb used | `d` | model | WR |
|---|---|---|---:|---:|---:|
| 1 `f127,963` | `(30,-702)` / `0x2bed` | 6 `(2123,-2912)` | +13,614 | 37 | **37** |
| 2 `f128,104` | `(-34,-105)` / `0x6aac` | 10 `(-2122,-2912)` | +12,131 | 37 | **37** |
| 3 `f128,247` | `(211,199)` / `0x9950` | 7 `(3363,1121)` | -25,833 | 40 | **40** |

That is `4 + 4 + 7 = 15` alignment frames. The model also says why they stay: a bomb dead ahead costs 1
frame, but in throws 2 and 3 the dead-ahead bomb is the one Bowser just exploded (he is caught mid-air
flying back from it), and in throw 1 the dead-ahead bomb 7 is 755u farther. Flight time rose about 1
frame per 45u across the three WR throws (`29f/3044u`, `34f/3284u`, `39f/3498u`), so +755u costs far
more than the 3 spin frames saved. Throw 3 could use bomb 9 (hold 37, -3f) but it is 406u farther
(about +9f). **Only open lever:** Bowser's yaw at the first grab (he is still walking toward Mario at
`f127,930`); the bound is -4f and it costs turn time, so this is low EV.

## 5. Top 10 micro-stage targets (ranked by EV x stitching cost)

Prerequisite for 1-5: merge this branch and rebuild (`doctor --fix`) so the `launch` field exists.
All commands run from `venturi/`; add `--dry-run` first. `WR=runs/ds_swarm/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64`.
Seeds are cut at the first controllable frame (`a1 + 39`) so both draws are inside the search.

**Order matters:** each TTC visit is an RNG needle for its own inputs (`0/8` seeds), so changing visit
N invalidates visits N+1.. until they are re-solved. WMotR, BitS and Bowser 3 are `8/8` invariant.
Work **backwards**: S5 first (its gain cascades for free), then S2, S1, S4.

| # | Target | Window | Why frames exist | Est. | Stitching |
|---|---|---|---|---:|---|
| 1 | **TTC:S5 launch + ascent** | `[f124,022..f124,187]` | launch `+123 -> +122` needs `(42,0),(13,5)`; IL ascent is 2f faster | -3f | **none** (WMotR/BitS/B3 invariant) |
| 2 | **TTC:S2** | `[f123,420..f123,559]` | launch `+123 -> +122`; IL ascent 3f faster | -4f | re-solve S5 at the new seed |
| 3 | **TTC:S1** | `[f122,831..f122,953]` | launch `+124 -> +122`; landing `+98 -> +96` | -4f | re-solve S2, S5 |
| 4 | **TTC:S4** | `[f122,118..f122,366]` | launch `+125 -> +122`; landing `+99 -> +95` | -4f | re-solve S1, S2, S5 |
| 5 | **TTC launch frontier** (any of 1-4, and TTC:100c `[f120,380..f120,463]`) | opening only | `(42,0),(13,0)` is a 5.6% roll and launches at `+117`, if the spot is reached by `+90` (best known `+93`: 5f forced landing lag on the platform + 11f long jump) | up to -5f more per visit (speculative) | as above |
| 6 | TTC ascent gate only | S4/S1 `+135`, S2/S5 `+148` | the only RNG object between the launch and the IL ascent | part of 1-4 | n/a |
| 7 | RR:S5 / RR:S3 polish | `[f119,036..119,396]`, `[f118,044..118,718]` | `8/8` invariant, `7310M` verbatim, never beaten; no pocket identified | 0..-2f | none within RR, then TTC chain |
| 8 | Bowser 3 throw-1 grab yaw | `[f127,930..f128,000]` | 4 alignment frames (section 4) | <= -4f, likely 0 | none |
| 9 | WMotR earlier-route change | `[f124,573..f125,646]` | grab floor `f125,671` tied by 5 runs for the current upwarp | unknown | none |
| 10 | RR:100c coin economics | `[f113,126..113,241]`, `[f114,589..114,722]` | the 4-coin ring costs ~115f (incl. 16f ledge climb); the last 5 coins cost ~107f (PU hop + 39f Chuckya pickup + 24f heavy throw) | unknown, needs a coin-route solve | RR needle + all of TTC |

Commands (targets 1-4; the guide is the WR itself, the lens supplies the launch lanes):

```bash
# 1. TTC:S5  (117 -> 118 stars)
python3 tools/venturi_cli.py slice $WR --rom us --frames 124022 --out runs/fable_ttc/prefix_s5_124022.m64
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed runs/fable_ttc/prefix_s5_124022.m64 --out runs/fable_ttc/s5_launch122 \
  --trial-from 124022 --trial-goal stars:118+TTC:5 --expect-stars 118 \
  -- --guide-m64 $WR --guide-from 124022 --guide-to 124187 --max-save-mb 256

# 2. TTC:S2  (116 -> 117)
python3 tools/venturi_cli.py slice $WR --rom us --frames 123420 --out runs/fable_ttc/prefix_s2_123420.m64
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed runs/fable_ttc/prefix_s2_123420.m64 --out runs/fable_ttc/s2_launch122 \
  --trial-from 123420 --trial-goal stars:117+TTC:2 --expect-stars 117 \
  -- --guide-m64 $WR --guide-from 123420 --guide-to 123559 --max-save-mb 256

# 3. TTC:S1  (115 -> 116)
python3 tools/venturi_cli.py slice $WR --rom us --frames 122831 --out runs/fable_ttc/prefix_s1_122831.m64
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed runs/fable_ttc/prefix_s1_122831.m64 --out runs/fable_ttc/s1_launch122 \
  --trial-from 122831 --trial-goal stars:116+TTC:1 --expect-stars 116 \
  -- --guide-m64 $WR --guide-from 122831 --guide-to 122953 --max-save-mb 256

# 4. TTC:S4  (114 -> 115)
python3 tools/venturi_cli.py slice $WR --rom us --frames 122118 --out runs/fable_ttc/prefix_s4_122118.m64
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed runs/fable_ttc/prefix_s4_122118.m64 --out runs/fable_ttc/s4_launch122 \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  -- --guide-m64 $WR --guide-from 122118 --guide-to 122366 --max-save-mb 256
```

After each run: `diagnose`. Success looks like `TTCPendulumOpening` holding <= 9 values with cells at
`launch` tier <= 7 (launch `oTimer <= 123`) and a star `first_hit` below the WR's. If `launch` never
leaves tier 8, the search is not re-rolling the draws: mine the dust sites first
(`midlevel-0f mine $WR --rom us --from <a1+39> --to <a1+63> --modes stick1,wiggle2,walkdust`) and seed
from a solved variant. These commands are untested (no search was allowed in this session).

## 6. Deterministic VI-save opportunities (0 input-frame change)

Data: `shared_notes/us_v89_vi_267181_vi.json` (`"deterministic": true`, fresh EEPROM, `lead_polls 1`;
total lag 9,607 VIs). It predates the save-skip win (`267,163`), so use it for ranking, not totals.

- **Post-SL lag is structural, not camera-editable.** Every RR visit reads exactly **85** lag VIs
  (745f to 1,058f long) and every TTC visit exactly **81** (589f to 1,738f), WMotR 69, BitS+B3 66. A
  constant per visit regardless of length means it is the exit/load/act-select transition, so camera
  taps in RR/TTC have nothing to remove. Do not sweep them.
- **Where the excess over that ~66-85 baseline is** (non-snow, by lag VIs):

| Visit | Course | Frames | Lag VIs | Lag % | Status |
|---|---|---|---:|---:|---|
| V029 | DDD:100c | `38,751..43,150` | 452 | 10.3 | partly swept (-11); cluster `41,811..41,862` only tried at injection `41,766..41,801` |
| V000 | intro + VCutM | `0..2,684` | 234 | 8.7 | `cf=0x0` at entry; not swept |
| V055 | JRB | `75,885..77,471` | 182 | 11.5 | **not swept**, `cf4_frac 1.0`: best untried target |
| V064 | TTM:100c | `87,322..90,116` | 125 | 4.5 | not swept |
| V070 | THI:100c | `94,300..96,895` | 115 | 4.4 | not swept |
| V036 | HMC | `52,307..54,772` | 107 | 4.3 | hub part refused by `lag-post` (entry RNG) |
| V023 | BBH | `29,315..31,157` | 106 | 5.8 | not swept |
| V052 | SSL:100c | `71,021..73,557` | 102 | 4.0 | not swept |

- Method (existing tools): `vi-score` the base once, then `lag-post` per cluster with `C_UP/C_LEFT/
  C_RIGHT/R` at offsets 10/20/40/60 and exact stick re-inversion; keep only strictly lower `dur_vis` with
  Frame-0 PASS and `cf & 4 == 4`. Batch 4-5 independent visits per trace. Only trust full-run totals
  (the v87 sweep saw +-3 VI carry-over between visits). Never camera-edit SL/CCM.
- The deeper VI plan (composite miner, save-skip) is the `fable/vi-lag-and-route-dp` branch's
  deliverable; this section only adds the "post-SL lag is constant per visit" result and the ranking.

## 7. Reproduce

```bash
PY=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
$PY tools/ttc_pendulum_probe.py milestones          # table in section 2 (ILs: seed poked, DIAGNOSTIC)
$PY tools/ttc_pendulum_probe.py reflect --stars S4  # the bob is the reflector
$PY tools/ttc_pendulum_probe.py force               # two draws forced at the live seed -> +135 / +148
$PY tools/ttc_pendulum_probe.py census --stars S5   # launch distribution + in-level re-roll evidence
python3 tools/venturi_cli.py midlevel-0f mine $WR --rom us --from 124022 --to 124046 \
  --eval-at 124046 --step 1 --modes stick1,wiggle2,walkdust --workers 4 --out /tmp/bank_s5_open.json
```

`milestones` reports the first frame within 3u of the spot; the "landed" column in section 2 is the
first `ACT_LONG_JUMP_LAND` frame there (1-2 frames later).

## 8. Do not re-chase (measured here or earlier)

- **Negative-speed arrival at the pedro spot.** The last approach frames return `AIR_STEP_HIT_WALL`
  (the slab's underside is a ceiling over the lower floor), which zeroes `fv` every frame; all 9 replays
  land at `-1.2..-1.5`. The first long jump needs `fv > 10` forward, so the ladder is 27f.
- **The pendulum as a BLJ ceiling.** `ceilHeight` at the spot is 3,707 throughout; the pendulum does not
  gate the ladder, only the reflection after it.
- **Verbatim IL splices / hub-only seed hunts for TTC** (sections 2 and `NOTE_v86_ttc_2026_ils_exact_seed_needle.md`).
- **RR:S2 pole or carpet timing** (cycle-gated), **RR:100c ledge skip** (`HANDOFF_v87_claude_us_rr_ledge.md`),
  **the uniform 267/273f hub hops**, **WMotR grab polish**, **Bowser 3 bomb swaps** (section 4).

## 9. Open items

- No search was run, so targets 1-5 are unverified as timesaves; the `-3/-4/-4/-4` figures are the ILs'
  own (reproduced only with a poked seed).
- The reflect window (roll `4066..4573`) is proven at `4573` only; launches at the other two frames need
  an adapted ascent.
- The ascent gate objects at `+135` / `+148` are located by position, not yet identified by slot.
- The 22 flickering lenses and the RR/WMotR/BitS physics were not audited beyond the ledger above.
