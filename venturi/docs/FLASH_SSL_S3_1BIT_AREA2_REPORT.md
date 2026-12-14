# Flash Report: SSL Act 2 `SSL:3` ("Inside the Ancient Pyramid") Strict 1-Bit B-Button-Only Closer & L8A2 Obstruction Proof

**Branch:** `flash/ssl-s3-1bit`  
**Scripts:** `venturi/tools/ssl_bonly_s3_area2_probe.py`, `venturi/tools/ssl_bonly_s3_a2_map.py`, `venturi/tools/ssl_bonly_s3_a2_full_map.py`, `venturi/tools/ssl_bonly_s3_a2_trace.py`, `venturi/tools/ssl_bonly_s3_a2_diag.py`  
**Seed:** `runs/ds_swarm/shared_notes/us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64` (`79,588f`, US ROM, Act 2, `stars=60`, `SSL=0x01`, `hp=0x3ba`, `12` coins, `FFG3` aggro'd at `(-2884.3, 256.0, 581.9)`, ZERO RAM edits)

---

## 1. Executive Summary

1. **First Frame-0 Verified, Zero-RAM-Edit Strict 1-Bit `SSL Area 2` (`L8A2`) Live Entry & Farthest Reachable Checkpoint (`hp = 0x2ba`, `13` coins):**
   - From `us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64`, luring `FFG3` down to ground level (`k0=40, w1=100, k1=55, sb=210`) yields a single `FFG3` knockback (`hp = 0x3ba -> 0x1ba`, `yaw = -169.44°` North).
   - Punching North onto the `45°` Pyramid South Face (`ACT_STOMACH_SLIDE` `0x008C0453`) and applying the 1-bit rollout sequence `seq = (6, None, 7, None, 8)` first dives onto `FFG3` (`ACT_TWIRLING` kill for `+1` coin -> **`hp = 0x2ba`**, `13` coins) and then aligns along the South Face directly into the Pyramid Entrance tunnel `(-2048, 0, 56)` (`WARP_NODE 0x14 -> L8A2`).
   - Mario spawns in **SSL Area 2 (`L8A2`)** at `(0.0, 0.0, 6451.0)`, `yaw = -180.00°`, **`hp = 0x2ba`**, `13` coins, `stars = 60` (`81,102f`), and punches straight North `2,128f` to the exact farthest reachable strict 1-bit point inside `L8A2`: **`(0.0, 0.0, 2677.0)`** (`83,230f`, `hp = 0x2ba`, `13` coins).
2. **Exact C-Source + Live-WASM Obstruction Proof for `SSL:3` / `SSL:4` / `SSL:6` in Strict 1-Bit:**
   - **Lower Entrance `(0, 0, 6451)` is 100% sealed at `(0.0, 0.0, 2677.0)`:**
     * `bhvAirborneWarp` (`slot=145`, `(0, 300, 6451), yaw=180°`) resets `faceAngle[1] = -180.00°` (`-Z`) via `init_mario()` (`level_update.c:398`) regardless of Area 1 entry trajectory.
     * In `act_punching()` (`mario_actions_object.c:148-175`), with zero stick (`INPUT_NONZERO_ANALOG == 0`) and zero `A` (`INPUT_A_PRESSED == INPUT_A_DOWN == 0`), Mario can ONLY execute `FIRST_PUNCH -> SECOND_PUNCH -> GROUND_KICK -> IDLE` (`perform_ground_step`, `vel[1] == 0`, zero yaw rotation). Neither `ACT_DIVE` (`vel >= 29` or airborne) nor `ACT_JUMP_KICK` (`INPUT_A_DOWN`) is reachable.
     * Along `X = 0, Z ∈ [6451..2677]`, all floors are flat `y = 0.0` `SURFACE_DEFAULT` with zero slopes, zero healing/coins, and zero reachable enemies (`goomba` at `(-2069.7, 0, 3356.9)` and `goomba_triplet` at `(3181.0, 0, 3587.0)` are hard-leashed by `treat_far_home_as_mario(1000.0f)` in `goomba.inc.c:157`).
     * At `Z = 2627`, Mario hits a vertical `y = [0, 72]` wall (`n = (0, 0, +1)`), topped by a `y = [72, 113]` `SURFACE_VERY_SLIPPERY` lip overlooking the `y = -101` `SURFACE_DEEP_QUICKSAND` central pit (`X ∈ [-1228..+1229], Z ∈ [528..2586]`).
   - **Upper Entrance `(0, 5500, 256)` (`WARP_NODE 0x1E`, `(-2048, 768, -1024)`) is also 100% sealed:**
     * In Act 2 Area 1, `bhvPyramidTop` seals `(-2048, 768, -1024)` until all 4 pillars are stepped on.
     * Even under diagnostic RAM-teleport to `(0, 5050, 256), yaw = -180.00°`, `bhvPyramidElevator` descends `-10 u/f` (`4966 -> 128`) and Mario gets permanently stuck punching North against the shaft wall at `(0.0, 128.0, -121.0)` (unable to turn East toward `SSL:3` `bhvStar` at `(500, 5050, -500)` or cross the `SURFACE_INSTANT_WARP_1D/1E` ramp at `z = [-1421..-1023]` for Eyerok).

---

## 2. Frame-0 Verified Strict 1-Bit Checkpoints (`venturi_cli.py verify`)

Both files passed `python3 tools/venturi_cli.py verify <file.m64> --rom us --expect-stars 60` (`RESULT PASS`, `first_hit@frame 68928`, ZERO RAM edits, `SSL=0x01`) and strict byte-for-byte 1-bit audit (`0` illegal inputs for all frames `[69382..end)`):

| Checkpoint | File (`runs/ssl_bonly/` & `runs/ds_swarm/shared_notes/`) | Total Frames (Post-Seed) | 1-Bit `B` Presses | End State | Pos `(x, y, z)` | Yaw | HP | Coins | End `rng` / `gt` |
|---|---|---:|---:|---|---|---:|---|---:|---|
| **L8A2 Live Entry** | `us_ssl_s3_bonly_area2_entry_VERIFIED.m64` | `81,102f` (`11,720f`) | `637` | `L8A2 IDLE` | `(0.0, 0.0, 6451.0)` | `-180.00°` | **`0x2ba`** | `13` | `0x6b23` / `81,103` |
| **L8A2 Railing Cap** | `us_ssl_s3_bonly_area2_railing_VERIFIED.m64` | `83,230f` (`13,848f`) | `770` | `L8A2 IDLE` | `(0.0, 0.0, 2677.0)` | `-180.00°` | **`0x2ba`** | `13` | `0x1629` / `83,231` |

---

## 3. Complete L8A2 Object & Terrain Inventory (Live WASM + `levels/ssl/areas/2/`)

- **Active objects loaded on arrival (`84` slots):**
  - **Star 3 (`SSL:3`):** `bhvStar` (`bp=0x02000000`) at **`(500.0, 5050.0, -500.0)`** (top platform above `bhvPyramidElevator` at `(0.0, 4966.0, 256.0)`).
  - **Star 6 (`SSL:6` Pyramid Puzzle):** `bhvHiddenStar` (`bp=0x05040000`) at `(900.0, 1400.0, 2350.0)` with 5 `bhvHiddenStarTrigger`s at `(-1940, 1229, 2320)`, `(-1940, 1229, -600)`, `(260, 1967, -600)`, `(-260, 2940, -600)`, `(260, 3913, -600)`.
  - **Healing:** `bhvRecoveryHeart` at `(-400.0, 1978.0, -2250.0)`; `bhvBlueCoinSwitch` at `(-719.0, 0.0, 4772.0)`; `bhvHiddenBlueCoin` x3 at `(0.0, 0..200, 2381.0)` (behind the `Z=2627` railing); `bhvCoinFormation` at `(-2, 1774, 2794)`, `(2694, 850, -2889)`, `(290, 4479, -940)`, `(-210, 4521, -994)`.
  - **Enemies / Hazards / Warps:** `bhvGoomba` at `(-2069.7, 0, 3356.9)`, `(-3638, 0, 1928.4)`, `(3389, 0, -1977.6)`, `(3263, 640, 3157.4)`, `(3263, 640, 2200.4)`, `(3431, 640, -1372.6)`; `bhvGoombaTripletSpawner` at `(3181, 0, 3587)`; `bhvCirclingAmp` at `(2820.1, 764.5, -3081.7)`; `bhvHomingAmp` at `(1621, 3368, -1142)` and `(1621, 3389, 478)`; `bhvGrindel` at `(3297, 291, 95)`; `bhvHorizontalGrindel` at `(-3362, 0, -1385)` and `(-870, 3840, 105)`; `bhvSpindel` at `(-2458, 2113.5, -1260)`; `bhvSslMovingPyramidWall` x4 at `(730..1473, 1522..2203, -2307)`; `bhvFadingWarp` pair `(3070, 1280, 2900) <-> (2546, 1150, -2647)`; `SURFACE_INSTANT_WARP_1D/1E` (`[-191..192, 188..384, -1421..-1023]`) to Area 3 (`bhvEyerokBoss`).

---

## 4. Next Levers for SSL Strict 1-Bit (`60 -> 61`)

1. **Act 2 `SSL:3` / `SSL:4` / `SSL:6` Inside-Pyramid stars are structurally closed** in strict 1-bit due to `bhvAirborneWarp` locking `yaw = -180.0°` and `act_punching()` permitting zero vertical motion or yaw rotation on flat `y = 0` ground.
2. **Primary viable lever for `SSL:2` (`60 -> 61`):** Generate a clean **unowned-`SSL:2` Act 4 seed** from the `60`-star prefix (`SSL mask = 0x01`, unlike the earlier `119`-star Act 4 seed with `SSL mask = 0x77`), where the Act 4 SE Tweester `(3066, -200, 400)` allows a `0`-damage SE Pillar climb (`hp = 0x880`) -> Pyramid South Ledge at `hp = 0x880` (`>= 0x501`) -> South Bridge -> SW Desert Tweester #55 -> East-Side `47f` Direct `SSL:2` grab.
3. **Secondary Act 2 lever (`SSL:1` or `SSL:2`):** Check whether an alternate Act 2 painting-entry `(x, z, yaw)` skips the forced `Crazy Box #1` grab (`0.85u` threshold in `NEON_SSL_S2_1BIT_STAR_CLOSE.md`) or preserves higher HP / different `FFG2` height to cross South Bridge at `hp >= 0x501`.
