//! BitFS 0xA v28 tests (`Tech::SquishCancel` 3-phase Freefall-Inward-Stomp &
//! `Inverse::EnemyLure` Pyramid 1 suppression):
//! 1. `bitfs_0xa_jp.json` passes `validate_atlas_str` cleanly and mentions `v28`.
//! 2. `Course_BitFS.directive_rules` zeroes `Inverse::EnemyLure` inside the
//!    Pyramid 1 box while keeping Track 85 / Upper Deck `EnemyLure` at `18.0`,
//!    and `venturi::bindings::objectives_from_mem` skips `0.0`-weighted bindings
//!    BEFORE calling `bind_for_search` (`0` wasted attempts/rejects on `v27` f=6062).
//! 3. `SquishCancel` v28 invariants (`off_rim_bully_dx = 259 - 395*(|nx|-0.38)`,
//!    no direct `B` dive into Bully 27 when `d_bully <= 130`, zero-button
//!    `ACT_FREEFALL` Phase 3 stomp, midair `ACT_SQUISHED` over lava stays alive).
//! 4. Zero-RAM-edit, zero-A live JP WASM trace on `v27_bitfs_0xa_steep_west_rim_jp.m64`
//!    (`f=6062`) & `v16_bitfs_0xa_live_seed_6000_jp.m64` (`f=6000`): proves the real
//!    compiled `SquishCancel` overlay executes Phase 1 -> uphill `ACT_DIVE` ->
//!    `ACT_DIVE_SLIDE` -> `ACT_FREEFALL (0x0100088C)` across the raised East rim
//!    with 0 direct `ACT_DIVE` Bully hits and 0 A-presses.
//! 5. Live JP WASM proof from `v27` (`f=6062`) with Pyramid 1 steep tilt + standing
//!    live Bully 27 (`oAction = 1`) at `off_rim_bully_dx(nx)` driven by the real
//!    compiled `SquishCancel` overlay in `ACT_FREEFALL`: triggers `invincTimer = 0`
//!    stomp -> live `ACT_SQUISHED (0x00020339)` -> `4.132x` (`192.0 u/f`) `ACT_IDLE`
//!    release -> `ACT_FREEFALL_LAND (0x04000471)` (`0` damage, `0` A), PLUS live
//!    WASM verification of the `ACT_DIVE -> ACT_BACKWARD_AIR_KB` contrast,
//!    `update_air_without_turn` (`0/f` yaw in `ACT_FREEFALL`), and `bully_backup_check`
//!    explaining why 0-RAM-edit `v27` cannot bring Bully off-rim without knockdown.
use std::path::{Path, PathBuf};
use std::sync::Arc;

use objective_scattershot::objective::Tree;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{
    ACT_FLAG_AIR, MARIO_action, MARIO_faceAngle, MARIO_forwardVel, MARIO_invincTimer,
    MARIO_marioObj, MARIO_pos, MARIO_vel, OBJECT_SIZE, OBJ_oAction, OBJ_oForwardVel,
    OBJ_oMoveAngleYaw, OBJ_oPosX, OBJ_oPosY, OBJ_oPosZ, OBJ_oVelY,
};
use obrrt_core::{
    ACT_SQUISHED, ButtonConstraints, Eta, GamePad, Obj, ObjId, Objective, St, Version, bhv_addr,
    fold, read_state,
};
use obrrt_objectives::extra::tech::squishcancel::{
    SquishCancel, STEEP_PRE_RIM_NX, is_freefall_stomp_action, off_rim_bully_dx,
    stomp_squish_mode, stomp_squish_pad,
};
use obrrt_objectives::inverse::{bullyfst, enemy};
use venturi::bindings::objectives_from_mem;
use venturi::validate::{Severity, validate_atlas_str};

const PYRAMID1_PIVOT: [f32; 3] = [-1945.0, -3225.0, -715.0];
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_IDLE: u32 = 0x0C40_0201;
const ACT_BACKWARD_AIR_KB: u32 = 0x0102_08B0;

