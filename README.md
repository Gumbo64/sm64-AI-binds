# Venturi

**A declarative Go-Explore TAS search and optimization engine for Super Mario 64 120★ *(formerly Objective Scattershot / OSS2)*. Every result is a Frame-0 verified `.m64` replay with zero RAM edits.**

> **Why "Venturi"?** Classic *Scattershot* blasts random input rollouts across flat buckets. Like a **Venturi tube** accelerating fluid through a tight constriction, **Venturi** collapses raw state space tightly and modularly through **Facet** trees and drives real physics inputs through that constricted corridor with **Directives**.

| | |
|---|---|
| 📊 **[Live 120★ Star Delta & Dual Viewer](https://gumbo64.github.io/sm64-viewer/?delta=1)** | Frame-aligned side-by-side JP 120★ vs US 120★ WR (`7310M`) playback, per-star Version Δ / Optimised Δ, and divergence inspector. Zero install. |
| 🗺️ **[Live Interactive Atlas Explorer](https://gumbo64.github.io/sm64-viewer/?oss2=1)** | Validated atlases + Go-Explore run snapshots (cells, lineage, facet stats, playable replays). Zero install. |
| ▶️ **[Live Replay Viewer](https://gumbo64.github.io/sm64-viewer/)** | Watch the Frame-0 verified JP 120★ run on the real game in your browser (you supply the ROM). |

---

## How Venturi Works (Atlas = Run Config · Top-Down Facets · Bottom-Up Directives)

```
 Atlas JSON (run config) ──▶ Facets (top-down map) + Directives (bottom-up macros) ──▶ Adaptive Loop ──▶ Frame-0 .m64
```

| Pillar | Direction | What it does |
|---|---|---|
| **Atlas (Run Config)** | **Declares the run** | A single JSON run config describing *which* **Facets** and *which* **Directives** (with stage filters, `stage_bonus`, weights, and rules) are active in each phase of a 120★ run. Validated atlases ship in [`venturi/oss2/atlases/`](venturi/oss2/atlases/). |
| **Facets & Bucketing** | **Top-down** (state map) | Facets partition and collapse the game's state space modularly from the top down into discrete `BucketKey` cells (quantized `(x,y,z)`, action phase, coins, `PhaseLens`, `RngLens`, `Busy` cutscene separation, …). The archive keeps one strong state per cell, with Pareto tiers so a fast-but-damaged state never evicts a healthy one. |
| **Directives & ETA** | **Bottom-up** (macros) | Directives are reusable, short-horizon SM64 **controller macros** (wall-kick, BLJ, grab, coin tour, door skip, boss wall-cancel, RNG toggle, …) run by a bandit + GA from any cell. Each generates real N64 inputs and returns `Eta::Done`, `Frames(f)`, or `Lost` so dead branches die immediately. |
| **Unified Adaptive Loop** | **Meets in the middle** | Top-down Facets remember *where* search has reached and pick frontier cells; bottom-up Directives push *out* from those cells with real physics inputs — combining **cold exploration** (`--seed`), **cross-ROM guide grafting** (`--guide-m64`), and **in-place corridor speedup** (`--load-m64`) in one loop. |

---

## Turnkey CLI (`tools/venturi_cli.py`) & 5-Minute Quickstart

> [!NOTE]
> Bring your own ROMs: JP 1.0 as `baserom.jp.z64` (main target) and/or US as `baserom.us.z64`. ROMs are **never** committed. The decomp bindings come from the `sm64-binds` crate.

All searching, verification, diagnosis, and replay analysis goes through one guarded CLI — [`venturi/tools/venturi_cli.py`](venturi/tools/venturi_cli.py) (18 subcommands; [`oss2_cli.py`](venturi/tools/oss2_cli.py) remains as a compatible alias). It auto-rebuilds stale binaries, validates atlases, detects cross-ROM `--guide-rom`, enforces disk & runtime budgets, blocks regressions against `--load-m64`, writes reproducible `cmd.txt` + `search.pid`, and Frame-0 verifies exports automatically.

```sh
cd venturi
python3 tools/venturi_cli.py doctor --fix          # preflight health check + rebuild stale binaries
python3 tools/venturi_cli.py status --visit V019   # incumbent .m64s, live PIDs, visit frame ranges

# Cold discovery / segment search (--seed)
python3 tools/venturi_cli.py run oss2/atlases/star120_jp.json 10 \
  --rom jp --threads 4 --seed prefix.m64 --out runs/my-test \
  --trial-from <prefix_len> --trial-goal stars:<N>@6.1 --expect-stars <N> \
  -- --guide-m64 ref.m64 --guide-from <A> --guide-to <B> --max-save-mb 256

# In-place surgical speedup of an already-working visit (--load-m64)
python3 tools/venturi_cli.py run oss2/atlases/<atlas>.json 10 \
  --rom jp --threads 2 --load-m64 master.m64 --out runs/my-opt \
  --speed-from <F1> --trial-from <F1> --trial-goal stars:<N>+<COURSE>:<BIT> \
  -- --speed-to <F2> --corridor 800 --max-save-mb 256

# Post-mortem, Frame-0 verification, object inspection, cross-ROM diff & atlas audit
python3 tools/venturi_cli.py diagnose runs/my-opt
python3 tools/venturi_cli.py verify out.m64 --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py inspect out.m64 --frames F1,F2 --objects --radius 5000
python3 tools/venturi_cli.py diff jp.m64 us.m64 --rom jp
python3 tools/venturi_cli.py audit-atlas oss2/atlases/<atlas>.json ref.m64
python3 tools/venturi_cli.py invariance out.m64 --at <F> --trials 20 --mode both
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

No ticket = host (prints one). ROM-less relay: `--seed-only`. Details: [`venturi/p2p/README.md`](venturi/p2p/README.md).

---

## 120★ Benchmarks: JP Run & US Backport vs. US 120★ WR (`7310M`)

All results are **Frame-0 verified from power-on with zero RAM edits** (`venturi_cli.py verify --expect-stars 120 --expect-grand-star`).

| Run | ROM | Total Frames | 120th Star | Grand Star (`first_hit`) | Delta vs. US `7310M` | Status |
|---|---|---:|---:|---:|---:|---|
| **US 120★ WR Reference (`7310M`)** | US | **128,808f** | `127,519` | `128,807` | `0f` (baseline) | Human-crafted TASVideos WR reference |
| **Venturi JP 120★ Live Master** | JP | **129,270f** | `127,967` | `129,270` | **`+462f`** | ✅ Frame-0 verified (`15/15` courses `0x7f`, `CASTLE=0x1f`, `FLAGS=0x1f00018f`) · [Side-by-Side Viewer](https://gumbo64.github.io/sm64-viewer/?delta=1) |
| **Venturi US 120★ Backport** | US | **128,808f** | `127,519` | `128,807` | **`+0f` (tie)** | ✅ Honest Frame-0 audit (zero unverified claims; see portability breakdown below) |

### JP 120★ Breakdown vs. US `7310M` (`+462f` total)
- **Version Δ (`+112f` net `VERSION_JP` tax):** JP saves frames on Peach intro (`-67f`), bare `JRB:S5` star (`-111f`, no exclamation box), and shorter Eyerok/Wiggler/King Bob-omb/Toad/MIPS dialogs, but pays longer JP dialogs/cutscenes on `CotMC` (`+82f`), `CCM` Snowman (`+33f`), 100-coin dances, and `!BUGFIX_DIALOG_TIME_STOP` (which eliminates US's airborne Boo-dialog merge window).
- **Act-Selector Padding (`+36f`):** Remaining neutral frames on act selectors used to preserve downstream `gGlobalTimer` / `gRandomSeed16` phase alignment.
- **Optimised Gameplay Δ (`+324f`):** Concentrated primarily in `THI:100c+S3` (`+142f`) and `BBH:S1` (`+100f`), with **`74` stars tied** and **`9` stars already faster than US `7310M`** (including `TotWC` `-6f` pure gameplay and `WF:S1` `-3f` non-dialog).
- **Sub-`7310M` Tech Discovered Autonomously by Venturi:** Venturi discovered **1-Frame Wall-Cancel Big Boo Instant Death** (`OBJ_MOVE_HIT_WALL` triggers `boo_stop()` on frame 1 instead of a 32-frame death slide — `-24f` faster than US `7310M` on Big Boo!), generalized via wall-raycast across all three Big Boo fights.

### US 120★ Backport Findings (`+0f` tie vs. `128,808f` so far)
- **Portability audit:** Every large negative raw delta in the JP master (`JRB:S5 -111f`, `SSL:S4 -77f`, `Peach Intro -67f`, `THI:S6 -40f`, `BoB:S1 -37f` dialog, `Castle Toad/MIPS`) was Frame-0 audited and confirmed to be a `VERSION_JP`-specific ROM difference (`0f` portable active gameplay).
- **Direct US Venturi optimization:** 18 bounded `--rom us` strikes across Zone 5/6 (`105,050..128,808`) tied US `7310M` (`+0f`) on real castle-exit / Grand Star completion, while mapping the **100% RNG+GT invariant tail (`f=124,312..128,808`)** and a **45-frame zero-cost hub dust-dial bank** (`RR` + `TTC_H1`) ready to absorb true sub-`7310M` macro/tech breakthroughs 1:1 onto US `< 128,808f`.

---

## Repository Map & Guides

| Path | What's there |
|---|---|
| [`venturi/oss2/`](venturi/oss2/README.md) | Core `atlas_search` engine (package `oss2`): atlas format, facets, directives, flags |
| [`venturi/p2p/`](venturi/p2p/README.md) | `oss2-p2p` distributed search over iroh |
| [`venturi/objectives/`](venturi/objectives/) | SM64 domain knowledge: one file per objective/Directive type (coins, doors, grabs, bosses, moves, …) |
| [`venturi/core/`](venturi/core/) | The search↔domain contract: game snapshots, state reads/hashes, the `Objective` trait |
| [`venturi/search/`](venturi/search/) | Shared engine pieces: GA attempts, ETA learning, diagnostics, tuning |
| [`venturi/scattershot/`](venturi/scattershot/) | Archive & pellet store that Venturi builds its bucketed archive on |
| [`venturi/tools/venturi_cli.py`](venturi/tools/venturi_cli.py) | The one CLI (18 subcommands; `oss2_cli.py` alias): doctor, status, run, diagnose, verify, inspect, diff, audit-atlas, invariance, phases, handoff, export, plan-route |
| [`.agents/skills/oss2-cli/SKILL.md`](.agents/skills/oss2-cli/SKILL.md) | Universal operator skill for the CLI (flags, modes, verification guardrails, sandboxed worker layer) |
| [`AGENTS.md`](AGENTS.md) | Hard rules + the 5-step unattended loop (humans & agents) |
| [`venturi/docs/`](venturi/docs/) | [`HUMAN_TUTORIAL.md`](venturi/docs/HUMAN_TUTORIAL.md) · [`FRAMEWORK_OVERVIEW.md`](venturi/docs/FRAMEWORK_OVERVIEW.md) · [`P2P_MULTI_DEVICE_HANDOFF.md`](venturi/docs/P2P_MULTI_DEVICE_HANDOFF.md) |
| [`.agents/skills/`](.agents/skills/) | Task guides — start with [framework intuition](.agents/skills/oss2-framework-intuition/SKILL.md) |

<sub>Legacy code lives in tags: [`archive/pre-oss2-master`](https://github.com/Gumbo64/sm64-AI-binds/tree/archive/pre-oss2-master) (condensed obrrt2) and [`archive/pre-condense`](https://github.com/Gumbo64/sm64-AI-binds/tree/archive/pre-condense) (v1 RRT / scattershot).</sub>
