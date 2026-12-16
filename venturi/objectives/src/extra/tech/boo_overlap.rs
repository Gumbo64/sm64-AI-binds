//! `Tech::BooOverlap` (technique `boooverlap`): overlap two Boo death flights
//! (`bhvGhostHuntBoo` or `bhvMerryGoRoundBoo` in BBH) so both reach `oAction == 4`
//! on the same frame (`hit_A + d_A == hit_B + d_B`, e.g. wall-hit `17f` vs
//! full-flight `31f` or symmetric kills within `<= 1f`), merging their two
//! `DIALOG_107` text boxes into one (`!BUGFIX_DIALOG_TIME_STOP`, `-51f` to `-100f+`)
//! while preserving Mario's airborne / ledge height when the dialog opens!
//!
//! Decomp facts (`boo.inc.c`):
//! - `boo_act_3` (`boo_update_during_death`): runs until
//!   `oTimer > 30 || (oMoveFlags & OBJ_MOVE_HIT_WALL)`, then sets `oAction = 4`
//!   and disables the Boo.
//! - `boo_act_4`: calls `cur_obj_update_dialog(..., DIALOG_107 / DIALOG_108, 0)`.
//!   When two Boos enter `oAction == 4` on the same frame (e.g. flat-floor
//!   symmetric kill or `OBJ_MOVE_HIT_WALL` instant transition), both attach to
//!   the same dialog window and delete together.
//! - JP vs US dialog time-stop: on JP, `cur_obj_update_dialog()` sets
//!   `TIME_STOP_ENABLED | TIME_STOP_DIALOG` (`0x42`) immediately even when
//!   airborne, so grounded same-frame `a.action == 4 && b.action == 4` merges
//!   are genuine completions (`Eta::Done`). Airborne/ledge height is kept as a
//!   gentle pre-dialog tiebreaker in Phase 3 without rejecting grounded merges.

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::layout::{ACT_FLAG_AIR, LEVEL_BBH};
use obrrt_core::{DenseKeep, Eta, GaBudget, Mem, Obj, ObjId, Objective, Precision, St, dist, frames_for};

/// Distance behind a Boo from which Mario punches/kicks it without making it vanish.
const BACK_OFFSET: f32 = 130.0;
/// Full `boo_update_during_death` flight duration (`oTimer > 30` -> 31f).
const FULL_FLIGHT_FRAMES: i32 = 31;
/// Typical wall-hit shortened death flight (`hit_A + 17 == hit_B + 31` -> 14f delta).
const WALL_HIT_DELTA: i32 = 14;
/// Maximum separation between two candidate Boos to attempt a pair overlap.
/// Covers both BBH Pair B (`#78+#76`, `1,914u`) and cross-mansion `#76+#79` (`4,268u`).
const MAX_PAIR_SEP: f32 = 4500.0;
/// Maximum distance from Mario to the nearer Boo to generate `Tech::BooOverlap`.
const MAX_START_DIST: f32 = 1400.0;

#[inline]
fn is_mergeable_boo(o: &Obj) -> bool {
    matches!(o.bhv_name(), "bhvGhostHuntBoo" | "bhvMerryGoRoundBoo")
}

/// Remaining frames until `oAction == 4` (`0` if already in `oAction == 4`,
/// `31 - oTimer` if in `oAction == 3`, `None` otherwise).
#[inline]
pub fn boo_remaining_death_frames(o: &Obj) -> Option<i32> {
    if o.action == 4 {
        Some(0)
    } else if o.action == 3 {
        Some((FULL_FLIGHT_FRAMES - o.value.clamp(0, FULL_FLIGHT_FRAMES)).max(0))
    } else {
        None
    }
}

/// Optional wall-shortened remaining death frames when a dying Boo (`oAction == 3`)
/// is close enough to a static wall that `OBJ_MOVE_HIT_WALL` (`oForwardVel ≈ 40 u/f`)
/// can trigger an early transition to `oAction == 4`.
fn boo_wall_hit_remaining_frames(zone: (u16, u8), o: &Obj, timer_rem: i32) -> Option<i32> {
    if o.action != 3 || timer_rem <= 1 {
        return None;
    }
    let walls = obrrt_core::geo::static_walls(zone)?;
    // Boo hitbox radius ~65u, flight speed ~40 u/f; check walls within ~40 * timer_rem (capped at 400u).
    let max_d = (40.0 * timer_rem as f32).min(400.0);
    let near = obrrt_core::geo::nearby_walls(&walls, o.pos, max_d, -80.0, 120.0);
    let min_d = near
        .iter()
        .map(|h| (h.point[0] - o.pos[0]).hypot(h.point[2] - o.pos[2]))
        .fold(f32::INFINITY, f32::min);
    if !min_d.is_finite() {
        return None;
    }
    let est = (((min_d - 60.0).max(0.0)) / 40.0).ceil() as i32;
    (est < timer_rem).then_some(est.max(1))
}

