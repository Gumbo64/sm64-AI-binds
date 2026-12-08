# `/teamwork` Handoff: SM64 120-Star JP Port & `venturi` Infrastructure

Generated at handoff on `obrrt-v2` in `/workspaces/sm64-combined/sm64-AI-binds`.

---

## 1. Repository & Concurrency State

- **Branch**: `obrrt-v2` in `/workspaces/sm64-combined/sm64-AI-binds` (local commits only — **never push**).
- **ROMs**:
  - JP: `/workspaces/sm64-combined/baserom.jp.z64`
  - US: `/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64`
  - Reference US 120-star TAS (`128,808` frames): `/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64`
  - Python WASM venv: `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3`
- **Untouched dirty files from the prior concurrent `venturi` agent** (check `git status -s` before editing/committing):
  - `objectives/src/extra/tech/jrbcless.rs`
  - `objectives/src/extra/tech/moatwarp.rs`
  - `objectives/src/tricks/{mod,qstep}.rs`
  - `engine/atlases/{star16_crackhex,star16_1trip}.json`
  - `engine/src/search.rs`
  - `engine/tools/venturi_viz_server.py`
  - `search/src/ga.rs`
  - `tricks/sm64_tricks.json`

### Completed & Committed Engine / Atlas / Directive Infrastructure
- **`0cea6aa`**: Live WASM directive battle-test fixes (`Lll::VolcanoShortcut` 4/5 140f, `Tech::Door50Blj` 4/5 316f, `Tech::HyperFly` Launch 10/10 / DiveGain 5/5 / Target-BoB, `Bowser::GrabTail` B1 & B3 5/5 hitless via real `Registry::generate`) + `docs/COIN_ROUTING_ARCHITECTURE.md`.
- **`94b55f8`**: 120-star JP Core/Lenses (`St::ttc_speed` / `gTTCSpeedSetting`, `bhvClockMinuteHand` in `Obj::value`, `ClockHand` / `CapState` / `ObjectCount` lenses, `Stage::key_ttc_speed`, `key_water_step`, `key_coin_pareto` bounded 6-point `(coins, frames)` Pareto frontier in `archive.rs`, 120-star unblocks in `ga.rs`/`archive.rs`, coin-order-independent + death-exit unblocks in `speed.rs`) + `engine/atlases/star120_jp.json` (47 stages across 4 macro-phases, `"version": "jp"`).
- **`459eb1e`**: New 120-star directives (`CapSwitch::CutsceneSkip`, `Npc::Talk` speed storage, `Tech::ToadHmcKnockback`, `TtcClock::EnterAt`, `Tech::FastExit` + `SURFACE_VERTICAL_WIND`, `WingRed::Next` + momentum/verticality-weighted `RedCoin::Next`, `Menu::SelectAct` earlier acts, expanded `CANNON_TARGETS`), Layer-1 edgebug/ledgebug `moves/` (`100u` ledge drop, `EdgeHop`/`SafeLand` 1f graze, `ACT_LEDGE_GRAB` 1f `Z`-cancel), and live WASM `star120` tests (`obrrt-objectives` 155/155, `venturi` 46/46).
- **`2376940` + latest**: 14-thread native Rust JP Visit Optimizer (`run/src/bin/jp_visit_opt.rs`, release binary `target/release/jp_visit_opt`).

### Two Small Pending Hookups in `engine/src/search.rs` (owned by the `venturi` worker)
1. **Milestone masks (~line 330)**: keep `Stage.coin_pareto` and `ClockHand` passive (out of `milestone_masks`), allow `Stage.coins`:
   ```rust
   || (inst.kind == "Stage" && matches!(fname, "health" | "coin_pareto"))
   || inst.kind == "ClockHand"
   ```
2. **120-star death-exit unblock (~lines 122 & 846, matching `speed.rs`)**:
   ```rust
   let gained_star_or_cap = st.stars > start_st.stars
       || ((st.save_flags & 0x0E) & !(start_st.save_flags & 0x0E)) != 0;
   let died = start_alive
       && (!st.alive()
           || ((st.lives < start_lives || is_death_action(st.action))
               && (st.lives < 1 || !gained_star_or_cap)));
   ```
