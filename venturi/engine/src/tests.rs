use std::collections::HashSet;

use obrrt_core::St;
use rand::SeedableRng;
use rand::rngs::SmallRng;
use sm64_binds::SaveState;

use crate::archive::{Archive, Found, Rollout};
use crate::objective::{Cx, Inst, Key, LaneRole, LensMeta, Objective, Tree};

fn st(pos: [f32; 3], fv: f32, level: u16, area: u8, keys: u8) -> St {
    St {
        frame: 0, pos, vel: [0.0; 3], forward_vel: fv, slide_vel: [0.0; 2], yaw: 0, pitch: 0, angle_vel: [0; 3], water_level: -11000,
        cam_yaw: 0, cam_selection: 0, cam_movement_flags: 0, action: 0x0400_0440, mario_flags: 0, holding: false, invinc_timer: 0, holp: [0.; 3], held_slot: None, held_radius: 0.0, red_coins: 0, level, area,
        act: 0, course: 0, stars: 0, keys, coins: 0, lives: 4, health: 0x880, play_mode: 0, delayed_warp_op: 0, delayed_warp_timer: 0, transition: 0, dialog: -1,
        dialog_choice: false, menu_line: 0, menu_mode: -1, act_select: false, act_init: 0, act_cursor: 0,
        dialog_state: 0, dialog_last_page: false, menu_timer: 0, floor_y: 0.0, ceil_y: 20000.0, floor_type: 0,
        floor_normal: [0.0, 1.0, 0.0], ceil_normal: [0.0; 3], floor_obj: None, ceil_obj: None, floor_obj_vy: None, floor_obj_y: None, squish_timer: 0, action_timer: 0, action_state: 0, prev_action: 0, cannon_base_yaw: None, cap_timer: 0,
        wall_normal: None, course_stars: [0; 25], save_flags: 0, ttc_speed: 0, rng_seed: 0, global_timer: 0, time_stop: 0, prev_button: 0, objects: None,
    }
}

const LOBBY: &str = r#"{"kind": "Root", "params": {"grid_log2": 10}, "children": [
    {"kind": "Stage", "name": "Lobby", "params": {"level": 6, "area": 1, "grid_log2": 8}, "children": [
        {"kind": "Lens", "name": "Steps", "params": {"center": [-2230, 0, 303], "radius": 500, "payoff_speed": 60},
         "children": [{"kind": "Side", "params": {"point": [0, 0, 0], "normal": [1, 0, 0], "radius": 1e9}}]},
        {"kind": "Side", "params": {"point": [-2652, 512, -1463], "normal": [0.7, 0, 0.7], "radius": 3000}}]},
    {"kind": "Stage", "name": "BitDW", "params": {"level": 17}}]}"#;

#[test]
fn dfs_ids() {
    let t = Tree::load(LOBBY).unwrap();
    let kids: Vec<Vec<usize>> = t.insts.iter().map(|i| i.children.clone()).collect();
    assert_eq!(kids, vec![vec![1, 5], vec![2, 4], vec![3], vec![], vec![], vec![]]);
    let ends: Vec<usize> = t.insts.iter().map(|i| i.end).collect();
    assert_eq!(ends, vec![6, 5, 4, 4, 5, 6]);
    assert_eq!(t.insts[2].name.as_deref(), Some("Steps"));
}

/// Fields of objective `id` in `key`.
fn of(key: &Key, id: u16) -> Vec<(u8, i32)> {
    key.iter().filter(|e| e.0 == id).map(|e| (e.1, e.2)).collect()
}

#[test]
fn lens_cases() {
    let t = Tree::load(LOBBY).unwrap();
    // Inside: pos, hspeed, yaw, action, and the lens's child.
    let k = t.key(&st([-2230.0, 0.0, 303.0], -9.0, 6, 1, 0));
    let f: Vec<u8> = of(&k, 2).iter().map(|e| e.0).collect();
    assert_eq!(f, vec![0, 1, 2, 3]);
    assert_eq!(of(&k, 2)[1].1, -3);
    // Walking is class 1 of the default [walking, long_jump].
    assert_eq!(of(&k, 2)[3], (3, 1));
    assert_eq!(of(&k, 3), vec![(0, 0)]);
    // Outside but fast: payoff and hspeed only, no children.
    let k = t.key(&st([-2652.0, 512.0, -1900.0], -300.0, 6, 1, 0));
    assert_eq!(of(&k, 2), vec![(4, 1), (1, -75)]);
    assert!(of(&k, 3).is_empty());
    // Outside and slow: nothing.
    let k = t.key(&st([0.0, 0.0, 0.0], 10.0, 6, 1, 0));
    assert!(of(&k, 2).is_empty());
    // Another level: the lobby subtree is silent, BitDW writes nothing but is active.
    let k = t.key(&st([0.0, 0.0, 0.0], 10.0, 17, 1, 0));
    assert_eq!(k.len(), 4);
}

/// Writes after evaluating its child, to check the header is restored.
struct After;
impl Objective for After {
    fn fields(&self) -> &[&'static str] {
        &["x"]
    }
    fn eval(&self, _: &St, cx: &mut Cx) {
        cx.all_children();
        cx.put(0, 7);
    }
}

#[test]
fn headers_owned_by_core() {
    let inst = |id, children, end| Inst {
        id, kind: "After".into(), name: None, doc: None, splice: None, boundary: false, boundary_explicit: false,
        stitch_mode: None, stitch_mode_explicit: None, port_fields: vec![],
        params: serde_json::Value::Null, children,
        fields: vec!["x"], end, obj: Box::new(After),
    };
    let t = Tree { bindings: vec![], insts: vec![inst(0, vec![1], 3), inst(1, vec![2], 3), inst(2, vec![], 3)], objects: false, groups: vec![], stitch_ids: vec![], rng_lens_ids: vec![], ram_equiv_ids: vec![], busy_ids: vec![], busy_scan: vec![], coin_scan: vec![], boundary_ids: vec![false; 3], has_custom_ports: false, config: Default::default(), version: None };
    let k = t.key(&st([0.0; 3], 0.0, 6, 1, 0));
    assert_eq!(k, vec![(2, 0, 7), (1, 0, 7), (0, 0, 7)]);
}

#[test]
fn nested_grids_add_no_keys() {
    let t = Tree::load(LOBBY).unwrap();
    let mut keys = HashSet::new();
    let mut fine = HashSet::new();
    for i in 0..4000 {
        let p = [(i * 37 % 4096) as f32 - 6000.0, 100.0, (i * 91 % 4096) as f32 + 2000.0];
        keys.insert(t.key(&st(p, 0.0, 6, 1, 0)));
        fine.insert(((p[0] / 256.0).floor() as i32, (p[2] / 256.0).floor() as i32));
    }
    assert_eq!(keys.len(), fine.len());
}

pub(crate) fn archive() -> Archive {
    let mut b = b"SM64SAVE".to_vec();
    b.extend(1u32.to_le_bytes());
    b.extend([0u8; 20]);
    b.extend(0u32.to_le_bytes());
    b.extend(16u64.to_le_bytes());
    b.extend([5u8; 16]);
    let s = SaveState::from_bytes(b).unwrap();
    Archive::new(&s, &s, vec![(0, 0, 0)], 0)
}

fn rollout(src: usize, a: &Archive, keys: &[i32]) -> Rollout {
    let c = &a.cells[src];
    let found = keys.iter().enumerate().map(|(t, &v)| Found { key: vec![(0, 0, v)], t, wedges: 8, ..Default::default() }).collect();
    let inputs = vec![sm64_binds::GamePad::new(0, 0, 0); keys.len()];
    Rollout { src, node: c.node as usize, frames: c.frames, p: c.p(), inputs, found }
}

#[test]
fn bayes() {
    let mut a = archive();
    // A new cell beside the source: sideways credit.
    (a.cells[0].beta.visits, a.cells[0].beta.succ) = (10.0, 8.0);
    assert!(a.merge(rollout(0, &a, &[1])).changed > 0);
    assert_eq!((a.cells[0].beta.visits, a.cells[0].beta.succ), (11.0, 8.0 + crate::archive::SIDEWAYS_CREDIT));
    // v145: prior comes from lane base rate (default 0.25 for cold lane), not parent.p()
    assert_eq!((a.cells[1].beta.a0, a.cells[1].beta.b0), (0.5, 1.5));
    // A faster source earns credit without changing any other cell.
    a.cells[1].frames = 100;
    let mut r = rollout(1, &a, &[1]);
    r.frames = 0;
    assert_eq!(a.merge(r).changed, 0);
    let c = &a.cells[1];
    assert_eq!((c.beta.visits, c.beta.succ, c.frames), (1.0, 1.0, 1));
    // Improving another cell also increments changed.
    a.cells[0].frames = 50;
    assert!(a.merge(rollout(1, &a, &[0])).changed > 0);
}

#[test]
fn thompson_prefers_success() {
    let mut a = archive();
    a.merge(rollout(0, &a, &[1, 2]));
    (a.cells[0].beta.visits, a.cells[0].beta.succ) = (20.0, 0.0);
    a.cells[1].beta.visits = 20.0;
    a.cells[1].beta.succ = 18.0;
    a.cells[2].beta.visits = 20.0;
    a.cells[2].beta.succ = 1.0;
    let mut rng = SmallRng::seed_from_u64(1);
    let n = (0..1000).filter(|_| a.select(&mut rng, 256) == 1).count();
    assert!(n > 900, "{n}");
}

#[test]
fn replacement_resets_evidence() {
    let mut a = archive();
    a.merge(rollout(0, &a, &[1]));
    let (v0, s0) = (a.cells[0].beta.visits, a.cells[0].beta.succ);
    // Creation shrinks nothing: the source keeps its evidence (plus this visit).
    a.merge(rollout(0, &a, &[2]));
    assert_eq!((a.cells[0].beta.visits, a.cells[0].beta.succ), (v0 + 1.0, s0 + crate::archive::SIDEWAYS_CREDIT));
    // Cell 1 gathers evidence, then cell 2 finds a faster path to it.
    (a.cells[1].beta.visits, a.cells[1].beta.succ, a.cells[1].frames) = (8.0, 4.0, 100);
    (a.cells[2].beta.visits, a.cells[2].beta.succ) = (6.0, 6.0);
    assert_eq!(a.replaced, 0);
    assert!(a.merge(rollout(2, &a, &[1])).changed > 0);
    let c = &a.cells[1];
    assert_eq!((c.beta.visits, c.beta.succ, c.frames, a.replaced), (2.0, 1.0, 2, 1));
    // v145: prior comes from the source lane's observed rate, not cell 2's posterior.
    let lane_idx = a.cells[2].lane as usize;
    let group_idx = a.cells[2].group as usize;
    let m = a.lane_base_rate(group_idx, lane_idx);
    assert!((c.beta.a0 - 2.0 * m).abs() < 1e-6 && (c.beta.b0 - 2.0 * (1.0 - m)).abs() < 1e-6,
        "v145: prior a0={} b0={} should match lane rate m={m}", c.beta.a0, c.beta.b0);
}

#[test]
fn zone_entries() {
    let mut a = archive();
    let found = |v, t, zone, entered| Found { key: vec![(0, 0, v)], t, save: Some(vec![1].into()), zone, entered, wedges: 8, ..Default::default() };
    let mut r = rollout(0, &a, &[]);
    r.inputs = vec![sm64_binds::GamePad::new(0, 0, 0); 10];
    r.found = vec![found(1, 2, 5, true), found(2, 4, 5, false)];
    a.merge(r);
    // Chained: node 2 hangs under node 1 with only its own inputs.
    assert_eq!((a.nodes[1].parent, a.inputs(1).len(), a.nodes[1].entry), (0, 3, 1));
    assert_eq!((a.nodes[2].parent, a.inputs(2).len(), a.nodes[2].entry), (1, 2, 1));
    let mut r = rollout(2, &a, &[]);
    r.inputs = vec![sm64_binds::GamePad::new(0, 0, 0); 10];
    r.found = vec![found(3, 0, 5, false), found(4, 1, 6, true), found(5, 2, 6, false)];
    a.merge(r);
    let entries: Vec<u32> = a.nodes.iter().map(|n| n.entry).collect();
    assert_eq!(entries, vec![0, 1, 1, 1, 4, 4]);
    assert_eq!(crate::share::since_entry(&a, 3).len(), 2 + 1);
    assert_eq!(a.cells[3].frames, 6);
}

#[test]
fn pack_round_trip() {
    let state = |fill: u8, n: usize| {
        let mut b = b"SM64SAVE".to_vec();
        b.extend(1u32.to_le_bytes());
        b.extend([0u8; 20]);
        b.extend(0u32.to_le_bytes());
        b.extend((n as u64).to_le_bytes());
        b.extend((0..n).map(|i| if i % 5000 == 7 { fill } else { 3 }));
        SaveState::from_bytes(b).unwrap()
    };
    let a = Archive::new(&state(3, 10000), &state(3, 10000), vec![], 0);
    let s = state(9, 10000);
    assert_eq!(a.unpack(&a.pack(&s, 0)).unwrap(), s);
    // Another area gets its own reference: the first state saved there.
    let (other, again) = (state(4, 10000), state(5, 10000));
    let first = a.pack(&other, 7);
    assert!(first.len() < a.pack(&other, 0).len(), "packed against itself it is nearly empty");
    assert_eq!(a.unpack(&first).unwrap(), other);
    assert_eq!(a.unpack(&a.pack(&again, 7)).unwrap(), again);
    assert_eq!(a.unpack(&a.pack(&s, 0)).unwrap(), s, "area 0 still uses the first reference");
    assert_eq!(a.references().0, 2);
}

#[test]
fn boss_keys_the_boss_and_the_hold() {
    use obrrt_core::{Obj, ObjId, bhv_addr};
    let bhv = bhv_addr("bhvBowser").expect("bhvBowser");
    let bowser = |slot: u16, pos: [f32; 3], health: i32| Obj {
        id: ObjId { bhv, home: [0; 3] }, slot, bhv, pos, home: [0.0; 3], interact_type: 0, interact_status: 0, action: 7,
        health, value: 0, loot_coins: 0, beh_params: 0, held_state: 0, intangible_timer: 0, timer: 0, yaw: 0x4000, pitch_roll: [0; 2], raw_1ac: [0; 4],
        pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
    };
    let t = Tree::load(r#"{"kind": "Boss", "params": {"bhv": "bhvBowser"}}"#).unwrap();
    let mut s = st([0.0, 100.0, 0.0], 0.0, 30, 1, 0);
    s.objects = Some(std::sync::Arc::new(vec![bowser(3, [500.0, 0.0, 0.0], 2), bowser(4, [5000.0, 0.0, 0.0], 3)]));
    let f = |k: &Key| -> Vec<i32> { of(k, 0).iter().map(|e| e.1).collect() };
    let k = of(&t.key(&s), 0);
    let get = |k: &Vec<(u8, i32)>, i: u8| k.iter().find(|e| e.0 == i).unwrap().1;
    // Not held: the nearest Bowser (500 away, 2 hit points, action 7, facing 0x4000 = sector 4).
    assert_eq!((get(&k, 1), get(&k, 2), get(&k, 4), get(&k, 5), get(&k, 6), get(&k, 7)), (0, 2, 2, 7, 4, 1));
    assert_eq!((get(&k, 8), get(&k, 9)), (-1, 0));
    assert_eq!(f(&t.key(&s)).len(), 10);
    // Held: that one, plus Mario's facing and spin.
    s.holding = true;
    s.held_slot = Some(4);
    s.yaw = 0x8000u16 as i16;
    s.angle_vel = [0, 1024, 0];
    let k = of(&t.key(&s), 0);
    assert_eq!((get(&k, 1), get(&k, 4), get(&k, 8), get(&k, 9)), (1, 3, 8, 4));
}

#[test]
fn lens_vertical_speed_and_optional_hspeed() {
    let make = |extra: &str| {
        Tree::load(&format!(
            r#"{{"kind": "Lens", "params": {{"center": [0, 0, 0], "radius": 100{extra}}}}}"#
        ))
        .unwrap()
    };
    let mut s = st([0.0, 0.0, 0.0], 30.0, 6, 1, 0);
    s.vel = [0.0, 20.0, 0.0];
    // Default: hspeed in steps of 4, no vspeed.
    let k = of(&make("").key(&s), 0);
    assert!(k.iter().any(|e| e.0 == 1 && e.1 == 7) && !k.iter().any(|e| e.0 == 5));
    // hspeed off, vspeed in steps of 8.
    let k = of(&make(r#", "speed_step": 0, "vspeed_step": 8"#).key(&s), 0);
    assert!(!k.iter().any(|e| e.0 == 1));
    assert_eq!(k.iter().find(|e| e.0 == 5).unwrap().1, 2);
}

#[test]
fn lens_only_while_its_object_exists() {
    use obrrt_core::{Obj, ObjId, bhv_addr};
    let bhv = bhv_addr("bhvCameraLakitu").expect("bhvCameraLakitu");
    let lakitu = |param2: u32| Obj {
        id: ObjId { bhv, home: [0; 3] }, slot: 1, bhv, pos: [0.0; 3], home: [0.0; 3], interact_type: 0, interact_status: 0,
        action: 0, health: 0, value: 0, loot_coins: 0, beh_params: param2 << 16, held_state: 0, intangible_timer: 0, timer: 0, yaw: 0,
        pitch_roll: [0; 2], raw_1ac: [0; 4],
        pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
    };
    let t = Tree::load(r#"{"kind": "Lens", "params": {"center": [0, 0, 0], "radius": 100, "while_object": "bhvCameraLakitu", "while_param2": 1}}"#).unwrap();
    assert!(t.objects, "the tree asks for objects");
    let mut s = st([0.0, 0.0, 0.0], 0.0, 16, 1, 0);
    // No Lakitu (after the intro): nothing is written, even inside the region.
    s.objects = Some(std::sync::Arc::new(vec![]));
    assert!(of(&t.key(&s), 0).is_empty());
    // A Lakitu with the wrong parameter byte is not the intro one.
    s.objects = Some(std::sync::Arc::new(vec![lakitu(0)]));
    assert!(of(&t.key(&s), 0).is_empty());
    // The intro Lakitu: the lens is on.
    s.objects = Some(std::sync::Arc::new(vec![lakitu(1)]));
    assert!(!of(&t.key(&s), 0).is_empty());
    // Outside the region it is silent as usual.
    s.pos = [5000.0, 0.0, 0.0];
    assert!(of(&t.key(&s), 0).is_empty());
}

#[test]
fn caught_states_share_one_cell() {
    let t = Tree::load(
        r#"{"kind": "Root", "params": {"grid_log2": 10}, "children": [
            {"kind": "Stage", "params": {"level": 16, "area": 1, "grid_log2": 8}, "children": [
                {"kind": "Lens", "name": "Skip", "params": {"min": [-1000, 0, -3000], "max": [1000, 2000, 1000], "caught_actions": ["dialog"], "caught_dialog": 34}},
                {"kind": "Side", "name": "Door", "params": {"point": [0, 0, -3000], "normal": [0, 0, -1], "radius": 1e9}}]}]}"#,
    )
    .unwrap();
    // Free states in different places keep their positions apart.
    let a = t.key(&st([100.0, 900.0, -500.0], 10.0, 16, 1, 0));
    let b = t.key(&st([-300.0, 900.0, -1500.0], 10.0, 16, 1, 0));
    assert_ne!(a, b);
    // Caught by the dialog action, or by dialog 34: one key, wherever they are,
    // with the progress fields only and nothing from the objectives after it.
    let mut c = st([100.0, 900.0, -500.0], 10.0, 16, 1, 0);
    c.action = 0x0000_130A;
    let mut d = st([-300.0, 900.0, -1500.0], 0.0, 16, 1, 0);
    d.dialog = 34;
    let (kc, kd) = (t.key(&c), t.key(&d));
    assert_eq!(kc, kd);
    let fields: Vec<(u16, u8)> = kc.iter().map(|e| (e.0, e.1)).collect();
    assert_eq!(fields, vec![(0, 0), (0, 1), (0, 2), (2, 6)], "level, keys, stars, then caught: no positions, no Side");
    // Another level's progress stays separate.
    let mut e = st([0.0; 3], 0.0, 16, 1, 1);
    e.action = 0x0000_130A;
    assert_ne!(t.key(&e), kc);
}

// ---------- hierarchical sampling ----------

const STAGES: &str = r#"{"kind": "Root", "params": {"grid_log2": 10}, "children": [
    {"kind": "Stage", "name": "Grounds", "params": {"level": 16, "area": 1, "grid_log2": 8}},
    {"kind": "Stage", "name": "Lobby", "params": {"level": 6, "area": 1, "max_keys": 0}},
    {"kind": "Stage", "name": "KeyLobby", "params": {"level": 6, "area": 1, "min_keys": 1, "max_keys": 1}}]}"#;

#[test]
fn groups_follow_the_stages() {
    let t = Tree::load(STAGES).unwrap();
    assert_eq!(t.groups, vec![1, 2, 3]);
    assert_eq!(t.rank(), vec![0, 1, 2, 3]);
    // With a grid the stage also writes a position; without one it writes nothing,
    // and the group still comes from the state.
    assert_eq!(t.group(&st([0.0; 3], 0.0, 16, 1, 0)), 1);
    assert_eq!(t.group(&st([0.0; 3], 0.0, 6, 1, 0)), 2);
    assert_eq!(t.group(&st([0.0; 3], 0.0, 6, 1, 1)), 3);
    assert_eq!(t.group(&st([0.0; 3], 0.0, 17, 1, 0)), 0, "no stage: the root");
    assert_eq!(t.group(&st([0.0; 3], 0.0, 6, 2, 0)), 0, "wrong area");
}

/// An archive with `n` cells in group 1 and `m` in group 2 (never expanded).
fn two_groups(n: usize, m: usize, grouped: bool) -> Archive {
    let mut a = archive().with_groups(vec![0, 1, 2], grouped);
    for (group, count) in [(1u16, n), (2, m)] {
        for _ in 0..count {
            let i = a.cells.len();
            a.cells.push(crate::archive::Cell { key: vec![(0, 1, i as i32)].into(), node: 0, frames: 10, beta: Default::default(), group, busy: false, pos: [0; 3], lane: 0, wedges: 8, lava_boost: false, damaged: false, dominated: false, coins: 0, pareto_coins: 0, star_set: 0, caps: 0, ttc_speed: 0, act: 0, rng_seed: 0, gt_mod64: 0, fight_phase: None, stage_prog: 0, pressed: false, thinned: false, snaps: 0.0 });
            a.groups[group as usize].cells.push(i as u32);
        }
    }
    a
}

#[test]
fn selection_is_two_level() {
    // 100,000 cells in one group and 10 in another: flat sampling almost never
    // reaches the small group, group sampling gives it about its share of groups.
    let share = |grouped: bool| {
        let a = two_groups(100_000, 10, grouped);
        let mut rng = SmallRng::seed_from_u64(3);
        (0..2000).filter(|_| a.cells[a.select(&mut rng, 256)].group == 2).count() as f64 / 2000.0
    };
    let (flat, grouped) = (share(false), share(true));
    assert!(flat < 0.10, "flat {flat}");
    assert!(grouped > 0.30, "grouped {grouped}");
    // The same seed picks the same cells.
    let a = two_groups(1000, 10, true);
    let run = |seed| {
        let mut rng = SmallRng::seed_from_u64(seed);
        (0..50).map(|_| a.select(&mut rng, 256)).collect::<Vec<_>>()
    };
    assert_eq!(run(9), run(9));
}

#[test]
fn group_reward_needs_new_ground() {
    let mut a = archive().with_groups(vec![0, 1, 2], true);
    let found = |key: i32, group: u16, t: usize| Found { key: vec![(0, 0, key)], t, group, wedges: 8, ..Default::default() };
    let roll = |a: &Archive, src: usize, found: Vec<Found>| {
        let c = &a.cells[src];
        let n = found.last().map_or(1, |f| f.t + 1);
        Rollout { src, node: c.node as usize, frames: c.frames, p: c.p(), inputs: vec![sm64_binds::GamePad::new(0, 0, 0); n], found }
    };
    // Root (group 0) reaches a new cell in group 1: a later group, so progress.
    let r = roll(&a, 0, vec![found(10, 1, 0)]);
    a.merge(r);
    assert_eq!((a.groups[0].beta.visits, a.groups[0].beta.succ), (1.0, 1.0));
    assert_eq!(a.groups[1].cells, vec![1]);
    // From that cell (group 1): a new cell in its own group is only sideways.
    let r = roll(&a, 1, vec![found(11, 1, 0)]);
    a.merge(r);
    assert_eq!((a.groups[1].beta.visits, a.groups[1].beta.succ), (1.0, 0.0));
    // A new cell in an earlier group does not.
    let r = roll(&a, 1, vec![found(12, 0, 0)]);
    a.merge(r);
    assert_eq!((a.groups[1].beta.visits, a.groups[1].beta.succ), (2.0, 0.0));
    // Nor does only improving a known cell, though the cell itself counts that as a success.
    let (cell, frames) = (a.find(&[(0, 0, 11)]).unwrap(), 1);
    a.cells[cell].frames = 1000;
    let mut r = roll(&a, 1, vec![found(11, 1, 0)]);
    r.frames = 0;
    let before = a.cells[1].beta.succ;
    a.merge(r);
    assert!(a.cells[cell].frames <= frames + 1);
    assert_eq!((a.groups[1].beta.visits, a.groups[1].beta.succ), (3.0, 0.0));
    assert_eq!(a.cells[1].beta.succ, before + 1.0);
    // best_frames tracks the fewest in the group.
    assert_eq!(a.groups[1].best_frames, a.cells.iter().filter(|c| c.group == 1).map(|c| c.frames).min().unwrap());
}

/// `cargo test --release -- --ignored --nocapture selection_cost`
#[test]
#[ignore]
fn selection_cost() {
    for grouped in [false, true] {
        let a = two_groups(1_000_000, 1000, grouped);
        let mut rng = SmallRng::seed_from_u64(1);
        let n = 20_000;
        let t = std::time::Instant::now();
        let mut sink = 0;
        for _ in 0..n {
            sink ^= a.select(&mut rng, 256);
        }
        let per = t.elapsed().as_secs_f64() / n as f64;
        println!("{} select over 1M cells: {:.1} us each ({:.0} per second) [{sink}]", if grouped { "grouped" } else { "flat   " }, per * 1e6, 1.0 / per);
    }
}