/// Whether Mario is airborne or elevated above his floor enough to preserve
/// ledge/jump recovery across a `DIALOG_107` time-stop window.
#[inline]
pub fn mario_airborne_or_elevated(s: &St, start_y: f32) -> bool {
    let rel_floor = s.pos[1] - s.floor_y;
    (s.action & ACT_FLAG_AIR) != 0 || rel_floor >= 60.0 || s.pos[1] >= start_y + 60.0
}

/// Effective alignment gap between two dying Boos, accounting for both symmetric
/// same-duration flight (`|rem_a - rem_b|`) and the wall-hit shortened flight
/// (`hit_A + 17 == hit_B + 31`, i.e. `||rem_a - rem_b| - 14|` when one Boo is
/// still in flight near a wall).
#[inline]
pub fn pair_alignment_gap(rem_a: i32, rem_b: i32) -> i32 {
    let direct = (rem_a - rem_b).abs();
    // If both are still mid-flight (`> 0`), also give mild credit for the
    // wall-hit offset (`~14f`) only when one hasn't already hit `oAction == 4`.
    if rem_a > 0 && rem_b > 0 {
        let wall_adj = (direct - WALL_HIT_DELTA).abs() + 2;
        direct.min(wall_adj)
    } else {
        direct
    }
}

/// `Tech::BooOverlap`: align a pair of Boos (`bhvGhostHuntBoo` or
/// `bhvMerryGoRoundBoo`) in BBH so both enter `oAction == 4` simultaneously
/// while Mario stays airborne or elevated for ledge recovery.
pub struct BooOverlap {
    zone: (u16, u8),
    boo_a: ObjId,
    boo_b: ObjId,
    bhv: u32,
}

impl BooOverlap {
    fn find_pair<'a>(&self, s: &'a St) -> (Option<&'a Obj>, Option<&'a Obj>) {
        let objs = s.objects();
        let a = objs.iter().find(|o| o.id == self.boo_a);
        let b = objs.iter().find(|o| o.id == self.boo_b);
        (a, b)
    }

    fn next_alive_target<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        let (a, b) = self.find_pair(s);
        [a, b]
            .into_iter()
            .flatten()
            .filter(|o| o.action < 3)
            .min_by(|x, y| dist(s.pos, x.pos).total_cmp(&dist(s.pos, y.pos)))
    }
}

