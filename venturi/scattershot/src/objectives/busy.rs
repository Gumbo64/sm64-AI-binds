//! Door animations, dialogs and menus as states of their own.
//!
//! Without this a state in the middle of a door animation or with a dialog
//! open has the same key as a faster state at the same spot, and is thrown
//! away: nothing can then be expanded from it to see the animation or the
//! dialog through. `objective-rrt` handles these the same way round: a door
//! action counts as having entered the door (`door.rs`, `in_door`), and a
//! dialog or menu is "modal", where the only inputs tried are the ones that
//! press through it (`menu.rs`).

use obrrt_core::St;
use serde::Deserialize;

use super::util::ActionGroup;
use crate::objective::{Cx, LaneRole, Objective};

/// Writes `busy` (1 a door animation, 2 a dialog, 3 the save menu, 4 the act
/// select) and, in a dialog, which one, while Mario is in one of them;
/// nothing otherwise.
#[derive(Deserialize, Default)]
pub struct Busy {}

/// SM64 `gTimeStopState` flags (`src/game/object_list_processor.h`).
pub const TIME_STOP_ENABLED: u32 = 1 << 1; // 0x02
pub const TIME_STOP_DIALOG: u32 = 1 << 2; // 0x04
pub const TIME_STOP_MARIO_AND_DOORS: u32 = 1 << 3; // 0x08

/// True when SM64 has Mario frozen in a pure non-dialog, non-menu cutscene
/// (`TIME_STOP_ENABLED | TIME_STOP_MARIO_AND_DOORS`, e.g. `0x4a` during
/// `bhvStarSpawnCoordinates` star-spawn / boss-death / switch cutscenes),
/// where Mario's action loop is skipped and neutral frames advance it
/// deterministically until `time_stop` clears.
#[inline]
pub fn is_pure_time_stop_cutscene(st: &St) -> bool {
    (st.time_stop & (TIME_STOP_ENABLED | TIME_STOP_MARIO_AND_DOORS))
        == (TIME_STOP_ENABLED | TIME_STOP_MARIO_AND_DOORS)
        && (st.time_stop & TIME_STOP_DIALOG) == 0
        && !st.in_dialog()
        && !st.in_save_menu()
        && !st.act_select
}

/// Coarse spatial bin `(x >> 8, y >> 7, z >> 8)` packed into 30 bits (`256u` XZ, `128u` Y)
/// for `Busy` states frozen by `time_stop != 0`, preserving pre-cutscene positioning wins
/// (e.g. `y=462` vs `y=30` during BBH star-spawn `time_stop=0x4a`) while keeping bucket
/// count strictly bounded.
#[inline]
pub fn pack_time_stop_pos(pos: [f32; 3]) -> i32 {
    let qx = ((pos[0].floor() as i32) >> 8) & 0x3FF;
    let qy = ((pos[1].floor() as i32) >> 7) & 0x3FF;
    let qz = ((pos[2].floor() as i32) >> 8) & 0x3FF;
    (qx << 20) | (qy << 10) | qz
}

pub fn busy_kind(st: &St) -> i32 {
    if st.in_save_menu() {
        3
    } else if st.act_select {
        4
    } else if st.in_dialog() {
        2
    } else if ActionGroup::Door.contains(st.action) {
        1
    } else if st.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB {
        // Keep mid-air post-grab fall separate from grounded `ACT_STAR_DANCE_*` (5)
        // so an earlier high-altitude grab never dominates a later grounded/low-fall grab!
        6
    } else if st.action == obrrt_core::layout::ACT_IN_CANNON {
        // Keep inside-cannon in its own archive bucket (7) so an earlier walking
        // cell beside the cannon never overwrites it, while returning `busy = false`
        // so GA runs `Cannon::Fire` instead of passive `PressThrough`!
        7
    } else if !st.controllable() || (st.time_stop & TIME_STOP_ENABLED) != 0 {
        5
    } else {
        0
    }
}

/// Exact remaining freefall landing frames from height `y_above_floor` and
/// vertical speed `vy` under SM64 `ACT_FALL_AFTER_STAR_GRAB` gravity
/// (`g = -4.0 u/f²`, terminal `-75.0 u/f`, matching `ceil((vy + sqrt(vy² + 8h)) / 4)`
/// below terminal speed). Returns `0` on or below the floor.
pub fn star_fall_landing_frames(y_above_floor: f32, vy: f32) -> i32 {
    if y_above_floor <= 0.0 {
        return 0;
    }
    let (mut y, mut v, mut t) = (y_above_floor, vy, 0i32);
    while y > 0.0 && t < 60 {
        v = (v - 4.0).max(-75.0);
        y += v;
        t += 1;
    }
    t
}

