//! Power-on US TTC fixtures. US_TTC_ASSETS may point to the main checkout.
use std::path::PathBuf;

use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Eta, GamePad, Mem, St, read_state};

const NOTES: &str = "venturi/runs/ds_swarm/shared_notes";
const IDLE: u32 = 0x0C40_0201;
const LONG_JUMP_LAND: u32 = 0x479;

fn asset(relative: &str) -> Option<PathBuf> {
    let roots = std::env::var("US_TTC_ASSETS").into_iter().chain([
        concat!(env!("CARGO_MANIFEST_DIR"), "/../..").to_owned(),
        "/workspaces/sm64-combined/sm64-AI-binds".to_owned(),
    ]);
    roots
        .map(|root| PathBuf::from(root).join(relative))
        .find(|path| path.is_file())
}

fn movie(dir: &str, name: &str) -> Option<Vec<GamePad>> {
    let path = asset(&format!("{dir}/{name}"))?;
    venturi::util::load_m64(path.to_str()?).ok()
}

fn launch() -> BoundDirective {
    BoundDirective {
        kind: BoundKind::DynGeo,
        target: TargetVolume::PedroLaunch { slot: 11 },
        weight: 1.,
        next_target: None,
        min_speed: None,
        target_yaw: None,
        actor_slot: None,
        required_action: None,
    }
}

/// (acceleration, delay) of the pendulum in slot 11.
fn bob(s: &St) -> (i32, i32) {
    let o = s.objects().iter().find(|o| o.slot == 11).unwrap();
    assert_eq!(o.bhv_name(), "bhvTTCPendulum");
    (o.value.abs() % 100, o.value.abs() / 100 % 100)
}

fn steer() -> BoundDirective {
    BoundDirective {
        kind: BoundKind::RngSteer,
        target: TargetVolume::TtcFastDraw { slot: 11 },
        ..launch()
    }
}

