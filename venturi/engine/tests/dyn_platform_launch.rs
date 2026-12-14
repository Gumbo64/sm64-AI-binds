//! Real US replay snapshots. Counterfactual lure poses live only in Rust.
use objective_scattershot::objective::Tree;
use obrrt_core::{
    St, dist, geo,
    layout::ACT_FLAG_AIR,
    read_state,
    target::{BoundDirective, Volume},
    version,
};
use obrrt_objectives::inverse::{bind, dyn_launch::*, dyngeo::WhompKinematics};
use sm64_binds::{SM64Game, SM64GameGenerator};
use std::sync::Arc;

const ATLAS: &str = include_str!("../atlases/wf_whomp_cage_us.json");
const CAGE: [f32; 3] = [2880., 4300., 190.];
fn asset(path: &str) -> String {
    let root = std::env::var("VENTURI_INVERSE_ASSETS")
        .unwrap_or_else(|_| "/workspaces/sm64-combined".into());
    format!("{root}/sm64-AI-binds/{path}")
}
fn game() -> anyhow::Result<SM64Game> {
    version::set(version::Version::Us);
    SM64GameGenerator::from_wasm(SM64GameGenerator::rom_to_wasm_bytes(std::fs::read(asset(
        "baserom.us.z64",
    ))?))?
    .create_game()
}

#[test]
fn rr_carpet() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset("venturi/ref/tas/full-120star-2026-U.m64"))?;
    let start = 115711;
    for (i, &pad) in pads[..start].iter().enumerate() {
        if i == 115650 {
            game.with_memory(|m| {
                let transfer = geo::find_floor_live(m, 1580., 1000., -180.).unwrap();
                assert_eq!(
                    transfer.source,
                    geo::SurfaceSource::Dynamic { obj_slot: 119 }
                );
                assert_eq!(transfer.hit.y, 1000.);
            });
        }
        game.step_game(pad)?;
    }
    let s = read_state(&game, start as u32, true);
    assert_eq!(s.zone(), (15, 1));
    let carpet = |s: &St| {
        s.objects()
            .iter()
            .find(|o| o.slot == 118 && o.bhv_name() == "bhvPlatformOnTrack")
            .unwrap()
            .clone()
    };
    let o = carpet(&s);
    assert_eq!(o.action, 2);
    let goal = [-997., 1690., -117.];
    let dest = Volume::Cylinder {
        center: goal,
        r: 90.,
        half_y: 80.,
    };
    let f = game.with_memory(|m| {
        let floor = geo::find_floor_live(m, goal[0], goal[1] + 10., goal[2]).unwrap();
        assert_eq!(floor.hit.y, goal[1]);
        let f = PlatformForecast::live(&s, m, &o, goal, 240).unwrap();
        let opt = Options {
            landing: true,
            ..Default::default()
        };
        let plan = solve_optimal_launch(&f, &dest, opt, Some(m)).unwrap();
        assert_eq!(
            (plan.t, plan.air, plan.yaw, plan.movement),
            (165, 22, 7019, Move::JumpDive)
        );
        assert!(dest.contains(plan.hit));
        assert!(plan.point(plan.air as f32 + 1.)[1] < goal[1]);
        // Exercise the bound controller at this same track phase with a
        // hypothetical grounded rider. The movie and WASM remain untouched.
        let mut rider = s.clone();
        rider.action = 0x04000440;
        rider.floor_obj = Some(o.slot);
        rider.pos = f.at(0).unwrap().pos;
        rider.pos[1] += 20.;
        rider.floor_y = rider.pos[1];
        let doc: serde_json::Value =
            serde_json::from_str(include_str!("../atlases/star120_us.json")).unwrap();
        let rr = doc["atlas"]["children"]
            .as_array()
            .unwrap()
            .iter()
            .find(|n| n["params"]["level"] == 15)
            .unwrap();
        let lens = rr["children"]
            .as_array()
            .unwrap()
            .iter()
            .find(|n| n["name"] == "RRHouseLaunch")
            .unwrap();
        let tree = Tree::load(&lens.to_string()).unwrap();
        let mut probe = rider.clone();
        probe.course_stars[14] &= !2;
        assert_eq!(tree.key(&probe).len(), 1);
        probe.course_stars[14] |= 2;
        assert!(tree.key(&probe).is_empty());
        let b: BoundDirective =
            serde_json::from_value(lens["params"]["bound_directives"][0].clone()).unwrap();
        let obj = bind(&rider, m, &b, None).unwrap();
        let (_, policy) = obj.gen0_policies(&rider).remove(0);
        let mut played = Vec::new();
        for dt in 0..=plan.t {
            let pad = policy.pad(std::slice::from_ref(&rider), &played);
            assert_eq!(
                pad.button & obrrt_core::buttons::A_BUTTON != 0,
                dt == plan.t
            );
            played.push(pad);
        }
        let pad = played.last().unwrap();
        let yaw = obrrt_objectives::inverse::intended_yaw_for_stick(
            pad.stick_x,
            pad.stick_y,
            rider.cam_yaw,
        )
        .unwrap()
        .0;
        assert!(plan.yaw.wrapping_sub(yaw).unsigned_abs() < 16);
        // Ignoring the island walls produces a spurious earlier sideflip.
        let unchecked = solve_optimal_launch(&f, &dest, opt, None).unwrap();
        assert!(unchecked.t + unchecked.air < plan.t + plan.air);
        let short = PlatformForecast::live(&s, m, &o, goal, plan.t - 1).unwrap();
        assert!(solve_optimal_launch(&short, &dest, opt, Some(m)).is_none());
        f
    });
    let mut prev = o.pos;
    for t in 1..=240 {
        game.step_game(pads[start + t - 1])?;
        let p = carpet(&read_state(&game, (start + t) as u32, true)).pos;
        let v = f.at(t as u16).unwrap();
        assert!(dist(p, v.pos) < 1., "t={t} {p:?} {v:?}");
        assert!((v.top_y - p[1] - 20.).abs() < 1.);
        assert!(dist(v.velocity, obrrt_core::target::sub(p, prev)) < 1.);
        prev = p;
    }
    Ok(())
}

