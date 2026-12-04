//! Canonical 64-bit `StateHash` extraction alongside [`crate::read_state`],
//! bit-exact with `tools/gpu_matrix/state_hash.py` (FNV-1a 64/32, zero
//! external dependencies).
//!
//! Two course-entry states sharing the same `StateHash` evolve identically
//! (or phase-equivalently) under the course's coupling profile (`TTC`, `LLL`,
//! `BBH`, `WF`, `HMC`, `JRB`, `SSL`, `SL`, `WDW`, `RR`), enabling cross-order
//! deduplication for `(State Hash x Target Star)` matrix searches.

use sm64_binds::SM64Game;

use crate::layout::{
    OBJ_activeFlags, OBJ_behavior, OBJ_oAction, OBJ_oFaceAngleYaw, OBJ_oPosX, OBJ_oPosY,
    OBJ_oPosZ, OBJ_oTimer, OBJECT_POOL_CAPACITY, OBJECT_SIZE, addrs,
};

pub const FNV64_OFFSET: u64 = 0xcbf2_9ce4_8422_2325;
pub const FNV64_PRIME: u64 = 0x0100_0000_01b3;
pub const FNV32_OFFSET: u32 = 0x811c_9dc5;
pub const FNV32_PRIME: u32 = 0x0100_0193;

#[inline]
pub fn fnv1a_64(bytes: &[u8]) -> u64 {
    let mut h = FNV64_OFFSET;
    for &b in bytes {
        h ^= u64::from(b);
        h = h.wrapping_mul(FNV64_PRIME);
    }
    h
}

#[inline]
pub fn fnv1a_32_step(mut h: u32, bytes: &[u8]) -> u32 {
    for &b in bytes {
        h ^= u32::from(b);
        h = h.wrapping_mul(FNV32_PRIME);
    }
    h
}

/// Canonical 64-bit FNV-1a over the exact 20-byte LE struct `<hhhhHHII`:
/// `(level, area, act, ttc_speed, rng_seed, pad=0, gt_phase, obj_sig_u32)`.
pub fn state_hash_u64(
    level: i16,
    area: i16,
    act: i16,
    ttc_speed: i16,
    rng_seed: u16,
    gt_phase: u32,
    obj_sig_u32: u32,
) -> u64 {
    let mut buf = [0u8; 20];
    buf[0..2].copy_from_slice(&level.to_le_bytes());
    buf[2..4].copy_from_slice(&area.to_le_bytes());
    buf[4..6].copy_from_slice(&act.to_le_bytes());
    buf[6..8].copy_from_slice(&ttc_speed.to_le_bytes());
    buf[8..10].copy_from_slice(&rng_seed.to_le_bytes());
    // buf[10..12] = 0u16 pad
    buf[12..16].copy_from_slice(&gt_phase.to_le_bytes());
    buf[16..20].copy_from_slice(&obj_sig_u32.to_le_bytes());
    fnv1a_64(&buf)
}

/// 32-bit FNV-1a over `gObjectPool[0..240]` active moving objects
/// (`activeFlags != 0 && !(timer == 0 && action == 0 && yaw == 0)`), each
/// packed as `<Iiiiiii`: `(bhv, action, timer, round(px), round(py), round(pz), (yaw & 0xFFFF) >> 4)`.
pub fn extract_moving_obj_sig(mem: &[u8], g_object_pool: u32) -> u32 {
    let pool = g_object_pool as usize;
    let mut h = FNV32_OFFSET;
    let mut rec = [0u8; 28];
    for slot in 0..OBJECT_POOL_CAPACITY as usize {
        let base = pool + slot * OBJECT_SIZE;
        if base + OBJECT_SIZE > mem.len() {
            break;
        }
        let active = u16::from_le_bytes(mem[base + OBJ_activeFlags..base + OBJ_activeFlags + 2].try_into().unwrap());
        if active == 0 {
            continue;
        }
        let bhv = u32::from_le_bytes(mem[base + OBJ_behavior..base + OBJ_behavior + 4].try_into().unwrap());
        let action = i32::from_le_bytes(mem[base + OBJ_oAction..base + OBJ_oAction + 4].try_into().unwrap());
        let timer = i32::from_le_bytes(mem[base + OBJ_oTimer..base + OBJ_oTimer + 4].try_into().unwrap());
        let yaw = i32::from_le_bytes(mem[base + OBJ_oFaceAngleYaw..base + OBJ_oFaceAngleYaw + 4].try_into().unwrap());
        if timer == 0 && action == 0 && yaw == 0 {
            continue;
        }
        let px = f32::from_le_bytes(mem[base + OBJ_oPosX..base + OBJ_oPosX + 4].try_into().unwrap());
        let py = f32::from_le_bytes(mem[base + OBJ_oPosY..base + OBJ_oPosY + 4].try_into().unwrap());
        let pz = f32::from_le_bytes(mem[base + OBJ_oPosZ..base + OBJ_oPosZ + 4].try_into().unwrap());
        rec[0..4].copy_from_slice(&bhv.to_le_bytes());
        rec[4..8].copy_from_slice(&action.to_le_bytes());
        rec[8..12].copy_from_slice(&timer.to_le_bytes());
        rec[12..16].copy_from_slice(&(px.round_ties_even() as i32).to_le_bytes());
        rec[16..20].copy_from_slice(&(py.round_ties_even() as i32).to_le_bytes());
        rec[20..24].copy_from_slice(&(pz.round_ties_even() as i32).to_le_bytes());
        rec[24..28].copy_from_slice(&(((yaw as u32) & 0xFFFF) >> 4).to_le_bytes());
        h = fnv1a_32_step(h, &rec);
    }
    h
}

