//! Power-on US, input only. WF_DOUBLE_ELEV_OUT optionally writes the verified route.
use objective_scattershot::{objective::Tree, objectives::dyn_platform::DynPlatformRide};
use obrrt_core::{
    GamePad, St, dist,
    layout::ACT_FLAG_AIR,
    read_state,
    target::{BoundDirective, Volume},
    version,
};
use obrrt_objectives::inverse::{
    bind, dyn_launch::*, exact_stick_for_yaw, intended_yaw_for_stick, stick_for_yaw_and_mag,
};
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

const KING: &str = "us_wf_whomp_king_to_caged_island_20875f_VERIFIED";
const GRAB: u32 = 0x0800034b;
fn movie(name: &str) -> anyhow::Result<Vec<GamePad>> {
    venturi::util::load_m64(&asset(&format!(
        "venturi/runs/ds_swarm/shared_notes/{name}.m64"
    )))
}

const ATLAS: &str = include_str!("../atlases/wf_whomp_cage_us.json");
use obrrt_core::buttons::{A_BUTTON as A, B_BUTTON as B, Z_TRIG as Z};

struct Route {
    g: SM64Game,
    s: St,
    pads: Vec<GamePad>,
}

fn steer(s: &St, deg: f32, button: u16) -> GamePad {
    let a = deg.to_radians() - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
    GamePad::new(button, (a.sin() * 100.) as i8, (-a.cos() * 100.) as i8)
}
impl Route {
    fn tick(&mut self, p: GamePad) -> anyhow::Result<()> {
        self.g.step_game(p)?;
        self.pads.push(p);
        self.s = read_state(&self.g, self.pads.len() as u32, true);
        assert_ne!(self.s.action, GRAB, "f{}", self.s.frame);
        if self.s.frame < 20962 {
            assert_eq!((self.s.stars, self.s.has_star(2, 4)), (17, false));
        }
        Ok(())
    }
    fn play(&mut self, segs: &[(usize, f32, u16)]) -> anyhow::Result<()> {
        for &(n, angle, b) in segs {
            for _ in 0..n {
                let pad = if angle.is_nan() {
                    GamePad::new(b, 0, 0)
                } else {
                    steer(&self.s, angle, b)
                };
                self.tick(pad)?;
            }
        }
        Ok(())
    }
}
fn king(s: &St) -> &obrrt_core::Obj {
    s.objects()
        .iter()
        .find(|o| o.slot == 52 && o.bhv_name() == "bhvWhompKingBoss")
        .unwrap()
}