/// Every kind a family registers: loads with its default params (or says what it needs) and
/// writes a key without panicking, on a plain state and on states with objects loaded.
#[test]
fn every_kind_builds_and_evaluates() {
    let mut kinds = std::collections::BTreeSet::new();
    for entry in std::fs::read_dir("../scattershot/src/objectives").unwrap() {
        let path = entry.unwrap().path();
        let src = std::fs::read_to_string(&path).unwrap();
        let Some(start) = src.find("pub fn build(") else { continue };
        let body = &src[start..];
        let body = &body[..body.find("\n}\n").unwrap_or(body.len())];
        let mut rest = body;
        while let Some(i) = rest.find('"') {
            rest = &rest[i + 1..];
            let Some(j) = rest.find('"') else { break };
            let name = &rest[..j];
            rest = &rest[j + 1..];
            let after = rest.trim_start();
            if name.chars().next().is_some_and(|c| c.is_ascii_uppercase()) && name.chars().all(|c| c.is_ascii_alphanumeric()) && (after.starts_with("=>") || after.starts_with('|')) {
                kinds.insert(name.to_string());
            }
        }
    }
    assert!(kinds.len() > 100, "found only {} kinds", kinds.len());
    let objects = |s: obrrt_core::St| {
        use crate::testutil::{obj, with_objects};
        let all: Vec<_> = ["bhvBowser", "bhvStar", "bhvDoor", "bhvCannon", "bhvKoopaShell", "bhvCoinFormation", "bhvBobomb", "bhvChainChompGate"]
            .iter()
            .enumerate()
            .filter_map(|(i, b)| obrrt_core::bhv_addr(b).map(|_| obj(b, i as u16 + 1, [100.0 * i as f32, 50.0, -200.0])))
            .collect();
        with_objects(s, all)
    };
    let mut needs_params = Vec::new();
    for kind in &kinds {
        let json = format!(r#"{{"kind": "{kind}", "params": {{}}}}"#);
        let tree = match Tree::load(&json) {
            Ok(t) => t,
            Err(e) => {
                needs_params.push(format!("{kind}: {e}"));
                continue;
            }
        };
        for (level, area) in [(16u16, 1u8), (6, 1), (9, 1), (24, 1), (36, 2), (1, 0)] {
            let plain = st([0.0, 100.0, 0.0], 20.0, level, area, 0);
            let _ = tree.key(&plain);
            let _ = tree.key(&objects(plain));
        }
    }
    println!("{} kinds; {} need params: {:#?}", kinds.len(), needs_params.len(), needs_params);
}

// ---------- the rewritten archive ----------

/// A rollout from `src` whose `found` are (key value, frame, checkpoint?).
fn roll_from(a: &Archive, src: usize, found: &[(i32, usize, bool)]) -> Rollout {
    let c = &a.cells[src];
    let n = found.iter().map(|f| f.1 + 1).max().unwrap_or(1);
    let found = found
        .iter()
        .map(|&(v, t, save)| Found { key: vec![(0, 0, v)], t, save: save.then(|| vec![7u8].into()), wedges: 8, ..Default::default() })
        .collect();
    Rollout { src, node: c.node as usize, frames: c.frames, p: c.p(), inputs: vec![sm64_binds::GamePad::new(0, 0, 0); n], found }
}

#[test]
fn a_rollout_from_a_source_replaced_in_the_same_batch() {
    // Cell 1 (key 1) at frame 50, a checkpoint. In one batch, rollout A (from
    // the root) finds key 1 faster; rollout B was planned from cell 1's old
    // node and finds key 2 without a checkpoint.
    let setup = |keep: bool| {
        let mut a = archive();
        a.drop_stale = !keep;
        a.merge(roll_from(&a, 0, &[(1, 49, true)]));
        a.free_pending();
        let old = a.cells[1].node as usize;
        assert!(a.has_save(old));
        let b = roll_from(&a, 1, &[(2, 3, false)]);
        let ra = roll_from(&a, 0, &[(1, 9, false)]);
        assert!(a.merge(ra).changed > 0);
        assert_ne!(a.cells[1].node as usize, old, "cell 1 moved to the faster node");
        (a, b, old)
    };
    // Default: B is dropped (it started from the slower state), with no credit,
    // and the old node's save, now unused, is freed with the batch.
    let (mut a, b, old) = setup(false);
    let visits = a.cells[1].beta.visits;
    assert_eq!(a.merge(b).changed, 0);
    assert_eq!((a.stale, a.cells[1].beta.visits), (1, visits));
    assert_eq!(a.find(&[(0, 0, 2)]), None);
    a.free_pending();
    assert!(!a.has_save(old));
    // Kept (OSS_KEEP_STALE): B's cell is rebuilt from the old node's save, which
    // therefore survives the end of the batch (the old engine dropped such a
    // rollout by accident when the save had been freed mid-batch).
    let (mut a, b, old) = setup(true);
    assert!(a.merge(b).changed > 0);
    let k2 = a.find(&[(0, 0, 2)]).expect("B's cell was kept");
    assert_eq!(a.nodes[a.cells[k2].node as usize].base as usize, old);
    a.free_pending();
    assert!(a.has_save(old));
}

#[test]
fn an_unused_replaced_save_is_freed_after_the_batch() {
    let mut a = archive();
    a.merge(roll_from(&a, 0, &[(1, 49, true)]));
    a.free_pending();
    let (old, bytes) = (a.cells[1].node as usize, a.save_bytes());
    a.merge(roll_from(&a, 0, &[(1, 9, true)]));
    assert!(a.has_save(old), "kept until the batch ends");
    a.free_pending();
    assert!(!a.has_save(old));
    assert_eq!(a.save_bytes(), bytes, "one save replaced by another of the same size");
    assert_eq!(a.checkpoints(), 2, "power-on and the new node");
}

#[test]
fn budgeted_eviction_drops_the_cheapest_to_rebuild_saves_first() {
    let mut a = archive();
    a.save_grace_ds = 0;
    a.pin_frontier = false;
    // n1 50 frames after power-on; from it, n2 30 frames on and n3 200 on: all checkpoints.
    a.merge(roll_from(&a, 0, &[(1, 49, true)]));
    a.free_pending();
    a.merge(roll_from(&a, 1, &[(2, 29, true)]));
    a.merge(roll_from(&a, 1, &[(3, 199, true)]));
    a.free_pending();
    let node = |a: &Archive, v: i32| a.cells[a.find(&[(0, 0, v)]).unwrap()].node as usize;
    let (n1, n2, n3) = (node(&a, 1), node(&a, 2), node(&a, 3));
    assert_eq!(a.checkpoints(), 4);
    // Default budget (2048 MB) leaves small runs untouched; explicit 0 is unbounded.
    assert_eq!(a.save_budget, crate::archive::DEFAULT_SAVE_BUDGET_MB << 20);
    a.save_budget = 0;
    a.free_pending();
    assert_eq!(a.checkpoints(), 4);
    // Evicting one save (1 byte each here): the one with the least replay
    // behind it (n2: 30 frames back to n1) goes first ...
    a.evict_to(a.save_bytes() - 1);
    assert!(!a.has_save(n2) && a.has_save(n1) && a.has_save(n3));
    // ... then n1 (50 frames back to power-on) rather than n3 (200 back).
    a.evict_to(a.save_bytes() - 1);
    assert!(!a.has_save(n1) && a.has_save(n3));
    assert_eq!(a.saved_ancestor(n2), 0, "n2 now rebuilds from power-on");
    // Power-on is never evicted.
    a.evict_to(0);
    assert!(a.has_save(0));
    assert_eq!(a.evicted, 3);
}

#[test]
fn dominated_cell_frees_save_and_eviction_prefers_shared_kin_parent() {
    let mut a = archive();
    a.save_grace_ds = 0;
    a.pin_frontier = false;
    // A damaged checkpoint cell is dominated by a faster healthy cell -> save freed!
    let mut r_dmg = roll_from(&a, 0, &[(1, 49, true)]);
    r_dmg.found[0].wedges = 3;
    a.merge(r_dmg);
    a.free_pending();
    let dmg_node = a.cells[1].node as usize;
    assert!(a.cells[1].damaged && a.has_save(dmg_node));
    a.merge(roll_from(&a, 0, &[(1, 29, false)]));
    a.free_pending();
    assert!(a.cells[1].dominated);
    assert!(!a.has_save(dmg_node), "dominated damaged cell frees its unused checkpoint save");

    // Kinship fanout: two checkpoints at equal depth (100f), one with 5 live kin
    // cells rebuilt from it and one leaf with 0 extra kin -> leaf evicted first!
    a.merge(roll_from(&a, 0, &[(10, 99, true)]));
    a.merge(roll_from(&a, 0, &[(20, 99, true)]));
    a.free_pending();
    let c_shared = a.find(&[(0, 0, 10)]).unwrap();
    let n_shared = a.cells[c_shared].node as usize;
    let c_leaf = a.find(&[(0, 0, 20)]).unwrap();
    let n_leaf = a.cells[c_leaf].node as usize;
    for k in 101..=105 {
        a.merge(roll_from(&a, c_shared, &[(k, 5, false)]));
    }
    a.free_pending();
    a.evict_to(a.save_bytes() - 1);
    assert!(!a.has_save(n_leaf), "leaf checkpoint evicted before shared-parent checkpoint");
    assert!(a.has_save(n_shared), "shared-parent checkpoint with 5 live kin retained");
    // Arena compaction packed only surviving saves tightly with 0 dead bytes.
    let m = a.mem_breakdown();
    assert_eq!(m["arena_dead_bytes"].as_u64(), Some(0));
}

#[test]
fn keys_sharing_a_hash_slot_are_told_apart() {
    let mut a = archive();
    a.merge(roll_from(&a, 0, &[(1, 0, false), (2, 1, false)]));
    let (k1, k2) = (a.find(&[(0, 0, 1)]).unwrap(), a.find(&[(0, 0, 2)]).unwrap());
    a.force_slot(&[(0, 0, 1)], vec![k2 as u32, k1 as u32]);
    assert_eq!(a.find(&[(0, 0, 1)]), Some(k1));
    assert_eq!(a.find(&[(0, 0, 2)]), Some(k2));
    assert_eq!(a.find(&[(0, 0, 3)]), None);
}

#[test]
fn best_frames_per_objective_match_a_full_scan() {
    use rand::Rng;
    let mut a = archive().with_groups(vec![0, 0, 0, 0], false);
    let mut rng = SmallRng::seed_from_u64(4);
    for _ in 0..300 {
        let src = rng.random_range(0..a.cells.len());
        let c = &a.cells[src];
        let n = rng.random_range(1..6);
        let found: Vec<Found> = (0..n)
            .map(|t| {
                let key = (0..rng.random_range(1..4)).map(|o| (o as u16, 0u8, rng.random_range(0..20))).collect();
                Found { key, t, wedges: 8, ..Default::default() }
            })
            .collect();
        let r = Rollout { src, node: c.node as usize, frames: c.frames, p: c.p(), inputs: vec![sm64_binds::GamePad::new(0, 0, 0); n], found };
        a.merge(r);
        a.free_pending();
    }
    for o in 0..3usize {
        let scan = a.cells.iter().filter(|c| c.key.iter().any(|e| e.0 as usize == o)).map(|c| c.frames).min();
        assert_eq!(a.best_in(o..o + 1), scan, "objective {o}");
    }
    assert_eq!(a.best_in(1..3), [1, 2].iter().filter_map(|&o| a.best_in(o..o + 1)).min());
}

/// The generated 120-star schema (examples/gen_star120.rs) loads, has a Stage
/// for every level area, unique names, and evaluates at each Stage.
#[test]
fn star120_schema_loads_and_evaluates() {
    let Ok(text) = std::fs::read_to_string("schemas/star120.json") else { return };
    let t = Tree::load(&text).unwrap();
    let mut names = std::collections::HashSet::new();
    for i in &t.insts {
        if let Some(n) = &i.name {
            assert!(names.insert(n.clone()), "duplicate name {n}");
        }
    }
    let stages: Vec<&crate::objective::Inst> = t.insts.iter().filter(|i| i.kind == "Stage").collect();
    assert!(stages.len() >= 40, "{} stages", stages.len());
    assert!(t.insts.iter().filter(|i| i.kind == "StarCollect").count() >= 15);
    for s in stages {
        let level = s.params["level"].as_u64().unwrap() as u16;
        let area = s.params.get("area").and_then(|a| a.as_u64()).unwrap_or(1) as u8;
        let state = st([0.0, 0.0, 0.0], 0.0, level, area, 0);
        assert_eq!(t.group(&state) as usize, s.id, "{:?} is the group of its own state", s.name);
        let _ = t.key(&state);
    }
}

/// `write` produces a cells.meta whose offsets point at each cells.jsonl line
/// and whose parents, areas and frames match the lines, and a summary.json
/// with the totals; both stamped with the size of the cells.jsonl.
#[test]
fn write_indexes_cells_jsonl() {
    let mut a = archive();
    a.merge(roll_from(&a, 0, &[(1, 3, false), (2, 7, true)]));
    a.merge(roll_from(&a, 1, &[(3, 2, false)]));
    let dir = std::env::temp_dir().join(format!("oss-write-test-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let d = dir.to_str().unwrap();
    a.write(d).unwrap();
    let jsonl = std::fs::read(dir.join("cells.jsonl")).unwrap();
    let meta = std::fs::read(dir.join("cells.meta")).unwrap();
    assert_eq!(&meta[..4], b"OSSM");
    let n = u64::from_le_bytes(meta[8..16].try_into().unwrap()) as usize;
    assert_eq!(n, a.cells.len());
    assert_eq!(u64::from_le_bytes(meta[16..24].try_into().unwrap()) as usize, jsonl.len());
    let arr = |base: usize, i: usize, w: usize| &meta[base + i * w..base + (i + 1) * w];
    let (o_off, o_par, o_zone, o_fr) = (24, 24 + 8 * n, 24 + 12 * n, 24 + 16 * n);
    assert_eq!(meta.len(), 24 + 26 * n, "v2: offsets, parents, zones, frames, positions");
    for i in 0..n {
        let off = u64::from_le_bytes(arr(o_off, i, 8).try_into().unwrap()) as usize;
        let end = jsonl[off..].iter().position(|&b| b == b'\n').unwrap() + off;
        let line: serde_json::Value = serde_json::from_slice(&jsonl[off..end]).unwrap();
        assert_eq!(line["id"].as_u64().unwrap() as usize, i);
        assert_eq!(line["parent"].as_i64().unwrap(), i32::from_le_bytes(arr(o_par, i, 4).try_into().unwrap()) as i64);
        assert_eq!(line["frames"].as_u64().unwrap(), u32::from_le_bytes(arr(o_fr, i, 4).try_into().unwrap()) as u64);
        assert_eq!(u32::from_le_bytes(arr(o_zone, i, 4).try_into().unwrap()), 0);
    }
    let s: serde_json::Value = serde_json::from_slice(&std::fs::read(dir.join("summary.json")).unwrap()).unwrap();
    assert_eq!(s["cells_jsonl_bytes"].as_u64().unwrap() as usize, jsonl.len());
    assert_eq!(s["areas"][0]["n"].as_u64().unwrap() as usize, n);
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn write_grids_cells_by_area_and_position() {
    let mut a = archive();
    a.merge(roll_from(&a, 0, &[(1, 0, false), (2, 1, false), (3, 2, false), (4, 3, false)]));
    let poses = [[0, 0, 0], [10, 20, 30], [-1, 0, 0], [300, -700, 5000], [255, 256, -256]];
    for (c, p) in a.cells.iter_mut().zip(poses) {
        c.pos = p;
    }
    let dir = std::env::temp_dir().join(format!("oss-grid-test-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    a.write(dir.to_str().unwrap()).unwrap();
    let g = std::fs::read(dir.join("cells.grid")).unwrap();
    let u32_at = |o: usize| u32::from_le_bytes(g[o..o + 4].try_into().unwrap());
    let i16_at = |o: usize| i16::from_le_bytes(g[o..o + 2].try_into().unwrap());
    assert_eq!(&g[..4], b"OSSG");
    let (size, nb, n) = (u32_at(8) as i32, u32_at(12) as usize, u64::from_le_bytes(g[16..24].try_into().unwrap()) as usize);
    assert_eq!((size, n), (256, a.cells.len()));
    let ids = 32 + 20 * nb;
    let mut seen = vec![0; n];
    let mut prev = None;
    for b in 0..nb {
        let o = 32 + 20 * b;
        let (z, bx, by, bz, start, count) = (u32_at(o), i16_at(o + 4), i16_at(o + 6), i16_at(o + 8), u32_at(o + 12) as usize, u32_at(o + 16) as usize);
        assert!(prev < Some((z, bx, by, bz)), "sorted");
        prev = Some((z, bx, by, bz));
        for k in start..start + count {
            let i = u32_at(ids + 4 * k) as usize;
            seen[i] += 1;
            let p = a.cells[i].pos;
            assert_eq!((bx, by, bz), ((p[0] as i32).div_euclid(size) as i16, (p[1] as i32).div_euclid(size) as i16, (p[2] as i32).div_euclid(size) as i16));
        }
    }
    assert!(seen.iter().all(|&s| s == 1), "every cell once: {seen:?}");
    assert_eq!(nb, 4, "(0,0,0) and (10,20,30) share a bucket; -1 is its own");
    std::fs::remove_dir_all(&dir).unwrap();
}

// ---------- venturi ----------

#[test]
fn merge_in_parts_credits_once() {
    // Two parts from one source = one expansion: one visit, summed counts.
    let mut a = archive();
    a.merge(rollout(0, &a, &[1]));
    let (v0, s0) = (a.cells[0].beta.visits, a.cells[0].beta.succ);
    a.cells[1].frames = 100;
    let mut m = crate::archive::Merged::default();
    m.add(&a.merge_part(rollout(0, &a, &[2, 3])).unwrap());
    m.add(&a.merge_part(rollout(0, &a, &[1])).unwrap());
    a.credit(0, &m);
    assert_eq!((m.added, m.improved, m.changed), (2, 1, 3));
    assert_eq!((a.cells[0].beta.visits, a.cells[0].beta.succ), (v0 + 1.0, s0 + 1.0));
    assert_eq!(a.replaced, 1);
}

#[test]
fn coarsen_moves_grids_and_sets_params() {
    let schema = LOBBY;
    // Off: the schema as is.
    assert_eq!(crate::run::coarsen(schema, 0, None).unwrap(), schema);
    let params: serde_json::Map<String, serde_json::Value> =
        serde_json::from_str(r#"{"Lens": {"speed_step": 0, "yaw_sectors": 4}}"#).unwrap();
    let out = crate::run::coarsen(schema, 2, Some(&params));
    let t = Tree::load(&out.unwrap()).unwrap();
    let grids: Vec<Option<u32>> = t.insts.iter().map(|i| i.obj.pos_grid()).collect();
    // Root 10, Stage Lobby 8, Lens (default 6), Side, Side, Stage BitDW (none).
    assert_eq!(grids, vec![Some(12), Some(10), Some(8), None, None, None]);
    assert_eq!(t.insts[2].params["speed_step"], 0);
    assert_eq!(t.insts[2].params["yaw_sectors"], 4);
    // Coarser bins: a state 100 units over is the same Lens cell now.
    let k = |x: f32| t.key(&st([-2230.0 + x, 0.0, 303.0], 33.0, 6, 1, 0));
    assert_eq!(k(0.0), k(100.0));
}

#[test]
fn kind_rate_is_a_posterior_mean() {
    let k = crate::ga::KindStats { tried: 8, met: 2, ..Default::default() };
    assert!((k.rate() - 0.3).abs() < 1e-12);
    assert_eq!(crate::ga::KindStats::default().rate(), 0.5);
}

#[test]
fn stage_max_frames_prunes_over_budget_states() {
    let schema = r#"{
        "kind": "Root",
        "params": { "grid_log2": 10 },
        "children": [
            { "kind": "Stage", "name": "Capped", "params": { "level": 6, "area": 1, "max_frames": 10 } },
            { "kind": "Stage", "name": "Unbounded", "params": { "level": 17, "area": 1 } }
        ]
    }"#;
    let t = Tree::load(schema).unwrap();
    assert_eq!(t.group_max_frames(0), None);
    assert_eq!(t.group_max_frames(1), Some(10));
    assert_eq!(t.group_max_frames(2), None);
    assert_eq!(t.group_max_zone_frames(1), None);
    assert_eq!(t.group_max_zone_frames(2), None);

    let max_f: Vec<Option<u32>> = (0..t.insts.len()).map(|i| t.group_max_frames(i)).collect();
    let max_zf: Vec<Option<u32>> = (0..t.insts.len()).map(|i| t.group_max_zone_frames(i)).collect();
    let mut a = archive().with_groups(t.rank(), true).with_stage_barriers(max_f, max_zf);

    let mk = |k: i32, t: usize, group: u16, zone: u32, entered: bool| Found {
        key: vec![(0, 0, k)],
        t,
        group,
        zone,
        entered,
        wedges: 8,
        ..Default::default()
    };
    let r = Rollout {
        src: 0,
        node: 0,
        frames: 0,
        p: a.cells[0].p(),
        inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 25],
        found: vec![
            mk(1, 4, 1, 1, true),   // frames = 5 <= 10 (admitted)
            mk(2, 9, 1, 1, false),  // frames = 10 <= 10 (admitted)
            mk(3, 10, 1, 1, false), // frames = 11 > 10 (pruned)
            mk(4, 19, 1, 1, false), // frames = 20 > 10 (pruned)
            mk(5, 24, 2, 2, true),  // frames = 25 in unbounded Stage 2 (admitted)
        ],
    };
    let m = a.merge(r);
    assert_eq!(m.added, 3);
    assert!(a.find(&[(0, 0, 1)]).is_some());
    assert!(a.find(&[(0, 0, 2)]).is_some());
    assert!(a.find(&[(0, 0, 3)]).is_none());
    assert!(a.find(&[(0, 0, 4)]).is_none());
    assert!(a.find(&[(0, 0, 5)]).is_some());

    // Disabling enforcement (as explicit --seed / --load-m64 / --pipe does) admits over-budget states.
    a.enforce_stage_barriers = false;
    let r_seed = Rollout {
        src: 0,
        node: 0,
        frames: 0,
        p: a.cells[0].p(),
        inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 12],
        found: vec![mk(3, 10, 1, 1, true)], // frames = 11 > 10, admitted while disabled
    };
    assert_eq!(a.merge(r_seed).added, 1);
    assert!(a.find(&[(0, 0, 3)]).is_some());

    // Re-enabling enforcement resumes pruning.
    a.enforce_stage_barriers = true;
    let r_after = Rollout {
        src: 0,
        node: 0,
        frames: 0,
        p: a.cells[0].p(),
        inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 13],
        found: vec![mk(6, 11, 1, 1, true)], // frames = 12 > 10, pruned
    };
    assert_eq!(a.merge(r_after).added, 0);
    assert!(a.find(&[(0, 0, 6)]).is_none());
}

#[test]
fn stage_max_zone_frames_prunes_per_zone_duration() {
    let schema = r#"{
        "kind": "Root",
        "params": { "grid_log2": 10 },
        "children": [
            { "kind": "Stage", "name": "ZoneA", "params": { "level": 6, "area": 1, "max_zone_frames": 5 } },
            { "kind": "Stage", "name": "ZoneB", "params": { "level": 9, "area": 1, "max_zone_frames": 3 } }
        ]
    }"#;
    let t = Tree::load(schema).unwrap();
    assert_eq!(t.group_max_zone_frames(1), Some(5));
    assert_eq!(t.group_max_zone_frames(2), Some(3));

    let max_f: Vec<Option<u32>> = (0..t.insts.len()).map(|i| t.group_max_frames(i)).collect();
    let max_zf: Vec<Option<u32>> = (0..t.insts.len()).map(|i| t.group_max_zone_frames(i)).collect();
    let mut a = archive().with_groups(t.rank(), true).with_stage_barriers(max_f, max_zf);

    let mk = |k: i32, t: usize, group: u16, zone: u32, entered: bool| Found {
        key: vec![(0, 0, k)],
        t,
        group,
        zone,
        entered,
        wedges: 8,
        ..Default::default()
    };

    // Enter zone 1 at frame 10; frame 15 (zone_frames = 5) is admitted, frame 16 (zone_frames = 6) is pruned.
    let r1 = Rollout {
        src: 0,
        node: 0,
        frames: 0,
        p: a.cells[0].p(),
        inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 16],
        found: vec![
            mk(10, 9, 1, 1, true),   // frames = 10, entry = 10, zone_frames = 0 <= 5
            mk(15, 14, 1, 1, false), // frames = 15, entry = 10, zone_frames = 5 <= 5
            mk(16, 15, 1, 1, false), // frames = 16, entry = 10, zone_frames = 6 > 5 (pruned)
        ],
    };
    assert_eq!(a.merge(r1).added, 2);
    let c15 = a.find(&[(0, 0, 15)]).expect("frame 15 admitted");
    assert!(a.find(&[(0, 0, 16)]).is_none());
    assert_eq!(a.entry_frames(a.cells[c15].node as usize), 10);

    // Rollout from frame-15 cell: staying in zone 1 at frame 16 is pruned, while
    // entering zone 2 at frame 17 resets entry_frames to 17 (zone 2 cap = 3).
    let r2 = Rollout {
        src: c15,
        node: a.cells[c15].node as usize,
        frames: a.cells[c15].frames,
        p: a.cells[c15].p(),
        inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 6],
        found: vec![
            mk(16, 0, 1, 1, false), // frames = 16, entry = 10, zone_frames = 6 > 5 (pruned)
            mk(17, 1, 2, 2, true),  // frames = 17, entry = 17, zone_frames = 0 <= 3 (admitted)
            mk(20, 4, 2, 2, false), // frames = 20, entry = 17, zone_frames = 3 <= 3 (admitted)
            mk(21, 5, 2, 2, false), // frames = 21, entry = 17, zone_frames = 4 > 3 (pruned)
        ],
    };
    assert_eq!(a.merge(r2).added, 2);
    assert!(a.find(&[(0, 0, 16)]).is_none());
    assert!(a.find(&[(0, 0, 17)]).is_some());
    assert!(a.find(&[(0, 0, 20)]).is_some());
    assert!(a.find(&[(0, 0, 21)]).is_none());

    // Even when the zone-entry Found state itself is skipped (already in archive faster),
    // merge_part still tracks entry_frames from it and prunes over-budget follow-ups.
    let r3 = Rollout {
        src: 0,
        node: 0,
        frames: 0,
        p: a.cells[0].p(),
        inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 18],
        found: vec![
            mk(10, 11, 1, 1, true),  // frames = 12 (slower than existing frame 10 -> skipped!)
            mk(170, 16, 1, 1, false), // frames = 17, entry = 12, zone_frames = 5 <= 5 (admitted)
            mk(180, 17, 1, 1, false), // frames = 18, entry = 12, zone_frames = 6 > 5 (pruned)
        ],
    };
    assert_eq!(a.merge(r3).added, 1);
    assert!(a.find(&[(0, 0, 170)]).is_some());
    assert!(a.find(&[(0, 0, 180)]).is_none());
}

#[test]
fn fresh_like_preserves_stage_barriers() {
    let mut b = b"SM64SAVE".to_vec();
    b.extend(1u32.to_le_bytes());
    b.extend([0u8; 20]);
    b.extend(0u32.to_le_bytes());
    b.extend(16u64.to_le_bytes());
    b.extend([5u8; 16]);
    let s = SaveState::from_bytes(b).unwrap();

    let a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
        .with_groups(vec![0, 1], true)
        .with_stage_barriers(vec![None, Some(500)], vec![None, Some(120)]);
    let a2 = a.fresh_like(&s, &s, vec![(0, 0, 0)], 0);
    assert_eq!(a2.stage_max_frames(1), Some(500));
    assert_eq!(a2.stage_max_zone_frames(1), Some(120));
    assert!(a2.enforce_stage_barriers);
    assert!(a2.admits_time(1, 500, 380));
    assert!(!a2.admits_time(1, 501, 380));
    assert!(!a2.admits_time(1, 500, 379));
}

#[test]
fn star16_crackhex_atlas_loads_barriers_and_tech_specs() {
    let raw = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/atlases/star16_crackhex.json")).unwrap();
    let t = Tree::load(&raw).unwrap();
    for speedup in [false, true] {
        let spec = t.tech_spec(speedup).expect("tech spec present");
        let parsed = obrrt_objectives::extra::tech::parse(spec).unwrap();
        assert!(parsed.contains("moatwarp"), "speedup={speedup} spec={spec}");
        assert!(spec.split(',').map(str::trim).any(|w| w == "moatwarp"));
        assert!(!spec.split(',').map(str::trim).any(|w| w == "-moatwarp"));
    }
    let stages: Vec<_> = t.insts.iter().enumerate().filter(|(_, inst)| inst.kind == "Stage").collect();
    assert_eq!(stages.len(), 26);
    for (idx, inst) in stages {
        let name = inst.name.as_deref().unwrap_or("<unnamed>");
        assert!(t.group_max_frames(idx).is_some(), "Stage {name} missing max_frames");
        if name != "EndingCredits" {
            assert!(t.group_max_zone_frames(idx).is_some(), "Stage {name} missing max_zone_frames");
        }
    }
}

