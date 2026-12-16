//! Bosses and big fights: Whomp King (ground pound his back), Big Boo, Wiggler, Eyerok, the Big Bullies, Big Chill Bully, Bowser (grab tail, spin, throw into bombs), King Bob-omb is already covered; every boss's sequence of hits as objectives.
//!
//! Generated objectives for this category; see `extra/mod.rs`.
//!
//! What each boss needs, from the decomp (sm64-port):
//! - `WhompKing::Pound` (bhvWhompKingBoss): `oHealth` 3, lowered only by
//!   `ACT_GROUND_POUND_LAND` on his back while he lies flat (whomp.inc.c,
//!   `king_whomp_on_ground`, action 6). He falls forward when Mario is within
//!   300 in front of him (`king_whomp_chase` -> action 3).
//! - `BigBoo::Hit` (bhvGhostHuntBigBoo, bhvBalconyBigBoo,
//!   bhvMerryGoRoundBigBoo): `oHealth` 3, lowered by any attack that isn't
//!   from above (punch, kick, dive; boo.inc.c `boo_get_attack_status`,
//!   `big_boo_act_3`). It is only tangible while visible, and it vanishes when
//!   it faces Mario while Mario faces it (`boo_vanish_or_appear`), so it is hit
//!   from the side.
//! - `Wiggler::Stomp` (bhvWigglerHead): `oHealth` 4, each stomp/ground pound
//!   enters `WIGGLER_ACT_JUMPED_ON` (3); health drops after the dialog and at 1
//!   he shrinks and drops the star (wiggler.inc.c).
//! - `Eyerok::PunchEye` (bhvEyerokHand): each hand has `oHealth` 4 and is hurt
//!   only while its eye is open (`EYEROK_HAND_ACT_SHOW_EYE`, 3) and Mario is in
//!   front of it (eyerok.inc.c `eyerok_hand_check_attacked`); 3 hits each.
//!   `Eyerok::Wake`: the boss wakes when Mario is within 500 of it.
//! - `BigBully::PushOff` (bhvBigBully, bhvBigBullyWithMinions,
//!   bhvBigChillBully): bullies have no health at all (their hitbox sets
//!   `oHealth` 0, bully.inc.c); defeat is falling into lava / below y 1030
//!   (`BULLY_ACT_LAVA_DEATH` 100) or off the level (`BULLY_ACT_DEATH_PLANE_DEATH`
//!   101), so the generic `Boss::Hit` (needs hp > 0) never applies to them.
//! - `Bowser::GrabTail` / `Bowser::ThrowAtBomb` (bhvBowser): touch the tail
//!   anchor so Bowser becomes tangible, punch (B) facing his way
//!   (interaction.c `mario_check_object_grab`: Mario's yaw within 0x5555 of
//!   his) -> `ACT_PICKING_UP_BOWSER` -> `ACT_HOLDING_BOWSER`; rotating the
//!   stick spins him (mario_actions_object.c `act_holding_bowser`, angle
//!   velocity up to 0x1000 per frame); B throws him along Mario's yaw at
//!   `angleVel / 3000 * 70` units/frame, times 2.5 above 90
//!   (bowser.inc.c `bowser_thrown_dropped_update`). While thrown, any
//!   bhvBowserBomb within 800 explodes and takes one hp (`bowser_act_thrown`,
//!   `bowser_check_hit_mine`). hp is 1, 1, 3 (`sBowserHealth`).
//!
//!   Bowser 3 (BitS arena, level 34; `sBowserHealth` 3): five bombs on the rim (levels/bowser_3/script.c), three
//!   hits, each throw one (`bowser_act_thrown`); at health 1 he dances and the 10 falling platforms drop one by one
//!   (bowser_falling_platform.inc.c), but the floor Mario stands on (y 307) stays. His death dialog is
//!   DIALOG_121 (DIALOG_163 at 120 stars) and `bowser_dead_final_stage_ending` spawns bhvGrandStar after it; the
//!   star sparkles 70 frames, arcs to the arena's centre and hovers at y 507 (grand_star.inc.c), tangible from its
//!   action 2. Touching it starts ACT_JUMBO_STAR_CUTSCENE, which flies Mario out to the grounds and the ending
//!   (Peach's scene, credits) with no input (`star::Collect` treats it as done; `St::ending` stops the search's
//!   press-A tail there). Nothing about this needed changing in the objectives below: b3 test from the BitS star
//!   state (84 stars, via the pipe, `OBRRT_FINAL=1`, 30 M frames, 8.5 min): GrabTail 88 of 102, ThrowAtBomb 56 of 119,
//!   Defeated 99 of 120, Star::Collect 306 of 306, the first ending state 404129 frames, credits replayed.
//!
//! Stars and keys these bosses drop are `INTERACT_STAR_OR_KEY` (the Bowser key
//! once it lands, bowser_key.inc.c; the grand star) and so already
//! `Star::Collect`. A boss's star index is its first behaviour byte
//! (`spawn_default_star` -> `spawn_star` copies the spawner's params).

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_AIR, LEVEL_BOWSER_1, LEVEL_BOWSER_2, LEVEL_BOWSER_3};
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Obj, ObjId, Objective, PadOverlay, St, dist, frames_for};

// Mario actions (include/sm64.h).
const ACT_PICKING_UP_BOWSER: u32 = 0x0000_0390;
const ACT_HOLDING_BOWSER: u32 = 0x0000_0391;
const ACT_RELEASING_BOWSER: u32 = 0x0000_0392;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;
const ACT_GROUND_POUND_LAND: u32 = 0x0080_023C;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_SLIDE_KICK: u32 = 0x0180_08AA;
const ACT_SLIDE_KICK_SLIDE: u32 = 0x0080_045A;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_MOVE_PUNCHING: u32 = 0x0080_0457;
const ACT_PUNCHING: u32 = 0x0380_0320;
const ACT_FLAG_ATTACKING: u32 = 0x0080_0000;
const ACT_FLAG_INVULNERABLE: u32 = 0x0002_0000;

// Whomp actions (whomp.inc.c, `sWhompActions`).
const WHOMP_INIT: i32 = 0;
const WHOMP_PREPARE_JUMP: i32 = 3;
const WHOMP_JUMP: i32 = 4;
const WHOMP_LAND: i32 = 5;
const WHOMP_ON_GROUND: i32 = 6;
const WHOMP_DIE: i32 = 8;
/// whomp.inc.c whomp_init (King): DIALOG_114 starts once `oDistanceToMario < 600`.
const WHOMP_DIALOG_RADIUS: f32 = 600.0;

// Big Boo actions (boo.inc.c, `sBooGivingStarActions`).
const BIG_BOO_INACTIVE: i32 = 0;
const BIG_BOO_HURT: i32 = 3;
const BIG_BOO_DEAD: i32 = 4;

// include/object_constants.h.
const WIGGLER_ACT_UNINITIALIZED: i32 = 0;
const WIGGLER_ACT_JUMPED_ON: i32 = 3;
const WIGGLER_ACT_SHRINK: i32 = 4;
const WIGGLER_ACT_FALL_THROUGH_FLOOR: i32 = 5;
const EYEROK_BOSS_ACT_SLEEP: i32 = 0;
/// eyerok.inc.c eyerok_boss_act_wake_up: awake, waiting for `mario_ready_to_speak` (Mario standing, not airborne)
/// before the intro dialog (EYEROK_BOSS_ACT_SHOW_INTRO_TEXT, 2); the hands only fight after that dialog.
const EYEROK_BOSS_ACT_WAKE_UP: i32 = 1;
const EYEROK_HAND_ACT_SLEEP: i32 = 0;
const EYEROK_HAND_ACT_SHOW_EYE: i32 = 3;
const EYEROK_HAND_ACT_DIE: i32 = 15;
const BULLY_ACT_INACTIVE: i32 = 4;
const BULLY_ACT_ACTIVATE_AND_FALL: i32 = 5;
const BULLY_ACT_LAVA_DEATH: i32 = 100;
const BULLY_ACT_DEATH_PLANE_DEATH: i32 = 101;
const BOWSER_ACT_THROWN: i32 = 1;
const BOWSER_ACT_DEAD: i32 = 4;
const BOWSER_ACT_CHARGE_MARIO: i32 = 7;
const BOWSER_ACT_SPIT_FIRE_INTO_SKY: i32 = 8;
const BOWSER_ACT_SPIT_FIRE_ONTO_FLOOR: i32 = 9;
const BOWSER_ACT_HIT_MINE: i32 = 12;
const BOWSER_ACT_BIG_JUMP: i32 = 13;
const BOWSER_ACT_BREATH_FIRE: i32 = 15;
const BOWSER_ACT_TELEPORT: i32 = 16;
const BOWSER_ACT_QUICK_JUMP: i32 = 17;
const BOWSER_ACT_TILT_LAVA_PLATFORM: i32 = 19;

// ETA phase estimates (v2, GOALS.md rule 3), in frames. Rough: calibrated
// later from runs (tools/analysis/eta_calib.py).

/// Within reach to the hit landing: a punch or kick (~1/6 s).
const PUNCH_FRAMES: f64 = 5.0;
/// Whomp King: his intro dialog (DIALOG_114, whomp_init) before he moves (~2 s).
const DIALOG_FRAMES: f64 = 60.0;
/// Whomp: standing in front of him to his jump windup starting
/// (king_whomp_chase / whomp_patrol turn to face Mario first, ~1/3 s).
const LURE_FRAMES: f64 = 10.0;
/// Whomp: windup to lying flat: whomp_prepare_jump's animation (~20), then
/// whomp_jump's 8 frames and its pitch to 0x4000 at +0x100/frame² (~11),
/// and the landing (whomp.inc.c).
const FALL_FRAMES: f64 = 45.0;
/// Whomp mid-fall (actions 3, 4): about half of FALL_FRAMES left.
const FALLING_LEFT_FRAMES: f64 = 20.0;
/// Whomp lying flat: from beside his back up onto it (a jump of ~200, 1/2 s).
const CLIMB_FRAMES: f64 = 15.0;
/// On his back to the pound landing: a jump (~10), the pound's 10-frame
/// spin and the drop (mario_actions_airborne.c act_ground_pound).
const POUND_FRAMES: f64 = 25.0;
/// Mid-pound over his back to the landing (the rest of the spin, the drop).
const POUND_FALL_FRAMES: f64 = 8.0;
/// Big Boo invisible (intangible): v1's progress bonus for it being visible
/// was 300 units, 10 frames at PACE.
const BOO_INVISIBLE_FRAMES: f64 = 10.0;
/// Big Boo not active yet (big_boo_act_0): v1 ranked such a start 5
/// heuristic units (2000 units, ~67 frames) behind.
const BOO_ACTIVATE_FRAMES: f64 = 60.0;
/// Wiggler from his level: a jump's rise and fall onto his head (~2/3 s).
const STOMP_JUMP_FRAMES: f64 = 20.0;
/// Wiggler with Mario above him (v1's +200 bonus): the drop (~1/4 s).
const STOMP_FALL_FRAMES: f64 = 8.0;
/// Eyerok hand with its eye shut: v1 ranked it 3 heuristic units (1200
/// units, 40 frames) behind an open eye.
const EYE_WAIT_FRAMES: f64 = 40.0;
/// Eyerok wakes when Mario is within 500 (eyerok_boss_act_sleep).
const EYEROK_WAKE_RADIUS: f32 = 500.0;
/// In range to its next update seeing him.
const WAKE_FRAMES: f64 = 1.0;
/// Big Bully: v1's heuristic counted 1500 pushed (home distance + 3x the
/// drop) as off the edge.
const BIG_BULLY_EDGE: f64 = 1500.0;
/// Big Bully: units pushed per frame over hit, knockback, catching up and
/// hitting again: ~1/3 of PACE.
const PUSH_PACE: f64 = 10.0;
/// Over the edge to the lava / death-plane act (~1/2 s of falling).
const BULLY_DEATH_FRAMES: f64 = 15.0;
/// Bowser: on his tail to ACT_PICKING_UP_BOWSER (the B grab, ~1/3 s).
const TAIL_GRAB_FRAMES: f64 = 10.0;
/// ACT_PICKING_UP_BOWSER to ACT_HOLDING_BOWSER (its animation, ~2/3 s).
const PICKUP_FRAMES: f64 = 20.0;
/// Spin to release at: `0xF12` (3858) is the exact 2.5x super-throw threshold
/// (`bowser_thrown_dropped_update`: `angleVel / 3000 * 70 > 90`).
const SPIN_TARGET: i32 = 0xF12;
/// Spin gained per frame with the stick rotating 0x5000/frame
/// (`act_holding_bowser`: max +0x80/frame).
const SPIN_ACCEL: f64 = 0x80 as f64;
/// Holding him still to SPIN_TARGET.
const SPIN_FRAMES: f64 = SPIN_TARGET as f64 / SPIN_ACCEL;
/// Spun up to facing a bomb: half a turn at 0xF12/frame on average.
const AIM_FRAMES: f64 = 9.0;
/// B to Bowser's thrown act (ACT_RELEASING_BOWSER throws on its first frame).
const RELEASE_FRAMES: f64 = 2.0;
/// Thrown Bowser's speed at SPIN_TARGET: 0xF12 / 3000 * 70 * 2.5 ≈ 225
/// (bowser_thrown_dropped_update).
const THROW_PACE: f32 = 225.0;
/// A bomb explodes on thrown Bowser within 800 (bowser_check_hit_mine).
const BOMB_REACH: f32 = 800.0;
/// Flight frames when no bomb is in the list (objects not read).
const NO_BOMB_FLIGHT_FRAMES: f64 = 10.0;
/// `mem.flags` of Bowser::ThrowAtBomb: Mario has held him this attempt.
const HELD_BOWSER: u32 = 1;
/// `mem.flags` of Bowser::GrabTail / Bowser::ThrowAtBomb: Mario took damage or entered
/// an invulnerable hit action this attempt.
const TOOK_DAMAGE: u32 = 2;
/// `mem.flags` of Bowser::GrabTail: Bowser 2 entered `BOWSER_ACT_TILT_LAVA_PLATFORM` this attempt.
const SEEN_TILT: u32 = 4;
/// Penalty (in frames, applied to both `eta` and `done_frames`) for taking a hit from Bowser.
const BOWSER_DAMAGE_PENALTY: f64 = 60.0;

// The rest of a fight after this hit (v1 ranked fight starts by hits left,
// 10 heuristic units a hit): (hits left after this one) x one hit's cycle,
// from the start's boss (its health only changes at a hit, which is Done, so
// the term is constant within an attempt). Each cycle is the boss's
// recovery plus this objective's phases once more.

/// Whomp King after a pound: he rises (whomp.inc.c, ~1 s) and turns to
/// chase again.
const WHOMP_RECOVER_FRAMES: f64 = 40.0;
/// One more Whomp King hit: recovery, the lure, his fall, onto his back,
/// the pound.
const WHOMP_HIT_CYCLE_FRAMES: f64 = WHOMP_RECOVER_FRAMES + LURE_FRAMES + FALL_FRAMES + CLIMB_FRAMES + POUND_FRAMES;
/// Big Boo after a hit: its hurt flight and fade back in (big_boo_act_2/3,
/// ~2 s).
const BOO_RECOVER_FRAMES: f64 = 60.0;
/// Back to it from where the hit left Mario (~1 s).
const BOO_REAPPROACH_FRAMES: f64 = 30.0;
/// One more Big Boo hit.
const BOO_HIT_CYCLE_FRAMES: f64 = BOO_RECOVER_FRAMES + BOO_REAPPROACH_FRAMES + PUNCH_FRAMES;
/// Wiggler after a stomp: his squish and dialog (wiggler_act_jumped_on,
/// ~2 s) and the chase to his head again (~1 s).
const WIGGLER_RECOVER_FRAMES: f64 = 90.0;
/// One more Wiggler stomp.
const WIGGLER_HIT_CYCLE_FRAMES: f64 = WIGGLER_RECOVER_FRAMES + STOMP_JUMP_FRAMES;
/// Eyerok hand after a punch: it recoils and attacks before showing its eye
/// again (eyerok.inc.c, ~2 s), and back in front of it (~1 s).
const EYEROK_RECOVER_FRAMES: f64 = 90.0;
/// One more punch on the same hand.
const EYEROK_HIT_CYCLE_FRAMES: f64 = EYEROK_RECOVER_FRAMES + EYE_WAIT_FRAMES + PUNCH_FRAMES;
/// Bowser after a bomb: his hurt act and the walk / jump back to the
/// arena's middle (bowser.inc.c, ~3 s).
const BOWSER_RECOVER_FRAMES: f64 = 90.0;
/// Round to his tail again (~1 s).
const BOWSER_REAPPROACH_FRAMES: f64 = 30.0;
/// One more Bowser throw: recovery, the grab, the spin, the aim and the
/// release, a typical bomb flight.
const BOWSER_HIT_CYCLE_FRAMES: f64 = BOWSER_RECOVER_FRAMES
    + BOWSER_REAPPROACH_FRAMES
    + TAIL_GRAB_FRAMES
    + PICKUP_FRAMES
    + SPIN_FRAMES
    + AIM_FRAMES
    + RELEASE_FRAMES
    + NO_BOMB_FLIGHT_FRAMES;