3. Optional cleanup: remove redundant `OBRRT_FASTEXIT=1` env gate in `objectives/src/extra/tech/fastexit.rs:89-93` so `OBRRT_TECH` / Atlas `tech_explore` controls `Tech::FastExit` cleanly, and add BoB S6 / HMC S3–S6 / TTM S2 death-exit entries to `tricks/sm64_tricks.json`.

---

## 2. Primary Goal & Exact JP vs US Frame Math

**Goal**: Produce a **verified, continuous, power-on 120-star + Bowser 3 Ending JP `.m64`** on `baserom.jp.z64` based on `tasvideos-7310M-120star.m64` (`128,808` frames), **at or faster than US (`<= 128,808` frames)**:
- **Milestone 1**: First **33 stars (`V000..V028`, pre-Basement)** at **`<= US pace` (`jp_frame <= 38,752`, `cum_delta <= 0`)**.
- **Milestone 2**: Continue visit-by-visit on **`<= US pace`** through **Basement (`33->74*`, V29..V67)**, **Upstairs (`74->118*`, V68..V105)**, and **Endgame (`118->120* + Bowser 3 Grand Star`, V106..V108 <= 128,808f)**.

### Exact Measured JP vs US 1:1 Ledger
- **JP Boot**: **`-67f`** (`1579f` vs US `1646f`).
- **JP Open JRB Star 5 (V65, no `!` box)**: **`-109f`** (verified live: `356f` vs US `465f` via `jp_visit_opt --mode jrb-s5`).
- **All 70 Dialogs + `BUGFIX_DIALOG_TIME_STOP`**: **`+64..77f` slower on JP** (JP loses `+165f` across `15x DIALOG_013` 100c save boxes, `+33f` CCM Snowman, `+15f` Whomp, `+13f` B2, `+11f` Toad 3, `+8f` B3; JP wins `-70f` SSL Eyerok `DIALOG_117`, `-23f` King Bob-omb `DIALOG_017`, `-18f` Wiggler `DIALOG_150`, `-18f` BBH Ghost Hunt `2x DIALOG_107`, `-7f` Ukiki, `-5f` TotWC).
- **JP CotMC forced `CUTSCENE_CAP_SWITCH_PRESS` + `DIALOG_011` (V40)**: **`~+65..85f` slower on JP** (`!BUGFIX_DIALOG_TIME_STOP` sets `TIME_STOP_ENABLED` 5f after pressing Metal Cap Switch even while airborne/underwater, freezing `bhvHiddenRedCoinStar` until Mario clears `DIALOG_011` "Don't Save" on dry land!).
- **Milestone 1 (33 stars, `V000..V028`) natural cushion**: Boot (`-67f`) + V000..V028 textboxes (`+48f`) = **`-19f` ahead of US** before any extra gameplay shaving!

---

## 3. Existing JP Port Artifacts Ready on Disk (Zero Rework Needed)

1. **Full 109-Visit Route Reference**:
   - `docs/star120_7310m_route.{json,md}` (all 109 visits, 120 stars, dialogs, tech flags).
2. **Stage 1 + Stage 2 Transpiler Audit (`75/109` visits / `73/120` stars auto-ported with zero GA!)**:
   - `tools/port_7310m_to_jp.py`, `tools/jp_port/sync_report.json`
   - `tools/jp_port/repairs/` (`34` `.bin` JP entry savestates + `.json` US trajectories for every visit needing repair).
   - `tools/jp_port/7310M-120star-jp-stage12.m64` (`4,172f`, verified continuous V000–V001, `cum_delta = -65f`).
3. **Continuous Chain Checkpoints (`tools/jp_port/chain/`)**:
   - `tools/jp_port/{jp_core.py,splicer.py,chain_builder.py}`
   - Verified power-on `.m64` checkpoints **`v000.m64` .. `v018.m64`** (**21/120 stars**, `progress.json`).
   - Current temporary slack in `chain/` (`+1518f` at V18) comes from just 3 visits: `V002` (`+291f` gameplay), `V014` (`+343f` gameplay), `V018` (`+845f` gameplay).
