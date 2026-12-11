//! `RamEquiv` Atlas Lens: decides `Exact` / `Absorb` / `Prefix` dynamically
//! from SM64's calibrated gameplay-RAM fingerprint (including **HOLP**,
//! `gSaveBuffer`, `sSelectionFlags & !1`, `gTTCSpeedSetting`, `water_level`,
//! and Mario pose/velocity) — eliminating hand-guessed splice tags.

use anyhow::{Result, ensure};
use obrrt_core::{RamFingerprint, SpliceLevel, St};
use serde::{Deserialize, Serialize};

use crate::objective::{Cx, Objective};

fn default_absorb_radius() -> f32 {
    64.0
}

fn default_absorb_vel_tol() -> f32 {
    16.0
}

fn default_gt_period() -> u8 {
    1
}

/// Declarative `RamEquiv` lens config (`"kind": "RamEquiv"`).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RamEquiv {
    /// Spatial radius (units) inside which matching structural RAM classifies as `Absorb`.
    #[serde(default = "default_absorb_radius")]
    pub absorb_radius: f32,
    /// Velocity tolerance (u/f) for `Absorb` classification.
    #[serde(default = "default_absorb_vel_tol")]
    pub absorb_vel_tol: f32,
    /// Relevant `gGlobalTimer` modulus (`1 | 2 | 4 | 8 | 16 | 32 | 64`).
    #[serde(default = "default_gt_period")]
    pub gt_period: u8,
    /// Optional level whitelist (empty = active on all levels).
    #[serde(default)]
    pub levels: Vec<u16>,
    /// Optional per-zone frame ceiling (e.g. `Some(2)` scopes this lens to
    /// level-load entry frames for zero bucket bloat).
    #[serde(default)]
    pub max_zone_frames: Option<u32>,
    /// Optional zero-drift RNG dial modes permitted before/at this node
    /// (`"walkdust"`, `"snow_cam"`, `"wiggle2"`, `"stick1"`).
    #[serde(default)]
    pub zero_drift_modes: Vec<String>,
}

impl RamEquiv {
    pub fn checked(self) -> Result<Self> {
        ensure!(
            matches!(self.gt_period, 1 | 2 | 4 | 8 | 16 | 32 | 64),
            "RamEquiv gt_period must be a power of 2 in 1..=64, got {}",
            self.gt_period
        );
        ensure!(
            self.absorb_radius >= 0.0 && self.absorb_vel_tol >= 0.0,
            "RamEquiv absorb tolerances must be non-negative"
        );
        Ok(self)
    }

    #[inline]
    fn active_on(&self, st: &St, zone_frames: Option<u32>) -> bool {
        if !self.levels.is_empty() && !self.levels.contains(&st.level) {
            return false;
        }
        if let (Some(max_zf), Some(zf)) = (self.max_zone_frames, zone_frames)
            && zf > max_zf
        {
            return false;
        }
        true
    }
}

impl Objective for RamEquiv {
    fn fields(&self) -> &[&'static str] {
        &["node_hash", "gt_mod"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if !self.active_on(st, cx.zone_frames()) {
            return;
        }
        let fp = RamFingerprint::from_st(st);
        // Low 31 bits of structural hash keep buckets separated by HOLP / save /
        // cf / TTC / WDW state with zero spatial-grid bloat.
        let hash_bucket = (fp.structural_hash & 0x7FFF_FFFF) as i32;
        cx.set(0, hash_bucket);
        if self.gt_period > 1 {
            let gt_bucket = (st.global_timer % u32::from(self.gt_period)) as i32;
            cx.set(1, gt_bucket);
        }
        cx.children();
    }

    fn splice_level(&self, st: &St, ref_fp: Option<&RamFingerprint>) -> Option<SpliceLevel> {
        if !self.levels.is_empty() && !self.levels.contains(&st.level) {
            return None;
        }
        let cur = RamFingerprint::from_st(st);
        match ref_fp {
            Some(r) => Some(cur.classify_splice(r, self.absorb_radius, self.absorb_vel_tol)),
            None => {
                // Without a comparison reference, a level-scoped entry lens
                // marks a candidate `Exact` node (still subject to explicit
                // `Prefix` vetoes from sibling lenses).
                if self.max_zone_frames.is_some() {
                    Some(SpliceLevel::Exact)
                } else {
                    Some(SpliceLevel::Absorb)
                }
            }
        }
    }
}
