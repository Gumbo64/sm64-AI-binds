//! `Tech::ThiBlj` (`thiblj`): Tiny-Huge Island Huge Island (`LEVEL_THI`, area 1)
//! BLJs decoded from `tasvideos-7310M-120star.m64` (~54:56, `V077 THI:100c+S3` and
//! `V079 THI:S5`), working identically on both US and JP ROMs:
//!
//! 1. **Site 1 — Hillside Two-Stage Slope -> Red Coin Cave (`L13A3` `(400, -511, 760)`)**:
//!    Used twice in `7310M` (`V077` BLJ #1, peak `-250.3`; `V079` BLJ #4, peak `-373.4`):
//!    - **`thi-beach-hillside` (Stage A — Beach Steep Slope)**:
//!      `(-2600, -3150, 5475)`, facing `yaw = -6680`, floor normal `(-0.12, 0.44, 0.89)`.
//!      Pause-buffered BLJ (`START` on `ACT_LONG_JUMP_LAND` press frames while on the
//!      steep beach slope `ny < 0.72` at `-14..-95`) builds `-16 -> -23 -> -34 -> -50 -> -71`
//!      without sliding off the narrow beach face, leaping onto the mid-hill grass slope,
//!      where unbuffered 2-frame `A+Z` / `Z` chaining immediately rockets to `-250..-373`
//!      and straight into Red Coin Cave (`L13A3`).
//!    - **`thi-midhill-cave` (Stage B — Mid-Hill Grass Slope, zero pause)**:
//!      `(-1500, -2850, 4150)`, facing `yaw = -6680`, floor normal `(-0.03, 0.92, 0.39)`.
//!      Starts directly on the grass slope for archive cells already up the hill; pure
//!      2-frame alternating `A+Z` / `Z` builds `-76 -> -113 -> -169 -> -251 -> -373`
//!      in 7 frames directly to Red Coin Cave (`L13A3`).
//!
//! 2. **Site 2 — Low-Ceiling Overhang -> Island-Wide HyperWalk (`V077` BLJ #2, peak `-385.0`)**:
//!    - **`thi-overhang`**: right outside the Red Coin Cave exit ledge at
//!      `(-2340, -511, 4745)`, facing `yaw = +13262` on flat ground under the low
//!      overhang ceiling (`vy` bonks immediately on frame 1 of each long jump).
//!      Pure NO-PAUSE 2-frame `A+Z` / `Z` builds `-2.6 -> -385.0` in 25 frames, exiting
//!      into `ACT_WALKING` (`fv = -376`) for an island-wide `Tech::HyperWalk` around
//!      Huge Island (`(-4270, -511, 4072) -> (-2377, -619, -4815) -> (7015, -1535, -4591)`).
//!
//! 3. **Site 3 — East Ramp -> Koopa the Quick Flag (`V077` BLJ #3, peak `-128.3`)**:
//!    - **`thi-koopa-ramp`**: on the gentle `7°` east ramp at `(5735, -2047, -640)`,
//!      facing `yaw = -10` (facing `+z`, moving `-z` up the ramp, `fn = (0, 0.99, 0.12)`).
//!      Pure NO-PAUSE 2-frame `A+Z` / `Z` builds `-15 -> -128.3` straight into Koopa
//!      the Quick's Flag at `(7208, -1535, -6046)`.

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, START_BUTTON};
use obrrt_core::layout::LEVEL_THI;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

use super::blj::{
    self, ACT_LONG_JUMP, ACT_LONG_JUMP_LAND, CHAIN_BUILT, M_ON, M_SEEN, aligned_ok, build_eta,
    button, is_start, long_jumping, staged_overlay_custom, steer,
};
use super::pausebuf;

/// Huge Island area index inside `LEVEL_THI`.
pub const THI_HUGE_AREA: u8 = 1;
/// Red Coin Cave area index inside `LEVEL_THI`.
pub const THI_CAVE_AREA: u8 = 3;

