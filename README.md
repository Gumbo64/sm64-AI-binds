# Venturi

**A declarative Go-Explore TAS search and optimization engine for Super Mario 64 120★ *(formerly Objective Scattershot / OSS2)*. Every result is a Frame-0 verified `.m64` replay with zero RAM edits.**

| | |
|---|---|
| 🏆 **[Watch US 120★ WR `-21f` / `-66 VIs` (`128,787f`, `267,189 VIs`, `2026-12-10`)](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189.m64&start=41500&land=41500&version=us)** | Direct downloads (no webapp required): [**US `.m64` (Mupen64-rr)**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189.m64) · [**US `.m64` (Mupen64Plus `+1f`)**](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189-mupen64plus.m64) — `V98 WMotR -21f` + `-24 VIs` camera lag cuts (`-66 VIs` / `-1.10s` real-time vs `7310M`). |
| 📊 **[Live 120★ Star Delta & Dual Viewer](https://gumbo64.github.io/sm64-viewer/?compare=us_vi,us_7310m&metric=frames)** | Universal side-by-side viewer for **any 2** published runs (US/JP × Input Frames/VI Estimate + `7310M`): per-star frame deltas, per-visit VI estimate deltas, and VI-paced dual playback. |
| 🗺️ **[Live Interactive Atlas & Gates Explorer](https://gumbo64.github.io/sm64-viewer/?venturi=1&panel=gates)** | `star120_jp` / `star120_us` atlases + time-colored 120★ trajectory + US/JP RNG & GT Gate Inspector. Zero install. |
| ▶️ **[Live Replay Viewer](https://gumbo64.github.io/sm64-viewer/)** | Browse and play verified Venturi `.m64` replays on the real game in your browser (you supply the ROM). |

---

<!-- BENCHMARK_TABLE:START -->
## 120★ Benchmark (`2026-12-10 00:45 UTC`)

**Reference ([TASVideos 7310M](https://tasvideos.org/7310M), US 2025):** **`128,808f`** (120★ `f127,519`, Grand Star `f128,807`) · **`267,255 VIs`** (`74:14.25` estimated via deterministic `libmupen64plus` CPU-lag model; RDP fill-rate not modelled)

| ROM | Input Frames (vs. US `7310M`) | VI Estimate (vs. US `7310M`) |
|---|---|---|
| **US** | **[`128,787f` (`-21f`)](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189.m64&start=124582&land=124582&version=us)** | **[`267,189 VIs` (`-66 VIs` / `-1.10s`)](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189.m64&start=41500&land=41500&version=us)** |
| **JP** | **[`129,249f` (`+441f`)](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/jp120-live-2026-12-10-129249-vi268946.m64&start=124582&land=124582&version=jp)** | **[`268,946 VIs` (`+1,691 VIs`, `-45 VIs` vs. prior JP)](https://gumbo64.github.io/sm64-viewer/?m64=replays/obrrt2/jp120-live-2026-12-10-129249-vi268946.m64&start=41750&land=41750&version=jp)** |

### Direct `.m64` Downloads (no webapp required)
- **US 120★ WR (`128,787f` / `267,189 VIs` est., `cf=0x4`):** [Mupen64-rr (`.m64`)](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189.m64) (`sha256: 7b47e442...`) · [Mupen64Plus `+1f` (`.m64`)](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/us-120star-wr-2026-12-10-128787-vi267189-mupen64plus.m64) (`sha256: ad7d0084...`)
- **JP 120★ Live Master (`129,249f` / `268,946 VIs` est., `cf=0x4`):** [Mupen64-rr (`.m64`)](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/jp120-live-2026-12-10-129249-vi268946.m64) (`sha256: a2310091...`) · [Mupen64Plus `+1f` (`.m64`)](https://gumbo64.github.io/sm64-viewer/replays/obrrt2/jp120-live-2026-12-10-129249-vi268946-mupen64plus.m64) (`sha256: 96d6df8a...`)
<!-- BENCHMARK_TABLE:END -->

### Verification & Changes
- **Methodology & attribution:** All Venturi results are **Frame-0 verified from power-on with zero RAM edits** (`venturi_cli.py verify --expect-stars 120 --expect-grand-star`) in both `sm64-binds` WASM and headless real N64 `libmupen64plus` (blank EEPROM, `RandomizeInterrupt=False` for 0-VI deterministic repeatability). [TASVideos 7310M](https://tasvideos.org/7310M) (Alexpalix1, atmpas, Bretaigne, Crackhex, Krithalith, PlushSM64, FramePerfection, Superdavo0001, et al.) is used as a reference replay (`--guide-m64`); our US and JP runs actively reuse and cross-ROM port inputs from `7310M` plus credited 2026 ILs alongside Venturi's own search, RNG/phase grafting, and camera lag-reduction passes. Third-party `.m64` replays are `.gitignore`d and referenced rather than committed.
- **US changes vs. `7310M` (`-21f`, `-66 VIs` / `-1.10s` real-time):**
  - **`V98 WMotR` (`-21f`, `-42 VIs`, `f=124,582..125,787`):** Integrates the July 2026 Wing Mario over the Rainbow route (`1,089f` in-level vs `7310M`'s `1,110f`; credits: sm64expert, DyllonStej, Alexpalix1, Crackhex, MKDasher). Star #119 at `f=125,671`, 120th star (`BitS`) at `f=127,498`, Grand Star `first_hit` at `f=128,786` (`pos=[0,307,0]`, `rng=0xe553`, `SaveFlags=0x1f00018f`).
  - **Camera-only CPU-VI lag cuts (`-24 VIs` deterministic, `0f` input change, `cf=0x4` preserved):** Bit-exact stick-inverted camera taps (`convert_camera_mode.py` + `lag_postprocess.py`) that cull off-screen object/matrix CPU work without altering Mario's trajectory, RNG, or GT: `V029 DDD +C_UP @f41,554` (`-3 VIs`) & `+C_UP @f41,691` (`-8 VIs`), `V031 DDD +R @f45,243` (`-7 VIs`), `V033 DDD +C_DOWN @f48,329` (`-5 VIs`), and `V036 HMC +R @f54,353` (`-1 VI`).
  - **Prior `-4f` Input-Frame discovery (`V89 RR:S1`, `128,804f`, archived in viewer timeline):** Skips `7310M`'s 4f pause-menu camera toggle (`cf: 0x0 -> 0x4`); kept separate from the Console/VI-Safe `cf=0x4` track since `cf=0x4` is preserved here and `128,787f` beats `128,804f` by `17f`.
- **JP changes (`129,249f`, `268,946 VIs` — `-45 VIs` vs. prior JP `129,249f` `268,991 VIs`):**
  - **Camera-only CPU-VI lag cuts (`-45 VIs` deterministic, `cf=0x4` preserved):** `V018 BoB +C_RIGHT @f23,111` (`-10 VIs`), `V029 DDD +C_UP @f41,789` / `+R @f41,844` / `+C_UP @f41,882` (`-22 VIs`), `V030 DDD +R @f44,246` (`-10 VIs`), and `V033 DDD +C_UP @f48,565` (`-3 VIs`).
  - **Unmerged JP Pre-`SL` Frame Bank (`-94f` Frame-0 verified in `shared_notes/`, pending `mod 64` `SL:100c` closure):** `CCM -30f` (`15★`), `BBH:S1` Pair-A Double-Boo Dialog Merge `-25f` (`27★ @ f31,190`), and `THI -> SL:100c` `-32f` (`93★ @ f104,008`).
- **Dual-emulator verification & `.m64` formats:** Verified from Frame 0 in both `sm64-binds` WASM and headless real N64 `libmupen64plus` (blank EEPROM, `RandomizeInterrupt=False`). Note that `vi-score` uses HLE RSP + null GFX (measuring main-CPU lag only; hardware RDP fill-rate lag requires console/LLE verification). Because Mupen64Plus polls the controller 1 extra neutral frame on boot compared to Mupen64-rr / TASVideos, both canonical Mupen64-rr and `+1f` Mupen64Plus `.m64` downloads are provided above.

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
