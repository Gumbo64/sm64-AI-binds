//! The contract between the search (`obrrt-search`) and the domain knowledge
//! (`obrrt-objectives`): what a game state looks like to an objective
//! ([`St`], [`Obj`]) and what an objective is ([`Objective`]).
//!
//! Neither side depends on the other; both depend on this crate only.

pub mod dyngeo;
pub mod features;
pub mod flags;
pub mod geo;
pub mod rng;
pub mod target;
pub mod king;
pub mod layout;
pub mod mover;
pub mod noise;
pub mod ram_equiv;
mod read;
pub mod records;
pub mod state_hash;
pub mod util;
pub mod version;

use std::sync::Arc;

pub use ram_equiv::{
    CANON_RAM_LEN, CalibrationReport, RamEquivCalibrator, RamEquivMask, RamFingerprint,
    RamSnapshot, SpliceLevel,
};
pub use read::{FreeSlotStack, bhv_addr, bhv_name, check_layout, read_free_object_stack, read_state, read_state_for_version};
pub use state_hash::{CourseProfile, StateHashInfo, read_state_hash, state_hash_u64};
/// "Earliest arrival near a point": the records hook ([`records`]).
pub use records::earliest_near;
pub use version::Version;
pub use sm64_binds::{GamePad, buttons};

/// Whether `level` is part of the castle hub: inside (6), the grounds (16) or the
/// courtyard (26), which lead to the courses.
pub fn is_hub_level(level: impl TryInto<i32>) -> bool {
    matches!(level.try_into(), Ok(6 | 16 | 26))
}

/// Mario has grabbed the Grand Star (`ACT_JUMBO_STAR_CUTSCENE`).
pub const ACT_JUMBO_STAR_CUTSCENE: u32 = 0x1909;
/// Forced landing after a death exit, despite being in the moving action group.
pub const ACT_DEATH_EXIT_LAND: u32 = 0x0002_0467;
pub const WARP_OP_DEATH: i16 = 18;
pub const WARP_OP_DEATH_FALL: i16 = 19;
/// Mario is squished under a dynamic ceiling/crusher (`ACT_SQUISHED`, `sm64.h`).
pub const ACT_SQUISHED: u32 = 0x0002_0339;

static EARLY_DIALOG_END: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(true);

/// Extra work under way that [`St::wip`] adds, set by the objectives crate
/// (domain knowledge stays there; e.g. `OBRRT_TWOSTAR`'s coin count toward
/// a 100-coin star). Unset: nothing added.
static WIP_EXTRA: std::sync::OnceLock<fn(&St) -> i64> = std::sync::OnceLock::new();

/// Installs the [`St::wip`] extra (first call wins).
pub fn set_wip_extra(f: fn(&St) -> i64) {
    let _ = WIP_EXTRA.set(f);
}

/// Whether a closing dialog stops counting as a dialog once Mario plays
/// again ([`St::dialog_released`]); on by default, off for the old
/// behaviour (`OBRRT_FAST_MODAL=0`).
pub fn set_early_dialog_end(on: bool) {
    EARLY_DIALOG_END.store(on, std::sync::atomic::Ordering::Relaxed);
}

/// An object's identity across states and replays: its behaviour and its
/// home (spawn) position, rounded; for objects without a home (0,0,0),
/// `[i32::MIN, pool slot, 0]`. Cheap to compare.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct ObjId {
    pub bhv: u32,
    pub home: [i32; 3],
}

impl std::fmt::Display for ObjId {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}@{},{},{}", bhv_name(self.bhv).unwrap_or("?"), self.home[0], self.home[1], self.home[2])
    }
}

/// Race endpoint `Obj::value` after Mario wins, before Koopa spawns his star.
pub const KOOPA_RACE_WON: i32 = 11;

/// One object in the game's object pool, as an objective sees it.
#[derive(Debug, Clone)]
pub struct Obj {
    pub id: ObjId,
    /// Index in `gObjectPool`; stable while the object is loaded.
    pub slot: u16,
    /// Address of its behaviour script; name it with [`bhv_name`].
    pub bhv: u32,
    pub pos: [f32; 3],
    /// Where it spawned (`oHome`): with `bhv`, the most stable identity an
    /// object has across states.
    pub home: [f32; 3],
    pub interact_type: u32,
    pub interact_status: u32,
    pub action: i32,
    pub health: i32,
    pub value: i32,
    /// Coins it drops when defeated (`oNumLootCoins`).
    pub loot_coins: i32,
    pub beh_params: u32,
    pub held_state: u32,
    pub intangible_timer: i32,
    /// Frames since its current action began (`oTimer`, 0x154); for objects
    /// that never leave `oAction == 0` (e.g. `bhvYellowCoin` loot) this is its age.
    pub timer: i32,
    /// Facing yaw (`oFaceAngleYaw`), 0..65536 with 0 facing +z.
    pub yaw: i32,
    /// Unclamped object face pitch and roll (collision rotation uses their low 16 bits).
    pub pitch_roll: [i32; 2],
    /// Object horizontal speed along its movement direction (oForwardVel).
    pub forward_vel: f32,
    /// BitFS tilting pyramid normal, upright for unrelated objects.
    pub pyramid_normal: [f32; 3],
    /// oTiltingPyramidMarioOnPlatform (s32), zero for unrelated objects.
    pub pyramid_mario_on_platform: i32,
    /// The four s16 fields at 0x1AC..0x1B4 (rawData words 0x49-0x4A),
    /// behaviour-specific. The racing penguin's: oRacingPenguinFinalTextbox,
    /// oRacingPenguinMarioWon, oRacingPenguinReachedBottom,
    /// oRacingPenguinMarioCheated (include/object_fields.h).
    pub raw_1ac: [i16; 4],
}

impl Obj {
    /// A point `d` units behind the object (opposite its facing).
    pub fn behind(&self, d: f32) -> [f32; 3] {
        let a = self.yaw as f32 * std::f32::consts::TAU / 65536.0;
        [self.pos[0] - d * a.sin(), self.pos[1], self.pos[2] - d * a.cos()]
    }
}

impl Obj {
    pub fn bhv_name(&self) -> &'static str {
        bhv_name(self.bhv).unwrap_or("?")
    }

    /// [`ObjId`] as text, for pool keys.
    pub fn key(&self) -> String {
        self.id.to_string()
    }
}

