use crate::{config::TrialGoal, objective::Tree, search::DeathGuard, testutil::st};
use obrrt_core::{St, WARP_OP_DEATH, WARP_OP_DEATH_FALL};

const US: &str = include_str!("../../atlases/star120_us.json");

fn scored(tree: &Tree, s: &St, goal: TrialGoal) -> bool {
    let busy = tree.busy(s);
    let live = goal.met_state(s, busy);
    let archived = goal.met_cell(
        &tree.key(s),
        busy,
        [0; 3],
        &s.collected(),
        s.coins as i16,
        s.rng_seed,
        (s.global_timer & 63) as u8,
    );
    assert_eq!(live, archived, "frame {}", s.frame);
    live
}

#[test]
fn live_death_warp_survives_pickup_and_checkpoint() {
    let tree = Tree::load(US).unwrap();
    let mut s = st([0.; 3], 0., 8, 1, 2);
    s.stars = 59;
    s.course = 8;
    let start = DeathGuard::new(&s);
    s.delayed_warp_op = WARP_OP_DEATH;
    s.action = 0x0100_088c; // Freefall during the live NULL-floor window.
    s.health = 0x100;
    assert!(!tree.busy(&s));
    assert!(!start.failed(&s));
    s.health = 0xff;
    assert!(start.failed(&s));
    s.health = 0x880;
    let armed = DeathGuard::new(&s);
    s.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
    s.stars += 1;
    s.course_stars[7] = 1;
    let grabbed = DeathGuard::new(&s);
    s.delayed_warp_op = 0;
    s.level = 6;
    s.area = 3;
    s.course = 0;
    s.action = 0x1928;
    s.lives -= 1;
    assert!(!armed.failed(&s));
    assert!(!grabbed.failed(&s));
    s.stars -= 1;
    assert!(armed.failed(&s), "unrewarded death");
    s.lives = 0;
    assert!(grabbed.failed(&s));
}

#[test]
fn castle_goal_waits_for_control_through_both_death_landings() {
    let tree = Tree::load(US).unwrap();
    let mut s = st([0.; 3], 0., 6, 3, 2);
    s.stars = 60;
    s.course_stars[7] = 1;
    for spec in ["zone:6.3", "stars:60@6.3", "stars:60@6.3+SSL:1"] {
        let goal = TrialGoal::parse(spec).unwrap();
        for (prev, action) in [
            (0, 0x1926),
            (0x1926, 0x1327),
            (0, 0x1307),
            (0, 0x1928),
            (0, 0x192a),
            (0, 0x192c),
            (0x1928, 0x20467),
            (0x192c, 0x20460),
        ] {
            s.prev_action = prev;
            s.action = action;
            assert!(!scored(&tree, &s, goal), "{spec} on {action:#x}");
            assert!(scored(&tree, &s, TrialGoal::parse("entry:6.3").unwrap()));
        }
        s.action = 0x0c40_0201;
        assert!(scored(&tree, &s, goal));
    }
}

#[test]
#[ignore = "requires the US ROM and VENTURI_DSG_FIXTURES containing v135 and both SSL reference movies"]
fn replay_us_death_exit_first_control() -> anyhow::Result<()> {
    let dir = std::path::PathBuf::from(std::env::var("VENTURI_DSG_FIXTURES")?);
    let generator = obrrt_core::version::generator_from_bytes(crate::run::rom()?)?;
    let tree = Tree::load(US)?;
    let zone = TrialGoal::parse("zone:6.3").unwrap();
    let baseline = "us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64";
    for (file, stars, pickup, op, arrival, control) in [
        (baseline, 48, 59201, WARP_OP_DEATH_FALL, 59204, 59323),
        (baseline, 60, 68928, 0, 69043, 69199),
        (baseline, 65, 74016, 0, 74129, 74285),
        (
            "phase1_snark_ssl1_62star_m19f.m64",
            60,
            69048,
            WARP_OP_DEATH,
            69071,
            69180,
        ),
        (
            "phase1_snark_ssl2_67star_m28f.m64",
            65,
            74098,
            WARP_OP_DEATH,
            74148,
            74257,
        ),
    ] {
        let pads = crate::util::load_m64(dir.join(file).to_str().unwrap())?;
        let mut game = generator.create_game()?;
        let goal = TrialGoal::parse(&format!("stars:{stars}@6.3")).unwrap();
        let mut checkpoint = None;
        for (i, &pad) in pads[..control].iter().enumerate() {
            game.step_game(pad)?;
            let frame = i + 1;
            if frame < pickup - 27 {
                continue;
            }
            let s = obrrt_core::read_state(&game, frame as u32, false);
            if frame == 69021 && op == WARP_OP_DEATH {
                assert_eq!((s.delayed_warp_op, s.health), (op, 0x880));
                assert!(!tree.busy(&s));
            }
            if frame == pickup {
                assert_eq!((s.stars, s.delayed_warp_op), (stars, op));
                checkpoint = Some((game.save_state(), s.clone()));
            }
            assert_eq!(s.zone() == (6, 3), frame >= arrival);
            for target in [zone, goal] {
                assert_eq!(
                    scored(&tree, &s, target),
                    frame == control,
                    "{file} f{frame}"
                );
            }
            if frame == control {
                assert_eq!(s.action, 0x0c40_0201);
                // v135 is in the other camera mode during the HMC visit.
                assert_eq!(s.cam_selection, if stars == 48 { 0 } else { 4 });
            }
        }
        // Resume from the actual post-grab archive boundary, where the
        // rollout sees no increase in star count before the life is lost.
        let (save, source) = checkpoint.unwrap();
        game.load_state(&save)?;
        let start_zone = crate::search::zone(&source);
        let mut archive = crate::archive::Archive::new(&save, &save, tree.key(&source), start_zone);
        archive.trial_goal = Some(goal);
        let cfg = crate::config::Config::unified(obrrt_core::noise::Variant::named("pink").unwrap());
        let r = crate::search::play_on_loaded(
            &mut game,
            &archive,
            &tree,
            &cfg,
            0,
            0,
            pickup as u32,
            0.,
            true,
            start_zone,
            pads[pickup..control + 1].to_vec(),
            false,
            true,
            true,
            false,
        )?;
        let first = r.found.iter().find(|f| !f.busy && f.zone == 6 * 256 + 3);
        assert_eq!(first.map(|f| pickup + f.t + 1), Some(control), "{file}");
        assert_eq!(r.inputs.len(), control - pickup);
    }
    Ok(())
}