/// Emits up to one `Tech::BooOverlap` directive for the best nearby pair of
/// `bhvGhostHuntBoo` or `bhvMerryGoRoundBoo` in BBH.
pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if b.level as u32 != LEVEL_BBH || b.modal() || !b.alive() {
        return;
    }
    let boos: Vec<&Obj> = b
        .objects()
        .iter()
        .filter(|o| is_mergeable_boo(o) && o.action <= 4)
        .collect();
    if boos.len() < 2 {
        return;
    }

    // Pick the single tightest eligible pair of the same behaviour:
    // prefer a pair that already has a dying Boo (`action == 3`), else the
    // nearest pair of live Boos within `MAX_PAIR_SEP`.
    let mut best: Option<(i32, f32, ObjId, ObjId, u32)> = None;
    for i in 0..boos.len() {
        for j in (i + 1)..boos.len() {
            let (a, c) = (boos[i], boos[j]);
            if a.bhv != c.bhv {
                continue;
            }
            let a_dying = a.action == 3 || a.action == 4;
            let c_dying = c.action == 3 || c.action == 4;
            // Skip pairs already fully merged in act 4 with dialog already open.
            if a.action == 4 && c.action == 4 && b.dialog >= 0 {
                continue;
            }
            let da = dist(b.pos, a.pos);
            let dc = dist(b.pos, c.pos);
            let near_d = da.min(dc);
            let sep = dist(a.pos, c.pos);
            if !a_dying && !c_dying && (near_d > MAX_START_DIST || sep > MAX_PAIR_SEP) {
                continue;
            }
            if (a_dying || c_dying) && !(a_dying && c_dying) && (near_d > MAX_START_DIST + 400.0 || sep > MAX_PAIR_SEP) {
                continue;
            }
            // Lower priority tuple wins: 0 = both dying (ranked by tightest timer gap regardless of
            // separation so cross-mansion `#76+#79` at 4,268u merges!), 1 = one dying + one alive,
            // 2 = both alive.
            let tier = match (a_dying, c_dying) {
                (true, true) => 0,
                (true, false) | (false, true) => 1,
                (false, false) => 2,
            };
            let score = match (a_dying, c_dying) {
                (true, true) => {
                    let ra = boo_remaining_death_frames(a).unwrap_or(FULL_FLIGHT_FRAMES);
                    let rc = boo_remaining_death_frames(c).unwrap_or(FULL_FLIGHT_FRAMES);
                    pair_alignment_gap(ra, rc) as f32 * 100.0 + near_d * 0.01
                }
                (true, false) => dc + 0.1 * sep,
                (false, true) => da + 0.1 * sep,
                (false, false) => near_d + 0.5 * sep,
            };
            if best.is_none_or(|(bt, bs, ..)| (tier, score) < (bt, bs)) {
                best = Some((tier, score, a.id, c.id, a.bhv));
            }
        }
    }

    if let Some((_, _, boo_a, boo_b, bhv)) = best {
        out.push(Arc::new(BooOverlap { zone: b.zone(), boo_a, boo_b, bhv }));
    }
}

