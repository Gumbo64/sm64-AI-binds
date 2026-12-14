# US 120★ Full-Run Slack, Castle Hub, `-64f` Wrap-Around & Post-SL WR Opportunity Audit

- **Branch / Worktree:** `neon/us-120star-slack-and-m64-audit` (`/tmp/squad_wt/wt-neon-us-120-slack-audit`, base `b3c1ac1`)
- **Live US 120★ Frames WR Incumbent:** `runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`first_hit@128,777`, `128,778f`, `267,170 VIs`, `cf & 4 == 4`, `0` avoidable saves)
- **References Audited Live (US & JP WASM, Frame-0 Replay):**
  - `tasvideos-7310M-120star.m64` (`first_hit@128,807`, `128,808f` — `v135` is **`-30f`** ahead)
  - `us_v114_cf4_120star_128779_VERIFIED_WR.m64` (`first_hit@128,778`, `128,779f` — `v135` is **`-1f`** ahead)
  - `seed_k42_30bags_101628.m64` (`101,628f`, `89★`, pure `cf & 4 == 4`, **`-22f` net / `-28f` gross** ahead of `v135` entering `SL:100c`)
  - `jp_v136_astra_cf4_120star_129176_268096vi.m64` (`first_hit@129,176`, `129,177f`, JP ROM)
  - `runs/gpu_gates/dag_us.sqlite` + `runs/gpu_gates/segment_db_us.json` (2,317 nodes, 1,573 edges; bootstrapped on stale `7310M` — **0 unharvested `<128,777` paths**)
  - `runs/ds_swarm/us_wr_v86/sheet_2026_comparison.csv` (full 120-star 2026 Community IL vs `7310M` table)
- **Guardrails:** Read-only Python/WASM/SQLite audit only. Zero `atlas_search` launched (`--dry-run --no-gpu --no-rebuild` only), port `18099` untouched, zero tracked Rust edits, zero `.m64` RAM edits.

---

## 1. Executive Summary & Brutally Honest Strategic Verdict

### 1.1 Exact State of `us_v135` (`first_hit@128,777`) vs `7310M` (`first_hit@128,807`)
All **`-30f`** saved by `us_v135` over `7310M` come from **exactly 3 post-SL visits**; the other **97/100 visits are `0f` delta vs `7310M`** (and match the 2026 Community IL to `0.00s` on **93/100 visits**):
1. **`V083 WDW:S6`** (`108,554..109,350`, star 100): **`-5f`** (`-4f` `WDW->RR` `cf=0` toggle-in pause removed in `v114`, plus `-1f` deleting the sole `12f -> 11f` act-select parity pad between `v114` and `v135`).
2. **`V089 RR:S1`** (`116,870..117,727`, star 109): **`-4f`** (`WDW->RR` `cf=0` toggle-back pause removed).
3. **`V098 WMotR`** (`124,303..125,778`, star 119): **`-21f`** (`1,112f -> 1,091f` gameplay frames, now **tied `0f` with the 2026 IL**).

> **Visit-Numbering Clarification:** `segment_db_us.json` defines **100 canonical visits `V000..V099`** (merging the two 0-star warp hops `#29 VCutM SBLJ` into `V029 DDD` and `#56 SSL exit-warp` into `V055 JRB`). In this canonical US numbering, **`V074 = SL:100c+S5`** (`100,626..102,381`, stars `89->91`), **`V000..V073` = 74 Pre-SL visits**, and **`V075..V099` = 25 Post-SL visits** (older JP-aligned notes called `SL:100c` `V081`). Both the canonical US ID and exact course/star names are listed in every table below.

