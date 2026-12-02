//! Technique lenses: fine resolution in a small region, and the side of a
//! door or gate.

use obrrt_core::{St, bhv_addr};
use serde::Deserialize;

use super::util::{ActionGroup, action_class, bucket, dist, in_box, pack_pos, side, yaw_bucket, yaw_sector};
use crate::objective::{Cx, Objective};

/// A region (a sphere `center`/`radius`, or a box `min`/`max`) where the
/// key gets fine: position, forward speed (buckets of `speed_step`), facing
/// (`yaw_sectors`) and action (classes, see `actions`), and the children. Outside it, while |forward speed| > `payoff_speed` (the trick's
/// speed being spent), a `payoff` tag and the speed; otherwise nothing.
#[derive(Deserialize)]
pub struct Lens {
    pub center: Option<[f32; 3]>,
    pub radius: Option<f32>,
    pub min: Option<[f32; 3]>,
    pub max: Option<[f32; 3]>,
    #[serde(default = "six")]
    pub grid_log2: u32,
    /// Forward speed per bucket; 0 leaves it out of the key.
    #[serde(default = "four")]
    pub speed_step: f32,
    /// Vertical speed per bucket; 0 (the default) leaves it out of the key.
    #[serde(default)]
    pub vspeed_step: f32,
    #[serde(default = "sixteen")]
    pub yaw_sectors: u32,
    pub payoff_speed: Option<f32>,
    /// Only active while an object with this behaviour (e.g. `bhvCameraLakitu`)
    /// is loaded, and, with `while_param2`, whose second behaviour-parameter
    /// byte (`oBehParams2ndByte`) is that. Otherwise the lens writes nothing.
    pub while_object: Option<String>,
    pub while_param2: Option<u32>,
    /// Mario is "caught" (e.g. by Lakitu's intro dialog) when his action is in
    /// one of `caught_actions` or the open dialog is `caught_dialog`. The key
    /// is then just `caught`, whatever else is going on: all caught states
    /// (with the same level, keys and stars) share one cell.
    #[serde(default)]
    pub caught_actions: Vec<ActionGroup>,
    pub caught_dialog: Option<i16>,
    /// A direction on the ground (x, z) to face: with it, `yaw` is fine within
    /// `yaw_fine_deg` of that direction (`yaw_fine_sectors` buckets, odd so the direction is mid-bucket) and coarse
    /// elsewhere (`yaw_coarse_sectors` buckets, odd, for the rest of the circle),
    /// instead of `yaw_sectors` equal ones.
    pub yaw_toward: Option<[f32; 2]>,
    #[serde(default = "forty_five")]
    pub yaw_fine_deg: f32,
    #[serde(default = "seven")]
    pub yaw_fine_sectors: u32,
    #[serde(default = "three")]
    pub yaw_coarse_sectors: u32,
    /// The actions told apart, in class order (class 0 is every other one):
    /// `action` is 1 + the index of the first group Mario's action is in.
    #[serde(default = "default_actions")]
    pub actions: Vec<ActionGroup>,
    /// Time-phase quantization step in frames; 0 (the default) leaves `phase` out of the key.
    #[serde(default)]
    pub phase_step: u32,
    /// Optional modulo bin count for `phase`; 0 keeps the raw `t / phase_step` bucket unbounded.
    #[serde(default)]
    pub phase_bins: u32,
}

fn forty_five() -> f32 {
    45.0
}
fn seven() -> u32 {
    7
}
fn three() -> u32 {
    3
}
fn thirty() -> u32 {
    30
}
fn eight() -> u32 {
    8
}
fn four_u32() -> u32 {
    4
}

fn default_actions() -> Vec<ActionGroup> {
    vec![ActionGroup::Walking, ActionGroup::LongJump]
}

fn six() -> u32 {
    6
}
fn four() -> f32 {
    4.0
}
fn sixteen() -> u32 {
    16
}

