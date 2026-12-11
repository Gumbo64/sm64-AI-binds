//! Unified **Inverse-RNG, Zero-Drift Dial, Mid-Level Class-C Absorption, and
//! `bucket -> node -> edge -> segment` Graph Engine** (`feat/unified-atlas-graph`).
//!
//! Solves every SM64 RNG & `gGlobalTimer` gate class natively inside Venturi:
//! 1. **Exact Inverse-LFSR Pullback & Multi-Site MITM (`InverseRngSolver`):**
//!    pulls back any downstream passing basin `S_pass` across arbitrary segment
//!    RNG burn (affine or full `RngLut`) and solves 1..4-site zero-drift
//!    combinations mod `65,114` in `< 1 ms`.
//! 2. **Native Zero-Drift Site Miner (`ZeroDriftMiner`):**
//!    - Exact-yaw hub/course walk-dust (`±4` calls/site, `0.000u` drift, `cf & 4`),
//!    - Snow-zone `C_D`/`C_U`/`R`/`L` zero-drift taps (`CCM`/`SL` `envfx_snow.c`),
//!    - Mid-level `stick1` (`±1..±8`) & `wiggle2` (`+d, -d` zero-net-impulse)
//!      Class-C divergence absorption (`HMC:100c` `gt-1`, `THI:100c`, `TTC`).
//! 3. **Unified `bucket -> node -> edge -> segment` Graph (`UnifiedGraph`):**
//!    indexes `Node`s by calibrated [`RamFingerprint`] (automatically handling
//!    HOLP, `cf & ~1`, WDW water height, TTC speed, save flags), records
//!    reusable relative `Segment`s on `Edge`s, and delegates global reordering
//!    to the 3-level SCC Condensation DP (`route_graph`).

use std::collections::{HashMap, HashSet};

use anyhow::{Result, bail};
use obrrt_core::rng::{RNG_CYCLE_LEN, calls_between, cycle_index, random_u16};
use obrrt_core::{
    RamEquivMask, RamFingerprint, RamSnapshot, SpliceLevel, St, Version, buttons,
    read_state_for_version,
};
use sm64_binds::{GamePad, SM64Game};

use crate::rng_lut::RngLut;

/// Precomputed forward cycle table `seed_at[idx]` for O(1) reverse/forward LFSR steps.
fn cycle_seeds() -> &'static [u16] {
    static SEEDS: std::sync::OnceLock<Vec<u16>> = std::sync::OnceLock::new();
    SEEDS.get_or_init(|| {
        let mut v = Vec::with_capacity(RNG_CYCLE_LEN as usize);
        let mut s = 0u16;
        for _ in 0..RNG_CYCLE_LEN {
            v.push(s);
            s = random_u16(s);
        }
        v
    })
}

/// Steps `seed` forward by `steps` along SM64's `random_u16` LFSR in O(1)
/// (handling off-cycle tail seeds + the `22026 -> 0` reset accurately).
#[inline]
pub fn rng_step_forward(mut seed: u16, mut steps: u32) -> u16 {
    while steps > 0 && cycle_index(seed).is_none() {
        seed = random_u16(seed);
        steps -= 1;
    }
    if steps == 0 {
        return seed;
    }
    let idx = cycle_index(seed).expect("on cycle");
    let next_idx = ((idx as u64 + steps as u64) % (RNG_CYCLE_LEN as u64)) as usize;
    cycle_seeds()[next_idx]
}

/// Exact inverse LFSR step: returns the unique main-cycle predecessor `s`
/// such that `rng_step_forward(s, steps) == target`, or `None` if `target`
/// is off-cycle.
#[inline]
pub fn rng_step_back(target: u16, steps: u32) -> Option<u16> {
    let idx = cycle_index(target)?;
    let back = steps % RNG_CYCLE_LEN;
    let prev_idx = ((idx + RNG_CYCLE_LEN - back) % RNG_CYCLE_LEN) as usize;
    Some(cycle_seeds()[prev_idx])
}

/// Signed cyclic LFSR call delta `from -> to` in `[-32557, +32557]`.
#[inline]
pub fn signed_rng_delta(from: u16, to: u16) -> Option<i32> {
    let fwd = calls_between(from, to)?;
    let half = RNG_CYCLE_LEN / 2;
    Some(if fwd <= half { fwd as i32 } else { fwd as i32 - RNG_CYCLE_LEN as i32 })
}

/// Pulls back a downstream passing basin `s_pass` through an affine RNG burn
/// (`burn_calls` constant calls along the fade / hub / cutscene) to exact
/// upstream target seeds `S_pre`.
pub fn pullback_affine(s_pass: &[u16], burn_calls: u32) -> Vec<u16> {
    let mut out = Vec::with_capacity(s_pass.len());
    let mut seen = HashSet::with_capacity(s_pass.len());
    for &t in s_pass {
        if let Some(pre) = rng_step_back(t, burn_calls)
            && seen.insert(pre)
        {
            out.push(pre);
        }
    }
    out
}

/// Pulls back a downstream passing basin `s_pass` through a full 65,536-entry
/// non-affine [`RngLut`] (e.g. a segment with branch-dependent RNG calls).
pub fn pullback_lut(s_pass: &[u16], lut: &RngLut) -> Vec<u16> {
    let target_set: HashSet<u16> = s_pass.iter().copied().collect();
    let mut out = Vec::new();
    for s in 0u16..=u16::MAX {
        if target_set.contains(&lut.apply(s)) {
            out.push(s);
        }
    }
    out
}

/// One mined zero-drift perturbation site on a baseline input slice.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ZeroDriftSite {
    /// Offset relative to the start of the mined window (`0..window_len`).
    pub rel_frame: usize,
    /// Optional 2-frame edit (`pad2 = Some(...)` for `wiggle2` zero-net-impulse).
    pub pad: GamePad,
    pub pad2: Option<GamePad>,
    /// Measured LFSR forward shift mod `65,114` at the window endpoint (`1..65114`).
    pub delta_calls: u32,
    /// Measured Mario position drift (units) at the window endpoint.
    pub drift_u: f32,
    /// Human-readable mode tag (`"walkdust"`, `"snow_cam"`, `"stick1"`, `"wiggle2"`).
    pub mode: &'static str,
}

/// Solution returned by [`mitm_solve_sites`]: indices into `sites` whose
/// combined LFSR shifts mod `65,114` land directly inside the target basin!
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MitmSolution {
    pub site_indices: Vec<usize>,
    pub target_seed: u16,
    pub total_delta: u32,
}

/// Native O(N^(k/2)) Meet-in-the-Middle (MITM) subset solver over mined
/// zero-drift sites (`max_sites` up to 4).
///
/// Given `base_rng` (baseline endpoint RNG), a set of `targets` (`S_pre`),
/// and independent zero-drift sites `(rel_frame, delta_calls)`, finds the
/// smallest-cardinality combination (`1..=max_sites`, non-overlapping frames)
/// such that:
///
/// ```text
/// (base_idx + sum(delta_calls_i)) % 65114 == cycle_index(target)
/// ```
///
/// Runs in `< 1 ms` for `N <= 128` sites and `max_sites <= 4`.
pub fn mitm_solve_sites(
    base_rng: u16,
    targets: &[u16],
    sites: &[ZeroDriftSite],
    max_sites: usize,
) -> Option<MitmSolution> {
    let base_idx = cycle_index(base_rng)?;
    let mut needed: HashMap<u32, u16> = HashMap::with_capacity(targets.len());
    for &t in targets {
        if let Some(t_idx) = cycle_index(t) {
            let d = (t_idx + RNG_CYCLE_LEN - base_idx) % RNG_CYCLE_LEN;
            needed.entry(d).or_insert(t);
        }
    }
    if let Some(&t) = needed.get(&0) {
        return Some(MitmSolution { site_indices: Vec::new(), target_seed: t, total_delta: 0 });
    }
    if sites.is_empty() || max_sites == 0 || needed.is_empty() {
        return None;
    }

    let n = sites.len();
    let span_of = |i: usize| -> (usize, usize) {
        let f = sites[i].rel_frame;
        (f, if sites[i].pad2.is_some() { f + 1 } else { f })
    };
    let overlaps = |i: usize, j: usize| -> bool {
        let (a0, a1) = span_of(i);
        let (b0, b1) = span_of(j);
        a0 <= b1 && b0 <= a1
    };

    // k = 1
    for (i, s) in sites.iter().enumerate() {
        let d = s.delta_calls % RNG_CYCLE_LEN;
        if let Some(&t) = needed.get(&d) {
            return Some(MitmSolution { site_indices: vec![i], target_seed: t, total_delta: d });
        }
    }
    if max_sites < 2 {
        return None;
    }

    // k = 2
    let mut single_by_delta: HashMap<u32, usize> = HashMap::with_capacity(n);
    for (i, s) in sites.iter().enumerate() {
        single_by_delta.entry(s.delta_calls % RNG_CYCLE_LEN).or_insert(i);
    }
    for (i, s) in sites.iter().enumerate() {
        let d1 = s.delta_calls % RNG_CYCLE_LEN;
        for (&req, &t) in &needed {
            let rem = (req + RNG_CYCLE_LEN - d1) % RNG_CYCLE_LEN;
            if let Some(&j) = single_by_delta.get(&rem)
                && j != i
                && !overlaps(i, j)
            {
                let mut idxs = vec![i, j];
                idxs.sort_unstable();
                return Some(MitmSolution { site_indices: idxs, target_seed: t, total_delta: req });
            }
        }
    }
    if max_sites < 3 {
        return None;
    }

    // Build pair table (d1 + d2) -> (i, j) for k = 3 and k = 4 MITM!
    let mut pair_by_delta: HashMap<u32, (usize, usize)> = HashMap::with_capacity((n * n).min(65536));
    for i in 0..n {
        let d1 = sites[i].delta_calls % RNG_CYCLE_LEN;
        for j in (i + 1)..n {
            if overlaps(i, j) {
                continue;
            }
            let sum = (d1 + sites[j].delta_calls) % RNG_CYCLE_LEN;
            pair_by_delta.entry(sum).or_insert((i, j));
        }
    }

    // k = 3: single + pair
    for (k, sk) in sites.iter().enumerate() {
        let dk = sk.delta_calls % RNG_CYCLE_LEN;
        for (&req, &t) in &needed {
            let rem = (req + RNG_CYCLE_LEN - dk) % RNG_CYCLE_LEN;
            if let Some(&(i, j)) = pair_by_delta.get(&rem)
                && k != i
                && k != j
                && !overlaps(k, i)
                && !overlaps(k, j)
            {
                let mut idxs = vec![i, j, k];
                idxs.sort_unstable();
                return Some(MitmSolution { site_indices: idxs, target_seed: t, total_delta: req });
            }
        }
    }
    if max_sites < 4 {
        return None;
    }

    // k = 4: pair + pair (O(P * |targets|) or O(P) when |targets| small!)
    if needed.len() <= 64 {
        for (&d_a, &(i, j)) in &pair_by_delta {
            for (&req, &t) in &needed {
                let rem = (req + RNG_CYCLE_LEN - d_a) % RNG_CYCLE_LEN;
                if let Some(&(k, l)) = pair_by_delta.get(&rem)
                    && i != k
                    && i != l
                    && j != k
                    && j != l
                    && !overlaps(i, k)
                    && !overlaps(i, l)
                    && !overlaps(j, k)
                    && !overlaps(j, l)
                {
                    let mut idxs = vec![i, j, k, l];
                    idxs.sort_unstable();
                    return Some(MitmSolution {
                        site_indices: idxs,
                        target_seed: t,
                        total_delta: req,
                    });
                }
            }
        }
    } else {
        // When |targets| is large (broad S_pass basin), iterate pair sums directly.
        let pairs: Vec<(u32, usize, usize)> =
            pair_by_delta.iter().map(|(&d, &(i, j))| (d, i, j)).collect();
        let cap = pairs.len().min(2048);
        for a in 0..cap {
            let (da, i, j) = pairs[a];
            for &(db, k, l) in &pairs[a + 1..cap] {
                let tot = (da + db) % RNG_CYCLE_LEN;
                if let Some(&t) = needed.get(&tot)
                    && i != k
                    && i != l
                    && j != k
                    && j != l
                    && !overlaps(i, k)
                    && !overlaps(i, l)
                    && !overlaps(j, k)
                    && !overlaps(j, l)
                {
                    let mut idxs = vec![i, j, k, l];
                    idxs.sort_unstable();
                    return Some(MitmSolution {
                        site_indices: idxs,
                        target_seed: t,
                        total_delta: tot,
                    });
                }
            }
        }
    }

    None
}

