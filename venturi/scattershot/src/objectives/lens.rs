//! Technique lenses: fine resolution in a small region, and the side of a
//! door or gate.

use obrrt_core::{St, bhv_addr};
use serde::Deserialize;

use super::util::{ActionGroup, action_class, bucket, dist, in_box, pack_pos, side, yaw_bucket, yaw_sector};
use crate::objective::{Cx, LaneRole, Objective};

/// Preserve phase without repeating the parent Stage's spatial key.
#[derive(Deserialize)]
pub struct PauseGtLens {
    level: u16,
    area: Option<u8>,
    center: [f32; 3],
    radius: f32,
    gt_mod: u32,
}

impl Objective for PauseGtLens {
    fn fields(&self) -> &[&'static str] { &["gt"] }

    fn eval(&self, s: &St, cx: &mut Cx) {
        if s.level == self.level && self.area.is_none_or(|a| a == s.area)
            && dist(s.pos, self.center) <= self.radius
        {
            cx.put(0, (s.global_timer % self.gt_mod.clamp(2, 16)) as i32);
            cx.all_children();
        }
    }
}

#[derive(Deserialize)]
pub struct HolpFreezeLens {
    level: u16,
    area: Option<u8>,
    center: Option<[f32; 3]>,
    radius: Option<f32>,
}

impl Objective for HolpFreezeLens {
    fn fields(&self) -> &[&'static str] { &["hold_flash_distance"] }

    fn eval(&self, s: &St, cx: &mut Cx) {
        let flashing = s.invinc_timer > 0;
        if s.level != self.level || self.area.is_some_and(|a| a != s.area)
            || !(s.holding || flashing)
        {
            return;
        }
        match (self.center, self.radius) {
            (None, None) => (),
            (Some(c), Some(r)) if dist(s.pos, c) <= r => (),
            _ => return,
        }
        let d = s.hdist(s.holp);
        if d.is_finite() {
            let tier = [80., 250., 600.].partition_point(|&threshold| d >= threshold);
            cx.put(0, (s.holding as i32) * 8 + (flashing as i32) * 4 + tier as i32);
            cx.all_children();
        }
    }
}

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
    /// Optional sorted vertical Y thresholds (e.g. `[1730.0, 1930.0]` for WDW low/mid/high painting
    /// water tiers), emitting `0..=y_tiers.len()` in field 8 (`y_tier`) with zero spatial grid bloat.
    #[serde(default)]
    pub y_tiers: Vec<f32>,
    /// Optional 1-based course ID (`1..=15`); when set, lens is silent once all 7 stars (`0..=6`)
    /// of that course are collected.
    #[serde(default)]
    pub incomplete_course: Option<i16>,
    /// v103: optional inclusive total-star window (`st.stars`); outside it the lens is
    /// 100% silent (e.g. `CourtyardChaseYaw` `max_stars: 30` stops keying the
    /// courtyard once the BBH entry is behind the route).
    #[serde(default)]
    pub min_stars: Option<i16>,
    #[serde(default)]
    pub max_stars: Option<i16>,
    /// Optional symmetric clamp `[-m..=m]` on the `hspeed` bucket (field 1).
    #[serde(default)]
    pub max_speed_bucket: Option<i32>,
    /// Optional symmetric clamp `[-m..=m]` on the `vspeed` bucket (field 5).
    #[serde(default)]
    pub max_vspeed_bucket: Option<i32>,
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
/// strictly by `(zone_frames / phase_step) % phase_bins` (falling back to `st.frame`)
/// with `grid_log2: 0` (inherits the enclosing Stage's spatial grid — NEVER subdividing
/// into 64u voxels!), `speed_step: 0`, `payoff_speed: None`, `yaw_sectors: 0`, `actions: []`,
/// so distinct values are bounded by `<= phase_bins` and `sub_prog == 0`.
#[derive(Deserialize)]
pub struct PhaseLens {
    pub center: Option<[f32; 3]>,
    pub radius: Option<f32>,
    pub min: Option<[f32; 3]>,
    pub max: Option<[f32; 3]>,
    #[serde(default)]
    pub grid_log2: u32,
    #[serde(default)]
    pub speed_step: f32,
    #[serde(default)]
    pub vspeed_step: f32,
    #[serde(default)]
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
            y_tiers: Vec::new(),
            incomplete_course: None,
            min_stars: None,
            max_stars: None,
            max_speed_bucket: None,
            max_vspeed_bucket: None,
        }
    }
}

