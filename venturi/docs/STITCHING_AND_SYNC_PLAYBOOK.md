# Stitching & Sync Playbook (v90)

How to splice a segment into a master movie and have everything downstream replay unchanged. Read this before any `gpu mitm` / `gpu stitch` / `gpu dag` work, and before any search that has to land on an exact entry RNG.

Rules that override everything below (see `AGENTS.md`):
- Only `first_hit@frame` from `venturi_cli.py verify` counts. File length and trailing frames do not.
- Results contain no RAM edits. Pokes are for diagnosis only.
- Search with `venturi_cli.py run` only, 5–15 min bounded, and always run `diagnose` afterwards.

---

## 0. The stitching model in one paragraph

A splice saves `D` frames (`D < 0`) at some visit. Everything after it replays the master's inputs `D` frames earlier. Each later visit then sees two differences:
1. **Global timer (`gt`)** is shifted by `D`. Objects that read `gGlobalTimer` (cog phases, snow spawns, some spawners) can behave differently.
2. **`gRandomSeed16`** at entry is whatever your new segment left behind.

A downstream visit **passes** when it reaches the same exit state (stars, position, RNG) as the master under both differences. Visits that fail are **gates**. If the exit RNG of a visit equals the master's, the RNG difference is gone from that point on. The `gt` difference never goes away. It is only *absorbed* by visits whose outcome does not depend on it.

---

## 1. Exact `gt` gate map & absorbers (JP master, `JP_D32_D64_GATE_MAP_v87.md`)

| inherited `D` | entry RNG | gates on the way to 120★ |
|---|---|---|
| `D = -32` | exact @ entry | **0 gates `V024..V070`**. Only `SL:100c` (`V078`, `mod 64`) gates after that |
| `D = -64` | carried or exact | **0 gates `V024..V099`**, RNG identical, replays straight to Grand Star |
| `D = -24`, `-21`, other values | – | the `-32/-64` map does **not** apply. Re-measure, or pad to a gate-safe `D` (§2) |

**True remaining periods** (which `D` values the visit tolerates, i.e. `D ≡ 0 mod n`). Do not assume `mod 64` everywhere:

| visit | period | note |
|---|---|---|
| `LLL_1..5` | `mod 8` | |
| `LLL:100c`, `JRB:100c` | `mod 2` | |
| `THI:100c` | `mod 4` | also a Class-C absorber of `gt-1` |
| `TTC:100c` (`V093`) | `mod 4` hub lock | plus the `+11f` dance floor and `5f` orange "8" |
| **`SL:100c`** (`V078`) | **`mod 64`** | the only true `mod 64` gate. Needs the exact master entry RNG `0x3f3e` @ `L10A2` (of `k ∈ [-40,40]` only `k=0` passes) |

**Class-C absorbers:** `HMC:100c` and `THI:100c` absorb `gt-1` in place at `0f`. `61/71` post-VCutM visits survive `gt-1` at `0f`.

Checks before splicing:
- `venturi_cli.py invariance FILE --at F --trials 20 --mode both`: RNG/GT invariance at a frame.
- `venturi_cli.py gpu dag -- query --rom jp ...`: is this `(visit, D, entry RNG)` already known to pass?

---

## 2. Save-menu & hub padding recipes

### 2a. JP save menus (110f, static RNG)
Every JP save menu lasts **110f and does not advance RNG**, so padding there is a pure `gt` shift. Only pad in the window *after the last menu A* and *before the confirm A*. Padding anywhere else changes the selected option.

| menu | window | clean pad frames (master) | proven |
|---|---|---|---|
| 27★ courtyard (post-`BBH:S1`) | `f31397..31507` | `f31504..31506` | `+32` → identical through `f33000` |
| 85★ hub (post-`THI`, pre-`V071`) | `f95461..95572` | `f95571` | `+8` on the THI `-40` anchor → Frame-0 PASS to 87★ |

Use it to round an odd `D` to a gate-safe one. Example: a `-21f` BBH prefix gets `+11` neutral frames in the 27★ menu and becomes `D = -32`.

### 2b. Exact `+7f` via START polling parity
The menu reads `START`/`A` on a 2-frame cadence, so a single inserted frame can shift a press onto the wrong parity. To pad by an odd amount without losing a press: **insert 8 neutral frames and drop one `A` frame** (net `+7f`, parity preserved). Always run Frame-0 `verify` after a parity edit.