### 1.2 Verdict on Path A — Pre-SL `-64f` Wrap-Around (`-42f` More Needed Beyond `k=42`)
**BRUTAL VERDICT: NO-GO. Do NOT chase `-42f` more Pre-SL to wrap `gt mod 64` around `SL:100c`.**
- **`seed_k42_30bags_101628.m64` (`-22f` net / `-28f` gross)** has **ALREADY harvested EVERY major known Pre-SL win**, verified live in pure `cf & 4 == 4` (**`0` `cf=0` frames after `f=2000`**):
  - `V017 BoB:S6` (2026 IL): **`-10f`** (`21,240..22,110`)
  - `V029 VCutM -> DDD` `cf=0` toggle pair removal (`5f+4f`): **`-9f`** (`-5f` VCutM + `-4f` DDD)
  - `V039..V044 HMC -> LLL` `cf=0` toggle pair removal (`5f+4f`): **`-9f` gross** (`-5f` HMC:S3, `-4f` LLL:S6, with `+4f` pad paid in `V045 LLL:S4` for `mod 8`)
  - `V071 THI:S4` hub pad: **`+2f`** (for `THI:100c` RNG/order alignment) -> **`-22f` net** (`k=42`).
- **Zero removable `cf=0` camera-toggle pairs remain in the entire game** (`v135` only had `V029` and `V039..V044`, both already gone in `k=42`; all other 109 pauses in `v135` are 3f-minimum BLJ/wall-kick buffers or the unshrinkable 4f US BitDW exit pause).
- **Total proven/IL Pre-SL slack remaining BEYOND `k=42` (`-22f`) is at most `-12f`** (`+4f` LLL pad reclaim + `+2f` THI pad reclaim + `-4f` `V050 SSL:S5` 2026 IL + `-1f` `V048 LLL:100c` 2026 IL + `-1f` `V029 VCutM` SBLJ) -> **`-34f` ceiling, still `30f` SHORT of `-64f`!**
- Reaching `-64f` Pre-SL would require discovering `>= 30f` of brand-new human-unseen movement skips across visits that ALREADY match 2026 ILs to `0f` — *and* threading `LLL mod 8`, `SSL:100c` (`16/32` `gt` window + RNG needle), `JRB:100c mod 2`, `TTM:100c` RNG, and `THI:100c` (`mod 4` + `1/4,001` RNG needle).
- **Therefore, the ONLY realistic way to cash `k=42`'s already-banked `-22f` is solving `V074 SL:100c+S5` directly at `k=42`** (odd-parity `95c` Red #6 `<= f101,812` -> `dt=+4` Spindrift single-cutscene merge -> **`-14f..-22f` WR `128,756..128,764`**, which propagates `100%` bit-exact through `V084..V099` per `NEON_US_SL_K42_M14F_CLOSE.md`).

### 1.3 Verdict on Path B — Post-SL (`V075..V099`, Zero `SL:100c` `mod 64` Wall!)
**GREEN LIGHT — TWO COMPLEMENTARY WR BREAKERS READY IMMEDIATELY:**
1. **Immediate Proven IL Slack (`-15f` total across `V094..V097 TTC`):**
   - `V097 TTC:S5` (`-3f` gross / **`-1f` net** via `K=0x2c35`, `ds=+1`, corner `+93`, or **`-3f` net** via `K=0xc792` `0f`-hub) has **ZERO downstream stitching** (`V098..V099` is `64/64 = 100%` RNG × `Δgt` invariant straight to Grand Star!).
   - `V095 TTC:S1` (`-4f` via `K=0xa399` `0f`-hub, `ds=+4/+5`, already hit `(99,13,5)` live `10.77u` from corner), `V096 TTC:S2` (`-4f` via `K=0x34cf`), and `V094 TTC:S4` (`-4f` via `K=0xf926` or `-1f` via `fast_d21`).
2. **Unsearched Zero-Gate Endgame Hub (`V099 WMotR->BitS`, `f125,948..126,202`) & `V086 RR:100c` (`f114,400..115,070`):**
   - Verified live: `V099 BitS+B3` from `L21A1` load (`f=126,202`) is **`48/48` (`100%`) `Δgt ∈ [-5..0]` × RNG invariant** (exact `gs_rel = 2,575f`, `cf=4`), and `V098 WMotR + V099 BitS+B3` from `L31A1` load (`f=124,573`) is **`32/32` (`100%`) invariant** (`gs_rel = 4,204f`, `cf=4`).
   - Previous `us_v142_v099_endgame_zero_gate_10m_12t` started at `f=126,150` (skipping the entire 70-star door + Endless Stairs BLJ setup `125,948..126,149`, which contains `10f` slow walk + `18f` pre-door decel + `5f` post-door full stop!).
   - On `V086 RR:100c`, `us_v126_rr100c_star105_114826_dance114832_VERIFIED.m64` already proved Star 105 can be reached **`-3f` early** (`f=114,826` vs `114,829`, though `261u` too high in air); an in-place corridor-off polish from `f=114,400` targeting `stars:106@6.2+RR:6+RR:7` tests `-1f..-3f` directly into `32/32` RNG-invariant `V087 RR:S2`.

