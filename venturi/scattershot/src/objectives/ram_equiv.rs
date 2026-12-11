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
        cx.put(0, hash_bucket);
        if self.gt_period > 1 {
            let gt_bucket = (st.global_timer % u32::from(self.gt_period)) as i32;
            cx.put(1, gt_bucket);
        }
        for i in 0..cx.n_children() {
            cx.child(i);
        }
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

#[cfg(test)]
mod tests {
    use obrrt_core::{RamFingerprint, SpliceLevel, St};
    use crate::objective::Tree;

    fn sample_sl_st() -> St {
        let mut st = St::default();
        st.level = 10;
        st.area = 1;
        st.act = 5;
        st.stars = 89;
        st.health = 0x880;
        st.cam_selection = 0x0004;
        st.pos = [5500.0, 1024.0, 200.0];
        st.save_flags = 0x1b00_018f;
        st
    }

    #[test]
    fn ram_equiv_lens_decides_exact_absorb_prefix_and_respects_prefix_veto() {
        let atlas = r#"{
            "kind": "Root",
            "children": [
                {
                    "kind": "RamEquiv",
                    "name": "SLEntryNode",
                    "params": { "levels": [10], "absorb_radius": 64.0, "gt_period": 64, "max_zone_frames": 2 }
                }
            ]
        }"#;
        let tree = Tree::load(atlas).expect("load RamEquiv atlas");
        let a = sample_sl_st();
        let fp_a = RamFingerprint::from_st(&a);
        let key_a = tree.key_with_zone_frames(&a, Some(0));
        assert!(!key_a.is_empty());

        // Same canonical state (with transient cf bit 0 flipped) -> Exact!
        let mut b_exact = sample_sl_st();
        b_exact.cam_selection = 0x0005;
        assert_eq!(tree.resolve_splice(&b_exact, &key_a, Some(&fp_a)), SpliceLevel::Exact);

        // Small pose shift -> Absorb!
        let mut b_absorb = sample_sl_st();
        b_absorb.pos[0] += 15.0;
        assert_eq!(tree.resolve_splice(&b_absorb, &key_a, Some(&fp_a)), SpliceLevel::Absorb);

        // HOLP change -> Prefix (ZERO false positive!)
        let mut b_holp = sample_sl_st();
        b_holp.holp = [400.0, 100.0, -200.0];
        assert_eq!(tree.resolve_splice(&b_holp, &key_a, Some(&fp_a)), SpliceLevel::Prefix);

        // Explicit Prefix veto on a sibling lens MUST override Exact!
        let veto_atlas = r#"{
            "kind": "Root",
            "splice": "prefix",
            "children": [
                {
                    "kind": "RamEquiv",
                    "name": "SLEntryNode",
                    "params": { "levels": [10], "absorb_radius": 64.0, "gt_period": 64, "max_zone_frames": 2 }
                }
            ]
        }"#;
        let veto_tree = Tree::load(veto_atlas).expect("load veto atlas");
        let key_v = veto_tree.key_with_zone_frames(&a, Some(0));
        assert_eq!(veto_tree.resolve_splice(&b_exact, &key_v, Some(&fp_a)), SpliceLevel::Prefix);
    }
}
