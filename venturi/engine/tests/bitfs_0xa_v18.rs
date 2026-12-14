//! BitFS 0xA v18 tests: 30-instance atlas cleanup validation, lens bloat
//! regression guards, OOB bully battery physics model, and scoped directive
//! coverage.
//!
//! All tests run without a ROM (pure JSON + bullyfst model checks).
use obrrt_objectives::inverse::bullyfst::{
    self, OOB_ACTIVATE_FV, OOB_BULLY_HITBOX_TOP, OOB_EXTRACTION_GAP, PERPENDICULAR_RATIO,
    SMALL_BULLY_RADIUS, SQUISH_LEFT_GROUND_MIN_Y, UPPER_DECK_Y, full_charge_fst,
    oob_bumps_needed, oob_charge_speed, oob_speed_tier,
};

// ---------------------------------------------------------------------------
// 1. Atlas structure validation (no ROM needed)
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

#[test]
fn v18_atlas_parses_and_has_expected_structure() {
    let atlas = atlas_json();
    assert_eq!(atlas["version"], "jp");
    assert_eq!(atlas["name"], "Bitfs0xAJpAtlas");
    let bitfs = bitfs_stage(&atlas);
    assert_eq!(bitfs["params"]["level"], 19);
    assert_eq!(bitfs["params"]["area"], 1);
}

#[test]
fn v18_global_bound_directives_removed() {
    let atlas = atlas_json();
    let bitfs = bitfs_stage(&atlas);
    let bd = bitfs["params"]["bound_directives"]
        .as_array()
        .map(|a| a.len())
        .unwrap_or(0);
    assert_eq!(
        bd, 0,
        "Course_BitFS should have 0 global bound_directives (was 13), got {bd}"
    );
}

#[test]
fn v18_upper_deck_lens_hosts_scoped_directives() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let upper = children
        .iter()
        .find(|c| c["name"] == "BitFSUpperDeck")
        .expect("BitFSUpperDeck lens must exist");
    assert_eq!(upper["kind"], "Lens");
    let bd = upper["params"]["bound_directives"]
        .as_array()
        .expect("bound_directives");
    assert!(bd.len() >= 5, "BitFSUpperDeck should host >=5 directives, got {}", bd.len());
    assert_eq!(upper["params"]["grid_log2"], 0);
    assert_eq!(upper["params"]["yaw_sectors"], 0);
    let min = upper["params"]["min"].as_array().unwrap();
    let max = upper["params"]["max"].as_array().unwrap();
    assert!(min[0].as_f64().unwrap() >= 600.0, "min_x too low");
    assert!(max[1].as_f64().unwrap() <= 700.0, "max_y too high");
}

#[test]
fn v18_pipe_approach_lens_hosts_pipe_goto() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pipe = children
        .iter()
        .find(|c| c["name"] == "BitFSPipeApproach")
        .expect("BitFSPipeApproach lens must exist");
    assert_eq!(pipe["kind"], "Lens");
    let bd = pipe["params"]["bound_directives"]
        .as_array()
        .expect("bound_directives");
    assert_eq!(bd.len(), 1, "pipe lens should host exactly the pipe GoTo");
    assert_eq!(bd[0]["kind"], "Inverse::GoTo");
    let min_y = bd[0]["target"]["min"][1].as_f64().unwrap();
    assert!(min_y >= 3000.0, "pipe GoTo min_y should be >= 3000");
    assert_eq!(pipe["params"]["grid_log2"], 0);
}

// ---------------------------------------------------------------------------
// 2. Lens bloat regression guards
// ---------------------------------------------------------------------------

#[test]
fn v18_pyramid2_tilt_max_dist_tightened() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let tilt = children
        .iter()
        .find(|c| c["name"] == "BitFSPyramid2Tilt")
        .expect("BitFSPyramid2Tilt");
    let max_dist = tilt["params"]["max_dist"].as_f64().unwrap();
    assert!(
        max_dist <= 320.0,
        "max_dist {max_dist} should be <= 320 to fix 44% bloat"
    );
    assert!(max_dist >= 200.0, "max_dist {max_dist} too small");
    assert_eq!(tilt["params"]["extreme_only"], true);
    assert_eq!(tilt["params"]["slot"], 84);
}

#[test]
fn v18_bully_near_radius_tightened() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = children
        .iter()
        .find(|c| c["name"] == "BitFSBullyNear")
        .expect("BitFSBullyNear");
    let radius = near["params"]["radius"].as_f64().unwrap();
    assert!(
        radius <= 650.0,
        "BitFSBullyNear radius {radius} should be <= 650 to fix 46% bloat"
    );
    assert!(radius >= 400.0, "radius {radius} too small for bully interaction");
}

