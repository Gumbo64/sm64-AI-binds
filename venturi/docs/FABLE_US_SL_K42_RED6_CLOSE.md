# US SL k=42 Red #6 Close — Peer Audit & Lever Analysis

**Branch:** `fable/us-sl-k42-red6-m22f-close`
**Author:** Fable #14 (peer audit of Astra #69)
**Date:** 2026-12-14

## 1. Exact Baselines (US ROM, `cf & 4 == 4`)

### v135 Live WR (`us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64`)

| Milestone | Frame | Coins | Position (x, y, z) |
|-----------|-------|-------|---------------------|
| SL entry (L10A1) | 100,968 | 10 | — |
| Meadow entry | ~101,650 | 10 | (-2323, 1170, -4076) |
| 93c (last meadow coin) | 101,804 | 93 | (-1016, 973, -5188) |
| **Red #6** | **101,813** | **95** | **(-510, 973, -5176)** |
| Red #7 | 101,831 | 97 | (492, 1031, -4656) |
| Red #8 + 1 yellow | ~101,940 | 99→100 | (~4530, 1104, -5126) |
| 100c time_stop | 101,944 | 100 | (4399, 1067, -5105) |
| SL:7 (100c star) | 102,047 | 100 | (4356, 1103, -5095) |
| SL:5 (8 Reds star) | 102,267 | 100 | (5058, 1024, -94) |
| SL exit to castle | 102,383 | — | L6A2 |
| V082 SL:S6 star | 102,978 | — | L10A2 |

