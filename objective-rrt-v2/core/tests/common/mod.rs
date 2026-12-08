//! Shared by the per-version layout tests (one test binary per version: the
//! memory layout is one per process).

use obrrt_core::buttons::{A_BUTTON, START_BUTTON};
use obrrt_core::layout::*;
use obrrt_core::{GamePad, St, Version, check_layout, read_state};
use sm64_binds::SM64Game;

/// The ROM for `v` in the repository root, if it is there (tests skip
/// without it).
pub fn rom(v: Version) -> Option<String> {
    let p = format!("{}/../../baserom.{}.z64", env!("CARGO_MANIFEST_DIR"), v.as_str());
    std::path::Path::new(&p).exists().then_some(p)
}

/// obrrt2's boot (run/src/main.rs): A on even frames, Start at 150-160 and
/// 200-300, for 1680 frames; then idle until Mario stands still.
fn boot(game: &mut SM64Game) -> St {
    let mut frame = 0u32;
    for i in 0..1680 {
        let mut b = 0;
        if (150..160).contains(&i) || (200..300).contains(&i) {
            b = START_BUTTON;
        }
        if i % 2 == 0 {
            b = A_BUTTON;
        }
        game.step_game(GamePad::new(b, 0, 0)).unwrap();
        frame += 1;
    }
    idle_until_still(game, frame, false)
}

/// Steps until Mario has stood still for 10 frames in control, pressing A on
/// alternate frames while he isn't in control (`press_a`: the act selector).
fn idle_until_still(game: &mut SM64Game, mut frame: u32, press_a: bool) -> St {
    let mut st = read_state(game, frame, false);
    let mut still = 0;
    while still < 10 || !st.controllable() {
        let before = st.pos;
        let b = if press_a && !st.controllable() && frame % 2 == 0 { A_BUTTON } else { 0 };
        game.step_game(GamePad::new(b, 0, 0)).unwrap();
        frame += 1;
        st = read_state(game, frame, false);
        still = if st.pos == before { still + 1 } else { 0 };
        assert!(frame < 20_000, "Mario didn't stand still (level {} action {:#x})", st.level, st.action);
    }
    st
}

fn write(game: &mut SM64Game, addr: usize, bytes: &[u8]) {
    let (store, _, memory) = game.wasm_parts();
    memory.view(store).write(addr as u64, bytes).unwrap();
}

/// Warps to `level` area 1 by node `node` the way `initiate_warp` +
/// `play_mode_change_level` do (level_update.c): sWarpDest set,
/// sCurrPlayMode = PLAY_MODE_CHANGE_LEVEL, sTransitionTimer 0.
fn warp(game: &mut SM64Game, level: u8, node: u8) {
    let a = addrs();
    write(game, a.sWarpDest as usize, &[1, level, 1, node, 0, 0, 0, 0]);
    write(game, a.sTransitionTimer as usize, &0i16.to_le_bytes());
    write(game, a.sCurrPlayMode as usize, &4i16.to_le_bytes());
}

