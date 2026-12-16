//! Reading [`St`] and [`Obj`] out of the game's linear memory, at the
//! addresses and offsets in [`crate::layout`].

use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use anyhow::{Result, bail};
use sm64_binds::SM64Game;

use crate::layout::*;
use crate::{Obj, St};

struct Mem<'a>(&'a [u8], &'static Addrs);

impl Mem<'_> {
    fn bytes<const N: usize>(&self, addr: usize) -> [u8; N] {
        self.0[addr..addr + N].try_into().unwrap()
    }
    fn u32(&self, addr: usize) -> u32 {
        u32::from_le_bytes(self.bytes(addr))
    }
    fn i32(&self, addr: usize) -> i32 {
        i32::from_le_bytes(self.bytes(addr))
    }
    fn i16(&self, addr: usize) -> i16 {
        i16::from_le_bytes(self.bytes(addr))
    }
    fn i8(&self, addr: usize) -> i8 {
        self.0[addr] as i8
    }
    fn f32(&self, addr: usize) -> f32 {
        f32::from_le_bytes(self.bytes(addr))
    }
    fn vec3(&self, addr: usize) -> [f32; 3] {
        [self.f32(addr), self.f32(addr + 4), self.f32(addr + 8)]
    }
    /// The `struct Surface *` stored at `addr`, if non-null and in memory.
    fn surface(&self, addr: usize) -> Option<usize> {
        let s = self.u32(addr) as usize;
        (s != 0 && s + SURFACE_SIZE <= self.0.len()).then_some(s)
    }
    /// The `struct Object *` stored at `addr`, if it points at a slot of
    /// the object pool.
    fn pool_obj(&self, addr: usize) -> Option<usize> {
        let o = self.u32(addr) as usize;
        let pool = self.1.gObjectPool as usize;
        (o >= pool && o < pool + OBJECT_SIZE * OBJECT_POOL_CAPACITY as usize && (o - pool) % OBJECT_SIZE == 0).then_some(o)
    }
}

/// The behaviour script at `addr`, by name (the running game's version).
pub fn bhv_name(addr: u32) -> Option<&'static str> {
    let b = addrs().behaviours;
    b.binary_search_by_key(&addr, |&(a, _)| a).ok().map(|i| b[i].1)
}

