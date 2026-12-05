//! `Tech::MoatWarpBlj` (`moatwarp`, and `OBRRT_MOATWARP=1`; default off):
//! the 2026 120-star TAS's opening (`ref/tas/120_first2_phases.txt`, frames
//! 1756–1852) and Crackhex's 16-star Key 1 Skip (`star16_crackhex.json`).
//!
//! ## Exact SM64 Decomp Physics (`mario_step.c`, `mario_actions_moving.c`, `mario.c`)
//! 1. **Bank Setup & Slope Climb (`f1756–1813`):**
//!    From the 71.6° east moat bank (`BANK = [3442, -166, 787]`), Mario starts a
//!    backwards long jump facing `yaw ≈ 12803` (`0x3203`, within `0x800` = 11.25°
//!    of `ideal_warp_yaw(STALL) = 11945`). Because `faceAngle[1]` stays locked
//!    across `ACT_LONG_JUMP` / `ACT_LONG_JUMP_LAND`, this initial yaw determines
//!    whether the final 1-frame walk turn can align with the VCutM warp!
//!    Alternating `Z+A` / `Z` (with `OBRRT_PAUSE_BUF=1` buffering same-frame
//!    landings once `|fv| >= 200` before the stall) climbs the 71.6° → 35° → 14°
//!    slope onto the castle wall stall at `STALL = [931.6, 716.9, -70.8]`.
//! 2. **In-Place Wall Stall Ladder (`f1814–1820`):**
//!    Wedged at `STALL`, each unbuffered 2-frame `Z+A` / `Z` re-jump multiplies
//!    negative forward velocity by `1.5f` (`mario.c:873`, ~`1.498x` net after
//!    1-frame decay: `-1211 -> -1815 -> -2718 -> -4070 -> -6098`).
//! 3. **6-Frame Settle + 1-Frame `ACT_WALKING` Aim + 1-Frame `ACT_JUMP` 4 Air
//!    Quarter-Steps (`f1821–1829`):**
//!    - `sLongJumpLandAction` (`mario_actions_moving.c:47`) has `numFrames = 6`,
//!      ignoring analog stick until `actionTimer >= 6` (`f1821–1826`, Z held,
//!      neutral stick).
//!    - On `f1827`, pushing the stick toward `ideal_warp_yaw(pos)` enters
//!      `ACT_WALKING`, turning `faceAngle[1]` by at most `0x800` (11.25°,
//!      `update_walking_speed`, `mario_actions_moving.c:466`) and adding `+1.1`
//!      to negative `forwardVel` while ground quarter-steps stall against the
//!      wall/ceiling (`GROUND_STEP_HIT_WALL_STOP_QSTEPS`).
//!    - On `f1828`, pressing `A` (`ACT_JUMP`, `mario.c:set_jump_from_landing`)
//!      launches Mario with:
//!      - `fv_jump = 0.8 * fv_walk`
//!      - `vy_jump = 42.0 + 0.25 * fv_walk` (`set_mario_y_vel_based_on_fspeed`)
//!      - `vx = fv_jump * sin(yaw)`, `vz = fv_jump * cos(yaw)`
//!      Over the 4 air quarter-steps (`perform_air_step`, `mario_step.c:625`),
//!      quarter-step `q ∈ {1,2,3,4}` lands at:
//!      `p_q = (x0 + q/4 * vx, y0 + q/4 * vy_jump, z0 + q/4 * vz)`.
//!      To land inside `WARP = [-3379, -815, -2025]` (radius 600, top `-765`,
//!      floor `-818`) on `q = 4` without hitting `-818` early on `q = 3`:
//!      - Horizontal: `0.8 * s ∈ [d_par - c, d_par + c]` (`[5196, 6626]` at STALL)
//!      - Vertical: `y0 + 42 - 0.25 * s <= -765` ⇒ `s >= 6095.6` (and `q=3` clear ⇒ `s < 8354`)
//!      - Exact feasible window at STALL: `s ∈ [6095.6, 6626.0]`!
//!      Because each pump multiplies `s` by `~1.498`, our ETA evaluates ALL
//!      future rungs `s_k = s * 1.498^k` via `predict_jump_landing`, simultaneously
//!      aligning **launch angle** (`|Δyaw| <= 0x800`) AND **velocity phase**
//!      (`s * 1.498^k ∈ [6096, 6626]`)!

use std::sync::{Arc, OnceLock};

use obrrt_core::{Eta, Mem, Objective, PadOverlay, Precision, St};

use super::{blj, enabled};

const LEVEL_GROUNDS: u16 = 16;
const LEVEL_VCUTM: u16 = 18;
/// gLevelToCourseNumTable: VCutM is course 22 (secret), star 0.
const COURSE_VCUTM: i16 = 22;

const ACT_DISAPPEARED: u32 = 0x0000_1300;
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_LONG_JUMP: u32 = 0x0300_0888;
const ACT_LONG_JUMP_LAND: u32 = 0x0000_0479;
const ACT_LONG_JUMP_LAND_STOP: u32 = 0x0C00_0232;

