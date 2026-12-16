use obrrt_core::{GamePad, Objective, buttons::B_BUTTON, read_state};
use obrrt_objectives::bonly::BOnly;
use rand::{SeedableRng, rngs::SmallRng};
use venturi::objective::Tree;

const ATLAS: &str = include_str!("../atlases/ssl_bonly_us.json");

fn legal(p: &GamePad) {
    assert_eq!((p.stick_x, p.stick_y), (0, 0));
    assert!(matches!(p.button, 0 | B_BUTTON));
}

#[test]
fn atlas() {
    let report = venturi::validate::validate_atlas_str("ssl_bonly_us.json", ATLAS);
    assert_eq!(report.errors, 0, "{:?}", report.findings);
    let tree = Tree::load(ATLAS).unwrap();
    assert_eq!(report.stage_count, 2);
    for lens in tree.insts.iter().skip(1) {
        if !lens.obj.is_group() {
            assert_eq!(lens.obj.pos_grid(), None);
        }
    }
}

#[test]
fn wait_and_tap() {
    let overlay = BOnly::WaitAndTap { wait: 9, pulse: 3, sleep_rng: false }
        .pad_overlay()
        .unwrap();
    let mut played = vec![];
    for i in 0..18 {
        let p = overlay.pad(&[], &played, GamePad::new(0xffff, -128, 127));
        legal(&p);
        assert_eq!(p.button == B_BUTTON, (9..12).contains(&i));
        played.push(p);
    }
}

fn stickless() -> venturi::config::Config {
    let mut cfg = venturi::config::Config::new(obrrt_core::noise::Variant::named("pink").unwrap());
    cfg.forbid_stick = true;
    cfg.buttons = obrrt_core::ButtonConstraints::new(0xbfff, 0).unwrap();
    cfg
}

#[test]
fn stickless_operators() {
    use venturi::inputs::Operator;
    let mut cfg = stickless();
    let mut bytes = b"SM64SAVE".to_vec();
    bytes.extend(1u32.to_le_bytes());
    bytes.extend([0u8; 24]);
    bytes.extend(16u64.to_le_bytes());
    bytes.extend([5u8; 16]);
    let save = sm64_binds::SaveState::from_bytes(bytes).unwrap();
    let mut archive = venturi::archive::Archive::new(&save, &save, vec![(0, 0, 0)], 0);
    let mut rng = SmallRng::seed_from_u64(42);
    for (busy, fit, expected) in [
        (true, 0., Operator::PressThrough),
        (false, 0., Operator::Noise),
        (false, 1., Operator::Fitted),
    ] {
        archive.cells[0].busy = busy;
        cfg.fit_prob = fit;
        let (op, pads) = venturi::search::plan(&archive, &cfg, 0, &mut rng);
        assert_eq!(op, expected);
        assert!(!pads.is_empty());
        pads.iter().for_each(legal);
        if !busy {
            assert!(pads.iter().any(|p| p.button == B_BUTTON));
            assert!(pads.iter().any(|p| p.button == 0));
        }
    }
    for bits in 0..=u16::MAX {
        let p = cfg.constrain(GamePad::new(bits, 127, -128));
        legal(&p);
        assert_eq!(p.button, bits & B_BUTTON);
    }
}

#[test]
fn live_punch_advance() -> anyhow::Result<()> {
    let rom = std::env::var("VENTURI_US_ROM")
        .unwrap_or_else(|_| "/workspaces/sm64-combined/sm64-binds/baserom.us.z64".into());
    let seed = std::env::var("SSL_BONLY_SEED").unwrap_or_else(|_| {
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ssl_bonly/us_ssl_act1_gt68543.m64"
            .into()
    });
    if !std::path::Path::new(&rom).is_file() || !std::path::Path::new(&seed).is_file() {
        eprintln!("Skipping live replay without VENTURI_US_ROM and SSL_BONLY_SEED");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let pads = venturi::util::load_m64(&seed)?;
    for &p in &pads {
        game.step_game(p)?;
    }
    let mut f = pads.len() as u32;
    let spawn = read_state(&game, f, true);
    assert_eq!((spawn.zone(), spawn.act, spawn.yaw), ((8, 1), 1, 16384));
    for _ in 0..60 {
        game.step_game(GamePad::default())?;
        f += 1;
    }
    let start = read_state(&game, f, true);
    eprintln!(
        "settled {:?} normal {:?} action {:x}",
        start.pos, start.floor_normal, start.action
    );
    let tree = Tree::load(ATLAS)?;
    // Vary only copies of the state reader output. No emulator writes.
    for area in [1, 2] {
        let mut sample = start.clone();
        sample.area = area;
        let keys: std::collections::HashSet<_> = (0..8)
            .map(|i| {
                sample.yaw = (i * 8192 + 4096) as i16;
                tree.key(&sample)
            })
            .collect();
        assert_eq!(keys.len(), 8);
        sample.coins = 3;
        let three = tree.key(&sample);
        sample.coins = 5;
        assert_eq!(tree.key(&sample), three);
        sample.coins = 6;
        assert_ne!(tree.key(&sample), three);
    }
    let mut rng = SmallRng::seed_from_u64(9);
    let choices =
        venturi::ga::eligible_focused(&start, &mut rng, None, Some(&tree), true, false, true);
    let kinds: Vec<_> = choices.iter().map(|(o, _)| o.kind()).collect();
    assert_eq!(kinds, ["BOnly::PunchAdvance", "BOnly::WaitAndTap"]);
    let save = game.save_state();
    let mut worker = obrrt_search::ga::Worker::new(&generator)?;
    let cfg = stickless();
    worker.buttons = cfg.buttons;
    for (obj, _) in choices {
        let result = worker.attempt(&[obj.as_ref()], &start, &save, &mut rng, cfg.ga.params)?;
        let inputs = &result.segments[0].inputs;
        assert!(!inputs.is_empty());
        inputs.iter().for_each(legal);
    }
    let directive = BOnly::PunchAdvance {
        idle_gap: 2, quicksand_wait: 0, cubby_drift: false,
        throw_on_hold: false, kick_burst: false, horizon: 240,
    };
    let (limit, policy) = directive.gen0_policies(&start).pop().unwrap();
    let mut states = vec![start.clone()];
    let mut played = vec![];
    for _ in 0..limit {
        let p = policy.pad(&states, &played);
        legal(&p);
        game.step_game(p)?;
        f += 1;
        states.push(read_state(&game, f, false));
        played.push(p);
    }
    let end = read_state(&game, f, false);
    eprintln!("end {:?} normal {:?}", end.pos, end.floor_normal);
    assert_eq!(end.zone(), (8, 1));
    assert!(end.pos[0] > start.pos[0] + 100.);
    Ok(())
}