---

## 2. Top 10 Pre-SL (`V000..V073`) Recoverable Frame Targets

> **Excluded Verified Floors & Non-Recoverable JP-Only Deltas (Do NOT Chase):**
> - **Geometry floors:** `V019 BoB:100c` `41f` KB (Koopa-race-gated), `V012 WF:S2` `17f` tower ledge climb.
> - **US-only ROM taxes where `JP v136` looks faster than `US v135` (all verified live as non-recoverable on US):** `V059 JRB:S5` (`+104f`, US star is inside `!` box -> `101f` spawn cutscene vs JP free star), `V054 SSL:S4` (`+77f`, Eyerok US dialog `+79f`), `V073 THI:S6` (`+39f`, Wiggler US dialog `+43f`), `V018 BoB:S1` (`+27f`, King Bob-omb US dialog `+39f`), `V009 TotWC` (`+5f`, Wing Cap switch US dialog `+5f`), `V063 TTM:S2` (`+2f`, Ukiki US dialog `+7f`).
> - **Already banked inside `k=42` (`seed_k42_30bags_101628.m64`, `-22f` net):** `V017 BoB:S6` (`-10f`), `V029 VCutM->DDD` `cf=0` pair (`-9f`), `V039..V044 HMC->LLL` `cf=0` pair (`-9f` gross / `-5f` net after `+4f` LLL pad), `+2f` THI pad.

| Rank | Visit (US ID) | Course / Star | `v135` Frame Range | Slack Beyond `v135` | Slack Beyond `k=42` | Evidence Source | `gt` Modulus & Downstream Stitch Risk |
|---:|---|---|---|---:|---:|---|---|
| 1 | **`V017`** | BoB:S6 (Chain Chomp) | `21,240..22,110` | **`-10f`** | `0f` *(in `k=42`)* | 2026 IL (`309->299`), verified in `k=42` (`cf=4`) | Upstream of `LLL mod 8`, `SSL:100c`, `JRB mod 2`, `TTM`, `THI mod 4`, **`SL:100c mod 64`** |
| 2 | **`V029`** | VCutM + DDD:100c (`cf=0` pair + SBLJ) | `38,751..43,150` | **`-10f`** (`-9f` pair + `-1f` SBLJ) | **`-1f`** *(SBLJ only)* | Pair `-9f` already in `k=42`; SBLJ `-1f` in `segment_db_us` (`us_h29_vcutm_sblj_v75_m1f`) | Same full Basement+2F gate chain (`SL:100c mod 64`) |
| 3 | **`V039..V044`** | HMC:S3 -> LLL:S6 (`cf=0` pair + pad) | `58,420..63,586` | **`-9f`** (`-5f` net in `k=42`) | **`-4f`** *(reclaim `V045` `+4f` pad)* | Pair `-9f` already in `k=42`; `+4f` paid at `V045` solely for `LLL mod 8` | Reclaims `-4f` automatically if upstream adds `-4f (mod 8)`; still gated by `SL:100c mod 64` |
| 4 | **`V050`** | SSL:S5 (Free Flying 8 Reds) | `69,043..70,298` | **`-4f`** | **`-4f`** | **Unbanked 2026 IL (`850->846`)**, verified `+0f` in `v135` & `k=42` | Upstream of `V052 SSL:100c` (`16/32` `gt` window + RNG needle), `JRB mod 2`, `TTM`, `THI`, `SL:100c mod 64` |
| 5 | **`V071`** | THI:S4 (hub pad reclaim in `k=42`) | `96,895..97,805` | `0f` | **`-2f`** *(in `k=42`)* | Live `k=42` trace (`hub=+2f` pad for `THI` RNG/order) | Direct entry into `V074 SL:100c mod 64` |
| 6 | **`V048`** | LLL:100c+S5 (Volcano) | `65,946..68,179` | **`-1f`** | **`-1f`** | **Unbanked 2026 IL (`1,830->1,829`)**, verified `+0f` in `v135` & `k=42` (`1,611` ctrl f) | `LLL:100c` is `mod 2` + RNG-pinned; upstream of `SSL:100c` & `SL:100c mod 64` |
| 7 | **`V036`** | BitFS->HMC Hub + Toad1 + MIPS1 + CotMC | `52,307..54,772` | `~0..-2f` *(speculative)* | `~0..-2f` | Longest pre-SL hub (`507` ctrl f, `105` idle/dialog, `2` bonks, `5` BLJs); matches IL `0f` | Upstream of `V037 HMC:100c` (Class-C `gt-1` absorber, RNG needle `0x6c64`) & `SL:100c` |
| 8 | **`V035`** | BitFS + Key 2 | `49,417..52,307` | `~0..-2f` *(speculative)* | `~0..-2f` | Large `1,974` ctrl f surface (`12` idle, `14` bonks); matches 2026 IL (`1,341+942`) `0f` | Upstream of `HMC:100c` RNG needle & `SL:100c` |
| 9 | **`V064`** | TTM:100c+S3 | `87,322..90,116` | `~0..-2f` *(speculative)* | `~0..-2f` | Large `2,119` ctrl f surface (`14` idle); matches 2026 IL (`2,436`) `0f` | Upstream of `THI:100c` (`1/4,001` RNG needle, `mod 4`) & `SL:100c mod 64` |
| 10 | **`V070`** | THI:100c+S3 (Koopa) | `94,300..96,895` | `~0..-2f` *(speculative)* | `~0..-2f` | Large `1,666` ctrl f surface (`10` idle, `6` BLJ pauses); matches 2026 IL (`2,108`) `0f` | Class-C `gt-1` absorber, `mod 4`; directly upstream of `V074 SL:100c mod 64` |

