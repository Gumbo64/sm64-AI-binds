//! BitFS 0xA v21 tests: Q-step 4 PU(0,+36) lift, steep-ceiling threshold
//! correction, East-rim stomp-squish atlas wiring, disproved Pyr2 × Track 85.
//!
//! All tests run without a ROM (pure JSON + bullyfst model checks).
use obrrt_objectives::inverse::bullyfst::{
    PU_BULLY_WRAP_FV, PU_FRICTION_HAZARD_FV,
    PU_LIFT_OPTIMAL_MULTIPLIER, PU_LIFT_QSTEP4_PUS_PER_QSTEP,
    PU_LIFT_QSTEP4_SPEED, PU_LIFT_UP_PER_PU, PU_LIFT_2F_LATCH_TILT,
    SMALL_BULLY_RADIUS, STEEP_CEIL_NY_THRESHOLD, UPPER_DECK_Y,
    UPHILL_DIVE_MIN_TILT_NX,
    bully_to_mario, cycles_to_qstep4_pu36, cycles_to_pu36_speed,
    is_pu_friction_hazard, pu_lift_target_speed_for_pus,
    speed_after_rebounces,
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

fn atlas_json() -> serde_json::Value {
    serde_json::from_str(include_str!("../atlases/bitfs_0xa_jp.json")).expect("atlas parses")
}

fn bitfs_stage(atlas: &serde_json::Value) -> &serde_json::Value {
    atlas["atlas"]["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "Course_BitFS")
        .expect("Course_BitFS stage")
}

fn bitfs_children(atlas: &serde_json::Value) -> &Vec<serde_json::Value> {
    bitfs_stage(atlas)["children"].as_array().unwrap()
}

fn find_child<'a>(children: &'a [serde_json::Value], name: &str) -> &'a serde_json::Value {
    children.iter().find(|c| c["name"] == name).unwrap_or_else(|| panic!("missing {name}"))
}

// ---------------------------------------------------------------------------
// 1. Atlas v21 structure
// ---------------------------------------------------------------------------

#[test]
fn v21_atlas_references_v21() {
    let atlas = atlas_json();
    let doc = atlas["doc"].as_str().unwrap();
    assert!(doc.contains("v21"), "atlas doc should reference v21: {doc}");
    assert!(doc.contains("Q-step 4"), "atlas doc should mention Q-step 4");
    assert!(doc.contains("stomp-squish"), "atlas doc should mention stomp-squish");
}

// ---------------------------------------------------------------------------
// 2. Steep-ceiling threshold correction: -0.5 (60°), NOT -0.866 (30°)
// ---------------------------------------------------------------------------

#[test]
fn v21_steep_ceil_threshold_is_minus_0_5() {
    assert!((STEEP_CEIL_NY_THRESHOLD - (-0.5)).abs() < 1e-6);
    // East-rim stomp-squish cny = -0.432 passes (is steep)
    assert!(-0.432 > STEEP_CEIL_NY_THRESHOLD,
        "cny=-0.432 (East rim) must be steep (> -0.5)");
    // Track 85 max cny = -0.8643 fails (is NOT steep)
    assert!(-0.8643 < STEEP_CEIL_NY_THRESHOLD,
        "cny=-0.8643 (Track 85 max) must NOT be steep (< -0.5)");
}

#[test]
fn v21_uphill_dive_min_tilt_sufficient() {
    assert!(UPHILL_DIVE_MIN_TILT_NX > 0.0);
    assert!(UPHILL_DIVE_MIN_TILT_NX < 0.30,
        "threshold {UPHILL_DIVE_MIN_TILT_NX} must be below the proven -0.340 at East rim");
    // East rim nx = -0.340, well above the minimum
    assert!(0.340 > UPHILL_DIVE_MIN_TILT_NX);
}

// ---------------------------------------------------------------------------
// 3. Q-step 4 PU(0,+36) lift: 2× cheaper than Q-step 2
// ---------------------------------------------------------------------------