impl Lens {
    /// Whether `incomplete_course` and `while_object` conditions hold.
    fn active(&self, st: &St) -> bool {
        if self.min_stars.is_some_and(|m| st.stars < m) || self.max_stars.is_some_and(|m| st.stars > m) {
            return false;
        }
        if let Some(c) = self.incomplete_course
            && (1..=15).contains(&c)
            && (st.course_stars[(c - 1) as usize] & 0x7F) == 0x7F
        {
            return false;
        }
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

/// Effective horizontal speed for `Lens` bucketing: keeps `forward_vel`'s sign
/// for negative BLJ speeds (`fv < -1.0`), while picking up pole-/slide-stored
/// horizontal velocity (`vel[0].hypot(vel[2])`, e.g. BitFS pole slide with
/// `fv == 0.0, vel == (146.6, 0, -146.6)` -> `hs = 207.3`) so dead `0`-speed
/// drops never evict stored hyperspeed cells.
#[inline]
fn lens_hspeed(st: &St) -> f32 {
    let hs = st.vel[0].hypot(st.vel[2]);
    let fv = st.forward_vel;
    let mag = fv.abs().max(hs);
    if fv < -1.0 { -mag } else { mag }
}

impl Objective for Lens {
    fn fields(&self) -> &[&'static str] {
        &["pos", "hspeed", "yaw", "action", "payoff", "vspeed", "caught", "phase", "y_tier"]
    }

    fn pos_grid(&self) -> Option<u32> {
        (self.grid_log2 > 0).then_some(self.grid_log2)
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
        let clamp_opt = |v: i32, lim: Option<i32>| lim.map_or(v, |m| v.clamp(-m.abs(), m.abs()));
        if self.inside(st.pos) {
            if self.grid_log2 > 0 {
                cx.put(0, pack_pos(st.pos, self.grid_log2));
            }
            if self.speed_step > 0.0 {
                cx.put(1, clamp_opt(bucket(lens_hspeed(st), self.speed_step), self.max_speed_bucket));
            }
            if self.vspeed_step > 0.0 {
                cx.put(5, clamp_opt(bucket(st.vel[1], self.vspeed_step), self.max_vspeed_bucket));
            }
            if self.yaw_toward.is_some() || self.yaw_sectors > 0 {
                cx.put(2, match self.yaw_toward {
                    // sm64 yaw 0 faces +z and grows towards +x.
                    Some([x, z]) => {
                        let target = (x.atan2(z) / std::f32::consts::TAU * 65536.0).round() as i32 as i16;
                        let range = (self.yaw_fine_deg / 360.0 * 65536.0) as i32;
                        yaw_bucket(st.yaw, target, range, self.yaw_fine_sectors, self.yaw_coarse_sectors)
                    }
                    None => yaw_sector(st.yaw, self.yaw_sectors),
                });
            }
            if !self.actions.is_empty() {
                cx.put(3, action_class(st.action, &self.actions));
            }
            if self.phase_step > 0 {
                let t = cx.zone_frames().unwrap_or(st.frame);
                let raw = t / self.phase_step;
                let bin = if self.phase_bins > 0 { (raw % self.phase_bins) as i32 } else { raw as i32 };
                cx.put(7, bin);
            }
            if !self.y_tiers.is_empty() {
                let tier = self.y_tiers.iter().filter(|&&t| st.pos[1] >= t).count() as i32;
                cx.put(8, tier);
            }
            cx.all_children();
        } else if self.payoff_speed.is_some_and(|v| v > 0.0 && lens_hspeed(st).abs() > v) {
            cx.put(4, 1);
            let step = if self.speed_step > 0.0 { self.speed_step } else { 4.0 };
            cx.put(1, clamp_opt(bucket(lens_hspeed(st), step), self.max_speed_bucket));
        }
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::Payoff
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
    /// The side is the milestone here; in other lenses it is only a position.
    fn milestone_mask(&self) -> u32 {
        1
    }
}

fn one_u32() -> u32 {
    1
}

/// Generalized mid-stage RNG / `gGlobalTimer` choke-point lens: usable anywhere
/// in a Stage (mid-TTC, mid-100c, pre-visit hub, or any 3D region/condition) to
/// keep `rng_buckets` distinct `gRandomSeed16` values (plus optional `gt_mod`
/// phase and exact `target_seeds` priority lane) alive side-by-side without
/// overwriting each other (`m * n -> m + n`, `x * y * z -> x + y + z + c`).
#[derive(Deserialize)]
pub struct RngLens {
    pub level: Option<u16>,
    pub area: Option<u8>,
    pub center: Option<[f32; 3]>,
    pub radius: Option<f32>,
    pub min: Option<[f32; 3]>,
    pub max: Option<[f32; 3]>,
    /// Optional coarse position grid (`0` omits `pos`, collapsing the choke
    /// box onto pure `(rng, gt)` buckets).
    #[serde(default)]
    pub grid_log2: u32,
    /// Number of RNG buckets (`1..=65536`, default `16`). Values `< 65536` hash
    /// `st.rng_seed` uniformly via 32-bit FNV-1a; `>= 65536` keys exact `rng_seed`.
    #[serde(default = "sixteen")]
    pub rng_buckets: u32,
    /// Optional exact `gRandomSeed16` values at this lens's checkpoint:
    /// matching emits `hit = 1` (dedicated Milestone Lane) and exact `rng_seed`.
    #[serde(default, deserialize_with = "sorted_target_seeds")]
    pub target_seeds: Vec<u16>,
    /// Optional path to a JSON file containing passing `target_seeds` (array of `u16`
    /// or `{"target_seeds": [...]}`), resolved relative to the atlas directory by
    /// `engine/src/rng_lut::expand_atlas` at load time.
    #[serde(default)]
    pub target_seeds_file: Option<String>,
    /// Optional sorted passing `gGlobalTimer` phases (`(gGlobalTimer / gt_step) % gt_mod`).
    /// When non-empty and `gt_mod > 0`, `hit = 1` requires the current `gt` phase to be in
    /// `target_gt_mods` (combined with `target_seeds` when non-empty, or standalone when
    /// `target_seeds` is empty for pure `gt`-phase passing basins).
    #[serde(default, deserialize_with = "sorted_target_gt_mods")]
    pub target_gt_mods: Vec<u32>,
    /// Optional `gGlobalTimer` modulo (`0` omits `gt`).
    #[serde(default)]
    pub gt_mod: u32,
    /// Divisor applied to `gGlobalTimer` before `gt_mod` (default `1`).
    #[serde(default = "one_u32")]
    pub gt_step: u32,
    pub while_object: Option<String>,
    pub while_param2: Option<u32>,
    pub min_coins: Option<i16>,
    pub max_coins: Option<i16>,
    /// Optional inclusive star-count bounds, for lenses limited to a visit.
    pub min_stars: Option<i16>,
    pub max_stars: Option<i16>,
    /// Optional TTC clock speed filter (`0=slow, 1=fast, 2=random, 3=stopped`).
    pub ttc_speed: Option<u8>,
    /// Skip cutscenes and menus when only the controllable approach matters.
    #[serde(default)]
    pub controllable_only: bool,
    /// v96: optional `|forward_vel|` ceiling. Above it the lens drops its RNG
    /// key and emits only a monotone speed tier `fv = min((|fv| - max_fv) / fv_step,
    /// fv_tiers - 1)` (field 4), e.g. `TTCLowerRng` `max_fv: 150` stops splitting
    /// BLJ build-up frames on the lower ladder (`y ~ -4407`) by RNG (40-45% of
    /// V097 cells, 0 hits) while slow approaches / pendulum dives stay RNG-keyed.
    /// Emitting a tier (not silence) keeps the ladder's A/B position oscillation
    /// from re-entering the same bucket (audit loops).
    #[serde(default)]
    pub max_fv: Option<f32>,
    /// Speed-tier width above `max_fv` (default `100`).
    #[serde(default = "hundred_f32")]
    pub fv_step: f32,
    /// Number of speed tiers above `max_fv` (default `6`, i.e. `<= 6v`).
    #[serde(default = "six_u32")]
    pub fv_tiers: u32,
    /// v98: optional star-count ceiling for the slow RNG key. While `stars > rng_max_stars`
    /// the slow branch (`|fv| <= max_fv`, or every frame without `max_fv`) is silent
    /// (no `rng`/`gt`/`hit`/`pos`), while the `max_fv` speed tier still fires. E.g.
    /// `TTCLowerRng` `rng_max_stars: 116` keeps the 16 RNG buckets for the earlier TTC
    /// visits (112..116 stars, where the audit loops need them) but stops splitting the
    /// V097 (`TTC:S5`, 117 stars) slow opening 16 ways (45% / 86% of cells, 0 hits).
    #[serde(default)]
    pub rng_max_stars: Option<i16>,
    /// Optional declarative soft mid-zone stitch config (`bridge_frames`, `rng_match`, `radius`).
    #[serde(default)]
    pub stitch: Option<crate::objective::StitchSpec>,
}

fn hundred_f32() -> f32 {
    100.0
}

fn six_u32() -> u32 {
    6
}

fn sorted_target_seeds<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Vec<u16>, D::Error> {
    let mut seeds = Vec::<u16>::deserialize(input)?;
    seeds.sort_unstable();
    seeds.dedup();
    Ok(seeds)
}

fn sorted_target_gt_mods<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Vec<u32>, D::Error> {
    let mut mods = Vec::<u32>::deserialize(input)?;
    mods.sort_unstable();
    mods.dedup();
    Ok(mods)
}

/// v102: runtime `--rng-targets` LFSR-proximity tier for castle-hub RNG lenses
/// (`L6`/`L16`/`L26`, pre-painting/cage). `None` (legacy key, 100% unchanged)
/// when `targets` is empty or the lens is not a hub lens; otherwise the compact
/// monotone log tier `0..=8` of the exact forward LFSR distance to the nearest
/// target (`0` = exact hit). Zero hardcoded atlas seeds, zero spatial grid.
pub(crate) fn hub_ladder_tier(level: Option<u16>, seed: u16, targets: &[u16]) -> Option<i32> {
    if targets.is_empty() || !level.is_some_and(obrrt_core::is_hub_level) {
        return None;
    }
    Some(obrrt_core::rng::lfsr_dist_tier(obrrt_core::rng::min_lfsr_forward_dist(seed, targets)))
}

impl RngLens {
    fn conditions_met(&self, st: &St) -> bool {
        if let Some(l) = self.level && st.level != l {
            return false;
        }
        if let Some(a) = self.area && st.area != a {
            return false;
        }
        if let Some(mc) = self.min_coins && (st.coins as i16) < mc {
            return false;
        }
        if let Some(mc) = self.max_coins && (st.coins as i16) > mc {
            return false;
        }
        if self.min_stars.is_some_and(|n| st.stars < n) || self.max_stars.is_some_and(|n| st.stars > n) {
            return false;
        }
        if let Some(ts) = self.ttc_speed && st.ttc_speed != ts {
            return false;
        }
        if self.controllable_only
            && (!st.controllable()
                || (st.time_stop & super::busy::TIME_STOP_ENABLED) != 0
                || st.delayed_warp_op != 0
                || st.transition != 0)
        {
            return false;
        }
        if let Some(name) = &self.while_object {
            let Some(bhv) = bhv_addr(name) else { return false };
            let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
            if !objs.iter().any(|o| o.bhv == bhv && self.while_param2.is_none_or(|p| (o.beh_params >> 16) & 0xFF == p)) {
                return false;
            }
        }
        true
    }

    fn in_region(&self, pos: [f32; 3], margin: f32) -> bool {
        let has_region = (self.center.is_some() && self.radius.is_some()) || (self.min.is_some() && self.max.is_some());
        if !has_region {
            return true;
        }
        let sphere = match (self.center, self.radius) {
            (Some(c), Some(r)) => dist(pos, c) < r + margin,
            _ => false,
        };
        let boxed = match (self.min, self.max) {
            (Some(lo), Some(hi)) => in_box(
                pos,
                [lo[0] - margin, lo[1] - margin, lo[2] - margin],
                [hi[0] + margin, hi[1] + margin, hi[2] + margin],
            ),
            _ => false,
        };
        sphere || boxed
    }

    fn active(&self, st: &St) -> bool {
        self.conditions_met(st) && self.in_region(st.pos, 0.0)
    }

    /// Whether the slow RNG key is on at this star count (`rng_max_stars`).
    fn rng_keyed(&self, st: &St) -> bool {
        self.rng_max_stars.is_none_or(|n| st.stars <= n)
    }

    /// `Some(tier)` when `|forward_vel| > max_fv` (RNG key replaced by a speed tier).
    fn fast_tier(&self, st: &St) -> Option<i32> {
        let m = self.max_fv?;
        let v = st.forward_vel.abs();
        (v > m).then(|| {
            let t = ((v - m) / self.fv_step.max(1.0)) as i32;
            t.clamp(0, self.fv_tiers.max(1) as i32 - 1)
        })
    }
}

impl Objective for RngLens {
    fn fields(&self) -> &[&'static str] {
        &["rng", "gt", "hit", "pos", "fv"]
    }

    fn pos_grid(&self) -> Option<u32> {
        (self.grid_log2 > 0).then_some(self.grid_log2)
    }

    fn needs_objects(&self) -> bool {
        self.while_object.is_some()
    }

    fn stitch_spec(&self) -> Option<crate::objective::StitchSpec> {
        self.stitch.map(|mut s| {
            if s.radius.is_none() {
                s.radius = Some(self.radius.map(|r| r.clamp(220.0, 650.0)).unwrap_or(450.0));
            }
            s
        })
    }

    fn stitch_active(&self, st: &St) -> bool {
        self.stitch.is_some() && self.active(st) && self.fast_tier(st).is_none() && self.rng_keyed(st)
    }

    fn rng_lens_near(&self, st: &St, margin: f32) -> bool {
        self.conditions_met(st) && self.in_region(st.pos, margin)
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        self.eval_with_targets(st, cx, obrrt_core::rng::runtime_rng_targets());
    }
}

impl RngLens {
    /// [`Objective::eval`] against an explicit runtime `--rng-targets` set (pure, testable).
    pub(crate) fn eval_with_targets(&self, st: &St, cx: &mut Cx, runtime_targets: &[u16]) {
        if !self.active(st) {
            return;
        }
        if let Some(tier) = self.fast_tier(st) {
            cx.put(4, tier);
            if self.grid_log2 > 0 {
                cx.put(3, pack_pos(st.pos, self.grid_log2));
            }
            cx.all_children();
            return;
        }
        if !self.rng_keyed(st) {
            return;
        }
        let gt_phase = if self.gt_mod > 0 {
            let step = self.gt_step.max(1);
            Some((st.global_timer / step) % self.gt_mod)
        } else {
            None
        };
        let has_seed_targets = !self.target_seeds.is_empty();
        let has_gt_targets = self.gt_mod > 0 && !self.target_gt_mods.is_empty();
        let seed_match = !has_seed_targets || self.target_seeds.binary_search(&st.rng_seed).is_ok();
        let gt_match = !has_gt_targets || gt_phase.is_some_and(|g| self.target_gt_mods.binary_search(&g).is_ok());
        let ladder = if self.rng_buckets < 65_536 {
            hub_ladder_tier(self.level, st.rng_seed, runtime_targets)
        } else {
            None
        };
        let is_hit = ((has_seed_targets || has_gt_targets) && seed_match && gt_match) || ladder == Some(0);
        let rng_val = if let Some(tier) = ladder {
            tier
        } else if self.rng_buckets >= 65_536 {
            i32::from(st.rng_seed)
        } else if is_hit {
            // Collapse all target-basin hits into a single Milestone Lane (`rng=0, hit=1`),
            // so wide passing basins (50..5000 seeds) never explode into per-seed buckets!
            0
        } else if self.rng_buckets > 0 {
            let h = obrrt_core::state_hash::fnv1a_32_step(
                obrrt_core::state_hash::FNV32_OFFSET,
                &st.rng_seed.to_le_bytes(),
            );
            (h % self.rng_buckets) as i32
        } else {
            0
        };
        cx.put(0, rng_val);
        if let Some(gt) = gt_phase {
            cx.put(1, gt as i32);
        }
        if is_hit {
            cx.put(2, 1);
        }
        if self.grid_log2 > 0 {
            cx.put(3, pack_pos(st.pos, self.grid_log2));
        }
        cx.all_children();
    }
}

/// Keep the release box alive across the visit. Level loads can clear heldObj
/// while leaving HOLP intact, so distinguish retained HOLP from held and ready.
#[derive(Deserialize)]
pub struct HolpLens {
    pub min_stars: i16,
    pub max_stars: i16,
    pub level: u16,
    pub target_box: ([f32; 3], [f32; 3]),
}

impl HolpLens {
    pub(super) fn checked(self) -> anyhow::Result<Self> {
        let (min, max) = self.target_box;
        anyhow::ensure!(self.level > 0, "HolpLens requires a level");
        anyhow::ensure!(
            0 <= self.min_stars && self.min_stars <= self.max_stars && self.max_stars <= 120,
            "HolpLens requires ordered star bounds within 0..120"
        );
        anyhow::ensure!(
            (0..3).all(|i| min[i].is_finite() && max[i].is_finite() && min[i] <= max[i]),
            "HolpLens requires finite ordered target_box bounds"
        );
        Ok(self)
    }
}

impl Objective for HolpLens {
    fn fields(&self) -> &[&'static str] {
        &["holp"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.level == self.level
            && (self.min_stars..=self.max_stars).contains(&st.stars)
            && in_box(st.holp, self.target_box.0, self.target_box.1)
        {
            cx.put(0, if st.holding { 2 } else { 1 });
            cx.all_children();
        }
    }
}

#[cfg(test)]
mod tests {
    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn holp_lens_retains_the_release_box_when_a_warp_clears_holding() {
        use serde_json::json;
        let lens = |level| json!({"kind":"HolpLens","params":{
            "level":level, "min_stars":42, "max_stars":43,
            "target_box":[[1,2,3],[11,12,13]]
        }});
        let spec = json!({"kind":"Root","children":[lens(6),lens(16)]});
        let tree = Tree::load(&spec.to_string()).unwrap();
        assert!(!tree.objects);
        let mut s = obrrt_core::St {
            level: 6, area: 1, stars: 42, holding: true, holp: [1., 12., 3.],
            ..Default::default()
        };
        let lanes = |s: &obrrt_core::St| tree.key(s).into_iter().filter(|&(id, _, _)| id > 0).collect::<Vec<_>>();
        assert_eq!(lanes(&s), [(1, 0, 2)]);
        s.level = 16;
        s.area = 2;
        s.pos = [3000., 1200., -3000.];
        s.stars = 43;
        s.holding = false;
        assert_eq!(lanes(&s), [(2, 0, 1)]);
        s.holding = true;
        assert_eq!(lanes(&s), [(2, 0, 2)]);
        for bad in [
            obrrt_core::St { stars: 44, ..s.clone() },
            obrrt_core::St { stars: 41, ..s.clone() },
            obrrt_core::St { level: 7, ..s.clone() },
            obrrt_core::St { holp: [0., 12., 3.], ..s.clone() },
            obrrt_core::St { holp: [f32::NAN; 3], ..s.clone() },
        ] {
            assert!(lanes(&bad).is_empty());
        }
        let mut invalid = spec;
        invalid["children"][0]["params"]["min_stars"] = json!(44);
        assert!(Tree::load(&invalid.to_string()).is_err());
    }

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

        // Anti-bloat guarantee: sweeping 50 positions x 8 yaws x 240 frames inside a default
        // PhaseLens MUST produce at most `phase_bins` (8) distinct key tuples (never 64u voxel
        // or yaw-sector Cartesian explosion!).
        let mut distinct = std::collections::HashSet::new();
        for p_idx in 0..50 {
            let dx = (p_idx % 10) as f32 * 40.0 - 180.0;
            let dz = (p_idx / 10) as f32 * 40.0 - 100.0;
            for yaw_i in 0..8 {
                let mut s = st([1000.0 + dx, 200.0, -500.0 + dz], 30.0, 21, 1, 2);
                s.yaw = (yaw_i * 8192) as i16;
                for zf in (0..240).step_by(15) {
                    let k = tree.key_with_zone_frames(&s, Some(zf));
                    let phase_entries: Vec<(u8, i32)> = k.into_iter().filter(|e| e.0 == 1).map(|e| (e.1, e.2)).collect();
                    assert_eq!(phase_entries.len(), 1, "default PhaseLens must emit only the phase field: {phase_entries:?}");
                    distinct.insert(phase_entries);
                }
            }
        }
        assert_eq!(distinct.len(), 8, "PhaseLens distinct values must be strictly bounded by phase_bins=8");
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

    #[test]
    fn rng_lens_separates_mid_stage_rng_buckets_and_highlights_target_seeds() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "TTCMidChoke",
                "params": {
                    "level": 14,
                    "min": [-500.0, 1000.0, -500.0],
                    "max": [500.0, 2000.0, 500.0],
                    "rng_buckets": 16,
                    "target_seeds": [4660],
                    "gt_mod": 8,
                    "gt_step": 10
                }
            }]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut s_a = st([0.0, 1500.0, 0.0], 20.0, 14, 1, 1);
        s_a.rng_seed = 0x0001;
        s_a.global_timer = 30; // 30 / 10 % 8 = 3
        let mut s_b = s_a.clone();
        s_b.rng_seed = 0x1234; // 4660 -> exact target hit!

        let ka = tree.key(&s_a);
        let kb = tree.key(&s_b);
        assert_ne!(ka, kb, "distinct RNG seeds at same choke point survive side-by-side");
        assert_eq!(ka.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2), Some(3));
        assert_eq!(kb.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(0));
        assert_eq!(kb.iter().find(|e| e.0 == 1 && e.1 == 2).map(|e| e.2), Some(1));
        assert!(ka.iter().find(|e| e.0 == 1 && e.1 == 2).is_none());

        // Outside box -> silent.
        let mut s_out = s_b.clone();
        s_out.pos[1] = 200.0;
        assert!(!tree.key(&s_out).iter().any(|e| e.0 == 1));
    }

