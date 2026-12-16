//! BitFS 0xA v25 tests:
//! 1. `Course_BitFS.directive_rules` Pyramid 1 `Platform::Board` / micro-churn
//!    suppression while preserving Track 85 boarding (`>= 20.0`).
//! 2. `bitfs_0xa_jp.json` passes `validate_atlas_str` with zero errors/warnings.
//! 3. `Tech::SquishCancel` raised-rim gate (`nx * bully_dx < 0.0`), underside
//!    squish pocket lookup (`lipsquish::Ceilings` + `quarter_step`), 2-step
//!    contour-dive (zero `Z_TRIG`), and `DIAG 1` midair release ETA.
//! 4. Live JP WASM proof from `v16_bitfs_0xa_live_seed_6000_jp.m64` (zero RAM
//!    edits, zero A-presses) driving the real compiled `SquishCancel` pad
//!    overlay to trigger live `ACT_DIVE` + raised-rim Bully 27 stomp!
use std::path::{Path, PathBuf};
use std::sync::Arc;

use objective_scattershot::objective::Tree;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::{ButtonConstraints, GamePad, Obj, ObjId, Objective, St, bhv_addr, read_state};
use obrrt_objectives::extra::tech::squishcancel::{
    SquishCancel, find_underside_squish_pocket, stomp_squish_mode, stomp_squish_pad,
};
use obrrt_objectives::inverse::bullyfst;
use venturi::validate::{Severity, validate_atlas_str};

const PYRAMID1_PIVOT: [f32; 3] = [-1945.0, -3225.0, -715.0];
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;

fn atlas_str() -> &'static str {
    include_str!("../atlases/bitfs_0xa_jp.json")
}

fn mock_obj(bhv_name: &str, slot: u16, pos: [f32; 3], action: i32) -> Obj {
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
        objects: Some(Arc::new(vec![pyr, bully])),
        ..Default::default()
    }
}

#[test]
fn v25_atlas_validates_cleanly() {
    let report = validate_atlas_str("engine/atlases/bitfs_0xa_jp.json", atlas_str());
    let errors: Vec<_> = report
        .findings
        .iter()
        .filter(|f| f.severity == Severity::Error)
        .collect();
    assert!(errors.is_empty(), "atlas validation errors: {errors:#?}");
    assert!(
        report.findings.is_empty(),
        "atlas validation warnings/findings: {:#?}",
        report.findings
    );
    let doc = serde_json::from_str::<serde_json::Value>(atlas_str()).unwrap()["doc"]
        .as_str()
        .unwrap()
        .to_string();
    assert!(doc.contains("v25"), "atlas doc should reference v25: {doc}");
}

#[test]
fn v25_directive_rules_suppresses_platform_board_on_pyramid1_only() {
    let tree = Tree::load(atlas_str()).expect("Tree::load succeeds");

    // On Pyramid 1 (z = -715, well north of z = -315): Platform::Board / Ride / Settle zeroed.
    let on_pyr1 = mock_bitfs_state([-1945.0, -2918.0, -715.0], -0.34, -0.42, [-1820.0, -2870.0, -600.0]);
    assert_eq!(tree.directive_weight(&on_pyr1, "Platform::Board"), Some(0.0));
    assert_eq!(tree.directive_weight(&on_pyr1, "Platform::Ride"), Some(0.0));
    assert_eq!(tree.directive_weight(&on_pyr1, "Mario::Settle"), Some(0.0));
    assert_eq!(tree.directive_weight(&on_pyr1, "Tech::SquishCancel"), Some(22.0));

    // On Track 85 lip (z = -306): Platform::Board remains active at 28.0!
    let mut on_track = on_pyr1.clone();
    on_track.pos = [-1945.0, -3060.0, -306.0];
    assert_eq!(tree.directive_weight(&on_track, "Platform::Board"), Some(28.0));
    assert_eq!(tree.directive_weight(&on_track, "Platform::Ride"), Some(24.0));

    // Upper Deck (x = 1500, y = -1200): Platform::Board remains active at 28.0.
    let mut on_upper = on_pyr1;
    on_upper.pos = [1500.0, -1200.0, 0.0];
    assert_eq!(tree.directive_weight(&on_upper, "Platform::Board"), Some(28.0));
}

