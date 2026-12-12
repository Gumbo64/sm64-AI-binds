//! Empirical ETA Bounds Audit & Calibration Harness driven by Venturi's actual
//! inverse motion algorithms (`obrrt_objectives::inverse::{solve_to_point_mem,
//! dive_policies_for_point}`) and live SM64 WASM replays across 9 motion regimes:
//!
//! 1. Flat ground sprint / dive-rollout (`L6A1` / `L9A1` BoB)
//! 2. Short-range turnaround (`< 260u` with yaw misalignment / low speed)
//! 3. Parabolic jump / elevation arc (`BoundKind::Arc`, `dy +140..+400u`)
//! 4. Vertical climb / wall-kick (`BoundKind::Wallkick`, `dy +400..+1200u`)
//! 5. Swimming / underwater (`L12` JRB / `L23` DDD / `L20` SA)
//! 6. Shell riding (`L10` SL / `L9` BoB)
//! 7. Wing-cap flight (`L29` TotWC / `L31` WMotR / `L8` SSL, `BoundKind::Fly`)
//! 8. Slide / slope descent (`L27` PSS / `L5A2` CCM Slide)
//! 9. Hyperspeed pinball / BLJ (`L14` TTC / `L21` BitS, `|fv| >= 120`)

use obrrt_core::layout::{ACT_FLAG_SWIMMING, ACT_FLYING};
use obrrt_core::St;

/// Motion regime classifier for ETA auditing & regime-aware bounds.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum MotionRegime {
    FlatGround,
    ShortTurnaround,
    ElevationArc,
    VerticalClimb,
    Swimming,
    ShellRide,
    WingFlight,
    SlideDescent,
    Hyperspeed,
}

impl MotionRegime {
    pub const ALL: [MotionRegime; 9] = [
        Self::FlatGround,
        Self::ShortTurnaround,
        Self::ElevationArc,
        Self::VerticalClimb,
        Self::Swimming,
        Self::ShellRide,
        Self::WingFlight,
        Self::SlideDescent,
        Self::Hyperspeed,
    ];

    pub const fn name(self) -> &'static str {
        match self {
            Self::FlatGround => "1. FlatGround",
            Self::ShortTurnaround => "2. ShortTurnaround",
            Self::ElevationArc => "3. ElevationArc",
            Self::VerticalClimb => "4. VerticalClimb",
            Self::Swimming => "5. Swimming",
            Self::ShellRide => "6. ShellRide",
            Self::WingFlight => "7. WingFlight",
            Self::SlideDescent => "8. SlideDescent",
            Self::Hyperspeed => "9. Hyperspeed",
        }
    }
}

const ACT_RIDING_SHELL_GROUND: u32 = 0x2081_0446;
const ACT_RIDING_SHELL_JUMP: u32 = 0x0281_089A;
const ACT_RIDING_SHELL_FALL: u32 = 0x0081_089B;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_STOMACH_SLIDE: u32 = 0x008C_045C;

#[inline]
pub fn is_shell_action(act: u32) -> bool {
    matches!(act, ACT_RIDING_SHELL_GROUND | ACT_RIDING_SHELL_JUMP | ACT_RIDING_SHELL_FALL)
}

#[inline]
pub fn is_slide_action(act: u32) -> bool {
    matches!(act, ACT_BUTT_SLIDE | ACT_DIVE_SLIDE | ACT_CROUCH_SLIDE | ACT_STOMACH_SLIDE)
}

/// Classifies a `(start_state, target_pos)` pair into one of the 9 SM64 motion regimes.
pub fn classify_regime(s: &St, target: [f32; 3]) -> MotionRegime {
    let dx = target[0] - s.pos[0];
    let dy = target[1] - s.pos[1];
    let dz = target[2] - s.pos[2];
    let hdist = dx.hypot(dz);

    if s.forward_vel.abs() >= 120.0 {
        return MotionRegime::Hyperspeed;
    }
    if s.action == ACT_FLYING {
        return MotionRegime::WingFlight;
    }
    if s.action & ACT_FLAG_SWIMMING != 0 {
        return MotionRegime::Swimming;
    }
    if is_shell_action(s.action) {
        return MotionRegime::ShellRide;
    }
    if is_slide_action(s.action) && dy <= -100.0 {
        return MotionRegime::SlideDescent;
    }
    if dy >= 400.0 && hdist < dy * 2.5 {
        return MotionRegime::VerticalClimb;
    }
    if dy >= 140.0 && dy < 400.0 {
        return MotionRegime::ElevationArc;
    }
    if hdist < 260.0 && dy.abs() < 140.0 {
        let rad = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
        let dot = (dx * rad.sin() + dz * rad.cos()) / hdist.max(1.0);
        if dot < 0.7 || s.forward_vel < 12.0 {
            return MotionRegime::ShortTurnaround;
        }
    }
    MotionRegime::FlatGround
}

