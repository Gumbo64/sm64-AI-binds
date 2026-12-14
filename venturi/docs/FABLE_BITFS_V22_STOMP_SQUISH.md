# BitFS 0xA v22: Stomp-Squish + OOB-Hold Wiring

## Problem

v21 `Tech::SquishCancel` fired 472 tries / 0 completions near Pyramid 1.
Root cause: the (b3) proactive approach branch matched `bhvBitfsTiltingInvertedPyramid`
(Pyramid 1, slot 84) as a squisher within 750u, but horizontal entry into the
steep underside is blocked by `y_M + 160 > ceilHeight`—the ONLY viable path is
the open-air stomp with Bully 27, which requires steep tilt and specific bully
positioning. Without those prerequisites, every attempt was wasted.

## Physics (from Neon #2 WASM proofs)

### DIAG 1: 3-frame open-air stomp (push_mario_out_of_object ceiling bypass)

- Uphill ACT_DIVE toward Bully 27 on Pyramid 1 steep-tilt East rim
- `INT_ATTACK_NOT_FROM_BELOW` stomp: `invincTimer = 0` (not 3)
- `push_mario_out_of_object(m, o, 5.0f)` teleports Mario 115u horizontally,
  IGNORING ceiling height → places him under steep ceiling in 0 A-presses

### DIAG 2: ACT_FREEFALL_LAND OOB-cancel 2-frame hold

- After stomp: Mario enters ACT_FREEFALL_LAND (0x0400_0471)
- Q-step 1 OOB-cancel holds Mario in place for 2 frames (`invincTimer: 2→1→0`)
- Re-bounce multiplier: `STEEP_SQUISH_RELEASE_FACTOR × PERPENDICULAR_RATIO`
  = `4.132 × (53/73) ≈ 3.000×`

### DIAG 3: Q-step 4 PU(0,+36) lift

- Each stomp-squish cycle multiplies bully speed by 3.000×
- Q-step 4 target: `2,359,296 u/f` (9 PUs/qstep, 2× cheaper than Q-step 2)
- `is_pu_friction_hazard()` avoids speed-nudge at `fv/4` multiples of 65536

## v22 Changes

### bullyfst.rs
- `STOMP_PUSH_DIST = 115.0` (bully_r + mario_r + 5.0)
- `STOMP_INVINC_TIMER = 0` (stomp branch, not grounded hit)
- `GROUNDED_HIT_INVINC_COOLDOWN = 2` (2f OOB-hold window)
- `ACT_FREEFALL_LAND = 0x0400_0471`
- `oob_hold_rebounce_speed(bully_fv)` → `bully_fv × 3.0`
- `stomp_squish_cycles_to_qstep4(v0)` → cycle count to reach Q-step 4

### squishcancel.rs
- `stomp_squish_mode(s)` → `Option<StompSquishCtx>`: detects BitFS Pyramid 1
  with steep tilt (`|nx| >= 0.263`) and live Bully 27 within 600u of pyramid
- `near_pyramid1_without_stomp(s)` → `bool`: guards (b3) proactive approach
  from firing near Pyramid 1 when stomp-squish prerequisites aren't met
- New (b5) branch in `applies()`: fires only when stomp-squish is viable
- `stomp_squish_eta(s, ctx)`: approach ETA (walk-to-bully + dive + stomp)
- `stomp_squish_pad(s, ctx, genome)`: steers toward Bully 27, presses B for
  ACT_DIVE when aligned and fast enough, holds neutral during stomp

### Atlas (bitfs_0xa_jp.json)
- Doc strings updated for v22
- `BitFSBullyOobBattery`: added East-rim stomp-squish DynGeo bound directive
  (slot 84, nx=-0.34, nz=-0.42, weight 5)

## Tests

### Unit tests (squishcancel.rs) — 3 new
- `stomp_squish_eligibility_gate`: steep/flat/dead-bully/far-bully cases
- `pyramid1_flat_tilt_blocks_proactive_approach`: 472/0 regression guard
- `stomp_squish_eta_range`: ETA in [15, 90] frames

### Unit tests (bullyfst.rs) — 3 new (from v22 additions)
- `v22_stomp_push_dist_matches_decomp`
- `v22_oob_hold_rebounce_at_diag2_speeds`
- `v22_stomp_squish_speed_chain_to_qstep4`

### Integration tests (bitfs_0xa_v22.rs) — 12 new
- Atlas v22 references, stomp push dist, invincTimer, ACT_FREEFALL_LAND,
  cooldown, rebounce multiplier, rebounce speed, cycle chain, East-rim DynGeo,
  dive_slide action, peak-tilt retention, SquishCancel weight