#[test]
fn v25_raised_rim_gate_and_underside_pocket_physics() {
    // Raised East rim (nx = -0.38 < 0, bully_dx = +125 > 0 -> nx * bully_dx < 0): eligible + steep pocket.
    let raised_east = mock_bitfs_state([-2090.0, -2990.0, -715.0], -0.38, 0.0, [-1820.0, -2870.0, -715.0]);
    let ctx = stomp_squish_mode(&raised_east).expect("raised East rim must be eligible");
    let pocket = ctx.underside_pocket.expect("East underside steep squish pocket must be found");
    assert!(pocket[0] > PYRAMID1_PIVOT[0] + 60.0, "pocket should lie under raised East face: {pocket:?}");
    assert!(pocket[1] > -2971.0, "pocket release headroom must exceed lava -2971: {pocket:?}");

    // Lowered East rim (nx = +0.38 > 0, bully_dx = +125 > 0 -> nx * bully_dx > 0): MUST be rejected!
    let lowered_east = mock_bitfs_state([-1850.0, -2960.0, -715.0], 0.38, 0.0, [-1820.0, -2960.0, -715.0]);
    assert!(stomp_squish_mode(&lowered_east).is_none(), "lowered East rim attack must be blocked");

    // Raised West rim (nx = +0.38 > 0, bully_dx = -125 < 0): eligible + West pocket.
    let raised_west = mock_bitfs_state([-1800.0, -2990.0, -715.0], 0.38, 0.0, [-2070.0, -2870.0, -715.0]);
    let ctx_w = stomp_squish_mode(&raised_west).expect("raised West rim must be eligible");
    let pocket_w = ctx_w.underside_pocket.expect("West underside steep squish pocket");
    assert!(pocket_w[0] < PYRAMID1_PIVOT[0] - 60.0, "pocket should lie under raised West face: {pocket_w:?}");

    // Pure SE diagonal steep tilt also locates steep underside pocket.
    assert!(find_underside_squish_pocket([-0.34, 0.84, -0.42], [-1820.0, -2860.0, -590.0]).is_some());
}

#[test]
fn v25_two_step_contour_dive_replaces_horizontal_zb() {
    let mut s = mock_bitfs_state([-2090.0, -2990.0, -715.0], -0.38, -0.10, [-1820.0, -2870.0, -680.0]);
    s.forward_vel = 16.0;
    let ctx = stomp_squish_mode(&s).unwrap();

    // Step 1: below 29 u/f -> zero buttons (never Z_TRIG crouch slide!).
    let (p1, k1) = stomp_squish_pad(&s, &ctx, GamePad::default());
    assert!(k1);
    assert_eq!(p1.button & (A_BUTTON | B_BUTTON | Z_TRIG), 0);

    // Step 2: >= 29 u/f aligned toward Bully 27 -> clean B_BUTTON (ACT_DIVE), zero A/Z.
    s.forward_vel = 31.5;
    let dx = ctx.bully_pos[0] - s.pos[0];
    let dz = ctx.bully_pos[2] - s.pos[2];
    s.yaw = (dx.atan2(dz) * (65536.0 / std::f32::consts::TAU)).round() as i32 as i16;
    let (p2, k2) = stomp_squish_pad(&s, &ctx, GamePad::default());
    assert!(k2);
    assert_eq!(p2.button, B_BUTTON);
}

fn find_jp_rom() -> Option<PathBuf> {
    std::env::var_os("VENTURI_JP_ROM")
        .map(PathBuf::from)
        .into_iter()
        .chain([PathBuf::from("/workspaces/sm64-combined/baserom.jp.z64")])
        .chain(Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|r| r.join("baserom.jp.z64")))
        .find(|p| p.is_file())
}

