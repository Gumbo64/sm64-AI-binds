use crate::objective::Tree;
use crate::testutil::{obj, st, with_objects};

const ATLAS: &str = include_str!("../../atlases/star120_us.json");

#[test]
fn root_modal_keys_preserve_busy_payload_and_cannon_control() {
    let root = Tree::load(r#"{"config":{"root_busy":true},"atlas":{"kind":"Root"}}"#).unwrap();
    let local = Tree::load(r#"{"kind":"Root","children":[{"kind":"Busy"}]}"#).unwrap();
    let mut s = st([20., 500., -40.], 0., 31, 1, 2);
    for mode in 0..6 {
        let mut state = s.clone();
        match mode {
            1 => state.act_select = true,
            2 => state.time_stop = 0x4a,
            3 => state.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB,
            4 => state.action = obrrt_core::layout::ACT_IN_CANNON,
            5 => state.dialog = 17,
            _ => {}
        }
        let mut expected = local.key(&state);
        for (id, field, _) in &mut expected {
            if *id == 1 {
                *id = 0;
                *field = [251, 252, 254, 253, 255][*field as usize];
            }
        }
        expected.sort_unstable();
        assert_eq!(root.key(&state), expected);
        assert_eq!(root.busy(&state), local.busy(&state));
    }
    s.action = obrrt_core::layout::ACT_IN_CANNON;
    assert!(!root.busy(&s));
    assert!(root.key(&s).contains(&(0, 251, 7)));
}

#[test]
fn transfer_requires_a_live_destination_and_hmc_excludes_the_upper_maze() {
    let tree = Tree::load(ATLAS).unwrap();
    let active = |s: &obrrt_core::St, name: &str| {
        tree.key(s)
            .iter()
            .any(|e| tree.insts[e.0 as usize].name.as_deref() == Some(name))
    };
    let dest = [1580., 1000., -180.];
    let mut source = obj("bhvPlatformOnTrack", 120, [1220., -1080., -3650.]);
    source.action = 1;
    let mut landing = obj("bhvPlatformOnTrack", 119, [1580., 980., -180.]);
    for (action, expected) in [(0, false), (1, true), (4, false)] {
        landing.action = action;
        let mut state = with_objects(
            st(dest, 0., 15, 1, 2),
            vec![source.clone(), landing.clone()],
        );
        assert_eq!(active(&state, "RRTransferLaunch"), expected);
        state.course_stars[14] = 1;
        assert!(!active(&state, "RRTransferLaunch"));
    }
    for (y, expected) in [(1843., false), (-2700., true)] {
        let pos = [-3533., y, -7040.];
        let lift = obj("bhvHmcElevatorPlatform", 109, pos);
        let state = with_objects(st(pos, 0., 7, 1, 1), vec![lift]);
        assert_eq!(active(&state, "HMCElevatorLaunch"), expected);
    }
}

#[test]
fn wing_timer_keys_only_the_final_star_approach() {
    let tree = Tree::load(ATLAS).unwrap();
    let id = tree
        .insts
        .iter()
        .find(|i| i.name.as_deref() == Some("WMotRCap"))
        .unwrap()
        .id as u16;
    let mut s = st([0.; 3], 0., 31, 1, 2);
    let active = |s: &obrrt_core::St| tree.key(s).iter().any(|e| e.0 == id);
    s.cap_timer = 950;
    s.coins = 16;
    assert!(!active(&s));
    s.mario_flags |= 8;
    for coins in (0..16).step_by(2) {
        s.coins = coins;
        assert!(!active(&s), "cap lane opened at {coins} coins");
    }
    s.coins = 16;
    assert!(active(&s));
    s.cap_timer = 1700;
    assert!(!active(&s));
    s.cap_timer = 950;
    s.course_stars[22] = 1;
    assert!(!active(&s));
}

#[test]
fn death_warp_has_only_two_live_phases_in_selected_course_areas() {
    let tree = Tree::load(ATLAS).unwrap();
    let id = tree
        .insts
        .iter()
        .find(|i| i.kind == "DeathWarp")
        .unwrap()
        .id as u16;
    let phase = |s: &obrrt_core::St| tree.key(s).into_iter().find(|e| e.0 == id).map(|e| e.2);
    let mut s = st([0.; 3], 0., 8, 1, 2);
    for op in [0, 1, 17, 20, -1] {
        s.delayed_warp_op = op;
        assert_eq!(phase(&s), None);
    }
    s.delayed_warp_op = obrrt_core::WARP_OP_DEATH;
    for (level, area) in [(6, 3), (16, 1), (26, 1), (8, 2), (8, 3), (12, 1)] {
        s.level = level;
        s.area = area;
        assert_eq!(phase(&s), None);
    }
    for op in [obrrt_core::WARP_OP_DEATH, obrrt_core::WARP_OP_DEATH_FALL] {
        s.delayed_warp_op = op;
        for level in [4, 7, 8, 9, 36] {
            s.level = level;
            s.area = 1;
            s.action = 0x0100_088c;
            assert_eq!(phase(&s), Some(1));
            for action in [0x1904, 0x1302, 0x1303] {
                s.action = action;
                assert_eq!(phase(&s), Some(2));
            }
        }
        s.health = 0xff;
        assert_eq!(phase(&s), None);
        s.health = 0x100;
    }
}

#[test]
fn carry_milestones_require_live_enlarged_hold_and_unowned_target() {
    let tree = Tree::load(ATLAS).unwrap();
    let id = tree
        .insts
        .iter()
        .find(|i| i.kind == "DeathWarp")
        .unwrap()
        .id as u16;
    let phase = |s: &obrrt_core::St| tree.key(s).into_iter().find(|e| e.0 == id).map(|e| e.2);
    let mut star = obj("bhvStar", 2, [0.; 3]);
    star.interact_type = obrrt_core::layout::INTERACT_STAR_OR_KEY;
    let mut s = with_objects(
        st([8000., 0., 0.], 0., 8, 1, 2),
        vec![star, obj("bhvBobomb", 1, [0.; 3])],
    );
    s.holding = true;
    s.held_slot = Some(1);
    s.held_radius = 117.;
    assert_eq!(phase(&s), Some(3));
    s.pos[0] = 1801.;
    assert_eq!(phase(&s), Some(3));
    s.pos[0] = 1800.;
    assert_eq!(phase(&s), Some(4));
    s.delayed_warp_op = 18;
    assert_eq!(phase(&s), Some(1));
    s.delayed_warp_op = 0;
    for i in 0..6 {
        let mut t = s.clone();
        match i {
            0 => t.health = 0xff,
            1 => t.holding = false,
            2 => t.held_radius = 99.,
            3 => t.course_stars[7] = 1,
            4 => t.level = 24,
            _ => t.delayed_warp_op = 17,
        }
        assert_eq!(phase(&t), None);
    }
    // Every zone of the lens, held or hands free, by its own course's stars.
    for (level, course) in [(4, 5), (7, 6), (8, 8), (9, 1), (36, 12)] {
        for action in [0x0800_0207, 0x8000_0a36, 0x0084_0452, 0x0300_0880] {
            let mut t = s.clone();
            (t.level, t.action) = (level, action);
            assert_eq!(phase(&t), Some(4), "{level} {action:x}");
            for radius in [65., 100.] {
                t.held_radius = radius;
                assert_eq!(phase(&t), None, "a plain Bob-omb, King Bob-omb");
            }
            t.held_radius = 117.;
            t.course_stars[course - 1] = 1;
            assert_eq!(phase(&t), None, "star owned");
        }
    }
}