#[test]
fn wf_king() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset(
        "venturi/runs/ds_swarm/shared_notes/wf_thwomp_cage_seed_us.m64",
    ))?;
    assert_eq!(pads.len(), 20329);
    // Earlier in this same movie WF:S1 contains a real fast rise.
    let mut forecast = None;
    for (j, pad) in pads.into_iter().enumerate() {
        game.step_game(pad)?;
        let frame = j + 1;
        if (16282..=16325).contains(&frame) {
            let s = read_state(&game, frame as u32, true);
            let o = s
                .objects()
                .iter()
                .find(|o| o.slot == 52 && o.bhv_name() == "bhvWhompKingBoss")
                .unwrap();
            game.with_memory(|m| {
                let f = forecast
                    .get_or_insert_with(|| PlatformForecast::live(&s, m, o, CAGE, 45).unwrap());
                let p = f.at((frame - 16282) as u16).unwrap();
                assert_eq!(p.rise, Some(frame.saturating_sub(16293) as u16));
                assert_eq!(p.pos, o.pos, "frame {frame}");
                let faces = geo::live_surfaces_for_object(m, 52);
                let top = faces
                    .iter()
                    .flat_map(|f| f.tri.v)
                    .map(|v| v[1])
                    .fold(f32::NEG_INFINITY, f32::max);
                assert_eq!(top, p.top_y, "frame {frame}");
                let model = WhompKinematics::from_object(o).faces();
                for v in model.head.into_iter().chain(model.back) {
                    assert!(
                        faces.iter().flat_map(|f| f.tri.v).any(|q| dist(v, q) < 1.1),
                        "frame {frame} missing {v:?}"
                    );
                }
            });
        }
    }
    let s = read_state(&game, 20329, true);
    assert_eq!(s.zone(), (24, 1));
    assert_eq!(s.stars, 17);
    let king = s
        .objects()
        .iter()
        .find(|o| o.slot == 52 && o.bhv_name() == "bhvWhompKingBoss")
        .unwrap();
    assert_eq!(s.objects().iter().find(|o| o.slot == 49).unwrap().pos, CAGE);
    let mut w = WhompKinematics::from_object(king);
    // The last visit ends at spawn. Only the following lure pose is modeled.
    w.pos[0] = 1158.8;
    w.pos[2] = 168.1;
    w.yaw = 15875;
    w.timer = 1;
    w.pitch = 0x4000;
    w.sub_action = 0;
    w.health = 3;
    let f = PlatformForecast::whomp(52, w, CAGE, 140, true);
    let natural = PlatformForecast::whomp(52, w, CAGE, 140, false);
    let rise = |f: &PlatformForecast| {
        (0..140)
            .find(|&i| f.at(i).unwrap().rise == Some(1))
            .unwrap()
            - 1
    };
    // The GP input tick precedes 11 updates of the hit sub-action.
    assert_eq!((rise(&f) - 1, rise(&natural)), (11, 101));
    for k in [27, 28] {
        assert_eq!(f.at(rise(&f) + k).unwrap().top_y, 4466.);
    }
    let mut cross = w;
    cross.pitch = 8192;
    let faces = cross.faces();
    assert!((faces.head_ny - faces.back_ny).abs() < 1e-6);
    assert!(dist(faces.head[0], faces.head[3]) > 192.);
    assert!(f.at(0).unwrap().edge[0] > 2000.);
    let dest = Volume::Cylinder {
        center: CAGE,
        r: 100.,
        half_y: 100.,
    };
    let opt = Options {
        rim: Some((2624., 4372.)),
        edge_grind: true,
        ..Default::default()
    };
    let doc: serde_json::Value = serde_json::from_str(ATLAS)?;
    let params = &doc["atlas"]["children"][1]["children"][0]["params"];
    let binding: BoundDirective = serde_json::from_value(params["bound_directives"][0].clone())?;
    game.with_memory(|m| {
        assert!(bind(&s, m, &binding, None).is_some());
        let p = solve_optimal_launch(&f, &dest, opt, Some(m)).unwrap();
        assert_eq!(
            (p.rise, p.movement, p.yaw, p.air),
            (Some(10), Move::LongJumpDive, 15879, 23)
        );
        let crossing = (2624. - p.edge[0]) / (CAGE[0] - p.edge[0]) * p.air as f32;
        assert!(p.point(crossing)[1] >= 4372. && dest.contains(p.hit));
        assert!(p.bounce.is_none());
        let blocked = Options {
            rim: Some((2624., 6000.)),
            ..opt
        };
        assert!(solve_optimal_launch(&f, &dest, blocked, Some(m)).is_none());
    });
    Ok(())
}