#[test]
fn v18_bully_interaction_speed_buckets_reduced() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = children
        .iter()
        .find(|c| c["name"] == "BitFSBullyNear")
        .expect("BitFSBullyNear");
    let interaction = near["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "BitFSBullyInteraction")
        .expect("BitFSBullyInteraction");
    let msb = interaction["params"]["max_speed_bucket"]
        .as_i64()
        .unwrap();
    assert!(msb <= 3, "max_speed_bucket {msb} should be <= 3");
    let ss = interaction["params"]["speed_step"].as_f64().unwrap();
    assert!(ss >= 10.0, "speed_step {ss} should be >= 10 for fewer buckets");
}

// ---------------------------------------------------------------------------
// 3. Dead/broken directive pruning validation
// ---------------------------------------------------------------------------

#[test]
fn v18_speedbuild_pruned_from_pyr2zone() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pyr2 = children
        .iter()
        .find(|c| c["name"] == "BitFSPyramid2Zone")
        .expect("BitFSPyramid2Zone");
    let bd = pyr2["params"]["bound_directives"].as_array().unwrap();
    let speed_builds: Vec<_> = bd
        .iter()
        .filter(|d| d["kind"] == "Inverse::SpeedBuild")
        .collect();
    assert!(
        speed_builds.is_empty(),
        "SpeedBuild (0/1745 met) should be pruned, found {}",
        speed_builds.len()
    );
}

#[test]
fn v18_upstream_enemy_lures_pruned() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = children
        .iter()
        .find(|c| c["name"] == "BitFSBullyNear")
        .expect("BitFSBullyNear");
    let interaction = near["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "BitFSBullyInteraction")
        .expect("BitFSBullyInteraction");
    let bd = interaction["params"]["bound_directives"]
        .as_array()
        .unwrap();
    let throws: Vec<_> = bd
        .iter()
        .filter(|d| {
            d["kind"] == "Inverse::EnemyLure"
                && d["target"]["mode"].as_str() == Some("Throw")
                && d["target"]["pos"][0].as_f64().unwrap_or(-10000.0) > 0.0
        })
        .collect();
    assert!(
        throws.is_empty(),
        "Upstream east-pulling EnemyLure Throws (x > 0) should be pruned, found {}",
        throws.len()
    );
}

#[test]
fn v18_pusherclip_pruned() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = children
        .iter()
        .find(|c| c["name"] == "BitFSBullyNear")
        .expect("BitFSBullyNear");
    let interaction = near["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "BitFSBullyInteraction")
        .expect("BitFSBullyInteraction");
    let bd = interaction["params"]["bound_directives"]
        .as_array()
        .unwrap();
    let pushers: Vec<_> = bd
        .iter()
        .filter(|d| d["kind"] == "Inverse::PusherClip")
        .collect();
    assert!(
        pushers.is_empty(),
        "Dead PusherClip (0/0, 9055 NoSolution) should be pruned"
    );
}

#[test]
fn v18_lava_squish_target_recalibrated() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pyr2 = children
        .iter()
        .find(|c| c["name"] == "BitFSPyramid2Zone")
        .expect("BitFSPyramid2Zone");
    let bd = pyr2["params"]["bound_directives"].as_array().unwrap();
    for d in bd {
        if d["kind"] != "Inverse::DynGeo" {
            continue;
        }
        if d["target"]["kind"] == "PyramidTilt" {
            let squish = &d["target"]["squish"];
            assert!(
                squish.is_null(),
                "No PyramidTilt should still reference the old lava squish point"
            );
        }
    }
}

#[test]
fn v18_goto_boxes_no_lava_depth() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let pyr2 = children
        .iter()
        .find(|c| c["name"] == "BitFSPyramid2Zone")
        .expect("BitFSPyramid2Zone");
    let bd = pyr2["params"]["bound_directives"].as_array().unwrap();
    for d in bd {
        if d["kind"] == "Inverse::GoTo" || d["kind"] == "Inverse::Arc" {
            let min_y = d["target"]["min"][1].as_f64().unwrap_or(0.0);
            assert!(
                min_y >= -3070.0,
                "GoTo/Arc min_y={min_y} extends into lava (y=-3071), should be >= -3065"
            );
        }
    }
}

// ---------------------------------------------------------------------------
// 4. Directive weight validation
// ---------------------------------------------------------------------------

#[test]
fn v18_directive_weights_coherent() {
    let atlas = atlas_json();
    let bitfs = bitfs_stage(&atlas);
    let dw = &bitfs["params"]["directive_weights"];
    let pusher = dw["Inverse::PusherClip"].as_f64().unwrap_or(0.0);
    assert!(
        pusher <= 0.01,
        "PusherClip weight {pusher} should be ~0 (all instances pruned)"
    );
    let sb = dw["Inverse::SpeedBuild"].as_f64().unwrap_or(0.0);
    assert!(
        sb <= 0.01,
        "SpeedBuild weight {sb} should be ~0 (all instances pruned)"
    );
    let pyramid = dw["BitFS::PyramidOscillate"].as_f64().unwrap();
    assert!(pyramid >= 20.0, "PyramidOscillate should stay dominant");
}

