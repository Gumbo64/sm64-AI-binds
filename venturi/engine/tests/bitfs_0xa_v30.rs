//! BitFS 0xA v30 tests:
//! 1. `bitfs_0xa_jp.json` passes `validate_atlas_str` with zero errors/warnings,
//!    debloats `BitFSPyramid2Zone` (`speed_step == 0`, 1v, no `max_speed_bucket`),
//!    and wires `PU(0,+24)` corner tilt `(-0.401, -0.612)` into `BitFSBullyOobBattery`.
//! 2. `bullyfst` `PU(0,+24)` constants (`PU_LIFT_OPTIMAL_MULTIPLIER = 24`,
//!    `PU_LIFT_QSTEP4_SPEED = 1_572_864.0`, corner tilt `[-0.401, 0.682, -0.612]`,
//!    `+73.56 u/PU`, `PULLTHROUGH_CRIT_FV = 55.0`, `PULLTHROUGH_GAIN = 2.984`).
//! 3. `SquishCancel` Pyramid-Top Pull-Through `3×` mode unit tests (`V >= 55`,
//!    `b_dx in [80..160]` inward, `m_dx in [137..168]`, `t2 ACT_FREEFALL_LAND` neutral).
//! 4. Live JP WASM proofs (zero A-presses):
//!    - Pyramid-Top Pull-Through `3×` at `V = 46.47` (`0` jumps), `V = 55.0` (`>= 163`),
//!      `V = 65.47` (`>= 195` driven by real compiled `SquishCancel` overlay!), and
//!      `V = 138.0` (`>= 410`).
//!    - Q-step 4 `PU(0, +24)` corner-tilt `n = (-0.401, 0.682, -0.612)` at
//!      `M_fv = 1,572,864 u/f`, lifting Mario dry above Upper Deck `-1279` (`y > -1180`,
//!      `+73.56 u/PU`, saving 1 full `3×` cycle vs `PU(0,+36)`).
use std::path::{Path, PathBuf};
use std::sync::Arc;

use objective_scattershot::objective::Tree;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{
    MARIO_action, MARIO_faceAngle, MARIO_forwardVel, MARIO_invincTimer, MARIO_marioObj,
    MARIO_pos, MARIO_vel, OBJECT_SIZE, OBJ_oAction, OBJ_oForwardVel, OBJ_oMoveAngleYaw,
    OBJ_oPosX, OBJ_oPosY, OBJ_oPosZ, OBJ_oVelY,
};
use obrrt_core::{
    ACT_SQUISHED, ButtonConstraints, GamePad, Obj, ObjId, Objective, St, Version, bhv_addr, fold,
    read_state,
};
use obrrt_objectives::extra::tech::squishcancel::{
    PULLTHROUGH_MIN_BULLY_FV, SquishCancel, is_pullthrough_3x_ready, is_pullthrough_bully_window,
    pullthrough_pocket_target, stomp_squish_mode, stomp_squish_pad_with_fv,
};
use obrrt_objectives::inverse::bullyfst::{
    ACT_FREEFALL_LAND, BULLY_ACT_KNOCKBACK, PU_LIFT_OPTIMAL_MULTIPLIER, PU_LIFT_PEAK_TILT,
    PU_LIFT_QSTEP4_PUS_PER_QSTEP, PU_LIFT_QSTEP4_SPEED, PU_LIFT_UP_PER_PU, PULLTHROUGH_CRIT_FV,
    PULLTHROUGH_GAIN, SMALL_BULLY_RADIUS, UPPER_DECK_Y, bully_to_mario, cycles_to_pu24_speed,
    cycles_to_qstep4_pu24, pu_lift_target_speed_for_pus, speed_after_rebounces,
};
use venturi::validate::{Severity, validate_atlas_str};

const PYRAMID1_PIVOT: [f32; 3] = [-1945.0, -3225.0, -715.0];
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_IDLE: u32 = 0x0C40_0201;

fn atlas_str() -> &'static str {
    include_str!("../atlases/bitfs_0xa_jp.json")
}