#[test]
fn dyn_platform_ride() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset(
        "venturi/runs/ds_swarm/shared_notes/wf_thwomp_cage_seed_us.m64",
    ))?;
    for pad in pads {
        game.step_game(pad)?;
    }
    let s = read_state(&game, 20329, true);
    let king = s.objects().iter().find(|o| o.slot == 52).unwrap();
    let mut w = WhompKinematics::from_object(king);
    w.pos[0] = 1158.8;
    w.pos[2] = 168.1;
    w.yaw = 15875;
    w.pitch = 0x4000;
    w.sub_action = 10;
    let f = PlatformForecast::whomp(52, w, CAGE, 32, false);
    let doc: serde_json::Value = serde_json::from_str(ATLAS)?;
    let params = &doc["atlas"]["children"][1]["children"][0]["params"];
    let tree =
        Tree::load(&serde_json::json!({"kind":"DynPlatformRide","params":params}).to_string())?;
    let mut state = s.clone();
    state.action = 0;
    let phase = |s: &St| {
        let key = tree.key(s);
        assert!(key.len() <= 1);
        key.first().map(|k| k.2)
    };
    assert!(tree.insts[0].obj.pos_grid().is_none());
    assert_eq!(phase(&state), None);
    state.pos = king.pos;
    assert_eq!(phase(&state), Some(0));
    state.level = 15;
    assert_eq!(phase(&state), None);
    state.level = 24;
    let objects = state.objects.take();
    assert_eq!(phase(&state), None);
    state.objects = objects;
    state.area = 2;
    assert_eq!(phase(&state), None);
    state.area = 1;
    state.course_stars[1] |= 16;
    assert_eq!(phase(&state), None);
    state.course_stars[1] &= !16;
    let obj = Arc::make_mut(state.objects.as_mut().unwrap())
        .iter_mut()
        .find(|o| o.slot == 52)
        .unwrap();
    obj.action = 6;
    obj.health = 3;
    obj.pitch_roll[0] = 0x4000;
    state.pos = CAGE;
    assert_eq!(phase(&state), Some(0), "west slam cannot claim cage");
    let mut seen = vec![0];
    for x in [400., 800., 1050.] {
        let o = Arc::make_mut(state.objects.as_mut().unwrap())
            .iter_mut()
            .find(|o| o.slot == 52)
            .unwrap();
        o.pos[0] = x;
        seen.push(phase(&state).unwrap());
    }
    let obj = Arc::make_mut(state.objects.as_mut().unwrap())
        .iter_mut()
        .find(|o| o.slot == 52)
        .unwrap();
    obj.pos = w.pos;
    state.pos = w.pos;
    obj.action = 6;
    obj.pitch_roll[0] = w.pitch;
    obj.yaw = w.yaw;
    assert_eq!(phase(&state), Some(4));
    seen.push(4);
    state.floor_obj = Some(52);

    for k in 0..=16 {
        let obj = Arc::make_mut(state.objects.as_mut().unwrap())
            .iter_mut()
            .find(|o| o.slot == 52)
            .unwrap();
        obj.pitch_roll[0] = 0x4000 - 512 * k;
        state.pos = f.at(k as u16).unwrap().edge;
        state.floor_y = state.pos[1];
        seen.push(phase(&state).unwrap());
    }
    state.action = ACT_FLAG_AIR;
    state.vel[0] = 32.;
    state.pos[1] += 50.;
    seen.push(phase(&state).unwrap());
    state.pos = [2688., 4400., -895.];
    assert_ne!(phase(&state), Some(7));
    state.pos = CAGE;
    seen.push(phase(&state).unwrap());
    seen.dedup();
    assert_eq!(seen, (0..=8).collect::<Vec<_>>());
    let full = Tree::load(ATLAS)?;
    let active = |s: &St| {
        full.active_bindings(s, full.group(s) as usize, None, &full.key(s))
            .any(|b| b.kind.name() == "Inverse::DynLaunch")
    };
    assert!(active(&state));
    state.course_stars[1] |= 16;
    assert!(!active(&state));
    Ok(())
}

