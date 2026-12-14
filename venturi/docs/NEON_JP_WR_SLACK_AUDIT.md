# JP 120-Star Post-SL & Full-Game Slack Audit + `-7f` TTC `K=0x5774` & Zero-Stitch `V097 S5` Seeds

Branch `neon/jp-120star-wr-slack-breaker` (from `master` `d83bc2d`), 2026-12-14. JP ROM, `cf & 4 == 4`, zero RAM edits in all exported `.m64` files, zero Rust edits.

## Live Incumbent & DAG Status

- **Live JP 120-star Frames/VI Incumbent:** `runs/ds_swarm/shared_notes/jp_v136_astra_cf4_120star_129176_268096vi.m64` (`first_hit@129,176`, `129,177f`, `268,096 VIs`, `cf & 4 == 4`, SHA-256 `51816a603664...`).
- **US Reference:** `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`first_hit@128,777`, `128,778f`, `267,170 VIs`).
- **JP Replay DAG (`runs/gpu_gates/dag_jp.sqlite`):** 2,263 nodes / 1,567 edges (bootstrapped on an older `129,270f` master; 0 stored seed censuses). No unharvested `< 129,176` JP path exists in the DAG.

## 1. Full-Game Recoverable JP Slack Ledger (`jp_v136` vs `us_v135`)

Excluding verified JP ROM/geometry floors (`V036 CotMC +80f`, `V002..V006 CCM ~76f`, `V084 WDW:100c +11f`, `V086 RR:100c +25f`, `V089 RR:S4 +23f`, `V093 TTC:100c +16f`, `V099 BitS+B3 +20f`, `V019 BoB:100c 41f` Koopa wait, `V012 WF 17f` tower ledge), the top recoverable JP visit slacks are:

| Priority | Visit | Course | Raw Delta vs US | Verified Floor | Recoverable Slack | `SL:100c` `mod 64` Gate? | Notes |
|---:|---|---|---:|---:|---:|---|---|
| 1 | **V093** | TTC:100c+S6 | +21f | +16f (+11f dance + 5f orange `"8"`) | **+5f** (+4f on disk!) | **No (post-SL)** | `v61b_m4` (`-4f`) naturally unlocks **`V094 K=0x5774` at `0f` hub cost -> `-7f` already banked at `+126 ACT_IDLE`!** |
| 2 | **V094..V097** | TTC S4/S1/S2/S5 | +0f (tied US) | 0f | **-3f..-4f/star (`T=122`)** | **No (post-SL)** | Exact `+378f` offset from `us_v135`, identical `K` RNGs; `V097 S5` has **zero downstream stitching**. |
| 3 | **V071** | THI:100c | +64f cliff | 0f | **-64f (`0 mod 64`)** | Self-aligned (`-64f`) | Needs `atlas_search` Koopa cliff (`t_flag <= 298`, see `NEON_JP_M64F_WR_CLOSER.md`). |
| 4 | **V023** | BBH:S1 | +65f | 0f | **+65f** | Yes (`mod 64`) | Needs `atlas_search` or `0 mod 64` bundle with other pre-SL wins (disk-only max pre-SL is `42f` w/o CCM, `56f` w/ CCM). |
| 5 | **V048** | LLL:100c | +29f | 0f | **+29f** | Yes (`mod 64`) | Pre-SL `mod 64` bundle candidate. |
| 6 | **V012** | WF:S1 | +23f | 0f | **+23f** | Yes (`mod 64`) | Pre-SL `mod 64` bundle candidate. |
| 7 | **V044** | HMC:100c | +22f | 0f | **+22f** | Yes (`mod 64`) | Class-C `gt-1` absorber. |
| 8 | **V019** | BoB:100c | +22f | 0f | **+22f** | Yes (`mod 64`) | Pre-SL `mod 64` bundle candidate. |
| 9 | **V080** | SL:S5 | -8f alt | 0f | **-8f** | **No (post-SL)** | Stops at 95/100c in WDW downtown (`NEON_JP_WDW_SKEETER_RECOVERY.md`); needs `atlas_search` + `RR:100c 0x4be9` dial. |
| 10 | **V099** | B3 final | +1f | +1f (newly verified!) | **0f** | No | Verified live: Bowser triggers final dialog `1f` later (`128,874` vs US `128,483`) at identical Mario state `(-226.0, 307.0, -110.0), fv=-88.0`. |

## 2. Key Verified Post-SL Findings (Live JP WASM)

1. **Exact Downstream Invariance Proven Live on JP (`V094..V099` and `V098..V099`):**
   - `V094..V099` (`jp_v136[122413:]`) is **`100%` `dgt`-invariant across `dgt in {0, -1, -2, -3, -4, -5, -6, -7, -8}`** whenever `V094_load` enters with `rng == 0x953f`, passing verbatim with `cf == 4` to Grand Star `@ 129,176 + dgt`.
   - `V098 WMOTR + V099 BitS+B3` (`jp_v136[124681:]`) is **`100%` RNG × `dgt` invariant** (`16/16` spread RNG seeds pass at every `dgt in {0, -1, -2, -3, -4}`, exact `rel = 4,495`, `cf == 4`). Any `-1f..-3f` save on `V097 TTC:S5` carries **1:1 directly to a new JP 120-star Frames WR (`<= 129,175`) with zero downstream stitching**.
   - `V094` verbatim census (`421` seeds in `di in [-120..+300]` around `0x953f` at `dgt = -3`): only **`1/421` (`0x953f`)** passes `V094` verbatim.

2. **Exact `V093 TTC:100c` `mod 4` Parity Lock & `fv >= 16.0` Dust-Flip Diagnosis:**
   - All four faster JP `V093` slot-91 donors on disk (`cf & 4 == 4`, zero RAM edits) splice cleanly onto `jp_v136` but miss `0x953f` by non-zero `mod 4` residues at `V094_load`:
     - `v61b_m4` (`-4f`, `l6 = 122,142`): `rng = 0x6926`, `di = +41 (mod 4 = 1)`
     - `g74a_m3` (`-3f`, `l6 = 122,143`): `rng = 0x29e1`, `di = +3 (mod 4 = 3)`
     - `m2f` (`-2f`, `l6 = 122,144`): `rng = 0xe373`, `di = +18 (mod 4 = 2)`
     - `v37_m1` (`-1f`, `l6 = 122,145`): `rng = 0x3e62`, `di = +6 (mod 4 = 2)`
   - Verified experimentally that every controllable Mario action in `L6A2` (walkdust, skid, dive, GP, jump, wall-bonk `0x10208b6`) burns an exact **`0 mod 4`** multiple of RNG calls; `midlevel_0f.py mine` on `v61b_m4` `L6A2` found 7 exact `0f`-cost `±4` sites (including `f=122,310: +4`).
   - Exhaustive pre-`S113` / `c100` audits (`>25,000` `midlevel_0f` trials + `22,100` pre-`S113` action sweeps across all 5 sources + `fv >= 16.0` `ACT_HOLD_FREEFALL_LAND` dust-flip discovery): we successfully reproduced US's `+4` landing-dust flip on JP (`r121896: 0x495c -> 0xb0fc` when `fv >= 16.2` on `f=121,895..121,896`), **and** proved via diagnostic pokes that `+4/+8/+12` at `f=121,896` causes `TTC_SPEED_RANDOM` to tilt the treadmill westward during the 124f star dance (dumping Mario off at `x = 490..499, y = -5211` on all 4 donors), while `dp = +4` at `f=121,898` (`g74a_m3 -> di = -20, mod 4 == 0`) requires Mario to already be airborne on `121,898`.

3. **MAJOR BREAKTHROUGH — JP `v61b_m4 (-4f)` + 1-Frame `0f`-Cost `L6A2` Walkdust (`+4`) Hits Exact `V094 K = 0x5774` (`T = 122`, `0+5`) -> `-7f` ALREADY BANKED AT `+126 ACT_IDLE`!**
   - Because `0x5774` sits at `di = +45` from `0x953f` and `v61b_m4 (-4f)` lands at `0x6926` (`di = +41`), **`v61b_m4` is literally `+4` (one single `0f`-cost walkdust frame at `f=122,310`: `(0, -68, -11)`) away from `K = 0x5774`**!
   - On US, reaching `K = 0x5774` required a `+2f` `30f` `L6A2` walk (leaving only `-1f` net). On JP, **`v61b_m4 (-4f)` + `0f` hub (`f=122,310`) + `S4 IL` approach (`(42,0)@+63`, `(13,5)@+99`, corner `+95`, `T = 122`) + `PedroLaunch` lands at `+126 ACT_IDLE (0x0C400201, fv = 597.97, pos = (1049.0, -4411.0, -1247.7), cf = 4)` at `f = 122,579` — FULL `-7f` AHEAD OF `jp_v136`'s `ACT_IDLE` (`f = 122,586`), with up to `-8f` (`129,168`) on completion!**
   - `IL-S4`'s 157f ascent matches frames `+1..+8` bit-for-bit on `f=122,579` before diverging at `rel = +9` (`(-1520.9, -2933.2, 1185.3)` rotating TTC cube angle under `0x5774`). Thus `atlas_search` starts directly at `f = 122,579` (`ACT_IDLE`, `fv = 597.97`) and searches only the 158f upper ascent to `stars:115+TTC:4` (zero `TtcFastDraw`, zero `PedroLaunch`).
   - Also verified that `jp_v136` matches `us_v135` at an exact constant `+378f` offset across `V094..V097`, enabling direct Frame-0 verified JP ports of **`V097 S5 K = 0x2c35`** (`+2f` hub, `ds = +1`, corner `+93`, **`-1f` net JP WR `129,175`**, zero downstream stitching, `85%` RNG-invariant `IL-S5` ascent) and **`V097 S5 K = 0xc792`** (`0f` hub, corner `+93`, **`-3f` net JP WR `129,173`**, zero downstream stitching).

## 3. Frame-0 Verification of All Exported JP Seeds (`runs/ds_swarm/shared_notes/`)

All four exported seeds passed `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars N` (`RESULT PASS`, `canonical=True`, `ZERO RAM edits`, `cf & 4 == 4`):

| File | Visit | Stars | `first_hit` | End State (Live JP WASM) | Net WR Target |
|---|---|---:|---:|---|---|
| `jp_v136_cf4_v093_v61b_m4_v094_5774_m7f_t122_idle_122579.m64` | V093+V094 | 114 | `122,029` | `L14A1 IDLE 0x0c400201 fv=597.97 cf=4 rng=0xc16c` (**`-7f` vs `jp_v136`!**) | **`129,168`..`129,169`** |
| `jp_v136_cf4_v093_v61b_m4_v094_5774_m7f_t122_corner_122553.m64` | V093+V094 | 114 | `122,029` | `L14A1 LONG_JUMP 0x03000888 (505.0,-4407.0,-720.9) cf=4 rng=0x3a7a` | **`129,168`..`129,169`** |
| `jp_v136_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124402.m64` | V097 S5 | 117 | `123,937` | `L14A1 IDLE 0x0c400201 cf=4 rng=0x7361` (`K=0x2c35, ds=+1, corner +93`) (+ guide `...124463.m64`) | **`129,175` (0 stitching!)** |
| `jp_v136_cf4_ttc_s5_c792_0fhub_seed_124400.m64` | V097 S5 | 117 | `123,937` | `L14A1 IDLE 0x0c400201 cf=4 rng=0x39d4` (`K=0xc792, 0f hub, corner +93`) (+ guide `...124461.m64`) | **`129,173` (0 stitching!)** |

## 4. Dry-Run Verified `atlas_search` Launch Commands (`engine/atlases/star120_jp.json`)

All four commands passed `venturi_cli.py run ... --dry-run --no-gpu --no-rebuild` in `venturi/`. Omit `--dry-run --no-gpu --no-rebuild` (after `doctor --fix`) for a 10-minute bounded run:

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
N=runs/ds_swarm/shared_notes

# 1. PRIORITY #1 — V093(v61b -4f) + V094 K=0x5774 directly from +126 ACT_IDLE (f=122,579, -7f ALREADY BANKED!)
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed "$N/jp_v136_cf4_v093_v61b_m4_v094_5774_m7f_t122_idle_122579.m64" \
  --out runs/jp_v094_5774_m7f_idle122579_10m \
  --trial-from 122579 --trial-goal stars:115+TTC:4 --expect-stars 115 -- \
  --guide-m64 "$N/jp_v136_astra_cf4_120star_129176_268096vi.m64" \
  --guide-from 122586 --guide-to 122744 --corridor off --speed-explore 0.5 --max-save-mb 256

# 2. PRIORITY #2 — V097 S5 K=0x2c35 (+2f hub, ds=+1, corner +93 -> NET -1f WR 129,175, ZERO downstream stitching!)
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed "$N/jp_v136_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124402.m64" \
  --out runs/jp_ttc_s5_2c35_m1fnet_ds1_10m \
  --trial-from 124402 --trial-goal stars:118+TTC:5 --expect-stars 118 -- \
  --guide-m64 "$N/jp_v136_cf4_ttc_s5_2c35_m1fnet_ds1_il_GUIDE_ONLY_not_a_result_124463.m64" \
  --guide-from 124402 --guide-to 124458 --max-save-mb 256

# 3. V097 S5 K=0xc792 (0f hub, corner +93 -> NET -3f WR 129,173, ZERO downstream stitching!)
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed "$N/jp_v136_cf4_ttc_s5_c792_0fhub_seed_124400.m64" \
  --out runs/jp_ttc_s5_c792_0fhub_10m \
  --trial-from 124400 --trial-goal stars:118+TTC:5 --expect-stars 118 -- \
  --guide-m64 "$N/jp_v136_cf4_ttc_s5_c792_il_GUIDE_ONLY_not_a_result_124461.m64" \
  --guide-from 124400 --guide-to 124456 --max-save-mb 256

# 4. V093(v61b -4f) + V094 K=0x5774 from +100 corner pin (f=122,553, alternate PedroLaunch angle/camera yaw)
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed "$N/jp_v136_cf4_v093_v61b_m4_v094_5774_m7f_t122_corner_122553.m64" \
  --out runs/jp_v094_5774_m7f_corner122553_10m \
  --trial-from 122553 --trial-goal stars:115+TTC:4 --expect-stars 115 -- \
  --guide-m64 "$N/jp_v136_astra_cf4_120star_129176_268096vi.m64" \
  --guide-from 122562 --guide-to 122744 --corridor off --speed-explore 0.5 --max-save-mb 256
```

## Tooling & Unit Tests

- Script: `venturi/tools/jp_wr_slack_audit.py`
- Unit tests: `venturi/tools/test_jp_wr_slack_audit.py`
  ```bash
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python -m unittest discover -s venturi/tools -p "test_jp_wr_slack_audit.py" -v
  ```
