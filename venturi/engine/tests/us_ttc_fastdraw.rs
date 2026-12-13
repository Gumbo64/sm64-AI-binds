//! Live US TTC random-speed pendulum launch (`PedroLaunch`) on the v135
//! 120-star movie and on the three `+117` fast-draw seeds.
//!
//! Frames are relative to `a1`, the first TTC area frame of a visit. The
//! pass frame is `a1 + T` with `T = 117 + d1 + d2` for the two delay draws.
//! The movies and the retail ROM are local assets: the tests skip without
//! them. `US_TTC_ASSETS` overrides the checkout that holds them.
use std::path::PathBuf;

use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Eta, GamePad, Mem, St, read_state};

const NOTES: &str = "venturi/runs/ds_swarm/shared_notes";
const REFS: &str = "venturi/runs/ds_swarm/tas_archive_refs";
const WR: &str = "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64";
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

/// (visit, a1, first frame pinned on the corner, pass frame T, star frame)
const VISITS: [(&str, usize, usize, usize, usize); 4] = [
    ("S4", 122079, 99, 125, 122366),
    ("S1", 122792, 98, 124, 0),
    ("S2", 123381, 95, 123, 123559),
    ("S5", 123983, 95, 123, 124187),
];

#[test]
fn pedro_launch_reflects_from_every_corner_frame_of_v135() -> anyhow::Result<()> {
    let (Some(pads), Some(rom)) = (movie(NOTES, WR), asset("baserom.us.z64")) else {
        eprintln!("US TTC launch test skipped: missing v135 movie or US ROM");
        return Ok(());
    };
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut game = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let mut frame = 0;
    for (name, a1, corner, pass, star) in VISITS {
        let mut spliced = star == 0;
        for at in a1 + corner..=a1 + pass {
            for &pad in &pads[frame..at] {
                game.step_game(pad)?;
            }
            frame = at;
            let s = read_state(&game, frame as u32, true);
            let obj = game
                .with_memory(|m| obrrt_objectives::inverse::bind(&s, m, &launch(), None))
                .unwrap_or_else(|| panic!("{name} +{}: unbound", at - a1));
            assert!(obj.key().ends_with(":11:Launch"), "{}", obj.key());
            let plans =
                obrrt_search::ga::materialize_gen0_policies(obj.as_ref(), &s, &game, &mut probe)?;
            assert_eq!(plans.len(), 2, "{name} +{}", at - a1);
            for (i, plan) in plans.iter().enumerate() {
                probe.sync_from(&game)?;
                let mut mem = Mem::default();
                obj.eta(&s, &s, &mut mem);
                let mut done = None;
                for (n, &pad) in plan.iter().enumerate() {
                    probe.step_game(pad)?;
                    let end = read_state(&probe, (frame + n + 1) as u32, true);
                    match obj.eta(&end, &s, &mut mem) {
                        Eta::Done => {
                            done = Some((n + 1, end));
                            break;
                        }
                        Eta::Lost => break,
                        Eta::Frames(_) => (),
                    }
                }
                let (n, end) =
                    done.unwrap_or_else(|| panic!("{name} +{} plan {i}: no launch", at - a1));
                // The bob reflects three frames after the pass frame and
                // squishes Mario into a speed-keeping idle on the fourth:
                // the same frame and speed as v135.
                assert_eq!(frame + n, a1 + pass + 4, "{name} +{} plan {i}", at - a1);
                assert_eq!(end.action, IDLE);
                assert!((end.forward_vel - 598.).abs() < 0.1, "{}", end.forward_vel);
                assert_eq!(end.cam_selection & 4, 4);
                if spliced {
                    continue;
                }
                // The launch is interchangeable with v135's own: its tail
                // collects the star on the same frame and the run still
                // ends in the Grand Star cutscene. (The open-loop S1 tail
                // only follows from v135's own contact point.)
                spliced = true;
                let stars = end.stars;
                let mut last = end;
                for (k, &pad) in pads[frame + n..].iter().enumerate() {
                    probe.step_game(pad)?;
                    let at = frame + n + k + 1;
                    last = read_state(&probe, at as u32, false);
                    if at == star - 1 {
                        assert_eq!(last.stars, stars, "{name}: star came early");
                    }
                    if at == star {
                        assert_eq!(last.stars, stars + 1, "{name}: star frame");
                    }
                }
                assert_eq!(
                    (last.stars, last.level, last.action),
                    (120, 34, 0x1909),
                    "{name}"
                );
            }
        }
    }
    Ok(())
}