fn atlas_json() -> serde_json::Value {
    serde_json::from_str(atlas_str()).expect("atlas parses")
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

fn mock_obj(bhv_name: &str, slot: u16, pos: [f32; 3], action: i32, yaw: i32) -> Obj {
    let bhv = bhv_addr(bhv_name).unwrap_or(0);
    Obj {
        id: ObjId { bhv, home: pos.map(|v| v.round() as i32) },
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
        yaw,
        pitch_roll: [0, 0],
        pyramid_normal: [0.0, 1.0, 0.0],
        pyramid_mario_on_platform: 0, forward_vel: 0.,
        raw_1ac: [0; 4],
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

fn build_pyr1_snap(
    game: &mut sm64_binds::SM64Game,
    base_state: &sm64_binds::SaveState,
    nx: f32,
    ny: f32,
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
// 1. Atlas v30 validation, debloated BitFSPyramid2Zone, PU(0,+24) DynGeo
// ---------------------------------------------------------------------------

#[test]
fn v30_atlas_validates_and_debloats_pyr2zone() {
    let report = validate_atlas_str("engine/atlases/bitfs_0xa_jp.json", atlas_str());
    let errors: Vec<_> = report
        .findings
        .iter()
        .filter(|f| f.severity == Severity::Error)
        .collect();
    assert!(errors.is_empty(), "atlas errors: {errors:#?}");
    assert!(report.findings.is_empty(), "atlas warnings: {:#?}", report.findings);

    let atlas = atlas_json();
    let doc = atlas["doc"].as_str().unwrap();
    assert!(doc.contains("v30"), "atlas doc must mention v30: {doc}");
    assert!(doc.contains("PU(0,+24)"), "atlas doc must mention PU(0,+24): {doc}");
    assert!(doc.contains("Pull-Through"), "atlas doc must mention Pull-Through: {doc}");

    let children = atlas["atlas"]["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "Course_BitFS")
        .unwrap()["children"]
        .as_array()
        .unwrap();

    // BitFSPyramid2Zone must be a 1v debloated scoping lens (`speed_step == 0`, 1-element `y_tiers`).
    let pz = children.iter().find(|c| c["name"] == "BitFSPyramid2Zone").unwrap();
    assert_eq!(pz["params"]["grid_log2"].as_i64().unwrap_or(0), 0);
    assert_eq!(pz["params"]["yaw_sectors"].as_i64().unwrap_or(0), 0);
    assert_eq!(pz["params"]["speed_step"].as_f64().unwrap_or(-1.0), 0.0);
    assert_eq!(
        pz["params"]["y_tiers"].as_array().map(|v| v.len()),
        Some(1),
        "BitFSPyramid2Zone must emit 1v via single y_tiers threshold so bound_directives fire"
    );
    assert!(
        pz["params"].get("max_speed_bucket").is_none(),
        "BitFSPyramid2Zone must remove max_speed_bucket bloat"
    );
    let _ = obrrt_core::version::try_set(Version::Jp);
    let tree = Tree::load(atlas_str()).expect("Tree::load");
    let pyr_st = St {
        level: 19,
        area: 1,
        act: 1,
        course: 22,
        health: 0x280,
        lives: 4,
        pos: [-1945.0, -2918.0, -715.0],
        action: 0x0400_0440,
        objects: Some(Arc::new(vec![mock_obj("bhvBitfsTiltingInvertedPyramid", 84, PYRAMID1_PIVOT, 0, 0)])),
        ..Default::default()
    };
    let key = tree.key(&pyr_st);
    let group = tree.group(&pyr_st);
    assert!(
        tree.active_bindings(&pyr_st, group as usize, None, &key)
            .any(|b| matches!(b.target, obrrt_core::target::TargetVolume::PyramidTilt { slot: 84, .. })),
        "BitFSPyramid2Zone 1v y_tier must activate its bound_directives"
    );

    // BitFSBullyOobBattery must wire the v30 PU(0,+24) corner-tilt (-0.401, -0.612) DynGeo.
    let near = children.iter().find(|c| c["name"] == "BitFSBullyNear").unwrap();
    let oob = near["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "BitFSBullyOobBattery")
        .unwrap();
    let corner_tilt = oob["params"]["bound_directives"].as_array().unwrap().iter().find(|d| {
        d["kind"] == "Inverse::DynGeo"
            && d["target"]["kind"] == "PyramidTilt"
            && d["target"]["slot"] == 84
            && (d["target"]["nx"].as_f64().unwrap_or(0.0) - (-0.401)).abs() < 0.005
            && (d["target"]["nz"].as_f64().unwrap_or(0.0) - (-0.612)).abs() < 0.005
    });
    assert!(
        corner_tilt.is_some(),
        "BitFSBullyOobBattery must wire PU(0,+24) corner tilt (-0.401, -0.612)"
    );
}

// ---------------------------------------------------------------------------
// 2. PU(0,+24) & Pull-Through 3x physics constants + SquishCancel mode
// ---------------------------------------------------------------------------

#[test]
fn v30_pu24_and_pullthrough_constants() {
    assert_eq!(PU_LIFT_OPTIMAL_MULTIPLIER, 24);
    assert_eq!(PU_LIFT_PEAK_TILT, [-0.401, 0.682, -0.612]);
    assert!((PU_LIFT_UP_PER_PU - 73.56).abs() < 0.01);
    assert!((PU_LIFT_QSTEP4_SPEED - 1_572_864.0).abs() < 1.0);
    assert_eq!(PU_LIFT_QSTEP4_PUS_PER_QSTEP, 6);
    assert!((PULLTHROUGH_CRIT_FV - 55.0).abs() < 1e-3);
    assert!((PULLTHROUGH_MIN_BULLY_FV - 55.0).abs() < 1e-3);
    assert!((PULLTHROUGH_GAIN - 2.984).abs() < 1e-3);

    // PU(0,+24) at Q-step 4 saves a cycle vs Q-step 2 and clears Upper Deck (-1279) by +105u.
    let c_q4 = cycles_to_qstep4_pu24(65.47);
    let c_q2 = cycles_to_pu24_speed(65.47);
    assert!(c_q4 < c_q2, "Q-step 4 ({c_q4}) < Q-step 2 ({c_q2})");
    assert_eq!(c_q4, 8, "65.47 * 3^8 = 429,549 >= 380,647");
    let bully_needed = PU_LIFT_QSTEP4_SPEED / bully_to_mario(SMALL_BULLY_RADIUS);
    assert!(speed_after_rebounces(65.47, c_q4) >= bully_needed);
    let _ = pu_lift_target_speed_for_pus(24);
    let final_y = -2939.4 + PU_LIFT_UP_PER_PU * PU_LIFT_OPTIMAL_MULTIPLIER as f32;
    assert!(final_y > UPPER_DECK_Y + 100.0, "y={final_y:.1}");
}

#[test]
fn v30_pullthrough_3x_mode_unit_checks() {
    let mut pyr = mock_obj("bhvBitfsTiltingInvertedPyramid", 84, PYRAMID1_PIVOT, 0, 0);
    pyr.pyramid_normal = [-0.30, 0.954, 0.0];
    let b_inward = mock_obj(
        "bhvSmallBully",
        27,
        [PYRAMID1_PIVOT[0] + 100.0, -2877.0, PYRAMID1_PIVOT[2]],
        BULLY_ACT_KNOCKBACK,
        -16384,
    );
    assert!(is_pullthrough_bully_window(pyr.pyramid_normal, &b_inward));
    let pocket = pullthrough_pocket_target(pyr.pyramid_normal, b_inward.pos).unwrap();
    assert!((pocket[0] - (PYRAMID1_PIVOT[0] + 160.0)).abs() < 1e-2);

    // Outward yaw or off-rim X must NOT misclassify as Pull-Through.
    let b_outward = mock_obj("bhvSmallBully", 27, b_inward.pos, BULLY_ACT_KNOCKBACK, 16384);
    assert!(!is_pullthrough_bully_window(pyr.pyramid_normal, &b_outward));
    let b_offrim = mock_obj(
        "bhvSmallBully",
        27,
        [PYRAMID1_PIVOT[0] + 259.0, -2943.0, PYRAMID1_PIVOT[2]],
        BULLY_ACT_KNOCKBACK,
        -16384,
    );
    assert!(!is_pullthrough_bully_window(pyr.pyramid_normal, &b_offrim));

    let s = St {
        level: 19,
        area: 1,
        act: 1,
        course: 22,
        health: 0x280,
        lives: 4,
        pos: pocket,
        action: ACT_FREEFALL,
        forward_vel: 0.0,
        floor_y: -3071.0,
        ceil_y: -2920.0,
        dialog: -1,
        menu_mode: -1,
        objects: Some(Arc::new(vec![pyr, b_inward])),
        ..Default::default()
    };
    let ctx = stomp_squish_mode(&s).unwrap();
    assert!(ctx.pullthrough_pocket.is_some());
    assert!(is_pullthrough_3x_ready(&s, &ctx, Some(65.47)));
    assert!(!is_pullthrough_3x_ready(&s, &ctx, Some(46.47)));

    let (pad, key) = stomp_squish_pad_with_fv(&s, &ctx, GamePad::new(A_BUTTON | B_BUTTON, 0, 0), Some(65.47));
    assert!(key && pad.button & (A_BUTTON | B_BUTTON | Z_TRIG) == 0);

    // Mirror West raised side (nx = +0.30, b_dx = -100, yaw = +16384): symmetric pocket m_dx = -160!
    let b_west = mock_obj(
        "bhvSmallBully",
        27,
        [PYRAMID1_PIVOT[0] - 100.0, -2877.0, PYRAMID1_PIVOT[2]],
        BULLY_ACT_KNOCKBACK,
        16384,
    );
    assert!(is_pullthrough_bully_window([0.30, 0.954, 0.0], &b_west));
    let wp = pullthrough_pocket_target([0.30, 0.954, 0.0], b_west.pos).unwrap();
    assert!((wp[0] - (PYRAMID1_PIVOT[0] - 160.0)).abs() < 1e-2);
}

// ---------------------------------------------------------------------------
// 3. Live JP WASM proofs: Pull-Through 3x (V=55..138) & PU(0,+24) corner lift
// ---------------------------------------------------------------------------

#[test]
fn v30_live_wasm_pullthrough_3x_and_pu24_corner_lift() -> anyhow::Result<()> {
    let (Some(rom), Some(v27_path)) = (
        find_jp_rom(),
        find_shared_seed("v27_bitfs_0xa_steep_west_rim_jp.m64"),
    ) else {
        eprintln!("bitfs_0xa_v30: live WASM test skipped (ROM or v27 seed missing)");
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

    // 3a. Pull-Through 3x sweep across V_crit:
    // V = 46.47 fails (0 pockets), while V = 55.0, 65.47, 138.0 jump ~2.984x dry in 3 frames!
    for &(v_in, nx, b_dx, m_dx, m_y, expect_jump) in &[
        (46.47f32, -0.30f32, 100.0f32, 160.0f32, -2940.0f32, false),
        (55.00, -0.30, 160.0, 161.0, -2955.0, true),
        (65.47, -0.30, 100.0, 160.0, -2940.0, true),
        (138.00, -0.30, 140.0, 168.0, -2940.0, true),
    ] {
        let ny = (1.0 - nx * nx).sqrt();
        let snap = build_pyr1_snap(&mut game, &snap6062, nx, ny, 0.0)?;
        let mut bytes = snap.into_bytes();
        let b_y = -3225.0 + (307.0 - nx * b_dx) / ny;
        place_mario_in_save(
            &mut bytes,
            ro_len,
            m_base,
            m_obj,
            [PYRAMID1_PIVOT[0] + m_dx, m_y, PYRAMID1_PIVOT[2]],
            [0.0, -4.0, 0.0],
            0.0,
            -16384,
            ACT_FREEFALL,
        );
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosX, PYRAMID1_PIVOT[0] + b_dx);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosY, b_y);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oPosZ, PYRAMID1_PIVOT[2]);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oVelY, 0.0);
        poke_f32(&mut bytes, ro_len, b_addr + OBJ_oForwardVel, v_in);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oMoveAngleYaw, (-16384i16 as i32) as u32);
        poke_u32(&mut bytes, ro_len, b_addr + OBJ_oAction, BULLY_ACT_KNOCKBACK as u32);
        game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;

        let mut traj = Vec::new();
        let mut played = Vec::new();
        let mut b_fv_traj = Vec::new();
        let mut hit_idx = None;
        for t in 0..=4u32 {
            let s = read_state(&game, 6100 + t, true);
            let b_fv = game.with_memory(|m| {
                f32::from_le_bytes(m[b_addr + OBJ_oForwardVel..b_addr + OBJ_oForwardVel + 4].try_into().unwrap())
            });
            traj.push(s);
            b_fv_traj.push(b_fv);
            if expect_jump && b_fv.abs() >= v_in * 2.5 && t >= 2 {
                hit_idx = Some(t as usize);
                break;
            }
            if t == 4 {
                break;
            }
            let (pad, _) = overlay.pad_keyed(&traj, &played, GamePad::default());
            assert_eq!(pad.button & A_BUTTON, 0);
            if traj[t as usize].action == ACT_FREEFALL_LAND && traj[t as usize].forward_vel > 64.0 {
                assert_eq!(pad, GamePad::default(), "V={v_in}: t={t} ACT_FREEFALL_LAND overlay must hold neutral");
            }
            game.step_game(pad)?;
            played.push(pad);
        }

        let summary: Vec<_> = traj
            .iter()
            .zip(b_fv_traj.iter())
            .enumerate()
            .map(|(i, (s, bf))| format!("t{i}:act={:#x}/fv={:.1}/bfv={:.1}", s.action, s.forward_vel, bf))
            .collect();
        eprintln!("v30_pullthrough[V={v_in:6.2}]: {}", summary.join(" | "));
        if expect_jump {
            let hi = hit_idx.unwrap_or_else(|| panic!("V={v_in}: expected ~2.98x pullthrough jump in {:?}", summary));
            let final_bfv = b_fv_traj[hi].abs();
            assert!(final_bfv >= v_in * 2.95, "V={v_in}: expected ~2.984x jump, got {final_bfv}");
            assert_eq!(traj[hi].health, 0x280, "V={v_in}: 100% dry zero damage");
            assert!(traj.iter().any(|s| s.action == ACT_IDLE && s.prev_action == ACT_SQUISHED && s.forward_vel >= v_in * 4.0));
            let (met, etas) = fold(&SquishCancel, &traj);
            if v_in >= 65.0 {
                assert!(traj.iter().any(|s| s.action == ACT_FREEFALL_LAND), "V={v_in}: expected ACT_FREEFALL_LAND snap on Pyr1");
                assert!(met.is_some(), "V={v_in}: SquishCancel fold must reach Eta::Done: {etas:?}");
            } else {
                // At V_crit=55 (m_y=-2955, b_dx=160), Mario re-bounces midair over dx=275; never Lost!
                assert!(etas.iter().all(|&e| e != obrrt_core::Eta::Lost), "V={v_in}: fold must never emit Lost: {etas:?}");
            }
        } else {
            assert!(b_fv_traj.iter().all(|bf| bf.abs() < v_in * 2.0), "V={v_in} below V_crit=55 must NOT trigger Pull-Through 3x: {:?}", summary);
        }
    }

    // 3b. Live JP WASM PU(0, +24) Corner-Tilt Upwarp (n = (-0.401, 0.682, -0.612), M_fv = 1,572,864):
    // Clears Upper Deck (-1279) by +105u in 1 frame with +73.56 u/PU and 0 A-presses!
    let [cnx, cny, cnz] = PU_LIFT_PEAK_TILT;
    let snap_corner = build_pyr1_snap(&mut game, &snap6062, cnx, cny, cnz)?;
    game.load_state(&snap_corner)?;
    let mut b_lat = game.save_state().into_bytes();
    place_mario_in_save(
        &mut b_lat,
        ro_len,
        m_base,
        m_obj,
        [-1945.0 + 200.0 * cnx, -3225.0 + 307.0 * cny + 15.0, -715.0 + 200.0 * cnz],
        [0.0, -25.0, 0.0],
        0.0,
        0,
        ACT_FREEFALL,
    );
    game.load_state(&sm64_binds::SaveState::from_bytes(b_lat)?)?;
    game.step_game(GamePad::default())?;
    game.step_game(GamePad::default())?;
    let s_pre = read_state(&game, 6200, true);

    let mut b_launch = game.save_state().into_bytes();
    place_mario_in_save(
        &mut b_launch,
        ro_len,
        m_base,
        m_obj,
        [s_pre.pos[0], s_pre.pos[1] + 18.0, s_pre.pos[2]],
        [0.0, -25.0, 0.0],
        PU_LIFT_QSTEP4_SPEED,
        0,
        ACT_FREEFALL,
    );
    game.load_state(&sm64_binds::SaveState::from_bytes(b_launch)?)?;
    game.step_game(GamePad::default())?;
    let s_pu = read_state(&game, 6201, true);
    game.step_game(GamePad::default())?;
    let s_up = read_state(&game, 6202, true);
    let pu_z = (s_pu.pos[2] / 65536.0).round() as u32;
    let dy = s_up.pos[1] - s_pu.pos[1];
    let per_pu = dy / pu_z as f32;
    eprintln!(
        "v30_pu24_live: pre_y={:.1} -> pu={pu_z} z_pu y={:.1} -> post_y={:.1} (dy={dy:+.1}, {per_pu:+.2} u/PU, deck={UPPER_DECK_Y})",
        s_pu.pos[1], s_pu.pos[1], s_up.pos[1]
    );
    assert_eq!(pu_z, PU_LIFT_OPTIMAL_MULTIPLIER, "Q-step 4 must land on PU(0,+24)");
    assert!((per_pu - PU_LIFT_UP_PER_PU).abs() < 2.0, "expected ~+73.56 u/PU, got {per_pu:.2}");
    assert!(s_up.pos[1] > UPPER_DECK_Y + 95.0, "PU(0,+24) must clear Upper Deck -1279 by ~+105u: {}", s_up.pos[1]);

    Ok(())
}