    #[test]
    fn rng_lens_controllable_only_skips_exit_airborne_time_stop_and_transitions() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "TTC_L6A2_TargetRng",
                "params": {
                    "level": 6,
                    "area": 2,
                    "center": [-205.0, 2253.0, 6700.0],
                    "radius": 400.0,
                    "rng_buckets": 16,
                    "target_seeds": [38207],
                    "controllable_only": true
                }
            }]
        }"#;
        let tree = Tree::load(json).unwrap();
        let has_lens = |s: &obrrt_core::St| tree.key(s).iter().any(|e| e.0 == 1);
        let has_hit = |s: &obrrt_core::St| tree.key(s).iter().any(|e| e.0 == 1 && e.1 == 2 && e.2 == 1);

        // Landed controllable IDLE in L6A2 with matching target seed -> fires & emits hit=1!
        let mut landed = st([-205.0, 2253.0, 6700.0], 0.0, 6, 2, 2);
        landed.action = 0x0C40_0201; // ACT_IDLE
        landed.rng_seed = 38207; // 0x953f
        assert!(has_lens(&landed) && has_hit(&landed));
        assert!(tree.near_rng_lens(&landed, 0.0));

        // Mid-course-exit ACT_EXIT_AIRBORNE (0x1926, sparkles still burning RNG!) -> skipped!
        let mut exit_air = landed.clone();
        exit_air.action = 0x0000_1926;
        assert!(!has_lens(&exit_air), "ACT_EXIT_AIRBORNE must not trigger controllable_only RngLens");
        assert!(!tree.near_rng_lens(&exit_air, 100.0));

        // ACT_EXIT_LAND_SAVE_DIALOG (0x1327) -> skipped!
        let mut exit_land = landed.clone();
        exit_land.action = 0x0000_1327;
        assert!(!has_lens(&exit_land), "ACT_EXIT_LAND_SAVE_DIALOG must not trigger controllable_only RngLens");

        // Frozen by time_stop (e.g. 0x4a star-spawn or 0x42 cutscene) while action is still IDLE -> skipped!
        let mut frozen = landed.clone();
        frozen.time_stop = 0x4a;
        assert!(!has_lens(&frozen), "time_stop=0x4a must not trigger controllable_only RngLens");

        // Mid-warp delayed_warp_op or screen transition -> skipped!
        let mut warping = landed.clone();
        warping.delayed_warp_op = 1;
        assert!(!has_lens(&warping));
        let mut fading = landed.clone();
        fading.transition = 1;
        assert!(!has_lens(&fading));
    }

    #[test]
    fn rng_lens_target_gt_mods_standalone_and_combined_with_target_seeds() {
        // 1. Standalone pure gt-phase passing basin (no target_seeds):
        let json_gt_only = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "PureGtBasin",
                "params": {
                    "level": 14,
                    "center": [0.0, 0.0, 0.0],
                    "radius": 500.0,
                    "rng_buckets": 4,
                    "gt_mod": 16,
                    "gt_step": 2,
                    "target_gt_mods": [7, 3, 7, 11]
                }
            }]
        }"#;
        let tree_gt = Tree::load(json_gt_only).unwrap();
        let has_hit = |tree: &Tree, s: &obrrt_core::St| tree.key(s).iter().any(|e| e.0 == 1 && e.1 == 2 && e.2 == 1);

        let mut s = st([0.0, 0.0, 0.0], 20.0, 14, 1, 1);
        s.rng_seed = 0x4321;
        s.global_timer = 14; // (14 / 2) % 16 = 7 -> hit!
        let k_hit = tree_gt.key(&s);
        assert!(has_hit(&tree_gt, &s), "gt phase 7 must trigger pure gt-phase passing basin hit");
        // Pure gt-phase basin must NOT explode into exact 65536 rng_seed buckets (respects rng_buckets=4)!
        let rng_bucket = k_hit.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2).unwrap();
        assert!((0..4).contains(&rng_bucket), "pure gt basin must keep rng_buckets=4, got {rng_bucket}");

        s.global_timer = 16; // (16 / 2) % 16 = 8 -> miss!
        assert!(!has_hit(&tree_gt, &s), "gt phase 8 must NOT hit [3, 7, 11]");

        // 2. Combined target_seeds AND target_gt_mods: BOTH must match!
        let json_both = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "CombinedBasin",
                "params": {
                    "level": 14,
                    "center": [0.0, 0.0, 0.0],
                    "radius": 500.0,
                    "rng_buckets": 16,
                    "target_seeds": [4660, 22136],
                    "gt_mod": 8,
                    "gt_step": 1,
                    "target_gt_mods": [2, 5]
                }
            }]
        }"#;
        let tree_both = Tree::load(json_both).unwrap();
        let mut s2 = st([0.0, 0.0, 0.0], 20.0, 14, 1, 1);
        s2.rng_seed = 4660;
        s2.global_timer = 5; // seed OK, gt=5 OK -> hit + collapsed milestone bucket 0 (no per-seed bloat)!
        assert!(has_hit(&tree_both, &s2));
        assert_eq!(tree_both.key(&s2).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(0));

        // Seed OK, gt=3 miss -> NOT hit!
        s2.global_timer = 3;
        assert!(!has_hit(&tree_both, &s2));

        // Seed miss, gt=5 OK -> NOT hit!
        s2.rng_seed = 9999;
        s2.global_timer = 5;
        assert!(!has_hit(&tree_both, &s2));

        // 3. Wide passing basin (500 target seeds) with rng_buckets=12, gt_mod=0 MUST stay bounded
        //    at <= rng_buckets + 1 (13) distinct key tuples — NEVER 500x per-seed bloat!
        let seeds: Vec<u16> = (1..=500).map(|i| (i * 97) as u16).collect();
        let json_wide = serde_json::json!({
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "WideBasin",
                "params": {
                    "level": 13,
                    "area": 1,
                    "center": [0.0, 0.0, 0.0],
                    "radius": 350.0,
                    "rng_buckets": 12,
                    "gt_mod": 0,
                    "target_seeds": seeds,
                }
            }]
        })
        .to_string();
        let tree_wide = Tree::load(&json_wide).unwrap();
        let mut distinct = std::collections::HashSet::new();
        let mut hit_count = 0usize;
        let mut s3 = st([0.0, 0.0, 0.0], 20.0, 13, 1, 1);
        for seed in 0..2000u16 {
            s3.rng_seed = seed;
            let k: Vec<(u8, i32)> = tree_wide.key(&s3).into_iter().filter(|e| e.0 == 1).map(|e| (e.1, e.2)).collect();
            if k.iter().any(|&(f, v)| f == 2 && v == 1) {
                hit_count += 1;
            }
            distinct.insert(k);
        }
        assert!(hit_count >= 15, "wide basin must hit multiple target seeds");
        assert!(
            distinct.len() <= 13,
            "wide passing basin must emit <= rng_buckets+1 (13) distinct values, got {}",
            distinct.len()
        );
    }

    #[test]
    fn lens_speed_step_tracks_pole_stored_horizontal_velocity() {
        let json = r#"{
            "kind": "Lens",
            "params": {
                "center": [3890.0, -2042.0, 266.0],
                "radius": 200.0,
                "speed_step": 20.0,
                "payoff_speed": 60.0
            }
        }"#;
        let tree = Tree::load(json).unwrap();
        let hspeed_of = |k: &[(u16, u8, i32)]| k.iter().find(|e| e.0 == 0 && e.1 == 1).map(|e| e.2);

        // BitFS pole-stored hyperspeed: forward_vel == 0.0, vel == (146.6, 0, -146.6) (hs = 207.32).
        let mut pole_stored = st([3890.0, -2042.0, 266.0], 0.0, 19, 1, 1);
        pole_stored.vel = [146.6, 0.0, -146.6];
        // Dead 0-speed drop at the exact same position.
        let mut dead_drop = st([3890.0, -2042.0, 266.0], 0.0, 19, 1, 1);
        dead_drop.vel = [0.0, 0.0, 0.0];

        let k_stored = tree.key(&pole_stored);
        let k_dead = tree.key(&dead_drop);
        assert_ne!(
            hspeed_of(&k_stored),
            hspeed_of(&k_dead),
            "pole-stored hs=207.3 must land in a different speed_step bucket than dead 0-speed drop"
        );
        assert_eq!(hspeed_of(&k_stored), Some(10)); // floor(207.32 / 20) == 10
        assert_eq!(hspeed_of(&k_dead), Some(0));

        // Negative BLJ speed preserves its negative sign.
        let blj = st([3890.0, -2042.0, 266.0], -100.0, 19, 1, 1);
        assert_eq!(hspeed_of(&tree.key(&blj)), Some(-5));

        // Outside the lens, pole-stored speed > payoff_speed (60) also activates the payoff lane!
        let mut outside_stored = pole_stored.clone();
        outside_stored.pos = [5000.0, -2042.0, 266.0];
        let k_out = tree.key(&outside_stored);
        assert_eq!(k_out.iter().find(|e| e.0 == 0 && e.1 == 4).map(|e| e.2), Some(1));
        assert_eq!(hspeed_of(&k_out), Some(10));
    }

    #[test]
    fn rng_lens_ttc_speed_filter_gates_random_speed_only() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "TTCRandomOnly",
                "params": {
                    "level": 14,
                    "area": 1,
                    "min": [-2400.0, -5500.0, -2400.0],
                    "max": [3000.0, -2500.0, 2800.0],
                    "rng_buckets": 8,
                    "ttc_speed": 2,
                    "controllable_only": true
                }
            }]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut s = st([0.0, -4000.0, 0.0], 20.0, 14, 1, 2);
        s.rng_seed = 0x1234;

        // Slow (0), Fast (1), Stopped (3): silent!
        for speed in [0u8, 1, 3] {
            s.ttc_speed = speed;
            assert!(
                !tree.key(&s).iter().any(|e| e.0 == 1),
                "ttc_speed={speed} must not activate ttc_speed=2 RngLens"
            );
        }
        // Random (2): active with rng bucket in 0..8!
        s.ttc_speed = 2;
        let k = tree.key(&s);
        let bucket = k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);
        assert!(bucket.is_some_and(|b| (0..8).contains(&b)), "expected rng bucket in 0..8, got {bucket:?}");
    }

    #[test]
    fn rng_lens_max_fv_silences_blj_ladder_speed() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "TTCLowerRng",
                "params": {
                    "level": 14,
                    "area": 1,
                    "min": [-2400.0, -5500.0, -2400.0],
                    "max": [3000.0, -4100.0, 2800.0],
                    "rng_buckets": 16,
                    "ttc_speed": 2,
                    "max_fv": 150.0,
                    "controllable_only": true
                }
            }]
        }"#;
        let tree = Tree::load(json).unwrap();
        let field = |fv: f32, seed: u16, f: u8| {
            let mut s = st([504.9, -4407.0, -721.0], fv, 14, 1, 2);
            s.ttc_speed = 2;
            s.rng_seed = seed;
            tree.key(&s).iter().find(|e| e.0 == 1 && e.1 == f).map(|e| e.2)
        };
        // Pendulum dive / walking speeds stay RNG-keyed (no speed tier).
        for fv in [0.0f32, 32.0, 48.0, -60.0, 150.0] {
            assert!(field(fv, 0x1e82, 0).is_some(), "fv={fv} must stay RNG-keyed");
            assert_eq!(field(fv, 0x1e82, 4), None);
        }
        // BLJ build-up on the lower ladder (fv -191 .. -630) and the launch: no RNG
        // key, only a monotone speed tier that ignores the seed, capped at 6 values.
        let mut tiers = std::collections::HashSet::new();
        let mut prev = -1;
        for fv in [150.5f32, -191.9, -260.0, -340.0, -430.0, -520.0, -630.5, -900.0, -3000.0] {
            for seed in [0x0000u16, 0x1e82, 0x04c6, 0xffff] {
                assert_eq!(field(fv, seed, 0), None, "fv={fv}: RNG key must be dropped");
                let t = field(fv, seed, 4).expect("speed tier");
                assert_eq!(t, field(fv, 0, 4).unwrap(), "tier is seed-independent");
                tiers.insert(t);
            }
            let t = field(fv, 0, 4).unwrap();
            assert!(t >= prev, "tier must be monotone in |fv|");
            prev = t;
        }
        assert!(tiers.len() <= 6, "speed tiers must stay <= 6v: {tiers:?}");
    }

    #[test]
    fn rng_lens_rng_max_stars_silences_v097_slow_opening_only() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "RngLens",
                "name": "TTCLowerRng",
                "params": {
                    "level": 14,
                    "area": 1,
                    "min": [-2400.0, -5500.0, -2400.0],
                    "max": [3000.0, -4100.0, 2800.0],
                    "rng_buckets": 16,
                    "ttc_speed": 2,
                    "max_fv": 150.0,
                    "rng_max_stars": 116,
                    "controllable_only": true
                }
            }]
        }"#;
        let tree = Tree::load(json).unwrap();
        let key = |stars: i16, fv: f32, seed: u16| {
            let mut s = st([504.9, -4407.0, -721.0], fv, 14, 1, 2);
            s.ttc_speed = 2;
            s.rng_seed = seed;
            s.stars = stars;
            tree.key(&s)
        };
        let field = |stars: i16, fv: f32, seed: u16, f: u8| key(stars, fv, seed).iter().find(|e| e.0 == 1 && e.1 == f).map(|e| e.2);
        // Earlier TTC visits (112..=116 stars): slow frames stay RNG-keyed.
        let mut seen = std::collections::HashSet::new();
        for stars in [112i16, 116] {
            for seed in 0..64u16 {
                seen.insert(field(stars, 32.0, seed.wrapping_mul(977), 0).expect("rng key <= 116 stars"));
            }
        }
        assert!(seen.len() > 1 && seen.len() <= 16, "{seen:?}");
        // V097 (117 stars) slow opening / pendulum dive: lens fully silent, seed-independent.
        for fv in [0.0f32, 32.0, -60.0, 150.0] {
            for seed in [0x0000u16, 0x1e82, 0x04c6, 0xffff] {
                assert!(key(117, fv, seed).iter().all(|e| e.0 != 1), "fv={fv}: lens must be silent at 117 stars");
                assert_eq!(key(117, fv, seed), key(117, fv, 0), "silent key is seed-independent");
            }
        }
        // BLJ build-up at 117 stars: the speed tier still fires (audit loops on the ladder).
        assert_eq!(field(117, -430.0, 0x1e82, 0), None);
        assert_eq!(field(117, -430.0, 0x1e82, 4), field(116, -430.0, 0x0000, 4));
        assert!(field(117, -430.0, 0x1e82, 4).is_some());
    }

    #[test]
    fn wdw_painting_height_discrete_tiers_and_bloat_cap() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "Lens",
                "name": "WDWPaintingHeight",
                "params": {
                    "min": [-960, 1400, -480],
                    "max": [-360, 2250, 200],
                    "incomplete_course": 11,
                    "grid_log2": 0,
                    "speed_step": 0,
                    "vspeed_step": 0,
                    "yaw_sectors": 0,
                    "actions": [],
                    "y_tiers": [1730.0, 1930.0]
                }
            }]
        }"#;
        let tree = Tree::load(json).unwrap();
        let fields = |s: &obrrt_core::St| -> Vec<(u8, i32)> {
            tree.key(s).into_iter().filter(|e| e.0 == 1).map(|e| (e.1, e.2)).collect()
        };

        // Outside the WDW painting alcove: 100% silent!
        assert!(fields(&st([0.0, 1600.0, 0.0], 20.0, 6, 2, 1)).is_empty());

        // Inside the alcove: emits ONLY the 3 discrete WDW water-height tiers (0=low, 1=mid, 2=high)!
        assert_eq!(fields(&st([-660.0, 1612.0, -143.0], 20.0, 6, 2, 1)), vec![(8, 0)]);
        assert_eq!(fields(&st([-660.0, 1820.0, -143.0], 20.0, 6, 2, 1)), vec![(8, 1)]);
        assert_eq!(fields(&st([-660.0, 2050.0, -143.0], 20.0, 6, 2, 1)), vec![(8, 2)]);

        // Exhaustive sweep across positions, yaws, and velocities: strictly <= 3 distinct values!
        let mut seen = std::collections::BTreeSet::new();
        for x in (-1000..=-300).step_by(80) {
            for y in (1350..=2300).step_by(50) {
                for yaw in [0i16, 8192, 16384, -16384] {
                    let mut s = st([x as f32, y as f32, -143.0], 30.0, 6, 2, 1);
                    s.yaw = yaw;
                    s.vel = [10.0, 45.0, -10.0];
                    let k = fields(&s);
                    if !k.is_empty() {
                        seen.insert(k);
                    }
                }
            }
        }
        assert_eq!(seen.len(), 3, "WDWPaintingHeight must emit exactly 3 discrete tiers, got {}", seen.len());

        // Once all 7 WDW stars (course 11, bits 0..=6) are collected: 100% silent!
        let mut done = st([-660.0, 1820.0, -143.0], 20.0, 6, 2, 1);
        done.course_stars[10] = 0x7F;
        assert!(fields(&done).is_empty(), "WDWPaintingHeight must be silent once course 11 is complete");
    }
}

