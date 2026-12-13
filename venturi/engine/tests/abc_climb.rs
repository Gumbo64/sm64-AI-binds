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