### 2c. Dialing hub entry RNG (`L6`, `L16`, `L26`)
Course entry RNG is fixed in the hub, on the **last controllable frame before the painting/cage fade** (the fade particles burn RNG after that). Lenses inside the level cannot pin it. Hub dust burns about **4 calls/frame**, so dust alone only moves RNG in steps of ~4. A gap of `133 ≡ 1 mod 4` calls cannot be closed with dust and needs a different walk length.

v90 tooling for this:
- **`HubDustLane` lens.** Keeps the slower, dust-burning hub walks in their own cells instead of discarding them for the fastest 0-dust walk. Each cell is keyed by `(cycle_index(seed)/call_span) % rng_buckets` and a dust bit. Wired as `BBHCourtyardRngLane` (`L26A1`, stars `26..31`, `call_span 16`, `track_dust: false`, so **≤ 8v**). It is only active within `500u` of the released `bhvBooCage` (`near_bhv`). Audit lesson: the first version (`call_span 4`, dust bit on) added **+27 controllable loops** on the JP master. The dust bit flips on every hop and landing, and a 32–64-call bucket wrap recurs inside one 256u cell. Keep `rng_buckets × call_span ≥ 128` calls in hubs. Turn the dust bit on only in short, gated windows, and re-run `audit-atlas` after any change.
- **`Rng::DustBurn` directive.** Runs a deliberate 2–8f dust burst (180° skid, `Z` crouch slide, or short-hop landing) on a 450u leash, and finishes after `>= 12` calls or on a `--rng-targets` hit. It is generated only in `L6`/`L26` or when `--rng-targets` is set. Atlas weight is `0.15` globally and `3.0` in `Courtyard_0to33` at stars `26..31`.
- Launch: `venturi_cli.py run engine/atlases/star120_jp.json 10 --rom jp --threads 16 --seed <prefix.m64> --trial-from <F> --trial-goal zone:4.1 --rng-targets 0xba8d ...`.
- Afterwards run `diagnose` and confirm that `BBHCourtyardRngLane` shows hits and that `lens_bloat` is not flagged.
- If the gap is `> ~40` calls, use host `gpu mitm` (RTX 4080) over the hub window rather than a longer search.

Known targets: `0xba8d` (V027 BBH entry, from `L26`), `0x8e54` (`L6A2` TTM hub), `0x3f3e` (`L6A2` → `SL:100c`), and the `V095` TTC hub.

### 2d. Seed census: which entry seeds survive a visit? (`seed-census`, v91)
Before dialing hub RNG, measure how much of the seed space the visit's existing inputs already tolerate. `seed-census` savestates the movie at the visit entry (castle landing, same `V###` ids as `segment_db`/DAG), pokes `gRandomSeed16` (and `gGlobalTimer += dgt`), replays the movie's **own** inputs, and checks exact stars + save bits + exit zone/frame.

```bash
# 5-20 s triage (512 evenly spaced seeds), then a full sweep + DAG ingest (~8-10 min at 16 workers):
python3 tools/venturi_cli.py seed-census master.m64 --rom jp --visit V081
python3 tools/venturi_cli.py seed-census master.m64 --rom jp --visit V081 --seeds all --gt-mods 0,-1 \
    --workers 16 --out runs/census/v081_jp.json --ingest-dag
# arbitrary window (frames = state after F inputs), allow +-5f exit drift:
python3 tools/venturi_cli.py seed-census my.m64 --rom us --from 104008 --to 104668 --seeds 2048 --exit-tol 5
# ingest an existing census JSON later / check counts:
python3 tools/venturi_cli.py gpu dag -- ingest-census --rom jp --json runs/census/v081_jp.json
python3 tools/venturi_cli.py gpu dag -- stats --rom jp      # "Seed censuses: N (visits=V, census-expanded edges=E)"
```

