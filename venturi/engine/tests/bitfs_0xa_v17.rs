//! BitFS 0xA v17 tests: atlas validation, squish-cancel FST physics model
//! and telemetry-weight rebalance checks.
//!
//! The atlas tests run without a ROM. Live WASM tests (marked `#[ignore]`)
//! require `VENTURI_JP_ROM` or `baserom.jp.z64` in the workspace root plus
//! the v16 movies in `runs/ds_swarm/shared_notes/`.
use obrrt_objectives::inverse::bullyfst::{
    self, KB_CLAMP, KB_FRICTION, SMALL_BULLY_RADIUS, SQUISH_CANCEL_UNCLAMPED_FV,
    full_charge_fst, knock_back, squish_preserves,
};

// ---------------------------------------------------------------------------
// 1. Atlas validation (no ROM needed)
// ---------------------------------------------------------------------------

fn atlas_json() -> serde_json::Value {
    serde_json::from_str(include_str!("../atlases/bitfs_0xa_jp.json")).expect("atlas parses")
}

#[test]
fn atlas_parses_and_has_expected_structure() {
    let atlas = atlas_json();
    assert_eq!(atlas["version"], "jp");
    assert_eq!(atlas["name"], "Bitfs0xAJpAtlas");
    let children = atlas["atlas"]["children"].as_array().expect("children");
    let bitfs = children
        .iter()
        .find(|c| c["name"] == "Course_BitFS")
        .expect("Course_BitFS stage");
    assert_eq!(bitfs["params"]["level"], 19);
    assert_eq!(bitfs["params"]["area"], 1);
}

#[test]
fn directive_weights_rebalanced_for_v17() {
    let atlas = atlas_json();
    let children = atlas["atlas"]["children"].as_array().unwrap();
    let bitfs = children.iter().find(|c| c["name"] == "Course_BitFS").unwrap();
    let dw = &bitfs["params"]["directive_weights"];
    let goto = dw["Inverse::GoTo"].as_f64().unwrap();
    let arc = dw["Inverse::Arc"].as_f64().unwrap();
    let pusher = dw["Inverse::PusherClip"].as_f64().unwrap();
    let lure = dw["Inverse::EnemyLure"].as_f64().unwrap();
    let pyramid = dw["BitFS::PyramidOscillate"].as_f64().unwrap();
    let dyngeo = dw["Inverse::DynGeo"].as_f64().unwrap();
    // GoTo must be less than half of PyramidOscillate to prevent 72%+ frame share.
    assert!(goto <= 8.0, "GoTo weight {goto} too high");
    assert!(goto < pyramid / 2.0, "GoTo {goto} >= PyramidOscillate/2 {}", pyramid / 2.0);
    // PusherClip nerfed (was 12, now <=4).
    assert!(pusher <= 4.0, "PusherClip weight {pusher} too high");
    // EnemyLure and DynGeo boosted above GoTo.
    assert!(lure > goto, "EnemyLure {lure} <= GoTo {goto}");
    assert!(dyngeo > goto, "DynGeo {dyngeo} <= GoTo {goto}");
    // PyramidOscillate is the highest non-Platform weight.
    assert!(pyramid >= 24.0);
    assert!(arc <= 10.0);
}

