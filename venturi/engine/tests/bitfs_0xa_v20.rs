//! BitFS 0xA v20 tests: PU(0,+36) peak-tilt lift (v21-corrected from v20's
//! PU(0,+18) Q-step 2 miscount), PauseGt debloat, parent-stage micro-churn
//! downweight, Pyramid 2 squish pocket wiring.
//!
//! All tests run without a ROM (pure JSON + bullyfst model checks).
use obrrt_objectives::inverse::bullyfst::{
    BITFS_LAVA_Y, PU_LIFT_OPTIMAL_MULTIPLIER,
    PU_LIFT_UP_PER_PU, PYR1_SQUISH_TRACK_PHASE,
    PYR2_SQUISH_EAST_X, PYR2_SQUISH_FLOOR_H, PYR2_SQUISH_GAP_RANGE,
    PYR2_SQUISH_TRACK_PHASE, PYR2_SQUISH_WEST_X,
    SMALL_BULLY_RADIUS, UPPER_DECK_Y,
    bully_to_mario, cycles_to_pu36_speed, cycles_to_pu_speed,
    pu_lift_target_speed_for_pus,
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

fn find_nested<'a>(parent: &'a serde_json::Value, name: &str) -> &'a serde_json::Value {
    parent["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == name)
        .unwrap_or_else(|| panic!("missing nested {name}"))
}

// ---------------------------------------------------------------------------
// 1. Atlas v20 structure
// ---------------------------------------------------------------------------

#[test]
fn v20_atlas_parses_and_references_v20() {
    let atlas = atlas_json();
    assert_eq!(atlas["version"], "jp");
    assert_eq!(atlas["name"], "Bitfs0xAJpAtlas");
    let doc = atlas["doc"].as_str().unwrap();
    assert!(doc.contains("v20") || doc.contains("v21"), "atlas doc should reference v20 or v21: {doc}");
    assert!(doc.contains("v19"), "atlas doc should still reference v19");
}

// ---------------------------------------------------------------------------
// 2. PauseGt debloat: gt_mod 16→4, radius 450→300, center east
// ---------------------------------------------------------------------------

#[test]
fn v20_pause_gt_reduced_to_mod4() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pgt = find_child(children, "BitFSPyramidTrackPauseGt");
    let gt_mod = pgt["params"]["gt_mod"].as_i64().unwrap();
    assert_eq!(gt_mod, 4, "gt_mod should be 4 (was 16), got {gt_mod}");
}

#[test]
fn v20_pause_gt_radius_tightened() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pgt = find_child(children, "BitFSPyramidTrackPauseGt");
    let r = pgt["params"]["radius"].as_f64().unwrap();
    assert!(r <= 320.0, "PauseGt radius {r} should be <= 320 (was 450)");
    assert!(r >= 250.0, "PauseGt radius {r} still needs to cover Track 85 boarding");
}

#[test]
fn v20_pause_gt_silent_during_pyramid1_rebounce() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pgt = find_child(children, "BitFSPyramidTrackPauseGt");
    let cx = pgt["params"]["center"][0].as_f64().unwrap();
    let cy = pgt["params"]["center"][1].as_f64().unwrap();
    let cz = pgt["params"]["center"][2].as_f64().unwrap();
    let r = pgt["params"]["radius"].as_f64().unwrap();

    // Pyramid 1 center at (-1945, -2918, -715)
    let pyr1_dist = ((cx - (-1945.0)).powi(2)
        + (cy - (-2918.0)).powi(2)
        + (cz - (-715.0)).powi(2))
    .sqrt();
    assert!(
        pyr1_dist > r + 300.0,
        "PauseGt must be far from Pyramid 1: dist={pyr1_dist:.0} vs r+300={:.0}",
        r + 300.0
    );

    // Mario during re-bounce (f=6800..7118) is at approximately x ∈ [-2200, -1500]
    // Worst case: Mario at (-1500, -2918, -400) during transit
    let transit_dist = ((cx - (-1500.0)).powi(2)
        + (cy - (-2918.0)).powi(2)
        + (cz - (-400.0)).powi(2))
    .sqrt();
    assert!(
        transit_dist > r,
        "PauseGt must not reach Mario in transit: dist={transit_dist:.0} vs r={r:.0}"
    );

    // Should still cover Track 85 boarding (-1200, -2900, -200)
    let track_dist = ((cx - (-1200.0)).powi(2)
        + (cy - (-2900.0)).powi(2)
        + (cz - (-200.0)).powi(2))
    .sqrt();
    assert!(
        track_dist < r,
        "PauseGt must still cover Track 85 boarding: dist={track_dist:.0} vs r={r:.0}"
    );
}

// ---------------------------------------------------------------------------
// 3. Parent-stage micro-churn downweight
// ---------------------------------------------------------------------------

