//! Resolve bindings only when expanding a cell, using its evaluated lens key
//! and the human guide's local anchor (guide and search frame numbers can differ).
use crate::{
    archive::{Archive, Cell},
    objective::Tree,
    speed::{Route, RoutePt},
};
use obrrt_core::target::{TargetVolume, Volume};
use obrrt_core::{Objective, St};
use sm64_binds::SM64Game;
use std::sync::Arc;

/// Frames needed to recognize an arrival without carrying guide object pools.
#[derive(Clone, Copy)]
pub struct GuideSample {
    pub frame: u32,
    pub zone: u32,
    pub stars: i16,
    pub course_bits: u8,
    pub pos: [f32; 3],
    pub airborne: bool,
}

impl From<&RoutePt> for GuideSample {
    fn from(p: &RoutePt) -> Self {
        Self {
            frame: p.frame,
            zone: p.phase.0,
            stars: p.phase.1,
            course_bits: p.course_star_bits,
            pos: p.pos,
            airborne: p.airborne,
        }
    }
}

impl From<&St> for GuideSample {
    fn from(s: &St) -> Self {
        let zone = crate::search::zone(s);
        Self {
            frame: s.frame,
            zone,
            stars: s.stars,
            course_bits: crate::speed::zone_course_star_bits(zone, &s.collected()),
            pos: s.pos,
            airborne: s.action_has(obrrt_core::layout::ACT_FLAG_AIR),
        }
    }
}

pub fn guide_transition(
    mut frames: impl Iterator<Item = GuideSample>,
    min: u32,
    max: u32,
    pad: f32,
) -> Option<Volume> {
    let mut a = frames.next()?;
    let start = a.frame;
    for b in frames {
        let dt = b.frame.checked_sub(start)?;
        if dt > max {
            break;
        }
        let warp = a.zone != b.zone;
        if dt >= min
            && (warp
                || b.course_bits & !a.course_bits != 0
                || b.stars > a.stars
                || (a.airborne && !b.airborne))
        {
            let end = if warp { a.pos } else { b.pos };
            let min = std::array::from_fn(|i| a.pos[i].min(end[i]) - pad);
            let max = std::array::from_fn(|i| a.pos[i].max(end[i]) + pad);
            return TargetVolume::Box { min, max }.explicit();
        }
        if warp {
            break;
        }
        a = b;
    }
    None
}

fn transition(pts: &[RoutePt], anchor: usize, min: u32, max: u32, pad: f32) -> Option<Volume> {
    guide_transition(
        pts.get(anchor..)?.iter().map(GuideSample::from),
        min,
        max,
        pad,
    )
}

pub(crate) fn coin_star_only(st: &St, tree: &Tree) -> bool {
    (1..=15).contains(&st.course)
        && !st.has_star(st.course, 6)
        && (tree.require_100c_first(st) || (st.coins >= 100 && tree.tracks_coins(st)))
}

fn add_pause_phases(
    st: &St, tree: &Tree, key: &[crate::archive::Entry], resolved: &mut Vec<Arc<dyn Objective>>,
) {
    // Only propose phase changes where the active lens will preserve them.
    if obrrt_objectives::extra::tech::enabled("pause") {
        for &(id, _, _) in key {
            let Some(lens) = tree.insts.get(id as usize) else { continue };
            if lens.kind == "PauseGtLens" {
                let gt_mod = lens.params["gt_mod"].as_u64().unwrap_or(2).clamp(2, 16) as u32;
                for target_rem in 0..gt_mod {
                    let d = obrrt_objectives::extra::tech::pause_dir::Pause::GtPhase { gt_mod, target_rem };
                    if d.base_criteria(st) {
                        resolved.push(Arc::new(d));
                    }
                }
            }
        }
    }
}