/// The address of the behaviour script called `name` (the running game's
/// version).
pub fn bhv_addr(name: &str) -> Option<u32> {
    static BY_NAME: [OnceLock<HashMap<&'static str, u32>>; 2] = [OnceLock::new(), OnceLock::new()];
    let v = crate::version::current();
    BY_NAME[v as usize]
        .get_or_init(|| crate::layout::of(v).behaviours.iter().map(|&(a, n)| (n, a)).collect())
        .get(name)
        .copied()
}

/// Fails unless the layout matches the game: Mario's object must be in the
/// object pool and run `bhvMario`. Call once per game build before searching.
pub fn check_layout(game: &SM64Game) -> Result<()> {
    crate::version::try_set(crate::Version::from(game.get_version()))?;
    let a = addrs();
    let (mario, pool) = (a.gMarioStates as usize, a.gObjectPool as usize);
    game.with_memory(|m| {
        let m = Mem(m, a);
        let obj = m.u32(mario + MARIO_marioObj) as usize;
        let pool_end = pool + OBJECT_SIZE * OBJECT_POOL_CAPACITY as usize;
        if obj < pool || obj >= pool_end || (obj - pool) % OBJECT_SIZE != 0 {
            bail!("gMarioState->marioObj ({obj:#x}) is not in gObjectPool: core/src/layout.rs doesn't match this game build (rerun tools/gen_layout.py)");
        }
        let bhv = m.u32(obj + OBJ_behavior);
        if bhv_addr("bhvMario") != Some(bhv) {
            bail!("Mario's object runs {bhv:#x}, not bhvMario: core/src/layout.rs doesn't match this game build");
        }
        let pos = m.vec3(mario + MARIO_pos);
        let opos = m.vec3(obj + OBJ_oPosX);
        // Far apart, not equal: Mario's object can lag his state by a frame (t1 step 578, BBH: 45 units apart
        // at boot, and the campaign stopped). Wrong offsets give unrelated values; the pool and behaviour
        // checks above are the strong ones.
        if crate::dist(pos, opos) > 500.0 {
            bail!("Mario's position {pos:?} and his object's {opos:?} differ: object field offsets are wrong");
        }
        Ok(())
    })
}

/// Mario and progress after `frame` frames; with `objects`, also every active
/// object in the pool.
/// Reads Mario's state (and optionally loaded objects) from `game` using the
/// process's active ROM version layout ([`crate::version::current`]).
pub fn read_state(game: &SM64Game, frame: u32, objects: bool) -> St {
    read_state_for_version(game, frame, objects, crate::version::current())
}

/// Reads Mario's state from `game` using an explicit ROM `version` layout
/// without touching global [`crate::version::current`] (used e.g. to replay a
/// US human guide `.m64` inside a JP search process).
pub fn read_state_for_version(game: &SM64Game, frame: u32, objects: bool, version: crate::Version) -> St {
    let a = crate::layout::of(version);
    let mario = a.gMarioStates as usize;
    let pool = a.gObjectPool as usize;
    game.with_memory(|m| {
        let m = Mem(m, a);
        let save_file = (m.i16(a.gCurrSaveFileNum as usize).max(1) - 1) as usize;
        let flags = m.u32(a.gSaveBuffer as usize + save_file * SAVE_FILE_STRIDE + SAVE_FILE_FLAGS);
        let keys = (flags & (SAVE_FLAG_HAVE_KEY_1 | SAVE_FLAG_UNLOCKED_BASEMENT_DOOR) != 0) as u8
            + (flags & (SAVE_FLAG_HAVE_KEY_2 | SAVE_FLAG_UNLOCKED_UPSTAIRS_DOOR) != 0) as u8;
        let floor = m.surface(mario + MARIO_floor);
        let floor_obj = floor.and_then(|f| m.pool_obj(f + SURFACE_object));
        let ceil = m.surface(mario + MARIO_ceil);
        let ceil_obj = ceil.and_then(|c| m.pool_obj(c + SURFACE_object));
        let body = m.u32(mario + MARIO_marioBodyState) as usize;
        let holp = if body == a.gBodyStates as usize {
            m.vec3(body + BODY_heldObjLastPosition)
        } else {
            [f32::NAN; 3]
        };
        let ctrl = m.u32(mario + MARIO_controller) as usize;
        let prev_button = if ctrl != 0 && ctrl + CONTROLLER_buttonDown + 2 <= m.0.len() {
            m.i16(ctrl + CONTROLLER_buttonDown) as u16
        } else {
            0
        };
        let delayed_warp_op = m.i16(a.sDelayedWarpOp as usize);
        let st = St {
            frame,
            pos: m.vec3(mario + MARIO_pos),
            vel: m.vec3(mario + MARIO_vel),
            forward_vel: m.f32(mario + MARIO_forwardVel),
            slide_vel: [m.f32(mario + MARIO_slideVelX), m.f32(mario + MARIO_slideVelZ)],
            yaw: m.i16(mario + MARIO_faceAngle + 2),
            pitch: m.i16(mario + MARIO_faceAngle),
            angle_vel: [0, 2, 4].map(|k| m.i16(mario + MARIO_angleVel + k)),
            water_level: m.i16(mario + MARIO_waterLevel),
            cam_yaw: m.i16(a.gLakituState as usize + LAKITU_yaw),
            cam_selection: m.i16(a.sSelectionFlags as usize) as u16,
            cam_movement_flags: m.i16(a.gCameraMovementFlags as usize) as u16,
            action: m.u32(mario + MARIO_action),
            mario_flags: m.u32(mario + MARIO_flags),
            holding: m.u32(mario + MARIO_heldObj) != 0,
            invinc_timer: m.i16(mario + MARIO_invincTimer),
            holp,
            held_slot: {
                let h = m.u32(mario + MARIO_heldObj) as usize;
                (h >= pool && h < pool + OBJECT_SIZE * OBJECT_POOL_CAPACITY as usize).then(|| ((h - pool) / OBJECT_SIZE) as u16)
            },
            red_coins: m.i8(a.gRedCoinsCollected as usize) as i16,
            level: m.i16(a.gCurrLevelNum as usize) as u16,
            area: m.i16(a.gCurrAreaIndex as usize) as u8,
            act: m.i16(a.gCurrActNum as usize) as u8,
            course: m.i16(a.gCurrCourseNum as usize),
            stars: m.i16(mario + MARIO_numStars),
            keys,
            coins: m.i16(mario + MARIO_numCoins),
            lives: m.i8(mario + MARIO_numLives),
            health: m.i16(mario + MARIO_health),
            play_mode: m.i16(a.sCurrPlayMode as usize),
            // Both portable layouts place sDelayedWarpTimer at sDelayedWarpOp + 0x16
            // (US 0xb0a100, JP 0xa9ee40). Ignore the stale value after a warp.
            delayed_warp_timer: if delayed_warp_op != 0 {
                m.i16(a.sDelayedWarpOp as usize + 0x16)
            } else { 0 },
            delayed_warp_op,
            transition: m.i16(a.sTransitionTimer as usize),
            dialog: m.i16(a.gDialogID as usize),
            dialog_choice: m.i8(a.gLastDialogResponse as usize) == 1,
            menu_line: m.i8(a.gDialogLineNum as usize),
            menu_mode: m.i16(a.gMenuMode as usize),
            act_select: m.i8(a.sLoadedActNum as usize) == 0 && m.i32(a.sActSelectorMenuTimer as usize) > 0,
            act_init: m.i8(a.sInitSelectedActNum as usize) as u8,
            act_cursor: m.i8(a.sSelectableStarIndex as usize),
            dialog_state: m.i8(a.gDialogBoxState as usize),
            dialog_last_page: m.i16(a.gLastDialogPageStrPos as usize) == -1,
            menu_timer: if m.i16(a.gMenuMode as usize) == MENU_MODE_RENDER_COURSE_COMPLETE_SCREEN as i16 {
                m.i32(a.gCourseDoneMenuTimer as usize)
            } else if m.i8(a.sLoadedActNum as usize) == 0 && m.i32(a.sActSelectorMenuTimer as usize) > 0 {
                m.i32(a.sActSelectorMenuTimer as usize)
            } else {
                0
            },
            floor_y: m.f32(mario + MARIO_floorHeight),
            ceil_y: m.f32(mario + MARIO_ceilHeight),
            floor_type: floor.map_or(-1, |f| m.i16(f + SURFACE_type)),
            floor_normal: floor.map_or([0.0; 3], |f| m.vec3(f + SURFACE_normal)),
            ceil_normal: ceil.map_or([0.0; 3], |c| m.vec3(c + SURFACE_normal)),
            floor_obj: floor_obj.map(|o| ((o - pool) / OBJECT_SIZE) as u16),
            ceil_obj: ceil_obj.map(|o| ((o - pool) / OBJECT_SIZE) as u16),
            floor_obj_vy: floor_obj.map(|o| m.f32(o + OBJ_oVelY)),
            floor_obj_y: floor_obj.map(|o| m.f32(o + OBJ_oPosY)),
            squish_timer: m.0[mario + MARIO_squishTimer],
            action_state: m.i16(mario + MARIO_actionState) as u16,
            prev_action: m.u32(mario + MARIO_prevAction),
            cannon_base_yaw: (m.u32(mario + MARIO_action) == ACT_IN_CANNON)
                .then(|| m.pool_obj(mario + MARIO_marioObj)).flatten()
                .map(|obj| m.i32(obj + 0x10c) as i16),
            action_timer: m.i16(mario + MARIO_actionTimer) as u16,
            cap_timer: m.i16(mario + MARIO_capTimer) as u16,
            wall_normal: m.surface(mario + MARIO_wall).map(|w| m.vec3(w + SURFACE_normal)),
            course_stars: m.bytes(a.gSaveBuffer as usize + save_file * SAVE_FILE_STRIDE + SAVE_FILE_COURSE_STARS),
            save_flags: flags,
            ttc_speed: m.i8(a.gTTCSpeedSetting as usize) as u8,
            rng_seed: m.i16(a.gRandomSeed16 as usize) as u16,
            global_timer: m.u32(a.gGlobalTimer as usize),
            time_stop: m.u32(a.gTimeStopState as usize),
            prev_button,
            objects: objects.then(|| Arc::new(read_objects(&m))),
        };
        if objects {
            // Objectives' static-floor probes (off unless one asked).
            crate::geo::observe_floors(m.0, &st);
            // OBRRT_GEO: the walkable mesh of this area, built once.
            crate::geo::observe(m.0, &st);
            // OBRRT_BLJ_SCAN_OBJECTS: the object collision near Mario.
            if crate::dyngeo::on() {
                crate::dyngeo::attach(&st, crate::dyngeo::read(m.0, st.pos));
            }
        }
        st
    })
}

fn static_id() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ON.get_or_init(|| crate::flags::var("OBRRT_STATIC_ID").is_ok_and(|v| v == "1"))
}