/// A snapshot of the game after a frame: Mario, progress, and (when asked
/// for) the loaded objects.
#[derive(Debug, Clone, Default)]
pub struct St {
    /// Frames since power-on.
    pub frame: u32,
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub forward_vel: f32,
    /// `slideVelX`, `slideVelZ` (`gMarioStates + 0x58/0x5c`): conserved across water
    /// plunges and level warps (e.g. VCutM SBLJ -> Castle Grounds moat bank Z-exit).
    pub slide_vel: [f32; 2],
    pub yaw: i16,
    /// Mario's pitch (`faceAngle[0]`): positive is nose up. Swimming, flying
    /// and the cannon steer it; on the ground it stays 0.
    pub pitch: i16,
    /// `angleVel` (pitch, yaw, roll per frame): the turn rate swimming and
    /// flying ramp towards the stick's, and the spin when swinging Bowser.
    pub angle_vel: [i16; 3],
    /// Height of the water surface at Mario (`waterLevel`); -11000 where
    /// there is none (find_water_level, surface_collision.c).
    pub water_level: i16,
    /// The camera's yaw: the stick is relative to it.
    pub cam_yaw: i16,
    /// Camera selection flags (`sSelectionFlags`): bit 0 toggles Lakitu (`0x0005`) vs Mario (`0x0004`) camera via `R_TRIG`.
    pub cam_selection: u16,
    /// Camera movement flags (`gCameraMovementFlags`): bit 1 (`0x0002`, `CAM_MOVE_ZOOMED_OUT`)
    /// absorbs the first `U_CBUTTONS` (`C-UP`) press under Lakitu Cam (`cf=0x0`) before entering C-Up mode.
    pub cam_movement_flags: u16,
    pub action: u32,
    pub mario_flags: u32,
    pub holding: bool,
    /// Signed MarioState timer (+0x26 on US and JP).
    pub invinc_timer: i16,
    /// Last rendered held-object position, which can persist through a zone change.
    pub holp: [f32; 3],
    /// Pool slot of the held object.
    pub held_slot: Option<u16>,
    /// Live hitbox radius of the held object, zero without a valid pool slot.
    pub held_radius: f32,
    /// Red coins collected in this course.
    pub red_coins: i16,
    pub level: u16,
    pub area: u8,
    pub act: u8,
    pub course: i16,
    pub stars: i16,
    /// Bowser keys held or already used on their door (0 to 2).
    pub keys: u8,
    pub coins: i16,
    pub lives: i8,
    /// Mario's health, 0x000 to 0x880; `>> 8` is the number of wedges.
    pub health: i16,
    pub play_mode: i16,
    /// `sDelayedWarpOp` (`WARP_OP_NONE = 0`; non-zero when a delayed/death warp is armed).
    pub delayed_warp_op: i16,
    /// Frames remaining on the pending warp, zero when no warp is queued.
    pub delayed_warp_timer: i16,
    pub transition: i16,
    /// Open dialog (`gDialogID`), -1 if none; whether it ends in a yes/no
    /// choice (`gLastDialogResponse`).
    pub dialog: i16,
    pub dialog_choice: bool,
    /// Cursor of the open dialog's choice or of a menu (`gDialogLineNum`):
    /// 1 = yes / save and continue, 2 = no / save and quit, 3 = continue
    /// without saving.
    pub menu_line: i8,
    /// `gMenuMode`: -1 none, 1 pause, 2 course complete (save menu).
    pub menu_mode: i16,
    /// On the act select screen; the first act whose star is missing (the
    /// highest act it lets you load), and its cursor.
    pub act_select: bool,
    pub act_init: u8,
    pub act_cursor: i8,
    /// `gDialogBoxState` (ingame_menu.c): for a dialog 0 opening, 1 showing
    /// a page (the only state that takes a press), 2 scrolling to the next
    /// page, 3 closing; the pause and save menus reuse it (0 before the
    /// options show, 1 once they do).
    pub dialog_state: i8,
    /// The open dialog shows its last page (`gLastDialogPageStrPos == -1`):
    /// a press closes it, and a yes/no choice's cursor moves.
    pub dialog_last_page: bool,
    /// Frames the open menu has been up: `gCourseDoneMenuTimer` on the save
    /// menu, `sActSelectorMenuTimer` on the act select screen, else 0.
    pub menu_timer: i32,
    /// Read-only collision context, as the game left it after the frame
    /// (MarioState: floorHeight, ceilHeight, *floor, *wall, actionTimer).
    /// Not in the fingerprint or the dedupe key.
    ///
    /// Height of the floor under Mario (`floorHeight`); -11000 over none.
    pub floor_y: f32,
    /// Height of the ceiling above Mario (`ceilHeight`); 20000 under none.
    pub ceil_y: f32,
    /// Surface type of Mario's floor (`floor->type`, surface_terrains.h);
    /// -1 when there is no floor.
    pub floor_type: i16,
    /// The floor's normal (`floor->normal`); [0, 0, 0] when there is none.
    /// `floor_normal[1]` is the slope's cosine (1 = flat).
    pub floor_normal: [f32; 3],
    /// The ceiling's normal (`ceil->normal`); [0, 0, 0] when there is none.
    /// `ceil_normal[1]` > -0.5 indicates a steep ceiling (`act_squished` slide).
    pub ceil_normal: [f32; 3],
    /// Pool slot of the object the floor belongs to (`floor->object`, a
    /// moving or solid object's collision), `None` for level geometry.
    pub floor_obj: Option<u16>,
    /// Pool slot of the object the ceiling belongs to (`ceil->object`, e.g.
    /// Thwomp/Whomp/Grindel/TTC moving geometry), `None` for level geometry.
    pub ceil_obj: Option<u16>,
    /// That object's `oVelY` and `oPosY`. Platforms that rise by setting
    /// oPosY directly leave oVelY at 0; the rise per frame is then the
    /// difference of `floor_obj_y` (or `floor_y`) between frames.
    pub floor_obj_vy: Option<f32>,
    pub floor_obj_y: Option<f32>,
    /// `squishTimer` (`gMarioStates + 0xB4`): 0 = normal, 0xFF = actively
    /// squished in `ACT_SQUISHED`, 1..=30 = post-squish pancake penalty
    /// (blocks B/Z, disables double jump, quarters stick magnitude).
    pub squish_timer: u8,
    /// `actionTimer`: frames in the current action for actions that count
    /// it (e.g. the long-jump landing's A window).
    pub action_timer: u16,
    pub action_state: u16,
    pub prev_action: u32,
    /// Reference yaw for the cannon's signed ±quarter-turn aiming range.
    pub cannon_base_yaw: Option<i16>,
    /// Frames left on Mario's cap (`MARIO_capTimer`, 0 without a timed cap): the wing/metal/vanish cap's window.
    pub cap_timer: u16,
    /// Normal of the wall Mario last collided with (`m->wall`), if any. The
    /// game sets it in its ground and air steps and doesn't always clear it,
    /// so it can be a frame stale.
    pub wall_normal: Option<[f32; 3]>,
    /// Star flags per course (index course - 1): bits 0-5 the acts' stars,
    /// bit 6 the 100-coin star.
    pub course_stars: [u8; 25],
    /// The save file's flags word (`SaveFile.flags`): caps unlocked, keys,
    /// doors opened, and similar one-way unlocks.
    pub save_flags: u32,
    /// Tick Tock Clock speed setting (`gTTCSpeedSetting`): 0=SLOW, 1=FAST, 2=RANDOM, 3=STOPPED.
    pub ttc_speed: u8,
    /// Current 16-bit PRNG state (`gRandomSeed16`).
    pub rng_seed: u16,
    /// Current global frame counter (`gGlobalTimer`).
    pub global_timer: u32,
    /// Active time-stop bitmask (`gTimeStopState`, e.g. `0x4a` star-spawn freeze, `0x42` dialog).
    pub time_stop: u32,
    /// Controller buttons held on the frame that produced this state (`m->controller->buttonDown`).
    pub prev_button: u16,
    pub objects: Option<Arc<Vec<Obj>>>,
}

impl St {
    pub fn wedges(&self) -> i32 {
        (self.health as i32) >> 8
    }

    pub fn alive(&self) -> bool {
        self.wedges() >= 1
    }

    /// (keys, stars): compared lexicographically, the run's notion of
    /// progress.
    pub fn progress(&self) -> (u8, i16) {
        (self.keys, self.stars)
    }

    /// Which progress, not just how much: a hash of every per-course flag
    /// byte (stars and cannons) and the save file's flags word (keys, caps,
    /// doors). Two states with the same `progress()` count but different
    /// collected sets differ here.
    pub fn progress_set(&self) -> u64 {
        let mut h = std::collections::hash_map::DefaultHasher::new();
        std::hash::Hash::hash(&(self.course_stars, self.save_flags), &mut h);
        std::hash::Hasher::finish(&h)
    }

    /// What has been collected, as a bitset that only ever gains bits: one
    /// byte per course (its star flags, without the cannon bit) and one for
    /// the castle's own stars (flags word bits 24-30). A state whose bitset
    /// is a superset of another's has collected at least everything it has.
    pub fn collected(&self) -> [u8; 26] {
        let mut out = [0u8; 26];
        for (o, c) in out.iter_mut().zip(&self.course_stars) {
            *o = c & 0x7f;
        }
        out[25] = ((self.save_flags >> 24) & 0x7f) as u8;
        out
    }

    pub fn zone(&self) -> (u16, u8) {
        (self.level, self.area)
    }

    /// Conserved slide speed `hypot(slideVelX, slideVelZ)` (survives water plunges and level warps).
    pub fn stored_speed(&self) -> f32 {
        self.slide_vel[0].hypot(self.slide_vel[1])
    }

    /// Whether Mario is outside the Main Universe `[-8192, 8192]^2` (in a Parallel Universe).
    pub fn in_pu(&self) -> bool {
        self.pos[0].abs() > 8192.0 || self.pos[2].abs() > 8192.0
    }

    pub fn action_has(&self, flag: u32) -> bool {
        self.action & flag != 0
    }

    /// Vertical clearance between Mario's ceiling and floor (`ceilHeight - floorHeight`).
    pub fn ceil_gap(&self) -> f32 {
        self.ceil_y - self.floor_y
    }