pub fn objectives_from_mem(
    st: &St,
    mem: &[u8],
    tree: &Tree,
    group: u16,
    zone_frames: u32,
    key: &[crate::archive::Entry],
    route: Option<&Route>,
    guide_anchor: Option<usize>,
) -> Vec<Arc<dyn Objective>> {
    let coin_star_only = coin_star_only(st, tree);
    let mut explicit_rng = false;
    let mut resolved: Vec<_> = tree.active_bindings(
        st,
        group as usize,
        Some(zone_frames),
        key,
    )
    .filter_map(|b| {
        explicit_rng |= matches!(b.target, TargetVolume::RuntimeRng);
        // Skip directives whose active Stage/rule weight is <= 0.0 before running
        // expensive target binding/eligibility (e.g. BitFS Pyramid 1 EnemyLure).
        if tree.directive_weight(st, b.kind.name()).is_some_and(|w| w <= 0.0) {
            return None;
        }
        let guide = if let TargetVolume::GuideTransition {
            lookahead_min,
            lookahead_max,
            pad,
        } = b.target
        {
            let r = route.filter(|r| r.guide_mode)?;
            let idx = guide_anchor?;
            Some(transition(&r.pts, idx, lookahead_min, lookahead_max, pad)?)
        } else {
            None
        };
        obrrt_objectives::inverse::bind_for_search(st, mem, b, guide, coin_star_only)
            .map(Arc::<dyn Objective>::from)
    })
    // v106: `Inverse::FollowGuide` is implicitly available whenever a guide route is
    // loaded (no atlas edits); `ga::eligible_*` applies weights / excludes / `--only-kinds`.
    .chain(crate::follow_guide::objective(route, st))
    .collect();
    add_pause_phases(st, tree, key, &mut resolved);
    if !explicit_rng && let Some(obj) = obrrt_objectives::inverse::rng_inv::runtime(st, 1.) {
        resolved.push(Arc::from(obj));
    }
    resolved
}

pub(crate) fn objectives_from_meta(
    game: &SM64Game,
    st: &St,
    tree: &Tree,
    group: u16,
    zone_frames: u32,
    key: &[crate::archive::Entry],
    route: Option<&Route>,
    guide_anchor: Option<usize>,
) -> Vec<Arc<dyn Objective>> {
    game.with_memory(|mem| {
        objectives_from_mem(st, mem, tree, group, zone_frames, key, route, guide_anchor)
    })
}