#[test]
fn v20_parent_stage_downweights_micro_churn() {
    let atlas = atlas_json();
    let bitfs = bitfs_stage(&atlas);
    let dw = &bitfs["params"]["directive_weights"];

    let settle = dw["Mario::Settle"].as_f64().unwrap_or(10.0);
    let toggle = dw["Rng::Toggle"].as_f64().unwrap_or(10.0);
    let gt = dw["Pause::GtPhase"].as_f64().unwrap_or(10.0);

    assert!(settle <= 3.0, "Mario::Settle {settle} should be <= 3.0 on parent stage");
    assert!(toggle <= 3.0, "Rng::Toggle {toggle} should be <= 3.0 on parent stage");
    assert!(gt <= 4.0, "Pause::GtPhase {gt} should be <= 4.0 on parent stage (was 8.0)");

    let pyramid = dw["BitFS::PyramidOscillate"].as_f64().unwrap_or(0.0);
    let dynge = dw["Inverse::DynGeo"].as_f64().unwrap_or(0.0);
    let squish = dw["Tech::SquishCancel"].as_f64().unwrap_or(0.0);
    assert!(pyramid >= 20.0, "PyramidOscillate should stay dominant: {pyramid}");
    assert!(dynge >= 15.0, "DynGeo should stay strong: {dynge}");
    assert!(squish >= 15.0, "SquishCancel should stay strong: {squish}");
}

// ---------------------------------------------------------------------------
// 4. PU(0,+18) peak-tilt DynGeo wired in OOB battery
// ---------------------------------------------------------------------------

#[test]
fn v20_oob_battery_has_peak_tilt_dyngeo() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = find_child(children, "BitFSBullyNear");
    let oob = find_nested(near, "BitFSBullyOobBattery");
    let bd = oob["params"]["bound_directives"].as_array().unwrap();

    let peak_tilt = bd.iter().find(|d| {
        d["kind"] == "Inverse::DynGeo"
            && d["target"]["kind"] == "PyramidTilt"
            && d["target"]["slot"] == 84
            && (d["target"]["nx"].as_f64().unwrap_or(0.0) - (-0.35)).abs() < 0.01
            && (d["target"]["nz"].as_f64().unwrap_or(0.0) - (-0.60)).abs() < 0.01
    });
    assert!(
        peak_tilt.is_some(),
        "OOB battery must have DynGeo peak-tilt (nx=-0.35, nz=-0.60) for PU(0,+18)"
    );
    let w = peak_tilt.unwrap()["weight"].as_f64().unwrap();
    assert!(w >= 4.0, "peak-tilt DynGeo weight {w} should be >= 4.0");
}

// ---------------------------------------------------------------------------
// 5. PU(0,+18) physics: constants & cycle reduction vs PU(0,+85)
// ---------------------------------------------------------------------------

#[test]
fn v20_pu24_speed_matches_v30_live_verified() {
    let fv = pu_lift_target_speed_for_pus(PU_LIFT_OPTIMAL_MULTIPLIER);
    assert!((fv - 6_291_456.0).abs() < 1.0, "PU(0,+24) fv = {fv}");
}

#[test]
fn v20_pu24_cheaper_than_pu85() {
    let fv24 = pu_lift_target_speed_for_pus(24);
    let fv85 = pu_lift_target_speed_for_pus(85);
    let ratio = fv85 / fv24;
    assert!(
        (ratio - 85.0 / 24.0).abs() < 0.01,
        "PU(0,+85)/PU(0,+24) = {ratio:.3}, expected ~{:.3}",
        85.0 / 24.0
    );
}

#[test]
fn v20_pu24_fewer_rebounce_cycles() {
    let v0 = 61.65f32;
    let c24 = cycles_to_pu36_speed(v0);
    let target_85 = pu_lift_target_speed_for_pus(85) / bully_to_mario(SMALL_BULLY_RADIUS);
    let c85 = cycles_to_pu_speed(v0, target_85);
    assert!(c24 < c85, "PU(0,+24) = {c24} cycles vs PU(0,+85) = {c85}");
    let saved = c85 - c24;
    assert!(saved >= 1, "should save at least 1 cycle, saved {saved}");
}

#[test]
fn v20_pu24_dy_clears_upper_deck() {
    let dy = PU_LIFT_UP_PER_PU * PU_LIFT_OPTIMAL_MULTIPLIER as f32;
    assert!(dy > 1700.0, "PU(0,+24) dy = {dy:.1}, must exceed 1700u");
    let start_y: f32 = -2939.4;
    let final_y = start_y + dy;
    assert!(
        final_y > UPPER_DECK_Y,
        "PU(0,+24) from y={start_y} -> y={final_y:.1}, deck={UPPER_DECK_Y}"
    );
}

// ---------------------------------------------------------------------------
// 6. Pyramid 2 squish pockets
// ---------------------------------------------------------------------------

#[test]
fn v20_pyr2_squish_earlier_than_pyr1() {
    assert!(
        PYR2_SQUISH_TRACK_PHASE < PYR1_SQUISH_TRACK_PHASE,
        "Pyramid 2 opens at t_ph={PYR2_SQUISH_TRACK_PHASE}, Pyramid 1 at {PYR1_SQUISH_TRACK_PHASE}"
    );
    let advantage = PYR1_SQUISH_TRACK_PHASE - PYR2_SQUISH_TRACK_PHASE;
    assert!(advantage >= 100, "should be ~110f earlier, got {advantage}f");
}

