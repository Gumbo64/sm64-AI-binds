use obrrt_core::{GamePad, Objective, buttons::B_BUTTON};
use obrrt_objectives::bonly::BOnly;
use rand::{SeedableRng, rngs::SmallRng};
use venturi::objective::Tree;

const ATLAS: &str = include_str!("../atlases/ssl_bonly_us.json");

fn legal(p: &GamePad) {
    assert_eq!((p.stick_x, p.stick_y), (0, 0));
    assert!(matches!(p.button, 0 | B_BUTTON));
}

#[test]
fn atlas_v2_validates() {
    let report = venturi::validate::validate_atlas_str("ssl_bonly_us.json", ATLAS);
    assert_eq!(report.errors, 0, "{:?}", report.findings);
    assert_eq!(report.stage_count, 2);
    let tree = Tree::load(ATLAS).unwrap();
    for lens in tree.insts.iter().skip(1) {
        if !lens.obj.is_group() {
            assert_eq!(lens.obj.pos_grid(), None);
        }
    }
}

#[test]
fn atlas_v2_coin_step_3_in_json() {
    let atlas: serde_json::Value = serde_json::from_str(ATLAS).unwrap();
    let course_ssl = &atlas["atlas"]["children"][0];
    assert_eq!(course_ssl["params"]["coin_step"], 3);
    assert_eq!(course_ssl["params"]["key_coins"], true);
    let pyramid = &atlas["atlas"]["children"][1];
    assert_eq!(pyramid["params"]["coin_step"], 3);
}

#[test]
fn atlas_v2_yaw_16_sectors() {
    let tree = Tree::load(ATLAS).unwrap();
    let base = {
        let mut s = obrrt_core::St::default();
        s.level = 8;
        s.area = 1;
        s.action = 0x0C40_0201;
        s.pos = [1000.0, 38.0, 5000.0];
        s
    };
    let keys: std::collections::HashSet<_> = (0..16)
        .map(|i| {
            let mut s = base.clone();
            s.yaw = (i * 4096 + 2048) as i16;
            tree.key(&s)
        })
        .collect();
    assert_eq!(keys.len(), 16, "16 yaw sectors expected");
}

#[test]
fn punch_advance_action_aware() {
    let pa = BOnly::PunchAdvance {
        idle_gap: 4,
        quicksand_wait: 10,
        cubby_drift: false,
        throw_on_hold: true,
        kick_burst: false,
        horizon: 240,
    };
    let overlay = pa.pad_overlay().unwrap();

    let make_st = |action: u32| {
        let mut s = obrrt_core::St::default();
        s.action = action;
        s
    };

    let genome_b = GamePad::new(B_BUTTON, 0, 0);
    let genome_0 = GamePad::new(0, 0, 0);

    // On ACT_IDLE with no prior B: should press B
    let idle_st = make_st(0x0C40_0201);
    let p = overlay.pad(&[idle_st.clone()], &[], genome_b);
    legal(&p);
    assert_eq!(p.button, B_BUTTON, "should press B on ACT_IDLE");

    // Genome has no B: should NOT press
    let p = overlay.pad(&[idle_st.clone()], &[], genome_0);
    legal(&p);
    assert_eq!(p.button, 0, "genome says no B");

    // On ACT_PUNCHING (0x03800320): should NOT press B
    let punch_st = make_st(0x0380_0320);
    let p = overlay.pad(&[punch_st.clone()], &[], genome_b);
    legal(&p);
    assert_eq!(p.button, 0, "should not press B during ACT_PUNCHING");

    // On ACT_HOLD_IDLE with throw_on_hold=true: should press B
    let hold_st = make_st(0x0800_0207);
    let p = overlay.pad(&[hold_st.clone()], &[], genome_b);
    legal(&p);
    assert_eq!(p.button, B_BUTTON, "should press B on ACT_HOLD_IDLE (throw)");

    // On ACT_IN_QUICKSAND: needs idle_gap elapsed
    let qs_st = make_st(0x0002_020D);
    let played_short: Vec<GamePad> = (0..5).map(|_| GamePad::new(0, 0, 0)).collect();
    let p = overlay.pad(&[qs_st.clone()], &played_short, genome_b);
    legal(&p);
    // quicksand_wait=10, since_b=5 < 10, should NOT press
    assert_eq!(p.button, 0, "quicksand wait not elapsed");

    let played_long: Vec<GamePad> = (0..12).map(|_| GamePad::new(0, 0, 0)).collect();
    let p = overlay.pad(&[qs_st.clone()], &played_long, genome_b);
    legal(&p);
    assert_eq!(p.button, B_BUTTON, "quicksand wait elapsed");

    // On ACT_SLEEPING: should press B (after idle_gap)
    let sleep_st = make_st(0x0C00_0203);
    let played_gap: Vec<GamePad> = (0..6).map(|_| GamePad::new(0, 0, 0)).collect();
    let p = overlay.pad(&[sleep_st.clone()], &played_gap, genome_b);
    legal(&p);
    assert_eq!(p.button, B_BUTTON, "should wake from sleep with B");
}