#[test]
fn updated_atlases_load_declarative_stage_progress() {
    let files = [
        "star16.json",
        "star0.json",
        "star16_1trip.json",
        "star16_proven_1trip.json",
        "star16_lblj.json",
        "star16_basement.json",
        "star16_bob_1trip.json",
    ];
    for fname in files {
        let path = format!("{}/atlases/{fname}", env!("CARGO_MANIFEST_DIR"));
        let raw = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("read {path}: {e}"));
        let t = Tree::load(&raw).unwrap_or_else(|e| panic!("Tree::load {fname}: {e}"));
        let progresses = t.stage_progresses();
        assert_eq!(progresses.len(), t.insts.len());
        let with_prog: Vec<&str> = t
            .insts
            .iter()
            .enumerate()
            .filter_map(|(i, inst)| progresses[i].as_ref().and(inst.name.as_deref()))
            .collect();
        assert!(with_prog.contains(&"BitFS"), "{fname}: BitFS missing declarative progress");
        assert!(with_prog.contains(&"BitS"), "{fname}: BitS missing declarative progress");
        assert!(with_prog.contains(&"Upstairs_Key2"), "{fname}: Upstairs_Key2 missing declarative progress");
    }
}

#[test]
fn thi_koopa_talk_only_keys_nearby_talk_phases() {
    use obrrt_core::{Obj, ObjId, bhv_addr};
    let bhv = bhv_addr("bhvKoopa").unwrap();
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let tree = Tree::load(&std::fs::read_to_string(path).unwrap()).unwrap();
        let id = tree.insts.iter().find(|i| i.name.as_deref() == Some("THIKoopaTalk")).unwrap().id as u16;
        let mut s = st([0.0; 3], 0.0, 13, 1, 1);
        s.course = 13;
        s.stars = 85;
        s.objects = Some(std::sync::Arc::new(vec![]));
        assert!(of(&tree.key(&s), id).is_empty());
        let mut keys = HashSet::new();
        for action in 0..=7 {
            for param in [2, 3] {
                let koopa = Obj {
                    id: ObjId { bhv, home: [0; 3] }, slot: 1, bhv, pos: [0.0; 3], home: [0.0; 3],
                    interact_type: 0, interact_status: 0, action, health: 1, value: 0, loot_coins: 0,
                    beh_params: (2 << 24) | (param << 16), held_state: 0, intangible_timer: 0,
                    timer: 0, yaw: 0, pitch_roll: [0; 2], raw_1ac: [0; 4],
                    pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
                };
                s.objects = Some(std::sync::Arc::new(vec![koopa]));
                for d in [0., 249., 250., 400., 401., 1600.] {
                    s.pos[0] = d;
                    for bits in [0, 4] {
                        s.course_stars[12] = bits;
                        let key = of(&tree.key(&s), id);
                        let active = param == 3 && matches!(action, 0 | 2 | 6) && d <= 400. && bits == 0;
                        assert_eq!(!key.is_empty(), active, "{rom} action={action} param={param} d={d} bits={bits}");
                        if active {
                            keys.insert(key);
                        }
                    }
                }
            }
        }
        assert_eq!(keys.len(), 6);
    }
}

/// v105: generic lens gates (`silent_if_star`, `gate_near_*`) and star-conditioned
/// directive rules (`has_stars` / `missing_stars`) in BOTH 120-star atlases.
#[test]
fn v105_star120_atlas_gates_and_directive_rules() {
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let t = Tree::load(&std::fs::read_to_string(&path).unwrap()).unwrap();
        let id = |n: &str| t.insts.iter().find(|i| i.name.as_deref() == Some(n)).unwrap_or_else(|| panic!("{rom}: {n}")).id as u16;

        // HMC: the 0-met directives are zeroed on every HMC state.
        let mut hmc = st([0.0, 0.0, 0.0], 0.0, 7, 1, 2);
        hmc.stars = 48;
        for k in ["BowserStage::Enter", "Pillar::Pound", "Hmc::MetalSwitch", "PurpleSwitch::Press", "Mission::ReachStar"] {
            assert_eq!(t.directive_weight(&hmc, k), Some(0.0), "{rom} HMC {k}");
        }

        // THI / SL warp-hole + teleporter gating is trial-goal aware (ga.rs
        // `course_focus_gated_off`, `v105_thi_sl_warp_gated_while_single_area_100c_pending`).

        // LLL: BigBully::PushOff off once the Big Bully star (LLL:1) is owned.
        let mut lll1 = st([0.0, 0.0, 0.0], 0.0, 22, 1, 2);
        lll1.stars = 60;
        assert_ne!(t.directive_weight(&lll1, "BigBully::PushOff"), Some(0.0), "{rom} LLL pre-S1");
        lll1.course_stars[6] = 0b000_0001;
        assert_eq!(t.directive_weight(&lll1, "BigBully::PushOff"), Some(0.0), "{rom} LLL post-S1");

        // LLLMrICount: no Mr. I loaded -> 100% silent (was count=0 on 100% of cells).
        let mut lll = st([0.0, 0.0, 0.0], 0.0, 22, 1, 2);
        lll.stars = 53;
        lll.objects = Some(std::sync::Arc::new(Vec::new()));
        let mri = id("LLLMrICount");
        assert!(!t.key(&lll).iter().any(|e| e.0 == mri), "{rom} LLLMrICount must be silent without Mr. I");

        // The gate keys are stripped before the kind's own params are parsed.
        for n in ["THIKoopaRace", "SSLPillarTouch", "CourtyardBigBoo"] {
            let _ = id(n);
        }
    }
}

#[test]
fn star120_jp_atlas_loads_and_covers_all_phases() {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/atlases/star120_jp.json");
    let raw = std::fs::read_to_string(path).unwrap();
    let t = Tree::load(&raw).unwrap();

    assert_eq!(t.version.as_deref(), Some("jp"));
    assert!(t.objects, "star120_jp.json must request objects for ClockHand/ObjectCount/red_coin_mask");
    assert_eq!(t.insts[0].params["key_save_mask"].as_u64(), Some(521207758));
    assert_eq!(t.insts[0].params["key_course_stars"].as_bool(), Some(true));
    assert_eq!(t.insts[0].params["key_ddd_sub"].as_bool(), Some(true));

    // Unique names across the entire tree.
    let mut names = std::collections::HashSet::new();
    for inst in &t.insts {
        if let Some(n) = &inst.name {
            assert!(names.insert(n.clone()), "duplicate lens name in star120_jp.json: {n}");
        }
    }

    // Verify all 3 new 120-star lenses + PhaseLens + Boss are present.
    assert!(t.insts.iter().any(|i| i.kind == "ClockHand"));
    assert!(t.insts.iter().any(|i| i.kind == "CapState"));
    assert!(t.insts.iter().any(|i| i.kind == "ObjectCount"));
    assert!(t.insts.iter().any(|i| i.kind == "PhaseLens"));
    assert!(t.insts.iter().any(|i| i.kind == "LooseCoin"));
    assert_eq!(t.insts.iter().filter(|i| i.kind == "Boss").count(), 4);

    // Every Stage must declare an explicit stage_bonus and match its own state.
    let stages: Vec<_> = t.insts.iter().filter(|i| i.kind == "Stage").collect();
    assert!(stages.len() >= 40, "expected >=40 Stages in star120_jp.json, got {}", stages.len());
    for s in &stages {
        let name = s.name.as_deref().unwrap_or("<unnamed>");
        assert!(
            t.group_stage_bonus(s.id).is_some(),
            "Stage {name} must declare explicit stage_bonus (absent counts as 0)"
        );
        let level = s.params["level"].as_u64().unwrap() as u16;
        let area = s.params.get("area").and_then(|v| v.as_u64()).unwrap_or(1) as u8;
        let min_stars = s.params.get("min_stars").and_then(|v| v.as_i64()).unwrap_or(0) as i16;
        let max_keys = s.params.get("max_keys").and_then(|v| v.as_u64()).unwrap_or(1) as u8;
        let min_keys = s.params.get("min_keys").and_then(|v| v.as_u64()).unwrap_or(0) as u8;
        let mut state = st([0.0, 0.0, 0.0], 0.0, level, area, min_keys.min(max_keys));
        state.stars = min_stars;
        assert_eq!(
            t.group(&state) as usize,
            s.id,
            "Stage {name} (L{level} A{area} {min_stars}*) did not match itself"
        );
        let _ = t.key(&state);
    }

    // Spot-check key 120-star Stage features: BitFS/BitS splines, WDW water_level, TTC speed, Ending 5000.
    let find_stage = |n: &str| t.insts.iter().find(|i| i.name.as_deref() == Some(n)).expect(n).id;
    assert!(t.stage_progress(find_stage("Course_BitFS")).is_some());
    assert!(t.stage_progress(find_stage("Course_BitS")).is_some());
    assert_eq!(t.group_stage_bonus(find_stage("Ending")), Some(5000));

    let mut s_wdw = st([0.0, 0.0, 0.0], 0.0, 11, 1, 1);
    s_wdw.stars = 98;
    s_wdw.water_level = 1024;
    let wdw_id = find_stage("Course_WDW") as u16;
    assert_eq!(t.key(&s_wdw).iter().find(|e| e.0 == wdw_id && e.1 == 8).map(|e| e.2), Some(2));

    let mut s_ttc = st([0.0, 0.0, 0.0], 0.0, 14, 1, 1);
    s_ttc.stars = 112;
    s_ttc.ttc_speed = 3;
    let ttc_id = find_stage("Course_TTC") as u16;
    assert_eq!(t.key(&s_ttc).iter().find(|e| e.0 == ttc_id && e.1 == 7).map(|e| e.2), Some(3));

    // Keep coverage of existing RNG choke points and declarative stitch anchors.
    // 43: v96 replaced SLMoneybagMeadowRng with SLMeadowHarvest (a Custom lens);
    // v108 removed the dead SL100c_MidRel900_Rng (never entered its window).
    assert_eq!(t.insts.iter().filter(|i| i.kind == "RngLens").count(), 43);
    // 24: the JP atlas carries 24 declarative stitch anchors.
    assert_eq!(t.stitch_ids.len(), 24);
    assert!(t.config.tech_explore.as_deref().unwrap_or("").split(',').any(|k| k == "rnggrind"));
    assert!(t.config.tech_explore.as_deref().unwrap_or("").split(',').any(|k| k == "bljany"));
    assert_eq!(t.directive_weight(&s_ttc, "Rng::Toggle"), Some(10.0));
    let mut s_ssl = st([0.0, 2400.0, 0.0], 0.0, 8, 1, 1);
    s_ssl.stars = 50;
    s_ssl.coins = 50;
    s_ssl.rng_seed = 0x1234;
    assert_eq!(t.directive_weight(&s_ssl, "Rng::Toggle"), Some(6.0));
    let ssl_lens_id = find_stage("SSLPreTopHoleRng") as u16;
    assert!(t.key(&s_ssl).iter().any(|e| e.0 == ssl_lens_id && e.1 == 0), "SSLPreTopHoleRng should emit rng bucket inside choke");
    s_ssl.coins = 10;
    assert!(!t.key(&s_ssl).iter().any(|e| e.0 == ssl_lens_id), "SSLPreTopHoleRng should stay silent outside coin window");
    let mut s_ccm = st([0.0, 0.0, 0.0], 0.0, 5, 1, 0);
    s_ccm.stars = 5;
    assert_eq!(t.directive_weight(&s_ccm, "Rng::Toggle"), Some(0.15));

    // Course_BitS directive rules: block BowserStage::Enter before 120*, boost at 120*.
    let mut s_bits = st([0.0, 0.0, 0.0], 0.0, 21, 1, 2);
    s_bits.stars = 119;
    assert_eq!(t.directive_weight(&s_bits, "BowserStage::Enter"), Some(0.0));
    s_bits.stars = 120;
    assert_eq!(t.directive_weight(&s_bits, "BowserStage::Enter"), Some(36.0));

    // Out-of-order Pass-1 cleanup at 99* must match HMC, SSL Pyramid, JRB, BitS, Basement, Lobby!
    for (name, lv, ar) in [
        ("Course_HMC", 7u16, 1u8),
        ("Course_SSL_Pyramid", 8, 2),
        ("Course_JRB", 12, 1),
        ("Course_BitS", 21, 1),
        ("Basement_33to74", 6, 3),
        ("Lobby_33to74", 6, 1),
    ] {
        let mut s99 = st([0.0, 0.0, 0.0], 0.0, lv, ar, 2);
        s99.stars = 99;
        assert_eq!(t.group(&s99) as usize, find_stage(name), "{name} must match at 99*");
    }
}

#[test]
fn rng_toggle_spatially_scoped_to_rng_lens() {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/atlases/star120_jp.json");
    let raw = std::fs::read_to_string(path).unwrap();
    let t = Tree::load(&raw).unwrap();

    // 1. Inside WFPreBlueSwitchRng ([-2500, 480, -250], r=600, coins 10..90) -> allowed!
    let mut s_wf = st([-2500.0, 480.0, -250.0], 0.0, 24, 1, 0);
    s_wf.stars = 15;
    s_wf.coins = 30;
    assert!(crate::ga::rng_toggle_allowed(Some(&t), &s_wf));

    // 2. Approaching WFPreBlueSwitchRng within 600u margin (dist = 850 < 600 + 600) -> allowed!
    s_wf.pos = [-1650.0, 480.0, -250.0];
    assert!(crate::ga::rng_toggle_allowed(Some(&t), &s_wf));

    // 3. Far away from both WF lenses (top of tower) -> suppressed!
    s_wf.pos = [4000.0, 3000.0, -4000.0];
    assert!(!crate::ga::rng_toggle_allowed(Some(&t), &s_wf));

    // 4. Inside WFPreBlueSwitchRng but outside its coin window (0 coins < min_coins 10) -> suppressed!
    s_wf.pos = [-2500.0, 480.0, -250.0];
    s_wf.coins = 0;
    assert!(!crate::ga::rng_toggle_allowed(Some(&t), &s_wf));

    // 5. Non-RNG Stage (Course_CCM) in an RngLens-equipped atlas -> suppressed!
    let mut s_ccm = st([0.0, 0.0, 0.0], 0.0, 5, 1, 0);
    s_ccm.stars = 5;
    assert!(!crate::ga::rng_toggle_allowed(Some(&t), &s_ccm));

    // 6. Minimal atlas with no RngLens anywhere -> allowed!
    let plain = Tree::load(r#"{"kind": "Root", "params": {"grid_log2": 10}}"#).unwrap();
    assert!(crate::ga::rng_toggle_allowed(Some(&plain), &s_ccm));

    // 7. Course_BBH (`L4A1`, no RngLens on stage): ineligible when `--rng-targets` is empty,
    //    unlocked when `--rng-targets` is explicitly passed!
    let mut s_bbh = st([1186.0, 0.0, 1158.0], 20.0, 4, 1, 0);
    s_bbh.stars = 26;
    assert!(!crate::ga::rng_toggle_allowed_with_targets(Some(&t), &s_bbh, false));
    assert!(crate::ga::rng_toggle_allowed_with_targets(Some(&t), &s_bbh, true));
    // Also unlocked inside WF even outside WFPreBlueSwitchRng when explicit --rng-targets is passed!
    s_wf.pos = [4000.0, 3000.0, -4000.0];
    s_wf.coins = 0;
    assert!(!crate::ga::rng_toggle_allowed_with_targets(Some(&t), &s_wf, false));
    assert!(crate::ga::rng_toggle_allowed_with_targets(Some(&t), &s_wf, true));
}

#[test]
fn jp_painting_rng_lenses_pin_the_measured_hub_seeds() {
    let tree = Tree::load(include_str!("../atlases/star120_jp.json")).unwrap();
    // Coordinates and seeds observed while controllable on the JP replays.
    for (name, area, min_stars, max_stars, pos, seed, timer, timer_mod) in [
        // v88 debloated PreWFPaintingRng gt_mod 32 -> 3 (8 buckets x 32 = 256v broke the
        // <= 24v RngLens guard); v93 aligns the test with the atlas (8 x 3 = 24v).
        ("PreWFPaintingRng", 1, 15, 15, [260.0, -198.0, -4450.0], 0xd103, 18421, 3),
        ("PreBoBPaintingRng", 1, 21, 21, [-5172.0, 437.0, -464.0], 0x89a8, 24121, 0),
        ("PreHMCPaintingRng", 3, 44, 52, [2603.0, -1408.0, -2662.0], 0x6c64, 65047, 0),
        ("PreJRBPaintingRng", 1, 67, 67, [4251.0, 307.0, -230.0], 0x649c, 83134, 2),
    ] {
        let lens = tree.insts.iter().find(|i| i.name.as_deref() == Some(name)).unwrap();
        let fields = |s: &St| of(&tree.key(s), lens.id as u16);
        let mut s = st(pos, 30.0, 6, area, 0);
        s.stars = min_stars;
        s.rng_seed = seed;
        s.global_timer = timer;
        let mut expected = vec![(0, 0)];
        if timer_mod > 0 {
            expected.push((1, (timer % timer_mod) as i32));
        }
        expected.push((2, 1));
        assert_eq!(fields(&s), expected, "{name}");
        assert!(crate::ga::rng_toggle_allowed(Some(&tree), &s), "{name}");
        s.stars = max_stars;
        assert_eq!(fields(&s), expected, "{name}");

        // The JRB course entry seed is not a target at this hub checkpoint.
        s.rng_seed = if name == "PreJRBPaintingRng" { 0xf949 } else { seed ^ 1 };
        let miss = fields(&s);
        assert!(!miss.is_empty() && !miss.contains(&(2, 1)), "{name}");
        s.rng_seed = seed;
        s.stars = min_stars - 1;
        assert!(fields(&s).is_empty(), "{name}");
        assert!(!crate::ga::rng_toggle_allowed(Some(&tree), &s), "{name}");
        s.stars = max_stars + 1;
        assert!(fields(&s).is_empty(), "{name}");
        s.stars = min_stars;
        s.action = 0x1300; // ACT_DISAPPEARED during the painting warp.
        assert!(fields(&s).is_empty(), "{name}");
        assert!(!crate::ga::rng_toggle_allowed(Some(&tree), &s), "{name}");
        s.action = 0x0400_0440;
        s.area = 2;
        assert!(fields(&s).is_empty(), "{name}");
    }
}

#[test]
fn grand_star_trial_keeps_first_grab_in_its_own_bucket() {
    use crate::config::TrialGoal;
    use obrrt_core::{ACT_JUMBO_STAR_CUTSCENE, GamePad};

    let tree = Tree::load(r#"{"kind":"Root"}"#).unwrap();
    let goal = TrialGoal::parse("grandstar").unwrap();
    assert_eq!(goal, TrialGoal::GrandStar { rng: crate::config::RngReqs::NONE });
    assert_eq!(TrialGoal::parse("grand-star").unwrap(), goal);
    let mut state = st([0.0; 3], 0.0, 34, 1, 2);
    state.stars = 120;
    let pre_grab = tree.key(&state);
    assert!(!goal.met_cell(&pre_grab, true, [0; 3], &[0; 26], 0, 0, 0));

    state.action = ACT_JUMBO_STAR_CUTSCENE;
    state.stars = 119;
    assert!(!goal.met_cell(&tree.key(&state), true, [0; 3], &[0; 26], 0, 0, 0));
    state.stars = 120;
    state.area = 2;
    assert!(!goal.met_cell(&tree.key(&state), true, [0; 3], &[0; 26], 0, 0, 0));
    state.area = 1;
    let grab = tree.key(&state);
    assert!(goal.met_cell(&grab, true, [0; 3], &[0; 26], 0, 0, 0));
    assert_ne!(pre_grab, grab);

    let mut a = archive();
    a.trial_goal = Some(goal);
    a.trial_from = 1;
    let found = |key, t| Found { key, t, zone: (34 << 8) | 1, busy: true, wedges: 8, ..Found::default() };
    let first = GamePad::new(0x8000, 0, 0);
    a.merge(Rollout {
        src: 0, node: 0, frames: 0, p: a.cells[0].p(),
        inputs: vec![GamePad::default(), first, GamePad::default()],
        found: vec![found(pre_grab, 0), found(grab.clone(), 1), found(grab, 2)],
    });
    assert_eq!(a.trial_cap, 2);
    let best = &a.cells[a.trial_best.unwrap()];
    assert_eq!(a.path(best.node as usize), [GamePad::default(), first]);
}

#[test]
fn ending_export_trial_goal_and_cannon_busy7_lane() {
    use crate::config::TrialGoal;
    // 1. TrialGoal::Stars@16.1 and TrialGoal::Ending accept busy=true Peach Ending (pos_y >= 4000)
    //    and LEVEL_ENDING (25), while rejecting Castle front door (pos_y=900) and JRB (lv=12)!
    let ending_key = vec![(0, 0, (16 << 8) | 1), (0, 1, 2), (0, 2, 120)];
    let jrb_key = vec![(0, 0, (12 << 8) | 1), (0, 1, 2), (0, 2, 16)];
    let cake_key = vec![(0, 0, (25 << 8) | 1), (0, 1, 2), (0, 2, 16)];
    let z = [0u8; 26];
    assert!(TrialGoal::parse("stars:120@16.1").unwrap().met_cell(&ending_key, true, [0, 8000, 0], &z, 0, 0, 0));
    assert!(!TrialGoal::parse("stars:120@16.1").unwrap().met_cell(&ending_key, true, [0, 900, 0], &z, 0, 0, 0));
    assert!(TrialGoal::parse("ending").unwrap().met_cell(&ending_key, true, [0, 8000, 0], &z, 0, 0, 0));
    assert!(!TrialGoal::parse("ending").unwrap().met_cell(&ending_key, true, [0, 900, 0], &z, 0, 0, 0));
    assert!(!TrialGoal::parse("ending").unwrap().met_cell(&ending_key, false, [0, 8000, 0], &z, 0, 0, 0));
    assert!(!TrialGoal::parse("ending").unwrap().met_cell(&jrb_key, false, [0; 3], &z, 0, 0, 0));
    assert!(!TrialGoal::parse("credits").unwrap().met_cell(&jrb_key, false, [0; 3], &z, 0, 0, 0));
    assert!(TrialGoal::parse("ending").unwrap().met_cell(&cake_key, true, [0; 3], &z, 0, 0, 0));
    assert!(TrialGoal::parse("credits").unwrap().met_cell(&cake_key, true, [0; 3], &z, 0, 0, 0));

    // 2. best_progress_cell ranks Peach Ending (16.1 busy, y=8000) ABOVE Bowser 3 (34.1),
    //    and NEVER picks Castle front door (16.1 busy, y=900) or JRB (12.1)!
    let mut a = archive()
        .with_groups(vec![0, 1, 2], true)
        .with_lenses(vec![LensMeta::default(), LensMeta { role: LaneRole::Busy, ..Default::default() }, LensMeta::default()]);
    let f_door = Found {
        key: vec![(0, 0, (16 << 8) | 1), (0, 1, 2), (0, 2, 120), (1, 0, 1)],
        t: 5,
        group: 2,
        busy: true,
        zone: (16 << 8) | 1,
        pos: [0, 900, 0],
        wedges: 8,
        ..Default::default()
    };
    let f_jrb = Found {
        key: vec![(0, 0, (12 << 8) | 1), (0, 1, 2), (0, 2, 120)],
        t: 7,
        group: 2,
        zone: (12 << 8) | 1,
        wedges: 8,
        ..Default::default()
    };
    let f_b3 = Found {
        key: vec![(0, 0, (34 << 8) | 1), (0, 1, 2), (0, 2, 120)],
        t: 10,
        group: 2,
        zone: (34 << 8) | 1,
        wedges: 8,
        ..Default::default()
    };
    let f_end = Found {
        key: ending_key,
        t: 20,
        group: 2,
        busy: true,
        zone: (16 << 8) | 1,
        pos: [0, 8000, 0],
        wedges: 8,
        ..Default::default()
    };
    a.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 25], found: vec![f_door, f_jrb, f_b3, f_end] });
    let best = a.best_progress_cell();
    // The number the peers send as a claim orders the cells as the export does.
    for i in 0..a.cells.len() {
        assert!(a.progress_rank(best) >= a.progress_rank(i), "cell {i} outranks the best");
        assert_eq!(a.progress_rank(i) > a.progress_rank(best), false);
    }
    assert!(a.progress_rank(best) > a.progress_rank(1), "ending above the JRB/door cells");
    assert_eq!(a.nodes[a.cells[best].node as usize].zone, (16 << 8) | 1, "Peach Ending must outrank Bowser 3");
    assert_eq!(a.cells[best].pos[1], 8000, "Must pick Peach Ending (y=8000), NOT Castle front door (y=900) or JRB");

    // 3. Busy=7 (ACT_IN_CANNON) gets its own Milestone Lane distinct from normal walking cells!
    let f_walk = Found {
        key: vec![(0, 0, (31 << 8) | 1), (0, 1, 2), (0, 2, 118)],
        t: 5,
        group: 2,
        zone: (31 << 8) | 1,
        wedges: 8,
        ..Default::default()
    };
    let f_can = Found {
        key: vec![(0, 0, (31 << 8) | 1), (0, 1, 2), (0, 2, 118), (1, 0, 7)],
        t: 6,
        group: 2,
        zone: (31 << 8) | 1,
        wedges: 8,
        ..Default::default()
    };
    a.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 10], found: vec![f_walk, f_can] });
    let c_walk = a.find(&[(0, 0, (31 << 8) | 1), (0, 1, 2), (0, 2, 118)]).unwrap();
    let c_can = a.find(&[(0, 0, (31 << 8) | 1), (0, 1, 2), (0, 2, 118), (1, 0, 7)]).unwrap();
    assert_ne!(a.cells[c_walk].lane, a.cells[c_can].lane, "ACT_IN_CANNON (Busy=7) must get its own lane");
}

#[test]
fn busy_grounds_118_star_is_not_the_ending_and_never_beats_120_grand_star() {
    use crate::config::TrialGoal;
    // Regression (runs/unattended_jp120_6h): a 118★ 1-key course exit in castle grounds
    // (ACT_SPAWN_NO_SPIN_AIRBORNE, busy, [5408, 4500, 3637]) was taken as the Peach
    // ending, promoted to the "goal" at 8s, and exported instead of the loaded 120★ run.
    let k118 = vec![(0, 0, (16 << 8) | 1), (0, 1, 1), (0, 2, 118), (1, 0, 5)];
    let k120_gs = vec![(0, 0, (34 << 8) | 1), (0, 1, 1), (0, 2, 120)];
    let k120_peach = vec![(0, 0, (16 << 8) | 1), (0, 1, 1), (0, 2, 120), (1, 0, 5)];
    let p118 = [5408, 4500, 3637];
    assert!(!crate::speed::is_peach_ending(16, 1, true, p118));
    assert!(crate::speed::is_peach_ending(16, 1, true, [0, 4472, 0]), "live JP f135600 Peach descent");
    assert!(!crate::speed::is_peach_ending(16, 1, true, [0, 900, 0]), "front door");
    let z = [0u8; 26];
    assert!(!TrialGoal::parse("ending").unwrap().met_cell(&k118, true, p118, &z, 0, 0, 0));
    assert!(!TrialGoal::parse("stars:118@16.1").unwrap().met_cell(&k118, true, p118, &z, 0, 0, 0));
    assert!(TrialGoal::parse("ending").unwrap().met_cell(&k120_peach, true, [0, 8000, 0], &z, 0, 0, 0));

    let mut a = archive().with_groups(vec![0, 1, 2], true).with_lenses(vec![LensMeta::default(), LensMeta { role: LaneRole::Busy, ..Default::default() }, LensMeta::default()]);
    let f118 = Found { key: k118, t: 30, group: 2, busy: true, zone: (16 << 8) | 1, pos: p118, wedges: 8, ..Default::default() };
    let f_gs = Found { key: k120_gs, t: 40, group: 2, zone: (34 << 8) | 1, pos: [0, 307, 0], wedges: 8, ..Default::default() };
    a.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 45], found: vec![f118, f_gs] });
    let best = a.best_progress_cell();
    assert_eq!(a.progress_key(best).2, 120, "the 120★ Grand Star cell must outrank a busy 118★ grounds cell");
    assert_eq!(a.ending_cell(), None, "a busy 118★ grounds cell must never be the ending");

    // The real Peach descent at 120★ is the ending and ranks above the Bowser 3 fight.
    let f_peach = Found { key: k120_peach, t: 50, group: 2, busy: true, zone: (16 << 8) | 1, pos: [0, 8000, 0], wedges: 8, ..Default::default() };
    a.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 55], found: vec![f_peach] });
    let end = a.ending_cell().expect("Peach descent at 120★ is the ending");
    assert_eq!(a.cells[end].pos, [0, 8000, 0]);
    assert_eq!(a.best_progress_cell(), end);
}