#[test]
fn validate_all_shipped_atlases_wf() {
    let check = |raw: &str| venturi::validate::validate_atlas_str("wf_whomp_cage_us.json", raw);
    assert!(check(ATLAS).ok, "{:?}", check(ATLAS).findings);
    assert!(!check(&ATLAS.replace("\"grid_log2\": 0", "\"grid_log2\": 6")).ok);
}

#[test]
fn live_close() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset(
        "venturi/runs/ds_swarm/shared_notes/wf_king_arena_postdialog_us_20628.m64",
    ))?;
    assert_eq!(pads.len(), 20628);
    for p in pads {
        game.step_game(p)?;
    }
    let doc: serde_json::Value = serde_json::from_str(ATLAS)?;
    let binding: BoundDirective = serde_json::from_value(
        doc["atlas"]["children"][1]["children"][0]["params"]["bound_directives"][0].clone(),
    )?;
    let tree = Tree::load(ATLAS)?;
    let lens = Tree::load(&doc["atlas"]["children"][1]["children"][0].to_string())?;
    let mut phases = std::collections::BTreeSet::new();
    let mut states = vec![read_state(&game, 20628, true)];
    assert_eq!(
        tree.directive_weight(&states[0], "Inverse::DynLaunch"),
        Some(40.)
    );
    assert_eq!(
        tree.directive_weight(&states[0], "Tech::DiveRollout"),
        Some(0.25)
    );
    let mut played = vec![];
    let obj = game
        .with_memory(|m| bind(&states[0], m, &binding, None))
        .unwrap();
    let (limit, policy) = obj.gen0_policies(&states[0]).remove(0);
    assert_eq!(states[0].stars, 17);
    assert!(!states[0].has_star(2, 4));
    let mut slam = None;
    let mut board = None;
    let mut gp = None;
    let mut rise = None;
    let mut jump = None;
    let mut dive = false;
    let mut mem = obrrt_core::Mem::default();
    let mut short = binding.clone();
    if let obrrt_core::target::TargetVolume::DynLaunch { horizon, .. } = &mut short.target {
        *horizon = 140;
    }
    let short_obj = game
        .with_memory(|m| bind(&states[0], m, &short, None))
        .unwrap();
    let mut short_mem = obrrt_core::Mem::default();
    for t in 0..=limit {
        let s = states.last().unwrap();
        // Busy markers are appended by Tree independently of ride_phase.
        for (_, field, phase) in lens.key(s) {
            if field != 0 {
                continue;
            }
            phases.insert(phase);
        }
        // GA materialization stops at the first Done. Require the star on that tick.
        assert_eq!(obj.eta(s, &states[0], &mut mem).done(), s.stars == 18);
        if t <= 140 {
            assert_eq!(
                short_obj.eta(s, &states[0], &mut short_mem).done(),
                t == 140
            );
        }
        if s.stars == 18 {
            assert_ne!(s.course_stars[1] & 16, 0);
            assert_eq!(phases, (0..=8).collect());
            assert!(lens.key(s).iter().all(|&(_, field, _)| field != 0));

            assert!(slam.is_some() && board.is_some() && dive);
            assert_eq!(rise.unwrap() - gp.unwrap(), 12);
            let (departure, k) = jump.unwrap();
            assert!((16..=28).contains(&k));
            eprintln!(
                "WF:S5 f{} (+{t}), slam X {:?}, boarded +{}, GP hit +{}, rise +{}, head jump +{departure} k={k}, dive={dive}",
                s.frame,
                slam.unwrap(),
                board.unwrap(),
                gp.unwrap(),
                rise.unwrap()
            );
            return Ok(());
        }
        if t == limit {
            break;
        }
        let o = s
            .objects()
            .iter()
            .find(|o| o.slot == 52 && o.bhv_name() == "bhvWhompKingBoss")
            .unwrap();
        let pad = policy.pad(&states, &played);
        if o.action == 3 {
            assert!(o.pos[0] >= 1150. && (o.yaw - 0x4000).abs() < 0x1800);
            slam.get_or_insert(o.pos[0]);
        }
        if o.action == 6 && s.floor_obj == Some(52) && !s.action_has(ACT_FLAG_AIR) {
            let k = (0x4000 - o.pitch_roll[0]) / 512;
            if k == 0 {
                board.get_or_insert(t);
            }
            if o.health == 2 {
                gp.get_or_insert(t);
            }
            if k > 0 {
                rise.get_or_insert(t);
                if pad.button & obrrt_core::buttons::A_BUTTON != 0 {
                    game.with_memory(|m| {
                        let [x, y, z] = s.pos;
                        assert_eq!(
                            geo::find_floor_live(m, x, y + 20., z).unwrap().source,
                            geo::SurfaceSource::Dynamic { obj_slot: 52 }
                        );
                    });
                    jump = Some((t, k));
                }
            }
        }
        if let Some((departure, _)) = jump {
            if t == departure + 1 {
                assert!(s.action_has(ACT_FLAG_AIR) && s.vel[0] > 0. && s.vel[1] > 0.);
            }
            dive |= s.action == 0x0188_088a;
        }
        game.step_game(pad)?;
        played.push(pad);
        states.push(read_state(&game, 20629 + t as u32, true));
    }
    panic!(
        "missed WF:S5 after {limit} frames, slam {slam:?}, board {board:?}, GP {gp:?}, rise {rise:?}, launch {jump:?}"
    )
}