/// Passive time-phase preset over [`Lens`]: partitions states inside a region
/// by `(zone_frames / phase_step) % phase_bins` (falling back to `st.frame`)
/// with `speed_step: 0`, `payoff_speed: None`, `yaw_sectors: 4`, `actions: []`,
/// so `sub_prog == 0` and it never hijacks frontier selection.
#[derive(Deserialize)]
pub struct PhaseLens {
    pub center: Option<[f32; 3]>,
    pub radius: Option<f32>,
    pub min: Option<[f32; 3]>,
    pub max: Option<[f32; 3]>,
    #[serde(default = "six")]
    pub grid_log2: u32,
    #[serde(default)]
    pub speed_step: f32,
    #[serde(default)]
    pub vspeed_step: f32,
    #[serde(default = "four_u32")]
    pub yaw_sectors: u32,
    #[serde(default)]
    pub payoff_speed: Option<f32>,
    pub while_object: Option<String>,
    pub while_param2: Option<u32>,
    #[serde(default)]
    pub caught_actions: Vec<ActionGroup>,
    pub caught_dialog: Option<i16>,
    pub yaw_toward: Option<[f32; 2]>,
    #[serde(default = "forty_five")]
    pub yaw_fine_deg: f32,
    #[serde(default = "seven")]
    pub yaw_fine_sectors: u32,
    #[serde(default = "three")]
    pub yaw_coarse_sectors: u32,
    #[serde(default)]
    pub actions: Vec<ActionGroup>,
    #[serde(default = "thirty")]
    pub phase_step: u32,
    #[serde(default = "eight")]
    pub phase_bins: u32,
}

impl From<PhaseLens> for Lens {
    fn from(p: PhaseLens) -> Lens {
        Lens {
            center: p.center,
            radius: p.radius,
            min: p.min,
            max: p.max,
            grid_log2: p.grid_log2,
            speed_step: p.speed_step,
            vspeed_step: p.vspeed_step,
            yaw_sectors: p.yaw_sectors,
            payoff_speed: p.payoff_speed.filter(|&v| v > 0.0),
            while_object: p.while_object,
            while_param2: p.while_param2,
            caught_actions: p.caught_actions,
            caught_dialog: p.caught_dialog,
            yaw_toward: p.yaw_toward,
            yaw_fine_deg: p.yaw_fine_deg,
            yaw_fine_sectors: p.yaw_fine_sectors,
            yaw_coarse_sectors: p.yaw_coarse_sectors,
            actions: p.actions,
            phase_step: p.phase_step,
            phase_bins: p.phase_bins,
        }
    }
}

impl Lens {
    /// Whether the `while_object` condition holds (always, without one).
    fn active(&self, st: &St) -> bool {
        let Some(name) = &self.while_object else { return true };
        let Some(bhv) = bhv_addr(name) else { return false };
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        objs.iter().any(|o| o.bhv == bhv && self.while_param2.is_none_or(|p| (o.beh_params >> 16) & 0xFF == p))
    }

    pub fn inside(&self, p: [f32; 3]) -> bool {
        let sphere = match (self.center, self.radius) {
            (Some(c), Some(r)) => dist(p, c) < r,
            _ => false,
        };
        let boxed = match (self.min, self.max) {
            (Some(lo), Some(hi)) => in_box(p, lo, hi),
            _ => false,
        };
        sphere || boxed
    }
}

impl Objective for Lens {
    fn fields(&self) -> &[&'static str] {
        &["pos", "hspeed", "yaw", "action", "payoff", "vspeed", "caught", "phase"]
    }

    fn pos_grid(&self) -> Option<u32> {
        Some(self.grid_log2)
    }

    fn needs_objects(&self) -> bool {
        self.while_object.is_some()
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if !self.active(st) {
            return;
        }
        if self.caught_dialog == Some(st.dialog) || self.caught_actions.iter().any(|g| g.contains(st.action)) {
            cx.absorb(6, 1);
            return;
        }
        if self.inside(st.pos) {
            cx.put(0, pack_pos(st.pos, self.grid_log2));
            if self.speed_step > 0.0 {
                cx.put(1, bucket(st.forward_vel, self.speed_step));
            }
            if self.vspeed_step > 0.0 {
                cx.put(5, bucket(st.vel[1], self.vspeed_step));
            }
            cx.put(2, match self.yaw_toward {
                // sm64 yaw 0 faces +z and grows towards +x.
                Some([x, z]) => {
                    let target = (x.atan2(z) / std::f32::consts::TAU * 65536.0).round() as i32 as i16;
                    let range = (self.yaw_fine_deg / 360.0 * 65536.0) as i32;
                    yaw_bucket(st.yaw, target, range, self.yaw_fine_sectors, self.yaw_coarse_sectors)
                }
                None => yaw_sector(st.yaw, self.yaw_sectors),
            });
            cx.put(3, action_class(st.action, &self.actions));
            if self.phase_step > 0 {
                let t = cx.zone_frames().unwrap_or(st.frame);
                let raw = t / self.phase_step;
                let bin = if self.phase_bins > 0 { (raw % self.phase_bins) as i32 } else { raw as i32 };
                cx.put(7, bin);
            }
            cx.all_children();
        } else if self.payoff_speed.is_some_and(|v| v > 0.0 && st.forward_vel.abs() > v) {
            cx.put(4, 1);
            cx.put(1, bucket(st.forward_vel, if self.speed_step > 0.0 { self.speed_step } else { 4.0 }));
        }
    }
}