/// One decoded Tiny-Huge Island BLJ site.
#[derive(Clone, Copy)]
pub struct ThiSpot {
    pub name: &'static str,
    /// Launch region center and activation radius.
    pub start: [f32; 3],
    pub start_radius: f32,
    /// Facing yaw for the BLJ (Mario faces downhill / away from travel direction).
    pub yaw: i32,
    /// Short run-up distance before `start` against `yaw`.
    pub run_up: f32,
    /// Exit destination (and optional area warp such as Red Coin Cave `L13A3`).
    pub goal: [f32; 3],
    pub goal_radius: f32,
    pub dest_area: Option<u8>,
    /// Backwards speed target for clean `Tech::HyperWalk` handoff.
    pub handoff: f32,
    /// Max speed to keep pressing `A` before releasing into free exit.
    pub stop_speed: f32,
    /// Rollout horizon (frames).
    pub horizon: usize,
    /// Auto-pause-buffer steep-slope (`ny < 0.72`) low-speed presses (`-14..-95`)
    /// so Mario doesn't slide off the narrow beach slope before leaping to Stage B.
    pub steep_pause: bool,
}

pub const THI_SPOTS: &[ThiSpot] = &[
    // Site 1 Stage A: Beach Steep Slope -> Stage B Mid-Hill -> Red Coin Cave (L13A3).
    ThiSpot {
        name: "thi-beach-hillside",
        start: [-2600.0, -3150.0, 5475.0],
        start_radius: 1200.0,
        yaw: -6680,
        run_up: 45.0,
        goal: [400.0, -511.0, 760.0],
        goal_radius: 450.0,
        dest_area: Some(THI_CAVE_AREA),
        handoff: 220.0,
        stop_speed: 400.0,
        horizon: 220,
        steep_pause: true,
    },
    // Site 1 Stage B: Mid-Hill Grass Slope -> Red Coin Cave (L13A3), zero pause.
    ThiSpot {
        name: "thi-midhill-cave",
        start: [-1500.0, -2850.0, 4150.0],
        start_radius: 1000.0,
        yaw: -6680,
        run_up: 45.0,
        goal: [400.0, -511.0, 760.0],
        goal_radius: 450.0,
        dest_area: Some(THI_CAVE_AREA),
        handoff: 220.0,
        stop_speed: 400.0,
        horizon: 180,
        steep_pause: false,
    },
    // Site 2: Low-Ceiling Overhang outside Red Coin Cave -> Island-Wide HyperWalk.
    ThiSpot {
        name: "thi-overhang",
        start: [-2340.0, -511.0, 4745.0],
        start_radius: 900.0,
        yaw: 13262,
        run_up: 40.0,
        goal: [-4270.0, -511.0, 4072.0],
        goal_radius: 500.0,
        dest_area: None,
        handoff: 250.0,
        stop_speed: 420.0,
        horizon: 180,
        steep_pause: false,
    },
    // Site 3: Gentle 7-deg East Ramp -> Koopa the Quick Flag (7208, -1535, -6046).
    ThiSpot {
        name: "thi-koopa-ramp",
        start: [5735.0, -2047.0, -640.0],
        start_radius: 1000.0,
        yaw: -10,
        run_up: 50.0,
        goal: [7208.0, -1535.0, -6046.0],
        goal_radius: 550.0,
        dest_area: None,
        handoff: 110.0,
        stop_speed: 220.0,
        horizon: 180,
        steep_pause: false,
    },
];

/// Setup point `run_up` before `spot.start` against `spot.yaw`.
fn pre_point(spot: &ThiSpot) -> [f32; 3] {
    let r = spot.yaw as f32 * std::f32::consts::TAU / 65536.0;
    [
        spot.start[0] - spot.run_up * r.sin(),
        spot.start[1],
        spot.start[2] - spot.run_up * r.cos(),
    ]
}

/// Re-jump detector extending `blj::rejump` to also recognize same-frame low-ceiling
/// overhang landings (`ACT_LONG_JUMP_LAND -> ACT_LONG_JUMP_LAND` where the ceiling
/// clamps `vy` to `<= 0` on frame 1 while `forward_vel` still jumps `~1.5x`).
fn thi_rejump(pa: u32, pfv: f32, s: &St) -> bool {
    if pa != ACT_LONG_JUMP_LAND || !long_jumping(s) || pfv >= -1.0 {
        return false;
    }
    let ratio_ok = (s.forward_vel - 1.5 * pfv).abs() <= 6.0 && s.forward_vel < pfv - 1.2;
    if !ratio_ok {
        return false;
    }
    // Either airborne / rising (normal slope/ramp BLJ) or same-frame ceiling-bonk landing.
    s.action == ACT_LONG_JUMP || s.vel[1] > 20.0 || s.action == ACT_LONG_JUMP_LAND
}