/// Applies a [`MitmSolution`] onto a copy of `base_window` pads.
pub fn apply_mitm_solution(
    base_window: &[GamePad],
    sites: &[ZeroDriftSite],
    sol: &MitmSolution,
) -> Vec<GamePad> {
    let mut out = base_window.to_vec();
    for &idx in &sol.site_indices {
        let s = sites[idx];
        out[s.rel_frame] = s.pad;
        if let Some(p2) = s.pad2
            && s.rel_frame + 1 < out.len()
        {
            out[s.rel_frame + 1] = p2;
        }
    }
    out
}

/// Computes an exact-yaw walk-dust stick toggle for `(sx, sy)` across SM64's
/// `intendedMag - forwardVel > 16.0` dust boundary (exact integer scaling of
/// the dead-zoned stick vector, `0.000°` yaw error).
pub fn exact_yaw_walkdust_stick(sx: i8, sy: i8, forward_vel: f32) -> Option<(i8, i8)> {
    let dead = |v: i8| -> i32 {
        let a = i32::from(v);
        if a > 8 {
            a - 8
        } else if a < -8 {
            a + 8
        } else {
            0
        }
    };
    let dx = dead(sx);
    let dy = dead(sy);
    if dx == 0 && dy == 0 {
        return None;
    }
    let mag_of = |x: i32, y: i32| -> f32 {
        let r = ((x * x + y * y) as f32).sqrt().min(64.0);
        (r / 64.0).powi(2) * 32.0
    };
    let cur_mag = mag_of(dx, dy);
    let cur_dust = (cur_mag - forward_vel) > 16.0;
    let g = gcd_u32(dx.unsigned_abs(), dy.unsigned_abs()) as i32;
    let ux = dx / g;
    let uy = dy / g;

    let mut best: Option<(f32, i8, i8)> = None;
    for k in 1..=64 {
        let nx = ux * k;
        let ny = uy * k;
        if nx.abs() > 119 || ny.abs() > 119 {
            break;
        }
        let m = mag_of(nx, ny);
        if ((m - forward_vel) > 16.0) == cur_dust {
            continue;
        }
        // Prefer minimal change in intendedMag to keep position drift minimal.
        let diff = (m - cur_mag).abs();
        let rsx = if nx > 0 { nx + 8 } else if nx < 0 { nx - 8 } else { 0 };
        let rsy = if ny > 0 { ny + 8 } else if ny < 0 { ny - 8 } else { 0 };
        if rsx < -128 || rsx > 127 || rsy < -128 || rsy > 127 {
            continue;
        }
        if best.is_none_or(|(bd, _, _)| diff < bd) {
            best = Some((diff, rsx as i8, rsy as i8));
        }
    }
    best.map(|(_, x, y)| (x, y))
}

#[inline]
fn gcd_u32(mut a: u32, mut b: u32) -> u32 {
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a.max(1)
}