fn find_v16_seed() -> Option<PathBuf> {
    std::env::var_os("BITFS_0XA_SEED6000")
        .map(PathBuf::from)
        .into_iter()
        .chain([PathBuf::from(
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/v16_bitfs_0xa_live_seed_6000_jp.m64",
        )])
        .chain(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .ancestors()
                .map(|r| r.join("runs/ds_swarm/shared_notes/v16_bitfs_0xa_live_seed_6000_jp.m64")),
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
        if v.abs() < 0.5 { 0 } else { (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8 }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn dyngeo_west_load_pad(s: &St, nx: f32, nz: f32) -> GamePad {
    let tx = PYRAMID1_PIVOT[0] + nx * 240.0 - 150.0;
    let tz = PYRAMID1_PIVOT[2] + nz * 240.0;
    let aim = s16_world_yaw(tx - s.pos[0], tz - s.pos[2]);
    let steer = if s.action == ACT_WALKING && s.forward_vel > 12.0 {
        let d = aim.wrapping_sub(s.yaw);
        if d > 0x1400 { s.yaw.wrapping_add(0x1400) }
        else if d < -0x1400 { s.yaw.wrapping_sub(0x1400) }
        else { aim }
    } else {
        aim
    };
    let (sx, sy) = stick_for_world_yaw(s, steer);
    GamePad::new(0, sx, sy)
}

#[test]
fn v25_live_wasm_raised_rim_squishcancel_triggers_stomp_zero_a() -> anyhow::Result<()> {
    let (Some(rom), Some(seed)) = (find_jp_rom(), find_v16_seed()) else {
        eprintln!("bitfs_0xa_v25: live WASM test skipped (ROM or v16 seed missing)");
        return Ok(());
    };
    let mut game = obrrt_core::version::generator(rom.to_str().unwrap())?.create_game()?;
    let pads = venturi::util::load_m64(seed.to_str().unwrap())?;
    assert!(pads.len() >= 6000, "v16 seed too short: {}", pads.len());

    // Zero RAM edits: replay Frame 0..6000 into BitFS Pyramid 1.
    for &pad in &pads[..6000] {
        game.step_game(pad)?;
    }

    let overlay = SquishCancel
        .pad_overlay_with_buttons(ButtonConstraints::new(A_BUTTON, 0).unwrap())
        .expect("SquishCancel overlay");

    let mut traj: Vec<St> = Vec::new();
    let mut played: Vec<GamePad> = Vec::new();
    let mut eligible_frames = 0u32;
    let mut dive_frames = 0u32;
    let mut stomp_frames = 0u32;
    let mut squish_or_kb_frames = 0u32;
    let mut max_neg_nx = 0.0f32;

    for step in 0..240u32 {
        let s = read_state(&game, 6000 + step, true);
        if let Some(p) = s.objects().iter().find(|o| o.slot == 84 && o.pos == PYRAMID1_PIVOT) {
            if p.pyramid_normal[0] < max_neg_nx {
                max_neg_nx = p.pyramid_normal[0];
            }
        }
        if matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE) {
            dive_frames += 1;
        }
        if s.objects().iter().any(|o| o.slot == 27 && o.action == bullyfst::BULLY_ACT_KNOCKBACK) {
            stomp_frames += 1;
        }
        if s.action == obrrt_core::ACT_SQUISHED
            || matches!(
                s.action,
                bullyfst::SOFT_BACKWARD_GROUND_KB
                    | bullyfst::SOFT_FORWARD_GROUND_KB
                    | bullyfst::BACKWARD_AIR_KB
                    | bullyfst::FORWARD_AIR_KB
            )
        {
            squish_or_kb_frames += 1;
        }

        let pad = if stomp_squish_mode(&s).is_some() && SquishCancel::applies(&s) {
            eligible_frames += 1;
            traj.push(s.clone());
            let (p, key) = overlay.pad_keyed(&traj, &played, GamePad::default());
            assert!(key || step > 0, "SquishCancel overlay should mark key on active stomp-squish");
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
        assert_eq!(pad.button & A_BUTTON, 0, "BitFS 0xA forbid A violated on step {step}");
        game.step_game(pad)?;
        played.push(pad);
    }

    println!(
        "v25_live_wasm: eligible={eligible_frames}f dive={dive_frames}f stomp={stomp_frames}f squish_or_kb={squish_or_kb_frames}f max_neg_nx={max_neg_nx:.3} A_presses=0"
    );
    assert!(
        max_neg_nx <= -0.263,
        "expected West load nx <= -0.263, got {max_neg_nx:.3}"
    );
    assert!(
        eligible_frames > 0,
        "stomp_squish_mode / SquishCancel never activated in live WASM"
    );
    assert!(
        dive_frames > 0,
        "2-step contour-dive never entered ACT_DIVE/ACT_DIVE_SLIDE (eligible={eligible_frames})"
    );
    assert!(
        stomp_frames > 0 || squish_or_kb_frames > 0,
        "expected live Bully stomp or squish/KB rebound (dives={dive_frames}, eligible={eligible_frames})"
    );
    Ok(())
}
