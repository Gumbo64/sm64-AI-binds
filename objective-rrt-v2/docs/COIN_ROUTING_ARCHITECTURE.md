# 100-Coin & Red-Coin Routing Architecture (`objective-rrt-v2`)

Empirical audit of `tasvideos-7310M-120star.m64` (all 128,808 frames replayed live in SM64 WASM), local Ukikipedia coin-dupe mechanics, current `oss2`/`scattershot`/`obrrt-objectives` audit, and unified architecture for ordered, unordered, and coin-dupe-aware routing.

---

## 1. Empirical Findings from `tasvideos-7310M-120star.m64`

### All 15 100-Coin Visits: Sources, Slack, Coupling, and Glitches

| Course | Act | Dur (f) | To 100c (f) | Companion Star (+f after 100c) | Official Total (Slack) | Pickups | `dt` med / `<=5f` / `<=15f` | `\|fv\|>48` / `HS>100` / `Air` | Fly / Shell | Key Coin Sources & Glitches Detected |
|---|---:|---:|---:|---|---:|---:|---|---|---:|---|
| **CCM** | 2 | 2310 | 1635 | S3 (+562f) | 154 (+54) | 86 | 2f / 61% / 72% | 93% / 47% / 20% | 0 / 0 | 81y (72 in slide A2), 10hb (1 sw), 5mb, 4r. One-way slide split (A1: 23c -> A2: 100c). |
| **WF** | 1 | 1583 | 1174 | S4 (+294f) | 141 (+41) | 68 | 4f / 64% / 76% | 24% / 0% / 38% | 0 / 0 | 54y, 20hb (1 sw), 16r (all 8), 10 enemy blue (2 Piranhas). |
| **BoB** | 2 | 2517 | 2177 | S2 (+225f) | 146 (+46) | 94 | 1f / 72% / 75% | 60% / 57% / 82% | **50** / 0 | 87y (**50 pickups in `ACT_FLYING`** sky rings), 12r (6), 1my. BLJ + tree redirect + flight. |
| **BBH** | 2 | 2435 | 2089 | S2 (+229f) | 151 (+51) | **23** | 41f / 9% / 23% | 0% / 0% / 57% | 0 / 0 | **70 enemy blue (14 Boos x 5!)**, 20hb (1 sw), 10r (5). |
| **DDD** | 1 | 2757 | 2328 | S3 (+312f) | **106 (+6)** | 68 | 6f / 46% / 76% | 12% / 12% / 12% | 0 / 0 | 54y (41 A1 + 13 A2), **30hb (1 sw, mandatory!)**, 16r (8). Ultra-tight slack. |
| **HMC** | 1 | 2668 | 2258 | S2 (+294f) | 139 (+39) | 60 | 4f / 53% / 61% | 47% / 18% / 67% | 0 / 0 | 44y, **35hb (1 sw)**, 16r (8), 5 enemy blue (Mr. I). |
| **LLL** | 5 | 1988 | 1584 | S5 (+288f) | 133 (+33) | 85 | 4f / 56% / 77% | **92%** / 0% / 26% | 0 / **19** | 76y (68 A1 + 8 volcano A2), 14r (7), 10 enemy blue (2 Mr. I's). Shell-riding + lava-side hops. |
| **SSL** | 2 | 2289 | 1888 | S6 (+287f) | 136 (+36) | 65 | 9f / 45% / 67% | 42% / 31% / 83% | **14** / 0 | 49y + 2my, 15hb (A2 sw), 14r (7), **20 enemy blue (4 Pokeys mid-flight at `fv~355`!)**. One-way pyramid (A1: 57c -> A2: 100c). |
| **JRB** | 2 | 2281 | 1803 | S4 (+362f) | **104 (+4)** | 68 | 5f / 51% / 72% | 37% / 27% / 29% | 0 / 0 | 54y, **30hb (1 sw, mandatory!)**, 16r (8). Metal-cap BLJ + tightest slack in SM64. |
| **TTM** | 3 | 2594 | 2258 | S3 (+223f) | 137 (+37) | 80 | 6f / 47% / 61% | 78% / 60% / 25% | 0 / 0 | 68y+1my across 4 areas (A1:36->A2:47->A3:84->A4:97->A1:100), 15mb, 16r (8). **Bob-omb Delayed-Grab Star Clone** (`bhvStarSpawnCoordinates` held 104f). |
| **THI** | 3 | 2266 | 1925 | S3 (+226f) | 192 (+92) | 49 | 5f / 54% / 58% | 51% / 31% / 57% | 0 / 0 | **45 enemy blue (9 Big Goombas/Big Piranhas!)**, 31y, 14r (7), 10hb (A3 sw). A1:32->A3:56->A1:100. |
| **SL** | 1 | **1413** | **974** | S5 (+325f) | 128 (+28 / **inf**) | 92 | **1f / 87% / 92%** | 38% / 0% / 27% | 0 / **24** | **Rapid Moneybag Duplication on Shell!** 2->58 Moneybags in 90f, +80c in 150f (`1.88 f/coin`); skips Igloo completely. |
| **WDW** | 2 | 1837 | 1475 | S5 (+246f) | 152 (+52) | 68 | 4f / 60% / 79% | 29% / 10% / 74% | 0 / 0 | 54y (incl. boxes), **30hb (1 sw)**, 16r (8 in A2). A1:58->A2:100. |
| **RR** | 1 | 2114 | 1770 | S6 (+228f) | 146 (+46) | 69 | 4f / 60% / 78% | 9% / 0% / 46% | 0 / 0 | 56y, **30hb (1 sw)**, 14r (7). |
| **TTC** | 1 | 1471 | 1133 | S6 (+225f) | 128 (+28) | 64 | 1f / 71% / 86% | 3% / 0% / 89% | 0 / 0 | 48y+1my, **35hb (1 sw)**, 16r (8). **Bob-omb Delayed-Grab Star Clone** (`bhvStarSpawnCoordinates` held 106f). |

### Key Empirical Conclusions
1. **Coin duping & cloning are actively used in `7310M`**: SL Rapid Moneybag Duplication (`58` Moneybags, `83` duped coins) and TTM/TTC Bob-omb Delayed-Grab Star Cloning.
2. **Tight momentum coupling across pickups**: median inter-pickup gap is `1-6f` in 13/15 courses; `46-87%` of pickups happen within `<=5f` of the previous pickup (mid-flight, mid-shell-ride, mid-slide, mid-BLJ).
3. **Pure Euclidean TSP fails on 78% of red-coin stages**: exact Euclidean Held-Karp matches `7310M` in only `5/23` visits (`22%`); in `18/23` visits, `7310M` takes a `1.05x-1.65x` longer Euclidean path due to flight energy (`E = fv^2/4 + y`), verticality, momentum carry, and 100c interleaving.

---

## 2. Coin-Dupe & Cloning Mechanics (Ukikipedia Summary)

- **Rapid Moneybag Duplication (SL)**: Cross `800u` wake radius on the exact frame the Moneybag returns within `100u` of home -> spawns awake copy while keeping asleep copy (`+1` Moneybag = `+5c` every 2 frames; 1/50 RNG home-shift).
- **Coin / Spawner Cloning (BoB, WF, BitFS, TTM, WDW, DDD, RR, TTC)**: 2-frame Delayed Grab / loading-zone hold fills a vacant object slot with a spawned coin/star; released coin clone freezes `oHeldState` and never notifies `bhvCoinFormation`, so unloading (`>2100u`) and returning respawns the coin.
- **Breaking-Disappearing Cork Box (SSL, BoB, WF)**: Break Cork Box on the exact frame it despawns -> drops 3 coins AND respawns with zero object-slot consumption (true infinite coins).
- **Big Piranha Plant Glitch (THI)**: Hit on last frame out of ground, kill next cycle, reload area -> respawns for +5 blue coin.
- **Ride Cancelling (BoB, LLL, SSL, SL, THI)**: Dismount shell on the exact frame of coin pickup -> stop-riding signal overrides coin unload flag.
- **Timestop Coin Reuse (JP only)**: Move during proximity textbox, collect coin (doesn't unload), enter warp -> coin persists on return.

---

## 3. Unified Routing Architecture

### 3.1 Red-Coin Routing
1. **Canonical `u8` collected bitmask** (`red_mask: u8`, replacing opaque FNV hash) with 3 declarative modes on `Stage`:
   - `"unordered"` (default): full `u8` subset key (`Archive` performs exact Held-Karp DP when two permutations meet at the same voxel).
   - `"dag"`: optional `prereqs: [u8; 8]` partial order (e.g. HMC track chain, BoB sky vs ground).
   - `"ordered"`: collapses to `st.red_coins` (`0..=8`, 9 states).
2. **Milestone Lanes grouped by `red_mask.count_ones()`** (+ optional 2-4 bit region mask), capping lanes at `<= 16-32` instead of diluting Thompson sampling across 256 masks.
3. **3-Way Momentum/Energy Portfolio in `RedCoin::Next` + `WingRed::Next`**:
   - 50% Physics-Weighted Held-Karp DP (`horiz + 3.2*climb + 0.6*drop`, with first-leg velocity-alignment discount `-6.0 * dot(vel_xz, dir_xz)`).
   - 35% Softmax Top-3 First-Coin Sampling (`T = 600u`) so alternative permutations explore freely without clobbering the primary order.
   - 15% `RedCoin::Chain2` 2-coin momentum carry.
   - `WingRed::Next` using flight-energy invariant `E = fv^2/4 + s.y - p.y - 300 - 0.05*dist >= 0`.

### 3.2 100-Coin Routing: Macro Supply Signature (`u16`) + Bounded Pareto `(coins, frames)` Frontier
1. **Macro Supply Signature (`supply_sig: u16`, `K = 6..10` clusters)**:
   - Partition each course's coins into `<= 10` natural clusters (Blue Coin Switch, Red Coin group, Boo/Goomba enemy pack, Wing sky rings, sub-area/slide, repeatable dupe site, spatial formations).
   - Track monotonically across multi-area transitions on `Archive::Node` (`coin_sig: u16`, `area_mask: u8`, `coins_at_end: i16`: `+5 bytes/Node`).
   - Repeatable dupe sites (`repeatable: true`) keep their bit `0` while alive so duping never fragments masks or triggers dead-end pruning.
2. **Bounded Pareto `(coins, frames)` Frontier per `(key, supply_sig)` Bucket**:
   - Remove `Stage.coins` from the hash key when `coin_pareto = true`.
   - Maintain up to `W_max = 6` non-dominated `(coins DESC, frames ASC)` healthy cells per `(key, supply_sig)` (generalizing the existing Healthy/Damaged Pareto tier):
     - Cell `A` dominates `B` iff `A.coins >= B.coins && A.frames <= B.frames && (A.coins > B.coins || A.frames < B.frames)`.
     - If frontier exceeds `W_max`, keep both endpoints (`min_frames`, `max_coins`) and thin interior by smallest coin gap.
   - **Result**: zero `coin_step` destruction, zero depletion aliasing, coin dupes automatically preserved & celebrated, `< 60K` cells even on 4-area TTM (`< 3%` of archive budget).
   - Auto-collapses to standard 1-cell fastest-frame mode the instant `st.has_star(course, 6)` becomes true.
3. **Dynamic Feasibility Pruning**:
   - Reject states with `s.coins + live_area_supply(s) + reachable_other_areas(s, node.coin_sig) + dupe_slack(s) < 100`.
   - Counts all missing sources (`bhvBoo*`, huge `bhvGoomba`, `bhvPokey`, `bhvMrI`, `bhvBigPiranha`, `bhvMoneybag`, `bhvCrazyBox`, `bhvCorkBox`, `bhvCoinFormation.value`, active/unpressed `bhvBlueCoinSwitch`).
   - Respects one-way area splits (SSL Pyramid, CCM Slide) and sets `dupe_slack = +100` whenever any `repeatable: true` cluster is alive.
4. **Localized Trick & Micro-Facet Composition**:
   - `BlueSwitchFacet` (`active_blue_mask: u8`, `timer_bin = oTimer/40`) active ONLY during the 240f switch window (`< 400` cells).
   - `MoneybagDupeFacet` / `CorkBoxDupeFacet` / `CloneHoldFacet` active ONLY inside local `~1000u` trigger spheres (`< 200` cells); the global Pareto `(coins, frames)` frontier carries their coin surplus across the entire stage.

### 3.3 Coin-Order-Independent Speedup Mode (`oss2/src/speed.rs`)
1. Record `coins: i16`, `supply_sig: u16`, and per-cluster suffix demand `suffix_cluster_coins` on `RoutePt`.
2. In `ReachRoute::eta`, when `!s.has_star(course, 6)` and `target.coins < 100`, require:
   - `s.coins >= target.coins + overlap_loss(s, target)` AND `s.coins + rem_max(s) >= 100`.
   - Blocks silent coin-skipping while legally accepting yellow-coin substitutions, cluster reorderings, and coin dupes!
3. Fix `find_spatial_shortcut` (require `route.pts[k].coins == route.pts[a].coins || cell.coins >= route.pts[k].coins`) and `dawdle` (require `pts[k].coins == pts[t].coins`).
4. Add early-100c pivot in `carry_and_repair`: when a duped/faster branch hits `coins >= 100` early, grab the 100c star and bridge straight to the post-100c companion-star anchor.