/// Per-frame BLJ chain tracker (mirrors `blj::chain_step`, using [`thi_rejump`] so
/// Site 2's same-frame ceiling-bonk re-jumps are credited cleanly).
pub fn thi_chain_step(s: &St, mem: &mut Mem) -> f32 {
    if mem.flags & M_SEEN != 0 {
        if thi_rejump(mem.f[0] as u32, mem.f[1] as f32, s) {
            mem.flags |= M_ON;
        }
        if mem.flags & M_ON != 0 && long_jumping(s) {
            mem.f[2] = mem.f[2].max(-s.forward_vel as f64);
        }
    }
    mem.flags |= M_SEEN;
    mem.f[0] = s.action as f64;
    mem.f[1] = s.forward_vel as f64;
    mem.f[2] as f32
}

/// Steep-slope auto pause-buffer wrapper for Site 1 Stage A (`thi-beach-hillside`):
/// - Respects `OBRRT_PAUSE_BUF=0` (disabled if explicitly turned off).
/// - On `ACT_LONG_JUMP_LAND` press frames when `floor_normal[1] < 0.72` (steep beach
///   slope) and `14.0 <= -forward_vel < 95.0` (not wall-stalled), automatically injects
///   `START_BUTTON` + 3-frame `pausebuf::TAIL` so Mario holds the narrow slope without
///   needing 4 consecutive lucky genome `B_BUTTON` rolls.
/// - Once Mario leaps onto Stage B (`ny >= 0.72`, mid-hill grass slope), automatically
///   reverts to fast unbuffered 2-frame `A+Z` / `Z` chaining (still allowing genome
///   `B_BUTTON` selective buffering via `pausebuf::maybe_min(..., 14.0)`).
fn wrap_thi_pause(inner: PadOverlay, steep_pause: bool) -> PadOverlay {
    let base = pausebuf::maybe_min(inner, 14.0);
    if !steep_pause || obrrt_core::flags::var("OBRRT_PAUSE_BUF").ok().as_deref() == Some("0") {
        return base;
    }
    PadOverlay::keyed(move |traj, played, genome| {
        // Check if an auto steep-slope pause sequence is already mid-tail.
        if let Some(j) = played
            .iter()
            .rposition(|p| p.button & (A_BUTTON | START_BUTTON) == A_BUTTON | START_BUTTON)
        {
            let tail = pausebuf::TAIL;
            let k = played.len() - 1 - j;
            if k < tail.len() && played[j + 1..].iter().zip(tail).all(|(p, t)| p.button == t) {
                return (GamePad::new(tail[k], 0, 0), false);
            }
        }
        let (pad, key) = base.pad_keyed(traj, played, genome);
        let Some(s) = traj.last() else {
            return (pad, key);
        };
        let stalled = traj.len() >= 2
            && traj[traj.len() - 2].play_mode == 0
            && s.action == ACT_LONG_JUMP_LAND
            && {
                let a = traj[traj.len() - 2].pos;
                let b = s.pos;
                (a[0] - b[0]).abs() + (a[2] - b[2]).abs() < 1.0
            };
        let on_steep_beach = s.play_mode == 0
            && s.action == ACT_LONG_JUMP_LAND
            && pad.button & A_BUTTON != 0
            && pad.button & START_BUTTON == 0
            && s.floor_normal[1] < 0.72
            && (-s.forward_vel >= 14.0 && -s.forward_vel < 95.0)
            && !stalled;
        if on_steep_beach {
            return (
                GamePad::new((pad.button & !B_BUTTON) | START_BUTTON, pad.stick_x, pad.stick_y),
                key,
            );
        }
        (pad, key)
    })
}

pub struct ThiBlj {
    spot: &'static ThiSpot,
}

impl ThiBlj {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if b.level as u32 != LEVEL_THI || b.area != THI_HUGE_AREA {
            return;
        }
        for spot in THI_SPOTS {
            let o = ThiBlj { spot };
            if o.start(b) {
                out.push(Arc::new(o));
            }
        }
    }

    fn in_area(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_THI && s.area == THI_HUGE_AREA
    }

    fn start(&self, s: &St) -> bool {
        // Active near the launch site when controllable, not holding, and not already
        // past the spot's handoff speed (once fast, `Tech::HyperWalk` takes over).
        self.in_area(s)
            && s.controllable()
            && !s.holding
            && s.forward_vel > -self.spot.handoff.min(CHAIN_BUILT)
            && s.dist(self.spot.start) < self.spot.start_radius
    }

    fn arrived(&self, s: &St) -> bool {
        if self
            .spot
            .dest_area
            .is_some_and(|a| s.level as u32 == LEVEL_THI && s.area == a)
        {
            return true;
        }
        self.in_area(s) && s.alive() && s.dist(self.spot.goal) < self.spot.goal_radius
    }
}