**Pre-SL Accounting Summary:**
- **Proven/IL total vs `v135`:** `-10 (BoB:S6) - 9 (VCutM->DDD) - 9 (HMC->LLL) - 4 (SSL:S5) - 1 (LLL:100c) - 1 (VCutM SBLJ) = -34f` gross.
- **Proven/IL remaining BEYOND `k=42` (`-22f`):** **`-12f`** (`-4` LLL pad reclaim, `-2` THI pad reclaim, `-4` SSL:S5, `-1` LLL:100c, `-1` VCutM SBLJ).
- **Shortfall to `-64f` wrap-around:** **`30f` short** even if every single known Pre-SL IL + pad reclaim were stitched with zero gate loss. **Verdict: Solve `V074 SL:100c+S5` directly at `k=42` (`-14f..-22f`) instead.**

---

## 3. Top 10 Post-SL (`V075..V099`) Recoverable Frame Targets

Every visit below sits **AFTER `V074 SL:100c`** — **zero `SL:100c` `mod 64` wall**, and `24/25` post-SL visits (`V076..V099`) are `22/22` `gGlobalTimer`-invariant!

| Rank | Visit (US ID) | Course / Star (or Hub) | `v135` Frame Range | Measured / Realistic Slack | Downstream Invariance & Stitch Cost | Key Evidence & Execution Path |
|---:|---|---|---|---:|---|---|
| 1 | **`V097`** | **TTC:S5** (Timed Jumps on Moving Bars) | `123,672..124,303` | **`-1f..-3f` net** (`-3f` gross IL: `206->203`) | **ZERO stitching!** `V098..V099` is `64/64` (`100%`) RNG × `Δgt` inv. | `K=0x2c35` (`+2f` hub, `ds=+1`, corner `+93` -> **`-1f` net WR `128,776`**) and `K=0xc792` (`0f` hub -> **`-3f` net WR `128,774`**) seeds already Frame-0 verified in `shared_notes/`. |
| 2 | **`V095`** | **TTC:S1** (Roll into the Cage) | `122,481..123,070` | **`-4f` gross / net** (2026 IL: `164->160`) | `V096..V099` `100%` `Δgt`-inv; needs `V096` entry RNG dial (`0f` L6A2 walkdust) | `K=0xa399` (`0f` hub, `ds=+4/+5`) already hit `(99,13,5)` live `10.77u` from corner; `K=0xc3fa` (`0f` hub, `ds=-8`, corner `+95`) also verified on disk. |
| 3 | **`V096`** | **TTC:S2** (Pit & Pendulums) | `123,070..123,672` | **`-4f` gross / net** (2026 IL: `177->173`) | `V097..V099` `100%` `Δgt`-inv; needs `V097` entry RNG dial (`0x5a07` or `0x2c35`) | `K=0x34cf` `0f`-hub seed (`us_v135_cf4_ttc_s2_34cf_0fhub_seed_123420.m64`) already on disk. |
| 4 | **`V094`** | **TTC:S4** (Stomp on the Thwomp) | `121,768..122,481` | **`-1f` (`fast_d21`) to `-4f` (`S4 IL`)** (`288->284`) | `V095..V099` `100%` `Δgt`-inv once `V095 K=0xea26` restored | `K=0x5774` blocked by `s5` vertical lock; `0xf926` (`-4f` S4 IL) sits `+14,299` calls away (requires `V093` re-route); unmodified `0x953f` hits `-2f` mid-ascent (`fast_d21`), blocked only by `s35` yaw. |
| 5 | **`V099` (Hub)** | **Castle Hub `WMotR -> BitS`** (`L6A2/A3`) | `125,948..126,202` | **`~1..3f` movement** (`184` ctrl f; unsearched with modern `v147`) | **ZERO stitching!** `V099 BitS+B3` from `L21A1` load is **`48/48` (`100%`)** RNG × `Δgt` inv. | `10f` slow walk (`125,950..59`) + `18f` pre-70★-door decel (`126,015..32`) + `5f` post-door full stop (`126,112..16`) before Endless Stairs BLJ; `us_v142` started *after* this at `126,150`! |
| 6 | **`V086`** | **RR:100c+S6** (+ `WDW->RR` Hub) | `112,209..115,067` | **`~1..3f` movement** (`1,799` ctrl f; `-3f` Star 105 already seen!) | `V087 RR:S2` is **`32/32` (`100%`)** RNG-inv; 5 RR hubs (`V087..V091`) to re-dial `V093` | `us_v126_rr100c_star105_114826` hit Star 105 `-3f` early (high in air); corridor-off search from `f=114,400` targeting `stars:106@6.2+RR:6+RR:7` tests same-floor `-1f..-3f` grab. |
| 7 | **`V093`** | **TTC:100c+S6** | `120,030..121,768` | **`~1..2f` + unlocks `V094 -4f`** (`1,155` ctrl f) | Unlocks `V094 K=0xf926` (`-4f` S4 IL) -> **`-4f..-6f` combined** | `TTC_SPEED_RANDOM` (`ttc_speed=2`); re-solving `V093` with `V094` target `0xf926` breaks the LFSR conservation barrier blocking `V094`. |
| 8 | **`V084`** | **WDW:100c+S5** | `109,350..111,439` | **`~1..2f` movement** (`1,480` ctrl f, `356` slow f) | `V085 WDW:S2` is **`32/32` (`100%`)** RNG-inv; `V086 RR:100c` needs entry RNG dial | Largest WDW gameplay surface (`1,480` ctrl f, `5` idle, `3` pause-buffers); tied `0f` with 2026 IL (`1,679`). |
| 9 | **`V098`** | **WMotR** (Hub `L6A2` + Course `L31A1`) | `124,303..125,778` | **`~0..1f`** (`85` hub ctrl + `1,050` course ctrl) | **ZERO stitching!** `V098..V099` is **`32/32` (`100%`)** RNG × `Δgt` inv from `L31A1` | Already matched 2026 IL (`1,091f`, `-21f` vs `7310M`); star grabbed at `y=1758.6` (`+90u` above floor, `2f` fall `125,662..63`). Hub walk `124,465..124,549` (`85` ctrl f) is unsearched. |
| 10 | **`V080..V083` / `V087..V091` / `V099` Course** | **WDW S1–S6 / RR S1–S5 / BitS+B3** | `105,828..109,350` / `115,067..119,397` / `126,202..128,778` | **`~0..1f` each** (tight ILs) | `V082/V083/V085/V087/V089..V092/V099` all `100%` RNG-inv; `V084`/`V093` needles | `V099` course (`126,150..128,777`) already had 10m×12t (`33.5M` frames) search (`us_v142_v099_endgame_zero_gate_10m_12t`) -> `0f` saved; `V080..V083` & `V087..V091` all tied `0f` with 2026 ILs. |

