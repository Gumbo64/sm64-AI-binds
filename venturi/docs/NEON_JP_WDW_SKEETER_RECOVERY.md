# JP WDW Downtown Skeeter & Coin Recovery Analysis (`SL:S5 -8f` Prefix)

**Status:** **No new full-game WR landed** (incumbent remains `jp_v136_astra_cf4_120star_129176_268096vi.m64`: `first_hit@129,176`, `268,096 VIs`, `cf=4`, `0/67` avoidable saves).
**Deliverables produced:**
1. Frame-by-frame live JP WASM dissection of Skeeters `slot 75` & `slot 74` and the complete `45`-coin supply in WDW Area 2 (`L11A2`).
2. Direct local steering probes inside `L11A2` (`+1c` Gazebo drop, `+1c` `par=54` steer, `par=76` flight check, Skeeter 74 1f-early timing, swim RNG probe) plus proof of why local steering alone cannot collect all 5 missing coins within the `8f` budget **and** a critical downstream RNG gate (`RR:100c` + 5× `TTC_SPEED_RANDOM` visits).
3. Clean Frame-0 verified WDW downtown entry `--seed` `.m64` (`58/58` coins, `cf=4`, `0` avoidable saves, `-8f` / `-7 VIs` through `V083`) saved to `shared_notes/`, plus `--dry-run`-validated copy-paste `venturi_cli.py run` command (`star120_jp.json`, `--corridor off`, `--ts-frontier --ts-arrivals`).

---

## 1. Frame-by-Frame Dissection of Skeeters `slot 75` & `slot 74` and Full WDW Area 2 Coin Supply

On the verified `SL:S5 -8f` extension (`jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64` + `v136[110730:]`, `dgt = -8`), Mario **does kill both Skeeters** cleanly — the 5 missing coins are scattered yellow coins (`bhv=0x007f5380`), not unkilled Skeeters:

- **Skeeter `slot 75`** (`bhv=0x007fa300`, `(-1240, -1623, 1587)`): killed during backward BLJ slide (`fvel = -815.1`) at **`f=110,911 -> 110,912`** (`rng = 0xe86d`, `Δrng = +95`), spawning 3 coins (`slots 1, 10, 51`). Because `Δrng = 0` on every frame `110,865..110,911`, killing Skeeter 75 ±1–2f earlier/later uses the exact same `0xe86d`. All 3 coins sit on `y = -2559` and despawn uncollected at `f=111,361`.
- **Skeeter `slot 74`** (`bhv=0x007fa300`, `(-256, -1791, 2049)`): killed while dive-sliding past (`d = 217u`) at **`f=111,094 -> 111,095`** (`rng = 0xff61`, `Δrng = +95`), spawning 3 coins (`slots 15, 19, 148`). Mario collects `slot 19` at `f=111,304`; `slots 15` and `148` remain live through `f=111,627`.

### Complete `L11A2` Coin Inventory (`levels/wdw/areas/2/macro.inc.c`: `45` total, `58 + 45 = 103` max)

