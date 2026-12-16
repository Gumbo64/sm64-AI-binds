//! `Inverse::FollowGuide` (v106): a first-class GA directive that follows a
//! `--guide-m64` reference polyline with the closed-loop inverse tracker
//! (`obrrt_objectives::inverse::inverse_track_pad`), rewarding *partial,
//! monotonic* progress along the guide instead of an exact `(pos, vel, yaw)`
//! gate at a fixed frame (the way `Speed::ReachRoute` does).
//!
//! Why: a cross-ROM (US -> JP) or "invalid"/incomplete human guide diverges
//! after a few dozen frames (dialog timing, RNG, lag, version physics), so a
//! frame-locked rejoin gate reports `met = 0` forever. `FollowGuide` instead
//!
//! 1. **spatially anchors** Mario to the best guide index `j0` inside the same
//!    `(level, area)` segment (no frame lock, `<= ANCHOR_RADIUS`, favouring
//!    velocity alignment),
//! 2. **drives** Mario forward with a closed-loop inverse policy whose cursor
//!    `j` is the *matched* guide index (so a 10–30f JP-only delay never
//!    desynchronises button mirroring), and
//! 3. scores a smooth monotone ETA = guide frames left to `j_goal` +
//!    cross-track distance / pace + velocity misalignment, with `met` on real
//!    forward progress (`>= MIN_ADVANCE` guide frames inside the tube, the
//!    goal point, the guide's next zone, or a star the guide also grabs).
//!
//! It is only generated when the search has a guide route (`Route::guide_mode`)
//! and is silent otherwise. Atlases can tune it with
//! `directive_weights: { "Inverse::FollowGuide": W }` (0.0 disables it), drop
//! it with `exclude_directives`, or isolate it with
//! `--only-kinds Inverse::FollowGuide`.

use std::sync::Arc;

use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Objective, PadPolicy, St, frames_for};

use crate::speed::{Route, RoutePt};

/// Directive kind name.
pub const KIND: &str = "Inverse::FollowGuide";
/// Default pool weight while a guide is loaded (scaled by atlas
/// `directive_weights` and the kind bandit like every `Inverse::*` kind).
pub const DEFAULT_WEIGHT: f64 = 12.0;
/// Max spatial distance (units) from Mario to the anchored guide point.
pub const ANCHOR_RADIUS: f32 = 2000.0;
/// Cross-track tube (units) inside which cursor advances count as progress.
pub const TUBE: f32 = 300.0;
/// Guide frames of monotone advance that count as a met attempt.
pub const MIN_ADVANCE: usize = 25;
/// ETA reference lookahead (guide frames ahead of `j0`).
pub const HORIZON: usize = 60;
/// Guide frames copied past `j_goal` for lookahead / landing targets.
const TAIL: usize = 45;
/// How far forward (guide frames) the cursor may slide per evaluated frame window.
const CURSOR_WINDOW: usize = 45;
/// Max guide points scanned either side of the coarse anchor hint.
const SEGMENT_SCAN: usize = 900;

/// One guide state (after input `t`), compacted for the objective.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct GuidePt {
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub airborne: bool,
    pub controllable: bool,
    pub cam_yaw: i16,
    pub course_star_bits: u8,
}

impl GuidePt {
    fn of(p: &RoutePt) -> Self {
        GuidePt {
            pos: p.pos,
            vel: p.vel,
            airborne: p.airborne,
            controllable: p.controllable,
            cam_yaw: p.cam_yaw,
            course_star_bits: p.course_star_bits,
        }
    }
}