/// The TAS's stop on the moat bank (f1756, FREEFALL_LAND_STOP).
pub const BANK: [f32; 3] = [3442.0, -166.0, 787.0];
pub const REGION_R: f32 = 700.0;
/// The VCutM warp in the moat (radius 600, height 50 -> top y = -765).
pub const WARP: [f32; 3] = [-3379.0, -815.0, -2025.0];
pub const WARP_RADIUS: f32 = 600.0;
pub const WARP_TOP_Y: f32 = -765.0;
pub const MOAT_FLOOR_Y: f32 = -818.0;
/// The TAS's wall stall at the top of the climb (f1814–1827).
pub const STALL: [f32; 3] = [931.6, 716.9, -70.8];
/// Past this backward speed the chain is fast enough to stall and climb rungs.
pub const FAST: f32 = 1200.0;

/// Maximum 1-frame `ACT_WALKING` turn (`mario_actions_moving.c:466`).
const WALK_TURN_CAP: i32 = 0x800;
/// `ACT_JUMP` horizontal speed multiplier (`mario.c:set_jump_from_landing`).
const JUMP_HSPEED_MULT: f32 = 0.8;
/// `ACT_JUMP` vertical velocity constants (`set_mario_y_vel_based_on_fspeed(m, 42.0f, 0.25f)`).
const JUMP_VY_BASE: f32 = 42.0;
const JUMP_VY_FSPEED: f32 = 0.25;
/// Net per-pump BLJ speed ratio across a 2-frame stall cycle (`1.5f` minus ~0.13% decay).
const BLJ_PUMP_RATIO: f32 = 1.498;
/// Exact SM64 `full-120star-2026-U.trace.csv` f1761-1826 bank-to-stall climb yaw:
/// aims straight from `BANK (3442, -166, 787)` into `STALL (931.6, 716.8, -111.8)`
/// (within `0x25A < 0x800` of final `f1827` walk launch yaw `12201`).
const STALL_CLIMB_YAW_BASE: i32 = 12803;

pub fn on() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| obrrt_core::flags::var("OBRRT_MOATWARP").is_ok_and(|v| v == "1")) && enabled("moatwarp")
}

fn hd(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

fn wrap_s16(d: i32) -> i32 {
    (d as i16) as i32
}

/// Exact SM64 facing yaw from `pos` on the bank so backwards BLJ movement
/// (`yaw + 0x8000`) travels squarely into the castle wall pocket
/// `STALL_HIT = (931.6, 716.8, -50.0)` (~75u south of the north abyss at `z = -125`),
/// clamped within `±0x780` of `ideal_warp_yaw(STALL)` so Mario can still snap
/// onto `WARP` in 1 walking frame.
pub fn aim_yaw_to_stall(pos: [f32; 3]) -> i32 {
    const STALL_HIT: [f32; 3] = [931.6, 716.8, -50.0];
    let dx = pos[0] - STALL_HIT[0];
    let dz = pos[2] - STALL_HIT[2];
    let raw = (dx.atan2(dz) * 32768.0 / std::f32::consts::PI).round() as i32;
    let warp_y = ideal_warp_yaw(STALL);
    let diff = wrap_s16(raw - warp_y).clamp(-0x780, 0x780);
    warp_y + diff
}

/// Perpendicular horizontal distance from Mario's backward BLJ ray
/// `(pos, -sin(yaw), -cos(yaw))` to the wall stall `(931.6, 716.8, -50.0)`.
fn stall_line_miss(pos: [f32; 3], yaw: i32) -> f32 {
    const STALL_HIT: [f32; 3] = [931.6, 716.8, -50.0];
    let rad = (yaw as f32) * std::f32::consts::TAU / 65536.0;
    let bx = -rad.sin();
    let bz = -rad.cos();
    let rx = STALL_HIT[0] - pos[0];
    let rz = STALL_HIT[2] - pos[2];
    let proj = rx * bx + rz * bz;
    if proj <= 0.0 {
        rx.hypot(rz)
    } else {
        (rx * bz - rz * bx).abs()
    }
}

/// Ideal SM64 facing yaw so a negative forward velocity (`fv < 0`) moves Mario
/// straight from `pos` into `WARP` (velocity points along `yaw + 0x8000`).
pub fn ideal_warp_yaw(pos: [f32; 3]) -> i32 {
    let dx = pos[0] - WARP[0];
    let dz = pos[2] - WARP[2];
    (dx.atan2(dz) * 32768.0 / std::f32::consts::PI).round() as i32
}

/// Result of simulating the exact SM64 2-frame launch (`ACT_WALKING` ->
/// `ACT_JUMP`, 4 air quarter-steps) from `(pos, launch_yaw, fvel)`.
#[derive(Debug, Clone, Copy)]
pub struct JumpLanding {
    /// Final 3D landing position after the 4 air quarter-steps (or early floor hit).
    pub pos: [f32; 3],
    /// Horizontal miss outside the VCutM warp cylinder (0.0 if inside).
    pub miss_h: f32,
    /// Vertical miss above `WARP_TOP_Y = -765.0` (0.0 if overlapping warp height).
    pub miss_y: f32,
    /// True if quarter-step 1..3 already hit `MOAT_FLOOR_Y = -818.0` before Q-step 4.
    pub early_land: bool,
    /// Combined smooth 3D landing error in world units (0.0 = dead-center warp hit).
    pub miss_3d: f32,
}

/// Lock-free cached Castle Grounds static floor triangles (avoids global mutex
/// contention across worker threads when `best_warp_rung` runs every frame at STALL).
fn grounds_floors() -> Option<&'static [obrrt_core::geo::Tri]> {
    static GROUNDS_FLOORS: OnceLock<Option<std::sync::Arc<[obrrt_core::geo::Tri]>>> = OnceLock::new();
    GROUNDS_FLOORS
        .get_or_init(|| obrrt_core::geo::static_floors((LEVEL_GROUNDS, 1)))
        .as_deref()
}