#[test]
fn wait_and_tap_sleep_rng() {
    let wt = BOnly::WaitAndTap { wait: 200, pulse: 3, sleep_rng: true };
    let overlay = wt.pad_overlay().unwrap();
    let mut played = vec![];
    for i in 0..210 {
        let p = overlay.pad(&[], &played, GamePad::new(0xffff, -128, 127));
        legal(&p);
        if i < 200 {
            assert_eq!(p.button, 0, "should wait at frame {i}");
        } else if i < 203 {
            assert_eq!(p.button, B_BUTTON, "should pulse at frame {i}");
        } else {
            assert_eq!(p.button, 0, "pulse over at frame {i}");
        }
        played.push(p);
    }
}

#[test]
fn punch_advance_no_double_press() {
    let pa = BOnly::PunchAdvance {
        idle_gap: 0,
        quicksand_wait: 0,
        cubby_drift: false,
        throw_on_hold: false,
        kick_burst: false,
        horizon: 240,
    };
    let overlay = pa.pad_overlay().unwrap();
    let idle_st = {
        let mut s = obrrt_core::St::default();
        s.action = 0x0C40_0201;
        s
    };
    let genome_b = GamePad::new(B_BUTTON, 0, 0);
    let mut played = vec![];
    let mut consecutive_b = 0u32;
    for _ in 0..30 {
        let p = overlay.pad(&[idle_st.clone()], &played, genome_b);
        legal(&p);
        if p.button == B_BUTTON {
            consecutive_b += 1;
        } else {
            consecutive_b = 0;
        }
        assert!(consecutive_b <= 1, "never 2 consecutive B presses");
        played.push(p);
    }
}

#[test]
fn generate_legality() {
    let mut rng = SmallRng::seed_from_u64(42);
    for _ in 0..20 {
        let objs = obrrt_objectives::bonly::generate(&mut rng);
        assert_eq!(objs[0].kind(), "BOnly::PunchAdvance");
        assert_eq!(objs[1].kind(), "BOnly::WaitAndTap");
    }
}

#[test]
fn bonly_state_lane_validates() {
    let report = venturi::validate::validate_atlas_str("ssl_bonly_us.json", ATLAS);
    assert_eq!(report.errors, 0, "{:?}", report.findings);
    let tree = Tree::load(ATLAS).unwrap();
    for lens in tree.insts.iter().skip(1) {
        if !lens.obj.is_group() {
            assert_eq!(lens.obj.pos_grid(), None, "lens {} has spatial grid", lens.kind);
        }
    }
}

#[test]
fn bonly_state_lane_emits_action_tiers() {
    let tree = Tree::load(ATLAS).unwrap();
    let has_state = |s: &obrrt_core::St| {
        tree.key(s).iter().find(|e| e.0 > 0).and_then(|_| {
            tree.key(s).iter().filter(|e| e.0 > 0).find_map(|&(id, f, v)| {
                let inst = &tree.insts[id as usize];
                (inst.kind == "BOnlyStateLane" && f == 0).then_some(v)
            })
        })
    };

    let mut base = obrrt_core::St::default();
    base.level = 8;
    base.area = 1;
    base.pos = [1000.0, 38.0, 5000.0];

    base.action = 0x0C40_0201; // ACT_IDLE — silent
    assert_eq!(has_state(&base), None);

    base.action = 0x0000_08AE; // ACT_CRAZY_BOX_BOUNCE
    assert_eq!(has_state(&base), Some(1));

    base.action = 0x0002_0449; // ACT_BURNING_GROUND
    assert_eq!(has_state(&base), Some(2));

    base.action = 0x1080_08A4; // ACT_TWIRLING
    assert_eq!(has_state(&base), Some(3));

    base.action = 0x0800_0207; // ACT_HOLD_IDLE
    assert_eq!(has_state(&base), Some(4));

    base.action = 0x0002_0462; // ACT_BACKWARD_GROUND_KB
    assert_eq!(has_state(&base), Some(5));

    base.action = 0x0002_020D; // ACT_IN_QUICKSAND
    assert_eq!(has_state(&base), Some(6));

    // Outside L8A1: silent
    base.level = 9;
    base.action = 0x0000_08AE;
    assert_eq!(has_state(&base), None);

    // After SSL:2 collected: silent via gate
    base.level = 8;
    base.area = 1;
    base.action = 0x0000_08AE;
    base.course_stars[7] = 0x02; // SSL star 2 (bit 1)
    assert_eq!(has_state(&base), None);
}