    /// Whether Mario is currently in `ACT_SQUISHED` (`0x0002_0339`).
    pub fn is_squished(&self) -> bool {
        self.action == ACT_SQUISHED
    }

    /// Whether the player is in control: normal play, not in a cutscene,
    /// dialog, menu or warp. Otherwise inputs mostly just advance text and menus.
    pub fn controllable(&self) -> bool {
        use crate::layout::{ACT_GROUP_CUTSCENE, ACT_GROUP_MASK};
        self.play_mode == 0
            && self.action != 0
            && self.action & ACT_GROUP_MASK != ACT_GROUP_CUTSCENE
            && self.action != ACT_DEATH_EXIT_LAND
            // Falling exits force hard backward knockback through the recovery animation.
            && !(self.action == 0x0002_0460 && self.prev_action == 0x192c)
            && !self.modal()
    }

    pub fn death_warp_armed(&self) -> bool {
        matches!(self.delayed_warp_op, WARP_OP_DEATH | WARP_OP_DEATH_FALL)
    }

    /// A rollout can resume after the pickup, when its initial star count
    /// already includes the star that will pay for this death exit.
    pub fn death_warp_star_grabbed(&self) -> bool {
        use crate::layout::{ACT_FALL_AFTER_STAR_GRAB, ACT_STAR_DANCE_EXIT, ACT_STAR_DANCE_WATER};
        self.death_warp_armed()
            && matches!(self.action, ACT_FALL_AFTER_STAR_GRAB | ACT_STAR_DANCE_EXIT | ACT_STAR_DANCE_WATER)
    }

    /// Changes to the level that stay put and that the counts don't show:
    /// how far wooden posts are pounded in, in 40-unit steps (the Chomp's
    /// post frees him after 3 pounds, and he breaks the gate to BoB's star 6;
    /// bhv_wooden_post_update, chain_chomp.inc.c). Without it every pound
    /// looks like a repeat of the state before it (in the fingerprint), and
    /// the states after a pound share their b cell with every state at the
    /// post (in the engine's frontier index).
    pub fn level_changes(&self) -> i64 {
        self.objects()
            .iter()
            .filter(|o| o.bhv_name() == "bhvWoodenPost")
            .map(|o| ((o.home[1] - o.pos[1]) / 40.0).round().max(0.0) as i64)
            .sum()
    }

    /// Work under way in the level that the collected counts don't show
    /// (for OBRRT_KEEP_WIP): boss damage dealt (each boss in the object list
    /// below its starting health: King Bob-omb, Whomp King, the Big Boos 3;
    /// Wiggler, Eyerok's hands 4; a boss at 0 counts its full health), a
    /// boss's star spawned and not yet collected (3), red coins this visit,
    /// and `level_changes` (posts pounded). Larger is further along; only
    /// compared within a level.
    pub fn wip(&self) -> i64 {
        let mut w = self.red_coins.max(0) as i64 + self.level_changes();
        // Cap switches pressed (save flag bits 1-3): pressing one is work done
        // that neither the star count nor the objects show.
        w += (self.save_flags & 0xE).count_ones() as i64;
        if let Some(f) = WIP_EXTRA.get() {
            w += f(self);
        }
        for o in self.objects() {
            let max = match o.bhv_name() {
                "bhvKingBobomb" | "bhvWhompKingBoss" | "bhvGhostHuntBigBoo" | "bhvBalconyBigBoo" | "bhvMerryGoRoundBigBoo" => 3,
                "bhvWigglerHead" | "bhvEyerokHand" => 4,
                "bhvStarSpawnCoordinates" | "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit" => {
                    w += 3;
                    continue;
                }
                // A treasure chest opened in order (treasure_chest.inc.c: the
                // bottom's action 1; a wrong one resets the set): the JRB ship
                // and cave and DDD's chests, work no count shows (2026-11-09).
                "bhvTreasureChestBottom" => {
                    w += (o.action == 1) as i64;
                    continue;
                }
                _ => continue,
            };
            w += (max - o.health.clamp(0, max)) as i64;
        }
        w
    }

    /// Progress a state's place and counts don't show, for telling states
    /// apart: red coins, holding something, and the interactable objects
    /// loaded (how many, and their total health: an enemy beaten, a coin or
    /// box taken, a boss hit). Two states at the same spot with different
    /// fingerprints are different states.
    pub fn fingerprint(&self) -> u64 {
        let (mut n, mut health) = (0u64, 0i64);
        for o in self.objects() {
            if o.interact_type != 0 {
                n += 1;
                health += o.health.clamp(0, 255) as i64;
            }
        }
        let sunk = self.level_changes();
        let mut h = std::collections::hash_map::DefaultHasher::new();
        std::hash::Hash::hash(&(self.red_coins, self.holding, n, health, self.objects.is_some(), sunk), &mut h);
        std::hash::Hasher::finish(&h)
    }

    /// In a dialog that still holds Mario. With [`set_early_dialog_end`] on
    /// (the default), a dialog that is closing while Mario already plays
    /// ([`St::dialog_released`]) no longer counts.
    pub fn in_dialog(&self) -> bool {
        self.dialog >= 0 && !self.dialog_released()
    }

    /// The open dialog is closing (`gDialogBoxState` 3) and Mario already
    /// plays: normal play mode (the box's first closing frame ends a level's
    /// `level_set_transition(-1)` freeze, ingame_menu.c:1768-1777) and an
    /// action outside the cutscene group (the dialog actions wait for
    /// gDialogID to clear). gDialogID itself stays set for ~8 more frames.
    /// Always false with [`set_early_dialog_end`] off.
    pub fn dialog_released(&self) -> bool {
        use crate::layout::{ACT_GROUP_CUTSCENE, ACT_GROUP_MASK};
        EARLY_DIALOG_END.load(std::sync::atomic::Ordering::Relaxed)
            && self.dialog >= 0
            && self.dialog_state == 3
            && self.play_mode == 0
            && self.action != 0
            && self.action & ACT_GROUP_MASK != ACT_GROUP_CUTSCENE
    }

    pub fn in_save_menu(&self) -> bool {
        self.menu_mode == crate::layout::MENU_MODE_RENDER_COURSE_COMPLETE_SCREEN as i16
    }

    /// In a dialog or menu whose options are objectives of their own (see
    /// [`Objective::modal`]): a dialog, the save menu, the act select screen.
    pub fn modal(&self) -> bool {
        self.in_dialog() || self.in_save_menu() || self.act_select
    }

    /// The ending has begun: the castle grounds (level 16) after the Grand Star's jumbo-star flight, in Peach's
    /// scene or the credits (sm64.h `ACT_END_PEACH_CUTSCENE` 0x1918, `ACT_CREDITS_CUTSCENE` 0x1319,
    /// `ACT_END_WAVING_CUTSCENE` 0x131A). It needs no input and never gives control back (tools/seg120/credits.py),
    /// so a search's press-A-until-in-control tail stops here instead of counting the run as lost.
    pub fn ending(&self) -> bool {
        self.level == 16 && matches!(self.action, 0x1918 | 0x1319 | 0x131A)
    }

    /// Whether Key 1 (Basement key) is held or the Basement key door is already unlocked.
    pub fn has_key_1(&self) -> bool {
        self.save_flags & (layout::SAVE_FLAG_HAVE_KEY_1 | layout::SAVE_FLAG_UNLOCKED_BASEMENT_DOOR) != 0
    }

    /// Whether Key 2 (Upstairs key) is held or the Upstairs key door is already unlocked.
    pub fn has_key_2(&self) -> bool {
        self.save_flags & (layout::SAVE_FLAG_HAVE_KEY_2 | layout::SAVE_FLAG_UNLOCKED_UPSTAIRS_DOOR) != 0
    }

    /// Whether Castle 3F Toad Star #3 (`SAVE_FLAG_COLLECTED_TOAD_STAR_3`, bit 26) is collected.
    pub fn has_toad_star_3(&self) -> bool {
        self.save_flags & layout::SAVE_FLAG_COLLECTED_TOAD_STAR_3 != 0
    }

    /// Whether star `index` (0-5 acts, 6 the 100-coin star) of `course` is
    /// collected.
    pub fn has_star(&self, course: i16, index: u8) -> bool {
        (1..=25).contains(&course) && self.course_stars[course as usize - 1] & (1 << index) != 0
    }

