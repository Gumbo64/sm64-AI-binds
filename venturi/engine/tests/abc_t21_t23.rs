//! Live ABC fixtures. The three movies share a common prefix.
use obrrt_core::{ButtonConstraints, Eta, buttons::A_BUTTON, read_state, target::TargetVolume};
use std::collections::HashSet;
use venturi::objective::Tree;

#[test]
fn neon_prefixes_and_generated_ascent_inputs() -> anyhow::Result<()> {
    let Ok(rom) = std::env::var("ABC_TRIALS_ROM") else {
        return Ok(());
    };
    let wasm = std::path::PathBuf::from(std::env::var("VENTURI_WASM_OVERRIDE")?);
    let load = |n| {
        venturi::util::load_m64(
            &wasm
                .with_file_name(format!("neon_continuous_t{n}_0xa.m64"))
                .to_string_lossy(),
        )
    };
    let movie = load(23)?;
    assert_eq!(movie.len(), 11604);
    for (trial, n) in [(21, 11203), (22, 11415)] {
        let prefix = load(trial)?;
        assert_eq!(prefix.len(), n);
        assert!(
            prefix
                .iter()
                .zip(&movie)
                .all(|(a, b)| (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y))
        );
    }
    assert!(movie.iter().all(|p| p.button & A_BUTTON == 0));
    let generator = obrrt_core::version::generator(&rom)?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let mut game = generator.create_game()?;
    let lenses = [
        "ChuckyaWallBypass20C",
        "HeaveHoLeash21",
        "BookendChain22",
        "MontyMoleLadder23",
    ];
    let mut seen = lenses.map(|_| HashSet::new());
    let mut last = [None; 4];
    // Feed only the Ascent20 prefix. Compare every subsequent generated input
    // against Neon after the policy has chosen it, including the settle frames.
    let mut frame = 10252;
    for &p in &movie[..frame] {
        game.step_game(p)?;
    }
    let mut probe = generator.create_game()?;
    for (end, name, height, bounces) in [
        (10607, "bhvChuckya", 7322., 0),
        (11158, "bhvHeaveHo", 8612., 0),
        (11415, "bhvFlyingBookend", 9087., 2),
        (11604, "bhvMontyMole", 9577., 6),
    ] {
        let s = read_state(&game, frame as u32, true);
        let key = tree.key(&s);
        let b = tree
            .active_bindings(&s, tree.group(&s) as usize, None, &key)
            .find(|b| {
                matches!(&b.target,
                TargetVolume::Contact { behavior, slot: u16::MAX, .. }
                    if behavior == name)
            })
            .unwrap_or_else(|| panic!("no wildcard binding for {name} at f{frame}"));
        let obj = game
            .with_memory(|m| obrrt_objectives::inverse::bind(&s, m, b, None))
            .unwrap();
        let plans = obrrt_search::ga::materialize_gen0_policies_with_buttons(
            obj.as_ref(),
            &s,
            &game,
            &mut probe,
            mask,
        )?;
        assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
        assert_eq!(frame + plans[0].len(), end, "{name}");
        let mut mem = Default::default();
        let mut hits = 0;
        let mut prev = s.clone();
        for &pad in &plans[0] {
            let q = movie[frame];
            assert_eq!(
                (pad.button, pad.stick_x, pad.stick_y),
                (q.button, q.stick_x, q.stick_y),
                "{name} f{frame}"
            );
            game.step_game(pad)?;
            frame += 1;
            let cur = read_state(&game, frame as u32, true);
            assert_eq!(cur.health, 640);
            let eta = obj.eta(&cur, &s, &mut mem);
            assert_eq!(matches!(eta, Eta::Done), frame == end, "{name} f{frame}");
            if cur.action == 0x010008a6
                && cur.vel[1] >= 25.
                && prev.vel[1] < 0.
                && cur.pos[1] > s.pos[1] + 140.
            {
                hits += 1;
            }
            for fields in tree.key(&cur).chunk_by(|a, b| a.0 == b.0) {
                let id = fields[0].0 as usize;
                if let Some(j) = lenses
                    .iter()
                    .position(|&n| tree.insts[id].name.as_deref() == Some(n))
                {
                    if let Some(f) = last[j].replace(frame) {
                        assert!(
                            frame == f + 1
                                || frame - f - 1
                                    > venturi::lens_telemetry::FLICKER_MAX_OFF_CTRL_FRAMES as usize,
                            "{} gap {f} -> {frame}",
                            lenses[j]
                        );
                    }
                    if seen[j].is_empty() {
                        // Evaluate detached snapshots only. Inactive actors and
                        // out-of-deck positions must contribute no fields.
                        let silent = |st| tree.key(st).iter().all(|k| k.0 as usize != id);
                        let mut hidden = cur.clone();
                        for actor in std::sync::Arc::make_mut(hidden.objects.as_mut().unwrap()) {
                            actor.action = 0;
                        }
                        assert!(silent(&hidden));
                        let mut outside = cur.clone();
                        outside.pos[1] += 2000.;
                        assert!(silent(&outside));
                    }
                    seen[j].insert(fields.to_vec());
                }
            }
            prev = cur;
        }
        assert_eq!(hits, bounces, "{name}");
        assert_eq!((prev.pos[1], prev.floor_y), (height, height));
    }
    for (name, values) in lenses.into_iter().zip(seen) {
        eprintln!("{name} emitted {} tuples", values.len());
        assert!((1..=12).contains(&values.len()), "{name}");
    }
    Ok(())
}
