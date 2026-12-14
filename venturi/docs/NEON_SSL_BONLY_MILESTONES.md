# SSL Literal B-Button-Only (1-Bit) Alternate-RNG/GT Milestones (`SSL:2` Pyramid Ascent & `SSL:7` Cork Box Cycle)

**Author:** Native AGY Neon #2 (`neon/ssl-bonly-alt-rng-milestones`)  
**Scope:** Pure Python/WASM route discovery and Frame-0 verified 1-bit B-only milestone exports on alternate `gRandomSeed16`/`gGlobalTimer` US power-on seeds — **zero RAM edits**, **zero Act-4 Tweester required for SE Pillar → Pyramid traversal**, and **100% strict 1-bit legality (`stick_x == 0, stick_y == 0, (buttons & !0x4000) == 0`)** on every single SSL frame after the verified entry seed.

---

## 1. Frame-0 Verified 1-Bit Milestone `.m64` Exports (`venturi/runs/ssl_bonly/`)

Every file below was verified from Frame 0 via `python3 tools/venturi_cli.py verify <FILE> --rom us --expect-stars N` (**`RESULT PASS`**, zero RAM edits) and independently audited for exact prefix match + `0` illegal post-seed inputs:

| Exported Milestone `.m64` | Seed (`Act`, `rng`, `gt`) | Total Frames | SSL Suffix | `B` Presses | End State (`L8A1`) | Milestone Achieved |
|---|---|---:|---:|---:|---|---|
| **`us_ssl_s2_bonly_se_pillar_summit_alt.m64`** | `us_ssl_act2_alt_rng_gt.m64` (Act 2, `0x3de8`, `69,383`) | `74,485` | `5,103f` | `384` | `pos=(1657.9, 1024.0, 743.6)`, `yaw=-68.4°`, `ACT_PANTING`, `hp=0x1b0`, `c=4` | **`ACT_BURNING_GROUND` (`0x00020449`) climb straight up the `87°` (`ny=0.055`) SE Pillar face -> standing ALIVE on the `y=1,024` summit (ZERO Act-4 Tweester!)** |
| **`us_ssl_s2_bonly_pyramid_ledge_alt.m64`** | `us_ssl_act2_alt_rng_gt.m64` (Act 2, `0x3de8`, `69,383`) | `74,716` | `5,334f` | `386` | `pos=(-1339.6, 256.0, 748.3)`, `yaw=+88.8°`, `ACT_IDLE`, `hp=0x1b0`, `c=4` | **SE Pillar West-edge drop -> mid-air 1-bit `ACT_DIVE` bounce on Fire Fly Guy #2 -> `ACT_TWIRLING` (`y_peak=1,283.2`) over the instant-death quicksand moat -> standing ALIVE on the Pyramid South Ledge!** |
| **`us_ssl_s2_bonly_pyramid_sw_ffg3_alt.m64`** | `us_ssl_act2_alt_rng_gt.m64` (Act 2, `0x3de8`, `69,383`) | `75,694` | `6,312f` | `448` | `pos=(-2898.1, 256.0, 587.7)`, `yaw=-88.4°`, `ACT_IDLE`, `hp=0x1b0`, `c=4` | **Pyramid South-face `ACT_BUTT_SLIDE` -> 1-frame `B` rollout yaw lock (`-113.7° -> -88.4°` due West) -> 1,800u West traversal across Pyramid South Ledge -> SW Pyramid Corner with Fire Fly Guy #3 `(-3400, 1170, -1120)` actively aggroed (`FLY_GUY_ACT_SHOOT_FIRE`, `min_d3=280u`)!** |
| **`us_ssl_s7_bonly_corkbox_respawn_cycle_alt.m64`** | `us_ssl_act1_alt_rng_gt.m64` (Act 1, `0x3c24`, `68,605`) | `73,726` | `5,122f` | `276` | `pos=(4046.1, 49.6, 1072.0)`, `yaw=-143.2°`, `ACT_PUNCHING`, `hp=0x580`, `c=3` | **Full `bhvBreakableBoxSmall` grab -> 90f `ACT_HOLD_IDLE` -> 1-bit `B` throw -> `bhvRespawner` created (`+906f`) -> Goomba redirect + kill (`+1c`) -> `3,007.4u >= 3,000u` excursion -> fresh `bhvBreakableBoxSmall` respawned at `(5900, 51, 3440)`!** |