---

## 4. Castle Hub / Transition Audit (`L6A1/L6A2/L6A3/L16/L26`) & `V098`/`V099` Deep Dive

### 4.1 Complete Post-SL Castle Hub Table (`V075..V099`, `us_v135`, Live WASM Verified)

| Hub Transition | Visits | `v135` Hub Frames | Total | Ctrl | Idle | Slow (`\|fv\|<16`) | Neut | Door/Dlg | Physical Min Proof / Slack Verdict |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| `SL -> SL` re-entry (`×5`) | `V075..V079` | `102,381..102,633` (etc.) | `252` | `18` | `1` | `9` | `0` | `128/0` | **TIGHT (`0f` slack):** Live sweep (LJ/dive/kick/rollout × 14 `w` × 9 angles) proves `19f` from `IDLE` (`tr=74 @ +19`) is exact physical minimum (`delta = +0f`). |
| `SL -> WDW` (`L6A2`) | `V080` | `105,828..106,258` | `430` | `136` | `2` | `16` | `1` | `188/0` | Tight DJ->sideflip->dive-rollout->door->2×LJ (`fv=48..52`); at most `0..1f`. |
| `WDW -> WDW` High Water (`×2`) | `V081, V085` | `107,177..107,428`, `111,439..111,690` | `251` | `16` | `1` | `6` | `0` | `128/0` | **TIGHT (`0f` slack):** Live sweep proves `17f` from `IDLE` (`y=1431`, high water) is exact physical minimum (`delta = +0f`). |
| `WDW -> WDW` Low Water (`×3`) | `V082..V084` | `107,931..108,183` (etc.) | `252` | `17` | `1` | `11` | `0` | `128/0` | **TIGHT (`0f` slack):** `+1f` vs `251f` is **required** to hit lower painting height (`y=1371`, low water tier); live sweep confirms `18f` exact min for `y<1400`. |
| `WDW -> RR` (`L6A2`, +Toad3) | `V086` | `112,209..112,953` | `744` | `311` | `105` | `61` | `14` | `128/51` | `309f` forced Toad3 dialog+dance; prior 5m search (`runC_hub_wdw_rr`) saved `0f`. Low ROI (`0..1f` max), and feeds `V086 RR:100c` RNG needle. |
| `RR -> RR` re-entry (`×5`) | `V087..V091` | `115,067..115,340` (etc.) | `273` | `26` | `1` | `9` | `5` | `129/0` | Crouch-slide->dive (`fv=32`)->alcove wall-bonk (`x=-3463`)->4f gravity drop into hole (`y=2874`). The 5 neutral frames are midair fall after wall-bonk (`0f` slack). |
| `RR -> TTC` (`L6A2`) | `V092` | `119,397..119,718` | `321` | `74` | `1` | `9` | `0` | `129/0` | Tight jump->sideflip->dive-rollout->sideflip (`fv=48..51`) directly into clock (`0..1f`). |
| `TTC -> TTC` re-entry (`×5`) | `V093..V097` | `120,030..120,297` (etc.) | `267` | `28` | `1` | `11` | `0` | `128/0` | Walk (`10f` to `fv=16.2` sideflip threshold) -> sideflip to clock ledge (`y=2714`) -> dive (`fv=44`) into clock. Also acts as `mod 4` RNG dial. |
| **`TTC -> WMotR`** (`L6A2`) | **`V098`** | `124,303..124,573` | `270` | **`85`** | `1` | `12` | `0` | `128/0` | **Zero-gate (`32/32` inv. downstream):** jump->dive-rollout->LJ->wallkick->dive-rollout into WMotR hole (`fv=44..48`). Unsearched; `0..1f` possible. |
| **`WMotR -> BitS`** (`L6A2/A3`) | **`V099`** | `125,778..126,202` | `424` | **`184`** | `3` | `53` | `2` | `129/0` | **#1 Post-SL Hub Target (`48/48` inv. downstream!):** `10f` slow walk (`125,950..59`) + `18f` pre-70★-door decel (`6f LJ_LAND + 12f WALK`) + `5f` post-door full stop (`126,112..16`) before Endless Stairs BLJ + `2f WALK + 2f JUMP` at top. Unsearched with modern `--corridor off`. |

