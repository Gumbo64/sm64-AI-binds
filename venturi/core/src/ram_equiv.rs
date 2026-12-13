//! Calibrated gameplay-RAM equivalence (`RamEquiv`) and automatic splice-level
//! classification (`Exact` / `Absorb` / `Prefix`) for the unified
//! `bucket -> node -> edge -> segment` Atlas graph.
//!
//! Instead of hand-guessing which Atlas buckets are Markov-equivalent,
//! [`RamSnapshot`] copies SM64's canonical 280-byte gameplay state directly
//! from WASM linear memory (US & JP) — including `gMarioStates[0]` (200B),
//! `gBodyStates[0].heldObjLastPosition` (**HOLP**, 12B), active `gSaveBuffer`
//! slot (56B), `sSelectionFlags`, `gCameraMovementFlags`, `gCurrLevelNum`,
//! `gCurrAreaIndex`, `gCurrActNum`, and `gTTCSpeedSetting` — and applies a
//! calibrated bitmask [`RamEquivMask`] (zeroing only empirically proven
//! don't-care bits such as transient `sSelectionFlags` bit 0).
//!
//! Two arrivals at the same coarse `bucket` are classified automatically:
//! - [`SpliceLevel::Exact`]: masked 280-byte canonical hashes match (including
//!   HOLP, save flags, `cf & ~1`, WDW water level, TTC speed, pose & action).
//! - [`SpliceLevel::Absorb`]: structural hash matches (same save/level/area/
//!   act/HOLP/`cf & ~1`/TTC speed/cap flags) and Mario pose/velocity deltas lie
//!   within `(absorb_radius, absorb_vel_tol)`.
//! - [`SpliceLevel::Prefix`]: structural state or HOLP differs, or Mario pose
//!   exceeds the absorb envelope.

use serde::{Deserialize, Serialize};
use sm64_binds::SM64Game;

use crate::layout::{
    BODY_heldObjLastPosition, MARIO_STATE_SIZE, MARIO_action, MARIO_actionArg, MARIO_actionState,
    MARIO_actionTimer, MARIO_angleVel, MARIO_faceAngle, MARIO_floorHeight,
    MARIO_forwardVel, MARIO_framesSinceA, MARIO_framesSinceB, MARIO_intendedMag, MARIO_intendedYaw,
    MARIO_invincTimer, MARIO_pos, MARIO_vel, MARIO_wall, SAVE_FILE_STRIDE, of,
};
use crate::state_hash::fnv1a_64;
use crate::{St, Version};

/// Byte offsets inside the canonical 280-byte [`RamSnapshot`] buffer.
pub const OFF_MARIO_STATE: usize = 0; // 200B: gMarioStates[0]
pub const OFF_HOLP: usize = 200; // 12B:  gBodyStates[0].heldObjLastPosition ([f32; 3])
pub const OFF_SAVE_FILE: usize = 212; // 56B:  active SaveFile slot (stars, flags, cannons, coins)
pub const OFF_CAM_SEL: usize = 268; // 2B:   sSelectionFlags
pub const OFF_CAM_MOVE: usize = 270; // 2B:   gCameraMovementFlags
pub const OFF_LEVEL: usize = 272; // 2B:   gCurrLevelNum
pub const OFF_AREA: usize = 274; // 2B:   gCurrAreaIndex
pub const OFF_ACT: usize = 276; // 2B:   gCurrActNum
pub const OFF_TTC_SPEED: usize = 278; // 2B:   gTTCSpeedSetting (low 16 bits)
pub const OFF_MARIO_PLATFORM: usize = 280; // 4B:   gMarioPlatform (JP spawning displacement!)
pub const CANON_RAM_LEN: usize = 284;

/// Static address of `gMarioPlatform` (`platform_displacement.c`) per ROM build
/// (matches `sm64-binds` portable tables: US `0xbb092c`, JP `0xb4366c`).
/// On `VERSION_JP`, `gMarioPlatform` is not cleared across level unloads,
/// causing cross-level **JP spawning displacement** if non-null at entry!
#[inline]
pub const fn mario_platform_addr(version: Version) -> usize {
    match version {
        Version::Us => 0x00bb_092c,
        Version::Jp => 0x00b4_366c,
    }
}

/// Active SaveFile byte prefix covered by [`RamSnapshot`] (flags + 15 course
/// star bytes + cannon/secret bytes; excludes only checksum/padding tail).
pub const SAVE_SLICE_LEN: usize = 56;