#[inline]
fn dist(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// `1 - cos` of the horizontal angle between two velocities (0 aligned .. 2
/// opposite); 0 when either is slower than 4 u/f.
#[inline]
fn misalign(a: [f32; 3], b: [f32; 3]) -> f32 {
    let la = a[0].hypot(a[2]);
    let lb = b[0].hypot(b[2]);
    if la < 4.0 || lb < 4.0 {
        return 0.0;
    }
    1.0 - (a[0] * b[0] + a[2] * b[2]) / (la * lb)
}

/// The guide slice one attempt follows: `pts[0]` is the anchor `j0`, `pads[i]`
/// is the guide input that leads from `pts[i]` to `pts[i + 1]`.
pub struct FollowGuide {
    zone: u32,
    /// The zone the guide enters right after this segment, if the slice reaches it.
    next_zone: Option<u32>,
    /// Absolute guide index of `pts[0]` (for keys/diagnostics).
    base: usize,
    pts: Arc<[GuidePt]>,
    pads: Arc<[GamePad]>,
    goal: usize,
    /// Whether the guide grabs a star inside the slice.
    guide_star: bool,
    weight: f64,
}

impl FollowGuide {
    /// Build from a whole same-zone guide segment `seg` (`seg_pads[i]` leads
    /// from `seg[i]` to `seg[i + 1]`): anchor `st` spatially (no frame lock),
    /// then keep `[j0, j_goal + TAIL]`. `None` when Mario is farther than
    /// [`ANCHOR_RADIUS`] from every guide point or the segment is exhausted.
    pub fn anchored(
        zone: u32,
        next_zone: Option<u32>,
        seg_base: usize,
        seg: &[GuidePt],
        seg_pads: &[GamePad],
        st: &St,
    ) -> Option<FollowGuide> {
        if seg.len() < 2 || crate::search::zone(st) != zone {
            return None;
        }
        let j0 = anchor_index(seg, st)?;
        let last = seg.len() - 1;
        if j0 >= last && next_zone.is_none() {
            return None;
        }
        let goal = (j0 + HORIZON).min(last);
        let end = (goal + TAIL).min(last);
        let pts: Arc<[GuidePt]> = seg[j0..=end].into();
        let pads: Arc<[GamePad]> = (j0..=end).map(|i| seg_pads.get(i).copied().unwrap_or_default()).collect();
        let guide_star = pts[..=goal - j0].windows(2).any(|w| w[1].course_star_bits != w[0].course_star_bits);
        Some(FollowGuide {
            zone,
            // Only a slice that actually reaches the segment end can claim the zone exit.
            next_zone: next_zone.filter(|_| end == last),
            base: seg_base + j0,
            pts,
            pads,
            goal: goal - j0,
            guide_star,
            weight: DEFAULT_WEIGHT,
        })
    }

    /// Build from the search's guide route (only when `route.guide_mode`).
    pub fn from_route(route: &Route, st: &St) -> Option<FollowGuide> {
        if !route.guide_mode || route.pts.len() < 2 || !st.controllable() {
            return None;
        }
        let zone = crate::search::zone(st);
        // Coarse anchor (handles hub revisits by act / relative star bits), then the
        // contiguous same-zone segment around it.
        let (hint, _) = route.guide_anchor_state(st)?;
        if route.pts[hint].phase.0 != zone {
            return None;
        }
        let mut lo = hint;
        while lo > 0 && hint - lo < SEGMENT_SCAN && route.pts[lo - 1].phase.0 == zone {
            lo -= 1;
        }
        let mut hi = hint;
        while hi + 1 < route.pts.len() && hi - hint < SEGMENT_SCAN && route.pts[hi + 1].phase.0 == zone {
            hi += 1;
        }
        let next_zone = route.pts.get(hi + 1).map(|p| p.phase.0).filter(|&z| z != zone);
        let seg: Vec<GuidePt> = route.pts[lo..=hi].iter().map(GuidePt::of).collect();
        // `route.inputs[t + 1]` leads from `pts[t]` to `pts[t + 1]` (see `inverse_step_pad`).
        let pads: Vec<GamePad> = (lo..=hi).map(|t| route.inputs.get(t + 1).copied().unwrap_or_default()).collect();
        FollowGuide::anchored(zone, next_zone, lo, &seg, &pads, st)
    }

    pub fn with_weight(mut self, w: f64) -> Self {
        self.weight = w;
        self
    }

    pub fn len(&self) -> usize {
        self.pts.len()
    }

    pub fn is_empty(&self) -> bool {
        self.pts.is_empty()
    }

    pub fn goal(&self) -> usize {
        self.goal
    }

    /// Best cursor `k >= from` in `[from, from + CURSOR_WINDOW]`, with its distance.
    fn advance(&self, pos: [f32; 3], from: usize) -> (usize, f32) {
        let hi = (from + CURSOR_WINDOW).min(self.pts.len() - 1);
        let mut best = (from, f32::INFINITY, f32::INFINITY);
        for k in from..=hi {
            let d = dist(pos, self.pts[k].pos);
            // Mild bias against skipping ahead over guide loops (~4u per guide frame).
            let sc = d + 4.0 * (k - from) as f32;
            if sc < best.1 {
                best = (k, sc, d);
            }
        }
        (best.0, best.2)
    }

    /// Projection of `pos` on guide segment `k -> k + 1`: `(t in [0, 1], distance)`.
    fn proj(&self, pos: [f32; 3], k: usize) -> (f32, f32) {
        let a = self.pts[k].pos;
        let Some(b) = self.pts.get(k + 1).map(|p| p.pos) else {
            return (0.0, dist(pos, a));
        };
        let ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        let l2 = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2];
        if l2 <= 1e-6 {
            return (0.0, dist(pos, a));
        }
        let t = (((pos[0] - a[0]) * ab[0] + (pos[1] - a[1]) * ab[1] + (pos[2] - a[2]) * ab[2]) / l2).clamp(0.0, 1.0);
        (t, dist(pos, [a[0] + ab[0] * t, a[1] + ab[1] * t, a[2] + ab[2] * t]))
    }

    /// Cross-track distance to the guide polyline (segments) near `cursor`.
    fn cross(&self, pos: [f32; 3], cursor: usize) -> f32 {
        let lo = cursor.saturating_sub(4);
        let hi = (cursor + CURSOR_WINDOW).min(self.pts.len() - 1);
        (lo..=hi).map(|k| self.proj(pos, k).1).fold(f32::INFINITY, f32::min)
    }

    /// Stateless cursor estimate for the closed-loop policy: best spatial match
    /// with a soft prior at `elapsed` (frames since the start).
    fn policy_cursor(&self, pos: [f32; 3], elapsed: usize) -> usize {
        let last = self.pts.len() - 1;
        let hi = (elapsed + CURSOR_WINDOW).min(last);
        let mut best = (0usize, f32::INFINITY);
        for k in 0..=hi {
            let sc = dist(pos, self.pts[k].pos) + 3.0 * (k as f32 - elapsed as f32).abs();
            if sc < best.1 {
                best = (k, sc);
            }
        }
        best.0
    }

    /// One closed-loop inverse-tracked pad at matched cursor `j` (mirrors
    /// `speed::inverse_step_pad`, on the compact slice).
    pub fn step_pad(&self, cur: &St, j: usize) -> GamePad {
        let last = self.pts.len() - 1;
        let j = j.min(last);
        let rp = &self.pts[j];
        let ref_pad = self.pads[j];
        let mut la = j;
        for k in (j + 1)..=(j + 6).min(last) {
            if !self.pts[k].controllable {
                break;
            }
            la = k;
        }
        if la == j && j < last {
            la = j + 1;
        }
        let land_target = if cur.action_has(ACT_FLAG_AIR) {
            ((j + 1)..=(j + 40).min(last)).find(|&k| !self.pts[k].airborne).map(|k| (self.pts[k].pos, (k - j) as f32))
        } else {
            None
        };
        obrrt_objectives::inverse::inverse_track_pad(
            cur,
            rp.pos,
            rp.vel,
            rp.airborne,
            ref_pad,
            rp.cam_yaw,
            self.pts[la].pos,
            la.saturating_sub(j).max(1) as f32,
            land_target,
        )
    }
}