fn platform(s: &St, slot: u16) -> &obrrt_core::Obj {
    s.objects().iter().find(|o| o.slot == slot).unwrap()
}

#[test]
fn tower_board_and_thwomp_cycle() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset("venturi/ref/tas/full-120star-2026-U.m64"))?;
    let start = 17349;
    for &pad in &pads[..17341] {
        game.step_game(pad)?;
    }
    let mut previous = read_state(&game, 17341, true);
    let mut arc = BoardingArc::new(127, previous.pos);
    for i in 17341..start {
        game.step_game(pads[i])?;
        let now = read_state(&game, i as u32 + 1, true);
        let velocity = [now.vel[0], previous.vel[1], now.vel[2]];
        assert_ne!(now.action, 0x0800034b);
        assert!(
            game.with_memory(|m| arc.advance(m, velocity, Approach::Air))
                .unwrap()
                .is_none()
        );
        previous = now;
    }
    let s = read_state(&game, start as u32, true);
    // The next contact is the upper tower wall at the wall-kick window.
    let dest = [570., 4715., -226.];
    let goal = Volume::Cylinder {
        center: dest,
        r: 50.,
        half_y: 1.,
    };
    let live = |slot| {
        game.with_memory(|m| PlatformForecast::live(&s, m, platform(&s, slot), dest, 120))
            .unwrap()
    };
    let sliding = live(126);
    let solid = live(127);
    let rise = live(75);
    let brick = live(88);
    let checker = live(107);
    assert_eq!(platform(&s, 126).bhv_name(), "bhvWfSlidingTowerPlatform");
    assert_eq!(platform(&s, 127).bhv_name(), "bhvWfSolidTowerPlatform");
    assert_eq!(
        phase_lever(platform(&s, 126), s.ttc_speed),
        PhaseControlLever::PeriodicGt { period: 256 }
    );
    assert_eq!(
        phase_lever(platform(&s, 146), s.ttc_speed),
        PhaseControlLever::MarioTriggered
    );
    assert_eq!(platform(&s, 75).bhv_name(), "bhvThwomp2");
    let thwomp =
        PlatformForecast::conditioned(&mut game, start as u32, 75, dest, 120, |t, _, _| {
            pads[start + t as usize]
        })?;
    assert_eq!(thwomp.lever, PhaseControlLever::RngDriven);
    assert_eq!(thwomp.thwomp_draws, [34, 89]);
    assert!(rise.at(33).is_some() && rise.at(34).is_none());
    let rng = thwomp.align(0, 40, 60, 0, [0.; 3]).unwrap();
    assert_eq!((rng.action, rng.ticks), (PhaseAction::ToggleBeforeDraw, 33));
    // The double jump releases A on the last frame. Its reduced gravity
    // velocity is installed after the four collision probes.
    let v = [-29.568527, s.vel[1], -15.59418];
    let board = game.with_memory(|m| {
        assert!(plan_bare_clip_board(m, 127, s.pos, [v], Approach::Air).is_none());
        plan_bare_clip_board(m, 127, s.pos, [v], Approach::AirSnap).unwrap()
    });
    assert_eq!(board.quarter, 4);
    assert_eq!(
        game.with_memory(|m| arc.advance(m, v, Approach::AirSnap))
            .unwrap()
            .unwrap()
            .pos,
        board.pos
    );
    assert!((-78. ..-77.9).contains(&board.clearance));
    let mut grabs = 0;
    let mut arrival = None;
    let mut post_draw = None;
    for t in 1..=120u16 {
        game.step_game(pads[start + usize::from(t) - 1])?;
        let state = read_state(&game, start as u32 + u32::from(t), true);
        for (slot, f) in [
            (126, &sliding),
            (127, &solid),
            (75, &thwomp.platform),
            (88, &brick),
            (107, &checker),
        ] {
            if t > 60 && matches!(slot, 126 | 127) {
                continue;
            }
            let predicted = f.at(t).unwrap().pos;
            let actual = platform(&state, slot).pos;
            assert!(
                dist(predicted, actual) < 1.,
                "slot {slot} t={t} {predicted:?} vs {actual:?}"
            );
        }
        if t == 34 {
            post_draw = game
                .with_memory(|m| PlatformForecast::live(&state, m, platform(&state, 75), dest, 60));
            assert!(post_draw.as_ref().unwrap().at(54).is_some());
            assert!(post_draw.as_ref().unwrap().at(55).is_none());
        }
        if let Some(p) = post_draw.as_ref().and_then(|f| f.at(t - 34)) {
            assert_eq!(p.pos, platform(&state, 75).pos);
        }
        if let Some(p) = rise.at(t) {
            assert_eq!(p.pos, platform(&state, 75).pos);
        }
        if t == 1 {
            assert_eq!(state.pos, board.pos);
            assert_eq!(state.floor_obj, Some(127));
            let f =
                PlatformForecast::conditioned(&mut game, state.frame, 127, dest, 1, |_, _, _| {
                    pads[start + 1]
                })?;
            let opt = Options {
                earliest: true,
                triple_ready: state.action == 0x04000472,
                ..Default::default()
            };
            let plan = f.departure(&goal, opt).unwrap();
            assert_eq!((plan.t, plan.movement, plan.air), (0, Move::TripleJump, 18));
            arrival = Some(t + plan.t + plan.air);
        }
        if t == 2 {
            assert_eq!(state.action, 0x01000882);
        }
        if Some(t) == arrival {
            assert_eq!(state.action, 0x000008a7);
            assert!(goal.contains(state.pos));
        }
        if t == arrival.unwrap() + 1 {
            assert_eq!(state.action, 0x03000886);
        }
        if t <= arrival.unwrap() {
            grabs += usize::from(state.action == 0x0800034b);
        }
    }
    assert_eq!(grabs, 0);
    Ok(())
}