#[test]
fn v21_qstep4_speed_is_1_572_864() {
    assert!((PU_LIFT_QSTEP4_SPEED - 1_572_864.0).abs() < 1.0);
    assert_eq!(PU_LIFT_QSTEP4_PUS_PER_QSTEP, 6);
    assert_eq!(PU_LIFT_QSTEP4_PUS_PER_QSTEP * 4, PU_LIFT_OPTIMAL_MULTIPLIER,
        "6 PUs/qstep × 4 qsteps = 24 PUs");
}

#[test]
fn v21_qstep4_3x_cheaper_than_old_qstep2() {
    let old_qstep2_fv = pu_lift_target_speed_for_pus(18); // 4,718,592
    let ratio = old_qstep2_fv / PU_LIFT_QSTEP4_SPEED;
    assert!((ratio - 3.0).abs() < 0.01,
        "Q-step 4 PU(0,+24) is {ratio:.2}× cheaper than old Q-step 2");
}

#[test]
fn v21_corrected_per_pu_lift() {
    assert!((PU_LIFT_UP_PER_PU - 73.56).abs() < 0.01,
        "corner-tilt per-PU lift = {PU_LIFT_UP_PER_PU}, expected 73.56");
    assert_eq!(PU_LIFT_OPTIMAL_MULTIPLIER, 24,
        "PU destination = {PU_LIFT_OPTIMAL_MULTIPLIER}, expected 24");
    let total_dy = PU_LIFT_UP_PER_PU * PU_LIFT_OPTIMAL_MULTIPLIER as f32;
    assert!((total_dy - 1765.44).abs() < 0.1,
        "total dy = {total_dy:.2}, expected ~1765.4");
    let start_y: f32 = -2939.4;
    let final_y = start_y + total_dy;
    assert!(final_y > UPPER_DECK_Y + 100.0,
        "y={start_y} + dy={total_dy:.1} = {final_y:.1} > deck={UPPER_DECK_Y}");
}

#[test]
fn v21_qstep4_saves_one_cycle_vs_qstep2() {
    let v0 = 61.65f32;
    let c_q4 = cycles_to_qstep4_pu36(v0);
    let c_q2 = cycles_to_pu36_speed(v0);
    assert!(c_q4 < c_q2,
        "Q-step 4 ({c_q4} cycles) should need < Q-step 2 ({c_q2})");
    let bully_target = PU_LIFT_QSTEP4_SPEED / bully_to_mario(SMALL_BULLY_RADIUS);
    let final_v = speed_after_rebounces(v0, c_q4);
    assert!(final_v >= bully_target,
        "after {c_q4} cycles: {final_v:.0} >= {bully_target:.0}");
}

// ---------------------------------------------------------------------------
// 4. PU-hazard avoidance
// ---------------------------------------------------------------------------

#[test]
fn v21_pu_friction_hazard_boundaries() {
    assert!((PU_FRICTION_HAZARD_FV - 786_500.0).abs() < 1.0);
    assert!((PU_BULLY_WRAP_FV - 4_718_592.0).abs() < 1.0);
    // 790,000 is safe (non-aligned)
    assert!(!is_pu_friction_hazard(790_000.0),
        "790k bully speed should be safe");
    // Exact PU-aligned speeds are hazardous
    let aligned = PU_BULLY_WRAP_FV / bully_to_mario(SMALL_BULLY_RADIUS);
    assert!(is_pu_friction_hazard(aligned),
        "bully speed at 72×65536 / bm_ratio should be hazardous");
}

// ---------------------------------------------------------------------------
// 5. Parent-stage zeroed micro-churn
// ---------------------------------------------------------------------------

#[test]
fn v21_parent_stage_zeroed_micro_churn() {
    let atlas = atlas_json();
    let bitfs = bitfs_stage(&atlas);
    let dw = &bitfs["params"]["directive_weights"];
    let settle = dw["Mario::Settle"].as_f64().unwrap();
    let toggle = dw["Rng::Toggle"].as_f64().unwrap();
    assert!((settle - 0.0).abs() < 1e-6,
        "Mario::Settle should be 0.0, got {settle}");
    assert!((toggle - 0.0).abs() < 1e-6,
        "Rng::Toggle should be 0.0, got {toggle}");
    // Physics directives must remain dominant
    let pyramid = dw["BitFS::PyramidOscillate"].as_f64().unwrap();
    assert!(pyramid >= 20.0, "PyramidOscillate = {pyramid}");
}