/// Spliceability level of a `bucket` in the unified Atlas graph.
///
/// Precedence when combining multiple explicit claims on the same frame is
/// **safest / strictest wins**: `Prefix` (veto) > `Absorb` > `Exact`.
/// An unset (`None`) lens is neutral and never vetoes an explicit claim.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[repr(u8)]
pub enum SpliceLevel {
    /// Normal Go-Explore prefix-tree bucket (hidden RAM cannot be spliced).
    #[default]
    Prefix = 0,
    /// Mid-visit `node`: faster prefix can re-attach into a cached outgoing
    /// `segment` via local `Inverse::Absorb` / `ReachRoute`.
    Absorb = 1,
    /// Markov-equivalent `node` under calibrated gameplay RAM: outgoing
    /// `segment` composes verbatim once `(gt % M, rng)` matches.
    Exact = 2,
}

impl SpliceLevel {
    /// Combines two explicit splice levels under **strictest / safest wins**:
    /// `Prefix > Absorb > Exact`.
    #[inline]
    pub const fn strictest(self, other: Self) -> Self {
        if (self as u8) <= (other as u8) {
            self
        } else {
            other
        }
    }

    /// Combines an iterator of optional lens splice claims.
    ///
    /// - `None` is neutral (most lenses leave `splice` unset).
    /// - If every active lens returns `None`, defaults to [`SpliceLevel::Prefix`].
    /// - If one or more lenses return `Some(level)`, returns the strictest
    ///   (`Prefix > Absorb > Exact`).
    pub fn resolve<I: IntoIterator<Item = Option<Self>>>(claims: I) -> Self {
        let mut acc: Option<Self> = None;
        for c in claims.into_iter().flatten() {
            acc = Some(match acc {
                None => c,
                Some(prev) => prev.strictest(c),
            });
        }
        acc.unwrap_or(Self::Prefix)
    }
}

/// 280-byte bitmask selecting which bits of [`RamSnapshot`] participate in
/// equality hashing (`0xFF` = compare all bits, `0x00` = don't-care).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RamEquivMask {
    pub bytes: [u8; CANON_RAM_LEN],
}

impl Default for RamEquivMask {
    fn default() -> Self {
        Self::calibrated_default()
    }
}

impl RamEquivMask {
    /// All 280 canonical bytes compared bit-for-bit (zero don't-care bits).
    pub const fn strict_all() -> Self {
        Self { bytes: [0xFF; CANON_RAM_LEN] }
    }

    /// Default calibrated mask validated across 167 shifted SM64 level-load
    /// boundaries: compares `gMarioStates` (masking only WASM memory pointers
    /// `wall/ceil/floor/interactObj/usedObj/marioObj` whose pool slot address
    /// can shift without affecting gameplay, plus padding byte `0x38`), all 12B
    /// of **HOLP**, all 4B of **`gMarioPlatform`** (JP spawning displacement),
    /// all 56B of active `gSaveBuffer`, `gCameraMovementFlags`, `level/area/act`,
    /// `gTTCSpeedSetting`, and `sSelectionFlags & !0x0001` (masking only the
    /// transient bit-0 zoom flag while strictly protecting bit 2 `cf & 4`).
    pub const fn calibrated_default() -> Self {
        let mut m = [0xFFu8; CANON_RAM_LEN];
        const fn clear(buf: &mut [u8; CANON_RAM_LEN], off: usize, len: usize) {
            let mut i = 0;
            while i < len {
                buf[off + i] = 0;
                i += 1;
            }
        }
        // Padding / non-gameplay byte + WASM pool pointers inside gMarioStates:
        clear(&mut m, 56, 2); // struct alignment / unused bytes between angleVel and slideVel
        clear(&mut m, MARIO_wall, 12); // wall / ceil / floor Surface* pointers
        clear(&mut m, 120, 4); // interactObj Object* pointer
        clear(&mut m, 128, 4); // usedObj Object* pointer
        clear(&mut m, 136, 4); // marioObj Object* pointer
        // Mask ONLY bit 0 of sSelectionFlags (transient zoom bit 0x0001).
        m[OFF_CAM_SEL] = 0xFE;
        Self { bytes: m }
    }

