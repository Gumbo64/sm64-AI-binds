use obrrt_core::{
    GamePad, St, dist,
    layout::ACT_FLAG_AIR,
    read_state,
    target::{BoundDirective, Volume},
    version,
};
use obrrt_objectives::inverse::{bind, dyn_launch::*};
use sm64_binds::{SM64Game, SM64GameGenerator};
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

const WR: &str = "us_v135_cf4_120star_128778_nosave_FRAMES_WR";
const KING: &str = "us_wf_whomp_king_to_caged_island_20875f_VERIFIED";
const GRAB: u32 = 0x0800034b;
fn movie(name: &str) -> anyhow::Result<Vec<GamePad>> {
    venturi::util::load_m64(&asset(&format!(
        "venturi/runs/ds_swarm/shared_notes/{name}.m64"
    )))
}

#[test]
fn existing_climbs() -> anyhow::Result<()> {
    for (name, start, end, expected) in [
        (WR, 17100, 17450, vec![17198, 17202, 17311, 17369]),
        (KING, 20330, 20540, vec![20378, 20382, 20491]),
    ] {
        let mut g = game()?;
        let mut kicks = vec![];
        let mut grabs = vec![];
        let mut contacts = vec![];
        let mut prev = 0;
        let mut approach = None;
        for (i, &pad) in movie(name)?[..end].iter().enumerate() {
            g.step_game(pad)?;
            let frame = i + 1;
            if frame < start {
                continue;
            }
            let s = read_state(&g, frame as u32, true);
            if prev != s.action {
                match s.action {
                    GRAB => grabs.push(frame),
                    0x03000886 => kicks.push(frame),
                    _ => {}
                }
            }
            prev = s.action;
            if !s.action_has(ACT_FLAG_AIR)
                && let Some(slot) = s.floor_obj
            {
                let o = s.objects().iter().find(|o| o.slot == slot).unwrap();
                if o.bhv_name() != "bhvTower" {
                    contacts.push((frame, slot, s.pos[1]));
                }
            }
            if name == WR && frame == 17349 {
                approach = Some((s.pos, s.vel[1]));
            }
            if name == WR && frame == 17350 {
                let (pos, vy) = approach.unwrap();
                let board = g
                    .with_memory(|m| {
                        plan_bare_clip_board(
                            m,
                            127,
                            pos,
                            [[s.vel[0], vy, s.vel[2]]],
                            Approach::AirSnap,
                        )
                    })
                    .unwrap();
                assert_eq!(board.quarter, 4);
                assert!(dist(board.pos, s.pos) < 1.);
                assert_eq!(board.clearance, -77.97265625);
            }
            if name == WR && frame == 17351 {
                assert_eq!((s.action, s.pos[1]), (0x01000882, 4154.));
            }
        }
        assert_eq!(kicks, expected);
        if name == WR {
            assert_eq!(grabs, [17385]);
            assert_eq!(contacts, [(17350, 127, 4085.)]);
        } else {
            assert!(grabs.is_empty() && contacts.is_empty());
        }
    }
    Ok(())
}

fn play(
    g: &mut SM64Game,
    s: &mut St,
    rec: &mut Vec<GamePad>,
    segments: &[(usize, f32, u16, f32)],
) -> anyhow::Result<()> {
    for &(ticks, degrees, button, mag) in segments {
        for _ in 0..ticks {
            let a = degrees.to_radians() - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
            let pad = GamePad::new(button, (a.sin() * mag) as i8, (-a.cos() * mag) as i8);
            g.step_game(pad)?;
            rec.push(pad);
            *s = read_state(g, s.frame + 1, true);
            assert_ne!(s.action, GRAB);
        }
    }
    Ok(())
}