Reading the report:
- `PASS X/N` per `gt_mod64` row. ~100% means the visit is seed-invariant, so spend the RNG budget elsewhere. `> 5%` means dial the hub into a passing basin (`gpu mitm`/`stitch`, or `gpu dag -- query --visit V081 --in-rng 0x....`).
- **Divergence-Point Pareto:** `f_div` is the first frame where Mario's pos (`> 0.1u`), action, coins or stars leave the reference. For the top `--top-divs` frames it diffs the reference vs a failing seed over `gObjectPool` within 3000u and names the culprit (e.g. JP master `V081`: 4/64 seeds fail at `f108056`, `bhvCirclingAmp[slot 47]`). One dominant `f_div` means micro-stage or re-route around that object.
- `--ingest-dag` adds a `seed_censuses` row per `gt_mod64` and one edge per passing seed (`sol_id = census:<visit>:<chunk8>`, `is_parametric_inv = 1`). Edges point at the visit's **existing** chunk, so no new `.pack` bytes are written. If the movie's window bytes are not already a DAG chunk (for example `master_live` changed since `bootstrap`), only the census row is stored. Re-bootstrap or `db-ingest` first.
- Diagnostic only: RAM pokes never go into a result. Any splice that uses a census basin still needs Frame-0 `verify`.

---

## 3. Snow courses (`SL` / `CCM`): `envfx_snow.c` RNG physics

- Loading the level spawns 5 flakes. Every frame with `gt & 63 == 0` adds 5 more. Each live flake burns about 2 calls per frame, so SL burns **~33 calls/frame** on average. This burn is **time-locked**: the RNG gap equals frames saved × burn rate. A `-64f` save in SL leaves a ~2112-call gap that no 0f trick can create or remove.
- Camera yaw only changes how many flakes die or respawn (+1 call each), giving **±67 calls max**. `shared_notes/synthesize_sl_rng_0f.py` dials up to **±80 calls** at `0f` (fine dial only).
- Larger gaps:
  - the native `SL:100c` route with `Moneybag::DupeOscillate` (dupe + harvest, v89) to re-time the visit;
  - host `gpu mitm` over the pre-painting `L6A2` window toward `0x3f3e`;
  - as a last resort, spend frames in a low-burn region.
- **Never camera-edit snow courses for VI work.** The RNG shift breaks downstream replay (`AGENTS.md` rule 6).

---

## 4. Camera mode conversion & stick-quantization bridges (`cf=0x0` ↔ `cf=0x4`)

- `camera_selection_flags & 4`: `0x4` is Mario/Lakitu mode (console/VI-safe track) and `0x0` is the pause-skip input-frame track. **Never mix the two in one movie.** Bit 0 (`0x5` vs `0x4`) is transient inside a level and resets on exit, so compare `cf & 4` only. `diagnose` reports mismatches as `cf_flip`.
- Convert with `venturi_cli.py convert-cam -- ...` (`tools/convert_camera_mode.py`) using `cam_buttons="preserve"` and the `_is_swimming` guard, so C-button taps used for swimming or RNG are kept. Close `cf=0x0` chains with `tools/jp_port/port_cf0_lockstep.py`.
- **Quantization misses (`~0.03u`).** Analog sticks map onto a camera-relative lattice. When a converted segment misses a ledge or wall by hundredths of a unit, tap C once **before the branch frame**. This rotates the camera yaw, which rotates the stick lattice, and gives the converter a new set of reachable intended yaws. Then re-run the converter from that frame.
- `R_TRIG` is only safe under `cf & 4 != 0`. `U_CBUTTONS` is only safe outside `ACT_FLAG_ALLOW_FIRST_PERSON`. `midlevel_zero_f_pad` in `rng_grind.rs` already enforces both.

---

## 5. Dual-ROM verification, VI estimation & publishing

1. **Verify:** `venturi_cli.py verify F.m64 --rom <jp|us> --expect-stars N [--expect-grand-star]`.
   - Compare `first_hit@frame` only. `trailing=0f` vs `1f` after the Grand Star is **not** a timesave.
2. **Real `libmupen64plus`:**
   - It polls one extra neutral frame on boot, so ship both the canonical `.m64` and the `-mupen64plus.m64` (`+1f`: `0x18 += 1`, `0x0c += 2`).
   - Use a fresh blank-EEPROM `HOME`.
   - Set `M64_QUIT_AT >= M64_SAVE_AT + 200`.
3. **VI estimate (`vi-score`):**
   - Deterministic: `RandomizeInterrupt=False`, HLE RSP, null GFX, so it measures main-CPU lag only.
   - Only claim a VI result when the output shows `"deterministic": true` and exact per-visit deltas.
   - Unedited visits have 0 variance, so **batch 4–5 independent visit edits into one trace** (5× faster).
