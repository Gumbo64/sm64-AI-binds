//! Speedrun-technique objectives: the registry and the switch that turns
//! them on and off (`OBRRT_TECH`, parsed in run/src/main.rs and handed to
//! [`configure`]).
//!
//! Each technique is one entry in [`TECHNIQUES`]: a short name, what it is,
//! its tags and the course it belongs to, if any. Its objective (and any
//! softened rule that exists only for it) checks [`enabled`] with its name.
//! To add one, add a file next to its related code (or here), an entry in
//! [`TECHNIQUES`], and an `enabled("name")` check where it's generated.
//!
//! Tags ([`Tag`]):
//! - `movement`: general speedrun movement, usable anywhere (dive
//!   rollouts, long-jump chains...);
//! - `location`: tied to a place but not to one star (a wall clip, a door
//!   skip);
//! - `star`: a strategy for one specific star (plus `location` if it fits).
//!
//! `OBRRT_TECH` is a comma list read left to right, starting from nothing
//! (from everything if the first entry is a removal, so `-star` = `all,-star`):
//! `all` (the default when unset) adds every technique, `none` clears the
//! set, a name or a tag adds those techniques, and `-name` / `-tag` removes
//! them. Examples: `none`, `gateclip,blj`, `movement`, `all,-star`,
//! `location,gateclip`. An unknown entry is an error.

use std::collections::HashSet;
use std::sync::{Arc, OnceLock};

use obrrt_core::{Obj, Objective, St};

pub mod wallkick;
mod wfcless;
mod wftop;
mod ccmslideskip;
mod travel;
mod kicks;
mod flip;
mod islandhop;
mod owlless;
mod jrbcless;
mod jrbcaveclip;
mod kinghits;
mod whomphits;
mod lakituskip;
mod openers;
mod wfclimb;
pub mod blj;
pub mod thiblj;
pub mod lblj;
pub mod star16;
pub mod star120;
pub mod pssabc;
pub mod cupbraking;
pub mod hyperbuild;
pub mod bljany;
pub mod bljfast;
mod poleredirect;
mod hyperclimb;
mod speedchain;
mod hyperwalk;
mod hyperfly;
pub mod bombclip;
pub mod moatwarp;
pub mod vcutm_sblj;
pub mod pausebuf;
pub mod pause_dir;
mod fastexit;
mod death_exit;
mod chasegrow;
mod pushcarry;
pub mod waterwarp;
pub mod freesetup;
pub mod safeland;
pub mod squishcancel;
pub mod shell_rejump;
pub mod swim;
pub mod boo_overlap;
pub mod bitfs_pyramid;
pub mod bitfs_seesaw;
mod lllvolcano;
pub mod rng_grind;
pub mod rng_dust_burn;
pub mod rr_carpet_blj;
pub mod ledgeskip;
pub mod subtitles_tech;

/// Objectives from the technique files in this directory, per object near
/// `b`. Each technique adds one line here, guarded by `enabled("name")`.
#[allow(unused_variables)]
pub fn generate(b: &St, o: &Obj, out: &mut Vec<Arc<dyn Objective>>) {
    if enabled("kinghits") { kinghits::generate(b, o, out); }
    if enabled("whomphits") { whomphits::generate(b, o, out); }
    if enabled("lakituskip") { lakituskip::generate(b, o, out); }
    if !fastexit::long_range(b) { fastexit::generate(b, o, out); }
}