/// Objectives `o` offers, seen from base state `b` (called for every
/// object within range of `b`; `b` is never a dialog or menu state).
pub fn generate(b: &St, o: &Obj, out: &mut Vec<Arc<dyn Objective>>) {
    let star = star_of(b, o);
    // Eyerok's hands carry no star params (behParam 0x00ff0000 / 0x00010000 read as star index 0, which SSL has):
    // they were cut here before their own check (the boss's star (8, 3), below); t1 steps 788-790 woke Eyerok
    // 183 times and read his dialog, hands idle at 4 health, and never got a PunchEye attempt.
    if o.bhv_name() != "bhvEyerokHand" && star.is_some_and(|(c, i)| b.has_star(c, i)) {
        return;
    }
    match o.bhv_name() {
        "bhvWhompKingBoss" if (1..=3).contains(&o.health) && o.action < WHOMP_DIE => {
            out.push(Arc::new(WhompPound { f: Fight::new(b, o, star) }))
        }
        // BBH's star 1 Big Boo sits hidden and intangible (big_boo_act_0) until
        // all five Boos of the ghost hunt are dead (oBigBooNumMinionBoosKilled
        // >= 5): not a goal before that, however near it is (the Boo::
        // HitFromBehind objectives carry the hunt; the tree used to chase it
        // through the lobby for nothing, 0 hits in 98 tries).
        "bhvGhostHuntBigBoo" if waiting_for_minions(b, o) => {}
        "bhvGhostHuntBigBoo" => {
            // BBH 1F ghost-hunt Big Boo: on the lethal death flight, climb to
            // the 2F balcony where its star spawns (v95).
            out.push(Arc::new(BbhClimb2FDuringFlight { f: Fight::new(b, o, star) }));
            if o.action != BIG_BOO_DEAD && !(o.action == BIG_BOO_HURT && o.health <= 1) {
                out.push(Arc::new(BigBooHit { f: Fight::new(b, o, star) }))
            }
        }
        "bhvBalconyBigBoo" | "bhvMerryGoRoundBigBoo"
            if o.action != BIG_BOO_DEAD && !(o.action == BIG_BOO_HURT && o.health <= 1) =>
        {
            out.push(Arc::new(BigBooHit { f: Fight::new(b, o, star) }))
        }
        "bhvWigglerHead" if wiggler_fighting(o) => out.push(Arc::new(WigglerStomp { f: Fight::new(b, o, star) })),
        "bhvEyerokHand"
            if eyerok_hand_fighting(o)
                && !b.objects().iter().any(|ob| ob.bhv_name() == "bhvEyerokBoss" && ob.action < 3) =>
        {
            // The hands don't carry the star's params; it's the boss's 0x03
            // (levels/ssl/script.c: bhvEyerokBoss behParam 0x03000000).
            let star = (b.course == 8).then_some((8, 3));
            if !star.is_some_and(|(c, i)| b.has_star(c, i)) {
                out.push(Arc::new(EyerokPunchEye { f: Fight::new(b, o, star) }))
            }
        }
        "bhvEyerokBoss" if matches!(o.action, EYEROK_BOSS_ACT_SLEEP | EYEROK_BOSS_ACT_WAKE_UP) => out.push(Arc::new(EyerokWake { f: Fight::new(b, o, star) })),
        "bhvBigBully" | "bhvBigBullyWithMinions" | "bhvBigChillBully" if bully_fighting(o) => {
            let push = |transfer| BullyPushOff { f: Fight::new(b, o, star), transfer };
            out.push(Arc::new(push(false)));
            if BullyPushOff::can_transfer(b, o) {
                out.push(Arc::new(push(true)));
            }
        }
        "bhvBowser" if bowser_fighting(b, o) => {
            out.push(Arc::new(BowserGrabTail { f: Fight::new(b, o, None) }));
            out.push(Arc::new(BowserThrow { f: Fight::new(b, o, None) }));
        }
        "bhvBowser" if bowser_lies_beaten(b, o) => out.push(Arc::new(BowserDefeated { f: Fight::new(b, o, None) })),
        _ => {}
    }
}

/// Objectives that come from the level rather than one object (called once
/// per `b`).
pub fn generate_level(_b: &St, _out: &mut Vec<Arc<dyn Objective>>) {}

// ---------------------------------------------------------------------------
// Shared helpers.

/// The star a boss gives: its first behaviour byte in its course.
fn star_of(b: &St, o: &Obj) -> Option<(i16, u8)> {
    let index = (o.beh_params >> 24) as u8;
    ((1..=15).contains(&b.course) && index <= 5).then_some((b.course, index))
}

/// Ghost hunt Boos still to kill in `b` (bhvGhostHuntBoo not yet in its
/// dying actions 3 and 4; boo.inc.c): the Big Boo needs all five.
fn ghost_hunt_boos_left(b: &St) -> usize {
    b.objects().iter().filter(|o| o.bhv_name() == "bhvGhostHuntBoo" && o.action < 3).count()
}

/// BBH's hidden ghost hunt Big Boo while Boos of the hunt live: not fightable
/// (big_boo_act_0). Objectives made from a later state must not rate such
/// states either: t4 found the tree's best BigBoo::Hit states standing on the
/// hidden Big Boo with all five Boos alive (ETA 267, never improving).
fn waiting_for_minions(s: &St, o: &Obj) -> bool {
    o.bhv_name() == "bhvGhostHuntBigBoo" && o.action == BIG_BOO_INACTIVE && ghost_hunt_boos_left(s) > 0
}

fn wiggler_fighting(o: &Obj) -> bool {
    !matches!(o.action, WIGGLER_ACT_UNINITIALIZED | WIGGLER_ACT_SHRINK | WIGGLER_ACT_FALL_THROUGH_FLOOR) && (2..=4).contains(&o.health)
}

fn eyerok_hand_fighting(o: &Obj) -> bool {
    !matches!(o.action, EYEROK_HAND_ACT_SLEEP | EYEROK_HAND_ACT_DIE) && (2..=4).contains(&o.health)
}

fn bully_fighting(o: &Obj) -> bool {
    !matches!(o.action, BULLY_ACT_INACTIVE | BULLY_ACT_ACTIVATE_AND_FALL | BULLY_ACT_LAVA_DEATH | BULLY_ACT_DEATH_PLANE_DEATH)
}

/// Bowser alive and his key not yet had (the first key is BITDW's, the
/// second BITFS's; `St::keys` counts keys held or used).
fn bowser_fighting(s: &St, o: &Obj) -> bool {
    let key_done = match s.level as u32 {
        LEVEL_BOWSER_1 => s.has_key_1(),
        LEVEL_BOWSER_2 => s.has_key_2(),
        LEVEL_BOWSER_3 => false,
        _ => return false,
    };
    !key_done && o.health > 0 && o.action != BOWSER_ACT_DEAD
}

/// Bowser beaten and waiting for Mario, his key (or the Grand Star) not out
/// yet: BOWSER_ACT_DEAD until `bowser_dead_wait_for_mario` holds (Mario
/// within 700 units and facing him), then his last words, and only then
/// `bowser_spawn_collectable` (bowser.inc.c).
fn bowser_lies_beaten(s: &St, o: &Obj) -> bool {
    let key_done = match s.level as u32 {
        LEVEL_BOWSER_1 => s.has_key_1(),
        LEVEL_BOWSER_2 => s.has_key_2(),
        LEVEL_BOWSER_3 => false,
        _ => return false,
    };
    !key_done && o.action == BOWSER_ACT_DEAD && s.dialog < 0 && !bowser_prize_out(s)
}

fn bowser_prize_out(s: &St) -> bool {
    s.objects().iter().any(|k| matches!(k.bhv_name(), "bhvBowserKey" | "bhvGrandStar"))
}

/// One boss instance in one zone.
struct Fight {
    id: ObjId,
    zone: (u16, u8),
    star: Option<(i16, u8)>,
}

impl Fight {
    fn new(b: &St, o: &Obj, star: Option<(i16, u8)>) -> Fight {
        Fight { id: o.id, zone: b.zone(), star }
    }

    fn get<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        s.find(self.id)
    }

    /// In the zone, the boss loaded, Mario alive, the star not had.
    fn base<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        if s.zone() != self.zone || !s.alive() || self.star.is_some_and(|(c, i)| s.has_star(c, i)) {
            return None;
        }
        self.get(s)
    }

    fn key(&self, kind: &str) -> String {
        format!("{kind} {:?} {}", self.zone, self.id)
    }

    /// The fight after this hit: `after(start's boss)` hits left once this
    /// one lands, times `cycle` frames (0 without the boss in the start).
    fn rest(&self, start: &St, after: impl Fn(&Obj) -> i32, cycle: f64) -> f64 {
        self.get(start).map_or(0.0, |o0| after(o0).max(0) as f64 * cycle)
    }

    /// v1's `hurt_or`, per state: `Err(Done)` where it held (the boss's
    /// health below the start's, or `extra(start's boss, boss)`), `Err(Lost)`
    /// without the boss in the start or in `s` or out of the zone, else the
    /// boss in `s`.
    fn hit<'a>(&self, s: &'a St, start: &St, extra: impl Fn(&Obj, &Obj) -> bool) -> Result<&'a Obj, Eta> {
        let o0 = self.get(start).ok_or(Eta::Lost)?;
        if s.zone() != self.zone {
            return Err(Eta::Lost);
        }
        let o = self.get(s).ok_or(Eta::Lost)?;
        // oHealth is junk (2048) before some bosses initialise it; a drop from
        // there is not a hit.
        let hp_known = (1..=4).contains(&o0.health);
        if (hp_known && o.health < o0.health) || extra(o0, o) {
            return Err(Eta::Done);
        }
        Ok(o)
    }
}

fn yaw_to_vec(yaw: i32) -> (f32, f32) {
    let a = yaw as f32 * std::f32::consts::TAU / 65536.0;
    (a.sin(), a.cos())
}

/// SM64 yaw (0 = +z, 0x4000 = +x) of the direction from `a` to `b`.
fn yaw_between(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 65536.0 / std::f32::consts::TAU) as i32
}

/// Signed difference of two yaws, -0x8000..0x8000.
fn yaw_diff(a: i32, b: i32) -> i32 {
    (a - b + 0x8000).rem_euclid(0x10000) - 0x8000
}

fn offset(p: [f32; 3], yaw: i32, forward: f32, right: f32, up: f32) -> [f32; 3] {
    let (sx, cz) = yaw_to_vec(yaw);
    // `right` is along the perpendicular (cos, -sin); which side it is on
    // screen doesn't matter to its users (dodging, going around).
    [p[0] + forward * sx + right * cz, p[1] + up, p[2] + forward * cz - right * sx]
}

fn in_air(s: &St) -> bool {
    s.action & ACT_FLAG_AIR != 0
}

macro_rules! common {
    () => {
        fn needs_objects(&self) -> bool {
            true
        }
        fn kinship(&self) -> u32 {
            10
        }
    };
}

// ---------------------------------------------------------------------------
// Whomp King.

/// `WhompKing::Pound(id)`: lure him into falling flat (stand in front of
/// him), dodge sideways, get on his back and ground pound it.
struct WhompPound {
    f: Fight,
}

impl WhompPound {
    /// Centre of his back while he lies flat: his collision box (actors/whomp/
    /// collision.inc.c, y 50..430, z -100..-3) scaled 2x and pitched forward.
    fn back(o: &Obj) -> [f32; 3] {
        offset(o.pos, o.yaw, 480.0, 0.0, 200.0)
    }

    fn lying(o: &Obj) -> bool {
        matches!(o.action, WHOMP_LAND | WHOMP_ON_GROUND)
    }

    /// In front of him, within 300: he jumps to slam.
    fn front(o: &Obj) -> [f32; 3] {
        offset(o.pos, o.yaw, 250.0, 0.0, 0.0)
    }

    /// Out of the way of his fall (he covers 100..860 ahead, +-300 wide).
    fn dodge(o: &Obj) -> [f32; 3] {
        offset(o.pos, o.yaw, 400.0, 550.0, 0.0)
    }

    /// Frames to the pound on his back: (dialog,) lure him from in front,
    /// his fall (dodged), onto his back, the pound. His back is where it
    /// will be once he lies flat (he falls forward about his feet).
    fn pound_eta(s: &St, o: &Obj) -> f64 {
        let back = Self::back(o);
        let from = |p: [f32; 3]| frames_for(dist(p, back)) + CLIMB_FRAMES + POUND_FRAMES;
        if Self::lying(o) {
            let on_top = s.pos[1] > back[1] - 30.0 && s.hdist(back) < 350.0;
            if on_top && matches!(s.action, ACT_GROUND_POUND | ACT_GROUND_POUND_LAND) {
                POUND_FALL_FRAMES
            } else if on_top {
                POUND_FRAMES
            } else {
                from(s.pos)
            }
        } else if matches!(o.action, WHOMP_PREPARE_JUMP | WHOMP_JUMP) {
            FALLING_LEFT_FRAMES + frames_for(dist(s.pos, Self::dodge(o))) + from(Self::dodge(o))
        } else {
            let lure = frames_for(dist(s.pos, Self::front(o))) + LURE_FRAMES + FALL_FRAMES + from(Self::front(o));
            if o.action == WHOMP_INIT { DIALOG_FRAMES + lure } else { lure }
        }
    }
}