    /// Calibrated mask for non-HOLP visits (ignores `gBodyStates.heldObjLastPosition`,
    /// which empirically varies across normal 120* routes on 3/167 boundaries when
    /// Bob-omb/MIPS carry coordinates differ, while strictly protecting all 200B
    /// of `gMarioStates`, `gSaveBuffer`, `cf & !1`, `level/area/act`, and `TTC`).
    pub const fn calibrated_non_holp() -> Self {
        let mut m = Self::calibrated_default().bytes;
        let mut i = 0;
        while i < 12 {
            m[OFF_HOLP + i] = 0;
            i += 1;
        }
        Self { bytes: m }
    }

    /// Structural-only mask used to test [`SpliceLevel::Absorb`] eligibility:
    /// ignores Mario's local kinematics/timers/surface pointers inside
    /// `gMarioStates[0]` while strictly preserving **HOLP**, `gSaveBuffer`
    /// (all stars/keys/caps/cannons), `sSelectionFlags & !1`, `level/area/act`,
    /// `gTTCSpeedSetting`, `mario_flags`, `coins`, `stars`, `health`, `capTimer`.
    pub const fn structural_only() -> Self {
        let mut m = Self::calibrated_default().bytes;
        // Mask out local kinematic / timer / transient pointer fields inside gMarioStates:
        const fn clear(buf: &mut [u8; CANON_RAM_LEN], off: usize, len: usize) {
            let mut i = 0;
            while i < len {
                buf[off + i] = 0;
                i += 1;
            }
        }
        clear(&mut m, MARIO_action, 4);
        clear(&mut m, MARIO_actionState, 2);
        clear(&mut m, MARIO_actionTimer, 2);
        clear(&mut m, MARIO_actionArg, 4);
        clear(&mut m, MARIO_intendedMag, 4);
        clear(&mut m, MARIO_intendedYaw, 2);
        clear(&mut m, MARIO_invincTimer, 2);
        clear(&mut m, MARIO_framesSinceA, 1);
        clear(&mut m, MARIO_framesSinceB, 1);
        clear(&mut m, MARIO_faceAngle, 6);
        clear(&mut m, MARIO_angleVel, 6);
        clear(&mut m, MARIO_pos, 12);
        clear(&mut m, MARIO_vel, 12);
        clear(&mut m, MARIO_forwardVel, 4);
        // slideVelX / slideVelZ (+0x58..+0x60) & wall/ceil/floor ptrs & heights (+0x60..+0x74)
        clear(&mut m, 0x58, 8);
        clear(&mut m, MARIO_wall, 12);
        clear(&mut m, MARIO_floorHeight, 4);
        // prevAction (+0x10) & peakHeight (+0xBC = 188..192, fall-damage tracker)
        clear(&mut m, 16, 4);
        clear(&mut m, 188, 4);
        Self { bytes: m }
    }

    /// Number of active (compared) bits in this mask.
    pub fn active_bits(&self) -> u32 {
        self.bytes.iter().map(|b| b.count_ones()).sum()
    }

    /// Number of masked-out (don't-care) bits in this mask.
    pub fn masked_bits(&self) -> u32 {
        (CANON_RAM_LEN as u32) * 8 - self.active_bits()
    }

    /// Clears any bit where `a` and `b` differ (used during DAG calibration).
    pub fn clear_diff_bits(&mut self, a: &RamSnapshot, b: &RamSnapshot) {
        for i in 0..CANON_RAM_LEN {
            let diff = a.raw[i] ^ b.raw[i];
            self.bytes[i] &= !diff;
        }
    }

    /// Returns byte offsets where `a` and `b` differ under this mask.
    pub fn diff_offsets(&self, a: &RamSnapshot, b: &RamSnapshot) -> Vec<(usize, u8)> {
        let mut out = Vec::new();
        for i in 0..CANON_RAM_LEN {
            let d = (a.raw[i] ^ b.raw[i]) & self.bytes[i];
            if d != 0 {
                out.push((i, d));
            }
        }
        out
    }

    /// Computes a 64-bit FNV-1a hash of `raw` masked by `self`.
    #[inline]
    pub fn hash_snapshot(&self, snap: &RamSnapshot) -> u64 {
        let mut masked = [0u8; CANON_RAM_LEN];
        for i in 0..CANON_RAM_LEN {
            masked[i] = snap.raw[i] & self.bytes[i];
        }
        fnv1a_64(&masked)
    }
}

