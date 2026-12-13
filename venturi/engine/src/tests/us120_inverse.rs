//! Run alone because the simulator's behavior address table is ROM-specific.
use super::{SeedableRng, SmallRng, Tree};
use obrrt_core::read_state;
use std::collections::BTreeSet;

#[test]
#[ignore = "requires US120_ROM and US120_MOVIE (v135), run in isolation"]
fn us120_inverse() -> anyhow::Result<()> {
    let generator = obrrt_core::version::generator(&std::env::var("US120_ROM")?)?;
    let mut game = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let tree = Tree::load(include_str!("../../atlases/star120_us.json"))?;
    let pads = crate::util::load_m64(&std::env::var("US120_MOVIE")?)?;
    let mut rng = SmallRng::seed_from_u64(302);
    let mut values = vec![BTreeSet::new(); tree.insts.len()];
    let mut checks = 0;

    for (i, pad) in pads.into_iter().enumerate() {
        game.step_game(pad)?;
        let f = i as u32 + 1;
        let s = read_state(&game, f, true);
        if !s.controllable() {
            continue;
        }
        let key = tree.key(&s);
        // Count whole lens tuples, including absent fields, as in archive telemetry.
        for entries in key.chunk_by(|a, b| a.0 == b.0) {
            let id = entries[0].0 as usize;
            let lens = &tree.insts[id];
            if !matches!(lens.kind.as_str(), "Stage" | "Busy" | "Root") {
                values[id].insert(entries.to_vec());
                assert!(values[id].len() <= 16, "{:?} at {f}", lens.name);
            }
        }
        // Test the same draw window and a partially charged ladder on every visit.
        let (stage, bit, kinds): (_, u8, &[&str]) = match f {
            22063 => ("BoB", 0, &["PusherClip"]),
            22602 => ("BoB", 0, &["Wallclip"]),
            22801 => ("BoB", 0, &["EnemyLure"]),
            68621 => ("SSL", 0, &["SpeedBuild"]),
            70881 => ("SSL_Pyramid", 0, &["DynGeo"]),
            101801 => ("SL", 0, &["SpeedBuild", "GoTo"]),
            101871 => ("SL", 0, &["EnemyLure"]),
            106381 => ("WDW", 0, &["EnemyLure"]),
            106861 => ("WDW", 0, &["Arc", "DynGeo"]),
            113081 => ("RR", 0, &["DynGeo", "SpeedBuild"]),
            116741 => ("RR", 0, &["GoTo", "Arc"]),
            122118 => ("TTC", 4, &["RngSteer"]),
            122195 | 122203 => ("TTC", 4, &["DynGeo", "SpeedBuild"]),
            122831 => ("TTC", 1, &["RngSteer"]),
            122905 | 122915 => ("TTC", 1, &["DynGeo", "SpeedBuild"]),
            123420 => ("TTC", 2, &["RngSteer"]),
            123494 | 123503 => ("TTC", 2, &["DynGeo", "SpeedBuild"]),
            124022 => ("TTC", 5, &["RngSteer"]),
            124097 | 124105 => ("TTC", 5, &["DynGeo", "SpeedBuild"]),
            124178 => ("TTC", 5, &["Wallkick", "GoTo"]),
            124179 => ("TTC", 5, &["Arc"]),
            126611 => ("BitS", 0, &["DynGeo"]),
            _ => continue,
        };
        let group = tree.group(&s);
        assert_eq!(
            tree.insts[group as usize].name.as_ref().unwrap(),
            &format!("Course_{stage}")
        );
        let goal = if bit > 0 {
            Some(crate::config::TrialGoal::parse(&format!(
                "stars:{}+TTC:{bit}",
                s.stars + 1
            ))?)
        } else {
            None
        };
        let bound =
            crate::bindings::objectives_from_meta(&game, &s, &tree, group, 0, &key, None, None);
        let eligible = crate::ga::eligible_with_bindings(
            &s,
            &mut rng,
            None,
            None,
            Some(&tree),
            goal,
            true,
            false,
            false,
            bound,
        );
        if bit > 0 {
            assert!(!eligible.iter().any(|(o, _)| o.kind() == "Star::Collect"));
        }
        for family in kinds {
            let kind = format!("Inverse::{family}");
            let (obj, weight) = eligible
                .iter()
                .find(|(o, _)| o.kind() == kind)
                .unwrap_or_else(|| panic!("{kind} ineligible at {f}"));
            assert!(*weight > 0. && weight.is_finite());
            if bit > 0 && *family == "DynGeo" {
                assert!(obj.key().contains(":11:Launch"));
            }
            let mut plans = obj.gen0_seeds(&s);
            plans.extend(obrrt_search::ga::materialize_gen0_policies(
                obj.as_ref(),
                &s,
                &game,
                &mut probe,
            )?);
            let plan = plans
                .iter()
                .find(|p| !p.is_empty())
                .unwrap_or_else(|| panic!("empty {kind} at {f}"));
            probe.sync_from(&game)?;
            for &input in plan {
                probe.step_game(input)?;
            }
            // At the final charged rung require an actual reflected launch
            // from generated pads, without feeding any more movie inputs:
            // the squish onto the bob that keeps the reflected speed.
            if *family == "DynGeo" && matches!(f, 122203 | 122915 | 123503 | 124105) {
                let end = read_state(&probe, f + plan.len() as u32, true);
                assert_eq!(end.action, 0x0C40_0201, "no reflection at {f}");
                assert!(end.forward_vel > 400.);
                assert!(matches!(
                    obj.eta(&end, &s, &mut Default::default()),
                    obrrt_core::Eta::Done
                ));
            }
            eprintln!(
                "{f} {stage} S{bit} {kind} weight={weight} inputs={}",
                plan.len()
            );
            checks += 1;
        }
    }
    assert_eq!(checks, 39, "missing replay samples");
    Ok(())
}