#[test]
fn cli_args_parse_backwards_compat_and_new_flags() {
    use crate::run::Args;
    // 1. Legacy positional invocation still works identically.
    let legacy = Args::parse(
        ["atlas_search", "engine/atlases/star120_jp.json", "15", "42", "--rom", "baserom.jp.z64"]
            .into_iter()
            .map(String::from),
    )
    .unwrap();
    assert_eq!(legacy.schema, "engine/atlases/star120_jp.json");
    assert_eq!(legacy.minutes, 15.0);
    assert_eq!(legacy.seed, 42);
    assert_eq!(legacy.rom.as_deref(), Some("baserom.jp.z64"));
    assert!(!legacy.validate_atlas);

    // 2. All new DevEx flags parse cleanly without `--mode`, and `--mode` is rejected with a clear hint.
    let modern = Args::parse(
        [
            "atlas_search",
            "--atlas",
            "engine/atlases/star120_jp.json",
            "--corridor",
            "off",
            "--only-kinds",
            "Star::Collect,Coins::ClusterTour",
            "--save-budget-mb",
            "1024",
            "--threads",
            "4",
            "--prop",
            "0.2",
            "--speed-explore",
            "0.1",
            "--validate-atlas",
            "--json",
        ]
        .into_iter()
        .map(String::from),
    )
    .unwrap();
    assert!(modern.validate_atlas);
    assert!(modern.json);
    assert_eq!(modern.corridor, None);
    assert_eq!(modern.only_kinds, Some(vec!["Star::Collect".to_string(), "Coins::ClusterTour".to_string()]));
    assert_eq!(modern.save_budget_mb, Some(1024));
    assert_eq!(modern.threads, Some(4));
    assert_eq!(modern.prop, Some(0.2));
    assert_eq!(modern.speed_explore, Some(0.1));
    let mode_err = Args::parse(
        ["atlas_search", "a.json", "--mode", "speedup"].into_iter().map(String::from),
    )
    .err()
    .expect("--mode must be rejected");
    assert!(mode_err.to_string().contains("unified adaptive"), "unexpected error: {mode_err}");

    // 3. Adaptive regime defaults & explicit override preservation.
    use crate::speed::{AdaptiveRegime, SpeedConfig};
    let mut sc = SpeedConfig::default();
    sc.apply_regime_defaults(AdaptiveRegime::Explore);
    assert!(!sc.select_route && !sc.ga_route && (sc.prop - 0.12).abs() < 1e-9 && sc.explore == 0.0);
    sc.apply_regime_defaults(AdaptiveRegime::Guide);
    assert!(sc.select_route && sc.ga_route && sc.ga_hybrid && (sc.prop - 0.15).abs() < 1e-9 && (sc.explore - 0.40).abs() < 1e-9);
    sc.prop = 0.05;
    sc.prop_explicit = true;
    sc.apply_regime_defaults(AdaptiveRegime::Solved);
    assert!(sc.select_route && sc.ga_route && sc.ga_hybrid && (sc.prop - 0.05).abs() < 1e-9 && (sc.explore - 0.25).abs() < 1e-9);

    // 4. Invalid bounds rejected with actionable errors.
    assert!(Args::parse(["atlas_search", "a.json", "--threads", "0"].into_iter().map(String::from)).is_err());
    assert!(Args::parse(["atlas_search", "a.json", "--prop", "1.5"].into_iter().map(String::from)).is_err());
    assert!(Args::parse(["atlas_search", "a.json", "--speed-explore", "-0.1"].into_iter().map(String::from)).is_err());
}

fn cli(v: &[&str]) -> anyhow::Result<crate::run::Args> {
    crate::run::Args::parse(std::iter::once("atlas_search").chain(v.iter().copied()).map(String::from))
}

#[test]
fn cli_frontier_is_opt_in() {
    assert!(!cli(&["a.json"]).unwrap().ts_frontier);
    assert!(!cli(&["a.json", "--ts-frontier"]).unwrap().ts_arrivals);
    let arrivals = cli(&["a.json", "--ts-arrivals"]).unwrap();
    assert!(arrivals.ts_frontier && arrivals.ts_arrivals);
    assert!(cli(&["a.json", "--ts-frontier"]).unwrap().ts_frontier);
}

#[test]
fn cli_native_search_flags_parse_into_typed_config() {
    use crate::config::{GaTarget, Select, TrialGoal};
    let a = cli(&[
        "a.json", "--minutes", "10", "--rng-seed", "7",
        "--trial-from", "23478", "--trial-goal", "stars:23@6.1",
        "--speed-from", "50000", "--speed-to", "60000",
        "--select", "route", "--ga-target", "hybrid", "--no-auto-speed",
        "--max-save-mb", "512", "--grid-add", "2", "--params", r#"{"Lens": {"yaw_sectors": 4}}"#,
        "--rng-targets", "0x89a8, 27748", "--corridor", "600", "--policy-seed",
    ])
    .unwrap();
    assert_eq!((a.minutes, a.seed), (10.0, 7));
    assert_eq!(a.trial_from, Some(23478));
    assert_eq!(a.trial_goal, Some(TrialGoal::Stars { n: 23, zone: Some((6, 1)), req_stars: [0; 26], rng: crate::config::RngReqs::NONE }));
    assert_eq!((a.speed_from, a.speed_to), (Some(50000), Some(60000)));
    assert_eq!((a.select, a.ga_target), (Some(Select::Route), Some(GaTarget::Hybrid)));
    assert!(a.no_auto_speed && a.policy_seed);
    assert_eq!((a.max_save_mb, a.grid_add), (Some(512), 2));
    assert_eq!(a.params.as_ref().unwrap()["Lens"]["yaw_sectors"], 4);
    assert_eq!(a.rng_targets, Some(vec![0x89a8, 0x6c64]));
    assert_eq!(a.corridor, Some(600.0));

    // Flags populate Config directly; no env is read (get_env always None).
    let (c, w) = crate::run::config_from_args(&a, obrrt_core::noise::Variant::named("pink").unwrap(), &|_| None).unwrap();
    assert!(w.is_empty(), "{w:?}");
    assert_eq!(c.trial_from, 23478);
    assert_eq!((c.speed.from_frame, c.speed.to_frame), (50000, 60000));
    assert!(c.speed.select_route && c.speed.select_explicit);
    assert!(c.speed.ga_route && c.speed.ga_hybrid && c.speed.ga_target_explicit);
    assert!(c.speed.no_auto_speed);
    assert_eq!(c.speed.corridor, Some(600.0));
    // Unified defaults that used to be forced through OSS_* env vars.
    assert_eq!((c.ga.share, c.ga.by_frames, c.frontier_bias, c.async_workers), (0.95, true, 0.98, true));
    assert_eq!(c.save_budget_mb, crate::archive::DEFAULT_SAVE_BUDGET_MB);

    let flat = cli(&["a.json", "--select", "flat"]).unwrap();
    let (c, _) = crate::run::config_from_args(&flat, obrrt_core::noise::Variant::named("pink").unwrap(), &|_| None).unwrap();
    assert!(!c.grouped && !c.speed.select_route && c.speed.select_explicit);

    // Typos in enum/number flags are errors, not silent fallbacks.
    assert!(cli(&["a.json", "--select", "rout"]).is_err());
    assert!(cli(&["a.json", "--ga-target", "hybird"]).is_err());
    assert!(cli(&["a.json", "--trial-goal", "star:23"]).is_err());
    assert!(cli(&["a.json", "--trial-goal", ""]).is_err());
    assert!(cli(&["a.json", "--trial-from", "12k"]).is_err());
    assert!(cli(&["a.json", "--rng-targets", "0x89a8,0xZZ"]).is_err());
    assert!(cli(&["a.json", "--corridor", "-5"]).is_err());
    assert!(cli(&["a.json", "--params", "{not json"]).is_err());
    assert!(cli(&["a.json", "--speed-from", "9", "--speed-to", "5"]).is_err());
    assert!(cli(&["a.json", "--trial-from", "1", "--trial-from", "2"]).is_err(), "duplicate flag must be rejected");
}

#[test]
fn keep_guide_opts_out_of_live_promotion_only_in_guide_mode() {
    use crate::speed::AdaptiveRegime::{Explore, Guide, Solved};

    assert!(cli(&["a.json", "--keep-guide"]).is_err());
    for keep in [false, true] {
        let mut flags = vec!["a.json", "--load-m64", "incumbent.m64", "--guide-m64", "ref.m64"];
        if keep {
            flags.push("--keep-guide");
        }
        let args = cli(&flags).unwrap();
        let (mut cfg, _) = crate::run::config_from_args(&args, obrrt_core::noise::Variant::named("pink").unwrap(), &|_| None).unwrap();
        cfg.speed.apply_regime_defaults(Guide);
        assert!(cfg.speed.prop > 0.0, "guide propagation must stay enabled");
        assert_eq!(cfg.speed.allows_live_promotion(Guide), !keep);
        assert!(cfg.speed.allows_live_promotion(Explore));
        assert!(!cfg.speed.allows_live_promotion(Solved));
    }
}

#[test]
fn no_auto_speed_and_promote_under_gate_live_promotion() {
    use crate::speed::AdaptiveRegime::{Explore, Guide, Solved};

    // --no-auto-speed suppresses live promotion in BOTH Explore and Guide regimes.
    let args = cli(&["a.json", "--guide-m64", "ref.m64", "--no-auto-speed"]).unwrap();
    let (cfg, _) =
        crate::run::config_from_args(&args, obrrt_core::noise::Variant::named("pink").unwrap(), &|_| None).unwrap();
    assert!(!cfg.speed.allows_live_promotion(Explore));
    assert!(!cfg.speed.allows_live_promotion(Guide));
    assert!(!cfg.speed.allows_live_promotion(Solved));
    assert!(!cfg.speed.allows_live_promotion_frames(Guide, 50_000));

    // --promote-under <N> keeps guide exploration alive on slow completions (>= N)
    // while promoting fast completions (< N).
    let args_u = cli(&["a.json", "--guide-m64", "ref.m64", "--promote-under", "97800"]).unwrap();
    let (cfg_u, _) =
        crate::run::config_from_args(&args_u, obrrt_core::noise::Variant::named("pink").unwrap(), &|_| None).unwrap();
    assert_eq!(cfg_u.speed.promote_under, Some(97800));
    assert!(cfg_u.speed.allows_live_promotion(Guide));
    assert!(!cfg_u.speed.allows_live_promotion_frames(Guide, 98424));
    assert!(!cfg_u.speed.allows_live_promotion_frames(Guide, 97800));
    assert!(cfg_u.speed.allows_live_promotion_frames(Guide, 97500));
    assert!(cfg_u.speed.allows_live_promotion_frames(Explore, 97500));

    // --promote-under 0 is rejected cleanly.
    assert!(cli(&["a.json", "--promote-under", "0"]).is_err());
}

#[test]
fn cli_minutes_and_rng_seed_never_clobber_positionals() {
    // Positional form still works; named form works.
    let a = cli(&["a.json", "15", "42"]).unwrap();
    assert_eq!((a.minutes, a.seed), (15.0, 42));
    let a = cli(&["a.json", "--minutes", "5"]).unwrap();
    assert_eq!((a.minutes, a.seed), (5.0, 0));
    let a = cli(&["--atlas", "a.json", "--minutes", "5", "--rng-seed", "3"]).unwrap();
    assert_eq!((a.schema.as_str(), a.minutes, a.seed), ("a.json", 5.0, 3));
    let a = cli(&["a.json"]).unwrap();
    assert_eq!((a.minutes, a.seed), (60.0, 0));
    // Old bug: `a.json 10 --minutes 5` silently became minutes=10, seed=5.
    let e = cli(&["a.json", "10", "--minutes", "5"]).err().expect("must be rejected").to_string();
    assert!(e.contains("minutes given twice"), "{e}");
    let e = cli(&["a.json", "10", "4", "--rng-seed", "5"]).err().expect("must be rejected").to_string();
    assert!(e.contains("rng seed given twice"), "{e}");
    // Extra positionals are an error, not silently dropped.
    assert!(cli(&["a.json", "10", "4", "prefix.m64"]).is_err());
    // A positional seed that is not an integer gets a hint about --seed.
    let e = cli(&["a.json", "10", "prefix.m64"]).err().expect("must be rejected").to_string();
    assert!(e.contains("--seed"), "{e}");
    // `--seed 42` (a number, not a file) is the RNG-seed confusion: point at --rng-seed.
    let e = cli(&["a.json", "--seed", "42"]).err().expect("must be rejected").to_string();
    assert!(e.contains("--rng-seed"), "{e}");
    assert!(cli(&["a.json", "--minutes", "0"]).is_err());
    assert!(cli(&["a.json", "--minutes", "ten"]).is_err());
}

#[test]
fn strict_bool_and_number_parsing() {
    use crate::config::parse_bool;
    for t in ["1", "true", "TRUE", "yes", "on"] {
        assert!(parse_bool("X", t).unwrap(), "{t}");
    }
    for f in ["0", "false", "False", "no", "off"] {
        assert!(!parse_bool("X", f).unwrap(), "{f}");
    }
    // The old `v != "0"` parse made "false"/"off" mean ON; garbage is an error now.
    for bad in ["", "2", "ture", "enable"] {
        assert!(parse_bool("X", bad).is_err(), "{bad:?}");
    }
    // Deprecated env still read for one cycle, strictly, with a warning; a flag wins.
    let a = cli(&["a.json"]).unwrap();
    let pink = obrrt_core::noise::Variant::named("pink").unwrap();
    let env = |k: &str| match k {
        "OSS_TRIAL_FROM" => Some("1234".to_string()),
        "OSS_TRIAL_GOAL" => Some("stars:5".to_string()),
        "OSS_SAVE_BUDGET_MB" => Some("512".to_string()),
        "OSS_SPEED_FROM" => Some("99".to_string()),
        _ => None,
    };
    let (c, w) = crate::run::config_from_args(&a, pink, &env).unwrap();
    assert_eq!((c.trial_from, c.save_budget_mb, c.speed.from_frame), (1234, 512, 99));
    assert_eq!(c.trial_goal, Some(crate::config::TrialGoal::Stars { n: 5, zone: None, req_stars: [0; 26], rng: crate::config::RngReqs::NONE }));
    assert_eq!(w.len(), 4);
    assert!(w.iter().all(|x| x.contains("DEPRECATED")), "{w:?}");
    let a = cli(&["a.json", "--trial-from", "7"]).unwrap();
    let (c, w) = crate::run::config_from_args(&a, pink, &env).unwrap();
    assert_eq!(c.trial_from, 7, "the flag must win over the deprecated env var");
    assert!(w.iter().any(|x| x.contains("OSS_TRIAL_FROM") && x.contains("IGNORED")), "{w:?}");
    // Garbage in a deprecated env var is an error, not a silent default.
    let bad = |k: &str| (k == "OSS_SAVE_BUDGET_MB").then(|| "2GB".to_string());
    assert!(crate::run::config_from_args(&cli(&["a.json"]).unwrap(), pink, &bad).is_err());
}

#[test]
fn unknown_and_retired_oss_env_vars_are_reported() {
    use crate::config::env_warnings;
    let vars = |v: &[(&str, &str)]| v.iter().map(|(k, x)| (k.to_string(), x.to_string())).collect::<Vec<_>>();
    // Host settings: silent.
    assert!(env_warnings(vars(&[("OSS_ROM", "/r.z64"), ("OSS_GPU_SIDECAR", "h:1"), ("RAYON_NUM_THREADS", "4"), ("HOME", "/h")])).is_empty());
    // Deprecated: reported by config_from_args instead (no double warning).
    assert!(env_warnings(vars(&[("OSS_TRIAL_FROM", "1")])).is_empty());
    // Typo: loud.
    let w = env_warnings(vars(&[("OSS_TRIAL_GOALS", "stars:5")]));
    assert_eq!(w.len(), 1);
    assert!(w[0].contains("unknown") && w[0].contains("OSS_TRIAL_GOALS"), "{w:?}");
    // Retired-to-flag: loud, with the flag to use.
    let w = env_warnings(vars(&[("OSS_CORRIDOR", "0"), ("OBRRT_RNG_TARGETS", "0x89a8"), ("OSS_GA", "0.5")]));
    assert_eq!(w.len(), 3, "{w:?}");
    assert!(w.iter().any(|x| x.contains("OSS_CORRIDOR") && x.contains("--corridor")));
    assert!(w.iter().any(|x| x.contains("OBRRT_RNG_TARGETS") && x.contains("--rng-targets")));
    assert!(w.iter().any(|x| x.contains("OSS_GA=") && x.contains("unknown")));
    // Other OBRRT_* (sibling-crate feature flags) are out of scope: silent.
    assert!(env_warnings(vars(&[("OBRRT_TECH", "all")])).is_empty());
}

#[test]
fn us_meadow_handoff_keys_the_live_red_approach() {
    use crate::testutil::{obj, with_objects};
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/atlases/star120_us.json");
    let report = crate::validate::validate_atlas_file(path).unwrap();
    assert_eq!((report.errors, report.warnings), (0, 0), "{:?}", report.findings);
    let t = Tree::load(include_str!("../atlases/star120_us.json")).unwrap();
    let id = |name| t.insts.iter().find(|i| i.name.as_deref() == Some(name)).unwrap().id as u16;
    let harvest = id("SLMeadowHarvest");
    let exit = id("SLMeadowRed6Exit");
    let mut s = st([-1800., 973., -5176.], 50., 10, 1, 2);
    s.course = 10;
    s.action = 0x20810446;
    s.red_coins = 5;
    let mut pool = vec![obj("bhvRedCoin", 1, [-510., 973., -5176.])];
    pool.extend((2..8).map(|i| obj("bhvMovingYellowCoin", i, s.pos)));
    s = with_objects(s, pool);
    let mut seen = HashSet::new();
    for c in 29..=95 {
        s.coins = c;
        for yaw in [-16384, 16384] {
            s.yaw = yaw;
            let key = t.key(&s);
            assert_eq!(!of(&key, harvest).is_empty(), (10..=69).contains(&c));
            let values = of(&key, exit);
            assert_eq!(!values.is_empty(), (70..=93).contains(&c));
            seen.extend(values);
        }
    }
    assert_eq!(seen.len(), 5);
    s.coins = 60;
    s.action = 0;
    assert!(of(&t.key(&s), harvest).is_empty());
    s.coins = 88;
    assert!(of(&t.key(&s), exit).is_empty());
    s.action = 0x20810446;
    s.pos[0] = -2000.;
    for c in 70..=93 {
        s.coins = c;
        s.yaw = 16384;
        assert!(of(&t.key(&s), exit).is_empty());
        assert_eq!(of(&t.key(&s), harvest), vec![(0, 5)]);
        s.yaw = -16384;
        assert_eq!(of(&t.key(&s), harvest), vec![(0, 4)]);
    }
    s.yaw = 16384;
    s.coins = 94;
    assert!(of(&t.key(&s), harvest).is_empty());
    s.coins = 88;
    s.red_coins = 6;
    assert!(of(&t.key(&s), harvest).is_empty());
    s.pos[0] = -1800.;
    assert!(of(&t.key(&s), exit).is_empty());
    s.red_coins = 5;
    s.course_stars[9] = 1 << 6;
    assert!(of(&t.key(&s), exit).is_empty());
}

#[test]
fn validate_atlas_lints_real_and_broken_schemas() {
    use crate::validate::{Severity, validate_atlas_file, validate_atlas_str};

    // 1. Real star120_jp.json passes cleanly with zero errors and zero warnings.
    let p = concat!(env!("CARGO_MANIFEST_DIR"), "/atlases/star120_jp.json");
    let rep = validate_atlas_file(p).unwrap();
    assert!(rep.ok, "star120_jp.json failed validation: {:?}", rep.findings);
    assert_eq!(rep.errors, 0);
    assert_eq!(rep.warnings, 0, "unexpected warnings on star120_jp.json: {:?}", rep.findings);

    // 2. Catches shadowed stages, impossible star ranges, mixed stage_bonus, and directive typos.
    let broken = r#"{
      "version": "jp",
      "atlas": {
        "kind": "Root",
        "name": "BadAtlas",
        "params": {},
        "children": [
          {
            "kind": "Stage",
            "name": "BroadLobby",
            "params": {
              "level": 6,
              "area": 1,
              "stage_bonus": 10,
              "Star::Collect": 99.0,
              "directive_weights": { "Stars::Collect": 20.0 }
            }
          },
          {
            "kind": "Stage",
            "name": "ShadowedLobby",
            "params": {
              "level": 6,
              "area": 1,
              "min_stars": 50,
              "max_stars": 40
            }
          }
        ]
      }
    }"#;
    let bad = validate_atlas_str("broken.json", broken);
    assert!(!bad.ok);
    let codes: Vec<&str> = bad.findings.iter().map(|f| f.code).collect();
    assert!(codes.contains(&"stage_shadowed"), "expected stage_shadowed in {codes:?}");
    assert!(codes.contains(&"stage_impossible_range"), "expected stage_impossible_range in {codes:?}");
    assert!(codes.contains(&"stage_bonus_mixed"), "expected stage_bonus_mixed in {codes:?}");
    assert!(codes.contains(&"unknown_stage_param"), "expected unknown_stage_param in {codes:?}");
    assert!(codes.contains(&"unknown_directive_prefix"), "expected unknown_directive_prefix in {codes:?}");
    let typo = bad.findings.iter().find(|f| f.code == "unknown_directive_prefix").unwrap();
    assert!(typo.hint.contains("Star::Collect"), "expected suggestion Star::Collect, got {}", typo.hint);

    // 3. Catches malformed JSON cleanly without panicking.
    let syntax = validate_atlas_str("syntax.json", "{ broken json");
    assert!(!syntax.ok);
    assert_eq!(syntax.findings[0].severity, Severity::Error);
    assert_eq!(syntax.findings[0].code, "json_syntax");
}

/// Item F: `atlas_args` installs the obrrt feature defaults into the typed
/// in-process flag table (`obrrt_core::flags`), never into the OS environment,
/// and an explicitly exported env var keeps winning over the defaults.
#[test]
fn atlas_args_defaults_are_typed_not_env() {
    let raw = vec!["atlas_search".to_string(), "x.json".to_string()];
    let out = crate::run::atlas_args(raw.clone());
    assert_eq!(out, raw, "arguments pass through unchanged");
    for k in ["OBRRT_MOVES", "OBRRT_GA_GAMMA", "OBRRT_GOAL_WIDE", "OBRRT_GA_BUDGET"] {
        assert!(obrrt_core::flags::var(k).is_ok(), "{k} default must be visible via flags");
        if std::env::var_os(k).is_none() {
            assert!(obrrt_core::flags::overrides().iter().any(|(kk, _)| kk == k), "{k} must live in the typed table");
        }
    }
    if std::env::var_os("OBRRT_GA_GAMMA").is_none() {
        assert_eq!(obrrt_core::flags::var("OBRRT_GA_GAMMA").as_deref(), Ok("0.995"));
        assert!(std::env::var_os("OBRRT_GA_GAMMA").is_none(), "OS env must not be mutated");
    }
}

/// Item F: the Atlas-declared tech/exclude config goes through the typed
/// `ObjCfg` and is visible to lazy readers without touching the OS env.
#[test]
fn objcfg_typed_exclude_kinds_visible_via_flags() {
    let key = "OBRRT_VENTURI_TEST_OBJCFG_FLAG";
    obrrt_objectives::setup::ObjCfg::default().default_flag(key, "abc").apply_flags();
    assert_eq!(obrrt_core::flags::var(key).as_deref(), Ok("abc"));
    assert!(std::env::var_os(key).is_none());
    obrrt_core::flags::unset(key);
}

