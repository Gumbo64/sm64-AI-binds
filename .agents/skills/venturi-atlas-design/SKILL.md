---
name: venturi-atlas-design
description: Designs, lints and validates venturi Atlas JSON files (lens trees, Stage filters, stage_bonus, directive weights and rules) and tests them for bucket loops and root fallthrough by replaying a reference TAS through atlas_audit. Also covers when to search from a seed vs optimize a loaded route, the first_hit(end_zone) vs file-length trap, and cross-ROM --guide-m64 recipes. Use before launching any atlas_search run, when a search stalls, loops or ignores a stage, or when writing a new course atlas.
---

# Venturi Atlas Design & Validation

An **atlas** is the JSON file that tells `atlas_search` how to (1) **bucket** game states into cells (the lens tree) and (2) **which goals to push** in each region (directive weights and rules). Bad bucketing silently wastes hours of compute. Lint it and audit it against a reference replay *before* you search.

All commands run from `sm64-AI-binds/venturi/`. Never run `cargo`; ask `@venturi-engine` for binary changes.

## 1. The 5-step loop (copy-paste)

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
# 1. Start from the ROM-matched full atlas (`engine/atlases/star120_us.json` for US, `star120_jp.json` for JP) -- never reuse a JP atlas on US or hand-roll unaudited micro-atlases
cp engine/atlases/coin100_ttc_jp.json engine/atlases/coin100_mynew_jp.json        # then edit
# 2. Lint (syntax, unknown lens kinds, directive typos, shadowed stages, mixed stage_bonus)
./target/release/atlas_audit validate --atlas engine/atlases/coin100_mynew_jp.json
# 3. Loop + fallthrough + ROM-match audit against a reference replay (defaults enforce rom_match, 0f root fallthrough, <=1.0% loops; use --from/--to for focused sub-atlases)
python3 tools/venturi_cli.py audit-atlas engine/atlases/coin100_mynew_jp.json ref.m64
# Full 120-star ROM-matched baselines:
#   US: python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_us.json /workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64 --rom us
#   JP: python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_jp.json runs/pass2_compile/master_pass2_120star_jp.m64 --rom jp
# 4. Short bounded search (2 threads, 5-10 min) -- see section 5
# 5. Export + Frame-0 verify the result (quote first_hit, not file length)
./target/release/atlas_audit run --dir runs/my_run --export-m64 best.m64 --verify
python3 tools/venturi_cli.py verify best.m64 --expect-stars 82
```

Do not move to the next step until the current one passes. The 3 gates are: validate `PASS` with 0 errors; `ROOT FALLTHROUGH: 0f`; `CONTROLLABLE LOOPS` below about 1%.

## 2. Anatomy of an atlas

```jsonc
{
  "name": "Coin100WF", "version": "us",            // "us" | "jp"  (must match the ROM you search on)
  "doc": "what this atlas is for",
  "config": {
    "tech": "all,-moatwarp",                        // movement-tech allowlist for GA / speedup
    "tech_explore": "all,-movement,hyperwalk,blj",  // tech allowed in explore mode
    "exclude_directives": ["Sign::Read", "OneUp::Collect", "Mario::Wait"],
    "directive_weights": {"Coin::Collect": 6.0, "Star::Collect": 28.0},   // global weights
    "near_star_boost": [24.0, 28.0]
  },
  "atlas": {                                        // the lens tree; first matching child wins
    "kind": "Root", "name": "...", "params": {"grid_log2": 10, "key_course_stars": true},
    "children": [
      {"kind": "Busy"}, {"kind": "DialogOption"}, {"kind": "SaveMenuOption"}, {"kind": "ActSelectOption"},
      {"kind": "Stage", "name": "Course_WF", "params": {
          "level": 24, "area": 1,                   // which map
          "min_stars": 15, "max_stars": 17,         // star window while this stage applies
          "min_keys": 0, "max_keys": 0,
          "grid_log2": 8, "y_grid_log2": 8,         // spatial cell size = 2^n units (8 -> 256u)
          "stage_bonus": 50,                        // selection priority; set it on EVERY stage
          "key_coins": true, "coin_step": 10, "key_coin_pareto": true, "key_supply_sig": true,
          "key_red_coins": true, "red_coin_star": 3, "require_100c_first": true,
          "directive_weights": {"RedCoin::Next": 10.0},
          "directive_rules": [                      // conditional weights, evaluated per state
            {"has_100c": false, "max_coins": 99,  "weights": {"Star::Collect": 0.0}},
            {"has_100c": false, "min_coins": 100, "weights": {"Star::Collect": 40.0}},
            {"has_100c": true,                    "weights": {"Mission::ReachRedCoinStar": 40.0}}
          ]},
       "children": [ /* finer lenses: Near, Lens, RngLens, PhaseLens, ObjectCount, BlueSwitchLens, ... */ ]}
    ]
  }
}
```

More Stage params (from the serde struct `scattershot/src/objectives/progress.rs`): `route_share` (speedup ReachRoute share for this Stage), `max_frames` (prune states whose cumulative frame count exceeds it), `max_zone_frames` (prune once time spent in this zone exceeds it), `progress` (intra-stage milestone lanes), `tricks` / trick excludes, `key_ttc_speed`, `key_water_step`, `key_health`, `coin_acts`. Weight keys may be exact (`"Star::Collect"`), a prefix (`"RedCoin::*"`) or `"*"`. A weight of `0.0` disables the directive in that Stage. `directive_rules` are checked first, then `directive_weights`, then `config.directive_weights`.

Lens kinds used in the repo (by frequency): `Stage, StarCollect, Side, Lens, Boss, Root, Busy, DialogOption, SaveMenuOption, ActSelectOption, Near, PurpleSwitchPress, RngLens, ObjectCount, PhaseLens, BlueSwitchLens, NpcTalk, CapState, ...`. Valid `directive_rules` condition keys are `has_100c, min_coins, max_coins, min_stars, max_stars, min_x/max_x, min_y/max_y, min_z/max_z`. For bucketing theory and writing new lenses, see the `venturi-lenses-bucketing` skill. For directives and ETA, see `venturi-directives-eta`.

## 3. Stage filters, starvation and shadowing

- **First match wins.** Children are tested in order, and a state belongs to the first Stage whose `level/area/min..max_stars/min..max_keys` all match. If an earlier, broader Stage also matches, the later one never sees a state. The validator reports this as `stage_overlap`. Make the ranges disjoint.
- **Star windows must cover the whole visit.** If you collect a star mid-course and `max_stars` stops one short, every state after that star falls out of the Stage (into Root, see 4). Set `max_stars` = entry stars + stars collected in this visit.
- **`stage_bonus` on every Stage, or on none.** In a mixed atlas, legacy 16-star bonus rules fire unexpectedly (validator: `stage_bonus_mixed`). A Stage with a much higher bonus soaks up selection and starves the others. That is fine for a single-course atlas and harmful for a multi-course one.
- **Directive names belong under `directive_weights`.** Stage params are a serde struct with defaults, so unknown keys are **silently ignored**, and that includes a directive name like `"Star::Collect": 2` placed directly in `params`. `validate` currently does not flag it (`coin100_pass1_rr_s4_exp.json` had exactly this bug until 2026-12-04). The same goes for typos in param names, so check spelling against the struct.
- **Use `directive_rules` to enforce order.** Example: "100c star first". Set `Star::Collect` to 0 while `has_100c=false && max_coins=99`, then raise it at `min_coins=100`. Strict order needs `require_100c_first: true` as well.

## 4. Testing with reference replays (`atlas_audit tas`)

```bash
python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_jp.json runs/pass2_compile/master_pass2_120star_jp.m64 \
    --max-root-frames 0 --max-loop-pct 1.0            # ROM picked from the movie header
