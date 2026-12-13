//! Set ABC_TRIALS_ROM and VENTURI_WASM_OVERRIDE to run with local hack assets.
//! The opening uses no movie, state injection or guide. Later isolated tests
//! optionally restore a reference checkpoint using ABC_TRIALS_REFERENCE.
use obrrt_core::{ButtonConstraints, GamePad, buttons::A_BUTTON, read_state, target::BoundKind};
use obrrt_search::ga::materialize_gen0_policies_with_buttons;
use venturi::objective::Tree;

#[test]
fn opening_from_power_on() -> anyhow::Result<()> {
    let Ok(rom) = std::env::var("ABC_TRIALS_ROM") else {
        eprintln!("Skipping live climb without ABC_TRIALS_ROM");
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let generator = obrrt_core::version::generator(&rom)?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let mut probe = generator.create_game()?;
    for opening in [
        BoundKind::Arc,
        BoundKind::InverseGoTo,
        BoundKind::SpeedBuild,
    ] {
        let mut game = generator.create_game()?;
        let mut f = 0;
        while read_state(&game, f, false).zone() != (9, 1) {
            assert!(f < 60);
            game.step_game(GamePad::new(0, 0, 0))?;
            f += 1;
        }
        let mut contacts = [None; 8];
        for kind in [
            opening,
            BoundKind::InverseGoTo,
            BoundKind::Arc,
            BoundKind::Arc,
            BoundKind::Arc,
            BoundKind::Arc,
        ] {
            let st = read_state(&game, f, true);
            let key = tree.key(&st);
            let b = tree
                .active_bindings(&st, tree.group(&st) as usize, None, &key)
                .filter(|b| {
                    b.kind.name() == kind.name()
                        && b.target
                            .explicit()
                            .is_some_and(|v| v.center()[1] > st.pos[1] + 100.)
                })
                .min_by_key(|b| st.hdist(b.target.explicit().unwrap().center()) as i32)
                .unwrap();
            let obj = game
                .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, b, None))
                .unwrap();
            assert!(obj.base_criteria(&st));
            let plans =
                materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
            assert!(plans.iter().flatten().all(|pad| pad.button & A_BUTTON == 0));
            for &pad in &plans[0] {
                game.step_game(pad)?;
                f += 1;
                let s = read_state(&game, f, false);
                let grounded = (s.pos[1] - s.floor_y).abs() < 0.01;
                for (i, hit) in [
                    grounded && s.floor_obj.is_some() && s.floor_y == 126.,
                    s.pos[1] >= 236.,
                    grounded && s.floor_y == 225.,
                    grounded && s.floor_y == 381.,
                    grounded && s.floor_y == 531.,
                    grounded && s.floor_y == 681.,
                    grounded && s.floor_y == 831.,
                    grounded && s.floor_y == 980.,
                ]
                .into_iter()
                .enumerate()
                {
                    if hit {
                        contacts[i].get_or_insert(f);
                    }
                }
            }
            let end = read_state(&game, f, true);
            assert!(
                matches!(
                    obj.eta(&end, &st, &mut Default::default()),
                    obrrt_core::Eta::Done
                ),
                "miss at {f} for {kind:?}"
            );
        }
        eprintln!("{opening:?} first contacts {contacts:?}");
        assert!(contacts.iter().all(Option::is_some) && contacts.windows(2).all(|p| p[0] < p[1]));
    }
    Ok(())
}