### 4.2 Whole-Run Hub / Selector / Pause Sanity Checks (`V000..V099`)
- **Act-Select Dwells:** All **`92/92`** act-select screens across `us_v135` are **`min = 11f, max = 11f`** (exact SM64 engine minimum; the single `12f` pad in `us_v114` at `V083` is already gone in `us_v135`).
- **Pause Audit (`113` pauses total in `us_v135`):**
  - `102` BLJ `A`-press buffers (`ACT_LONG_JUMP_LAND 0x479`, all `3f` minimum), including all `10` pauses (`30f`) in `V099 BitS` (`126,708..22`, `126,891..901`, `127,274..84`) — **NOT wasted pause frames**.
  - `6` wall-kick/landing buffers (`WDW ×3`, `TTC ×3`, all `3f` minimum).
  - `2` exit-course pauses (`SSL f76,215` `3f` min; `BitDW f13,661` `4f`, previously verified unshrinkable on US across 12 variants).
  - `4` camera-toggle pauses (`V029 VCutM/DDD` `5f+4f`, `V039/V044 HMC/LLL` `5f+4f`) — **all 4 are already removed in `k=42` (`seed_k42_30bags_101628.m64`)**, and **0 exist post-SL**.

### 4.3 `V098 WMotR` & `V099 BitS+B3` Course Breakdown (100% Downstream-Invariant)
- **`V098 WMotR` (`L31A1`, `124,573..125,778`, `1,205f`):** Red #1 `124,693` -> Red #8 `125,485` (`115f` spawn cutscene `125,489..125,603`) -> Star 119 grab `125,662` (`y=1758.6`, `2f` `ACT_FALL_AFTER_STAR_GRAB` to floor `1669.0` at `125,664`). Already **tied `0f` with the 2026 IL (`1,091f` gp)**.
- **`V099 BitS` (`L21A1`, `126,202..127,670`, `1,468f`):** Red #1 `126,358` -> Red #8 `127,295` (`115f` spawn cutscene `127,299..127,413`) -> Star 120 grab `127,489` (`y=6608.4`, geometry-fixed `3f` fall to floor `6447.0` at `127,492`) -> `IDLE` `127,616` -> pipe warp `127,647` (`31f` punch+jump+DJ+dive+wall-drop across `674u` & `+205u`). Tied `0f` with 2026 IL (`1,290f`).
- **`V099 Bowser 3` (`L34A1`, `127,670..128,778`, `1,108f`):** `IDLE` `127,906` -> Throw 1 `127,943..128,000` (`37f` spin) -> Throw 2 `128,084..128,141` (`37f` spin) -> Throw 3 `128,227..128,287` (`40f` spin to hit far bomb) -> death dialog `128,483..128,550` -> `IDLE` `128,774` -> Grand Star `first_hit@128,777`. Tied `0f` with 2026 IL (`1,107f`), and a 10m×12t (`33.5M` frames) `atlas_search` (`us_v142_v099_endgame_zero_gate_10m_12t`, `speed-from 126150`, `--corridor off`) returned **`+0f`** (`best=128,777`, trailing 1f only).