#[test]
fn wf_tower_elevators_dynlaunch() -> anyhow::Result<()> {
    let mut g = game()?;
    let prefix = movie(WR)?;
    let mut base_rec = prefix[..17369].to_vec();
    for &p in &base_rec {
        g.step_game(p)?;
    }
    let mut s = read_state(&g, 17369, true);
    // Divert the wall kick to the north solid step, then dive west and
    // jump from the west step onto the lift. World yaw is in degrees.
    use obrrt_core::buttons::{A_BUTTON as A, B_BUTTON as B, Z_TRIG as Z};
    play(
        &mut g,
        &mut s,
        &mut base_rec,
        &[
            (23, -140., A, 100.),
            (46, 0., Z, 0.),
            (19, -60., 0, 100.),
            (10, -47., A, 100.),
            (10, 0., B, 100.),
            (11, 45., 0, 100.),
            (48, 0., 0, 0.),
            (7, 44., 0, 100.),
            (3, 0., 0, 0.),
            (20, 44., A, 72.),
        ],
    )?;
    assert_eq!(s.frame, 17566);
    let checkpoint = g.save_state();
    for rising in [false, true] {
        g.load_state(&checkpoint)?;
        s = read_state(&g, 17566, true);
        let mut rec = base_rec.clone();
        if rising {
            // Re-board while the lift is already moving at +5 u/tick.
            play(
                &mut g,
                &mut s,
                &mut rec,
                &[
                    (18, 0., 0, 0.),
                    (1, -36., 0, 100.),
                    (5, 0., 0, 0.),
                    (19, 0., A, 0.),
                ],
            )?;
        }
        let horizon = (17641 - s.frame) as u16;
        let binding: BoundDirective = serde_json::from_value(serde_json::json!({
            "kind":"Inverse::DynLaunch","weight":35,
            "target":{"kind":"DynLaunch","platform_bhv":"bhvWfElevatorTowerPlatform","slot":146,
            "dest":{"kind":"Box","min":[-323,5375,410],"max":[-283,5377,450]},"horizon":120}
        }))?;
        let goal = Volume::cuboid([-303., 5376., 430.], [20., 1., 20.]);
        let board = g
            .with_memory(|m| {
                let lift = s.objects().iter().find(|o| o.slot == 146).unwrap();
                PlatformForecast::live(&s, m, lift, goal.center(), 1)?.coast_board(&s, m)
            })
            .unwrap();
        let obj = g.with_memory(|m| bind(&s, m, &binding, None)).unwrap();
        let (_, policy) = obj.gen0_policies(&s).remove(0);
        let mut played = vec![];
        let forecast = PlatformForecast::conditioned(
            &mut g,
            s.frame,
            146,
            goal.center(),
            horizon,
            |_, state, _| {
                let p = policy.pad(std::slice::from_ref(state), &played);
                played.push(p);
                p
            },
        )?;
        let opt = Options {
            landing: true,
            only_move: Some(Move::Backflip),
            ..Default::default()
        };
        let plan = forecast.departure(&goal, opt).unwrap();
        assert_eq!((plan.t, plan.air, plan.edge[1]), (horizon - 17, 16, 4865.));
        assert_eq!(forecast.platform.at(plan.t - 1).unwrap().top_y, 4860.);
        assert!(forecast.aboard[1..=plan.t as usize].iter().all(|&v| v));
        assert!(!forecast.aboard[plan.t as usize + 1]);
        assert_eq!(
            played.iter().position(|p| p.button & A != 0),
            Some(plan.t as usize)
        );
        let mut live = None;
        let mut early = None;
        for (i, p) in played.into_iter().enumerate() {
            if i + 1 == usize::from(plan.t) {
                early = Some(g.save_state());
            }
            let prev = s;
            g.step_game(p)?;
            rec.push(p);
            let t = i as u16 + 1;
            s = read_state(&g, prev.frame + 1, true);
            let o = s.objects().iter().find(|o| o.slot == 146).unwrap();
            if t > plan.t && t <= plan.t + plan.air {
                assert_eq!(s.action, 0x01000883);
                assert!((s.pos[1] - plan.point(f32::from(t - plan.t))[1]).abs() < 1.);
            }
            assert_ne!(s.action, GRAB);
            assert!(dist(o.pos, forecast.platform.at(t).unwrap().pos) < 1.);
            if t == 1 {
                assert_eq!(
                    board.clearance,
                    if rising { -0.4296875 } else { -0.4140625 }
                );
                assert_eq!(s.pos[1], if rising { 4795. } else { 4585. });
                let delta = o.pos[1] - forecast.platform.at(0).unwrap().pos[1];
                assert_eq!(delta, if rising { 5. } else { 0. });
                assert_eq!(board.quarter, 4);
                assert!(board.clearance.abs() < 1. && dist(board.pos, s.pos) < 1.);
                assert!(forecast.aboard[1]);
                live =
                    g.with_memory(|m| PlatformForecast::live(&s, m, o, goal.center(), horizon - 1));
            }
            assert!(dist(o.pos, live.as_ref().unwrap().at(t - 1).unwrap().pos) < 1.);
        }

        assert_eq!(s.floor_obj, Some(56));
        assert!(goal.contains(s.pos) && !s.action_has(ACT_FLAG_AIR));
        assert_eq!((s.frame, s.pos[1]), (17641, 5376.));
        if rising
            && let Ok(out) = std::env::var("WF_ELEVATOR_OUT")
            && !out.is_empty()
        {
            venturi::speed::write_m64(&out, &rec)?;
        }

        // Same crouch one tick earlier. Check the actual apex in WASM.
        g.load_state(&early.unwrap())?;
        let mut peak = f32::NEG_INFINITY;
        for i in 1..=17 {
            g.step_game(GamePad::new(if i == 1 { Z | A } else { A }, 0, 0))?;
            let state = read_state(&g, 17623 + i, true);
            assert_eq!(state.action, 0x01000883);
            peak = peak.max(state.pos[1]);
        }
        assert_eq!(peak, 5372.);
    }
    Ok(())
}