/// Both SSL visits enter in the same state, so one set of seed lines must grow
/// the Bob-omb from either and carry it up the pyramid, hands free before the
/// fuse makes a hold action drop it (about 121 frames into the carry).
#[test]
#[ignore = "requires the US ROM and VENTURI_DSG_FIXTURES containing v135"]
fn v135_ssl_entries_grow_the_bobomb_and_climb_with_it() -> anyhow::Result<()> {
    use obrrt_core::{Generator, buttons::B_BUTTON};
    let dir = std::path::PathBuf::from(std::env::var("VENTURI_DSG_FIXTURES")?);
    let generator = obrrt_core::version::generator_from_bytes(crate::run::rom()?)?;
    let file = dir.join("us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64");
    let pads = crate::util::load_m64(file.to_str().unwrap())?;
    let offered = |s: &St, kind: &str, end: &str| {
        let mut rng = <rand::rngs::SmallRng as rand::SeedableRng>::seed_from_u64(1);
        obrrt_objectives::Registry
            .generate(s, &mut rng)
            .into_iter()
            .find(|o| o.kind() == kind && o.key().contains("(8, 1) (8, 1)") && o.key().ends_with(end) && o.base_criteria(s))
            .unwrap_or_else(|| panic!("no {kind} {end}"))
    };
    // Through the search's own GA attempt, which is how a trial meets them.
    let params = crate::config::Config::unified(obrrt_core::noise::Variant::named("pink").unwrap()).ga.params;
    let mut ga = obrrt_search::ga::Worker::new(&generator)?;
    let mut rng = <rand::rngs::SmallRng as rand::SeedableRng>::seed_from_u64(1);
    let mut game = generator.create_game()?;
    let mut at = 0;
    for start in [68577, 73887] {
        for &pad in &pads[at..start] {
            game.step_game(pad)?;
        }
        at = start;
        let entry = game.save_state();
        let s = obrrt_core::read_state(&game, start as u32, true);
        let bait = offered(&s, "Tech::GrowHeldBobomb", "Bait");
        let grown = ga.attempt(&[bait.as_ref()], &s, &entry, &mut rng, params)?.segments.swap_remove(0);
        assert!(grown.success && grown.inputs.len() <= 54, "f{start}: {}", grown.inputs.len());
        let (s, save) = grown.end.unwrap();
        assert_eq!(s.held_radius, 117.);
        let carry = offered(&s, "Tech::HeldCarryStar", "true)");
        let (mut thrown, mut top, mut n) = (None, f32::MIN, 0);
        let (mut from, mut from_save) = (s, save);
        for segment in ga.attempt(&[carry.as_ref()], &from, &from_save, &mut rng, params)?.segments {
            game.load_state(&from_save)?;
            for pad in segment.inputs {
                game.step_game(pad)?;
                n += 1;
                let t = obrrt_core::read_state(&game, 0, false);
                assert!(t.holding && t.held_radius == 117., "f{start} c+{n}");
                if pad.button & B_BUTTON != 0 {
                    thrown = thrown.or(Some(n));
                }
                if n > 125 {
                    top = top.max(t.pos[1]);
                }
            }
            if let Some(end) = segment.end {
                (from, from_save) = end;
            }
        }
        println!("f{start}: held +{}, thrown c+{thrown:?}, y {top} by c+{n} at {:?}", from.frame as usize - start - n, from.pos);
        assert!(thrown.is_some_and(|f| f <= 121) && top >= 964., "{thrown:?} {top}");
        game.load_state(&entry)?;
    }
    Ok(())
}