---

## 2. Key Physics & Route Discoveries (Live US WASM Verified)

### A. `SSL:2` Act-2 Direct SE Pillar → Pyramid Engine (Beating Pannenkoek's Act-4 Tweester Setup by `2.8×` B Presses)
1. **Why Direct Ground-to-Pyramid Climbing Is Blocked:** Parsing `levels/ssl/areas/1/collision.inc.c` confirms the pyramid (`X ∈ [-4095..0], Z ∈ [-3071..1024]`) is surrounded on all sides by `SURFACE_INSTANT_MOVING_QUICKSAND` (`ACT_QUICKSAND_DEATH`, `0x00021312`), except the narrow South Bridge at `X = -2048, Z ∈ [1050..1950]`.
2. **SE Pillar `87°` Fire-Climb Timing Formula:** The SE Pillar `(1789, 1024, 764)` walls are `SURFACE_HARD_NOT_SLIPPERY` with `ny = 0.055` (a floor, not a wall!) and base apron `ny = 0.384`. Because `act_burning_ground()` (`mario_actions_moving.c:1316-1368`) ignores `mario_floor_is_slippery` and runs for `80` frames (`oMarioBurnTimer += 2` until `> 160`, draining `10` HP/f = `0x2d0..0x320` HP total):
   - Catching Fire Fly Guy #2's fireball ~`800–1,000u` NE of the SE Pillar (at `pos ≈ (2668, -92, 386)`, `yaw = -68.4°`, `hp = 0x480`) spends `~40` frames sprinting across the approach + `~35` frames climbing `y = 154 -> 1024`, so **`oMarioBurnTimer` expires right on top of the SE Pillar summit `(1657.9, 1024.0, 743.6)` with Mario alive (`hp = 0x1b0`)** — zero Act-4 Tweester needed!
   - **Critical `ACT_PANTING` (`0x0C400205`) fix:** When `hp <= 0x280`, SM64 replaces `ACT_IDLE` (`0x0C400201`) with `ACT_PANTING` (`0x0C400205`); any 1-bit punch directive MUST treat both identically (`0x0C400205` was also missing from early probes).
3. **SE Pillar → Pyramid Mid-Air `ACT_DIVE` Bounce-Twirl (`209` Valid Solutions):**
   - Punching off the SE Pillar West edge drops Mario toward orbiting Fire Fly Guy #2; pressing `B` in mid-air (`dive_dt ∈ [18..31]`) triggers `ACT_DIVE` -> bounces off Fire Fly Guy #2 into **`ACT_TWIRLING` (`y_peak = 1,283..1,292`)** with full dive forward speed, clearing the entire instant-death moat and landing cleanly on the `y = 256` Pyramid South Ledge (`x ∈ [-1412..-740]`).
   - Sweeping `(wait_top, dive_dt)` unlocks **11 distinct landing yaws** (`-147.4°`, `-113.7°`, `-57.4°`, `-23.7°`, `-12.4°`, `+21.3°`, `+55.1°`, `+88.8°`, `+122.6°`, `+145.1°`, `+178.8°`).
4. **Pyramid South-Face `ACT_BUTT_SLIDE` -> `B` Rollout Yaw Lock & Fire Fly Guy #3 Aggro:**
   - Bouncing on Fire Fly Guy #2 kills it (`obj_check_attacks(&sFlyGuyHitbox, ...)`), so the pyramid fire climb MUST use **Fire Fly Guy #3 `(-3400, 1170, -1120)`** on the West side (or Fire Spitter `(-386, 512, -2228)` on the NE side).
   - Landing at `yaw = -113.7°` (`wait_top = 59, dive_dt = 31`), punching NW onto the `45°` South Face enters `ACT_BUTT_SLIDE` (`0x008C0453`), where yaw sweeps smoothly by `+2.8°/frame` (`-113.7° -> -71.5°`). Pressing `B` on exact slide tick `f = +30` locks **`yaw = -88.4°`**, walking 1,800u due West along the `y = 256` ledge straight to `(-2898.1, 256.0, 587.7)` and actively aggroing Fire Fly Guy #3 (`FLY_GUY_ACT_SHOOT_FIRE = 3`, `min_d3 = 280u`).