#[test]
fn double_elevator_to_cage() -> anyhow::Result<()> {
    let report = venturi::validate::validate_atlas_str("wf_whomp_cage_us.json", ATLAS);
    assert!(report.findings.is_empty(), "{:?}", report.findings);
    let doc: serde_json::Value = serde_json::from_str(ATLAS)?;
    let lenses = &doc["atlas"]["children"][1]["children"];
    assert_eq!(lenses[1]["name"], "WFDoubleElevatorLaunch");
    let lens = Tree::load(&lenses[1].to_string())?;
    assert!(lens.insts[0].obj.pos_grid().is_none());
    assert!(DynPlatformRide::VALUES <= 9);
    let binding: BoundDirective =
        serde_json::from_value(lenses[1]["params"]["bound_directives"][0].clone())?;
    let mut g = game()?;
    let source = movie(KING)?;
    let pads = source[..20330].to_vec();
    for &p in &pads {
        g.step_game(p)?;
    }
    let s = read_state(&g, 20330, true);
    assert_eq!((s.stars, s.course_stars[1]), (17, 0x4f));
    let checkpoint = g.save_state();
    // Time both fights from chase action 2, timer zero to the first new WF bit.
    let mut ref_start = None;
    let mut ref_hit = None;
    for (i, &pad) in source.iter().enumerate().skip(20330) {
        g.step_game(pad)?;
        let state = read_state(&g, i as u32 + 1, true);
        if king(&state).action == 2 && king(&state).timer == 0 {
            ref_start.get_or_insert(state.frame);
        }
        if state.has_star(2, 4) {
            ref_hit = Some(state.frame);
            break;
        }
    }
    assert_eq!((ref_start, ref_hit), (Some(20628), Some(20875)));
    g.load_state(&checkpoint)?;
    let mut r = Route { g, s, pads };
    // Aim at the first landing, then kick to level the arc.
    let approach: BoundDirective = serde_json::from_value(serde_json::json!({
        "kind":"Inverse::GoTo", "weight":4,
        "target":{"kind":"Cylinder","x":2956.63,"z":4874.49,"r":4,"y_min":256,"y_max":257}
    }))?;
    let aim = r.g.with_memory(|m| bind(&r.s, m, &approach, None)).unwrap();
    let target = aim.steer_target(&r.s).unwrap();
    let heading = ((target[0] - r.s.pos[0]).atan2(target[2] - r.s.pos[2]) * 65536.
        / std::f32::consts::TAU)
        .round() as i32 as i16;
    // Offset the camera step on entry, then hold nearly straight
    // along the takeoff yaw to meet the lower wall at speed.
    for t in 0..21 {
        let (x, y, _) = exact_stick_for_yaw(
            if t == 0 { heading + 156 } else { r.s.yaw - 10 },
            r.s.cam_yaw,
            32.,
        );
        let b = match t {
            1..=4 => A,
            5 => A | B,
            18..=20 => A,
            _ => 0,
        };
        r.tick(GamePad::new(b, x, y))?;
    }
    assert_eq!(r.s.pos[1], 256.);
    // Re-solve the opening line from the guide's desired yaw and strength.
    for &p in &source[20351..20468] {
        if (20383..20406).contains(&r.s.frame) {
            // Keep the wall-kick yaw through the dive and roll out at first contact.
            let button = match r.s.frame {
                20383 | 20404 | 20405 => A,
                20384 => A | B,
                _ => 0,
            };
            let (x, y) = stick_for_yaw_and_mag(r.s.cam_yaw.wrapping_add(32301), r.s.cam_yaw, 32.);
            r.tick(GamePad::new(button, x, y))?;
            continue;
        }
        let (x, y) = match intended_yaw_for_stick(p.stick_x, p.stick_y, r.s.cam_yaw) {
            Some((yaw, 32.)) => {
                let (x, y, _) = exact_stick_for_yaw(yaw, r.s.cam_yaw, 32.);
                (x, y)
            }
            Some((yaw, mag)) => stick_for_yaw_and_mag(yaw, r.s.cam_yaw, mag),
            None => (0, 0),
        };
        let (x, y) = if intended_yaw_for_stick(x, y, r.s.cam_yaw)
            == intended_yaw_for_stick(p.stick_x, p.stick_y, r.s.cam_yaw)
        {
            (x, y)
        } else {
            (p.stick_x, p.stick_y)
        };
        r.tick(GamePad::new(p.button, x, y))?;
    }
    assert_eq!(r.s.pos[1], 2560.);
    let idle = f32::NAN;
    // Long jump past the Piranha Plant. Round the north face and
    // double jump from the freefall landing onto the rising board.
    r.play(&[
        (16, 180., 0),
        (1, 180., Z),
        (30, -170., A | Z),
        (3, 180., 0),
        (10, -107., 0),
        (16, -26., 0),
        (1, -32., 0),
        (15, -37., A),
    ])?;
    // Release A before contact so the early branch gets a real rising edge.
    r.play(&[(1, -37., 0)])?;
    let saved = r.g.save_state();
    let mut peak = r.s.pos[1];
    let mut early = r.s.clone();
    for f in 20562..=20585 {
        r.g.step_game(if f == 20562 {
            GamePad::new(A, 0, 0)
        } else {
            steer(&early, -32., A)
        })?;
        early = read_state(&r.g, f, true);
        peak = peak.max(early.pos[1]);
        assert_ne!(early.action, GRAB);
    }
    assert_eq!((peak, early.pos[1]), (3017., 2560.));
    r.g.load_state(&saved)?;

    assert_eq!(r.s.frame, 20561);
    let goal = Volume::cuboid([487., 3595., -1028.], [50., 11., 50.]);
    let before = r.s.clone();
    let lift = r.s.objects().iter().find(|o| o.slot == 99).unwrap();
    let board =
        r.g.with_memory(|m| {
            PlatformForecast::live(&r.s, m, lift, goal.center(), 1)?.coast_board(&r.s, m)
        })
        .expect("strict boarding");
    assert_eq!(lift.bhv_name(), "bhvCheckerboardPlatformSub");
    assert_eq!((board.quarter, board.clearance), (4, -0.583984375));
    println!("board {board:?}");
    let obj = r.g.with_memory(|m| bind(&r.s, m, &binding, None)).unwrap();
    let (_, policy) = obj.gen0_policies(&r.s).remove(0);
    let coast = policy.pad(std::slice::from_ref(&r.s), &[]);
    let forecast =
        PlatformForecast::conditioned(&mut r.g, r.s.frame, 99, goal.center(), 1, |_, _, _| coast)?;
    assert_eq!(forecast.aboard, [false, true]);
    assert_eq!(forecast.platform.at(1).unwrap().velocity, [0., 10., 0.]);
    r.tick(coast)?;
    assert_eq!(r.s.floor_obj, Some(99));
    assert!(lens.key(&r.s).iter().any(|&(_, field, _)| field == 0));
    assert_eq!((r.s.action, r.s.pos[1]), (0x04000472, 3007.));
    println!("boarding fv {}", r.s.forward_vel);
    assert!(dist(board.pos, r.s.pos) < 0.01);
    // Independently measure the pre-snap margin on the updated collision
    // partition with WASM horizontal velocity and pre-gravity vertical speed.
    let actual =
        r.g.with_memory(|m| {
            plan_bare_clip_board(
                m,
                99,
                before.pos,
                [[r.s.vel[0], before.vel[1], r.s.vel[2]]],
                Approach::Air,
            )
        })
        .unwrap();
    assert_eq!(
        (actual.quarter, actual.clearance),
        (board.quarter, board.clearance)
    );
    let opt = Options::elevator(&r.s).unwrap();
    // Compare optimistic envelopes, even granting the other moves their
    // preparation. None reaches the fortress on this support tick.
    for movement in [
        Move::Jump,
        Move::DoubleJump,
        Move::Sideflip,
        Move::Backflip,
        Move::Rollout,
    ] {
        assert!(
            forecast
                .departure(
                    &goal,
                    Options {
                        only_move: Some(movement),
                        ..opt
                    }
                )
                .is_none()
        );
    }
    let launch = forecast
        .departure(
            &goal,
            Options {
                landing: true,
                ..Options::default()
            },
        )
        .unwrap();
    println!("launch {launch:?}");
    assert_eq!((launch.t, launch.movement), (1, Move::TripleJump));
    let takeoff = policy.pad(std::slice::from_ref(&r.s), &[coast]);
    assert_eq!(takeoff.button, A);
    let mut flight = vec![before, r.s.clone()];
    let mut played = vec![coast];
    for _ in 0..23 {
        let pad = policy.pad(&flight, &played);
        r.tick(pad)?;
        played.push(pad);
        flight.push(r.s.clone());
    }
    let flight = &flight[1..];
    assert_eq!(flight[1].action, 0x01000882);
    assert_eq!(flight[1].pos[1], 3076.);
    assert_eq!(flight[18].pos[1], 3637.);
    assert!(goal.contains(r.s.pos));
    assert_eq!(r.s.frame, 20585);
    println!("arrival {:?}", r.s.pos);
    assert_eq!(r.s.pos[1], 3584.);
    assert!(!r.s.action_has(ACT_FLAG_AIR));
    r.play(&[(12, -22., 0), (22, 25., 0), (10, 0., 0), (23, idle, 0)])?;
    for _ in 0..18 {
        r.play(&[(1, idle, A), (3, idle, 0)])?;
    }
    // Tap through the introduction. Lure east and wait at the lip until
    // the slam commits, then jump out over the void and pound the head.
    r.play(&[(5, 50., 0)])?;
    let chase = r.s.frame;
    assert_eq!((chase, king(&r.s).action, king(&r.s).timer), (20729, 2, 0));
    r.play(&[
        (7, 50., 0),
        (17, 90., 0),
        (120, idle, 0),
        (6, 90., 0),
        (19, 90., A),
    ])?;
    assert_eq!(king(&r.s).action, 4);
    r.play(&[(1, idle, Z)])?;
    let mut hit = None;
    let mut rise = None;
    let mut grind = 0f32;
    let mut first_slide = None;
    while r.s.frame < 20939 {
        let pad = if r.s.frame < 20926 {
            GamePad::new(0, 0, 0)
        } else {
            steer(&r.s, 85., 0)
        };
        r.tick(pad)?;
        if r.s.frame == 20938 {
            // Fixed counterfactuals only. Neither branch feeds the export.
            let checkpoint = r.g.save_state();
            for takeoff in [20939, 20941] {
                r.g.load_state(&checkpoint)?;
                let mut other = r.s.clone();
                for f in 20939..=20964 {
                    let b = if f < takeoff {
                        0
                    } else if f == takeoff {
                        A
                    } else {
                        B
                    };
                    r.g.step_game(steer(&other, 85., b))?;
                    other = read_state(&r.g, f, true);
                    if other.has_star(2, 4) {
                        break;
                    }
                }
                println!(
                    "head jump {takeoff} -> {} stars at {}",
                    other.stars, other.frame
                );
                assert!(other.stars == 17 || other.frame > 20962);
            }
            r.g.load_state(&checkpoint)?;
        }
        let o = king(&r.s);
        if o.health == 2 {
            hit.get_or_insert(r.s.frame);
            if o.pitch_roll[0] < 0x4000 {
                rise.get_or_insert(r.s.frame);
            }
        }
        if r.s.action == 0x00840452 {
            assert_eq!(r.s.floor_obj, Some(52));
            first_slide.get_or_insert(r.s.frame);
            grind = grind.max(r.s.forward_vel);
        }
    }
    println!("hit {hit:?} rise {rise:?}");
    assert_eq!((hit, rise), (Some(20916), Some(20928)));
    assert_eq!(first_slide, Some(20935));
    assert_eq!(grind, 35.649734);
    let king_binding: BoundDirective =
        serde_json::from_value(lenses[0]["params"]["bound_directives"][0].clone())?;
    let king_obj =
        r.g.with_memory(|m| bind(&r.s, m, &king_binding, None))
            .unwrap();
    let (_, king_policy) = king_obj.gen0_policies(&r.s).remove(0);
    let jump = king_policy.pad(std::slice::from_ref(&r.s), &[]);
    assert_eq!(jump.button, A);

    println!("grind f{} {:?} fv {}", r.s.frame, r.s.pos, r.s.forward_vel);
    assert_eq!((r.s.floor_obj, r.s.action), (Some(52), 0x00840452));
    r.tick(jump)?;
    r.play(&[(1, 85., B)])?;
    assert_eq!(r.s.action, 0x0188088a);
    let mut rim = false;
    while r.s.stars == 17 && r.s.frame < 20970 {
        let [x, y, _] = r.s.pos;
        r.tick(steer(&r.s, 85., B))?;
        if x < 2624. && r.s.pos[0] >= 2624. {
            let h = y + (r.s.pos[1] - y) * (2624. - x) / (r.s.pos[0] - x);
            assert!(h > 4372.);
            println!("rim {h}");
            rim = true;
        }
    }
    assert!(rim);
    assert_eq!(r.s.frame, 20962);
    assert_eq!(r.s.frame - chase, 233);
    assert_eq!(ref_hit.unwrap() - ref_start.unwrap(), 247);
    println!("star {} {:x}", r.s.frame, r.s.course_stars[1]);
    assert_eq!((r.s.stars, r.s.course_stars[1]), (18, 0x5f));
    assert!(lens.key(&r.s).iter().all(|&(_, field, _)| field != 0));
    if let Ok(path) = std::env::var("WF_DOUBLE_ELEV_OUT") {
        venturi::archive::write_m64_pads(&path, &r.pads)?;
    }
    Ok(())
}