/// Behaviours without SET_HOME whose objects stay where the level put them.
const STATIC_BHV: [&str; 12] = [
    "bhvStar",
    "bhvRedCoin",
    "bhvYellowCoin",
    "bhvOneCoin",
    "bhvHiddenBlueCoin",
    "bhvHiddenStar",
    "bhvHiddenStarTrigger",
    "bhvHiddenRedCoinStar",
    "bhvBowserCourseRedCoinStar",
    "bhvWarp",
    "bhvFadingWarp",
    "bhvWarpPipe",
];

/// How [`read_objects`] derives an object's id (see the comments there).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum IdRule {
    Plain,
    /// `bhvSpawnedStar` / `bhvSpawnedStarNoLevelExit`: by star number under `OBRRT_STATIC_ID`.
    SpawnedStar,
    /// One of [`STATIC_BHV`]: by position under `OBRRT_STATIC_ID`.
    Static,
}

/// Which behaviour-specific field [`read_objects`] reports as [`Obj::value`].
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum ValueRule {
    /// `oDamageOrCoinValue`.
    Default,
    Pyramid,
    CoinFormation,
    KoopaRaceEndpoint,
    SnowmansBottom,
    /// `oFaceAngleRoll`: `bhvSwingPlatform`, `bhvClockMinuteHand`.
    FaceRoll,
    TtcPendulum,
    MrI,
    DddPole,
    /// `oTimer`: `bhvGhostHuntBoo`, `bhvMerryGoRoundBoo`.
    Timer,
    Koopa,
    WaterRing,
    RingManager,
}

fn classify(name: &str) -> (IdRule, ValueRule) {
    let id = if matches!(name, "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit") {
        IdRule::SpawnedStar
    } else if STATIC_BHV.contains(&name) {
        IdRule::Static
    } else {
        IdRule::Plain
    };
    let value = match name {
        "bhvBitfsTiltingInvertedPyramid" => ValueRule::Pyramid,
        "bhvCoinFormation" => ValueRule::CoinFormation,
        "bhvKoopaRaceEndpoint" => ValueRule::KoopaRaceEndpoint,
        "bhvSnowmansBottom" => ValueRule::SnowmansBottom,
        "bhvSwingPlatform" | "bhvClockMinuteHand" => ValueRule::FaceRoll,
        "bhvTTCPendulum" => ValueRule::TtcPendulum,
        "bhvMrI" => ValueRule::MrI,
        "bhvDDDPole" => ValueRule::DddPole,
        "bhvGhostHuntBoo" | "bhvMerryGoRoundBoo" => ValueRule::Timer,
        "bhvKoopa" => ValueRule::Koopa,
        "bhvJetStreamWaterRing" | "bhvMantaRayWaterRing" => ValueRule::WaterRing,
        "bhvJetStreamRingSpawner" | "bhvMantaRayRingManager" => ValueRule::RingManager,
        _ => ValueRule::Default,
    };
    (id, value)
}