/// Raw 280-byte canonical gameplay snapshot read directly from SM64 WASM RAM.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RamSnapshot {
    pub raw: [u8; CANON_RAM_LEN],
    pub global_timer: u32,
    pub rng_seed: u16,
}

impl RamSnapshot {
    /// Reads the 280-byte canonical gameplay snapshot directly from `game`'s
    /// WASM linear memory in `< 100 ns` (zero heap allocations).
    pub fn read(game: &SM64Game, version: Version) -> Self {
        let a = of(version);
        let mut raw = [0u8; CANON_RAM_LEN];
        let mut global_timer = 0u32;
        let mut rng_seed = 0u16;
        game.with_memory(|m| {
            let mario = a.gMarioStates as usize;
            raw[OFF_MARIO_STATE..OFF_MARIO_STATE + MARIO_STATE_SIZE]
                .copy_from_slice(&m[mario..mario + MARIO_STATE_SIZE]);

            let holp = a.gBodyStates as usize + BODY_heldObjLastPosition;
            raw[OFF_HOLP..OFF_HOLP + 12].copy_from_slice(&m[holp..holp + 12]);

            let save_file_idx =
                (i16::from_le_bytes(m[a.gCurrSaveFileNum as usize..a.gCurrSaveFileNum as usize + 2].try_into().unwrap()).max(1) - 1) as usize;
            let save_base = a.gSaveBuffer as usize + save_file_idx * SAVE_FILE_STRIDE;
            raw[OFF_SAVE_FILE..OFF_SAVE_FILE + SAVE_SLICE_LEN]
                .copy_from_slice(&m[save_base..save_base + SAVE_SLICE_LEN]);

            let cs = a.sSelectionFlags as usize;
            raw[OFF_CAM_SEL..OFF_CAM_SEL + 2].copy_from_slice(&m[cs..cs + 2]);
            let cm = a.gCameraMovementFlags as usize;
            raw[OFF_CAM_MOVE..OFF_CAM_MOVE + 2].copy_from_slice(&m[cm..cm + 2]);
            let lv = a.gCurrLevelNum as usize;
            raw[OFF_LEVEL..OFF_LEVEL + 2].copy_from_slice(&m[lv..lv + 2]);
            let ar = a.gCurrAreaIndex as usize;
            raw[OFF_AREA..OFF_AREA + 2].copy_from_slice(&m[ar..ar + 2]);
            let ac = a.gCurrActNum as usize;
            raw[OFF_ACT..OFF_ACT + 2].copy_from_slice(&m[ac..ac + 2]);
            let ttc = a.gTTCSpeedSetting as usize;
            raw[OFF_TTC_SPEED..OFF_TTC_SPEED + 2].copy_from_slice(&m[ttc..ttc + 2]);
            let plat = mario_platform_addr(version);
            if plat + 4 <= m.len() {
                raw[OFF_MARIO_PLATFORM..OFF_MARIO_PLATFORM + 4]
                    .copy_from_slice(&m[plat..plat + 4]);
            }

            let gt = a.gGlobalTimer as usize;
            global_timer = u32::from_le_bytes(m[gt..gt + 4].try_into().unwrap());
            let r = a.gRandomSeed16 as usize;
            rng_seed = u16::from_le_bytes(m[r..r + 2].try_into().unwrap());
        });
        Self { raw, global_timer, rng_seed }
    }

    #[inline]
    pub fn pos(&self) -> [f32; 3] {
        [
            f32::from_le_bytes(self.raw[MARIO_pos..MARIO_pos + 4].try_into().unwrap()),
            f32::from_le_bytes(self.raw[MARIO_pos + 4..MARIO_pos + 8].try_into().unwrap()),
            f32::from_le_bytes(self.raw[MARIO_pos + 8..MARIO_pos + 12].try_into().unwrap()),
        ]
    }

    #[inline]
    pub fn vel(&self) -> [f32; 3] {
        [
            f32::from_le_bytes(self.raw[MARIO_vel..MARIO_vel + 4].try_into().unwrap()),
            f32::from_le_bytes(self.raw[MARIO_vel + 4..MARIO_vel + 8].try_into().unwrap()),
            f32::from_le_bytes(self.raw[MARIO_vel + 8..MARIO_vel + 12].try_into().unwrap()),
        ]
    }