#[test]
fn rotating_bridge_immediate_jump() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset("venturi/ref/tas/full-120star-2026-U.m64"))?;
    for &pad in &pads[..19141] {
        game.step_game(pad)?;
    }
    let before = read_state(&game, 19141, true);
    game.step_game(pads[19141])?;
    let s = read_state(&game, 19142, true);
    let board = game
        .with_memory(|m| {
            plan_bare_clip_board(
                m,
                82,
                before.pos,
                [[36.494034, before.vel[1], 28.2409]],
                Approach::AirSnap,
            )
        })
        .unwrap();
    assert_eq!((board.quarter, board.pos), (4, s.pos));
    assert_eq!(s.floor_obj, Some(82));
    assert_eq!(platform(&s, 82).bhv_name(), "bhvWfRotatingWoodenPlatform");
    let goal = Volume::Cylinder {
        center: [-270., 2912., 3078.],
        r: 20.,
        half_y: 2.,
    };
    let jump = obrrt_core::GamePad::new(obrrt_core::buttons::A_BUTTON, 0, 0);
    let f =
        PlatformForecast::conditioned(&mut game, s.frame, 82, goal.center(), 90, |_, _, _| jump)?;
    assert_eq!(f.lever, PhaseControlLever::PeriodicGt { period: 380 });
    let opt = Options {
        earliest: true,
        jump_speed: Some(s.forward_vel),
        ..Default::default()
    };
    let plan = f.departure(&goal, opt).unwrap();
    assert_eq!((plan.t, plan.movement, plan.air), (0, Move::Jump, 10));
    let mut grabs = 0;
    for t in 1..=90u16 {
        game.step_game(jump)?;
        let state = read_state(&game, s.frame + u32::from(t), true);
        let o = platform(&state, 82);
        assert_eq!(f.angles[usize::from(t)][1], o.yaw as i16);
        assert!(dist(f.platform.at(t).unwrap().pos, o.pos) < 1.);
        if t == 1 {
            assert_eq!(state.action, 0x03000880);
        }
        if t <= plan.air {
            grabs += usize::from(state.action == 0x0800034b);
        }
        if t == plan.air {
            assert!(goal.contains(state.pos));
        }
    }
    assert_eq!(grabs, 0);
    Ok(())
}

