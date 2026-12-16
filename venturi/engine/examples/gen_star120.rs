//! From venturi/, use `cargo run -p venturi --example gen_star120 -- --us [output.json]`
//! to regenerate the curated US atlas. Its overrides live in
//! engine/tools/analysis/star120_us_overrides.json. Run the example tests after
//! editing either the shared JP data or the US overrides.
//!
//! The original level probe uses `[levels.json] [schema.json]` instead.
//!
//! Builds a 120-star schema from the level entry-script data
//! (`tools/parse_levels.py` -> levels.json): one Stage per level area, and in
//! each Stage the objective kinds that apply there. Which kinds apply is asked
//! of the kinds themselves, not hand-tabled:
//! - a kind belongs to a Stage if it writes a key for a state with Mario in
//!   that area and no objects (table-driven kinds: warp pads, paintings,
//!   missions), or
//! - for a state with one of the area's objects loaded next to Mario where it
//!   wrote nothing without it (stars, bosses, NPCs, switches, enemies ...).
//!
//! Technique kinds (tech_* families: they need a hand-placed region) and
//! kinds that answer in every area (they'd be in every Stage for no reason)
//! are left out, apart from the menu/dialog kinds, which go once at the root.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{Context, Result};
use venturi::objective::Tree;
use obrrt_core::{Obj, ObjId, St, bhv_addr};
use serde_json::{Value, json};

const ENGINE: &str = env!("CARGO_MANIFEST_DIR");

/// Kinds that answer in nearly every area but still belong in every course's
/// Stage (leaving a course, the red-coin and counter missions).
const COURSE_KINDS: &[&str] = &["ExitCourse", "MissionReachRedCoinStar", "MissionCounter"];
/// Bowser fights: Bowser is spawned by code, not placed in the level script.
const BOWSER_KINDS: &[&str] = &["BowserGrabTail", "BowserThrowAtBomb"];
/// Kinds whose objects only exist once something spawns them, or that need a
/// state the probe doesn't make (racing, in a cannon): added to an area that
/// has any of these placed behaviours.
const COMPANIONS: &[(&str, &[&str])] = &[
    ("KoopaRaceReachFlag", &["bhvKoopaRaceEndpoint"]),
    ("PenguinRaceTalk", &["bhvRacingPenguin"]),
    ("PenguinRaceWin", &["bhvRacingPenguin"]),
    ("PenguinRaceClaim", &["bhvRacingPenguin"]),
    ("SnowmanLeadBody", &["bhvSnowmansBottom"]),
    ("EyerokPunchEye", &["bhvEyerokBoss"]),
    ("BossGrabRelease", &["bhvKingBobomb"]),
    ("PyramidPillarTouch", &["bhvPyramidPillarTouchDetector"]),
    ("SecretTriggerTouch", &["bhvHiddenStarTrigger"]),
    ("MrICircle", &["bhvMrI"]),
    ("PoleClimb", &["bhvPoleGrabbing", "bhvGiantPole", "bhvDDDPole"]),
    ("ShellRide", &["bhvKoopa", "bhvKoopaShellUnderwater"]),
    ("WaterRingSwimThrough", &["bhvMantaRay", "bhvJetStreamRingSpawner"]),
    ("CannonFire", &["bhvCannon", "bhvWaterBombCannon", "bhvCannonClosed", "bhvBobombBuddyOpensCannon"]),
    ("CannonFlight", &["bhvCannon", "bhvWaterBombCannon", "bhvCannonClosed", "bhvBobombBuddyOpensCannon"]),
    ("CannonEnter", &["bhvCannon", "bhvWaterBombCannon", "bhvCannonClosed", "bhvBobombBuddyOpensCannon"]),
    ("PostPound", &["bhvChainChomp"]),
    ("MoneybagStomp", &["bhvMoneybagHidden"]),
    ("BookPunch", &["bhvHauntedBookshelfManager", "bhvHauntedBookshelf"]),
    ("BbhEntranceEnter", &["bhvBooWithCage"]),
    ("SunLookUp", &[]),
];
/// Kinds added wherever another kind is (pairs that work together).
const WITH_KIND: &[(&str, &str)] = &[("SunLookUp", "SunSpotStand")];
/// Radius of the `Near` gate around object-driven kinds.
const NEAR_RADIUS: f32 = 1500.0;
/// Kinds that go once under the root rather than per Stage.
const ROOT_KINDS: &[&str] = &["Busy", "DialogOption", "SaveMenuOption", "ActSelectOption"];
/// Families not mapped automatically.
const SKIP_FAMILIES: &[&str] = &["tech_blj", "tech_kick", "tech_misc", "lens", "progress", "boss", "busy"];
/// Kinds that are search scaffolding or need hand-set params.
const SKIP_KINDS: &[&str] = &["Still", "PosDist", "Side", "Lens", "Boss", "Stage", "Root", "NpcTalk", "EnemyHit", "WarpEnter", "CapCollect", "ChestOpen"];

