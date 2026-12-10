---
name: venturi-stitching-reordering
description: Stitch independent SM64 TAS segments into a continuous Frame-0 verified .m64, dial exact gRandomSeed16 and gGlobalTimer phases without RAM edits, and globally optimize star orderings using MultiSolutionPortfolioDP. Activate when splicing visits across ROM versions (US->JP), solving RNG/GT desyncs, reordering same-floor stars, building visit_portfolio.json, or compiling a continuous 120-star master .m64.
---

# Venturi Stitching, Exact RNG/GT Dialing & Star Reordering Playbook

This skill encodes the exact laws and scripts used to shrink the continuous Frame-0 verified JP 120-star TAS from **`284,582f`** (Pass 1) down to **`135,062f`** (`120/120★` -> Bowser 3 Grand Star `0x1909`, `-149,520f` / `-83m 04.0s`, ZERO RAM edits).

> **Non-Negotiable Contract:** Every deliverable `.m64` MUST have an exact `0x400`-byte ROM header (`crc=0x4eaa3d0e, cc=0x004a` for JP) and pass an **independent continuous Frame-0 live WASM replay** (`baserom.jp.z64`) with **ZERO RAM writes**. RAM writes are allowed *only* inside offline invariance tests (`#211`) or diagnostic probes — never in final movie replay.

---

## 1. The Exact Reconvergence Law (`<= +30f` vs Off-Route Asymptotes)

When porting or optimizing a visit against a WR reference (e.g., US `7310M` -> JP):

1. **Always try Exact Reconvergence FIRST**:
   - Porting via `LockstepSession` (`tools/jp_port/jp_core.py`) or `--guide-m64` (`atlas_search`) re-locks onto the WR trajectory inside the course and hits **`-78f` to `+30f`** vs US WR!
   - Off-route custom lines (avoiding an RNG coin, taking a slower backup star path) routinely asymptote at **`+400f` to `+4,000f`**, even after hours of GA polish.
2. **Never discard wider-coverage or alternate-exit variants (`#211`)**:
   - The *locally* fastest visit variant is frequently *globally* suboptimal! Example verified live in `build_visit_portfolio.py` Benchmark C: paying **`+4f`** on `V023 BBH:S1` (`opt2`, exit `0x653e`) unlocks a `0f` pinpoint hit on `V027 BBH:100c+S2` (`0xba8d`), saving **`3,682f` net** vs greedy local selection.
   - Maintain a **Pareto front per visit** in `tools/gpu_matrix/visit_portfolio.json`: pinpoint (`+0..+15f`), per-phase micro-tail (`64/64` `gt % N` at `+0..+11f`), wide-basin, and `100%` RNG-free fallback.
3. **Measure `first_hit(end_zone)`, NEVER raw `.m64` length**:
   - A `.m64` with 120 trailing neutral frames looks 120f slower if you only check `len(pads)`. Always measure the exact frame Mario reaches the canonical hub exit state (e.g., `L6A2 act=0x1926 at>=1 not in_save_menu()`).

---

## 2. Segment Porting & Splicing Hierarchy

Try these in order from fastest/cleanest to most general:

| Method | When to Use | Tool / Pattern |
|---|---|---|
| **1. Verbatim / `ctrl_sync` splice** | Same hub spawn, same `sf`, visit is RNG+GT invariant (`10/10`) | Slice `pads[ce_idx:]` aligned at `L{lvl}A{area} act=0x1924` (`pass2_compiler.py`) |
| **2. Zero-RNG Act-Select GT align** | Visit depends on `gGlobalTimer % N` (`V070` `mod 2`, `V077` `mod 4`, `V081` `mod 64`) | Insert or trim neutral frames on the course's Act-Select screen (`L36A2`, `L13A2`, `L10A2`), which advances `gGlobalTimer` with **0 RNG ticks**! (`compile_master_120star_v3.py:try_splice_tail_with_act_adjust`) |
| **3. `LockstepSession` (US -> JP)** | Cross-ROM 1:1 port of a WR visit (`V108` 120★ Bowser 3, hub walks, dialog-diff visits) | `jp_core.LockstepSession(g_us, u_i, g_jp, us_pads, ...)` — handles JP/US dialog length diffs automatically! |
| **4. `--guide-m64` (`venturi` `atlas_search`)** | Physics/collision diff breaks 1:1 lockstep (e.g., JP `V096` `x=307` bonk, `V027` tilter) | Run `atlas_search` with `--guide-m64 <us_ref.m64>` to auto-graft back onto the WR corridor |
| **5. Exact-RNG Drop-In Package (`apply_vXXX_exact.py`)** | Pinpoint RNG/GT 100c star (`V014, V027, V041, V053, V057, V062, V070, V077, V081, V091, V094, V101..V105`) | Import the verified `apply_vXXX_exact()` API (`visit_portfolio.json` `exact_rng_packages`) — pre-tested `10/10..64/64` All-GT! |