    /// Whether every star of `course` is collected (main courses have 7,
    /// Bowser courses 1, the Princess's Secret Slide 2, other secrets 1),
    /// and, in a cap course (20 metal, 21 wing, 22 vanish), its switch is
    /// pressed (save_file.h SAVE_FLAG_HAVE_METAL_CAP 0x4, _WING_CAP 0x2,
    /// _VANISH_CAP 0x8). Without the switch a cap course counted as done
    /// with its star, and the engine plans nothing from the states of a done
    /// course (goal cells, the new-eligible and early-arrival queues): the
    /// 26-star route of campaign t1 left the wing cap tower with the star
    /// and the switch unpressed (2026-11-10).
    pub fn course_done(&self, course: i16) -> bool {
        let all = match course {
            1..=15 => 0x7F,
            19 => 0x03,
            16..=24 => 0x01,
            _ => return false,
        };
        let cap = match course {
            20 => 0x4,
            21 => 0x2,
            22 => 0x8,
            _ => 0,
        };
        self.save_flags & cap == cap && self.course_stars[course as usize - 1] & all == all
    }

    pub fn objects(&self) -> &[Obj] {
        self.objects.as_deref().map_or(&[], |v| v.as_slice())
    }

    /// The next loaded red on the SL shell return. Look beyond the local
    /// yellow-coin scan so the turn can start on the west side of the meadow.
    pub fn sl_meadow_exit(&self) -> Option<[f32; 3]> {
        if self.zone() != (layout::LEVEL_SL as u16, 1) || !self.action_has(layout::ACT_FLAG_RIDING_SHELL)
            || !(60..=93).contains(&self.coins) || self.red_coins != 5 || self.has_star(10, 6)
        {
            return None;
        }
        let red = bhv_addr("bhvRedCoin")?;
        let distance = |p: &[f32; 3]| (p[0] - self.pos[0]).hypot(p[2] - self.pos[2]);
        self.objects().iter()
            .filter(|o| o.bhv == red && o.interact_status & layout::INT_STATUS_INTERACTED == 0)
            .map(|o| o.pos)
            .filter(|p| (p[1] - self.pos[1]).abs() <= 500.0 && distance(p) <= 3600.0)
            .min_by(|a, b| distance(a).total_cmp(&distance(b)))
    }

    /// Seesaws load collision even in action zero. Require current floor
    /// ownership, proximity and grounded contact instead of an action test.
    pub fn bitfs_seesaw(&self) -> Option<&Obj> {
        let slot = self.floor_obj?;
        if self.zone() != (19, 1) || !self.alive()
            || self.action & (layout::ACT_FLAG_AIR | layout::ACT_FLAG_ON_POLE) != 0
            || (self.pos[1] - self.floor_y).abs() > 1.
        {
            return None;
        }
        self.objects().iter().find(|o| {
            o.slot == slot && o.bhv_name() == "bhvSeesawPlatform" && self.dist(o.pos) <= 630.
        })
    }

    pub fn find(&self, id: ObjId) -> Option<&Obj> {
        self.objects().iter().find(|o| o.id == id)
    }

    /// The object Mario is holding, if any.
    pub fn held(&self) -> Option<&Obj> {
        self.held_slot.and_then(|slot| self.objects().iter().find(|o| o.slot == slot))
    }

    pub fn dist(&self, p: [f32; 3]) -> f32 {
        dist(self.pos, p)
    }

    /// Where the state counts as being for a climb's costs (search/src/road.rs,
    /// `Road::Climb`): its position, or for an airborne state the floor under
    /// it. A wall-kick chain's peak is no height gained unless there is
    /// something to land on: in SSL's pyramid the corner cell 1100 units above
    /// the pole's top made the pole's top the "nearest" state to the star, and
    /// every state further along the way up ranked behind it (camp-sslcp-0001,
    /// 2026-11-10). Flying and cannon shots keep their own height.
    pub fn footing(&self) -> [f32; 3] {
        let air = self.action & 0x1C0 == 0x080 && self.action != layout::ACT_FLYING && self.action != layout::ACT_SHOT_FROM_CANNON;
        if air && self.floor_y > -10000.0 && self.floor_y < self.pos[1] {
            [self.pos[0], self.floor_y, self.pos[2]]
        } else {
            self.pos
        }
    }
    pub fn hdist(&self, p: [f32; 3]) -> f32 {
        ((self.pos[0] - p[0]).powi(2) + (self.pos[2] - p[2]).powi(2)).sqrt()
    }
}

/// The course a level belongs to (gLevelToCourseNumTable), 0 for the castle
/// and anything that isn't a course.
pub fn course_of_level(level: u32) -> i16 {
    use crate::layout::*;
    const COURSES: &[(u32, i16)] = &[
        (LEVEL_BOB, 1), (LEVEL_WF, 2), (LEVEL_JRB, 3), (LEVEL_CCM, 4), (LEVEL_BBH, 5), (LEVEL_HMC, 6),
        (LEVEL_LLL, 7), (LEVEL_SSL, 8), (LEVEL_DDD, 9), (LEVEL_SL, 10), (LEVEL_WDW, 11), (LEVEL_TTM, 12),
        (LEVEL_THI, 13), (LEVEL_TTC, 14), (LEVEL_RR, 15), (LEVEL_BITDW, 16), (LEVEL_BITFS, 17), (LEVEL_BITS, 18),
        (LEVEL_PSS, 19), (LEVEL_COTMC, 20), (LEVEL_TOTWC, 21), (LEVEL_VCUTM, 22), (LEVEL_WMOTR, 23), (LEVEL_SA, 24),
    ];
    COURSES.iter().find(|c| c.0 == level).map_or(0, |c| c.1)
}

pub fn dist(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// How precise an objective's inputs need to be, which sets how much GA it
/// gets: `Precise` runs more controller generations per commit.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Precision {
    /// Exploration: reaching a place or touching something is enough, and a
    /// first success is about as good as a refined one. Gets the base GA
    /// (1x generations, stopping one generation after a full success).
    Explore,
    /// A narrow window (hitting a boss, grabbing, a star, a race, a cannon
    /// shot): evolution past the first success pays. Gets the full GA
    /// (scaled generations, no early stop).
    Precise,
}

/// Which states along an attempt's winning rollout become dense nodes
/// (`OBRRT_ADD=winner_all|all` with `OBRRT_DENSE_EVERY=obj`), chosen by the
/// objective each stretch of the rollout was working on.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DenseKeep {
    /// The search's default (`OBRRT_DENSE_EVERY=obj:<n>`, `OBRRT_DENSE_AIR`).
    Global,
    /// None between the rollout's end and its met goals.
    EndOnly,
    /// Every `n`-th frame (1 = all), and mid-air states only with `air`
    /// (else just take-off frames).
    Every { n: u32, air: bool },
}

/// v1's per-objective GA budget, kept as a hint for the rolling-horizon
/// controller ([`Objective::ga_budget`]): `population` is its population,
/// `horizon` the most frames it commits, and `population * generations *
/// horizon` (times the search's generation scale) caps the frames an attempt
/// simulates.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct GaBudget {
    pub population: usize,
    pub generations: usize,
    pub horizon: usize,
}

/// A fixed way to play an objective ([`Objective::fixed`]).
#[derive(Debug, Clone)]
pub enum Budget {
    /// A fixed input sequence (e.g. pausing and choosing Exit Course).
    Macro(Vec<GamePad>),
    /// Closed loop: each frame's input from the states so far (e.g. press
    /// on the first frame a menu takes input, once its cursor is right), for
    /// at most `limit` frames or until the objective is met. Played once,
    /// like a macro.
    Policy { limit: usize, policy: PadPolicy },
}

impl Budget {
    pub fn frames(&self) -> usize {
        match self {
            Budget::Macro(pads) => pads.len(),
            Budget::Policy { limit, .. } => *limit,
        }
    }
}

/// The rule of a [`Budget::Policy`]: given the trajectory so far (the start
/// state, then one state per frame played) and the inputs played, the next
/// frame's input.
#[derive(Clone)]
pub struct PadPolicy(Arc<dyn Fn(&[St], &[GamePad]) -> GamePad + Send + Sync>);

impl PadPolicy {
    pub fn new(f: impl Fn(&[St], &[GamePad]) -> GamePad + Send + Sync + 'static) -> Self {
        PadPolicy(Arc::new(f))
    }