impl Objective for WhompPound {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "WhompKing::Pound"
    }
    /// v93: the King's star (WF:S1), so off-goal visits gate this directive (`ga.rs`).
    fn target_star(&self) -> Option<(i16, u8)> {
        self.f.star
    }
    fn key(&self) -> String {
        self.f.key("WhompKingPound")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        // With whomphits on, Boss::WhompFast takes the fight from his dialog on.
        self.f.base(s).is_some_and(|o| (1..=3).contains(&o.health) && o.action < WHOMP_DIE && (o.action == WHOMP_INIT || !super::tech::enabled("whomphits")))
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 300 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        // v93 (`20 tried / 0 met` in V011 WF:S1): with whomphits on this directive only
        // owns the approach + DIALOG_114 (`base_criteria`: act 0), and Boss::WhompFast
        // takes the fight once he leaves act 0. Requiring a real hp drop as well put
        // `Done` beyond the 300f horizon, so it never met: `Done` is that hand-off.
        let handoff = super::tech::enabled("whomphits");
        // v94 (`21 tried / 0 met`): the hand-off itself is still past the 300f GA
        // horizon because JP spends 186f in `READING_NPC_DIALOG` plus 248f of
        // `time_stop` before the King leaves act 0. The approach is over the moment
        // his dialog OPENS near him, so credit `Done` there instead.
        if handoff
            && s.in_dialog()
            && let Some(o) = self.f.get(s)
            && o.action == WHOMP_INIT
            && s.dist(o.pos) <= WHOMP_DIALOG_RADIUS + 150.0
        {
            return Eta::Done;
        }
        match self.f.hit(s, start, |o0, o| o.action >= WHOMP_DIE || (handoff && o0.action == WHOMP_INIT && o.action != WHOMP_INIT)) {
            Ok(o) if handoff && o.action == WHOMP_INIT => {
                Eta::Frames(frames_for((s.dist(o.pos) - WHOMP_DIALOG_RADIUS).max(0.0)) + DIALOG_FRAMES)
            }
            // He dies at 0 (whomp.inc.c): health - 1 hits after this one.
            Ok(o) => Eta::Frames(Self::pound_eta(s, o) + self.f.rest(start, |o0| o0.health.clamp(1, 3) - 1, WHOMP_HIT_CYCLE_FRAMES)),
            Err(e) => e,
        }
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let o = self.f.get(s)?;
        Some(if Self::lying(o) {
            Self::back(o)
        } else if matches!(o.action, WHOMP_PREPARE_JUMP | WHOMP_JUMP) {
            Self::dodge(o)
        } else {
            Self::front(o)
        })
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(o) = self.f.get(s) else { return 0 };
        if !Self::lying(o) {
            return 0;
        }
        let back = Self::back(o);
        if s.hdist(back) > 380.0 {
            return 0;
        }
        if in_air(s) {
            // Above his back: ground pound.
            if s.pos[1] > back[1] + 20.0 { Z_TRIG } else { 0 }
        } else {
            // Next to or on him: jump (onto him, or up to pound).
            A_BUTTON
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

/// Big Boo death slide parameters from SM64 decomp (`boo.inc.c:264-303`,
/// `behavior_data.c:2969`): on lethal hit (`oHealth: 1 -> 0`) Big Boo slides at
/// `40.0 u/f` along `gMarioObject->oMoveAngleYaw` (`oWallHitboxRadius = 30.0`)
/// and dies immediately on `OBJ_MOVE_HIT_WALL` (as early as `oTimer = 1`, `-30f`
/// vs open-air `oTimer > 30` = 31 frames!). Shared by all 3 Big Boos
/// (`bhvGhostHuntBigBoo`, `bhvMerryGoRoundBigBoo`, `bhvBalconyBigBoo`) and small Boos.
const BOO_DEATH_SPEED: f32 = 40.0;
const BOO_DEATH_MAX_FRAMES: f64 = 31.0;
const BOO_WALL_RADIUS: f32 = 30.0;
const BOO_WALL_SEARCH_R: f32 = 1280.0;
/// `mem.flags` bit for `BigBooHit`: Big Boo entered lethal `BIG_BOO_HURT` (`hp == 0`).
const BIG_BOO_LETHAL_HIT: u32 = 1 << 0;

/// Nearest static wall face facing a Boo at `pos` within `max_dist`, plus optional
/// corner-bisector normal when a second wall forms an adjacent corner (`hdist2 <= hdist1 + 120`).
fn nearest_boo_wall(zone: (u16, u8), pos: [f32; 3], max_dist: f32) -> Option<(obrrt_core::geo::WallHit, [f32; 2])> {
    obrrt_core::geo::want_static_floors();
    let walls = obrrt_core::geo::static_walls(zone)?;
    let hits = obrrt_core::geo::nearby_walls(&walls, pos, max_dist, -60.0, 260.0);
    let first = *hits.first()?;
    let mut best_n = first.normal;
    if let Some(second) = hits.get(1)
        && second.hdist <= first.hdist + 120.0
    {
        let dot = first.normal[0] * second.normal[0] + first.normal[1] * second.normal[1];
        // Distinct walls forming a corner (neither parallel nor opposite): bisect into the corner
        // so any strike within ±45° hits a wall on frame 1!
        if (-0.6..=0.75).contains(&dot) {
            let sx = first.normal[0] + second.normal[0];
            let sz = first.normal[1] + second.normal[1];
            let sl = sx.hypot(sz);
            if sl > 0.2 {
                best_n = [sx / sl, sz / sl];
            }
        }
    }
    Some((first, best_n))
}

/// Estimated frames (`1.0..=31.0`) for a lethally-hit Boo at `pos` knocked along
/// `travel_yaw` (`oForwardVel = 40 u/f`, `oWallHitboxRadius = 30`) to trigger
/// `OBJ_MOVE_HIT_WALL` instant death (`boo_update_during_death`) against static
/// walls in `zone`. Returns `31.0` when knocked into open air or without static walls.
pub fn boo_wall_cancel_frames(zone: (u16, u8), pos: [f32; 3], travel_yaw: i32) -> f64 {
    obrrt_core::geo::want_static_floors();
    let Some(walls) = obrrt_core::geo::static_walls(zone) else {
        return BOO_DEATH_MAX_FRAMES;
    };
    let hits = obrrt_core::geo::nearby_walls(&walls, pos, BOO_WALL_SEARCH_R, -60.0, 260.0);
    if hits.is_empty() {
        return BOO_DEATH_MAX_FRAMES;
    }
    let rad = (travel_yaw as i16) as f32 * std::f32::consts::TAU / 65536.0;
    let u = [rad.sin(), rad.cos()];
    let mut best = BOO_DEATH_MAX_FRAMES;
    for h in hits {
        let into = -(u[0] * h.normal[0] + u[1] * h.normal[1]);
        if into <= 0.25 {
            continue;
        }
        let sd = ((pos[0] - h.point[0]) * h.normal[0] + (pos[2] - h.point[2]) * h.normal[1]).max(0.0);
        let ray_d = (sd - BOO_WALL_RADIUS).max(0.0) / into;
        if ray_d > BOO_WALL_SEARCH_R {
            continue;
        }
        let hx = pos[0] + ray_d * u[0];
        let hz = pos[2] + ray_d * u[1];
        // Reject glancing rays that pass well outside the sampled wall face.
        if (hx - h.point[0]).hypot(hz - h.point[2]) > 480.0 && sd > 60.0 {
            continue;
        }
        let frames = (ray_d / BOO_DEATH_SPEED).ceil().clamp(1.0, BOO_DEATH_MAX_FRAMES as f32) as f64;
        if frames < best {
            best = frames;
        }
    }
    best
}

/// Best achievable wall-cancel death time (`1.0..=31.0`) from a Boo's current `pos`
/// if knocked straight into the nearest static wall.
pub fn boo_min_wall_frames(zone: (u16, u8), pos: [f32; 3]) -> f64 {
    let Some((w, _)) = nearest_boo_wall(zone, pos, BOO_WALL_SEARCH_R) else {
        return BOO_DEATH_MAX_FRAMES;
    };
    ((w.hdist - BOO_WALL_RADIUS).max(0.0) / BOO_DEATH_SPEED)
        .ceil()
        .clamp(1.0, BOO_DEATH_MAX_FRAMES as f32) as f64
}

// ---------------------------------------------------------------------------
// Big Boo.

/// `BigBoo::Hit(id)`: punch or kick a Big Boo from its side while it's
/// visible.
struct BigBooHit {
    f: Fight,
}

impl Objective for BigBooHit {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "BigBoo::Hit"
    }
    fn key(&self) -> String {
        self.f.key("BigBooHit")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(|o| {
            o.action != BIG_BOO_DEAD
                && !(o.action == BIG_BOO_HURT && o.health <= 1)
                && !waiting_for_minions(s, o)
                // Vertical floor gate in BBH: stops dead 1F -> 3F rollouts targeting Balcony Big Boo through ceilings!
                && (!super::enemies::mansion::in_bbh(s) || (s.pos[1] - o.pos[1]).abs() < 450.0)
        })
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let Some(o0) = self.f.get(start) else {
            return Eta::Lost;
        };
        if s.zone() != self.f.zone {
            return Eta::Lost;
        }
        let lethal_start = o0.health == 1;
        let o = match self.f.get(s) {
            Some(o) => o,
            None => {
                // `bhvBalconyBigBoo` & `bhvMerryGoRoundBigBoo` delete themselves on frame 1 of
                // `big_boo_act_4` right after spawning their star (`boo.inc.c:666`).
                let star_out = s.time_stop != 0 || s.objects().iter().any(crate::star::spawned_star);
                return if lethal_start && ((mem.flags & BIG_BOO_LETHAL_HIT) != 0 || star_out) {
                    Eta::Done
                } else {
                    Eta::Lost
                };
            }
        };
        if o.action == BIG_BOO_DEAD {
            return Eta::Done;
        }
        if lethal_start {
            if o.action == BIG_BOO_HURT && o.health == 0 {
                // Lethal hit landed! Wait for `BIG_BOO_DEAD` (or star-spawn `time_stop != 0`)
                // so a 1-frame `OBJ_MOVE_HIT_WALL` wall-cancel kill finishes 30f earlier than
                // an open-air 31-frame death slide!
                if s.time_stop != 0 || s.objects().iter().any(crate::star::spawned_star) {
                    return Eta::Done;
                }
                mem.flags |= BIG_BOO_LETHAL_HIT;
                let elapsed = mem.f[0];
                mem.f[0] = elapsed + 1.0;
                let wall_rem = boo_wall_cancel_frames(s.zone(), o.pos, o.yaw);
                let timer_rem = (BOO_DEATH_MAX_FRAMES - elapsed).max(1.0);
                return Eta::Frames(wall_rem.min(timer_rem));
            }
        } else {
            let hp_known = (1..=4).contains(&o0.health);
            if (hp_known && o.health < o0.health) || (o.action == BIG_BOO_HURT && o0.action != BIG_BOO_HURT) {
                return Eta::Done;
            }
        }
        if waiting_for_minions(s, o) {
            return Eta::Lost;
        }
        // Tangible only while visible; reward facing-away bait (`|yaw_diff| > 0x4000`) when intangible
        // so Big Boo materializes faster for an instant turn + B jump-kick/dive!
        let facing_away = yaw_diff(s.yaw as i32, yaw_between(s.pos, o.pos)).abs() > 0x4000;
        let wait = if o.interact_type == 0 {
            if facing_away { BOO_INVISIBLE_FRAMES * 0.5 } else { BOO_INVISIBLE_FRAMES }
        } else {
            0.0
        } + if o.action == BIG_BOO_INACTIVE { BOO_ACTIVATE_FRAMES } else { 0.0 };
        // It dies at 0 (boo.inc.c); before activation oHealth isn't set yet
        // (big_boo_act_0 sets 3): v1's hits_left.
        let rest = self.f.rest(start, |o0| if (1..=3).contains(&o0.health) { o0.health - 1 } else { 2 }, BOO_HIT_CYCLE_FRAMES);
        // BBH: the mansion's rooms, doors and the elevator (the merry-go-
        // round's Big Boo is in the basement).
        let to = if super::enemies::mansion::in_bbh(s) {
            super::enemies::mansion::walk_frames(s, o.pos)
        } else {
            frames_for(dist(s.pos, o.pos))
        };
        // Wall-cancel death-frame shaping:
        // - On Hit #3 (`hp == 1`): include predicted post-hit death frames (`1..31f`), smoothly
        //   evaluating Mario's strike yaw `s.yaw` as Mario lines up (`<= 450u`) so lining up
        //   a 1-frame wall-knockback strike drops ETA by up to -30f!
        // - On Hit #2 (`hp == 2`): gently reward pushing/herding Big Boo closer to a wall
        //   so Hit #3 starts right beside the wall for an instant 1-frame cancel.
        let wall_term = if o.health == 1 {
            let min_wf = boo_min_wall_frames(s.zone(), o.pos);
            let d = s.hdist(o.pos);
            if d <= 260.0 {
                boo_wall_cancel_frames(s.zone(), o.pos, s.yaw as i32)
            } else if d <= 450.0 {
                0.5 * boo_wall_cancel_frames(s.zone(), o.pos, s.yaw as i32) + 0.5 * min_wf
            } else {
                min_wf
            }
        } else if o.health == 2 {
            0.35 * boo_min_wall_frames(s.zone(), o.pos)
        } else {
            0.0
        };
        // Explicit Ground Pound ETA penalty during Hit #2 and Hit #3 (`hp in 1..=2`):
        // ACT_GROUND_POUND / ACT_GROUND_POUND_LAND zeroes horizontal velocity and adds ~20f
        // landing lag, whereas pass-through attacks (ACT_CROUCH_SLIDE / ACT_SLIDE_KICK /
        // ACT_JUMP_KICK / ACT_DIVE) keep momentum straight through Big Boo.
        let gp_pen = if (1..=2).contains(&o.health)
            && matches!(s.action, ACT_GROUND_POUND | ACT_GROUND_POUND_LAND)
        {
            30.0
        } else {
            0.0
        };
        Eta::Frames(to + wait + PUNCH_FRAMES + rest + wall_term + gp_pen)
    }
    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        // Prefer zero-knockback pass-through attacks (ACT_CROUCH_SLIDE / ACT_SLIDE_KICK /
        // ACT_JUMP_KICK / ACT_DIVE with forward speed preserved) over high-lag
        // ACT_GROUND_POUND (~18f lag, fv=0) and backward-knockback ACT_MOVE_PUNCHING (fv=-40),
        // especially on Hit #2 / Hit #3 where immediate post-hit traversal to 2F saves 25-30f
        // before time_stop=0x4a!
        let boo = self.f.get(s);
        let final_hit = boo.is_none_or(|o| o.action == BIG_BOO_DEAD || o.health == 0);
        // On Hit #2 completion (`o.action == BIG_BOO_HURT && o.health == 1`), prefer knocking
        // Big Boo toward a nearby wall (`herd_pen = 0`) over knocking it into open air so
        // Hit #3 can trigger an instant 1-frame wall-cancel death!
        let herd_pen = match boo {
            Some(o) if o.action == BIG_BOO_HURT && o.health == 1 && obrrt_core::geo::static_walls(s.zone()).is_some() => {
                (boo_wall_cancel_frames(s.zone(), o.pos, o.yaw) - 1.0).max(0.0) * 0.25
            }
            _ => 0.0,
        };
        let passthrough = matches!(
            s.action,
            ACT_CROUCH_SLIDE
                | ACT_SLIDE_KICK
                | ACT_SLIDE_KICK_SLIDE
                | ACT_JUMP_KICK
                | ACT_DIVE
                | ACT_DIVE_SLIDE
        ) && s.forward_vel >= 12.0;
        if passthrough {
            return herd_pen;
        }
        let base = if matches!(s.action, ACT_GROUND_POUND | ACT_GROUND_POUND_LAND) {
            24.0
        } else if matches!(s.action, ACT_MOVE_PUNCHING | ACT_PUNCHING) || s.forward_vel < 0.0 {
            10.0
        } else {
            ((12.0 - s.forward_vel.max(0.0)).max(0.0) * 0.4) as f64
        };
        (if final_hit { base + 3.0 } else { base }) + herd_pen
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let o = self.f.get(s)?;
        if super::enemies::mansion::in_bbh(s) && s.hdist(o.pos) > 700.0 {
            return Some(super::enemies::mansion::waypoint(s, o.pos, 600.0));
        }
        // When intangible and close, briefly face away to bait Boo solid; once solid, attack straight in!
        if o.interact_type == 0 && s.hdist(o.pos) < 350.0 {
            let away_yaw = yaw_between(o.pos, s.pos);
            return Some(offset(s.pos, away_yaw, 250.0, 0.0, 0.0));
        }
        // Wall-cancel staging on Hit #2 / Hit #3 (`hp in 1..=2`): approach from the open side
        // opposite the nearest static wall / corner (`+220u` along wall normal) so Mario's strike
        // yaw (`s.yaw`) knocks Big Boo straight into the wall for a 1-frame instant death!
        if (1..=2).contains(&o.health)
            && let Some((w, n)) = nearest_boo_wall(s.zone(), o.pos, 900.0)
            && w.hdist <= 900.0
        {
            let d = s.hdist(o.pos);
            let open_side = (s.pos[0] - o.pos[0]) * n[0] + (s.pos[2] - o.pos[2]) * n[1];
            if d > 260.0 || (open_side < 40.0 && d > 170.0) {
                return Some([o.pos[0] + 220.0 * n[0], o.pos[1], o.pos[2] + 220.0 * n[1]]);
            }
            return Some(o.pos);
        }
        if s.hdist(o.pos) > 260.0 { Some(offset(o.pos, o.yaw, 0.0, 220.0, 0.0)) } else { Some(o.pos) }
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(o) = self.f.get(s) else {
            return 0;
        };
        if o.interact_type == 0 {
            return 0;
        }
        let d = s.hdist(o.pos);
        // Zero-knockback pass-through: on grounded high-speed approach (d <= 320u, fv >= 12),
        // prefer Z (ACT_CROUCH_SLIDE) or Z+B (ACT_SLIDE_KICK) over punching/ground-pounding!
        if !in_air(s) && d <= 320.0 && (s.pos[1] - o.pos[1]).abs() < 220.0 && s.forward_vel >= 12.0 {
            if matches!(s.action, ACT_CROUCH_SLIDE | ACT_SLIDE_KICK | ACT_SLIDE_KICK_SLIDE | ACT_DIVE_SLIDE) {
                return 0;
            }
            return if o.health <= 1 || s.forward_vel >= 24.0 {
                Z_TRIG
            } else {
                Z_TRIG | B_BUTTON
            };
        }
        if d < 280.0 { B_BUTTON } else { 0 }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

/// BBH 2F balcony waypoints (v93 measured: hit 3 at f31,007, the scripted 32f
/// death flight `f31,007..31,039`, then the 118f star-spawn freeze; the star
/// spawns on the 2F balcony `(1327, 879, 446)`).
#[cfg(test)]
const BBH_STAIR_BASE: [f32; 3] = [1327.0, 300.0, 900.0];
const BBH_2F_BALCONY: [f32; 3] = [1327.0, 879.0, 446.0];
/// Balcony floor height: reaching `y >= 800` near it is the climb goal.
const BBH_2F_Y: f32 = 800.0;
/// Horizontal reach at the balcony counted as arrived.
const BBH_2F_REACH: f32 = 500.0;
/// v97: 1F launch point of the pre-freeze Double Jump / wall-kick climb to 2F
/// (`REPORT_v96_jp_bbh_climb2f.md`: the stairs cost `1,225u / 32f`; every
/// airborne frame started before the `f31,039` star-spawn freeze saves a frame).
const BBH_DJ_LAUNCH: [f32; 3] = [1394.0, 0.0, 975.0];
/// Wall the DJ kicks off on the way up to the balcony.
const BBH_DJ_WALL: [f32; 3] = [1588.0, 467.0, 660.0];
/// Below this height Mario is on / just above the 1F floor (steering + path
/// shape only; v99: it no longer counts as "launched", a plain single JUMP
/// clears it).
const BBH_LAUNCH_Y: f32 = 100.0;
/// v99: `mem.flags` bit of `BBH::Climb2FDuringFlight`: the star-spawn freeze
/// (`time_stop != 0`) has been seen in this rollout.
const BBH_MEM_FROZE: u32 = 1 << 0;
/// Horizontal reach around the launch point / wall within which a
/// `DOUBLE_JUMP` / `AIR_HIT_WALL` / `WALL_KICK_AIR` counts as the climb.
const BBH_LAUNCH_REACH: f32 = 450.0;
const ACT_DOUBLE_JUMP: u32 = 0x0300_0881;
const ACT_WALL_KICK_AIR: u32 = 0x0300_0886;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;

/// `BBH::Climb2FDuringFlight`: while the ghost-hunt Big Boo is in its lethal
/// death flight (Hit #3, `oHealth == 0` / `BIG_BOO_HURT` lethal /
/// `BIG_BOO_DEAD`) in BBH 1F, climb the mansion stairs to the 2F balcony where
/// its star spawns: 1F -> stair base `(1327, 300, 900)` -> balcony
/// `(1327, 879, 446)`. `Done` at `y >= 800` near the balcony.
///
/// v97: steers the pre-freeze Double Jump / wall-kick climb instead (1F
/// launch `(1394, 0, 975)` -> wall `(1588, 467, 660)` -> balcony). When the
/// star-spawn freeze (`time_stop != 0`) hits, or the Boo is gone / its star
/// spawned, it is `Done` only if Mario is on the balcony or already launched
/// ([`Self::launched`]); frozen on the 1F floor it is `Lost` (v96 counted that
/// as `Done`, rewarding cells that never left 1F).
///
/// v99 (`REPORT_v97_jp_bbh_prefreeze_dj.md`, ~85% fake `Done` in v97): the
/// freeze is checked BEFORE the balcony, and once a rollout has seen the freeze
/// end (`mem.flags & BBH_MEM_FROZE`) it is `Lost`, so the normal post-freeze
/// balcony arrival no longer counts. `launched` no longer accepts `y >= 100`
/// (a plain single JUMP); only `DOUBLE_JUMP` / `AIR_HIT_WALL` / `WALL_KICK_AIR`
/// near the launch point / kick wall, or the balcony itself, at the freeze.
struct BbhClimb2FDuringFlight {
    f: Fight,
}

impl BbhClimb2FDuringFlight {
    /// The ghost-hunt Big Boo in its lethal hit / death flight (boo.inc.c:
    /// `big_boo_act_3` at `oHealth == 0`, then `big_boo_act_4`).
    fn dying(o: &Obj) -> bool {
        o.bhv_name() == "bhvGhostHuntBigBoo"
            && (o.health == 0 || o.action == BIG_BOO_DEAD || (o.action == BIG_BOO_HURT && o.health <= 1))
    }

    /// L4A1 (BBH 1F), where the stairs to the 2F balcony are.
    fn in_bbh(s: &St) -> bool {
        s.level == 4 && s.area == 1
    }

    fn at_balcony(s: &St) -> bool {
        s.pos[1] >= BBH_2F_Y && s.hdist(BBH_2F_BALCONY) <= BBH_2F_REACH
    }

    /// Already on the way up: in a `DOUBLE_JUMP` / `AIR_HIT_WALL` /
    /// `WALL_KICK_AIR` near the launch point or the kick wall. v99: height alone
    /// (`y >= 100`, a single JUMP over the step) no longer counts.
    fn launched(s: &St) -> bool {
        matches!(s.action, ACT_DOUBLE_JUMP | ACT_AIR_HIT_WALL | ACT_WALL_KICK_AIR)
            && (s.hdist(BBH_DJ_LAUNCH) <= BBH_LAUNCH_REACH || s.hdist(BBH_DJ_WALL) <= BBH_LAUNCH_REACH)
    }

    /// Remaining path length to the balcony: 1F -> DJ launch -> kick wall ->
    /// balcony while on the 1F floor; via the wall while below it; straight to
    /// the balcony above the wall height.
    fn path(s: &St) -> f32 {
        if s.pos[1] < BBH_LAUNCH_Y && !Self::launched(s) {
            dist(s.pos, BBH_DJ_LAUNCH) + dist(BBH_DJ_LAUNCH, BBH_DJ_WALL) + dist(BBH_DJ_WALL, BBH_2F_BALCONY)
        } else if s.pos[1] < BBH_DJ_WALL[1] {
            dist(s.pos, BBH_DJ_WALL) + dist(BBH_DJ_WALL, BBH_2F_BALCONY)
        } else {
            dist(s.pos, BBH_2F_BALCONY)
        }
    }

    /// Outcome when the climb window closes (star-spawn freeze, or Boo gone /
    /// star spawned): `Done` only if on the balcony or already launched.
    fn closed(s: &St) -> Eta {
        if Self::at_balcony(s) || Self::launched(s) { Eta::Done } else { Eta::Lost }
    }
}

impl Objective for BbhClimb2FDuringFlight {
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "BBH::Climb2FDuringFlight"
    }
    /// BBH's Star #1, so off-goal visits gate this directive (`ga.rs`).
    fn target_star(&self) -> Option<(i16, u8)> {
        self.f.star
    }
    fn key(&self) -> String {
        self.f.key("BBHClimb2FDuringFlight")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::in_bbh(s)
            && s.pos[1] < BBH_2F_Y
            && self.f.base(s).is_some_and(Self::dying)
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let Some(o0) = self.f.get(start) else {
            return Eta::Lost;
        };
        if !Self::dying(o0) {
            return Eta::Lost;
        }
        if s.zone() != self.f.zone {
            return Eta::Lost;
        }
        // v99: the freeze decides FIRST. Frozen (Mario cannot move): `Done` only
        // when already DJ / wall-kicking near the climb or on the balcony.
        if s.time_stop != 0 {
            mem.flags |= BBH_MEM_FROZE;
            return Self::closed(s);
        }
        // The freeze has come and gone without a `Done`: whatever happens next
        // (the normal post-freeze climb to the balcony) saves nothing.
        if mem.flags & BBH_MEM_FROZE != 0 {
            return Eta::Lost;
        }
        // Star out but not (yet) frozen: the climb window is closing now.
        if s.objects().iter().any(crate::star::spawned_star) {
            return Self::closed(s);
        }
        // Pre-freeze: reaching the balcony before the star spawns is the win.
        if Self::at_balcony(s) {
            return Eta::Done;
        }
        if self.f.get(s).is_none() {
            return Eta::Lost;
        }
        Eta::Frames(frames_for(Self::path(s)))
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(if s.pos[1] < BBH_LAUNCH_Y && !Self::launched(s) && s.hdist(BBH_DJ_LAUNCH) > 120.0 {
            BBH_DJ_LAUNCH
        } else if s.pos[1] < BBH_DJ_WALL[1] {
            BBH_DJ_WALL
        } else {
            BBH_2F_BALCONY
        })
    }
    /// Jump at the launch point (first press: `JUMP`; the engine's double/
    /// wall-kick timing comes from the GA).
    fn steer_button(&self, s: &St) -> u16 {
        if s.pos[1] < BBH_LAUNCH_Y && s.hdist(BBH_DJ_LAUNCH) <= 120.0 { A_BUTTON } else { 0 }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

// ---------------------------------------------------------------------------
// Wiggler.

/// `Wiggler::Stomp(id)`: jump on Wiggler's head (3 times in all).
struct WigglerStomp {
    f: Fight,
}

impl Objective for WigglerStomp {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Wiggler::Stomp"
    }
    fn key(&self) -> String {
        self.f.key("WigglerStomp")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(wiggler_fighting)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 6, horizon: 200 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        let stomped = |o0: &Obj, o: &Obj| o.action == WIGGLER_ACT_JUMPED_ON && o0.action != WIGGLER_ACT_JUMPED_ON;
        let o = match self.f.hit(s, start, stomped) {
            Ok(o) => o,
            Err(e) => return e,
        };
        let land = if s.pos[1] > o.pos[1] + 50.0 { STOMP_FALL_FRAMES } else { STOMP_JUMP_FRAMES };
        // He shrinks at 1 (`--oHealth == 1`, wiggler.inc.c): health - 1
        // stomps in all, one fewer mid-squish (v1), minus this one.
        let after = |o0: &Obj| o0.health - 1 - (o0.action == WIGGLER_ACT_JUMPED_ON) as i32 - 1;
        Eta::Frames(frames_for(s.hdist(o.pos)) + land + self.f.rest(start, after, WIGGLER_HIT_CYCLE_FRAMES))
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Above his head: the default steering jumps toward it.
        self.f.get(s).map(|o| [o.pos[0], o.pos[1] + 200.0, o.pos[2]])
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

// ---------------------------------------------------------------------------
// Eyerok.

/// `Eyerok::PunchEye(hand)`: punch an Eyerok hand's open eye from in front.
struct EyerokPunchEye {
    f: Fight,
}

impl Objective for EyerokPunchEye {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Eyerok::PunchEye"
    }
    fn key(&self) -> String {
        self.f.key("EyerokPunchEye")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(eyerok_hand_fighting)
            && !s.objects().iter().any(|ob| ob.bhv_name() == "bhvEyerokBoss" && ob.action < 3)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 300 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        let died = |o0: &Obj, o: &Obj| o.action == EYEROK_HAND_ACT_DIE && o0.action != EYEROK_HAND_ACT_DIE;
        let o = match self.f.hit(s, start, died) {
            Ok(o) => o,
            Err(e) => return e,
        };
        let eye = if o.action == EYEROK_HAND_ACT_SHOW_EYE { 0.0 } else { EYE_WAIT_FRAMES };
        // A hand dies when `--oHealth >= 2` fails (eyerok.inc.c): health - 1
        // punches in all, minus this one.
        let rest = self.f.rest(start, |o0| o0.health - 2, EYEROK_HIT_CYCLE_FRAMES);
        Eta::Frames(frames_for(dist(s.pos, offset(o.pos, o.yaw, 200.0, 0.0, 0.0))) + eye + PUNCH_FRAMES + rest)
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let o = self.f.get(s)?;
        let front = offset(o.pos, o.yaw, 220.0, 0.0, 0.0);
        if o.action == EYEROK_HAND_ACT_SHOW_EYE && s.hdist(front) < 150.0 { Some(o.pos) } else { Some(front) }
    }
    fn steer_button(&self, s: &St) -> u16 {
        match self.f.get(s) {
            Some(o) if o.action == EYEROK_HAND_ACT_SHOW_EYE && s.hdist(o.pos) < 300.0 => B_BUTTON,
            _ => 0,
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

/// `Eyerok::Wake(boss)`: come within 500 of the sleeping Eyerok to start the
/// fight (eyerok.inc.c `eyerok_boss_act_sleep`).
struct EyerokWake {
    f: Fight,
}

impl Objective for EyerokWake {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Eyerok::Wake"
    }
    fn key(&self) -> String {
        self.f.key("EyerokWake")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        25.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(|o| matches!(o.action, EYEROK_BOSS_ACT_SLEEP | EYEROK_BOSS_ACT_WAKE_UP))
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 200 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.f.zone {
            return Eta::Lost;
        }
        let Some(o) = self.f.get(s) else { return Eta::Lost };
        // Done only at the intro dialog: awake (WAKE_UP) is not enough, the boss then waits for Mario to stand
        // still (mario_ready_to_speak) and t1's step 712 woke him 151 times without one punch attempt after.
        if !matches!(o.action, EYEROK_BOSS_ACT_SLEEP | EYEROK_BOSS_ACT_WAKE_UP) || s.in_dialog() {
            return Eta::Done;
        }
        if o.action == EYEROK_BOSS_ACT_WAKE_UP {
            // Stand still: grounded and slow.
            let still = !s.action_has(ACT_FLAG_AIR) && s.forward_vel.abs() < 1.0;
            return Eta::Frames(if still { 6.0 } else { 20.0 + s.forward_vel.abs() as f64 });
        }
        Eta::Frames(frames_for((dist(s.pos, o.pos) - EYEROK_WAKE_RADIUS).max(0.0)) + WAKE_FRAMES)
    }
    fn success_value(&self) -> f64 {
        2.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Awake: stay where Mario is (stand still for the dialog).
        self.f.get(s).map(|o| if o.action == EYEROK_BOSS_ACT_WAKE_UP { s.pos } else { o.pos })
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

// ---------------------------------------------------------------------------
// Big Bullies.

/// `BigBully::PushOff(id)`: knock a Big Bully (or the Big Chill Bully) off
/// its platform into the lava / water. Pushes away from its home.
struct BullyPushOff {
    f: Fight,
    transfer: bool,
}

impl BullyPushOff {
    const CONTACT: f32 = 50.0 + 115.0; // Mario and Big Chill Bully hitbox radii

    // transfer_bully_speed uses the component along the line of centers.
    // 53 * v / radius beats the attack's 3392 / radius only above 64.
    fn can_transfer(s: &St, o: &Obj) -> bool {
        if o.bhv_name() != "bhvBigChillBully" || !matches!(o.action, 0 | 1)
            || s.forward_vel <= 64.0 || s.hdist(o.pos) > 2200.0
            || s.invinc_timer != 0 || s.action & ACT_FLAG_INVULNERABLE != 0
        {
            return false;
        }
        let d = s.hdist(o.pos);
        // At overlap the interaction runs before this frame's movement.
        if d <= Self::CONTACT && s.action & ACT_FLAG_ATTACKING != 0 {
            return false;
        }
        let (dx, dz) = yaw_to_vec(s.yaw as i32);
        let closing = s.forward_vel * ((o.pos[0] - s.pos[0]) * dx + (o.pos[2] - s.pos[2]) * dz) / d.max(1.0);
        // determine_interaction treats a descending hit from above as an attack.
        let falling = in_air(s) && s.vel[1] < 0.0 && s.pos[1] > o.pos[1];
        closing > 64.0 && !(falling && d <= Self::CONTACT + closing)
    }

    fn transfer_pad(s: &St, o: &Obj, mut pad: GamePad) -> GamePad {
        if !Self::can_transfer(s, o) {
            return pad;
        }
        // Leave the stick free to control the impact normal. At speed even
        // crouch slide and slide kick slide attack without B. Use A to roll
        // out or jump just before contact, while still low and ascending.
        pad.button &= !(A_BUTTON | B_BUTTON | Z_TRIG);
        let can_exit = match s.action {
            ACT_DIVE_SLIDE | ACT_SLIDE_KICK_SLIDE => true,
            ACT_BUTT_SLIDE => s.action_timer == 5,
            _ => false,
        };
        let d = s.hdist(o.pos);
        if can_exit && d > Self::CONTACT && d <= Self::CONTACT + 2.0 * s.forward_vel {
            pad.button |= A_BUTTON;
        }
        pad
    }

    /// Unit vector (x, z) to push along: away from home, or (near home) away
    /// from Mario.
    fn push_dir(s: &St, o: &Obj) -> (f32, f32) {
        let (mut dx, mut dz) = (o.pos[0] - o.home[0], o.pos[2] - o.home[2]);
        if dx.hypot(dz) < 60.0 {
            (dx, dz) = (o.pos[0] - s.pos[0], o.pos[2] - s.pos[2]);
        }
        let n = dx.hypot(dz).max(1e-3);
        (dx / n, dz / n)
    }

    fn pushed(o: &Obj) -> f64 {
        let h = (o.pos[0] - o.home[0]).hypot(o.pos[2] - o.home[2]) as f64;
        h + (o.home[1] - o.pos[1]).max(0.0) as f64 * 3.0
    }
}

impl Objective for BullyPushOff {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "BigBully::PushOff"
    }
    fn key(&self) -> String {
        self.f.key(if self.transfer { "BigBullyTransfer" } else { "BigBullyPushOff" })
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(|o| bully_fighting(o) && (!self.transfer || Self::can_transfer(s, o)))
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let id = self.f.id;
        self.transfer.then(|| PadOverlay::new(move |traj, _, pad| {
            let Some(s) = traj.last() else { return pad };
            let Some(o) = s.find(id) else { return pad };
            Self::transfer_pad(s, o, pad)
        }))
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 300 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        // Lava/death-plane death, seen while it is still in the state (both
        // last at least a frame before it is deleted: obj_lava_death shrinks
        // it first, the death-plane act deactivates it on its next update,
        // bully.inc.c), or its star. A frame without it (objects not read,
        // or not in the list) is not a defeat.
        if self.f.star.is_some_and(|(c, i)| s.has_star(c, i)) {
            return Eta::Done;
        }
        if s.zone() != self.f.zone {
            return Eta::Lost;
        }
        let Some(o) = self.f.get(s) else { return Eta::Lost };
        if matches!(o.action, BULLY_ACT_LAVA_DEATH | BULLY_ACT_DEATH_PLANE_DEATH) {
            return Eta::Done;
        }
        let push_left = (BIG_BULLY_EDGE - Self::pushed(o)).max(0.0) / PUSH_PACE;
        Eta::Frames(frames_for(dist(s.pos, o.pos)) + push_left + BULLY_DEATH_FRAMES)
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let o = self.f.get(s)?;
        if self.transfer && Self::can_transfer(s, o) {
            return Some(o.pos);
        }
        let (ux, uz) = Self::push_dir(s, o);
        let rel = (s.pos[0] - o.pos[0], s.pos[2] - o.pos[2]);
        let along = rel.0 * ux + rel.1 * uz;
        let side = rel.0 * uz - rel.1 * ux;
        let at = |a: f32, p: f32| [o.pos[0] + ux * a + uz * p, o.pos[1], o.pos[2] + uz * a - ux * p];
        Some(if along > -80.0 {
            // On the wrong side: go around him.
            at(-280.0, if side >= 0.0 { 300.0 } else { -300.0 })
        } else if s.hdist(o.pos) > 280.0 {
            at(-200.0, 0.0)
        } else {
            // Behind him: run through him, toward the edge.
            at(300.0, 0.0)
        })
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(o) = self.f.get(s) else { return 0 };
        if self.transfer && Self::can_transfer(s, o) {
            return 0;
        }
        let (ux, uz) = Self::push_dir(s, o);
        let along = (s.pos[0] - o.pos[0]) * ux + (s.pos[2] - o.pos[2]) * uz;
        // Punch (or dive, at speed) into him from behind.
        if along < -50.0 && s.hdist(o.pos) < 230.0 { B_BUTTON } else { 0 }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
    common!();
}

// ---------------------------------------------------------------------------
// Bowser.

fn holding_bowser(s: &St) -> bool {
    matches!(s.action, ACT_PICKING_UP_BOWSER | ACT_HOLDING_BOWSER)
}

/// Whether Mario lost health or entered an invulnerable damage/knockback action
/// during a Bowser attempt.
fn bowser_damaged(s: &St, start: &St) -> bool {
    s.health < start.health || (s.action & ACT_FLAG_INVULNERABLE) != 0
}

/// Bowser's tail anchor (bhvBowserTailAnchor) nearest him, else a point
/// behind him.
fn bowser_tail(s: &St, o: &Obj) -> [f32; 3] {
    s.objects()
        .iter()
        .filter(|t| t.bhv_name() == "bhvBowserTailAnchor")
        .map(|t| t.pos)
        .filter(|p| dist(*p, o.pos) < 700.0)
        .min_by(|a, b| dist(*a, o.pos).total_cmp(&dist(*b, o.pos)))
        .unwrap_or_else(|| o.behind(300.0))
}

/// Whether Mario is behind Bowser (on his tail's side).
fn behind_bowser(s: &St, o: &Obj) -> bool {
    let (fx, fz) = yaw_to_vec(o.yaw);
    (s.pos[0] - o.pos[0]) * fx + (s.pos[2] - o.pos[2]) * fz < -100.0
}

/// Action-aware steering to grab Bowser's tail:
/// - Stay near arena center during Bowser 2's lava platform tilt.
/// - Widen to ±420u only when Bowser is actively charging or breathing fire
///   with Mario in front (`along > 0`).
/// - Otherwise hug a tight tangent just outside the 137u body hurtbox so
///   walking (32 u/f) out-turns HP-3 Bowser's 0x400/f turn rate (`R < 326u`):
///   `along > 80` -> `(-40, ±240)` (`R = 243u`),
///   `-150 < along <= 80` -> `(-280, ±160)` (`R = 322u`),
///   `along <= -150` -> `bowser_tail`.
fn bowser_grab_target(s: &St, o: &Obj) -> [f32; 3] {
    if o.action == BOWSER_ACT_TILT_LAVA_PLATFORM {
        return [0.0, o.pos[1], 0.0];
    }
    let (fx, fz) = yaw_to_vec(o.yaw);
    let dx = s.pos[0] - o.pos[0];
    let dz = s.pos[2] - o.pos[2];
    let along = dx * fx + dz * fz;
    let side = dx * fz - dz * fx;
    let sgn = if side >= 0.0 { 1.0 } else { -1.0 };
    let wide_hazard = matches!(
        o.action,
        BOWSER_ACT_CHARGE_MARIO
            | BOWSER_ACT_SPIT_FIRE_INTO_SKY
            | BOWSER_ACT_BREATH_FIRE
            | BOWSER_ACT_SPIT_FIRE_ONTO_FLOOR
    );
    if wide_hazard && along > 0.0 {
        return offset(o.pos, o.yaw, along.clamp(0.0, 200.0), sgn * 420.0, 0.0);
    }
    if along > 80.0 {
        // Tight forward-shifted tangent cleanly outside the 137u body hurtbox
        // (R = 316.9u < 326u out-turns HP-3 Bowser while clearing walking B3's chest hitlessly).
        offset(o.pos, o.yaw, 35.0, sgn * 315.0, 0.0)
    } else if along > -150.0 {
        // Curve smoothly behind his side toward the tail (R = 325u).
        offset(o.pos, o.yaw, -260.0, sgn * 195.0, 0.0)
    } else {
        bowser_tail(s, o)
    }
}

/// Action-aware button hint while approaching Bowser's tail:
/// - `0` during lava tilt / teleport.
/// - `A_BUTTON` jump hint on jump slam (`o.pos[1] > s.pos[1] + 20 && hdist < 900`)
///   or B3 shockwave (`bhvBowserShockWave`).
/// - `B_BUTTON` grab only when behind Bowser on his tail (`hdist < 170 && yaw_diff < 0x5000`).
fn bowser_grab_button(s: &St, o: &Obj) -> u16 {
    if matches!(o.action, BOWSER_ACT_TILT_LAVA_PLATFORM | BOWSER_ACT_TELEPORT) {
        return 0;
    }
    if !in_air(s) {
        let jump_slam = o.pos[1] > s.pos[1] + 20.0
            && s.hdist(o.pos) < 900.0
            && (matches!(o.action, BOWSER_ACT_BIG_JUMP | BOWSER_ACT_QUICK_JUMP)
                || (s.level as u32 == LEVEL_BOWSER_1 && !matches!(o.action, BOWSER_ACT_THROWN | BOWSER_ACT_HIT_MINE)));
        let shockwave = s.objects().iter().any(|w| w.bhv_name() == "bhvBowserShockWave");
        if jump_slam || shockwave {
            return A_BUTTON;
        }
    }
    let tail = bowser_tail(s, o);
    // Facing his way (mario_check_object_grab: within 0x5555) and behind him on the tail.
    if behind_bowser(s, o) && s.hdist(tail) < 170.0 && yaw_diff(s.yaw as i32, o.yaw).abs() < 0x5000 {
        B_BUTTON
    } else {
        0
    }
}

/// Continuous hurtbox-repelling ETA to holding Bowser's tail:
/// angular arc around Bowser + radial tail distance (240..280u orbit) + hurtbox
/// penalty when `!behind_bowser && hdist < 215` (`(215 - hdist) * 0.30`) +
/// fire-cone penalty (`+25.0`) during `BREATH_FIRE` / `SPIT_FIRE_ONTO_FLOOR`.
/// During `BOWSER_ACT_TILT_LAVA_PLATFORM`, keeps ETA monotonic toward arena center
/// so the GA survives the tilt instead of stalling on pre-tilt frames.
fn bowser_grab_eta(s: &St, o: &Obj) -> f64 {
    if o.action == BOWSER_ACT_TILT_LAVA_PLATFORM {
        let d_center = s.hdist([0.0, o.pos[1], 0.0]);
        // Keep ETA below starting approach (~65f) while Mario retreats to center,
        // yet above post-tilt close-in approach (~38->0f) so the GA never cuts mid-tilt!
        return frames_for(d_center) * 0.35 + 48.0;
    }
    let tail = bowser_tail(s, o);
    let hdist_b = s.hdist(o.pos);
    let r_tail = (tail[0] - o.pos[0]).hypot(tail[2] - o.pos[2]).clamp(240.0, 280.0);
    let to_mario = yaw_between(o.pos, s.pos);
    let tail_yaw = yaw_between(o.pos, tail);
    let ang = if hdist_b > 1.0 {
        yaw_diff(to_mario, tail_yaw).abs() as f64 * std::f64::consts::PI / 32768.0
    } else {
        std::f64::consts::PI
    };
    let arc = frames_for((ang * r_tail as f64) as f32);
    let radial = frames_for((hdist_b - r_tail).abs().hypot(s.pos[1] - tail[1]));
    let hurtbox = if !behind_bowser(s, o) && hdist_b < 245.0 {
        (245.0 - hdist_b) as f64 * 0.40
    } else {
        0.0
    };
    let fire_cone = if matches!(o.action, BOWSER_ACT_BREATH_FIRE | BOWSER_ACT_SPIT_FIRE_ONTO_FLOOR)
        && hdist_b < 1400.0
        && (hdist_b <= 1.0 || yaw_diff(to_mario, o.yaw).abs() < 0x2800)
    {
        25.0
    } else {
        0.0
    };
    arc + radial + hurtbox + fire_cone + TAIL_GRAB_FRAMES
}

/// `Bowser::GrabTail(id)`: get behind Bowser and grab his tail (B).
struct BowserGrabTail {
    f: Fight,
}

impl Objective for BowserGrabTail {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Bowser::GrabTail"
    }
    fn key(&self) -> String {
        self.f.key("BowserGrabTail")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        20.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        !s.holding && self.f.base(s).is_some_and(|o| bowser_fighting(s, o))
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        let horizon = if self.f.zone.0 == LEVEL_BOWSER_2 as u16 { 380 } else { 300 };
        Some(GaBudget { population: 24, generations: 7, horizon })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let damaged = bowser_damaged(s, start) || (mem.flags & TOOK_DAMAGE) != 0;
        if damaged {
            mem.flags |= TOOK_DAMAGE;
        }
        // Picking him up always ends in holding him (act_picking_up_bowser).
        if holding_bowser(s) {
            return Eta::Done;
        }
        if s.zone() != self.f.zone {
            return Eta::Lost;
        }
        // v1 ranked by his health too (bowser_heuristic): the throws after
        // the one this grab leads to. Penalize eating a hit from Bowser so
        // Mario flanks cleanly instead of walking through him on i-frames.
        let rest = self.f.rest(start, |o0| o0.health - 1, BOWSER_HIT_CYCLE_FRAMES);
        let dmg_pen = if damaged { BOWSER_DAMAGE_PENALTY } else { 0.0 };
        self.f.get(s).map_or(Eta::Lost, |o| {
            let base = if s.level as u32 == LEVEL_BOWSER_2 {
                if o.action == BOWSER_ACT_TILT_LAVA_PLATFORM {
                    mem.flags |= SEEN_TILT;
                    // Strictly below pre-tilt (+65 -> ~87f) and strictly above post-tilt
                    // approach (~74 -> 0f), so the GA survives tilt and immediately closes in!
                    frames_for(s.hdist([0.0, o.pos[1], 0.0])) * 0.35 + 78.0
                } else {
                    // Before Bowser 2's platform tilt, add +65f so pre-tilt proximity (~87f)
                    // never masks surviving the tilt (~78f) or closing in post-tilt (74->0f)!
                    let pre_tilt = if mem.flags & SEEN_TILT == 0 { 65.0 } else { 0.0 };
                    bowser_grab_eta(s, o) + pre_tilt
                }
            } else {
                bowser_grab_eta(s, o)
            };
            Eta::Frames(base + rest + dmg_pen)
        })
    }
    fn done_frames(&self, s: &St, mem: &Mem) -> f64 {
        if (mem.flags & TOOK_DAMAGE) != 0 || (s.action & ACT_FLAG_INVULNERABLE) != 0 {
            BOWSER_DAMAGE_PENALTY
        } else {
            0.0
        }
    }
    fn success_value(&self) -> f64 {
        3.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.f.get(s).map(|o| bowser_grab_target(s, o))
    }
    fn steer_button(&self, s: &St) -> u16 {
        self.f.get(s).map_or(0, |o| bowser_grab_button(s, o))
    }
    fn exists_in(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(|o| bowser_fighting(s, o))
    }
    common!();
}

/// `Bowser::Defeated(id)`: he lies beaten; run up to him, facing him. The
/// game waits for that (`bowser_dead_wait_for_mario`: within 700 units,
/// Mario's yaw more than 0x6000 from Bowser's angle to Mario) before his
/// last words (`Dialog::Read`) and the key. Met when the dialog opens or the
/// key is out.
struct BowserDefeated {
    f: Fight,
}

impl BowserDefeated {
    /// Target standing spot to trigger `bowser_dead_wait_for_mario`:
    /// - Bowser 3: 560u from Bowser toward `(0, y, 0)` (clamped to `(0, y, 0)`
    ///   if `hypot <= 580`), so Mario unlocks directly beneath the `(0, 507, 0)`
    ///   Grand Star.
    /// - Bowser 1 / 2: 260u outside Bowser toward Mario (outside `r=100`
    ///   collision, right next to where `bhvBowserKey` drops straight down).
    fn trigger_pos(s: &St, o: &Obj) -> [f32; 3] {
        if s.level as u32 == LEVEL_BOWSER_3 {
            let (dx, dz) = (-o.pos[0], -o.pos[2]);
            let d = dx.hypot(dz);
            if d <= 580.0 {
                [0.0, o.pos[1], 0.0]
            } else {
                [o.pos[0] + dx / d * 560.0, o.pos[1], o.pos[2] + dz / d * 560.0]
            }
        } else {
            let (dx, dz) = (s.pos[0] - o.pos[0], s.pos[2] - o.pos[2]);
            let d = dx.hypot(dz);
            if d > 1.0 {
                [o.pos[0] + dx / d * 260.0, o.pos[1], o.pos[2] + dz / d * 260.0]
            } else {
                offset(o.pos, o.yaw, 260.0, 0.0, 0.0)
            }
        }
    }
}

impl Objective for BowserDefeated {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::EndOnly
    }
    fn kind(&self) -> &'static str {
        "Bowser::Defeated"
    }
    fn key(&self) -> String {
        self.f.key("BowserDefeated")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.controllable() && self.exists_in(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 300 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.f.zone || !s.alive() {
            return Eta::Lost;
        }
        if s.dialog >= 0 || bowser_prize_out(s) {
            return Eta::Done;
        }
        let Some(o) = self.f.get(s) else { return Eta::Lost };
        let trig = Self::trigger_pos(s, o);
        let d_trig = frames_for(dist(s.pos, trig));
        let face_err = yaw_diff(s.yaw as i32, yaw_between(s.pos, o.pos)).abs() as f64;
        let face_pen = (face_err / 32768.0) * 6.0;
        let air_pen = if in_air(s) { 8.0 } else { 0.0 };
        Eta::Frames(d_trig + face_pen + air_pen + 4.0)
    }
    fn success_value(&self) -> f64 {
        15.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let o = self.f.get(s)?;
        let trig = Self::trigger_pos(s, o);
        let at_trig = s.hdist(trig) <= 100.0 || (dist(trig, o.pos) < 180.0 && s.hdist(o.pos) <= 220.0);
        if !at_trig {
            Some(trig)
        } else if yaw_diff(s.yaw as i32, yaw_between(s.pos, o.pos)).abs() > 0x1800 {
            // At trigger_pos: turn to face Bowser.
            Some(o.pos)
        } else {
            // Facing Bowser at trigger_pos: stop so `mario_ready_to_speak()` triggers immediately.
            Some(s.pos)
        }
    }
    fn arrival(&self, _s: &St) -> obrrt_core::Arrival {
        obrrt_core::Arrival::Stop
    }
    fn exists_in(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(|o| bowser_lies_beaten(s, o))
    }
    common!();
}

/// `Bowser::ThrowAtBomb(id)`: (grab him,) spin him with the stick and throw
/// him into a bomb at the arena's edge; met when his health drops.
struct BowserThrow {
    f: Fight,
}

impl BowserThrow {
    fn bombs(s: &St) -> impl Iterator<Item = &Obj> {
        s.objects().iter().filter(|b| b.bhv_name() == "bhvBowserBomb")
    }

    /// Mario's yaw change per frame: `angleVel[1]`, the spin while swinging
    /// Bowser (act_holding_bowser adds it to faceAngle[1]). Read from the
    /// state, not remembered across calls: the objective is shared by all
    /// worker threads, so a remembered last yaw (the old Mutex estimate)
    /// made steering depend on thread scheduling.
    fn spin_at(&self, s: &St) -> i32 {
        s.angle_vel[1] as i32
    }

    /// Frames for Bowser thrown from `p` to be within a bomb's reach.
    fn flight(s: &St, p: [f32; 3]) -> f64 {
        let d = Self::bombs(s).map(|b| dist(b.pos, p)).fold(f32::MAX, f32::min);
        if d == f32::MAX { NO_BOMB_FLIGHT_FRAMES } else { ((d - BOMB_REACH).max(0.0) / THROW_PACE) as f64 + 1.0 }
    }
}

impl Objective for BowserThrow {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): boss hits are timing windows: a state every 10 frames, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Bowser::ThrowAtBomb"
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String {
        self.f.key("BowserThrowAtBomb")
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        // Holding him, or free to go grab him (then `Bowser::GrabTail` starts
        // are much preferred via the heuristic).
        (holding_bowser(s) || !s.holding) && self.f.base(s).is_some_and(|o| bowser_fighting(s, o))
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let damaged = bowser_damaged(s, start) || (mem.flags & TOOK_DAMAGE) != 0;
        if damaged {
            mem.flags |= TOOK_DAMAGE;
        }
        let o = match self.f.hit(s, start, |_, o| o.action == BOWSER_ACT_DEAD) {
            Ok(o) => o,
            Err(e) => return e,
        };
        if holding_bowser(s) {
            mem.flags |= HELD_BOWSER;
        }
        // A flight counts only after holding him in this attempt (v1's
        // progress latch): a throw from before the start isn't ours.
        let held = mem.flags & HELD_BOWSER != 0;
        let from_mario = AIM_FRAMES + RELEASE_FRAMES + Self::flight(s, s.pos);
        // He dies at 0 (bowser.inc.c): health - 1 throws after this one.
        let rest = self.f.rest(start, |o0| o0.health - 1, BOWSER_HIT_CYCLE_FRAMES);
        let dmg_pen = if damaged { BOWSER_DAMAGE_PENALTY } else { 0.0 };
        Eta::Frames(rest + dmg_pen + match s.action {
            ACT_PICKING_UP_BOWSER => PICKUP_FRAMES + SPIN_FRAMES + from_mario,
            ACT_HOLDING_BOWSER => {
                (SPIN_TARGET - (s.angle_vel[1] as i32).abs()).max(0) as f64 / SPIN_ACCEL + from_mario
            }
            _ if held && o.action == BOWSER_ACT_THROWN => Self::flight(s, o.pos),
            ACT_RELEASING_BOWSER if held => RELEASE_FRAMES + Self::flight(s, s.pos),
            _ => bowser_grab_eta(s, o) + PICKUP_FRAMES + SPIN_FRAMES + from_mario,
        })
    }
    fn done_frames(&self, s: &St, mem: &Mem) -> f64 {
        if (mem.flags & TOOK_DAMAGE) != 0 || (s.action & ACT_FLAG_INVULNERABLE) != 0 {
            BOWSER_DAMAGE_PENALTY
        } else {
            0.0
        }
    }
    fn success_value(&self) -> f64 {
        15.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let o = self.f.get(s)?;
        if holding_bowser(s) {
            // Spin: rotate stick by 0x5000/frame in the current spin direction
            // (`act_holding_bowser` hits max ±0x80/frame accel once |Δyaw| >= 0x4000).
            let dir: i64 = if s.angle_vel[1] < 0 { -1 } else { 1 };
            let a = (s.frame as i64 * dir * 0x5000).rem_euclid(0x10000) as i32;
            Some(offset(s.pos, a, 500.0, 0.0, 0.0))
        } else {
            Some(bowser_grab_target(s, o))
        }
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(o) = self.f.get(s) else { return 0 };
        let spin = self.spin_at(s).abs();
        if s.action == ACT_HOLDING_BOWSER {
            // Release along Mario's yaw when facing a bomb at 0xF12 super-throw spin,
            // or medium/short spin when already close to the bomb — never at spin == 0.
            let facing = Self::bombs(s)
                .filter(|b| yaw_diff(yaw_between(s.pos, b.pos), s.yaw as i32).abs() < 0x1400)
                .min_by(|a, b| s.hdist(a.pos).total_cmp(&s.hdist(b.pos)));
            match facing {
                Some(b) => {
                    let hd = s.hdist(b.pos);
                    if spin >= SPIN_TARGET || (hd < 1500.0 && spin >= 0x700) || (hd < 950.0 && spin >= 0x300) {
                        B_BUTTON
                    } else {
                        0
                    }
                }
                None => 0,
            }
        } else if holding_bowser(s) {
            0
        } else {
            bowser_grab_button(s, o)
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.f.base(s).is_some_and(|o| bowser_fighting(s, o))
    }
    common!();
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{falls, obj, st};
    use obrrt_core::layout::LEVEL_BOWSER_1;
    use obrrt_core::{fold, start_eta};

    // A Whomp King-like level (not a Bowser one, so the generator's level
    // checks don't matter here).
    const LEVEL: u32 = 24;

    #[test]
    fn chill_bully_transfer_keeps_stick_and_times_slide_exit() {
        let bully = obj("bhvBigChillBully", 1, [0.0; 3], 1, 1);
        let mut s = st(10, [0.0, 0.0, -210.0], vec![bully]);
        s.action = 0x0400_0440; // ACT_WALKING
        s.forward_vel = 100.0;
        let mut choices = Vec::new();
        generate(&s, &s.objects()[0], &mut choices);
        assert_eq!(choices.len(), 2);
        let (attack, transfer) = (&choices[0], &choices[1]);
        assert_ne!(attack.key(), transfer.key());
        assert_eq!(attack.steer_button(&s), B_BUTTON);
        assert_eq!(transfer.steer_button(&s), 0);
        assert_eq!(transfer.steer_target(&s), Some([0.0; 3]));
        let overlay = transfer.pad_overlay().unwrap();
        let input = GamePad::new(A_BUTTON | B_BUTTON | Z_TRIG, 24, -63);
        let play = |s: &St| overlay.pad(std::slice::from_ref(s), &[], input);
        let p = play(&s);
        assert_eq!((p.button, p.stick_x, p.stick_y), (0, 24, -63));
        s.action = ACT_BUTT_SLIDE;
        s.action_timer = 4;
        assert_eq!(play(&s).button, 0);
        s.action_timer = 5;
        assert_eq!(play(&s).button, A_BUTTON);
        s.action = ACT_SLIDE_KICK_SLIDE;
        assert_eq!(play(&s).button, A_BUTTON);
        s.pos[2] = -150.0;
        assert!(!transfer.base_criteria(&s));
        s.pos[2] = -210.0;
        s.action = 0x0300_088e; // ACT_BUTT_SLIDE_AIR
        s.pos[1] = 16.0;
        s.vel[1] = -1.0;
        assert!(!transfer.base_criteria(&s));
        s.vel[1] = 1.0;
        assert!(transfer.base_criteria(&s));
        s.yaw = 0x4000;
        assert!(!transfer.base_criteria(&s));
        s.yaw = 0;
        s.forward_vel = 64.0;
        choices.clear();
        generate(&s, &s.objects()[0], &mut choices);
        assert_eq!(choices.len(), 1);
        assert!(choices[0].pad_overlay().is_none());
    }

    fn king(action: i32, health: i32) -> Obj {
        obj("bhvWhompKingBoss", 5, [0.0; 3], action, health)
    }

    /// Far in front, in front, his windup, mid-fall (dodged), flat, on his
    /// back, pounding, one hit: the ETA falls at every phase change.
    #[test]
    fn whomp_king_pound_phases() {
        let pound = |action, health, pos: [f32; 3], mario: u32| {
            let mut s = st(LEVEL, pos, vec![king(action, health)]);
            if mario != 0 {
                s.action = mario;
            }
            s
        };
        let back = [0.0, 200.0, 480.0];
        let dodge = [550.0, 0.0, 400.0];
        let traj = vec![
            pound(2, 3, [0.0, 0.0, 1500.0], 0),
            pound(2, 3, [0.0, 0.0, 250.0], 0),
            pound(WHOMP_PREPARE_JUMP, 3, [0.0, 0.0, 250.0], 0),
            pound(WHOMP_JUMP, 3, dodge, 0),
            pound(WHOMP_ON_GROUND, 3, dodge, 0),
            pound(WHOMP_ON_GROUND, 3, back, 0),
            pound(WHOMP_ON_GROUND, 3, back, ACT_GROUND_POUND),
            pound(WHOMP_ON_GROUND, 2, back, ACT_GROUND_POUND_LAND),
        ];
        let w = WhompPound { f: Fight::new(&traj[0], &traj[0].objects()[0], None) };
        let (met, etas) = fold(&w, &traj);
        assert_eq!(met, Some(7));
        let f: Vec<f64> = etas[..7].iter().map(|e| e.frames()).collect();
        assert!(falls(&f), "ETA must fall: {f:?}");
        // v93: with whomphits on (the default), from act 0 the directive owns only the
        // approach + DIALOG_114 and is `Done` when he leaves act 0 (Boss::WhompFast
        // takes the fight): far -> within 600 -> dialog over, ETA falling, met.
        let intro = vec![
            pound(WHOMP_INIT, 3, [0.0, 0.0, 1500.0], 0),
            pound(WHOMP_INIT, 3, [0.0, 0.0, 550.0], 0),
            pound(2, 3, [0.0, 0.0, 550.0], 0),
        ];
        let wi = WhompPound { f: Fight::new(&intro[0], &intro[0].objects()[0], Some((2, 0))) };
        let (met_i, etas_i) = fold(&wi, &intro);
        assert_eq!(met_i, Some(2), "{etas_i:?}");
        let fi: Vec<f64> = etas_i[..2].iter().map(|e| e.frames()).collect();
        assert!(falls(&fi), "intro ETA must fall: {fi:?}");
        assert!(fi[0] < 300.0, "the intro must fit the 300f GA horizon: {fi:?}");
        assert_eq!(wi.target_star(), Some((2, 0)));
        // v94: dialog OPEN near him is already Done (the 186f dialog + 248f time_stop
        // cannot fit the 300f horizon, which kept the post-dialog hand-off at 0 met).
        let mut talking = pound(WHOMP_INIT, 3, [0.0, 0.0, 550.0], obrrt_core::layout::ACT_READING_NPC_DIALOG);
        talking.dialog = 114;
        assert_eq!(wi.eta(&talking, &intro[0], &mut Mem::default()), Eta::Done);
        // ... but not from far away (the approach is not done yet).
        let mut far_talk = talking.clone();
        far_talk.pos = [0.0, 0.0, 2500.0];
        assert!(matches!(wi.eta(&far_talk, &intro[0], &mut Mem::default()), Eta::Frames(f) if f > 0.0));
        let mut away = traj[1].clone();
        away.area = 2;
        assert_eq!(fold(&w, &[traj[0].clone(), away]).1[1], Eta::Lost);
    }

    fn bowser_st(pos: [f32; 3], action: u32, b: Obj, av: i16) -> St {
        let bomb = obj("bhvBowserBomb", 9, [0.0, 0.0, 3000.0], 0, 0);
        let tail = obj("bhvBowserTailAnchor", 10, [0.0, 0.0, -300.0], 0, 0);
        let mut s = st(LEVEL_BOWSER_1, pos, vec![b, bomb, tail]);
        s.action = action;
        s.angle_vel[1] = av;
        s
    }

    fn bowser(action: i32, health: i32, pos: [f32; 3]) -> Obj {
        let mut b = obj("bhvBowser", 8, [0.0; 3], action, health);
        b.pos = pos;
        b
    }

    /// In front, behind at the tail, picking up, spinning, spun, releasing,
    /// flying at the bomb, hit: the ETA falls throughout; the grab alone is
    /// `Bowser::GrabTail`'s Done.
    #[test]
    fn bowser_throw_phases() {
        let idle = ACT_IDLE_TEST;
        let home = [0.0; 3];
        let at_tail = [0.0, 0.0, -350.0];
        let traj = vec![
            bowser_st([0.0, 0.0, 1000.0], idle, bowser(0, 1, home), 0),
            bowser_st(at_tail, idle, bowser(0, 1, home), 0),
            bowser_st(at_tail, ACT_PICKING_UP_BOWSER, bowser(0, 1, home), 0),
            bowser_st(at_tail, ACT_HOLDING_BOWSER, bowser(0, 1, home), 0x400),
            bowser_st(at_tail, ACT_HOLDING_BOWSER, bowser(0, 1, home), 0xE00),
            bowser_st(at_tail, ACT_RELEASING_BOWSER, bowser(0, 1, home), 0),
            bowser_st(at_tail, idle, bowser(BOWSER_ACT_THROWN, 1, [0.0, 0.0, 1000.0]), 0),
            bowser_st(at_tail, idle, bowser(BOWSER_ACT_THROWN, 1, [0.0, 0.0, 2000.0]), 0),
            bowser_st(at_tail, idle, bowser(BOWSER_ACT_THROWN, 0, [0.0, 0.0, 2300.0]), 0),
        ];
        let o = traj[0].objects()[0].clone();
        let throw = BowserThrow { f: Fight::new(&traj[0], &o, None) };
        let (met, etas) = fold(&throw, &traj);
        assert_eq!(met, Some(8));
        let f: Vec<f64> = etas[..8].iter().map(|e| e.frames()).collect();
        assert!(falls(&f), "ETA must fall: {f:?}");

        // A flight not started by Mario in this attempt (no hold seen) is
        // the grab phase, not the throw's.
        let (_, e) = fold(&throw, &traj[6..7]);
        assert!(e[0].frames() > f[6], "unlatched flight {:?} vs {}", e[0], f[6]);

        let grab = BowserGrabTail { f: Fight::new(&traj[0], &o, None) };
        let (met, etas) = fold(&grab, &traj[..3]);
        assert_eq!(met, Some(2));
        assert!(etas[1].frames() < etas[0].frames());
    }

    /// Each fight ranks a start with fewer hits left closer (v1's health
    /// term): the hits after this one are in the ETA.
    #[test]
    fn fewer_hits_left_is_closer() {
        let p = [0.0, 0.0, 800.0];
        let check = |name: &str, o: &dyn Objective, mk: &dyn Fn(i32) -> St, hps: &[i32]| {
            let e: Vec<f64> = hps.iter().map(|&h| start_eta(o, &mk(h))).collect();
            assert!(e.iter().all(|x| x.is_finite()) && falls(&e), "{name}: {e:?} for health {hps:?}");
        };
        let whomp = |h| st(LEVEL, p, vec![king(2, h)]);
        let w = WhompPound { f: Fight::new(&whomp(3), &whomp(3).objects()[0], None) };
        check("whomp", &w, &whomp, &[3, 2, 1]);
        let boo = |h| {
            let mut o = obj("bhvGhostHuntBigBoo", 5, [0.0; 3], 1, h);
            o.interact_type = 1;
            st(LEVEL, p, vec![o])
        };
        let b = BigBooHit { f: Fight::new(&boo(3), &boo(3).objects()[0], None) };
        check("boo", &b, &boo, &[3, 2, 1]);
        let wig = |h| st(LEVEL, p, vec![obj("bhvWigglerHead", 5, [0.0; 3], 1, h)]);
        let g = WigglerStomp { f: Fight::new(&wig(4), &wig(4).objects()[0], None) };
        check("wiggler", &g, &wig, &[4, 3, 2]);
        let hand = |h| st(LEVEL, p, vec![obj("bhvEyerokHand", 5, [0.0; 3], EYEROK_HAND_ACT_SHOW_EYE, h)]);
        let e = EyerokPunchEye { f: Fight::new(&hand(4), &hand(4).objects()[0], None) };
        check("eyerok", &e, &hand, &[4, 3, 2]);
        let bw = |h| bowser_st([0.0, 0.0, 1000.0], ACT_IDLE_TEST, bowser(0, h, [0.0; 3]), 0);
        let o = bw(3).objects()[0].clone();
        check("bowser throw", &BowserThrow { f: Fight::new(&bw(3), &o, None) }, &bw, &[3, 2, 1]);
        check("bowser grab", &BowserGrabTail { f: Fight::new(&bw(3), &o, None) }, &bw, &[3, 2, 1]);
    }

    /// BBH's hidden ghost hunt Big Boo is no goal while a small Boo lives
    /// (the five must die first; boo.inc.c big_boo_act_0), and one once they
    /// are all in their dying actions.
    #[test]
    fn ghost_hunt_big_boo_waits_for_the_boos() {
        let gen_ = |small: i32| {
            let b = st(4, [0.0; 3], vec![obj("bhvGhostHuntBigBoo", 5, [1000.0, 50.0, 1000.0], 0, 0), obj("bhvGhostHuntBoo", 6, [20.0, 100.0, -908.0], small, 0)]);
            let mut out = Vec::new();
            for o in b.objects() {
                generate(&b, o, &mut out);
            }
            out.iter().filter(|x| x.kind() == "BigBoo::Hit").count()
        };
        assert_eq!(gen_(1), 0);
        assert_eq!(gen_(4), 1);
    }

    /// `BBH::Climb2FDuringFlight`: silent outside BBH 1F, once BBH:1 is
    /// collected, or while Big Boo is alive at hp > 0; active on the lethal
    /// death flight with a falling ETA 1F -> stair base -> 2F, and `Done` at
    /// `y >= 800` on the balcony.
    #[test]
    fn bbh_climb_2f_during_big_boo_death_flight() {
        let boo = |action: i32, health: i32| obj("bhvGhostHuntBigBoo", 5, [1327.0, 100.0, 1200.0], action, health);
        let mk = |o: Obj| {
            let mut s = st(4, [1327.0, 0.0, 1400.0], vec![o]);
            s.course = 5; // BBH
            s
        };
        let start = mk(boo(BIG_BOO_HURT, 0));
        let d = BbhClimb2FDuringFlight { f: Fight::new(&start, &start.objects()[0], Some((5, 0))) };
        assert!(d.base_criteria(&start), "active on the lethal death flight");

        // Silent outside L4A1.
        let mut elsewhere = start.clone();
        elsewhere.level = 24;
        assert!(!d.base_criteria(&elsewhere));
        assert_eq!(d.eta(&elsewhere, &start, &mut Mem::default()), Eta::Lost);

        // Silent once BBH:1 is collected.
        let mut owned = start.clone();
        owned.course_stars[4] |= 1 << 0;
        assert!(!d.base_criteria(&owned));

        // Silent while Big Boo is alive at hp > 0.
        let alive = mk(boo(1, 3));
        let alive_d = BbhClimb2FDuringFlight { f: Fight::new(&alive, &alive.objects()[0], Some((5, 0))) };
        assert!(!alive_d.base_criteria(&alive));

        // ETA falls climbing: 1F -> stair base -> mid stairs -> 2F.
        let eta_at = |pos: [f32; 3]| {
            let mut s = start.clone();
            s.pos = pos;
            d.eta(&s, &start, &mut Mem::default()).frames()
        };
        let (e1, e2, e3, e4) = (
            eta_at([1327.0, 0.0, 1600.0]),
            eta_at(BBH_STAIR_BASE),
            eta_at([1327.0, 600.0, 700.0]),
            eta_at([1327.0, 780.0, 500.0]),
        );
        assert!(e1 > e2 && e2 > e3 && e3 > e4, "climb ETA must fall: {e1} {e2} {e3} {e4}");

        // Done at y >= 800 on the 2F balcony; not done there far from it.
        let mut balcony = start.clone();
        balcony.pos = [1327.0, 820.0, 446.0];
        assert_eq!(d.eta(&balcony, &start, &mut Mem::default()), Eta::Done);
        let mut far_high = start.clone();
        far_high.pos = [1327.0, 820.0, 2000.0];
        assert!(matches!(d.eta(&far_high, &start, &mut Mem::default()), Eta::Frames(_)));

        // v97: steering points at the DJ launch, then the kick wall, then the balcony.
        assert_eq!(d.steer_target(&start), Some(BBH_DJ_LAUNCH));
        let mut at_launch = start.clone();
        at_launch.pos = BBH_DJ_LAUNCH;
        assert_eq!(d.steer_target(&at_launch), Some(BBH_DJ_WALL));
        let mut upstairs = start.clone();
        upstairs.pos = [1327.0, 500.0, 800.0];
        assert_eq!(d.steer_target(&upstairs), Some(BBH_2F_BALCONY));
    }

    /// v97 (live `REPORT_v96_jp_bbh_climb2f.md`): at the star-spawn freeze a
    /// Mario frozen on the 1F floor is `Lost` (v96 returned a fake `Done`);
    /// an airborne DJ / wall-kick near the launch point, or any `y >= 100`,
    /// is `Done`.
    #[test]
    fn bbh_climb_2f_freeze_on_1f_is_lost_not_done() {
        let boo = obj("bhvGhostHuntBigBoo", 5, [1327.0, 100.0, 1200.0], BIG_BOO_HURT, 0);
        let mut start = st(4, [1327.0, 0.0, 1400.0], vec![boo]);
        start.course = 5;
        let d = BbhClimb2FDuringFlight { f: Fight::new(&start, &start.objects()[0], Some((5, 0))) };
        let mem = &mut Mem::default();

        // Frozen grounded/idle on 1F (Boo still listed, and Boo gone): Lost.
        let mut frozen = start.clone();
        frozen.time_stop = 0x40;
        frozen.action = 0x0C40_0201; // ACT_IDLE
        assert_eq!(d.eta(&frozen, &start, mem), Eta::Lost);
        let mut frozen_gone = frozen.clone();
        frozen_gone.objects = Some(std::sync::Arc::new(Vec::new()));
        assert_eq!(d.eta(&frozen_gone, &start, mem), Eta::Lost);

        // Airborne pre-freeze DJ / wall kick near the launch point / wall: Done.
        for (act, pos) in [
            (ACT_DOUBLE_JUMP, [1400.0, 60.0, 960.0]),
            (ACT_AIR_HIT_WALL, [1560.0, 90.0, 700.0]),
            (ACT_WALL_KICK_AIR, [1500.0, 80.0, 760.0]),
        ] {
            let mut s = frozen.clone();
            s.action = act;
            s.pos = pos;
            assert_eq!(d.eta(&s, &start, mem), Eta::Done, "{act:#x} at {pos:?}");
        }
        // v99: off the floor (y >= 100) in a plain single JUMP at the freeze is
        // NOT the climb: Lost (v97 counted it as Done).
        let mut high = frozen.clone();
        high.pos = [1450.0, 180.0, 900.0];
        high.action = 0x0300_0880; // ACT_JUMP
        assert_eq!(d.eta(&high, &start, &mut Mem::default()), Eta::Lost);
        // A DJ far from the launch point / wall on 1F is not the climb: Lost.
        let mut far_dj = frozen.clone();
        far_dj.action = ACT_DOUBLE_JUMP;
        far_dj.pos = [-1500.0, 60.0, 2500.0];
        assert_eq!(d.eta(&far_dj, &start, mem), Eta::Lost);
        // On the balcony at the freeze: Done.
        let mut balcony = frozen.clone();
        balcony.pos = [1327.0, 879.0, 446.0];
        assert_eq!(d.eta(&balcony, &start, mem), Eta::Done);
        // Before the freeze the launched DJ still has a finite, shorter ETA than 1F.
        let mut dj = start.clone();
        dj.action = ACT_DOUBLE_JUMP;
        dj.pos = [1420.0, 150.0, 930.0];
        let e_dj = d.eta(&dj, &start, &mut Mem::default()).frames();
        let e_1f = d.eta(&start, &start, &mut Mem::default()).frames();
        assert!(e_dj.is_finite() && e_dj < e_1f, "{e_dj} < {e_1f}");
        // Jump pressed at the launch point.
        let mut at = start.clone();
        at.pos = BBH_DJ_LAUNCH;
        assert_eq!(d.steer_button(&at), A_BUTTON);
        assert_eq!(d.steer_button(&start), 0);
    }

    /// v99 (`REPORT_v97_jp_bbh_prefreeze_dj.md`): (a) a single JUMP at y = 150
    /// during the freeze is not `Done`; (b) arriving on the balcony AFTER the
    /// freeze ended is not `Done` (v97: ~85% fake met); (c) DOUBLE_JUMP /
    /// WALL_KICK_AIR / AIR_HIT_WALL during the freeze, or the balcony before the
    /// freeze, is `Done`. Folded frame by frame like the GA does.
    #[test]
    fn bbh_climb_2f_v99_strict_prefreeze_done() {
        let boo = obj("bhvGhostHuntBigBoo", 5, [1327.0, 100.0, 1200.0], BIG_BOO_HURT, 0);
        let mut start = st(4, [1327.0, 0.0, 1400.0], vec![boo]);
        start.course = 5;
        let d = BbhClimb2FDuringFlight { f: Fight::new(&start, &start.objects()[0], Some((5, 0))) };
        let state = |pos: [f32; 3], action: u32, time_stop: u32| {
            let mut s = start.clone();
            s.pos = pos;
            s.action = action;
            s.time_stop = time_stop;
            s
        };
        const JUMP: u32 = 0x0300_0880;
        const JUMP_LAND: u32 = 0x0400_0470;
        const WALKING: u32 = 0x0400_0440;
        // (a) Single JUMP at y = 150 when the freeze hits: Lost.
        let a = [start.clone(), state([1394.0, 150.0, 975.0], JUMP, 0), state([1394.0, 150.0, 975.0], JUMP, 0x4a)];
        assert_eq!(obrrt_core::fold(&d, &a).0, None, "single jump at the freeze is not the climb");
        // (b) The incumbent line: JUMP_LAND at the freeze, then DJ -> wall kick ->
        // balcony after it ends. Never Done.
        let b = [
            start.clone(),
            state([1394.19, 0.0, 975.41], JUMP_LAND, 0x4a),
            state([1394.19, 0.0, 975.41], JUMP_LAND, 0x4a),
            state([1400.0, 60.0, 960.0], ACT_DOUBLE_JUMP, 0),
            state([1560.0, 300.0, 700.0], ACT_AIR_HIT_WALL, 0),
            state([1500.0, 600.0, 760.0], ACT_WALL_KICK_AIR, 0),
            state([1327.0, 879.0, 446.0], WALKING, 0),
        ];
        let (met, etas) = obrrt_core::fold(&d, &b);
        assert_eq!(met, None, "post-freeze balcony arrival is not Done: {etas:?}");
        assert_eq!(etas.last(), Some(&Eta::Lost));
        // (c) DJ / wall kick / wall hit near the launch point or wall at the freeze: Done.
        for (act, pos) in [
            (ACT_DOUBLE_JUMP, [1400.0, 60.0, 960.0]),
            (ACT_WALL_KICK_AIR, [1500.0, 300.0, 760.0]),
            (ACT_AIR_HIT_WALL, [1560.0, 200.0, 700.0]),
        ] {
            let c = [start.clone(), state(pos, act, 0), state(pos, act, 0x4a)];
            assert_eq!(obrrt_core::fold(&d, &c).0, Some(2), "{act:#x} at the freeze is Done");
        }
        // Balcony reached BEFORE the freeze: Done on arrival.
        let early = [start.clone(), state([1327.0, 879.0, 446.0], WALKING, 0)];
        assert_eq!(obrrt_core::fold(&d, &early).0, Some(1));
        // Launch only counts as "launched" by action, never by height.
        assert!(!BbhClimb2FDuringFlight::launched(&state([1394.0, 150.0, 975.0], JUMP, 0)));
        assert!(BbhClimb2FDuringFlight::launched(&state([1394.0, 150.0, 975.0], ACT_DOUBLE_JUMP, 0)));
    }

    #[test]
    fn big_boo_hit_prefers_zero_knockback_passthrough_over_gp_and_punch() {
        let mut boo_o = obj("bhvGhostHuntBigBoo", 5, [1000.0, 50.0, 1000.0], 1, 1);
        boo_o.interact_type = 1; // tangible
        let mut fast = st(4, [750.0, 0.0, 1000.0], vec![boo_o.clone()]); // d = 250u <= 320u
        fast.forward_vel = 36.0;
        let hit = BigBooHit { f: Fight::new(&fast, &boo_o, None) };

        // Grounded fast approach (fv >= 24 or Hit #3 hp==1): Z_TRIG (ACT_CROUCH_SLIDE).
        assert_eq!(hit.steer_button(&fast), Z_TRIG);

        // Moderate grounded approach on Hit #2 (12 <= fv < 24, hp == 2): Z_TRIG | B_BUTTON (ACT_SLIDE_KICK).
        let mut boo_hp2 = boo_o.clone();
        boo_hp2.health = 2;
        let mut mid = st(4, [750.0, 0.0, 1000.0], vec![boo_hp2.clone()]);
        mid.forward_vel = 16.0;
        let hit2 = BigBooHit { f: Fight::new(&mid, &boo_hp2, None) };
        assert_eq!(hit2.steer_button(&mid), Z_TRIG | B_BUTTON);

        // Already in ACT_CROUCH_SLIDE: release buttons so momentum carries straight through.
        let mut sliding = fast.clone();
        sliding.action = ACT_CROUCH_SLIDE;
        assert_eq!(hit.steer_button(&sliding), 0);

        // Airborne or slow standing approach: falls back to B_BUTTON (never Ground Pound!).
        let mut air = fast.clone();
        air.action = ACT_FLAG_AIR;
        assert_eq!(hit.steer_button(&air), B_BUTTON);
        let mut slow = fast.clone();
        slow.forward_vel = 4.0;
        assert_eq!(hit.steer_button(&slow), B_BUTTON);

        // done_frames strictly prefers zero-knockback pass-through over punch and ground pound!
        let mut dead_boo = boo_o.clone();
        dead_boo.action = BIG_BOO_DEAD;
        dead_boo.health = 0;
        let mk_done = |act: u32, fv: f32| {
            let mut s = st(4, [1000.0, 0.0, 1000.0], vec![dead_boo.clone()]);
            s.action = act;
            s.forward_vel = fv;
            s
        };
        let mem = Mem::default();
        let df_cs = hit.done_frames(&mk_done(ACT_CROUCH_SLIDE, 41.4), &mem);
        let df_sk = hit.done_frames(&mk_done(ACT_SLIDE_KICK, 32.0), &mem);
        let df_jk = hit.done_frames(&mk_done(ACT_JUMP_KICK, 28.0), &mem);
        let df_punch = hit.done_frames(&mk_done(ACT_MOVE_PUNCHING, -40.0), &mem);
        let df_gp = hit.done_frames(&mk_done(ACT_GROUND_POUND, 0.0), &mem);
        assert_eq!(df_cs, 0.0);
        assert_eq!(df_sk, 0.0);
        assert_eq!(df_jk, 0.0);
        assert!(df_punch > df_cs + 10.0, "punch={df_punch} cs={df_cs}");
        assert!(df_gp > df_punch, "gp={df_gp} punch={df_punch}");

        // BigBooHit::eta penalizes ACT_GROUND_POUND / ACT_GROUND_POUND_LAND when hp <= 2
        // so pass-through attacks strictly outrank ground pound during Hit #2 and Hit #3!
        for hp in [2i32, 1i32] {
            let mut b = boo_o.clone();
            b.health = hp;
            let s0 = st(4, [800.0, 0.0, 1000.0], vec![b.clone()]);
            let h = BigBooHit { f: Fight::new(&s0, &b, None) };
            let mk_s = |act: u32, fv: f32| {
                let mut s = st(4, [950.0, 20.0, 1000.0], vec![b.clone()]);
                s.action = act;
                s.forward_vel = fv;
                s
            };
            let eta_cs = h.eta(&mk_s(ACT_CROUCH_SLIDE, 36.0), &s0, &mut Mem::default()).frames();
            let eta_sk = h.eta(&mk_s(ACT_SLIDE_KICK, 30.0), &s0, &mut Mem::default()).frames();
            let eta_jk = h.eta(&mk_s(ACT_JUMP_KICK, 26.0), &s0, &mut Mem::default()).frames();
            let eta_dive = h.eta(&mk_s(ACT_DIVE, 32.0), &s0, &mut Mem::default()).frames();
            let eta_gp = h.eta(&mk_s(ACT_GROUND_POUND, 0.0), &s0, &mut Mem::default()).frames();
            let eta_gpl = h.eta(&mk_s(ACT_GROUND_POUND_LAND, 0.0), &s0, &mut Mem::default()).frames();
            assert!(eta_gp >= eta_cs + 25.0, "hp={hp}: gp={eta_gp} cs={eta_cs}");
            assert!(eta_gpl >= eta_sk + 25.0, "hp={hp}: gpl={eta_gpl} sk={eta_sk}");
            assert!(eta_gp >= eta_jk + 25.0, "hp={hp}: gp={eta_gp} jk={eta_jk}");
            assert!(eta_gp >= eta_dive + 25.0, "hp={hp}: gp={eta_gp} dive={eta_dive}");
        }
    }

    #[test]
    fn big_boo_wall_cancel_steers_wall_opposite_and_rewards_instant_death_across_all_three_big_boos() {
        use obrrt_core::geo::Tri;

        // Synthetic test zone (995, 1) with an East wall at x = 1500 facing -X (normal = [-1, 0, 0]).
        let wall_east = vec![
            Tri {
                v: [[1500.0, -100.0, 600.0], [1500.0, 500.0, 600.0], [1500.0, 500.0, 1400.0]],
                n: [-1.0, 0.0, 0.0],
                kind: 0,
                room: 0,
            },
            Tri {
                v: [[1500.0, -100.0, 600.0], [1500.0, 500.0, 1400.0], [1500.0, -100.0, 1400.0]],
                n: [-1.0, 0.0, 0.0],
                kind: 0,
                room: 0,
            },
        ];
        obrrt_core::geo::insert_static_surfaces((995, 1), vec![], wall_east, vec![]);

        // Big Boo sitting 65u west of the East wall (x = 1435, wall at x = 1500, radius = 30 -> 1f cancel!).
        let boo_pos = [1435.0, 50.0, 1000.0];
        let yaw_into_wall: i32 = 0x4000; // +X (into East wall)
        let yaw_away_wall: i32 = -0x4000; // -X (into open room)
        assert_eq!(boo_wall_cancel_frames((995, 1), boo_pos, yaw_into_wall), 1.0);
        assert_eq!(boo_wall_cancel_frames((995, 1), boo_pos, yaw_away_wall), BOO_DEATH_MAX_FRAMES);

        for bhv in ["bhvGhostHuntBigBoo", "bhvMerryGoRoundBigBoo", "bhvBalconyBigBoo"] {
            let mut boo_hp1 = obj(bhv, 5, boo_pos, 1, 1);
            boo_hp1.interact_type = 1; // tangible
            let mut start = st(995, [1100.0, 0.0, 1000.0], vec![boo_hp1.clone()]);
            start.yaw = yaw_into_wall as i16;
            let hit = BigBooHit { f: Fight::new(&start, &boo_hp1, None) };

            // 1. steer_target stages Mario on the open (-X) side of Big Boo opposite the East wall!
            let tgt = hit.steer_target(&start).expect("steer_target");
            assert!(
                tgt[0] < boo_pos[0] - 150.0,
                "{bhv}: steer_target must stage on open (-X) side opposite East wall, got {tgt:?}"
            );

            // 2. Pre-hit ETA strongly favors facing INTO the wall (+X) over facing AWAY (-X) by ~30f!
            let mut s_into = st(995, [1260.0, 0.0, 1000.0], vec![boo_hp1.clone()]);
            s_into.yaw = yaw_into_wall as i16;
            let mut s_away = s_into.clone();
            s_away.yaw = yaw_away_wall as i16;
            let e_into = hit.eta(&s_into, &start, &mut Mem::default()).frames();
            let e_away = hit.eta(&s_away, &start, &mut Mem::default()).frames();
            assert!(
                e_away >= e_into + 25.0,
                "{bhv}: wall-cancel approach yaw must beat open-air yaw by >=25f: into={e_into:.1} away={e_away:.1}"
            );

            // 3. On lethal Hit #3 (`action = BIG_BOO_HURT, health = 0`), eta does NOT stop early:
            //    knocked into wall -> 1f ETA -> BIG_BOO_DEAD (or deleted + star) -> Eta::Done!
            //    knocked into open air -> 31f ETA (still NOT Done!).
            let mut dying_wall = boo_hp1.clone();
            dying_wall.action = BIG_BOO_HURT;
            dying_wall.health = 0;
            dying_wall.yaw = yaw_into_wall;
            let mut dying_open = dying_wall.clone();
            dying_open.yaw = yaw_away_wall;

            let s_dying_wall = st(995, [1380.0, 0.0, 1000.0], vec![dying_wall]);
            let s_dying_open = st(995, [1380.0, 0.0, 1000.0], vec![dying_open]);
            let mut mem_w = Mem::default();
            let mut mem_o = Mem::default();
            let ew = hit.eta(&s_dying_wall, &start, &mut mem_w);
            let eo = hit.eta(&s_dying_open, &start, &mut mem_o);
            assert_eq!(ew, Eta::Frames(1.0), "{bhv}: wall-bound lethal slide should be 1f from Done");
            assert_eq!(eo, Eta::Frames(31.0), "{bhv}: open-air lethal slide should be 31f from Done");

            // Next frame: BIG_BOO_DEAD (`action = 4`) OR deleted (Balcony/MGR Big Boo) -> Eta::Done!
            let mut dead_boo = boo_hp1.clone();
            dead_boo.action = BIG_BOO_DEAD;
            dead_boo.health = 0;
            assert_eq!(
                hit.eta(&st(995, [1380.0, 0.0, 1000.0], vec![dead_boo]), &start, &mut mem_w),
                Eta::Done
            );
            assert_eq!(
                hit.eta(&st(995, [1380.0, 0.0, 1000.0], vec![]), &start, &mut mem_w),
                Eta::Done,
                "{bhv}: deleted Big Boo after lethal hit must count as Done, not Lost"
            );

            // 4. Hit #2 (`hp: 2 -> 1`) done_frames rewards herding Big Boo toward the wall!
            let mut boo_hp2 = obj(bhv, 5, [1250.0, 50.0, 1000.0], 1, 2);
            boo_hp2.interact_type = 1;
            let s_hp2 = st(995, [1000.0, 0.0, 1000.0], vec![boo_hp2.clone()]);
            let hit2 = BigBooHit { f: Fight::new(&s_hp2, &boo_hp2, None) };
            let mut h2_wall = boo_hp2.clone();
            h2_wall.action = BIG_BOO_HURT;
            h2_wall.health = 1;
            h2_wall.yaw = yaw_into_wall;
            let mut h2_open = h2_wall.clone();
            h2_open.yaw = yaw_away_wall;
            let mut st_h2_wall = st(995, [1200.0, 0.0, 1000.0], vec![h2_wall]);
            st_h2_wall.action = ACT_CROUCH_SLIDE;
            st_h2_wall.forward_vel = 30.0;
            let mut st_h2_open = st(995, [1200.0, 0.0, 1000.0], vec![h2_open]);
            st_h2_open.action = ACT_CROUCH_SLIDE;
            st_h2_open.forward_vel = 30.0;
            assert!(
                hit2.done_frames(&st_h2_wall, &Mem::default()) + 4.0
                    < hit2.done_frames(&st_h2_open, &Mem::default()),
                "{bhv}: Hit #2 herding toward wall must outrank open-air knockback"
            );
        }
    }

    /// `Bowser::Defeated`: B3 pre-positions 560u toward `(0, y, 0)` (clamped to
    /// `(0, y, 0)` when `hypot <= 580`), B1/B2 targets 260u outside collision;
    /// steering moves to `trigger_pos`, faces Bowser, then stops; ETA includes
    /// distance, facing error, and airborne penalty.
    #[test]
    fn bowser_defeated_b3_prepositions_and_faces() {
        // B3 far from origin: 560u from Bowser toward (0, y, 0).
        let b_far = bowser(BOWSER_ACT_DEAD, 0, [1000.0, 307.0, 0.0]);
        let s_far = st(LEVEL_BOWSER_3, [1200.0, 307.0, 400.0], vec![b_far.clone()]);
        let def_far = BowserDefeated { f: Fight::new(&s_far, &b_far, None) };
        let trig_far = BowserDefeated::trigger_pos(&s_far, &b_far);
        assert!((trig_far[0] - 440.0).abs() < 1e-2 && trig_far[2].abs() < 1e-2, "trig_far={trig_far:?}");
        assert_eq!(def_far.steer_target(&s_far), Some(trig_far));

        // B3 within 580u of origin: clamped to (0, y, 0) directly under Grand Star.
        let b_near = bowser(BOWSER_ACT_DEAD, 0, [400.0, 307.0, 300.0]);
        let mut s_near = st(LEVEL_BOWSER_3, [0.0, 307.0, 0.0], vec![b_near.clone()]);
        let def_near = BowserDefeated { f: Fight::new(&s_near, &b_near, None) };
        assert_eq!(BowserDefeated::trigger_pos(&s_near, &b_near), [0.0, 307.0, 0.0]);

        // At trigger_pos facing away -> steer_target turns toward Bowser.
        s_near.yaw = -0x6000;
        assert_eq!(def_near.steer_target(&s_near), Some(b_near.pos));
        let eta_away = start_eta(&def_near, &s_near);

        // At trigger_pos facing Bowser -> steer_target stops (s.pos) and ETA drops.
        s_near.yaw = yaw_between(s_near.pos, b_near.pos) as i16;
        assert_eq!(def_near.steer_target(&s_near), Some(s_near.pos));
        let eta_facing = start_eta(&def_near, &s_near);
        assert!(eta_facing < eta_away, "facing={eta_facing} away={eta_away}");

        // Airborne penalty applies when Mario is in the air.
        let mut s_air = s_near.clone();
        s_air.action = ACT_FLAG_AIR;
        assert!(start_eta(&def_near, &s_air) > eta_facing + 5.0);

        // B1/B2: 260u outside Bowser toward Mario (outside r=100 collision).
        let b1 = bowser(BOWSER_ACT_DEAD, 0, [500.0, 307.0, 0.0]);
        let s_b1 = st(LEVEL_BOWSER_1, [1000.0, 307.0, 0.0], vec![b1.clone()]);
        let trig_b1 = BowserDefeated::trigger_pos(&s_b1, &b1);
        assert!((trig_b1[0] - 760.0).abs() < 1e-2 && trig_b1[2].abs() < 1e-2, "trig_b1={trig_b1:?}");
    }

    /// Hurtbox flanking ETA: walking into Bowser's chest increases ETA (no
    /// chest-walk reward), flanking smoothly decreases ETA, and fire-breath
    /// adds +25 in the front cone. Also checks action-aware target & buttons.
    #[test]
    fn bowser_grab_hurtbox_flank_and_actions() {
        let home = [0.0; 3];
        let eta_at = |pos: [f32; 3], act: i32| {
            let s = bowser_st(pos, ACT_IDLE_TEST, bowser(act, 1, home), 0);
            bowser_grab_eta(&s, &s.objects()[0])
        };
        // Walking straight into Bowser's front hurtbox (< 185u) is penalized, never rewarded.
        let e_front_240 = eta_at([0.0, 0.0, 240.0], 0);
        let e_chest_150 = eta_at([0.0, 0.0, 150.0], 0);
        let e_chest_50 = eta_at([0.0, 0.0, 50.0], 0);
        assert!(e_chest_150 > e_front_240 + 8.0, "150={e_chest_150} 240={e_front_240}");
        assert!(e_chest_50 > e_chest_150 + 20.0, "50={e_chest_50} 150={e_chest_150}");

        // Tight tangent flanking around Bowser's side (R ~ 240u) to his tail strictly decreases ETA.
        let flank = [
            eta_at([0.0, 0.0, 400.0], 0),
            eta_at([210.0, 0.0, 120.0], 0),
            eta_at([240.0, 0.0, 0.0], 0),
            eta_at([180.0, 0.0, -180.0], 0),
            eta_at([0.0, 0.0, -250.0], 0),
        ];
        assert!(falls(&flank), "flank ETA must fall smoothly: {flank:?}");

        // Tight tangent target (R = 316.9u) vs wide hazard target (±420u) during charge/fire.
        let s_front = bowser_st([10.0, 0.0, 250.0], ACT_IDLE_TEST, bowser(0, 3, home), 0);
        let t_tight = bowser_grab_target(&s_front, &s_front.objects()[0]);
        assert!((t_tight[0] - 315.0).abs() < 1e-2 && (t_tight[2] - 35.0).abs() < 1e-2, "t_tight={t_tight:?}");
        let s_side = bowser_st([200.0, 0.0, 0.0], ACT_IDLE_TEST, bowser(0, 3, home), 0);
        let t_curve = bowser_grab_target(&s_side, &s_side.objects()[0]);
        assert!((t_curve[0] - 195.0).abs() < 1e-2 && (t_curve[2] + 260.0).abs() < 1e-2, "t_curve={t_curve:?}");
        let s_charge = bowser_st([10.0, 0.0, 250.0], ACT_IDLE_TEST, bowser(BOWSER_ACT_CHARGE_MARIO, 3, home), 0);
        let t_charge = bowser_grab_target(&s_charge, &s_charge.objects()[0]);
        assert!((t_charge[0] - 420.0).abs() < 1e-2, "t_charge={t_charge:?}");
        let s_skyfire = bowser_st([10.0, 0.0, 250.0], ACT_IDLE_TEST, bowser(BOWSER_ACT_SPIT_FIRE_INTO_SKY, 3, home), 0);
        let t_skyfire = bowser_grab_target(&s_skyfire, &s_skyfire.objects()[0]);
        assert!((t_skyfire[0] - 420.0).abs() < 1e-2, "t_skyfire={t_skyfire:?}");

        // Fire cone adds +25 in front during BREATH_FIRE / SPIT_FIRE, drops off on the flank.
        let e_fire_front = eta_at([0.0, 0.0, 600.0], BOWSER_ACT_BREATH_FIRE);
        let e_idle_front = eta_at([0.0, 0.0, 600.0], 0);
        assert!((e_fire_front - e_idle_front - 25.0).abs() < 1e-6);
        let e_spit_front = eta_at([0.0, 0.0, 600.0], BOWSER_ACT_SPIT_FIRE_ONTO_FLOOR);
        assert!((e_spit_front - e_idle_front - 25.0).abs() < 1e-6);
        let e_fire_side = eta_at([600.0, 0.0, 0.0], BOWSER_ACT_BREATH_FIRE);
        let e_idle_side = eta_at([600.0, 0.0, 0.0], 0);
        assert!((e_fire_side - e_idle_side).abs() < 1e-6);

        // Tilt lava platform steers to center [0, y, 0] and suppresses buttons.
        let s_tilt = bowser_st([800.0, 307.0, 0.0], ACT_IDLE_TEST, bowser(BOWSER_ACT_TILT_LAVA_PLATFORM, 1, [200.0, 307.0, 200.0]), 0);
        assert_eq!(bowser_grab_target(&s_tilt, &s_tilt.objects()[0]), [0.0, 307.0, 0.0]);
        assert_eq!(bowser_grab_button(&s_tilt, &s_tilt.objects()[0]), 0);

        // B1 jump slam and B3 shockwave hint A_BUTTON.
        let s_slam = bowser_st([0.0, 0.0, 500.0], ACT_IDLE_TEST, bowser(BOWSER_ACT_QUICK_JUMP, 1, [0.0, 80.0, 0.0]), 0);
        assert_eq!(bowser_grab_button(&s_slam, &s_slam.objects()[0]), A_BUTTON);
        let mut s_wave = st(
            LEVEL_BOWSER_3,
            [0.0, 0.0, 500.0],
            vec![bowser(0, 3, home), obj("bhvBowserShockWave", 11, home, 0, 0)],
        );
        s_wave.action = ACT_IDLE_TEST;
        assert_eq!(bowser_grab_button(&s_wave, &s_wave.objects()[0]), A_BUTTON);

        // B_BUTTON grab requires behind_bowser + near tail + aligned yaw.
        let s_behind = bowser_st([0.0, 0.0, -320.0], ACT_IDLE_TEST, bowser(0, 1, home), 0);
        assert_eq!(bowser_grab_button(&s_behind, &s_behind.objects()[0]), B_BUTTON);
    }

    /// Full hitless penalty in both `BowserGrabTail` and `BowserThrow`: +60 in
    /// `eta` and +60 in `done_frames` on health drop or `ACT_FLAG_INVULNERABLE`.
    #[test]
    fn bowser_hitless_invulnerable_and_damage_penalties() {
        let home = [0.0; 3];
        let start = bowser_st([0.0, 0.0, -350.0], ACT_IDLE_TEST, bowser(0, 1, home), 0);
        let o = start.objects()[0].clone();
        let grab = BowserGrabTail { f: Fight::new(&start, &o, None) };
        let throw = BowserThrow { f: Fight::new(&start, &o, None) };

        // Clean vs ACT_FLAG_INVULNERABLE on GrabTail & Throw.
        let mut invuln = start.clone();
        invuln.action = ACT_IDLE_TEST | ACT_FLAG_INVULNERABLE;
        let grab_clean = grab.eta(&start, &start, &mut Mem::default()).frames();
        let grab_inv = grab.eta(&invuln, &start, &mut Mem::default()).frames();
        assert!((grab_inv - grab_clean - 60.0).abs() < 1e-6, "grab inv={grab_inv} clean={grab_clean}");
        let throw_clean = throw.eta(&start, &start, &mut Mem::default()).frames();
        let throw_inv = throw.eta(&invuln, &start, &mut Mem::default()).frames();
        assert!((throw_inv - throw_clean - 60.0).abs() < 1e-6, "throw inv={throw_inv} clean={throw_clean}");

        // Taking damage mid-attempt latches TOOK_DAMAGE so done_frames returns 60.0
        // even when finishing cleanly on a later frame.
        let mut hit_mid = start.clone();
        hit_mid.health -= 0x200;
        let mut done_grab = hit_mid.clone();
        done_grab.action = ACT_PICKING_UP_BOWSER;
        let mut mem = Mem::default();
        assert!(!grab.eta(&hit_mid, &start, &mut mem).done());
        assert_eq!(grab.eta(&done_grab, &start, &mut mem), Eta::Done);
        assert_eq!(grab.done_frames(&done_grab, &mem), 60.0);

        let mut clean_done_grab = start.clone();
        clean_done_grab.action = ACT_PICKING_UP_BOWSER;
        let mut mem_clean = Mem::default();
        assert_eq!(grab.eta(&clean_done_grab, &start, &mut mem_clean), Eta::Done);
        assert_eq!(grab.done_frames(&clean_done_grab, &mem_clean), 0.0);

        // Same for BowserThrow: taking a hit before throwing costs 60.0 in done_frames.
        let mut done_throw = bowser_st([0.0, 0.0, -350.0], ACT_IDLE_TEST, bowser(BOWSER_ACT_THROWN, 0, [0.0, 0.0, 2300.0]), 0);
        done_throw.health -= 0x200;
        let mut tmem = Mem::default();
        assert_eq!(throw.eta(&done_throw, &start, &mut tmem), Eta::Done);
        assert_eq!(throw.done_frames(&done_throw, &tmem), 60.0);

        let clean_done_throw = bowser_st([0.0, 0.0, -350.0], ACT_IDLE_TEST, bowser(BOWSER_ACT_THROWN, 0, [0.0, 0.0, 2300.0]), 0);
        let mut tmem_clean = Mem::default();
        assert_eq!(throw.eta(&clean_done_throw, &start, &mut tmem_clean), Eta::Done);
        assert_eq!(throw.done_frames(&clean_done_throw, &tmem_clean), 0.0);
    }

    /// `BowserThrow` spin steering & release: 0x5000/f bidirectional spin and
    /// exact 0xF12 super-throw threshold (never releasing at spin == 0).
    #[test]
    fn bowser_throw_super_threshold_and_bidirectional_spin() {
        let home = [0.0; 3];
        let mk = |pos: [f32; 3], av: i16, frame: u32| {
            let mut s = bowser_st(pos, ACT_HOLDING_BOWSER, bowser(0, 1, home), av);
            s.yaw = 0; // facing bomb at [0, 0, 3000]
            s.frame = frame;
            s
        };
        let s0 = mk([0.0, 0.0, 0.0], 0, 10);
        let throw = BowserThrow { f: Fight::new(&s0, &s0.objects()[0], None) };

        // Bidirectional 0x5000/f stick rotation.
        let dir_yaw = |s: &St| {
            let t = throw.steer_target(s).unwrap();
            yaw_between(s.pos, t)
        };
        assert_eq!(yaw_diff(dir_yaw(&mk(home, 0x400, 11)), dir_yaw(&mk(home, 0x400, 10))), 0x5000);
        assert_eq!(yaw_diff(dir_yaw(&mk(home, -0x400, 11)), dir_yaw(&mk(home, -0x400, 10))), -0x5000);

        // Far from bomb (3000u): wait for full 0xF12 super-throw (both signs).
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 0.0], 0, 10)), 0);
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 0.0], 0xF11, 10)), 0);
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 0.0], 0xF12, 10)), B_BUTTON);
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 0.0], -0xF12, 10)), B_BUTTON);

        // Medium range (< 1500u): needs >= 0x700.
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 1700.0], 0x6FF, 10)), 0);
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 1700.0], 0x700, 10)), B_BUTTON);

        // Close range (< 950u): needs >= 0x300, NEVER releases at spin == 0.
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 2500.0], 0, 10)), 0);
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 2500.0], 0x2FF, 10)), 0);
        assert_eq!(throw.steer_button(&mk([0.0, 0.0, 2500.0], 0x300, 10)), B_BUTTON);
    }

    const ACT_IDLE_TEST: u32 = obrrt_core::layout::ACT_IDLE;
}