    #[inline]
    pub fn holp(&self) -> [f32; 3] {
        [
            f32::from_le_bytes(self.raw[OFF_HOLP..OFF_HOLP + 4].try_into().unwrap()),
            f32::from_le_bytes(self.raw[OFF_HOLP + 4..OFF_HOLP + 8].try_into().unwrap()),
            f32::from_le_bytes(self.raw[OFF_HOLP + 8..OFF_HOLP + 12].try_into().unwrap()),
        ]
    }

    #[inline]
    pub fn cam_selection(&self) -> u16 {
        u16::from_le_bytes(self.raw[OFF_CAM_SEL..OFF_CAM_SEL + 2].try_into().unwrap())
    }

    /// Produces a compact [`RamFingerprint`] using the supplied exact &
    /// structural masks.
    pub fn fingerprint(&self, exact_mask: &RamEquivMask, structural_mask: &RamEquivMask) -> RamFingerprint {
        RamFingerprint {
            exact_hash: exact_mask.hash_snapshot(self),
            structural_hash: structural_mask.hash_snapshot(self),
            pos: self.pos(),
            vel: self.vel(),
            holp: self.holp(),
            gt_mod64: (self.global_timer & 63) as u8,
            rng_seed: self.rng_seed,
            cam_selection: self.cam_selection(),
        }
    }
}

/// Compact fingerprint of a game state used by the `RamEquiv` lens and
/// unified `bucket -> node -> edge -> segment` graph.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct RamFingerprint {
    pub exact_hash: u64,
    pub structural_hash: u64,
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub holp: [f32; 3],
    pub gt_mod64: u8,
    pub rng_seed: u16,
    pub cam_selection: u16,
}

impl RamFingerprint {
    /// Builds a deterministic [`RamFingerprint`] from an already-read [`St`]
    /// (used inside `scattershot` lenses where only `&St` is passed).
    ///
    /// Includes **HOLP**, `course_stars`, `save_flags`, `cam_selection & !1`,
    /// `cam_movement_flags`, `level`, `area`, `act`, `ttc_speed`, `water_level`,
    /// `mario_flags`, `coins`, `stars`, `health`, `cap_timer`, `squish_timer`,
    /// `holding`, and (for `exact_hash`) full Mario pose, velocity, angles,
    /// `slide_vel`, `action`, `action_state`, `action_timer`.
    pub fn from_st(st: &St) -> Self {
        let mut sbuf = [0u8; 72];
        sbuf[0..25].copy_from_slice(&st.course_stars);
        sbuf[25] = st.area;
        sbuf[26] = st.act;
        sbuf[27] = st.ttc_speed;
        sbuf[28..32].copy_from_slice(&st.save_flags.to_le_bytes());
        sbuf[32..34].copy_from_slice(&st.level.to_le_bytes());
        sbuf[34..36].copy_from_slice(&(st.cam_selection & !0x0001).to_le_bytes());
        sbuf[36..38].copy_from_slice(&st.cam_movement_flags.to_le_bytes());
        sbuf[38..40].copy_from_slice(&st.water_level.to_le_bytes());
        sbuf[40..44].copy_from_slice(&st.mario_flags.to_le_bytes());
        sbuf[44..46].copy_from_slice(&st.coins.to_le_bytes());
        sbuf[46..48].copy_from_slice(&st.stars.to_le_bytes());
        sbuf[48..50].copy_from_slice(&st.health.to_le_bytes());
        sbuf[50..52].copy_from_slice(&st.cap_timer.to_le_bytes());
        sbuf[52] = st.squish_timer;
        sbuf[53] = st.holding as u8;
        sbuf[54..56].copy_from_slice(&st.red_coins.to_le_bytes());
        sbuf[56..60].copy_from_slice(&st.holp[0].to_bits().to_le_bytes());
        sbuf[60..64].copy_from_slice(&st.holp[1].to_bits().to_le_bytes());
        sbuf[64..68].copy_from_slice(&st.holp[2].to_bits().to_le_bytes());
        sbuf[68..70].copy_from_slice(&st.play_mode.to_le_bytes());
        sbuf[70..72].copy_from_slice(&st.delayed_warp_op.to_le_bytes());
        let structural_hash = fnv1a_64(&sbuf);

        let mut ebuf = [0u8; 66];
        ebuf[0..8].copy_from_slice(&structural_hash.to_le_bytes());
        ebuf[8..12].copy_from_slice(&st.pos[0].to_bits().to_le_bytes());
        ebuf[12..16].copy_from_slice(&st.pos[1].to_bits().to_le_bytes());
        ebuf[16..20].copy_from_slice(&st.pos[2].to_bits().to_le_bytes());
        ebuf[20..24].copy_from_slice(&st.vel[0].to_bits().to_le_bytes());
        ebuf[24..28].copy_from_slice(&st.vel[1].to_bits().to_le_bytes());
        ebuf[28..32].copy_from_slice(&st.vel[2].to_bits().to_le_bytes());
        ebuf[32..36].copy_from_slice(&st.forward_vel.to_bits().to_le_bytes());
        ebuf[36..40].copy_from_slice(&st.slide_vel[0].to_bits().to_le_bytes());
        ebuf[40..44].copy_from_slice(&st.slide_vel[1].to_bits().to_le_bytes());
        ebuf[44..48].copy_from_slice(&st.action.to_le_bytes());
        ebuf[48..50].copy_from_slice(&st.yaw.to_le_bytes());
        ebuf[50..52].copy_from_slice(&st.pitch.to_le_bytes());
        ebuf[52..54].copy_from_slice(&st.action_state.to_le_bytes());
        ebuf[54..56].copy_from_slice(&st.action_timer.to_le_bytes());
        ebuf[56..58].copy_from_slice(&st.angle_vel[0].to_le_bytes());
        ebuf[58..60].copy_from_slice(&st.angle_vel[1].to_le_bytes());
        ebuf[60..62].copy_from_slice(&st.angle_vel[2].to_le_bytes());
        ebuf[62..64].copy_from_slice(&st.transition.to_le_bytes());
        // Match the raw structural mask. Keep existing non-flashing hashes stable.
        ebuf[64..66].copy_from_slice(&st.invinc_timer.to_le_bytes());
        let exact_hash = fnv1a_64(if st.invinc_timer == 0 { &ebuf[..64] } else { &ebuf });

        Self {
            exact_hash,
            structural_hash,
            pos: st.pos,
            vel: st.vel,
            holp: st.holp,
            gt_mod64: (st.global_timer & 63) as u8,
            rng_seed: st.rng_seed,
            cam_selection: st.cam_selection,
        }
    }