4. **Ingest:**
   - `gpu db-ingest -- ingest --rom R --m64 F`, then `gpu dag -- bootstrap --rom R`.
   - After a `master_live` update, rebuild from scratch: `rm -rf runs/gpu_gates/dag_<rom>.sqlite* runs/gpu_gates/packs/<rom>` (this also removes `-wal`/`-shm`), then `mkdir -p` and bootstrap. `update-vi` needs `--json ... --movie ... --loose`.
5. **Publish:** `venturi_cli.py publish [--us-frames P --us-vi P --jp-frames P --jp-vi P] [--dry-run]`. It runs Frame-0 verify, builds the `+1f` twins, the VI cache, `runs_manifest.json` and the README 2D table, then commits.

---

## 6. Catalog of `v88..v90` atlas / lens / directive modules

| module | kind | where | values / budget | how to audit |
|---|---|---|---|---|
| `HubDustLane` (alias `RngPhaseLane`) | Lens (`lenses120.rs`) | `BBHCourtyardRngLane` in `Courtyard_0to33` (JP+US) | `rng_buckets ≤ 8` (hard error above) × dust bit = **≤ 16v**, zero grid, silent outside `(level, area, radius, stars, near_bhv)` | `audit-atlas` telemetry; `diagnose` must not show `lens_bloat` |
| `BBHStairAndBalcony` | Lens (`lenses120.rs`) | `BBHStairSnapAnd2F` in `Course_BBH` (JP+US) | `boos_2f 0..2` × Mario tier (1F `<400`, stairs, 2F `≥800`) = **≤ 9v**; silent once `BBH:1` is collected or outside `L4A1` | hits only during `V0xx BBH:S1` |
| `Rng::DustBurn` | Directive (`objectives/src/extra/tech/rng_dust_burn.rs`, tech `rngdustburn`) | generated in `L6`/`L26` or with `--rng-targets`; in `tech_explore` | 1 objective per expansion; GA `10×3`, horizon `24` | `diagnose` directive table (`tried/met`); a dead entry means no reachable dust burst in the window |
| `obrrt_core::rng::{cycle_index, calls_between}` | core helper | used by both of the above | `RNG_CYCLE_LEN = 65114` | `cargo test -p obrrt-core rng` |
| `Moneybag::DupeOscillate` (v89) | Directive (`coins.rs`) | `Course_SL` coin rules | dupes bags across the `800u` boundary, then harvests (stomp = 5 coins) at `≥ 4` live bags | SL `max_coins 19` rule zeroes `Star::Collect`/`Mission::*` below 20 coins |
| `BooDialogMerge` (`oTimer`) | Lens | BBH balcony/dialog | dying-gap and air bins | v32/v33 proposals |
| `TTCPendulumAccel` | Lens | TTC opening | `1` slow / `2` fast pendulum, silent far/stopped/after coins | unit tests in `lenses120.rs` |
| `TTCLowerRng` (v89) | RngLens | `Course_TTC` | `rng_buckets 24 → 16` | RNG LENS TELEMETRY in `audit-atlas` |
| `WMotRCap` debloat (v90) | `CapState` params `level`, `expiring_below`, `max_tiers` | `Course_WMotR` | was **219,448 cells / 12v**; now `level 31`, silent while `cap_timer > 450`, `≤ 3` tiers = **≤ 3v** | `diagnose` lens telemetry on any WMotR run |
| Dead-directive downweights (v90) | atlas weights | `Course_RR`: `RrSwing::Cross 28→6`, `RrTriangles::Climb 22→6`, `Object::Break 20→4`, `RrCarpet::Ride 0.5`; `Course_WDW(_Town)`: `WdwWater::Raise 0.5`; `Course_SL`: `Object::Break 24→6` | downweighted, not zeroed (still reachable when a route needs them) | `diagnose` dead-directive list should shrink |

### Adding a new stitching module (checklist)
1. Make it route-independent. Never put reference `target_seeds` into discovery lenses. Seeds belong in `gpu mitm` / `gpu stitch` / `gpu dag` only.
2. It must be silent outside its `(level, area, star window)`, use no spatial grid, and stay `≤ 16v` (non-`Stage` hard cap `24v`, `≤ 40%` of cells).
3. Add unit tests covering activation, the value split, silence everywhere else, and the value-count bound.
4. Run `cargo test -p obrrt-core -p obrrt-objectives -p objective-scattershot -p obrrt-search`, then `atlas_audit` for both ROMs (`0f` root, `≤ 0.99%` controllable loops, `dead_rng=0 flicker_rng=0`).
5. Add a row to the catalog above.
