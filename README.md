# Venturi

**A declarative Go-Explore TAS search and optimization engine for Super Mario 64 120★ *(formerly Objective Scattershot / OSS2)*. Every result is a Frame-0 verified `.m64` replay with zero RAM edits.**

| | |
|---|---|
| 🏆 **[Watch US 120★ WR `-21f` (`128,787f`, `2026-12-09`)](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/us-120star-wr-2026-12-09-128787.m64&start=124582&land=124582&version=us)** | Direct downloads (no webapp required): [**Download `.m64` (Mupen64-rr)**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-09-128787.m64) · [**Download `.m64` (Mupen64Plus `+1f`)**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-09-128787-mupen64plus.m64) — `V98 WMotR -21f`, Frame-0 & real N64 `libmupen64plus` verified. |
| 📊 **[Live 120★ Star Delta & Dual Viewer](https://gumbo64.github.io/sm64-viewer/?delta=1&left=us_wr&right=us_7310m&star=WMotR:0x01)** | Frame-aligned side-by-side comparison of **any 2** of New US WR (`128,787f`), Old US `7310M` (`128,808f`), and JP Master (`129,249f`) — defaults to the `-21f` save at `V98 WMotR`. |
| 🗺️ **[Live Interactive Atlas & Gates Explorer](https://gumbo64.github.io/sm64-viewer/?venturi=1&panel=gates)** | `star120_jp` / `star120_us` atlases + time-colored 120★ trajectory + US/JP RNG & GT Gate Inspector. Zero install. |
| ▶️ **[Live Replay Viewer](https://gumbo64.github.io/sm64-viewer/)** | Browse and play verified Venturi `.m64` replays on the real game in your browser (you supply the ROM). |

---

## 120★ Benchmark vs. US 120★ WR Reference ([TASVideos 7310M](https://tasvideos.org/7310M))

All Venturi results are **Frame-0 verified from power-on with zero RAM edits** (`venturi_cli.py verify --expect-stars 120 --expect-grand-star`). **Attribution & methodology:** [TASVideos 7310M](https://tasvideos.org/7310M) is used as a **reference replay** (`--guide-m64`); our US backport and JP 120★ runs **actively reuse and cross-ROM port inputs from `7310M`** (plus extracted 2026 community ILs where credited below), combined with Venturi’s own search, RNG/phase re-grafting, and autonomous optimisations. Third-party `.m64` replays (including `7310M`) are `.gitignore`d and referenced directly rather than committed.

| Run (click to watch) | ROM | Timestamp (UTC) | Total Frames | 120th Star | Grand Star (`first_hit`) | Delta vs. US `7310M` | Verification & Download |
|---|---|---|---:|---:|---:|---:|---|
| **[US 120★ WR Reference (TASVideos 7310M)](https://tasvideos.org/7310M)** | US | `2025` ref | **128,808f** | `127,519` | `128,807` | `0f` (reference) | Human-crafted WR reference by Alexpalix1, atmpas, Bretaigne, Crackhex, Krithalith, PlushSM64, FramePerfection, Superdavo0001, et al. ([full credits](https://tasvideos.org/7310M)) |
| **[Venturi US 120★ WR](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/us-120star-wr-2026-12-09-128787.m64&start=124582&land=124582&version=us)** *(actively improving)* | US | `2026-12-09 09:27` | **128,787f** | `127,498` | `128,786` | **`-21f`** | ✅ Frame-0 `sm64-binds` & real N64 `libmupen64plus` (zero RAM edits) · [**Download `.m64` (Mupen64-rr)**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-09-128787.m64) · [**Download `.m64` (Mupen64Plus `+1f`)**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-09-128787-mupen64plus.m64) |
| **[Venturi JP 120★ Live Master](https://gumbo64.github.io/sm64-viewer/?delta=1)** *(results not final)* | JP | `2026-12-09 09:27` | **129,249f** | `127,946` | `129,249` | **`+441f`** | ✅ Frame-0 verified (`15/15` courses `0x7f`, `CASTLE=0x1f`, `FLAGS=0x1f00018f`) · [**Download `.m64`**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/jp120-live-129249.m64) |

### Changes Since US `7310M` (`2026-12-09 09:27 UTC`, `-21f` Published)
- **`V98 WMotR` (`-21f`, `f=124,582..125,787`, banked into `128,787f` US & `129,249f` JP):** Integrates the July 2026 Wing Mario over the Rainbow route (`1,089f` in-level vs `7310M`'s `1,110f` = **`-21f` exact**, extracted programmatically from the `wmotr_1091.mp4` HUD; credits: sm64expert, DyllonStej, Alexpalix1, Crackhex, MKDasher). Star #119 is collected at `f=125,671` and exits to Castle Upstairs (`L6A2`) at `f=125,787` (`-21f`), freewheeling cleanly through RNG/GT-invariant `V99 BitS` (`120★` at `f=127,498`) and `Bowser 3` (Grand Star `first_hit` at `f=128,786`, SHA-256 `7b0ad0bf7b30d82e061c561319730fa0e7773e5062e3d8b9be63a93a6b3dc5de`).
- **Prior `-4f` Venturi discovery (`V89 RR:S1`, `128,804f`, archived in timeline):** Venturi also discovered skipping `7310M`'s 4-frame pause-menu camera toggle at `f=117,230` (`cameraSelectionFlags: 0x0 -> 0x4`), keeping `cf=0x0` through `BitS`/`B3`. Because `WMotR -21f` presses `R` at `dt=606` expecting `cf=0x4`, stacking both (`-25f` → `128,783f`) requires exact `cf=0x0` re-alignment across that single cloud turn (`-21f` clean `cf=0x4` beats our earlier `-17f` `cf=0x0` partial merge by `4f`).
- **Dual-emulator verification & `.m64` formats:** Verified from cold boot (Frame 0, zero RAM edits) in both `sm64-binds` WASM (`venturi_cli.py verify --rom us --expect-stars 120 --expect-grand-star`) and headless **real N64 `libmupen64plus`** (`baserom.us.z64` MD5 `20B854B239203BAF6C961B850A4A51A2`, blank EEPROM), matching bit-exact on `L34A1`, `action=0x00001909`, `pos=[0.000, 307.000, 0.000]`, `15/15` main courses `0x7f`, `castle_stars=5`, `total_save_bits=120`, `gGlobalTimer=128788`, `gRandomSeed16=0xe553`, and `SaveFlags=0x1f00018f`. Because Mupen64Plus polls the controller 1 extra time on boot compared to Mupen64-rr / TASVideos (`7310M`), both `.m64` downloads are provided: canonical Mupen64-rr (`128,787` samples, SHA-256 `7b0ad0bf...`) and `+1`-neutral-frame Mupen64Plus (`128,788` samples, SHA-256 `680ba206...`).

### JP 120★ Breakdown vs. US `7310M` (`+441f` total)
- **Version Δ (`+112f` net `VERSION_JP` tax):** JP saves frames on Peach intro (`-67f`), bare `JRB:S5` star (`-111f`, no exclamation box), and shorter Eyerok/Wiggler/King Bob-omb/Toad/MIPS dialogs, but pays longer JP dialogs/cutscenes on `CotMC` (`+82f`), `CCM` Snowman (`+33f`), 100-coin dances, and `!BUGFIX_DIALOG_TIME_STOP` (which eliminates US's airborne Boo-dialog merge window).
- **Act-Selector Padding (`+36f`):** Remaining neutral frames on act selectors used to preserve downstream `gGlobalTimer` / `gRandomSeed16` phase alignment.
- **Optimised Gameplay Δ (`+303f`):** Concentrated primarily in `THI:100c+S3` (`+142f`) and `BBH:S1` (`+100f`), with **`74` stars tied** and **`10` stars already faster than US `7310M`** (including `WMotR` `-21f`, `TotWC` `-6f`, and `WF:S1` `-3f`).
- **Sub-`7310M` Tech Discovered Autonomously by Venturi:** Venturi discovered **1-Frame Wall-Cancel Big Boo Instant Death** (`OBJ_MOVE_HIT_WALL` triggers `boo_stop()` on frame 1 instead of a 32-frame death slide — `-24f` faster than US `7310M` on Big Boo!), generalized via wall-raycast across all three Big Boo fights.

---

## How Venturi Works (Atlas = Run Config · Top-Down Lenses · Bottom-Up Directives)

```
 Atlas JSON (run config) ──▶ Lenses (top-down map) + Directives (bottom-up macros) ──▶ Adaptive Loop ──▶ Frame-0 .m64
```

| Pillar | Direction | What it does |
|---|---|---|
| **Atlas (Run Config)** | **Declares the run** | A single JSON run config describing *which* **Lenses** and *which* **Directives** (with stage filters, `stage_bonus`, weights, and rules) are active in each phase of a 120★ run. Validated atlases ship in [`venturi/engine/atlases/`](venturi/engine/atlases/). |
| **Lenses & Bucketing** | **Top-down** (state map) | Lenses partition and collapse the game's state space modularly from the top down into discrete `BucketKey` cells (quantized `(x,y,z)`, action phase, coins, `PhaseLens`, `RngLens`, `Busy` cutscene separation, …). The archive keeps one strong state per cell, with Pareto tiers so a fast-but-damaged state never evicts a healthy one. |
| **Directives & ETA** | **Bottom-up** (macros) | Directives are reusable, short-horizon SM64 **controller macros** (wall-kick, BLJ, grab, coin tour, door skip, boss wall-cancel, RNG toggle, …) run by a bandit + GA from any cell. Each generates real N64 inputs and returns `Eta::Done`, `Frames(f)`, or `Lost` so dead branches die immediately. |
| **Unified Adaptive Loop** | **Meets in the middle** | Top-down Lenses remember *where* search has reached and pick frontier cells; bottom-up Directives push *out* from those cells with real physics inputs — combining **cold exploration** (`--seed`), **cross-ROM guide grafting** (`--guide-m64`), and **in-place corridor speedup** (`--load-m64`) in one loop. |

---

## Turnkey CLI (`tools/venturi_cli.py`) & 5-Minute Quickstart

> [!NOTE]
> Bring your own ROMs: JP 1.0 as `baserom.jp.z64` (main target) and/or US as `baserom.us.z64`. ROMs are **never** committed. The decomp bindings come from the `sm64-binds` crate.

All searching, verification, diagnosis, GPU gate-solving, cloud archiving, and replay analysis goes through one guarded CLI — [`venturi/tools/venturi_cli.py`](venturi/tools/venturi_cli.py) (20 subcommands). It auto-rebuilds stale binaries, auto-links the RTX GPU sidecar, validates atlases, detects cross-ROM `--guide-rom`, enforces disk & runtime budgets, blocks regressions against `--load-m64`, flags `lens_bloat` & `cf_flip`, writes reproducible `cmd.txt` + `search.pid`, and Frame-0 verifies exports automatically.

```sh
cd venturi
python3 tools/venturi_cli.py doctor --fix          # preflight health check + rebuild stale binaries
python3 tools/venturi_cli.py status --visit V019   # incumbent .m64s, live PIDs, visit frame ranges

# Cold discovery / segment search (--seed)
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 4 --seed prefix.m64 --out runs/my-test \
  --trial-from <prefix_len> --trial-goal stars:<N>@6.1 --expect-stars <N> \
  -- --guide-m64 ref.m64 --guide-from <A> --guide-to <B> --max-save-mb 256

# In-place surgical speedup of an already-working visit (--load-m64)
python3 tools/venturi_cli.py run engine/atlases/<atlas>.json 10 \
  --rom jp --threads 2 --load-m64 master.m64 --out runs/my-opt \
  --speed-from <F1> --trial-from <F1> --trial-goal stars:<N>+<COURSE>:<BIT> \
  -- --speed-to <F2> --corridor 800 --max-save-mb 256

# Post-mortem, Frame-0 verification, object inspection, cross-ROM diff & atlas audit
python3 tools/venturi_cli.py diagnose runs/my-opt
python3 tools/venturi_cli.py verify out.m64 --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py inspect out.m64 --frames F1,F2 --objects --radius 5000
python3 tools/venturi_cli.py diff jp.m64 us.m64 --rom jp
python3 tools/venturi_cli.py audit-atlas engine/atlases/<atlas>.json ref.m64
python3 tools/venturi_cli.py invariance out.m64 --at <F> --trials 20 --mode both
```

No env-var sprawl: every parameter is a native CLI flag (`run` strips inherited `OSS_*`/`OBRRT_*`). Add `--dry-run` to preview the exact command.

📘 **Full CLI Operator Skill (all 20 subcommands, flag placement, search modes & sandboxed workers):** [`.agents/skills/venturi-cli/SKILL.md`](.agents/skills/venturi-cli/SKILL.md)  
📋 **Hard guardrails (never call `atlas_search` directly, ≤15 min bounded tests, always Frame-0 `verify`):** [`AGENTS.md`](AGENTS.md)

---

## Credits & References

- **SM64 120★ WR Reference ([TASVideos 7310M](https://tasvideos.org/7310M)):** Alexpalix1 (PaLiX), atmpas, Bretaigne, lasplatte, circumark994, Crackhex, CeeSZee, DyllonStejGaming, elbertito, EpicRandomGamingChannel, AruaErueru (Eru), FeijoadaMolhada, fifdspence, FramePerfection, frkieran, Krithalith, manama314, mickeysony9193, PlushSM64, roblox8192-, sm64expert39, snark122, Superdavo0001, tesserakttesserakt, 魚肉金剛体, tjk113, and whym1010.
- **Scattershot:** Krithalith (original SM64 Go-Explore / Scattershot algorithm).
- **SM64 Engine & Tooling:** [SM64 Decompilation](https://github.com/n64decomp/sm64), branpk’s [Wafel](https://github.com/branpk/wafel), and the `sm64-binds` crate.

---

## Repository Map & Guides

| Path | What's there |
|---|---|
| [`venturi/engine/`](venturi/engine/README.md) | Core `atlas_search` engine (package `venturi`): atlas format, lenses, directives, flags |
| [`venturi/objectives/`](venturi/objectives/) | SM64 domain knowledge: one file per objective/Directive type (coins, doors, grabs, bosses, moves, …) |
| [`venturi/core/`](venturi/core/) | The search↔domain contract: game snapshots, state reads/hashes, the `Objective` trait |
| [`venturi/search/`](venturi/search/) | Shared engine pieces: GA attempts, ETA learning, diagnostics, tuning |
| [`venturi/scattershot/`](venturi/scattershot/) | Archive & pellet store that Venturi builds its bucketed archive on |
| [`venturi/tools/venturi_cli.py`](venturi/tools/venturi_cli.py) | The one CLI (20 subcommands): doctor, status, run, diagnose, verify, inspect, diff, audit-atlas, invariance, phases, handoff, export, plan-route, gpu, archive |
| [`.agents/skills/venturi-cli/SKILL.md`](.agents/skills/venturi-cli/SKILL.md) | Universal operator skill for the CLI (flags, modes, verification guardrails, sandboxed worker layer) |
| [`AGENTS.md`](AGENTS.md) | Hard rules + the 5-step unattended loop (humans & agents) |
| [`venturi/docs/`](venturi/docs/) | [`HUMAN_TUTORIAL.md`](venturi/docs/HUMAN_TUTORIAL.md) · [`FRAMEWORK_OVERVIEW.md`](venturi/docs/FRAMEWORK_OVERVIEW.md) · [`P2P_MULTI_DEVICE_HANDOFF.md`](venturi/docs/P2P_MULTI_DEVICE_HANDOFF.md) |
| [`venturi/p2p/`](venturi/p2p/README.md) | Optional `venturi-p2p` distributed search over iroh |

---

## Optional: Distributed Multi-Device Search (`venturi-p2p` over Iroh)

Every peer runs its own search, shares replays that found something new, and re-verifies everyone else's replays locally — no peer is trusted.

```sh
curl -fsSL https://github.com/Gumbo64/sm64-AI-binds/releases/latest/download/join.sh | bash -s -- <ticket>
docker run --rm -v ./baserom.jp.z64:/rom.z64:ro venturi-p2p --rom /rom.z64 --join <ticket> --builtin-atlas star120_jp
```

No ticket = host (prints one). ROM-less relay: `--seed-only`. Details: [`venturi/p2p/README.md`](venturi/p2p/README.md).
