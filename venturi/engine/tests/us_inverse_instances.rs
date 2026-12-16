//! Regression coverage for the US 120-star inverse binding audit.
use obrrt_core::target::{BoundDirective, BoundKind, ContactMode, TargetVolume, Volume};
use obrrt_core::{St, read_state};
use obrrt_objectives::inverse::{InverseGoTo, bind};
use venturi::objective::Tree;

const ATLAS: &str = include_str!("../atlases/star120_us.json");

fn goto(target: TargetVolume) -> BoundDirective {
    BoundDirective {
        kind: BoundKind::InverseGoTo,
        target,
        weight: 1.,
        next_target: None,
        min_speed: None,
        target_yaw: None,
        required_action: None,
        actor_slot: None,
    }
}

#[test]
fn goto_checks_the_nearest_point_including_boundary() {
    let st = St {
        level: 14,
        area: 1,
        ..St::default()
    };
    for (x, y, ok) in [
        (1500., 600., true),
        (1500., -900., true),
        (1501., 0., false),
        (0., 601., false),
        (0., -901., false),
    ] {
        let b = goto(TargetVolume::Box {
            min: [x, if y < 0. { y - 100. } else { y }, -100.],
            max: [x + 2000., if y < 0. { y } else { y + 100. }, 100.],
        });
        let (obj, reasons) = InverseGoTo::capture_rejects(|| bind(&st, &[], &b, None));
        assert_eq!(obj.is_some(), ok, "{x}, {y}");
        if ok {
            assert!(reasons.is_empty());
        } else {
            assert_eq!(reasons, [("Inverse::GoTo", "Dist")]);
        }
    }
}

#[test]
fn guide_uses_lookahead_and_missing_targets_are_not_distance_rejects() {
    let st = St::default();
    let b = goto(TargetVolume::GuideTransition {
        lookahead_min: 1,
        lookahead_max: 90,
        pad: 20.,
    });
    let guide = Volume::cuboid([5000., 3000., 0.], [50.; 3]);
    assert!(bind(&st, &[], &b, Some(guide)).is_some());
    for b in [b, goto(TargetVolume::ActiveStar)] {
        let (obj, reasons) = InverseGoTo::capture_rejects(|| bind(&st, &[], &b, None));
        assert!(obj.is_none());
        assert_eq!(reasons, [("Inverse::GoTo", "Other")]);
    }
}

#[test]
fn slabs_face_the_exit_and_cover_the_stairs() {
    let tree = Tree::load(ATLAS).unwrap();
    let mut count = 0;
    for (id, bindings) in &tree.bindings {
        for b in bindings {
            let TargetVolume::Slab {
                normal,
                center,
                half_extents,
            } = b.target
            else {
                continue;
            };
            count += 1;
            match tree.insts[*id].name.as_deref().unwrap() {
                "Course_BitDW" | "Course_BoB" => assert_eq!(normal, [0., 0., -1.]),
                "Course_WF" => assert_eq!(normal, [-0.7071, 0., -0.7071]),
                "BoBBombClipGate" => assert!(
                    matches!(b.kind, BoundKind::PusherClip) && normal[0] < 0. && normal[2] < 0.
                ),
                "Course_BBH" => assert!(center[1].abs() <= half_extents[1]),
                name => panic!("unexpected slab owner {name}"),
            }
        }
    }
    assert_eq!(count, 5);
}