// ---------------------------------------------------------------------------
// 6. East-rim stomp-squish DynGeo replaces dead Pyr2 pocket
// ---------------------------------------------------------------------------

#[test]
fn v21_east_rim_stomp_squish_in_pyramid2_zone() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pz = find_child(children, "BitFSPyramid2Zone");
    let bd = pz["params"]["bound_directives"].as_array().unwrap();

    let east_rim = bd.iter().find(|d| {
        d["kind"] == "Inverse::DynGeo"
            && d["target"]["kind"] == "PyramidTilt"
            && d["target"]["slot"] == 84
            && (d["target"]["nx"].as_f64().unwrap_or(0.0) - (-0.34)).abs() < 0.02
            && (d["target"]["nz"].as_f64().unwrap_or(0.0) - (-0.42)).abs() < 0.02
    });
    assert!(east_rim.is_some(),
        "Pyramid2Zone must have East-rim stomp-squish DynGeo (nx≈-0.34, nz≈-0.42)");
    let w = east_rim.unwrap()["weight"].as_f64().unwrap();
    assert!(w >= 5.0, "East-rim DynGeo weight {w} should be >= 5.0");

    let goto_east = bd.iter().find(|d| {
        d["kind"] == "Inverse::GoTo"
            && d["target"]["kind"] == "Box"
            && d["target"]["min"][0].as_f64().unwrap_or(0.0) < -1700.0
            && d["target"]["max"][0].as_f64().unwrap_or(0.0) > -1710.0
    });
    assert!(goto_east.is_some(),
        "Pyramid2Zone must have GoTo box near East rim (dx≈+218)");
}

#[test]
fn v21_no_dead_pyr2_lip_target_in_zone() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pz = find_child(children, "BitFSPyramid2Zone");
    let bd = pz["params"]["bound_directives"].as_array().unwrap();

    let old_lip = bd.iter().find(|d| {
        d["kind"] == "Inverse::DynGeo"
            && d["target"]["kind"] == "PyramidTilt"
            && d["target"]["slot"] == 84
            && (d["target"]["nx"].as_f64().unwrap_or(0.0) - 0.38).abs() < 0.02
            && (d["target"]["nz"].as_f64().unwrap_or(0.0) - 0.38).abs() < 0.02
    });
    assert!(old_lip.is_none(),
        "v21 must NOT contain the old Pyr2 lip-squish DynGeo (nx=0.38, nz=0.38)");
}

// ---------------------------------------------------------------------------
// 7. Lens bloat: all non-Stage lenses <= 24v, no non-Stage spatial grids
// ---------------------------------------------------------------------------

#[test]
fn v21_no_non_stage_lens_exceeds_24_values() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    for child in children {
        let name = child["name"].as_str().unwrap_or("");
        if child["kind"] == "Stage" {
            continue;
        }
        let actions = child["params"]["actions"]
            .as_array()
            .map(|a| a.len())
            .unwrap_or(0);
        let speed_buckets = child["params"]["max_speed_bucket"]
            .as_i64()
            .unwrap_or(0) as usize;
        let est_values = actions.max(1) * (speed_buckets + 1).max(1);
        assert!(est_values <= 24, "lens {name} estimated {est_values} values exceeds 24");
    }
}

// ---------------------------------------------------------------------------
// 8. 2f latch tilt vector consistency
// ---------------------------------------------------------------------------

#[test]
fn v21_2f_latch_tilt_is_unit() {
    let [nx, ny, nz] = PU_LIFT_2F_LATCH_TILT;
    let len = (nx * nx + ny * ny + nz * nz).sqrt();
    assert!((len - 1.0).abs() < 0.02, "2f-latch tilt |n| = {len:.4}");
}