impl Objective for BooOverlap {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 8, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::BooOverlap"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn opt_in_only(&self) -> bool {
        true
    }

    fn key(&self) -> String {
        format!("BooOverlap {:?} {} + {}", self.zone, self.boo_a, self.boo_b)
    }

    fn obj_weight(&self, _b: &St) -> f64 {
        6.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || s.modal() {
            return false;
        }
        let (a, b) = self.find_pair(s);
        let (Some(a), Some(b)) = (a, b) else {
            return false;
        };
        a.bhv == self.bhv && b.bhv == self.bhv && !(a.action == 4 && b.action == 4 && s.dialog >= 0)
    }

    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 6, horizon: 180 })
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if let Some(o) = self.next_alive_target(s) {
            let back = o.behind(BACK_OFFSET);
            if dist(s.pos, back) > 100.0 && dist(s.pos, o.pos) > 160.0 {
                return Some(back);
            }
            return Some(o.pos);
        }
        // Both Boos dying: steer upward / forward to preserve airborne height before DIALOG_107.
        None
    }

    fn steer_button(&self, s: &St) -> u16 {
        if let Some(o) = self.next_alive_target(s) {
            if dist(s.pos, o.pos) < 220.0 {
                return B_BUTTON;
            }
            return 0;
        }
        // Both Boos in flight (act 3): encourage jump so Mario is airborne when act 4 opens!
        let (a, b) = self.find_pair(s);
        let both_dying = a.is_some_and(|o| o.action == 3) && b.is_some_and(|o| o.action == 3);
        if both_dying && (s.action & ACT_FLAG_AIR) == 0 {
            A_BUTTON
        } else {
            0
        }
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let (Some(a), Some(b)) = self.find_pair(s) else {
            // One or both Boos already deleted before merging -> missed overlap.
            return Eta::Lost;
        };

        let rem_a = boo_remaining_death_frames(a);
        let rem_b = boo_remaining_death_frames(b);
        let air_ok = mario_airborne_or_elevated(s, start.pos[1]);
        let rel_h = (s.pos[1] - s.floor_y).clamp(0.0, 400.0) as f64;
        // Smooth airborne/ledge bonus (0..8f) rewarding height preservation before DIALOG_107.
        let height_bonus = if air_ok {
            4.0 + (rel_h / 100.0).min(4.0)
        } else {
            (rel_h / 30.0).min(2.0)
        };

        // Phase 4: BOTH Boos reached oAction == 4 simultaneously -> MERGED!
        // Grounded and airborne same-frame merges both succeed (`Eta::Done`) so
        // JP flat-floor / OBJ_MOVE_HIT_WALL merges never auto-cool to 0.02x.
        if a.action == 4 && b.action == 4 {
            return Eta::Done;
        }

        // Unmerged dialog trap: one Boo opened DIALOG_107 while the other is still
        // alive or far behind in act 3 -> cannot merge into one dialog!
        if s.dialog >= 0 && (a.action == 4 || b.action == 4) {
            let other_rem = if a.action == 4 { rem_b } else { rem_a };
            if other_rem.is_none_or(|r| r > 2) {
                return Eta::Lost;
            }
        }

        match (rem_a, rem_b) {
            // Phase 3: Both Boos dying (or one just entered act 4 with the other <= 2f away).
            // Credits exact same-frame convergence (including nearby-wall OBJ_MOVE_HIT_WALL
            // instant transitions) plus a gentle airborne tiebreaker.
            (Some(ra), Some(rb)) => {
                let mut best_gap = pair_alignment_gap(ra, rb);
                if let Some(wa) = boo_wall_hit_remaining_frames(self.zone, a, ra) {
                    best_gap = best_gap.min((wa - rb).abs() + 1);
                }
                if let Some(wb) = boo_wall_hit_remaining_frames(self.zone, b, rb) {
                    best_gap = best_gap.min((ra - wb).abs() + 1);
                }
                let gap = best_gap as f64;
                let max_rem = ra.max(rb) as f64;
                let raw = 10.0 + gap * 0.8 + max_rem * 0.35 - height_bonus * 0.25;
                Eta::Frames(raw.clamp(10.0, 39.0))
            }
            // Phase 2: Exactly ONE Boo dying (`act == 3`), the other still alive (`act < 3`).
            // ETA in [40.0, 109.0]: race behind the second Boo before the first finishes dying!
            (Some(rem), None) | (None, Some(rem)) => {
                let alive_boo = if rem_a.is_none() { a } else { b };
                if rem == 0 {
                    // First Boo already hit act 4 while second isn't even hit yet -> unmergeable!
                    return Eta::Lost;
                }
                let d_back = dist(s.pos, alive_boo.behind(BACK_OFFSET));
                let approach = frames_for(d_back).min(55.0);
                // Smooth timing penalty if `rem` is already too low to reach the second Boo.
                let urgency = if rem < 10 { (10 - rem) as f64 * 1.2 } else { 0.0 };
                Eta::Frames((40.0 + approach + urgency).clamp(40.0, 109.0))
            }
            // Phase 1: Both Boos still alive (`act < 3`).
            // ETA in [110.0, 220.0]: approach behind the nearest Boo of the pair.
            (None, None) => {
                let d_a = dist(s.pos, a.behind(BACK_OFFSET));
                let d_b = dist(s.pos, b.behind(BACK_OFFSET));
                let near_f = frames_for(d_a.min(d_b)).min(70.0);
                let pair_f = frames_for(dist(a.pos, b.pos)).min(40.0) * 0.5;
                Eta::Frames((110.0 + near_f + pair_f).clamp(110.0, 220.0))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::layout::ACT_IDLE;

    fn bbh_state(pos: [f32; 3], action: u32, objs: Vec<Obj>) -> St {
        let mut s = st(LEVEL_BBH, 1, pos, action);
        s.floor_y = 0.0;
        with(s, objs)
    }

    #[test]
    fn generates_for_ghost_hunt_and_merry_go_round_pairs_only_in_bbh() {
        let mut b1 = obj("bhvGhostHuntBoo", 10, [-1400.0, 80.0, 200.0], 1, 1);
        let mut b2 = obj("bhvGhostHuntBoo", 11, [-1550.0, 80.0, 300.0], 1, 1);
        let s_bbh = bbh_state([-1450.0, 0.0, 220.0], ACT_WALKING, vec![b1.clone(), b2.clone()]);
        let mut out = Vec::new();
        generate_level(&s_bbh, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::BooOverlap");

        // Wrong level (BoB = 9) -> empty.
        let s_bob = with(st(9, 1, [-1450.0, 0.0, 220.0], ACT_WALKING), vec![b1.clone(), b2.clone()]);
        let mut out_bob = Vec::new();
        generate_level(&s_bob, &mut out_bob);
        assert!(out_bob.is_empty());

        // Single Boo -> empty.
        let s_one = bbh_state([-1450.0, 0.0, 220.0], ACT_WALKING, vec![b1.clone()]);
        let mut out_one = Vec::new();
        generate_level(&s_one, &mut out_one);
        assert!(out_one.is_empty());

        // Merry-Go-Round Boos generalize cleanly too.
        b1 = obj("bhvMerryGoRoundBoo", 20, [-1100.0, -2372.0, 1100.0], 1, 1);
        b2 = obj("bhvMerryGoRoundBoo", 21, [-1000.0, -2372.0, 1150.0], 1, 1);
        let s_mgr = bbh_state([-1050.0, -2372.0, 1120.0], ACT_WALKING, vec![b1, b2]);
        let mut out_mgr = Vec::new();
        generate_level(&s_mgr, &mut out_mgr);
        assert_eq!(out_mgr.len(), 1);
        assert_eq!(out_mgr[0].kind(), "Tech::BooOverlap");
    }

    #[test]
    fn monotonic_eta_ladder_and_airborne_merge_done() {
        let mut b1 = obj("bhvGhostHuntBoo", 10, [-1400.0, 80.0, 200.0], 1, 1);
        let mut b2 = obj("bhvGhostHuntBoo", 11, [-1520.0, 80.0, 260.0], 1, 1);
        let start = bbh_state([-1300.0, 0.0, 180.0], ACT_WALKING, vec![b1.clone(), b2.clone()]);

        let mut out = Vec::new();
        generate_level(&start, &mut out);
        let dir = &out[0];
        let mut mem = Mem::default();

        // Phase 1: both alive.
        let e1 = dir.eta(&start, &start, &mut mem).frames();
        assert!((110.0..=220.0).contains(&e1), "phase 1 eta={e1}");

        // Phase 2: b1 hit (act=3, oTimer=5), b2 alive.
        b1.action = 3;
        b1.value = 5;
        let s2 = bbh_state([-1450.0, 0.0, 230.0], ACT_WALKING, vec![b1.clone(), b2.clone()]);
        let e2 = dir.eta(&s2, &start, &mut mem).frames();
        assert!((40.0..=109.0).contains(&e2), "phase 2 eta={e2}");
        assert!(e2 < e1, "phase 2 ({e2}) must be < phase 1 ({e1})");

        // Phase 3a: both dying, misaligned (gap=8) vs aligned (gap=0) + airborne!
        b1.value = 18;
        b2.action = 3;
        b2.value = 10;
        let s3_wide = bbh_state([-1480.0, 0.0, 230.0], ACT_WALKING, vec![b1.clone(), b2.clone()]);
        let e3_wide = dir.eta(&s3_wide, &start, &mut mem).frames();
        assert!((10.0..=39.0).contains(&e3_wide), "phase 3 wide eta={e3_wide}");
        assert!(e3_wide < e2);

        b1.value = 20;
        b2.value = 20;
        let s3_tight_air = bbh_state([-1480.0, 280.0, 230.0], ACT_FLAG_AIR, vec![b1.clone(), b2.clone()]);
        let e3_tight_air = dir.eta(&s3_tight_air, &start, &mut mem).frames();
        assert!(e3_tight_air < e3_wide, "aligned+airborne ({e3_tight_air}) must beat misaligned ({e3_wide})");

        // Phase 4a: merged in act=4 while GROUNDED -> Eta::Done (critical for JP flat-floor merges!).
        b1.action = 4;
        b2.action = 4;
        let mut s4_ground = bbh_state([-1480.0, 0.0, 230.0], ACT_IDLE, vec![b1.clone(), b2.clone()]);
        s4_ground.dialog = 107;
        assert_eq!(
            dir.eta(&s4_ground, &start, &mut mem),
            Eta::Done,
            "grounded same-frame a.action==4 && b.action==4 merge must return Eta::Done"
        );

        // Phase 4b: merged in act=4 while AIRBORNE / on LEDGE -> Eta::Done!
        let mut s4_ledge = bbh_state([-1480.0, 480.0, 230.0], ACT_FLAG_AIR, vec![b1.clone(), b2.clone()]);
        s4_ledge.dialog = 107;
        assert_eq!(dir.eta(&s4_ledge, &start, &mut mem), Eta::Done);

        // Unmerged dialog (b1 act=4, b2 still alive) -> Eta::Lost!
        b2.action = 1;
        let mut s_unmerged = bbh_state([-1480.0, 120.0, 230.0], ACT_FLAG_AIR, vec![b1, b2]);
        s_unmerged.dialog = 107;
        assert_eq!(dir.eta(&s_unmerged, &start, &mut mem), Eta::Lost);
    }

    #[test]
    fn wall_hit_alignment_bonus_recognizes_17_vs_31_offset() {
        // hit_A + 17 == hit_B + 31 -> |rem_a - rem_b| == 14 during flight gets wall-hit credit!
        assert_eq!(pair_alignment_gap(10, 10), 0);
        assert_eq!(pair_alignment_gap(10, 11), 1);
        assert_eq!(pair_alignment_gap(6, 20), 2);
        assert!(pair_alignment_gap(6, 20) < pair_alignment_gap(6, 15));
    }

    #[test]
    fn pairs_bbh_pair_b_1914u_and_cross_mansion_76_79_4268u() {
        // Pair B: #78 at (3150, 100, 398) + #76 at (2851, 100, 2289), separation = 1,914u!
        let b78 = obj("bhvGhostHuntBoo", 78, [3150.0, 100.0, 398.0], 1, 1);
        let b76 = obj("bhvGhostHuntBoo", 76, [2851.0, 100.0, 2289.0], 1, 1);
        assert!((dist(b78.pos, b76.pos) - 1914.5).abs() < 2.0);
        let s_pair_b = bbh_state([3050.0, 0.0, 500.0], ACT_WALKING, vec![b78.clone(), b76.clone()]);
        let mut out_b = Vec::new();
        generate_level(&s_pair_b, &mut out_b);
        assert_eq!(out_b.len(), 1, "Pair B (1,914u sep) must generate Tech::BooOverlap");

        // Cross-mansion #76 + #79 at (20, 100, -908), separation = 4,268u!
        // Both alive when Mario is near #79 -> still eligible (< 4500u)!
        let b79 = obj("bhvGhostHuntBoo", 79, [20.0, 100.0, -908.0], 1, 1);
        assert!((dist(b76.pos, b79.pos) - 4268.0).abs() < 5.0);
        let s_76_79_alive = bbh_state([100.0, 0.0, -800.0], ACT_WALKING, vec![b76.clone(), b79.clone()]);
        let mut out_alive = Vec::new();
        generate_level(&s_76_79_alive, &mut out_alive);
        assert_eq!(out_alive.len(), 1, "#76+#79 (4,268u sep) must generate when alive");

        // Both dying: #76 (act=3, oTimer=25 -> rem=6) + #79 (act=3, oTimer=23 -> rem=8, gap=2)
        // beats closer #78 (act=3, oTimer=2 -> rem=29) despite 4,268u separation!
        let mut b76_d = b76.clone();
        b76_d.action = 3;
        b76_d.value = 25;
        let mut b79_d = b79.clone();
        b79_d.action = 3;
        b79_d.value = 23;
        let mut b78_far_timer = b78.clone();
        b78_far_timer.action = 3;
        b78_far_timer.value = 2;
        let s_dying = bbh_state([100.0, 0.0, -800.0], ACT_WALKING, vec![b76_d, b79_d, b78_far_timer]);
        let mut out_dying = Vec::new();
        generate_level(&s_dying, &mut out_dying);
        assert_eq!(out_dying.len(), 1);
        assert!(
            out_dying[0].key().contains("2851,100,2289") && out_dying[0].key().contains("20,100,-908"),
            "tightest dying pair #76+#79 must win by timer gap (got {})",
            out_dying[0].key()
        );

        // Live 129,340f f=30,819 state: #76 in act=4, #79 in act=3 oTimer=19 (4,268u apart) -> pairs #76+#79!
        let mut b76_act4 = b76;
        b76_act4.action = 4;
        b76_act4.value = 0;
        let mut b79_t19 = b79;
        b79_t19.action = 3;
        b79_t19.value = 19;
        let s_30819 = bbh_state([20.0, 0.0, -908.0], ACT_WALKING, vec![b76_act4, b79_t19, b78]);
        let mut out_30819 = Vec::new();
        generate_level(&s_30819, &mut out_30819);
        assert_eq!(out_30819.len(), 1);
        assert!(
            out_30819[0].key().contains("2851,100,2289") && out_30819[0].key().contains("20,100,-908"),
            "f=30,819 state must pair #76 (act=4) + #79 (act=3 t=19) (got {})",
            out_30819[0].key()
        );
    }
}