/// Objectives from the technique files in this directory, once per `b`.
/// Each technique adds one line here, guarded by `enabled("name")`.
#[allow(unused_variables)]
pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    // PU stars can be outside OBJECT_RADIUS. Scan loaded objects once here
    // for long-range FastExit only, bypassing the generic distance filter.
    if fastexit::long_range(b) && fastexit::on() {
        for o in b.objects() {
            fastexit::generate(b, o, out);
        }
    }
    if enabled("wftop") { out.extend(wftop::TopKick::new(b).map(|x| Arc::new(x) as Arc<dyn Objective>)); }
    if enabled("ccmslideskip") { out.extend(ccmslideskip::SlideSkip::new(b).map(|x| Arc::new(x) as Arc<dyn Objective>)); }
    if enabled("wfcless") { out.extend(wfcless::Cless::new(b).map(|x| Arc::new(x) as Arc<dyn Objective>)); }
    if enabled("wfclessbelow") { out.extend(wfcless::ClessBelow::new(b).map(|x| Arc::new(x) as Arc<dyn Objective>)); }
    if enabled("wallkick") { wallkick::Climb::generate(b, wallkick::Mode::WallKick, out); }
    if enabled("tjwk") { wallkick::Climb::generate(b, wallkick::Mode::Tjwk, out); }
    if enabled("wksideflip") { wallkick::Climb::generate(b, wallkick::Mode::SideFlip, out); }
    if enabled("wkredirect") { wallkick::Redirect::generate(b, out); }
    if enabled("wkchain") { wallkick::Chain::generate(b, out); }
    if enabled("diverollout") && travel::Dash::applies(b) { out.push(Arc::new(travel::Dash::new(b, travel::Move::DiveRollout))); }
    if enabled("ljchain") && travel::Dash::applies(b) { out.push(Arc::new(travel::Dash::new(b, travel::Move::LongJumpChain))); }
    if enabled("flipheight") && flip::FlipHeight::applies(b) { out.push(Arc::new(flip::FlipHeight::new(b))); }
    if enabled("islandhop") { islandhop::generate_level(b, out); }
    if enabled("owlless") { owlless::generate_level(b, out); }
    if enabled("jrbcless") { out.extend(jrbcless::PillarCannonless::new(b)); }
    if enabled("jrbcaveclip") { out.extend(jrbcaveclip::CaveClip::new(b)); }
    if enabled("jrbclesshyper") { out.extend(jrbcless::PillarHyper::new(b)); }
    if enabled("lblj") && lblj::Lblj::start(b) { out.push(Arc::new(lblj::Lblj)); }
    if enabled("star16") { star16::generate_level(b, out); }
    if enabled("star120") { star120::generate_level(b, out); }
    if enabled("pssabc") { pssabc::generate_level(b, out); }
    if enabled("cupbraking") { cupbraking::generate(b, out); }
    if enabled("hypercrawl") { hyperbuild::HyperCrawl::generate(b, out); }
    if enabled("hyperwalkbuild") { hyperbuild::HyperWalkBuild::generate(b, out); }
    if enabled("hyperholdwalk") { hyperbuild::HyperHoldWalk::generate(b, out); }
    if enabled("hypershell") { hyperbuild::HyperShell::generate(b, out); }
    if enabled("slopecarry") { hyperbuild::SlopeCarryRedirect::generate(b, out); }
    if enabled("blj") || enabled("bljspots") { blj::Blj::generate(b, out); }
    if enabled("thiblj") { thiblj::ThiBlj::generate(b, out); }
    if enabled("poleredirect") { poleredirect::PoleRedirect::generate(b, out); }
    if enabled("hyperclimb") { hyperclimb::HyperClimb::generate(b, out); }
    if enabled("hyperfly") { hyperfly::HyperFly::generate(b, out); }
    if enabled("speedchain") { speedchain::SpeedChain::generate(b, out); }
    if enabled("bljany") { bljany::BljAny::generate(b, out); }
    if enabled("hyperwalk") { hyperwalk::generate(b, out); }
    if enabled("deathexit") { death_exit::generate_level(b, out); }
    if enabled("bombclip") { bombclip::BombClip::generate(b, out); }
    if enabled("moatwarp") { moatwarp::MoatWarpBlj::generate(b, out); }
    if enabled("vcutmsblj") { vcutm_sblj::VcutmBasementSblj::generate(b, out); }
    if enabled("lakituskip") { lakituskip::generate_level(b, out); }
    if enabled("wfopener") { openers::generate_level(b, openers::Which::Wf, out); }
    if enabled("bobopener") { openers::generate_level(b, openers::Which::Bob, out); }
    if enabled("wfclimb") && obrrt_core::flags::var("OBRRT_WFCLIMB").is_ok_and(|v| v == "1") { wfclimb::generate_level(b, out); }
    if enabled("slidekick") && kicks::KickRun::applies(b) { out.push(Arc::new(kicks::KickRun::new(b, kicks::Kick::Slide))); }
    if enabled("jumpkick") && kicks::KickRun::applies(b) { out.push(Arc::new(kicks::KickRun::new(b, kicks::Kick::Jump))); }
    if enabled("safeland") { safeland::generate_level(b, out); }
    if enabled("squishcancel") { squishcancel::generate_level(b, out); }
    if enabled("shellrejump") { shell_rejump::generate_level(b, out); }
    if enabled("swimfast") { swim::generate_level(b, out); }
    if b.level == 19 && enabled("seesawcrest") { bitfs_seesaw::generate_level(b, out); }
    if b.level == 19 && enabled("pyramidoscillate") { bitfs_pyramid::generate_level(b, out); }
    if enabled("boooverlap") { boo_overlap::generate_level(b, out); }
    if enabled("lllvolcano") { lllvolcano::generate_level(b, out); }
    if enabled("pause") { pause_dir::generate_level(b, out); }
    if enabled("rnggrind") { rng_grind::RngToggle::generate_level(b, out); }
    if enabled("rngdustburn") { rng_dust_burn::RngDustBurn::generate_level(b, out); }
    if enabled("rrcarpetblj") { rr_carpet_blj::RrCarpetBlj::generate(b, out); }
    if enabled("ledgeskip") { ledgeskip::generate_level(b, out); }
    if enabled("stardanceclip") { subtitles_tech::generate_star_dance_clip(b, out); }
    if enabled("turnairwalk") { subtitles_tech::generate_turn_air_walk(b, out); }
    if travel::aim_on() { travel::generate_aim(b, out); }
    waterwarp::generate(b, out); // OBRRT_WATERWARP=1 only
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Tag {
    Movement,
    Location,
    Star,
}