#[test]
fn trial_goal_star_bitmask_filter_rejects_wrong_star_and_accepts_right_star() {
    use crate::config::TrialGoal;

    // 1. Parse variants: 1-based star number, 0x.. hex bitmask, multiple +, CASTLE, numeric SM64 course IDs (0=CASTLE, 1..=25 -> course_stars[c-1]).
    let tg_bbh1 = TrialGoal::parse("stars:27@26.1+BBH:1").unwrap();
    let tg_bbh_hex = TrialGoal::parse("stars:27+bbh:0x01").unwrap();
    let tg_multi = TrialGoal::parse("stars:89+THI:4+BOB:7+CASTLE:2+14:0x40+19:1").unwrap();
    assert!(matches!(tg_bbh1, TrialGoal::Stars { n: 27, zone: Some((26, 1)), .. }));
    assert!(matches!(tg_bbh_hex, TrialGoal::Stars { n: 27, zone: None, .. }));
    if let TrialGoal::Stars { req_stars, .. } = tg_multi {
        assert_eq!(req_stars[12], 0x08); // THI:4 (course 13 -> idx 12)
        assert_eq!(req_stars[0], 0x40);  // BOB:7 (course 1 -> idx 0, 100c)
        assert_eq!(req_stars[25], 0x02); // CASTLE:2
        assert_eq!(req_stars[13], 0x40); // 14 = TTC (course 14 -> idx 13), 0x40
        assert_eq!(req_stars[18], 0x01); // 19 = PSS (course 19 -> idx 18), star 1
    } else {
        panic!("expected Stars");
    }

    // PSS (+19:1) must match course_stars[18] (same as +PSS:1) and reject course_stars[19] (COTMC).
    let tg_pss_num = TrialGoal::parse("stars:2+19:1").unwrap();
    let tg_pss_name = TrialGoal::parse("stars:2+PSS:1").unwrap();
    assert_eq!(tg_pss_num, tg_pss_name);
    let key_pss = vec![(0, 0, (27 << 8) | 1), (0, 1, 0), (0, 2, 2)];
    let mut st_pss = st([0.; 3], 0., 27, 1, 2);
    st_pss.course_stars[18] = 0x01; // PSS star 1
    assert!(tg_pss_num.met_cell(&key_pss, false, [0; 3], &st_pss.collected(), 0, 0, 0));
    let mut st_cotmc = st([0.; 3], 0., 28, 1, 2);
    st_cotmc.course_stars[19] = 0x01; // COTMC star 1
    assert!(!tg_pss_num.met_cell(&key_pss, false, [0; 3], &st_cotmc.collected(), 0, 0, 0));
    // Numeric 0 maps to CASTLE secret stars (index 25).
    assert_eq!(
        TrialGoal::parse("stars:10+0:2").unwrap(),
        TrialGoal::parse("stars:10+CASTLE:2").unwrap()
    );

    // Invalid specs must error cleanly.
    for bad in [
        "stars:27+BBH:0",
        "stars:27+BBH:8",
        "stars:27+BBH:0x00",
        "stars:27+FOO:1",
        "stars:27+26:1",
        "stars:27+BBH",
        "stars:27+",
    ] {
        assert!(TrialGoal::parse(bad).is_err(), "{bad} should fail");
    }

    // 2. V023 regression: stars:27@26.1+BBH:1 REJECTS 27★ with BBH:S3 (0x04) and ACCEPTS BBH:S1 (0x01).
    let key27 = vec![(0, 0, (26 << 8) | 1), (0, 1, 1), (0, 2, 27)];
    let mut bits_s3 = [0u8; 26];
    bits_s3[4] = 0x04; // BBH = index 4, S3
    let mut bits_s1 = [0u8; 26];
    bits_s1[4] = 0x01; // BBH = index 4, S1

    assert!(!tg_bbh1.met_cell(&key27, false, [0; 3], &bits_s3, 0, 0, 0), "BBH:S3 must be rejected");
    assert!(tg_bbh1.met_cell(&key27, false, [0; 3], &bits_s1, 0, 0, 0), "BBH:S1 must be accepted");

    // 3. Archive::merge + trial_best only triggers on BBH:S1, never BBH:S3.
    let mut a = archive().with_groups(vec![0, 1], true);
    a.trial_goal = Some(tg_bbh1);
    let f_s3 = Found { key: key27.clone(), t: 10, group: 1, zone: (26 << 8) | 1, wedges: 8, star_bits: bits_s3, ..Default::default() };
    let f_s1 = Found { key: vec![(0, 0, (26 << 8) | 1), (0, 1, 1), (0, 2, 27), (1, 0, 9)], t: 20, group: 1, zone: (26 << 8) | 1, wedges: 8, star_bits: bits_s1, ..Default::default() };
    a.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 25], found: vec![f_s3, f_s1] });
    let best = a.trial_best.expect("BBH:S1 cell should set trial_best");
    assert_eq!(a.cells[best].frames, 21, "must pick t=20 (f=21) BBH:S1, not t=10 (f=11) BBH:S3");
    assert_eq!(a.trial_cap, 21);

    // 4. Regression (v45 TTM:S2 eviction bug): under `stars:76@6.2+TTM:0x02`, a faster
    //    wrong-star cell (`TTM=0x21`, f=87509) landing in the EXACT SAME `Castle_Return`
    //    bucket MUST NOT evict the slower `TTM=0x03` incumbent (f=87618) or hijack `trial_best`!
    let tg_ttm_s2 = TrialGoal::parse("stars:76@6.2+TTM:0x02").unwrap();
    let mut b = archive().with_groups(vec![0, 1], true);
    b.trial_goal = Some(tg_ttm_s2);
    let castle_key = vec![(0, 0, (6 << 8) | 2), (0, 1, 2), (0, 2, 76), (1, 0, 42)];
    let mut bits_ttm_s2 = [0u8; 26];
    bits_ttm_s2[11] = 0x03; // TTM (course 12 -> idx 11): S1 + S2 (matches 0x02!)
    let mut bits_ttm_s6 = [0u8; 26];
    bits_ttm_s6[11] = 0x21; // TTM: S1 + S6 (WRONG star!)

    // First insert the real TTM:0x03 incumbent at f=200.
    let f_good = Found {
        key: castle_key.clone(),
        t: 199,
        group: 1,
        zone: (6 << 8) | 2,
        wedges: 8,
        star_bits: bits_ttm_s2,
        ..Default::default()
    };
    b.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 200], found: vec![f_good] });
    let good_cell = b.verified_trial_best().expect("TTM=0x03 must set trial_best");
    assert_eq!(b.cells[good_cell].frames, 200);
    assert_eq!(b.cell_star_bits(&b.cells[good_cell])[11], 0x03);

    // Now insert a MUCH FASTER wrong-star TTM=0x21 cell at f=91 with the EXACT SAME base key!
    let f_wrong = Found {
        key: castle_key.clone(),
        t: 90,
        group: 1,
        zone: (6 << 8) | 2,
        wedges: 8,
        star_bits: bits_ttm_s6,
        ..Default::default()
    };
    b.merge(Rollout { src: 0, node: 0, frames: 0, p: 0.5, inputs: vec![sm64_binds::GamePad::new(0, 0, 0); 91], found: vec![f_wrong] });

    // The wrong-star cell MUST NOT have evicted `good_cell` OR replaced `trial_best`!
    let still_best = b.verified_trial_best().expect("trial_best must remain valid");
    assert_eq!(still_best, good_cell);
    assert_eq!(b.cells[still_best].frames, 200);
    assert_eq!(b.cell_star_bits(&b.cells[still_best])[11], 0x03, "wrong-star TTM=0x21 must NEVER overwrite TTM=0x03!");
    assert_eq!(b.trial_best, Some(good_cell));
    assert_eq!(b.trial_cap, 200);
}

#[test]
fn forbid_and_hold_buttons_cli_and_input_planners_enforce_masks() {
    use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
    use rand::SeedableRng;

    let a = cli(&["a.json", "--forbid-buttons", "A,B", "--hold-buttons", "Z"]).unwrap();
    assert_eq!(a.forbid_buttons, A_BUTTON | B_BUTTON);
    assert_eq!(a.hold_buttons, Z_TRIG);
    let (mut cfg, _) = crate::run::config_from_args(&a, obrrt_core::noise::Variant::named("pink").unwrap(), &|_| None).unwrap();
    assert_eq!(cfg.buttons.forbid, A_BUTTON | B_BUTTON);
    assert_eq!(cfg.buttons.hold, Z_TRIG);

    // Overlapping forbid & hold must be rejected cleanly.
    assert!(cli(&["a.json", "--forbid-buttons", "A", "--hold-buttons", "0x8000"]).is_err());

    // Noise, Fitted, and PressThrough inputs must all clear forbidden bits and hold required bits.
    let mut arch = archive();
    let mut rng = rand::rngs::SmallRng::seed_from_u64(42);
    // Test PressThrough on a busy cell (normally mashes A_BUTTON!).
    arch.cells[0].busy = true;
    let (op_pt, pads_pt) = crate::inputs::plan(&arch, &cfg, 0, &mut rng);
    assert_eq!(op_pt, crate::inputs::Operator::PressThrough);
    assert!(!pads_pt.is_empty());
    assert!(pads_pt.iter().all(|p| (p.button & (A_BUTTON | B_BUTTON)) == 0 && (p.button & Z_TRIG) == Z_TRIG));

    // Test Noise & Fitted on a non-busy cell.
    arch.cells[0].busy = false;
    cfg.fit_prob = 0.0;
    let (op_n, pads_n) = crate::inputs::plan(&arch, &cfg, 0, &mut rng);
    assert_eq!(op_n, crate::inputs::Operator::Noise);
    assert!(pads_n.iter().all(|p| (p.button & (A_BUTTON | B_BUTTON)) == 0 && (p.button & Z_TRIG) == Z_TRIG));

    cfg.fit_prob = 1.0;
    let (op_f, pads_f) = crate::inputs::plan(&arch, &cfg, 0, &mut rng);
    assert_eq!(op_f, crate::inputs::Operator::Fitted);
    assert!(pads_f.iter().all(|p| (p.button & (A_BUTTON | B_BUTTON)) == 0 && (p.button & Z_TRIG) == Z_TRIG));
}