/// Classify each script once per ROM. Cross-ROM diagnostics can read a layout
/// other than the process default.
fn bhv_rules(layout: &'static Addrs) -> &'static [(IdRule, ValueRule)] {
    static RULES: [OnceLock<Box<[(IdRule, ValueRule)]>>; 2] = [OnceLock::new(), OnceLock::new()];
    let jp = std::ptr::eq(layout, &jp::ADDRS);
    RULES[jp as usize].get_or_init(|| layout.behaviours.iter().map(|&(_, n)| classify(n)).collect())
}

fn read_objects(m: &Mem) -> Vec<Obj> {
    let (mario, pool) = (m.1.gMarioStates as usize, m.1.gObjectPool as usize);
    let mario_obj = m.u32(mario + MARIO_marioObj) as usize;
    let (table, rules) = (m.1.behaviours, bhv_rules(m.1));
    let static_id = static_id();
    let live = |i: usize| {
        let o = pool + i * OBJECT_SIZE;
        (m.i16(o + OBJ_activeFlags) as u16 as u32 & ACTIVE_FLAG_ACTIVE != 0 && o != mario_obj).then_some(o)
    };
    let n = (0..OBJECT_POOL_CAPACITY as usize).filter(|&i| live(i).is_some()).count();
    let mut out = Vec::with_capacity(n);
    for i in 0..OBJECT_POOL_CAPACITY as usize {
        let Some(o) = live(i) else { continue };
        let bhv = m.u32(o + OBJ_behavior);
        let (id_rule, value_rule) =
            table.binary_search_by_key(&bhv, |&(a, _)| a).map_or((IdRule::Plain, ValueRule::Default), |k| rules[k]);
        let home = m.vec3(o + OBJ_oHomeX);
        // oHome is only set by SET_HOME in a behaviour script; objects
        // without it have home 0,0,0, and every one of a behaviour would
        // share an id. Those are told apart by pool slot (stable while the
        // level stays loaded; objects spawn in the same order).
        let rounded = home.map(|v| v.round() as i32);
        // OBRRT_STATIC_ID=1: the ones that never move (stars, coins
        // placed by the level, secrets, warps) are told apart by position
        // instead. The slot differs by the way an area was entered (SSL's
        // pyramid in campaign t1 step 153: the star inside was
        // `bhvStar@-2147483648,<slot>,0` under 11 slots, 11 goals for one
        // star, each with its own cells, wear and checkpoints).
        // A spawned star (Toad's, MIPS's, a box's) takes its home from where
        // Mario stands as it appears (sparkle_spawn_star.inc.c): its id was
        // a new one for every such place. The castle tree zt-totwc-1 of
        // 2026-11-10 had all twelve of its goals on Toad's one star
        // (`bhvSpawnedStarNoLevelExit@1740,-1131,-1918`, `...-2026`, ...),
        // 332 collections, 38.5% of its frames, and the goal it was sent
        // for (`Zone::Go`, a lower weight) off the list. By its star number.
        let id_home = if static_id && id_rule == IdRule::SpawnedStar {
            [i32::MIN, -1 - (m.u32(o + OBJ_oBehParams) >> 24) as i32, 0]
        } else if rounded != [0, 0, 0] {
            rounded
        } else if static_id && id_rule == IdRule::Static {
            m.vec3(o + OBJ_oPosX).map(|v| v.round() as i32)
        } else {
            [i32::MIN, i as i32, 0]
        };
        let value = match value_rule {
            // A coin formation (bhvCoinFormation) has no coin value: its `value` is the
            // coins it would still spawn, from its collected-coin bits (oCoinUnkF4 at 0xF4,
            // coin.inc.c): 5 for a line (types 0, 1), 8 for a ring or an arrow. They are
            // unspawned until Mario is within 2000 units, and the 100-coin macro counts
            // them (twostar.rs `coin_sources`).
            ValueRule::CoinFormation => {
                let n = if (m.u32(o + OBJ_oBehParams) >> 16) & 7 < 2 { 5 } else { 8 };
                let got = m.u32(o + 0xF4) & 0xFF;
                (0..n).filter(|b| got & (1 << b) == 0).count() as i32
            }
            // The race's outcome (koopa.inc.c bhv_koopa_race_endpoint_update): 10 once the race has
            // ended (oKoopaRaceEndpointRaceEnded, 0x104) plus oKoopaRaceEndpointRaceStatus (0xFC: 1 Mario
            // won, -1 he was shot from a cannon, back to 0 when the star spawns). 11: won, star to come.
            ValueRule::KoopaRaceEndpoint => {
                if m.i32(o + 0x104) != 0 { 10 + m.i32(o + 0xFC) } else { m.i32(o + 0xFC) }
            }
            // The heading it rolls on (oSnowmansBottomUnkF8, 0xF8, snowman.inc.c): the path's target yaw in
            // action 1; in action 2 the yaw fixed at the path's end (towards Mario if he passed the
            // checkpoint and stood within 0x2000 of the roll's heading, else straight on).
            ValueRule::SnowmansBottom => m.i32(o + 0xF8),
            // bhvSwingPlatform: the pendulum's roll (oFaceAngleRoll, 0xD8; swing_platform.inc.c): +-0x2000
            // over a 256-frame period, so the objective can time the crossing.
            // bhvClockMinuteHand: the TTC clock painting's minute hand roll (clock_arm.inc.c):
            // determines `gTTCSpeedSetting` when Mario enters TTC.
            ValueRule::FaceRoll => m.i32(o + OBJ_oFaceAngleRoll),
            // The TTC pendulum's swing accel (`oTTCPendulumAngleAccel`, f32 at 0x100,
            // ttc_pendulum.inc.c), rounded: 13 (slow draw) / 42 (fast draw) / 0 (stopped).
            // The 2026 TTC ILs dive onto a pendulum that drew 42.0 (`TTCPendulumAccel` lens).
            // v136: packed with the rest of the swing state so the lens can predict the launch frame:
            // `sign(vel) * (accel + 100 * delay + 10_000 * |vel / accel|)` with `oTTCPendulumAngleVel`
            // (0xFC, always a multiple of the accel) and `oTTCPendulumDelay` (0x104, 0 or 5..=34).
            // `|value| % 100` is still the accel; the angle itself is `pitch_roll[1]` (oFaceAngleRoll).
            ValueRule::TtcPendulum => {
                let accel = (m.f32(o + 0x100).round() as i32).clamp(0, 99);
                if accel == 0 {
                    0
                } else {
                    let vel = m.f32(o + 0xFC);
                    let n = (vel / accel as f32).round() as i32;
                    let mag = accel + 100 * m.i32(o + 0x104).clamp(0, 99) + 10_000 * n.saturating_abs().min(99);
                    if n < 0 { -mag } else { mag }
                }
            }
            // Mr. I's turn so far in one direction (oMrIUnkFC, 0xFC, mr_i.inc.c mr_i_act_2): at
            // 0x10000 he dies. Reset to 0 whenever his yaw pauses or reverses.
            ValueRule::MrI => m.i32(o + 0xFC),
            // DDD's sliding poles (ddd_pole.inc.c): the sign is oDDDPoleVel's (0xF4, 10 or -10), the
            // magnitude oTimer + 1 capped at 31 (it moves only once oTimer > 20).
            ValueRule::DddPole => {
                let sign = if m.f32(o + 0xF4) < 0.0 { -1 } else { 1 };
                sign * (m.i32(o + OBJ_oTimer).clamp(0, 30) + 1)
            }
            // Boo action timer (`oTimer`, boo.inc.c): in `oAction == 3` (`boo_update_during_death`)
            // the Boo flies off until `oTimer > 30 || (oMoveFlags & OBJ_MOVE_HIT_WALL)` before
            // entering `oAction == 4` (`DIALOG_107` / `DIALOG_108`), so `oTimer` lets
            // `BooDialogMerge` and `Tech::BooOverlap` align same-frame dialog merges.
            ValueRule::Timer => m.i32(o + OBJ_oTimer),
            // Koopa the Quick's previous waypoint flags (`oPathedPrevWaypointFlags`, 0x104,
            // koopa.inc.c) for the `KoopaRace` lens alongside `oFaceAngleYaw` (`o.yaw`).
            ValueRule::Koopa => m.i32(o + 0x104),
            // Water ring sequence index (`oWaterRingIndex`, 0x110, water_ring.inc.c).
            ValueRule::WaterRing => m.i32(o + 0x110),
            // Last collected ring index (`oWaterRingMgrLastRingCollected`, 0xF8, water_ring.inc.c).
            // Note: `oWaterRingSpawnerRingsCollected` (0x1AC) is already read in `raw_1ac`.
            ValueRule::RingManager => m.i32(o + 0xF8),
            ValueRule::Pyramid | ValueRule::Default => m.i32(o + OBJ_oDamageOrCoinValue),
        };
        let pyramid = value_rule == ValueRule::Pyramid;
        out.push(Obj {
            forward_vel: m.f32(o + OBJ_oForwardVel),
            pyramid_normal: if pyramid { m.vec3(o + 0xF4) } else { [0., 1., 0.] },
            pyramid_mario_on_platform: if pyramid { m.i32(o + 0x10C) } else { 0 },
            id: crate::ObjId { bhv, home: id_home },
            slot: i as u16,
            bhv,
            pos: m.vec3(o + OBJ_oPosX),
            home,
            interact_type: m.u32(o + OBJ_oInteractType),
            interact_status: m.u32(o + OBJ_oInteractStatus),
            action: m.i32(o + OBJ_oAction),
            health: m.i32(o + OBJ_oHealth),
            value,
            loot_coins: m.i32(o + OBJ_oNumLootCoins),
            beh_params: m.u32(o + OBJ_oBehParams),
            held_state: m.u32(o + OBJ_oHeldState),
            intangible_timer: m.i32(o + OBJ_oIntangibleTimer),
            timer: m.i32(o + OBJ_oTimer),
            yaw: m.i32(o + OBJ_oFaceAngleYaw),
            pitch_roll: [m.i32(o + OBJ_oFaceAngleYaw - 4), m.i32(o + OBJ_oFaceAngleRoll)],
            raw_1ac: [0, 2, 4, 6].map(|k| m.i16(o + 0x1AC + k)),
        });
    }
    out
}

#[cfg(test)]
mod read_objects_tests {
    use super::*;

    // Reference implementation from a684ccc.
    fn read_objects_reference(m: &Mem) -> Vec<Obj> {
        let (mario, pool) = (m.1.gMarioStates as usize, m.1.gObjectPool as usize);
        let mario_obj = m.u32(mario + MARIO_marioObj) as usize;
        (0..OBJECT_POOL_CAPACITY as usize)
            .filter_map(|i| {
                let o = pool + i * OBJECT_SIZE;
                let active = m.i16(o + OBJ_activeFlags) as u16 as u32;
                if active & ACTIVE_FLAG_ACTIVE == 0 || o == mario_obj {
                    return None;
                }
                let bhv = m.u32(o + OBJ_behavior);
                // Use this memory image's version even in cross-ROM diagnostics.
                let scripts = m.1.behaviours;
                let name = scripts.binary_search_by_key(&bhv, |&(addr, _)| addr).ok().map(|i| scripts[i].1);
                let home = m.vec3(o + OBJ_oHomeX);
                // oHome is only set by SET_HOME in a behaviour script; objects
                // without it have home 0,0,0, and every one of a behaviour would
                // share an id. Those are told apart by pool slot (stable while the
                // level stays loaded; objects spawn in the same order).
                let rounded = home.map(|v| v.round() as i32);
                // OBRRT_STATIC_ID=1: the ones that never move (stars, coins
                // placed by the level, secrets, warps) are told apart by position
                // instead. The slot differs by the way an area was entered (SSL's
                // pyramid in campaign t1 step 153: the star inside was
                // `bhvStar@-2147483648,<slot>,0` under 11 slots, 11 goals for one
                // star, each with its own cells, wear and checkpoints).
                // A spawned star (Toad's, MIPS's, a box's) takes its home from where
                // Mario stands as it appears (sparkle_spawn_star.inc.c): its id was
                // a new one for every such place. The castle tree zt-totwc-1 of
                // 2026-11-10 had all twelve of its goals on Toad's one star
                // (`bhvSpawnedStarNoLevelExit@1740,-1131,-1918`, `...-2026`, ...),
                // 332 collections, 38.5% of its frames, and the goal it was sent
                // for (`Zone::Go`, a lower weight) off the list. By its star number.
                let id_home = if static_id() && matches!(name, Some("bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit")) {
                    [i32::MIN, -1 - (m.u32(o + OBJ_oBehParams) >> 24) as i32, 0]
                } else if rounded != [0, 0, 0] {
                    rounded
                } else if static_id() && STATIC_BHV.contains(&name.unwrap_or("")) {
                    m.vec3(o + OBJ_oPosX).map(|v| v.round() as i32)
                } else {
                    [i32::MIN, i as i32, 0]
                };
                let pyramid = name == Some("bhvBitfsTiltingInvertedPyramid");
                Some(Obj {
                    // JP and US object_fields.h: f32 words 0x1B..0x1D and s32 word 0x21.
                    forward_vel: m.f32(o + OBJ_oForwardVel),
                    pyramid_normal: if pyramid { m.vec3(o + 0xF4) } else { [0., 1., 0.] },
                    pyramid_mario_on_platform: if pyramid { m.i32(o + 0x10C) } else { 0 },
                    id: crate::ObjId { bhv, home: id_home },
                    slot: i as u16,
                    bhv,
                    pos: m.vec3(o + OBJ_oPosX),
                    home,
                    interact_type: m.u32(o + OBJ_oInteractType),
                    interact_status: m.u32(o + OBJ_oInteractStatus),
                    action: m.i32(o + OBJ_oAction),
                    health: m.i32(o + OBJ_oHealth),
                    // A coin formation (bhvCoinFormation) has no coin value: its `value` is the
                    // coins it would still spawn, from its collected-coin bits (oCoinUnkF4 at 0xF4,
                    // coin.inc.c): 5 for a line (types 0, 1), 8 for a ring or an arrow. They are
                    // unspawned until Mario is within 2000 units, and the 100-coin macro counts
                    // them (twostar.rs `coin_sources`).
                    value: if name == Some("bhvCoinFormation") {
                        let n = if (m.u32(o + OBJ_oBehParams) >> 16) & 7 < 2 { 5 } else { 8 };
                        let got = m.u32(o + 0xF4) & 0xFF;
                        (0..n).filter(|b| got & (1 << b) == 0).count() as i32
                    } else if name == Some("bhvKoopaRaceEndpoint") {
                        // The race's outcome (koopa.inc.c bhv_koopa_race_endpoint_update): 10 once the race has
                        // ended (oKoopaRaceEndpointRaceEnded, 0x104) plus oKoopaRaceEndpointRaceStatus (0xFC: 1 Mario
                        // won, -1 he was shot from a cannon, back to 0 when the star spawns). 11: won, star to come.
                        if m.i32(o + 0x104) != 0 { 10 + m.i32(o + 0xFC) } else { m.i32(o + 0xFC) }
                    } else if name == Some("bhvSnowmansBottom") {
                        // The heading it rolls on (oSnowmansBottomUnkF8, 0xF8, snowman.inc.c): the path's target yaw in
                        // action 1; in action 2 the yaw fixed at the path's end (towards Mario if he passed the
                        // checkpoint and stood within 0x2000 of the roll's heading, else straight on).
                        m.i32(o + 0xF8)
                    } else if name == Some("bhvSwingPlatform") {
                        // The pendulum's roll (oFaceAngleRoll, 0xD8; swing_platform.inc.c): +-0x2000 over a
                        // 256-frame period, so the objective can time the crossing.
                        m.i32(o + OBJ_oFaceAngleRoll)
                    } else if name == Some("bhvTTCPendulum") {
                        // The TTC pendulum's swing accel (`oTTCPendulumAngleAccel`, f32 at 0x100,
                        // ttc_pendulum.inc.c), rounded: 13 (slow draw) / 42 (fast draw) / 0 (stopped).
                        // The 2026 TTC ILs dive onto a pendulum that drew 42.0 (`TTCPendulumAccel` lens).
                        let accel = (m.f32(o + 0x100).round() as i32).clamp(0, 99);
                        if accel == 0 {
                            0
                        } else {
                            let vel = m.f32(o + 0xFC);
                            let n = (vel / accel as f32).round() as i32;
                            let mag = accel + 100 * m.i32(o + 0x104).clamp(0, 99) + 10_000 * n.saturating_abs().min(99);
                            if n < 0 { -mag } else { mag }
                        }
                    } else if name == Some("bhvClockMinuteHand") {
                        // The TTC clock painting's minute hand roll (`oFaceAngleRoll`, 0xD8; clock_arm.inc.c):
                        // determines `gTTCSpeedSetting` when Mario enters TTC.
                        m.i32(o + OBJ_oFaceAngleRoll)
                    } else if name == Some("bhvMrI") {
                        // Mr. I's turn so far in one direction (oMrIUnkFC, 0xFC, mr_i.inc.c mr_i_act_2): at
                        // 0x10000 he dies. Reset to 0 whenever his yaw pauses or reverses.
                        m.i32(o + 0xFC)
                    } else if name == Some("bhvDDDPole") {
                        // DDD's sliding poles (ddd_pole.inc.c): the sign is oDDDPoleVel's (0xF4, 10 or -10), the
                        // magnitude oTimer + 1 capped at 31 (it moves only once oTimer > 20).
                        let sign = if m.f32(o + 0xF4) < 0.0 { -1 } else { 1 };
                        sign * (m.i32(o + OBJ_oTimer).clamp(0, 30) + 1)
                    } else if matches!(name, Some("bhvGhostHuntBoo" | "bhvMerryGoRoundBoo")) {
                        // Boo action timer (`oTimer`, boo.inc.c): in `oAction == 3` (`boo_update_during_death`)
                        // the Boo flies off until `oTimer > 30 || (oMoveFlags & OBJ_MOVE_HIT_WALL)` before
                        // entering `oAction == 4` (`DIALOG_107` / `DIALOG_108`), so `oTimer` lets
                        // `BooDialogMerge` and `Tech::BooOverlap` align same-frame dialog merges.
                        m.i32(o + OBJ_oTimer)
                    } else if name == Some("bhvKoopa") {
                        // Koopa the Quick's previous waypoint flags (`oPathedPrevWaypointFlags`, 0x104,
                        // koopa.inc.c) for the `KoopaRace` lens alongside `oFaceAngleYaw` (`o.yaw`).
                        m.i32(o + 0x104)
                    } else if matches!(name, Some("bhvJetStreamWaterRing" | "bhvMantaRayWaterRing")) {
                        // Water ring sequence index (`oWaterRingIndex`, 0x110, water_ring.inc.c).
                        m.i32(o + 0x110)
                    } else if matches!(name, Some("bhvJetStreamRingSpawner" | "bhvMantaRayRingManager")) {
                        // Last collected ring index (`oWaterRingMgrLastRingCollected`, 0xF8, water_ring.inc.c).
                        // Note: `oWaterRingSpawnerRingsCollected` (0x1AC) is already read in `raw_1ac`.
                        m.i32(o + 0xF8)
                    } else {
                        m.i32(o + OBJ_oDamageOrCoinValue)
                    },
                    loot_coins: m.i32(o + OBJ_oNumLootCoins),
                    beh_params: m.u32(o + OBJ_oBehParams),
                    held_state: m.u32(o + OBJ_oHeldState),
                    intangible_timer: m.i32(o + OBJ_oIntangibleTimer), timer: m.i32(o + OBJ_oTimer),
                    yaw: m.i32(o + OBJ_oFaceAngleYaw),
                    pitch_roll: [m.i32(o + OBJ_oFaceAngleYaw - 4), m.i32(o + OBJ_oFaceAngleRoll)],
                    raw_1ac: [0, 2, 4, 6].map(|k| m.i16(o + 0x1AC + k)),
                })
            })
            .collect()
    }

    /// A deterministic pseudo-random byte stream (xorshift), for filling object slots.
    fn fill(buf: &mut [u8], mut x: u64) {
        for b in buf {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            *b = x as u8;
        }
    }

    #[test]
    fn rule_table_reader_matches_master() {
        for v in crate::Version::ALL {
            compare_readers(crate::layout::of(v));
        }
    }

    fn compare_readers(a: &'static Addrs) {
        let pool = a.gObjectPool as usize;
        let mario = a.gMarioStates as usize;
        let cap = OBJECT_POOL_CAPACITY as usize;
        let len = pool.max(mario) + cap * OBJECT_SIZE + 4096;
        let mut mem = vec![0u8; len];
        // Every behaviour of the table plus unknown addresses, a pool-full at a time; slots
        // alternate between a zero home (slot / position ids) and a random one, some inactive.
        let mut bhvs: Vec<u32> = a.behaviours.iter().map(|&(addr, _)| addr).collect();
        bhvs.extend([0, 1, 0xDEAD_BEEF, a.behaviours[0].0 + 1]);
        let mut objects = 0;
        // Reserve one active slot for Mario and one inactive slot so every
        // script in each chunk is actually included in the comparison.
        for (round, chunk) in bhvs.chunks(cap - 2).enumerate() {
            for i in 0..cap {
                let o = pool + i * OBJECT_SIZE;
                fill(&mut mem[o..o + OBJECT_SIZE], 0x9E37_79B9_7F4A_7C15 ^ ((round * cap + i) as u64 + 1));
                let active: i16 = if i < chunk.len() || i == cap - 1 { ACTIVE_FLAG_ACTIVE as i16 } else { 0 };
                mem[o + OBJ_activeFlags..o + OBJ_activeFlags + 2].copy_from_slice(&active.to_le_bytes());
                let bhv = chunk.get(i).copied().unwrap_or(0);
                mem[o + OBJ_behavior..o + OBJ_behavior + 4].copy_from_slice(&bhv.to_le_bytes());
                if i % 2 == 0 {
                    mem[o + OBJ_oHomeX..o + OBJ_oHomeX + 12].fill(0);
                }
            }
            // Mario's own object (last slot) is never listed.
            let mario_obj = (pool + (cap - 1) * OBJECT_SIZE) as u32;
            mem[mario + MARIO_marioObj..mario + MARIO_marioObj + 4].copy_from_slice(&mario_obj.to_le_bytes());
            let m = Mem(&mem, a);
            let (new, old) = (read_objects(&m), read_objects_reference(&m));
            assert_eq!(new.len(), old.len(), "round {round}");
            assert!(new.iter().all(|o| o.slot as usize != cap - 1));
            assert_eq!(new.capacity(), new.len(), "exact allocation");
            for (n, o) in new.iter().zip(&old) {
                assert_eq!(format!("{n:?}"), format!("{o:?}"), "round {round} slot {} ({})", o.slot, o.bhv_name());
            }
            objects += new.len();
        }
        assert_eq!(objects, bhvs.len());
    }

    #[test]
    #[ignore = "release microbenchmark"]
    fn bench_object_reader() {
        use std::{hint::black_box, time::Instant};
        for version in crate::Version::ALL {
            let a = crate::layout::of(version);
            let pool = a.gObjectPool as usize;
            let mut ram = vec![0; pool.max(a.gMarioStates as usize) + OBJECT_POOL_CAPACITY as usize * OBJECT_SIZE + 4096];
            for i in 0..100 {
                let o = pool + i * OBJECT_SIZE;
                ram[o + OBJ_activeFlags] = ACTIVE_FLAG_ACTIVE as u8;
                let bhv = a.behaviours[i * a.behaviours.len() / 100].0;
                ram[o + OBJ_behavior..o + OBJ_behavior + 4].copy_from_slice(&bhv.to_le_bytes());
            }
            let m = Mem(&ram, a);
            for (label, reader) in [("a684ccc", read_objects_reference as fn(&Mem) -> Vec<Obj>), ("rules", read_objects)] {
                assert_eq!(reader(&m).len(), 100);
                let mut samples = [0; 7];
                for ns in &mut samples {
                    let start = Instant::now();
                    for _ in 0..20_000 {
                        black_box(reader(black_box(&m)));
                    }
                    *ns = start.elapsed().as_nanos() / 20_000;
                }
                samples.sort_unstable();
                println!("{version:?} {label} median {} ns/pool", samples[3]);
            }
        }
    }

    #[test]
    fn every_special_cased_behaviour_name_exists_in_both_versions() {
        // A typo in `classify` would silently fall back to the default rule.
        let names = [
            "bhvSpawnedStar",
            "bhvSpawnedStarNoLevelExit",
            "bhvCoinFormation",
            "bhvKoopaRaceEndpoint",
            "bhvSnowmansBottom",
            "bhvSwingPlatform",
            "bhvClockMinuteHand",
            "bhvTTCPendulum",
            "bhvMrI",
            "bhvDDDPole",
            "bhvGhostHuntBoo",
            "bhvMerryGoRoundBoo",
            "bhvKoopa",
            "bhvJetStreamWaterRing",
            "bhvMantaRayWaterRing",
            "bhvJetStreamRingSpawner",
            "bhvMantaRayRingManager",
        ];
        for v in [crate::Version::Us, crate::Version::Jp] {
            let table = crate::layout::of(v).behaviours;
            for n in names.iter().chain(STATIC_BHV.iter()) {
                assert!(table.iter().any(|&(_, name)| name == *n), "{n} missing from {v:?}");
                assert_ne!(classify(n), (IdRule::Plain, ValueRule::Default), "{n}");
            }
            assert!(table.windows(2).all(|w| w[0].0 < w[1].0), "{v:?} behaviours sorted by address");
        }
        assert_eq!(classify("bhvGoomba"), (IdRule::Plain, ValueRule::Default));
    }
}

/// Offset of `ObjectNode::next` (`struct Object.header.next`) inside `struct Object`.
/// Verified bit-exact on live US & JP SM64 WASM (`239/240` inactive slots form the exact
/// `gFreeObjectList` LIFO stack).
pub const OBJ_HEADER_NEXT: usize = 0x60;

/// Exact `gFreeObjectList` vacant-slot (`VS#`) LIFO stack (Claim #10 — *The Science of Cloning*).
/// `vs[0]` is `VS1` (the exact next `gObjectPool` index `try_allocate_object()` will allocate).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FreeSlotStack {
    /// Vacant slot indices in exact LIFO allocation order (`VS1`, `VS2`, ...).
    pub vs: Vec<u16>,
    /// Number of currently active slots (`activeFlags != 0`) out of 240.
    pub active_count: usize,
}