    /// Automatically classifies the splice level between two arrivals `self`
    /// and `other` at the same coarse `bucket`.
    ///
    /// - `exact_hash == other.exact_hash` -> [`SpliceLevel::Exact`]
    /// - `structural_hash == other.structural_hash` and `(pos, vel)` within
    ///   `(absorb_radius, absorb_vel_tol)` -> [`SpliceLevel::Absorb`]
    /// - otherwise -> [`SpliceLevel::Prefix`]
    pub fn classify_splice(
        &self,
        other: &Self,
        absorb_radius: f32,
        absorb_vel_tol: f32,
    ) -> SpliceLevel {
        if self.exact_hash == other.exact_hash {
            return SpliceLevel::Exact;
        }
        if self.structural_hash == other.structural_hash {
            let dp = ((self.pos[0] - other.pos[0]).powi(2)
                + (self.pos[1] - other.pos[1]).powi(2)
                + (self.pos[2] - other.pos[2]).powi(2))
            .sqrt();
            let dv = ((self.vel[0] - other.vel[0]).powi(2)
                + (self.vel[1] - other.vel[1]).powi(2)
                + (self.vel[2] - other.vel[2]).powi(2))
            .sqrt();
            if dp <= absorb_radius && dv <= absorb_vel_tol {
                return SpliceLevel::Absorb;
            }
        }
        SpliceLevel::Prefix
    }
}

/// Summary of an empirical [`RamEquivCalibrator`] pass over DAG boundary pairs.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CalibrationReport {
    pub passing_pairs: usize,
    pub diverging_pairs: usize,
    pub false_negatives: usize,
    pub false_positives: usize,
    pub active_bits: u32,
    pub masked_bits: u32,
}

/// Auto-calibrates a [`RamEquivMask`] from verified passing boundary pairs
/// (clearing only bits that vary across bit-exact passing replays) and checks
/// zero false positives against known diverging boundary pairs (HOLP, `cf`,
/// WDW water level, TTC speed, star/cap flags).
pub struct RamEquivCalibrator {
    mask: RamEquivMask,
    protected: RamEquivMask,
    passing_pairs: usize,
}