    pub fn pad(&self, traj: &[St], played: &[GamePad]) -> GamePad {
        (self.0)(traj, played)
    }
}

/// How a steering target must be reached ([`Objective::arrival`]).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]
pub enum Arrival {
    /// Touching it or passing through it counts (a progress point, a coin,
    /// a painting, a warp): overshooting costs nothing.
    #[default]
    Pass,
    /// Mario must stop, stand or interact at the spot (talk, grab, press,
    /// board a platform): overshooting means coming back.
    Stop,
    /// A door: opens only to walking within reach of it (land short, walk
    /// in).
    Door,
}

/// The rule of [`Objective::pad_overlay`]. A keyed rule also says which
/// frames are "key": where the genome's input it keeps decides the outcome
/// (e.g. the stick on an exactly timed press). The GA focuses some of its
/// mutations on those frames' sticks.
#[derive(Clone)]
pub struct PadOverlay(Arc<dyn Fn(&[St], &[GamePad], GamePad) -> (GamePad, bool) + Send + Sync>);

impl PadOverlay {
    pub fn new(f: impl Fn(&[St], &[GamePad], GamePad) -> GamePad + Send + Sync + 'static) -> Self {
        PadOverlay(Arc::new(move |t, p, g| (f(t, p, g), false)))
    }

    pub fn keyed(f: impl Fn(&[St], &[GamePad], GamePad) -> (GamePad, bool) + Send + Sync + 'static) -> Self {
        PadOverlay(Arc::new(f))
    }

    pub fn pad(&self, traj: &[St], played: &[GamePad], genome: GamePad) -> GamePad {
        (self.0)(traj, played, genome).0
    }

    /// The pad, and whether this frame is key.
    pub fn pad_keyed(&self, traj: &[St], played: &[GamePad], genome: GamePad) -> (GamePad, bool) {
        (self.0)(traj, played, genome)
    }
}

impl std::fmt::Debug for PadPolicy {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("PadPolicy")
    }
}

/// An objective's estimate of the frames left until it is met, from one
/// state (v2: the one value function; see GOALS.md).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Eta {
    /// Met at this state.
    Done,
    /// Estimated frames to go (≥ 0), at a reference pace ([`PACE`]).
    Frames(f64),
    /// Can't be met from here (wrong zone, object gone, deadline passed).
    Lost,
}

impl Eta {
    /// Frames, with `Done` = 0 and `Lost` = infinity.
    pub fn frames(self) -> f64 {
        match self {
            Eta::Done => 0.0,
            Eta::Frames(f) => f.max(0.0),
            Eta::Lost => f64::INFINITY,
        }
    }
    pub fn done(self) -> bool {
        self == Eta::Done
    }
}

/// Reference pace (units per frame) distances are turned into frames by.
pub const PACE: f64 = 30.0;

/// Mario's lava-boost action (`ACT_LAVA_BOOST`, `sm64.h`: launches Mario at `vy = 84`).
pub const ACT_LAVA_BOOST: u32 = 0x0102_08B7;

/// Default start softmax temperature in ETA frames: a start 60 frames
/// further away is e times less likely.
pub const START_TEMPERATURE: f64 = 60.0;

/// Frames for a distance at [`PACE`].
pub fn frames_for(d: f32) -> f64 {
    d as f64 / PACE
}

/// Action IDs used by [`regime_eta_frames`] for zero-allocation SM64 motion regime dispatch.
const ACT_RIDING_SHELL_GROUND: u32 = 0x2081_0446;
const ACT_RIDING_SHELL_JUMP: u32 = 0x0281_089A;
const ACT_RIDING_SHELL_FALL: u32 = 0x0081_089B;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_STOMACH_SLIDE: u32 = 0x008C_045C;

/// Surface-type helpers from SM64 `include/surface_terrains.h`.
#[inline]
fn is_ice_or_very_slippery(floor_type: i16) -> bool {
    matches!(floor_type, 0x13 | 0x23 | 0x2E | 0x35 | 0x36 | 0x37)
}

#[inline]
fn is_quicksand_or_slow(floor_type: i16) -> bool {
    matches!(floor_type, 0x09 | 0x21..=0x27 | 0x2C | 0x2D)
}

/// Empirically calibrated, regime-aware, terrain- and turnaround-aware ETA lower
/// bound (in frames) from `s` to `target` (~15 ns pure float arithmetic on `St`;
/// zero WASM calls, zero geometry raycasts).
///
/// Incorporates:
/// - **9 motion regimes** (`WingFlight`, `Swimming`, `ShellRide`, `SlideDescent`,
///   `FlatGround`, `ElevationArc`, `VerticalClimb`, `ShortTurnaround`, `Hyperspeed`)
/// - **Velocity-vector momentum reversal & heading turnaround** across ground,
///   shell, flight, swim, and slide regimes (braking from opposite velocity costs
///   more than turning from standstill; decays smoothly to `0` as `d3 -> 0`)
/// - **Diverse terrain physics** from fields already on `St`:
///   - `s.floor_normal` (uphill vs downhill vs steep unwalkable slope `ny < 0.80`)
///   - `s.floor_type` (ice/very-slippery turnaround penalty; quicksand/slow clamp)
///   - `s.water_level` (shallow-water wading clamp & dry-to-underwater split)
///
/// Strictly `0.0` at `s.pos == target` and monotone-decaying turnaround taxes.
pub fn regime_eta_frames(s: &St, target: [f32; 3]) -> f64 {
    let dx = target[0] - s.pos[0];
    let dy = target[1] - s.pos[1];
    let dz = target[2] - s.pos[2];
    let hdist = dx.hypot(dz) as f64;
    let d3 = (dx * dx + dy * dy + dz * dz).sqrt() as f64;
    if d3 <= 1e-4 {
        return 0.0;
    }
    let fv = (s.forward_vel.abs() as f64).min(650.0);
    let close = (d3 / 120.0).min(1.0);
    let rad = s.yaw as f64 * std::f64::consts::TAU / 65536.0;
    let yaw_align = if hdist > 1.0 {
        (((dx as f64) * rad.sin() + (dz as f64) * rad.cos()) / hdist).clamp(-1.0, 1.0)
    } else {
        1.0
    };
    let vh = (s.vel[0].hypot(s.vel[2]) as f64).min(650.0);
    let vel_align = if hdist > 1.0 && vh > 3.0 {
        (((dx as f64) * (s.vel[0] as f64) + (dz as f64) * (s.vel[2] as f64)) / (hdist * vh))
            .clamp(-1.0, 1.0)
    } else {
        yaw_align
    };

    // 1. Wing-Cap flight (banking turn cost scales with heading misalignment)
    if s.action == layout::ACT_FLYING {
        let vp = if dy > 0.0 { 28.0 } else { 62.0 };
        let base = (hdist / 64.0).hypot((dy.abs() as f64) / vp);
        let bank_turn = close * (1.0 - yaw_align) * 4.5;
        return base + bank_turn;
    }
    // 2. Underwater swimming (yaw turnaround cost ~0x400/f)
    if s.action & layout::ACT_FLAG_SWIMMING != 0 {
        let swim_turn = close * (1.0 - yaw_align) * 4.0;
        return d3 / 27.0 + swim_turn;
    }
    // 3. Shell riding (wide turning circle when heading/velocity opposes target)
    if matches!(
        s.action,
        ACT_RIDING_SHELL_GROUND | ACT_RIDING_SHELL_JUMP | ACT_RIDING_SHELL_FALL
    ) {
        let shell_turn = close * (1.0 - vel_align) * 4.5;
        return d3 / 55.0 + shell_turn;
    }
    // 4. Slide descent (fast downhill slide + lateral momentum reversal tax)
    if matches!(
        s.action,
        ACT_BUTT_SLIDE | ACT_DIVE_SLIDE | ACT_CROUCH_SLIDE | ACT_STOMACH_SLIDE
    ) && dy <= -40.0
    {
        let slide_turn = close * (-vel_align).max(0.0) * 5.0;
        return d3 / 84.0 + slide_turn;
    }

    // 5. Continuous ground / climb / hyperspeed pace + diverse terrain modifiers:
    //    - Constant 52 u/f horizontal & 29 u/f vertical for normal speeds (fv <= 90)
    //      so normal dive/land/jump velocity changes NEVER spike ETA!
    //    - Smooth hyperspeed ramp above fv > 90 (BLJ / TTC pinball) up to 280 u/f.
    let over = (fv - 90.0).max(0.0);
    let mut hp = (52.0 + over * 0.85).min(280.0);
    let vp = (29.0 + over * 0.65).min(220.0);

    // Terrain modifiers apply only to normal-speed grounded states (never distort
    // airborne arcs or hyperspeed BLJ).
    let grounded = (s.action & layout::ACT_FLAG_AIR) == 0;
    let mut slip_mult = 1.0;
    if grounded && over == 0.0 {
        // Quicksand / slow surfaces clamp ground speed sharply
        if is_quicksand_or_slow(s.floor_type) {
            hp = hp.min(18.0);
        } else if is_ice_or_very_slippery(s.floor_type) {
            // Ice / very-slippery traction amplifies turnaround / braking time
            slip_mult = 1.6;
        }
        // Shallow-water wading (grounded below water surface) clamps walk speed
        if s.water_level > -10000 && s.pos[1] < (s.water_level as f32) - 5.0 {
            hp = hp.min(24.0);
        }
        // Sloped terrain (`s.floor_normal`): moving uphill slows pace, downhill aids it
        let ny = s.floor_normal[1] as f64;
        if ny > 0.05 && ny < 0.96 && hdist > 1.0 {
            let nx = s.floor_normal[0] as f64;
            let nz = s.floor_normal[2] as f64;
            let nh = nx.hypot(nz);
            if nh > 0.05 {
                // Positive slope_dot = moving downhill along floor normal; negative = uphill
                let slope_dot = ((nx * dx as f64 + nz * dz as f64) / (nh * hdist)).clamp(-1.0, 1.0);
                if slope_dot < -0.15 {
                    // Uphill: steep slopes (ny < 0.80) slow more sharply than gentle slopes
                    let steep = ((0.96 - ny) / 0.30).clamp(0.0, 1.0);
                    let uphill_scale = (1.0 - (-slope_dot) * (0.18 + 0.20 * steep)).clamp(0.62, 1.0);
                    hp *= uphill_scale;
                } else if slope_dot > 0.15 {
                    let steep = ((0.96 - ny) / 0.30).clamp(0.0, 1.0);
                    let downhill_scale = 1.0 + slope_dot * 0.16 * steep;
                    hp *= downhill_scale;
                }
            }
        }
    }

    // Dry Mario targeting an underwater point: split underwater portion at 27 u/f swim pace
    let base = if s.water_level > -10000
        && s.pos[1] >= (s.water_level as f32) - 5.0
        && target[1] < (s.water_level as f32) - 80.0
    {
        let total_drop = (s.pos[1] - target[1]).max(1.0) as f64;
        let under_frac = ((s.water_level as f32 - target[1]).max(0.0) as f64 / total_drop).clamp(0.0, 1.0);
        let eff_pace = hp * (1.0 - under_frac) + 27.0 * under_frac;
        d3 / eff_pace
    } else if dy > 0.0 {
        (hdist / hp).hypot((dy as f64) / vp)
    } else {
        d3 / hp
    };

    // Velocity-reversal + yaw turnaround + standstill acceleration tax:
    // - `yaw_turn`: facing away from target
    // - `brake_turn`: active horizontal velocity carrying Mario AWAY from target
    // - `static_f`: stationary-start acceleration (only below fv < 10)
    // Multiplied by `slip_mult` (1.6x on ice) and smoothly decayed to 0 as d3 -> 0.
    let yaw_turn = (1.0 - yaw_align) * 4.5;
    let brake_turn = (-vel_align).max(0.0) * (vh / 48.0).min(1.0) * 5.5;
    let static_f = (10.0 - fv).max(0.0) * 0.65;
    let turn_cap = 16.0 * slip_mult;
    base + close * ((yaw_turn + brake_turn) * slip_mult + static_f).min(turn_cap)
}

