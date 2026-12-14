//! Optional retail-ROM checks. Run each version in its own process because
//! the behavior address table is global.
use obrrt_core::{ButtonConstraints, buttons::A_BUTTON, read_state, target::TargetVolume};
use venturi::objective::Tree;
#[test]
fn restored_atlas_bindings() -> anyhow::Result<()> {
    let Ok(root) = std::env::var("VENTURI_INVERSE_ASSETS") else {
        return Ok(());
    };
    let jp = std::env::var("VENTURI_INVERSE_ROM").as_deref() == Ok("jp");
    let (atlas, rom, movie, lo, hi) = if jp {
        (
            include_str!("../atlases/bitfs_0xa_jp.json"),
            "baserom.jp.z64",
            "sm64-AI-binds/venturi/runs/bitfs_0xa/v6_bully_recovery_f3857_jp.m64",
            3300,
            3857,
        )
    } else {
        (
            include_str!("../atlases/star120_us.json"),
            "sm64-binds/baserom.us.z64",
            "sm64-binds/tas/tasvideos-7310M-120star.m64",
            121950,
            122375,
        )
    };
    let generator = obrrt_core::version::generator(&format!("{root}/{rom}"))?;
    let mut game = generator.create_game()?;
    let tree = Tree::load(atlas)?;
    let pads = venturi::util::load_m64(&format!("{root}/{movie}"))?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let mut launch = None::<(
        Box<dyn obrrt_core::Objective>,
        obrrt_core::St,
        obrrt_core::Mem,
    )>;
    let mut seen = std::collections::BTreeSet::new();
    for (i, &pad) in pads[..hi].iter().enumerate() {
        game.step_game(pad)?;
        if i < lo {
            continue;
        }
        let s = read_state(&game, i as u32 + 1, true);
        if let Some((obj, start, mem)) = &mut launch {
            match obj.eta(&s, start, mem) {
                obrrt_core::Eta::Done => {
                    // The controller now requires the speed-preserving
                    // landing one frame after the reflection.
                    assert_eq!(s.frame, 122217);
                    assert_eq!(s.action, obrrt_core::layout::ACT_IDLE);
                    assert!(s.forward_vel > 400.);
                    seen.insert("reflection");
                    launch = None;
                }
                obrrt_core::Eta::Lost => panic!("lost live launch at {}", s.frame),
                _ => (),
            }
        }
        if !s.controllable() {
            continue;
        }
        let key = tree.key(&s);
        for b in tree.active_bindings(&s, tree.group(&s) as usize, None, &key) {
            let label = match &b.target {
                TargetVolume::PyramidTilt { squish: None, .. } => "tilt",
                TargetVolume::PyramidTilt { .. } => "squish",
                TargetVolume::TtcFastDraw { .. } => "draw",
                TargetVolume::PedroLaunch { .. } => "launch",
                TargetVolume::Platform { beh_hint } if beh_hint == "bhvPlatformOnTrack" => "track",
                _ => continue,
            };
            if seen.contains(label) {
                continue;
            }
            let Some(obj) = game.with_memory(|m| obrrt_objectives::inverse::bind(&s, m, b, None))
            else {
                continue;
            };
            let plans = obj.gen0_seeds_with_buttons(&s, mask);
            assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
            if label == "launch" {
                assert!(plans.is_empty());
                assert!(obj.gen0_policies_with_buttons(&s, mask).is_empty());
                let mut probe = generator.create_game()?;
                let launches = obrrt_search::ga::materialize_gen0_policies(
                    obj.as_ref(), &s, &game, &mut probe,
                )?;
                assert!(launches.iter().any(|pads| pads.iter().any(|p| p.button & A_BUTTON != 0)));
                launch = Some((obj, s.clone(), Default::default()));
            } else if label == "draw" {
                let bob = s.objects().iter().find(|o| o.slot == 11).unwrap();
                assert!(bob.timer < 64);
                assert!(
                    obj.gen0_policies_with_buttons(&s, mask)
                        .iter()
                        .all(|(n, _)| *n == (64 - bob.timer) as usize)
                );
            } else if plans.is_empty() {
                continue;
            }
            eprintln!("{label} bound at frame {}", i + 1);
            seen.insert(label);
        }
    }
    assert_eq!(
        seen,
        if jp {
            ["tilt", "squish", "track"].into_iter().collect()
        } else {
            ["draw", "launch", "reflection"].into_iter().collect()
        }
    );
    Ok(())
}
