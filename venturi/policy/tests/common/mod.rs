//! Shared by the per-version reader tests (one test binary per version: the
//! memory layout is one per process): boot `v`'s ROM to the castle grounds,
//! run and turn, then read Mario, the HUD and Lakitu through the
//! policy reader's named globals and check them against core's layout reads.

use obrrt_core::buttons::{A_BUTTON, L_CBUTTONS, START_BUTTON};
use obrrt_core::{GamePad, Version, read_state};
use obrrt_policy::sense::reader::{FieldSet, Value};

pub fn reader_globals_match_core(v: Version) {
    let rom = format!("{}/../../baserom.{}.z64", env!("CARGO_MANIFEST_DIR"), v.as_str());
    if !std::path::Path::new(&rom).exists() {
        eprintln!("skipped: no baserom.{}.z64", v.as_str());
        return;
    }
    let gen_ = obrrt_core::version::generator(&rom).unwrap();
    assert_eq!(obrrt_core::version::current(), v);
    let mut game = gen_.create_game().unwrap();
    // obrrt2's boot (run/src/main.rs), the camera turned (C-left) and a run.
    let mut frame = 0u32;
    for i in 0..1840 {
        let mut b = 0;
        if (150..160).contains(&i) || (200..300).contains(&i) {
            b = START_BUTTON;
        }
        if i % 2 == 0 && i < 1680 {
            b = A_BUTTON;
        }
        if (1700..1706).contains(&i) {
            b = L_CBUTTONS;
        }
        // Forward, then right: the camera swings round behind Mario.
        let stick = if i >= 1780 { if i >= 1800 { (80, 40) } else { (0, 80) } } else { (0, 0) };
        game.step_game(GamePad::new(b, stick.0, stick.1)).unwrap();
        frame += 1;
    }
    obrrt_core::check_layout(&game).unwrap();
    let st = read_state(&game, frame, true);
    assert_eq!(st.level, 16, "{v}: castle grounds");
    let names = [
        "gMarioState.pos[0]",
        "gMarioState.pos[1]",
        "gMarioState.pos[2]",
        "gMarioState.action",
        "gMarioState.health",
        "gMarioState.numLives",
        "gMarioStates[0].forwardVel",
        "gMarioState.faceAngle[1]",
        "gCurrLevelNum",
        "gLakituState.yaw",
        "mario_obj.oPosX",
        "gHudDisplay.lives",
        "gHudDisplay.coins",
        "gHudDisplay.stars",
        "gHudDisplay.wedges",
        "gMarioState.numStars",
        "gMarioState.numCoins",
    ];
    let fs = FieldSet::parse(&names).unwrap();
    let mut x = Vec::new();
    game.with_memory(|m| fs.fetch_values(m, &st, &mut x));
    for (n, val) in names.iter().zip(&x) {
        eprintln!("{v} {n} = {val:?}");
    }
    let f = |i: usize| x[i].f32();
    let i = |k: i64| Value::I(k);
    assert_eq!([f(0), f(1), f(2)], st.pos, "{v}: position");
    assert_eq!(x[3], i(st.action as i64), "{v}: action");
    assert_eq!(x[4], i(st.health as i64), "{v}: health");
    assert_eq!(x[5], i(st.lives as i64), "{v}: lives");
    assert_eq!(f(6), st.forward_vel, "{v}: forward speed");
    assert!(st.forward_vel > 0.0, "{v}: running ({})", st.forward_vel);
    assert_eq!(x[7], i(st.yaw as i64), "{v}: yaw");
    assert_eq!(x[8], i(16), "{v}: level");
    assert_eq!(x[9], i(st.cam_yaw as i64), "{v}: camera yaw");
    assert_ne!(st.cam_yaw, 0, "{v}: the camera turned");
    assert!((f(10) - st.pos[0]).abs() < 100.0, "{v}: Mario's object near Mario");
    // The HUD shows the counters (at rest on the grounds: no counting up).
    assert_eq!(x[11], i(st.lives as i64), "{v}: HUD lives");
    assert_eq!(x[12], i(st.coins as i64), "{v}: HUD coins");
    assert_eq!(x[13], i(st.stars as i64), "{v}: HUD stars");
    assert_eq!(x[14], i((st.health >> 8) as i64), "{v}: HUD wedges");
    assert_eq!(x[15], i(st.stars as i64), "{v}: stars");
    assert_eq!(x[16], i(st.coins as i64), "{v}: coins");
    // The `gMarioState` pointer global (.data; a path's `gMarioState` is the
    // alias) holds gMarioStates' address (.bss).
    let ptr = obrrt_policy::sense::reader::table().globals["gMarioState"].addr;
    let held = game.with_memory(|m| u32::from_le_bytes(m[ptr..ptr + 4].try_into().unwrap()));
    eprintln!("{v} gMarioState at {ptr:#x} holds {held:#x}");
    assert_eq!(held, obrrt_core::layout::addrs().gMarioStates);
    // Every named global the reader has for this version is where core's
    // layout puts it, for the globals both know.
    let a = obrrt_core::layout::addrs();
    let g = |n: &str| obrrt_policy::sense::reader::table().globals[n].addr as u32;
    for (n, addr) in [
        ("gMarioStates", a.gMarioStates),
        ("gObjectPool", a.gObjectPool),
        ("gHudDisplay", a.gHudDisplay),
        ("gLakituState", a.gLakituState),
        ("gCamera", a.gCamera),
        ("gGlobalTimer", a.gGlobalTimer),
        ("gCurrLevelNum", a.gCurrLevelNum),
        ("gRandomSeed16", a.gRandomSeed16),
    ] {
        assert_eq!(g(n), addr, "{v}: {n}");
    }
}