/// Per-rollout scratch of an order-dependent objective (latches,
/// accumulators, the frame something first happened): reset at a start,
/// folded through [`Objective::eta`] frame by frame, in order.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Mem {
    pub f: [f64; 4],
    pub flags: u32,
}

/// Folds `obj.eta` over `traj` (index 0 the start): the first index met and
/// the ETA at each state.
pub fn fold(obj: &dyn Objective, traj: &[St]) -> (Option<usize>, Vec<Eta>) {
    let mut mem = Mem::default();
    let mut out = Vec::with_capacity(traj.len());
    let mut met = None;
    for (i, s) in traj.iter().enumerate() {
        let e = obj.eta(s, &traj[0], &mut mem);
        if met.is_none() && e.done() {
            met = Some(i);
        }
        out.push(e);
    }
    (met, out)
}

/// The first index of `traj` at which `obj` is met (fold of `eta`).
pub fn met_at(obj: &dyn Objective, traj: &[St]) -> Option<usize> {
    let mut mem = Mem::default();
    traj.iter().position(|s| obj.eta(s, &traj[0], &mut mem).done())
}

/// `s` as a start: its ETA with itself as the start and fresh scratch, in
/// frames (`Lost` = infinity). Ranks starts (lower is better).
pub fn start_eta(obj: &dyn Objective, s: &St) -> f64 {
    obj.eta(s, s, &mut Mem::default()).frames()
}

/// `s`'s start rank for `obj`: [`start_eta`] plus [`Objective::start_bias`]
/// (frames, lower is better). The engine and schemapick rank starts (and
/// judge a start's improvement) by it; eligibility cutoffs, the arrival
/// estimate and calibration keep the pure [`start_eta`]. With a zero bias it
/// is exactly `start_eta`. (With OBRRT_ETA_LEARN the engine ranks by its
/// kind's learned c × start_eta + bias and estimates arrival with c ×
/// start_eta; cutoffs stay raw, search/src/etalearn.rs.)
pub fn start_rank(obj: &dyn Objective, s: &St) -> f64 {
    let h = start_eta(obj, s);
    let b = obj.start_bias(s);
    if b == 0.0 { h } else { h + b }
}

/// v1's heuristic unit (400 units of distance, `dist / 400`) in frames at
/// [`PACE`]: what a v1 non-distance ranking term of 1.0 is worth when ported
/// to a [`Objective::start_bias`] (engine.rs `IMPROVE_FRAMES` = 7 is v1's 0.5
/// the same way).
pub const V1_UNIT_FRAMES: f64 = 400.0 / PACE;

/// A [`Objective::start_bias`] for "the earliest start first" (v1's
/// `frame / 30` for dialogs and menus): one frame of rank per frame of game
/// time, since a start reached later is done that much later.
pub fn earliest_bias(s: &St) -> f64 {
    s.frame as f64
}

/// One thing to achieve: `Object::Interaction(params)`.
///
/// v2: an objective says *what* (eligibility and a per-state ETA in frames);
/// the search's rolling-horizon controller decides *how* (its fitness is the
/// discounted ETA decrease, see search/src/ga.rs). The methods after `eta`
/// are optional hints for the controller and the search.
pub trait Objective: Send + Sync {
    /// Type name for diagnostics and weights, e.g. `"Coin::Collect"`.
    fn kind(&self) -> &'static str;
    /// Identity in the pool: two objectives with the same key are the same.
    fn key(&self) -> String;
    /// Importance; the pool samples by it (times the search's learned
    /// multipliers and failure decay).
    fn obj_weight(&self, b: &St) -> f64;
    /// Whether `s` may start an attempt.
    fn base_criteria(&self, s: &St) -> bool;
    /// Frames left until met, from state `s` of a rollout that began at
    /// `start`. Called once per frame in order with the same `mem` (fresh at
    /// the start), so order-dependent objectives keep their latches there.
    /// Must be honest frames (distances / [`PACE`], phases summed), the same
    /// unit for every objective.
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta;

    // ---- hints ----

    /// Analytic input proposals evaluated as ordinary first-generation individuals.
    fn gen0_seeds(&self, _start: &St) -> Vec<Vec<GamePad>> { Vec::new() }

    /// Give planners the input constraints before producing raw seeds.
    fn gen0_seeds_with_buttons(&self, start: &St, buttons: ButtonConstraints) -> Vec<Vec<GamePad>> {
        let mut seeds = self.gen0_seeds(start);
        for pad in seeds.iter_mut().flatten() { *pad = buttons.apply(*pad); }
        seeds
    }