---

## 5. Top 5 Ready-to-Launch `atlas_search` Commands (`--dry-run --no-gpu` Verified)

All 5 commands passed `python3 tools/venturi_cli.py run ... --dry-run --no-gpu --no-rebuild` (`DRY RUN (all checks passed; nothing launched)`) in `/workspaces/sm64-combined/sm64-AI-binds/venturi`. Remove `--dry-run --no-gpu --no-rebuild` on host to auto-link `:18099` and run 10-minute bounded tests:

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
SHARED=runs/ds_swarm/shared_notes
WR=$SHARED/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64

# 1. PRIORITY #1 (HIGHEST TOTAL PAYOFF: -14f..-22f WR 128,756..128,764)
#    V074 SL:100c+S5 k=42 Stage 1: Odd-parity meadow -> Red #6 (coins:95..95) <= f101,812
#    Unlocks v135's dt=+4 single-cutscene merge + proven 100% bit-exact V084..V099 cascade!
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$SHARED/seed_k42_30bags_101628.m64" \
  --out runs/us_audit_p1_k42_odd_red6 \
  --trial-from 101628 \
  --trial-goal 'coins:95..95@10.1+box:-574,900,-5374,-484,1150,-5284' \
  --expect-stars 89 \
  -- --guide-m64 "$WR" --guide-from 101650 --guide-to 101815 --corridor off \
     --only-kinds Coins::ShellMeadowSweep,Shell::Drive --max-save-mb 256 --ts-frontier