#[cfg(test)]
mod v102_hub_ladder_tests {
    use super::hub_ladder_tier;
    use obrrt_core::rng::{RNG_CYCLE_LEN, cycle_index, random_u16};

    fn before(target: u16, n: u32) -> u16 {
        let want = (cycle_index(target).unwrap() + RNG_CYCLE_LEN - n) % RNG_CYCLE_LEN;
        (0..want).fold(0u16, |s, _| random_u16(s))
    }

    #[test]
    fn empty_runtime_targets_keep_the_legacy_key() {
        // Unit tests never install runtime targets: the live lens path is legacy.
        assert!(obrrt_core::rng::runtime_rng_targets().is_empty());
        for lvl in [Some(6), Some(16), Some(26), Some(10), None] {
            for seed in [0u16, 0x1f67, 0xba8d, 0x3f3e] {
                assert_eq!(hub_ladder_tier(lvl, seed, &[]), None);
            }
        }
    }

    #[test]
    fn runtime_targets_give_monotone_ladder_tiers_in_hubs_only() {
        let target = 0xba8du16;
        let tiers: Vec<i32> = [43u32, 27, 11, 3, 0]
            .iter()
            .map(|&d| hub_ladder_tier(Some(26), before(target, d), &[target]).unwrap())
            .collect();
        assert_eq!(tiers, vec![5, 4, 3, 2, 0]);
        assert!(tiers.windows(2).all(|w| w[0] > w[1]), "strictly monotone {tiers:?}");
        assert_eq!(hub_ladder_tier(Some(6), 0x1f67, &[target]), Some(5), "dist(0x1f67,0xba8d)=43");
        // <= 12v over the whole seed space.
        let all: std::collections::HashSet<i32> =
            (0..=u16::MAX).map(|s| hub_ladder_tier(Some(6), s, &[target]).unwrap()).collect();
        assert!(all.len() <= 12, "{all:?}");
        // Non-hub lenses (in-course discovery) are never re-keyed.
        assert_eq!(hub_ladder_tier(Some(4), 0x1f67, &[target]), None);
        assert_eq!(hub_ladder_tier(None, 0x1f67, &[target]), None);
    }
}

