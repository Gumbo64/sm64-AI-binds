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
        let mut movie = Vec::new();
        while read_state(&game, f, false).zone() != (9, 1) {
            assert!(f < 60);
            game.step_game(GamePad::new(0, 0, 0))?;
            f += 1;
        }
        movie.resize(f as usize, GamePad::default());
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
                movie.push(pad);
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

        // Continue the same game. The spatial route belongs to the atlas.
        // Select ground movement where the Arc cannot reach the next ramp.
        let mut paused = false;
        let mut kick = false;
        let mut rebound = false;
        let mut bounce = false;
        for milestone in [
            "strip",
            "takeoff",
            "step",
            "block",
            "ramp foot",
            "ramp top",
            "slippery foot",
            "slippery top",
            "turn",
            "kick",
            "Skeeter",
        ] {
            let st = read_state(&game, f, true);
            let key = tree.key(&st);
            let binding = tree
                .active_bindings(&st, tree.group(&st) as usize, None, &key)
                .filter(|b| match milestone {
                    "ramp top" | "kick" => matches!(b.kind, BoundKind::InverseGoTo),
                    _ => matches!(b.kind, BoundKind::Arc),
                })
                .max_by(|a, b| a.weight.total_cmp(&b.weight))
                .unwrap_or_else(|| panic!("no movement policy for {milestone} at {f}"));
            let obj = game
                .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, binding, None))
                .unwrap();
            assert!(obj.base_criteria(&st), "inactive {milestone} at {f}");
            let plans =
                materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
            assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
            let mut prev = st.clone();
            for &pad in &plans[0] {
                movie.push(pad);
                game.step_game(pad)?;
                f += 1;
                let cur = read_state(&game, f, false);
                assert_eq!(cur.zone(), st.zone());
                paused |= milestone == "step" && cur.play_mode == 2;
                kick |= cur.action == 0x0180_08aa
                    && cur.floor_y == 2555.
                    && cur.pos[1] == cur.floor_y
                    && cur.vel[1] > 0.;
                rebound |= kick && cur.pos[1] == 2578. && cur.vel[1] > 0.;
                bounce |=
                    rebound && prev.vel[1] < 0. && cur.vel[1] == 26. && cur.action == 0x0100_08a6;
                prev = cur;
            }
            let end = read_state(&game, f, true);
            eprintln!("{opening:?} {milestone} f{f} {:.2?}", end.pos);
            assert!(
                matches!(
                    obj.eta(&end, &st, &mut Default::default()),
                    obrrt_core::Eta::Done
                ),
                "missed {milestone} at {f} for {:?}",
                binding.target
            );
        }
        let end = read_state(&game, f, false);
        assert!(paused && kick && rebound && bounce);
        assert_eq!((end.pos[1], end.floor_y), (2809., 2809.));

        // Keep the same game through the escort, twirl and Boo turn.
        let st = read_state(&game, f, true);
        let key = tree.key(&st);
        use obrrt_core::target::{ContactMode, TargetVolume};
        let b = tree
            .active_bindings(&st, tree.group(&st) as usize, None, &key)
            .find(|b| {
                matches!(b.kind, BoundKind::EnemyLure)
                    && matches!(&b.target, TargetVolume::Contact {
                        behavior, mode: ContactMode::Launch, ..
                    } if behavior == "bhvGoomba")
            })
            .unwrap();
        let obj = game
            .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, b, None))
            .unwrap();
        assert!(obj.base_criteria(&st));
        let plans =
            materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
        assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
        let TargetVolume::Contact { slot, .. } = &b.target else {
            unreachable!()
        };
        let mut health = st.health;
        let mut recovered = false;
        let mut contacts = 0;
        let mut hit = false;
        let mut beyond_leash = false;
        let mut mem = Default::default();
        let mut eta = obj.eta(&st, &st, &mut mem);
        for &pad in &plans[0] {
            movie.push(pad);
            game.step_game(pad)?;
            f += 1;
            let s = read_state(&game, f, true);
            assert_eq!(s.zone(), st.zone());
            beyond_leash |= s
                .objects()
                .iter()
                .any(|o| o.slot == *slot && obrrt_core::dist(o.home, o.pos) > 1000.);
            assert!(s.health > 0x100);
            eta = obj.eta(&s, &st, &mut mem);
            let taking_hit = s.action == 0x0002_0464;
            if taking_hit && !hit {
                contacts += 1;
            }
            hit = taking_hit;
            recovered |= contacts > 0 && s.health > health;
            health = s.health;
        }
        let end = read_state(&game, f, true);
        assert!(contacts >= 3 && recovered && beyond_leash);
        assert!(matches!(eta, obrrt_core::Eta::Done));
        assert_eq!((end.pos[1], end.floor_y), (3038., 3038.));
        eprintln!(
            "{opening:?} Goomba f{f} {:.2?} after {contacts} contacts",
            end.pos
        );
        let mut upright = false;
        let mut buffered_exit = false;
        let mut drop_roll = false;
        let mut heavy_throw = false;
        let mut light_hold = false;
        let mut air_throw = false;
        for (height, contact) in [
            (3984., None),
            (4279., Some((135, ContactMode::Launch))),
            (4629., Some((125, ContactMode::Launch))),
            (4729., Some((134, ContactMode::Board))),
            (5213., Some((134, ContactMode::Exit))),
            (5442., Some((124, ContactMode::Launch))),
            (5706., Some((133, ContactMode::Launch))),
            (5706., Some((122, ContactMode::Launch))),
            (6079., Some((132, ContactMode::Launch))),
            (6359., Some((121, ContactMode::Launch))),
            (6359., Some((u16::MAX, ContactMode::Pound))),
            (6588., Some((u16::MAX, ContactMode::Launch))),
            (6876., Some((u16::MAX, ContactMode::Launch))),
            (6876., Some((u16::MAX, ContactMode::Throw))),
            (7322., Some((u16::MAX, ContactMode::AirThrow))),
        ]
        .into_iter()
        .chain(
            [
                (7322., Some((u16::MAX, ContactMode::AirThrow))),
                (8612., Some((u16::MAX, ContactMode::Launch))),
                (9087., Some((u16::MAX, ContactMode::Launch))),
                (9577., Some((u16::MAX, ContactMode::Launch))),
            ]
            .into_iter()
            .filter(|_| matches!(opening, BoundKind::Arc)),
        ) {
            let st = read_state(&game, f, true);
            let key = tree.key(&st);
            let binding = tree
                .active_bindings(&st, tree.group(&st) as usize, None, &key)
                .find(|b| match contact {
                    Some(goal) => matches!(&b.target, TargetVolume::Contact {slot,mode,..} if (*slot,*mode)==goal),
                    None => matches!(b.kind, BoundKind::InverseGoTo)
                        && b.target.explicit().is_some_and(|v| (v.center()[1] - height).abs() < 100.),
                })
                .unwrap_or_else(||panic!("missing binding for Y{height} at {f}"));
            let obj = game
                .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, binding, None))
                .unwrap();
            assert!(obj.base_criteria(&st));
            let plans =
                materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
            let mut mem = Default::default();
            let mut eta = obj.eta(&st, &st, &mut mem);
            for &pad in &plans[0] {
                assert_eq!(pad.button & A_BUTTON, 0);
                movie.push(pad);
                game.step_game(pad)?;
                f += 1;
                let s = read_state(&game, f, true);
                assert_eq!(s.zone(), st.zone());
                assert!(s.health > 0x100);
                if st.pos[1] >= 7322. {
                    assert_eq!(s.health, 640);
                }
                heavy_throw |= s.action == 0x8000_0589 && s.pos[1] == 6876.;
                light_hold |= heavy_throw && s.action == 0x442 && s.holding;
                air_throw |= light_hold && s.action == 0x8300_08ab;
                upright |= s.floor_obj == Some(134) && s.pos[1] == 5059. && s.floor_y == 5059.;
                buffered_exit |= upright && s.play_mode == 2 && s.action == 0x0088_0456;
                if height == 6359.
                    && s.action == 0x0100_08a6
                    && pad.button & obrrt_core::buttons::B_BUTTON != 0
                {
                    drop_roll |= s.objects().iter().any(|o| {
                        o.slot == 121 && o.bhv_name() == "bhvGoomba" && o.pos[1] < o.home[1]
                    });
                }
                eta = obj.eta(&s, &st, &mut mem);
            }
            let end = read_state(&game, f, true);
            assert_eq!((end.pos[1], end.floor_y), (height, height));
            assert!(matches!(eta, obrrt_core::Eta::Done));
            eprintln!("{opening:?} landing f{f} {:.2?}", end.pos);
        }
        assert!(air_throw, "missing heavy throw, light hold or air throw");
        assert!(upright && buffered_exit);
        assert!(drop_roll, "missing rollout on the falling Goomba");
        assert_eq!(movie.len(), f as usize);
        assert!(movie.iter().all(|p| p.button & A_BUTTON == 0));
        if matches!(opening, BoundKind::Arc)
            && let Ok(path) = std::env::var("ABC_TRIALS_ARCHIVE")
        {
            // The ABC verifier consumes an archive. Store the actual power-on
            // and terminal keys with one uninterrupted controller segment.
            use venturi::{
                archive::{Archive, Found},
                search::zone,
            };
            let boot = generator.create_game()?;
            let start = read_state(&boot, 0, true);
            let save = boot.save_state();
            let mut archive = Archive::new(&save, &save, tree.key(&start), zone(&start))
                .with_groups(tree.rank(), true);
            let end = read_state(&game, f, true);
            let endpoint = Found {
                key: tree.key(&end),
                t: movie.len(),
                group: tree.group(&end),
                zone: zone(&end),
                busy: tree.busy(&end),
                entered: true,
                pos: end.pos.map(|v| v as i16),
                wedges: end.wedges().clamp(0, 8) as u8,
                act: end.act,
                coins: end.coins as i16,
                star_bits: end.collected(),
                rng_seed: end.rng_seed,
                gt_mod64: (end.global_timer & 63) as u8,
                ..Default::default()
            };
            assert!(archive.insert(endpoint, f, 0, &movie, 0, true).is_some());
            std::fs::create_dir(&path)?;
            archive.write(&path)?;
        }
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
            matches!(b.kind, BoundKind::InverseGoTo)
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
                matches!(b.kind, BoundKind::Arc | BoundKind::InverseGoTo)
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
    Pitch(u16),
    Summit(i32, i32),
    Recover,
    Arc,
}