/// Probe variants: (stars, keys, Mario's health, the object's action).
fn variants() -> Vec<(i16, u8, i16, i32)> {
    let mut v = Vec::new();
    for (stars, keys) in [(0, 0), (120, 2)] {
        for health in [0x880, 0x300] {
            for action in 0..5 {
                v.push((stars, keys, health, action));
            }
        }
    }
    v
}

fn state(level: u16, area: u8, course: i16, pos: [f32; 3]) -> St {
    St {
        frame: 0, pos, vel: [0.0; 3], forward_vel: 0.0, slide_vel: [0.0; 2], yaw: 0, pitch: 0, angle_vel: [0; 3], water_level: -11000,
        cam_yaw: 0, cam_selection: 0, cam_movement_flags: 0, action: 0x0C40_0201, mario_flags: 0, holding: false, invinc_timer: 0, holp: [0.; 3], held_slot: None, held_radius: 0.0, red_coins: 0, level, area,
        act: 1, course, stars: 0, keys: 0, coins: 0, lives: 4, health: 0x880, play_mode: 0, transition: 0, dialog: -1,
        dialog_choice: false, menu_line: 0, menu_mode: -1, act_select: false, act_init: 0, act_cursor: 0,
        dialog_state: 0, dialog_last_page: false, menu_timer: 0, floor_y: pos[1], ceil_y: 20000.0, floor_type: 0,
        floor_normal: [0.0, 1.0, 0.0], ceil_normal: [0.0; 3], floor_obj: None, ceil_obj: None, floor_obj_vy: None, floor_obj_y: None, squish_timer: 0, action_timer: 0, action_state: 0, prev_action: 0, cannon_base_yaw: None, cap_timer: 0,
        wall_normal: None, course_stars: [0; 25], save_flags: 0, ttc_speed: 0, rng_seed: 0, global_timer: 0, time_stop: 0, prev_button: 0, delayed_warp_op: 0, delayed_warp_timer: 0, objects: Some(Arc::new(Vec::new())),
    }
}

fn obj(bhv: u32, slot: u16, pos: [f32; 3], beh_params: u32, interact_type: u32, action: i32) -> Obj {
    Obj {
        id: ObjId { bhv, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] }, slot, bhv, pos, home: pos, interact_type,
        interact_status: 0, action, health: 3, value: 0, loot_coins: 0, beh_params, held_state: 0, intangible_timer: 0, timer: 0, yaw: 0,
        pitch_roll: [0; 2], raw_1ac: [0; 4],
        pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
    }
}

/// Kind names registered in each family file's `build`, by family.
fn kinds() -> Result<Vec<(String, String)>> {
    let mut out = Vec::new();
    for entry in std::fs::read_dir(Path::new(ENGINE).join("../scattershot/src/objectives"))? {
        let path = entry?.path();
        if path.extension().is_none_or(|ext| ext != "rs") {
            continue;
        }
        let family = path.file_stem().unwrap().to_string_lossy().to_string();
        let src = std::fs::read_to_string(&path)?.replace("\r\n", "\n");
        let Some(start) = src.find("pub fn build(") else { continue };
        let body = &src[start..];
        let body = &body[..body.find("\n}\n").unwrap_or(body.len())];
        let mut rest = body;
        while let Some(i) = rest.find('"') {
            rest = &rest[i + 1..];
            let Some(j) = rest.find('"') else { break };
            let name = rest[..j].to_string();
            rest = &rest[j + 1..];
            let after = rest.trim_start();
            if name.starts_with(|c: char| c.is_ascii_uppercase()) && name.chars().all(|c| c.is_ascii_alphanumeric()) && (after.starts_with("=>") || after.starts_with('|')) {
                out.push((family.clone(), name));
            }
        }
    }
    out.sort();
    out.dedup();
    Ok(out)
}

fn writes(tree: &Tree, s: &St) -> bool {
    !tree.key(s).is_empty()
}