#[test]
fn ttc_random_surface_updates() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset(concat!(
        "venturi/runs/ds_swarm/shared_notes/",
        "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
    )))?;
    let start = 122100;
    for &pad in &pads[..start] {
        game.step_game(pad)?;
    }
    let s = read_state(&game, start as u32, true);
    assert_eq!(
        s.ttc_speed,
        obrrt_objectives::inverse::dyngeo::TTC_SPEED_RANDOM
    );
    let mut predictions = Vec::new();
    for name in [
        "bhvTTCPendulum",
        "bhvTTCCog",
        "bhvTTCElevator",
        "bhvTTCMovingBar",
        "bhvTTCSpinner",
        "bhvTTCRotatingSolid",
        "bhvTTC2DRotator",
    ] {
        let o = s
            .objects()
            .iter()
            .find(|o| o.bhv_name() == name)
            .unwrap_or_else(|| panic!("missing {name}"));
        let f =
            PlatformForecast::conditioned(&mut game, s.frame, o.slot, s.pos, 120, |t, _, _| {
                pads[start + t as usize]
            })?;
        assert_eq!(f.lever, PhaseControlLever::RngDriven);
        assert_eq!(f.angles.len(), 121);
        predictions.push((o.slot, f));
    }
    for t in 1..=120u16 {
        game.step_game(pads[start + usize::from(t) - 1])?;
        let state = read_state(&game, s.frame + u32::from(t), true);
        for (slot, f) in &predictions {
            let o = platform(&state, *slot);
            assert!(dist(o.pos, f.platform.at(t).unwrap().pos) < 1.);
            assert_eq!(
                f.angles[t as usize],
                [o.pitch_roll[0] as i16, o.yaw as i16, o.pitch_roll[1] as i16]
            );
        }
    }
    Ok(())
}

