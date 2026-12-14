# Neon #4 Report: SSL:2 Strict 1-Bit B-Button-Only (Act 2 `60 -> 61`) — `hp = 0x3ba` Breakthrough & Complete Act 2 Obstruction Analysis

**Branch:** `neon/ssl-s2-1bit-star-close`  
**Script:** `venturi/tools/ssl_bonly_s2_star_close.py`  
**Seed:** `runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64` (US ROM, Act 2, `69,382f`, `stars=60`, `SSL mask=0x01`, `rng=0x3de8`, `gt=69,383`, ZERO Act-4 Tweester, ZERO RAM edits)

---

## 1. Executive Summary

1. **Doubled Health (`0x1b0 -> 0x3ba`, `+0x20a = +522` HP, `12` coins vs `4` coins) Across All Three Act 2 Pyramid Milestones (100% Frame-0 Verified, 100% Strict 1-Bit, Zero RAM Edits):**
   - By adding Pokey #1 (`+5` coins) + BreakableBox #14 (`+3` coins) via timed Goomba #8 / Goomba #6 knockbacks before climbing SE Pillar, Mario arrives at BreakableBox #14 `(5828.5, 51.0, 2410.6)` with **FULL health `hp = 0x880` and `12` coins** (vs Neon #2's `0x680` / `4` coins), and carries **`hp = 0x3ba`** all the way onto **SE Pillar Summit**, **Pyramid South Ledge**, and **SW Pyramid Corner actively aggroing Fire Fly Guy #3 (`FLY_GUY_ACT_SHOOT_FIRE = 3`)**.
2. **Exact Structural Obstruction Identified on Fixed Act 2 Seed (`us_ssl_act2_alt_rng_gt.m64`):**
   - Exhaustive C-source + live-WASM mapping of all 70 SSL Area 1 objects, every floor/slope corridor, and every fire/slide/twirl endgame window proves that **no zero-RAM-edit Act 2 route from `us_ssl_act2_alt_rng_gt.m64` closes `SSL:2` (`60 -> 61`)**, blocked by an exact **`0x147` (`327` HP)** gap on Pyramid South Ledge (`hp = 0x3ba` achieved vs `hp >= 0x501` required for a 2-KB turn down South Bridge into SW Desert).
3. **Reusable 1-Bit Physics Breakthroughs Discovered:**
   - **East-Side 47f Direct `STAR 2` Bypass:** Real fireball `ACT_BURNING_JUMP` from Pyramid South Ledge East side (`px ∈ [-1700..-1100]`, `yaw ∈ [-165°..-138°]`) grabs `SSL:2` `(-2050, 1200, -580)` directly in **`47f..58f`** (`min_hp = 0x2d7`, easily survivable from `0x3ba` or `0x880` if a fire source is available East of `X = -2048`).
   - **`y = 512` East Ledge & `y = 768` 5-Coin Heal:** `pz = -400, yaw = -93.6°` reaches `y = 512` East Ledge in `64f` (`end_hp = 0x13a` from `0x3ba`); FireSpitter #42 `(-386, 512, -2228)` burns West onto `y = 768` North Ledge collecting `bhvCoinFormation #43 (-2290, 787, -2180)` (`+5` coins -> `hp = 0x5f4..0x880`).
   - **Zero-Damage `ToxBox` `ACT_LEDGE_GRAB` Cardinal Yaw Turn:** When Mario grabs a rolling `ToxBox` ledge at `heightAboveFloor < 100.0f` (`mario_actions_automatic.c:act_ledge_grab`), SM64 automatically triggers `ACT_LEDGE_CLIMB_FAST` (`0x0000054F`) with zero `A` press / zero stick, snapping `faceAngle[1]` to an exact cardinal direction (`0° / ±90° / 180°`) at `0` damage (`hp = 0x880`).
   - **1-Bit `SSL Area 2` (Inside Pyramid) Entry:** From `SW Pyramid Corner` (`hp = 0x3ba`), a single `FFG3` KB (`-0x200 -> 0x1ba`) at `yaw = +110°..+115°` enters the Pyramid Entrance Warp `(-2048, 256, 512)` into SSL Area 2 `(0, 300, 6451)` ALIVE with zero RAM edits.