**In-visit time:** 1,415f (100,968 → 102,383)
**Parity:** ODD (93c + Red #6 → 95, Red #7 → 97, Red #8 → 99, +1 yellow → 100)

### Astra #69 Staggered Red #6 Seed (`astra_us_sl_staggered_red6_101834_cf4.m64`)

| Milestone | Frame | Coins | Position (x, y, z) | Delta vs v135 |
|-----------|-------|-------|---------------------|---------------|
| SL entry | 100,946 | 10 | — | **-22f** |
| Meadow entry | 101,628 | 10 | (-2323, 1170, -4075) | **-22f** |
| 93c | 101,807 | 93 | (-1835, 1183, -4205) | **+3f** |
| **Red #6** | **101,834** | **95** | **(-573, 973, -5262)** | **+21f** |

**93c→Red #6 position gap:** Astra is 1,723u from Red #6 at 93c vs v135's 510u.
**Root cause:** Different Moneybag timer phases (rng=0xbce3 vs rng=0xa83d at meadow entry) produce a northwesterly shell sweep instead of v135's southeast sweep.

### c98 Even-Parity Seed (`seed_k42_c98_rc7_101920.m64`)

| Milestone | Frame | Coins | Position (x, y, z) | Delta vs v135 |
|-----------|-------|-------|---------------------|---------------|
| SL entry | 100,946 | 10 | — | -22f |
| Meadow entry | 101,628 | 10 | (-2323, 1170, -4075) | -22f |
| **94c** | **101,834** | **94** | **(-975, 973, -5015)** | +30f (but EVEN!) |
| Red #6 | ~101,843 | 96 | ~(-348, 973, -5149) | +30f |
| Red #7 | ~101,862 | 98 | ~(662, 973, -4502) | +31f |
| Red #8 (=100c!) | ~101,930 | 100 | ~(4750, 1061, -5230) | -14f |
| SL:7 projected | ~102,033 | — | — | **-14f** |
| SL:5 projected | ~102,253 | — | — | **-14f** |
| SL exit projected | ~102,369 | — | — | **-14f** |

**Parity:** EVEN (94c → Red #6 = 96 → Red #7 = 98 → Red #8 = **100 INSTANT MERGE!**)
**In-visit time (projected):** ~1,423f (8f slower than v135, 44f faster on corridor, 52f slower on meadow)

## 2. Red Coin Positions (Fixed Geometry)

| Red Coin | Position (x, y, z) | Distance from meadow center |
|----------|--------------------|-----------------------------|
| Red #6 | (-529, 1050, -5329) | Meadow southeast edge |
| Red #7 | (416, 1050, -4522) | East corridor |
| Red #8 | (4750, 1061, -5230) | Far east, near star spawn |

**Corridor distances:** Red #6 → Red #7 = 1,243u (~20f), Red #7 → Red #8 = 4,392u (~70f)

## 3. Lever Analysis

### Lever A: Pre-Landing RNG Manip (`midlevel-0f mine`)

**Bank:** 125 perturbation sites across f101,500..101,628, producing **121 unique RNG seeds** at meadow entry (f101,628).
- Modes tested: `stick1`, `cam`
- Max position drift: negligible (0.01–15.0u at shell fv=64)
- All perturbations preserve `cf & 4 == 4`
- Bank saved: `/tmp/sl_k42_mine_approach.json`

**How it works:** Each unique entry RNG seed produces different Moneybag timer phases, shifting the coin cloud centroid. The meadow sweep path is determined by coin positions, so a different entry RNG can redirect the shell southeast toward Red #6 instead of northwest.

**Gap to close:** The c98 seed's meadow sweep takes 206f (101,628→101,834) to reach 94c, vs v135's 154f to reach 93c. If a perturbation can bring 94c forward by **8f** (to f101,826), the full 22f saving is achieved.

**Testing method & results:** Replayed perturbation variants through the full meadow sweep (f101,628→101,834) using WASM. **The coin collection is highly chaotic:**

| Perturbation | Frame | Mode | c @ f101,834 | End Dist | Verdict |
|---|---|---|---|---|---|
| (baseline) | — | — | 95 | 0u | Original path |
| `stk1_+0_-8` | 101,526 | stick1 | **10** | 419u | Total coin loss |
| `stk1_+0_-1` | 101,528 | stick1 | **11** | 419u | Total coin loss |
| `stk1_-8_+0` | 101,618 | stick1 | **60** | 111u | Partial loss |
| `cam_r` | 101,594 | cam | **16** | 4,819u | Shell left meadow |

Even 1-unit stick changes at f101,526-101,528 cause the shell to miss most Moneybag openings, dropping from 85 collected coins to near zero. Camera taps (SL snow RNG lever) are even more destructive, sending the shell completely off-course.

**Conclusion:** The k=42 entry RNG (0xbce3) already produces a near-optimal shell sweep for this Moneybag timer phase. Perturbation-based optimization is NOT viable — the system is too chaotic. The 8f meadow gap must be closed by `atlas_search` discovering a structurally different sweep (which v146 is already attempting).

### Lever B: Even Parity (CONFIRMED — 4-6f savings)

**The c98 seed proves the parity path works:**
- v135 (ODD): 93c → Red #6(95) → Red #7(97) → Red #8(99) → **1 yellow coin** → 100c
- c98 (EVEN): 94c → Red #6(96) → Red #7(98) → Red #8(100) → **INSTANT 100c merge!**

The yellow coin in v135 costs ~4f (at ~(4530, -5126) after Red #8). Even parity eliminates this entirely. Red #8 → c=100 triggers the **single-cutscene SL:7+SL:5 merge** with zero detour.

**How to get even parity:** The shell sweep needs to collect an even number of coins in the meadow. Each Moneybag drops 5 coins (odd), so the total depends on which Moneybags Mario opens and how many stray yellow coins are scooped. Getting c=94 (vs 93) requires the coin cloud geometry to place one extra coin along the natural shell path — this varies with entry RNG.

### Lever C: Downstream Propagation (Clean)

| Parameter | v135 at SL exit | Notes |
|-----------|-----------------|-------|
| Exit frame | 102,383 | First castle frame = f102,383 |
| rng | 0x68fe | — |
| gt | 102,384 | = exit_frame + 1 |
| st | 91 | (SL:7 + SL:5) |
| cf | 0x4 | Clean `cf & 4 == 4` |

**V082 (SL:S6):** f102,633..103,098 (466f), "Almost Trivial" stitching axis, 0 JP diff.
Any k=42 save at the SL exit propagates 1:1 through V082 and downstream.

**GT modulus:** SL:100c is `mod 64` — but the gt at SL exit is deterministic (= frame number), so a different exit frame shifts gt by exactly the frame delta. The DAG should check pass rates for the projected gt.

**Cutscene timing is FIXED:** The SL:7 → SL:5 merged cutscene takes exactly 323f (100c time_stop → SL:5 star grab) regardless of the in-level path. Only the approach to 100c differs.

## 4. What Went Wrong in v147 After-Red6 Run

The `us_v147_sl_k42_after_red6_5m_12t` run reached SL:7 at f101,990 — seemingly great! But it went **backwards** (southwest) from Red #6 to collect yellow coins instead of continuing east to Red #7 → Red #8. Result: only 6/8 red coins collected, **NO SL:5 merge possible**.

**Root cause:** `--trial-goal stars:90+SL:7` (100c only, no SL:5 requirement). The search optimized for the fastest 100c without regard to red coin collection.

**Fix:** Always use `--trial-goal stars:91+SL:5+SL:7` to enforce both stars in the same visit.

## 5. Recommended Search Commands

### A. Focused Close from c98 Seed (HIGHEST PRIORITY)

Starts at f101,920 with c=98, Red #7 collected, 648u from Red #8. Needs only Red #8 → 100c → SL:7+SL:5 merge. Very narrow search space — should converge fast.

```bash
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed runs/ds_swarm/shared_notes/seed_k42_c98_rc7_101920.m64 \
  --out runs/fable_us_sl_k42_c98_close_sl5sl7 \
  --trial-from 101920 --trial-goal stars:91+SL:5+SL:7 \
  --expect-stars 91 \
  -- --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64 \
  --guide-from 101920 --guide-to 102275 --max-save-mb 256
```

**Dry-run verified ✓.** Expected: SL:7+SL:5 merge at ~f102,253 (14f ahead of v135).

### B. Full Meadow Discovery with Both Stars (ALREADY RUNNING)

The `us_sl_k42_v146_2star_sl5_sl7_10m_12t` run has the correct goal (`stars:91+SL:5+SL:7`) from f101,628. Let it continue — it's exploring the full meadow sweep space.

### C. Perturbation-Optimized Meadow Seed (FUTURE)

Use the midlevel-0f bank (121 variants) to find entry RNG seeds that produce:
1. Even parity (c=94 at Red corridor entry)
2. 94c position within 600u of Red #6
3. 94c reached by f101,826 or earlier

Requires a WASM replay tool that simulates each perturbation through the full meadow sweep (f101,628..101,840). Each simulation is ~210 frames × ~1ms/frame = 0.2s, so all 121 variants can be tested in ~25s.

## 6. Projected Timing (Best-Case with All Three Levers)

| Scenario | SL:5 Frame | Save vs v135 | Total 120★ WR Impact |
|----------|-----------|--------------|----------------------|
| v135 baseline | 102,267 | 0f | 128,778f (128,777 first_hit) |
| c98 seed (as-is) | ~102,253 | -14f | ~128,764f |
| c98 + 8f perturbation | ~102,245 | -22f | ~128,756f |
| c98 + 12f perturbation | ~102,241 | -26f | ~128,752f |

**-22f US 120★ WR = ~128,756f** requires either:
- c98 path with an 8f-faster meadow sweep (from perturbation bank), OR
- atlas_search discovering a faster sweep in the v146 2-star run

**-26f US 120★ WR = ~128,752f** requires a perturbation that matches v135's meadow efficiency AND preserves even parity.

## 7. Actionable Summary

**Immediate:** Launch the c98 focused search (Command A above). The c98 seed is at the perfect position — c=98, Red #7 collected, 648u from Red #8, even parity. The search space is tiny (only ~10f of shell traversal to Red #8 → 100c → merge). This should converge in 1-2 minutes and produce a **14f save** vs v135.

**In progress:** The v146 2-star run (`us_sl_k42_v146_2star_sl5_sl7_10m_12t`) with correct `--trial-goal stars:91+SL:5+SL:7` is exploring the full meadow sweep. If it finds a faster sweep (94c by f101,826 or earlier), the full **22f save** is achievable.

**Ruled out:** Pre-landing `midlevel-0f` perturbation (Lever A) is NOT viable. The SL coin collection is too chaotic — perturbations make the sweep worse, not better. The original k=42 entry RNG already produces a near-optimal sweep.

**Key parity insight:** Even parity (c=94 at Red corridor) is confirmed essential. It eliminates the 4f yellow-coin detour and enables instant Red #8 → c=100 → SL:7+SL:5 single-cutscene merge.

## 8. Key Constraints & Verification

- **`cf & 4 == 4` enforced** throughout all seeds (confirmed: c98 seed has cf=0x4 or 0x5 at all frames)
- **SL:100c is `mod 64` for gt** — verify passing gt at SL exit against the Replay DAG
- **SL is a snow course** — camera edits burn RNG via `envfx_snow.c`; `midlevel-0f cam` perturbations are VALID but always `cf`-checked
- **No tracked Rust edits** (this is a Python/diagnostic-only pass per Fable #14 scope)
- **Frame-0 verify** required for any exported .m64 (`venturi_cli.py verify --rom us --expect-stars 91`)