impl Tag {
    pub fn name(self) -> &'static str {
        match self {
            Tag::Movement => "movement",
            Tag::Location => "location",
            Tag::Star => "star",
        }
    }
    const ALL: [Tag; 3] = [Tag::Movement, Tag::Location, Tag::Star];
}

pub struct Technique {
    pub name: &'static str,
    pub description: &'static str,
    pub tags: &'static [Tag],
    /// The course it belongs to (gLevelToCourseNumTable numbering), if any.
    pub course: Option<i16>,
}

pub const TECHNIQUES: &[Technique] = &[Technique {
    name: "wftop",
    description: "Wf::TopKick: WF star 2 from the fortress top, jump onto a tower platform, wall-kick off the tower at (569, 4715, -227) and ledge-grab the top ring (378, 5376, -334) as the TAS does; A hints",
    tags: &[Tag::Star],
    course: Some(2),
}, Technique {
    name: "ccmslideskip",
    description: "Ccm::SlideSkip: CCM star 1, wall-kick out of the slide's tube at the top (-4659, 6614, -6518) and fall ~12,500 straight to the exit room (y -5836); A hints",
    tags: &[Tag::Star],
    course: Some(4),
}, Technique {
    name: "wfcless",
    description: "Wf::Cless: WF star 6 without the cannon: fall off the walkway by the corner and ledge-grab into the wall beside the star (v19 found it)",
    tags: &[Tag::Star, Tag::Location],
    course: Some(2),
}, Technique {
    name: "wfclessbelow",
    description: "Wf::ClessBelow: WF star 6 (Blast Away the Wall) cannonless from BELOW as the 2026 120-star TAS does (f21005-21127, 4.1s from spawn): backflip onto spawn pole -> pole wall-kick + dive onto wet plateau -> double + triple jump -> 2 corner wall kicks -> quarter-step ledge-grab collect at (620, 2290, 2744)",
    tags: &[Tag::Star, Tag::Location],
    course: Some(2),
}, Technique {
    name: "gateclip",
    description: "Bobomb::GateClip: a bob-omb shoves Mario through the Chain Chomp's gate to BoB star 6 (an instance of bombclip's overlay and signature-gated progress, gate as the wall); \
                  also keeps star 6 open (soft star_blocked) for clip setups",
    tags: &[Tag::Star],
    course: Some(1),
}, Technique {
    name: "wallkick",
    description: "WallKick::Climb: reach a floor or ledge high above b (objects mark the high places), \
                  past a jump's reach, so it takes wall kicks; A hints in the kick window",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "tjwk",
    description: "TripleJumpWallKick::Climb: a triple jump then a wall kick to a floor or ledge 650-1150 above b",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "wksideflip",
    description: "WallKick::SideFlip: run at a wall, stick back (turning around), A with the stick at the wall (side flip), A on contact: a floor or ledge 350-1150 above b (objects, or +650 at b's wall); stick hints, A + stick forced on the turn and in the kick window",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "wkredirect",
    description: "WallKick::Redirect: from b at a wall, a kick as a 180° turn at 32+ keeping 0.9x the speed, towards a goal 1000 out along the wall normal; A forced in the kick window",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "wkchain",
    description: "WallKick::Chain: from b at a wall, +700 / +1500 over 3+ kicks with two wall normals 60°+ apart within 60 frames (corridor, chimney, corner); A forced in the kick window",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "diverollout",
    description: "Tech::DiveRollout: reach a point 900-2000 from b at 30+ u/frame straight-line, with a dive rollout; B/A hints",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "ljchain",
    description: "Tech::LongJumpChain: reach a point 900-2000 from b at 33+ u/frame straight-line, with 2+ long jumps; Z/A hints",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "flipheight",
    description: "Tech::FlipHeight: stand 250+ above the start within 60 frames, with a side flip or backflip; A/Z hints",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "islandhop",
    description: "IslandHop::Jump: BoB star 3 without cannon or wing cap, jump-dive off the TAS ledge (3341, 3007, -1564) or long jump off the summit corner (3072, 4097, -2559) onto the floating island; Z/A/B hints",
    tags: &[Tag::Star],
    course: Some(1),
}, Technique {
    name: "owlless",
    description: "Owlless::Cage: WF star 5 without Hoot, triple jump / double jump + wall kick from the high ground into the cage (y 4096); A hints",
    tags: &[Tag::Star, Tag::Location],
    course: Some(2),
}, Technique {
    name: "jrbcless",
    description: "Jrb::PillarCannonless: JRB star 5 without the cannon, out of the water onto the stone spire (or the ship's stern in acts 2-6), jump + wall kick off the cliff, ledge-grab the platform (y 1946); A hints",
    tags: &[Tag::Star],
    course: Some(3),
}, Technique {
    name: "jrbcaveclip",
    description: "Jrb::CaveClip: full-speed swim into the steep (floor-type) faces above the cave tunnel's mouth clips into the rock and downwarps into the tunnel/cave",
    tags: &[Tag::Location],
    course: Some(3),
}, Technique {
    name: "lblj",
    description: "Tech::Lblj: lobby BLJ past the 8-star door into the BitDW corridor with < 8 stars; stick-back + A/Z hints in long jumps; \
                  also opens the BitDW trap-floor warp from behind the door (soft door gating)",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "star16",
    description: "16-star skip Directives: Door30Blj (SBLJ past 30-star door), MipsClip (carry MIPS past 30-star door), Door50Blj (2F->3F stair BLJ past 50-star door), Climb3F, EndlessStairsBlj (BLJ up endless stairs to BitS); also softens DDD/BitFS/BitS warps once physically behind each locked door",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "star120",
    description: "120-star castle Directives: Tech::ToadHmcKnockback (Basement HMC Toad star grab + wall jump-kick -48 knockback glide onto HMC metal portal) and TtcClock::EnterAt (Upstairs TTC clock minute-hand timed entry for STOPPED/SLOW/FAST/RANDOM)",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "pssabc",
    description: "ABC Princess's Secret Slide Directives: Tech::PssAbcButtBounce (0 new A presses, 0.5xA held or strict 0xA with PSS_ABC_NO_A=1; butt-bounce on flat floor -> ACT_FREEFALL via actionTimer>30 & pos.y-floor_y>500 -> ground pound box at (-6385,-4200,5770)) and Tech::PssAbcBrakingHs (braking hyperspeed setup on PSS slopes, B escape)",
    tags: &[Tag::Location, Tag::Star],
    course: Some(20),
}, Technique {
    name: "cupbraking",
    description: "Tech::BrakingHsg (alias Tech::CUpBrakingHsg, tech alias brakinghsg): generalized 3-way act_braking HSG on all accelerating slope classes via C-Up (INPUT_FIRST_PERSON), ShallowWater (floor_y < water_level, depth <= 120, pos.y <= water_level - 40, neutral stick), and SubSlipNeutral (below slippery threshold yet slopeAccel*sin > braking_decel, neutral stick), plus flat-ground BLJ speed reversal",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "hypercrawl",
    description: "Tech::HyperCrawl: ACT_CRAWLING (0x04008448) negative-speed wall-pin builder holding Z + uphill stick on non-sliding slopes (shallow water or sub-slip where slopeAccel*sin > 1.1f), exploiting GROUND_STEP_HIT_WALL positive-only (> 10f) clamp",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "hyperwalkbuild",
    description: "Tech::HyperWalkBuild: ACT_WALKING (0x04000440) negative-speed wall-pin builder exploiting update_walking_speed() missing negative clamp and push_or_sidle_wall (> 6f) positive-only clamp",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "hyperholdwalk",
    description: "Tech::HyperHoldWalk: ACT_HOLD_WALKING / ACT_HOLD_HEAVY_WALKING negative-speed wall-pin builder while carrying an object, exploiting update_walking_speed() missing negative clamp and (> 16f / > 10f) positive-only wall clamps",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "hypershell",
    description: "Tech::HyperShell: ACT_RIDING_SHELL_GROUND (0x20810446) negative-speed slope builder exploiting update_shell_speed() missing should_begin_sliding() check (works on TERRAIN_SLIDE) and missing negative clamp (> 64f only) while avoiding wall dismount",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "slopecarry",
    description: "Tech::SlopeCarryRedirect: zero-friction common_landing_action slope carry (with ACT_*_LAND_STOP cancellation), act_decelerating C-Up / VERY_SLIPPERY wall-bounce preservation, wall-ignoring turnaround redirect, and uncapped ACT_CROUCH_SLIDE -> ACT_SLIDE_KICK (+370.5u g=-2.0 bounce) launch",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "blj",
    description: "Tech::Blj / Tech::BljRun: BLJ at TAS spots (BoB elevator to the summit and lobby left steps into CCM: rule overlay on the GA; WF stairs to the Wild Blue ledge: stick-back + A/Z hints); graded BLJ metric as progress",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "bljany",
    description: "Tech::BljAny: BLJ anywhere blj_ok holds (rising object floor, low ceiling, steep non-slippery slope, or already <= -53; ref/blj-conditions.md), one per 400 cell; GA + BLJ overlay; graded BLJ metric; success = landing <= -100 800+ away or 2500 behind by dist/60",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "moatwarp",
    description: "Tech::MoatWarpBlj (also needs OBRRT_MOATWARP=1): the 2026 TAS opening, BLJ up the castle-grounds moat bank (3442, -166, 787) to a wall stall, x1.5 per 2 frames, then one walking frame into the VCutM warp (-3379, -815, -2025) r 600; BLJ overlay + free exit; success = VCutM after a BLJ",
    tags: &[Tag::Location, Tag::Star],
    course: Some(22),
}, Technique {
    name: "bljkinds",
    description: "bljany's extra BLJ kinds (CATALOGUE G02): rising object floor without oVelY (tilted object floor or a known platform), shallow-water slope (water-100 < y < water-40, no slide test), blocked quarter step (LONG_JUMP at the floor, vy -2/-4, fv <= -3), step riser (LONG_JUMP_LAND at -53 < fv <= -20 on a flat floor: growth seen, not just a wall behind); water gate y > water-100",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "hyperwalk",
    description: "Tech::HyperWalk: steer a hyperspeed walk (|fv| >= 100) to a star / warp / door / painting / holdable / far point (stick away from the goal on the ground, at it in the air; A held + B hops; Z/B stops near it); heuristic dist/|fv|; success within 300 at |fv| > 60, star, zone change, or 3000+ away and 1500+ closer; with it on, bljany succeeds on speed only (LJ chain at fv <= -150: the hand-off); HyperWalk success and distance credit only while |fv| > 60 holds",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "kinghits",
    description: "Boss::GrabRelease: King Bob-omb (BoB star 1) hit by a punch-grab from behind released at once (any drop puts him in his thrown act 4; he loses health on landing on the summit); B hints",
    tags: &[Tag::Star],
    course: Some(1),
}, Technique {
    name: "lakituskip",
    description: "Tech::LakituSkip: castle grounds before the intro, reach the castle door without dialog 34 (the trigger box catches any ground frame in it; every landing in its z range must be on the ~10-wide bridge-edge strip outside it); keys edge (onto and along the strip) and air (crouch-slide long jump onto the strip, Z+A long-jump chain, dives); progress = depth through the box over safe states only; Lakitu::Intro not offered while on",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "slidekick",
    description: "Tech::SlideKick: reach a point 900-2400 from b, 250-800 below at 40+ u/frame or level at 27+ u/frame straight-line, with a slide kick (crouch slide, B, rollout); Z/B/A hints",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "jumpkick",
    description: "Tech::JumpKick: reach a level point 700-1600 from b at 28+ u/frame straight-line, with a jump kick (B in the air, or punch-kick on a landing frame); B/A hints",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "wfopener",
    description: "Opener::Wf: from the WF painting landing, the high ground near (3300, 1600, 2000) within 6 s (TAS: jump kick, long jump up the ramp, wall kick at (3276, 740, 3890), dive rollouts; ~2.8 s); Z/A/B hints",
    tags: &[Tag::Location],
    course: Some(2),
}, Technique {
    name: "bobopener",
    description: "Opener::Bob: from the BoB painting landing, the Chain Chomp plateau near (1600, 768, 4150) within 6 s (TAS 5.1 s with slide-kick / dive-rollout chains); A/B hints",
    tags: &[Tag::Location],
    course: Some(1),
}, Technique {
    name: "wfclimb",
    description: "Wf::FortressClimb: from the WF painting landing, the fortress top (y 3584, within 1450 of the Whomp King: a whomphits start) within 8 / 11 / 15 s (distance to the arena disc; TAS 175 frames: long jumps, wall kicks, dive rollouts, steep jumps, side-flip wall kick); progress = distance gained on long-jump / wall-kick / flip / steep-jump / dive / rollout frames only, every loss counted, minus 1 a frame (no walk credit); success needs one in the segment; Z/A/B hints; experimental: also needs OBRRT_WFCLIMB=1 (0 successes in 4 test trees)",
    tags: &[Tag::Location],
    course: Some(2),
}, Technique {
    name: "poleredirect",
    description: "Tech::PoleRedirect: hyperspeed (|vel_xz| >= 150) into a tree/pole low on its trunk keeps the speed in vel; on the IDLE frame stick + Z + C-up crouch-slides at +|v| along the stick, BRAKING keeps it, A+B jump-kicks (TAS BoB tree +380); success fv >= 0.8 stored within 10 frames; also makes blj bob-elevator succeed at the tree (300+ toward it)",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "speedchain",
    description: "Tech::SpeedChain: BoB's spawn slope into about 90 speed, kept to the elevator ramp with the Lakitu hill's chain (TAS 2026 f22397-22548).",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "hyperclimb",
    description: "Tech::HyperClimb: from fv >= 150 on the ground (crouch slide, braking, landing), jump / double jump (vy 42/52 + fv/4) to a target 300+ higher within 6000 xz (stars, ! boxes, King, BoB summit / island) or +1000; A to launch, A held rising, A on wall hit, B dive near the target; success standing on it or 1000+ up within 90 frames",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "bljspots",
    description: "Tech::BljRun at the catalogue's extra TAS BLJ spots with their exit goals: lobby centre steps -> WF, WF-room steps -> BoB, lobby left steps -> PSS, castle 1F seam -> PSS, BoB steep slope -> red-coin posts, CCM east -> chimney warp, CCM plateau -> bottom warp pad; genome steers the exit",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "jrbcavewide",
    description: "Jrb::CaveClip wide mode (needs jrbcaveclip): any submerged action at hs > 26 counts as in the bay, and states faster than 60 aim at y -850..950 (the TAS's metal surface clip at y 753, f81720); swimming keeps the -850..-150 band (a swim can't pass the wall above y 0)",
    tags: &[Tag::Location],
    course: Some(3),
}, Technique {
    name: "jrbclesshyper",
    description: "Jrb::PillarHyper: JRB star 5 the TAS way (f82451-82613): dock-slope BLJ under the rock overhang (TAS run-up rule overlay, GA press sticks; pin not reproduced in the lab), wall reversal, dive + backward rollout over the water, braking run up the spire's floor faces, steep jump onto the platform; progress = BLJ metric, then nearness to the spire at hyperspeed, then height on the spire; B/A forced in the dive/rollout windows",
    tags: &[Tag::Star],
    course: Some(3),
}, Technique {
    name: "whomphits",
    description: "Boss::WhompFast: WF star 1, the Whomp King in the minimum 114-frame cycle (TAS f16212-16510): in his cone the first frame he can attack, in the air above his back as he lands, GP on his first flat frame; progress = hits (real hp drops), then minus the predicted frame of the next hit (absolute, so idling never scores); staged through DIALOG_115 and the star; WhompKing::Pound keeps only the approach (act 0)",
    tags: &[Tag::Star],
    course: Some(2),
}, Technique {
    name: "chestfacing",
    description: "Chest::Open facing mode: progress adds the chest's facing test (Mario's yaw + 0x8000 within 0x3000 of the chest's, treasure_chest.inc.c:70), and steering detours sideways past closed wrong chests the way would face",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "bombclip",
    description: "Tech::BombClip: at a wall with a floor seen 150-300 behind it, air-throw a bob-omb towards the wall, regrab it as it bloats (hitbox 65->117), carry it facing away (it pushes Mario back ~49/frame) to the wall and release it at the hand (push up to ~110) through the wall; keyed rule overlay (release/regrab windows); progress 0 until a bloated-bob-omb push frame, then depth through the plane; success past the plane on a floor (or a star) with the bob-omb/explosion near",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "deathexit",
    description: "Tech::GrowHeldBobomb (SSL), Tech::HeldCarryStar and Tech::ArmDeathWarp: regrab a Bob-omb as it enlarges, carry it (49 a frame) to a NULL floor by an exit star, then touch the star with the death warp live",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "fastexit",
    description: "Tech::FastExit (OBRRT_FASTEXIT=1): grab a star with a death warp already queued (below a death plane's line, 20 frames, or out of bounds, 48) so the death exit replaces the star dance, kick-out and save menu (~160 frames); progress tiers doomed > over a death plane > rest",
    tags: &[Tag::Location],
    course: None,
}, Technique {
    name: "safeland",
    description: "Tech::SafeLand: cancel fall damage and 82-frame hard knockback from fast falls via late air-kick (B at fv<=28 resets peakHeight), air-dive into rollout (B at fv>28 or FREEFALL -> DIVE_SLIDE -> A), wall kick, or ledge grab; B/A hints",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "squishcancel",
    description: "Tech::SquishCancel: discover and exploit instant squish cancels (steep-surface GROUND_STEP_LEFT_GROUND un-squish and 1-frame space-release >160u action-lag cancels) into ACT_IDLE/action with squishTimer == 0 and zero damage while avoiding the 30-frame pancake penalty",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "lllvolcano",
    description: "Lll::VolcanoShortcut: LLL Volcano interior (L22 A2) double re-armed ACT_LAVA_BOOST climb off the two SURFACE_BURNING waterfall apron/ridge floor triangles ([85,335,-2833] -> [137,1395,-2892]) onto the upper walkway ([366,2551,-2658]); requires health >= 0x700",
    tags: &[Tag::Star, Tag::Location],
    course: Some(7),
}, Technique {
    name: "hyperfly",
    description: "Tech::HyperFly: Wing Cap hyperspeed flying (Launch via DJ->FTJ 6f A-cut->ACT_FLYING keeping 100% fv, DiveGain speed-building dives when high & slow, and Target flight to stars/red coins/sky places with momentum-aware fly_pd overlay)",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "pause",
    description: "Pause::DiveRecover, Pause::GtPhase and Pause::HolpFreeze",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "rnggrind",
    description: "Rng::Toggle: generalized movement-preserving RNG branching macro (0f-2f dust/skid wiggle, hop dust, water splash) to smoothly branch gRandomSeed16 mid-stage toward RngLens choke points or OBRRT_RNG_TARGETS",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "rngdustburn",
    description: "Rng::DustBurn: bounded 2-8f dust burst (180deg braking skid, Z crouch slide, short-hop landing) on a 450u leash, done after >=12 RNG calls or a --rng-targets hit; only in hubs L6/L26 or with --rng-targets (pair with HubDustLane)",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "thiblj",
    description: "Tech::ThiBlj: Tiny-Huge Island Huge Island (L13A1) BLJs decoded from 7310M (US & JP): two-stage beach/mid-hill slope BLJ -> Red Coin Cave (L13A3), low-ceiling overhang BLJ -> island-wide HyperWalk, and east 7-deg ramp BLJ -> Koopa the Quick Flag",
    tags: &[Tag::Location, Tag::Star],
    course: Some(13),
}, Technique {
    name: "vcutmsblj",
    description: "Tech::VcutmBasementSblj: VCutM (L18A1) SE rising-platform SBLJ (~1.11M slideVel conservation across pit warp) -> Castle Grounds (L16A1) shallow moat-bank Z-exit -> analytical 2-hop dry-PU transfer (y=-511) -> 1-frame Q-step into undrained Basement Moat Door -> Basement (L6A3) (US & JP)",
    tags: &[Tag::Location],
    course: Some(22),
}, Technique {
    name: "shellrejump",
    description: "Tech::ShellRejump: 1-frame A press on ACT_RIDING_SHELL_GROUND landing from ACT_RIDING_SHELL_JUMP to preserve >64 u/f shell speed with free stick + C-Up steering",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "swimfast",
    description: "Swim::Breaststroke: optimal 27.55 u/f underwater breaststroke cadence (7f A-hold + 6f release + 7f SWIMMING_END) with free stick steering",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "seesawcrest",
    description: "BitFS::SeesawCrest: load the seesaw and walk to its elevated edge",
    tags: &[Tag::Location],
    course: Some(17),
}, Technique {
    name: "pyramidoscillate",
    description: "BitFS::PyramidOscillate: build tilt across Pyramid 2 without jumping",
    tags: &[Tag::Location],
    course: Some(17),
}, Technique {
    name: "boooverlap",
    description: "Tech::BooOverlap: align any bhvGhostHuntBoo / bhvMerryGoRoundBoo pair in BBH so both enter oAction==4 simultaneously (merging DIALOG_107, -51f to -100f+) while preserving airborne/ledge height",
    tags: &[Tag::Star, Tag::Location],
    course: Some(5),
}, Technique {
    name: "rrcarpetblj",
    description: "Tech::RrCarpetBlj: Rainbow Ride Star #2 (Big House) rising-carpet BLJ at x=-1576, z=-70.82 with Trap-1 ceiling/floor guard (y>=2051), Trap-2 OOB guard, deterministic 0x2000 0.98x speed dialing, PU(-2,-2) launch, 0/1/2-decel 180-deg return, and Big House GP star grab",
    tags: &[Tag::Location, Tag::Star],
    course: Some(15),
}, Technique {
    name: "ledgeskip",
    description: "Tech::LedgeSkip: generalized ledge-grab skip targeting 17f ACT_LEDGE_GRAB/ACT_LEDGE_CLIMB_FAST pockets via dive-rollout, jump-kick, wall-kick, double-jump, or sideflip air-cancel directly onto higher floors within 300u (dy 40..320)",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "stardanceclip",
    description: "Tech::StarDanceClip: rollout into a nearby elevated star so ACT_FALL_AFTER_STAR_GRAB enables +180u ledge-grab snap onto higher ledges with 0 A-presses (ABC Part 4 / WF Tower 0xA)",
    tags: &[Tag::Movement],
    course: None,
}, Technique {
    name: "turnairwalk",
    description: "Tech::TurnAroundAirWalk: trigger ACT_TURNING_AROUND at a ledge edge so leaving ground + finishing turn yields 1f midair ACT_WALKING (Unopenable Door exploit)",
    tags: &[Tag::Movement],
    course: None,
}];