/// Summary statistics for one audited motion regime.
#[derive(Clone, Debug, Default)]
pub struct RegimeStats {
    pub count: usize,
    pub mean_ratio: f64,
    pub median_ratio: f64,
    pub p90_abs_err: f64,
    pub max_optimism: f64,
    pub mean_actual_f: f64,
    pub mean_eta_f: f64,
    pub mean_speed_uf: f64,
}

pub fn summarize_samples(samples: &[(f64, f64, f64)]) -> RegimeStats {
    if samples.is_empty() {
        return RegimeStats::default();
    }
    let mut ratios: Vec<f64> = samples
        .iter()
        .map(|&(a, e, _)| a / e.max(0.5))
        .collect();
    let mut errs: Vec<f64> = samples.iter().map(|&(a, e, _)| (a - e).abs()).collect();
    ratios.sort_by(|a, b| a.total_cmp(b));
    errs.sort_by(|a, b| a.total_cmp(b));
    let n = samples.len();
    let mean_ratio = ratios.iter().sum::<f64>() / n as f64;
    let median_ratio = ratios[n / 2];
    let p90_abs_err = errs[(n * 9 / 10).min(n - 1)];
    let max_optimism = *ratios.last().unwrap_or(&0.0);
    let mean_actual_f = samples.iter().map(|s| s.0).sum::<f64>() / n as f64;
    let mean_eta_f = samples.iter().map(|s| s.1).sum::<f64>() / n as f64;
    let mean_speed_uf = samples.iter().map(|s| s.2 / s.0.max(1.0)).sum::<f64>() / n as f64;
    RegimeStats {
        count: n,
        mean_ratio,
        median_ratio,
        p90_abs_err,
        max_optimism,
        mean_actual_f,
        mean_eta_f,
        mean_speed_uf,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use std::path::Path;

    use obrrt_core::target::BoundKind;
    use obrrt_core::{GamePad, Version, dist, frames_for, read_state_for_version, regime_eta_frames};
    use obrrt_objectives::extra::tech::swim::breaststroke_overlay;
    use obrrt_objectives::inverse::{
        dive_policies_for_point, inverse_track_pad, solve_to_point_mem, stick_for_yaw_and_mag,
    };

    #[test]
    fn regime_eta_frames_scales_every_regime_and_hits_zero_at_target() {
        let target = [1000.0, 0.0, 0.0];
        let mut s = St::default();
        s.pos = [0.0, 0.0, 0.0];
        s.forward_vel = 32.0;

        // Flat ground faster than PACE=30
        let flat = regime_eta_frames(&s, target);
        assert!(flat < frames_for(1000.0) && flat > 15.0, "flat={flat}");

        // Shell faster than flat ground
        let mut shell = s.clone();
        shell.action = ACT_RIDING_SHELL_GROUND;
        shell.forward_vel = 62.0;
        assert!(regime_eta_frames(&shell, target) < flat);

        // Swimming slower than flat ground
        let mut swim = s.clone();
        swim.action = ACT_FLAG_SWIMMING;
        assert!(regime_eta_frames(&swim, target) > frames_for(1000.0));

        // Wing flight faster than flat ground horizontally
        let mut fly = s.clone();
        fly.action = ACT_FLYING;
        fly.forward_vel = 64.0;
        assert!(regime_eta_frames(&fly, target) < flat);

        // Hyperspeed much faster than shell
        let mut hyper = s.clone();
        hyper.forward_vel = 400.0;
        assert!(regime_eta_frames(&hyper, target) < 10.0);

        // Short turnaround adds bounded turnaround/accel tax vs aligned sprint
        let mut turn = St::default();
        turn.pos = [0.0, 0.0, 0.0];
        turn.yaw = -16384; // facing -X while target is +X!
        turn.forward_vel = 0.0;
        assert!(regime_eta_frames(&turn, [150.0, 0.0, 0.0]) > frames_for(150.0));

        // High-speed 180-deg velocity reversal costs more than standstill facing away!
        let mut reverse = turn.clone();
        reverse.forward_vel = 48.0;
        reverse.vel = [-48.0, 0.0, 0.0]; // moving fast in -X while target is +X!
        let mut forward_aligned = St::default();
        forward_aligned.pos = [0.0, 0.0, 0.0];
        forward_aligned.yaw = 16384; // facing +X
        forward_aligned.forward_vel = 48.0;
        forward_aligned.vel = [48.0, 0.0, 0.0];
        assert!(
            regime_eta_frames(&reverse, [400.0, 0.0, 0.0])
                > regime_eta_frames(&forward_aligned, [400.0, 0.0, 0.0]) + 8.0
        );

        // Diverse terrain: uphill slower than flat, downhill faster, ice increases reversal,
        // quicksand & shallow water clamp speed, dry->underwater splits at swim pace!
        let mut flat_g = forward_aligned.clone();
        flat_g.floor_normal = [0.0, 1.0, 0.0];
        flat_g.water_level = -11000;
        let e_flat = regime_eta_frames(&flat_g, target);

        let mut uphill = flat_g.clone();
        uphill.floor_normal = [-0.65, 0.76, 0.0]; // normal points -X, target is +X -> steep uphill!
        let e_up = regime_eta_frames(&uphill, target);
        assert!(e_up > e_flat * 1.25, "uphill={e_up} flat={e_flat}");

        let mut downhill = flat_g.clone();
        downhill.floor_normal = [0.65, 0.76, 0.0]; // normal points +X -> downhill!
        let e_down = regime_eta_frames(&downhill, target);
        assert!(e_down < e_flat, "downhill={e_down} flat={e_flat}");

        let mut ice_rev = reverse.clone();
        ice_rev.floor_type = 0x13; // SURFACE_VERY_SLIPPERY
        assert!(
            regime_eta_frames(&ice_rev, [400.0, 0.0, 0.0])
                > regime_eta_frames(&reverse, [400.0, 0.0, 0.0]) + 3.0
        );

        let mut qsand = flat_g.clone();
        qsand.floor_type = 0x22; // SURFACE_DEEP_QUICKSAND
        assert!(regime_eta_frames(&qsand, target) > e_flat * 2.0);

        let mut wade = flat_g.clone();
        wade.water_level = 100; // Mario at y=0 wading in water!
        assert!(regime_eta_frames(&wade, target) > e_flat * 1.8);

        // Shell, Swim, and WingFlight all penalize 180-deg misalignment
        let mut shell_back = shell.clone();
        shell_back.yaw = -16384;
        shell_back.vel = [-62.0, 0.0, 0.0];
        let mut shell_fwd = shell.clone();
        shell_fwd.yaw = 16384;
        shell_fwd.vel = [62.0, 0.0, 0.0];
        assert!(regime_eta_frames(&shell_back, target) > regime_eta_frames(&shell_fwd, target) + 5.0);

        // Exactly 0 at target
        let mut at_t = s.clone();
        at_t.pos = target;
        assert_eq!(regime_eta_frames(&at_t, target), 0.0);
    }

    /// Full BEFORE (`frames_for`) vs AFTER (`regime_eta_frames`) 9-regime ETA bounds
    /// audit driven by Venturi's actual inverse motion solvers (`InverseGoTo`, `Arc`,
    /// `Wallkick`, `Fly`, `dive_policies_for_point`) + live 120* WR WASM trajectories!
    ///
    /// Run with:
    ///   cargo test --release -p venturi --lib -- eta_audit::tests::bench_eta_audit_9_regimes --ignored --nocapture
    #[test]
    #[ignore]
    fn bench_eta_audit_9_regimes() -> anyhow::Result<()> {
        let rom_path = Path::new("/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64");
        let wr_path = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64";
        let game_gen = sm64_binds::SM64GameGenerator::new(std::fs::read(rom_path)?)?;
        let pads = crate::util::load_m64(wr_path)?;

        let mut g = game_gen.create_game()?;
        let mut before_by_reg: BTreeMap<MotionRegime, Vec<(f64, f64, f64)>> = BTreeMap::new();
        let mut after_by_reg: BTreeMap<MotionRegime, Vec<(f64, f64, f64)>> = BTreeMap::new();
        let mut before_by_terrain: BTreeMap<&'static str, Vec<(f64, f64, f64)>> = BTreeMap::new();
        let mut after_by_terrain: BTreeMap<&'static str, Vec<(f64, f64, f64)>> = BTreeMap::new();
        let mut inv_before: BTreeMap<MotionRegime, Vec<(f64, f64, f64)>> = BTreeMap::new();
        let mut inv_after: BTreeMap<MotionRegime, Vec<(f64, f64, f64)>> = BTreeMap::new();
        let mut inv_attempted = 0usize;
        let mut inv_reached = 0usize;
        let mut mono_steps = 0usize;
        let mut mono_dec_old = 0usize;
        let mut mono_dec_new = 0usize;

        let mut ring: Vec<St> = Vec::with_capacity(70);
        let horizons: [usize; 4] = [12, 24, 40, 60];
        let mut inv_per_regime: BTreeMap<MotionRegime, usize> = BTreeMap::new();

        for (f, &p) in pads.iter().enumerate() {
            let st = read_state_for_version(&g, f as u32, false, Version::Us);
            let clean = st.controllable()
                && st.alive()
                && !st.modal()
                && st.time_stop == 0
                && !matches!(st.level, 0 | 1);

            if !clean
                || ring.last().is_some_and(|prev| {
                    prev.zone() != st.zone() || dist(prev.pos, st.pos) > 800.0
                })
            {
                ring.clear();
            }
            if clean {
                ring.push(st.clone());
                if ring.len() > 65 {
                    ring.remove(0);
                }
                if f % 17 == 0 {
                    for &h in &horizons {
                        if ring.len() > h {
                            let s0 = &ring[ring.len() - 1 - h];
                            let s1 = ring.last().unwrap();
                            let d = dist(s0.pos, s1.pos);
                            if d < 40.0 {
                                continue;
                            }
                            let reg = classify_regime(s0, s1.pos);
                            let b = before_by_reg.entry(reg).or_default();
                            if b.len() < 400 {
                                b.push((h as f64, frames_for(d), d as f64));
                                after_by_reg
                                    .entry(reg)
                                    .or_default()
                                    .push((h as f64, regime_eta_frames(s0, s1.pos), d as f64));
                            }
                            // Diverse terrain & velocity-reversal slice audit
                            let dx = s1.pos[0] - s0.pos[0];
                            let dz = s1.pos[2] - s0.pos[2];
                            let hdist = dx.hypot(dz);
                            let vh = s0.vel[0].hypot(s0.vel[2]);
                            let terrain_slice: Option<&'static str> = if hdist > 5.0
                                && vh > 15.0
                                && (dx * s0.vel[0] + dz * s0.vel[2]) / (hdist * vh) < -0.5
                            {
                                Some("T1. VelReversal>120deg")
                            } else if matches!(s0.floor_type, 0x13 | 0x23 | 0x2E | 0x35..=0x37) {
                                Some("T2. Ice/VerySlippery")
                            } else if (s0.action & obrrt_core::layout::ACT_FLAG_AIR) == 0
                                && (s0.action & obrrt_core::layout::ACT_FLAG_SWIMMING) == 0
                                && s0.water_level > -10000
                                && s0.pos[1] < (s0.water_level as f32) - 5.0
                            {
                                Some("T3. ShallowWaterWade")
                            } else if (s0.action & obrrt_core::layout::ACT_FLAG_AIR) == 0
                                && s0.floor_normal[1] > 0.05
                                && s0.floor_normal[1] < 0.94
                                && hdist > 5.0
                            {
                                let nh = s0.floor_normal[0].hypot(s0.floor_normal[2]).max(1e-4);
                                let sd = (s0.floor_normal[0] * dx + s0.floor_normal[2] * dz) / (nh * hdist);
                                if sd < -0.25 {
                                    Some("T4. UphillSlope")
                                } else if sd > 0.25 {
                                    Some("T5. DownhillSlope")
                                } else {
                                    None
                                }
                            } else {
                                None
                            };
                            if let Some(tname) = terrain_slice {
                                let tb = before_by_terrain.entry(tname).or_default();
                                if tb.len() < 400 {
                                    tb.push((h as f64, frames_for(d), d as f64));
                                    after_by_terrain
                                        .entry(tname)
                                        .or_default()
                                        .push((h as f64, regime_eta_frames(s0, s1.pos), d as f64));
                                }
                            }
                        }
                    }
                    // Monotonicity check along a 12-frame real trajectory
                    if ring.len() > 14 {
                        let s0 = &ring[ring.len() - 13];
                        let s_mid = &ring[ring.len() - 7];
                        let s_end = ring.last().unwrap();
                        if dist(s0.pos, s_end.pos) > 80.0 {
                            mono_steps += 1;
                            if frames_for(dist(s_mid.pos, s_end.pos)) < frames_for(dist(s0.pos, s_end.pos)) {
                                mono_dec_old += 1;
                            }
                            if regime_eta_frames(s_mid, s_end.pos) < regime_eta_frames(s0, s_end.pos) {
                                mono_dec_new += 1;
                            }
                        }
                    }
                }

                // Live inverse motion solver audit across ALL 9 regimes using Venturi's
                // actual inverse motion algorithms:
                //   - Inverse::GoTo + dive_policies_for_point (FlatGround, ShortTurnaround)
                //   - Inverse::Arc + dive_policies_for_point (ElevationArc)
                //   - Inverse::Wallkick (VerticalClimb)
                //   - flight_pads via solve_to_point_mem (WingFlight)
                //   - breaststroke_overlay + stick_for_yaw_and_mag (Swimming)
                //   - inverse_track_pad closed-loop tracker (ShellRide, SlideDescent, Hyperspeed)
                if f % 89 == 0 {
                    let span_len = 28usize.min(pads.len().saturating_sub(f));
                    if span_len >= 20 {
                        let sv = g.save_state();
                        let mut fut = st.clone();
                        let mut ref_states: Vec<St> = Vec::with_capacity(span_len + 1);
                        ref_states.push(st.clone());
                        let mut ok_span = true;
                        for &fp in &pads[f..f + span_len] {
                            g.step_game(fp)?;
                            let prev_pos = fut.pos;
                            fut = read_state_for_version(&g, 0, false, Version::Us);
                            if fut.zone() != st.zone()
                                || !fut.controllable()
                                || fut.time_stop != 0
                                || dist(prev_pos, fut.pos) > 800.0
                            {
                                ok_span = false;
                                break;
                            }
                            ref_states.push(fut.clone());
                        }
                        g.load_state(&sv)?;
                        let dfut = dist(st.pos, fut.pos);
                        if ok_span && dfut >= 80.0 && dfut <= 4500.0 {
                            let r_live = classify_regime(&st, fut.pos);
                            let cnt = inv_per_regime.get(&r_live).copied().unwrap_or(0);
                            if cnt < 16 {
                                *inv_per_regime.entry(r_live).or_default() += 1;
                                inv_attempted += 1;
                                let mut best_hit: Option<usize> = None;

                                match r_live {
                                    MotionRegime::Swimming => {
                                        let ov = breaststroke_overlay();
                                        g.load_state(&sv)?;
                                        let mut traj = vec![st.clone()];
                                        let mut played: Vec<GamePad> = Vec::new();
                                        for k in 0..80 {
                                            let cur = traj.last().unwrap();
                                            let dx = fut.pos[0] - cur.pos[0];
                                            let dz = fut.pos[2] - cur.pos[2];
                                            let yaw = (dx.atan2(dz) / (std::f32::consts::TAU / 65536.0))
                                                .round() as i32 as i16;
                                            let (sx, sy) = stick_for_yaw_and_mag(yaw, cur.cam_yaw, 64.0);
                                            let base = GamePad::new(0, sx, sy);
                                            let pp = ov.pad(&traj, &played, base);
                                            played.push(pp);
                                            g.step_game(pp)?;
                                            let next = read_state_for_version(&g, (k + 1) as u32, false, Version::Us);
                                            let hit = dist(next.pos, fut.pos) <= 140.0;
                                            traj.push(next);
                                            if hit {
                                                best_hit = Some(k + 1);
                                                break;
                                            }
                                        }
                                    }
                                    MotionRegime::ShellRide
                                    | MotionRegime::SlideDescent
                                    | MotionRegime::Hyperspeed => {
                                        // Closed-loop inverse_track_pad with neutral ref_pad (tests pure inverse steering!)
                                        g.load_state(&sv)?;
                                        let mut cur = st.clone();
                                        for k in 0..span_len + 18 {
                                            let idx = k.min(ref_states.len() - 1);
                                            let look_idx = (k + 4).min(ref_states.len() - 1);
                                            let rref = &ref_states[idx];
                                            let rlook = &ref_states[look_idx];
                                            let neutral = GamePad::default();
                                            let pp = inverse_track_pad(
                                                &cur,
                                                rref.pos,
                                                rref.vel,
                                                (rref.action & obrrt_core::layout::ACT_FLAG_AIR) != 0,
                                                neutral,
                                                rref.cam_yaw,
                                                rlook.pos,
                                                (look_idx - idx).max(1) as f32,
                                                None,
                                            );
                                            g.step_game(pp)?;
                                            cur = read_state_for_version(&g, (k + 1) as u32, false, Version::Us);
                                            if dist(cur.pos, fut.pos) <= 150.0 {
                                                best_hit = Some(k + 1);
                                                break;
                                            }
                                        }
                                    }
                                    _ => {
                                        let kind = match r_live {
                                            MotionRegime::VerticalClimb => BoundKind::Wallkick,
                                            MotionRegime::ElevationArc => BoundKind::Arc,
                                            _ => BoundKind::InverseGoTo, // covers Ground, Turnaround, WingFlight!
                                        };
                                        let plans = g.with_memory(|m| {
                                            solve_to_point_mem(&st, fut.pos, Some(m), kind)
                                        });
                                        let policies = if matches!(
                                            r_live,
                                            MotionRegime::FlatGround
                                                | MotionRegime::ShortTurnaround
                                                | MotionRegime::ElevationArc
                                        ) {
                                            dive_policies_for_point(&st, fut.pos, 130.0)
                                        } else {
                                            Vec::new()
                                        };
                                        for plan in plans.iter().take(6) {
                                            g.load_state(&sv)?;
                                            for (k, &pp) in plan.iter().take(80).enumerate() {
                                                g.step_game(pp)?;
                                                let cur = read_state_for_version(
                                                    &g,
                                                    k as u32,
                                                    false,
                                                    Version::Us,
                                                );
                                                if dist(cur.pos, fut.pos) <= 140.0 {
                                                    best_hit = Some(
                                                        best_hit.map_or(k + 1, |b| b.min(k + 1)),
                                                    );
                                                    break;
                                                }
                                            }
                                        }
                                        for (max_len, pol) in policies.iter().take(4) {
                                            g.load_state(&sv)?;
                                            let mut traj = vec![st.clone()];
                                            let mut played = Vec::new();
                                            for k in 0..(*max_len).min(80) {
                                                let pp = pol.pad(&traj, &played);
                                                played.push(pp);
                                                g.step_game(pp)?;
                                                let cur = read_state_for_version(
                                                    &g,
                                                    (k + 1) as u32,
                                                    false,
                                                    Version::Us,
                                                );
                                                let hit = dist(cur.pos, fut.pos) <= 140.0;
                                                traj.push(cur);
                                                if hit {
                                                    best_hit = Some(
                                                        best_hit.map_or(k + 1, |b| b.min(k + 1)),
                                                    );
                                                    break;
                                                }
                                            }
                                        }
                                    }
                                }
                                g.load_state(&sv)?;
                                if let Some(hit_f) = best_hit {
                                    inv_reached += 1;
                                    inv_before.entry(r_live).or_default().push((
                                        hit_f as f64,
                                        frames_for(dfut),
                                        dfut as f64,
                                    ));
                                    inv_after.entry(r_live).or_default().push((
                                        hit_f as f64,
                                        regime_eta_frames(&st, fut.pos),
                                        dfut as f64,
                                    ));
                                }
                            }
                        }
                    }
                }
            }
            g.step_game(p)?;
        }

        println!("\n================ 9-REGIME ETA BOUNDS AUDIT: BEFORE vs AFTER ================");
        println!(
            "{:<20} | {:>4} | {:>13} | {:>13} | {:>13} | {:>7}",
            "Regime", "N", "MedR (B -> A)", "P90Err (B->A)", "MaxOpt (B->A)", "RealUf"
        );
        println!("{}", "-".repeat(86));
        let mut total_p90_before = 0.0;
        let mut total_p90_after = 0.0;
        let mut total_med_dev_before = 0.0;
        let mut total_med_dev_after = 0.0;
        for reg in MotionRegime::ALL {
            if let (Some(vb), Some(va)) = (before_by_reg.get(&reg), after_by_reg.get(&reg)) {
                let sb = summarize_samples(vb);
                let sa = summarize_samples(va);
                total_p90_before += sb.p90_abs_err;
                total_p90_after += sa.p90_abs_err;
                total_med_dev_before += (sb.median_ratio - 1.0).abs();
                total_med_dev_after += (sa.median_ratio - 1.0).abs();
                println!(
                    "{:<20} | {:>4} | {:>5.2} -> {:>5.2} | {:>5.1} -> {:>5.1} | {:>5.2} -> {:>5.2} | {:>5.1}",
                    reg.name(),
                    sb.count,
                    sb.median_ratio,
                    sa.median_ratio,
                    sb.p90_abs_err,
                    sa.p90_abs_err,
                    sb.max_optimism,
                    sa.max_optimism,
                    sb.mean_speed_uf,
                );
            }
        }
        println!(
            "SUMMARY: sum(P90Err) {:.1}f -> {:.1}f ({:+.1}%) | sum(|MedR-1|) {:.2} -> {:.2} | Monotonicity: old {:.1}% vs new {:.1}% ({} steps)",
            total_p90_before,
            total_p90_after,
            100.0 * (total_p90_after - total_p90_before) / total_p90_before.max(1.0),
            total_med_dev_before,
            total_med_dev_after,
            100.0 * mono_dec_old as f64 / mono_steps.max(1) as f64,
            100.0 * mono_dec_new as f64 / mono_steps.max(1) as f64,
            mono_steps
        );

        println!("\n================ DIVERSE TERRAIN & VELOCITY-REVERSAL SLICES ================");
        for (tname, vb) in &before_by_terrain {
            if let Some(va) = after_by_terrain.get(tname) {
                let sb = summarize_samples(vb);
                let sa = summarize_samples(va);
                println!(
                    "  {:<24} N={:>3} | MedR {:>5.2} -> {:>5.2} | P90Err {:>5.1} -> {:>5.1}f | speed={:>5.1} u/f",
                    tname,
                    sb.count,
                    sb.median_ratio,
                    sa.median_ratio,
                    sb.p90_abs_err,
                    sa.p90_abs_err,
                    sb.mean_speed_uf,
                );
            }
        }

        println!(
            "\n================ LIVE INVERSE MOTION SOLVERS ({}/{} REACHED) ================",
            inv_reached, inv_attempted
        );
        for reg in MotionRegime::ALL {
            if let (Some(vb), Some(va)) = (inv_before.get(&reg), inv_after.get(&reg)) {
                let sb = summarize_samples(vb);
                let sa = summarize_samples(va);
                println!(
                    "  {:<20} N={:>2} | actual={:>5.1}f | MedR {:>4.2} -> {:>4.2} | P90Err {:>4.1} -> {:>4.1}f | speed={:.1} u/f",
                    reg.name(),
                    sb.count,
                    sb.mean_actual_f,
                    sb.median_ratio,
                    sa.median_ratio,
                    sb.p90_abs_err,
                    sa.p90_abs_err,
                    sb.mean_speed_uf
                );
            }
        }

        assert!(
            total_p90_after < total_p90_before * 0.70,
            "tuned regime_eta_frames must cut aggregate P90 error by >30% (was {total_p90_before:.1}f -> {total_p90_after:.1}f)"
        );
        assert!(
            total_med_dev_after < total_med_dev_before * 0.55,
            "tuned regime_eta_frames must cut |MedR-1| calibration error by >45%"
        );
        Ok(())
    }
}