# same thing raw:
./target/release/atlas_audit tas --atlas engine/atlases/star120_jp.json --m64 ref.m64 \
    --rom ../baserom.jp.z64 --max-root-frames 0 --max-loop-pct 1.5 --json
```

The audit replays a known-good movie through the atlas and records the cell for every frame. How to read the output:

| Line | Healthy | What a bad value means |
|---|---|---|
| `ROOT FALLTHROUGH: Nf` | **`0f`** | N frames matched no Stage, so they share a single coarse Root bucket. The search cannot tell those states apart, and progress there gets evicted. Fix the Stage filters (section 3). |
| `CONTROLLABLE LOOPS: n (p%)` | **p < about 1%** | The reference left a bucket and later came back to it while Mario was controllable. In the archive the later, better state competes with the earlier one in the same cell and may be thrown away. Fix by keying the missing progress variable (coins, red-coin mask, object count, phase) or by making the grid finer *only in that region*. `atlas_audit` prints its own strict `FAIL` word; the swarm bar is about 1%. |
| `ALL-FRAME LOOPS` | informational | Includes cutscenes and menus. Ignore. |
| `Buckets visited ... Nx compression` | about 3-6x | Below 2x: too fine (cells explode, memory blows up). Above 10x: too coarse (loops appear). |
| `Dwell fidelity p95` | about 15f or less | Long dwells mean the lens doesn't change while Mario makes progress, e.g. a missing `y_grid_log2` on vertical climbs. |
| `Per-Stage compression` | each Stage present | A Stage missing from the list never matched (shadowed or wrong filter). |

Use `--dump START..END` to print per-frame state for a loop window, then decide which variable separates the two visits. Re-run the audit after every change.

## 5. Search vs route optimization, and cross-ROM guides

There is no `--mode`; the regime follows from the flags you pass.

| Situation | Use when | Recipe |
|---|---|---|
| search (`--seed`) | No route yet: find *any* way to the goal from a prefix | `python3 tools/venturi_cli.py run A.json 10 --rom jp --threads 2 --seed prefix.m64 --out runs/x_exp` |
| `route-opt` (`--load-m64`) | You have a working `.m64` and want it faster (unified adaptive loop auto-promotes into solved regime) | `python3 tools/venturi_cli.py run A.json 15 --rom jp --threads 2 --load-m64 base.m64 --out runs/x_sp` (export: `runs/x_sp/best.m64`) |
| route-opt, global | Allow route changes | add `--corridor off` (also raise `--speed-explore`, default 0.15) |
| cross-ROM graft | JP target, US human TAS as the guide | add `--guide-m64 us_7310m.m64 --guide-rom ../baserom.us.z64 --guide-from F0 --guide-to F1` (the guide is tracked, never merged) |
| time trial | Optimise only after frame F toward a goal | `venturi_cli.py run ... --trial-from <F> --trial-goal stars:81` (branch-and-bound on the goal) |

Budget rules: always pass `--threads` (2 unless told otherwise) and a minutes value, and use `nice -n 10`. Run 2-10 minutes per iteration, then look at `stats.json`/viewer before going longer. `--save-budget-mb` caps save-state RAM (default 2048).

## 6. The `first_hit(end_zone)` trap

A search or export ends when the goal (star count, level exit, end zone) is first hit. The `.m64` file may contain extra frames after that (padding, menu mash). **Always compare runs by `first_hit`**: run `verify --expect-stars N`, which reports `first_hit@frame` and `trailing=`. Two common mistakes:

- Comparing raw file lengths. A "faster" file that is shorter only because its padding was trimmed is not faster.
- Defining the end zone as "level changed". For course exits, require `level == hub && !busy` (the exit cutscene finished). Otherwise a death warp or pause-exit also counts as a hit.

## 7. Pre-flight checklist (paste into your post)

- [ ] `atlas_audit validate` PASS, 0 errors (warnings understood)
- [ ] `version` in the JSON matches `--rom`
- [ ] `audit-atlas` on a reference: `ROOT FALLTHROUGH 0f`, loops under 1%, every Stage present in per-stage compression
- [ ] Star/key windows cover the whole visit; `stage_bonus` on every Stage
- [ ] Directive order rules (e.g. `has_100c`) checked with a 2-minute explore that reaches the first milestone
- [ ] Result exported and `venturi_cli.py verify` PASS from Frame 0; `first_hit` quoted

## 8. Traps seen in this repo

| Trap | Symptom | Fix |
|---|---|---|
| Overlapping Basement stages (`star16.json`) | A later Stage never gets cells | Disjoint star/key/area windows |
| Coin bucketing with plain `coin_step` | Coin-rich and coin-poor branches collide; 100c runs stall at about 90 | `key_coin_pareto` + `key_supply_sig` (bounded Pareto per cell) |
| Feasibility pruning during fades/act select | Valid states pruned while object lists are empty | Gate pruning on `!busy`. Engine fix was "P6"; ask `@venturi-engine` if you see it again |
| Wrong ROM / JP atlas on US | Search runs on JP `RngLens` seeds & star order, silently missing US 100c targets | Always use `engine/atlases/star120_us.json` for US and `engine/atlases/star120_jp.json` for JP. Both `venturi_cli.py audit-atlas` and `venturi_cli.py run` enforce `atlas["version"] == --rom` |
| Unaudited throwaway micro-atlas | Ad-hoc 5 KB micro-atlas loops inside its own window (`17x` coarse bucketing) and hides savings | Prefer the full ROM-matched atlas (`star120_us.json` / `star120_jp.json`) with `--load-m64 --speed-from/--speed-to`. If writing a focused sub-atlas, ALWAYS run `audit-atlas ... --from F1 --to F2` and verify `0f` root fallthrough and `<= 1.0%` loops |
| Diagonal vs pure-axis speed mixed in one stage | Good states evicted by worse ones that share the stage | Separate stages or lens params (see `venturi-lenses-bucketing`) |