#[test]
fn live_desert_traversal() -> anyhow::Result<()> {
    let rom = std::env::var("VENTURI_US_ROM")
        .unwrap_or_else(|_| "/workspaces/sm64-combined/sm64-binds/baserom.us.z64".into());
    let seed = std::env::var("SSL_BONLY_V2_SEED").unwrap_or_else(|_| {
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64"
            .into()
    });
    if !std::path::Path::new(&rom).is_file() || !std::path::Path::new(&seed).is_file() {
        eprintln!("Skipping live_desert_traversal without VENTURI_US_ROM and SSL_BONLY_V2_SEED");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let pads = venturi::util::load_m64(&seed)?;
    for &p in &pads {
        game.step_game(p)?;
    }
    let mut f = pads.len() as u32;
    let spawn = obrrt_core::read_state(&game, f, true);
    eprintln!(
        "spawn action={:#x} pos={:?} zone={:?}",
        spawn.action, spawn.pos, spawn.zone()
    );
    assert_eq!(spawn.zone(), (8, 1), "must be in SSL exterior");
    assert_eq!(spawn.act, 2, "must be act 2");
    let start_pos = spawn.pos;

    // Drive 2-3 consecutive PunchAdvance rollouts through SPAWN_NO_SPIN_AIRBORNE
    // landing, proving the 6-cell stall is fixed.
    let mut total_b = 0u32;
    let mut total_frames = 0u32;
    let mut cur_state = spawn.clone();
    for rollout in 0..3 {
        let directive = BOnly::PunchAdvance {
            idle_gap: 2,
            quicksand_wait: 0,
            cubby_drift: false,
            throw_on_hold: false,
            kick_burst: false,
            horizon: 200,
        };
        let (limit, policy) = directive.gen0_policies(&cur_state).pop().unwrap();
        assert!(limit >= 150, "horizon must be >= 150, got {limit}");
        let mut states = vec![cur_state.clone()];
        let mut played = vec![];
        for _ in 0..limit {
            let p = policy.pad(&states, &played);
            legal(&p);
            if p.button == B_BUTTON {
                total_b += 1;
            }
            game.step_game(p)?;
            f += 1;
            total_frames += 1;
            states.push(obrrt_core::read_state(&game, f, false));
            played.push(p);
        }
        cur_state = obrrt_core::read_state(&game, f, true);
        let dx = cur_state.pos[0] - start_pos[0];
        let dz = cur_state.pos[2] - start_pos[2];
        let disp = (dx * dx + dz * dz).sqrt();
        eprintln!(
            "rollout {rollout} end={:?} disp={disp:.1}u b={total_b} frames={total_frames}",
            cur_state.pos
        );
    }

    let end = &cur_state;
    let dx = end.pos[0] - start_pos[0];
    let dz = end.pos[2] - start_pos[2];
    let displacement = (dx * dx + dz * dz).sqrt();
    eprintln!(
        "total displacement={displacement:.1}u b_presses={total_b} frames={total_frames}"
    );

    assert_eq!(end.zone(), (8, 1), "must stay in SSL exterior");
    assert!(
        displacement >= 500.0,
        "displacement {displacement:.1}u must be >= 500u to prove cell traversal"
    );
    let start_cell_x = (start_pos[0] / 256.0).floor() as i32;
    let end_cell_x = (end.pos[0] / 256.0).floor() as i32;
    let start_cell_z = (start_pos[2] / 256.0).floor() as i32;
    let end_cell_z = (end.pos[2] / 256.0).floor() as i32;
    let cells_x = (end_cell_x - start_cell_x).unsigned_abs();
    let cells_z = (end_cell_z - start_cell_z).unsigned_abs();
    let cells_crossed = cells_x.max(cells_z);
    assert!(
        cells_crossed >= 2,
        "must cross >= 2 spatial cells of 256u, crossed {cells_crossed} (x={cells_x} z={cells_z})"
    );
    assert!(total_b >= 10, "must press B multiple times, only pressed {total_b}");
    Ok(())
}
