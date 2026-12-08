# OSS2 — Objective-RRT v2

**A declarative Go-Explore engine for long-horizon, contact-rich planning in any deterministic simulator. Super Mario 64 is the stress test; the output is a Frame-0 verified trajectory.**

| | |
|---|---|
| 📊 **[Live 120★ Star Delta & Dual Viewer](https://gumbo64.github.io/sm64-viewer/?delta=1)** | Frame-aligned side-by-side JP 120★ vs US 120★ WR (`7310M`) playback, per-star Version Δ / Optimised Δ, and divergence inspector. Zero install. |
| 🗺️ **[Live Interactive Atlas Explorer](https://gumbo64.github.io/sm64-viewer/?oss2=1)** | Validated atlases + Go-Explore run snapshots (cells, lineage, facet stats, playable replays). Zero install. |
| ▶️ **[Live Replay Viewer](https://gumbo64.github.io/sm64-viewer/)** | Watch the Frame-0 verified JP 120★ run on the real game in your browser (you supply the ROM). |

---

## How OSS2 Works (30-Second Overview)

```
 JSON Atlas ──▶ Facets (BucketKey) ──▶ Directives + ETA ──▶ Unified Adaptive Loop ──▶ Frame-0 Verified Trajectories
 (stages,        (which states count      (short-horizon skills,   (explore → graft guide →     (.m64 replays, zero RAM
  goals,          as "different";          bandit + GA; Eta =       speed up, one loop)          edits, stitched by a
  weights)        Pareto archive)          Done / Frames(f) / Lost)                              portfolio DP)
```

| Pillar | What it does |
|---|---|
| **Atlas & Stages** | A JSON tree of `Stage` filters (course, star window, cap/key progress, …) splits a run into phases. Per-stage `stage_bonus`, directive weights and rules steer effort. 34 validated atlases ship in [`oss2/atlases/`](objective-rrt-v2/oss2/atlases/). |
| **Facets & Bucketing** | Facets decide when two states are "different" (quantized position, action phase, coins, `PhaseLens`, `RngLens`, …). The archive keeps one strong state per cell; Pareto buckets stop a fast-but-fragile state from evicting a valid one. |
| **Directives & ETA** | Short-horizon skills (wall-kick, BLJ, grab, coin tour, door skip, RNG toggle, …) run by a bandit + GA. Each reports `Eta::Done`, `Frames(f)` or `Lost`, so dead branches die instantly. |
| **Unified Adaptive Loop** | **Explore** an unsolved segment from a seed → **graft a guide** (`--guide-m64`, even cross-ROM US→JP: follow while states match, recover locally when they diverge) → **speed up** a loaded route (`--load-m64`) with exact reconvergence. |

---

## Beyond SM64: Porting OSS2 to MuJoCo, Robotics & Any Simulator

Nothing in the search core (Atlas tree, bucketed archive, Directive runner, speedup corridor, `atlas_audit`, portfolio stitcher) knows about Mario. A port means writing three thin layers — **simulator adapter, Facets, Directive library** — not touching the engine.

**The simulator contract (3 methods):**

| Method | Purpose | MuJoCo equivalent |
|---|---|---|
| `step(action)` | Bit-exact deterministic advance | `mj_step` (fixed `timestep` & solver settings, no host noise) |
| `save_state()` / `load_state()` | Fast snapshot/restore of mutable state (target < 200 µs) | `mj_getState` / `mj_setState` (`mjSTATE_INTEGRATION`) |
| `read_state()` | Small fixed-size POD struct for Facets & ETA | body/site poses, `cvel`, contacts, sensors |

> [!IMPORTANT]
> **Check determinism, don't assume it:** replay N steps from t=0 and from a mid-run snapshot, and require identical state hashes. Works with MuJoCo/MJX, Brax, Genesis, Bullet, Isaac (deterministic mode) or any custom engine.

| OSS2 concept | SM64 (this repo) | MuJoCo / Robotics | General Planning |
|---|---|---|---|
| **Atlas & Stages** | Courses, star windows, key progress | Contact-mode graph: approach → grasp → reorient → insert | Subgoal / phase decomposition |
| **Facets & BucketKey** | Quantized `(x,y,z)`, action phase, `RngLens` | EE/object pose, contact bitmask, slip regime | State abstraction, novelty cells |
| **Directives & ETA** | Wall-kick, BLJ, coin tour | Motion primitives (reach, pivot, balance recovery); `Lost` = fall/drop | Options / macro-actions + cost-to-go |
| **Adaptive Loop** | Graft the US TAS onto JP, then tighten frames | **Cross-embodiment demo grafting** (teleop/mocap onto a new morphology), then tighten time/energy | Discovery → demo-guided search → trajopt |
| **Verified Output** | Frame-0 `.m64`, `visit_portfolio.json` | Diverse, physically valid trajectories for **BC / diffusion / RL dataset synthesis** | Trajectory dataset synthesis |

### Live Replanning for Robotics (Atlas-Guided MPC)

For closed-loop robotics under slip, disturbances, and sim-to-real mismatch, keep the exact same **Atlas, Facets, and Directives**, and swap one-shot open-loop commit for **receding-horizon re-sampling**:

1. **Sync to live state:** `load_state(s_real)` from robot sensors / state estimation.
2. **Locate stage & next subgoal:** `Tree::key(s_real)` maps the live state into the Atlas (automatically catching fallbacks, e.g. dropped grasp → `Approach`) and picks the nearest forward archive anchor (the robotics equivalent of `ReachRoute`).
3. **Re-sample short horizon (`0.3s–1.5s`) at 10–50 Hz:** run Directive-seeded GA / CEM / MPPI from `s_real`, warm-started by shifting the previous tick's plan (GPU-batched in MuJoCo MJX / Warp / Brax).
4. **Execute `1..k` control steps, observe, repeat** — while an optional slow background loop keeps expanding the global Atlas whenever obstacles or objects move macroscopically.

Plain MPC (MPPI / CEM / MJPC) gets trapped in contact-mode local minima; **Atlas-Guided MPC** gives short-horizon sampling global topological guidance and recovery memory.

**Where OSS2 shines vs doesn't:**
- ✅ **Shines** at long-horizon, sparse-reward, contact-rich planning, demonstration synthesis, and Atlas-guided online replanning.
- ⚠️ **Needs** a fast deterministic simulator with save/restore (`load_state` from real sensors for closed-loop MPC — never runs raw rollouts on physical hardware).
- ⚠️ **Requires domain scaffolding:** a new domain needs a minimal Atlas and 3–5 core Directives first; for ultra-low-latency deployment without a live sim, distill the trajectories into a BC / diffusion / RL policy.

📘 Porting blueprint: [`.agents/skills/oss2-porting-new-game/SKILL.md`](.agents/skills/oss2-porting-new-game/SKILL.md)

---

## Turnkey CLI (`tools/oss2_cli.py`) & 5-Minute Quickstart

> [!NOTE]
> Bring your own ROMs: JP 1.0 as `baserom.jp.z64` (main target) and/or US as `baserom.us.z64`. ROMs are **never** committed. The decomp bindings come from the `sm64-binds` crate.

All searching, verification, diagnosis, and replay analysis goes through one guarded CLI — [`objective-rrt-v2/tools/oss2_cli.py`](objective-rrt-v2/tools/oss2_cli.py) (18 subcommands). It auto-rebuilds stale binaries, validates atlases, detects cross-ROM `--guide-rom`, enforces disk & runtime budgets, blocks regressions against `--load-m64`, writes reproducible `cmd.txt` + `search.pid`, and Frame-0 verifies exports automatically.

```sh
cd objective-rrt-v2
python3 tools/oss2_cli.py doctor --fix          # preflight health check + rebuild stale binaries
python3 tools/oss2_cli.py status --visit V019   # incumbent .m64s, live PIDs, visit frame ranges

# Cold discovery / segment search (--seed)
python3 tools/oss2_cli.py run oss2/atlases/star120_jp.json 10 \
  --rom jp --threads 4 --seed prefix.m64 --out runs/my-test \
  --trial-from <prefix_len> --trial-goal stars:<N>@6.1 --expect-stars <N> \
  -- --guide-m64 ref.m64 --guide-from <A> --guide-to <B> --max-save-mb 256

# In-place surgical speedup of an already-working visit (--load-m64)
python3 tools/oss2_cli.py run oss2/atlases/<atlas>.json 10 \
  --rom jp --threads 2 --load-m64 master.m64 --out runs/my-opt \
  --speed-from <F1> --trial-from <F1> --trial-goal stars:<N>+<COURSE>:<BIT> \
  -- --speed-to <F2> --corridor 800 --max-save-mb 256

# Post-mortem, Frame-0 verification, object inspection, cross-ROM diff & atlas audit
python3 tools/oss2_cli.py diagnose runs/my-opt
python3 tools/oss2_cli.py verify out.m64 --rom jp --expect-stars 120 --expect-grand-star
python3 tools/oss2_cli.py inspect out.m64 --frames F1,F2 --objects --radius 5000
python3 tools/oss2_cli.py diff jp.m64 us.m64 --rom jp
python3 tools/oss2_cli.py audit-atlas oss2/atlases/<atlas>.json ref.m64
python3 tools/oss2_cli.py invariance out.m64 --at <F> --trials 20 --mode both
```

No env-var sprawl: every parameter is a native CLI flag (`run` strips inherited `OSS_*`/`OBRRT_*`). Add `--dry-run` to preview the exact command.

📘 **Full CLI Operator Skill (all 18 subcommands, flag placement, search modes & sandboxed workers):** [`.agents/skills/oss2-cli/SKILL.md`](.agents/skills/oss2-cli/SKILL.md)  
📋 **Hard guardrails (never call `atlas_search` directly, ≤15 min bounded tests, always Frame-0 `verify`):** [`AGENTS.md`](AGENTS.md)

---

## Distributed Multi-Device Search (`oss2-p2p` over Iroh)

Every peer runs its own search, shares replays that found something new, and re-verifies everyone else's replays locally — no peer is trusted.

```sh
curl -fsSL https://github.com/Gumbo64/sm64-AI-binds/releases/latest/download/join.sh | bash -s -- <ticket>
docker run --rm -v ./baserom.jp.z64:/rom.z64:ro oss2-p2p --rom /rom.z64 --join <ticket> --builtin-atlas star120_jp
```

No ticket = host (prints one). ROM-less relay: `--seed-only`. Details: [`objective-rrt-v2/p2p/README.md`](objective-rrt-v2/p2p/README.md).

---

## 120★ Benchmarks: JP Run & US Backport vs. US 120★ WR (`7310M`)

All results are **Frame-0 verified from power-on with zero RAM edits** (`oss2_cli.py verify --expect-stars 120 --expect-grand-star`).

| Run | ROM | Total Frames | 120th Star | Grand Star (`first_hit`) | Delta vs. US `7310M` | Status |
|---|---|---:|---:|---:|---:|---|
| **US 120★ WR Reference (`7310M`)** | US | **128,808f** | `127,519` | `128,807` | `0f` (baseline) | Human-crafted TASVideos WR reference |
| **OSS2 JP 120★ Live Master** | JP | **129,270f** | `127,967` | `129,270` | **`+462f`** | ✅ Frame-0 verified (`15/15` courses `0x7f`, `CASTLE=0x1f`, `FLAGS=0x1f00018f`) · [Side-by-Side Viewer](https://gumbo64.github.io/sm64-viewer/?delta=1) |
| **OSS2 US 120★ Backport** | US | **128,808f** | `127,519` | `128,807` | **`+0f` (tie)** | ✅ Honest Frame-0 audit (zero unverified claims; see portability breakdown below) |

### JP 120★ Breakdown vs. US `7310M` (`+462f` total)
- **Version Δ (`+112f` net `VERSION_JP` tax):** JP saves frames on Peach intro (`-67f`), bare `JRB:S5` star (`-111f`, no exclamation box), and shorter Eyerok/Wiggler/King Bob-omb/Toad/MIPS dialogs, but pays longer JP dialogs/cutscenes on `CotMC` (`+82f`), `CCM` Snowman (`+33f`), 100-coin dances, and `!BUGFIX_DIALOG_TIME_STOP` (which eliminates US's airborne Boo-dialog merge window).
- **Act-Selector Padding (`+36f`):** Remaining neutral frames on act selectors used to preserve downstream `gGlobalTimer` / `gRandomSeed16` phase alignment.
- **Optimised Gameplay Δ (`+324f`):** Concentrated primarily in `THI:100c+S3` (`+142f`) and `BBH:S1` (`+100f`), with **`74` stars tied** and **`9` stars already faster than US `7310M`** (including `TotWC` `-6f` pure gameplay and `WF:S1` `-3f` non-dialog).
- **Sub-`7310M` Tech Discovered Autonomously by OSS2:** OSS2 discovered **1-Frame Wall-Cancel Big Boo Instant Death** (`OBJ_MOVE_HIT_WALL` triggers `boo_stop()` on frame 1 instead of a 32-frame death slide — `-24f` faster than US `7310M` on Big Boo!), generalized via wall-raycast across all three Big Boo fights.

### US 120★ Backport Findings (`+0f` tie vs. `128,808f` so far)
- **Portability audit:** Every large negative raw delta in the JP master (`JRB:S5 -111f`, `SSL:S4 -77f`, `Peach Intro -67f`, `THI:S6 -40f`, `BoB:S1 -37f` dialog, `Castle Toad/MIPS`) was Frame-0 audited and confirmed to be a `VERSION_JP`-specific ROM difference (`0f` portable active gameplay).
- **Direct US `oss2` optimization:** 18 bounded `--rom us` strikes across Zone 5/6 (`105,050..128,808`) tied US `7310M` (`+0f`) on real castle-exit / Grand Star completion, while mapping the **100% RNG+GT invariant tail (`f=124,312..128,808`)** and a **45-frame zero-cost hub dust-dial bank** (`RR` + `TTC_H1`) ready to absorb true sub-`7310M` macro/tech breakthroughs 1:1 onto US `< 128,808f`.

---

## Repository Map & Guides

| Path | What's there |
|---|---|
| [`objective-rrt-v2/oss2/`](objective-rrt-v2/oss2/README.md) | `atlas_search` engine: atlas format, facets, directives, flags |
| [`objective-rrt-v2/p2p/`](objective-rrt-v2/p2p/README.md) | `oss2-p2p` distributed search over iroh |
| [`objective-rrt-v2/objectives/`](objective-rrt-v2/objectives/) | SM64 domain knowledge: one file per objective/Directive type (coins, doors, grabs, bosses, moves, …) |
| [`objective-rrt-v2/core/`](objective-rrt-v2/core/) | The search↔domain contract: game snapshots, state reads/hashes, the `Objective` trait |
| [`objective-rrt-v2/search/`](objective-rrt-v2/search/) | Shared engine pieces: GA attempts, ETA learning, diagnostics, tuning |
| [`objective-rrt-v2/scattershot/`](objective-rrt-v2/scattershot/) | Archive & pellet store that `oss2` builds its bucketed archive on |
| [`objective-rrt-v2/tools/oss2_cli.py`](objective-rrt-v2/tools/oss2_cli.py) | The one CLI (18 subcommands): doctor, status, run, diagnose, verify, inspect, diff, audit-atlas, invariance, phases, handoff, export, plan-route |
| [`.agents/skills/oss2-cli/SKILL.md`](.agents/skills/oss2-cli/SKILL.md) | Universal operator skill for `oss2_cli.py` (flags, modes, verification guardrails, sandboxed worker layer) |
| [`AGENTS.md`](AGENTS.md) | Hard rules + the 5-step unattended loop (humans & agents) |
| [`objective-rrt-v2/docs/`](objective-rrt-v2/docs/) | [`HUMAN_TUTORIAL.md`](objective-rrt-v2/docs/HUMAN_TUTORIAL.md) · [`FRAMEWORK_OVERVIEW.md`](objective-rrt-v2/docs/FRAMEWORK_OVERVIEW.md) · [`P2P_MULTI_DEVICE_HANDOFF.md`](objective-rrt-v2/docs/P2P_MULTI_DEVICE_HANDOFF.md) |
| [`.agents/skills/`](.agents/skills/) | Task guides — start with [framework intuition](.agents/skills/oss2-framework-intuition/SKILL.md) |

<sub>Legacy code lives in tags: [`archive/pre-oss2-master`](https://github.com/Gumbo64/sm64-AI-binds/tree/archive/pre-oss2-master) (condensed obrrt2) and [`archive/pre-condense`](https://github.com/Gumbo64/sm64-AI-binds/tree/archive/pre-condense) (v1 RRT / scattershot).</sub>