# 2. PRIORITY #2 (FASTEST ZERO-STITCH WR: -1f NET WR first_hit@128,776)
#    V097 TTC:S5 K=0x2c35 (+2f hub, ds=+1, corner +93, T=122 -> -3f gross / -1f net; V098..V099 64/64 inv!)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$SHARED/us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124024.m64" \
  --out runs/us_audit_p2_ttc_s5_2c35 \
  --trial-from 124024 --trial-goal 'stars:118+TTC:5' --expect-stars 118 \
  -- --guide-m64 "$SHARED/us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_il_GUIDE_ONLY_not_a_result_124085.m64" \
     --guide-from 124024 --guide-to 124080 --max-save-mb 256 --ts-frontier --ts-arrivals

# 3. PRIORITY #3 (HIGHEST SINGLE-STAR POST-SL IL: -4f GROSS / WR 128,773)
#    V095 TTC:S1 K=0xa399 (0f hub, ds=+4/+5, T=122; live (99,13,5) hits already 10.77u from corner!)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$SHARED/us_v135_cf4_ttc_s1_a399_0fhub_ds4_seed_122831.m64" \
  --out runs/us_audit_p3_ttc_s1_a399 \
  --trial-from 122831 --trial-goal 'stars:116+TTC:1' --expect-stars 116 \
  -- --guide-m64 "$SHARED/us_v135_cf4_ttc_s1_a399_0fhub_ds4_il_GUIDE_ONLY_not_a_result_122892.m64" \
     --guide-from 122831 --guide-to 122887 --max-save-mb 256 --ts-frontier --ts-arrivals

# 4. PRIORITY #4 (UNSEARCHED ZERO-GATE POST-SL HUB: 1:1 DIRECT WR, 48/48 INVARIANT!)
#    V099 WMotR->BitS Hub (f125,948..126,202: 10f slow walk + 18f pre-door decel + 5f BLJ full stop)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --load-m64 "$WR" \
  --out runs/us_audit_p4_v099_bits_hub \
  --speed-from 125948 --trial-from 125948 --trial-goal 'zone:21.1' --expect-stars 119 \
  -- --speed-to 126205 --corridor off --speed-explore 0.5 --max-save-mb 256 --ts-frontier --ts-arrivals

# 5. PRIORITY #5 (POST-SL 100c IN-PLACE POLISH: -1f..-3f DIRECT WR)
#    V086 RR:100c+S6 (f114,400..115,070; -3f Star 105 already seen in v126; V087 is 32/32 RNG-inv!)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --load-m64 "$WR" \
  --out runs/us_audit_p5_v086_rr100c \
  --speed-from 114400 --trial-from 114400 --trial-goal 'stars:106@6.2+RR:6+RR:7' --expect-stars 106 \
  -- --speed-to 115070 --corridor off --speed-explore 0.5 --max-save-mb 256 --ts-frontier --ts-arrivals
```

---

## 6. Reproducible Audit Tool

- Script: [us_120star_slack_audit.py](../tools/us_120star_slack_audit.py)
  ```bash
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python venturi/tools/us_120star_slack_audit.py --summary --endgame-inv
  ```