#[test]
fn us_route_activates_corrected_platforms_and_speed_boxes() -> anyhow::Result<()> {
    use std::collections::BTreeSet;
    let root = std::env::var_os("US_TTC_ASSETS")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| "/workspaces/sm64-combined/sm64-AI-binds".into());
    let movie = root
        .join("venturi/runs/ds_swarm/shared_notes")
        .join("us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64");
    let rom = root.join("baserom.us.z64");
    if !movie.is_file() || !rom.is_file() {
        eprintln!("Set US_TTC_ASSETS to a checkout with the US ROM and v135 reference");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut game = generator.create_game()?;
    let tree = Tree::load(ATLAS)?;
    let mut boarded = BTreeSet::new();
    let mut speeds = BTreeSet::new();
    let mut wiggler = false;
    for (i, pad) in venturi::util::load_m64(movie.to_str().unwrap())?
        .into_iter()
        .enumerate()
    {
        game.step_game(pad)?;
        let frame = i as u32 + 1;
        let s = read_state(&game, frame, false);
        if !s.controllable()
            || (s.floor_obj.is_none() && s.forward_vel.abs() < 48. && s.zone() != (13, 3))
        {
            continue;
        }
        let s = read_state(&game, frame, true);
        let key = tree.key(&s);
        for b in tree.active_bindings(&s, tree.group(&s) as usize, None, &key) {
            match &b.target {
                TargetVolume::SeesawPitch { slot, .. }
                | TargetVolume::Contact {
                    slot,
                    mode: ContactMode::Board,
                    ..
                } if Some(*slot) == s.floor_obj => {
                    boarded.insert((s.level, *slot));
                }
                TargetVolume::Box { .. }
                    if matches!(b.kind, BoundKind::SpeedBuild)
                        && s.forward_vel.abs() >= b.min_speed.unwrap()
                        && b.target.explicit().unwrap().contains(s.pos) =>
                {
                    speeds.insert(s.level);
                }
                TargetVolume::Box { .. }
                    if s.zone() == (13, 3)
                        && matches!(b.kind, BoundKind::InverseGoTo)
                        && b.target.explicit().unwrap().contains(s.pos) =>
                {
                    wiggler = true;
                }
                _ => {}
            }
        }
    }
    // Every retained Board or SeesawPitch directive must be available on
    // its platform at least once under the real lens tree.
    for platform in [
        (7, 109),
        (8, 19),
        (11, 67),
        (14, 5),
        (14, 31),
        (15, 103),
        (15, 118),
        (15, 121),
        (17, 87),
        (17, 89),
        (19, 73),
        (19, 85),
        (21, 85),
        (24, 73),
    ] {
        assert!(boarded.contains(&platform), "{platform:?}");
    }
    // Recalibrated Endless Stairs, Boulder Tunnel and THI overhang.
    for level in [6, 7, 13] {
        assert!(speeds.contains(&level), "missing speed target in L{level}");
    }
    assert!(wiggler);
    Ok(())
}

/// The v135 route never enters a cannon. Exercise the off-route gate without
/// changing simulator memory.
#[test]
fn cannon_bindings_require_a_nearby_cannon_and_the_firing_action() {
    use obrrt_core::{Obj, ObjId, bhv_addr, layout::ACT_IN_CANNON};
    let tree = Tree::load(ATLAS).unwrap();
    let bhv = bhv_addr("bhvCannon").unwrap();
    let cannon = Obj {
        id: ObjId { bhv, home: [0; 3] },
        slot: 4,
        bhv,
        pos: [0.; 3],
        home: [0.; 3],
        interact_type: 0,
        interact_status: 0,
        action: 0,
        health: 0,
        value: 0,
        loot_coins: 0,
        beh_params: 0,
        held_state: 0,
        intangible_timer: 0,
        timer: 0,
        yaw: 0,
        pitch_roll: [0; 2],
        pyramid_normal: [0., 1., 0.],
        pyramid_mario_on_platform: 0, forward_vel: 0.,
        raw_1ac: [0; 4],
    };
    for (level, stars) in [(13, 84), (15, 108)] {
        let mut st = St {
            level,
            area: 1,
            stars,
            action: ACT_IN_CANNON,
            action_state: 2,
            objects: Some(std::sync::Arc::new(vec![cannon.clone()])),
            ..St::default()
        };
        let active = |s: &St| {
            let key = tree.key(s);
            tree.active_bindings(s, tree.group(s) as usize, None, &key)
                .any(|b| matches!(b.kind, BoundKind::Cannon))
        };
        assert!(active(&st), "L{level}");
        st.action_state = 1;
        assert!(!active(&st));
        st.action_state = 2;
        st.pos[0] = 300.;
        assert!(!active(&st));
        st.pos[0] = 0.;
        st.action = 0x0400_0440;
        assert!(!active(&st));
    }
}