fn atlas_str() -> &'static str {
    include_str!("../atlases/bitfs_0xa_jp.json")
}

fn find_jp_rom() -> Option<PathBuf> {
    std::env::var_os("VENTURI_JP_ROM")
        .map(PathBuf::from)
        .into_iter()
        .chain([PathBuf::from("/workspaces/sm64-combined/baserom.jp.z64")])
        .chain(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .ancestors()
                .map(|r| r.join("baserom.jp.z64")),
        )
        .find(|p| p.is_file())
}

fn find_shared_seed(filename: &str) -> Option<PathBuf> {
    let main_path = PathBuf::from(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes",
    )
    .join(filename);
    std::iter::once(main_path)
        .chain(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .ancestors()
                .map(|r| r.join("runs/ds_swarm/shared_notes").join(filename)),
        )
        .find(|p| p.is_file())
}

fn s16_world_yaw(dx: f32, dz: f32) -> i16 {
    (dx.atan2(dz) * (65536.0 / std::f32::consts::TAU)).round() as i32 as i16
}

fn stick_for_world_yaw(s: &St, yaw: i16) -> (i8, i8) {
    let rel = (yaw.wrapping_sub(s.cam_yaw) as f32) * std::f32::consts::TAU / 65536.0;
    let t = 121.0;
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn dyngeo_west_load_pad(s: &St, nx: f32, nz: f32) -> GamePad {
    let tx = PYRAMID1_PIVOT[0] + nx * 240.0 - 150.0;
    let tz = PYRAMID1_PIVOT[2] + nz * 240.0;
    let aim = s16_world_yaw(tx - s.pos[0], tz - s.pos[2]);
    let steer = if s.action == ACT_WALKING && s.forward_vel > 12.0 {
        let d = aim.wrapping_sub(s.yaw);
        if d > 0x1400 {
            s.yaw.wrapping_add(0x1400)
        } else if d < -0x1400 {
            s.yaw.wrapping_sub(0x1400)
        } else {
            aim
        }
    } else {
        aim
    };
    let (sx, sy) = stick_for_world_yaw(s, steer);
    GamePad::new(0, sx, sy)
}

fn mock_obj(bhv_name: &str, slot: u16, pos: [f32; 3], action: i32) -> Obj {
    let bhv = bhv_addr(bhv_name).unwrap_or(0);
    Obj {
        id: ObjId {
            bhv,
            home: pos.map(|v| v.round() as i32),
        },
        slot,
        bhv,
        pos,
        home: pos,
        interact_type: 0,
        interact_status: 0,
        action,
        health: 0,
        value: 0,
        loot_coins: 0,
        beh_params: 0,
        held_state: 0,
        intangible_timer: 0,
        timer: 0,
        yaw: 0,
        pitch_roll: [0, 0],
        pyramid_normal: [0.0, 1.0, 0.0],
        pyramid_mario_on_platform: 0, forward_vel: 0.,
        raw_1ac: [0; 4],
    }
}

fn mock_bitfs_state(pos: [f32; 3], nx: f32, nz: f32, bully_pos: [f32; 3]) -> St {
    let ny = (1.0 - nx * nx - nz * nz).max(0.01).sqrt();
    let mut pyr = mock_obj("bhvBitfsTiltingInvertedPyramid", 84, PYRAMID1_PIVOT, 0);
    pyr.pyramid_normal = [nx, ny, nz];
    let bully = mock_obj("bhvSmallBully", 27, bully_pos, 1);
    St {
        level: 19,
        area: 1,
        act: 1,
        course: 22,
        health: 0x280,
        lives: 4,
        pos,
        action: ACT_WALKING,
        forward_vel: 32.0,
        floor_y: pos[1],
        ceil_y: 20000.0,
        dialog: -1,
        menu_mode: -1,
        objects: Some(Arc::new(vec![pyr, bully])),
        ..Default::default()
    }
}

fn poke_u32(bytes: &mut [u8], ro_len: usize, addr: usize, v: u32) {
    assert!(addr >= ro_len, "attempt to write RO address {addr:#x}");
    let off = 44 + addr - ro_len;
    bytes[off..off + 4].copy_from_slice(&v.to_le_bytes());
}

fn poke_f32(bytes: &mut [u8], ro_len: usize, addr: usize, v: f32) {
    poke_u32(bytes, ro_len, addr, v.to_bits());
}

fn poke_i16(bytes: &mut [u8], ro_len: usize, addr: usize, v: i16) {
    assert!(addr >= ro_len, "attempt to write RO address {addr:#x}");
    let off = 44 + addr - ro_len;
    bytes[off..off + 2].copy_from_slice(&v.to_le_bytes());
}

fn place_mario_in_save(
    bytes: &mut [u8],
    ro_len: usize,
    m_base: usize,
    m_obj: usize,
    pos: [f32; 3],
    vel: [f32; 3],
    fv: f32,
    yaw: i16,
    act: u32,
) {
    for i in 0..3 {
        poke_f32(bytes, ro_len, m_base + MARIO_pos + 4 * i, pos[i]);
        poke_f32(bytes, ro_len, m_base + MARIO_vel + 4 * i, vel[i]);
        poke_f32(bytes, ro_len, m_obj + OBJ_oPosX + 4 * i, pos[i]);
    }
    poke_f32(bytes, ro_len, m_base + MARIO_forwardVel, fv);
    poke_i16(bytes, ro_len, m_base + MARIO_faceAngle + 2, yaw);
    poke_i16(bytes, ro_len, m_base + MARIO_invincTimer, 0);
    poke_u32(bytes, ro_len, m_base + MARIO_action, act);
}

fn build_pyr1_steep_snap(
    game: &mut sm64_binds::SM64Game,
    base_state: &sm64_binds::SaveState,
    nx: f32,
    nz: f32,
) -> anyhow::Result<sm64_binds::SaveState> {
    let a = obrrt_core::layout::of(Version::Jp);
    let ro_len = game.read_only_memory().len();
    let m_base = a.gMarioStates as usize;
    let m_obj = game.with_memory(|m| {
        u32::from_le_bytes(m[m_base + MARIO_marioObj..m_base + MARIO_marioObj + 4].try_into().unwrap())
            as usize
    });
    let p84 = a.gObjectPool as usize + 84 * OBJECT_SIZE;
    let ny = (1.0 - nx * nx - nz * nz).max(0.01).sqrt();

    // Detach Mario from Pyramid 1 for 1 frame so gMarioPlatform clears and SM64 rebuilds triangles.
    game.load_state(base_state)?;
    let mut b1 = game.save_state().into_bytes();
    place_mario_in_save(
        &mut b1,
        ro_len,
        m_base,
        m_obj,
        [-1945.0, -2500.0, -715.0],
        [0.0, 0.0, 0.0],
        0.0,
        0,
        ACT_FREEFALL,
    );
    game.load_state(&sm64_binds::SaveState::from_bytes(b1)?)?;
    game.step_game(GamePad::default())?;

    let mut b2 = game.save_state().into_bytes();
    poke_f32(&mut b2, ro_len, p84 + 0xF4, nx);
    poke_f32(&mut b2, ro_len, p84 + 0xF8, ny);
    poke_f32(&mut b2, ro_len, p84 + 0xFC, nz);
    poke_u32(&mut b2, ro_len, p84 + 0x10C, 0);
    place_mario_in_save(
        &mut b2,
        ro_len,
        m_base,
        m_obj,
        [-1945.0, -2500.0, -715.0],
        [0.0, 0.0, 0.0],
        0.0,
        0,
        ACT_FREEFALL,
    );
    game.load_state(&sm64_binds::SaveState::from_bytes(b2)?)?;
    game.step_game(GamePad::default())?;
    Ok(game.save_state())
}

// ---------------------------------------------------------------------------
// 1. Atlas & zero-weight binding filter
// ---------------------------------------------------------------------------

#[test]
fn v28_atlas_validates_cleanly() {
    let report = validate_atlas_str("engine/atlases/bitfs_0xa_jp.json", atlas_str());
    let errors: Vec<_> = report
        .findings
        .iter()
        .filter(|f| f.severity == Severity::Error)
        .collect();
    assert!(errors.is_empty(), "atlas errors: {errors:#?}");
    assert!(report.findings.is_empty(), "atlas warnings: {:#?}", report.findings);
    let doc = serde_json::from_str::<serde_json::Value>(atlas_str()).unwrap()["doc"]
        .as_str()
        .unwrap()
        .to_string();
    assert!(doc.contains("v28"), "atlas doc should mention v28: {doc}");
}

#[test]
fn v28_directive_rules_and_bindings_suppress_pyramid1_enemy_lure() {
    let _ = obrrt_core::version::try_set(Version::Jp);
    let tree = Tree::load(atlas_str()).expect("Tree::load succeeds");

    // Inside Pyramid 1 directive_rules box (including v27 f=6062 region): EnemyLure zeroed.
    let on_pyr1 = mock_bitfs_state(
        [-2202.0, -3003.0, -641.0],
        -0.413,
        -0.024,
        [-1833.0, -2827.0, -470.0],
    );
    assert_eq!(tree.directive_weight(&on_pyr1, "Inverse::EnemyLure"), Some(0.0));
    let key_pyr = tree.key(&on_pyr1);
    let group_pyr = tree.group(&on_pyr1);
    let mem = vec![0u8; 4096];
    let objs_pyr = objectives_from_mem(&on_pyr1, &mem, &tree, group_pyr, 0, &key_pyr, None, None);
    assert!(
        !objs_pyr.iter().any(|o| o.kind() == "Inverse::EnemyLure"),
        "Pyramid 1 must not emit Inverse::EnemyLure bindings when weight == 0.0"
    );

    // Track 85 lip (z = -306) and Upper Deck (y = -1200) retain weight 18.0.
    let mut on_track = on_pyr1.clone();
    on_track.pos = [-1945.0, -3060.0, -306.0];
    assert_eq!(tree.directive_weight(&on_track, "Inverse::EnemyLure"), Some(18.0));

    let mut on_upper = on_pyr1;
    on_upper.pos = [1500.0, -1200.0, 0.0];
    assert_eq!(tree.directive_weight(&on_upper, "Inverse::EnemyLure"), Some(18.0));
}

#[test]
fn v28_squishcancel_unit_invariants() {
    assert!((STEEP_PRE_RIM_NX - 0.52).abs() < 1e-6);
    assert!(is_freefall_stomp_action(ACT_FREEFALL));
    assert!(is_freefall_stomp_action(0x0100_08A6));
    assert!(is_freefall_stomp_action(0x0100_08AD));
    assert!(!is_freefall_stomp_action(ACT_DIVE));
    assert!((off_rim_bully_dx(-0.38) - 259.0).abs() < 0.05);
    assert!((off_rim_bully_dx(-0.48) - 219.5).abs() < 0.05);
    assert!((off_rim_bully_dx(-0.55) - 191.85).abs() < 0.05);

    // Direct dive into Bully within 130u must be blocked (prevents INT_FAST_ATTACK_OR_SHELL KB).
    let mut close = mock_bitfs_state([-1805.0, -2900.0, -715.0], -0.38, 0.0, [-1705.0, -2943.0, -715.0]);
    close.yaw = 16384;
    let ctx = stomp_squish_mode(&close).unwrap();
    let (pad, _) = stomp_squish_pad(&close, &ctx, GamePad::default());
    assert_eq!(pad.button, 0, "must never press B directly into Bully (d_bully = 100 <= 130)");
}

// ---------------------------------------------------------------------------
// 2. Zero-RAM-edit JP WASM proof on v27 (f=6062) & v16 (f=6000)
// ---------------------------------------------------------------------------

#[test]
fn v28_live_wasm_zero_edit_v27_and_v16_freefall_transit() -> anyhow::Result<()> {
    let (Some(rom), Some(v27_path), Some(v16_path)) = (
        find_jp_rom(),
        find_shared_seed("v27_bitfs_0xa_steep_west_rim_jp.m64"),
        find_shared_seed("v16_bitfs_0xa_live_seed_6000_jp.m64"),
    ) else {
        eprintln!("bitfs_0xa_v28: zero-edit WASM test skipped (ROM or seed missing)");
        return Ok(());
    };

    let tree = Tree::load(atlas_str())?;
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let overlay = SquishCancel
        .pad_overlay_with_buttons(ButtonConstraints::new(A_BUTTON, 0).unwrap())
        .expect("SquishCancel overlay");

    // First verify zero EnemyLure attempts on real v27 f=6062 RAM via objectives_from_mem!
    let v27_pads = venturi::util::load_m64(v27_path.to_str().unwrap())?;
    assert!(v27_pads.len() >= 6062, "v27 seed too short: {}", v27_pads.len());
    {
        let mut g = game_gen.create_game()?;
        for &p in &v27_pads[..6062] {
            g.step_game(p)?;
        }
        let s0 = read_state(&g, 6062, true);
        let key0 = tree.key(&s0);
        let group0 = tree.group(&s0);
        enemy::reset_bind_stats();
        let objs0 = g.with_memory(|mem| {
            objectives_from_mem(&s0, mem, &tree, group0, 0, &key0, None, None)
        });
        let stats0 = enemy::bind_stats();
        assert_eq!(stats0.attempts, 0, "v27 f=6062 EnemyLure bind_stats must be 0 attempts: {stats0:?}");
        assert!(!objs0.iter().any(|o| o.kind() == "Inverse::EnemyLure"));
    }

    for (label, seed_path, start_f) in [
        ("v27_f6062", v27_path, 6062usize),
        ("v16_f6000", v16_path, 6000usize),
    ] {
        let mut game = game_gen.create_game()?;
        let pads = venturi::util::load_m64(seed_path.to_str().unwrap())?;
        for &pad in &pads[..start_f] {
            game.step_game(pad)?;
        }
        let mut traj: Vec<St> = Vec::new();
        let mut played: Vec<GamePad> = Vec::new();
        let mut eligible = 0u32;
        let mut dive = 0u32;
        let mut slide = 0u32;
        let mut freefall = 0u32;
        let mut bully_kb_on_dive = 0u32;
        let mut max_neg_nx = 0.0f32;

        for step in 0..140u32 {
            let s = read_state(&game, start_f as u32 + step, true);
            if let Some(p) = s.objects().iter().find(|o| o.slot == 84 && o.pos == PYRAMID1_PIVOT) {
                max_neg_nx = max_neg_nx.min(p.pyramid_normal[0]);
            }
            if matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE) {
                dive += 1;
                if s.objects().iter().any(|o| o.slot == 27 && o.action == bullyfst::BULLY_ACT_KNOCKBACK)
                    && matches!(s.action, ACT_DIVE)
                {
                    bully_kb_on_dive += 1;
                }
            }
            if s.action == ACT_DIVE_SLIDE {
                slide += 1;
            }
            if s.action == ACT_FREEFALL {
                freefall += 1;
            }
            let pad = if stomp_squish_mode(&s).is_some() && SquishCancel::applies(&s) {
                eligible += 1;
                traj.push(s.clone());
                let (p, key) = overlay.pad_keyed(&traj, &played, GamePad::default());
                assert!(key || step > 0, "{label}: SquishCancel must mark key frame");
                p
            } else {
                traj.clear();
                played.clear();
                let (nx, nz) = s
                    .objects()
                    .iter()
                    .find(|o| o.slot == 84 && o.pos == PYRAMID1_PIVOT)
                    .map_or((0.0, 0.0), |p| (p.pyramid_normal[0], p.pyramid_normal[2]));
                dyngeo_west_load_pad(&s, nx, nz)
            };
            assert_eq!(pad.button & A_BUTTON, 0, "{label}: forbid A violated on step {step}");
            game.step_game(pad)?;
            played.push(pad);
        }
        eprintln!(
            "v28_zero_edit[{label}]: elig={eligible}f dive={dive}f slide={slide}f freefall={freefall}f bully_kb_on_dive={bully_kb_on_dive} max_neg_nx={max_neg_nx:.3} A=0"
        );
        assert!(eligible >= 9, "{label}: expected eligible >= 9, got {eligible}");
        assert!(dive > 0 && slide > 0, "{label}: expected ACT_DIVE + ACT_DIVE_SLIDE transit");
        assert!(freefall > 0, "{label}: expected ACT_FREEFALL (0x0100088C) off raised rim");
        assert_eq!(bully_kb_on_dive, 0, "{label}: must never hit Bully directly during ACT_DIVE");
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// 3. Live JP WASM Phase 3 inward freefall stomp -> ACT_SQUISHED -> 4.132x (192 u/f)
//    + C/WASM verification of ACT_DIVE contrast, 0/f freefall yaw, bully_backup_check
// ---------------------------------------------------------------------------

#[test]
fn v28_live_wasm_phase3_freefall_inward_stomp_triggers_squished_and_192_release(
) -> anyhow::Result<()> {
    let (Some(rom), Some(v27_path)) = (
        find_jp_rom(),
        find_shared_seed("v27_bitfs_0xa_steep_west_rim_jp.m64"),
    ) else {
        eprintln!("bitfs_0xa_v28: Phase 3 WASM test skipped (ROM or v27 seed missing)");
        return Ok(());
    };

    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut game = game_gen.create_game()?;
    let pads = venturi::util::load_m64(v27_path.to_str().unwrap())?;
    for &p in &pads[..6062] {
        game.step_game(p)?;
    }
    let snap6062 = game.save_state();
    let a = obrrt_core::layout::of(Version::Jp);
    let ro_len = game.read_only_memory().len();
    let m_base = a.gMarioStates as usize;
    let m_obj = game.with_memory(|m| {
        u32::from_le_bytes(m[m_base + MARIO_marioObj..m_base + MARIO_marioObj + 4].try_into().unwrap())
            as usize
    });
    let b_addr = a.gObjectPool as usize + 27 * OBJECT_SIZE;
    let overlay = SquishCancel
        .pad_overlay_with_buttons(ButtonConstraints::new(A_BUTTON, 0).unwrap())
        .expect("SquishCancel overlay");

    // 3a. Live ACT_FREEFALL inward stomp on live standing Bully (oAction = 1) across 3 tilts!
    for nx in [-0.38f32, -0.48, -0.52] {
        let snap = build_pyr1_steep_snap(&mut game, &snap6062, nx, 0.0)?;
        let b_dx = off_rim_bully_dx(nx);
        let mut bytes = snap.into_bytes();
        place_mario_in_save(
            &mut bytes,
            ro_len,
            m_base,
            m_obj,
            [PYRAMID1_PIVOT[0] + b_dx - 55.0, -2935.0, PYRAMID1_PIVOT[2]],
            [0.0, -12.0, 0.0],
            0.0,
            -16384,
            ACT_FREEFALL,
        );
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosX, PYRAMID1_PIVOT[0] + b_dx);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosY, -2943.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosZ, PYRAMID1_PIVOT[2]);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oVelY, 0.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oForwardVel, 0.0);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oAction, 1); // standing live Bully!
        game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;

        let mut traj = Vec::new();
        let mut played = Vec::new();
        for t in 0..=4u32 {
            let s = read_state(&game, 6064 + t, true);
            traj.push(s.clone());
            if t == 4 {
                break;
            }
            let (pad, key) = overlay.pad_keyed(&traj, &played, GamePad::default());
            assert!(key, "nx={nx}: SquishCancel overlay must drive Phase 3 step {t}");
            assert_eq!(pad.button & A_BUTTON, 0, "nx={nx}: zero A buttons on step {t}");
            if is_freefall_stomp_action(s.action) {
                assert_eq!(pad.button & (A_BUTTON | B_BUTTON | Z_TRIG), 0, "nx={nx}: zero buttons in freefall");
            }
            game.step_game(pad)?;
            played.push(pad);
        }

        // Verify exact 4-frame live transition: INT_HIT_FROM_ABOVE -> ACT_SQUISHED -> 192 u/f -> ACT_FREEFALL_LAND!
        assert_eq!(traj[1].objects().iter().find(|o| o.slot == 27).unwrap().action, bullyfst::BULLY_ACT_KNOCKBACK);
        assert_eq!(traj[1].action, ACT_FREEFALL);
        assert_eq!(traj[3].prev_action, ACT_SQUISHED, "nx={nx}: must hit live ACT_SQUISHED (0x00020339)");
        assert_eq!(traj[3].action, ACT_IDLE, "nx={nx}: steep-ceiling same-frame release into ACT_IDLE");
        assert!(traj[3].forward_vel >= 191.5, "nx={nx}: expected 4.132x (192 u/f) release, got {}", traj[3].forward_vel);
        assert_eq!(traj[4].action, bullyfst::ACT_FREEFALL_LAND, "nx={nx}: t4 must enter ACT_FREEFALL_LAND preserving ~192 u/f");
        assert!(traj[4].floor_y > -3070.0 && traj[4].forward_vel >= 190.0, "nx={nx}: t4 landed off pyramid or lost 4.132x speed: {:?}", (traj[4].floor_y, traj[4].forward_vel));
        assert_eq!(traj[4].health, 0x280, "nx={nx}: zero damage during squish cancel");

        // Objective::fold reaches Eta::Done cleanly without losing midair ACT_SQUISHED!
        let (met, etas) = fold(&SquishCancel, &traj);
        assert_eq!(met, Some(4), "nx={nx}: fold should reach Eta::Done at t=4: {etas:?}");
        assert_eq!(etas[4], Eta::Done);
        eprintln!(
            "v28_phase3_live[nx={nx:+.2} b_dx={b_dx:.1}]: t3 act={:#x} prev={:#x} fv={:.1} -> t4 act={:#x} fv={:.1} hp={:#x} met={met:?}",
            traj[3].action, traj[3].prev_action, traj[3].forward_vel, traj[4].action, traj[4].forward_vel, traj[4].health
        );
    }

    // 3a-bis. Neutral stick on t=3 post-cancel ACT_IDLE produces ACT_FREEFALL_LAND (0x04000471) at 192.1 u/f (OOB-hold ready)!
    {
        let snap38 = build_pyr1_steep_snap(&mut game, &snap6062, -0.38, 0.0)?;
        let b_dx = off_rim_bully_dx(-0.38);
        let mut bytes = snap38.into_bytes();
        place_mario_in_save(
            &mut bytes,
            ro_len,
            m_base,
            m_obj,
            [PYRAMID1_PIVOT[0] + b_dx - 55.0, -2935.0, PYRAMID1_PIVOT[2]],
            [0.0, -12.0, 0.0],
            0.0,
            -16384,
            ACT_FREEFALL,
        );
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosX, PYRAMID1_PIVOT[0] + b_dx);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosY, -2943.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosZ, PYRAMID1_PIVOT[2]);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oVelY, 0.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oForwardVel, 0.0);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oAction, 1);
        game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
        for _ in 0..4 {
            game.step_game(GamePad::default())?;
        }
        let s4 = read_state(&game, 6068, true);
        assert_eq!(s4.action, bullyfst::ACT_FREEFALL_LAND);
        assert!(s4.forward_vel >= 190.0, "neutral t=3->t=4 ACT_FREEFALL_LAND should retain >=190.0 u/f, got {}", s4.forward_vel);
    }

    // 3b. Verify why ACT_DIVE fails vs ACT_FREEFALL: ACT_DIVE triggers INT_FAST_ATTACK_OR_SHELL -> ACT_BACKWARD_AIR_KB!
    {
        let snap38 = build_pyr1_steep_snap(&mut game, &snap6062, -0.38, 0.0)?;
        let mut bytes = snap38.into_bytes();
        place_mario_in_save(
            &mut bytes,
            ro_len,
            m_base,
            m_obj,
            [PYRAMID1_PIVOT[0] + 195.0, -2935.0, PYRAMID1_PIVOT[2]],
            [0.0, -12.0, 0.0],
            30.0,
            -16384,
            ACT_DIVE,
        );
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosX, PYRAMID1_PIVOT[0] + 259.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosY, -2943.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosZ, PYRAMID1_PIVOT[2]);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oAction, 1);
        game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
        let mut acts = Vec::new();
        for t in 0..4u32 {
            game.step_game(GamePad::default())?;
            let s = read_state(&game, 6070 + t, true);
            acts.push((s.action, s.prev_action, s.forward_vel));
        }
        assert!(
            acts.iter().any(|&(act, _, _)| act == ACT_BACKWARD_AIR_KB),
            "ACT_DIVE contact against Pyramid 1 wall must drop into ACT_BACKWARD_AIR_KB: {acts:?}"
        );
        assert!(
            acts.iter().all(|&(_, _, fv)| fv < 64.0),
            "direct ACT_DIVE must enter ACT_BACKWARD_AIR_KB and never produce the 192 u/f steep release: {acts:?}"
        );
    }

    // 3c. Verify SM64 engine constraints: update_air_without_turn gives 0/f yaw change in ACT_FREEFALL,
    //     and bully_backup_check reverts off-rim Bully movement unless oAction == BULLY_ACT_KNOCKBACK (2).
    {
        let snap38 = build_pyr1_steep_snap(&mut game, &snap6062, -0.38, 0.0)?;
        let mut bytes = snap38.into_bytes();
        place_mario_in_save(
            &mut bytes,
            ro_len,
            m_base,
            m_obj,
            [PYRAMID1_PIVOT[0] + 195.0, -2700.0, PYRAMID1_PIVOT[2]],
            [0.0, 0.0, 0.0],
            10.0,
            16384, // outward!
            ACT_FREEFALL,
        );
        // Put Bully outside pyramid support in oAction = 1 (chase) with inward velocity: bully_backup_check reverts it.
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosX, PYRAMID1_PIVOT[0] + 220.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosY, -2943.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosZ, PYRAMID1_PIVOT[2]);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oForwardVel, 20.0);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oMoveAngleYaw, 16384u32);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oAction, 1);
        game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
        let s_before = read_state(&game, 6080, true);
        game.step_game(GamePad::new(0, 127, 0))?; // full lateral stick!
        let s_after = read_state(&game, 6081, true);
        assert_eq!(s_after.yaw, s_before.yaw, "ACT_FREEFALL calls update_air_without_turn: 0/f yaw rate");
        assert!(s_after.action & ACT_FLAG_AIR != 0);
        let b_after = s_after.objects().iter().find(|o| o.slot == 27).unwrap();
        assert!(
            (b_after.pos[0] - (PYRAMID1_PIVOT[0] + 220.0)).abs() < 1.0,
            "bully_backup_check reverts unsupported walking Bully movement unless knocked (oAction == 2): {b_after:?}"
        );
    }
    Ok(())
}
