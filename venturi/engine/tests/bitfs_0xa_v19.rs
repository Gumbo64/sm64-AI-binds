//! BitFS 0xA v19 tests: atlas v19 lens scoping validation, GA cost-min
//! floor verification, and v18b extraction/rebounce physics model.
//!
//! All tests run without a ROM (pure JSON + bullyfst model checks).
use obrrt_objectives::inverse::bullyfst::{
    self, EXTRACT_HITBOX_TOP, PU_SPEED_THRESHOLD, REBOUNCE_MULTIPLIER,
    SQUISH_LEFT_GROUND_MIN_Y, STEEP_SQUISH_RELEASE_FACTOR,
    cycles_to_pu_speed, in_goldilocks_band, speed_after_rebounces,
};

// ---------------------------------------------------------------------------
// 1. Atlas v19 structure validation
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

#[test]
fn v19_atlas_parses_and_has_expected_version() {
    let atlas = atlas_json();
    assert_eq!(atlas["version"], "jp");
    assert_eq!(atlas["name"], "Bitfs0xAJpAtlas");
    let doc = atlas["doc"].as_str().unwrap();
    assert!(doc.contains("v19"), "atlas doc should reference v19");
}

// ---------------------------------------------------------------------------
// 2. PauseGt scoped away from Pyramid 1 OOB zone
// ---------------------------------------------------------------------------

#[test]
fn v19_pause_gt_excludes_pyramid1() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pgt = find_child(children, "BitFSPyramidTrackPauseGt");
    let cx = pgt["params"]["center"][0].as_f64().unwrap();
    let cy = pgt["params"]["center"][1].as_f64().unwrap();
    let cz = pgt["params"]["center"][2].as_f64().unwrap();
    let r = pgt["params"]["radius"].as_f64().unwrap();

    // Pyramid 1 center is at approximately (-1945, -2918, -715)
    let dx = cx - (-1945.0);
    let dy = cy - (-2918.0);
    let dz = cz - (-715.0);
    let dist = (dx * dx + dy * dy + dz * dz).sqrt();
    assert!(
        dist > r + 100.0,
        "PauseGt center ({cx},{cy},{cz}) r={r} must NOT cover Pyramid 1 (-1945,-2918,-715), dist={dist}"
    );

    // Should still cover the Track 85 boarding zone (x ∈ [-1500, -700])
    let track_x = -1200.0;
    let track_z = -200.0;
    let td = ((cx - track_x).powi(2) + (cy - (-2900.0)).powi(2) + (cz - track_z).powi(2)).sqrt();
    assert!(
        td < r,
        "PauseGt must cover Track 85 boarding area, dist={td} vs r={r}"
    );
}

// ---------------------------------------------------------------------------
// 3. BullyTrackEscort restricted to east region
// ---------------------------------------------------------------------------

#[test]
fn v19_bully_track_escort_excludes_pyramid1() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = find_child(children, "BitFSBullyNear");
    let escort = find_nested(near, "BullyTrackEscort");
    let min_x = escort["params"]["min"][0].as_f64().unwrap();
    assert!(
        min_x >= -1200.0,
        "BullyTrackEscort min_x={min_x} should be >= -1200 (east of Pyramid 1)"
    );
    assert!(
        min_x <= -900.0,
        "BullyTrackEscort min_x={min_x} should still cover shelf/track area"
    );
}

// ---------------------------------------------------------------------------
// 4. OOB battery zone micro-churn downweight
// ---------------------------------------------------------------------------

#[test]
fn v19_oob_battery_downweights_micro_churn() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = find_child(children, "BitFSBullyNear");
    let oob = find_nested(near, "BitFSBullyOobBattery");
    let dw = &oob["params"]["directive_weights"];
    assert!(!dw.is_null(), "OOB battery should have directive_weights");

    let settle = dw["Mario::Settle"].as_f64().unwrap_or(10.0);
    let toggle = dw["Rng::Toggle"].as_f64().unwrap_or(10.0);
    let gt = dw["Pause::GtPhase"].as_f64().unwrap_or(10.0);
    assert!(settle <= 1.0, "Mario::Settle weight {settle} should be <= 1.0 in OOB zone");
    assert!(toggle <= 1.0, "Rng::Toggle weight {toggle} should be <= 1.0 in OOB zone");
    assert!(gt <= 1.0, "Pause::GtPhase weight {gt} should be <= 1.0 in OOB zone");

    let pyramid = dw["BitFS::PyramidOscillate"].as_f64().unwrap_or(0.0);
    let dynge = dw["Inverse::DynGeo"].as_f64().unwrap_or(0.0);
    let squish = dw["Tech::SquishCancel"].as_f64().unwrap_or(0.0);
    assert!(pyramid >= 20.0, "PyramidOscillate should stay dominant in OOB zone");
    assert!(dynge >= 15.0, "DynGeo should be strong in OOB zone");
    assert!(squish >= 15.0, "SquishCancel should be strong in OOB zone");
}