// ---------------------------------------------------------------------------
// 5. OOB Bully Battery physics model (no ROM needed)
// ---------------------------------------------------------------------------

#[test]
fn oob_battery_extraction_gap_is_56u() {
    assert!(
        (OOB_EXTRACTION_GAP - 56.0).abs() < 1e-3,
        "gap = {OOB_EXTRACTION_GAP}"
    );
    assert!(SQUISH_LEFT_GROUND_MIN_Y > OOB_BULLY_HITBOX_TOP);
    assert!((SQUISH_LEFT_GROUND_MIN_Y - OOB_BULLY_HITBOX_TOP - 56.0).abs() < 1e-3);
}

#[test]
fn oob_activation_speed_is_3392_over_73() {
    assert!(
        (OOB_ACTIVATE_FV - 3392.0 / 73.0).abs() < 0.001,
        "activate fv = {OOB_ACTIVATE_FV}"
    );
    assert!(OOB_ACTIVATE_FV > 46.0 && OOB_ACTIVATE_FV < 47.0);
}

#[test]
fn pythagorean_charging_6_bumps_from_20_to_60() {
    let targets = [30.653, 38.463, 44.935, 50.586, 55.666, 60.320];
    let mut fv = 20.0f32;
    for &exp in &targets {
        fv = oob_charge_speed(fv, 32.0);
        assert!(
            (fv - exp).abs() < 0.01,
            "expected {exp}, got {fv}"
        );
    }
    assert_eq!(oob_bumps_needed(20.0, 60.0, 32.0), 6);
}

#[test]
fn oob_speed_tier_boundaries() {
    assert_eq!(oob_speed_tier(0.0), 0);
    assert_eq!(oob_speed_tier(19.9), 0);
    assert_eq!(oob_speed_tier(20.0), 1);
    assert_eq!(oob_speed_tier(OOB_ACTIVATE_FV), 1);
    assert_eq!(oob_speed_tier(50.0), 2);
    assert_eq!(oob_speed_tier(full_charge_fst()), 2);
    assert_eq!(oob_speed_tier(200.0), 3);
    assert_eq!(oob_speed_tier(2000.0), 4);
    assert_eq!(oob_speed_tier(20000.0), 5);
}

#[test]
fn oob_bully_cannot_reach_mario_for_squish_cancel() {
    assert!(
        OOB_BULLY_HITBOX_TOP < SQUISH_LEFT_GROUND_MIN_Y,
        "hitbox top {OOB_BULLY_HITBOX_TOP} must be below left-ground threshold {SQUISH_LEFT_GROUND_MIN_Y}"
    );
    assert!(
        OOB_EXTRACTION_GAP > 50.0,
        "56u gap too large for direct OOB extraction"
    );
    assert!(
        UPPER_DECK_Y > SQUISH_LEFT_GROUND_MIN_Y,
        "upper deck {UPPER_DECK_Y} must be above extraction threshold"
    );
}

#[test]
fn perpendicular_ratio_matches_mario_to_bully() {
    assert!(
        (PERPENDICULAR_RATIO - bullyfst::mario_to_bully(SMALL_BULLY_RADIUS)).abs() < 1e-6
    );
}

// ---------------------------------------------------------------------------
// 6. OOB battery lens wiring
// ---------------------------------------------------------------------------

#[test]
fn v18_oob_battery_lens_exists_in_bully_near() {
    let atlas = atlas_json();
    let children = bitfs_children(&atlas);
    let near = children
        .iter()
        .find(|c| c["name"] == "BitFSBullyNear")
        .expect("BitFSBullyNear");
    let oob = near["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "BitFSBullyOobBattery");
    assert!(oob.is_some(), "BitFSBullyOobBattery lens should exist under BitFSBullyNear");
    let oob = oob.unwrap();
    assert_eq!(oob["params"]["grid_log2"], 0);
    assert_eq!(oob["params"]["yaw_sectors"], 0);
    let min = oob["params"]["min"].as_array().unwrap();
    let max = oob["params"]["max"].as_array().unwrap();
    assert!(
        min[0].as_f64().unwrap() <= -1500.0,
        "OOB battery lens should cover Pyramid 1 area"
    );
    assert!(
        max[1].as_f64().unwrap() <= -2800.0,
        "OOB battery lens should stay below the deck"
    );
}

#[test]
fn v18_no_non_stage_lens_exceeds_24_values() {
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