#[test]
fn fast_draw_seeds_pass_before_the_ladder_can_finish() -> anyhow::Result<()> {
    // (seed, a1, individual-level movie, draw under the v135 inputs)
    let seeds = [
        (
            "us_v135_cf4_ttc_s2_34cf_0fhub_seed_123420.m64",
            123381,
            "ttc39301.patp577.n64_251210.m64",
            (13, 22),
        ),
        (
            "us_v135_cf4_ttc_s4_9071_0fhub_seed_122118.m64",
            122079,
            "ttc36581.sott947.n64_251210.m64",
            (13, 0),
        ),
        (
            "us_v135_cf4_ttc_s4_d218_0fhub_seed_122118.m64",
            122079,
            "ttc36581.sott947.n64_251210.m64",
            (13, 18),
        ),
    ];
    let (Some(wr), Some(rom)) = (movie(NOTES, WR), asset("baserom.us.z64")) else {
        eprintln!("US TTC fast-draw test skipped: missing v135 movie or US ROM");
        return Ok(());
    };
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    for (seed, a1, il, guided) in seeds {
        let (Some(seed_pads), Some(il)) = (movie(NOTES, seed), movie(REFS, il)) else {
            eprintln!("US TTC fast-draw test skipped: missing {seed}");
            return Ok(());
        };
        assert_eq!(seed_pads.len(), a1 + 39);
        let mut game = generator.create_game()?;
        for &pad in &seed_pads {
            game.step_game(pad)?;
        }
        // The v135 inputs were tuned for v135's RNG. On a fast-draw seed
        // they turn the opening draw into the slow swing.
        let mut guide = generator.create_game()?;
        guide.sync_from(&game)?;
        for &pad in &wr[a1 + 39..a1 + 63] {
            guide.step_game(pad)?;
        }
        assert_eq!(
            bob(&read_state(&guide, (a1 + 63) as u32, true)),
            guided,
            "{seed}"
        );
        // The individual-level inputs keep the fast draw. Input `i` of the
        // IL movie is frame `a1 - 20 + i` of the full run.
        let mut first = None;
        let mut pass = None;
        let mut bound = vec![];
        for at in a1 + 39..a1 + 125 {
            game.step_game(il[at - (a1 - 20)])?;
            let s = read_state(&game, (at + 1) as u32, true);
            let k = at + 1 - a1;
            if k == 63 {
                assert_eq!(bob(&s), (42, 0), "{seed}: opening draw");
                // Input-only negative controls. Run the actual overlay on
                // the legal hub prefixes before resuming the unedited IL.
                let obj = game
                    .with_memory(|m| obrrt_objectives::inverse::bind(&s, m, &steer(), None))
                    .unwrap();
                let overlay = obj.pad_overlay().unwrap();
                guide.sync_from(&game)?;
                let mut states = vec![s.clone()];
                let mut played = Vec::new();
                let mut mem = Mem::default();
                for rel in 63..99 {
                    let pad = overlay.pad(&states, &played, il[rel + 20]);
                    guide.step_game(pad)?;
                    played.push(pad);
                    let next = read_state(&guide, (a1 + rel + 1) as u32, true);
                    assert_eq!(next.cam_selection & 4, 4);
                    let eta = obj.eta(&next, &s, &mut mem);
                    if rel == 98 {
                        eprintln!("{seed} overlay +99 {:?} {eta:?}", bob(&next));
                        assert_eq!(eta, Eta::Lost);
                    }
                    states.push(next);
                }
            }
            if k == 99 {
                assert_eq!(bob(&s), (13, 0), "{seed}: return draw");
            }
            let o = s.objects().iter().find(|o| o.slot == 11).unwrap();
            let roll = o.pitch_roll[1];
            if k > 99 && pass.is_none() && roll > 0 && roll <= 4600 && o.value < 0 {
                pass = Some(k);
            }
            // The corner is one lattice cell of the floor triangle's tip.
            let on_corner = s.action == LONG_JUMP_LAND
                && (s.pos[0].trunc(), s.pos[1], s.pos[2].trunc()) == (504., -4407., -720.);
            if first.is_none() && on_corner {
                first = Some((k, s.forward_vel));
            }
            if (99..=117).contains(&k)
                && game
                    .with_memory(|m| obrrt_objectives::inverse::bind(&s, m, &launch(), None))
                    .is_some()
            {
                bound.push(k);
            }
        }
        // The pass frame is +117. Mario first stands on the corner at +95
        // at walking speed, and the ladder to -629.6 takes 26 more frames:
        // +121 at the earliest. Once both draws are known the directive
        // correctly refuses to bind.
        assert_eq!(pass, Some(117), "{seed}");
        let (k, v) = first.expect("corner");
        assert_eq!(k, 95, "{seed}");
        assert!((v + 1.5).abs() < 0.2, "{seed}: {v}");
        assert!(bound.is_empty(), "{seed}: bound at {bound:?}");
    }
    Ok(())
}

fn steer() -> BoundDirective {
    BoundDirective {
        kind: BoundKind::RngSteer,
        target: TargetVolume::TtcFastDraw { slot: 11 },
        ..launch()
    }
}

