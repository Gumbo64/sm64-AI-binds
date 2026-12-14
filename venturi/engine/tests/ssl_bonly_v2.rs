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