/// Independent maneuver check. Use the reference only to restore the runway,
/// then discard its controller stream before the crouch.
#[test]
fn kick_across_drop() -> anyhow::Result<()> {
    let (Ok(rom), Ok(movie)) = (
        std::env::var("ABC_TRIALS_ROM"),
        std::env::var("ABC_TRIALS_REFERENCE"),
    ) else {
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    for &pad in &venturi::util::load_m64(&movie)?[..756] {
        assert_eq!(pad.button & A_BUTTON, 0);
        game.step_game(pad)?;
    }
    let st = read_state(&game, 756, true);
    let key = tree.key(&st);
    let binding = tree
        .active_bindings(&st, tree.group(&st) as usize, None, &key)
        .find(|b| {
            matches!(b.kind, BoundKind::Arc)
                && b.target
                    .explicit()
                    .is_some_and(|v| v.center()[1] < st.pos[1] - 150.)
        })
        .unwrap();
    let obj = game
        .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, binding, None))
        .unwrap();
    let plans = materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
    let mut kicked = false;
    for (i, &pad) in plans[0].iter().enumerate() {
        assert_eq!(pad.button & A_BUTTON, 0);
        game.step_game(pad)?;
        let s = read_state(&game, 757 + i as u32, false);
        kicked |= s.action == 0x0180_08aa;
        if s.floor_y == 2555. && s.pos[1] == 2555. && s.vel[1] > 0. && kicked {
            eprintln!("kick bounce at frame {}", s.frame);
            return Ok(());
        }
    }
    panic!("no slide kick bounce");
}

#[test]
fn gap_ramps_and_enemy_contacts() -> anyhow::Result<()> {
    let (Ok(rom), Ok(movie)) = (
        std::env::var("ABC_TRIALS_ROM"),
        std::env::var("ABC_TRIALS_REFERENCE"),
    ) else {
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let generator = obrrt_core::version::generator(&rom)?;
    let mut probe = generator.create_game()?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let pads = venturi::util::load_m64(&movie)?;
    for (start, height) in [
        (447, 1186.),
        (546, 2365.),
        (662, 2965.),
        (880, 2809.),
        (2605, 3038.),
        (2636, 3984.),
        (2868, 4279.),
        (3183, 4629.),
    ] {
        let mut game = generator.create_game()?;
        for &pad in &pads[..start] {
            assert_eq!(pad.button & A_BUTTON, 0);
            game.step_game(pad)?;
        }
        let st = read_state(&game, start as u32, true);
        let key = tree.key(&st);
        let binding = tree
            .active_bindings(&st, tree.group(&st) as usize, None, &key)
            .find(|b| {
                matches!(b.kind, BoundKind::Arc)
                    && b.target
                        .explicit()
                        .is_some_and(|v| (v.center()[1] - height).abs() < 100.)
            })
            .unwrap();
        let obj = game
            .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, binding, None))
            .unwrap();
        let plans =
            materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;

        let mut landed = None;
        for (i, &pad) in plans[0].iter().enumerate() {
            assert_eq!(pad.button & A_BUTTON, 0);
            game.step_game(pad)?;
            let s = read_state(&game, (start + 1 + i) as u32, false);

            if s.floor_y == height && s.pos[1] == height {
                landed = Some(s.frame);
                break;
            }
        }
        assert!(landed.is_some(), "missed {height} from {start}");
        eprintln!("from {start} landed at {height} on {landed:?}");
    }
    Ok(())
}

use Checkpoint::*;
use obrrt_core::target::{
    ContactMode::{self, *},
    TargetVolume,
};

#[derive(Clone, Copy, Debug)]
enum Checkpoint {
    Contact(u16, ContactMode),
    Pitch,
    Recover,
    Arc,
}