impl Objective for ThiBlj {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::ThiBlj"
    }

    fn key(&self) -> String {
        format!("Tech::ThiBlj {}", self.spot.name)
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if self.start(b) { 8.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        self.start(s)
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 48,
            generations: 7,
            horizon: self.spot.horizon,
        })
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let first = is_start(mem);
        let sp = thi_chain_step(s, mem);
        let target = self.spot.handoff;
        let slow = start.forward_vel > -target;
        let built_min = target.min(CHAIN_BUILT);
        let built = sp >= built_min;
        let speed_ok = slow
            && !first
            && sp > 0.0
            && self.in_area(s)
            && s.alive()
            && long_jumping(s)
            && s.forward_vel <= -target
            && aligned_ok(s, self.spot.goal);
        let place_ok = built && (self.arrived(s) || s.stars > start.stars);
        if speed_ok || place_ok {
            return Eta::Done;
        }
        if !self.in_area(s) || !s.alive() {
            return Eta::Lost;
        }
        let pre = pre_point(self.spot);
        let speed = build_eta(s, Some(pre), target);
        let place = if built {
            ((s.dist(self.spot.goal) - self.spot.goal_radius).max(0.0)
                / (-s.forward_vel).max(obrrt_core::PACE as f32)) as f64
        } else {
            f64::INFINITY
        };
        Eta::Frames(speed.min(place))
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn success_value(&self) -> f64 {
        3.5
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.forward_vel < -80.0 && !long_jumping(s) {
            return Some(self.spot.goal);
        }
        if long_jumping(s) {
            return Some(steer(s, self.spot.goal));
        }
        Some(pre_point(self.spot))
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let inner = staged_overlay_custom(
            self.spot.start,
            self.spot.yaw,
            self.spot.run_up,
            None,
            self.spot.stop_speed,
            true,
        );
        Some(wrap_thi_pause(inner, self.spot.steep_pause))
    }

    fn steer_button(&self, s: &St) -> u16 {
        button(s)
    }
}