/// Within `radius` of `point`: which side of the plane through it (normal
/// `normal`) Mario is on, 1 on the side the normal points to.
#[derive(Deserialize)]
pub struct Side {
    pub point: [f32; 3],
    pub normal: [f32; 3],
    pub radius: f32,
}

impl Objective for Side {
    fn fields(&self) -> &[&'static str] {
        &["side"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if dist(st.pos, self.point) < self.radius {
            cx.put(0, side(st.pos, self.point, self.normal));
        }
    }
}

#[cfg(test)]
mod tests {
    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn phase_lens_emits_wrapped_phase_inside_and_nothing_outside() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "PhaseLens",
                    "name": "MovingPlatformTiming",
                    "params": { "center": [1000.0, 200.0, -500.0], "radius": 300.0 }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert_eq!(tree.insts[1].kind, "PhaseLens");
        assert_eq!(tree.insts[1].fields[7], "phase");

        let mut inside = st([1050.0, 200.0, -480.0], 45.0, 19, 1, 1);
        inside.frame = 9999; // zone_frames should override st.frame when supplied

        // Defaults: phase_step = 30, phase_bins = 8, speed_step = 0, payoff_speed = None.
        let k0 = tree.key_with_zone_frames(&inside, Some(0));
        let k1 = tree.key_with_zone_frames(&inside, Some(30));
        let k7 = tree.key_with_zone_frames(&inside, Some(210));
        let k8 = tree.key_with_zone_frames(&inside, Some(240)); // wraps 8 % 8 == 0

        let phase_of = |k: &[(u16, u8, i32)]| k.iter().find(|e| e.0 == 1 && e.1 == 7).map(|e| e.2);
        assert_eq!(phase_of(&k0), Some(0));
        assert_eq!(phase_of(&k1), Some(1));
        assert_eq!(phase_of(&k7), Some(7));
        assert_eq!(phase_of(&k8), Some(0), "phase bin must wrap cleanly modulo phase_bins");
        assert_ne!(k0, k1);
        assert_eq!(k0, k8);

        // Passive: no hspeed (field 1) and no payoff (field 4) emitted.
        assert!(!k0.iter().any(|e| e.0 == 1 && e.1 == 1));
        assert!(!k0.iter().any(|e| e.0 == 1 && e.1 == 4));

        // Without zone_frames, falls back to st.frame: 9999 / 30 = 333, 333 % 8 = 5.
        let kf = tree.key(&inside);
        assert_eq!(phase_of(&kf), Some(5));

        // Outside radius, even at very high forward_vel, PhaseLens emits nothing (0 payoff!).
        let outside = st([5000.0, 200.0, -500.0], 120.0, 19, 1, 1);
        let k_out = tree.key_with_zone_frames(&outside, Some(45));
        assert!(
            !k_out.iter().any(|e| e.0 == 1),
            "PhaseLens outside radius must emit nothing (and never emit payoff)"
        );
    }

    #[test]
    fn lens_optional_phase_step_and_unbounded_bins() {
        let json = r#"{
            "kind": "Lens",
            "params": { "center": [0.0, 0.0, 0.0], "radius": 100.0, "phase_step": 15, "phase_bins": 0, "payoff_speed": 0 }
        }"#;
        let tree = Tree::load(json).unwrap();
        let s_in = st([0.0, 0.0, 0.0], 10.0, 19, 1, 1);
        let k = tree.key_with_zone_frames(&s_in, Some(150));
        assert_eq!(k.iter().find(|e| e.0 == 0 && e.1 == 7).map(|e| e.2), Some(10));

        // payoff_speed: 0 must not trigger payoff outside the lens.
        let s_out = st([500.0, 0.0, 0.0], 80.0, 19, 1, 1);
        let k_out = tree.key_with_zone_frames(&s_out, Some(150));
        assert!(k_out.is_empty());
    }
}