impl Default for RamEquivCalibrator {
    fn default() -> Self {
        Self::new()
    }
}

impl RamEquivCalibrator {
    /// Creates a calibrator starting from `calibrated_default()` with hard
    /// protection on known soundness invariants (`HOLP`, `gMarioPlatform`,
    /// `gSaveBuffer`, `sSelectionFlags & 0x04`, `level/area/act`, `gTTCSpeedSetting`).
    pub fn new() -> Self {
        let mut prot = [0u8; CANON_RAM_LEN];
        let mut i = OFF_HOLP;
        while i < CANON_RAM_LEN {
            prot[i] = 0xFF;
            i += 1;
        }
        // Only bit 2 (`cf & 4`, Mario/Lakitu mode) is hard-protected in sSelectionFlags.
        prot[OFF_CAM_SEL] = 0x04;
        prot[OFF_CAM_SEL + 1] = 0x00;
        Self {
            mask: RamEquivMask::strict_all(),
            protected: RamEquivMask { bytes: prot },
            passing_pairs: 0,
        }
    }

    pub fn observe_passing_pair(&mut self, a: &RamSnapshot, b: &RamSnapshot) {
        for i in 0..CANON_RAM_LEN {
            let diff = (a.raw[i] ^ b.raw[i]) & !self.protected.bytes[i];
            self.mask.bytes[i] &= !diff;
        }
        self.passing_pairs += 1;
    }

    pub fn mask(&self) -> &RamEquivMask {
        &self.mask
    }