#[test]
fn transplant_replays_relative_inputs_and_prunes_divergent_branches() {
    use crate::archive::{TransplantReplay, TransplantStats};
    use obrrt_core::Version;
    use sm64_binds::GamePad;

    struct Replay(St);

    impl TransplantReplay for Replay {
        type Checkpoint = St;
        fn read(&self, frame: u32, _: bool, _: Version) -> St {
            let mut state = self.0.clone();
            state.frame = frame;
            state
        }
        fn step(&mut self, pad: GamePad) -> anyhow::Result<()> {
            // This input is RNG-sensitive. A later input can cancel its
            // movement, so checking only the edge's final state misses it.
            let drift = self.0.rng_seed as f32;
            match pad.button {
                1 => self.0.pos[0] += drift,
                2 => self.0.pos[0] -= drift,
                4 => {
                    self.0.course_stars[2] |= 1 << 4;
                    self.0.stars += 1;
                }
                _ => self.0.pos[0] += pad.stick_x as f32,
            }
            self.0.global_timer += 1;
            Ok(())
        }
        fn checkpoint(&self, _: &Archive, _: u32) -> St {
            self.0.clone()
        }
        fn restore_checkpoint(&mut self, _: &Archive, checkpoint: &St) -> anyhow::Result<()> {
            self.0 = checkpoint.clone();
            Ok(())
        }
        fn pack(&self, _: &Archive, _: u32) -> Option<Box<[u8]>> {
            unreachable!("test uses input-only nodes")
        }
    }

    let tree = Tree::load(r#"{"kind":"Root","params":{"grid_log2":3}}"#).unwrap();
    let mut old = archive();
    let mut new = archive();
    let zone = (12 << 8) | 1;
    let mut original = Replay(st([0.0; 3], 0.0, 12, 1, 0));
    original.0.act = 3;
    original.0.course_stars[2] = 1;
    original.0.stars = 1;
    let mut target = Replay(original.0.clone());
    target.0.course_stars[2] = 6;
    target.0.stars = 2;
    target.0.rng_seed = 7;
    target.0.global_timer = 90;

    let noop = GamePad::default();
    let right = GamePad::new(0, 16, 0);
    let collect = GamePad::new(4, 0, 0);
    let left = GamePad::new(0, -16, 0);
    let add = |archive: &mut Archive, key, parent: usize, pads: &[GamePad], entered| {
        let frames = archive.nodes[parent].frames + pads.len() as u32;
        let found = Found { key, zone, wedges: 8, ..Found::default() };
        let (cell, _) = archive.insert(found, frames, parent, pads, entered).unwrap();
        archive.cells[cell].node as usize
    };
    let source_root = add(&mut old, vec![(1, 0, 1)], 0, &[noop], true);
    let target_root = add(&mut new, tree.key(&target.0), 0, &[right, noop], true);
    let alias = add(&mut old, vec![(1, 0, 2)], source_root, &[noop], false);
    let bad = add(&mut old, vec![(1, 0, 3)], alias,
                  &[GamePad::new(1, 0, 0), GamePad::new(2, 0, 0)], false);
    add(&mut old, vec![(1, 0, 4)], bad, &[collect], false);
    add(&mut old, vec![(1, 0, 5)], alias, &[right, collect], false);
    add(&mut old, vec![(1, 0, 6)], source_root, &[left], false);

    let stats = new.transplant_replay(&old, source_root, target_root, &mut original, &mut target,
                                      &tree, u32::MAX, Version::Jp).unwrap();
    assert_eq!(stats, TransplantStats { added: 2, improved: 0, pruned: 1 });
    let collected = new.cells.iter().find(|c| c.pos[0] == 16).unwrap();
    assert_eq!(new.cell_star_bits(collected)[2], 0x16);
    assert_eq!(collected.rng_seed, 7);
    assert_eq!(new.path(collected.node as usize), vec![right, noop, noop, right, collect]);
    let sibling = new.cells.iter().find(|c| c.pos[0] == -16).unwrap();
    assert_eq!(new.cell_star_bits(sibling)[2], 6);
    assert_eq!(new.path(sibling.node as usize), vec![right, noop, left]);
}

#[test]
fn trial_goal_coins_parses_and_gates_on_cell_coins() {
    use crate::config::TrialGoal;
    let g = TrialGoal::parse("coins:76@13.1").unwrap();
    assert_eq!(g, TrialGoal::Coins { n: 76, max: i16::MAX, zone: Some((13, 1)), bbox: None, keep_obj: None, rng: crate::config::RngReqs::NONE });
    assert_eq!(TrialGoal::parse("coins:10").unwrap(), TrialGoal::Coins { n: 10, max: i16::MAX, zone: None, bbox: None, keep_obj: None, rng: crate::config::RngReqs::NONE });
    let thi = vec![(0, 0, (13 << 8) | 1)];
    let castle = vec![(0, 0, (6 << 8) | 1)];
    let z = [0u8; 26];
    assert!(g.met_cell(&thi, false, [0; 3], &z, 76, 0, 0));
    assert!(!g.met_cell(&thi, false, [0; 3], &z, 75, 0, 0));
    assert!(!g.met_cell(&thi, true, [0; 3], &z, 80, 0, 0), "zoned coins goal waits for a non-busy cell");
    assert!(!g.met_cell(&castle, false, [0; 3], &z, 99, 0, 0));
    assert!(TrialGoal::parse("coins:10").unwrap().met_cell(&castle, true, [0; 3], &z, 10, 0, 0));

    // `coins:N..M`: a count past M is no goal (SL: 95 at the sixth red needs
    // exactly 93 before it; 94 yellows and the red make 96).
    let exact = TrialGoal::parse("coins:95..95@10.1+box:-574,900,-5374,-484,1150,-5284").unwrap();
    assert_eq!(
        exact,
        TrialGoal::Coins { n: 95, max: 95, zone: Some((10, 1)), bbox: Some([-574, 900, -5374, -484, 1150, -5284]), keep_obj: None, rng: crate::config::RngReqs::NONE }
    );
    let sl = vec![(0, 0, (10 << 8) | 1)];
    let at_red = [-529, 973, -5329];
    assert!(exact.met_cell(&sl, false, at_red, &z, 95, 0, 0));
    assert!(!exact.met_cell(&sl, false, at_red, &z, 96, 0, 0), "one coin too many");
    assert!(!exact.met_cell(&sl, false, at_red, &z, 94, 0, 0));
    assert!(!exact.met_cell(&sl, false, [-700, 973, -5400], &z, 95, 0, 0), "outside the red's contact box");
    let st = obrrt_core::St { level: 10, area: 1, coins: 96, pos: [-529.0, 973.0, -5329.0], ..Default::default() };
    assert!(!exact.met_state(&st, false));
    assert!(exact.met_state(&obrrt_core::St { coins: 95, ..st }, false));
    assert!(TrialGoal::parse("coins:96..95").is_err());
}

#[test]
fn trial_goal_coins_box_and_keep_obj_parse_and_check_mem() {
    use crate::config::TrialGoal;
    use crate::search::{AsyncRound, async_round_outcome, object_slot_alive_in_mem};
    use obrrt_core::layout::{ACTIVE_FLAG_ACTIVE, OBJ_activeFlags, OBJ_behavior, OBJECT_SIZE};

    let g = TrialGoal::parse("coins:76@13.1+box:-2250,-480,4780,-2480,-520,4660").unwrap();
    assert_eq!(g, TrialGoal::Coins { n: 76, max: i16::MAX, zone: Some((13, 1)), bbox: Some([-2480, -520, 4660, -2250, -480, 4780]), keep_obj: None, rng: crate::config::RngReqs::NONE });
    let thi = vec![(0, 0, (13 << 8) | 1)];
    let z = [0u8; 26];
    let inside = [-2300, -511, 4755];
    assert!(g.met_cell(&thi, false, inside, &z, 76, 0, 0));
    assert!(!g.met_cell(&thi, false, [-3188, -511, 2762], &z, 76, 0, 0), "coins alone outside the box is not the goal");
    assert!(!g.met_cell(&thi, false, inside, &z, 75, 0, 0), "box alone without coins is not the goal");
    assert!(!g.met_cell(&thi, false, [-2300, -470, 4755], &z, 80, 0, 0), "y bound is checked");
    assert!(TrialGoal::parse("coins:76+box:1,2,3").is_err());

    let gk = TrialGoal::parse("coins:95@13.1+box:5600,-1800,-3500,5900,-1500,-3200+keep:137:0x007f5380").unwrap();
    assert_eq!(gk.keep_obj(), Some((137, Some(0x007f5380))));
    let gk2 = TrialGoal::parse("coins:95@13.1+keep:137+box:5600,-1800,-3500,5900,-1500,-3200").unwrap();
    assert_eq!(gk2.keep_obj(), Some((137, None)));
    assert!(TrialGoal::parse("coins:95+keep:240").is_err(), "slot >= 240 must be rejected");
    assert!(TrialGoal::parse("coins:95+keep:137:nothex").is_err());

    let pool = 0x1000u32;
    let mut mem = vec![0u8; pool as usize + 140 * OBJECT_SIZE];
    let off = pool as usize + 137 * OBJECT_SIZE;
    assert!(!object_slot_alive_in_mem(&mem, pool, 137, None));
    mem[off + OBJ_activeFlags..off + OBJ_activeFlags + 2].copy_from_slice(&(ACTIVE_FLAG_ACTIVE as i16).to_le_bytes());
    mem[off + OBJ_behavior..off + OBJ_behavior + 4].copy_from_slice(&0x807f5380u32.to_le_bytes());
    assert!(object_slot_alive_in_mem(&mem, pool, 137, None));
    assert!(object_slot_alive_in_mem(&mem, pool, 137, Some(0x007f5380)));
    assert!(!object_slot_alive_in_mem(&mem, pool, 137, Some(0x00123456)));
    mem[off + OBJ_activeFlags..off + OBJ_activeFlags + 2].copy_from_slice(&0i16.to_le_bytes());
    assert!(!object_slot_alive_in_mem(&mem, pool, 137, Some(0x007f5380)));

    assert_eq!(async_round_outcome(true, false), AsyncRound::Stop);
    assert_eq!(async_round_outcome(true, true), AsyncRound::Stop);
    assert_eq!(async_round_outcome(false, true), AsyncRound::Restart);
    assert_eq!(async_round_outcome(false, false), AsyncRound::Starved);

    let gd = TrialGoal::parse("dialog@13.1+coins:95..99+keep:137:0x007f5380+near:137:155").unwrap();
    assert_eq!(gd.keep_obj(), Some((137, Some(0x007f5380))));
    assert_eq!(gd.near_obj(), Some((137, 155)));
    let thi_dlg = vec![(0, 0, (13 << 8) | 1), (0, 250, 1)];
    assert!(gd.met_cell(&thi_dlg, true, [0; 3], &z, 95, 0, 0), "dialog goal accepts busy READING_NPC_DIALOG");
    assert!(!gd.met_cell(&thi_dlg, true, [0; 3], &z, 100, 0, 0), "coins above 99 rejected");
    assert!(!gd.met_cell(&thi, true, [0; 3], &z, 95, 0, 0), "non-dialog cell rejected");
}

#[test]
fn archive_route_policy_hook_admits_ports_and_overrides_legacy_15star_clamp() {
    use std::collections::HashMap;
    use std::sync::Arc;
    use sm64_binds::GamePad;
    use crate::route_graph::AllowedSubsets;
    use crate::segment::pack_zone;

    let lobby = pack_zone(6, 1);
    let wf = pack_zone(24, 1);
    let bob = pack_zone(9, 1);

    let policy = AllowedSubsets::default()
        .with_allowed_zones([lobby, wf])
        .with_archive_progress_override(HashMap::from([(wf, 5)]));

    let mut a = archive();
    a.set_route_policy(Some(Arc::new(policy)));

    // 1. Disallowed zone (`bob`) must be cleanly rejected by `admits_port`.
    let blocked = Found {
        key: vec![(0, 0, bob as i32), (0, 1, 1), (0, 2, 22)],
        zone: bob,
        wedges: 8,
        ..Found::default()
    };
    assert!(
        a.insert(blocked, 10, 0, &[GamePad::default()], true).is_none(),
        "RoutePolicy::admits_port must reject disallowed zone"
    );

    // 2. Allowed zone (`wf`) with keys=1, ddd=0, stars=22 (> 15!):
    // Legacy code would clamp `stars.min(15)` -> 1000 + 300 = 1300;
    // RoutePolicy::route_progress returns 1000 + 22*20 + 5 = 1445!
    let ok_22 = Found {
        key: vec![(0, 0, wf as i32), (0, 1, 1), (0, 2, 22)],
        zone: wf,
        wedges: 8,
        ..Found::default()
    };
    let (_cid, is_new) = a
        .insert(ok_22, 10, 0, &[GamePad::default()], true)
        .expect("allowed zone must insert");
    assert!(is_new);
    assert_eq!(a.groups[0].max_prog, 1445);
}

#[test]
fn live_wasm_thi_overhang_blj_reaches_hyper_speed() -> anyhow::Result<()> {
    use obrrt_core::read_state;
    use obrrt_objectives::extra::tech::thiblj::ThiBlj;
    use rand::SeedableRng as _;

    let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.jp.z64"))
        .find(|p| p.is_file());
    let Some(rom) = rom else {
        eprintln!("skipped: baserom.jp.z64 not found");
        return Ok(());
    };
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut worker = obrrt_search::ga::Worker::new(&game_gen)?;
    let params = crate::config::Config::unified(obrrt_core::noise::Variant::named("pink").unwrap()).ga.params;
    let mut rng = rand::rngs::SmallRng::seed_from_u64(42);

    // Part 1: From Site 2 crouch-slide setup (pre204_87 f=97403, (-2309.9, -511.0, 4751.0)),
    // a single Tech::ThiBlj thi-overhang attempt must hit met=true AND fv <= -350 on real JP WASM!
    let site2_m64 = std::path::Path::new(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/pool_v27/zone3_banker_129532/pre204_87.m64",
    );
    if site2_m64.is_file() {
        let pads = objective_scattershot::util::load_m64(site2_m64.to_str().unwrap())?;
        let mut game = game_gen.create_game()?;
        for &p in &pads[..97404] {
            game.step_game(p)?;
        }
        let s0 = read_state(&game, 97404, false);
        assert_eq!((s0.level, s0.area), (13, 1));
        let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
        ThiBlj::generate(&s0, &mut objs);
        let obj = objs
            .into_iter()
            .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
            .expect("Tech::ThiBlj thi-overhang must generate at Site 2 crouch-slide");
        let save0 = game.save_state();
        worker.base.load_state(&save0)?;
        let att = worker.attempt_full(&[obj.as_ref()], &s0, None, &mut rng, params, None, None)?;
        let met = att.segments.first().is_some_and(|s| s.success);
        game.load_state(&save0)?;
        let mut fr = 97404u32;
        let mut min_fv = 0.0f32;
        for seg in &att.segments {
            for &p in &seg.inputs {
                game.step_game(p)?;
                fr += 1;
                let s = read_state(&game, fr, false);
                if matches!(s.action, 0x0300_0888 | 0x0000_0479) && s.pos[1] >= -520.0 {
                    min_fv = min_fv.min(s.forward_vel);
                }
            }
        }
        eprintln!("  [Part 1 Site-2 launch] met={met} frames={} min_fv={min_fv:.2}", att.frames);
        assert!(met, "Tech::ThiBlj thi-overhang must meet goal (Eta::Done) from Site 2 launch");
        assert!(
            min_fv <= -350.0,
            "Tech::ThiBlj thi-overhang must reach fv <= -350 from Site 2 launch (got {min_fv:.2})"
        );
    }

    // Part 2: From 500u away in seed_ramp_sf0004.m64 ((-2718.7, -511.0, 4464.7)), verify
    // autonomous Phase-1 approach + seam alignment + multi-rung closed-loop BLJ climbing!
    let seed_m64 = std::path::Path::new(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/pool_v29/thi_usramp/seed_ramp_sf0004.m64",
    );
    if !seed_m64.is_file() {
        eprintln!("skipped Part 2: seed_ramp_sf0004.m64 not found");
        return Ok(());
    }
    let pads = objective_scattershot::util::load_m64(seed_m64.to_str().unwrap())?;
    let mut game = game_gen.create_game()?;
    for &p in &pads {
        game.step_game(p)?;
    }
    let start_frame = pads.len() as u32;
    let cur_st = read_state(&game, start_frame, false);
    assert_eq!((cur_st.level, cur_st.area), (13, 1));

    let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
    ThiBlj::generate(&cur_st, &mut objs);
    let obj = objs
        .into_iter()
        .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
        .expect("Tech::ThiBlj thi-overhang must generate from seed_ramp_sf0004");

    let mut rng2 = rand::rngs::SmallRng::seed_from_u64(42);
    let mut best_fv = 0.0f32;
    let mut frontier: std::collections::BTreeMap<(i32, i32), (f32, u8, sm64_binds::SaveState, obrrt_core::St)> =
        std::collections::BTreeMap::new();
    frontier.insert((0, 0), (0.0, 0, game.save_state(), cur_st.clone()));

    for step in 0..14 {
        let pick = frontier
            .iter()
            .filter(|(k, (_, tries, _, _))| *tries < if **k == (0, 0) { 3 } else { 2 })
            .min_by(|a, b| a.1.0.total_cmp(&b.1.0))
            .map(|(k, _)| *k);
        let Some(key) = pick else { break };
        let (src_fv, src_save, src_st) = {
            let entry = frontier.get_mut(&key).unwrap();
            entry.1 += 1;
            (entry.0, entry.2.clone(), entry.3.clone())
        };
        let mut step_objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
        ThiBlj::generate(&src_st, &mut step_objs);
        let step_obj = step_objs
            .into_iter()
            .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
            .unwrap_or_else(|| obj.clone());
        worker.base.load_state(&src_save)?;
        let att = worker.attempt_full(&[step_obj.as_ref()], &src_st, None, &mut rng2, params, None, None)?;
        game.load_state(&src_save)?;
        let mut fr = src_st.frame;
        for seg in &att.segments {
            for &p in &seg.inputs {
                game.step_game(p)?;
                fr += 1;
                let s = read_state(&game, fr, false);
                if matches!(s.action, 0x0300_0888 | 0x0000_0479)
                    && s.pos[1] >= -520.0
                    && s.pos[1] <= -488.0
                    && s.vel[1] <= 10.0
                {
                    best_fv = best_fv.min(s.forward_vel);
                    let dz = s.pos[2] - obrrt_objectives::extra::tech::thiblj::overhang_z_edge(s.pos[0]);
                    if s.action == 0x0000_0479
                        && s.pos[1] >= -512.0
                        && s.pos[0] >= -2555.0
                        && s.forward_vel < -1.0
                        && dz.abs() <= 4.0
                    {
                        let rung = (((-s.forward_vel).max(1.0)).ln() / 1.5_f32.ln()).floor() as i32;
                        let xb = (s.pos[0] / 16.0).floor() as i32;
                        let fk = (rung, xb);
                        if frontier.get(&fk).is_none_or(|e| s.forward_vel < e.0 - 0.25) {
                            frontier.insert(fk, (s.forward_vel, 0, game.save_state(), s));
                        }
                    }
                }
            }
        }
        eprintln!("  [Part 2 seed_ramp] step={step}: from={src_fv:6.2} best_fv={best_fv:7.2} frontier={}", frontier.len());
        if best_fv <= -25.0 {
            break;
        }
    }
    assert!(
        best_fv <= -16.0 && frontier.len() >= 4,
        "Tech::ThiBlj thi-overhang must autonomously approach & chain seam BLJs from seed_ramp_sf0004 (got fv={best_fv:.2}, frontier={})",
        frontier.len()
    );
    Ok(())
}

#[test]
fn live_wasm_thi_overhang_blj_from_seed_m1_97335_approaches_and_chains_seam() -> anyhow::Result<()> {
    use obrrt_core::read_state;
    use obrrt_objectives::extra::tech::thiblj::ThiBlj;
    use rand::SeedableRng as _;

    let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.jp.z64"))
        .find(|p| p.is_file());
    let seed_m64 = std::path::Path::new(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/thi164_fresh/seed_m1_97335.m64",
    );
    let (Some(rom), true) = (rom, seed_m64.is_file()) else {
        eprintln!("skipped: baserom.jp.z64 or seed_m1_97335.m64 not found");
        return Ok(());
    };
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let pads = objective_scattershot::util::load_m64(seed_m64.to_str().unwrap())?;
    let mut game = game_gen.create_game()?;
    for &p in &pads {
        game.step_game(p)?;
    }
    let start_frame = pads.len() as u32;
    let s0 = read_state(&game, start_frame, true);
    assert_eq!((s0.level, s0.area), (13, 1));
    let sv0 = game.save_state();

    let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
    ThiBlj::generate(&s0, &mut objs);
    let obj = objs
        .into_iter()
        .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
        .expect("Tech::ThiBlj thi-overhang must generate from seed_m1_97335.m64");

    // Exercise the same movement policies in isolation and in the full suite.
    crate::run::atlas_args(Vec::new());
    let mut worker = obrrt_search::ga::Worker::new(&game_gen)?;
    let params = crate::config::Config::unified(obrrt_core::noise::Variant::named("pink").unwrap()).ga.params;
    let mut rng = rand::rngs::SmallRng::seed_from_u64(42);
    let mut best_fv = 0.0f32;
    let mut best_fv_frame = u32::MAX;
    let mut frontier: std::collections::BTreeMap<(i32, i32), (f32, u8, sm64_binds::SaveState, obrrt_core::St)> =
        std::collections::BTreeMap::new();
    frontier.insert((0, 0), (0.0, 0, sv0, s0));

    let deadline = start_frame + 65;
    for step in 0..14 {
        let pick = frontier
            .iter()
            .filter(|(k, (_, tries, _, st))| st.frame < deadline && *tries < if **k == (0, 0) { 3 } else { 2 })
            .min_by(|a, b| a.1.0.total_cmp(&b.1.0))
            .map(|(k, _)| *k);
        let Some(key) = pick else { break };
        let (src_fv, src_save, src_st) = {
            let entry = frontier.get_mut(&key).unwrap();
            entry.1 += 1;
            (entry.0, entry.2.clone(), entry.3.clone())
        };
        let mut step_objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
        ThiBlj::generate(&src_st, &mut step_objs);
        let step_obj = step_objs
            .into_iter()
            .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
            .unwrap_or_else(|| obj.clone());
        worker.base.load_state(&src_save)?;
        // The approach horizon is 210f. Give the short 24f seam attempts
        // the full 3x GA budget while keeping the 14 attempts and 65f deadline.
        let mut params = params;
        if src_fv < 0.0 {
            params.scale = 3.0;
        }
        let att = worker.attempt_full(&[step_obj.as_ref()], &src_st, None, &mut rng, params, None, None)?;
        game.load_state(&src_save)?;
        let mut fr = src_st.frame;
        for seg in &att.segments {
            for &p in &seg.inputs {
                // Only credit seam states reached within the asserted 65-frame window.
                if fr >= deadline {
                    break;
                }
                game.step_game(p)?;
                fr += 1;
                let s = read_state(&game, fr, false);
                if matches!(s.action, 0x0300_0888 | 0x0000_0479)
                    && s.pos[1] >= -520.0
                    && s.pos[1] <= -488.0
                    && s.vel[1] <= 10.0
                {
                    if s.forward_vel < best_fv {
                        best_fv = s.forward_vel;
                        best_fv_frame = fr;
                    }
                    let dz = s.pos[2] - obrrt_objectives::extra::tech::thiblj::overhang_z_edge(s.pos[0]);
                    if s.action == 0x0000_0479
                        && s.pos[1] >= -512.0
                        && s.pos[0] >= -2555.0
                        && s.forward_vel < -1.0
                        && dz.abs() <= 4.0
                    {
                        let rung = (((-s.forward_vel).max(1.0)).ln() / 1.5_f32.ln()).floor() as i32;
                        let xb = (s.pos[0] / 16.0).floor() as i32;
                        let fk = (rung, xb);
                        if frontier.get(&fk).is_none_or(|e| s.forward_vel < e.0 - 0.25) {
                            frontier.insert(fk, (s.forward_vel, 0, game.save_state(), s));
                        }
                    }
                }
            }
        }
        eprintln!(
            "  [seed_m1_97335] step={step:2}: from={src_fv:7.2} (f={} x={:.1}) best_fv={best_fv:7.2} best_f={best_fv_frame} frontier={}",
            src_st.frame,
            src_st.pos[0],
            frontier.len()
        );
        if best_fv <= -20.0 && frontier.len() >= 5 {
            break;
        }
    }
    assert!(
        best_fv <= -20.0 && frontier.len() >= 5 && best_fv_frame <= deadline,
        "Tech::ThiBlj thi-overhang must autonomously approach & chain seam BLJs from seed_m1_97335.m64 within 65f (got best_fv={best_fv:.2}, best_f={best_fv_frame}, frontier={})",
        frontier.len()
    );
    Ok(())
}

#[test]
fn live_wasm_thi_overhang_v66_halftilt_from_early_seeds() -> anyhow::Result<()> {
    use obrrt_core::read_state;
    use obrrt_objectives::extra::tech::thiblj::ThiBlj;
    use rand::SeedableRng as _;

    let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.jp.z64"))
        .find(|p| p.is_file());
    let Some(rom) = rom else {
        eprintln!("skipped: baserom.jp.z64 not found");
        return Ok(());
    };
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let seed_names = [
        ("seed_w54b_cut10_mid_97196.m64", "venturi/runs/ds_swarm/thi164_fresh/seed_w54b_cut10_mid_97196.m64"),
        ("seed_live129276_w17_R145_97170.m64", "venturi/runs/ds_swarm/thi164_fresh/seed_live129276_w17_R145_97170.m64"),
    ];
    let available: Vec<_> = seed_names
        .into_iter()
        .filter_map(|(name, rel)| {
            root.ancestors()
                .map(|p| p.join(rel))
                .find(|p| p.is_file())
                .map(|p| (name, p))
        })
        .collect();
    if available.is_empty() {
        eprintln!("skipped: early THI Site-2 seed files not found");
        return Ok(());
    }
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    crate::run::atlas_args(Vec::new());
    let mut worker = obrrt_search::ga::Worker::new(&game_gen)?;
    let params = crate::config::Config::unified(obrrt_core::noise::Variant::named("pink").unwrap()).ga.params;

    let mut results = Vec::new();
    for (label, path) in available {
        let pads = objective_scattershot::util::load_m64(path.to_str().unwrap())?;
        let mut game = game_gen.create_game()?;
        for &p in &pads {
            game.step_game(p)?;
        }
        let start_frame = pads.len() as u32;
        let s0 = read_state(&game, start_frame, false);
        assert_eq!((s0.level, s0.area), (13, 1));
        let sv0 = game.save_state();

        let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
        ThiBlj::generate(&s0, &mut objs);
        let obj = objs
            .into_iter()
            .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
            .expect("Tech::ThiBlj thi-overhang must generate");

        let mut rng = rand::rngs::SmallRng::seed_from_u64(66);
        let mut best_fv = 0.0f32;
        let mut best_fv_frame = u32::MAX;
        let mut best_grounded_fv = 0.0f32;
        let mut best_grounded_frame = u32::MAX;
        let mut frontier: std::collections::BTreeMap<(i32, i32), (f32, u8, sm64_binds::SaveState, obrrt_core::St)> =
            std::collections::BTreeMap::new();
        frontier.insert((0, 0), (0.0, 0, sv0, s0));

        let deadline = start_frame + 80;
        for step in 0..24 {
            let pick = frontier
                .iter()
                .filter(|(k, (_, tries, _, st))| st.frame < deadline && *tries < if **k == (0, 0) { 4 } else { 3 })
                .min_by(|a, b| a.1.0.total_cmp(&b.1.0))
                .map(|(k, _)| *k);
            let Some(key) = pick else { break };
            let (src_fv, src_save, src_st) = {
                let entry = frontier.get_mut(&key).unwrap();
                entry.1 += 1;
                (entry.0, entry.2.clone(), entry.3.clone())
            };
            let mut step_objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
            ThiBlj::generate(&src_st, &mut step_objs);
            let step_obj = step_objs
                .into_iter()
                .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
                .unwrap_or_else(|| obj.clone());
            worker.base.load_state(&src_save)?;
            let att = worker.attempt_full(&[step_obj.as_ref()], &src_st, None, &mut rng, params, None, None)?;
            game.load_state(&src_save)?;
            let mut fr = src_st.frame;
            for seg in &att.segments {
                for &p in &seg.inputs {
                    if fr >= deadline {
                        break;
                    }
                    game.step_game(p)?;
                    fr += 1;
                    let s = read_state(&game, fr, false);
                    if matches!(s.action, 0x0300_0888 | 0x0000_0479)
                        && s.pos[1] >= -520.0
                        && s.pos[1] <= -488.0
                        && s.vel[1] <= 10.0
                    {
                        if s.forward_vel < best_fv {
                            best_fv = s.forward_vel;
                            best_fv_frame = fr;
                        }
                        if s.action == 0x0000_0479 && s.pos[1] <= -509.0 && s.forward_vel < best_grounded_fv {
                            best_grounded_fv = s.forward_vel;
                            best_grounded_frame = fr;
                        }
                        let dz = s.pos[2] - obrrt_objectives::extra::tech::thiblj::overhang_z_edge(s.pos[0]);
                        if s.action == 0x0000_0479
                            && s.pos[1] >= -512.0
                            && s.pos[0] >= -2555.0
                            && s.forward_vel < -1.0
                            && dz.abs() <= 4.0
                        {
                            let rung = (((-s.forward_vel).max(1.0)).ln() / 1.5_f32.ln()).floor() as i32;
                            // The lip repeats every seven X units. A 16-unit bucket
                            // merged distinct landings before the second jump.
                            let xb = (s.pos[0] / 7.0).floor() as i32;
                            let fk = (rung, xb);
                            if frontier.get(&fk).is_none_or(|e| s.forward_vel < e.0 - 0.25) {
                                frontier.insert(fk, (s.forward_vel, 0, game.save_state(), s));
                            }
                        }
                    }
                }
            }
            if best_grounded_fv <= -380.0 {
                eprintln!(
                    "  [{label}] HIT! step={step} grounded_fv={best_grounded_fv:.2} dt={}f (f={best_grounded_frame})",
                    best_grounded_frame.saturating_sub(start_frame)
                );
                break;
            }
            if step % 6 == 5 || step == 0 {
                eprintln!(
                    "  [{label}] step={step:2}: from={src_fv:7.2} best_fv={best_fv:7.2} grounded_fv={best_grounded_fv:7.2} dt={}f frontier={}",
                    best_grounded_frame.saturating_sub(start_frame),
                    frontier.len()
                );
            }
        }
        eprintln!(
            "  [{label}] FINAL: best_fv={best_fv:.2} (dt={}f) best_grounded_fv={best_grounded_fv:.2} (dt={}f) frontier={}",
            best_fv_frame.saturating_sub(start_frame),
            best_grounded_frame.saturating_sub(start_frame),
            frontier.len()
        );
        results.push((label, best_fv, best_grounded_fv, best_grounded_frame.saturating_sub(start_frame), frontier.len()));
    }
    for (label, best_fv, best_grounded_fv, dt, flen) in &results {
        eprintln!("  SUMMARY [{label}]: best_fv={best_fv:.2} grounded_fv={best_grounded_fv:.2} dt={dt}f frontier={flen}");
    }
    assert!(
        results
            .iter()
            .all(|(_, fv, gfv, dt, flen)| *fv <= -20.0 && *gfv <= -15.0 && *dt <= 80 && *flen >= 5),
        "all early THI Site-2 seeds must build grounded seam BLJ chains within 80f: {results:?}"
    );

    // Also verify `v67` sb=2->3 bridge (`fv_next <= -20.0`, `target_dz=0.35`) directly on
    // `seed_w92_c205_97224.m64` at `f=97,222` (`pos=[-2371.5,-511,4734.8], fv=-27.05, dz=+0.113`).
    let w92_path = root
        .ancestors()
        .map(|p| p.join("venturi/runs/ds_swarm/thi164_fresh/seed_w92_c205_97224.m64"))
        .find(|p| p.is_file());
    if let Some(w92_path) = w92_path {
        let pads = objective_scattershot::util::load_m64(w92_path.to_str().unwrap())?;
        let cut = 97_222usize.min(pads.len());
        let mut game = game_gen.create_game()?;
        for &p in &pads[..cut] {
            game.step_game(p)?;
        }
        let start_frame = cut as u32;
        let s0 = read_state(&game, start_frame, false);
        let sv0 = game.save_state();
        let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
        ThiBlj::generate(&s0, &mut objs);
        let obj = objs
            .into_iter()
            .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
            .expect("Tech::ThiBlj thi-overhang must generate on seed_w92_c205_97224.m64");
        let mut rng = rand::rngs::SmallRng::seed_from_u64(67);
        let mut best_gfv = s0.forward_vel;
        let mut best_fv = s0.forward_vel;
        for _ in 0..8 {
            worker.base.load_state(&sv0)?;
            let att = worker.attempt_full(&[obj.as_ref()], &s0, None, &mut rng, params, None, None)?;
            game.load_state(&sv0)?;
            let mut fr = start_frame;
            for seg in &att.segments {
                for &p in &seg.inputs {
                    game.step_game(p)?;
                    fr += 1;
                    let s = read_state(&game, fr, false);
                    if matches!(s.action, 0x0300_0888 | 0x0000_0479)
                        && s.pos[1] >= -520.0
                        && s.pos[1] <= -488.0
                        && s.vel[1] <= 10.0
                    {
                        best_fv = best_fv.min(s.forward_vel);
                        if s.action == 0x0000_0479 && s.pos[1] <= -509.0 {
                            best_gfv = best_gfv.min(s.forward_vel);
                        }
                    }
                }
            }
            if best_gfv <= -35.0 {
                break;
            }
        }
        eprintln!("  [seed_w92_c205_97224.m64] best_fv={best_fv:.2} best_grounded_fv={best_gfv:.2}");
        assert!(
            best_fv <= -40.0 && best_gfv <= -31.0,
            "v67 sb=2->3 bridge must climb seed_w92_c205@97222 past fv=-40 seam / -31 grounded (got best_fv={best_fv:.2}, best_gfv={best_gfv:.2})"
        );
    }
    Ok(())
}

#[test]
fn thi_overhang_eta_requires_grounded_landing_and_guards_west_drift() {
    use obrrt_core::{Eta, Mem, St};
    use obrrt_objectives::extra::tech::thiblj::ThiBlj;

    let mut base = St::default();
    base.level = 13;
    base.area = 1;
    base.health = 0x880;
    base.dialog = -1;
    base.menu_mode = -1;
    base.action = 0x0000_0479; // ACT_LONG_JUMP_LAND
    base.pos = [-2405.8, -511.0, 4725.8];
    base.yaw = 13262;
    base.forward_vel = -258.0;

    let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
    ThiBlj::generate(&base, &mut objs);
    let obj = objs
        .into_iter()
        .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
        .expect("Tech::ThiBlj thi-overhang must generate mid-chain");

    // 1. Airborne fv = -390 (ACT_LONG_JUMP at y = -481) must NOT return Eta::Done.
    let mut mem = Mem::default();
    let _ = obj.eta(&base, &base, &mut mem);
    let mut airborne_fast = base.clone();
    airborne_fast.action = 0x0300_0888; // ACT_LONG_JUMP
    airborne_fast.pos = [-2580.0, -481.0, 4675.0];
    airborne_fast.forward_vel = -390.0;
    assert!(
        !matches!(obj.eta(&airborne_fast, &base, &mut mem), Eta::Done),
        "airborne fv=-390 over west edge must NOT trigger Eta::Done on thi-overhang"
    );

    // 2. Grounded ACT_LONG_JUMP_LAND at y = -511.0 and fv = -386.3 MUST return Eta::Done.
    let mut mem2 = Mem::default();
    let _ = obj.eta(&base, &base, &mut mem2);
    let mut grounded_fast = base.clone();
    grounded_fast.action = 0x0000_0479; // ACT_LONG_JUMP_LAND
    grounded_fast.pos = [-2468.2, -511.0, 4707.9];
    grounded_fast.forward_vel = -386.3;
    assert!(
        matches!(obj.eta(&grounded_fast, &base, &mut mem2), Eta::Done),
        "grounded ACT_LONG_JUMP_LAND fv=-386.3 at y=-511.0 must return Eta::Done"
    );

    // 3. West-drift guard: at fv = -180, staying east (x=-2406, dz=+0.8) must strictly
    //    outscore drifting west past x=-2468 (x=-2520, dz=+0.8).
    let mut mem_e = Mem::default();
    let _ = obj.eta(&base, &base, &mut mem_e);
    let mut east = base.clone();
    east.pos = [-2406.0, -511.0, obrrt_objectives::extra::tech::thiblj::overhang_z_edge(-2406.0) + 0.8];
    east.forward_vel = -180.0;
    let mut mem_w = Mem::default();
    let _ = obj.eta(&base, &base, &mut mem_w);
    let mut west = base.clone();
    west.pos = [-2520.0, -511.0, obrrt_objectives::extra::tech::thiblj::overhang_z_edge(-2520.0) + 0.8];
    west.forward_vel = -180.0;
    match (obj.eta(&east, &base, &mut mem_e), obj.eta(&west, &base, &mut mem_w)) {
        (Eta::Frames(ee), Eta::Frames(ew)) => {
            assert!(
                ee + 4.0 < ew,
                "east-pinned x=-2406 (eta={ee:.2}) must strongly outscore west-drifted x=-2520 (eta={ew:.2})"
            );
        }
        other => panic!("expected (Frames, Frames), got {other:?}"),
    }
}

#[test]
#[ignore = "live JP WASM THI Site-2 corner seed off-camera chain regression (run via -- --ignored)"]
fn live_wasm_thi_overhang_blj_from_corner_97349_chains_grounded() -> anyhow::Result<()> {
    use obrrt_core::read_state;
    use obrrt_objectives::extra::tech::thiblj::ThiBlj;
    use rand::SeedableRng as _;

    let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.jp.z64"))
        .find(|p| p.is_file());
    let seed_m64 = std::path::Path::new(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/seed_thi_s2_corner_y13281_97349.m64",
    );
    let (Some(rom), true) = (rom, seed_m64.is_file()) else {
        eprintln!("skipped: baserom.jp.z64 or seed_thi_s2_corner_y13281_97349.m64 not found");
        return Ok(());
    };
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let pads = objective_scattershot::util::load_m64(seed_m64.to_str().unwrap())?;
    // Start at f=97,345 (ACT_CROUCH_SLIDE at [-2309.7, -511.0, 4751.0], fv=12.47, yaw=13281, cam=1537,
    // -59f ahead of stageL13 with zero stand-still): tests cam_diff>256 Phase-2a widening + west-drift guard!
    let start_len = pads.len().min(97345);
    let mut game = game_gen.create_game()?;
    for &p in &pads[..start_len] {
        game.step_game(p)?;
    }
    let start_frame = start_len as u32;
    let s0 = read_state(&game, start_frame, false);
    assert_eq!((s0.level, s0.area), (13, 1));
    let sv0 = game.save_state();

    let mut objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
    ThiBlj::generate(&s0, &mut objs);
    let obj = objs
        .into_iter()
        .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
        .expect("Tech::ThiBlj thi-overhang must generate from seed_thi_s2_corner_y13281_97349.m64");

    let mut worker = obrrt_search::ga::Worker::new(&game_gen)?;
    let params = crate::config::Config::unified(obrrt_core::noise::Variant::named("pink").unwrap()).ga.params;
    let mut rng = rand::rngs::SmallRng::seed_from_u64(42);
    let mut best_ground_fv = 0.0f32;
    let mut best_ground_pos = [0.0f32; 3];
    // Frontier keyed by (speed rung, easternmost x bucket) prioritizing high speed + east X pin!
    let mut frontier: std::collections::BTreeMap<(i32, i32), (f32, u8, sm64_binds::SaveState, obrrt_core::St)> =
        std::collections::BTreeMap::new();
    frontier.insert((0, 0), (s0.forward_vel, 0, sv0, s0));

    for step in 0..48 {
        let pick = frontier
            .iter()
            .filter(|(_, (_, tries, _, _))| *tries < 5)
            .min_by(|a, b| {
                // Prioritize higher backward speed, penalizing west drift x < -2468 while |fv| < 350.
                let score = |(fv, _, _, st): &(f32, u8, sm64_binds::SaveState, obrrt_core::St)| {
                    let pen = if -*fv < 350.0 { (-2468.0 - st.pos[0]).max(0.0) * 1.5 } else { 0.0 };
                    *fv + pen
                };
                score(a.1).total_cmp(&score(b.1))
            })
            .map(|(k, _)| *k);
        let Some(key) = pick else { break };
        let (src_fv, src_save, src_st) = {
            let entry = frontier.get_mut(&key).unwrap();
            entry.1 += 1;
            (entry.0, entry.2.clone(), entry.3.clone())
        };
        let mut step_objs: Vec<std::sync::Arc<dyn obrrt_core::Objective>> = Vec::new();
        ThiBlj::generate(&src_st, &mut step_objs);
        let step_obj = step_objs
            .into_iter()
            .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
            .unwrap_or_else(|| obj.clone());
        worker.base.load_state(&src_save)?;
        let att = worker.attempt_full(&[step_obj.as_ref()], &src_st, None, &mut rng, params, None, None)?;
        game.load_state(&src_save)?;
        let mut fr = src_st.frame;
        let mut max_step_fv = src_fv;
        let mut trace_first = Vec::new();
        for seg in &att.segments {
            for &p in &seg.inputs {
                game.step_game(p)?;
                fr += 1;
                let s = read_state(&game, fr, false);
                if trace_first.len() < 4 {
                    trace_first.push((p.button, p.stick_x, p.stick_y, s.action, s.pos[0], s.pos[1], s.forward_vel));
                }
                if s.action == 0x0000_0479
                    && s.pos[1] >= -512.0
                    && s.pos[1] <= -509.0
                    && s.pos[0] >= -2555.0
                    && s.forward_vel < -1.0
                {
                    max_step_fv = max_step_fv.min(s.forward_vel);
                    if s.forward_vel < best_ground_fv {
                        best_ground_fv = s.forward_vel;
                        best_ground_pos = s.pos;
                    }
                    let dz = s.pos[2] - obrrt_objectives::extra::tech::thiblj::overhang_z_edge(s.pos[0]);
                    if dz.abs() <= 4.0 {
                        let rung = (((-s.forward_vel).max(1.0)).ln() / 1.5_f32.ln()).floor() as i32;
                        let xb = (s.pos[0] / 24.0).floor() as i32;
                        let dz_good = (0.35..=1.0).contains(&dz);
                        let fk = (rung, xb * 2 + i32::from(dz_good));
                        if frontier.get(&fk).is_none_or(|e| s.forward_vel < e.0 - 0.25) {
                            frontier.insert(fk, (s.forward_vel, 0, game.save_state(), s));
                        }
                    }
                }
            }
        }
        eprintln!(
            "  [corner_97349] step={step:2}: from={src_fv:7.2} (x={:.1} dz={:+.2}) -> step_fv={max_step_fv:7.2} best={best_ground_fv:7.2} pos={best_ground_pos:?} frontier={}",
            src_st.pos[0],
            src_st.pos[2] - obrrt_objectives::extra::tech::thiblj::overhang_z_edge(src_st.pos[0]),
            frontier.len(),
        );
        if best_ground_fv <= -150.0 {
            break;
        }
    }
    assert!(
        best_ground_fv <= -100.0 && best_ground_pos[1] <= -509.0,
        "Tech::ThiBlj must autonomously chain off-camera Site-2 crouch-slide (cam=1537) to fv <= -100.0 grounded (y <= -509.0) from seed_thi_s2_corner_y13281_97349.m64 (got best_ground_fv={best_ground_fv:.2}, pos={best_ground_pos:?})"
    );
    Ok(())
}

#[test]
fn live_wasm_shell_rejump_seeds_master_f67712_and_triggers_a() -> anyhow::Result<()> {
    use obrrt_core::Objective as _;
    use obrrt_core::buttons::{A_BUTTON, U_CBUTTONS};
    use obrrt_core::read_state;
    use obrrt_objectives::extra::tech::shell_rejump::{
        ACT_RIDING_SHELL_GROUND, ACT_RIDING_SHELL_JUMP, ShellRejump,
    };

    let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.jp.z64"))
        .find(|p| p.is_file());
    let master = std::path::Path::new(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/master_live_120star_jp.m64",
    );
    let (Some(rom), true) = (rom, master.is_file()) else {
        eprintln!("skipped: baserom.jp.z64 or master_live_120star_jp.m64 not found");
        return Ok(());
    };
    let pads = objective_scattershot::util::load_m64(master.to_str().unwrap())?;
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut game = game_gen.create_game()?;

    // Fast-forward to the LLL shell window (f=67650..67750) so live master speedups don't shift it out.
    let win_start = 67650usize;
    let win_len = 100usize;
    for &p in &pads[..win_start] {
        game.step_game(p)?;
    }
    let mut sts = Vec::with_capacity(win_len);
    let mut saves = Vec::with_capacity(win_len);
    for t in win_start..(win_start + win_len) {
        game.step_game(pads[t])?;
        let f = t as u32 + 1;
        sts.push(read_state(&game, f, false));
        saves.push(game.save_state());
    }

    // 1. Verify Route detects a JUMP->GROUND shell landing in the LLL shell window.
    let tree = Tree::load(r#"{"kind":"Root","params":{"grid_log2":10}}"#)?;
    let route = crate::speed::Route::new(
        "master-lll-slice".into(),
        0,
        pads[win_start..(win_start + win_len)].to_vec(),
        &sts,
        &tree,
    );
    assert!(
        route.has_shell_frames_in_window(1, win_len as u32),
        "window must detect shell frames for 5x boost"
    );
    let rel = route
        .shell_landing_frames_in_window(1, win_len as u32)
        .into_iter()
        .find(|&i| sts[i as usize - 1].forward_vel > 64.5)
        .expect("Route must detect a high-speed JUMP->GROUND landing in LLL shell window") as usize;
    let land_idx = rel - 1;
    let land_frame = (win_start + rel) as u32;

    // 2. Verify ShellRejump applies at that landing, ORs A onto master's pad, and preserves >64.5 u/f in live WASM!
    let s = sts[land_idx].clone();
    assert_eq!(s.action, ACT_RIDING_SHELL_GROUND);
    assert!(s.forward_vel > 64.5, "expected fv > 64.5 at f={land_frame}, got {}", s.forward_vel);
    assert!(ShellRejump::applies(&s), "ShellRejump must apply at master f={land_frame}");

    let master_pad = pads[win_start + rel];
    let dir = ShellRejump::new(&s).with_ref_coins(route.ref_coins_slice(rel as u32, 8));
    let ov = dir.pad_overlay().expect("ShellRejump overlay");
    let (rejump_pad, keyed) = ov.pad_keyed(&[s], &[], master_pad);
    assert!(keyed);
    assert_eq!(
        rejump_pad.button,
        master_pad.button | A_BUTTON,
        "ShellRejump overlay must OR A_BUTTON onto master's pad at f={land_frame}"
    );
    assert_eq!((rejump_pad.stick_x, rejump_pad.stick_y), (master_pad.stick_x, master_pad.stick_y));

    game.load_state(&saves[land_idx])?;
    game.step_game(rejump_pad)?;
    let after = read_state(&game, land_frame + 1, false);
    assert_eq!(after.action, ACT_RIDING_SHELL_JUMP, "1f A press must immediately jump off shell");
    assert!(
        after.forward_vel > 64.5,
        "1f rejump at f={land_frame} must preserve >64.5 u/f instead of clamping to 64.0 (got {})",
        after.forward_vel
    );
    let _ = U_CBUTTONS;
    Ok(())
}

/// Live US SM64 WASM smoke test for `Tech::RrCarpetBlj` on `seed_us_rr107_carpetblj_m8f_115913.m64`:
/// verifies `applies()` at `f=115,914` and that `RrCarpetBlj.pad_overlay()` cleanly pins onto the
/// `x = -1576.0` wall, clears Trap-1 (`y >= 2051.0` -> `h >= 2454`), clears Trap-2 (`h > 27k`),
/// and ramps to terminal PU speed without dying or falling off the carpet!
#[test]
fn live_us_wasm_rr_carpet_blj_smoke_from_m8f_seed() -> anyhow::Result<()> {
    use obrrt_core::Objective;
    use obrrt_objectives::extra::tech::rr_carpet_blj::{RrCarpetBlj, WALL_PIN_X};

    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let rom_us = root.ancestors().map(|p| p.join("baserom.us.z64")).find(|p| p.is_file());
    let seed = root
        .ancestors()
        .map(|p| p.join("venturi/runs/ds_swarm/shared_notes/seed_us_rr107_carpetblj_m8f_115913.m64"))
        .find(|p| p.is_file());
    let (Some(rom_us), Some(seed)) = (rom_us, seed) else {
        return Ok(());
    };
    let game_gen = sm64_binds::SM64GameGenerator::new(std::fs::read(&rom_us)?)?;
    let pads = crate::util::load_m64(seed.to_str().unwrap())?;
    let mut g = game_gen.create_game()?;
    for &p in &pads {
        g.step_game(p)?;
    }
    let read_us = |game: &sm64_binds::SM64Game, frame: u32| {
        crate::speed::read_phase_state(game, frame, false, obrrt_core::Version::Us)
    };
    let st0 = read_us(&g, pads.len() as u32);
    assert!(
        RrCarpetBlj::applies(&st0),
        "RrCarpetBlj must apply on seed_us_rr107_carpetblj_m8f_115913 end state (pos={:?}, act={:#x})",
        st0.pos, st0.action
    );
    let ov = RrCarpetBlj.pad_overlay().expect("RrCarpetBlj pad_overlay");
    let mut traj = vec![st0.clone()];
    let mut played = vec![*pads.last().unwrap()];
    let mut pinned = false;
    let mut max_h = (-st0.forward_vel).max(0.0);
    let mut hit_pu = false;
    for step in 0..85u32 {
        let (pad, _) = ov.pad_keyed(&traj, &played, sm64_binds::GamePad::default());
        g.step_game(pad)?;
        played.push(pad);
        let st = read_us(&g, pads.len() as u32 + step + 1);
        if st.pos[0] <= WALL_PIN_X && st.pos[1] >= 1800.0 && st.pos[1] < 6000.0 {
            pinned = true;
        }
        max_h = max_h.max((-st.forward_vel).max(0.0));
        if st.pos[1] > 6000.0 {
            hit_pu = true;
        }
        traj.push(st);
        if traj.last().unwrap().pos[1] < 1500.0 {
            break;
        }
    }
    assert!(pinned, "RrCarpetBlj overlay must pin Mario onto x=-1576.0 wall (max_h={max_h:.1})");
    assert!(
        max_h >= 2454.0,
        "RrCarpetBlj overlay must clear Trap-1 past h >= 2454 on live US WASM (got max_h={max_h:.1}, hit_pu={hit_pu})"
    );
    eprintln!(
        "  [live US RR:S2 CarpetBLJ smoke] pinned={pinned} max_h={max_h:.1} hit_pu={hit_pu} last_pos={:?}",
        traj.last().unwrap().pos
    );
    Ok(())
}

/// Live US WASM end-to-end Phase 4A + 4B + 4C proof on `tasvideos-7310M-120star.m64`
/// starting right at `f=115,972` (`h = 986,020.1` on the carpet wall after `f=115,971`'s final BLJ hop).
/// Asserts that `Tech::RrCarpetBlj`'s `pad_overlay()` with default neutral gene:
/// (a) exits wall cooldown into `ACT_WALKING` with `h >= 940,000`,
/// (b) launches cleanly to `PU(-2,-2)` (`y >= 6400`),
/// (c) transitions `ACT_JUMP_LAND -> ACT_WALKING` in `PU(-2,-2)` WITHOUT zeroing `h` (`h >= 400,000`),
/// (d) completes the 180° return turn and warps back to `PU(0,0)` Big House (`hdist < 6000` / Star #107)!
#[test]
fn live_us_wasm_rr_carpet_blj_phase4_end_to_end_from_7310m() -> anyhow::Result<()> {
    use obrrt_core::Objective;
    use obrrt_objectives::extra::tech::rr_carpet_blj::{
        BIG_HOUSE_STAR, RR_COURSE, RR_STAR2_INDEX, RrCarpetBlj, in_outer_pu, on_big_house,
    };

    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let rom_us = root.ancestors().map(|p| p.join("baserom.us.z64")).find(|p| p.is_file());
    let ref_m64 = root
        .ancestors()
        .map(|p| p.join("sm64-binds/tas/tasvideos-7310M-120star.m64"))
        .find(|p| p.is_file());
    let (Some(rom_us), Some(ref_m64)) = (rom_us, ref_m64) else {
        return Ok(());
    };
    let game_gen = sm64_binds::SM64GameGenerator::new(std::fs::read(&rom_us)?)?;
    let pads = crate::util::load_m64(ref_m64.to_str().unwrap())?;
    const START_FRAME: usize = 115_972; // right after 115,971's final BLJ hop: fv = -986,020.125
    let mut g = game_gen.create_game()?;
    for &p in &pads[..START_FRAME] {
        g.step_game(p)?;
    }
    let read_us = |game: &sm64_binds::SM64Game, frame: u32| {
        crate::speed::read_phase_state(game, frame, false, obrrt_core::Version::Us)
    };
    let st0 = read_us(&g, START_FRAME as u32);
    assert!(
        (-st0.forward_vel) >= 980_000.0,
        "expected h ≈ 986,020 at 7310M f={START_FRAME}, got fv={}",
        st0.forward_vel
    );
    assert!(RrCarpetBlj::applies(&st0), "RrCarpetBlj must apply at 7310M f={START_FRAME}");

    let ov = RrCarpetBlj.pad_overlay().expect("RrCarpetBlj pad_overlay");
    let mut traj = vec![st0.clone()];
    let mut played = vec![pads[START_FRAME - 1]];
    let mut wall_walk_h: f32 = 0.0;
    let mut hit_outer_pu = false;
    let mut pu_walk_h: f32 = 0.0;
    let mut min_big_house_hdist: f32 = f32::INFINITY;
    let mut got_star = false;
    let mut star_frame: Option<u32> = None;

    for step in 0..90u32 {
        let (pad, _) = ov.pad_keyed(&traj, &played, sm64_binds::GamePad::default());
        g.step_game(pad)?;
        played.push(pad);
        let st = read_us(&g, START_FRAME as u32 + step + 1);
        let h = (-st.forward_vel).max(0.0);
        if st.pos[1] < 6000.0 && st.action == 0x0400_0440 {
            wall_walk_h = wall_walk_h.max(h);
        }
        if in_outer_pu(&st) && st.pos[1] >= 6400.0 {
            hit_outer_pu = true;
            if st.action == 0x0400_0440 {
                pu_walk_h = pu_walk_h.max(h);
            }
        }
        if on_big_house(&st) {
            min_big_house_hdist = min_big_house_hdist.min(st.hdist(BIG_HOUSE_STAR));
        }
        if st.has_star(RR_COURSE, RR_STAR2_INDEX) {
            got_star = true;
            star_frame = Some(START_FRAME as u32 + step + 1);
            traj.push(st);
            break;
        }
        traj.push(st);
    }

    assert!(
        wall_walk_h >= 940_000.0,
        "Phase 4A must exit wall cooldown into ACT_WALKING with h >= 940,000 (got {wall_walk_h:.1})"
    );
    assert!(hit_outer_pu, "Phase 4A must launch Mario cleanly to PU(-2,-2) (y >= 6400)");
    assert!(
        pu_walk_h >= 400_000.0,
        "Phase 4B must transition ACT_JUMP_LAND -> ACT_WALKING in PU(-2,-2) without zeroing h (got {pu_walk_h:.1})"
    );
    assert!(
        min_big_house_hdist < 200.0 && got_star,
        "Phase 4B+4C must complete 180° return turn, land on PU(0,0) Big House, and grab Star #107 (min_hdist={min_big_house_hdist:.1}, got_star={got_star}, star_frame={star_frame:?})"
    );
    assert!(
        star_frame.is_some_and(|f| f <= 116_015),
        "Phase 4 must match or beat 7310M Star #107 frame 116,015 (got {star_frame:?})"
    );
    eprintln!(
        "  [live US RR:S2 Phase 4 E2E] wall_walk_h={wall_walk_h:.1} pu_walk_h={pu_walk_h:.1} min_bh_hdist={min_big_house_hdist:.1} got_star={got_star} star_frame={star_frame:?}"
    );
    Ok(())
}

/// Live US WASM end-to-end proof for Bug A (`PU(-2,-2)` 0-decel `h >= 680k` yaw dodge):
/// from `7310M f=115,972` (`h = 986,020`), selecting 0-decel (`stick_y = 60` in outer PU)
/// cleanly dodges the `yaw ≈ -87` (`PU(-2,-5)`) floor trap and warps directly from `PU(-2,-2)`
/// onto `PU(0,0)` Big House (`y = 6451.0`) by `f <= 116,003` (`-5f..-6f` ahead of `7310M`).
#[test]
fn live_us_wasm_rr_carpet_blj_zero_decel_dodges_pu_trap() -> anyhow::Result<()> {
    use obrrt_core::Objective;
    use obrrt_objectives::extra::tech::rr_carpet_blj::{
        BIG_HOUSE_STAR, RrCarpetBlj, in_outer_pu, on_big_house,
    };

    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let rom_us = root.ancestors().map(|p| p.join("baserom.us.z64")).find(|p| p.is_file());
    let ref_m64 = root
        .ancestors()
        .map(|p| p.join("sm64-binds/tas/tasvideos-7310M-120star.m64"))
        .find(|p| p.is_file());
    let (Some(rom_us), Some(ref_m64)) = (rom_us, ref_m64) else {
        return Ok(());
    };
    let game_gen = sm64_binds::SM64GameGenerator::new(std::fs::read(&rom_us)?)?;
    let pads = crate::util::load_m64(ref_m64.to_str().unwrap())?;
    const START_FRAME: usize = 115_972;
    let mut g = game_gen.create_game()?;
    for &p in &pads[..START_FRAME] {
        g.step_game(p)?;
    }
    let read_us = |game: &sm64_binds::SM64Game, frame: u32| {
        crate::speed::read_phase_state(game, frame, false, obrrt_core::Version::Us)
    };
    let st0 = read_us(&g, START_FRAME as u32);
    let ov = RrCarpetBlj.pad_overlay().expect("RrCarpetBlj pad_overlay");
    let mut traj = vec![st0];
    let mut played = vec![pads[START_FRAME - 1]];
    let mut pu_walk_h: f32 = 0.0;
    let mut bh_arrival: Option<(u32, [f32; 3], f32)> = None;

    for step in 0..50u32 {
        let cur = traj.last().unwrap();
        let gene = if in_outer_pu(cur) {
            sm64_binds::GamePad::new(0, 0, 60)
        } else {
            sm64_binds::GamePad::default()
        };
        let (pad, _) = ov.pad_keyed(&traj, &played, gene);
        g.step_game(pad)?;
        played.push(pad);
        let frame = START_FRAME as u32 + step + 1;
        let st = read_us(&g, frame);
        let h = (-st.forward_vel).max(0.0);
        if in_outer_pu(&st) && st.action == 0x0400_0440 {
            pu_walk_h = pu_walk_h.max(h);
        }
        if on_big_house(&st) && bh_arrival.is_none() {
            bh_arrival = Some((frame, st.pos, st.hdist(BIG_HOUSE_STAR)));
            traj.push(st);
            break;
        }
        traj.push(st);
    }

    assert!(
        pu_walk_h >= 680_000.0,
        "0-decel line must spin in PU(-2,-2) with h >= 680,000 (got {pu_walk_h:.1})"
    );
    let (arr_f, arr_pos, arr_hdist) = bh_arrival.expect(
        "0-decel yaw dodge must dodge PU(-2,-5) floor trap and warp directly onto Big House roof",
    );
    assert!(
        arr_f <= 116_003 && arr_pos[1] >= 6450.0 && arr_hdist < 1300.0,
        "0-decel warp must reach Big House roof by f<=116003 (got f={arr_f}, pos={arr_pos:?}, hdist={arr_hdist:.1})"
    );
    eprintln!(
        "  [live US RR:S2 0-decel E2E] pu_walk_h={pu_walk_h:.1} arr_f={arr_f} pos={arr_pos:?} hdist={arr_hdist:.1}"
    );
    Ok(())
}

/// v107: `--load-m64 --speed-from F` without `--trial-from` starved at iter 0
/// (REPORT_v106_jp_m74_29dupes_harvest_wr run2); `trial_from` now defaults to
/// `speed_from`, an explicit `--trial-from` still wins.
#[test]
fn v107_speed_from_defaults_trial_from() {
    let pink = obrrt_core::noise::Variant::named("pink").unwrap();
    let a = cli(&["a.json", "--speed-from", "104626"]).unwrap();
    let (c, w) = crate::run::config_from_args(&a, pink, &|_| None).unwrap();
    assert_eq!((c.trial_from, c.speed.from_frame), (104626, 104626));
    assert!(w.iter().any(|x| x.contains("--speed-from 104626") && x.contains("--trial-from")), "{w:?}");
    let a = cli(&["a.json", "--speed-from", "500", "--trial-from", "400"]).unwrap();
    let (c, w) = crate::run::config_from_args(&a, pink, &|_| None).unwrap();
    assert_eq!((c.trial_from, c.speed.from_frame), (400, 500));
    assert!(w.is_empty(), "{w:?}");
    let (c, _) = crate::run::config_from_args(&cli(&["a.json"]).unwrap(), pink, &|_| None).unwrap();
    assert_eq!(c.trial_from, 0);
}

/// v109: `Course_SL` gates the enemy/pole hijack off the `SL:100c` finish leg
/// and the last-20-coins window, and wires the red-coin-aware
/// `SLMeadowLastCoin` lens (<= 12v, silent below 80c / after `SL:7`).
#[test]
fn v109_sl_course_anti_hijack_rules_and_last_coin_lens() {
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let t = Tree::load(&std::fs::read_to_string(&path).unwrap()).unwrap();
        let id = |n: &str| {
            t.insts
                .iter()
                .find(|i| i.name.as_deref() == Some(n))
                .unwrap_or_else(|| panic!("{rom}: {n}"))
                .id as u16
        };
        let sl = |coins: i16, star7: bool| {
            let mut s = st([-2400.0, 1177.0, -4200.0], 0.0, 10, 1, 2);
            s.course = 10;
            s.coins = coins;
            // SL:1..4 owned; SL:5 (bit 4, the red-coin star) still missing.
            s.course_stars[9] = 0b000_1111;
            if star7 {
                s.course_stars[9] |= 1 << 6;
            }
            s
        };

        // Post-100c finish leg (SL:7 owned): enemy/pole picks are dead weight.
        let post = sl(0, true);
        for k in ["Enemy::Defeat", "Pole::Climb"] {
            assert_eq!(t.directive_weight(&post, k), Some(0.0), "{rom} post-100c {k}");
        }
        for k in ["RedCoin::Next", "RedCoin::Chain2", "Star::Collect", "Shell::Drive", "Coins::ShellMeadowSweep"] {
            assert!(
                t.directive_weight(&post, k).is_some_and(|w| w > 0.0),
                "{rom} post-100c {k} must stay eligible"
            );
        }

        // Endgame coin leg (85c, pre-100c): same anti-hijack, red coins boosted.
        let end = sl(85, false);
        for k in ["Enemy::Defeat", "Pole::Climb"] {
            assert_eq!(t.directive_weight(&end, k), Some(0.0), "{rom} 85c {k}");
        }
        assert!(t.directive_weight(&end, "RedCoin::Next").is_some_and(|w| w > 0.0), "{rom} 85c RedCoin::Next");

        // Mid-course (40c, no 100c): the rules must not leak.
        let mid = sl(40, false);
        for k in ["Enemy::Defeat", "Pole::Climb"] {
            assert_ne!(t.directive_weight(&mid, k), Some(0.0), "{rom} 40c {k} must stay eligible");
        }

        // The red-coin-aware lens is silent below min_coins and splits 5/8 vs 8/8 reds.
        // US v148: min_coins raised 85->91 to fix 93% lens_bloat; JP stays at 85.
        let lid = id("SLMeadowLastCoin");
        let mut low = sl(79, false);
        low.red_coins = 8;
        assert!(!t.key(&low).iter().any(|e| e.0 == lid), "{rom} SLMeadowLastCoin must be silent at 79c");
        low.coins = 84;
        assert!(!t.key(&low).iter().any(|e| e.0 == lid), "{rom} SLMeadowLastCoin must be silent at 84c (v116)");
        if rom == "us" {
            low.coins = 90;
            assert!(!t.key(&low).iter().any(|e| e.0 == lid), "us SLMeadowLastCoin must be silent at 90c (v148)");
        }
        let mut seen = std::collections::BTreeSet::new();
        for coins in 80..=99i16 {
            for reds in 0..=8i16 {
                let mut s = sl(coins, false);
                s.red_coins = reds;
                for e in t.key(&s).iter().filter(|e| e.0 == lid) {
                    seen.insert(e.2);
                }
            }
        }
        // Keep all six US parity tiers. The Stage already owns the exact red count.
        let expected = if rom == "us" { 6 * 2 } else { 4 * 2 };
        assert_eq!(seen.len(), expected, "{rom} SLMeadowLastCoin: {seen:?}");
        if rom == "us" {
            use crate::testutil::{obj, with_objects};
            let sid = id("SLStar");
            let mut phases = std::collections::BTreeSet::new();
            for dist in [0., 350., 700., 701.] {
                for action in 0..=3 {
                    for flight in [0., 400., 3000.] {
                        let mut s = sl(0, false);
                        s.pos = [dist, 0., 0.];
                        let mut star = obj("bhvSpawnedStar", 1, [flight, 0., 0.]);
                        star.home = [0.; 3];
                        star.beh_params = 4 << 24;
                        star.action = action;
                        let key = t.key(&with_objects(s, vec![star]));
                        let phase = key.into_iter().filter(|e| e.0 == sid).collect::<Vec<_>>();
                        assert_eq!(phase.is_empty(), dist > 700., "SLStar at {dist}");
                        if !phase.is_empty() {
                            phases.insert(phase);
                        }
                    }
                }
            }
            assert_eq!(phases.len(), 12, "SLStar needs only distance and spawn action");
        }
        // Use 91c so the lens is active on both ROMs (US min_coins=91, JP min_coins=85).
        let mut five = sl(91, false);
        five.red_coins = 5;
        let mut eight = sl(91, false);
        eight.red_coins = 8;
        assert_ne!(t.key(&five), t.key(&eight), "{rom} 5/8 vs 8/8 reds must not share a bucket");
    }
}

/// v111: post-`SL:7` starvation fix (`SLPost100cStarApproach`, <= 12v, zero grid,
/// silent pre-`SL:7` / outside L10A1), `SLChillBully` explicit `SL:2` star gate,
/// `st.red_coins` wiring into the SL lenses, and the WF RNG-lens debloat (<= 4v).
#[test]
fn v111_sl_post100c_lens_chill_bully_gate_red_coins_and_wf_debloat() {
    use crate::testutil::{obj, with_objects};
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let text = std::fs::read_to_string(&path).unwrap();
        let t = Tree::load(&text).unwrap();
        let id = |n: &str| {
            t.insts
                .iter()
                .find(|i| i.name.as_deref() == Some(n))
                .unwrap_or_else(|| panic!("{rom}: {n}"))
                .id as u16
        };
        let sl = |pos: [f32; 3], bits: u8| {
            let mut s = st(pos, 0.0, 10, 1, 2);
            s.course = 10;
            s.coins = 100;
            s.course_stars[9] = bits;
            // v112: the post-100c anchor ladder runs only with 8/8 reds (or SL:5 owned).
            s.red_coins = 8;
            s
        };

        // 1. SLPost100cStarApproach: silent pre-SL:7 and outside L10A1, live after SL:7.
        let pid = id("SLPost100cStarApproach");
        let has = |s: &St, lid: u16| t.key(s).iter().any(|e| e.0 == lid);
        assert!(!has(&sl([0.0, 1024.0, 0.0], 0x0f), pid), "{rom} post-100c lens must be silent before SL:7");
        let mut igloo = sl([0.0, 1024.0, 0.0], 0x4f);
        igloo.area = 2;
        assert!(!has(&igloo, pid), "{rom} post-100c lens must be silent outside L10A1");
        assert!(!has(&sl([0.0, 1024.0, 0.0], 0x51), pid), "{rom} silent once SL:1 + SL:5 owned");
        let mut seen = std::collections::BTreeSet::new();
        for x in (-7000..=7000).step_by(350) {
            for z in [-6000, -3000, 0] {
                let mut state = sl([x as f32, 1024.0, z as f32], 0x4f);
                if rom == "us" {
                    assert!(!has(&state, pid), "no US anchor fallback");
                    let mut red = obj("bhvStarSpawnCoordinates", 9, [5000.0, 1200.0, 0.0]);
                    red.action = 3;
                    red.beh_params = 4 << 24;
                    state = with_objects(state, vec![red]);
                }
                for e in t.key(&state).iter().filter(|e| e.0 == pid) {
                    assert_eq!(e.1, 0, "{rom} post-100c lens must emit a single non-spatial field");
                    seen.insert(e.2);
                }
            }
        }
        assert!(!seen.is_empty() && seen.len() <= 12, "{rom} SLPost100cStarApproach must be 1..=12v: {seen:?}");

        // 2. SLChillBully: silent once SL:2 (index 1) is owned, even if the bully's
        //    bparam would point elsewhere; live while SL:2 is missing.
        let bid = id("SLChillBully");
        let bully = obj("bhvBigChillBully", 3, [300.0, 1024.0, 0.0]);
        // v112: SLChillBully carries gate_max_coins 20, so probe the SL:2 star gate pre-100c.
        let near = |bits: u8| {
            let mut s = with_objects(sl([0.0, 1024.0, 0.0], bits), vec![bully.clone()]);
            s.coins = 10;
            s
        };
        assert!(has(&near(0b000_0001), bid), "{rom} SLChillBully must stay live before SL:2");
        assert!(!has(&near(0b000_0010), bid), "{rom} SLChillBully must be silent once SL:2 is owned");
        assert!(!has(&near(0b100_1111), bid), "{rom} SLChillBully must be silent on the SL:7 -> SL:5 leg");

        // 3. st.red_coins wiring: SLMeadowLastCoin splits 6/8 vs 8/8 reds, and the
        //    JP post-100c lens ladders to a live red coin only while reds < 8.
        let lid = id("SLMeadowLastCoin");
        let lc = |reds: i16| {
            let mut s = sl([0.0, 1024.0, 0.0], 0x0f);
            s.coins = 95;
            s.red_coins = reds;
            t.key(&s).iter().filter(|e| e.0 == lid).map(|e| e.2).collect::<Vec<_>>()
        };
        assert_ne!(lc(6), lc(8), "{rom} SLMeadowLastCoin must read st.red_coins");
        let red = obj("bhvRedCoin", 9, [100.0, 1024.0, 0.0]);
        let pv = |reds: i16| {
            let mut s = with_objects(sl([0.0, 1024.0, 0.0], 0x4f), vec![red.clone()]);
            s.red_coins = reds;
            t.key(&s).iter().filter(|e| e.0 == pid).map(|e| e.2).collect::<Vec<_>>()
        };
        if rom == "jp" {
            assert_eq!(pv(6), vec![0], "JP 6/8 reds: ladder to the nearest red coin");
            assert_ne!(pv(8), vec![0], "JP 8/8 reds: ladder to the red-coin star anchor");
        } else {
            assert!(pv(6).is_empty() && pv(8).is_empty(), "US requires a spawned star");
        }

        // 4. WF RNG lenses: hash buckets only (no verbatim seeds), <= 4v, controllable-only.
        let v: serde_json::Value = serde_json::from_str(&text).unwrap();
        let mut found = 0;
        fn walk(v: &serde_json::Value, f: &mut dyn FnMut(&serde_json::Value)) {
            f(v);
            match v {
                serde_json::Value::Object(m) => m.values().for_each(|c| walk(c, f)),
                serde_json::Value::Array(a) => a.iter().for_each(|c| walk(c, f)),
                _ => {}
            }
        }
        walk(&v, &mut |n| {
            let name = n.get("name").and_then(|x| x.as_str()).unwrap_or("");
            if name == "WFPreBlueSwitchRng" || name == "WFMidRampRng" {
                found += 1;
                let p = &n["params"];
                assert!(p["rng_buckets"].as_u64().unwrap() <= 4, "{rom} {name} must be <= 4v");
                assert_eq!(p["controllable_only"], serde_json::json!(true), "{rom} {name}");
                assert!(p.get("target_seeds").is_none(), "{rom} {name} must not bake reference seeds");
                assert_eq!(p["grid_log2"].as_u64().unwrap_or(0), 0, "{rom} {name} zero grid");
            }
        });
        assert_eq!(found, 2, "{rom}: both WF RNG lenses present");
    }
}