/// Boots `v`'s ROM to the castle grounds, warps into Bob-omb Battlefield and
/// checks what the layout reads there. Returns the BoB state (with objects).
pub fn boot_into_bob(v: Version) -> Option<St> {
    let Some(path) = rom(v) else {
        eprintln!("skipped: no baserom.{}.z64", v.as_str());
        return None;
    };
    let gen_ = obrrt_core::version::generator(&path).unwrap();
    assert_eq!(obrrt_core::version::current(), v);
    let mut game = gen_.create_game().unwrap();
    let grounds = boot(&mut game);
    check_layout(&game).unwrap();
    assert_eq!(grounds.level as u32, LEVEL_CASTLE_GROUNDS, "{v}: boot ends on the castle grounds");
    assert_eq!((grounds.stars, grounds.keys, grounds.coins), (0, 0, 0));
    assert_eq!(grounds.health, 0x880, "{v}: full health");
    assert!(grounds.controllable(), "{v}: in control on the grounds (action {:#x})", grounds.action);
    eprintln!("{v} grounds: frame {} pos {:?} action {:#x} lives {} cam_yaw {}", grounds.frame, grounds.pos, grounds.action, grounds.lives, grounds.cam_yaw);

    // Into BoB by the painting's entry node (0x0A, levels/bob/script.c); A
    // picks act 1 at the act selector.
    warp(&mut game, LEVEL_BOB as u8, 0x0A);
    let bob = idle_until_still(&mut game, grounds.frame, true);
    check_layout(&game).unwrap();
    let st = read_state(&game, bob.frame, true);
    eprintln!(
        "{v} BoB: frame {} level {} area {} course {} pos {:?} action {:#x} stars {} coins {} health {:#x} objects {}",
        st.frame, st.level, st.area, st.course, st.pos, st.action, st.stars, st.coins, st.health, st.objects().len()
    );
    assert_eq!((st.level as u32, st.area, st.course), (LEVEL_BOB, 1, 1), "{v}: in BoB");
    assert_eq!(st.action, ACT_IDLE);
    assert_eq!(st.stars, 0);
    assert!(st.pos.iter().all(|x| x.is_finite() && x.abs() < 8192.0), "{v}: position {:?}", st.pos);
    // BoB's painting entry (levels/bob/script.c: warp node 0x0A's object at
    // (-6558, 1000, 6464)); Mario lands below it.
    assert!(st.dist([-6558.0, st.pos[1], 6464.0]) < 300.0, "{v}: BoB entry at {:?}", st.pos);
    assert!((st.floor_y - st.pos[1]).abs() < 1.0, "{v}: standing on the floor ({} vs {})", st.floor_y, st.pos[1]);
    // The object pool: every object's behaviour is a known script, and BoB's
    // landmarks are there.
    let objs = st.objects();
    assert!(objs.len() > 50, "{v}: {} objects", objs.len());
    for o in objs.iter() {
        assert!(obrrt_core::bhv_name(o.bhv).is_some(), "{v}: object in slot {} runs unknown script {:#x}", o.slot, o.bhv);
    }
    for name in ["bhvKingBobomb", "bhvChainChomp", "bhvBobomb", "bhvRedCoin", "bhvBobombBuddy"] {
        assert!(objs.iter().any(|o| o.bhv_name() == name), "{v}: no {name} in BoB");
    }
    let king = objs.iter().find(|o| o.bhv_name() == "bhvKingBobomb").unwrap();
    eprintln!("{v} King Bob-omb: slot {} pos {:?} health {} action {}", king.slot, king.pos, king.health, king.action);
    assert!(king.pos[1] > 2500.0, "{v}: King Bob-omb on the mountain ({:?})", king.pos);
    assert!(!st.holding);
    let body = addrs().gBodyStates as usize;
    assert_eq!(
        game.with_memory(|memory| u32::from_le_bytes(
            memory[addrs().gMarioStates as usize + MARIO_marioBodyState..][..4]
                .try_into().unwrap()
        )),
        body as u32
    );
    // Diagnostic writes exercise the two independent snapshot fields.
    let marker = [23_f32, -456., 789.];
    for (i, value) in marker.into_iter().enumerate() {
        write(&mut game, body + BODY_heldObjLastPosition + 4 * i, &value.to_le_bytes());
    }
    let held = addrs().gObjectPool + u32::from(king.slot) * OBJECT_SIZE as u32;
    write(&mut game, addrs().gMarioStates as usize + MARIO_heldObj, &held.to_le_bytes());
    let snapshot = read_state(&game, st.frame, false);
    assert!(snapshot.holding);
    assert_eq!(snapshot.holp, marker);
    warp(&mut game, LEVEL_CASTLE_GROUNDS as u8, 0x04);
    let next_zone = idle_until_still(&mut game, st.frame, false);
    assert_eq!(next_zone.level as u32, LEVEL_CASTLE_GROUNDS);
    assert!(!next_zone.holding);
    assert_eq!(next_zone.holp, marker);
    Some(st)
}