fn camel(dir: &str) -> String {
    dir.split('_').map(|w| w[..1].to_uppercase() + &w[1..]).collect()
}

fn course_bindings(level: u16, area: u8) -> Vec<Value> {
    if !matches!(level, 4 | 13 | 14 | 15 | 28) {
        return Vec::new();
    }
    let mut bindings = vec![json!({
        "kind": "Inverse::GoTo", "weight": 3.0, "target": {"kind": "ActiveStar"}
    })];
    if level == 4 {
        bindings.push(json!({"kind": "Inverse::GoTo", "weight": 2.0, "target": {"kind": "NearestDoor"}}));
    }
    if level == 15 || (level == 13 && area == 1) {
        bindings.push(json!({"kind": "Inverse::Cannon", "weight": 4.0, "target": {"kind": "ActiveStar"}}));
    }
    bindings
}

fn painting_binding(name: &str) -> Option<Value> {
    let course = match name {
        "PreRRPaintingRng" => 15,
        "PreTTCPaintingRng" => 14,
        _ => return None,
    };
    Some(json!([{"kind": "Inverse::GoTo", "weight": 3.0,
                 "target": {"kind": "Painting", "course": course}}]))
}

/// Verified mid-level `RngLens` choke points keyed by `(level, area)` (kept in
/// sync with `engine/atlases/star120_jp.json` and `tools/tas120_explore/rng_chokepoints_star120.json`).
fn rng_chokepoint_lenses(level: u16, area: u8) -> Vec<Value> {
    let sphere = |name: &str, doc: &str, c: [f64; 3], r: f64, rng: u32, gt_mod: u32, gt_step: u32, coins: Option<(i16, i16)>| {
        let mut p = json!({
            "level": level, "area": area,
            "center": c, "radius": r,
            "grid_log2": 0, "rng_buckets": rng, "gt_mod": gt_mod,
        });
        if gt_mod > 0 {
            p["gt_step"] = gt_step.into();
        }
        if let Some((lo, hi)) = coins {
            p["min_coins"] = lo.into();
            p["max_coins"] = hi.into();
        }
        if level != 6 {
            p["stitch"] = json!({"bridge_frames": 24, "rng_match": "any"});
        }
        if let Some(binding) = painting_binding(name) {
            p["bound_directives"] = binding;
        }
        json!({"kind": "RngLens", "name": name, "doc": doc, "params": p})
    };
    let boxed = |name: &str, doc: &str, lo: [f64; 3], hi: [f64; 3], rng: u32, coins: Option<(i16, i16)>| {
        let mut p = json!({
            "level": level, "area": area,
            "min": lo, "max": hi,
            "grid_log2": 0, "rng_buckets": rng, "gt_mod": 0,
        });
        if let Some((c_lo, c_hi)) = coins {
            p["min_coins"] = c_lo.into();
            p["max_coins"] = c_hi.into();
        }
        if level != 6 {
            p["stitch"] = json!({"bridge_frames": 24, "rng_match": "any"});
        }
        json!({"kind": "RngLens", "name": name, "doc": doc, "params": p})
    };
    match (level, area) {
        (24, 1) => vec![
            sphere("WFPreBlueSwitchRng", "Exact bhvBlueCoinSwitch (-2500, 384, -250) approach on V014 100c.", [-2500.0, 480.0, -250.0], 600.0, 12, 0, 1, Some((10, 90))),
            sphere("WFMidRampRng", "Mid-ramp before Piranha/Thwomp coin scatter (~20c in 7310M).", [1412.0, 922.0, 2645.0], 600.0, 12, 0, 1, Some((10, 85))),
        ],
        (4, 1) => vec![
            sphere("BBHFoyerRng", "Mansion foyer pre-Boo swarm & moving-platform gt phase (V024 Pure_GT, V026/V027 Pure_RNG).", [231.0, 100.0, -734.0], 650.0, 8, 8, 15, Some((0, 95))),
            sphere("BBH2FBlueSwitchRng", "Exact 2F bhvBlueCoinSwitch (640, 1741, 760) on V027 100c.", [640.0, 1741.0, 760.0], 550.0, 12, 0, 1, Some((15, 95))),
        ],
        (7, 1) => vec![
            sphere("HMCPreBlueSwitchRng", "Exact bhvBlueCoinSwitch (5145, -767, -2954) + Rolling Rocks/Eye timing on V041 100c.", [5145.0, -767.0, -2954.0], 650.0, 8, 8, 15, Some((15, 95))),
            sphere("HMCToxicDorrieRng", "Toxic Maze / Dorrie cavern transit (~40-60c in 7310M, Both_RNG_and_GT).", [2100.0, -900.0, -4300.0], 750.0, 8, 8, 15, Some((20, 95))),
        ],
        (22, 1) => vec![
            sphere("LLLEntryPhaseRng", "LLL spawn platform gGlobalTimer bully/tilting-platform cycle (V048..V052 Pure_GT + V053).", [-3837.0, 150.0, 6272.0], 750.0, 8, 8, 15, Some((0, 95))),
        ],
        (22, 2) => vec![
            sphere("LLLVolcanoEntryRng", "Volcano entry L22 A2 (-955, 1103, -1029) right before final 100c/S5 climb.", [-955.0, 1103.0, -1029.0], 700.0, 8, 8, 15, Some((40, 99))),
        ],
        (8, 1) => vec![
            boxed("SSLPreTopHoleRng", "A1 pre-Top-Hole 1-way Pyramid drop at 45..65c (decouples Pokey/FlyGuy A1 scatter from Pyramid A2).", [-1200.0, 1800.0, -1200.0], [1200.0, 3600.0, 1200.0], 16, Some((40, 75))),
        ],
        (8, 2) => vec![
            sphere("SSLPyramidBlueSwitchRng", "Exact Pyramid L8 A2 bhvBlueCoinSwitch (-719, 0, 4772) + mid-climb choke.", [-719.0, 100.0, 4772.0], 750.0, 16, 0, 1, Some((45, 95))),
        ],
        (12, 1) => vec![
            sphere("JRBPreBlueSwitchRng", "Exact JRB bhvBlueCoinSwitch (6011, -2966, -5511) & Clam/Unagi gt phase (+4c tightest slack).", [6011.0, -2966.0, -5511.0], 750.0, 8, 8, 15, Some((15, 95))),
            sphere("JRBShipDeckRng", "Sunken/raised ship deck approach (~75-95c in 7310M) before final red coins.", [3147.0, 1536.0, 5762.0], 750.0, 8, 8, 15, Some((50, 99))),
        ],
        (36, 1) => vec![
            sphere("TTMShroomSlideRng", "Mid-mountain shroom climb / pre-slide Monty Mole & FlyGuy scatter on V070 100c.", [-1870.0, -800.0, -3270.0], 750.0, 16, 0, 1, Some((10, 95))),
        ],
        (13, 1) => vec![
            sphere("THIHugePipeRng", "Exact Huge Island bhvWarpPipe (-3072, 512, -3840) linking Huge <-> Tiny.", [-3072.0, 512.0, -3840.0], 700.0, 12, 0, 1, Some((0, 95))),
            sphere("THIPreWigglerHoleRng", "Huge Island summit Top Hole (0, 3277, 0) right before Wiggler Cave L13 A3.", [0.0, 3277.0, 0.0], 650.0, 12, 0, 1, Some((0, 95))),
        ],
        (13, 2) => vec![
            sphere("THITinyPipeRng", "Exact Tiny Island bhvWarpPipe (-922, 154, -1152) linking Tiny <-> Huge.", [-922.0, 154.0, -1152.0], 550.0, 12, 0, 1, Some((0, 95))),
        ],
        (10, 1) => vec![
            sphere("SLMoneybagMeadowRng", "Exact bhvMoneybagHidden (-2400, 1177, -4200) meadow & post-Igloo exit (Both_RNG_and_GT).", [-2400.0, 1177.0, -4200.0], 750.0, 8, 8, 15, Some((10, 95))),
        ],
        (11, 1) => vec![
            sphere("WDWPreTownRng", "Pre-Downtown cannon (-2688, 3328, 3198) / rim transition into 1-way Downtown L11 A2.", [-2688.0, 3328.0, 3198.0], 750.0, 16, 0, 1, Some((25, 90))),
        ],
        (11, 2) => vec![
            sphere("WDWTownBlueSwitchRng", "Downtown L11 A2 plaza & Blue Coin Switch before final reds + 100c.", [-861.0, -2200.0, 583.0], 800.0, 16, 0, 1, Some((45, 99))),
        ],
        (15, 1) => vec![
            sphere("RRPreBlueShaftRng", "Exact RR bhvBlueCoinSwitch (-6930, -1791, 521) wall-kick shaft on V094 100c.", [-6930.0, -1791.0, 521.0], 700.0, 16, 0, 1, Some((25, 95))),
            sphere("RRMazeCruiserSplitRng", "Central Maze / Cruiser split hub (matches RRCarpetHub).", [1100.0, 920.0, -160.0], 750.0, 16, 0, 1, Some((15, 95))),
        ],
        (14, 1) => vec![
            boxed("TTCLowerRng", "Lower cog/pendulum choke — proven 6.37x cells in Rung 4 (#109); accepts Op-8 target_seeds. v94: y_max -3000 -> -4100 (silent after the BLJ launch).", [-1200.0, -4800.0, -1200.0], [1800.0, -4100.0, 1600.0], 16, Some((0, 100))),
            boxed("TTCMidChokeRng", "Mid-climb & bhvBlueCoinSwitch (-1203, -19, -170) — saturated 24/24 buckets in Rung 4 (#109).", [-1600.0, -2500.0, -1600.0], [1600.0, 1200.0, 1600.0], 24, Some((0, 100))),
            boxed("TTCUpperCogRng", "Upper Thwomp / Moving Bars / Spinner cog choke.", [-1600.0, 1400.0, -1600.0], [1600.0, 3800.0, 1600.0], 16, Some((0, 100))),
        ],
        (6, 3) => vec![
            sphere("PreSSLPaintingRng", "Pre-SSL wall painting entry sphere (feeds multi-seed entry bank into V057 SSL 100c).", [-2923.0, -1177.0, -1124.0], 450.0, 16, 0, 1, None),
        ],
        (6, 2) => vec![
            sphere("PreRRPaintingRng", "Pre-RR 3F entry sphere (feeds multi-seed entry bank into V094 RR 100c).", [-3431.0, 2816.0, 5834.0], 450.0, 16, 0, 1, None),
            sphere("PreTTCPaintingRng", "Pre-TTC clock-face entry sphere (feeds multi-seed entry bank into V101..V105 TTC).", [-359.0, 2611.0, 7282.0], 450.0, 24, 0, 1, None),
        ],
        _ => Vec::new(),
    }
}