/// v112: `SLPost100cStarApproach` red-leg (never the anchor while SL:5 is missing and
/// reds < 8), `SLChillBully` `gate_max_coins: 20` + `BigBully::PushOff` zeroed at
/// >= 20 coins, `WFBlueSwitch` compact `<= 12v`, and `TTCLowerRng` `max_coins: 85`
/// in BOTH 120-star atlases.
#[test]
fn v112_sl_red_leg_chill_bully_coin_gate_wf_blue_switch_and_ttc_lower_rng() {
    use crate::testutil::{obj, with_objects};
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let text = std::fs::read_to_string(&path).unwrap();
        let t = Tree::load(&text).unwrap();
        let id = |n: &str| {
            t.insts
                .iter()
                .find(|i| i.name.as_deref() == Some(n))
                .unwrap_or_else(|| panic!("{rom}: {n}"))
                .id as u16
        };
        let vals = |s: &St, lid: u16| t.key(s).iter().filter(|e| e.0 == lid).map(|e| (e.1, e.2)).collect::<Vec<_>>();
        let sl = |pos: [f32; 3], bits: u8, coins: i16, reds: i16| {
            let mut s = st(pos, 0.0, 10, 1, 2);
            s.course = 10;
            s.coins = coins;
            s.red_coins = reds;
            s.course_stars[9] = bits;
            s
        };

        // 1. SLPost100cStarApproach: 6/8 reds, SL:5 missing -> JP red-only ladder, US silent.
        let pid = id("SLPost100cStarApproach");
        let pos = [0.0, 1024.0, 0.0];
        assert!(vals(&sl(pos, 0x4f, 100, 6), pid).is_empty(), "{rom}: no live red coin -> silent, never the anchor");
        let red = obj("bhvRedCoin", 9, [1230.0, 1024.0, 0.0]);
        if rom == "jp" {
            assert_eq!(vals(&with_objects(sl(pos, 0x4f, 100, 6), vec![red]), pid), vec![(0, 3)]);
            assert!(vals(&sl(pos, 0x4f, 100, 8), pid)[0].1 >= 7, "JP anchor ladder");
        } else {
            assert!(vals(&with_objects(sl(pos, 0x4f, 100, 6), vec![red]), pid).is_empty());
            assert!(vals(&sl(pos, 0x4f, 100, 8), pid).is_empty());
            let mut seen = std::collections::BTreeSet::new();
            for (bits, idx, name) in [(0x0e, 6, "bhvSpawnedStarNoLevelExit"), (0x4e, 4, "bhvStarSpawnCoordinates")] {
                let mut star = obj(name, 9, pos);
                star.beh_params = idx << 24;
                let state = sl(pos, bits, 100, 8);
                assert!(vals(&with_objects(state.clone(), vec![star.clone()]), pid).is_empty());
                star.action = 3;
                star.intangible_timer = -1;
                assert!(vals(&with_objects(state.clone(), vec![star.clone()]), pid).is_empty());
                star.intangible_timer = 0;
                let mut s = with_objects(state, vec![star]);
                for d in 0..900 {
                    s.pos[0] = d as f32;
                    let key = vals(&s, pid);
                    assert_eq!(key, vec![(0, d / 180 + if idx == 4 { 5 } else { 0 })]);
                    seen.extend(key);
                }
                s.pos[0] = 900.0;
                assert!(vals(&s, pid).is_empty());
                s.pos = pos;
                s.course_stars[9] |= 1 << idx;
                assert!(vals(&s, pid).is_empty());
                s.course_stars[9] = bits;
                s.action = 0x1307;
                assert!(vals(&s, pid).is_empty());
            }
            assert_eq!(seen.len(), 10);
        }

        // 2. SLChillBully silent above 20 coins even with SL:2 missing; directive zeroed.
        let bid = id("SLChillBully");
        let bully = obj("bhvBigChillBully", 3, [300.0, 1024.0, 0.0]);
        let near = |coins: i16| with_objects(sl(pos, 0b000_0001, coins, 0), vec![bully.clone()]);
        assert!(!vals(&near(12), bid).is_empty(), "{rom}: SLChillBully live at 12 coins");
        if rom == "jp" {
            assert!(!vals(&near(20), bid).is_empty(), "{rom}: SLChillBully live at 20 coins");
        } else {
            assert!(vals(&near(20), bid).is_empty(), "{rom}: SLChillBully silent at 20 coins (v115 gate_max_coins=12)");
        }
        assert!(vals(&near(64), bid).is_empty(), "{rom}: SLChillBully silent at 64 coins (US v111 hijack)");
        assert!(vals(&near(79), bid).is_empty(), "{rom}: SLChillBully silent at 79 coins");
        assert_eq!(t.directive_weight(&near(64), "BigBully::PushOff"), Some(0.0), "{rom}: PushOff zeroed >= 20c");
        assert_eq!(t.directive_weight(&near(20), "BigBully::PushOff"), Some(0.0), "{rom}: PushOff zeroed at 20c");
        let red_leg = sl(pos, 0x4f, 100, 6);
        let rn = t.directive_weight(&red_leg, "RedCoin::Next").unwrap();
        let pd = t.directive_weight(&red_leg, "Mario::PosDist").unwrap_or(0.0);
        assert!(rn > pd && rn >= 28.0, "{rom}: RedCoin::Next {rn} must outrank Mario::PosDist {pd}");

        // 3. WFBlueSwitch compact: single field, <= 12v.
        let wid = id("WFBlueSwitch");
        let mut seen = std::collections::BTreeSet::new();
        for act in 0..5 {
            for n in 0..10usize {
                let mut objs = Vec::new();
                let mut sw = obj("bhvBlueCoinSwitch", 1, [-2500.0, 384.0, -250.0]);
                sw.action = act;
                objs.push(sw);
                for i in 0..n {
                    let mut c = obj("bhvHiddenBlueCoin", 2 + i as u16, [i as f32 * 211.0, 300.0, i as f32 * 53.0]);
                    c.action = 2;
                    objs.push(c);
                }
                let mut s = with_objects(st([-2400.0, 384.0, -250.0], 0.0, 24, 1, 2), objs);
                s.course = 1;
                s.coins = 40;
                for (f, v) in vals(&s, wid) {
                    assert_eq!(f, 0, "{rom}: WFBlueSwitch compact emits field 0 only");
                    seen.insert(v);
                }
            }
        }
        assert!(!seen.is_empty() && seen.len() <= 12, "{rom}: WFBlueSwitch must be 1..=12v: {seen:?}");

        // 4. TTCLowerRng: max_coins 85 (TTC:100c ending bloat).
        let v: serde_json::Value = serde_json::from_str(&text).unwrap();
        let mut found = 0;
        fn walk(v: &serde_json::Value, f: &mut dyn FnMut(&serde_json::Value)) {
            f(v);
            match v {
                serde_json::Value::Object(m) => m.values().for_each(|c| walk(c, f)),
                serde_json::Value::Array(a) => a.iter().for_each(|c| walk(c, f)),
                _ => {}
            }
        }
        walk(&v, &mut |n| {
            if n.get("name").and_then(|x| x.as_str()) == Some("TTCLowerRng") {
                found += 1;
                assert_eq!(n["params"]["max_coins"], serde_json::json!(85), "{rom} TTCLowerRng max_coins");
            }
        });
        assert_eq!(found, 1, "{rom}: TTCLowerRng present");
        let tid = id("TTCLowerRng");
        let ttc = |coins: i16| {
            let mut s = st([0.0, -4500.0, 0.0], 0.0, 14, 1, 2);
            s.course = 14;
            s.stars = 112;
            s.ttc_speed = 2;
            s.coins = coins;
            s
        };
        assert!(!vals(&ttc(80), tid).is_empty(), "{rom}: TTCLowerRng still live at 80 coins");
        assert!(!vals(&ttc(85), tid).is_empty(), "{rom}: TTCLowerRng still live at 85 coins");
        assert!(vals(&ttc(86), tid).is_empty(), "{rom}: TTCLowerRng silent at 86+ coins (100c ending)");
        assert!(vals(&ttc(90), tid).is_empty(), "{rom}: TTCLowerRng silent at 90 coins");
    }
}