#[cfg(test)]
mod v103_lens_star_window_tests {
    use super::*;

    /// v103 `CourtyardChaseYaw`: zero sectors and silent after 30 stars.
    #[test]
    fn lens_star_window_silences_outside_min_max_stars() {
        let l: Lens = serde_json::from_value(serde_json::json!({
            "center": [-950.0, 150.0, -1400.0], "radius": 2200.0,
            "grid_log2": 0, "speed_step": 0, "yaw_sectors": 0, "max_stars": 30, "actions": []
        }))
        .unwrap();
        assert_eq!((l.grid_log2, l.yaw_sectors, l.min_stars, l.max_stars), (0, 0, None, Some(30)));
        let mut st = St::default();
        st.stars = 30;
        assert!(l.active(&st));
        st.stars = 31;
        assert!(!l.active(&st), "silent after 30 stars");
        let w: Lens = serde_json::from_value(serde_json::json!({"center": [0.0, 0.0, 0.0], "radius": 1.0, "min_stars": 26})).unwrap();
        st.stars = 25;
        assert!(!w.active(&st));
        st.stars = 26;
        assert!(w.active(&st));
        // Absent keys: unchanged behaviour.
        let plain: Lens = serde_json::from_value(serde_json::json!({"center": [0.0, 0.0, 0.0], "radius": 1.0})).unwrap();
        st.stars = 120;
        assert!(plain.active(&st));
    }
}