/// Remaining freefall landing frames for `ACT_FALL_AFTER_STAR_GRAB` (`0x00001904`).
/// Over a void (`floor_y <= -10000`), returns the max cap (`60`) so void falls never
/// alias `0f` grounded grabs or get zero `star_fall_penalty`.
#[inline]
pub fn star_fall_frames_for_state(st: &St) -> i32 {
    if st.floor_y > -10000.0 {
        star_fall_landing_frames(st.pos[1] - st.floor_y, st.vel[1])
    } else {
        60
    }
}

/// Coarse height-above-floor bin (`0..=8`, `48u` per bin; `8` over void) emitted ONLY
/// during `ACT_FALL_AFTER_STAR_GRAB` (`0x00001904`) so high-`y` grabs never evict
/// lower-`y` / GP grabs even when vertical velocity produces identical `fall_frames`.
#[inline]
pub fn star_fall_y_bin(st: &St) -> i32 {
    if st.floor_y > -10000.0 {
        ((st.pos[1] - st.floor_y).max(0.0) / 48.0).min(8.0) as i32
    } else {
        8
    }
}

impl Objective for Busy {
    fn fields(&self) -> &[&'static str] {
        &["busy", "dialog", "fall_frames", "ts_pos", "fall_y_bin"]
    }

    fn busy(&self, st: &St) -> bool {
        !matches!(busy_kind(st), 0 | 7)
    }

    fn can_be_busy(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        match busy_kind(st) {
            0 => {}
            2 => {
                cx.put(0, 2);
                cx.put(1, st.dialog as i32);
                if st.time_stop != 0 {
                    cx.put(3, pack_time_stop_pos(st.pos));
                }
            }
            6 => {
                cx.put(0, 6);
                cx.put(2, star_fall_frames_for_state(st));
                cx.put(4, star_fall_y_bin(st));
            }
            k => {
                cx.put(0, k);
                if st.time_stop != 0 && matches!(k, 1 | 5) {
                    cx.put(3, pack_time_stop_pos(st.pos));
                }
            }
        }
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::Busy
    }
}