| Source | Total | `v136` | Trial (`-8f`) | Uncollected positions / closest approach on Trial |
|---|---:|---:|---:|---|
| 8 Red Coins (`bhv=0x007f8a90`) | 16 | 16 | 16 | — |
| Gazebo coin ring (`par=2`, `(-772,-2320,772)`) | 8 | 8 | 8 | — |
| Coin line `par=55` (`(100,-1791,-2100)`) | 5 | 5 | 5 | — |
| Coin line `par=54` (`(-770,-320,2820)`) | 5 | 4 | 4 | `(-770,-306,3140)` (skipped falling to Red #5 at `f111,048`) |
| Coin line `par=76` (`(1089,-1279,968)`) | 5 | 3 | 3 | `(1089,-1279,968)` & `(1089,-1279,648)` (stepped over at `496 u/f` on `f110,966..110,968`) |
| Skeeter `slot 75` | 3 | 3 | **0** | `s10`: `(-1024,-2559,856)` (`162u` @ `f111,289`); `s51`: `(-918,-2559,1231)` (`145u` @ `f111,300`); `s1`: `(-1514,-2559,1352)` (`556u` @ `f111,305`) |
| Skeeter `slot 74` | 3 | 3 | **1** | `s148`: `(-481,-1791,2522)` (`339u` @ `f111,368`, same rooftop); `s15`: `(119,-2559,2040)` (`1,074u` @ `f111,350`) |
| **Total in `L11A2` (`+58` entry)** | **45 (103)** | **42 (100)** | **37 (95)** | **8 uncollected coins; need +5** |

---

## 2. Direct Local Steering & Micro-Detour Probes (Live JP WASM)

All probes ran on `jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64` + `v136[110730:]` (`tools/jp_wdw_skeeter_recovery.py probe`):

1. **Gazebo drop (`f111,287..111,290`, clear `A+B` to drop onto `y = -2559`):**
   - **PASS (`+1c`, `93 -> 94c` by `f111,303`):** collects `p75 s51` (`(-918,-2559,1232)`) + `p74 s19` (`(-854,-2559,1380)`) + all 5 remaining ring coins.
   - `p75 s10` (`(-1024,-2559,856)`) sits `dx=-86, dy=-128, dz=+49` from Mario at `f111,289` (`+1c` extra potential).
2. **`par=54` 5th coin (`f111,036..111,050`, stick `(127, 64)`):**
   - **PASS (`+1c`, `73 -> 74c`):** collects `(-770,-306,3140)`, but lands Mario on the high rooftop (`y = -306`) instead of falling directly toward Red #5 (`y = -1194`), costing `>15f` to recover.
3. **`par=76` (`f110,959..110,967`):** `0` single-frame stick edits collect `>65c` while preserving the `496 u/f` BLJ flight to Red #3/#4 (`Δz = -332u/f` jumps over `z = 968`).
4. **Skeeter 74 1f-early kill (`rng = 0xa82d` at `f111,094` vs `0xff61` at `f111,095`):** drops coins from `95 -> 94` (`0/3` collected vs `1/3`).
5. **Swim RNG probe (`f110,759..110,895`):** water particles burn `9..36` RNG calls/frame, and `20` single-frame swim edits shifted RNG, but `0/20` preserved the water-BLJ setup (`dp < 50u` at `f110,911`); `trial0` sits `-2,014` RNG calls behind `0x6afe` at `f110,911`.
6. **All 6 verified 58-coin downtown seeds from `ASTRA_JP_129168_WR.md`** (`0x7a0c, 0x1292, 0x1237, 0x466c, 0xb34f, 0xe57a`): all stall at `94–95c`; `0x1237` is already optimal among them (`95c`).

**Geometry conclusion:** Even combining the 4 closest uncollected coins (`s51`, `s10`, `s148`, `par=54`) reaches only `99/100` coins and already exceeds the `8f` budget (`s1` at `556u` adds `~25f`, `s15` at `1,074u` adds `~45f`).

---

## 3. Critical Downstream RNG Gate (`V086 RR:100c` + 5× `TTC_SPEED_RANDOM`)

Live JP WASM censuses from `v136` post-WDW (`L6.2@f111,748`, `dgt = -8`) revealed a hard second gate that any WDW downtown re-steer must account for:

| Segment | `v136` frames | Base RNG | Random seeds (`dgt=-8`) | Base RNG across `dgt ∈ [-8..-1]` | Notes |
|---|---:|---|---:|---:|---|
| `WDW:S6 + Toad` | `111,748..113,320` | `0x4be9` | `16/16` (100%) | — | 100% RNG-invariant (`1,572f` buffer!) |
| `WDW:S6 + Toad + RR:100c` | `111,748..115,401` | `0x4be9` | **`0/512` (0.00%)** | `8/8` (`100%` on `0x8424`) | `65.04%` fail `f113,654` (`bhvFlyGuy[slot 42]`); `17.38%` `f113,669` |
| `TTC:100c` (`ttc_speed=2`) | `120,698..122,146` | `0xca2d` | `0/64` (0.00%) | `8/8` (`100%`) | `TTC_SPEED_RANDOM` (`ttc_speed = 2`) |
| `TTC:S3..S6` (`ttc_speed=2`) | `122,457..124,681` | `0x8730..0x17d5` | `0/64` each | `8/8` each | All 4 visits run `TTC_SPEED_RANDOM` |
| `WMotR + BitS + B3` | `124,681..129,176` | `0x2ce6` | `16/16` (100%) | — | 100% RNG-invariant |

**Implication for `atlas_search`:** A re-routed WDW downtown segment that finishes `WDW:100c + WDW:S5` in `<= +6f` solves `V084` (`stars=102`), **but** will still fail `RR:100c` (`bhvFlyGuy[slot 42]`) and `TTC_SPEED_RANDOM` unless its `L6.2` exit RNG matches `0x4be9` (e.g., via `&rng=0x4be9` or dialing `0x8424` across the 100%-invariant `1,572f` `WDW:S6 + Toad` bridge), or downstream `RR:100c`/`TTC` are also re-stitched.

---

## 4. Clean Frame-0 Verified WDW Downtown Entry `--seed` & Copy-Paste `atlas_search` Command

Saved to `shared_notes/`:
- **Seed:** `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/jp_neon_sl5_m8_wdw_downtown_entry_100star_58c_110722_cf4_SEED.m64`
- **SHA-256:** `d744b8b3944b184a8ac5ef79b4fd074c4500c6cc21ae2128fc95561ba964dad0` (`110,722` inputs, canonical `0x400` header, zero RAM edits)
- **Frame-0 verification (`venturi_cli.py verify --rom jp --expect-stars 100`):** `PASS`, `first_hit@109,527` (`-8f` vs `v136`), ends `L11A2` with `stars=100`, `coins=58`, `rng=0x1237`, `gt=110,723`, `cf=4` preserved continuously from the splice onward.
- **Save scan (`vi_save_skip.py scan`):** `0` avoidable saves (`3` structural saves only; `-7 VIs` vs `v136` through `V083`).

### Copy-Paste 5-Minute `atlas_search` Command (`--dry-run` verified)

Run from `venturi/`:

```bash
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 5 \
  --rom jp --threads 16 \
  --seed /workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/jp_neon_sl5_m8_wdw_downtown_entry_100star_58c_110722_cf4_SEED.m64 \
  --out runs/neon_jp_wdw_downtown_100c_s5 \
  --trial-from 110722 \
  --trial-goal "stars:102@6.2+WDW:5+WDW:7" \
  --expect-stars 102 -- \
  --guide-m64 /workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/jp_v136_astra_cf4_120star_129176_268096vi.m64 \
  --guide-from 110730 --guide-to 111748 \
  --corridor off --speed-explore 0.5 --ts-frontier --ts-arrivals --max-save-mb 256
```

*(To also enforce a drop-in exit RNG for `RR:100c` + `TTC`, append `&rng=0x4be9` to `--trial-goal`, or follow an open `stars:102@6.2+WDW:5+WDW:7` hit with `midlevel-0f` / `WDW:S6 + Toad` RNG dialing to `0x8424` at `RR:100c` load.)*

---

## 5. Verification & Reproduction

```bash
cd /tmp/squad_wt/wt-neon-jp-skeeter/venturi
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
PYTHONPATH=tools "$P" -m pytest -q tools/test_jp_wdw_skeeter_recovery.py tools/test_jp_wdw_downtown.py tools/test_jp_wdw_banks.py
```

All **17 tests pass** (`17 passed in 8.27s`).