impl FreeSlotStack {
    /// Returns `VS1` (the exact next slot that will be allocated), if any slot is free.
    pub fn vs1(&self) -> Option<u16> {
        self.vs.first().copied()
    }

    /// Returns 1-based `VS#` depth of `slot` on `gFreeObjectList` (`1` = `VS1`), or `None` if active.
    pub fn depth_of(&self, slot: u16) -> Option<usize> {
        self.vs.iter().position(|&s| s == slot).map(|idx| idx + 1)
    }
}

/// Reconstructs SM64's exact `gFreeObjectList` LIFO stack (`VS1..VSk`) directly from
/// `gObjectPool[0..240]`'s `header.next` (`+0x60`) pointers — ROM-version independent (US, JP, ROM hacks).
pub fn read_free_object_stack(m: &[u8], version: crate::Version) -> FreeSlotStack {
    let layout = crate::layout::of(version);
    let pool = layout.gObjectPool as usize;
    let cap = OBJECT_POOL_CAPACITY as usize;
    let pool_end = pool + cap * OBJECT_SIZE;
    if m.len() < pool_end {
        return FreeSlotStack { vs: Vec::new(), active_count: 0 };
    }
    let mut inactive = [false; 240];
    let mut next_slot: [Option<u16>; 240] = [None; 240];
    let mut pointed = [false; 240];
    let mut active_count = 0usize;

    for i in 0..cap.min(240) {
        let base = pool + i * OBJECT_SIZE;
        let af = i16::from_le_bytes([m[base + OBJ_activeFlags], m[base + OBJ_activeFlags + 1]]);
        if af != 0 {
            active_count += 1;
            continue;
        }
        inactive[i] = true;
        let ptr = u32::from_le_bytes([
            m[base + OBJ_HEADER_NEXT],
            m[base + OBJ_HEADER_NEXT + 1],
            m[base + OBJ_HEADER_NEXT + 2],
            m[base + OBJ_HEADER_NEXT + 3],
        ]) as usize;
        if ptr >= pool && ptr < pool_end && (ptr - pool) % OBJECT_SIZE == 0 {
            let j = (ptr - pool) / OBJECT_SIZE;
            if j < 240 {
                next_slot[i] = Some(j as u16);
                pointed[j] = true;
            }
        }
    }

    let head = (0..cap.min(240)).find(|&i| inactive[i] && !pointed[i]);
    let mut vs = Vec::with_capacity(240 - active_count);
    let mut visited = [false; 240];
    let mut cur = head;
    while let Some(idx) = cur {
        if visited[idx] || !inactive[idx] {
            break;
        }
        visited[idx] = true;
        vs.push(idx as u16);
        cur = next_slot[idx].map(|s| s as usize);
    }
    FreeSlotStack { vs, active_count }
}

