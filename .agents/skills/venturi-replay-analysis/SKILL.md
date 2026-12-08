---
name: venturi-replay-analysis
description: Verifies, inspects, diffs and audits SM64 .m64 replays (JP and US) with tools/venturi_cli.py and jp_core.py - Frame-0 verification, 0x400 header fixing, first-divergence search (also cross-ROM), object-slot tracing, RAM-diff bisection and #211 RNG/GT invariance audits, plus sm64-viewer links. Use whenever a movie must be checked before shipping, when two movies or ROMs disagree, or when someone asks "does this .m64 really work / where does it break?".
---

# Venturi Replay Analysis & Verification Runbook

Everything here runs from `sm64-AI-binds/venturi/`. The CLI self-selects the right Python venv, so plain `python3` works.

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py --help              # all commands
python3 tools/venturi_cli.py <command> --help    # recipes for one command
bash tools/venturi_cli_smoketest.sh              # 31 self-checks, ~40 s
```

**Frame convention (every tool here):** "frame F" means the state *after* the first F inputs. Frame 0 is power-on, and a movie with N inputs ends at frame N.
**Exit codes:** `0` pass, `1` check failed, `2` usage/input error (the message starts with `ERROR:` and includes a `FIX:` hint). Add `--json` to get a single JSON object back.

## 1. Golden rules (read before shipping anything)

1. **Verify from Frame 0, with zero RAM edits.** A movie counts only if `verify` replays it from power-on and reaches the goal. Savestate splices, poked RNG and patched RAM are not deliverables.
2. **Quote `first_hit`, not file length.** `verify --expect-stars N` reports the first frame the goal is met, plus the number of trailing frames after it. Padding at the end of the file is not part of the split time.
3. **The header decides the ROM.** The CLI picks JP or US from the header's CRC1 and country code. If a US movie has a JP header, it replays on the JP core and silently desyncs. Fix it with `fix-header --rom us|jp` and check the `HEADER` line.
4. **Invariance perturbations are test-only.** `invariance` writes RNG/GT into RAM to probe robustness. Never use that technique to *build* a movie.
5. **Never start, stop or restart servers** (`:5173` viewer, `:8091` files, `:8095` venturi API, `:18099` GPU). `viewer-url` only reads them.

## 2. Command cookbook

| Goal | Command |
|---|---|
| Does it work? | `python3 tools/venturi_cli.py verify run.m64 --expect-stars 81` |
| Full 120★ check | `... verify master.m64 --expect-grand-star --expect-stars 120` |
| See each star | `... verify run.m64 --events` (frame, level, mask delta per star) |
| Fix a header | `... fix-header run.m64 --rom jp` (in place; writes `run.m64.bak`) / `--out new.m64` / `--dry-run` |
| Headerless input dump | `... fix-header dump.bin --rom jp --raw` (prepends a 0x400 header; `verify` tells you when a file has no `M64` magic) |
| Run dir → `.m64` | `... export runs/<run> --list 20`, then `... export runs/<run> --stars 17 --out s17.m64` (or `--cell N`, `--level L`). Auto-verifies, and gives byte-identical inputs to `atlas_audit run --export-m64` |
| #211 audit | `... invariance run.m64 --at <course_entry_frame> --trials 20 --mode both --expect-stars 81` |
| Where do A and B split? | `... diff a.m64 b.m64` (first divergence per field: input/pos/vel/action/rng/gt/coins/stars) |
| Cross-ROM split | `... diff us.m64 jp.m64 --rom-a us --rom-b jp --from-a 1646 --from-b 1579 --max-frames 3000` |
| State at frames | `... inspect run.m64 --frames 1579,40172` or `--range 133074:133200 --every 10` |
| What's around Mario | `... inspect run.m64 --frames 135000 --objects --radius 1500` (or `--bhv 0x7f9420`) |
| Watch it | `... viewer-url run.m64 --start 133000 --title "V077"`, then open the printed URL |
| Atlas loop audit | `... audit-atlas engine/atlases/star120_jp.json ref.m64 --max-root-frames 0 --max-loop-pct 1.0` |

Ready-made JP references: `runs/jp120_m1_star33.m64` (33★), `runs/TTC_rng_free_rocket_JP.m64` (96★), `runs/pass2_compile/master_pass2_120star_jp.m64` (120★ + Grand Star). US reference: `/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64` (128,808 frames, Grand Star at frame 128,807).

## 3. The `.m64` header (0x400 bytes, v3)

| Offset | Field | Required value |
|---|---|---|
| `0x000` | magic | `M64\x1a` |
| `0x004` | version | `3`, so inputs start at `0x400` |
| `0x00C` | VI count | `2 × inputs` (convention) |
| `0x015` | controllers | `1` |
| `0x018` | input samples | number of inputs in the file |
| `0x01C` | start type | `2` (power-on; savestate movies are not supported) |
| `0x0E4` | ROM CRC1 (LE u32) | JP `0x4EAA3D0E`, US `0x635A2BFF` (canonical, as written by `venturi archive.rs`) |
| `0x0E8` | country (LE u16) | JP `0x004A` ('J'), US `0x0045` ('E') |

The byte-swapped CRC (`0x0E3DAA4E` JP, `0xFF2B5A63` US, as in the tasvideos 7310M file) is also accepted. `verify` reports it as `canonical=False`, which is harmless. Each input is 4 bytes: `>H` buttons, `b` stick X, `b` stick Y. Button bits: A `0x8000`, B `0x4000`, Z `0x2000`, Start `0x1000`, L `0x0020`, R `0x0010`, C-buttons `0x0008/4/2/1`.

## 4. Debugging a desync (decision tree)

1. Run `verify` on both the old (good) and new (bad) movie. Are the `HEADER` lines both the intended ROM? If not, run `fix-header`, then re-verify.
2. Run `diff good.m64 bad.m64`.
   - `input` differs first, and the state follows a few frames later: that is your edit point, so the change itself caused it.
   - The **state differs while inputs are identical**: the prefix differs (wrong anchor) or the ROMs differ. Check `--rom-a/--rom-b`.
   - Only `rng`/`gt` differ: the run is on a different RNG/timer phase. Objects that roll RNG (Goombas, Fly Guys, TTC RANDOM platforms, Pokeys) will drift later. Run `invariance` on the segment to see whether it cares.
3. Run `inspect --range F-30:F+5 --objects --radius 2000` around the divergence frame to see which object moved or spawned in a different slot.
4. **Object slots matter.** Spawns take the head of `gFreeObjectList`, so freeing or allocating one object earlier (a coin sparkle, a Bob-omb explosion, dust) shifts every later spawn's slot. Code that indexes `obj[N]` breaks while code that queries by behaviour keeps working. Always find objects by behaviour plus position, never by a hard-coded slot.
5. **RAM-diff bisection** (when positions match but something still differs): use `jp_core.dump_mutable(gen, game)` at frame F in both runs and compare chunks. Binary-search F between the last known-equal frame and the first unequal one, then map the differing address against `jp_core.JP` / `jp_core.US` (see `references/ram_map.md`) or the object pool (`gObjectPool + slot*0x260`).

## 5. #211 invariance audit (what and why)

A splice is robust if its outcome survives perturbing the state at the splice point. `invariance` replays to `--at`, then for each trial overwrites `gRandomSeed16` (mode `rng`), `gGlobalTimer` (mode `gt`) or both, replays the tail, and checks the criterion:

- `--expect-stars N` / `--expect-grand-star`: the goal must still be reached.
- Neither flag: the end stars, all course masks and the level must equal the unperturbed replay.

Read it like this: `20/20 BOTH` means the segment is RNG- and timer-free, so you can splice it anywhere. `x/20 RNG` with `20/20 GT` means it needs an exact RNG value, so dial the RNG first (see the stitching skill). Failures cluster on RNG-driven objects: Goomba wander, Fly Guys, TTC `RANDOM` speed (`gTTCSpeedSetting == 2`), Pokeys, Bob-omb fuses.

## 6. Python API (when the CLI is not enough)

```python
import sys; sys.path.insert(0, "tools/jp_port")
import jp_core as jc                                  # needs the venv python (venturi_cli re-execs for you)
from sm64_binds import SM64GameGenerator, GamePad
gen  = SM64GameGenerator(open("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm","rb").read())
game = gen.create_game();  st = jc.FastState(game, jc.JP)      # US: sm64-binds/WASM/sm64_headless.us.wasm + jc.US
hdr, pads = jc.load_m64("runs/jp120_m1_star33.m64")
for p in pads[:1579]: game.step_game(p)
print(st.level, st.area, hex(st.action), st.pos, st.stars, hex(st.rng), st.gt)
snap = jc.dump_mutable(gen, game); ...; jc.restore_mutable(gen, game, snap)   # cheap branch/rewind
jc.save_m64("out.m64", hdr, pads)        # NOTE: always writes the JP CRC/country -> run fix-header for US
```

Speed: about 30k frames/s per core, so a full 135k-frame verify takes about 5 s.

## 7. Viewer

`viewer-url` prints `http://localhost:5173/sm64-viewer/?m64=/oss/<path>&version=jp|us[&start=F][&title=T]`. The vite dev server proxies `/oss/*` to the `:8091` file server, whose root is `venturi/`. Files outside that tree are symlinked into `runs/_cli_viewer/`. The command checks that `:8091` actually serves the file and exits `1` if it doesn't. `start` fast-forwards to that frame. Run-cell replays from a live search are at `/venturi-api/api/venturi/replay.m64?...` (served by `engine/tools/venturi_viz_server.py` on `:8095`).

## 8. Common traps

| Symptom | Cause / fix |
|---|---|
| `verify` passes on your machine-built file, but another agent gets a different end state | They replayed a different file length: quote `first_hit`, and check `inputs` matches. |
| US movie goes straight to garbage | JP header on a US movie (or the reverse). Run `fix-header --rom us`. |
| Star count is right but a course mask is wrong | You collected the wrong star index. Check the `MASKS` line and `--events`. |
| `diff` says identical but the run fails later | The difference is past `--max-frames`, or it is in a field you excluded with `--fields`. |
| Object code hits the wrong enemy | Slot reuse (section 4). Query by behaviour plus position. |
| `invariance` passes but the splice fails in the master | The master's prefix differs in more than RNG/GT (save flags, `sSelectionFlags`, camera, held object). `diff` the master against your standalone run at the splice frame. |
| `jc.save_m64` output won't play as US | `save_m64` hard-codes the JP CRC. Run `fix-header --rom us`. |