    /// Evaluates the calibrated mask on held-out passing pairs (must be `Exact`)
    /// and known diverging pairs (must NOT be `Exact`).
    pub fn evaluate(
        &self,
        passing: &[(RamSnapshot, RamSnapshot)],
        diverging: &[(RamSnapshot, RamSnapshot)],
    ) -> CalibrationReport {
        let structural = RamEquivMask::structural_only();
        let mut false_negatives = 0usize;
        for (a, b) in passing {
            if self.mask.hash_snapshot(a) != self.mask.hash_snapshot(b) {
                false_negatives += 1;
            }
        }
        let mut false_positives = 0usize;
        for (a, b) in diverging {
            let fa = a.fingerprint(&self.mask, &structural);
            let fb = b.fingerprint(&self.mask, &structural);
            if fa.exact_hash == fb.exact_hash {
                false_positives += 1;
            }
        }
        CalibrationReport {
            passing_pairs: passing.len(),
            diverging_pairs: diverging.len(),
            false_negatives,
            false_positives,
            active_bits: self.mask.active_bits(),
            masked_bits: self.mask.masked_bits(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_st() -> St {
        let mut st = St::default();
        st.level = 10;
        st.area = 1;
        st.act = 5;
        st.stars = 89;
        st.coins = 0;
        st.health = 0x880;
        st.cam_selection = 0x0004;
        st.pos = [5500.0, 1024.0, 200.0];
        st.holp = [0.0, 0.0, 0.0];
        st.save_flags = 0x1b00_018f;
        st
    }

    #[test]
    fn flashing_timer_is_exact_but_not_structural() {
        let mut s = sample_st();
        let a = RamFingerprint::from_st(&s);
        s.invinc_timer = 4;
        let b = RamFingerprint::from_st(&s);
        assert_ne!(a.exact_hash, b.exact_hash);
        assert_eq!(a.structural_hash, b.structural_hash);
    }

    #[test]
    fn splice_precedence_is_strictest_wins_and_none_neutral() {
        assert_eq!(SpliceLevel::resolve([None, None]), SpliceLevel::Prefix);
        assert_eq!(
            SpliceLevel::resolve([None, Some(SpliceLevel::Exact), None]),
            SpliceLevel::Exact
        );
        assert_eq!(
            SpliceLevel::resolve([Some(SpliceLevel::Exact), Some(SpliceLevel::Absorb)]),
            SpliceLevel::Absorb
        );
        assert_eq!(
            SpliceLevel::resolve([
                Some(SpliceLevel::Exact),
                Some(SpliceLevel::Absorb),
                Some(SpliceLevel::Prefix),
            ]),
            SpliceLevel::Prefix
        );
    }

    #[test]
    fn holp_difference_prevents_exact_and_absorb_false_positive() {
        let a = sample_st();
        let mut b = sample_st();
        b.holp = [123.0, 456.0, 789.0];
        let fa = RamFingerprint::from_st(&a);
        let fb = RamFingerprint::from_st(&b);
        assert_ne!(fa.exact_hash, fb.exact_hash);
        assert_ne!(fa.structural_hash, fb.structural_hash);
        // HOLP difference MUST force Prefix (never false Exact or Absorb)!
        assert_eq!(fa.classify_splice(&fb, 64.0, 16.0), SpliceLevel::Prefix);
    }

    #[test]
    fn transient_cf_bit0_ignored_while_cf_bit2_strictly_separated() {
        let a = sample_st(); // cf = 0x0004
        let mut b_transient = sample_st();
        b_transient.cam_selection = 0x0005; // transient bit 0 differs
        let mut b_cf0 = sample_st();
        b_cf0.cam_selection = 0x0000; // Mario vs Lakitu cam mode differs!

        let fa = RamFingerprint::from_st(&a);
        let ft = RamFingerprint::from_st(&b_transient);
        let f0 = RamFingerprint::from_st(&b_cf0);

        assert_eq!(fa.classify_splice(&ft, 64.0, 16.0), SpliceLevel::Exact);
        assert_eq!(fa.classify_splice(&f0, 64.0, 16.0), SpliceLevel::Prefix);
    }

    #[test]
    fn small_pose_delta_classifies_as_absorb_and_large_as_prefix() {
        let a = sample_st();
        let mut b_near = sample_st();
        b_near.pos[0] += 12.0;
        b_near.vel[0] += 2.0;
        let mut b_far = sample_st();
        b_far.pos[0] += 200.0;

        let fa = RamFingerprint::from_st(&a);
        let fn_ = RamFingerprint::from_st(&b_near);
        let ff = RamFingerprint::from_st(&b_far);

        assert_eq!(fa.classify_splice(&fn_, 64.0, 16.0), SpliceLevel::Absorb);
        assert_eq!(fa.classify_splice(&ff, 64.0, 16.0), SpliceLevel::Prefix);
    }

    #[test]
    fn jp_spawning_displacement_g_mario_platform_prevents_false_exact() {
        let mut s1 = RamSnapshot { raw: [0u8; CANON_RAM_LEN], global_timer: 500, rng_seed: 0x2222 };
        s1.raw[OFF_CAM_SEL] = 0x04;
        let mut s_disp = s1.clone();
        // Non-null stale gMarioPlatform carried across a JP level unload!
        s_disp.raw[OFF_MARIO_PLATFORM..OFF_MARIO_PLATFORM + 4]
            .copy_from_slice(&0x007b_1234u32.to_le_bytes());

        let exact = RamEquivMask::calibrated_default();
        let structural = RamEquivMask::structural_only();
        let f1 = s1.fingerprint(&exact, &structural);
        let fd = s_disp.fingerprint(&exact, &structural);
        assert_ne!(f1.exact_hash, fd.exact_hash);
        assert_ne!(f1.structural_hash, fd.structural_hash);
        assert_eq!(f1.classify_splice(&fd, 64.0, 16.0), SpliceLevel::Prefix);
    }

    #[test]
    fn calibrator_learns_dont_care_bit_without_losing_holp_or_cf() {
        let mut s1 = RamSnapshot { raw: [0u8; CANON_RAM_LEN], global_timer: 100, rng_seed: 0x1234 };
        s1.raw[OFF_CAM_SEL] = 0x04;
        let mut s2 = s1.clone();
        s2.raw[OFF_CAM_SEL] = 0x05; // bit 0 differs on passing pair

        let mut cal = RamEquivCalibrator::new();
        cal.observe_passing_pair(&s1, &s2);
        assert_eq!(cal.mask().masked_bits(), 1);
        assert_eq!(cal.mask().bytes[OFF_CAM_SEL], 0xFE);

        // Diverging pairs: HOLP change & cf=0x0 change
        let mut s_holp = s1.clone();
        s_holp.raw[OFF_HOLP..OFF_HOLP + 4].copy_from_slice(&42.0f32.to_le_bytes());
        let mut s_cf0 = s1.clone();
        s_cf0.raw[OFF_CAM_SEL] = 0x00;

        let rep = cal.evaluate(&[(s1.clone(), s2)], &[(s1.clone(), s_holp), (s1, s_cf0)]);
        assert_eq!(rep.false_negatives, 0);
        assert_eq!(rep.false_positives, 0);
    }
}