#[test]
fn v19_oob_battery_has_extraction_directives() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = find_child(children, "BitFSBullyNear");
    let oob = find_nested(near, "BitFSBullyOobBattery");
    let bd = oob["params"]["bound_directives"].as_array().unwrap();
    assert!(bd.len() >= 3, "OOB battery should have >= 3 bound directives (SE tilt + extraction tilt + GoTo)");

    let dynge_count = bd.iter().filter(|d| d["kind"] == "Inverse::DynGeo").count();
    assert!(dynge_count >= 2, "need at least 2 DynGeo (SE tilt + extraction tilt)");

    let goto_count = bd.iter().filter(|d| d["kind"] == "Inverse::GoTo").count();
    assert!(goto_count >= 1, "need at least 1 GoTo for Goldilocks positioning");
}

// ---------------------------------------------------------------------------
// 5. Lens bloat cap validation
// ---------------------------------------------------------------------------

#[test]
fn v19_no_non_stage_lens_exceeds_24_values() {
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
        let est_values = (actions.max(1)) * (speed_buckets + 1).max(1);
        assert!(
            est_values <= 24,
            "lens {name} estimated {est_values} values exceeds 24"
        );
    }
}

// ---------------------------------------------------------------------------
// 6. v18b extraction + re-bounce physics (cross-checks with bullyfst)
// ---------------------------------------------------------------------------

#[test]
fn v19_extraction_above_squish_ceiling() {
    assert!(
        EXTRACT_HITBOX_TOP > SQUISH_LEFT_GROUND_MIN_Y,
        "extracted bully hitbox top {} must be above squish ceiling {}",
        EXTRACT_HITBOX_TOP,
        SQUISH_LEFT_GROUND_MIN_Y
    );
    let gap = EXTRACT_HITBOX_TOP - SQUISH_LEFT_GROUND_MIN_Y;
    assert!(
        (gap - 23.0).abs() < 1e-3,
        "gap should be 23u, got {gap}"
    );
}

#[test]
fn v19_rebounce_7_cycles_to_pu() {
    let v0 = 61.65f32;
    let target = PU_SPEED_THRESHOLD * 2.0;
    let cycles = cycles_to_pu_speed(v0, target);
    assert!(cycles <= 8, "should reach 2 PU speed in <= 8 cycles, got {cycles}");

    let after_7 = speed_after_rebounces(v0, 7);
    assert!(
        after_7 > 100_000.0,
        "7 cycles from 61.65 should exceed 100k: got {after_7}"
    );
}

#[test]
fn v19_goldilocks_band_contains_safe_hits() {
    assert!(in_goldilocks_band(-15.0));
    assert!(in_goldilocks_band(-12.48));
    assert!(in_goldilocks_band(-9.0));
    assert!(in_goldilocks_band(-22.0));
    assert!(!in_goldilocks_band(-8.0));
    assert!(!in_goldilocks_band(-23.0));
    assert!(!in_goldilocks_band(0.0));
}

#[test]
fn v19_steep_squish_release_eliminates_extraction_gap() {
    let v18b_fv = 51.53f32;
    let released = v18b_fv * STEEP_SQUISH_RELEASE_FACTOR;
    assert!(
        released > 200.0,
        "v18b extraction speed {v18b_fv} * 4.132 = {released} should exceed 200 u/f"
    );
    let rebounced = released * bullyfst::PERPENDICULAR_RATIO;
    assert!(
        (rebounced / v18b_fv - REBOUNCE_MULTIPLIER).abs() < 0.1,
        "full cycle should be ~3x: {rebounced} / {v18b_fv} = {}",
        rebounced / v18b_fv
    );
}
