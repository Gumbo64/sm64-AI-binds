# SSL B-Only V3: Rollout Horizon Fix + BOnlyStateLane Lens

## Root Cause

`BOnly::PunchAdvance` had a 90-frame horizon and 120u ETA distance threshold.
With the 256u spatial grid, a single punch rollout moved ~40u — never crossing
a cell boundary. All 36,963 punch attempts stayed inside the same 256u spawn
cell (6 total cells after 10 minutes).

## Fixes

### 1. `bonly.rs` — Rollout Horizon (90f → 150..320f)

- Added `horizon: u16` field to `PunchAdvance` (randomized 150..=320 at
  generation time).
- `eta()`: distance threshold 120u → 500u, added time-based fallback so
  rollout terminates at either 500u of travel or `horizon` frames elapsed.
- `gen0_policies()`, `ga_budget()`, `gen0_seeds()`: all use `horizon` instead
  of hardcoded 90.
- Transient actions (`SPAWN_NO_SPIN_AIRBORNE`, `CRAZY_BOX_BOUNCE`, `TWIRLING`,
  `BURNING_GROUND`, knockbacks) are handled by the existing `_ => false` branch
  in the pad overlay — no B press, clean wait-through.

### 2. `BOnlyStateLane` Lens (6v, zero grid)

New lens in `lenses120.rs` preserving rare 1-bit milestones:

| Value | Action State |
|-------|-------------|
| 1 | `ACT_CRAZY_BOX_BOUNCE` (0x08AE) |
| 2 | `ACT_BURNING_GROUND` (0x0449) |
| 3 | `ACT_TWIRLING` (0x08A4) |
| 4 | `ACT_HOLD_IDLE` (0x0207) |
| 5 | Knockbacks (0x0460..0x0465) |
| 6 | `ACT_IN_QUICKSAND` (0x020D) |

100% silent on normal actions (IDLE, PUNCHING, etc.), outside L8A1, and after
SSL:2 (via `silent_if_star` gate). `grid_log2: 0`, no objects required.

### 3. Live WASM Integration Test

`live_desert_traversal` in `ssl_bonly_v2.rs`:
- Boots fresh US WASM from `us_ssl_act2_alt_rng_gt.m64` (f=69,382)
- Chains 3 PunchAdvance rollouts (200f each, 600f total)
- Asserts ≥ 500u displacement crossing ≥ 2 spatial cells of 256u
- Zero stick inputs, zero non-B buttons

## Test Results

- `cargo test -p obrrt-objectives -p objective-scattershot -p venturi --lib`: 287 passed
- `cargo test -p venturi --test ssl_bonly --test ssl_bonly_v2`: 14 passed
- `validate_all_shipped_atlases_have_zero_errors`: 0 errors