/// Each row gives a restored start, an atlas goal, and the observed first
/// completion frame and rounded height. Only the prefix game reads the movie.
/// The policy and its replay each start from a clean copy of that game.
fn check_mid(cases: &[(usize, Checkpoint, u32, i32)]) -> anyhow::Result<()> {
    let (Ok(rom), Ok(movie)) = (
        std::env::var("ABC_TRIALS_ROM"),
        std::env::var("ABC_TRIALS_REFERENCE"),
    ) else {
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let movie = venturi::util::load_m64(&movie)?;
    let mut cursor = 0;

    for &(start, goal, end, height) in cases {
        for &p in &movie[cursor..start] {
            assert_eq!(p.button & A_BUTTON, 0);
            game.step_game(p)?;
        }
        cursor = start;
        let st = read_state(&game, start as u32, true);
        let key = tree.key(&st);
        let binding = tree
            .active_bindings(&st, tree.group(&st) as usize, None, &key)
            .find(|b| match (goal, &b.target) {
                (
                    Contact(slot, mode),
                    TargetVolume::Contact {
                        slot: q, mode: m, ..
                    },
                ) => *q == slot && *m == mode,
                (Pitch, TargetVolume::SeesawPitch { slot: 93, .. }) => true,
                (Recover, _) => {
                    matches!(b.kind, BoundKind::InverseGoTo)
                        && b.target
                            .explicit()
                            .is_some_and(|v| (v.center()[1] - height as f32 - 10.).abs() < 2.)
                }
                (Arc, _) => {
                    matches!(b.kind, BoundKind::Arc)
                        && b.target
                            .explicit()
                            .is_some_and(|v| (v.center()[1] - height as f32 - 10.).abs() < 2.)
                }
                _ => false,
            })
            .unwrap_or_else(|| panic!("inactive {goal:?} at {start}"));
        let obj = game
            .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, binding, None))
            .unwrap_or_else(|| panic!("unbound {goal:?} at {start}"));
        assert!(obj.base_criteria(&st), "{start} {goal:?}");
        let plans =
            materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
        assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
        // These short exits use the second launch policy, which brakes laterally.
        let plan = usize::from(matches!(goal, Contact(118 | 107 | 106, Launch)));
        probe.sync_from(&game)?;
        let mut mem = Default::default();
        let mut eta = obj.eta(&st, &st, &mut mem);
        let mut states = vec![st];
        for (i, &pad) in plans[plan].iter().enumerate() {
            probe.step_game(pad)?;
            let s = read_state(&probe, (start + 1 + i) as u32, true);
            eta = obj.eta(&s, &states[0], &mut mem);
            states.push(s);
        }
        let last = states.last().unwrap();
        let saw = |action| states.iter().any(|s| s.action == action);
        eprintln!("{start} {goal:?} -> {} y={:.2}", last.frame, last.pos[1]);
        assert!(
            matches!(eta, obrrt_core::Eta::Done),
            "missed {goal:?} at {start}"
        );
        assert_eq!(
            (last.frame, last.pos[1].round() as i32),
            (end, height),
            "{goal:?} at {start}"
        );
        match goal {
            Contact(slot, Cross) => {
                assert!(
                    states
                        .iter()
                        .any(|s| s.floor_obj == Some(slot) && s.action == 0x0c400201)
                );
                assert!(saw(0x0800034b) && saw(0x54c) && saw(0x54d));
            }
            Contact(slot, Board) => {
                assert_eq!(last.floor_obj, Some(slot));
                if slot == 102 {
                    // Both a live slide approach and an immediate rollout
                    // should transfer in the same moving-bar window.
                    assert_eq!(
                        states
                            .iter()
                            .find(|s| s.action == 0x010008a6)
                            .unwrap()
                            .frame,
                        9816
                    );
                }
                assert!((last.floor_y - last.pos[1]).abs() < 0.1);
                assert!(saw(0x010008a6));
            }
            Contact(slot, Exit) => {
                assert_ne!(last.floor_obj, Some(slot));
                assert!(saw(0x010008a6));
                if slot == 93 {
                    assert!(
                        saw(0x00880456)
                            && plans[plan][0].button & obrrt_core::buttons::B_BUTTON != 0
                    );
                }
            }
            Contact(129, Launch) => assert!(saw(0x20370) && saw(0x010208be)),
            Contact(_, Launch) => {
                assert!(states.windows(2).any(|w| w[1].vel[1] > w[0].vel[1] + 8.))
            }
            Contact(slot, mode) => {
                assert!(states.iter().any(|s| s.held_slot == Some(slot)));
                if mode != Pound {
                    assert!(!last.holding);
                }
                match mode {
                    Throw if slot == 130 => assert!(saw(0x447) && saw(0x80000589)),
                    Throw => assert!(saw(0x442) && saw(0x80000588)),
                    AirThrow => {
                        if !states[0].holding {
                            assert!(saw(0x385) && saw(0x442));
                        }
                        assert!(saw(0x010008a1) && saw(0x830008ab));
                    }
                    Drop => assert!(saw(0x385) && saw(0x0c008223)),
                    Pound => assert!(saw(0x385) && saw(0x008008a9)),
                    _ => unreachable!(),
                }
            }
            Pitch => {
                assert_eq!(last.floor_obj, Some(93));
                assert!(
                    last.objects()
                        .iter()
                        .any(|o| o.slot == 93 && o.pitch_roll[0] <= -8192)
                );
            }
            Recover => {
                assert!(matches!(states[0].action, 0x0002_0460..=0x0002_0465));
                assert!(saw(0x04000440));
            }
            Arc if height == 15387 => {
                assert!(saw(0x0188088a) && saw(0x00100342) && saw(0x00100343))
            }
            Arc => assert!(saw(0x0800034b) && saw(0x54c) && saw(0x54d)),
        }
    }
    Ok(())
}