/// Decomp-exact 4-quarter-step air landing prediction for an `ACT_WALKING` ->
/// `ACT_JUMP` launch from `pos` with post-walk facing `launch_yaw` and
/// pre-walk negative forward velocity `fvel <= 0`.
///
/// Uses actual N64 Castle Grounds floor collision triangles via
/// `obrrt_core::geo::static_floors` when loaded (catching mid-flight rim hits
/// like `(-2336, -511, -1709)` at `yaw = 11540`), falling back to
/// `MOAT_FLOOR_Y = -818.0` in headless unit tests.
pub fn predict_jump_landing(pos: [f32; 3], launch_yaw: i32, fvel: f32) -> JumpLanding {
    predict_jump_landing_with_floors(pos, launch_yaw, fvel, grounds_floors())
}

fn predict_jump_landing_with_floors(
    pos: [f32; 3],
    launch_yaw: i32,
    fvel: f32,
    floors: Option<&[obrrt_core::geo::Tri]>,
) -> JumpLanding {
    // `update_walking_speed`: negative forwardVel adds +1.1 on the walking frame.
    let fv_walk = if fvel <= 0.0 { (fvel + 1.1).min(0.0) } else { fvel };
    // `ACT_JUMP`: horizontal speed *= 0.8, vy = 42.0 + 0.25 * fv_walk.
    let fv_jump = fv_walk * JUMP_HSPEED_MULT;
    let vy_jump = JUMP_VY_BASE + JUMP_VY_FSPEED * fv_walk;
    // SM64's `sins`/`coss` LUT indexes by `(u16)(angle) >> 4` (4096 entries).
    let qyaw = ((launch_yaw as u16) & !15) as i16;
    let rad = (qyaw as f32) * std::f32::consts::TAU / 65536.0;
    let vx = fv_jump * rad.sin();
    let vz = fv_jump * rad.cos();

    let (mut px, mut py, mut pz) = (pos[0], pos[1], pos[2]);
    let mut early_land = false;
    let mut early_depth = 0.0f32;
    for q in 1..=4 {
        px += vx * 0.25;
        py += vy_jump * 0.25;
        pz += vz * 0.25;
        // SM64 `find_floor` probes downward from `nextPos[1] + 78.0`.
        let fl_y = floors
            .and_then(|tris| obrrt_core::geo::floor_below(tris, px, pz, py + 78.0))
            .unwrap_or(MOAT_FLOOR_Y);
        if q < 4 && py <= fl_y {
            let hd_w = ((px - WARP[0]).powi(2) + (pz - WARP[2]).powi(2)).sqrt();
            // Landing on the moat floor directly INSIDE the VCutM warp cylinder on Q-step 3
            // (e.g. `s ∈ [8000, 8900]`) triggers the warp cleanly — only penalize misses!
            if hd_w > WARP_RADIUS - 20.0 || fl_y > WARP_TOP_Y {
                early_depth = (fl_y - py).max(250.0);
                early_land = true;
            }
            py = fl_y;
            break;
        }
        if q == 4 && py < fl_y {
            py = fl_y;
        }
    }

    let hdist = ((px - WARP[0]).powi(2) + (pz - WARP[2]).powi(2)).sqrt();
    // 20u inner margin inside the 600u warp disc for robustness against wall pushout.
    let miss_h = (hdist - (WARP_RADIUS - 20.0)).max(0.0);
    let miss_y = (py - WARP_TOP_Y).max(0.0);
    let early_pen = if early_land { early_depth } else { 0.0 };
    let miss_3d = (miss_h * miss_h + (3.0 * miss_y).powi(2)).sqrt() + 4.0 * early_pen;
    JumpLanding { pos: [px, py, pz], miss_h, miss_y, early_land, miss_3d }
}

/// Optimal future BLJ velocity rung from `(pos, yaw, fvel)` considering both
/// the 1-frame `ACT_WALKING` turn cap (`±0x800`), real 4-quarter-step floor
/// clearance, and future `×1.498^k` speed pumps.
#[derive(Debug, Clone, Copy)]
pub struct WarpRung {
    /// Additional 2-frame BLJ pumps needed before launching (`0` = launch now!).
    pub pumps: u32,
    /// Predicted negative speed magnitude `|fv|` on the launch rung.
    pub target_speed: f32,
    /// Best 1-frame reachable `ACT_WALKING` facing yaw toward `WARP`.
    pub launch_yaw: i32,
    /// Un-turnable angle excess beyond `±0x800` (0 = perfectly alignable in 1 frame).
    pub angle_excess: i32,
    /// Exact quarter-step landing prediction on rung `pumps`.
    pub landing: JumpLanding,
    /// Total physics-based ETA in frames (pump cycles + settle/launch + miss/angle penalties).
    pub eta_frames: f64,
}

