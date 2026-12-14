# Flash Report: SSL Painting-Entry Spawning Displacement & Act-2 `SSL:2` Obstruction Proof

**Branch:** `flash/ssl-spawn-disp` (off `ff14234`)  
**Generator Script:** `venturi/tools/ssl_spawn_displacement.py`  
**Reference Seed:** `runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64` (`69,382f`, US ROM, Act 2, `stars=60`, `SSL=0x01`, `rng=0x3de8`, `gt=69,383`, ZERO RAM edits)  
**Exported Alt `(rng, gt)` Seeds:** `runs/ssl_bonly/disp_seeds/` (`20` unique `(rng, gt)` Act-2 seeds; verified `us_ssl_act2_disp_long_jump_w12_0x000e_gt69385.m64` Frame-0 PASS via `venturi_cli.py verify`)

---

## 1. Executive Summary

1. **Exact C-Source & Live-WASM Answer on SSL Painting-Entry Spawning Displacement (US ROM):**
   - **True `gMarioPlatform` Spawning Displacement is JP-only:** In `/workspaces/sm64-combined/sm64-binds/sm64-port/src/game/object_list_processor.c:472-477` (`spawn_objects_from_info`), `clear_mario_platform()` (`platform_displacement.c:180-187`) runs under `#ifndef VERSION_JP`, explicitly clearing `gMarioPlatform = NULL` on every US area/level load (and Castle Basement `L6A3` contains no rotating platform near the SSL mirage wall).
   - **Painting-Entry Velocity/Angle/Position Carryover Is Zeroed & Overwritten on Spawn:**
     * `init_mario_after_warp()` (`level_update.c:381-399`) copies `startPos = (653, 1038, 6566)` and `startAngle = (0, 0x4000, 0)` (`+90.0°`) from `bhvSpinAirborneWarp` (`levels/ssl/script.c:94`).
     * `init_mario()` (`mario.c:1818-1840`) zeroes `forwardVel = 0.0f`, `vel = (0, 0, 0)`, `angleVel = (0, 0, 0)` and sets `pos = startPos`, `faceAngle = startAngle`.
     * `set_mario_action_cutscene()` (`mario.c:965-967`) calls `mario_set_forward_vel(m, 2.0f)` (`mario.c:374-382`), overwriting `slideVelX = 2.0f`, `slideVelZ = 0.0f`, `vel[0] = 2.0f`, `vel[2] = 0.0f`.
     * `act_spawn_spin_airborne()` (`mario_actions_cutscene.c:1009-1040`) ignores stick / `intendedYaw`, drifting `+2.0u/frame` East to first `ACT_IDLE` at `(699.5, 38.0, 6566.0), yaw = +90.00°`.
   - **Systematic `L6A3` Sweep (`ssl_spawn_displacement.py`):** Across `25` successful Act-2 painting entries spanning all 3 SSL warp strips (`SURFACE_PAINTING_WARP_E8 / E9 / EA`, wall `X ∈ [-3054.53..-2907.14]`), `fv ∈ [12.97..21.04]`, jumps, dives, long-jumps, punch-dust, brake-turns, and Star-Select A-press delays (`18..42`):
     * **Unique `(spawn_pos, yaw, idle_pos)` states:** **`1`** (`[655.0, 1038.0, 6566.0], yaw=+90.00° -> [699.5, 38.0, 6566.0]`).
     * **Unique `(rng, gt)` pairs:** **`20`** (`rng ∈ {0x000e, 0x791c, 0xdbd7}`, `gt ∈ [69382..69441]`, plus `0x3de8 / 69383` in `us_ssl_act2_alt_rng_gt.m64`).
     * **`Crazy Box #1` skips:** **`0 / 25`** (always grabbed at `x = 1072.5`, `f_idle+195`; confirmed across `160 / 160` RNG/wait probes).
     * **`FFG2` initial `oPosY`:** **`801.49`** (`787.9` + 1st osc step) across all entries.