#[test]
fn v20_pyr2_squish_above_lava() {
    assert!(
        PYR2_SQUISH_FLOOR_H > BITFS_LAVA_Y,
        "Track 85 floor {PYR2_SQUISH_FLOOR_H} must be above lava {BITFS_LAVA_Y}"
    );
    let margin = PYR2_SQUISH_FLOOR_H - BITFS_LAVA_Y;
    assert!(margin >= 4.0, "need >= 4u above lava, got {margin}u");
}

#[test]
fn v20_pyr2_squish_gap_valid_for_input_squished() {
    assert!(PYR2_SQUISH_GAP_RANGE[0] >= 78.0, "gap min {} < 78u floor-snap", PYR2_SQUISH_GAP_RANGE[0]);
    assert!(PYR2_SQUISH_GAP_RANGE[1] <= 150.0, "gap max {} > 150u INPUT_SQUISHED", PYR2_SQUISH_GAP_RANGE[1]);
    assert!(PYR2_SQUISH_GAP_RANGE[0] < PYR2_SQUISH_GAP_RANGE[1]);
}

#[test]
fn v20_pyr2_mirror_symmetric_pockets() {
    let west_mid = (PYR2_SQUISH_WEST_X[0] + PYR2_SQUISH_WEST_X[1]) / 2.0;
    let east_mid = (PYR2_SQUISH_EAST_X[0] + PYR2_SQUISH_EAST_X[1]) / 2.0;
    let west_width = PYR2_SQUISH_WEST_X[1] - PYR2_SQUISH_WEST_X[0];
    let east_width = PYR2_SQUISH_EAST_X[1] - PYR2_SQUISH_EAST_X[0];
    assert!((west_width - east_width).abs() < 1.0, "pockets should be ~same width");
    assert!(west_mid < east_mid, "west is further west");
    let gap = east_mid - west_mid;
    assert!(gap > 200.0 && gap < 400.0, "pocket separation {gap}u");
}

// ---------------------------------------------------------------------------
// 7. Lens bloat: all non-Stage lenses <= 24v, no non-Stage spatial grids
// ---------------------------------------------------------------------------

#[test]
fn v20_no_non_stage_lens_exceeds_24_values() {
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

#[test]
fn v20_no_non_stage_spatial_grids() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    for child in children {
        let kind = child["kind"].as_str().unwrap_or("");
        let name = child["name"].as_str().unwrap_or("");
        if kind == "Stage" || kind == "Busy" {
            continue;
        }
        if matches!(kind, "PhaseLens" | "BitFSPyramidTilt" | "PauseGtLens" | "Near") {
            let grid = child["params"]["grid_log2"].as_i64().unwrap_or(0);
            assert!(grid == 0, "{name} ({kind}) has grid_log2={grid}, must be 0");
        }
        if matches!(kind, "Lens") {
            let grid = child["params"]["grid_log2"].as_i64().unwrap_or(0);
            assert!(grid == 0, "{name} has grid_log2={grid}, must be 0");
            let yaw = child["params"]["yaw_sectors"].as_i64().unwrap_or(0);
            assert!(yaw == 0, "{name} has yaw_sectors={yaw}, must be 0");
        }
    }
}

// ---------------------------------------------------------------------------
// 8. Validate atlas still passes existing invariants (backward compat)
// ---------------------------------------------------------------------------

#[test]
fn v20_atlas_still_has_zero_global_bound_directives() {
    let atlas = atlas_json();
    let bitfs = bitfs_stage(&atlas);
    let bd = bitfs["params"]["bound_directives"]
        .as_array()
        .map(|a| a.len())
        .unwrap_or(0);
    assert_eq!(bd, 0, "Course_BitFS should have 0 global bound_directives, got {bd}");
}

#[test]
fn v20_physics_directives_not_suppressed() {
    let atlas = atlas_json();
    let bitfs = bitfs_stage(&atlas);
    let dw = &bitfs["params"]["directive_weights"];
    let pyramid_osc = dw["BitFS::PyramidOscillate"].as_f64().unwrap();
    let dyngeo = dw["Inverse::DynGeo"].as_f64().unwrap();
    let squish = dw["Tech::SquishCancel"].as_f64().unwrap();
    let platform = dw["Platform::Board"].as_f64().unwrap();

    assert!(pyramid_osc >= 20.0);
    assert!(dyngeo >= 15.0);
    assert!(squish >= 15.0);
    assert!(platform >= 20.0);

    let settle = dw["Mario::Settle"].as_f64().unwrap();
    let toggle = dw["Rng::Toggle"].as_f64().unwrap();
    let gt = dw["Pause::GtPhase"].as_f64().unwrap();
    assert!(pyramid_osc > settle * 5.0, "PyramidOscillate must dominate Settle");
    assert!(dyngeo > toggle * 5.0, "DynGeo must dominate Toggle");
    assert!(squish > gt * 3.0, "SquishCancel must dominate GtPhase");
}