#[test]
fn free_object_stack_recovers_exact_lifo_vs_order() {
    for version in crate::Version::ALL {
        let layout = crate::layout::of(version);
        let pool = layout.gObjectPool as usize;
        let mut ram = vec![0u8; pool + OBJECT_POOL_CAPACITY as usize * OBJECT_SIZE];
        // Mark all slots active except a 4-slot LIFO chain: VS1=125 -> VS2=105 -> VS3=104 -> VS4=103 -> NULL
        for i in 0..OBJECT_POOL_CAPACITY as usize {
            ram[pool + i * OBJECT_SIZE + OBJ_activeFlags] = ACTIVE_FLAG_ACTIVE as u8;
        }
        let chain = [125usize, 105, 104, 103];
        for (idx, &slot) in chain.iter().enumerate() {
            let base = pool + slot * OBJECT_SIZE;
            ram[base + OBJ_activeFlags] = 0;
            ram[base + OBJ_activeFlags + 1] = 0;
            let nxt_ptr = chain
                .get(idx + 1)
                .map(|&ns| (pool + ns * OBJECT_SIZE) as u32)
                .unwrap_or(0);
            ram[base + OBJ_HEADER_NEXT..base + OBJ_HEADER_NEXT + 4]
                .copy_from_slice(&nxt_ptr.to_le_bytes());
        }
        let stack = read_free_object_stack(&ram, version);
        assert_eq!(stack.vs, vec![125, 105, 104, 103]);
        assert_eq!(stack.vs1(), Some(125));
        assert_eq!(stack.depth_of(104), Some(3));
        assert_eq!(stack.active_count, 236);
    }
}