2. **Additional Act-2 `SSL:2 (60 -> 61)` Obstruction Checks Verified Live:**
   - **Star Select Act-4 Lock (`star_select.c:115-138`):** When `SSL mask == 0x01` (`sObtainedStars == 1`), `sVisibleStars = 2` (only Act 1 and Act 2 are selectable; Act 4 `Tweester #55` is locked until `SSL mask >= 0x07`).
   - **Star 2 Cubby Geometry (`(-2050, 1200, -580)`):** Live probes around `(-2050, 1200, -580)` confirm solid walls on North (`Z = -600`), West (`X = -2126`), and East (`X = -1970`), with floor `y = 1103.0` opening **South (`Z > -430`)** only.
   - **North-Ledge `y = 768` (`FFG3` Burn) Near-Miss:** From `y = 768` North Ledge `(-1800, 768, -2180)` with `hp = 0x880`, `FFG3` burns Mario over the Pyramid peak (`y = 1751.1`) into `ACT_BUTT_SLIDE` across the Star 2 cubby roof `(-2043.9, 1283.0, -503.0)` (`d = 113.4u` above the cubby at `fv = 60.0`), flying over the South opening and landing on South Bridge `(-2122.8, 99.5, 1650.4)` at `hp = 0x5a6` (`0` Star 2 grabs across `px ∈ [-2300..-1400], pz ∈ [-2180..-1950], yaw ∈ [-90°..+90°]` and `B`-press sweep `f = 215..249`).
   - **`y = 512` South Ledge Check:** `(-2100, 512, 0)` has no solid `y = 512` ledge (`ACT_FREEFALL` immediately on Frame 1).
   - **SE Pillar Summit Yellow Coin (`slot 18`, `(1800, 1200, 800)`):** Sits `210.9u` above `st_sum (1832.8, 1024.0, 688.5)` (`hp = 0x3ba`); `ACT_BURNING_GROUND` drains `10` HP/frame until `oMarioBurnTimer > 160` (`mario_actions_moving.c:1322-1358`).

---

## 2. Exact Castle Basement (`L6A3`) Entry Inspection (`us_ssl_act2_alt_rng_gt.m64`)

- `f = 69199`: First `ACT_IDLE` (`0x0c400201`) in `L6A3` at `(-2918.00, -1177.00, -1291.00), yaw = -180.00°, rng = 0x24ec`.
- `f = 69208..69214`: Mario walks North (`+Z`) to `(-2923.03, -1177.00, -1210.73), fv = 13.97, yaw = -4.27°, rng = 0xc010`.
- `f = 69215..69237`: Decelerates to `ACT_IDLE` at `(-2929.62, -1177.00, -1124.00)`, waits `13f`.
- `f = 69238..69249`: Single-jumps North (`+Z`) into the SSL painting warp wall (`ACT_DISAPPEARED` `0x00001300` at `f = 69250`, `pos = (-2962.94, -937.00, -1038.30)`).
- `f = 69365..69381`: `A` pressed on Star Select (`L8A2`, `act_wait = 22`).
- `f = 69382`: Frame 1 of `L8A1` (`ACT_SPAWN_SPIN_AIRBORNE` `0x00001924`, `pos = (655.00, 1038.00, 6566.00), fv = 2.00, yaw = +90.00°, rng = 0x3de8, gt = 69383`).

---

## 3. How to Run `tools/ssl_spawn_displacement.py` & Verified Seed Output

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python tools/ssl_spawn_displacement.py \
  --export-dir runs/ssl_bonly/disp_seeds
python3 tools/venturi_cli.py verify \
  runs/ssl_bonly/disp_seeds/us_ssl_act2_disp_long_jump_w12_0x000e_gt69385.m64 \
  --rom us --expect-stars 60
```

Verified result:
- `HEADER crc1=0x635a2bff country=0x0045 v3 samples=69384 start_type=2 canonical=True`
- `END L8A1 action=0x00001924 SPAWN_NO_SPIN_AIRBORNE pos=[655.0, 1038.0, 6566.0] stars=60 (save bits=60) coins=0 rng=0x000e gt=69385`
- `CHECK expect_stars: PASS first_hit@frame 68928` (`ZERO RAM edits`, `RESULT PASS`)

---

## 4. Recommended Next Pivot (Consistent with C-Source Proof)

Because US `L6A3` painting-entry kinematics cannot displace `(655.0, 1038.0, 6566.0), yaw = +90.00°` and Act 4 is locked at `SSL mask == 0x01`:
1. **Act 2 `SSL:3` ("Inside the Ancient Pyramid", `stars: 60 -> 61`)**: Already entered ALIVE (`hp = 0x1ba`) in strict 1-bit from `runs/ds_swarm/shared_notes/us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64` + `1` `FFG3` KB (`yaw = +110°..+115°`). Closing `SSL:3` first (or `SSL:3` + `SSL:1` + `SSL:4` routing) keeps everything 100% vanilla in strict 1-bit.
2. **If `SSL:2` is revisited later**: Once `SSL:3` (or `SSL:1..3`) is owned, Act 4 unlocks naturally on Star Select (`Tweester #55` spawns), unlocking Neon #4's `47f` East-Side Direct `SSL:2` Bypass.