/// Searches all reachable future velocity rungs `s_k = max(16, -fvel) * 1.498^k`
/// (`k = 0..=18`, `s_k <= 14000`) and 1-frame reachable `ACT_WALKING` yaws
/// around `ideal_warp_yaw(pos)`, returning the rung minimizing total ETA.
pub fn best_warp_rung(pos: [f32; 3], yaw: i32, fvel: f32) -> WarpRung {
    let floors = grounds_floors();
    let target_yaw = ideal_warp_yaw(pos);
    let dyaw = wrap_s16(target_yaw - yaw);
    let center_launch = yaw + dyaw.clamp(-WALK_TURN_CAP, WALK_TURN_CAP);
    let angle_excess = (dyaw.abs() - WALK_TURN_CAP).max(0);
    // Angle excess past ±0x800 costs extra alignment/re-setup frames.
    let angle_pen = (angle_excess as f64) / 140.0;

    // Candidate 1-frame reachable launch yaws: sweep around ideal_warp_yaw
    // (capped to ±0x800 from current yaw) so Q-step 3 avoids the moat rim at y=-511
    // (e.g. TAS yaw 12201 vs dead-center 11945 vs blocked 11540).
    let mut yaw_cands = [0i32; 5];
    let mut n_yaws = 0usize;
    if angle_excess > 0 {
        yaw_cands[0] = center_launch;
        n_yaws = 1;
    } else {
        // Order: slightly north-west (+0x100 = ~12201) first, then center, then surrounding offsets.
        const OFFSETS: [i32; 5] = [0x100, 0x000, 0x200, -0x080, 0x300];
        for off in OFFSETS {
            let cand_dy = wrap_s16((target_yaw + off) - yaw);
            if cand_dy.abs() <= WALK_TURN_CAP {
                yaw_cands[n_yaws] = yaw + cand_dy;
                n_yaws += 1;
            }
        }
        if n_yaws == 0 {
            yaw_cands[0] = center_launch;
            n_yaws = 1;
        }
    }

    let base_s = (-fvel).max(16.0);
    let mut best: Option<(WarpRung, f64)> = None;
    let mut s = base_s;
    for k in 0..=18u32 {
        // Only spend triangle floor-probe cycles on speeds in the plausible moat-reach band;
        // far below 4500 u/f Mario cannot reach WARP regardless of floor mesh.
        let use_floors = if s >= 4500.0 && s <= 11500.0 { floors } else { None };
        let y_slice = if s >= 4500.0 && s <= 11500.0 { &yaw_cands[..n_yaws] } else { &yaw_cands[..1] };
        for &ly in y_slice {
            let landing = predict_jump_landing_with_floors(pos, ly, -s, use_floors);
            // 2 frames per stall pump + 8 frames (6 settle + 1 walk + 1 jump).
            let eta_frames = (2 * k) as f64 + 8.0 + (landing.miss_3d as f64) / 35.0 + angle_pen;
            // Tie-break clean warp hits (`miss_3d == 0`) by horizontal distance to warp center
            // so `overlay` aims squarely inside the 600u cylinder rather than grazing its edge.
            let h_tie = ((landing.pos[0] - WARP[0]).hypot(landing.pos[2] - WARP[2]) as f64) * 1e-4;
            let score = eta_frames + h_tie;
            let cand = WarpRung { pumps: k, target_speed: s, launch_yaw: ly, angle_excess, landing, eta_frames };
            if best.is_none_or(|(_, bs)| score < bs) {
                best = Some((cand, score));
            }
        }
        s *= BLJ_PUMP_RATIO;
        if s > 14000.0 {
            break;
        }
    }
    best.unwrap().0
}

fn mid_chain(s: &St) -> bool {
    matches!(s.action, ACT_LONG_JUMP | ACT_LONG_JUMP_LAND | ACT_LONG_JUMP_LAND_STOP | ACT_WALKING)
        && s.forward_vel <= -10.0
}

/// The grounds' east side: the bank, the climb and the stall's terrace.
fn east_side(s: &St) -> bool {
    s.pos[0] > 600.0 && s.pos[0] < 4200.0 && s.pos[2] > -600.0 && s.pos[2] < 1500.0
}

fn on_bank(s: &St) -> bool {
    s.hdist(BANK) < REGION_R && s.pos[1] < 100.0
}

fn at_stall(s: &St) -> bool {
    s.hdist(STALL) < 120.0 && s.pos[1] >= 680.0
}

/// Chain variants: bank launch yaw offset relative to `STALL_CLIMB_YAW_BASE`
/// (`12201`, all within `±0x800` of `ideal_warp_yaw(STALL) = 11945` so every
/// variant can snap onto the warp in 1 walking frame!), and the minimum launch
/// speed guard `stop`.
#[derive(Debug, Clone, Copy)]
pub struct Variant {
    pub side: i32,
    pub stop: f32,
}