> **Watch Out for Bowser 3 (`V108`) Dialog Split:** Bowser 3's intro dialog in `L34A1` differs between `<120★` and `120/120★`! Never splice a `<120★` `V108` tail onto a `120★` run — splice verbatim through `L34A1 act=0x1924` (BitS exit), then run `120★` `V108` via `LockstepSession` (`1,120f` vs `1,109f`) or `apply_3f_v4(g, sj, is_120_star=True)`.

---

## 3. Coarse-to-Fine Exact RNG & GT Dialing Playbook

SM64's `gRandomSeed16` follows a single deterministic **65,114-step cycle** (`RNG_NEXT`, `RNG_INDEX` in `tools/gpu_matrix/state_hash.py`; `rdist(a, b) = (IDX[b] - IDX[a]) % 65114`). To hit any target `0xXXXX` cleanly without RAM edits, combine **Coarse** (`1,000–60,000t`) + **Medium** (`100–2,000t`) + **Fine** (`4–100t`) levers:

### Step A — Coarse Dial (`k!` Same-Floor Reordering — **0f extra cost!**)
- Every star visit burns `~1,500–12,000` RNG ticks. Reordering `k` independent visits on the same floor (`3! = 6` to `5! = 120` orders) spans `~20k–60k` ticks at **zero frame cost**!
- **Proven live wins:**
  - **2F THI (`#380`/`#388`)**: Moving `V080` *before* `V077 v2` (whose `8/8` `cs_thi` masks all reset exit to `0xf2eb`) broke a `+748f` `SL` modular wrap cliff and unlocked `V081`-first in SL (`-780f`!).
  - **3F RR (`#374`)**: Ordering `v096 -> v095 -> v099 -> v097 -> v098` hit US `7310M`'s exact `0x4350 -> 0x4d8f -> 0x7316` into `ALL-5 TTC RANDOM=2` at **`+0f` dial cost**!
  - **TTM (`#358`)**: Swapping `V071` before `V070` unlocked zero-GP `V070` without rotating `lakitu_yaw`!

### Step B — Medium & Fine Hub Dials (Verified Empirical Rates)
| Location | Mechanism | Rate (RNG ticks/frame) | Mod-4 Parity | Typical Use |
|---|---|---:|---|---|
| **`L6A1` JRB Aquarium Room** | Idle standing near aquarium (`V066 f=157`) | **`~72.5 t/f`** (`+145t / 2f`!) | Changes mod-4 freely! | Fast coarse-to-medium dial (`V066..V070` `0x8ecc` hit in `~140–160f`) |
| **`L6A3` Basement Shallow Water** | Running/splashing in basement pool (`V041/V057`) | **`~8.7 t/f`** | Changes mod-4! | Medium basement dial (prefer 0-water `k!` reorder first!) |
| **`L10` SL Snow / `L13` THI Wind** | Standing in snow (`SL`) or `bhvWind` (`THI`) | **`60–96 t/f`** | Changes mod-4! | Fast in-course medium dial (`V086` snow-dial `96 t/f`) |
| **`L6A2` / `L6A3` Ground Pound** | 1 Ground Pound dust burst (`k=21`) | **`+80t` in 1 burst** (`~22f`) | `0 mod 4` (`+4t` per particle) | Medium hub step (`V057` `1 GP` = `+80t`, `V096` free-idle GP `+68t` at `+0f`!) |
| **`L6A2` Alternating `B`-Dives** | `ACT_DIVE_SLIDE` dust (`compile_master_120star_v3.py`) | **`4.00 t/f`** | `0 mod 4` | Fine trim (`12..140t` into `V070` `0x8ecc` or `V101` `0x7316`) |
| **`L6A2` Dust Walk / Skid-Flip** | Running dust or `per=6` skid-flip | **`4.0–8.4 t/f`** | `0 mod 4` | Fine `4t` micro-dial; once `rem == 0`, steer at `stick_mag <= 50` (**0 dust!**) |
| **Course Act-Select Screen** | Neutral frames before pressing `A` (`L36A2/L13A2/L10A2`) | **`0.0 t/f`** (**ZERO RNG!**) | Preserves exact RNG | Pure `gGlobalTimer % N` alignment (`V070 %2`, `V077 %4`, `V081 %64`)! |