/// Spatial anchor of `st` in `seg`: the closest point within
/// [`ANCHOR_RADIUS`], tie-broken toward velocity alignment and later indices
/// (forward progress).
pub fn anchor_index(seg: &[GuidePt], st: &St) -> Option<usize> {
    let mut best: Option<(f32, usize)> = None;
    for (k, p) in seg.iter().enumerate() {
        let d = dist(st.pos, p.pos);
        if d > ANCHOR_RADIUS {
            continue;
        }
        let sc = d + 60.0 * misalign(st.vel, p.vel) - 0.01 * k as f32;
        if best.is_none_or(|(bs, _)| sc < bs) {
            best = Some((sc, k));
        }
    }
    best.map(|(_, k)| k)
}

// Mem layout: f[0] = cursor, flags bit 0 = initialised.
impl Objective for FollowGuide {
    fn kind(&self) -> &'static str {
        KIND
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("{KIND}@{}+{}", self.base, self.goal)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        self.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.controllable() && crate::search::zone(s) == self.zone
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if mem.flags & 1 == 0 {
            mem.flags |= 1;
            mem.f[0] = 0.0;
        }
        let z = crate::search::zone(s);
        if z != self.zone {
            return if Some(z) == self.next_zone { Eta::Done } else { Eta::Lost };
        }
        if self.guide_star && s.stars > start.stars {
            return Eta::Done;
        }
        let cursor = mem.f[0] as usize;
        let (k, dk) = self.advance(s.pos, cursor);
        let cursor = if dk <= TUBE { cursor.max(k) } else { cursor };
        mem.f[0] = cursor as f64;
        let cross = self.cross(s.pos, cursor);
        if cross <= TUBE && s.controllable() && (cursor >= MIN_ADVANCE || cursor >= self.goal) {
            if cursor >= self.goal && self.next_zone.is_some() && self.goal + 1 >= self.pts.len() {
                // The slice ends at a zone exit: keep going until the warp fires.
            } else {
                return Eta::Done;
            }
        }
        // Continuous progress inside the cursor's segment keeps the ETA smooth between guide frames.
        let frac = if cursor < self.goal { self.proj(s.pos, cursor).0 as f64 } else { 0.0 };
        let left = (self.goal.saturating_sub(cursor) as f64 - frac).max(0.0);
        let align = 2.0 * misalign(s.vel, self.pts[cursor].vel) as f64;
        let vert = frames_for((s.pos[1] - self.pts[cursor].pos[1]).abs()) * 0.25;
        Eta::Frames(left + frames_for(cross) + align + vert)
    }
    fn gen0_policies(&self, _start: &St) -> Vec<(usize, PadPolicy)> {
        let limit = (self.goal + TAIL).min(self.pts.len() + 20);
        let closed = Arc::new(FollowGuide {
            zone: self.zone,
            next_zone: self.next_zone,
            base: self.base,
            pts: self.pts.clone(),
            pads: self.pads.clone(),
            goal: self.goal,
            guide_star: self.guide_star,
            weight: self.weight,
        });
        let open = closed.clone();
        vec![
            (
                limit,
                PadPolicy::new(move |traj: &[St], _played: &[GamePad]| {
                    let cur = traj.last().expect("policy trajectory includes the start");
                    let elapsed = traj.len() - 1;
                    let j = closed.policy_cursor(cur.pos, elapsed);
                    closed.step_pad(cur, j)
                }),
            ),
            (
                limit,
                // Open-loop camera-rotated replay of the guide from `j0` (bit-identical on-rail).
                PadPolicy::new(move |traj: &[St], _played: &[GamePad]| {
                    let cur = traj.last().expect("policy trajectory includes the start");
                    let j = (traj.len() - 1).min(open.pts.len() - 1);
                    crate::speed::turned_for_state(open.pads[j], open.pts[j].cam_yaw, cur)
                }),
            ),
        ]
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 4, horizon: (self.goal + TAIL).clamp(40, 150) })
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let (k, _) = self.advance(s.pos, 0);
        Some(self.pts[(k + 15).min(self.pts.len() - 1)].pos)
    }
    fn success_value(&self) -> f64 {
        1.0
    }
}