/// Silence unused import warning when `blj` helper functions evolve.
#[allow(dead_code)]
fn _keep_blj_ref() {
    let _ = blj::CHAIN_SPEED;
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::buttons::Z_TRIG;
    use obrrt_core::layout::LEVEL_BOB;
    use obrrt_core::version;

    #[test]
    fn generates_all_four_spots_version_agnostically() {
        // Unconditionally applies to both US and JP ROMs (empty version filter).
        assert!(version::applies(&[]));
        for spot in THI_SPOTS {
            let s = st(LEVEL_THI, THI_HUGE_AREA, spot.start, ACT_WALKING);
            let mut out = Vec::new();
            ThiBlj::generate(&s, &mut out);
            assert!(
                out.iter().any(|o| o.key() == format!("Tech::ThiBlj {}", spot.name)),
                "missing {}",
                spot.name
            );
        }
        // Does not fire in Tiny Island (area 2), Cave (area 3), or another level.
        let tiny = st(LEVEL_THI, 2, THI_SPOTS[0].start, ACT_WALKING);
        let mut out = Vec::new();
        ThiBlj::generate(&tiny, &mut out);
        assert!(out.is_empty());

        let bob = st(LEVEL_BOB, 1, THI_SPOTS[0].start, ACT_WALKING);
        ThiBlj::generate(&bob, &mut out);
        assert!(out.is_empty());
    }

    #[test]
    fn overhang_same_frame_ceiling_bonk_rejump_reaches_done() {
        let spot = THI_SPOTS.iter().find(|s| s.name == "thi-overhang").unwrap();
        let obj = ThiBlj { spot };
        let start = st(LEVEL_THI, THI_HUGE_AREA, spot.start, ACT_WALKING);
        let mut mem = Mem::default();
        let e0 = obj.eta(&start, &start, &mut mem);
        assert!(matches!(e0, Eta::Frames(_)));

        // Simulate same-frame ceiling-bonk ACT_LONG_JUMP_LAND -> ACT_LONG_JUMP_LAND x1.5 chain.
        let mut prev_eta = match e0 {
            Eta::Frames(f) => f,
            _ => unreachable!(),
        };
        for fv in [-16.0f32, -24.0, -36.0, -54.0, -81.0, -121.5, -182.2, -273.0] {
            let mut s = st(LEVEL_THI, THI_HUGE_AREA, spot.start, ACT_LONG_JUMP_LAND);
            s.forward_vel = fv;
            s.vel[1] = -2.0; // ceiling bonked on frame 1!
            let e = obj.eta(&s, &start, &mut mem);
            if fv <= -spot.handoff {
                assert!(matches!(e, Eta::Done), "expected Done at fv={fv}, got {e:?}");
            } else {
                let Eta::Frames(f) = e else {
                    panic!("expected Frames at fv={fv}, got {e:?}");
                };
                assert!(f < prev_eta, "ETA must decrease at fv={fv}: {f} vs {prev_eta}");
                prev_eta = f;
            }
        }
    }

    #[test]
    fn hillside_cave_entry_and_koopa_ramp_handoff_succeed() {
        // 1. Hillside -> Red Coin Cave (L13A3) arrival after chain built.
        let hill = &THI_SPOTS[0];
        let obj = ThiBlj { spot: hill };
        let start = st(LEVEL_THI, THI_HUGE_AREA, hill.start, ACT_WALKING);
        let mut mem = Mem::default();
        let _ = obj.eta(&start, &start, &mut mem);
        let mut l1 = st(LEVEL_THI, THI_HUGE_AREA, hill.start, ACT_LONG_JUMP_LAND);
        l1.forward_vel = -80.0;
        let _ = obj.eta(&l1, &start, &mut mem);
        let mut l2 = st(LEVEL_THI, THI_HUGE_AREA, [-1450.0, -2800.0, 4000.0], ACT_LONG_JUMP);
        l2.forward_vel = -120.0;
        let _ = obj.eta(&l2, &start, &mut mem);
        let cave = st(LEVEL_THI, THI_CAVE_AREA, [0.0, 0.0, 0.0], ACT_WALKING);
        assert!(matches!(obj.eta(&cave, &start, &mut mem), Eta::Done));

        // 2. Koopa Ramp hits Done at handoff (-110, matching 7310M's -128.3).
        let ramp = THI_SPOTS.iter().find(|s| s.name == "thi-koopa-ramp").unwrap();
        let obj = ThiBlj { spot: ramp };
        let start = st(LEVEL_THI, THI_HUGE_AREA, ramp.start, ACT_WALKING);
        let mut mem = Mem::default();
        let _ = obj.eta(&start, &start, &mut mem);
        let mut r1 = st(LEVEL_THI, THI_HUGE_AREA, ramp.start, ACT_LONG_JUMP_LAND);
        r1.forward_vel = -80.0;
        let _ = obj.eta(&r1, &start, &mut mem);
        let mut r2 = st(LEVEL_THI, THI_HUGE_AREA, [5735.0, -1800.0, -2500.0], ACT_LONG_JUMP);
        r2.forward_vel = -120.0;
        assert!(matches!(obj.eta(&r2, &start, &mut mem), Eta::Done));
    }

    #[test]
    fn steep_beach_slope_auto_pause_buffers_and_midhill_stays_unbuffered() {
        let ov = wrap_thi_pause(
            PadOverlay::new(|_, _, _| GamePad::new(Z_TRIG | A_BUTTON, 0, -127)),
            true,
        );

        // Stage A steep beach slope (ny = 0.44 < 0.72, fv = -23): auto-injects START + TAIL!
        let mut beach = st(LEVEL_THI, THI_HUGE_AREA, THI_SPOTS[0].start, ACT_LONG_JUMP_LAND);
        beach.forward_vel = -23.0;
        beach.floor_normal = [-0.12, 0.44, 0.89];
        let p0 = ov.pad(&[beach.clone()], &[], GamePad::new(0, 0, 0));
        assert_eq!(p0.button, Z_TRIG | A_BUTTON | START_BUTTON);

        let mut played = vec![p0];
        for expected in pausebuf::TAIL {
            let p = ov.pad(&[beach.clone()], &played, GamePad::new(0, 0, 0));
            assert_eq!(p.button, expected);
            played.push(p);
        }

        // Stage B mid-hill grass slope (ny = 0.92 >= 0.72, fv = -113): NO pause unless genome sets B!
        let mut grass = st(LEVEL_THI, THI_HUGE_AREA, THI_SPOTS[1].start, ACT_LONG_JUMP_LAND);
        grass.forward_vel = -113.0;
        grass.floor_normal = [-0.03, 0.92, 0.39];
        let pg = ov.pad(&[grass], &[], GamePad::new(0, 0, 0));
        assert_eq!(pg.button, Z_TRIG | A_BUTTON);
    }
}