#[test]
fn level_step_triggers_tumbling_bridge() -> anyhow::Result<()> {
    let mut game = game()?;
    let pads = venturi::util::load_m64(&asset("venturi/ref/tas/full-120star-2026-U.m64"))?;
    for &pad in &pads[..19226] {
        game.step_game(pad)?;
    }
    let before = read_state(&game, 19226, true);
    assert_eq!(before.floor_obj, Some(141));
    game.step_game(pads[19226])?;
    let state = read_state(&game, 19227, true);
    let slot = 11;
    let board = game
        .with_memory(|m| {
            plan_bare_clip_board(
                m,
                slot,
                before.pos,
                [[state.vel[0], 0., state.vel[2]]],
                Approach::Ground,
            )
        })
        .unwrap();
    assert_eq!(board.clearance, 0.);
    assert_eq!(state.floor_obj, Some(slot));
    assert_eq!(state.action & ACT_FLAG_AIR, 0);
    assert_ne!(state.action, 0x0800034b);
    let o = platform(&state, slot);
    assert_eq!(o.bhv_name(), "bhvTumblingBridgePlatform");
    assert_eq!(o.action, 0);
    let align =
        solve_phase_alignment(phase_lever(o, state.ttc_speed), 0, 1..=1, 0, [0.; 3], None).unwrap();
    assert_eq!(align.action, PhaseAction::Stand);
    game.step_game(align.pad(&state, o).unwrap())?;
    assert_eq!(platform(&read_state(&game, 19228, true), slot).action, 1);
    Ok(())
}