#[test]
fn pyramid2_tilt_lens_max_dist_under_bloat_threshold() {
    let atlas = atlas_json();
    let children = atlas["atlas"]["children"].as_array().unwrap();
    let bitfs = children.iter().find(|c| c["name"] == "Course_BitFS").unwrap();
    let tilt = bitfs["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "BitFSPyramid2Tilt")
        .expect("BitFSPyramid2Tilt lens");
    let max_dist = tilt["params"]["max_dist"].as_f64().unwrap();
    // max_dist 400 keeps the spatial footprint under 40% of cells.
    assert!(max_dist <= 450.0, "max_dist {max_dist} too large");
    assert!(max_dist >= 300.0, "max_dist {max_dist} too small");
    assert_eq!(tilt["params"]["extreme_only"], true);
    assert_eq!(tilt["params"]["slot"], 84);
}

#[test]
fn pusherclip_bound_weight_nerfed() {
    let atlas = atlas_json();
    let children = atlas["atlas"]["children"].as_array().unwrap();
    let bitfs = children.iter().find(|c| c["name"] == "Course_BitFS").unwrap();
    let interaction = bitfs["children"]
        .as_array()
        .unwrap()
        .iter()
        .flat_map(|c| c["children"].as_array().into_iter().flatten())
        .find(|c| c["name"] == "BitFSBullyInteraction")
        .expect("BitFSBullyInteraction lens");
    let pusher = interaction["params"]["bound_directives"]
        .as_array()
        .unwrap()
        .iter()
        .find(|d| d["kind"] == "Inverse::PusherClip")
        .expect("PusherClip directive");
    let w = pusher["weight"].as_f64().unwrap();
    assert!(w <= 2.0, "PusherClip bound weight {w} still too high");
}

#[test]
fn distant_goto_targets_have_reduced_weights() {
    let atlas = atlas_json();
    let children = atlas["atlas"]["children"].as_array().unwrap();
    let bitfs = children.iter().find(|c| c["name"] == "Course_BitFS").unwrap();
    let directives = bitfs["params"]["bound_directives"].as_array().unwrap();
    for d in directives {
        if d["kind"] != "Inverse::GoTo" {
            continue;
        }
        let min_y = d["target"]["min"][1].as_f64().unwrap_or(-10000.0);
        let w = d["weight"].as_f64().unwrap();
        // Upper-level and distant GoTo targets (y > -2000) should have weight <= 2.
        if min_y > -2000.0 {
            assert!(w <= 2.0, "distant GoTo (min_y={min_y}) weight {w} too high");
        }
    }
}

// ---------------------------------------------------------------------------
// 2. Squish-cancel FST physics model (no ROM needed)
// ---------------------------------------------------------------------------

#[test]
fn squish_cancel_fst_preserves_unclamped_speed() {
    let hit = knock_back(
        [200., 0.],
        0.,
        -0x4000,
        [100., 0.],
        18.2,
        0x4000,
        SMALL_BULLY_RADIUS,
    );
    // The raw transfer is the full charge (75.2 u/f).
    assert!(
        (hit.raw_fv.abs() - full_charge_fst()).abs() < 0.01,
        "raw_fv {} vs full_charge {}",
        hit.raw_fv,
        full_charge_fst()
    );
    // On the squish-cancel path, forwardVel is never clamped.
    assert!(squish_preserves(&hit));
    assert!((hit.raw_fv.abs() - SQUISH_CANCEL_UNCLAMPED_FV).abs() < 0.01);
    // On the normal knockback path, the clamp destroys the excess.
    let clamped_fv = hit.frame_fv(false);
    assert!(
        (clamped_fv.abs() - KB_CLAMP * KB_FRICTION).abs() < 1e-3,
        "clamped fv {clamped_fv}"
    );
    assert!(hit.clamped_away() > 43.0);
}

#[test]
fn squish_cancel_b_squish_window() {
    // Empirical B_squish from v16 backward shots (ASTRA doc):
    // Mario x minus pivot: passing 114..=139 at tilt 0.36.
    for dx in 70..=164 {
        let mario = [-1945.0 + dx as f32, 0.];
        let bully = [-1945.0 + dx as f32 - 50., 0.];
        let hit = knock_back(
            mario,
            0.,
            -0x4000,
            bully,
            18.2,
            0x4000,
            SMALL_BULLY_RADIUS,
        );
        // All hits in-range should produce raw transfer above 32.
        if (114..=139).contains(&dx) {
            assert!(
                hit.raw_fv.abs() > KB_CLAMP,
                "dx {dx}: raw_fv {} should exceed clamp",
                hit.raw_fv
            );
        }
    }
}

#[test]
fn pyr1_and_pyr2_both_viable_for_squish_cancel() {
    // Both slot 84 (pivot -1945) and slot 83 (pivot -2866) produce
    // squish-cancels with the right ceiling normal (from v16 backward shots).
    for pivot_x in [-1945.0f32, -2866.0] {
        let hit = knock_back(
            [pivot_x + 125., 0.],
            0.,
            -0x4000,
            [pivot_x + 75., 0.],
            18.2,
            0x4000,
            SMALL_BULLY_RADIUS,
        );
        assert!(
            squish_preserves(&hit),
            "pivot {pivot_x}: raw {:.2} should exceed clamp {KB_CLAMP}",
            hit.raw_fv.abs()
        );
    }
}

#[test]
fn speed_gap_to_pu_documented() {
    // 75.2 u/f vs the ~262,144 u/f needed for a quarter-step PU alignment.
    let raw = full_charge_fst();
    let pu_speed = 4.0 * 65536.0;
    let ratio = pu_speed / raw;
    // Over 3,000x gap. 9 unclamped battery round trips (3^9 = 19,683× from 32)
    // would be needed from 32 u/f, or about 6 from 75.2 u/f (3^6 = 729× ~ 54,821).
    // No mechanism to execute even one unclamped round trip exists.
    assert!(ratio > 3000.0, "PU/raw ratio {ratio}");
    assert_eq!(bullyfst::round_trips(raw, pu_speed), 8);
    assert_eq!(bullyfst::round_trips(32., pu_speed), 9);
}

#[test]
fn height_gap_from_lava_to_deck() {
    // From the geometry audit: the deck is at y = -1279, the lower-level
    // highest static floor is -2042, and the squish release is at y ≈ -2970.
    const DECK_Y: f32 = -1279.0;
    const SQUISH_RELEASE_Y: f32 = -2970.0;
    const LAVA_Y: f32 = -3071.0;
    const LAVA_BOOST_APEX: f32 = -1926.2;
    // A single lava boost peaks 647 units short of the deck.
    assert!((DECK_Y - LAVA_BOOST_APEX).abs() - 647.0 < 1.0);
    // The squish release is 1691 units below the deck.
    assert!((DECK_Y - SQUISH_RELEASE_Y).abs() - 1691.0 < 1.0);
    // A freefall from the squish release reaches lava in ~8 ticks
    // (gravity 4.0 u/f², vel[1] = 0 at release).
    let mut y = SQUISH_RELEASE_Y;
    let mut vy = 0.0f32;
    let mut ticks = 0;
    while y > LAVA_Y && ticks < 20 {
        vy -= 4.0;
        y += vy;
        ticks += 1;
    }
    assert!(ticks <= 8, "lava in {ticks} ticks, expected <=8");
}