/// Optional `Rng::Toggle` directive rule for RNG/GT-coupled course Stages.
fn rng_toggle_rule(level: u16, area: u8) -> Option<Value> {
    let w = match (level, area) {
        (14, 1) => return Some(json!({"weights": {"Rng::Toggle": 10.0}})),
        (7, 1) | (8, 1) | (8, 2) | (10, 1) | (15, 1) => 6.0,
        (24, 1) | (4, 1) | (22, 1) | (22, 2) | (12, 1) | (36, 1) | (13, 1) | (11, 1) | (11, 2) => 5.0,
        (13, 2) => 4.0,
        _ => return None,
    };
    Some(json!({"has_100c": false, "max_coins": 99, "weights": {"Rng::Toggle": w}}))
}

/// Merge JSON objects recursively, deleting fields marked null. Children
/// are an ordered list of named nodes. Only listed children survive, so
/// additions to the JP tree cannot silently insert lenses into the US route.
/// Other arrays (including directive rules and seed lists) replace as a unit.
fn apply_us_overrides(base: &mut Value, patch: &Value) -> Result<()> {
    let Some(fields) = patch.as_object() else {
        *base = patch.clone();
        return Ok(());
    };
    if base.is_null() {
        *base = json!({});
    }
    let obj = base.as_object_mut().context("expected an atlas object")?;
    // Only US overrides may supply RNG targets, even for shared lenses.
    if let Some(params) = obj.get_mut("params").and_then(Value::as_object_mut) {
        params.remove("target_seeds");
        params.remove("target_seeds_file");
    }
    for (key, value) in fields {
        if value.is_null() {
            obj.remove(key);
        } else if key == "children" {
            let old = obj.remove(key).unwrap_or_else(|| json!([]));
            let old = old.as_array().context("expected a children array")?;
            let mut children = Vec::new();
            for child in value.as_array().context("expected a US children array")? {
                let name = child["name"].as_str().context("unnamed US child")?;
                let mut node = old.iter().find(|n| n["name"] == name).cloned().unwrap_or_default();
                apply_us_overrides(&mut node, child).with_context(|| format!("building {name}"))?;
                anyhow::ensure!(node["kind"].is_string(), "no kind or shared node for {name}");
                children.push(node);
            }
            obj.insert(key.clone(), Value::Array(children));
        } else {
            apply_us_overrides(obj.entry(key).or_insert(Value::Null), value)?;
        }
    }
    Ok(())
}