const VARIANTS: [Variant; 4] = [
    Variant { side: 0x000, stop: 6050.0 },
    Variant { side: 0x180, stop: 6050.0 },
    Variant { side: -0x180, stop: 6050.0 },
    Variant { side: -0x300, stop: 6050.0 },
];

/// Convert a target world yaw into a full-magnitude controller stick `(sx, sy)`
/// relative to Mario's current camera yaw `s.cam_yaw`, adding back SM64's
/// `adjust_analog_stick` 6-unit deadband so small angles near `cam_yaw` never
/// clamp to zero!
fn stick_for_yaw(s: &St, world_yaw: i32) -> (i8, i8) {
    let rel = (world_yaw - s.cam_yaw as i32) as f32 * std::f32::consts::TAU / 65536.0;
    let t = 121.0;
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

/// Decomp-exact 3-phase PadOverlay for `Tech::MoatWarpBlj`:
/// 1. **Bank Setup (`!begun`):** Walks 1 frame at `yaw` (+ genome fine-tune),
///    crouch-slides, and starts the backwards long jump (`yaw` locked within
///    `±0x800` of `ideal_warp_yaw(STALL)`).
/// 2. **Climb & Stall Pumps (`pumps > 0`):** Uses `blj::overlay_exit` (which
///    automatically wraps `pausebuf::maybe` when `OBRRT_PAUSE_BUF=1` and stops
///    buffering once wall-stalled!), while holding sideways wall-pin stick on
///    high-speed `ACT_LONG_JUMP` stall frames so Mario stays wedged at `STALL`
///    (`(931.6, 716.9, -70.8)`) instead of launching prematurely.
/// 3. **Exact 2-Frame Warp Launch (`at_stall && pumps == 0`):**
///    - Holds `Z` + neutral stick `(0, 0)` through `ACT_LONG_JUMP_LAND` (`action_timer < 5`)
///      so `sLongJumpLandAction` finishes in place at `STALL`.
///    - On `ACT_LONG_JUMP_LAND` (`action_timer >= 5`) / `ACT_LONG_JUMP_LAND_STOP`:
///      holds `Z` and aims stick directly at `rung.launch_yaw` (with SM64 deadband
///      + small genome fine-tune `±0x180`) -> enters `ACT_WALKING` with `faceAngle[1]`
///      aligned to `WARP` and clearing Q-step 3 moat rim!
///    - On `ACT_WALKING`: releases `Z`, presses `A_BUTTON` with neutral stick ->
///      `ACT_JUMP` -> 4 air quarter-steps straight into `VCutM`!
pub fn overlay(yaw: i32, stop: f32) -> PadOverlay {
    use obrrt_core::GamePad;
    use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
    obrrt_core::geo::want_static_floors();
    let rule = blj::overlay_exit(BANK, yaw, 0.0, None, stop, true);
    PadOverlay::keyed(move |traj, played, genome| {
        let s = traj.last().unwrap();
        let begun = mid_chain(&traj[0]) || traj.iter().any(|t| t.action == ACT_LONG_JUMP);

        // First forward long-jump arc off the bank: steer backwards + slightly north (`+0x7c00`,
        // downhill along the 71.6° bank normal `nz = -0.316`) so Mario lands deep on the steep
        // bank (`y ~ -45`, `fv <= -15.5`) and stays grounded into the slope BLJ chain!
        if begun && !mid_chain(&traj[0]) && s.action == ACT_LONG_JUMP && !traj.iter().any(|t| t.action == ACT_LONG_JUMP_LAND) {
            let arc_yaw = s.yaw as i32 + 0x7c00 + (genome.stick_x as i32 * 0x1000 / 128);
            let b = stick_for_yaw(s, arc_yaw);
            return (GamePad::new(Z_TRIG, b.0, b.1), true);
        }

        if begun {
            let speed = -s.forward_vel;
            let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
            if at_stall(s) && speed >= 500.0 && s.play_mode == 0 {
                let rung = best_warp_rung(s.pos, s.yaw as i32, s.forward_vel);
                // Trust exact quarter-step physics (`miss_3d < 1.0` -> lands inside 600u WARP disc
                // with `y <= -765.0`: requires >= 6095.6 at y=716.9, or >= 6005.6 at y=694.4!).
                let ready = speed >= 5500.0 && rung.pumps == 0 && rung.landing.miss_3d < 1.0;
                // Phase 3: Physics-guided launch once at optimal rung!
                if ready {
                    if s.action == ACT_WALKING {
                        // Frame f1828: press A with neutral stick -> ACT_JUMP 4 air quarter-steps into WARP!
                        return (GamePad::new(A_BUTTON, 0, 0), false);
                    }
                    if s.action == ACT_LONG_JUMP_LAND_STOP
                        || (s.action == ACT_LONG_JUMP_LAND && s.action_timer >= 5)
                    {
                        // Frame f1827: keep Z held (no Z_PRESSED edge), aim stick at rung.launch_yaw -> ACT_WALKING!
                        let aim = rung.launch_yaw + (genome.stick_x as i32 * 0x180 / 128);
                        let (sx, sy) = stick_for_yaw(s, aim);
                        return (GamePad::new(Z_TRIG, sx, sy), true);
                    }
                    if s.action == ACT_LONG_JUMP_LAND {
                        // Frames f1821-1826: settle in place until sLongJumpLandAction (6f) completes.
                        return (GamePad::new(Z_TRIG, 0, 0), false);
                    }
                }
                // Phase 2b (Wall-stall pumps): unbuffered 2-frame wall-pin pumps at STALL!
                // If Mario just wedged on the north edge (`z < -85.0`, e.g. `-110.6`),
                // first steer backwards-south (`yaw - 0x6e70` = `yaw + 0x9190`, matching
                // TAS f1814-1815 `int_yaw = -15484`) to tuck into the pocket at `z = -70.8`.
                // Once tucked (`z >= -85.0`), hold sideways into the wall (`yaw + 0x2c00`,
                // matching TAS f1816-1820 `int_yaw = 24045`) to pump rock-solid to -6098!
                // On the final `ready` air landing frame (`f1821`), shift to backward-sideways
                // (`yaw + 0x6200`, matching TAS `int_yaw = -27314`) so air drag is only +1.23 u/f
                // instead of +3.06 u/f, keeping `|fv| >= 6096` and landing cleanly at `y <= -765.0`!
                let (base_pin, pin_span) = if ready {
                    // Final ready air landing frame (f1821): exact TAS +0x632b (-27314) stays
                    // pinned at STALL with only +1.23 u/f air drag so |fv| >= 6096 -> y <= -765.0!
                    (0x6300, 0x300)
                } else if s.pos[2] < -85.0 {
                    // North edge tuck (f1814): exact TAS -0x6e70 slides into z = -70.8.
                    (-0x6e70, 0x1200)
                } else if s.action == ACT_LONG_JUMP && speed < 2000.0 {
                    // Low-speed air landing at z = -70.8 (f1815): exact TAS -0x6200.
                    (-0x6200, 0x1200)
                } else if speed >= 3500.0 && s.action == ACT_LONG_JUMP_LAND {
                    // Final pump 4067 -> 6098.1 (f1820): +0x3800 inside [+0x2000, +0x4000] keeps
                    // |fv| >= 6098.0 so post-walk |fv| >= 6095.6 -> Q-step 4 y <= -765.05 (WARP!).
                    (0x3800, 0x800)
                } else {
                    // Mid-ladder wall pin (f1816-1819, 1815 -> 2718 -> 4067): TAS +0x2c00.
                    (0x2c00, 0x1400)
                };
                let pin_yaw = s.yaw as i32 + base_pin + (genome.stick_x as i32 * pin_span / 128);
                let (px, py) = stick_for_yaw(s, pin_yaw);
                if s.action == ACT_LONG_JUMP {
                    return (GamePad::new(Z_TRIG, px, py), true);
                }
                if s.action == ACT_LONG_JUMP_LAND && !ready {
                    let btn = if held_a { Z_TRIG } else { A_BUTTON | Z_TRIG };
                    return (GamePad::new(btn, px, py), true);
                }
            }
            // On slope climb press frames (`ACT_LONG_JUMP_LAND`, not yet at wall stall):
            // 1. Bias stick backwards (`yaw + 0x8000 ± 45°` GA steering) instead of neutral `(0,0)`
            //    so Mario gains the full -1.5x speed per press and stays grounded past the 40° transition.
            // 2. Quarter-step wall-capture pause-buffer scheduling (in `Auto` mode via `B_BUTTON`):
            //    - Pause-buffer while `speed in [300, 680]` (building speed before running out of slope),
            //    - Glide unbuffered around `speed ~ 700..1000` when `dx = pos.x - 931.6 > next_spd * 0.45`
            //      so Mario glides cleanly up to ~280u east of `x = 931.6`,
            //    - Pause-buffer on wall impact (`dx <= next_spd * 0.45 && next_spd <= 1450`) so Q-step 1
            //      wedges Mario dead-on at `x = 931.6` (<= 360u/qstep) instead of teleporting through!
            let climb_g = if s.action == ACT_LONG_JUMP_LAND && !held_a {
                let dx = (s.pos[0] - STALL[0]).max(0.0);
                let next_spd = speed * 1.5;
                let impact = speed >= 480.0 && next_spd <= 1450.0 && dx <= next_spd * 0.45;
                // On the wall-capture impact press (`impact`), bias sideways-north (`+0x6980`,
                // matching TAS f1810) so Mario wedges at `x = 931.61` (the wide 45° stall pocket)
                // instead of `x = 931.12`!
                let (base_back, back_span) = if impact { (0x6980, 0x800) } else { (0x8000, 0x2000) };
                let back_yaw = s.yaw as i32 + base_back + (genome.stick_x as i32 * back_span / 128);
                let (bx, by) = stick_for_yaw(s, back_yaw);
                let auto_buf = (speed >= 300.0 && speed < 480.0 && dx > 350.0) || impact;
                // XOR with genome `B_BUTTON` so default neutral genome hits the exact capture window
                // while the GA can still explore +/- 1 buffered press!
                let want_buf = auto_buf ^ (genome.button & B_BUTTON != 0);
                let btn = if want_buf { genome.button | B_BUTTON } else { genome.button & !B_BUTTON };
                GamePad::new(btn, bx, by)
            } else {
                genome
            };
            return rule.pad_keyed(traj, played, climb_g);
        }

        // Phase 1: Bank setup — turn & accelerate cleanly toward `target_yaw`
        // until aligned (`|dyaw| <= 0x380`) AND fast enough (`forward_vel >= 8.0`,
        // matching TAS f1760 `fv=8.91` -> f1761 `Z` slope-accel `11.75 > 10.0`!)
        // to trigger `ACT_CROUCH_SLIDE`, then `A+Z` into backwards `ACT_LONG_JUMP`!
        let target_yaw = yaw + genome.stick_x as i32 * 0x400 / 128;
        let dyaw = wrap_s16(target_yaw - s.yaw as i32).abs();
        match s.action {
            ACT_CROUCH_SLIDE => {
                let b = stick_for_yaw(s, s.yaw as i32 + 0x8000);
                (GamePad::new(A_BUTTON | Z_TRIG, b.0, b.1), false)
            }
            ACT_WALKING if dyaw <= 0x380 && s.forward_vel >= 8.0 => {
                // Pull backwards on the Z crouch-slide frame (matching TAS f1761)
                // so Mario stays above the water edge before launching ACT_LONG_JUMP!
                let b = stick_for_yaw(s, target_yaw + 0x8000);
                (GamePad::new(Z_TRIG, b.0, b.1), false)
            }
            _ if s.controllable() => {
                // Near the water's edge (`y < -150`), bias walk-in slightly upslope (`-0x200`)
                // so Mario stays dry (`y > -181.6`) while building `forward_vel >= 8.0`.
                let walk_yaw = if s.pos[1] < -150.0 { target_yaw - 0x200 } else { target_yaw };
                let f = stick_for_yaw(s, walk_yaw);
                (GamePad::new(0, f.0, f.1), traj.len() <= 2)
            }
            _ => (genome, false),
        }
    })
}

pub struct MoatWarpBlj {
    start: [f32; 3],
    yaw: i32,
    v: Variant,
    cell: [i32; 2],
}

impl MoatWarpBlj {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !on() || !Self::base(b) {
            return;
        }
        obrrt_core::geo::want_static_floors();
        let (start, base_yaw) = if mid_chain(b) {
            (b.pos, b.yaw as i32)
        } else if on_bank(b) {
            (b.pos, aim_yaw_to_stall(b.pos))
        } else {
            (BANK, STALL_CLIMB_YAW_BASE)
        };
        let cell = [(start[0] / 400.0).round() as i32, (start[2] / 400.0).round() as i32];
        for v in VARIANTS {
            // Mid-chain yaw is already locked: emit one objective using the current yaw.
            if mid_chain(b) && v.side != 0 {
                continue;
            }
            let yaw = if mid_chain(b) { base_yaw } else { base_yaw + v.side };
            out.push(Arc::new(MoatWarpBlj { start, yaw, v, cell }));
        }
    }

    fn base(s: &St) -> bool {
        s.level == LEVEL_GROUNDS
            && !s.has_star(COURSE_VCUTM, 0)
            && !s.holding
            && ((s.controllable() && on_bank(s)) || (mid_chain(s) && east_side(s) && s.play_mode == 0))
    }
}

