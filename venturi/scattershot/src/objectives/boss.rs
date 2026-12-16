//! A boss arena: Mario's position, whether he holds the boss, how far it is,
//! and the boss's own state (position, hit points, action, facing). While
//! Mario holds the boss, his facing and spin rate (the throw's direction and
//! power when swinging Bowser) are keyed too.

use obrrt_core::{St, bhv_addr};
use serde::Deserialize;

use super::util::{bucket, dist, pack_pos, yaw_sector};
use crate::objective::{Cx, LaneRole, Objective};

#[derive(Deserialize)]
pub struct Boss {
    pub bhv: String,
    #[serde(default = "step")]
    pub step: f32,
    #[serde(default = "eight")]
    pub grid_log2: u32,
    /// Angle sectors for the boss's facing and Mario's facing while holding.
    #[serde(default = "sectors")]
    pub sectors: u32,
    /// Mario's angular speed (`angleVel` yaw) per bucket while holding.
    #[serde(default = "spin_step")]
    pub spin_step: f32,
    /// Mario's height above the boss per bucket.
    #[serde(default = "dy_step")]
    pub dy_step: f32,
    /// Whether to emit Mario's `pos` (field 0); atlases that already key Mario's
    /// position in a parent Stage can set `false` to omit duplicate `Boss.pos`.
    #[serde(default = "default_true")]
    pub emit_pos: bool,
    /// Optional coarser grid for `boss_pos` (field 3); defaults to `grid_log2`.
    #[serde(default)]
    pub boss_grid_log2: Option<u32>,
    /// Optional relative angle sectors around the boss (`atan2(m.x - b.x, m.z - b.z) - b.yaw`)
    /// when not held; 0 (default) omits field 11 (`rel_angle`) for backward compatibility.
    #[serde(default)]
    pub rel_sectors: u32,
    /// When `true`, emit nothing if no active boss matches (or if boss is outside `max_dist` / star owned).
    #[serde(default)]
    pub silent_when_absent: bool,
    /// Boss `oAction` values to treat as hidden/inactive (ignored unless Mario is holding the boss).
    #[serde(default)]
    pub ignore_actions: Vec<i32>,
    /// Optional distance cap (`<= 0` disables); silent when `silent_when_absent` and Mario is farther away.
    #[serde(default)]
    pub max_dist: Option<f32>,
    /// Optional clamp for the `dist` bucket (field 2).
    #[serde(default)]
    pub max_dist_bucket: Option<i32>,
    /// Optional `[course, star_index]` — silent once owned (when `silent_when_absent` is true).
    #[serde(default)]
    pub star: Option<[i32; 2]>,
}

fn default_true() -> bool {
    true
}
fn sectors() -> u32 {
    16
}
fn spin_step() -> f32 {
    256.0
}
fn dy_step() -> f32 {
    100.0
}

fn step() -> f32 {
    250.0
}
fn eight() -> u32 {
    8
}

/// Bowser spin tier separating the exact `0xF12` (2.5x super-throw) threshold
/// from weaker `0xC00..=0xF11` throws, signed by spin direction.
fn bowser_spin_tier(av: i16) -> i32 {
    let av = av as i32;
    let tier = match av.abs() {
        0..=0x3FF => 0,
        0x400..=0x7FF => 1,
        0x800..=0xBFF => 2,
        0xC00..=0xF11 => 3,
        _ => 4,
    };
    tier * av.signum()
}

impl Objective for Boss {
    /// pos, held, dist: Mario and the boss. boss_pos, health, boss_action,
    /// boss_yaw: the boss (-1 when it isn't loaded). dy: Mario's height above
    /// it. yaw, spin: Mario's facing and spin rate, only while he holds it.
    /// key_y: monotonic key/Grand Star phase. rel_angle: Mario's angle around
    /// the boss relative to its facing (when `rel_sectors > 0`).
    fn fields(&self) -> &[&'static str] {
        &["pos", "held", "dist", "boss_pos", "health", "boss_action", "boss_yaw", "dy", "yaw", "spin", "key_y", "rel_angle"]
    }