/// Coupling axes for one SM64 course (matches `tools/gpu_matrix/state_hash.py`).
#[derive(Clone, Copy, Debug)]
pub struct CourseProfile {
    pub name: &'static str,
    pub level_id: i16,
    pub use_rng: bool,
    pub use_gt: bool,
    pub gt_modulus: u32,
    pub use_ttc_speed: bool,
    pub use_obj_sig: bool,
}

pub const COURSE_PROFILES: &[CourseProfile] = &[
    CourseProfile { name: "TTC", level_id: 14, use_rng: true,  use_gt: false, gt_modulus: 0,   use_ttc_speed: true,  use_obj_sig: true },
    CourseProfile { name: "LLL", level_id: 22, use_rng: false, use_gt: true,  gt_modulus: 360, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "BBH", level_id: 4,  use_rng: true,  use_gt: true,  gt_modulus: 256, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "WF",  level_id: 24, use_rng: true,  use_gt: true,  gt_modulus: 180, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "HMC", level_id: 7,  use_rng: true,  use_gt: true,  gt_modulus: 240, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "JRB", level_id: 12, use_rng: true,  use_gt: true,  gt_modulus: 256, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "SSL", level_id: 8,  use_rng: true,  use_gt: false, gt_modulus: 0,   use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "SL",  level_id: 10, use_rng: true,  use_gt: true,  gt_modulus: 180, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "WDW", level_id: 11, use_rng: true,  use_gt: true,  gt_modulus: 240, use_ttc_speed: false, use_obj_sig: true },
    CourseProfile { name: "RR",  level_id: 15, use_rng: true,  use_gt: false, gt_modulus: 0,   use_ttc_speed: false, use_obj_sig: true },
];

pub fn profile_by_name(name: &str) -> Option<CourseProfile> {
    COURSE_PROFILES.iter().copied().find(|p| p.name.eq_ignore_ascii_case(name))
}

pub fn profile_by_level(level: i16) -> Option<CourseProfile> {
    COURSE_PROFILES.iter().copied().find(|p| p.level_id == level)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StateHashInfo {
    pub course: String,
    pub hash_u64: u64,
    pub hash_key: String,
    pub level: i16,
    pub area: i16,
    pub act: i16,
    pub ttc_speed: i16,
    pub rng_seed: u16,
    pub gt_raw: u32,
    pub gt_phase: u32,
    pub obj_sig_u32: u32,
}

/// Extracts canonical 64-bit `StateHashInfo` directly from a live [`SM64Game`],
/// zero-copy over linear memory.
pub fn read_state_hash(game: &SM64Game, profile: &CourseProfile, canonical_act: Option<i16>) -> StateHashInfo {
    let a = addrs();
    game.with_memory(|m| {
        let i16_at = |addr: u32| i16::from_le_bytes(m[addr as usize..addr as usize + 2].try_into().unwrap());
        let u16_at = |addr: u32| u16::from_le_bytes(m[addr as usize..addr as usize + 2].try_into().unwrap());
        let u32_at = |addr: u32| u32::from_le_bytes(m[addr as usize..addr as usize + 4].try_into().unwrap());

        let level = i16_at(a.gCurrLevelNum);
        let area = i16_at(a.gCurrAreaIndex);
        let act = canonical_act.unwrap_or_else(|| i16_at(a.gCurrActNum));
        let rng_raw = u16_at(a.gRandomSeed16);
        let gt_raw = u32_at(a.gGlobalTimer);
        let ts_raw = i16_at(a.gTTCSpeedSetting);

        let rng_seed = if profile.use_rng { rng_raw } else { 0 };
        let gt_phase = if profile.use_gt {
            if profile.gt_modulus > 0 { gt_raw % profile.gt_modulus } else { gt_raw }
        } else {
            0
        };
        let ttc_speed = if profile.use_ttc_speed { ts_raw } else { 0 };
        let obj_sig_u32 = if profile.use_obj_sig && level == profile.level_id {
            extract_moving_obj_sig(m, a.gObjectPool)
        } else {
            0
        };
        let hash_u64 = state_hash_u64(level, area, act, ttc_speed, rng_seed, gt_phase, obj_sig_u32);
        let hash_key = format!("{}:{hash_u64:016x}", profile.name);
        StateHashInfo {
            course: profile.name.to_string(),
            hash_u64,
            hash_key,
            level,
            area,
            act,
            ttc_speed,
            rng_seed,
            gt_raw,
            gt_phase,
            obj_sig_u32,
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn canonical_state_hash_matches_python_golden_vectors() {
        // Golden vectors from `tools/gpu_matrix/state_hash.py` (#82).
        let h_ttc = state_hash_u64(14, 1, 1, 2, 0x1234, 0, 0xdead_beef);
        assert_eq!(h_ttc, 0xc7eb_9db1_8991_dec1);
        assert_eq!(format!("TTC:{h_ttc:016x}"), "TTC:c7eb9db18991dec1");

        let h_lll = state_hash_u64(22, 1, 1, 0, 0x0000, 195, 0x0000_0000);
        assert_eq!(h_lll, 0xab1c_56af_9aad_f1d8);
        assert_eq!(format!("LLL:{h_lll:016x}"), "LLL:ab1c56af9aadf1d8");
    }
}