pub(crate) fn objectives(
    game: &SM64Game,
    st: &St,
    tree: &Tree,
    archive: &Archive,
    cell: &Cell,
    route: Option<&Route>,
) -> Vec<Arc<dyn Objective>> {
    let guide_anchor = route
        .filter(|r| r.guide_mode)
        .and_then(|r| r.guide_anchor(archive, cell).map(|(idx, _)| idx));
    objectives_from_meta(
        game,
        st,
        tree,
        cell.group,
        cell.frames
            .saturating_sub(archive.entry_frames(cell.node as usize)),
        &cell.key,
        route,
        guide_anchor,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn phase_targets_only_for_active_keys() {
        let spec = json!({"kind":"Root","children":[
            {"kind":"PauseGtLens","params":{"level":9,"center":[0,0,0],"radius":100,"gt_mod":8}}
        ]});
        let tree = Tree::load(&spec.to_string()).unwrap();
        let mut s = St { level:9, health:0x880, action:0x0400_0440, dialog:-1, menu_mode:-1, ..Default::default() };
        let mut out = vec![];
        add_pause_phases(&s, &tree, &tree.key(&s), &mut out);
        assert_eq!(out.len(), 7);
        assert!(out.iter().all(|o| o.kind() == "Pause::GtPhase"));
        s.pos[0] = 101.;
        out.clear();
        add_pause_phases(&s, &tree, &tree.key(&s), &mut out);
        assert!(out.is_empty());
    }

    #[test]
    fn arc_and_wallkick_are_distinct_stage_bindings() {
        let spec = json!({"kind":"Root","children":[{"kind":"Stage","params":{
            "level":14,"bound_directives":[
                {"kind":"Inverse::Arc","weight":2,"target":{"kind":"ActiveStar"}},
                {"kind":"Inverse::Wallkick","weight":3,"target":{"kind":"ActiveStar"},
                 "next_target":{"kind":"Box","min":[0,0,0],"max":[1,1,1]}}
            ]}}]});
        assert!(crate::validate::validate_atlas_str("test", &spec.to_string()).ok);
        let tree = Tree::load(&spec.to_string()).unwrap();
        let st = St { level: 14, ..Default::default() };
        let kinds: Vec<_> = tree.active_bindings(&st, 1, None, &tree.key(&st))
            .map(|b| b.kind.name()).collect();
        assert_eq!(kinds, ["Inverse::Arc", "Inverse::Wallkick"]);
    }

    #[test]
    fn binding_scope_matches_stage_and_emitting_lens_without_changing_key() {
        let b = json!({"kind":"Inverse::GoTo","weight":2.0,"target":{"kind":"NearestCoin"}});
        let mut spec = json!({"kind":"Root","children":[{"kind":"Stage","params":{"level":24},"children":[{"kind":"Busy"}]}]});
        let st = St {
            level: 24,
            ..Default::default()
        };
        let bare = Tree::load(&spec.to_string()).unwrap();
        let key = bare.key(&st);
        spec["children"][0]["params"]["bound_directives"] = json!([b]);
        spec["children"][0]["children"][0]["params"] = json!({"bound_directives":[b]});
        let tree = Tree::load(&spec.to_string()).unwrap();
        assert_eq!(tree.key(&st), key);
        assert_eq!(tree.active_bindings(&st, 1, None, &[]).count(), 1);
        assert_eq!(tree.active_bindings(&st, 1, None, &[(2, 0, 7)]).count(), 2);
        assert_eq!(tree.active_bindings(&st, 0, None, &[]).count(), 0);
    }

    #[test]
    fn fieldless_near_gate_binds_without_creating_a_bucket_field() {
        use crate::testutil::{obj, with_objects};
        let spec = json!({"kind":"Root", "children":[{"kind":"Near","params":{
            "bhv":["bhvYellowCoin"], "radius":100,"bound_directives":[
            {"kind":"Inverse::GoTo","weight":1,"target":{"kind":"NearestCoin"}}]}}]});
        let tree = Tree::load(&spec.to_string()).unwrap();
        for (x, n) in [(80., 1), (120., 0)] {
            let st = with_objects(St::default(), vec![obj("bhvYellowCoin", 1, [x, 0., 0.])]);
            assert_eq!(
                tree.active_bindings(&st, 0, None, &tree.key(&st)).count(),
                n
            );
        }
    }

    #[test]
    fn validator_checks_all_binding_shapes_and_reports_location() {
        let targets = [
            json!({"kind":"Painting","course":1}),
            json!({"kind":"NearestDoor"}),
            json!({"kind":"Warp","id":0}),
            json!({"kind":"ActiveStar"}),
            json!({"kind":"NearestCoin"}),
            json!({"kind":"Platform","beh_hint":"Seesaw"}),
            json!({"kind":"GuideTransition","lookahead_min":1,"lookahead_max":30,"pad":5}),
            json!({"kind":"Cylinder","x":0,"z":0,"r":1,"y_min":-1,"y_max":1}),
            json!({"kind":"Box","min":[0,0,0],"max":[1,1,1]}),
            json!({"kind":"Slab","center":[0,0,0],"normal":[0,0,1],"half_extents":[1,2,3]}),
        ];
        let binding = |target| json!({"kind":"Inverse::GoTo","weight":3,"target":target});
        let atlas = |raw| {
            json!({"kind":"Root","name":"root","params":{"bound_directives":raw}}).to_string()
        };
        let valid = atlas(json!(targets.map(binding)));
        assert!(crate::validate::validate_atlas_str("test", &valid).ok);
        let enemy = |frames| json!({"kind":"EnemyPose","behavior":"bhvBobomb","pos":[0,0,60],"yaw":0,"frames":frames});
        let lure = |target| json!({"kind":"Inverse::EnemyLure","weight":3,"target":target});
        assert!(crate::validate::validate_atlas_str("test", &atlas(json!([lure(enemy(3))]))).ok);
        for raw in [
            json!({}),
            json!([{"kind":"Typo","target":{"kind":"ActiveStar"},"weight":1}]),
            json!([{"kind":"inverse_goto","target":{"kind":"ActiveStar"},"weight":-1}]),
            json!([binding(json!({"kind":"Box","min":[0,0,0],"max":[1,0,3]}))]),
            json!([binding(
                json!({"kind":"Slab","center":[0,0,0],"normal":[0,0,0],"half_extents":[1,2,3]})
            )]),
            json!([binding(
                json!({"kind":"GuideTransition","lookahead_min":12,"lookahead_max":8,"pad":1})
            )]),
            json!([binding(enemy(3))]),
            json!([binding(json!({"kind":"RuntimeRng"}))]),
            json!([{"kind":"Inverse::RngSteer","weight":1,"target":{"kind":"ActiveStar"}}]),
            json!([{"kind":"Inverse::DynGeo","weight":1,"target":{"kind":"PyramidTilt","slot":84,"nx":1,"nz":1}}]),
            json!([lure(enemy(0))]),
            json!([lure(json!({"kind":"NearestCoin"}))]),
            json!([{"kind":"Inverse::Arc","target":{"kind":"ActiveStar"},"weight":1,
                    "next_target":{"kind":"NearestCoin"}}]),
        ] {
            let report = crate::validate::validate_atlas_str("test", &atlas(raw));
            assert!(!report.ok);
            assert!(
                report
                    .findings
                    .iter()
                    .any(|f| f.code == "invalid_bound_directive"
                        && f.path == "root.params.bound_directives")
            );
        }
    }

    #[test]
    fn clips_bind_only_to_slabs_with_horizontal_normals() {
        for kind in ["Inverse::Wallclip", "Inverse::PusherClip"] {
            let mut spec = json!({"kind":"Root","params":{"bound_directives":[{
                "kind":kind,"weight":2,"target":{
                    "kind":"Slab","center":[0,100,0],"normal":[0,0,1],"half_extents":[200,100,5]
                }
            }]}});
            let tree = Tree::load(&spec.to_string()).unwrap();
            let state = St::default();
            let key = tree.key(&state);
            let binding = tree.active_bindings(&state, 0, None, &key).next().unwrap();
            assert_eq!(binding.kind.name(), kind);
            spec["params"]["bound_directives"][0]["target"]["normal"] = json!([0, 1, 0]);
            assert!(Tree::load(&spec.to_string()).is_err());
            spec["params"]["bound_directives"][0]["target"] = json!({"kind":"NearestDoor"});
            assert!(Tree::load(&spec.to_string()).is_err());
        }
    }

    #[test]
    fn live_bindings_resolve_the_selected_warp_hitbox_and_collision_partitions() {
        use crate::testutil::{obj, with_objects};
        use obrrt_core::layout::*;
        use obrrt_core::target::{BoundDirective, BoundKind};
        let addr = addrs();
        let pool = addr.gObjectPool as usize;
        let mut mem = vec![
            0u8;
            pool.max(addr.gStaticSurfacePartition as usize)
                .max(addr.gMarioStates as usize)
                .max(addr.gDynamicSurfacePartition as usize)
                + 65536
        ];
        let put = |m: &mut [u8], p: usize, v: u32| m[p..p + 4].copy_from_slice(&v.to_le_bytes());
        let area = 0x1000;
        put(&mut mem, addr.gCurrentArea as usize, area as u32);
        put(&mut mem, area + 0x14, 0x1100);
        mem[0x1100] = 27;
        put(&mut mem, 0x1104, (pool + OBJECT_SIZE) as u32);
        put(
            &mut mem,
            addr.gMarioStates as usize + MARIO_marioObj,
            pool as u32,
        );
        for (slot, radius, h) in [(0, 50_f32, 160_f32), (1, 30., 60.)] {
            put(
                &mut mem,
                pool + slot * OBJECT_SIZE + OBJ_hitboxRadius,
                radius.to_bits(),
            );
            put(
                &mut mem,
                pool + slot * OBJECT_SIZE + OBJ_hitboxHeight,
                h.to_bits(),
            );
        }
        let mut coin = obj("bhvYellowCoin", 1, [100., 200., 0.]);
        coin.interact_type = INTERACT_COIN;
        let platform = obj("bhvSeesawPlatform", 2, [0.; 3]);
        let mut st = with_objects(St::default(), vec![coin, platform]);
        let resolve = |st: &St, target| {
            let b = BoundDirective {
                kind: BoundKind::InverseGoTo,
                weight: 1.,
                next_target: None,
                min_speed: None,
                target_yaw: None,
                actor_slot: None,
                required_action: None,
                target,
            };
            obrrt_objectives::inverse::bind(st, &mem, &b, None)
        };
        for target in [TargetVolume::NearestCoin, TargetVolume::Warp { id: 27 }] {
            let o = resolve(&st, target).unwrap();
            assert_eq!(o.steer_target(&st), Some([20., 40., 0.]));
        }
        assert!(resolve(&st, TargetVolume::Warp { id: 28 }).is_none());
        assert!(resolve(&st, TargetVolume::ActiveStar).is_none());

        // A painting and a moving platform share the same triangle footprint.
        for (partition, node, surface, kind, owner) in [
            (addr.gStaticSurfacePartition, 0x2000, 0x3000, 0xd3u16, 0),
            (
                addr.gDynamicSurfacePartition,
                0x2010,
                0x3100,
                0,
                (pool + 2 * OBJECT_SIZE) as u32,
            ),
        ] {
            put(&mut mem, partition as usize, node as u32);
            put(&mut mem, node + 4, surface as u32);
            mem[surface..surface + 2].copy_from_slice(&kind.to_le_bytes());
            for (i, v) in [0i16, 0, 0, 0, 0, 100, 100, 0, 0].into_iter().enumerate() {
                let p = surface + 0x0a + 2 * i;
                mem[p..p + 2].copy_from_slice(&v.to_le_bytes());
            }
            put(&mut mem, surface + 0x20, 1_f32.to_bits());
            put(&mut mem, surface + 0x2c, owner);
        }
        put(&mut mem, area + 0x18, 0x1200);
        mem[0x1200..0x1204].copy_from_slice(&[1, 9, 1, 10]); // node -> BoB
        st.pos = [20., 20., 20.];
        st.floor_type = 0xd3;
        for (target, has_floor) in [
            (TargetVolume::Painting { course: 1 }, false),
            (
                TargetVolume::Platform {
                    beh_hint: "Seesaw".into(),
                },
                true,
            ),
        ] {
            let b = BoundDirective {
                kind: BoundKind::InverseGoTo,
                weight: 1.,
                next_target: None,
                min_speed: None,
                target_yaw: None,
                actor_slot: None,
                required_action: None,
                target,
            };
            let o = obrrt_objectives::inverse::bind(&st, &mem, &b, None).unwrap();
            if has_floor {
                assert!(!o.eta(&st, &st, &mut Default::default()).done());
                st.floor_obj = Some(2);
            }
            assert!(o.eta(&st, &st, &mut Default::default()).done());
        }

        let mut regular = obj("bhvStar", 1, [100., 0., 0.]);
        regular.interact_type = INTERACT_STAR_OR_KEY;
        let mut hundred = obj("bhvSpawnedStarNoLevelExit", 2, [1500., 0., 0.]);
        hundred.interact_type = INTERACT_STAR_OR_KEY;
        hundred.beh_params = 6 << 24;
        for field in [OBJ_hitboxRadius, OBJ_hitboxHeight] {
            put(&mut mem, pool + 2 * OBJECT_SIZE + field, 30_f32.to_bits());
        }
        st.course = 15;
        st.coins = 100;
        st = with_objects(st, vec![regular, hundred]);
        let cannon = BoundDirective {
            kind: BoundKind::Cannon,
            weight: 4.,
            target: TargetVolume::ActiveStar,
            next_target: None,
            min_speed: None,
            target_yaw: None,
            actor_slot: None,
            required_action: None,
        };
        let bind = |st: &St, coin_only| obrrt_objectives::inverse::bind_for_search(st, &mem, &cannon, None, coin_only);
        assert!(bind(&st, false).is_none());
        st.action = ACT_IN_CANNON;
        st.action_state = 2;
        let ordinary = bind(&st, false).unwrap();
        let paired = bind(&st, true).unwrap();
        assert_eq!(paired.kind(), "Inverse::Cannon");
        assert!(ordinary.steer_target(&st).unwrap()[0] < 100.);
        assert!(paired.steer_target(&st).unwrap()[0] > 1000.);
        let mut after = st.clone();
        after.stars += 1;
        after.course_stars[14] = 1;
        assert!(!paired.eta(&after, &st, &mut Default::default()).done());
        after.course_stars[14] = 0x40;
        assert!(paired.eta(&after, &st, &mut Default::default()).done());
    }

    #[test]
    fn guide_lookahead_uses_source_zone_and_absolute_guide_frame_deltas() {
        fn pt(frame: u32, zone: u32, pos: f32, airborne: bool) -> RoutePt {
            RoutePt {
                zone_frames: 0,
                frame,
                phase: (zone, 1, 0, 1),
                airborne,
                swimming: false,
                action: 0x0400_0440,
                fight_phase: None,
                red_coins: 0,
                coins: 0,
                coin_pareto: false,
                supply_sig: 0,
                suffix_cluster_coins: [0; 16],
                pos: [pos, 5., 2.],
                vel: [0.; 3],
                cam_yaw: 0, cam_selection: 0,
                course_star_bits: 0,
                controllable: true,
                key: Box::new([]),
            }
        }
        let pts = [
            pt(900, 1, 10., true),
            pt(901, 1, 30., false),
            pt(902, 2, -9000., false),
        ];
        assert_eq!(
            transition(&pts, 0, 1, 2, 2.).unwrap().center(),
            [20., 5., 2.]
        );
        assert_eq!(
            transition(&pts, 0, 2, 2, 2.).unwrap().center(),
            [30., 5., 2.]
        );
        assert!(transition(&pts, 0, 3, 8, 2.).is_none());
    }

    #[test]
    fn disabling_star_collect_does_not_force_coin_star_only() {
        let spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 14,
                    "directive_weights": { "Star::Collect": 0.0 },
                    "bound_directives": [
                        { "kind": "Inverse::Arc", "weight": 2.0, "target": { "kind": "ActiveStar" } }
                    ]
                }
            }]
        });
        let tree = Tree::load(&spec.to_string()).unwrap();
        let mut st = St {
            level: 14,
            course: 14,
            coins: 20,
            ..Default::default()
        };
        // Setting Star::Collect = 0.0 must NOT force coin_star_only on a regular non-100c star.
        assert!(!coin_star_only(&st, &tree));

        // Explicit require_100c_first STILL forces coin_star_only until star 6 is collected.
        let spec_100c = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 14,
                    "require_100c_first": true,
                    "key_coins": true
                }
            }]
        });
        let tree_100c = Tree::load(&spec_100c.to_string()).unwrap();
        assert!(coin_star_only(&st, &tree_100c));
        st.course_stars[13] |= 1 << 6;
        assert!(!coin_star_only(&st, &tree_100c));

        // Tracking coins with >= 100 coins also forces coin_star_only until star 6 is collected.
        let spec_coins = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 14,
                    "key_coins": true
                }
            }]
        });
        let tree_coins = Tree::load(&spec_coins.to_string()).unwrap();
        st.course_stars[13] = 0;
        assert!(!coin_star_only(&st, &tree_coins));
        st.coins = 100;
        assert!(coin_star_only(&st, &tree_coins));
    }

    #[test]
    fn speedbuild_and_new_tech_directives_validate_and_bind_from_atlas() {
        use obrrt_core::layout::*;
        let spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 24,
                    "directive_weights": {
                        "Tech::BrakingHsg": 20.0,
                        "Tech::CUpBrakingHsg": 20.0,
                        "Tech::HyperCrawl": 18.0,
                        "Tech::HyperWalkBuild": 18.0,
                        "Tech::HyperHoldWalk": 16.0,
                        "Tech::HyperShell": 16.0,
                        "Tech::SlopeCarryRedirect": 20.0
                    },
                    "bound_directives": [{
                        "kind": "Inverse::SpeedBuild",
                        "weight": 6.0,
                        "target": { "kind": "Cylinder", "x": 100, "z": 1200, "r": 250, "y_min": 250, "y_max": 500 },
                        "min_speed": 150.0,
                        "target_yaw": -32768,
                        "required_action": 16779404
                    }]
                }
            }]
        });
        let report = crate::validate::validate_atlas_str("speedbuild_test", &spec.to_string());
        assert!(report.ok, "validation failed: {:?}", report.findings);
        let tree = Tree::load(&spec.to_string()).unwrap();

        let addr = addrs();
        let mut mem = vec![
            0u8;
            (addr.gStaticSurfacePartition as usize)
                .max(addr.gDynamicSurfacePartition as usize)
                .max(addr.gCurrentArea as usize)
                + 65536
        ];
        let put = |m: &mut [u8], p: usize, v: u32| m[p..p + 4].copy_from_slice(&v.to_le_bytes());
        let area = 0x1000usize;
        put(&mut mem, addr.gCurrentArea as usize, area as u32);
        mem[area + 2..area + 4].copy_from_slice(&0u16.to_le_bytes()); // normal terrain

        // Static sloped SURFACE_SLIPPERY (0x14) floor triangle in cell 0 + blocking wall in wall list.
        let floor_node = 0x2000usize;
        let floor_surf = 0x3000usize;
        put(&mut mem, addr.gStaticSurfacePartition as usize, floor_node as u32);
        put(&mut mem, floor_node + 4, floor_surf as u32);
        mem[floor_surf..floor_surf + 2].copy_from_slice(&0x0014u16.to_le_bytes());
        for (i, v) in [0i16, 500, 0, 200, 500, 0, 100, 365, 200].into_iter().enumerate() {
            let p = floor_surf + 0x0a + 2 * i;
            mem[p..p + 2].copy_from_slice(&v.to_le_bytes());
        }
        let ny = 0.8289f32;
        let nz = (1.0 - ny * ny).sqrt();
        put(&mut mem, floor_surf + 0x1c, 0.0f32.to_bits());
        put(&mut mem, floor_surf + 0x20, ny.to_bits());
        put(&mut mem, floor_surf + 0x24, nz.to_bits());

        let wall_node = 0x2020usize;
        let wall_surf = 0x3100usize;
        let wall_head = addr.gStaticSurfacePartition as usize
            + SPATIAL_PARTITION_WALLS as usize * SURFACE_NODE_SIZE;
        put(&mut mem, wall_head, wall_node as u32);
        put(&mut mem, wall_node + 4, wall_surf as u32);
        for (i, v) in [-50i16, 300, 200, 250, 300, 200, 100, 600, 200].into_iter().enumerate() {
            let p = wall_surf + 0x0a + 2 * i;
            mem[p..p + 2].copy_from_slice(&v.to_le_bytes());
        }
        put(&mut mem, wall_surf + 0x1c, 0.0f32.to_bits());
        put(&mut mem, wall_surf + 0x20, 0.0f32.to_bits());
        put(&mut mem, wall_surf + 0x24, (-1.0f32).to_bits());

        let mut st = St {
            level: 24,
            area: 1,
            pos: [100.0, 440.0, 140.0],
            floor_y: 440.0,
            water_level: 500,
            action: 0x0400_0440,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(Vec::new()));
        let key = tree.key(&st);
        let binding = tree.active_bindings(&st, 1, None, &key).next().unwrap();
        assert_eq!(binding.kind.name(), "Inverse::SpeedBuild");
        let obj = obrrt_objectives::inverse::bind(&st, &mem, binding, None).unwrap();
        assert_eq!(obj.kind(), "Inverse::SpeedBuild");
        assert!(obj.base_criteria(&st));
        assert!(!obj.gen0_seeds(&st).is_empty());
        assert!(!obj.gen0_policies(&st).is_empty());
        let mask = obrrt_core::ButtonConstraints::new(obrrt_core::buttons::A_BUTTON | obrrt_core::buttons::B_BUTTON, 0).unwrap();
        assert!(obj.gen0_seeds_with_buttons(&st, mask).iter().flatten().all(|p| p.button & mask.forbid == 0));
        for (_, policy) in obj.gen0_policies_with_buttons(&st, mask) {
            assert_eq!(policy.pad(std::slice::from_ref(&st), &[]).button & mask.forbid, 0);
        }
    }

    #[test]
    fn zero_weight_directive_rules_skip_binding_generation() {
        let spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 19,
                    "area": 1,
                    "directive_rules": [{
                        "min_x": -2450.0,
                        "max_x": -1350.0,
                        "min_y": -3250.0,
                        "max_y": -2650.0,
                        "min_z": -1150.0,
                        "max_z": -315.0,
                        "weights": { "Inverse::GoTo": 0.0 }
                    }],
                    "directive_weights": { "Inverse::GoTo": 18.0 },
                    "bound_directives": [{
                        "kind": "Inverse::GoTo",
                        "weight": 6.0,
                        "target": {
                            "kind": "Box",
                            "min": [-2000.0, -3000.0, -400.0],
                            "max": [-1800.0, -2800.0, -200.0]
                        }
                    }]
                }
            }]
        });
        let tree = Tree::load(&spec.to_string()).unwrap();
        let mut st = St {
            level: 19,
            area: 1,
            pos: [-2000.0, -2950.0, -715.0],
            health: 0x280,
            lives: 4,
            action: 0x0400_0440,
            dialog: -1,
            menu_mode: -1,
            objects: Some(Arc::new(Vec::new())),
            ..Default::default()
        };
        let key_in = tree.key(&st);
        let group_in = tree.group(&st);
        let objs_in = objectives_from_mem(&st, &[], &tree, group_in, 0, &key_in, None, None);
        assert!(
            !objs_in.iter().any(|o| o.kind() == "Inverse::GoTo"),
            "zero-weight directive_rule must skip binding before bind_for_search"
        );

        // Outside the zero-weight rule box (Track 85 lip z=-306), the directive binds normally.
        st.pos = [-1945.0, -3060.0, -306.0];
        let key_out = tree.key(&st);
        let group_out = tree.group(&st);
        let objs_out = objectives_from_mem(&st, &[], &tree, group_out, 0, &key_out, None, None);
        assert!(
            objs_out.iter().any(|o| o.kind() == "Inverse::GoTo"),
            "directive must still bind outside zero-weight directive_rule box"
        );
    }
}