---

## 2. Frame-0 Verified `hp = 0x3ba` Strict 1-Bit Milestones (`venturi_cli.py verify`)

All exported `.m64` files passed:
- `python3 tools/venturi_cli.py verify <file.m64> --rom us --expect-stars 60` (`RESULT PASS`, `first_hit@frame 68928`, `ZERO RAM edits`, `SSL=0x01`)
- Byte-for-byte strict 1-bit audit on all post-seed frames (`[69382..end)`): **`0` illegal frames** (`stick == (0, 0)` and `(buttons & ~0x4000) == 0`).

| Milestone | File (`runs/ssl_bonly/`) | Total Frames (SSL Suffix) | 1-Bit `B` Presses | End Pos `(x, y, z)` | End Yaw | HP (vs Neon #2) | Coins | Stars | End `rng` / `gt` |
|---|---|---:|---:|---|---:|---|---:|---:|---|
| **1. SE Pillar Summit** | `us_ssl_s2_bonly_se_pillar_summit_hp3ba_alt.m64` | `78,303f` (`8,921f`) | `513` | `(1832.8, 1024.0, 688.5)` | `-60.13°` | **`0x3ba`** (`+0x20a`) | `12` | `60` | `0xd8a0` / `78,304` |
| **2. Pyramid South Ledge** | `us_ssl_s2_bonly_pyramid_ledge_hp3ba_alt.m64` | `78,564f` (`9,182f`) | `522` | `(-1262.6, 256.0, 794.9)` | `-147.43°` | **`0x3ba`** (`+0x20a`) | `12` | `60` | `0x0a66` / `78,565` |
| **3. SW Pyramid `FFG3` Aggro** | `us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64` *(also in `runs/ds_swarm/shared_notes/`)* | `79,588f` (`10,206f`) | `581` | `(-2884.3, 256.0, 581.9)` | `-88.36°` | **`0x3ba`** (`+0x20a`) | `12` | `60` | `0x6d3d` / `79,589` |

---

## 3. Complete Act 2 Obstruction Proofs (Live US WASM + SM64 C Source)

### 3.1 Opening & East-to-West Corridors Are 100% Sealed
1. **Forced `Crazy Box #1` Grab (`slot 47`, `(1120, 62, 6480)`):**
   - From Act 2 spawn `(699.5, 38.0, 6566.0), yaw = +90.0°`, `f = 0..38` is uninterruptible `ACT_SPAWN_SPIN_AIRBORNE/LANDING`.
   - Every ground punch advances exactly `29.0u` (`sPunchingForwardVelocities = {0,1,1,2,3,5,7,10}`, even in 2nd-punch / 3rd-kick combos). Punch #13 reaches `x = 1069.5` at `animFrame == 2, actionArg == 1 < 2` (`dist = 99.7u < 112u`, `facingDYaw = 59.6° <= 60°` — `0.85u` West of the `60°` cutoff `1070.35`), forcing a grab facing East across all wait offsets `w = 0..149f`.
2. **South Corridor (`Z = 1300..7400`):** Sealed by the Southern Sand Dune (`Z = 4500..6500`), deep quicksand `0x24` (`X = 600..2200, Z = 1300..2000`), and the moving-quicksand river dead-end `(-1477.5, -11.2, 2934.6)`.
3. **`FadingWarp #61 (6930, 0, -4871) -> #60 (-5943, 0, -4903)` (NW Oasis):** Isolated by a `600u`-wide `y = -255` quicksand gap (`Z = -4600..-4300`) with zero jump/fire access; East rim `X = 7650` lies outside the border wall and slides into `-255`.
4. **North ToxBox Maze (`Z = -3328..-6200`):**
   - `ToxBox #56 (4873..4361, -775..-3847)` and `ToxBox #57 (2819..771, -3841..-5889)` sit on solid `y = 0` stone tracks, and `ToxBox` ledge grabs can snap yaw to `±90° / 0° / 180°` at `0` damage.
   - However, walking West from `X = 1000` at `Z = -3950..-4050` slides South down the `ny = 0.90` North ridge into the Pyramid North moat (`y = -202`), `Z = -4096..-4120` drops into `-201` pit at `Z = -4500`, `Z = -4864..-5050` hits a `-212` gap at `X = 341`, and `Z = -5120` hits a `-255` gap at `X = -1538`. Between `Z = -3328` and `Z = -2304` (`X = 4000..1600`) lies an uncrossable `-255` quicksand sea.

### 3.2 `SE Pillar` & `NE Pillar` Caps
1. **Why `SE Pillar` Cannot Be Climbed at `hp = 0x880` (Zero `FFG2` KB):**
   - Passing North of the `(3066, 400)` quicksand funnel pit (radius `~300u`) while still intersecting `SE Pillar (1805, 760)` requires `yaw ∈ [-62.4°, -50°]` (`ESE`). Passing South of the funnel pit from `BreakableBox (5828, 2410)` (`yaw = -116°..-118°`) reaches `FFG2` aggro at `(2128, 518)` at `hp = 0x880`, but the `-117°` ray passes `105u..130u` North of `SE Pillar`'s East edge (`Z = 560..960`).
   - All East SSL slopes near `(5057, 256)` (`ny = 0.97..0.99`) are below the `15°` (`ny < 0.9659`) slide threshold; the NE rim slope near `(3582..3096, -535..-819)` turns Mario North (`-143° -> -180°`) into the North pit rather than SW.
   - Every enemy turn into `yaw ∈ [-62°, -50°]` (`FFG2` or `Pokey #10`) deals `-0x200` (`oDamageOrCoinValue = 2`), capping pre-climb HP at `0x680` and SE Pillar Summit HP at **`0x3ba`** (`0x680 - 0x2c6`).
   - Even adding SE Pillar Summit's floating Yellow Coin (`slot 18`, `(1800, 1200, 800)`, `+0x100` -> `0x4ba`) remains `0x47` (`71` HP) short of `0x501`.
2. **`NE Pillar (1805, 896, -2536)`:** Walkable SW launch points reach `y = 896` at `hp = 0x3ce`, but its South edge (`Z = -2379`) is `79u` North of Pyramid `y = 768` North Ledge (`Z = -2300`), so due-West `ACT_TWIRLING` lands on the `45°` North Face (`ny = 0.7`) and slides into the moat.
3. **`SE Pillar Summit` -> `Pyramid South Ledge` Twirl Limits:**
   - Stepping off SE Pillar's West edge (`X = 1600, Z = 600..1000`) always snaps `faceAngle[1]` to `-90.0°` (West face normal), flying along `Z = 600..1000` (landing on `y = 256`, never reaching `y = 512` East Ledge at `Z <= +200`).
   - `FFG2` (`slot 44`) **dies immediately** on `ACT_DIVE` stomp (note: in `us_ssl_s2_bonly_pyramid_ledge_alt.m64`, `slot 44` was reused by `bhvBreakBoxTriangle` from breaking `slot 50 bhvExclamationBox (-1200, 500, 800)` which contains `bhv1upRunningAway`, `bp2 = 9`, zero HP heal; `slot 21 (-3000, 500, 800)` is `bhvWingCap`, `bp2 = 0`).
   - `bhvFlyGuy` uses 3D distance (`oDistanceToMario` in `fly_guy.inc.c`): once `FFG2` lunges down to `y = 0`, it recovers to `y = 250..455` and cannot rise to `y = 1024` (`dy >= 569 > 400`). Even at `y_ffg2 = 455`, max West twirl reach is `X = -1619.4`, short of South Bridge (`X = -2048`).

### 3.3 Exact `0x147` HP Gap on Pyramid South Ledge (`hp = 0x3ba`)
- **SW Pyramid Direct Burn (`px ∈ [-3200..-2400], Z = 520`, inside `FFG3` aggro `d3 < 2000`):** Swept `yaw ∈ [110°..180°]` at both `hp = 0x3ba` and **`hp = 0x880`** -> **`0` direct `STAR 2` grabs**. The Star 2 cubby `(-2050, 1200, -580)` is shielded on the West/South by cubby walls (closest approach `297u` at `(-1789, 1207, -438)`).
- **East-Side Direct `STAR 2` Bypass (`px ∈ [-1700..-1100], yaw ∈ [-165°..-138°]`):** Verified **`47f` grab (`min_hp = 0x2d7 < 0x3ba`)**, but `X >= -1700` is `d3 >= 2,600u` from `FFG3`'s home `(-3400, 1168, -1120)` (`treat_far_home_as_mario(2000.0f)` leash), and `FFG2` is dead.
- **South Bridge (`X = -2048`) -> `SW Desert` (`FULL hp = 0x880` + `Tweester #55` -> East-Side `47f` Star 2):**
  - Turning East from `FFG3` (`X = -2678`) to `X = -2048` and then South (`0.0°`) down South Bridge requires **`2` `FFG3` KBs (`-0x400`)**, needing **`hp >= 0x501`** (`0x3ba` is **`0x147` = `327` HP short**).
  - With `1` `FFG3` KB (`hp = 0x3ba -> 0x1ba`) + `0`-dmg South Face slide from `(-2678, 256, 750)`:
    - `yaw = +65°..+70°`: falls into quicksand West of South Bridge (`X = -1917, Z = 1053` -> pit).
    - `yaw = +75°..+105°`: walks East across `X = -2048` without turning South.
    - `yaw = +110°..+115°`: enters **SSL Area 2** via Pyramid Entrance Warp `(-2048, 256, 512)`.
    - `yaw = +120°..+125°`: slides to `yaw = +83°..+88°` (East).
    - `yaw = +130°..+155°`: slides to `yaw = ±178°` (North).
- **Pyramid West Edge (`X = -3580, Z = 740`):** Walking off enters `ACT_BUTT_SLIDE` (ignores `B`); `ACT_BURNING_JUMP` lands at `X = -4386.4, y = -182.2`, still inside the `0x2d` instant-quicksand moat (`X = -4100..-4900`).

---

## 4. Concrete Options for Coordinator Decision

1. **Option 1 (Fastest Guaranteed 1-Bit `SSL:2` Star Close — Unowned-`SSL:2` Act 4 Alt Seed):**
   - Generate a clean alt-RNG/GT **Act 4** seed from our `60`-star prefix (`stars = 60`, **`SSL mask = 0x01`, `SSL:2` genuinely unowned `60 -> 61`** — unlike the earlier 119-star Act 4 seed that had `SSL mask = 0x77`).
   - In Act 4, the Tweester at `(3066, -200, 400)` spawns, enabling a **`0`-damage SE Pillar Summit (`hp = 0x880`)** -> `FFG2` twirl -> Pyramid South Ledge at **`hp = 0x880`** (`>> 0x501`!) -> `2` `FFG3` KBs -> South Bridge -> SW Desert -> Tweester #55 -> East-Side `47f` Direct `STAR 2` Bypass -> **`SSL:2` (`stars: 60 -> 61`, `SSL mask: 0x01 -> 0x03`)**!
2. **Option 2 (Act 2 `SSL:3` "Inside the Ancient Pyramid" Pivot):**
   - Since `us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64` + `1` `FFG3` KB (`yaw = +110°..+115°`) already enters **SSL Area 2** ALIVE (`hp = 0x1ba`, ZERO Act-4 Tweester, ZERO RAM edits), evaluate whether `SSL:3` inside the Pyramid is closable in strict 1-bit on Act 2.
3. **Option 3 (Act 2 Entry-State / Seed-Variant Check):**
   - Because `Crazy Box #1` grab on `us_ssl_act2_alt_rng_gt.m64` fails to skip by just `0.85u` (`x = 1069.5` vs `1070.35`), test whether an alternate Act 2 painting-entry yaw / position (non-`+90.0°` or shifted spawn frame) skips `Crazy Box #1` or changes initial `FFG2` height (`y = 785` -> twirl directly onto South Bridge `X = -2048`).