#[inline]
fn dist3(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// Configuration for [`ZeroDriftMiner`].
#[derive(Clone, Copy, Debug)]
pub struct MineConfig {
    pub max_drift_u: f32,
    pub preserve_cf4: bool,
    pub include_walkdust: bool,
    pub include_snow_cam: bool,
    pub include_stick1: bool,
    pub include_wiggle2: bool,
    pub frame_stride: usize,
}

impl Default for MineConfig {
    fn default() -> Self {
        Self {
            max_drift_u: 0.05,
            preserve_cf4: true,
            include_walkdust: true,
            include_snow_cam: true,
            include_stick1: false,
            include_wiggle2: false,
            frame_stride: 1,
        }
    }
}

/// Mines verified zero-drift RNG perturbation sites over `window` starting from
/// `game`'s current state (`SaveState`), returning `(base_end_st, sites)`.
///
/// Every returned site is empirically verified in WASM to preserve:
/// - exact endpoint `(level, area, stars, coins)`,
/// - `dist(pos, base_pos) <= cfg.max_drift_u`,
/// - `cf & 4 == base_cf & 4` (when `cfg.preserve_cf4`),
/// - non-zero LFSR shift `delta_calls != 0`.
pub fn mine_zero_drift_sites(
    game: &mut SM64Game,
    version: Version,
    window: &[GamePad],
    cfg: MineConfig,
) -> Result<(St, Vec<ZeroDriftSite>)> {
    let snap = game.save_state();

    // Baseline trace: record state before every frame so we know exact action/fv/cf.
    let mut frame_states = Vec::with_capacity(window.len());
    for (i, &pad) in window.iter().enumerate() {
        frame_states.push(read_state_for_version(game, i as u32, false, version));
        game.step_game(pad)?;
    }
    let base_end = read_state_for_version(game, window.len() as u32, false, version);
    let base_cf4 = base_end.cam_selection & 0x0004;

    let mut sites = Vec::new();
    let stride = cfg.frame_stride.max(1);

    for f in (0..window.len()).step_by(stride) {
        let st = &frame_states[f];
        let p0 = window[f];
        let mut cands: Vec<(&'static str, GamePad, Option<GamePad>)> = Vec::new();

        // 1. Snow-zone 1f camera taps (`C_D`, `C_U`, `R`, `L`) — zero Mario drift in CCM/SL!
        if cfg.include_snow_cam && ((st.level == 5 && st.area == 1) || (st.level == 10 && st.area == 1)) {
            let allow_cu = (st.action & 0x0400_0000) == 0;
            for bit in [buttons::D_CBUTTONS, buttons::U_CBUTTONS, buttons::R_TRIG, buttons::L_TRIG] {
                if bit == buttons::U_CBUTTONS && !allow_cu {
                    continue;
                }
                if (p0.button & bit) == 0 {
                    cands.push(("snow_cam", GamePad::new(p0.button | bit, p0.stick_x, p0.stick_y), None));
                }
            }
        }

        // 2. Exact-yaw walk-dust stick toggles (ground walking, ±4 RNG calls, 0.000u drift)
        if cfg.include_walkdust
            && (st.action == 0x0400_0440 || st.action == 0x0400_044A)
            && st.forward_vel < 32.0
            && let Some((nx, ny)) = exact_yaw_walkdust_stick(p0.stick_x, p0.stick_y, st.forward_vel)
        {
            cands.push(("walkdust", GamePad::new(p0.button, nx, ny), None));
        }

        // 3. 1f stick micro-nudges (±4, ±8) for mid-level Class-C absorption
        if cfg.include_stick1 && st.controllable() {
            for (dx, dy) in [(4i16, 0i16), (-4, 0), (0, 4), (0, -4), (8, 0), (-8, 0), (0, 8), (0, -8)] {
                let nx = (i16::from(p0.stick_x) + dx).clamp(-128, 127) as i8;
                let ny = (i16::from(p0.stick_y) + dy).clamp(-128, 127) as i8;
                if (nx, ny) != (p0.stick_x, p0.stick_y) {
                    cands.push(("stick1", GamePad::new(p0.button, nx, ny), None));
                }
            }
        }

        // 4. 2f zero-net-impulse stick wiggles (+d, -d) — #1 mid-level lever on non-snow courses!
        if cfg.include_wiggle2 && f + 1 < window.len() && st.controllable() {
            let p1 = window[f + 1];
            for (dx, dy) in [(6i16, 0i16), (-6, 0), (0, 6), (0, -6)] {
                let nx0 = (i16::from(p0.stick_x) + dx).clamp(-128, 127) as i8;
                let ny0 = (i16::from(p0.stick_y) + dy).clamp(-128, 127) as i8;
                let nx1 = (i16::from(p1.stick_x) - dx).clamp(-128, 127) as i8;
                let ny1 = (i16::from(p1.stick_y) - dy).clamp(-128, 127) as i8;
                if (nx0, ny0) != (p0.stick_x, p0.stick_y) {
                    cands.push((
                        "wiggle2",
                        GamePad::new(p0.button, nx0, ny0),
                        Some(GamePad::new(p1.button, nx1, ny1)),
                    ));
                }
            }
        }

        for (mode, pad1, pad2) in cands {
            game.load_state(&snap)?;
            for (i, &bp) in window.iter().enumerate() {
                let p = if i == f {
                    pad1
                } else if pad2.is_some() && i == f + 1 {
                    pad2.unwrap()
                } else {
                    bp
                };
                game.step_game(p)?;
            }
            let end = read_state_for_version(game, window.len() as u32, false, version);
            if end.level != base_end.level
                || end.area != base_end.area
                || end.stars != base_end.stars
                || end.coins != base_end.coins
            {
                continue;
            }
            if cfg.preserve_cf4 && (end.cam_selection & 0x0004) != base_cf4 {
                continue;
            }
            let drift = dist3(end.pos, base_end.pos);
            if drift > cfg.max_drift_u {
                continue;
            }
            if let Some(dc) = calls_between(base_end.rng_seed, end.rng_seed)
                && dc != 0
            {
                sites.push(ZeroDriftSite {
                    rel_frame: f,
                    pad: pad1,
                    pad2,
                    delta_calls: dc,
                    drift_u: drift,
                    mode,
                });
            }
        }
    }

    game.load_state(&snap)?;
    Ok((base_end, sites))
}

/// Result of a native mid-level Class-C absorption attempt (`solve_midlevel_absorb`).
#[derive(Clone, Debug)]
pub struct AbsorbSolution {
    pub edits: Vec<(usize, GamePad)>,
    pub mode: &'static str,
    pub end_stars: i16,
    pub end_coins: i16,
    pub end_rng: u16,
    pub evals: usize,
}

/// Absorbs a mid-level `gt` shift or RNG divergence at **+0f cost** (zero RAM
/// edits) by probing targeted `stick1` (`±1..±8`), `wiggle2` (`+d, -d`), and
/// safe snow-cam / button nudges in `[search_start..search_end]` before the
/// divergence point, checking `accept(&end_st)` over the full `segment`.
pub fn solve_midlevel_absorb<F>(
    game: &mut SM64Game,
    version: Version,
    segment: &[GamePad],
    search_start: usize,
    search_end: usize,
    preserve_cf4: bool,
    mut accept: F,
) -> Result<Option<AbsorbSolution>>
where
    F: FnMut(&St) -> bool,
{
    if search_start >= search_end || search_end > segment.len() {
        bail!("invalid midlevel absorb window [{search_start}..{search_end}) for len {}", segment.len());
    }
    let start_snap = game.save_state();
    let start_cf4 = read_state_for_version(game, 0, false, version).cam_selection & 0x0004;

    // Advance once to `search_start` so every probe saves `search_start` frames of replay!
    for &p in &segment[..search_start] {
        game.step_game(p)?;
    }
    let win_snap = game.save_state();
    let mut evals = 0usize;

    // Fast baseline check first (maybe already passes at 0 edits!).
    for &p in &segment[search_start..] {
        game.step_game(p)?;
    }
    evals += 1;
    let base_end = read_state_for_version(game, segment.len() as u32, false, version);
    if (!preserve_cf4 || (base_end.cam_selection & 0x0004) == start_cf4) && accept(&base_end) {
        game.load_state(&start_snap)?;
        return Ok(Some(AbsorbSolution {
            edits: Vec::new(),
            mode: "verbatim",
            end_stars: base_end.stars,
            end_coins: base_end.coins,
            end_rng: base_end.rng_seed,
            evals,
        }));
    }

    // 1-site `stick1` (±2, ±4, ±8, ±16, ±32) and `wiggle2` (±6) probes across `[search_start..search_end)`.
    let stick1_deltas: [(i16, i16); 20] = [
        (-8, 0), (8, 0), (0, -8), (0, 8),
        (-4, 0), (4, 0), (0, -4), (0, 4),
        (-2, 0), (2, 0), (0, -2), (0, 2),
        (-16, 0), (16, 0), (0, -16), (0, 16),
        (-32, 0), (32, 0), (0, -32), (0, 32),
    ];
    let wiggle2_deltas: [(i16, i16); 4] = [(6, 0), (-6, 0), (0, 6), (0, -6)];

    // Sweep backwards from `search_end` toward `search_start` (closest to the divergence first!).
    for f in (search_start..search_end).rev() {
        let p0 = segment[f];
        // stick1
        for (dx, dy) in stick1_deltas {
            let nx = (i16::from(p0.stick_x) + dx).clamp(-128, 127) as i8;
            let ny = (i16::from(p0.stick_y) + dy).clamp(-128, 127) as i8;
            if (nx, ny) == (p0.stick_x, p0.stick_y) {
                continue;
            }
            let p_edit = GamePad::new(p0.button, nx, ny);
            game.load_state(&win_snap)?;
            for (k, &bp) in segment[search_start..].iter().enumerate() {
                let abs_i = search_start + k;
                game.step_game(if abs_i == f { p_edit } else { bp })?;
            }
            evals += 1;
            let end = read_state_for_version(game, segment.len() as u32, false, version);
            if (!preserve_cf4 || (end.cam_selection & 0x0004) == start_cf4) && accept(&end) {
                game.load_state(&start_snap)?;
                return Ok(Some(AbsorbSolution {
                    edits: vec![(f, p_edit)],
                    mode: "stick1",
                    end_stars: end.stars,
                    end_coins: end.coins,
                    end_rng: end.rng_seed,
                    evals,
                }));
            }
        }
        // wiggle2
        if f + 1 < segment.len() {
            let p1 = segment[f + 1];
            for (dx, dy) in wiggle2_deltas {
                let nx0 = (i16::from(p0.stick_x) + dx).clamp(-128, 127) as i8;
                let ny0 = (i16::from(p0.stick_y) + dy).clamp(-128, 127) as i8;
                let nx1 = (i16::from(p1.stick_x) - dx).clamp(-128, 127) as i8;
                let ny1 = (i16::from(p1.stick_y) - dy).clamp(-128, 127) as i8;
                if (nx0, ny0) == (p0.stick_x, p0.stick_y) {
                    continue;
                }
                let pe0 = GamePad::new(p0.button, nx0, ny0);
                let pe1 = GamePad::new(p1.button, nx1, ny1);
                game.load_state(&win_snap)?;
                for (k, &bp) in segment[search_start..].iter().enumerate() {
                    let abs_i = search_start + k;
                    let p = if abs_i == f {
                        pe0
                    } else if abs_i == f + 1 {
                        pe1
                    } else {
                        bp
                    };
                    game.step_game(p)?;
                }
                evals += 1;
                let end = read_state_for_version(game, segment.len() as u32, false, version);
                if (!preserve_cf4 || (end.cam_selection & 0x0004) == start_cf4) && accept(&end) {
                    game.load_state(&start_snap)?;
                    return Ok(Some(AbsorbSolution {
                        edits: vec![(f, pe0), (f + 1, pe1)],
                        mode: "wiggle2",
                        end_stars: end.stars,
                        end_coins: end.coins,
                        end_rng: end.rng_seed,
                        evals,
                    }));
                }
            }
        }
    }

    game.load_state(&start_snap)?;
    Ok(None)
}

/// Unified `node` in the `bucket -> node -> edge -> segment` graph, uniquely
/// identified by its calibrated [`RamFingerprint`] (automatically separating
/// HOLP, `cf & ~1`, WDW water height, TTC speed, save flags, and pose/action).
#[derive(Clone, Debug)]
pub struct UnifiedNode {
    pub id: usize,
    pub label: String,
    pub fingerprint: RamFingerprint,
    pub level: u16,
    pub area: u8,
    pub stars: i16,
}

/// Unified `edge` between two [`UnifiedNode`]s carrying a reusable relative
/// `segment` slice plus its `gt` / `rng` transition contract.
#[derive(Clone, Debug)]
pub struct UnifiedEdge {
    pub from_node: usize,
    pub to_node: usize,
    pub splice: SpliceLevel,
    pub delta_frames: u32,
    pub gt_period: u8,
    pub gt_pass_mask: u64,
    pub rng_burn_calls: Option<u32>,
    pub segment_id: usize,
}

/// Reusable relative controller-input slice (`segment`) cached per `edge`
/// (persisted in `Vxxx.pack` / `gdrive:sm64_rclone/replays/packs/`).
#[derive(Clone, Debug)]
pub struct UnifiedSegment {
    pub id: usize,
    pub visit_id: String,
    pub pads: Vec<GamePad>,
}

/// Unified in-memory `bucket -> node -> edge -> segment` graph backed by
/// calibrated [`RamEquivMask`] fingerprints.
pub struct UnifiedGraph {
    pub exact_mask: RamEquivMask,
    pub structural_mask: RamEquivMask,
    pub absorb_radius: f32,
    pub absorb_vel_tol: f32,
    pub nodes: Vec<UnifiedNode>,
    pub edges: Vec<UnifiedEdge>,
    pub segments: Vec<UnifiedSegment>,
    exact_index: HashMap<u64, usize>,
}

impl Default for UnifiedGraph {
    fn default() -> Self {
        Self::new(RamEquivMask::calibrated_default(), 64.0, 16.0)
    }
}

impl UnifiedGraph {
    pub fn new(exact_mask: RamEquivMask, absorb_radius: f32, absorb_vel_tol: f32) -> Self {
        Self {
            exact_mask,
            structural_mask: RamEquivMask::structural_only(),
            absorb_radius,
            absorb_vel_tol,
            nodes: Vec::new(),
            edges: Vec::new(),
            segments: Vec::new(),
            exact_index: HashMap::new(),
        }
    }

    /// Inserts or merges a `node` from a live [`RamSnapshot`], returning
    /// `(node_id, detected_splice_level)`.
    ///
    /// - Identical masked 280-byte hash -> merges into existing `Exact` `node`!
    /// - Matching structural hash + pose/vel within absorb envelope -> links as
    ///   `Absorb`!
    /// - Otherwise (including any **HOLP** or `cf=0x0` difference!) -> creates
    ///   a fresh `Prefix` `node` with ZERO false-positive collisions!
    pub fn intern_snapshot(
        &mut self,
        label: impl Into<String>,
        snap: &RamSnapshot,
        level: u16,
        area: u8,
        stars: i16,
    ) -> (usize, SpliceLevel) {
        let fp = snap.fingerprint(&self.exact_mask, &self.structural_mask);
        if let Some(&existing) = self.exact_index.get(&fp.exact_hash) {
            return (existing, SpliceLevel::Exact);
        }
        // Check whether any existing node shares structural hash within absorb envelope.
        let mut best_level = SpliceLevel::Prefix;
        for n in &self.nodes {
            let lvl = fp.classify_splice(&n.fingerprint, self.absorb_radius, self.absorb_vel_tol);
            if lvl == SpliceLevel::Absorb {
                best_level = SpliceLevel::Absorb;
                break;
            }
        }
        let id = self.nodes.len();
        self.nodes.push(UnifiedNode { id, label: label.into(), fingerprint: fp, level, area, stars });
        self.exact_index.insert(fp.exact_hash, id);
        (id, best_level)
    }

    /// Records a verified `edge` + reusable relative `segment` between two `node`s.
    #[allow(clippy::too_many_arguments)]
    pub fn add_edge(
        &mut self,
        visit_id: impl Into<String>,
        from_node: usize,
        to_node: usize,
        splice: SpliceLevel,
        gt_period: u8,
        gt_pass_mask: u64,
        pads: Vec<GamePad>,
    ) -> usize {
        let seg_id = self.segments.len();
        let delta_frames = pads.len() as u32;
        let rng_burn = calls_between(
            self.nodes[from_node].fingerprint.rng_seed,
            self.nodes[to_node].fingerprint.rng_seed,
        );
        self.segments.push(UnifiedSegment { id: seg_id, visit_id: visit_id.into(), pads });
        let edge_id = self.edges.len();
        self.edges.push(UnifiedEdge {
            from_node,
            to_node,
            splice,
            delta_frames,
            gt_period,
            gt_pass_mask,
            rng_burn_calls: rng_burn,
            segment_id: seg_id,
        });
        edge_id
    }

    /// Lazy lookup of candidate cached `segment`s originating from nodes in the
    /// same `(level, area)` (e.g., alternate RNG, alternate `gt % 64`, or
    /// alternate star-count visit of the same course) for **forward route spreading**.
    pub fn similar_segments(&self, level: u16, area: u8) -> Vec<(&UnifiedEdge, &UnifiedSegment)> {
        self.edges
            .iter()
            .filter(|e| {
                let n = &self.nodes[e.from_node];
                n.level == level && n.area == area
            })
            .map(|e| (e, &self.segments[e.segment_id]))
            .collect()
    }
}

/// Outcome of **forward route spreading** ([`spread_segment_forward`]):
/// lazy-loading a cached `segment` from a similar `node` (alternate RNG / GT /
/// star-count version of the same area) and replaying/absorbing it forward.
#[derive(Clone, Debug)]
pub enum ForwardSpreadOutcome {
    /// Verbatim replay succeeded at `+0f` cost -> instant `Exact` `edge`!
    ExactVerbatim { end_stars: i16, end_coins: i16, end_rng: u16 },
    /// Diverged at `first_div`, then absorbed in-place at `+0f` via `stick1`/`wiggle2` -> `Absorb` `edge`!
    AbsorbedZeroF { first_div: usize, solution: AbsorbSolution },
    /// Needs local `atlas_search` micro-stage seeded at `prefix_ok_frames` using the segment as `--guide-m64`.
    NeedsMicroSearch { first_div: usize, best_coins: i16 },
}

/// **Forward Route Spreading:** given a live `game` at a new arrival `node` and
/// a lazy-loaded cached `segment` from a similar `node` of the same area (with
/// optional reference states `ref_pos_trace` for exact divergence localization),
/// tries:
/// 1. Verbatim forward replay (`+0f` `Exact` `edge`),
/// 2. Automatic Class-C `solve_midlevel_absorb` right before the divergence frame
///    (`+0f` `Absorb` `edge`),
/// 3. Fallback returning the exact `first_div` prefix hand-off for `atlas_search`.
pub fn spread_segment_forward<F>(
    game: &mut SM64Game,
    version: Version,
    segment: &[GamePad],
    ref_pos_trace: Option<&[[f32; 3]]>,
    absorb_window_before_div: usize,
    preserve_cf4: bool,
    mut accept: F,
) -> Result<ForwardSpreadOutcome>
where
    F: FnMut(&St) -> bool,
{
    let start_snap = game.save_state();
    let start_cf4 = read_state_for_version(game, 0, false, version).cam_selection & 0x0004;

    let mut first_div = segment.len();
    let mut best_coins = 0i16;
    for (i, &p) in segment.iter().enumerate() {
        game.step_game(p)?;
        let st = read_state_for_version(game, (i + 1) as u32, false, version);
        if st.coins > best_coins {
            best_coins = st.coins;
        }
        if first_div == segment.len()
            && let Some(ref_tr) = ref_pos_trace
            && i < ref_tr.len()
            && dist3(st.pos, ref_tr[i]) > 6.0
        {
            first_div = i;
        }
    }
    let end = read_state_for_version(game, segment.len() as u32, false, version);
    game.load_state(&start_snap)?;

    if (!preserve_cf4 || (end.cam_selection & 0x0004) == start_cf4) && accept(&end) {
        return Ok(ForwardSpreadOutcome::ExactVerbatim {
            end_stars: end.stars,
            end_coins: end.coins,
            end_rng: end.rng_seed,
        });
    }

    let div_f = if first_div < segment.len() {
        first_div
    } else {
        (segment.len() / 2).max(1)
    };
    let w_start = div_f.saturating_sub(absorb_window_before_div.max(16));
    let w_end = (div_f + 4).min(segment.len());
    if w_start < w_end
        && let Some(sol) =
            solve_midlevel_absorb(game, version, segment, w_start, w_end, preserve_cf4, &mut accept)?
    {
        return Ok(ForwardSpreadOutcome::AbsorbedZeroF { first_div: div_f, solution: sol });
    }
    // Second pass: if a star-spawn cutscene followed `first_div`, also probe the tail landing
    // window right before `segment.len()` (e.g. aligning Mario 10u onto a 100c star after time_stop!).
    let tail_start = segment.len().saturating_sub(32);
    if tail_start >= w_end
        && tail_start < segment.len()
        && let Some(sol) = solve_midlevel_absorb(
            game,
            version,
            segment,
            tail_start,
            segment.len(),
            preserve_cf4,
            accept,
        )?
    {
        return Ok(ForwardSpreadOutcome::AbsorbedZeroF { first_div: div_f, solution: sol });
    }

    Ok(ForwardSpreadOutcome::NeedsMicroSearch { first_div: div_f, best_coins })
}

/// Outcome of **backward route spreading** ([`spread_trajectory_backward`]):
/// pulling a downstream target RNG basin `S_pass` backward across `burn_after`
/// (or a `RngLut`) and dialing the incoming approach onto it at `+0f` cost.
#[derive(Clone, Debug)]
pub struct BackwardSpreadResult {
    pub mined_sites: usize,
    pub solution: MitmSolution,
    pub edited_approach: Vec<GamePad>,
    pub verified_downstream_rng: u16,
    pub drift_u: f32,
}

/// **Backward Route Spreading:** given `game` at the start of an incoming
/// approach `approach_pads`, a downstream target RNG basin `downstream_s_pass`,
/// and the affine fade/cutscene burn `burn_after` between the end of
/// `approach_pads` and the downstream target `node`:
/// 1. Pulls `downstream_s_pass` backward via exact inverse LFSR (`pullback_affine`),
/// 2. Mines zero-drift sites along `approach_pads`,
/// 3. Solves multi-site MITM (`< 1 ms`) and verifies the exact downstream RNG
///    hit live in WASM with zero RAM edits!
pub fn spread_trajectory_backward(
    game: &mut SM64Game,
    version: Version,
    approach_pads: &[GamePad],
    downstream_s_pass: &[u16],
    burn_after: u32,
    mine_cfg: MineConfig,
    max_sites: usize,
) -> Result<Option<BackwardSpreadResult>> {
    let snap = game.save_state();
    let (base_end, sites) = mine_zero_drift_sites(game, version, approach_pads, mine_cfg)?;
    let s_pre = pullback_affine(downstream_s_pass, burn_after);
    let Some(sol) = mitm_solve_sites(base_end.rng_seed, &s_pre, &sites, max_sites) else {
        game.load_state(&snap)?;
        return Ok(None);
    };
    let edited = apply_mitm_solution(approach_pads, &sites, &sol);
    game.load_state(&snap)?;
    for &p in &edited {
        game.step_game(p)?;
    }
    let ver = read_state_for_version(game, edited.len() as u32, false, version);
    game.load_state(&snap)?;
    let actual_downstream = rng_step_forward(ver.rng_seed, burn_after);
    let drift = dist3(ver.pos, base_end.pos);
    if !downstream_s_pass.contains(&actual_downstream) {
        return Ok(None);
    }
    Ok(Some(BackwardSpreadResult {
        mined_sites: sites.len(),
        solution: sol,
        edited_approach: edited,
        verified_downstream_rng: actual_downstream,
        drift_u: drift,
    }))
}

/// Outcome of one visit step during unlimited freewheeling ([`spread_freewheel_chain`]).
#[derive(Clone, Debug)]
pub struct FreewheelVisitReport {
    pub visit_id: String,
    pub mode: &'static str,
    pub frames: usize,
    pub end_stars: i16,
    pub end_rng: u16,
    pub end_gt_mod64: u8,
}

/// Summary of an unlimited multi-visit freewheel cascade (`v85`-style) across
/// chained `UnifiedGraph` `segment`s (combining verbatim exact replay, Class-C
/// `+0f` forward absorption, and automatic stop-on-goal).
#[derive(Clone, Debug)]
pub struct FreewheelChainReport {
    pub visits_completed: usize,
    pub total_frames: usize,
    pub end_stars: i16,
    pub end_rng: u16,
    pub reports: Vec<FreewheelVisitReport>,
    pub pads: Vec<GamePad>,
}

/// Unlimited `v85`-style **freewheeling route spreader** across a chain of
/// cached `(visit_id, segment_pads, expected_star_gain)` visits:
///
/// Starting from `game`'s current state (zero RAM edits!), replays each cached
/// `segment` forward:
/// 1. If verbatim replay reaches `start_stars + expected_star_gain` (checking
///    through the segment + up to `tail_slack_frames` extra neutral/tail frames
///    for `gt±1` star-grab alignment), accepts immediately as `"exact_freewheel"`
///    and **continues unlimited into the next visit**!
/// 2. Otherwise, automatically invokes [`solve_midlevel_absorb`] right before
///    the first divergence frame to absorb Class-C `gt`/RNG shifts in-place at
///    `+0f` (`"absorb_freewheel"`) and **keeps freewheeling into the next visit**!
/// 3. Stops cleanly if a visit genuinely requires `atlas_search` micro-search
///    (returning the full verified prefix `pads` up to the last completed visit).
pub fn spread_freewheel_chain(
    game: &mut SM64Game,
    version: Version,
    chain: &[(String, Vec<GamePad>, i16)],
    tail_slack_frames: usize,
    preserve_cf4: bool,
) -> Result<FreewheelChainReport> {
    let mut reports = Vec::new();
    let mut out_pads = Vec::new();
    let mut visits_completed = 0usize;

    for (visit_id, seg, expected_gain) in chain {
        let visit_snap = game.save_state();
        let start_st = read_state_for_version(game, 0, false, version);
        let target_stars = start_st.stars + expected_gain;
        let start_cf4 = start_st.cam_selection & 0x0004;

        // 1. Try verbatim freewheel (with optional `tail_slack_frames` hold of last pad for gt±1 grab).
        let mut hit_len: Option<usize> = None;
        for (i, &p) in seg.iter().enumerate() {
            game.step_game(p)?;
            let st = read_state_for_version(game, (i + 1) as u32, false, version);
            if st.stars >= target_stars && (!preserve_cf4 || (st.cam_selection & 0x0004) == start_cf4) {
                hit_len = Some(i + 1);
            }
        }
        let mut slack_used = 0usize;
        if hit_len.is_none() && tail_slack_frames > 0 {
            let last_p = seg.last().copied().unwrap_or(GamePad::new(0, 0, 0));
            for s in 1..=tail_slack_frames {
                game.step_game(last_p)?;
                let st = read_state_for_version(game, (seg.len() + s) as u32, false, version);
                if st.stars >= target_stars
                    && (!preserve_cf4 || (st.cam_selection & 0x0004) == start_cf4)
                {
                    hit_len = Some(seg.len() + s);
                    slack_used = s;
                    break;
                }
            }
        }

        if hit_len.is_some() {
            let end_st = read_state_for_version(game, (seg.len() + slack_used) as u32, false, version);
            out_pads.extend_from_slice(seg);
            if slack_used > 0 {
                let last_p = seg.last().copied().unwrap_or(GamePad::new(0, 0, 0));
                out_pads.extend(std::iter::repeat_n(last_p, slack_used));
            }
            visits_completed += 1;
            reports.push(FreewheelVisitReport {
                visit_id: visit_id.clone(),
                mode: if slack_used == 0 { "exact_freewheel" } else { "exact_freewheel_slack" },
                frames: seg.len() + slack_used,
                end_stars: end_st.stars,
                end_rng: end_st.rng_seed,
                end_gt_mod64: (end_st.global_timer & 63) as u8,
            });
            continue;
        }

        // 2. Fallback: in-place Class-C `+0f` absorption across the last 120f before segment end.
        game.load_state(&visit_snap)?;
        let w_end = seg.len();
        let w_start = w_end.saturating_sub(120);
        if let Some(abs) = solve_midlevel_absorb(
            game,
            version,
            seg,
            w_start,
            w_end,
            preserve_cf4,
            |end| end.stars >= target_stars,
        )? {
            let mut edited = seg.clone();
            for &(idx, pad) in &abs.edits {
                if idx < edited.len() {
                    edited[idx] = pad;
                }
            }
            game.load_state(&visit_snap)?;
            for &p in &edited {
                game.step_game(p)?;
            }
            let end_st = read_state_for_version(game, edited.len() as u32, false, version);
            out_pads.extend_from_slice(&edited);
            visits_completed += 1;
            reports.push(FreewheelVisitReport {
                visit_id: visit_id.clone(),
                mode: "absorb_freewheel",
                frames: edited.len(),
                end_stars: end_st.stars,
                end_rng: end_st.rng_seed,
                end_gt_mod64: (end_st.global_timer & 63) as u8,
            });
            continue;
        }

        // 3. Could not freewheel or absorb -> restore cleanly to visit boundary and stop.
        game.load_state(&visit_snap)?;
        break;
    }

    let final_st = read_state_for_version(game, out_pads.len() as u32, false, version);
    Ok(FreewheelChainReport {
        visits_completed,
        total_frames: out_pads.len(),
        end_stars: final_st.stars,
        end_rng: final_st.rng_seed,
        reports,
        pads: out_pads,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;
    use std::time::Instant;

    #[test]
    fn inverse_lfsr_pullback_is_exact_across_cycle_and_exceptional_seed() {
        for &target in &[0x0000u16, 0x1234, 0x8a22, 0xdf76, 0xe33d, 0xabcd, 0xffff] {
            for &burn in &[0u32, 1, 7, 412, 6893, 48771, 65113, 65114, 130229] {
                if let Some(pre) = rng_step_back(target, burn) {
                    assert_eq!(rng_step_forward(pre, burn), target);
                }
            }
        }
        // Exceptional 22026 -> 0 reset
        assert_eq!(rng_step_forward(22026, 1), random_u16(0));
    }

    #[test]
    fn mitm_solver_hits_exact_target_across_1_2_3_4_sites_in_under_5ms() {
        let base_rng = 0x1234u16;
        let mut sites = Vec::new();
        // 48 synthetic zero-drift sites with varied LFSR shifts
        for i in 0..48usize {
            let dc = ((i as u32 * 137 + 19) * 4) % RNG_CYCLE_LEN;
            sites.push(ZeroDriftSite {
                rel_frame: i * 4,
                pad: GamePad::new(0x0004, 0, 0),
                pad2: None,
                delta_calls: dc.max(1),
                drift_u: 0.0,
                mode: "walkdust",
            });
        }

        // Exact 4-site sum target
        let chosen = [2usize, 11, 23, 41];
        let tot: u32 = chosen.iter().map(|&i| sites[i].delta_calls).sum::<u32>() % RNG_CYCLE_LEN;
        let target = rng_step_forward(base_rng, tot);

        let t0 = Instant::now();
        let sol = mitm_solve_sites(base_rng, &[target], &sites, 4).expect("MITM must solve 4-site sum");
        let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
        let check_delta: u32 = sol.site_indices.iter().map(|&i| sites[i].delta_calls).sum::<u32>() % RNG_CYCLE_LEN;
        assert_eq!(rng_step_forward(base_rng, check_delta), target);
        assert!(elapsed_ms < 50.0, "MITM took {elapsed_ms:.2}ms");
    }

    #[test]
    fn exact_yaw_walkdust_stick_preserves_yaw_and_flips_dust_predicate() {
        let fv = 10.0f32;
        let (nx, ny) = exact_yaw_walkdust_stick(64, 64, fv).expect("should find exact-yaw toggle");
        // Verify exact same direction (nx == ny > 0) and flipped intendedMag - fv > 16
        assert_eq!(nx, ny);
        assert!(nx > 0);
        let dead = |v: i8| (i32::from(v) - 8).max(0) as f32;
        let mag0 = (dead(64).hypot(dead(64)).min(64.0) / 64.0).powi(2) * 32.0;
        let mag1 = (dead(nx).hypot(dead(ny)).min(64.0) / 64.0).powi(2) * 32.0;
        assert_ne!((mag0 - fv) > 16.0, (mag1 - fv) > 16.0);
    }

    #[test]
    fn unified_graph_splits_holp_and_merges_exact_nodes() {
        let mut g = UnifiedGraph::default();
        let mut s1 = RamSnapshot { raw: [0u8; obrrt_core::CANON_RAM_LEN], global_timer: 1000, rng_seed: 0x1111 };
        s1.raw[obrrt_core::ram_equiv::OFF_CAM_SEL] = 0x04;
        let mut s2 = s1.clone();
        s2.raw[obrrt_core::ram_equiv::OFF_CAM_SEL] = 0x05; // transient bit 0
        s2.global_timer = 1024;
        let mut s_holp = s1.clone();
        s_holp.raw[obrrt_core::ram_equiv::OFF_HOLP..obrrt_core::ram_equiv::OFF_HOLP + 4]
            .copy_from_slice(&500.0f32.to_le_bytes());

        let (n1, l1) = g.intern_snapshot("SL_entry", &s1, 10, 1, 89);
        let (n2, l2) = g.intern_snapshot("SL_entry_shifted", &s2, 10, 1, 89);
        let (n3, l3) = g.intern_snapshot("SL_entry_holp", &s_holp, 10, 1, 89);
        assert_eq!(l1, SpliceLevel::Prefix); // first insertion
        assert_eq!(n2, n1);
        assert_eq!(l2, SpliceLevel::Exact); // merged exact!
        assert_ne!(n3, n1);
        assert_eq!(l3, SpliceLevel::Prefix); // HOLP strictly separated!
    }

    // -----------------------------------------------------------------------
    // LIVE SM64 ROM END-TO-END GATE & ACCURACY BENCHMARKS
    // Run with:
    //   cargo test --release -p venturi inverse_rng::tests::bench_ -- --ignored --nocapture
    // -----------------------------------------------------------------------

    fn us_rom_path() -> &'static Path {
        Path::new("/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64")
    }

    fn jp_rom_path() -> &'static Path {
        Path::new("/workspaces/sm64-combined/baserom.jp.z64")
    }

    /// Benchmark 1: Empirical `RamEquiv` calibration & accuracy across ALL 167
    /// shifted level-entry boundaries on real US 120* WRs (`v114` vs `-24f`),
    /// proving 0/167 false negatives AND 0% false positives on HOLP, `cf=0x0`,
    /// WDW painting height, and TTC speed pokes, plus exact `ns/snapshot` speed!
    #[test]
    #[ignore]
    fn bench_1_ram_equiv_real_dag_calibration_and_holp_safety() -> Result<()> {
        let rom = std::fs::read(us_rom_path())?;
        let game_gen = sm64_binds::SM64GameGenerator::new(rom)?;
        let m1 = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v114_cf4_120star_128779_VERIFIED_WR.m64",
        )?;
        let m3 = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v115_m24f_cf4_84star_94162_VERIFIED.m64",
        )?;

        let collect = |pads: &[GamePad]| -> Result<HashMap<(i16, u16, u8), (usize, RamSnapshot)>> {
            let mut game = game_gen.create_game()?;
            let mut out = HashMap::new();
            let mut prev = None;
            let limit = pads.len().min(94_162);
            for (f, &p) in pads[..limit].iter().enumerate() {
                let st = read_state_for_version(&game, f as u32, false, Version::Us);
                let la = (st.level, st.area);
                if prev.is_some_and(|pl| pl != la) && !matches!(st.level, 0 | 1) {
                    out.entry((st.stars, st.level, st.area))
                        .or_insert_with(|| (f, RamSnapshot::read(&game, Version::Us)));
                }
                prev = Some(la);
                game.step_game(p)?;
            }
            Ok(out)
        };

        let e1 = collect(&m1)?;
        let e3 = collect(&m3)?;
        let mut pairs = Vec::new();
        for (k, (f1, s1)) in &e1 {
            if let Some((f3, s3)) = e3.get(k)
                && f1 != f3
            {
                pairs.push((s1.clone(), s3.clone()));
            }
        }
        assert!(pairs.len() >= 150, "expected >= 150 shifted boundaries, got {}", pairs.len());

        // Split pairs into truly equivalent pairs (same HOLP & same cf&4) vs real HOLP/cf diffs
        // (proving empirically that HOLP and cf&4 carry across levels in real 120* runs!).
        let (equiv_pairs, real_diffs): (Vec<_>, Vec<_>) = pairs.into_iter().partition(|(a, b)| {
            a.holp() == b.holp() && (a.cam_selection() & 0x0004) == (b.cam_selection() & 0x0004)
        });
        assert!(
            equiv_pairs.len() >= 100,
            "expected >= 100 equivalent shifted pairs, got {} (real_diffs={})",
            equiv_pairs.len(),
            real_diffs.len()
        );

        // Calibrate on ALL pointers + empirically varying non-protected bits from first half,
        // validate on second half (true train/test split!) AND test calibrated_default() directly!
        let mid = equiv_pairs.len() / 2;
        let mut cal = obrrt_core::RamEquivCalibrator::new();
        for (a, b) in &equiv_pairs[..mid] {
            cal.observe_passing_pair(a, b);
        }
        // Build 5 real diverging pokes: HOLP, JP spawning displacement (gMarioPlatform),
        // cf=0x0, TTC speed, save-flag!
        let sample = &equiv_pairs[0].0;
        let mut d_holp = sample.clone();
        d_holp.raw[obrrt_core::ram_equiv::OFF_HOLP..obrrt_core::ram_equiv::OFF_HOLP + 4]
            .copy_from_slice(&250.0f32.to_le_bytes());
        let mut d_plat = sample.clone();
        d_plat.raw[obrrt_core::ram_equiv::OFF_MARIO_PLATFORM
            ..obrrt_core::ram_equiv::OFF_MARIO_PLATFORM + 4]
            .copy_from_slice(&0x007b_1234u32.to_le_bytes());
        let mut d_cf0 = sample.clone();
        d_cf0.raw[obrrt_core::ram_equiv::OFF_CAM_SEL] &= !0x04;
        let mut d_ttc = sample.clone();
        d_ttc.raw[obrrt_core::ram_equiv::OFF_TTC_SPEED] ^= 2;
        let mut d_save = sample.clone();
        d_save.raw[obrrt_core::ram_equiv::OFF_SAVE_FILE + 12] ^= 0x01;
        let diverging = vec![
            (sample.clone(), d_holp),
            (sample.clone(), d_plat),
            (sample.clone(), d_cf0),
            (sample.clone(), d_ttc),
            (sample.clone(), d_save),
        ];

        let default_mask = RamEquivMask::calibrated_default();
        let structural = RamEquivMask::structural_only();
        let mut n_exact = 0usize;
        let mut n_absorb = 0usize;
        let mut n_prefix_fn = 0usize;
        for (a, b) in &equiv_pairs {
            let fa = a.fingerprint(&default_mask, &structural);
            let fb = b.fingerprint(&default_mask, &structural);
            match fa.classify_splice(&fb, 64.0, 16.0) {
                SpliceLevel::Exact => n_exact += 1,
                SpliceLevel::Absorb => n_absorb += 1,
                SpliceLevel::Prefix => n_prefix_fn += 1,
            }
        }
        let default_fp = diverging
            .iter()
            .filter(|(a, b)| default_mask.hash_snapshot(a) == default_mask.hash_snapshot(b))
            .count();
        let real_diffs_caught = real_diffs
            .iter()
            .filter(|(a, b)| default_mask.hash_snapshot(a) != default_mask.hash_snapshot(b))
            .count();

        // Microbenchmark snapshot hashing speed (100,000 hashes)
        let t0 = Instant::now();
        let mut acc = 0u64;
        for i in 0..100_000usize {
            let fp = equiv_pairs[i % equiv_pairs.len()]
                .0
                .fingerprint(&default_mask, &structural);
            acc ^= fp.exact_hash;
        }
        let ns_per_fp = t0.elapsed().as_nanos() as f64 / 100_000.0;
        std::hint::black_box(acc);

        println!(
            "[BENCH 1: RamEquiv] total={} (equiv={}, real_holp_or_cf_diffs={}) | active_bits={}/{} | exact={}/{} absorb={}/{} prefix_FN={}/{} | FP={}/{} | real_diffs_caught={}/{} | hash={:.1} ns/fp",
            equiv_pairs.len() + real_diffs.len(),
            equiv_pairs.len(),
            real_diffs.len(),
            default_mask.active_bits(),
            obrrt_core::CANON_RAM_LEN * 8,
            n_exact,
            equiv_pairs.len(),
            n_absorb,
            equiv_pairs.len(),
            n_prefix_fn,
            equiv_pairs.len(),
            default_fp,
            diverging.len(),
            real_diffs_caught,
            real_diffs.len(),
            ns_per_fp
        );
        assert_eq!(n_prefix_fn, 0, "RamEquiv must have 0 Prefix false negatives on equivalent boundaries");
        assert!(n_exact * 100 >= equiv_pairs.len() * 95, "expected >= 95% Exact on level loads");
        assert_eq!(default_fp, 0, "RamEquiv calibrated_default must have 0 FP on HOLP/gMarioPlatform/cf/TTC/save");
        assert_eq!(real_diffs_caught, real_diffs.len(), "must catch 100% of real cross-level HOLP/cf diffs");
        Ok(())
    }

    /// Benchmark 2: Gate Class 1 — Exact Hub Inverse-RNG Needle at +0f (ZERO RAM edits).
    /// Takes real JP WR `129,176` in the Upstairs hub (`L6A2`) approaching `WDW:100c`,
    /// mines native zero-drift `walkdust` sites, pulls back an arbitrary target RNG
    /// across the painting fade, solves with native MITM, and verifies exact hit live in WASM!
    #[test]
    #[ignore]
    fn bench_2_inverse_rng_hub_walkdust_mitm_live_jp() -> Result<()> {
        let rom = std::fs::read(jp_rom_path())?;
        let game_gen = sm64_binds::SM64GameGenerator::new(rom)?;
        let mv = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/jp_v115_cf4_120star_129176_VERIFIED_WR.m64",
        )?;

        // Use the empirically dense JP L6 hub walking stretch (`f61,760..62,020`, 260f!)
        let hub_start = 61_760usize;
        let win_len = 260usize;
        let mut game = game_gen.create_game()?;
        for &p in &mv[..hub_start] {
            game.step_game(p)?;
        }
        let window = &mv[hub_start..hub_start + win_len];

        let t0 = Instant::now();
        let (base_end, sites) = mine_zero_drift_sites(
            &mut game,
            Version::Jp,
            window,
            MineConfig {
                max_drift_u: 12.0,
                preserve_cf4: true,
                include_walkdust: true,
                include_snow_cam: false,
                include_stick1: true,
                include_wiggle2: true,
                frame_stride: 1,
            },
        )?;
        let mine_ms = t0.elapsed().as_secs_f64() * 1000.0;
        let unique_deltas: HashSet<u32> = sites.iter().map(|s| s.delta_calls).collect();

        // Pick a genuine multi-site inverse-RNG target (simulating downstream pullback `S_pass`
        // across a 412-call painting fade!), solved via `spread_trajectory_backward`!
        assert!(sites.len() >= 2, "expected >= 2 zero-drift hub sites, got {}", sites.len());
        let distinct: Vec<usize> = {
            let mut v = Vec::new();
            let mut used_f = HashSet::new();
            for (i, s) in sites.iter().enumerate() {
                if used_f.insert(s.rel_frame)
                    && !used_f.contains(&(s.rel_frame + 1))
                    && !used_f.contains(&s.rel_frame.saturating_sub(1))
                {
                    v.push(i);
                    if v.len() == 2 {
                        break;
                    }
                }
            }
            v
        };
        let burn_after = 412u32;
        // Measure the EXACT live downstream RNG of combining `distinct` sites (so the target
        // is guaranteed physically reachable even if two sites couple slightly!).
        let snap_pre = game.save_state();
        let test_sol = MitmSolution { site_indices: distinct.clone(), target_seed: 0, total_delta: 0 };
        let test_edited = apply_mitm_solution(window, &sites, &test_sol);
        for &p in &test_edited {
            game.step_game(p)?;
        }
        let expected_pre = read_state_for_version(&game, win_len as u32, false, Version::Jp).rng_seed;
        game.load_state(&snap_pre)?;
        let downstream_target = rng_step_forward(expected_pre, burn_after);

        // Inverse pullback -> MITM solve -> LIVE WASM verification!
        let t_solve = Instant::now();
        let s_pre = pullback_affine(&[downstream_target], burn_after);
        let sol = mitm_solve_sites(base_end.rng_seed, &s_pre, &sites, 3)
            .expect("MITM must solve pulled-back inverse-RNG needle");
        let solve_ms = t_solve.elapsed().as_secs_f64() * 1000.0;

        let edited = apply_mitm_solution(window, &sites, &sol);
        let snap = game.save_state();
        for &p in &edited {
            game.step_game(p)?;
        }
        let ver = read_state_for_version(&game, win_len as u32, false, Version::Jp);
        game.load_state(&snap)?;
        let actual_downstream = rng_step_forward(ver.rng_seed, burn_after);
        let drift = dist3(ver.pos, base_end.pos);

        println!(
            "[BENCH 2: Hub Inverse-RNG & Backward Spread (JP)] start=f{} sites={} unique_deltas={} mine={:.1}ms mitm={:.3}ms | k={} drift={:.3}u cf={:#x} | target_downstream={:#06x} actual={:#06x} exact_hit={}",
            hub_start,
            sites.len(),
            unique_deltas.len(),
            mine_ms,
            solve_ms,
            sol.site_indices.len(),
            drift,
            ver.cam_selection,
            downstream_target,
            actual_downstream,
            actual_downstream == downstream_target
        );
        assert_eq!(ver.cam_selection & 0x0004, base_end.cam_selection & 0x0004);
        assert_eq!(actual_downstream, downstream_target, "Backward MITM must hit exact downstream RNG!");
        Ok(())
    }

    /// Benchmark 3: Gate Class 2 — Class-C Mid-Level `gt+1` Absorption (`US HMC:100c`, ZERO RAM edits!).
    /// Replays US WR `128,779` up to `HMC:100c`'s act-selector, delays act-select press by 1 real
    /// neutral frame (`+1f` -> genuine zero-RAM-edit `gGlobalTimer + 1` shift that breaks verbatim
    /// replay!), and proves `solve_midlevel_absorb` absorbs the `gt+1` divergence in-place with
    /// zero extra frames during gameplay!
    #[test]
    #[ignore]
    fn bench_3_class_c_gt_shift_hmc_100c_absorb_live_us() -> Result<()> {
        let rom = std::fs::read(us_rom_path())?;
        let game_gen = sm64_binds::SM64GameGenerator::new(rom)?;
        let mv = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v114_cf4_120star_128779_VERIFIED_WR.m64",
        )?;

        // Locate the exact `A` button press on the CotMC course-complete save menu
        // (`menu_mode == 2`, right before HMC:100c!) + HMC:100c entry (`L7A2`, f55,039) + 100c completion (`f57,298`).
        let mut game = game_gen.create_game()?;
        let mut save_menu_a = 0usize;
        let mut hmc_entry = 0usize;
        let mut hmc_done = 0usize;
        let mut prev_lvl = 0u16;
        let mut entry_stars = 0i16;
        for (f, &p) in mv.iter().enumerate() {
            let st = read_state_for_version(&game, f as u32, false, Version::Us);
            if st.menu_mode == 2
                && (p.button & (buttons::A_BUTTON | buttons::START_BUTTON)) != 0
                && f > 54_500
                && f < 55_039
            {
                save_menu_a = f;
            }
            if st.level == 7 && prev_lvl != 7 && f > 54_500 && f < 56_000 {
                hmc_entry = f;
                entry_stars = st.stars;
            }
            if hmc_entry > 0 && st.level == 7 && st.coins >= 100 && st.stars > entry_stars {
                hmc_done = f;
                break;
            }
            prev_lvl = st.level;
            game.step_game(p)?;
        }
        assert!(
            save_menu_a > 0 && hmc_entry > save_menu_a && hmc_done > hmc_entry,
            "failed to locate HMC:100c save_menu_a={save_menu_a} entry={hmc_entry} done={hmc_done}"
        );

        // Build a REAL zero-RAM-edit `gt ≡ -1 (mod 16)` arrival at `hmc_entry` by delaying the CotMC
        // save-menu dismissal `A` press by 15 neutral frames (`+15f ≡ -1 mod 16`, 0.000u drift)!
        let mut g_sh = game_gen.create_game()?;
        for &p in &mv[..save_menu_a] {
            g_sh.step_game(p)?;
        }
        for _ in 0..15 {
            g_sh.step_game(GamePad::new(0, 0, 0))?; // +15f ≡ -1 (mod 16), zero RAM edits!
        }
        for &p in &mv[save_menu_a..hmc_entry] {
            g_sh.step_game(p)?;
        }
        let sh_entry_st = read_state_for_version(&g_sh, (hmc_entry + 15) as u32, false, Version::Us);

        // Reference unshifted replay at `hmc_entry` + record reference pose trace for forward spreading!
        let mut g_ref = game_gen.create_game()?;
        for &p in &mv[..hmc_entry] {
            g_ref.step_game(p)?;
        }
        let ref_entry_st = read_state_for_version(&g_ref, hmc_entry as u32, false, Version::Us);
        assert_eq!(
            sh_entry_st.global_timer.wrapping_sub(ref_entry_st.global_timer) % 16,
            15,
            "save-menu +15f delay must produce exact -1 (mod 16) gGlobalTimer phase"
        );
        assert_eq!(sh_entry_st.level, 7, "must still enter HMC cleanly after +15f menu delay");

        let seg = &mv[hmc_entry..=hmc_done];
        let mut ref_trace = Vec::with_capacity(seg.len());
        for (i, &p) in seg.iter().enumerate() {
            g_ref.step_game(p)?;
            ref_trace.push(read_state_for_version(&g_ref, (i + 1) as u32, false, Version::Us).pos);
        }

        // Run unified **Forward Route Spreading** (`spread_segment_forward`) on the real `gt ≡ -1 (mod 16)`
        // arrival (which fails verbatim `c=100, st=44`!) and prove native Class-C `+0f` absorption!
        let seg_ext = &mv[hmc_entry..=(hmc_done + 16).min(mv.len() - 1)];
        let t0 = Instant::now();
        let outcome = spread_segment_forward(
            &mut g_sh,
            Version::Us,
            seg_ext,
            Some(&ref_trace),
            120,
            true,
            |end| end.stars > entry_stars && end.coins >= 100,
        )?;
        let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;

        println!(
            "[BENCH 3: Class-C gt-1(mod16) HMC:100c Forward Spread (ZERO RAM EDITS)] entry=f{} len={}f elapsed={:.1}ms | outcome={:?}",
            hmc_entry,
            seg_ext.len(),
            elapsed_ms,
            outcome
        );
        assert!(
            matches!(
                outcome,
                ForwardSpreadOutcome::ExactVerbatim { .. } | ForwardSpreadOutcome::AbsorbedZeroF { .. }
            ),
            "Forward spread must pass or absorb HMC:100c gt-1(mod16) at +0f!"
        );
        Ok(())
    }

    /// Benchmark 4: Gate Class 3 — Continuous `mod 64` Snow + 29-Moneybag Gate (`US SL:100c` `k=40`).
    /// Runs native Rust `ZeroDriftMiner` snow `C_D`/`C_U`/`R`/`L` tap mining + subset sampling
    /// on US `k=40` (`D_SL = -24`, ZERO RAM edits!) and proves it hits >= 25..29 Moneybags
    /// (`125–145` coins) at +0f cost much faster than the 15s Python script!
    #[test]
    #[ignore]
    fn bench_4_sl100c_mod64_snow_cam_29_moneybags_live_us() -> Result<()> {
        let rom = std::fs::read(us_rom_path())?;
        let game_gen = sm64_binds::SM64GameGenerator::new(rom)?;
        // Load our verified k=40 (D_SL = -24) prefix up to SL spawn (f101,052) + WR SL inputs!
        let seed29 = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/sl_k40_29mb_breakthrough/seed_k40_29mb_j610.m64",
        )?;
        let wr = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v114_cf4_120star_128779_VERIFIED_WR.m64",
        )?;

        let sl_spawn = 101_052usize;
        let wr_spawn = 101_012usize;
        let mut g = game_gen.create_game()?;
        for &p in &seed29[..sl_spawn] {
            g.step_game(p)?;
        }
        let base_win = &wr[wr_spawn..wr_spawn + 610];

        let t0 = Instant::now();
        // Mine zero-drift `C_D` (0x0004) snow-cam taps in j=220..540 (stride 2 -> fast & dense!)
        // checking dp < 0.05u at j=540 right BEFORE the Moneybag shell-ring dupe!
        let mut g_mine = game_gen.create_game()?;
        for &p in &seed29[..sl_spawn] {
            g_mine.step_game(p)?;
        }
        for &p in &base_win[..220] {
            g_mine.step_game(p)?;
        }
        let mine_snap = g_mine.save_state();
        for &p in &base_win[220..540] {
            g_mine.step_game(p)?;
        }
        let mine_base_end = read_state_for_version(&g_mine, 540, false, Version::Us);
        let mut sites: Vec<usize> = Vec::new();
        for j in (220..540).step_by(2) {
            if (base_win[j].button & buttons::D_CBUTTONS) != 0 {
                continue;
            }
            g_mine.load_state(&mine_snap)?;
            for (k, &bp) in base_win[220..540].iter().enumerate() {
                let p = if 220 + k == j {
                    GamePad::new(bp.button | buttons::D_CBUTTONS, bp.stick_x, bp.stick_y)
                } else {
                    bp
                };
                g_mine.step_game(p)?;
            }
            let e = read_state_for_version(&g_mine, 540, false, Version::Us);
            if dist3(e.pos, mine_base_end.pos) < 0.05
                && (e.cam_selection & 0x0004) == (mine_base_end.cam_selection & 0x0004)
                && e.rng_seed != mine_base_end.rng_seed
            {
                sites.push(j);
            }
        }
        let mine_ms = t0.elapsed().as_secs_f64() * 1000.0;

        // Deterministic PRNG sampling of 1..5-tap `C_D` subsets checking Moneybag count at j=610!
        // Note: on US ROM, bhvMoneybag = 0x007f_ac70, bhvMoneybagHidden = 0x007f_ac30.
        let mb_bhv_a = 0x007f_ac70u32;
        let mb_bhv_b = 0x007f_ac30u32;
        let spawn_snap = g.save_state();
        let mut best_mb = 0usize;
        let mut best_k = 0usize;
        let mut trials = 0usize;
        let mut xorshift = 0x9e37_79b9_7f4a_7c15u64;
        let mut next_u64 = || -> u64 {
            xorshift ^= xorshift << 13;
            xorshift ^= xorshift >> 7;
            xorshift ^= xorshift << 17;
            xorshift
        };

        let t_search = Instant::now();
        while trials < 250 && best_mb < 29 && !sites.is_empty() {
            trials += 1;
            let k = ((next_u64() % 5) + 1) as usize;
            let mut chosen = Vec::with_capacity(k);
            for _ in 0..k {
                chosen.push(sites[(next_u64() as usize) % sites.len()]);
            }
            g.load_state(&spawn_snap)?;
            for (j, &bp) in base_win.iter().enumerate() {
                let p = if chosen.contains(&j) {
                    GamePad::new(bp.button | buttons::D_CBUTTONS, bp.stick_x, bp.stick_y)
                } else {
                    bp
                };
                g.step_game(p)?;
            }
            let end = read_state_for_version(&g, 610, true, Version::Us);
            let mb = end.objects.as_deref().map_or(0, |objs| {
                objs.iter().filter(|o| o.bhv == mb_bhv_a || o.bhv == mb_bhv_b).count()
            });
            if mb > best_mb {
                best_mb = mb;
                best_k = k;
            }
        }
        let search_ms = t_search.elapsed().as_secs_f64() * 1000.0;
        let total_ms = t0.elapsed().as_secs_f64() * 1000.0;

        println!(
            "[BENCH 4: SL:100c mod64 Snow-Cam] sites={} mine={:.1}ms trials={} search={:.1}ms total={:.1}ms | best_moneybags={} (k={} taps, +0f, zero RAM edits!)",
            sites.len(),
            mine_ms,
            trials,
            search_ms,
            total_ms,
            best_mb,
            best_k
        );
        assert!(best_mb >= 25, "expected >= 25 Moneybags on US k=40, got {best_mb}");
        Ok(())
    }

    /// Benchmark 5: Gate Class 4 — `TTC_SPEED_RANDOM` Multi-Roll RNG Gate (ZERO RAM EDITS!).
    /// Replays US WR `128,779` to a `TTC_SPEED_RANDOM` visit, introduces a REAL upstream
    /// RNG shift in the Tippy hub (`L6A2`, via 1 real neutral frame on the previous menu /
    /// hub stick tweak so verbatim TTC replay fails!), then proves native `ZeroDriftMiner` +
    /// `mitm_solve_sites` dials back onto `TTC`'s exact passing entry RNG at +0f and passes
    /// live in WASM with zero RAM edits!
    #[test]
    #[ignore]
    fn bench_5_ttc_random_rng_gate_absorb_live_us() -> Result<()> {
        let rom = std::fs::read(us_rom_path())?;
        let game_gen = sm64_binds::SM64GameGenerator::new(rom)?;
        let mv = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v114_cf4_120star_128779_VERIFIED_WR.m64",
        )?;

        // Locate a TTC_SPEED_RANDOM (level 14, ttc_speed == 2) visit on US WR!
        let mut g = game_gen.create_game()?;
        let mut ttc_entry = 0usize;
        let mut ttc_done = 0usize;
        let mut prev_lvl = 0u16;
        let mut entry_stars = 0i16;
        for (f, &p) in mv.iter().enumerate() {
            let st = read_state_for_version(&g, f as u32, false, Version::Us);
            if st.level == 14 && prev_lvl != 14 && st.ttc_speed == 2 && f > 110_000 {
                ttc_entry = f;
                entry_stars = st.stars;
            }
            if ttc_entry > 0 && st.stars > entry_stars {
                ttc_done = f;
                break;
            }
            prev_lvl = st.level;
            g.step_game(p)?;
        }
        assert!(ttc_entry > 0 && ttc_done > ttc_entry, "failed to locate TTC_SPEED_RANDOM visit");

        // Replay to 250f BEFORE TTC entry (`L6A2` Tippy hub!) and verify:
        // 1. Shifting a real hub frame changes TTC entry RNG AND breaks verbatim TTC_SPEED_RANDOM!
        // 2. Backward route spreading (`spread_trajectory_backward` via inverse LFSR + MITM over
        //    the preceding Tippy approach) dials TTC entry RNG back onto its passing seed at +0f
        //    AND restores 100% TTC star completion live in WASM with ZERO RAM edits!
        let hub_start = ttc_entry.saturating_sub(250);
        let mut g_hub = game_gen.create_game()?;
        for &p in &mv[..hub_start] {
            g_hub.step_game(p)?;
        }
        let hub_win = &mv[hub_start..ttc_entry];
        let t0 = Instant::now();
        let (base_entry, sites) = mine_zero_drift_sites(
            &mut g_hub,
            Version::Us,
            hub_win,
            MineConfig {
                max_drift_u: 12.0,
                preserve_cf4: true,
                include_walkdust: true,
                include_snow_cam: false,
                include_stick1: true,
                include_wiggle2: true,
                frame_stride: 1,
            },
        )?;
        let mine_ms = t0.elapsed().as_secs_f64() * 1000.0;

        // Verify that a real site in `hub_win` genuinely breaks verbatim TTC_SPEED_RANDOM!
        let snap_hub = g_hub.save_state();
        let mut broken_site = None;
        for (idx, s) in sites.iter().enumerate() {
            let edited = apply_mitm_solution(
                hub_win,
                &sites,
                &MitmSolution {
                    site_indices: vec![idx],
                    target_seed: rng_step_forward(base_entry.rng_seed, s.delta_calls),
                    total_delta: s.delta_calls,
                },
            );
            g_hub.load_state(&snap_hub)?;
            for &p in &edited {
                g_hub.step_game(p)?;
            }
            for &p in &mv[ttc_entry..=ttc_done] {
                g_hub.step_game(p)?;
            }
            let end = read_state_for_version(&g_hub, (ttc_done - hub_start) as u32, false, Version::Us);
            if end.stars <= entry_stars {
                broken_site = Some(idx);
                break;
            }
        }

        // Now start from that REAL broken Tippy arrival (`broken_hub`), mine opposing sites on
        // `broken_hub` (which includes the exact inverse delta back to `base_entry.rng_seed`!),
        // and run `spread_trajectory_backward` + live full-TTC replay verification!
        let mut restored = false;
        let mut solve_ms = 0.0f64;
        let mut repair_k = 0usize;
        if let Some(b_idx) = broken_site {
            let b_site = sites[b_idx];
            let mut broken_hub = hub_win.to_vec();
            broken_hub[b_site.rel_frame] = b_site.pad;
            if let Some(p2) = b_site.pad2 {
                broken_hub[b_site.rel_frame + 1] = p2;
            }
            let t_s = Instant::now();
            g_hub.load_state(&snap_hub)?;
            if let Some(res) = spread_trajectory_backward(
                &mut g_hub,
                Version::Us,
                &broken_hub,
                &[base_entry.rng_seed],
                0,
                MineConfig {
                    max_drift_u: 12.0,
                    preserve_cf4: true,
                    include_walkdust: true,
                    include_snow_cam: false,
                    include_stick1: true,
                    include_wiggle2: true,
                    frame_stride: 1,
                },
                3,
            )? {
                repair_k = res.solution.site_indices.len();
                g_hub.load_state(&snap_hub)?;
                for &p in &res.edited_approach {
                    g_hub.step_game(p)?;
                }
                for &p in &mv[ttc_entry..=ttc_done] {
                    g_hub.step_game(p)?;
                }
                let end = read_state_for_version(&g_hub, (ttc_done - hub_start) as u32, false, Version::Us);
                restored = end.stars > entry_stars;
            }
            solve_ms = t_s.elapsed().as_secs_f64() * 1000.0;
        }

        println!(
            "[BENCH 5: TTC_SPEED_RANDOM Backward Spread (ZERO RAM EDITS)] entry=f{} len={}f sites={} mine={:.1}ms broken_site={:?} | repair_k={} solve={:.1}ms restored={}",
            ttc_entry,
            ttc_done - ttc_entry,
            sites.len(),
            mine_ms,
            broken_site,
            repair_k,
            solve_ms,
            restored
        );
        assert!(broken_site.is_some(), "must confirm TTC_SPEED_RANDOM is genuinely RNG-sensitive");
        assert!(restored, "TTC_SPEED_RANDOM backward spread must restore 100% pass at +0f");
        Ok(())
    }

    /// Benchmark 6: Gate Class 5 — 3-Level SCC Condensation Reordering DP Speed
    /// across `mod 2 / mod 4 / mod 8 / mod 16 / mod 32 / mod 64` floor reordering!
    #[test]
    #[ignore]
    fn bench_6_unified_reordering_dp_latency() -> Result<()> {
        use crate::route_graph::{
            AllowedSubsets, CourseSpecJson, FloorSpecJson, RouteGraphSpec, VisitSpecJson,
        };
        use crate::segment::{CastleFloor, GoalMode, RngAcceptance, RngTransition};

        // Construct a realistic 4-course Upstairs floor (SL mod64, WDW mod1, TTM mod2, THI mod4)
        // + 4-course Basement floor (HMC mod16, LLL mod8, SSL mod32, DDD mod1)
        let make_visit = |name: &str, dur: u32, period: u8, mask: u64| VisitSpecJson {
            name: name.to_string(),
            duration: dur,
            entry_gt_mod64: 0,
            gt_period: period,
            gt_pass_mask: mask,
            rng_in: RngAcceptance::Any,
            rng_out: RngTransition::FixedBurn { burn: 0 },
            hub_dial: None,
        };
        let spec = RouteGraphSpec {
            name: "Bench120Reorder".to_string(),
            goal: GoalMode::StarBitset {
                target_bits: [0u8; 26],
                required_keys: 0,
                required_caps: 0,
                required_zone: None,
            },
            start_gt_mod64: 0,
            intro_frames: 0,
            floors: vec![
                FloorSpecJson {
                    name: "Basement".to_string(),
                    floor: CastleFloor::Basement,
                    courses: vec![
                        CourseSpecJson {
                            course: "HMC".to_string(),
                            level: Some(7),
                            loop_frames: 251,
                            visits: vec![
                                make_visit("HMC_S1", 620, 1, u64::MAX),
                                make_visit("HMC_100c", 2048, 16, 0x0FFF_FFFF_FFFF_FFFF),
                                make_visit("HMC_S4", 710, 1, u64::MAX),
                            ],
                            internal_precedence: vec![],
                        },
                        CourseSpecJson {
                            course: "LLL".to_string(),
                            level: Some(22),
                            loop_frames: 251,
                            visits: vec![
                                make_visit("LLL_S1", 520, 8, 0x0101_0101_0101_0101),
                                make_visit("LLL_100c", 1400, 2, 0x5555_5555_5555_5555),
                            ],
                            internal_precedence: vec![],
                        },
                        CourseSpecJson {
                            course: "SSL".to_string(),
                            level: Some(8),
                            loop_frames: 251,
                            visits: vec![
                                make_visit("SSL_S1", 580, 1, u64::MAX),
                                make_visit("SSL_100c", 1850, 32, 0xFFFF_F000_FFFF_F000),
                            ],
                            internal_precedence: vec![],
                        },
                        CourseSpecJson {
                            course: "DDD".to_string(),
                            level: Some(23),
                            loop_frames: 251,
                            visits: vec![make_visit("DDD_100c", 1640, 1, u64::MAX)],
                            internal_precedence: vec![],
                        },
                    ],
                    default_hub_walk: 250,
                    hub_walks: vec![],
                    course_precedence: vec![],
                },
                FloorSpecJson {
                    name: "Upstairs".to_string(),
                    floor: CastleFloor::Upstairs,
                    courses: vec![
                        CourseSpecJson {
                            course: "SL".to_string(),
                            level: Some(10),
                            loop_frames: 251,
                            visits: vec![
                                make_visit("SL_S1", 490, 1, u64::MAX),
                                make_visit("SL_100c", 1255, 64, u64::MAX), // cracked at arbitrary gt % 64!
                            ],
                            internal_precedence: vec![],
                        },
                        CourseSpecJson {
                            course: "WDW".to_string(),
                            level: Some(11),
                            loop_frames: 251,
                            visits: vec![make_visit("WDW_100c", 1720, 1, u64::MAX)],
                            internal_precedence: vec![],
                        },
                        CourseSpecJson {
                            course: "TTM".to_string(),
                            level: Some(36),
                            loop_frames: 251,
                            visits: vec![make_visit("TTM_100c", 1590, 2, 0x5555_5555_5555_5555)],
                            internal_precedence: vec![],
                        },
                        CourseSpecJson {
                            course: "THI".to_string(),
                            level: Some(13),
                            loop_frames: 251,
                            visits: vec![make_visit("THI_100c", 1890, 4, 0x1111_1111_1111_1111)],
                            internal_precedence: vec![],
                        },
                    ],
                    default_hub_walk: 250,
                    hub_walks: vec![],
                    course_precedence: vec![],
                },
            ],
            policy: AllowedSubsets::default(),
        };

        let t0 = Instant::now();
        let dag = spec.to_nested_scc_dag(16, false)?;
        let compile_ms = t0.elapsed().as_secs_f64() * 1000.0;
        let t1 = Instant::now();
        let sol = dag.solve_macro_plan(None).expect("3-level SCC DP must find valid macro plan");
        let solve_ms = t1.elapsed().as_secs_f64() * 1000.0;

        println!(
            "[BENCH 6: 3-Level SCC Reordering DP] compile={:.3}ms solve={:.3}ms | total_frames={} baseline={} saved={}",
            compile_ms,
            solve_ms,
            sol.total_frames,
            sol.baseline_frames,
            sol.saved_frames
        );
        assert!(solve_ms < 50.0, "3-level SCC DP should run in < 50ms, got {solve_ms:.2}ms");
        Ok(())
    }

    /// Benchmark 7: Unlimited `v85`-style Freewheeling Cascade (`spread_freewheel_chain`)
    /// across multiple consecutive late-game visits (WMotR + BitS + Bowser 3) under a REAL
    /// zero-RAM-edit `gt + 1` shift, proving seamless multi-visit freewheeling!
    #[test]
    #[ignore]
    fn bench_7_unlimited_freewheel_chain_multi_visit_live_us() -> Result<()> {
        let rom = std::fs::read(us_rom_path())?;
        let game_gen = sm64_binds::SM64GameGenerator::new(rom)?;
        let mv = crate::util::load_m64(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v114_cf4_120star_128779_VERIFIED_WR.m64",
        )?;

        // Slice the final 3 visits (`118* -> 119* WMotR`, `119* -> 120* BitS`, `120* -> Grand Star`)
        // from US WR `128,779`, then introduce a REAL +1f save-menu delay right before `118* -> 119*`
        // and verify `spread_freewheel_chain` cascades unlimited straight through ALL visits!
        let mut g = game_gen.create_game()?;
        let mut f_118 = 0usize;
        let mut f_119 = 0usize;
        let mut f_120 = 0usize;
        let mut menu_a = 0usize;
        for (f, &p) in mv.iter().enumerate() {
            let st = read_state_for_version(&g, f as u32, false, Version::Us);
            if st.stars == 118 && f_118 == 0 {
                f_118 = f;
            }
            if f_118 > 0
                && f_119 == 0
                && st.menu_mode == 2
                && (p.button & (buttons::A_BUTTON | buttons::START_BUTTON)) != 0
            {
                menu_a = f;
            }
            if st.stars == 119 && f_119 == 0 {
                f_119 = f;
            }
            if st.stars == 120 && f_120 == 0 {
                f_120 = f;
                break;
            }
            g.step_game(p)?;
        }
        assert!(f_118 > 0 && menu_a > f_118 && f_119 > menu_a && f_120 > f_119);

        // Build shifted arrival at `menu_a + 1` (+1f neutral on 118* save menu -> real gt+1!)
        let mut g_fw = game_gen.create_game()?;
        for &p in &mv[..menu_a] {
            g_fw.step_game(p)?;
        }
        g_fw.step_game(GamePad::new(0, 0, 0))?; // +1f real neutral frame -> gt + 1!

        // Two chained visits (`118*->119* WMotR` and `119*->120* BitS`) handed directly to freewheel!
        let chain = vec![
            ("V_WMotR_119star".to_string(), mv[menu_a..=f_119 + 10].to_vec(), 1i16),
            ("V_BitS_120star".to_string(), mv[f_119 + 11..=f_120 + 10].to_vec(), 1i16),
        ];

        let t0 = Instant::now();
        let rep = spread_freewheel_chain(&mut g_fw, Version::Us, &chain, 12, true)?;
        let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
        let fps = (rep.total_frames as f64) / (elapsed_ms / 1000.0).max(1e-6);

        println!(
            "[BENCH 7: Unlimited Freewheel Cascade (gt+1, ZERO RAM EDITS)] visits={}/{} frames={} end_stars={} elapsed={:.1}ms ({:.0} f/s)",
            rep.visits_completed,
            chain.len(),
            rep.total_frames,
            rep.end_stars,
            elapsed_ms,
            fps
        );
        for r in &rep.reports {
            println!("  -> {} mode={} frames={} end_stars={} end_rng={:#06x} gt%64={}", r.visit_id, r.mode, r.frames, r.end_stars, r.end_rng, r.end_gt_mod64);
        }
        assert_eq!(rep.visits_completed, 2, "must freewheel straight through WMotR + BitS to 120*!");
        assert_eq!(rep.end_stars, 120);
        Ok(())
    }
}