#[cfg(test)]
mod tests {
    use super::star_fall_landing_frames;
    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn busy_separates_star_grab_fall_from_star_dance() {
        let tree = Tree::load(r#"{"kind": "Busy", "params": {}}"#).unwrap();
        let mut fall = st([0.0; 3], 0.0, 9, 1, 0);
        fall.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        let mut dance = fall.clone();
        dance.action = 0x0000_1302; // ACT_STAR_DANCE_EXIT
        assert!(tree.busy(&fall));
        assert!(tree.busy(&dance));
        assert_eq!(tree.key(&fall), vec![(0, 0, 6), (0, 2, 0), (0, 4, 0)]);
        assert_eq!(tree.key(&dance), vec![(0, 0, 5)]);

        let mut cannon = fall.clone();
        cannon.action = obrrt_core::layout::ACT_IN_CANNON;
        assert!(!tree.busy(&cannon), "ACT_IN_CANNON must allow GA Cannon::Fire, not PressThrough");
        assert_eq!(tree.key(&cannon), vec![(0, 0, 7)], "ACT_IN_CANNON keeps its own bucket key");
    }

    #[test]
    fn busy_separates_high_and_low_air_star_grabs_for_ccm_s2_and_wf_s4() {
        let tree = Tree::load(r#"{"kind": "Busy", "params": {}}"#).unwrap();

        // CCM S2 (floor_y = -4675): high grab y=-4360 vs low grab y=-4459 get distinct buckets!
        let mut ccm_high = st([3500.0, -4360.0, 4650.0], 0.0, 5, 1, 0);
        ccm_high.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        ccm_high.floor_y = -4675.0;
        let mut ccm_low = ccm_high.clone();
        ccm_low.pos[1] = -4459.0;
        assert_ne!(
            tree.key(&ccm_high),
            tree.key(&ccm_low),
            "CCM S2 high grab (y=-4360) must not share bucket with low grab (y=-4459)"
        );
        assert!(
            star_fall_landing_frames(ccm_high.pos[1] - ccm_high.floor_y, 0.0)
                > star_fall_landing_frames(ccm_low.pos[1] - ccm_low.floor_y, 0.0)
        );

        // WF S4 (floor_y = 256): high grab y=470.5 vs low grab y=320.5 get distinct buckets!
        let mut wf_high = st([0.0, 470.5, 0.0], 0.0, 24, 1, 0);
        wf_high.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        wf_high.floor_y = 256.0;
        let mut wf_low = wf_high.clone();
        wf_low.pos[1] = 320.5;
        assert_ne!(
            tree.key(&wf_high),
            tree.key(&wf_low),
            "WF S4 high grab (y=470.5) must not share bucket with low grab (y=320.5)"
        );
        assert!(
            star_fall_landing_frames(wf_high.pos[1] - wf_high.floor_y, 0.0)
                > star_fall_landing_frames(wf_low.pos[1] - wf_low.floor_y, 0.0)
        );
        // High-y (`y - floor = 200u`) vs low-y (`y - floor = 10u`) `ACT_FALL_AFTER_STAR_GRAB`
        // must produce distinct Busy keys (`fall_frames` AND `fall_y_bin`), and void falls
        // (`floor_y = -11000`) must never collide with grounded `y - floor = 0`!
        let mut high200 = st([0.0, 200.0, 0.0], 0.0, 14, 1, 0);
        high200.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        high200.floor_y = 0.0;
        let mut low10 = high200.clone();
        low10.pos[1] = 10.0;
        let k_hi = tree.key(&high200);
        let k_lo = tree.key(&low10);
        assert_ne!(k_hi, k_lo, "y-floor=200u and y-floor=10u must have distinct Busy keys");
        assert_eq!(k_hi.iter().find(|e| e.1 == 4).map(|e| e.2), Some(4));
        assert_eq!(k_lo.iter().find(|e| e.1 == 4).map(|e| e.2), Some(0));

        // Even with identical `fall_frames` (high GP vy=-40 vs low slow descent), `fall_y_bin` separates them!
        let mut high_gp = high200.clone();
        high_gp.vel[1] = -40.0; // fall_frames = 4, y_bin = 4
        let mut low_slow = high200.clone();
        low_slow.pos[1] = 40.0; // fall_frames = 4, y_bin = 0
        assert_eq!(
            star_fall_landing_frames(high_gp.pos[1] - high_gp.floor_y, high_gp.vel[1]),
            star_fall_landing_frames(low_slow.pos[1] - low_slow.floor_y, low_slow.vel[1]),
        );
        assert_ne!(tree.key(&high_gp), tree.key(&low_slow), "fall_y_bin must separate different heights even at same fall_frames");

        // Void fall (`floor_y = -11000`) must get high sentinel (60, 8), never colliding with grounded (0, 0).
        let mut void_fall = high200.clone();
        void_fall.floor_y = -11000.0;
        let mut grounded_fall = high200.clone();
        grounded_fall.pos[1] = 0.0;
        assert_ne!(tree.key(&void_fall), tree.key(&grounded_fall));
        assert_eq!(tree.key(&void_fall), vec![(0, 0, 6), (0, 2, 60), (0, 4, 8)]);

        // Fallback no-Busy tree also separates high-y vs low-y `ACT_FALL_AFTER_STAR_GRAB`.
        let tree_no_busy = Tree::load(r#"{"kind": "Root", "params": {"grid_log2": 10}}"#).unwrap();
        assert_ne!(tree_no_busy.key(&high200), tree_no_busy.key(&low10));
    }

    #[test]
    fn busy_separates_mario_positions_during_time_stop_cutscene() {
        let tree = Tree::load(r#"{"kind": "Busy", "params": {}}"#).unwrap();

        // BBH Big Boo star-spawn cutscene (time_stop = 0x4a): pre-cutscene climb at y=462
        // (and 2F y=879) must NOT collide with an incumbent frozen at y=30!
        let mut low = st([1385.0, 30.0, 1048.0], 0.0, 4, 1, 26);
        low.action = 0x0300_0880; // ACT_JUMP (frozen by time_stop = 0x4a)
        low.time_stop = 0x4a;

        let mut high = low.clone();
        high.pos = [1385.0, 462.0, 1048.0];
        high.action = 0x0100_0887; // ACT_SIDE_FLIP

        let mut floor2 = low.clone();
        floor2.pos = [1326.0, 879.0, 445.0];

        assert!(tree.busy(&low), "time_stop=0x4a must mark frozen Mario busy");
        assert!(tree.busy(&high));
        assert!(tree.busy(&floor2));
        assert_ne!(
            tree.key(&low),
            tree.key(&high),
            "y=462 must stay in a separate Busy bucket from y=30 during time_stop=0x4a"
        );
        assert_ne!(tree.key(&high), tree.key(&floor2));

        // Same coarse bin (within 256u XZ and 128u Y) shares one bucket so bucket count stays bounded.
        let mut low_nearby = low.clone();
        low_nearby.pos = [1400.0, 50.0, 1100.0];
        assert_eq!(tree.key(&low), tree.key(&low_nearby));

        // Normal controllable gameplay (time_stop == 0) is not busy and emits no Busy key.
        let mut normal = low.clone();
        normal.time_stop = 0;
        assert!(!tree.busy(&normal));
        assert!(tree.key(&normal).is_empty());

        // ACT_FALL_AFTER_STAR_GRAB still uses fall_frames (field 2) + fall_y_bin (field 4) even if time_stop != 0.
        let mut fall = st([1385.0, 462.0, 1048.0], 0.0, 4, 1, 26);
        fall.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        fall.floor_y = 0.0;
        fall.time_stop = 0x4a;
        let k_fall = tree.key(&fall);
        assert_eq!(k_fall.len(), 3);
        assert_eq!(k_fall[0], (0, 0, 6));
        assert_eq!(k_fall[1].1, 2);
        assert_eq!(k_fall[2], (0, 4, 8));
    }

    #[test]
    fn busy_separates_time_stop_from_controllable_when_busy_is_on_another_stage_or_absent() {
        // Reproduces BBH_S5_HP0_Climb (`atlas_bbhs5_wallcancel_v61b.json`): `Busy` is placed
        // only under `Star29_Grabbed` (min_stars=29), NOT under `HP0_Climb` (min_stars=28).
        let tree_sibling_busy = Tree::load(
            r#"{
                "kind": "Root",
                "params": {},
                "children": [
                    {
                        "name": "HP0_Climb",
                        "kind": "Stage",
                        "params": { "level": 4, "area": 1, "min_stars": 28, "max_stars": 28, "grid_log2": 7, "y_grid_log2": 7 }
                    },
                    {
                        "name": "Star29_Grabbed",
                        "kind": "Stage",
                        "params": { "level": 4, "area": 1, "min_stars": 29, "max_stars": 29 },
                        "children": [{ "name": "Star29_Busy", "kind": "Busy", "params": {} }]
                    }
                ]
            }"#,
        )
        .unwrap();
        let tree_no_busy = Tree::load(
            r#"{
                "kind": "Root",
                "params": {},
                "children": [
                    {
                        "name": "HP0_Climb",
                        "kind": "Stage",
                        "params": { "level": 4, "area": 1, "min_stars": 28, "max_stars": 28, "grid_log2": 7, "y_grid_log2": 7 }
                    }
                ]
            }"#,
        )
        .unwrap();

        let mut frozen = st([1439.6, 1921.0, 1946.0], -49.4, 4, 1, 0);
        frozen.stars = 28;
        frozen.action = 0x008c_0453; // ACT_SIDE_FLIP frozen during bhvStarSpawnCoordinates
        frozen.time_stop = 0x4a;

        let mut unfrozen = frozen.clone();
        unfrozen.time_stop = 0;

        let mut dialog = frozen.clone();
        dialog.time_stop = 0x46; // TIME_STOP_ACTIVE | TIME_STOP_DIALOG | TIME_STOP_ENABLED
        dialog.dialog = 12;

        assert!(super::is_pure_time_stop_cutscene(&frozen));
        assert!(!super::is_pure_time_stop_cutscene(&unfrozen));
        assert!(!super::is_pure_time_stop_cutscene(&dialog));

        for tree in [&tree_sibling_busy, &tree_no_busy] {
            assert!(tree.busy(&frozen), "time_stop=0x4a must always be marked busy");
            assert!(!tree.busy(&unfrozen), "post-cutscene time_stop=0 must be controllable");
            let kf = tree.key(&frozen);
            let ku = tree.key(&unfrozen);
            assert_ne!(
                kf, ku,
                "frozen time_stop=0x4a state must never alias or dominate unfrozen post-cutscene state"
            );
            // Synthetic root-owned busy tags must never pollute sibling Busy inst_ids (e.g. Star29_Busy).
            for &bid in &tree.busy_ids {
                assert!(
                    !kf.iter().any(|&(oid, _, _)| oid == bid),
                    "sibling Busy inst_id {bid} must not leak into HP0_Climb's key"
                );
            }
        }
    }
}