#[test]
fn enemy_launches_and_object_transfers() -> anyhow::Result<()> {
    check_mid(&[
        (3367, Contact(134, Board), 3379, 4729),
        (3487, Contact(134, Exit), 3497, 5213),
        (3882, Contact(123, Launch), 3894, 5442),
        (4470, Contact(133, Launch), 4482, 5706),
        (5357, Contact(132, Launch), 5365, 6079),
        (5761, Contact(121, Launch), 5777, 6359),
        (5879, Contact(131, Throw), 5926, 6359),
        (5988, Contact(131, Pound), 5996, 6359),
        (6627, Arc, 6681, 6588),
        (6969, Contact(130, Throw), 7087, 6876),
        (7440, Contact(130, AirThrow), 7546, 6852),
        (7554, Contact(130, AirThrow), 7562, 6852),
        (7852, Contact(130, AirThrow), 7857, 7298),
        (8411, Contact(129, Launch), 8449, 8612),
        (8667, Contact(118, Launch), 8682, 9087),
        (8791, Contact(117, Launch), 8803, 9577),
        (9168, Contact(107, Launch), 9180, 9577),
        (9529, Contact(106, Launch), 9546, 10177),
    ])
}

#[test]
fn moving_surfaces_and_post() -> anyhow::Result<()> {
    check_mid(&[
        (9652, Contact(104, Board), 9671, 10327),
        (9752, Contact(103, Board), 9760, 10477),
        (9811, Contact(102, Board), 9825, 10627),
        (9815, Contact(102, Board), 9825, 10627),
        (9831, Contact(102, Exit), 9840, 10777),
        (9927, Contact(101, Board), 9949, 10972),
        (10017, Contact(100, Board), 10033, 11396),
        (10163, Contact(99, Board), 10169, 11955),
        (10221, Contact(99, Exit), 10231, 12283),
        (10322, Contact(98, Cross), 10373, 12533),
        (10329, Arc, 10376, 12533),
        (10446, Contact(97, Board), 10454, 12739),
        (10490, Contact(96, Board), 10499, 12893),
        (10555, Contact(95, Board), 10565, 13047),
        (10592, Contact(95, Exit), 10600, 13201),
        (10616, Contact(94, Board), 10624, 13406),
    ])
}

#[test]
fn ledges_balance_and_pole() -> anyhow::Result<()> {
    check_mid(&[
        (11216, Arc, 11267, 13448),
        (11435, Arc, 11483, 13656),
        (11526, Contact(93, Board), 11534, 13862),
        (11680, Pitch, 11700, 13879),
        (11868, Contact(93, Exit), 11879, 14720),
        (11918, Contact(92, Drop), 11967, 14720),
        (13079, Arc, 13172, 15387),
    ])
}

#[test]
fn knockback_recovery_and_rabbit_ledge() -> anyhow::Result<()> {
    check_mid(&[
        (3758, Recover, 3805, 5213),
        (4267, Recover, 4316, 5442),
        (8449, Recover, 8546, 8612),
        (12908, Arc, 12958, 14937),
    ])
}