    fn pos_grid(&self) -> Option<u32> {
        let g = if self.emit_pos { self.grid_log2 } else { self.boss_grid_log2.unwrap_or(self.grid_log2) };
        (g > 0).then_some(g)
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some([c, i]) = self.star
            && st.has_star(c as i16, i as u8)
        {
            return;
        }
        let boss_grid = self.boss_grid_log2.unwrap_or(self.grid_log2);
        let bhv = bhv_addr(&self.bhv);
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let mut bosses = objs
            .iter()
            .filter(|o| Some(o.bhv) == bhv && (Some(o.slot) == st.held_slot || !self.ignore_actions.contains(&o.action)));
        // The held one, else the nearest active one.
        let held = bosses.clone().find(|o| Some(o.slot) == st.held_slot);
        let boss = held.or_else(|| bosses.by_ref().min_by(|a, b| dist(a.pos, st.pos).total_cmp(&dist(b.pos, st.pos))));
        if self.silent_when_absent {
            let Some(b) = boss else { return };
            if held.is_none()
                && self.max_dist.is_some_and(|m| m > 0.0 && dist(b.pos, st.pos) > m)
            {
                return;
            }
        }
        if self.emit_pos && self.grid_log2 > 0 {
            cx.put(0, pack_pos(st.pos, self.grid_log2));
        }
        cx.put(1, held.is_some() as i32);
        match boss {
            Some(b) if b.health <= 0 => {
                // Boss is defeated (exploding / spawning key or star): avoid keying oscillating
                // corpse height/dist/yaw; instead track monotonic horizontal distance to the key.
                cx.put(4, 0);
                cx.put(5, b.action);
            }
            Some(b) => {
                if held.is_none() {
                    if self.step > 0.0 {
                        let d = bucket(dist(b.pos, st.pos), self.step);
                        cx.put(2, self.max_dist_bucket.map_or(d, |m| d.clamp(0, m)));
                    }
                    if boss_grid > 0 {
                        cx.put(3, pack_pos(b.pos, boss_grid));
                    }
                    if self.sectors > 0 {
                        cx.put(6, yaw_sector(b.yaw as i16, self.sectors));
                    }
                    if self.dy_step > 0.0 {
                        cx.put(7, bucket(st.pos[1] - b.pos[1], self.dy_step));
                    }
                    if self.rel_sectors > 0 {
                        let to_mario = ((st.pos[0] - b.pos[0]).atan2(st.pos[2] - b.pos[2]) * 65536.0 / std::f32::consts::TAU) as i32;
                        let rel = to_mario.wrapping_sub(b.yaw) as i16;
                        cx.put(11, yaw_sector(rel, self.rel_sectors));
                    }
                }
                cx.put(4, b.health);
                cx.put(5, b.action);
            }
            None => (2..8).for_each(|f| cx.put(f, -1)),
        }
        if held.is_some() {
            cx.put(8, yaw_sector(st.yaw, self.sectors));
            let av = st.angle_vel[1];
            let spin = if self.spin_step <= 0.0 {
                0
            } else if self.spin_step >= 1024.0 {
                bowser_spin_tier(av)
            } else if self.bhv == "bhvBowser" && (av as i32).abs() >= 0xF12 {
                // Keep fine spin_step bucketing below 0xF12, and isolate >= 0xF12
                // into its own super-throw bucket on both signs.
                if av >= 0 {
                    bucket(0xF11 as f32, self.spin_step) + 1
                } else {
                    bucket(-0xF11 as f32, self.spin_step) - 1
                }
            } else {
                bucket(av as f32, self.spin_step)
            };
            cx.put(9, spin);
        } else {
            cx.put(8, -1);
            cx.put(9, 0);
        }
        let key_bhv = bhv_addr("bhvBowserKey");
        let grand_bhv = bhv_addr("bhvGrandStar");
        if let Some(ko) = objs.iter().find(|o| Some(o.bhv) == key_bhv || Some(o.bhv) == grand_bhv) {
            let landing = if Some(ko.bhv) == grand_bhv { [0.0, 0.0, 0.0] } else { ko.pos };
            let hdist_to_landing = ((st.pos[0] - landing[0]).powi(2) + (st.pos[2] - landing[2]).powi(2)).sqrt();
            // Monotonic key/star state: never key oscillating ko.pos[1] across bounces/arcs.
            cx.put(10, 1 + ko.action * 64 + bucket(hdist_to_landing, 200.0).min(31));
        }
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::Boss
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use obrrt_core::{Obj, ObjId, St, bhv_addr};

    use crate::objective::Tree;

    fn mk_obj(bhv_name: &str, slot: u16, pos: [f32; 3], action: i32, health: i32) -> Obj {
        let bhv = bhv_addr(bhv_name).unwrap_or_else(|| panic!("unknown bhv {bhv_name}"));
        Obj {
            id: ObjId { bhv, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] },
            slot,
            bhv,
            pos,
            home: pos,
            interact_type: 0,
            interact_status: 0,
            action,
            health,
            value: 0,
            loot_coins: 0,
            beh_params: 0,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2], raw_1ac: [0; 4],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
        }
    }

    fn mk_st(pos: [f32; 3], held_slot: Option<u16>, av: i16, objs: Vec<Obj>) -> St {
        let mut s = St::default();
        s.pos = pos;
        s.level = 30;
        s.area = 1;
        s.health = 0x880;
        s.holding = held_slot.is_some();
        s.held_slot = held_slot;
        s.angle_vel[1] = av;
        s.objects = Some(Arc::new(objs));
        s
    }

    fn field(key: &[(u16, u8, i32)], id: u16, f: u8) -> Option<i32> {
        key.iter().find(|e| e.0 == id && e.1 == f).map(|e| e.2)
    }

    #[test]
    fn key_y_monotonic_across_bounces_and_grand_star_arc() {
        let tree = Tree::load(
            r#"{"kind": "Root", "children": [
                {"kind": "Boss", "params": {"bhv": "bhvBowser", "emit_pos": false, "boss_grid_log2": 9}}
            ]}"#,
        )
        .unwrap();

        // Bowser Key bouncing up and down during action 0 must keep the exact same key_y,
        // then advance monotonically once it lands (action 1).
        let k_hi = tree.key(&mk_st([500.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvBowser", 1, [500.0, 307.0, 0.0], 4, 0),
            mk_obj("bhvBowserKey", 2, [500.0, 900.0, 0.0], 0, 0),
        ]));
        let k_lo = tree.key(&mk_st([500.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvBowser", 1, [500.0, 307.0, 0.0], 4, 0),
            mk_obj("bhvBowserKey", 2, [500.0, 340.0, 0.0], 0, 0),
        ]));
        let k_bounce = tree.key(&mk_st([500.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvBowser", 1, [500.0, 307.0, 0.0], 4, 0),
            mk_obj("bhvBowserKey", 2, [500.0, 620.0, 0.0], 0, 0),
        ]));
        let k_landed = tree.key(&mk_st([500.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvBowser", 1, [500.0, 307.0, 0.0], 4, 0),
            mk_obj("bhvBowserKey", 2, [500.0, 307.0, 0.0], 1, 0),
        ]));
        assert_eq!(field(&k_hi, 1, 0), None, "emit_pos=false omits Boss.pos");
        assert_eq!(field(&k_hi, 1, 10), Some(1));
        assert_eq!(field(&k_lo, 1, 10), Some(1));
        assert_eq!(field(&k_bounce, 1, 10), Some(1));
        assert_eq!(field(&k_landed, 1, 10), Some(65));

        // Grand Star uses [0, 0, 0] as landing target regardless of ko.pos during its arc.
        let g0 = tree.key(&mk_st([50.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvGrandStar", 3, [1200.0, 400.0, 800.0], 0, 0),
        ]));
        let g1_arc = tree.key(&mk_st([50.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvGrandStar", 3, [600.0, 950.0, 200.0], 1, 0),
        ]));
        let g2_hover = tree.key(&mk_st([50.0, 307.0, 0.0], None, 0, vec![
            mk_obj("bhvGrandStar", 3, [0.0, 507.0, 0.0], 2, 0),
        ]));
        assert_eq!(field(&g0, 1, 10), Some(1));
        assert_eq!(field(&g1_arc, 1, 10), Some(65));
        assert_eq!(field(&g2_hover, 1, 10), Some(129));
    }

    #[test]
    fn bowser_spin_tier_separates_super_throw_0xf12() {
        let coarse = Tree::load(
            r#"{"kind": "Root", "children": [{"kind": "Boss", "params": {"bhv": "bhvBowser", "spin_step": 1024}}]}"#,
        )
        .unwrap();
        let spin_of = |t: &Tree, av: i16| {
            let k = t.key(&mk_st([0.0, 307.0, 0.0], Some(1), av, vec![
                mk_obj("bhvBowser", 1, [0.0, 307.0, 0.0], 0, 3),
            ]));
            field(&k, 1, 9).unwrap()
        };
        let disabled = Tree::load(
            r#"{"kind":"Root","children":[{"kind":"Boss","params":{"bhv":"bhvBowser","spin_step":0}}]}"#,
        ).unwrap();
        assert_eq!(spin_of(&disabled, 0x1000), 0);
        assert_eq!(spin_of(&disabled, -0x1000), 0);
        // Explicit 0xF12 super-throw tier for spin_step >= 1024.
        assert_eq!(spin_of(&coarse, 0), 0);
        assert_eq!(spin_of(&coarse, 0x3FF), 0);
        assert_eq!(spin_of(&coarse, 0x400), 1);
        assert_eq!(spin_of(&coarse, 0x7FF), 1);
        assert_eq!(spin_of(&coarse, 0x800), 2);
        assert_eq!(spin_of(&coarse, 0xBFF), 2);
        assert_eq!(spin_of(&coarse, 0xC00), 3);
        assert_eq!(spin_of(&coarse, 0xF11), 3);
        assert_eq!(spin_of(&coarse, 0xF12), 4);
        assert_eq!(spin_of(&coarse, 0x1000), 4);
        assert_eq!(spin_of(&coarse, -0xF11), -3);
        assert_eq!(spin_of(&coarse, -0xF12), -4);
        assert_ne!(spin_of(&coarse, 0xC00), spin_of(&coarse, 0xF12));

        // Default fine spin_step (256) also separates 0xF11 from 0xF12 on both signs.
        let fine = Tree::load(
            r#"{"kind": "Root", "children": [{"kind": "Boss", "params": {"bhv": "bhvBowser"}}]}"#,
        )
        .unwrap();
        assert_eq!(spin_of(&fine, 1024), 4);
        assert_ne!(spin_of(&fine, 0xF11), spin_of(&fine, 0xF12));
        assert_ne!(spin_of(&fine, -0xF11), spin_of(&fine, -0xF12));
    }

    #[test]
    fn rel_sectors_separates_front_flank_and_behind_at_same_dist() {
        let with_rel = Tree::load(
            r#"{"kind": "Root", "children": [{"kind": "Boss", "params": {"bhv": "bhvBowser", "step": 400, "rel_sectors": 8}}]}"#,
        )
        .unwrap();
        let without_rel = Tree::load(
            r#"{"kind": "Root", "children": [{"kind": "Boss", "params": {"bhv": "bhvBowser", "step": 400}}]}"#,
        )
        .unwrap();

        let eval_rel = |t: &Tree, mpos: [f32; 3], byaw: i32| {
            let mut b = mk_obj("bhvBowser", 1, [0.0, 307.0, 0.0], 0, 3);
            b.yaw = byaw;
            let k = t.key(&mk_st(mpos, None, 0, vec![b]));
            (field(&k, 1, 2), field(&k, 1, 11))
        };

        // Default rel_sectors = 0 omits field 11 for backward compatibility.
        assert_eq!(eval_rel(&without_rel, [0.0, 307.0, 240.0], 0), (Some(0), None));

        // At 240u (all in dist = 0), front / right flank / behind / left flank get distinct rel_angle bins.
        let (d_front, r_front) = eval_rel(&with_rel, [0.0, 307.0, 240.0], 0);
        let (d_right, r_right) = eval_rel(&with_rel, [240.0, 307.0, 0.0], 0);
        let (d_back, r_back) = eval_rel(&with_rel, [0.0, 307.0, -240.0], 0);
        let (d_left, r_left) = eval_rel(&with_rel, [-240.0, 307.0, 0.0], 0);
        assert_eq!([d_front, d_right, d_back, d_left], [Some(0); 4]);
        assert_eq!([r_front, r_right, r_back, r_left], [Some(0), Some(2), Some(4), Some(6)]);

        // Rotation invariant: Bowser facing +x (0x4000) with Mario at +x is front (0), at -x is behind (4).
        assert_eq!(eval_rel(&with_rel, [240.0, 307.0, 0.0], 0x4000).1, Some(0));
        assert_eq!(eval_rel(&with_rel, [-240.0, 307.0, 0.0], 0x4000).1, Some(4));
    }

    #[test]
    fn ghost_hunt_big_boo_flight_silent_while_hidden_and_bounded_under_16v() {
        let tree = Tree::load(
            r#"{"kind": "Root", "children": [{
                "kind": "Boss",
                "name": "BBHGhostHuntBigBooFlight",
                "params": {
                    "bhv": "bhvGhostHuntBigBoo",
                    "star": [5, 0],
                    "emit_pos": false,
                    "silent_when_absent": true,
                    "ignore_actions": [0],
                    "max_dist": 1500.0,
                    "boss_grid_log2": 0,
                    "step": 0.0,
                    "sectors": 0,
                    "rel_sectors": 0,
                    "dy_step": 0
                }
            }]}"#,
        )
        .unwrap();

        let boss_fields = |s: &St| -> Vec<(u8, i32)> {
            tree.key(s).into_iter().filter(|e| e.0 == 1).map(|e| (e.1, e.2)).collect()
        };

        // Hidden (action == 0, waiting for 5 small Boos): 100% silent!
        let hidden = mk_st([0.0; 3], None, 0, vec![mk_obj("bhvGhostHuntBigBoo", 1, [200.0, 0.0, 0.0], 0, 3)]);
        assert!(boss_fields(&hidden).is_empty(), "hidden Big Boo (action=0) must be silent");

        // No Big Boo loaded: silent!
        assert!(boss_fields(&mk_st([0.0; 3], None, 0, vec![])).is_empty());

        // Far away (> 1500u): silent!
        let far = mk_st([3000.0, 0.0, 0.0], None, 0, vec![mk_obj("bhvGhostHuntBigBoo", 1, [0.0; 3], 1, 3)]);
        assert!(boss_fields(&far).is_empty(), "far Big Boo (> 1500u) must be silent");

        // Star [5, 0] already owned: silent!
        let mut owned = mk_st([200.0, 0.0, 0.0], None, 0, vec![mk_obj("bhvGhostHuntBigBoo", 1, [0.0; 3], 1, 3)]);
        owned.course_stars[4] |= 1;
        assert!(boss_fields(&owned).is_empty(), "Big Boo flight must be silent once star [5, 0] is owned");

        // Exhaustive fight sweep across positions, yaws, health 0..=3, actions 1..=4: strictly <= 12v!
        let mut seen = std::collections::BTreeSet::new();
        for hp in 0..=3 {
            for act in 1..=4 {
                for &x in &[100.0f32, 600.0, 1200.0] {
                    for &yaw in &[0i32, 8192, 16384, -16384] {
                        let mut b = mk_obj("bhvGhostHuntBigBoo", 1, [x, 100.0, -x], act, hp);
                        b.yaw = yaw;
                        let k = boss_fields(&mk_st([x + 150.0, 0.0, -x], None, 0, vec![b]));
                        if !k.is_empty() {
                            seen.insert(k);
                        }
                    }
                }
            }
        }
        assert!(seen.len() <= 16, "BBHGhostHuntBigBooFlight must stay <= 16v, got {}", seen.len());
    }
}