5. **Exact Remaining Requirement for Full `SSL:2` Collection (`stars: 60 -> 61`):**
   - On `us_ssl_s2_bonly_pyramid_sw_ffg3_alt.m64`, Mario reaches Fire Fly Guy #3 on the pyramid with `hp = 0x1b0` (`432`), whereas surviving Fire Fly Guy #3's knockback (`-0x200`) + `45°` pyramid `ACT_BURNING_GROUND` climb (`-0x2d0`) into the `y = 1,103` Star 2 cubby requires `hp >= 0x3b0` (direct fire-climb) or `>= 0x5b0` (KB + full 80f burn).
   - Two clean paths close this final HP gap on alternate `rng`/`gt` seeds:
     1. **Act 2 HP boost before SE Pillar:** Collect `+2..3` extra coins (or kill Pokey #1 `+5c -> 0x880`) before the SE Pillar climb, or enter the SE Pillar base without the `-0x200` Fly Guy #2 knockback -> arrives at SW Pyramid Corner with `hp = 0x3b0..0x5b0`!
     2. **Act 4 (`us_ssl_act4_alt_rng_gt.m64`):** Use Act 4 Tweester `(3066, -200, 400)` to drop onto SE Pillar at `hp = 0x880` (zero SE Pillar burn damage) -> arrives at SW Pyramid Corner with full `hp = 0x880`!

### B. `SSL:7` Frame-900 Small Cork Box Double-Trigger & Respawn Cycle
- **Live-confirmed on BOTH `us_ssl_act1_alt_rng_gt.m64` (`rng=0x3c24, gt=68,605`) AND `us_ssl_act4_alt_rng_gt.m64` (`rng=0xeefa, gt=74,569`):**
  - Throwing `bhvBreakableBoxSmall` at `yaw = -10927` (`-60.029°`, `shift = 0.6562u`) triggers **`3` `bhvMovingYellowCoin` + `bhvRespawner` on the EXACT SAME TICK (`dt = +907f`, `oBreakableBoxSmallFramesSinceReleased == 900`)**.
  - Varying 1-bit pre-throw neutral wait `w ∈ [16..20]` produces **`5/5` distinct 3-coin scatter patterns** while preserving the exact Frame-900 double-trigger on both seeds (`~6.15` RNG calls/f).
- **Zero-RAM-edit full respawn excursion:** `us_ssl_s7_bonly_corkbox_respawn_cycle_alt.m64` proves the complete 1-bit grab -> throw -> `bhvRespawner` -> Goomba redirect -> `> 3,000u` excursion -> fresh `bhvBreakableBoxSmall` respawn at `(5900, 51, 3440)`.

---

## 3. Reproducible Tools Added on `neon/ssl-bonly-alt-rng-milestones`
- `venturi/tools/ssl_bonly_s2_pyramid_milestones.py` — Deterministically builds & strict-1-bit audits Milestones 1–3 (`se_pillar_summit`, `pyramid_ledge`, `pyramid_sw_ffg3`) from `us_ssl_act2_alt_rng_gt.m64`.
- `venturi/tools/ssl_bonly_s7_corkbox_cycle.py` — Verifies the Frame-900 double-trigger + 1-bit RNG scatter sweep on both Act 1 and Act 4 alternate seeds, and exports & audits Milestone 4 (`corkbox_respawn_cycle`).

### Verification Commands
```bash
D=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ssl_bonly
python3 tools/venturi_cli.py verify "$D/us_ssl_s2_bonly_se_pillar_summit_alt.m64" --rom us --expect-stars 60
python3 tools/venturi_cli.py verify "$D/us_ssl_s2_bonly_pyramid_ledge_alt.m64" --rom us --expect-stars 60
python3 tools/venturi_cli.py verify "$D/us_ssl_s2_bonly_pyramid_sw_ffg3_alt.m64" --rom us --expect-stars 60
python3 tools/venturi_cli.py verify "$D/us_ssl_s7_bonly_corkbox_respawn_cycle_alt.m64" --rom us --expect-stars 59
```