    /// Analytic proposals whose world-space stick needs the live camera or
    /// contact state. Replay them once to record raw first-generation inputs.
    fn gen0_policies(&self, _start: &St) -> Vec<(usize, PadPolicy)> { Vec::new() }

    /// Apply constraints before a policy's output reaches a replay or caller.
    fn gen0_policies_with_buttons(&self, start: &St, buttons: ButtonConstraints) -> Vec<(usize, PadPolicy)> {
        let policies = self.gen0_policies(start);
        if buttons.is_empty() { return policies; }
        policies.into_iter().map(|(n, policy)| {
            (n, PadPolicy::new(move |states, pads| buttons.apply(policy.pad(states, pads))))
        }).collect()
    }

    /// A fixed way to play it (menus, macros) instead of the controller.
    fn fixed(&self) -> Option<Budget> {
        None
    }
    /// v1's GA budget for this objective (population, generations,
    /// horizon); None = the controller's defaults.
    fn ga_budget(&self) -> Option<GaBudget> {
        None
    }
    /// How precise this objective's inputs need to be; `Precise` gets more
    /// controller generations per commit. Defaults to `Explore`.
    fn precision(&self) -> Precision {
        Precision::Explore
    }
    /// Kinship limit for the universal base criteria: the start must share an
    /// ancestor with `b` at most this many generations up.
    fn kinship(&self) -> u32 {
        6
    }
    /// Dense adds with `OBRRT_DENSE_EVERY=obj`: which of the states its
    /// stretch of a winning rollout passes through become nodes.
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Global
    }
    /// Start ranking only (frames, default 0): a preference among starts
    /// that isn't a distance to go (v1's non-distance `base_heuristic`
    /// terms: earliest frame, most stars and coins, ...). Added to
    /// [`start_eta`] by [`start_rank`]; never seen by the controller's
    /// fitness, eligibility cutoffs or the arrival estimate.
    fn start_bias(&self, _s: &St) -> f64 {
        0.0
    }
    /// Frames the goal still costs after the `Done` state, which the
    /// controller's fitness subtracts on that frame (v1's non-default
    /// `success_heuristic`: a star grab's fall to the dance, a fast exit's
    /// warp countdown). `mem` is the stage's scratch as `eta` left it on the
    /// Done frame. Default 0.
    fn done_frames(&self, _s: &St, _mem: &Mem) -> f64 {
        0.0
    }
    /// Softmax temperature, in frames of ETA, when picking the start.
    fn temperature(&self) -> f64 {
        crate::START_TEMPERATURE
    }
    /// Whether trajectory states need the object list (costs time per frame).
    fn needs_objects(&self) -> bool {
        false
    }
    /// A point the GA's controller-seeded genomes steer towards, if any.
    /// Asked every frame, so it can follow a moving object.
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        None
    }
    /// How much a success is worth to the run (domain knowledge): counted in
    /// this kind's yield when the success adds a state. A boss hit or a red
    /// coin is progress even though it doesn't change stars or keys.
    fn success_value(&self) -> f64 {
        0.0
    }
    /// A diagnostics tag (`"<block>/<name>"`): the search counts this
    /// objective's attempts, successes and added states under it, in
    /// summary.json's `<block>.attempts.<name>`. Pure bookkeeping.
    fn diag_tag(&self) -> Option<String> {
        None
    }
    /// The search's verdict on one attempt of this objective, at merge (in
    /// merge order): success, the segment's played frames and its end
    /// state's forward speed. Pure bookkeeping (diagnostics registries).
    fn note_result(&self, _success: bool, _frames: usize, _end_fv: Option<f32>) {}
    /// A button the controller presses on alternate frames instead of its
    /// usual "A while the target is higher" (e.g. B to grab when close).
    fn steer_button(&self, _s: &St) -> u16 {
        0
    }
    /// How the steering target must be reached (domain knowledge for a
    /// movement library, [`mover::Mover`]): passing through or past it is
    /// fine ([`Arrival::Pass`], the default), Mario must stop there
    /// ([`Arrival::Stop`]), or it is a door, which opens only to walking
    /// ([`Arrival::Door`]). Only a registered mover reads it.
    fn arrival(&self, _s: &St) -> Arrival {
        Arrival::Pass
    }
    /// A per-frame rule over the GA's inputs: given the trajectory so far,
    /// the inputs played and the genome's (or the steering controller's)
    /// pad for this frame, the pad actually played. Lets an objective fix
    /// fields that need exact timing (e.g. buttons) while the GA evolves the
    /// rest. The played pad is what the genome keeps. Only GA rollouts use it.
    fn pad_overlay(&self) -> Option<PadOverlay> {
        None
    }
    /// Let reactive objectives choose legal alternatives before the final mask.
    fn pad_overlay_with_buttons(&self, _buttons: ButtonConstraints) -> Option<PadOverlay> {
        self.pad_overlay()
    }
    /// A dialog or menu option: attempted only from modal states
    /// ([`St::modal`]), where nothing else is. In a modal state these are
    /// all that can be sampled (each option is tried as soon as the state
    /// is added); outside one they have no weight.
    fn modal(&self) -> bool {
        false
    }
    /// Whether this objective can still be attempted at all in `s` (its
    /// object exists); the pool drops objectives that are dead everywhere.
    fn exists_in(&self, _s: &St) -> bool {
        true
    }
    /// Optional `(course, index)` (1-based course, 0-based star index `0..=6`)
    /// targeted by this directive (e.g. `Star::Collect`). Used by `venturi` to
    /// gate out wrong-star directives when `--trial-goal` pins `req_stars`.
    fn target_star(&self) -> Option<(i16, u8)> {
        None
    }
    // ---- how a search engine may schedule it ----

    /// Whether the search may start it from another cell nearer its target than the one it
    /// selected. `false` for a technique that needs the selected state itself: its exact
    /// speed, timing or contact.
    fn allows_spatial_snap(&self) -> bool {
        true
    }
    /// Whether such a move must stay in the selected cell's Milestone Lane, so progress
    /// made so far (coins, secrets, a held object) isn't left behind. `red_coins`: the
    /// stage is collecting red coins.
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        false
    }
    /// Whether one instance is generated per nearby object: their combined share of the
    /// picks is capped, as it grows with the object count and not with usefulness.
    fn is_per_object(&self) -> bool {
        false
    }
    /// Whether an atlas must give it a positive weight (or `--only-kinds` name it) before
    /// it is tried.
    fn opt_in_only(&self) -> bool {
        false
    }
    /// Kind multiplier when the atlas has no override. Target-specific weights
    /// still come from `obj_weight`. Opt-in directives need an explicit weight.
    fn default_priority(&self) -> f64 {
        if self.opt_in_only() { 0.0 } else { 1.0 }
    }
    /// Optional destination SM64 level ID targeted by a hub/warp entrance
    /// directive (e.g. `Painting::Enter`, `BowserStage::Enter`,
    /// `SecretEntrance::Enter`, `TtcClock::EnterAt`, `Tech::Climb3F`,
    /// `Tech::EndlessStairsBlj`). Used by `venturi` to focus castle-hub GA
    /// budget on the `--trial-goal` destination level.
    fn target_level(&self) -> Option<u16> {
        None
    }
    /// Optional destination SM64 `(level, area)` zone targeted by a hub/warp
    /// entrance directive. Defaults to `(level, 1)` when `target_level()` is set.
    fn target_zone(&self) -> Option<(u16, u8)> {
        self.target_level().map(|l| (l, 1))
    }
    /// Whether this directive can lead toward a concrete non-hub destination
    /// `goal_level` when Mario is currently in a castle hub (`L6 / L16 / L26`).
    ///
    /// Default: if `target_zone()` is `Some((dest, _))` and `dest` is a non-hub
    /// level, returns `dest == goal_level`. Multi-destination gateways such as
    /// `StarDoor::Enter` override this to allow prerequisite doors on the path
    /// to `goal_level` (and room-exit doors when Mario is currently inside a
    /// gated room) while suppressing unrelated doors.
    fn allows_hub_target(&self, _st: &St, goal_level: u16) -> bool {
        match self.target_zone() {
            Some((dest, _)) if !is_hub_level(dest) => dest == goal_level,
            _ => true,
        }
    }
    /// The game versions this objective applies to; empty (the default) =
    /// every version. Tag only objectives that rely on version-specific game
    /// behaviour; generators drop the ones tagged for other versions
    /// ([`version::applies`]).
    fn versions(&self) -> &[Version] {
        &[]
    }
    /// Whether this objective intentionally uses `ACT_LAVA_BOOST` / non-fatal damage
    /// (e.g. `Lll::VolcanoShortcut`). When `false` (default), GA rollouts penalize
    /// non-fatal damage / lava boosts and avoid cutting segments mid-lava-boost.
    fn allows_lava_boost(&self) -> bool {
        false
    }
}