#[test]
fn bitfs_pyramid_offsets_both_layouts() {
    for version in crate::Version::ALL {
        let layout = crate::layout::of(version);
        let pool = layout.gObjectPool as usize;
        let o = pool + 84 * OBJECT_SIZE;
        let bhv = layout.behaviours.iter().find(|(_, n)| *n == "bhvBitfsTiltingInvertedPyramid").unwrap().0;
        let mut ram = vec![0; (pool + OBJECT_POOL_CAPACITY as usize * OBJECT_SIZE)
            .max(layout.gMarioStates as usize + MARIO_marioObj + 4)];
        ram[o + OBJ_activeFlags] = ACTIVE_FLAG_ACTIVE as u8;
        ram[o + OBJ_behavior..o + OBJ_behavior + 4].copy_from_slice(&bhv.to_le_bytes());
        let normal = [0.53f32, 0.8, -0.26];
        for (i, v) in normal.iter().enumerate() {
            let at = o + 0xf4 + i * 4;
            ram[at..at + 4].copy_from_slice(&v.to_le_bytes());
        }
        ram[o + OBJ_oForwardVel..o + OBJ_oForwardVel + 4].copy_from_slice(&176.676_f32.to_le_bytes());
        ram[o + 0x100] = 42;
        ram[o + 0x10c] = 1;
        let objects = read_objects(&Mem(&ram, layout));
        assert_eq!(objects.len(), 1);
        assert_eq!(objects[0].forward_vel, 176.676);
        assert_eq!(objects[0].pyramid_normal, normal);
        assert_eq!(objects[0].pyramid_mario_on_platform, 1);
    }
}