fn us_atlas() -> Result<Value> {
    let mut atlas = serde_json::from_str(include_str!("../atlases/star120_jp.json"))?;
    let overrides = serde_json::from_str(include_str!("../tools/analysis/star120_us_overrides.json"))?;
    apply_us_overrides(&mut atlas, &overrides)?;
    anyhow::ensure!(atlas["version"] == "us", "expected US overrides");
    let report = venturi::validate::validate_atlas_str("star120_us.json", &atlas.to_string());
    anyhow::ensure!(report.ok, "US atlas validation failed: {:?}", report.findings);
    Ok(atlas)
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let engine = Path::new(ENGINE);
    if args.get(1).is_some_and(|arg| arg == "--us") {
        anyhow::ensure!(args.len() <= 3, "usage: gen_star120 --us [output.json]");
        let output = args.get(2).map(PathBuf::from)
            .unwrap_or_else(|| engine.join("atlases/star120_us.json"));
        let atlas = us_atlas()?;
        // Preserve hand formatting when regeneration leaves all values unchanged.
        let existing = std::fs::read_to_string(&output).ok()
            .and_then(|s| serde_json::from_str::<Value>(&s).ok());
        if existing.as_ref() == Some(&atlas) {
            println!("{} is up to date", output.display());
        } else {
            std::fs::write(&output, serde_json::to_string_pretty(&atlas)? + "\n")?;
            println!("wrote {}", output.display());
        }
        return Ok(());
    }
    let input = args.get(1).map(PathBuf::from)
        .unwrap_or_else(|| engine.join("tools/analysis/levels.json"));
    let output = args.get(2).map(PathBuf::from)
        .unwrap_or_else(|| engine.join("schemas/star120.json"));
    let data: Value = serde_json::from_str(&std::fs::read_to_string(&input)
        .with_context(|| format!("reading {}", input.display()))?)?;
    let interact: BTreeMap<String, u32> = serde_json::from_str(&std::fs::read_to_string(
        engine.join("tools/analysis/interact.json"))?)?;

    // Every candidate kind, loaded once with its default params.
    let mut trees = Vec::new();
    for (family, kind) in kinds()? {
        if SKIP_FAMILIES.contains(&family.as_str()) || SKIP_KINDS.contains(&kind.as_str()) || ROOT_KINDS.contains(&kind.as_str()) {
            continue;
        }
        match Tree::load(&format!(r#"{{"kind": "{kind}", "params": {{}}}}"#)) {
            Ok(t) => trees.push((family, kind, t)),
            Err(e) => eprintln!("skip {kind}: {e}"),
        }
    }

    // Probe every level area.
    struct Area {
        level: u16,
        area: u8,
        dir: String,
        course: i16,
        areas_in_level: usize,
        kinds: BTreeMap<String, BTreeSet<String>>, // kind -> reasons
    }
    let mut areas = Vec::new();
    let mut unknown_bhv = BTreeMap::<String, usize>::new();
    for lv in data["levels"].as_array().context("levels")? {
        let (level, course, dir) = (lv["id"].as_u64().unwrap() as u16, lv["course"].as_i64().unwrap_or(0) as i16, lv["dir"].as_str().unwrap().to_string());
        let list = lv["areas"].as_array().unwrap();
        for a in list {
            let area = a["id"].as_u64().unwrap() as u8;
            let objects = a["objects"].as_array().unwrap();
            if objects.is_empty() && a["warps"].as_array().is_none_or(|w| w.is_empty()) {
                continue;
            }
            let spawn = a["mario_pos"]["pos"].as_array().map(|p| [p[0].as_f64().unwrap() as f32, p[1].as_f64().unwrap() as f32, p[2].as_f64().unwrap() as f32]);
            let first = objects.first().map(|o| {
                let p = o["pos"].as_array().unwrap();
                [p[0].as_f64().unwrap() as f32, p[1].as_f64().unwrap() as f32, p[2].as_f64().unwrap() as f32]
            });
            let home = spawn.or(first).unwrap_or([0.0; 3]);
            let mut found: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
            let vary = |mut s: St, (stars, keys, health, _): (i16, u8, i16, i32)| {
                (s.stars, s.keys, s.health) = (stars, keys, health);
                s
            };
            for (_, kind, t) in &trees {
                if variants().into_iter().any(|v| writes(t, &vary(state(level, area, course, home), v))) {
                    found.entry(kind.clone()).or_default().insert("the area".into());
                }
            }
            for o in objects {
                let name = o["bhv"].as_str().unwrap();
                let Some(b) = bhv_addr(name) else {
                    *unknown_bhv.entry(name.to_string()).or_default() += 1;
                    continue;
                };
                let p = o["pos"].as_array().unwrap();
                let pos = [p[0].as_f64().unwrap() as f32, p[1].as_f64().unwrap() as f32, p[2].as_f64().unwrap() as f32];
                let mario = [pos[0] + 150.0, pos[1], pos[2]];
                let it = interact.get(name).copied().unwrap_or(0);
                let bp = o["beh_param"].as_u64().unwrap_or(0) as u32;
                for (_, kind, t) in &trees {
                    let hit = variants().into_iter().any(|v| {
                        let plain = vary(state(level, area, course, mario), v);
                        let mut with = plain.clone();
                        with.objects = Some(Arc::new(vec![obj(b, 1, pos, bp, it, v.3)]));
                        writes(t, &with) && !writes(t, &plain)
                    });
                    if hit {
                        found.entry(kind.clone()).or_default().insert(format!("{name} at ({}, {}, {})", pos[0], pos[1], pos[2]));
                    }
                }
            }
            for (kind, bhvs) in COMPANIONS {
                let placed: Vec<String> = objects.iter().filter_map(|o| o["bhv"].as_str()).filter(|b| bhvs.contains(b)).map(String::from).collect();
                if let Some(b) = placed.first() {
                    found.entry(kind.to_string()).or_default().insert(format!("{b} (spawns it or needs a state the probe can't make)"));
                }
            }
            for (kind, with) in WITH_KIND {
                if found.contains_key(*with) {
                    found.entry(kind.to_string()).or_default().insert(format!("goes with {with}"));
                }
            }
            if [30, 33, 34].contains(&level) {
                for k in BOWSER_KINDS {
                    found.entry(k.to_string()).or_default().insert("Bowser (spawned by the level, not in its script)".into());
                }
            }
            areas.push(Area { level, area, dir: dir.clone(), course, areas_in_level: list.len(), kinds: found });
        }
    }

    // Kinds that answer "the area" nearly everywhere say nothing about the area: drop them.
    let mut everywhere = BTreeMap::<String, usize>::new();
    for a in &areas {
        for (k, why) in &a.kinds {
            if why.contains("the area") {
                *everywhere.entry(k.clone()).or_default() += 1;
            }
        }
    }
    let ubiquitous: BTreeSet<String> = everywhere.iter().filter(|(_, n)| **n * 10 >= areas.len() * 8).map(|(k, _)| k.clone()).collect();

    // The schema.
    let mut stages = Vec::new();
    let mut used = BTreeMap::<String, usize>::new();
    let mut names = BTreeSet::new();
    for a in &areas {
        let mut children = Vec::new();
        for (k, why) in &a.kinds {
            let course_kind = COURSE_KINDS.contains(&k.as_str()) && (1..=15).contains(&a.course);
            if ubiquitous.contains(k) && why.len() == 1 && why.contains("the area") && !course_kind {
                continue;
            }
            *used.entry(k.clone()).or_default() += 1;
            let reasons: Vec<&String> = why.iter().take(4).collect();
            let more = if why.len() > 4 { format!(" and {} more", why.len() - 4) } else { String::new() };
            let stage = format!("{}{}", camel(&a.dir), if a.areas_in_level > 1 { a.area.to_string() } else { String::new() });
            let node = json!({"kind": k, "name": format!("{stage}{k}"),
                "doc": format!("For {}{}.", reasons.iter().map(|s| s.as_str()).collect::<Vec<_>>().join("; "), more), "params": {}});
            // Object-driven kinds speak only near their objects (see the `Near`
            // kind): distances to objects that move would otherwise multiply
            // into a new state nearly every frame. Area-wide kinds stay as they are.
            let bhvs: BTreeSet<String> = why.iter().filter(|r| r.starts_with("bhv")).map(|r| r.split(' ').next().unwrap().to_string()).collect();
            if why.contains("the area") || bhvs.is_empty() {
                children.push(node);
            } else {
                children.push(json!({"kind": "Near", "name": format!("{stage}{k}Near"), "doc": format!("Within {NEAR_RADIUS} of: {}.", bhvs.iter().cloned().collect::<Vec<_>>().join(", ")),
                    "params": {"bhv": bhvs, "radius": NEAR_RADIUS}, "children": [node]}));
            }
        }
        // Bowser fights: the generic Boss kind needs its behaviour.
        if [30, 33, 34].contains(&a.level) {
            children.push(json!({"kind": "Boss", "name": format!("{}Boss", camel(&a.dir)), "doc": "Bowser: held, distance, his position, hp, action, facing; Mario's facing and spin while holding.", "params": {"bhv": "bhvBowser"}}));
        }
        // Verified mid-level RngLens choke points & Rng::Toggle rules for RNG/GT-coupled areas.
        children.extend(rng_chokepoint_lenses(a.level, a.area));
        let mut name = format!("{}{}", camel(&a.dir), if a.areas_in_level > 1 { a.area.to_string() } else { String::new() });
        while !names.insert(name.clone()) {
            name.push('_');
        }
        let mut params = json!({"level": a.level, "grid_log2": 8});
        if a.areas_in_level > 1 {
            params["area"] = a.area.into();
        }
        if let Some(rule) = rng_toggle_rule(a.level, a.area) {
            params["directive_rules"] = json!([rule]);
        }
        let bindings = course_bindings(a.level, a.area);
        if !bindings.is_empty() {
            params["bound_directives"] = json!(bindings);
        }
        stages.push(json!({"kind": "Stage", "name": name, "doc": format!("Level {} ({}) area {}: {} objectives from its objects.", a.level, a.dir, a.area, children.len()), "params": params, "children": children}));
    }
    let mut root_children: Vec<Value> = ROOT_KINDS.iter().map(|k| json!({"kind": k, "name": k, "params": {}})).collect();
    root_children.extend(stages);
    let schema = json!({"kind": "Root", "name": "Route120", "doc": "120 stars: one Stage per level area from the level entry scripts (examples/gen_star120.rs), each with the objective kinds its objects call for.", "params": {"grid_log2": 10}, "children": root_children});
    let text = serde_json::to_string_pretty(&schema)?;
    let tree = Tree::load(&text)?; // it must load
    std::fs::write(&output, text + "\n")?;

    println!("wrote {}: {} objectives in {} stages", output.display(), tree.insts.len(), areas.len());
    println!("dropped as answering in nearly every area: {ubiquitous:?}");
    println!("kinds used (in how many stages): {used:?}");
    let unused: Vec<&String> = trees.iter().map(|t| &t.1).filter(|k| !used.contains_key(*k)).collect();
    println!("kinds never used: {unused:?}");
    println!("behaviours with no address in obrrt_core (skipped): {unknown_bhv:?}");
    for a in &areas {
        println!("  {}:{} {} -> {}", a.level, a.area, a.dir, a.kinds.keys().filter(|k| !ubiquitous.contains(*k) || a.kinds[*k].len() > 1).cloned().collect::<Vec<_>>().join(" "));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regenerated_us_atlas_matches_all_stages_and_lens_order() -> Result<()> {
        let checked_in: Value = serde_json::from_str(include_str!("../atlases/star120_us.json"))?;
        assert!(us_atlas()? == checked_in, "regenerate with gen_star120 --us");
        Ok(())
    }

    #[test]
    fn course_and_painting_bindings_match_jp_atlas() {
        let atlas: Value = serde_json::from_str(include_str!("../atlases/star120_jp.json")).unwrap();
        let stages = atlas["atlas"]["children"].as_array().unwrap();
        for (name, level, area) in [
            ("Course_BBH", 4, 1), ("Course_THI_Huge", 13, 1), ("Course_THI_Tiny", 13, 2),
            ("Course_THI_Cave", 13, 3), ("Course_TTC", 14, 1), ("Course_RR", 15, 1),
            ("Course_CotMC", 28, 1),
        ] {
            let stage = stages.iter().find(|s| s["name"] == name).unwrap();
            assert_eq!(stage["params"]["bound_directives"], json!(course_bindings(level, area)));
        }
        let upstairs = stages.iter().find(|s| s["name"] == "Upstairs_74to118").unwrap();
        let generated = rng_chokepoint_lenses(6, 2);
        for lens in generated {
            let live = upstairs["children"].as_array().unwrap().iter()
                .find(|s| s["name"] == lens["name"]).unwrap();
            assert_eq!(live["params"]["bound_directives"], lens["params"]["bound_directives"]);
        }
        Tree::load(&atlas["atlas"].to_string()).unwrap();
    }
}