impl Objective for MoatWarpBlj {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn kind(&self) -> &'static str {
        "Tech::MoatWarpBlj"
    }
    fn key(&self) -> String {
        format!("Tech::MoatWarpBlj {:?} side {:#x} stop {}", self.cell, self.v.side, self.v.stop)
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::base(b) { 12.0 } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::base(s) && s.hdist(self.start) < 600.0
    }
    // Setup (~10) + climb (~40) + stall pumps (~12) + settle/walk/jump (~8), room for pause buffers.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 32, generations: 6, horizon: 150 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let sp = blj::chain_step(s, mem);
        let chained = mid_chain(start) || sp > 0.0 || mem.flags & blj::M_ON != 0;
        let warped = s.level == LEVEL_VCUTM
            || (s.level == LEVEL_GROUNDS && s.action == ACT_DISAPPEARED && s.hdist(WARP) < 700.0);
        if warped {
            return if chained { Eta::Done } else { Eta::Lost };
        }
        if s.level != LEVEL_GROUNDS || !s.alive() {
            return Eta::Lost;
        }

        let speed = -s.forward_vel;

        // Phase 3 / Phase 2 (on or near the wall stall): use exact quarter-step
        // landing + future velocity-rung + 1-frame angle-alignment physics!
        if at_stall(s) && speed >= 300.0 {
            let rung = best_warp_rung(s.pos, s.yaw as i32, s.forward_vel);
            // Smooth countdown during the 6-frame LONG_JUMP_LAND settle -> ACT_WALKING -> ACT_JUMP!
            let settle_adj = if rung.pumps == 0 {
                if s.action == ACT_WALKING {
                    -7.0
                } else if s.action == ACT_LONG_JUMP_LAND_STOP {
                    -6.0
                } else if s.action == ACT_LONG_JUMP_LAND {
                    -(s.action_timer.min(5) as f64)
                } else {
                    0.0
                }
            } else {
                0.0
            };
            // Tiny reward for being tightly wedged at STALL itself.
            let stall_off = (hd(s.pos, STALL) as f64) / 200.0;
            return Eta::Frames((rung.eta_frames + settle_adj + stall_off).max(0.5));
        }

        // Phase 1 (bank setup & slope climb to STALL):
        // Combine BLJ build ETA + climb distance to STALL + angle alignment to
        // `ideal_warp_yaw(STALL)` + velocity-phase alignment once speed >= 180!
        let climb_eta = blj::build_eta(s, Some(self.start), FAST) + (hd(s.pos, STALL) as f64) / 140.0;
        let dyaw_stall = wrap_s16(ideal_warp_yaw(STALL) - s.yaw as i32).abs();
        // Penalize bank/climb yaws that cannot turn onto the warp in 1 walking frame (±0x800)
        // OR whose backward ray misses the castle wall stall `(931.6, 716.8, -111.8)`.
        let angle_pen = if speed > 10.0 || matches!(s.action, ACT_LONG_JUMP | ACT_LONG_JUMP_LAND) {
            let turn_pen = ((dyaw_stall - WALK_TURN_CAP).max(0) as f64) / 140.0;
            let ray_pen = (stall_line_miss(s.pos, s.yaw as i32) as f64) / 80.0;
            turn_pen + ray_pen
        } else {
            0.0
        };
        // Once climbing fast (>= 180 u/f), gently guide the speed phase toward a
        // rung that lands inside WARP from STALL!
        let phase_pen = if speed >= 180.0 {
            let rung = best_warp_rung(STALL, s.yaw as i32, s.forward_vel);
            (rung.landing.miss_3d as f64) / 70.0
        } else {
            0.0
        };
        Eta::Frames(climb_eta + 16.0 + angle_pen + phase_pen)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if at_stall(s) || s.forward_vel < -FAST {
            Some(WARP)
        } else {
            Some(blj::steer(s, STALL))
        }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(overlay(self.yaw, self.v.stop))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level == LEVEL_GROUNDS && !s.has_star(COURSE_VCUTM, 0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn quarter_step_landing_matches_2026_120star_tas() {
        // Exact pre-walk state at end of f1826 in ref/tas/120_first2.csv:
        // pos=(931.6, 716.86, -70.8) (printed as 716.9), post-walk yaw=12201, pre-walk fv=-6096.62
        // -> f1828 lands at (-3482, -765.0, -1977.4).
        let land = predict_jump_landing([931.6, 716.86, -70.8], 12201, -6096.62);
        assert!(!land.early_land, "Q-steps 1..3 must not hit moat floor early");
        assert!((land.pos[1] - (-765.0)).abs() < 1.0, "predicted y={} expected -765.0", land.pos[1]);
        assert!((land.pos[2] - (-1977.4)).abs() < 2.0, "predicted z={} expected -1977.4", land.pos[2]);
        assert_eq!(land.miss_h, 0.0, "must land inside 600u warp disc: pos={:?}", land.pos);
        assert_eq!(land.miss_y, 0.0, "must overlap warp height <= -765: y={}", land.pos[1]);
        assert_eq!(land.miss_3d, 0.0);
    }

    #[test]
    fn velocity_ladder_identifies_exact_4_pump_tas_rung_and_rejects_bad_phase() {
        // f1813 stall arrival: fv=-1211.08, yaw=12803 -> 4 pumps (-1815 -> -2718 -> -4070 -> -6097) hits WARP!
        let good = best_warp_rung([931.6, 716.9, -70.8], 12803, -1211.08);
        assert_eq!(good.pumps, 4, "expected 4 pumps from -1211, got {:?}", good);
        assert_eq!(good.angle_excess, 0, "12803 is within ±0x800 of ideal_warp_yaw(STALL)");
        assert_eq!(good.landing.miss_3d, 0.0, "4th pump rung must hit WARP cleanly: {:?}", good.landing);

        // Misaligned velocity phase (-1500 -> 2247 -> 3366 -> 5042 -> 7553 skips right over [6096, 6626]!):
        let bad_phase = best_warp_rung([931.6, 716.9, -70.8], 12803, -1500.0);
        assert!(bad_phase.landing.miss_3d > 200.0, "misaligned phase should have large miss: {:?}", bad_phase);
        assert!(good.eta_frames < bad_phase.eta_frames, "good phase ETA {} must beat bad phase {}", good.eta_frames, bad_phase.eta_frames);

        // Misaligned yaw (+0x2000 off downhill = 28113, ~89° off warp):
        let bad_yaw = best_warp_rung([931.6, 716.9, -70.8], 28113, -1211.08);
        assert!(bad_yaw.angle_excess > 10000);
        assert!(good.eta_frames + 50.0 < bad_yaw.eta_frames);
    }
}
