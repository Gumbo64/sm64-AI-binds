use objective_scattershot::objective::Tree;
use objective_scattershot::objectives::dyn_platform::DynPlatformRide;

const ATLAS: &str = include_str!("../atlases/star120_us.json");

#[test]
fn validate_star120_us_atlas() {
    let r = venturi::validate::validate_atlas_str("star120_us.json", ATLAS);
    r.print_human();
    assert!(r.ok, "atlas validation failed: {} errors, {} warnings", r.errors, r.warnings);
    assert_eq!(r.errors, 0);
}

#[test]
fn new_dynplatformride_lenses_zero_grid() {
    let doc: serde_json::Value = serde_json::from_str(ATLAS).unwrap();
    let names = ["WFTowerLaunch", "TTCElevatorLaunch", "HMCElevatorLaunch",
                  "RRTransferLaunch", "RRHouseLaunch"];
    for name in names {
        let lens = find_lens(&doc, name);
        assert_eq!(
            lens["params"]["grid_log2"].as_u64().unwrap(), 0,
            "{name}: grid_log2 must be 0"
        );
        assert!(
            DynPlatformRide::VALUES <= 9,
            "{name}: DynPlatformRide VALUES must be <= 9"
        );
        assert!(
            lens["params"]["bound_directives"].as_array().unwrap().iter().any(|b| {
                b["kind"].as_str().unwrap() == "Inverse::DynLaunch"
            }),
            "{name}: must have Inverse::DynLaunch bound directive"
        );
        let tree = Tree::load(&lens.to_string());
        assert!(tree.is_ok(), "{name}: Tree::load failed: {:?}", tree.err());
        let tree = tree.unwrap();
        assert!(
            tree.insts[0].obj.pos_grid().is_none(),
            "{name}: must have no spatial grid"
        );
    }
}

#[test]
fn new_dynplatformride_silent_if_star_gates() {
    let doc: serde_json::Value = serde_json::from_str(ATLAS).unwrap();
    let cases = [
        ("WFTowerLaunch", vec!["WF:2"]),
        ("TTCElevatorLaunch", vec!["TTC:7"]),
        ("HMCElevatorLaunch", vec!["HMC:7"]),
        ("RRTransferLaunch", vec!["RR:1"]),
        ("RRHouseLaunch", vec!["RR:2"]),
    ];
    for (name, expected_stars) in cases {
        let lens = find_lens(&doc, name);
        let gates = lens["params"]["silent_if_star"]
            .as_array()
            .unwrap_or_else(|| panic!("{name}: missing silent_if_star"));
        let gate_strs: Vec<&str> = gates.iter().map(|v| v.as_str().unwrap()).collect();
        assert_eq!(gate_strs, expected_stars, "{name}: wrong silent_if_star");
    }
}

#[test]
fn rr_directive_weights_dynlaunch_boosted() {
    let doc: serde_json::Value = serde_json::from_str(ATLAS).unwrap();
    let rr = doc["atlas"]["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|n| n["params"]["level"] == 15)
        .unwrap();
    let dw = &rr["params"]["directive_weights"];
    assert!(
        dw["Inverse::DynLaunch"].as_f64().unwrap() >= 30.0,
        "RR Inverse::DynLaunch weight must be >= 30"
    );
    assert_eq!(
        dw["RrCarpet::Ride"].as_f64().unwrap(), 0.0,
        "RR RrCarpet::Ride must be zeroed to prevent starvation"
    );
}

#[test]
fn rr_bound_directive_weights_boosted() {
    let doc: serde_json::Value = serde_json::from_str(ATLAS).unwrap();
    for name in ["RRTransferLaunch", "RRHouseLaunch"] {
        let lens = find_lens(&doc, name);
        let bd = &lens["params"]["bound_directives"][0];
        assert_eq!(bd["kind"].as_str().unwrap(), "Inverse::DynLaunch");
        assert!(
            bd["weight"].as_f64().unwrap() >= 30.0,
            "{name}: bound directive weight must be >= 30"
        );
    }
}

fn find_lens<'a>(doc: &'a serde_json::Value, name: &str) -> &'a serde_json::Value {
    fn walk<'a>(node: &'a serde_json::Value, name: &str) -> Option<&'a serde_json::Value> {
        if node["name"].as_str() == Some(name) {
            return Some(node);
        }
        if let Some(children) = node.get("children").and_then(|c| c.as_array()) {
            for child in children {
                if let Some(found) = walk(child, name) {
                    return Some(found);
                }
            }
        }
        if let Some(atlas) = node.get("atlas") {
            return walk(atlas, name);
        }
        None
    }
    walk(doc, name).unwrap_or_else(|| panic!("lens {name} not found in atlas"))
}