#[test]
fn power_on_return_draws() -> anyhow::Result<()> {
    use obrrt_objectives::inverse::{bind, dyngeo::pendulum_draw};
    use venturi::inverse_rng::{rng_step_back, rng_step_forward};
    let Some(rom) = asset("baserom.us.z64") else {
        eprintln!("Missing US ROM");
        return Ok(());
    };
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let tree = venturi::objective::Tree::load(include_str!("../atlases/star120_us.json"))?;
    for (name, a1, k, pin, pre, ds, delay, stars) in [
        ("s5_2c35_m1fnet_ds1", 123985, 0x2c35, 93, 2, 1, 26, 117),
        ("s1_a399_0fhub_ds4", 122792, 0xa399, 96, 3, 4, 25, 115),
    ] {
        let Some(seed) = movie(
            NOTES,
            &format!("us_v135_cf4_ttc_{name}_seed_{}.m64", a1 + 39),
        ) else {
            eprintln!("Missing {name}");
            continue;
        };
        let guide = movie(
            NOTES,
            &format!(
                "us_v135_cf4_ttc_{name}_il_GUIDE_ONLY_not_a_result_{}.m64",
                a1 + 100
            ),
        )
        .unwrap();
        assert_eq!(seed.len(), a1 + 39);
        assert_eq!(seed, guide[..seed.len()]);
        let mut game = generator.create_game()?;
        for (i, &pad) in seed.iter().enumerate() {
            game.step_game(pad)?;
            if i + 1 == a1 - 17 {
                let s = read_state(&game, (i + 1) as u32, false);
                assert_eq!((s.zone(), s.rng_seed, s.cam_selection & 4), ((14, 2), k, 4));
            }
        }
        let mut s = read_state(&game, seed.len() as u32, true);
        assert_eq!(
            (s.stars, s.zone(), s.ttc_speed, s.cam_selection & 4),
            (stars, (14, 1), 2, 4)
        );
        for (kind, weight) in [
            ("Inverse::RngSteer", 48.),
            ("Inverse::DynGeo", 56.),
            ("Inverse::Arc", 0.),
            ("Inverse::Wallkick", 0.),
        ] {
            assert_eq!(
                tree.directive_weight(&s, kind),
                Some(weight),
                "{name} {kind}"
            );
        }
        let mut corner = None;
        for (first, last) in [(39, 63), (63, 99)] {
            let obj = game
                .with_memory(|m| bind(&s, m, &steer(), None))
                .expect("draw binding");
            let overlay = obj.pad_overlay().unwrap();
            let mut mem = Mem::default();
            let start = s.clone();
            let mut feedback = generator.create_game()?;
            feedback.sync_from(&game)?;
            let mut states = vec![start.clone()];
            let mut played = vec![];
            assert!(matches!(obj.eta(&s, &start, &mut mem), Eta::Frames(_)));
            for rel in first + 1..=last {
                if rel == pin {
                    let dyngeo = game
                        .with_memory(|m| bind(&s, m, &launch(), None))
                        .expect("pre-landing launch binding");
                    let landing = game.with_memory(|m| bind(&s, m, &steer(), None)).unwrap();
                    let policies = landing.gen0_policies(&s);
                    let pad = policies[0].1.pad(std::slice::from_ref(&s), &[]);
                    assert_eq!(
                        pad,
                        dyngeo.gen0_policies(&s)[0]
                            .1
                            .pad(std::slice::from_ref(&s), &[])
                    );
                    let mut probe = generator.create_game()?;
                    probe.sync_from(&game)?;
                    probe.step_game(pad)?;
                    let p = read_state(&probe, (a1 + rel) as u32, true);
                    assert_eq!(p.pos.map(|v| v as i32), [504, -4407, -720]);
                    assert_eq!((p.action, p.cam_selection & 4), (LONG_JUMP_LAND, 4));
                    assert!((-16.0..0.0).contains(&p.forward_vel));
                    eprintln!(
                        "landing {name} {:?} {:x} {:?} {}",
                        pad, p.action, p.pos, p.forward_vel
                    );
                }
                let pad = overlay.pad(&states, &played, guide[a1 + rel - 1]);
                game.step_game(pad)?;
                played.push(pad);
                s = read_state(&game, (a1 + rel) as u32, true);
                states.push(s.clone());
                assert_eq!(s.cam_selection & 4, 4);
                if s.action == LONG_JUMP_LAND
                    && s.pos.map(|p| p as i32) == [504, -4407, -720]
                    && s.forward_vel < 0.
                {
                    corner.get_or_insert(rel);
                }
                let eta = obj.eta(&s, &start, &mut mem);
                if rel == 63 {
                    assert_eq!(bob(&s), (42, 0));
                    assert_eq!(eta, Eta::Done);
                } else if rel == 99 {
                    assert_eq!(bob(&s), (13, delay));
                    assert_eq!(eta, Eta::Lost, "wrong draw must fail");
                } else {
                    assert!(
                        matches!(eta, Eta::Frames(_)),
                        "{name} +{rel}: {eta:?} {:?}",
                        s.pos
                    );
                }
                if rel == 98 {
                    let raw = rng_step_forward(s.rng_seed, pre);
                    let d = pendulum_draw(raw);
                    assert_eq!((d.accel, d.delay), (13, delay as u8));
                    let hits: Vec<_> = (-8i32..=8)
                        .filter(|&shift| {
                            let r = if shift < 0 {
                                rng_step_back(raw, shift.unsigned_abs()).unwrap()
                            } else {
                                rng_step_forward(raw, shift as u32)
                            };
                            let d = pendulum_draw(r);
                            (d.accel, d.delay) == (13, 5)
                        })
                        .collect();
                    eprintln!(
                        "{name} +98 rng={:04x} pre={pre} offsets={hits:?}",
                        s.rng_seed
                    );
                    assert_eq!(hits, vec![ds]);
                }
            }
            if first == 63 {
                let mut states = vec![start.clone()];
                let mut pads = vec![];
                let mut mem = Mem::default();
                let mut changes = vec![];
                for rel in 64..=99 {
                    let pad = overlay.pad(&states, &pads, guide[a1 + rel - 1]);
                    if pad != played[rel - 64] {
                        changes.push(rel)
                    }
                    feedback.step_game(pad)?;
                    let end = read_state(&feedback, (a1 + rel) as u32, true);
                    assert_eq!(end.cam_selection & 4, 4);
                    let eta = obj.eta(&end, &start, &mut mem);
                    if rel == 96 {
                        assert_eq!(end.pos.map(|p| p as i32), [504, -4407, -720]);
                        assert!(matches!(eta, Eta::Frames(_)));
                    }
                    if rel == 99 {
                        assert_eq!(eta == Eta::Done, bob(&end) == (13, 5));
                    }
                    if rel == 98 {
                        assert!(
                            matches!(eta,Eta::Frames(n) if (n-1.-f64::from(ds)/9.).abs()<1e-5),
                            "{name} {eta:?}"
                        );
                    }
                    if rel == 96 || rel == 99 {
                        eprintln!(
                            "{name} calibrated +{rel}: {:?} fv={} draw={:?} eta={eta:?} edits={changes:?}",
                            end.pos,
                            end.forward_vel,
                            bob(&end)
                        );
                    }
                    pads.push(pad);
                    states.push(end);
                }
                assert!(!changes.is_empty());
                game.sync_from(&feedback)?;
                s = states.pop().unwrap();
            }
        }
        assert_eq!(corner, Some(pin));
        let obj = game
            .with_memory(|m| bind(&s, m, &launch(), None))
            .expect("PedroLaunch");
        let mut states = vec![s.clone()];
        let mut played = vec![];
        let mut mem = Mem::default();
        let policy = &obj.gen0_policies(&s)[0].1;
        for rel in 100..=126 {
            let pad = policy.pad(&states, &played);
            game.step_game(pad)?;
            played.push(pad);
            let end = read_state(&game, (a1 + rel) as u32, true);
            assert_eq!(end.cam_selection & 4, 4);
            assert_ne!(obj.eta(&end, &s, &mut mem), Eta::Done);
            states.push(end);
        }
        let end = states.last().unwrap();
        assert!(!(end.action == IDLE && end.forward_vel > 400.));
        eprintln!("{name} +126 action={:x} fv={}", end.action, end.forward_vel);
    }
    Ok(())
}