/// `Inverse::FollowGuide` for cell state `st`, or `None` (no guide route,
/// not guide mode, or Mario not near the guide in this zone).
pub fn objective(route: Option<&Route>, st: &St) -> Option<Arc<dyn Objective>> {
    let fg = FollowGuide::from_route(route?, st)?;
    Some(Arc::new(fg))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil::st;

    /// Straight +X guide at 25 u/f in (level 9, area 1), ground walking.
    fn line(n: usize) -> (Vec<GuidePt>, Vec<GamePad>) {
        let pts = (0..n)
            .map(|i| GuidePt {
                pos: [i as f32 * 25.0, 0.0, 0.0],
                vel: [25.0, 0.0, 0.0],
                airborne: false,
                controllable: true,
                cam_yaw: 0,
                course_star_bits: 0,
            })
            .collect();
        (pts, vec![GamePad::new(0, 0, 80); n])
    }

    fn zone9() -> u32 {
        9 * 256 + 1
    }

    #[test]
    fn v106_follow_guide_silent_without_guide() {
        let s = st([0.0, 0.0, 0.0], 0.0, 9, 1, 0);
        assert!(objective(None, &s).is_none(), "FollowGuide must be silent when no guide route is loaded");
        // Far from the guide (> ANCHOR_RADIUS) or wrong zone: silent too.
        let (pts, pads) = line(200);
        let far = st([0.0, 0.0, 5000.0], 0.0, 9, 1, 0);
        assert!(FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &far).is_none());
        let other = st([0.0, 0.0, 0.0], 0.0, 10, 1, 0);
        assert!(FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &other).is_none());
    }

    #[test]
    fn v106_follow_guide_activates_with_guide_and_anchors_spatially() {
        let (pts, pads) = line(400);
        // Mario near guide index 100 (x = 2500), laterally offset 150u: no frame lock needed.
        let mut s = st([2510.0, 0.0, 150.0], 25.0, 9, 1, 0);
        s.vel = [25.0, 0.0, 0.0];
        s.frame = 7; // unrelated to guide index
        let fg = FollowGuide::anchored(zone9(), None, 1000, &pts, &pads, &s).expect("active near guide");
        assert_eq!(fg.kind(), KIND);
        assert_eq!(fg.base, 1100);
        assert_eq!(fg.goal(), HORIZON);
        assert!(fg.base_criteria(&s));
        assert!(obrrt_core::start_eta(&fg, &s).is_finite());
    }

    #[test]
    fn v106_follow_guide_monotone_cursor_and_smooth_eta_on_shifted_guide() {
        let (pts, pads) = line(400);
        let start = st([0.0, 0.0, 0.0], 25.0, 9, 1, 0);
        let fg = FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &start).unwrap();
        // Mario runs the same line 20% slower and 60u off to the side (JP-like timing shift).
        let mut mem = Mem::default();
        let mut prev = f64::INFINITY;
        let mut prev_cursor = 0.0;
        for t in 0..25 {
            let mut s = st([t as f32 * 20.0, 0.0, 60.0], 20.0, 9, 1, 0);
            s.vel = [20.0, 0.0, 0.0];
            s.frame = 1000 + t; // frame offset vs guide must not matter
            let e = fg.eta(&s, &start, &mut mem);
            let f = e.frames();
            assert!(f.is_finite(), "t={t}: ETA must stay finite on a shifted guide");
            assert!(f <= prev + 1e-6, "t={t}: ETA must decrease monotonically ({f} > {prev})");
            assert!(mem.f[0] >= prev_cursor, "cursor must be monotone");
            prev = f;
            prev_cursor = mem.f[0];
        }
        assert!(prev_cursor >= 15.0, "cursor must slide forward with Mario's spatial progress");
        // Going backwards never rewinds the cursor.
        let back = st([0.0, 0.0, 0.0], 0.0, 9, 1, 0);
        fg.eta(&back, &start, &mut mem);
        assert_eq!(mem.f[0], prev_cursor);
    }

    #[test]
    fn v106_follow_guide_incomplete_trajectory_meets_on_partial_progress() {
        // Guide goes +X for 50 frames then "diverges" (teleports 4000u away: an
        // invalid / cross-ROM path JP physics can't reproduce).
        let (mut pts, pads) = line(300);
        for (i, p) in pts.iter_mut().enumerate().skip(50) {
            p.pos = [i as f32 * 25.0, 0.0, 4000.0];
        }
        let start = st([0.0, 0.0, 0.0], 25.0, 9, 1, 0);
        let fg = FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &start).unwrap();
        let traj: Vec<St> = (0..60)
            .map(|t| {
                let mut s = st([t as f32 * 25.0, 0.0, 0.0], 25.0, 9, 1, 0);
                s.vel = [25.0, 0.0, 0.0];
                s
            })
            .collect();
        let met = obrrt_core::met_at(&fg, &traj).expect("partial forward progress must count as met");
        assert!(met >= MIN_ADVANCE && met <= MIN_ADVANCE + 2, "met at {met}");
        // Standing still is never met.
        let idle: Vec<St> = (0..80).map(|_| start.clone()).collect();
        assert!(obrrt_core::met_at(&fg, &idle).is_none());
        // Leaving into a zone the guide doesn't enter is Lost.
        let mut wrong = start.clone();
        wrong.level = 6;
        assert_eq!(fg.eta(&wrong, &start, &mut Mem::default()), Eta::Lost);
    }

    #[test]
    fn v106_follow_guide_zone_exit_and_star_meet() {
        let (mut pts, pads) = line(40);
        let start = st([0.0, 0.0, 0.0], 25.0, 9, 1, 0);
        let fg = FollowGuide::anchored(zone9(), Some(6 * 256 + 1), 0, &pts, &pads, &start).unwrap();
        let mut hub = start.clone();
        hub.level = 6;
        assert_eq!(fg.eta(&hub, &start, &mut Mem::default()), Eta::Done, "guide's next zone counts as met");
        pts[20].course_star_bits = 1;
        for p in pts.iter_mut().skip(20) {
            p.course_star_bits = 1;
        }
        let fg = FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &start).unwrap();
        let mut grabbed = start.clone();
        grabbed.stars = 1;
        assert_eq!(fg.eta(&grabbed, &start, &mut Mem::default()), Eta::Done, "guide star grab counts as met");
    }

    #[test]
    fn v106_follow_guide_closed_loop_policy_tracks_guide() {
        let (pts, pads) = line(300);
        let start = st([0.0, 0.0, 0.0], 25.0, 9, 1, 0);
        let fg = FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &start).unwrap();
        let pols = fg.gen0_policies(&start);
        assert_eq!(pols.len(), 2);
        assert!(pols[0].0 >= MIN_ADVANCE);
        // Simulate a kinematic Mario that moves 25u/f along whatever stick yaw the policy commands.
        let mut traj = vec![{
            let mut s = start.clone();
            s.pos = [0.0, 0.0, 400.0]; // 400u off the rail
            s
        }];
        let mut played = Vec::new();
        for _ in 0..60 {
            let pad = pols[0].1.pad(&traj, &played);
            played.push(pad);
            let cur = traj.last().unwrap().clone();
            let (yaw, mag) = obrrt_objectives::inverse::intended_yaw_for_stick(pad.stick_x, pad.stick_y, cur.cam_yaw)
                .unwrap_or((cur.yaw, 0.0));
            let a = yaw as f32 * std::f32::consts::TAU / 65536.0;
            let v = 25.0 * (mag / 32.0).min(1.0);
            let mut n = cur.clone();
            n.yaw = yaw;
            n.vel = [v * a.sin(), 0.0, v * a.cos()];
            n.pos = [cur.pos[0] + n.vel[0], 0.0, cur.pos[2] + n.vel[2]];
            n.forward_vel = v;
            traj.push(n);
        }
        let end = traj.last().unwrap();
        assert!(end.pos[2].abs() < 150.0, "closed-loop policy must pull Mario back onto the guide: z={}", end.pos[2]);
        assert!(end.pos[0] > 600.0, "closed-loop policy must make forward progress: x={}", end.pos[0]);
        assert!(obrrt_core::met_at(&fg, &traj).is_some(), "tracked trajectory must meet the directive");
    }

    #[test]
    fn v106_follow_guide_respects_exclude_and_only_kinds_patterns() {
        use crate::ga::matches_directive_entry;
        assert!(matches_directive_entry("Inverse::FollowGuide", KIND));
        assert!(matches_directive_entry("Inverse::*", KIND));
        assert!(!matches_directive_entry("Inverse::GoTo", KIND));
        assert!(!matches_directive_entry("Speed::*", KIND));
    }

    struct NearStar;
    impl Objective for NearStar {
        fn kind(&self) -> &'static str {
            "Star::Collect"
        }
        fn key(&self) -> String {
            "Star::Collect test".into()
        }
        fn obj_weight(&self, _b: &St) -> f64 {
            8.0
        }
        fn base_criteria(&self, _s: &St) -> bool {
            true
        }
        fn eta(&self, _s: &St, _start: &St, _mem: &mut Mem) -> Eta {
            Eta::Frames(10.0)
        }
    }

    #[test]
    fn v106_follow_guide_eligible_weighting_exclude_and_star_yield() {
        use crate::objective::Tree;
        use rand::SeedableRng;
        use rand::rngs::SmallRng;
        use serde_json::json;
        let (pts, pads) = line(300);
        let mut s = st([0.0, 0.0, 0.0], 25.0, 9, 1, 0);
        s.objects = Some(Arc::new(Vec::new()));
        let fg: Arc<dyn Objective> = Arc::new(FollowGuide::anchored(zone9(), None, 0, &pts, &pads, &s).unwrap());
        let w_of = |spec: serde_json::Value, extra: Vec<Arc<dyn Objective>>| -> Option<f64> {
            let tree = Tree::load(&spec.to_string()).unwrap();
            let mut rng = SmallRng::seed_from_u64(7);
            let mut b = vec![fg.clone()];
            b.extend(extra);
            crate::ga::eligible_with_bindings(&s, &mut rng, None, None, Some(&tree), None, false, false, false, b)
                .into_iter()
                .find(|(o, _)| o.kind() == KIND)
                .map(|(_, w)| w)
        };
        let base = json!({ "kind": "Root", "children": [{ "kind": "Stage", "params": { "level": 9 } }] });
        let w0 = w_of(base.clone(), vec![]).expect("FollowGuide eligible by default with a guide");
        assert!(w0 >= DEFAULT_WEIGHT * 0.5, "strong default weight, got {w0}");
        let boosted = json!({ "kind": "Root", "children": [{ "kind": "Stage", "params": { "level": 9,
            "directive_weights": { "Inverse::FollowGuide": 4.0 } } }] });
        assert!(w_of(boosted, vec![]).unwrap() > w0, "directive_weights must boost FollowGuide");
        let zero = json!({ "kind": "Root", "children": [{ "kind": "Stage", "params": { "level": 9,
            "directive_weights": { "Inverse::FollowGuide": 0.0 } } }] });
        assert!(w_of(zero, vec![]).is_none(), "directive_weights 0.0 must disable FollowGuide");
        let excl = json!({ "kind": "Root", "params": { "exclude_directives": ["Inverse::FollowGuide"] },
            "children": [{ "kind": "Stage", "params": { "level": 9 } }] });
        assert!(w_of(excl, vec![]).is_none(), "exclude_directives must drop FollowGuide");
        let yielded = w_of(base, vec![Arc::new(NearStar)]).unwrap();
        assert!(yielded <= 0.25 * 8.0 + 1e-9 && yielded < w0, "FollowGuide must yield to an immediately collectable star: {yielded}");
    }

    #[test]
    fn v106_follow_guide_validate_accepts_kind() {
        let spec = serde_json::json!({ "kind": "Root", "params": { "directive_weights": { "Inverse::FollowGuide": 16.0 } },
            "children": [{ "kind": "Stage", "params": { "level": 9 } }] });
        let report = crate::validate::validate_atlas_str("v106.json", &spec.to_string());
        assert!(
            !report.findings.iter().any(|f| f.code.starts_with("unknown_directive")),
            "Inverse::FollowGuide must be a known directive: {:?}",
            report.findings
        );
    }
}