/// Makes objectives from a base state `b` (which has its objects).
pub trait Generator: Send + Sync {
    fn generate(&self, b: &St, rng: &mut rand::rngs::SmallRng) -> Vec<Arc<dyn Objective>>;
    /// Whether generation reads [`records`] (the search then keeps and
    /// installs them; otherwise it doesn't build them at all).
    fn wants_records(&self) -> bool {
        false
    }
    /// Extra summary.json blocks, as (name, JSON text) (diagnostics only).
    fn summary_blocks(&self) -> Vec<(String, String)> {
        Vec::new()
    }
    /// Writes the generator's own report files into the run's `out_dir`
    /// (diagnostics only; called with each progress report).
    fn report(&self, _out_dir: &str) {}
}

/// Hooks the search calls for diagnostics registries (BLJ spot registry,
/// `OBRRT_BLJ_SPOTS`): unset, nothing happens.
pub mod hooks {
    use std::sync::OnceLock;

    use crate::St;

    type NodeHook = fn(u32, u32, &St);
    static NODE: OnceLock<NodeHook> = OnceLock::new();

    /// Sets the node hook (first call wins): called by the tree for every
    /// added node, in merge order, with (id, parent id, state).
    pub fn set_node_hook(f: NodeHook) {
        let _ = NODE.set(f);
    }

    pub fn node_added(id: u32, parent: u32, st: &St) {
        if let Some(f) = NODE.get() {
            f(id, parent, st);
        }
    }
}

/// Hard controller button constraints applied to every search-generated input:
/// forbidden bits are always cleared, held bits are always set.
/// Used for strict `0xA` (`forbid = A_BUTTON`) and `0.5xA` (`hold = A_BUTTON`) searches.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct ButtonConstraints {
    pub forbid: u16,
    pub hold: u16,
    pub forbid_stick: bool,
}

impl ButtonConstraints {
    pub fn new(forbid: u16, hold: u16) -> anyhow::Result<Self> {
        anyhow::ensure!(
            forbid & hold == 0,
            "--forbid-buttons (0x{forbid:04x}) and --hold-buttons (0x{hold:04x}) overlap on 0x{:04x}",
            forbid & hold
        );
        Ok(Self { forbid, hold, forbid_stick: false })
    }

    #[inline]
    pub const fn with_forbid_stick(mut self, forbid_stick: bool) -> Self {
        self.forbid_stick = forbid_stick;
        self
    }

    pub const fn is_empty(self) -> bool {
        self.forbid == 0 && self.hold == 0 && !self.forbid_stick
    }

    #[inline]
    pub const fn apply(self, mut pad: GamePad) -> GamePad {
        pad.button = (pad.button & !self.forbid) | (self.hold & !self.forbid);
        if self.forbid_stick {
            pad.stick_x = 0;
            pad.stick_y = 0;
        }
        pad
    }
}

/// Parse a button mask specification like `A`, `A,Z`, `B,C-UP`, or `0x8000`
/// into an N64 controller `u16` bitmask.
pub fn parse_button_mask(spec: &str) -> anyhow::Result<u16> {
    let trimmed = spec.trim();
    anyhow::ensure!(!trimmed.is_empty(), "button mask cannot be empty");
    if matches!(trimmed.to_ascii_lowercase().as_str(), "none" | "off") {
        return Ok(0);
    }
    let mut mask: u16 = 0;
    for raw in trimmed.split(',') {
        let tok = raw.trim();
        anyhow::ensure!(!tok.is_empty(), "empty token in button mask {spec:?}");
        let bit: u16 = if let Some(hex) = tok.strip_prefix("0x").or_else(|| tok.strip_prefix("0X")) {
            u16::from_str_radix(hex, 16)
                .map_err(|_| anyhow::anyhow!("invalid hex button mask {tok:?}"))?
        } else if tok.chars().all(|c| c.is_ascii_digit()) {
            tok.parse::<u16>()
                .map_err(|_| anyhow::anyhow!("invalid numeric button mask {tok:?} (must fit in u16)"))?
        } else {
            match tok.to_ascii_uppercase().as_str() {
                "A" | "A_BUTTON" => buttons::A_BUTTON,
                "B" | "B_BUTTON" => buttons::B_BUTTON,
                "Z" | "Z_TRIG" => buttons::Z_TRIG,
                "START" | "S" | "START_BUTTON" => buttons::START_BUTTON,
                "DU" | "DUP" | "D-UP" | "D_UP" | "U_JPAD" => buttons::U_JPAD,
                "DD" | "DDOWN" | "D-DOWN" | "D_DOWN" | "D_JPAD" => buttons::D_JPAD,
                "DL" | "DLEFT" | "D-LEFT" | "D_LEFT" | "L_JPAD" => buttons::L_JPAD,
                "DR" | "DRIGHT" | "D-RIGHT" | "D_RIGHT" | "R_JPAD" => buttons::R_JPAD,
                "L" | "L_TRIG" => buttons::L_TRIG,
                "R" | "R_TRIG" => buttons::R_TRIG,
                "CU" | "CUP" | "C-UP" | "C_UP" | "U_CBUTTONS" => buttons::U_CBUTTONS,
                "CD" | "CDOWN" | "C-DOWN" | "C_DOWN" | "D_CBUTTONS" => buttons::D_CBUTTONS,
                "CL" | "CLEFT" | "C-LEFT" | "C_LEFT" | "L_CBUTTONS" => buttons::L_CBUTTONS,
                "CR" | "CRIGHT" | "C-RIGHT" | "C_RIGHT" | "R_CBUTTONS" => buttons::R_CBUTTONS,
                _ => anyhow::bail!("unknown button name {tok:?} in {spec:?} (expected A,B,Z,START,L,R,CU,CD,CL,CR,DU,DD,DL,DR or 0xMASK)"),
            }
        };
        mask |= bit;
    }
    Ok(mask)
}

#[cfg(test)]
mod button_constraint_tests {
    use super::*;

    #[test]
    fn parse_and_apply_button_constraints() {
        assert_eq!(parse_button_mask("A").unwrap(), buttons::A_BUTTON);
        assert_eq!(parse_button_mask("a,z").unwrap(), buttons::A_BUTTON | buttons::Z_TRIG);
        assert_eq!(parse_button_mask("0x8000").unwrap(), buttons::A_BUTTON);
        assert_eq!(parse_button_mask("B,C-UP,0x0010").unwrap(), buttons::B_BUTTON | buttons::U_CBUTTONS | buttons::R_TRIG);
        assert_eq!(parse_button_mask("none").unwrap(), 0);
        assert!(parse_button_mask("").is_err());
        assert!(parse_button_mask("NOPE").is_err());
        assert!(ButtonConstraints::new(buttons::A_BUTTON, buttons::A_BUTTON).is_err());

        let c = ButtonConstraints::new(buttons::A_BUTTON, buttons::Z_TRIG).unwrap();
        let out = c.apply(GamePad::new(buttons::A_BUTTON | buttons::B_BUTTON, 42, -17));
        assert_eq!(out.button, buttons::B_BUTTON | buttons::Z_TRIG);
        assert_eq!((out.stick_x, out.stick_y), (42, -17));

        let bonly = ButtonConstraints::new(!buttons::B_BUTTON, 0).unwrap().with_forbid_stick(true);
        assert!(!bonly.is_empty());
        let clamped = bonly.apply(GamePad::new(buttons::A_BUTTON | buttons::B_BUTTON | buttons::Z_TRIG, 80, -64));
        assert_eq!(clamped.button, buttons::B_BUTTON);
        assert_eq!((clamped.stick_x, clamped.stick_y), (0, 0));
    }
}
