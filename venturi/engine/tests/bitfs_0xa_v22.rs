//! BitFS 0xA v22 tests: 3-frame open-air stomp-squish (4.132×), ACT_FREEFALL_LAND
//! OOB-hold 2f (3.000× re-bounce), SquishCancel eligibility gate fix, atlas wiring.
//!
//! All tests run without a ROM (pure JSON + bullyfst model checks).
use obrrt_objectives::inverse::bullyfst::{
    ACT_FREEFALL_LAND, GROUNDED_HIT_INVINC_COOLDOWN, PERPENDICULAR_RATIO,
    STEEP_SQUISH_RELEASE_FACTOR, STOMP_INVINC_TIMER, STOMP_PUSH_DIST,
    SMALL_BULLY_RADIUS, MARIO_RADIUS,
    oob_hold_rebounce_speed, stomp_squish_cycles_to_qstep4,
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

fn oob_battery(atlas: &serde_json::Value) -> &serde_json::Value {
    let children = bitfs_children(atlas);
    let bully_near = find_child(children, "BitFSBullyNear");
    let bn_children = bully_near["children"].as_array().unwrap();
    find_child(bn_children, "BitFSBullyOobBattery")
}

// ---------------------------------------------------------------------------
// 1. Atlas v22 structure
// ---------------------------------------------------------------------------

#[test]
fn v22_atlas_references_v22() {
    let atlas = atlas_json();
    let doc = atlas["doc"].as_str().unwrap();
    assert!(doc.contains("v22"), "atlas doc should reference v22: {doc}");
    assert!(doc.contains("stomp-squish"), "atlas doc should mention stomp-squish");
    assert!(doc.contains("OOB-hold"), "atlas doc should mention OOB-hold");
    assert!(doc.contains("eligibility gate"), "atlas doc should mention eligibility gate fix");
}

// ---------------------------------------------------------------------------
// 2. Stomp push distance: 115.0u (decomp push_mario_out_of_object)
// ---------------------------------------------------------------------------

#[test]
fn v22_stomp_push_dist_is_115() {
    let expected = SMALL_BULLY_RADIUS + MARIO_RADIUS + 5.0;
    assert!((STOMP_PUSH_DIST - expected).abs() < 0.01,
        "STOMP_PUSH_DIST = {STOMP_PUSH_DIST}, expected bully_r + mario_r + 5 = {expected}");
    assert!((STOMP_PUSH_DIST - 115.0).abs() < 1.0,
        "STOMP_PUSH_DIST should be ~115.0u, got {STOMP_PUSH_DIST}");
}

// ---------------------------------------------------------------------------
// 3. Stomp branch invincTimer = 0 (INT_ATTACK_NOT_FROM_BELOW)
// ---------------------------------------------------------------------------

#[test]
fn v22_stomp_gives_zero_invinc_timer() {
    assert_eq!(STOMP_INVINC_TIMER, 0,
        "INT_ATTACK_NOT_FROM_BELOW stomp leaves invincTimer = 0, not 3");
}

// ---------------------------------------------------------------------------
// 4. ACT_FREEFALL_LAND OOB-cancel 2-frame hold
// ---------------------------------------------------------------------------

#[test]
fn v22_freefall_land_action_id() {
    assert_eq!(ACT_FREEFALL_LAND, 0x0400_0471);
}

#[test]
fn v22_grounded_hit_invinc_cooldown_is_2() {
    assert_eq!(GROUNDED_HIT_INVINC_COOLDOWN, 2,
        "invincTimer: 2→1→0 gives exactly 2 frames of OOB-hold");
}

// ---------------------------------------------------------------------------
// 5. Re-bounce multiplier: 4.132 × (53/73) ≈ 3.000
// ---------------------------------------------------------------------------

#[test]
fn v22_oob_hold_rebounce_multiplier() {
    let combined = STEEP_SQUISH_RELEASE_FACTOR * PERPENDICULAR_RATIO;
    assert!((combined - 3.0).abs() < 0.01,
        "4.132 × (53/73) = {combined:.4}, expected ≈ 3.000");
}

#[test]
fn v22_oob_hold_rebounce_speed_at_known_values() {
    let bully_fv = 790_000.0f32;
    let result = oob_hold_rebounce_speed(bully_fv);
    let expected = bully_fv * 3.0;
    assert!((result - expected).abs() / expected < 0.01,
        "rebounce({bully_fv}) = {result}, expected bully_fv * 3.0 = {expected}");
}

// ---------------------------------------------------------------------------
// 6. Stomp-squish cycle chain reaches Q-step 4
// ---------------------------------------------------------------------------

#[test]
fn v22_stomp_squish_cycles_reach_qstep4() {
    let v0 = 61.65f32;
    let cycles = stomp_squish_cycles_to_qstep4(v0);
    assert!(cycles > 0 && cycles <= 30,
        "stomp-squish cycles from v0={v0}: {cycles}, expected 1..30");
}

// ---------------------------------------------------------------------------
// 7. Atlas: BitFSBullyOobBattery has stomp-squish East-rim DynGeo
// ---------------------------------------------------------------------------

#[test]
fn v22_oob_battery_east_rim_stomp_squish_dyngeo() {
    let atlas = atlas_json();
    let battery = oob_battery(&atlas);
    let bd = battery["params"]["bound_directives"].as_array().unwrap();

    let east_rim = bd.iter().find(|d| {
        d["kind"] == "Inverse::DynGeo"
            && d["target"]["kind"] == "PyramidTilt"
            && d["target"]["slot"] == 84
            && (d["target"]["nx"].as_f64().unwrap_or(0.0) - (-0.34)).abs() < 0.02
            && (d["target"]["nz"].as_f64().unwrap_or(0.0) - (-0.42)).abs() < 0.02
    });
    assert!(east_rim.is_some(),
        "BullyOobBattery must have East-rim stomp-squish DynGeo (nx≈-0.34, nz≈-0.42)");
    let w = east_rim.unwrap()["weight"].as_f64().unwrap();
    assert!(w >= 4.0, "East-rim stomp-squish DynGeo weight {w} should be >= 4.0");
}

// ---------------------------------------------------------------------------
// 8. Atlas: OobBattery has walking + dive in actions
// ---------------------------------------------------------------------------

#[test]
fn v22_oob_battery_has_walking_and_dive_actions() {
    let atlas = atlas_json();
    let battery = oob_battery(&atlas);
    let actions = battery["params"]["actions"].as_array().unwrap();
    let has_walking = actions.iter().any(|a| a.as_str() == Some("walking"));
    let has_dive = actions.iter().any(|a| a.as_str() == Some("dive"));
    assert!(has_walking, "BullyOobBattery actions must include walking");
    assert!(has_dive, "BullyOobBattery actions must include dive for stomp-squish approach");
}

// ---------------------------------------------------------------------------
// 9. Atlas: OobBattery retains peak-tilt DynGeo for PU lift
// ---------------------------------------------------------------------------

#[test]
fn v22_oob_battery_retains_peak_tilt_dyngeo() {
    let atlas = atlas_json();
    let battery = oob_battery(&atlas);
    let bd = battery["params"]["bound_directives"].as_array().unwrap();

    let peak = bd.iter().find(|d| {
        d["kind"] == "Inverse::DynGeo"
            && d["target"]["kind"] == "PyramidTilt"
            && d["target"]["slot"] == 84
            && (d["target"]["nx"].as_f64().unwrap_or(0.0) - (-0.35)).abs() < 0.02
            && (d["target"]["nz"].as_f64().unwrap_or(0.0) - (-0.60)).abs() < 0.02
    });
    assert!(peak.is_some(),
        "BullyOobBattery must retain peak-tilt DynGeo (-0.35, -0.60) for PU lift");
}

// ---------------------------------------------------------------------------
// 10. SquishCancel weight is positive in OobBattery
// ---------------------------------------------------------------------------

#[test]
fn v22_squish_cancel_weight_in_battery() {
    let atlas = atlas_json();
    let battery = oob_battery(&atlas);
    let w = battery["params"]["directive_weights"]["Tech::SquishCancel"]
        .as_f64()
        .unwrap_or(0.0);
    assert!(w >= 20.0, "Tech::SquishCancel weight in OobBattery = {w}, expected >= 20.0");
}