/// Each row gives a restored start, an atlas goal, and the observed first
/// completion frame and rounded height. Only the prefix game reads the movie.
/// The policy and its replay each start from a clean copy of that game.
fn check_climb(cases: &[(usize, Checkpoint, u32, i32)]) -> anyhow::Result<()> {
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
        // These old checkpoints begin *inside* an interaction (sometimes
        // already holding the actor). Keep the single-contact regression
        // separate from the full runway policies in the live atlas.
        let isolated = match goal {
            Contact(slot, mode) => {
                let actor = st.objects().iter().find(|o| o.slot == slot).unwrap();
                let pos = match (actor.bhv_name(), mode) {
                    ("bhvChuckya", Throw) => Some([-5930., 6876., 7500.]),
                    ("bhvChuckya", AirThrow) if start == 7852 => Some([-6670., 7100., 4400.]),
                    ("bhvChuckya", AirThrow) => Some([-7100., 6700., 5700.]),
                    ("bhvHeaveHo", Launch) => Some([-7070., 8612., 1280.]),
                    ("bhvFlyingBookend", Launch) => Some([-7560., 9087., -320.]),
                    ("bhvMontyMole", Launch) => Some([-7144., 9577., -1900.]),
                    _ => None,
                };
                pos.map(|pos| obrrt_core::target::BoundDirective {
                    kind: BoundKind::EnemyLure,
                    target: TargetVolume::Contact {
                        slot,
                        mode,
                        pos,
                        behavior: actor.bhv_name().to_owned(),
                    },
                    weight: 2.,
                    next_target: None,
                    min_speed: None,
                    target_yaw: None,
                    required_action: None,
                    actor_slot: None,
                })
            }
            _ => None,
        };
        let binding = tree
            .active_bindings(&st, tree.group(&st) as usize, None, &key)
            .find(|b| match (goal, &b.target) {
                (
                    Contact(slot, mode),
                    TargetVolume::Contact {
                        slot: q, mode: m, ..
                    },
                ) => *q == slot && *m == mode,
                (Pitch(slot), TargetVolume::SeesawPitch { slot: q, .. }) => slot == *q,
                (Summit(x, y), t) => {
                    matches!(b.kind, BoundKind::InverseGoTo | BoundKind::SpeedBuild)
                        && t.explicit()
                            .is_some_and(|v| v.center()[..2] == [x as f32, y as f32])
                }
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
            .or(isolated.as_ref())
            .unwrap_or_else(|| panic!("inactive {goal:?} at {start}"));
        let obj = game
            .with_memory(|m| obrrt_objectives::inverse::bind(&st, m, binding, None))
            .unwrap_or_else(|| panic!("unbound {goal:?} at {start}"));
        assert!(obj.base_criteria(&st), "{start} {goal:?}");
        let plans =
            materialize_gen0_policies_with_buttons(obj.as_ref(), &st, &game, &mut probe, mask)?;
        assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
        // Use lateral braking on short launches, and direct swimming on water entry.
        let plan =
            usize::from(matches!(goal, Contact(118 | 107 | 106, Launch)) || matches!(start, 13945));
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
                    Drop if slot == 40 => {
                        assert!(saw(0x383) && saw(0xc008221));
                        assert!(obrrt_core::dist(last.holp, [-1074., 27682., 4853.]) < 2.);
                    }
                    Drop if slot == 44 => assert!(saw(0x383) && saw(0x442) && saw(0x4808459)),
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
            Pitch(slot) => {
                assert_eq!(last.floor_obj, Some(slot));
                assert!(last.objects().iter().any(|o| o.slot == slot
                    && if slot == 93 {
                        o.pitch_roll[0] <= -8192
                    } else {
                        o.pitch_roll[0] >= 4096
                    }));
            }
            Summit(..) => {
                let held = |name: &str| {
                    states.iter().any(|s| {
                        s.objects()
                            .iter()
                            .any(|o| s.held_slot == Some(o.slot) && o.bhv_name() == name)
                    })
                };
                let supported = |slot| states.iter().any(|s| s.floor_obj == Some(slot));
                match start {
                    13318 => assert!(saw(0x188088a) && last.action == 0x100088c),
                    13320 => assert!(saw(0x100342) && saw(0x100343)),
                    13370 => assert!(saw(0x100344)),
                    13410 => assert!(saw(0x10208b6) && saw(0x4000471)),
                    13539 => assert!(saw(0x800034b) && saw(0x54c) && saw(0x54d)),
                    13945 => assert!(saw(0x300022c2) && saw(0x300024e1)),
                    14504 => {
                        assert!(saw(0x300024e1) && last.pos[1] > last.water_level as f32 - 80.)
                    }
                    15130 => assert!(saw(0x300024e1) && saw(0x4808459) && saw(0x4000445)),
                    17796 => assert!(
                        supported(74) && last.floor_obj == Some(73) && last.held_slot == Some(80)
                    ),
                    17932 => assert!(last.floor_obj == Some(73) && last.held_slot == Some(80)),
                    19680 => assert!(
                        supported(73) && last.floor_obj == Some(72) && held("bhvWhitePuff2")
                    ),
                    20240 => assert!(
                        saw(0x10008a1) && last.floor_obj == Some(69) && last.held_slot == Some(80)
                    ),
                    22694 | 23416 | 30993 => {
                        assert!(saw(0x188088a) && saw(0x100342) && saw(0x100343))
                    }
                    23490 => assert!(saw(0x100343)),
                    23850 => assert!(saw(0x4000440) && last.action == 0x20810446),
                    23857 => assert!(
                        matches!(binding.kind, BoundKind::SpeedBuild)
                            && last.action == 0x20810446
                            && last.forward_vel > states[0].forward_vel
                    ),
                    24628 if height == 24331 => assert!(
                        matches!(binding.kind, BoundKind::SpeedBuild)
                            && last.action == 0x81089b
                            && last.forward_vel <= -220.
                    ),
                    24628 => assert!(saw(0x81089b) && saw(0x100342) && saw(0x100343)),
                    25121 => assert!(saw(0x10008a6) && last.floor_y == 25187.),
                    30350 => assert!(
                        states
                            .iter()
                            .all(|s| s.floor_obj == Some(61) && s.held_slot == Some(203))
                            && saw(0x442)
                    ),
                    36748 => assert!(
                        saw(0x800380)
                            && saw(0x383)
                            && last.held_slot == Some(40)
                            && !last
                                .objects()
                                .iter()
                                .any(|o| o.slot == 40 && o.bhv_name() == "bhvBreakableBoxSmall")
                    ),
                    42027 => assert!(held("bhvMistParticleSpawner") && last.held_slot == Some(188)),
                    42591 => assert!(
                        !states[0]
                            .objects()
                            .iter()
                            .any(|o| o.bhv_name() == "bhvBreakableBoxSmall")
                            && held("bhvGoomba")
                            && last.held_slot == Some(188)
                            && last
                                .objects()
                                .iter()
                                .any(|o| o.bhv_name() == "bhvBreakableBoxSmall")
                    ),
                    52332 => assert!(held("bhvWhitePuff2") && last.held_slot == Some(222)),
                    54170 => assert!(
                        saw(0x10008a6)
                            && saw(0x10208b4)
                            && saw(0x1904)
                            && last.stars == 1
                            && states[0].stars == 0
                    ),
                    54289 => assert_eq!(last.floor_obj, Some(33)),
                    54495 => {
                        assert!(saw(0x8008a9) && last.floor_obj == Some(34));
                        assert!(
                            last.objects().iter().any(|o| o.bhv_name() == "bhvGrandStar"
                                && o.pos == [1840., 28713., -6752.])
                        );
                        for frame in end + 1..=54534 {
                            probe.step_game(mask.apply(GamePad::default()))?;
                            let s = read_state(&probe, frame, false);
                            assert_eq!(s.action, 0, "Grand Star contact at {frame}");
                            assert_eq!(s.zone(), if frame < 54534 { (9, 1) } else { (25, 1) });
                        }
                    }
                    _ => unreachable!(),
                }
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
    check_climb(&[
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
    check_climb(&[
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
    check_climb(&[
        (11216, Arc, 11267, 13448),
        (11435, Arc, 11483, 13656),
        (11526, Contact(93, Board), 11534, 13862),
        (11680, Pitch(93), 11700, 13879),
        (11868, Contact(93, Exit), 11879, 14720),
        (11918, Contact(92, Drop), 11967, 14720),
        (13079, Arc, 13172, 15387),
    ])
}

#[test]
fn knockback_recovery_and_rabbit_ledge() -> anyhow::Result<()> {
    check_climb(&[
        (3758, Recover, 3805, 5213),
        (4267, Recover, 4316, 5442),
        (8449, Recover, 8546, 8612),
        (12908, Arc, 12958, 14937),
    ])
}

#[test]
fn summit() -> anyhow::Result<()> {
    check_climb(&[
        (13318, Summit(7104, 15572), 13320, 15572),
        (13320, Summit(7104, 15760), 13367, 15752),
        (13370, Summit(7104, 15852), 13379, 15852),
        (13410, Summit(7104, 15836), 13415, 15836),
        (13539, Summit(7559, 16113), 13582, 16113),
        (13945, Summit(6765, 16028), 13956, 16020),
        (14504, Summit(6908, 16063), 14509, 16063),
        (15130, Summit(6800, 17753), 15150, 17705),
        (15984, Contact(80, Throw), 16017, 19045),
        (16840, Contact(80, Pound), 16847, 19303),
        (17796, Summit(-2410, 21265), 17800, 21235),
        (17932, Summit(-2316, 21804), 17936, 21785),
        (19680, Summit(-2300, 21725), 19692, 21726),
        (20240, Summit(-4180, 22100), 20251, 22113),
        (22694, Summit(-3846, 23453), 22783, 23445),
        (23416, Summit(-713, 23853), 23505, 23845),
        (23490, Summit(-713, 24353), 23572, 24349),
        (23850, Summit(1770, 23853), 23871, 23853),
        (23857, Summit(2064, 23929), 23884, 23926),
        (24628, Summit(2960, 24335), 24637, 24331),
        (24628, Summit(5499, 24743), 24771, 24735),
        (25121, Summit(7340, 25187), 25125, 25187),
        (30350, Summit(6520, 25640), 30420, 25625),
        (30993, Summit(6801, 26541), 31152, 26533),
        (31141, Contact(203, Throw), 31276, 26541),
        (32745, Pitch(53), 32773, 26195),
        (33136, Contact(44, Drop), 33165, 27129),
        (35834, Contact(40, Drop), 35850, 27613),
        (36748, Summit(-992, 27613), 36772, 27613),
        (42027, Summit(-1202, 27613), 42029, 27609),
        (42591, Summit(-200, 27613), 42608, 27613),
        (52332, Summit(-1030, 27818), 52334, 27814),
        (54170, Summit(650, 28345), 54188, 28345),
        (54289, Summit(1600, 28345), 54330, 28345),
        (54495, Summit(1840, 28553), 54511, 28553),
    ])
}

#[test]
fn checkpoint_bounds() -> anyhow::Result<()> {
    let source = include_str!("../atlases/abc_trials_0xa.json");
    let tree = Tree::load(source)?;
    let doc: serde_json::Value = serde_json::from_str(source)?;
    let stage = &doc["atlas"]["children"][1];
    let steps = stage["params"]["progress"]["steps"].as_array().unwrap();
    assert_eq!(steps.len(), 64);
    let active = |name: &str, pos| {
        let s = obrrt_core::St {
            level: 9,
            area: 1,
            pos,
            ..Default::default()
        };
        tree.key(&s)
            .iter()
            .any(|&(id, _, _)| tree.insts[id as usize].name.as_deref() == Some(name))
    };
    for lens in stage["children"].as_array().unwrap() {
        for field in ["grid_log2", "boss_grid_log2", "yaw_sectors", "sectors"] {
            assert_eq!(
                lens["params"][field].as_u64().unwrap_or(0),
                0,
                "{}",
                lens["name"]
            );
        }
    }
    for step in steps {
        let name = format!("Ascent{:02}", step["bonus"].as_u64().unwrap());
        let lens = stage["children"]
            .as_array()
            .unwrap()
            .iter()
            .find(|l| l["name"] == name)
            .unwrap();
        let p = &lens["params"];
        let mut lo: [f32; 3] = serde_json::from_value(p["min"].clone())?;
        let hi: [f32; 3] = serde_json::from_value(p["max"].clone())?;
        assert!(lo[1] >= step["min_y"].as_f64().unwrap() as f32);
        assert!(lo[0] >= step["min_x"].as_f64().unwrap_or(f64::NEG_INFINITY) as f32);
        assert!(hi[1] - lo[1] <= 2.);
        assert!(active(&name, lo), "{name}");
        lo[1] -= 0.25;
        assert!(!active(&name, lo), "{name}");
    }
    assert!(!active("Ascent05", [-7674.3, 896., 1513.4]));
    assert!(active("Ascent05", [-7800.02, 1186., 737.75]));
    Ok(())
}

/// Check the complete tuple of fields emitted by each lens on the reference.
#[test]
fn reference_lens_variants() -> anyhow::Result<()> {
    let (Ok(rom), Ok(movie)) = (
        std::env::var("ABC_TRIALS_ROM"),
        std::env::var("ABC_TRIALS_REFERENCE"),
    ) else {
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let mut game = obrrt_core::version::generator(&rom)?.create_game()?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mut seen = vec![std::collections::HashSet::new(); tree.insts.len()];
    for (i, pad) in venturi::util::load_m64(&movie)?.into_iter().enumerate() {
        assert_eq!(pad.button & A_BUTTON, 0);
        game.step_game(pad)?;
        let key = tree.key(&read_state(&game, i as u32 + 1, true));
        for fields in key.chunk_by(|a, b| a.0 == b.0) {
            let id = fields[0].0 as usize;
            if !matches!(tree.insts[id].kind.as_str(), "Stage" | "Root") {
                seen[id].insert(fields.to_vec());
            }
        }
    }
    for (lens, values) in tree.insts.iter().zip(&seen) {
        if matches!(
            lens.name.as_deref(),
            Some("BombPush18A" | "GoombaBulldoze18B" | "ChuckyaLure19" | "ChuckyaClip20")
        ) {
            eprintln!("{:?} emitted {} variants", lens.name, values.len());
            assert!(values.len() <= 12);
        }
        assert!(
            values.len() <= 16,
            "{:?} emitted {} values",
            lens.name,
            values.len()
        );
    }
    Ok(())
}

/// Regression test for the `v6_paused` Frame-0 `0 met` stall and `v7_paused`
/// `Ascent04 -> Ascent05+` bridge: runs the actual `Search` + `seed_boot()` +
/// `ga::expand` directive runner on `abc_trials_0xa.json` from power-on with
/// `--forbid-buttons A` and `--only-kinds Inverse::*,Pause::*`, asserting zero
/// forbidden A-presses, `ga.met > 0` on iter 0, and autonomous Frame-0 climbing
/// all the way through `Ascent01 -> ... -> Ascent04 -> RunwayEdge -> StepRunway
/// -> StepEdge -> Ascent05 (Y>=1186) -> UpperApproach -> Ascent06 (Y>=2555) ->
/// Ascent07 (Y>=2809) -> ... -> Ascent19 (Y=6876)` with a fresh Frame-0 replay.
#[test]
fn atlas_search_frame0_climbs_through_ascent19() -> anyhow::Result<()> {
    let Ok(rom) = std::env::var("ABC_TRIALS_ROM") else {
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let generator = obrrt_core::version::generator(&rom)?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;

    obrrt_objectives::setup::configure(&obrrt_objectives::setup::ObjCfg::default())
        .map_err(anyhow::Error::msg)?;
    venturi::ga::set_only_kinds(Some(vec!["Inverse::*".into(), "Pause::*".into()]));
    let mut cfg = venturi::config::Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
    cfg.buttons = mask;
    cfg.trial_from = 0;
    cfg.trial_goal = Some(venturi::config::TrialGoal::parse("zone:25.1")?);
    cfg.speed
        .apply_regime_defaults(venturi::speed::AdaptiveRegime::Explore);
    // Keep the exact GA directive runner + Thompson archive selection while
    // using a lightweight GA budget so debug `cargo test` climbs cleanly in seconds.
    cfg.ga.by_frames = false;
    cfg.ga.share = 1.0;
    cfg.frontier_bias = 1.0;
    cfg.ga.params.scale = 0.1;
    obrrt_core::flags::set("OBRRT_GA_POP", "1");
    obrrt_core::flags::set("OBRRT_GA_HORIZON", "8");

    let mut search = venturi::search::Search::new(&generator, tree, cfg, 1)?;
    let n_seeded = search.seed_boot()?;
    assert!(n_seeded >= 1, "seed_boot must seed initial gameplay cell");
    for (cid, c) in search.archive.cells.iter().enumerate() {
        let pads = search.archive.path(c.node as usize);
        assert!(
            pads.iter().all(|p| (p.button & A_BUTTON) == 0),
            "seeded cell {cid} violated --forbid-buttons A"
        );
    }

    let mut hit_asc19 = false;
    for it in 0..75 {
        search.iterate()?;
        let best_map = search.best();
        let has = |name: &str| best_map.iter().any(|(k, v)| *k == name && v.is_some());
        if it == 0 {
            assert!(
                search.ga.met > 0,
                "iter=0 GA must score met > 0 from seed_boot (got 0, ops={})",
                search.operators_line()
            );
            assert!(has("Ascent01"), "iter=0 must include Ascent01");
            assert!(has("Traverse02"), "iter=0 must reach Traverse02");
        }
        if it % 10 == 0 || has("Ascent19") {
            let max_y = search
                .archive
                .cells
                .iter()
                .map(|c| c.pos[1])
                .max()
                .unwrap_or(0);
            eprintln!(
                "atlas_search_frame0 iter={it} cells={} max_y={max_y} met={} ops={} dirs={:?}",
                search.archive.cells.len(),
                search.ga.met,
                search.operators_line(),
                search.directives_line(6),
            );
        }
        if has("Ascent19") {
            hit_asc19 = true;
            break;
        }
    }
    assert!(
        hit_asc19,
        "expected Search to climb autonomously from Frame 0 through Ascent04..Ascent19"
    );
    let best_map = search.best();
    for milestone in [
        "Ascent01",
        "Ascent02",
        "Ascent03",
        "Stair1",
        "Stair2",
        "Stair3",
        "Ascent04",
        "RunwayEdge",
        "StepRunway",
        "StepEdge",
        "Ascent05",
        "UpperApproach",
        "KickTurn",
        "SkeeterLanding",
        "Ascent06",
        "Ascent07",
        "Ascent08",
        "Ascent09",
        "Ascent10",
        "Ascent11",
        "Ascent12",
        "Ascent13",
        "Ascent14",
        "Ascent15",
        "TripletSetup",
        "SnufitRunway",
        "Ascent16",
        "Ascent17",
        "Ascent18",
        "Ascent19",
    ] {
        assert!(
            best_map.iter().any(|(k, v)| *k == milestone && v.is_some()),
            "missing milestone {milestone} in best={best_map:?}"
        );
    }
    let asc19_cell = search
        .archive
        .cells
        .iter()
        .filter(|c| {
            c.key.iter().any(|&(id, _, _)| {
                search.tree.insts[id as usize].name.as_deref() == Some("Ascent19")
            })
        })
        .min_by_key(|c| c.frames)
        .expect("Ascent19 cell");
    let asc19_pads = search.archive.path(asc19_cell.node as usize);
    assert!(
        asc19_pads.iter().all(|p| (p.button & A_BUTTON) == 0),
        "Ascent19 path violated --forbid-buttons A!"
    );
    // Fresh Frame-0 replay verification (zero RAM edits, zero A-presses).
    let mut verify = generator.create_game()?;
    use obrrt_core::buttons::{B_BUTTON, START_BUTTON};
    const ROLLOUT: u32 = 0x0100_08a6;
    let mut recovered = false;
    let mut frozen = 0;
    let mut frozen_pos = None;
    let mut bounced = false;
    let mut falling_roll = false;
    let mut landed18 = false;
    let mut grabbed = false;
    let mut thrown = false;
    for (i, &pad) in asc19_pads.iter().enumerate() {
        let s = read_state(&verify, i as u32, bounced);
        landed18 |= s.pos[1] == 6588. && s.floor_y == 6588.;
        grabbed |= landed18 && s.action == 0x0002_0370;
        thrown |= grabbed && s.action == 0x0102_08bd;
        if bounced && s.action == ROLLOUT && s.pos[1] > 6079. {
            falling_roll |= s
                .objects()
                .iter()
                .any(|o| o.slot == 121 && o.bhv_name() == "bhvGoomba" && o.pos[1] < o.home[1]);
        }
        if i >= 5
            && s.action == ROLLOUT
            && s.pos[1] > 5000.0
            && asc19_pads[i - 5].button & (START_BUTTON | B_BUTTON) == START_BUTTON | B_BUTTON
            && asc19_pads[i - 1].button & B_BUTTON != 0
        {
            recovered = true;
        }
        if s.action == ROLLOUT && s.pos[1] > 5706.0 && s.pos[2] > 4400.0 {
            if s.play_mode == 2 {
                assert_eq!(*frozen_pos.get_or_insert(s.pos), s.pos);
                frozen += 1;
            } else if !bounced && frozen > 0 && s.vel[1] > 10.0 {
                // The pre-step timer drives a 4000-unit cosine. Allow
                // rounding to the closest tick at the top of the cycle.
                let phase = s.global_timer.wrapping_sub(2).wrapping_mul(4000) as u16;
                assert!((phase as i16).unsigned_abs() <= 2000);
                bounced = true;
            }
        }
        assert_eq!(pad.button & A_BUTTON, 0);
        verify.step_game(pad)?;
    }
    assert!(thrown, "missing Ascent18 landing and Chuckya throw");
    assert!(falling_roll, "missing Goomba drop during rollout");
    assert!(recovered, "missing Pause::DiveRecover at the Whomp lip");
    assert!(
        frozen > 3 && bounced,
        "missing Pause::GtPhase and Snufit rebound"
    );
    let end = read_state(&verify, asc19_pads.len() as u32, false);
    assert_eq!(end.zone(), (9, 1), "Ascent19 replay must stay in Trials");
    assert!(
        end.pos[1] == 6876.0
            && end.floor_y == end.pos[1]
            && !end.action_has(obrrt_core::layout::ACT_FLAG_AIR),
        "Ascent19 Frame-0 replay landed at {:.2?} (floor_y={:.2})",
        end.pos,
        end.floor_y
    );
    Ok(())
}