### Step C — The `mod 4` Parity Wall (CRITICAL TRAP!)
- Standard walking/dive/GP dust spawns **4 RNG ticks per dust particle** (`+4t`), so pure dust dialing can **ONLY** reach targets with `rdist(cur, target) % 4 == 0`!
- **How to break a `mod 4 != 0` wall:**
  1. Use an **All-4-Mod-4 Entry Slot Bank** (e.g., `V027` 82 slots, `V077` 33 slots, `V081` 4/4 mod-4 slots, `V062` 4/4 mod-4 slots) — always build packages with all 4 `mod 4` residues!
  2. Insert a **mod-4-breaking hub action**: a castle-water splash, `L6A1` aquarium wait, upstream star swap, or `1..6` extra `L6A3` Ground Pounds before a course with water/enemies (`V059` `pre_gp=6` flipped mod-4 parity in `#242`).

### Step D — `gGlobalTimer % N` Alignment & `64/64` `phase_tails` (`#212`)
- Check `gt` sensitivity with `#211` invariance tests (`gd in 0..63`).
- Prefer **per-phase micro-tail tables (`phase_tails`)** over waiting up to `63f` in the hub or settling for a generic `+12f` tail (e.g., `V041 HMC` `phase_tails_64.json`: only `3` equivalence classes = `5.44 KB`, **`+0..+11f`, `p50 = +1f`**, preserving bit-exact `exit_rng = 0x20e3` across all `64/64` phases!).
- When splicing onto an existing downstream tail (`compile_master_120star_v3.py`), inspect existing Act-Select waits (`V077 L13A2`, `V081 L10A2`) — you can often **shrink** an existing wait (`d77=-2, d81=-8`) to *save* frames while matching `gt % 64`!

---

## 4. State Flags & Room Traps That Break Splices

Always check these 4 hidden RAM fields when a splice mysteriously desyncs even with matching `(pos, rng, gt)`:

1. **`sSelectionFlags` (`sf=0` Lakitu Cam vs `sf=4` Mario Cam)**:
   - Certain visits flip `sf` via Pause/R-cam (`V097` flips `sf:0->4`, `V042` sets `sf:0->4`, `V043` sets `sf:4->0`).
   - Reordering a `sf`-flipping visit changes camera yaw for every subsequent visit! Always track `sf` in your compiler state and order `sf`-matching visits together (`compile_master_120star.py`).
2. **`gMarioCurrentRoom` (`#385` Phantom Boulder Bug — `boulder.inc.c:57`)**:
   - Exiting HMC via `V044/V045/V046` leaves `gMarioCurrentRoom == 4`, which persists through `L6A3`/`L7A2` and spawns a phantom boulder on `V041` Frame 0! Running `V042` (`Room 6 != 4`) before `V041` clears it cleanly.
3. **`sInitSelectedActNum` (1-byte `read_i8`, NOT 4-byte `u32`!)**:
   - Act-select cursor position remembers the last act played in that course (defaulting to the lowest uncollected star). Always read `1 byte` (`g.read_memory(AS_INIT_OFF, 1)[0]`) before pressing left/right!
4. **Castle `50★` / `70★` Star-Count Triggers & `lakitu_yaw` Drift**:
   - Crossing `50★` in Basement can trigger an extra cutscene if routed poorly (`V052` `+349f` avoided in Basement v3 `#393`!).
   - Ground-pounding in `L6A2` can rotate `lakitu_yaw` away from the TTM painting (`#358` fixed by running `V071` before `V070` with `0` GPs).

---

## 5. Portfolio & Exact Combinatorial DP (`visit_portfolio.json` + `MultiSolutionPortfolioDP`)

### Rebuild & Verify the Pareto Portfolio (`43` visits, `128` variants)
```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
nice -n 10 python3 tools/gpu_matrix/build_visit_portfolio.py
```
This regenerates `tools/gpu_matrix/visit_portfolio.json` (`schema_version: 2`) and executes 3 live `MultiSolutionPortfolioDP` unit tests (Benchmark A: `V041` `64/64` `phase_tails`; Benchmark B: automatic bridge vs RNG-free fallback; Benchmark C: `V023 -> V027` `+4f` upstream tradeoff saving `3,682f`).

### Run Exact Intra-Course `(StateHash × Target)` Bitmask DP
```python
import sys
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools")
from gpu_matrix.dp_stitcher import ExactMatrixDP, solve_from_atlas_jsonl

# Option 1: Solve directly from `atlas_search --matrix-seeds` JSONL output
plan = solve_from_atlas_jsonl("path/to/matrix_results.jsonl", course="TTC", required_stars=None)
print(plan.feasible, plan.total_frames, plan.star_order)
```
Exact complexity is $O(2^K \cdot |H| \cdot (|T| + |H|))$ ($K \le 7 \Rightarrow 2^7 = 128$ masks), solving `90` `StateHash`es × `5` targets in `<220 ms` (and `<= 2 ms` for smaller banks), automatically picking the best `100c` companion pairing while enforcing hard star prereqs (`BBH:S1`, `WF:S1->S2`, `JRB:S1`).