4. **Milestone 1 Tightener Workspace (`tools/jp_port/pace33/`)**:
   - `common.py`, `solve_v000_v002.py`, `v000.m64`, `v001.m64` (`-65f`).
   - Key techniques to keep `V000..V028` at `cum_delta <= 0`:
     - **V002 CCM 100c**: pre-penguin 1-2f RNG nudge in late V001 / early V002 (`rel < 455`) so `bhvSmallPenguin` walks off the roof -> bit-exact slide (`~+11f` vs `+302f`).
     - **V011 WF S1, V018 BoB S1 (`-23f` textbox!), V019 BoB 100c**: all three diverge because `!BUGFIX_DIALOG_TIME_STOP` freezes Mario 1f earlier (`33-50u` short in `ACT_IDLE`) -> **2-frame post-dialog walk-rejoin** recovers US's exact fight/race!
     - **V014 WF 100c**: once V002 is tight (`cum_delta ~ -40f`), WF stays bit-exact through `rel=1277` (all 100c!) -> only last 306f post-`DIALOG_013` needs a tight splice (`~+15f` vs `+354f`).
5. **14-Thread Native Rust `jp_visit_opt` (`target/release/jp_visit_opt`, `tools/jp_port/rust_opt/`)**:
   - **7 verified native Rust JP solves already saved**:
     - `v065_JRB_sS5.json`: **`356f` vs `465f` (`-109f` saved!)**
     - `059_SSL_sS4.json` (Eyerok): **`1495f` vs `1510f` (`-15f` saved; `-70f` textbox, `+55f` shavable gameplay!)**
     - `037_Bowser2_snostar.json`: **`1065f` vs `1057f` (`+8f` pure textbox, `0f` gameplay loss!)**
     - `040_CotMC_sS1.json`: **`+168f`** (verified JP `TIME_STOP_ENABLED` + `DIALOG_011` dry-land clear! Shavable to `~+70..90f` by clearing `DIALOG_011` right on the Metal Cap Switch ledge at `rel=318`!)
     - `069_TTM_sS2.json` (Ukiki + DeathExit): `+81f` (shavable)
     - `080_THI_sS6.json` (Wiggler): `+395f` (shavable)
     - `029_VCutM_snostar.json`: `-97f` (**NOTE**: exited to `L16` Castle Grounds — must enforce `end_level == 6 && end_area == 3` Basement/DDD!)

---

## 4. Recommended `/teamwork` Worker Roster

1. **`jp120-pace33`** (`workspace: "inherit"` or `"share"`, works in `tools/jp_port/pace33/`):
   - Nails **Milestone 1**: verified continuous power-on `star33_jp_onpace.m64` (`V000..V028`, 33 stars, `jp_frame <= 38,752`, `cum_delta <= 0`).
2. **`jp120-rust-solver`** (`workspace: "share"`, owns `run/src/bin/jp_visit_opt.rs` & `tools/jp_port/rust_opt/`):
   - Tightens CotMC (`+168f -> ~+75f`), SSL Eyerok (`-15f -> ~-65f`), THI Wiggler (`+395f -> ~-15f`), fixes V29 VCutM2 `end_area==3` check, solves remaining Basement/Upstairs/TTC/MIPS/BitS repair bundles, and integrates `jp_visit_opt` cleanly.
3. **`jp120-fullchain`** (takes over from `star33_jp_onpace.m64` in `tools/jp_port/chain/`):
   - Chains continuously from 33★ through Basement (`33->74★`, plugging in `v065_JRB_sS5 -109f`), Upstairs (`74->118★`, matching TTC `gTTCSpeedSetting`), and Endgame (`118->120★ + Bowser 3 Grand Star`), verifying final continuous power-on JP `.m64 <= 128,808f`.
4. **`venturi-engine`** (or merge with existing `venturi` work, `workspace: "share"`):
   - Applies the 2 `engine/src/search.rs` hookups, implements `COIN_ROUTING_ARCHITECTURE.md` cluster supply signatures / `Coins::ClusterTour` / `RedCoin::Chain2`, adds death-exit entries to `tricks/sm64_tricks.json`, and runs `atlas_audit` on `star120_jp.json` once the JP `.m64` lands.