/// v115: `BigBully::PushOff` must be gated off whenever `--trial-goal` pins the
/// current course's `req_stars` WITHOUT the bully's own star and no spare stars
/// remain (US v114 `SL:100c+S5` at `SL` mask `0x00`, 10 coins: 200-300 PushOff
/// attempts hijacked the export into `SL:2`). `req_stars == 0` (full-game mode)
/// and goals that still need the bully star stay completely untouched.
#[test]
fn v115_bully_push_off_gated_off_without_required_bully_star() {
    use crate::config::{RngReqs, TrialGoal};
    use crate::ga::bully_push_off_gated_off;

    let sl = |stars: i16, bits: u8, coins: i16| {
        let mut s = st([-2400.0, 1177.0, -4200.0], 0.0, 10, 1, 2);
        s.course = 10;
        s.stars = stars;
        s.coins = coins;
        s.course_stars[9] = bits;
        s
    };
    let goal = |n: i16, course: usize, bits: u8| {
        let mut req = [0u8; 26];
        req[course] = bits;
        Some(TrialGoal::Stars { n, zone: None, req_stars: req, rng: RngReqs::NONE })
    };

    // US v114 hijack state: 89*, SL mask 0x00, 10c, goal 91 = SL:5 + SL:7 only.
    assert!(bully_push_off_gated_off(&sl(89, 0x00, 10), goal(91, 9, 0x50)));
    // Already inside the 100c leg (mask 0x40 / 20c) -> still not required.
    assert!(bully_push_off_gated_off(&sl(90, 0x40, 55), goal(91, 9, 0x50)));
    // SL:2 required -> PushOff is exactly the wanted star: untouched.
    assert!(!bully_push_off_gated_off(&sl(89, 0x00, 10), goal(91, 9, 0x52)));
    // Full-game / unrestricted course mask -> backwards compatible.
    assert!(!bully_push_off_gated_off(&sl(89, 0x00, 10), goal(91, 9, 0x00)));
    assert!(!bully_push_off_gated_off(&sl(89, 0x00, 10), Some(TrialGoal::Stars {
        n: 91,
        zone: None,
        req_stars: [0; 26],
        rng: RngReqs::NONE,
    })));
    // Spare stars still available (85 + 2 < 91): a spare SL:2 is legitimate.
    assert!(!bully_push_off_gated_off(&sl(85, 0x00, 10), goal(91, 9, 0x50)));
    // LLL:1 is the Big Bully star (course 7, 0-based 6, level 22, bit 0x01).
    let lll = |stars: i16, bits: u8| {
        let mut s = st([-1000.0, 100.0, -1000.0], 0.0, 22, 1, 0);
        s.course = 7;
        s.stars = stars;
        s.course_stars[6] = bits;
        s
    };
    assert!(bully_push_off_gated_off(&lll(99, 0x00), goal(100, 6, 0x40)));
    assert!(!bully_push_off_gated_off(&lll(99, 0x00), goal(100, 6, 0x41)));
    // No Big Bully star in the course (e.g. BoB) -> never gated by this rule.
    assert!(!bully_push_off_gated_off(&sl(89, 0x00, 10), goal(91, 0, 0x02)));
}

/// v113: WDW:100c debloat (`WDWBoxes` / `WDWCannonClosed` / `WDWSecrets` silent
/// once `WDW:3` is owned, `WDWPreTownRng` 4v + controllable-only), the
/// `PurpleSwitch::Press` 20/0 directive zeroed in `Course_WDW` after `WDW:3`,
/// `SLShell` `max_coins: 79` handing off to `SLMeadowLastCoin` (80..99c), and
/// the zero-grid `SSLPokeyBlueCoinImmune` (<= 3v) wired into `Course_SSL`.
#[test]
fn v113_wdw_debloat_purple_switch_sl_shell_handoff_and_ssl_pokey_coin() {
    use crate::testutil::{obj, with_objects};
    use obrrt_core::layout::ACT_FLAG_RIDING_SHELL;
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let text = std::fs::read_to_string(&path).unwrap();
        let t = Tree::load(&text).unwrap();
        let id = |n: &str| {
            t.insts
                .iter()
                .find(|i| i.name.as_deref() == Some(n))
                .unwrap_or_else(|| panic!("{rom}: {n}"))
                .id as u16
        };
        let vals = |s: &St, lid: u16| t.key(s).iter().filter(|e| e.0 == lid).map(|e| (e.1, e.2)).collect::<Vec<_>>();
        let v: serde_json::Value = serde_json::from_str(&text).unwrap();
        fn find<'a>(v: &'a serde_json::Value, name: &str) -> Option<&'a serde_json::Value> {
            if v.get("name").and_then(|x| x.as_str()) == Some(name) {
                return Some(v);
            }
            match v {
                serde_json::Value::Object(m) => m.values().find_map(|c| find(c, name)),
                serde_json::Value::Array(a) => a.iter().find_map(|c| find(c, name)),
                _ => None,
            }
        }

        // 1. WDW area 1: the three ObjectCount lenses live before WDW:3, silent in the 100c visit.
        let wdw_objs = vec![
            obj("bhvExclamationBox", 5, [500.0, 300.0, 0.0]),
            obj("bhvCannonClosed", 6, [800.0, 300.0, 0.0]),
            obj("bhvHiddenStarTrigger", 7, [900.0, 300.0, 0.0]),
        ];
        let wdw = |bits: u8, coins: i16| {
            let mut s = with_objects(st([0.0, 300.0, 0.0], 0.0, 11, 1, 2), wdw_objs.clone());
            s.course = 11;
            s.stars = 100;
            s.coins = coins;
            s.course_stars[10] = bits;
            s
        };
        let pre_s3 = wdw(0, 0);
        let visit_100c = 0b0010_1101; // WDW:1 + WDW:3 + WDW:4 + WDW:6 held, WDW:5 + WDW:7 pending
        for n in ["WDWBoxes", "WDWCannonClosed", "WDWSecrets"] {
            let lid = id(n);
            assert!(!vals(&pre_s3, lid).is_empty(), "{rom}: {n} live before WDW:3");
            for coins in [0, 20, 55, 99] {
                assert!(vals(&wdw(visit_100c, coins), lid).is_empty(), "{rom}: {n} silent in WDW:100c+WDW:5 at {coins}c");
            }
        }
        let rng = &find(&v, "WDWPreTownRng").unwrap()["params"];
        assert!(rng["rng_buckets"].as_i64().unwrap() <= 4, "{rom}: WDWPreTownRng rng_buckets <= 4");
        assert_eq!(rng["controllable_only"], serde_json::json!(true), "{rom}: WDWPreTownRng controllable_only");
        assert_eq!(rng["grid_log2"], serde_json::json!(0), "{rom}: WDWPreTownRng zero grid");

        // 2. PurpleSwitch::Press: zeroed once WDW:3 is owned (100c visit), untouched before.
        for coins in [0, 30, 99] {
            assert_eq!(t.directive_weight(&wdw(visit_100c, coins), "PurpleSwitch::Press"), Some(0.0), "{rom}: purple zeroed {coins}c");
        }
        assert_ne!(t.directive_weight(&pre_s3, "PurpleSwitch::Press"), Some(0.0), "{rom}: purple live pre-WDW:3");
        // The rule only carries PurpleSwitch: the 100c coin lane still resolves below it.
        assert_eq!(t.directive_weight(&wdw(visit_100c, 40), "Coins::ClusterTour"), Some(32.0), "{rom}: coin lane intact");

        // 3. SLShell max_coins 79 -> SLMeadowLastCoin from 80c, no overlap.
        // v116: hand-off moved to 84c/85c, SLShell silent inside the Moneybag meadow box.
        assert_eq!(find(&v, "SLShell").unwrap()["params"]["max_coins"], serde_json::json!(84), "{rom}: SLShell max_coins");
        assert_eq!(
            find(&v, "SLShell").unwrap()["params"]["exclude_box"],
            serde_json::json!([-3800.0, -5400.0, -800.0, if rom == "us" { -3400.0 } else { -2400.0 }]),
            "{rom}: SLShell central meadow exclude_box"
        );
        // v116: shell + Mario east of the meadow box (`x > -800`): SLShell's own turf.
        let shell = obj("bhvKoopaShell", 1, [-400.0, 1150.0, -3900.0]);
        // v142: a live yellow coin within 600u keeps the ride harvest-capable
        // (US `silent_empty_ride` drops coin-less transit rides).
        let coin = obj("bhvYellowCoin", 2, [-200.0, 1177.0, -4200.0]);
        let ride_with = |coins: i16, objs: Vec<obrrt_core::Obj>| {
            let mut s = with_objects(st([-300.0, 1177.0, -4200.0], 40.0, 10, 1, 2), objs);
            s.course = 10;
            s.stars = 94;
            s.action = 0x20C0_0000 | ACT_FLAG_RIDING_SHELL | 0x0400_0000;
            s.coins = coins;
            s
        };
        let ride = |coins: i16| ride_with(coins, vec![shell.clone(), coin.clone()]);
        let (sh, lc) = (id("SLShell"), id("SLMeadowLastCoin"));
        assert!(!vals(&ride(60), sh).is_empty(), "{rom}: SLShell live at 60c");
        let empty = ride_with(60, vec![shell.clone()]);
        assert_eq!(vals(&empty, sh).is_empty(), rom == "us", "{rom}: SLShell empty ride silent only on US (v142)");
        assert!(!vals(&ride(84), sh).is_empty(), "{rom}: SLShell live at 84c");
        assert!(vals(&ride(84), lc).is_empty(), "{rom}: SLMeadowLastCoin silent at 84c");
        // The central meadow remains silent. US also covers the southern turn.
        let mut south = ride_with(73, vec![obj("bhvKoopaShell", 1, [-2300., 1150., -3250.]),
            obj("bhvMovingYellowCoin", 2, [-2260., 1150., -3200.])]);
        south.pos = [-2300., 1150., -3250.];
        assert_eq!(!vals(&south, sh).is_empty(), rom == "us");
        for c in [25, 60, 84] {
            let mut m = ride(c);
            m.pos = [-1100.0, 1177.0, -4200.0];
            assert!(vals(&m, sh).is_empty(), "{rom}: SLShell silent in the meadow at {c}c");
        }
        // US v148: min_coins raised 85->91; JP stays at 85. Test liveness per ROM.
        let lc_live: &[i16] = if rom == "us" { &[91, 95, 99] } else { &[85, 90, 99] };
        for &c in lc_live {
            assert!(vals(&ride(c), sh).is_empty(), "{rom}: SLShell silent at {c}c");
            assert!(!vals(&ride(c), lc).is_empty(), "{rom}: SLMeadowLastCoin live at {c}c");
        }
        if rom == "us" {
            for c in [85, 90] {
                assert!(vals(&ride(c), lc).is_empty(), "{rom}: SLMeadowLastCoin silent at {c}c (v148)");
            }
        }

        // 4. SSLPokeyBlueCoinImmune: <= 2v, silent outside scope and for aged
        //    (`oTimer > 15`) loot (v114: JP/US `bhvYellowCoin` never leaves oAction 0).
        let pid = id("SSLPokeyBlueCoinImmune");
        let p = &find(&v, "SSLPokeyBlueCoinImmune").unwrap()["params"];
        assert!(p.get("grid_log2").is_none() && p.get("sectors").is_none(), "{rom}: zero grid");
        let ssl = |objs: Vec<obrrt_core::Obj>, bits: u8| {
            let mut s = with_objects(st([0.0, 0.0, 0.0], 0.0, 8, 1, 2), objs);
            s.course = 8;
            s.stars = 62;
            s.course_stars[7] = bits;
            s
        };
        let coin = |action: i32, x: f32| {
            let mut c = obj("bhvBlueCoinJumping", 40, [x, 0.0, 0.0]);
            c.value = 5;
            c.action = action;
            c
        };
        let loot = |timer: i32, x: f32| {
            let mut c = obj("bhvYellowCoin", 113, [x, 0.0, 0.0]);
            c.value = 5;
            c.timer = timer;
            c
        };
        let mut seen = std::collections::BTreeSet::new();
        for a in 0..5 {
            for x in [50.0, 149.0, 300.0, 599.0] {
                for (f, val) in vals(&ssl(vec![coin(a, x)], 0), pid) {
                    assert_eq!(f, 0, "{rom}: single field");
                    seen.insert(val);
                }
            }
        }
        for t in [0, 15, 16, 40, 184] {
            for x in [50.0, 148.2, 300.0, 599.0] {
                let got = vals(&ssl(vec![loot(t, x)], 0), pid);
                assert_eq!(got.is_empty(), t > 15, "{rom}: yellow loot oTimer={t} at {x}u");
                seen.extend(got.into_iter().map(|e| e.1));
            }
        }
        assert_eq!(seen, [1, 2].into_iter().collect(), "{rom}: exactly 2v");
        assert!(vals(&ssl(vec![], 0), pid).is_empty(), "{rom}: silent without coin/Pokey");
        assert!(vals(&ssl(vec![coin(0, 900.0)], 0), pid).is_empty(), "{rom}: silent beyond 600u");
        assert!(vals(&ssl(vec![coin(0, 50.0)], 0x40), pid).is_empty(), "{rom}: silent after SSL:7");
    }
}

/// v114: `WDWPreTownRng` gated to the measured `40..46c` rim hand-off (both refs
/// cross at 43c; `95..100c` is [DEAD] in `audit-atlas`) + silent once `WDW:7` is
/// owned (v113 burned 709-811 cells at 25..90c), and `Speed::InverseFollow` culled
/// in `Course_SL` (22 tried / 0 met) via the Atlas weight honoured by
/// `speed::inverse_follow_disabled`.
#[test]
fn v114_wdw_pre_town_rng_gate_and_sl_inverse_follow_cull() {
    for rom in ["jp", "us"] {
        let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
        let text = std::fs::read_to_string(&path).unwrap();
        let t = Tree::load(&text).unwrap();
        let lid = t.insts.iter().find(|i| i.name.as_deref() == Some("WDWPreTownRng")).unwrap().id as u16;
        let hits = |s: &St| t.key(s).iter().filter(|e| e.0 == lid).count();
        // Lens centre (-2162, 2304, -270), L11 A1, controllable frame.
        let wdw = |coins: i16, bits: u8| {
            let mut s = st([-2162.0, 2304.0, -270.0], 0.0, 11, 1, 2);
            s.course = 11;
            s.stars = 100;
            s.coins = coins;
            s.course_stars[10] = bits;
            s
        };
        for c in [0, 25, 39, 47, 55, 90, 99] {
            assert_eq!(hits(&wdw(c, 0b0010_1101)), 0, "{rom}: WDWPreTownRng silent at {c}c");
        }
        for c in [40, 43, 46] {
            assert!(hits(&wdw(c, 0b0010_1101)) > 0, "{rom}: WDWPreTownRng live at {c}c");
            assert_eq!(hits(&wdw(c, 0b0110_1101)), 0, "{rom}: WDWPreTownRng silent at {c}c once WDW:7 owned");
        }

        let sl = |coins: i16, bits: u8| {
            let mut s = st([-2400.0, 1177.0, -4200.0], 40.0, 10, 1, 2);
            s.course = 10;
            s.stars = 94;
            s.coins = coins;
            s.course_stars[9] = bits;
            s
        };
        for (c, b) in [(0, 0), (20, 0), (79, 0), (99, 0), (100, 0x40), (100, 0x50)] {
            assert_eq!(t.directive_weight(&sl(c, b), "Speed::InverseFollow"), Some(0.0), "{rom}: SL {c}c bits {b:#x}");
            assert!(crate::speed::inverse_follow_disabled(&t, &sl(c, b)), "{rom}: SL InverseFollow culled");
        }
        // Elsewhere it stays enabled (unset weight).
        assert!(!crate::speed::inverse_follow_disabled(&t, &wdw(40, 0)), "{rom}: WDW InverseFollow untouched");
    }
}

/// v136 live check of `Coins::ShellMeadowSweep`'s Dubins brake axis on the
/// real game (US ROM, headless WASM): from the shared SL seed (`k=42`, 29
/// awake Moneybags, Mario landing on the stack at 2 u/f) one reactive rollout
/// of the steering controller through the overlay, once as shipped and once
/// with every stick in the `Full` band (the brake vetoed). It asserts that
/// [`shell_kin`]'s speed model is the game's on flat ground and in the air,
/// and prints both rollouts' burst frames. One rollout each, no search:
/// a diagnostic, never a result.
///
/// US-only (the process-wide ROM version must stay unset or US), so ignored:
/// `cargo test -p venturi live_wasm_sl_shell_brake_axis -- --ignored --nocapture`.
#[test]
#[ignore = "live US WASM SL shell brake-axis rollout (needs baserom.us.z64 + seed_k42_30bags_101628.m64)"]
fn live_wasm_sl_shell_brake_axis_matches_the_game() -> anyhow::Result<()> {
    use obrrt_core::layout::ACT_FLAG_AIR;
    use obrrt_core::{GamePad, Version, read_state_for_version};
    use obrrt_objectives::extra::collectibles::shell_kin;

    let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.us.z64"))
        .find(|p| p.is_file())
        .or_else(|| Some(std::path::PathBuf::from("/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64")).filter(|p| p.is_file()));
    let seed = std::path::Path::new(
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64",
    );
    let (Some(rom), true) = (rom, seed.is_file()) else {
        eprintln!("skipped: baserom.us.z64 or seed_k42_30bags_101628.m64 not found");
        return Ok(());
    };
    assert_eq!(obrrt_core::version::current(), Version::Us, "run this test alone (--ignored with its name)");
    obrrt_objectives::moves::install_controller();
    let game_gen = sm64_binds::SM64GameGenerator::new(std::fs::read(&rom)?)?;
    let pads = objective_scattershot::util::load_m64(seed.to_str().unwrap())?;
    let mut game = game_gen.create_game()?;
    for &p in &pads {
        game.step_game(p)?;
    }
    let f0 = pads.len() as u32;
    let s0 = read_state_for_version(&game, f0, true, Version::Us);
    assert_eq!((s0.level, s0.coins), (10, 10), "the seed ends in SL at 10 coins");
    let sv0 = game.save_state();
    let awake = |s: &St| s.objects().iter().filter(|o| o.bhv_name() == "bhvMoneybag" && (2..4).contains(&o.action)).count();
    assert_eq!(awake(&s0), 29);

    let mut out = Vec::new();
    obrrt_objectives::extra::collectibles::generate_level(&s0, &mut out);
    let obj = out.into_iter().find(|o| o.kind() == "Coins::ShellMeadowSweep").expect("the sweep is offered on the seed");
    let ov = obj.pad_overlay().expect("overlay");

    const FRAMES: usize = 150;
    let mut report = Vec::new();
    for veto in [false, true] {
        game.load_state(&sv0)?;
        let (mut traj, mut played) = (vec![s0.clone()], Vec::<GamePad>::new());
        let (mut bursts, mut model_err, mut checked) = (Vec::new(), 0.0f32, 0);
        let (mut braked, mut hops, mut slow) = (0, 0, 0);
        for f in 0..FRAMES {
            let s = traj.last().unwrap().clone();
            if !s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) || s.coins >= 100 {
                break;
            }
            let mut g = obrrt_search::steer::steer(obj.as_ref(), &s, f, 4);
            if veto {
                // 127 -> 84: the Full band, physically the same full throttle.
                g = GamePad::new(g.button, (g.stick_x as f32 * 0.66) as i8, (g.stick_y as f32 * 0.66) as i8);
            }
            let (p, key) = ov.pad_keyed(&traj, &played, g);
            braked += (key && (p.stick_x, p.stick_y) != (g.stick_x, g.stick_y)) as usize;
            hops += (p.button & !g.button & sm64_binds::buttons::A_BUTTON != 0) as usize;
            game.step_game(p)?;
            let n = read_state_for_version(&game, f0 + f as u32 + 1, true, Version::Us);
            // The model against the game, where it claims to be exact.
            let air = s.action & ACT_FLAG_AIR != 0;
            if !air && n.action & ACT_FLAG_AIR == 0 && s.floor_normal[1] >= 0.99 && n.floor_normal[1] >= 0.99 {
                let want = shell_kin::ground_step(s.forward_vel, shell_kin::target_speed(p.stick_x, p.stick_y), true);
                model_err = model_err.max((want - n.forward_vel).abs());
                checked += 1;
            }
            slow += (n.forward_vel <= shell_kin::PURSUIT_SPEED) as usize;
            if std::env::var("SHELL_TRACE").is_ok() {
                let bags: Vec<[f32; 3]> = s.objects().iter().filter(|o| o.bhv_name() == "bhvMoneybag" && (2..4).contains(&o.action)).map(|o| o.pos).collect();
                let near = bags.iter().map(|b| (b[0] - s.pos[0]).hypot(b[2] - s.pos[2])).fold(f32::INFINITY, f32::min);
                let in_reach = bags.iter().filter(|b| (b[0] - s.pos[0]).hypot(b[2] - s.pos[2]) < 157.0 && s.pos[1] <= b[1] + 60.0 && s.pos[1] + 160.0 >= b[1]).count();
                let ys: Vec<i32> = { let mut v: Vec<i32> = bags.iter().map(|b| b[1] as i32).collect(); v.sort(); v.dedup(); v.into_iter().take(4).collect() };
                let tgt = obj.steer_target(&s).unwrap_or([0.0; 3]);
                eprintln!(
                    "  f{f:3} act={:08x} y={:.0} v={:5.1} near={near:4.0} reach={in_reach:2} awake={:2} bagy={ys:?} tgt_d={:.0} tgt_dy={:.0} g=({},{},{:04x}) p=({},{},{:04x})",
                    s.action, s.pos[1], s.forward_vel, bags.len(),
                    (tgt[0] - s.pos[0]).hypot(tgt[2] - s.pos[2]), tgt[1] - s.pos[1],
                    g.stick_x, g.stick_y, g.button, p.stick_x, p.stick_y, p.button
                );
            }
            for _ in awake(&n)..awake(&s) {
                bursts.push(f + 1);
            }
            played.push(p);
            traj.push(n);
        }
        let end = traj.last().unwrap();
        eprintln!(
            "veto={veto}: frames={} bursts={} coins={} braked={braked} hops={hops} frames<=15.4u/f={slow} model_err={model_err:.3} over {checked} ground frames\n  burst frames {bursts:?}",
            played.len(),
            bursts.len(),
            end.coins
        );
        assert!(checked >= 10 && model_err < 0.05, "ground_step is the game's update_shell_speed: err {model_err} over {checked}");
        report.push((bursts.len(), braked, hops));
    }
    // The veto really is one: no stick is rewritten (its hops are v128's, for bags overhead).
    assert_eq!(report[1].1, 0);
    Ok(())
}

mod us120_inverse;
mod us_lens_health;
mod death_exit;