---

## 6. Compiling & Verifying the Continuous Frame-0 120-Star Master `.m64`

Two turnkey compilers in `tools/gpu_matrix/` assemble and independently verify `runs/pass2_compile/master_pass2_120star_jp.m64` continuously from Frame 0 (`~15–30 s`, `1T nice -n 10`):

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi

# Full v3 pipeline: #393 Basement+JRB v3 (87,304f) -> V066..V073 0x8ecc bridge (96,607f)
#   -> #388 2F v5 (with zero-RNG V077/V081 slack trim) -> #344 ZERO-DIAL V093+V094 -> #374 3F v4
#   -> 135,062f (120/120*, ALL 15/15 main courses 0x7f, L34A1 act=0x1909 Grand Star!)
nice -n 10 python3 tools/gpu_matrix/compile_master_120star_v3.py

# Alternative modular 2F->3F compiler (auto-selects highest fast_2f_all4_onpace_vN.m64 + apply_3f_v4)
nice -n 10 python3 tools/gpu_matrix/compile_master_120star.py
```

### Independent Frame-0 Verification Checklist
After ANY re-weld, confirm `runs/pass2_compile/master_pass2_120star_jp_report.json` satisfies ALL 5 checks:
1. `"passed_frame0": true` (replayed from Frame 0 on fresh `SM64GameGenerator.from_file(JP_ROM)`, ZERO RAM writes)
2. Header is exact `0x400` JP (`crc1 == 0x4eaa3d0e`, `cc == 0x004a`) via `fix_jp_m64_header()`
3. `"stars": 120` AND `"main15_all_7of7": true` (every course `bob..rr == 0x7f`, `castle == 0x1f`, `pss == 0x03`, all 9 secret/Bowser slots `0x01`)
4. `"grand_star_cutscene": true` (`end_state`: `lv == 34`, `ar == 1`, `act == "0x1909"`)
5. Zero regressions on `docs/CONSISTENCY_TRADEOFFS.md` frame ledger.

**See also:** `docs/CONSISTENCY_TRADEOFFS.md`, `docs/SEGMENT_REORG_TIMESAVES.md`, sibling skills `venturi-gpu-tooling`, `venturi-replay-analysis`, `sm64-engine-physics-jp-us`, `venturi-framework-intuition`.


---

## 7. Mid-Level `0f` RNG Manips & Class-C Divergence Absorption (`venturi_cli.py midlevel-0f`)

Before brute-forcing an entry RNG needle (`0.01%–1.5%` on `SL:100c`, `WDW:100c`, `WF:100c`, `HMC:100c`, `TTC`) or re-deriving an entire 100c route from scratch, decompose the visit mid-level (`x · y · z -> x + y + z`) using **`venturi_cli.py midlevel-0f`** (`tools/midlevel_0f.py`, `spawn`-safe, `cf`-safe, zero RAM edits):

- **Perturbation priority (`runs/gpu_gates/midlevel_0f_survey.json`):**
  1. `wiggle2` (2f zero-net-impulse stick wiggles) & `stick1` (1f `±1..±8` stick micro-nudges) — #1 lever on non-snow courses (`70%+` preservation; erased US `HMC:100c`'s 2,048f `gt-1` gate with a single `stick_-8_+0` at `f57,236`!).
  2. `cam` (1f `C/R` taps) — #1 extra lever in snow courses (`CCM`/`SL` via `envfx_snow.c`), `cf & 4` guarded by default.
  3. `btn` (`A/B/Z`) — occasional dust/trigger shifts (e.g. `BitFS` `Z`).
- **Three turnkey workflows:**
  ```bash
  # Mine reusable 0f mid-level toggle bank across [F0..F1]
  python3 tools/venturi_cli.py midlevel-0f mine movie.m64 --rom jp --from 18500 --to 18625 --out bank.json
  # Solve exact target seed(s) or passing basin JSON via 1/2-site MITM + real WASM replay verify
  python3 tools/venturi_cli.py midlevel-0f solve --bank bank.json --target-rng 0x3f3e --out solved.m64
  # Class-C absorb a mid-level divergence (e.g. Bomp knockback or gt drift) at 0f cost
  python3 tools/venturi_cli.py midlevel-0f absorb spliced.m64 --ref master.m64 --rom jp --at 18629 --offset 31 --out absorbed.m64
  ```
- **When to chain:** After `absorb` clears divergence #1, inspect `venturi_cli.py diff absorbed.m64 master.m64` for the next divergence before `first_100pct_invariant_rel` (`JRB:540`, `SL:915`, `WF:960`, `SSL:1080`, `WDW:1215`, `THI:1650`, `BBH:1890`, `BoB:2115`, `HMC:2220`, `TTM:2235`) and chain another local `absorb` / `solve` hop.
