//! The policy reader's named globals on JP (sense/fields_jp.tsv): boot the JP
//! ROM to the castle grounds and read Mario through `gMarioState...` paths,
//! against core's reads (core/src/layout/jp.rs). JP only: one game version
//! per process. Skipped without baserom.jp.z64 in the repository root.

use obrrt_core::buttons::{A_BUTTON, START_BUTTON};
use obrrt_core::{GamePad, Version, read_state};
use obrrt_policy::sense::reader::{FieldSet, Value};

#[test]
fn jp_reader_globals_match_core() {
    let rom = concat!(env!("CARGO_MANIFEST_DIR"), "/../../baserom.jp.z64");
    if !std::path::Path::new(rom).exists() {
        eprintln!("skipped: no baserom.jp.z64");
        return;
    }
    let gen_ = obrrt_core::version::generator(rom).unwrap();
    assert_eq!(obrrt_core::version::current(), Version::Jp);
    let mut game = gen_.create_game().unwrap();
    // obrrt2's boot (run/src/main.rs), then a little running so the values move.
    let mut frame = 0u32;
    for i in 0..1800 {
        let mut b = 0;
        if (150..160).contains(&i) || (200..300).contains(&i) {
            b = START_BUTTON;
        }
        if i % 2 == 0 && i < 1680 {
            b = A_BUTTON;
        }
        let stick = if i >= 1760 { 80 } else { 0 };
        game.step_game(GamePad::new(b, 0, stick)).unwrap();
        frame += 1;
    }
    obrrt_core::check_layout(&game).unwrap();
    let st = read_state(&game, frame, true);
    assert_eq!(st.level, 16, "castle grounds");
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
    ];
    let fs = FieldSet::parse(&names).unwrap();
    let mut v = Vec::new();
    game.with_memory(|m| fs.fetch_values(m, &st, &mut v));
    for (n, x) in names.iter().zip(&v) {
        eprintln!("{n} = {x:?}");
    }
    let f = |i: usize| v[i].f32();
    assert_eq!([f(0), f(1), f(2)], st.pos);
    assert_eq!(v[3], Value::I(st.action as i64));
    assert_eq!(v[4], Value::I(st.health as i64));
    assert_eq!(v[5], Value::I(st.lives as i64));
    assert_eq!(f(6), st.forward_vel);
    assert!(st.forward_vel > 0.0, "running ({})", st.forward_vel);
    assert_eq!(v[7], Value::I(st.yaw as i64));
    assert_eq!(v[8], Value::I(16));
    assert_eq!(v[9], Value::I(st.cam_yaw as i64));
    assert!((f(10) - st.pos[0]).abs() < 100.0, "Mario's object near Mario");
    // The `gMarioState` pointer global (.data; a path's `gMarioState` is the
    // alias) holds gMarioStates' address (.bss) on JP too.
    let ptr = obrrt_policy::sense::reader::table().globals["gMarioState"].addr;
    let held = game.with_memory(|m| u32::from_le_bytes(m[ptr..ptr + 4].try_into().unwrap()));
    eprintln!("gMarioState at {ptr:#x} holds {held:#x}");
    assert_eq!(held, obrrt_core::layout::addrs().gMarioStates);
}