static ENABLED: OnceLock<HashSet<&'static str>> = OnceLock::new();

/// Parses an `OBRRT_TECH` value into the set of enabled technique names.
pub fn parse(spec: &str) -> Result<HashSet<&'static str>, String> {
    let words: Vec<&str> = spec.split(',').map(str::trim).filter(|s| !s.is_empty()).collect();
    // A list that starts with a removal starts from everything.
    let mut set: HashSet<&'static str> = match words.first() {
        Some(w) if w.starts_with('-') => TECHNIQUES.iter().map(|t| t.name).collect(),
        _ => HashSet::new(),
    };
    for raw in words {
        let (remove, word) = match raw.strip_prefix('-') {
            Some(w) => (true, w),
            None => (false, raw),
        };
        let names: Vec<&'static str> = match word {
            "all" => TECHNIQUES.iter().map(|t| t.name).collect(),
            "none" => {
                set.clear();
                continue;
            }
            "brakinghsg" => vec!["cupbraking"],
            _ => {
                if let Some(tag) = Tag::ALL.iter().find(|t| t.name() == word) {
                    TECHNIQUES.iter().filter(|t| t.tags.contains(tag)).map(|t| t.name).collect()
                } else if let Some(t) = TECHNIQUES.iter().find(|t| t.name == word) {
                    vec![t.name]
                } else {
                    return Err(format!("OBRRT_TECH: unknown technique or tag {word:?}"));
                }
            }
        };
        for n in names {
            if remove {
                set.remove(n);
            } else {
                set.insert(n);
            }
        }
    }
    Ok(set)
}