/// Counterfactual timing fixtures only. The four IL entry RNG states and
/// a delayed opening from the S5 v135 seed census are installed in a
/// disposable copy at K. No movie can be exported from these diagnostics.
#[test]
fn diagnostic_t122_handoff() -> anyhow::Result<()> {
    let (Some(wr), Some(rom)) = (movie(NOTES, WR), asset("baserom.us.z64")) else {
        eprintln!("Missing US ROM or v135");
        return Ok(());
    };
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut game = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let mut frame = 0;
    for (visit, file, seed) in [
        (0, "ttc36581.sott947.n64_251210.m64", 0xf926u16),
        (1, "ttc60370.ritc533.n64_251209.m64", 0x1c38),
        (2, "ttc39301.patp577.n64_251210.m64", 0x012d),
        (3, "ttc35153.tjmb677.n64_251211.m64", 0x8783),
    ] {
        let Some(il) = movie(REFS, file) else {
            eprintln!("Missing {file}");
            return Ok(());
        };
        let (name, a1, _, old_pass, _) = VISITS[visit];
        for &pad in &wr[frame..a1 - 17] {
            game.step_game(pad)?;
        }
        frame = a1 - 17;
        probe.sync_from(&game)?;
        let addr = obrrt_core::layout::addrs().gRandomSeed16;
        let (store, _, memory) = probe.wasm_parts();
        memory
            .view(&*store)
            .write(addr.into(), &seed.to_le_bytes())?;
        for &pad in &il[3..82] {
            probe.step_game(pad)?;
        }
        let mut s = read_state(&probe, (a1 + 62) as u32, true);
        for (first, last, binding) in [(62, 63, steer()), (63, 99, steer()), (99, 126, launch())] {
            let start = s.clone();
            let obj = probe
                .with_memory(|m| obrrt_objectives::inverse::bind(&s, m, &binding, None))
                .expect("bind");
            let mut mem = Mem::default();
            let overlay = obj.pad_overlay();
            let policies = obj.gen0_policies(&s);
            let mut states = vec![start.clone()];
            let mut played = vec![];
            for k in first..last {
                let pad = if first >= 99 {
                    policies[1].1.pad(&states, &played)
                } else {
                    overlay.as_ref().unwrap().pad(&states, &played, il[20 + k])
                };

                probe.step_game(pad)?;
                played.push(pad);
                s = read_state(&probe, (a1 + k + 1) as u32, true);
                states.push(s.clone());
                assert_eq!(s.cam_selection & 4, 4);
                match k + 1 {
                    63 => assert_eq!(bob(&s), (42, 0)),
                    99 => assert_eq!(bob(&s), (13, 5)),
                    122 => {
                        assert_eq!(s.action, LONG_JUMP_LAND);
                        assert_eq!(
                            s.objects()
                                .iter()
                                .find(|o| o.slot == 11)
                                .unwrap()
                                .pitch_roll[1],
                            4573
                        );
                    }
                    _ => (),
                }
                let eta = obj.eta(&s, &start, &mut mem);
                assert!(
                    if k + 1 == last {
                        eta == Eta::Done
                    } else {
                        matches!(eta, Eta::Frames(_))
                    },
                    "{name} +{} {eta:?} {:?} {} {:x} {:?}",
                    k + 1,
                    s.pos,
                    s.forward_vel,
                    s.action,
                    bob(&s)
                );
            }
        }
        assert_eq!(s.action, IDLE);
        assert!((s.forward_vel - 598.).abs() < 0.1);
        eprintln!("{name} +126 {:?} fv={}", s.pos, s.forward_vel);
        for (i, &pad) in wr[a1 + old_pass + 4..].iter().enumerate() {
            probe.step_game(pad)?;
            s = read_state(&probe, (a1 + 127 + i) as u32, false);
            assert_eq!(s.cam_selection & 4, 4);
        }
        eprintln!(
            "{name} shifted v135 tail stars={} level={} action={:#x}",
            s.stars, s.level, s.action
        );
    }

    // Same S5 approach, diagnostic K with the right draws in reverse
    // order. The delayed bob knocks Mario away before the pin deadline.
    let a1 = VISITS[3].1;
    probe.sync_from(&game)?;
    let (store, _, memory) = probe.wasm_parts();
    memory.view(&*store).write(
        obrrt_core::layout::addrs().gRandomSeed16.into(),
        &28588u16.to_le_bytes(),
    )?;
    for &pad in &wr[frame..a1 + 63] {
        probe.step_game(pad)?;
    }
    let start = read_state(&probe, (a1 + 63) as u32, true);
    assert_eq!(bob(&start), (42, 5));
    let obj = probe
        .with_memory(|m| obrrt_objectives::inverse::bind(&start, m, &steer(), None))
        .unwrap();
    let mut mem = Mem::default();
    for k in 64..=104 {
        probe.step_game(wr[a1 + k - 1])?;
        let s = read_state(&probe, (a1 + k) as u32, true);
        assert_eq!(s.cam_selection & 4, 4);
        let eta = obj.eta(&s, &start, &mut mem);
        if k < 96 {
            assert!(matches!(eta, Eta::Frames(_)));
        } else {
            assert_eq!(eta, Eta::Lost);
        }
        if k == 104 {
            assert_eq!(bob(&s), (13, 0));
        }
    }
    Ok(())
}