/// Sets the enabled techniques once, before the search starts. Without a
/// call every technique is on (`all`).
pub fn configure(spec: &str) -> Result<(), String> {
    let set = parse(spec)?;
    ENABLED.set(set).map_err(|_| "techniques already configured".to_string())
}

/// The enabled techniques' names (for the run's log).
pub fn enabled_names() -> Vec<&'static str> {
    TECHNIQUES.iter().map(|t| t.name).filter(|n| enabled(n)).collect()
}

/// Whether technique `name` is on.
pub fn enabled(name: &str) -> bool {
    match ENABLED.get() {
        Some(set) => set.contains(name),
        None => true,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn specs() {
        assert!(parse("all").unwrap().contains("gateclip"));
        assert!(parse("none").unwrap().is_empty());
        assert!(!parse("all,-star").unwrap().contains("gateclip"));
        assert!(parse("star").unwrap().contains("gateclip"));
        assert!(!parse("movement").unwrap().contains("gateclip"));
        assert!(parse("location,gateclip").unwrap().contains("gateclip"));
        assert!(!parse("all,-gateclip").unwrap().contains("gateclip"));
        assert!(!parse("-gateclip").unwrap().contains("gateclip"));
        assert_eq!(parse("-gateclip").unwrap().len(), TECHNIQUES.len() - 1);
        assert!(parse("-movement").unwrap().contains("gateclip"));
        assert!(parse("gateclip,none").unwrap().is_empty());
        assert!(parse("bogus").is_err());
        // New speed-building techniques and `brakinghsg` alias for `cupbraking`.
        assert!(parse("brakinghsg").unwrap().contains("cupbraking"));
        assert!(!parse("all,-brakinghsg").unwrap().contains("cupbraking"));
        for name in ["hypercrawl", "hyperwalkbuild", "hyperholdwalk", "hypershell", "slopecarry", "squishcancel"] {
            assert!(parse(name).unwrap().contains(name));
            assert!(parse("movement").unwrap().contains(name));
        }
    }
}

/// Synthetic states for the technique and extra objectives' unit tests.
#[cfg(test)]
pub(crate) mod testkit {
    use std::sync::Arc;

    use obrrt_core::{Obj, ObjId, St, course_of_level};

    /// Walking (moving, on the ground).
    pub const ACT_WALKING: u32 = 0x0400_0440;

    /// Mario alive at `pos` in `(level, area)`, in `action`, frame 0, no
    /// stars, objects read (empty).
    pub fn st(level: u32, area: u8, pos: [f32; 3], action: u32) -> St {
        St {
            frame: 0,
            pos,
            vel: [0.0; 3],
            forward_vel: 0.0,
            slide_vel: [0.0; 2],
            yaw: 0,
            pitch: 0,
            angle_vel: [0; 3],
            water_level: -11000,
            cam_yaw: 0, cam_selection: 0, cam_movement_flags: 0,
            action,
            mario_flags: 0,
            holding: false,
            invinc_timer: 0, holp: [0.; 3],
            held_slot: None, held_radius: 0.0,
            red_coins: 0,
            level: level as u16,
            area,
            act: 1,
            course: course_of_level(level),
            stars: 0,
            keys: 0,
            coins: 0,
            lives: 4,
            health: 0x880,
            play_mode: 0,
            delayed_warp_op: 0,
            delayed_warp_timer: 0,
            transition: 0,
            dialog: -1,
            dialog_choice: false,
            menu_line: 0,
            menu_mode: -1,
            act_select: false,
            act_init: 0,
            act_cursor: 0,
            dialog_state: 0,
            dialog_last_page: false,
            menu_timer: 0,
            floor_y: pos[1],
            ceil_y: 20000.0,
            floor_type: 0,
            floor_normal: [0.0, 1.0, 0.0],
            ceil_normal: [0.0; 3],
            floor_obj: None,
            ceil_obj: None,
            floor_obj_vy: None,
            floor_obj_y: None,
            squish_timer: 0,
            action_timer: 0, action_state: 0, prev_action: 0, cannon_base_yaw: None, cap_timer: 0,
            wall_normal: None,
            course_stars: [0; 25],
            save_flags: 0,
            ttc_speed: 0, rng_seed: 0, global_timer: 0, time_stop: 0, prev_button: 0,
            objects: Some(Arc::new(Vec::new())),
        }
    }

    /// An object `bhv` (by name; 1 if the table doesn't know it) at `pos`,
    /// home there, in `action` with `health`.
    pub fn obj(bhv: &str, slot: u16, pos: [f32; 3], action: i32, health: i32) -> Obj {
        let b = obrrt_core::bhv_addr(bhv).unwrap_or(1);
        Obj {
            id: ObjId { bhv: b, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] },
            slot,
            bhv: b,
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

    /// `s` with `objs` as its objects.
    pub fn with(mut s: St, objs: Vec<Obj>) -> St {
        s.objects = Some(Arc::new(objs));
        s
    }
}
