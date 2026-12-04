//! Real SM64 WASM battle-test harness for new/upgraded directives & movement policies.
//!
//! Replays exact starting states from real human TAS `.m64` files
//! (`tasvideos-6943M-16star.m64` and `tasvideos-7310M-120star.m64`) on
//! `baserom.us.z64` and runs the real `obrrt_search::ga::Worker` and movement
//! policies against every target directive.
//!
//! Usage:
//!   OBRRT_MOVES=1 OBRRT_MOVE_GA=1 OBRRT_MOVES_EXTRA=1 OBRRT_MOVES_MODES=1 \
//!   OBRRT_TECH=all OBRRT_RED_V2=1 OBRRT_GOAL_WIDE=1 \
//!   cargo run --release -p obrrt-run --bin directive_battletest -- [rom] [m64_16] [m64_120]

use std::f32::consts::TAU;
use std::sync::Arc;
use std::time::Instant;

use anyhow::{Context, Result, bail};
use obrrt_core::buttons::{A_BUTTON, Z_TRIG};
use obrrt_core::layout::{
    ACT_FLAG_INVULNERABLE, LEVEL_BOB, LEVEL_BOWSER_1, LEVEL_BOWSER_2, LEVEL_BOWSER_3, LEVEL_CASTLE,
    LEVEL_CASTLE_GROUNDS, LEVEL_LLL, LEVEL_TOTWC, LEVEL_TTC, LEVEL_VCUTM, LEVEL_WF,
};
use obrrt_core::{Arrival, GamePad, Generator, Objective, St, check_layout, dist, read_state, start_eta};
use obrrt_objectives::Registry;
use obrrt_objectives::moves::policies::{POLICIES, Policy};
use obrrt_search::ga::{Fitness, GaParams, Worker};
use rand::SeedableRng;
use rand::rngs::SmallRng;
use sm64_binds::{SM64Game, SM64GameGenerator, SaveState};

const DEFAULT_ROM: &str = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64";
const DEFAULT_M64_16: &str = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-6943M-16star.m64";
const DEFAULT_M64_120: &str = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64";

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_FINISH_TURNING_AROUND: u32 = 0x0000_0444;
const ACT_JUMP: u32 = 0x0300_0880;
const ACT_DOUBLE_JUMP: u32 = 0x0300_0881;
const ACT_SIDE_FLIP: u32 = 0x0100_0887;
const ACT_LONG_JUMP: u32 = 0x0300_0888;
const ACT_LONG_JUMP_LAND: u32 = 0x0000_0479;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;
const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_WALL_KICK_AIR: u32 = 0x0300_0886;
const ACT_HOLDING_POLE: u32 = 0x0810_0340;
const ACT_LAVA_BOOST: u32 = 0x0102_08B7;
const ACT_LAVA_BOOST_LAND: u32 = 0x0800_0239;
const ACT_FLYING: u32 = 0x1088_0899;
const ACT_HOLDING_BOWSER: u32 = 0x0000_0391;
const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
const ACT_SOFT_BONK: u32 = 0x0102_08B6;
const MARIO_WING_CAP: u32 = 0x08;

const SEEDS_5: [u64; 5] = [101, 202, 303, 404, 505];

#[derive(Clone)]
struct SavedState {
    label: String,
    st: St,
    save: SaveState,
}

impl SavedState {
    fn summary(&self) -> String {
        let s = &self.st;
        format!(
            "f={} L{} A{} pos=({:.0},{:.0},{:.0}) vel=({:.1},{:.1},{:.1}) fv={:.1} act={:#010x} stars={} hp={:#x} flags={:#x}",
            s.frame,
            s.level,
            s.area,
            s.pos[0],
            s.pos[1],
            s.pos[2],
            s.vel[0],
            s.vel[1],
            s.vel[2],
            s.forward_vel,
            s.action,
            s.stars,
            s.health,
            s.mario_flags
        )
    }
}

struct ScoreRow {
    directive: String,
    state: String,
    passed: usize,
    attempts: usize,
    best_frames: String,
    key_metrics: String,
    diagnosis: String,
}

fn load_m64(path: &str) -> Result<Vec<GamePad>> {
    let bytes = std::fs::read(path).with_context(|| format!("reading {path}"))?;
    let body = if bytes.len() >= 0x400 && &bytes[..4] == b"M64\x1a" {
        let u32_at = |i: usize| u32::from_le_bytes(bytes[i..i + 4].try_into().unwrap());
        let samples = u32_at(0x18) as usize;
        let data = &bytes[0x400..];
        &data[..(samples * 4).min(data.len() / 4 * 4)]
    } else {
        &bytes[..bytes.len() / 4 * 4]
    };
    Ok(body
        .chunks_exact(4)
        .map(|c| GamePad::new(u16::from_be_bytes([c[0], c[1]]), c[2] as i8, c[3] as i8))
        .collect())
}

fn hdist_pts(a: [f32; 3], b: [f32; 3]) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

fn gen_objs(st: &St) -> Vec<Arc<dyn Objective>> {
    let mut rng = SmallRng::seed_from_u64(42);
    Registry
        .generate(st, &mut rng)
        .into_iter()
        .filter(|o| o.exists_in(st) && o.base_criteria(st) && o.modal() == st.modal())
        .collect()
}

fn find_obj(st: &St, kind: &str) -> Option<Arc<dyn Objective>> {
    gen_objs(st).into_iter().find(|o| o.kind() == kind)
}

fn find_obj_pred(st: &St, pred: impl Fn(&dyn Objective) -> bool) -> Option<Arc<dyn Objective>> {
    gen_objs(st).into_iter().find(|o| pred(o.as_ref()))
}

/// Generates Bowser objectives strictly via real `Registry::generate` (no bypass).
fn find_bowser_obj(st: &St, kind: &str) -> (Option<Arc<dyn Objective>>, bool) {
    match find_obj(st, kind) {
        Some(o) => (Some(o), true),
        None => (None, false),
    }
}

fn want_section(name: &str) -> bool {
    match std::env::var("BATTLETEST_ONLY") {
        Ok(val) if !val.trim().is_empty() => {
            val.split(',').any(|tok| name.to_ascii_lowercase().contains(&tok.trim().to_ascii_lowercase()))
        }
        _ => true,
    }
}

fn default_ga_params() -> GaParams {
    let env = |k: &str| std::env::var(k).ok();
    GaParams {
        scale: env("OBRRT_GA_SCALE").and_then(|v| v.parse().ok()).unwrap_or(3.0),
        fitness: Fitness::Steps,
        new_ops: env("OBRRT_GA_NEW").is_none_or(|v| v == "1"),
        pink: env("OBRRT_PINK").and_then(|v| v.parse().ok()).unwrap_or(0.0),
        per_objective_budget: env("OBRRT_GA_BUDGET").is_some_and(|v| v == "1"),
    }
}

fn par_map<T: Sync, S, R: Send>(
    items: &[T],
    init: impl Fn() -> S + Sync,
    f: impl Fn(&mut S, &T) -> Result<R> + Sync,
) -> Result<Vec<R>> {
    let threads = std::env::var("RAYON_NUM_THREADS")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or_else(|| std::thread::available_parallelism().map_or(1, |n| n.get()))
        .clamp(1, items.len().max(1));
    let next = std::sync::atomic::AtomicUsize::new(0);
    let out: Vec<std::sync::Mutex<Option<Result<R>>>> =
        items.iter().map(|_| std::sync::Mutex::new(None)).collect();
    std::thread::scope(|sc| {
        for _ in 0..threads {
            sc.spawn(|| {
                let mut st = init();
                loop {
                    let i = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                    if i >= items.len() {
                        break;
                    }
                    *out[i].lock().unwrap() = Some(f(&mut st, &items[i]));
                }
            });
        }
    });
    out.into_iter().map(|m| m.into_inner().unwrap().unwrap()).collect()
}

fn replay_traj(
    game: &mut SM64Game,
    start: &SavedState,
    inputs: &[GamePad],
    need_objects: bool,
) -> Result<Vec<St>> {
    game.load_state(&start.save)?;
    let mut traj = Vec::with_capacity(inputs.len() + 1);
    traj.push(start.st.clone());
    for (i, &p) in inputs.iter().enumerate() {
        game.step_game(p)?;
        let last = i + 1 == inputs.len();
        traj.push(read_state(game, start.st.frame + i as u32 + 1, need_objects || last));
    }
    Ok(traj)
}

#[derive(Clone)]
struct Extracted6943 {
    grounds_walk: Option<SavedState>,
    grounds_jump: Option<SavedState>,
    lobby_0star_spawn: Option<SavedState>,
    lobby_0star_in_trig: Option<SavedState>,
    lobby_east_stairs: Option<SavedState>,
    lll_a1_red_entry: Option<SavedState>,
    lll_volcano_entry: Option<SavedState>,
    castle_2f_entry: Option<SavedState>,
    castle_3f_ttc: Option<SavedState>,
    blj50_neg_hs_land: Option<SavedState>,
    ledge_grab_state: Option<SavedState>,
    bowser1_start: Option<SavedState>,
    bowser1_hold: Option<SavedState>,
    bowser2_start: Option<SavedState>,
    bowser2_hold: Option<SavedState>,
    bowser3_start: Option<SavedState>,
    bowser3_hold: Option<SavedState>,
    bowser3_defeated: Option<SavedState>,
}

#[derive(Clone)]
struct Extracted7310 {
    wf_spawn: Option<SavedState>,
    wf_wet_plateau: Option<SavedState>,
    wf_chimney: Option<SavedState>,
    wf_tj_takeoff: Option<SavedState>,
    lll_volcano_entry: Option<SavedState>,
    totwc_fly_dive: Option<SavedState>,
    totwc_fly_target: Option<SavedState>,
    bob_hyperfly_24286: Option<SavedState>,
    bob_hyperfly_28924: Option<SavedState>,
    bob_hyperfly_in_air: Option<SavedState>,
    cap_switch_state: Option<SavedState>,
    ledge_grab_state: Option<SavedState>,
}

fn extract_6943(game_gen: &SM64GameGenerator, m64_path: &str) -> Result<Extracted6943> {
    let pads = load_m64(m64_path)?;
    eprintln!("[extract] Replaying 6943M ({} frames)...", pads.len());
    let mut game = game_gen.create_game()?;
    let mut checked = false;
    let mut ex = Extracted6943 {
        grounds_walk: None,
        grounds_jump: None,
        lobby_0star_spawn: None,
        lobby_0star_in_trig: None,
        lobby_east_stairs: None,
        lll_a1_red_entry: None,
        lll_volcano_entry: None,
        castle_2f_entry: None,
        castle_3f_ttc: None,
        blj50_neg_hs_land: None,
        ledge_grab_state: None,
        bowser1_start: None,
        bowser1_hold: None,
        bowser2_start: None,
        bowser2_hold: None,
        bowser3_start: None,
        bowser3_hold: None,
        bowser3_defeated: None,
    };

    let lll_red_marker = [-4400.0f32, 350.0, 250.0];

    for (i, &p) in pads.iter().enumerate() {
        game.step_game(p)?;
        let f = i as u32 + 1;
        let s = read_state(&game, f, false);
        if !checked && s.level != 0 && s.action != 0 {
            check_layout(&game)?;
            checked = true;
        }
        if !s.controllable() || !s.alive() {
            continue;
        }

        if ex.ledge_grab_state.is_none() && s.action == ACT_LEDGE_GRAB {
            let full = read_state(&game, f, true);
            ex.ledge_grab_state = Some(SavedState { label: "ledge_grab_6943".into(), st: full, save: game.save_state() });
        }

        // Castle Grounds flat walking & jump states for Policy tests
        if ex.grounds_walk.is_none()
            && s.level as u32 == LEVEL_CASTLE_GROUNDS
            && s.area == 1
            && s.action == ACT_WALKING
            && s.forward_vel >= 24.0
            && s.floor_normal[1] >= 0.999
            && s.pos[2] < 5500.0
        {
            let full = read_state(&game, f, true);
            ex.grounds_walk = Some(SavedState { label: "grounds_walk".into(), st: full, save: game.save_state() });
        }
        if ex.grounds_jump.is_none()
            && s.level as u32 == LEVEL_CASTLE_GROUNDS
            && s.area == 1
            && s.action == ACT_JUMP
            && s.vel[1] >= 16.0
            && (12.0..=27.5).contains(&s.forward_vel)
        {
            let full = read_state(&game, f, true);
            ex.grounds_jump = Some(SavedState { label: "grounds_jump".into(), st: full, save: game.save_state() });
        }

        // Castle Lobby 0-star spawn
        if s.level as u32 == LEVEL_CASTLE && s.area == 1 && s.stars == 0 {
            if ex.lobby_0star_spawn.is_none() {
                let full = read_state(&game, f, true);
                ex.lobby_0star_spawn = Some(SavedState { label: "lobby_0star_spawn".into(), st: full, save: game.save_state() });
            }
            if ex.lobby_0star_in_trig.is_none() {
                let full = read_state(&game, f, true);
                if find_obj(&full, "Trick::BljClip::lobby_jrb_3star_blj").is_some() {
                    ex.lobby_0star_in_trig = Some(SavedState { label: "lobby_0star_trig".into(), st: full, save: game.save_state() });
                }
            }
        }

        // LLL Area 1 red coin puzzle entry (on the red-coin visit f >= 11164, red_coins == 0, near puzzle entry)
        if ex.lll_a1_red_entry.is_none()
            && f >= 11_164
            && s.level as u32 == LEVEL_LLL
            && s.area == 1
            && s.red_coins == 0
            && hdist_pts(s.pos, lll_red_marker) < 2300.0
            && s.action & obrrt_core::layout::ACT_FLAG_AIR == 0
        {
            let full = read_state(&game, f, true);
            if find_obj(&full, "RedCoin::Next").is_some() {
                ex.lll_a1_red_entry = Some(SavedState {
                    label: "lll_a1_red_entry".into(),
                    st: full,
                    save: game.save_state(),
                });
            }
        }

        // LLL Area 2 Volcano entry
        if ex.lll_volcano_entry.is_none()
            && s.level as u32 == LEVEL_LLL
            && s.area == 2
            && !s.has_star(7, 4)
            && s.health >= 0x700
        {
            let full = read_state(&game, f, true);
            if find_obj(&full, "Lll::VolcanoShortcut").is_some() {
                ex.lll_volcano_entry = Some(SavedState {
                    label: "lll_volcano_entry".into(),
                    st: full,
                    save: game.save_state(),
                });
            }
        }

        // Castle Upstairs 2F entry (Door50Blj) & flat-ground negative hyperspeed landing (f=21147)
        if s.level as u32 == LEVEL_CASTLE && s.area == 2 {
            if ex.castle_2f_entry.is_none() && s.has_key_2() && s.stars < 50 && s.pos[2] < 4950.0 {
                let full = read_state(&game, f, true);
                if find_obj(&full, "Tech::Door50Blj").is_some() {
                    ex.castle_2f_entry = Some(SavedState {
                        label: "castle_2f_entry".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
            if ex.blj50_neg_hs_land.is_none()
                && s.pos[2] > 4500.0
                && s.action == 0x0C40_0201
                && s.forward_vel <= -100.0
                && s.floor_normal[1] >= 0.9971
            {
                let full = read_state(&game, f, true);
                if find_obj_pred(&full, |o| o.kind() == "Tech::CUpBrakingHsg" && o.key().starts_with("cupbraking:flat:")).is_some() {
                    ex.blj50_neg_hs_land = Some(SavedState {
                        label: "blj50_neg_hs_land".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
            if ex.castle_3f_ttc.is_none() && s.pos[2] > 5050.0 && s.pos[1] >= 2200.0 {
                let full = read_state(&game, f, true);
                ex.castle_3f_ttc = Some(SavedState {
                    label: "castle_3f_room".into(),
                    st: full,
                    save: game.save_state(),
                });
            }
        }

        // Bowser 1, 2, 3 (check via find_bowser_obj so we capture them even with lib.rs:222 bug!)
        let lvl = s.level as u32;
        if lvl == LEVEL_BOWSER_1 {
            if ex.bowser1_start.is_none() && !s.holding && s.dialog < 0 {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::GrabTail").0.is_some() {
                    ex.bowser1_start = Some(SavedState { label: "B1_start".into(), st: full, save: game.save_state() });
                }
            }
            if ex.bowser1_hold.is_none() && s.action == ACT_HOLDING_BOWSER {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::ThrowAtBomb").0.is_some() {
                    ex.bowser1_hold = Some(SavedState { label: "B1_hold".into(), st: full, save: game.save_state() });
                }
            }
        } else if lvl == LEVEL_BOWSER_2 {
            if ex.bowser2_start.is_none() && !s.holding && s.dialog < 0 {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::GrabTail").0.is_some() {
                    ex.bowser2_start = Some(SavedState { label: "B2_start".into(), st: full, save: game.save_state() });
                }
            }
            if ex.bowser2_hold.is_none() && s.action == ACT_HOLDING_BOWSER {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::ThrowAtBomb").0.is_some() {
                    ex.bowser2_hold = Some(SavedState { label: "B2_hold".into(), st: full, save: game.save_state() });
                }
            }
        } else if lvl == LEVEL_BOWSER_3 {
            if ex.bowser3_start.is_none() && !s.holding && s.dialog < 0 {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::GrabTail").0.is_some() {
                    ex.bowser3_start = Some(SavedState { label: "B3_start".into(), st: full, save: game.save_state() });
                }
            }
            if ex.bowser3_hold.is_none() && s.action == ACT_HOLDING_BOWSER {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::ThrowAtBomb").0.is_some() {
                    ex.bowser3_hold = Some(SavedState { label: "B3_hold".into(), st: full, save: game.save_state() });
                }
            }
            if ex.bowser3_defeated.is_none() && s.dialog < 0 {
                let full = read_state(&game, f, true);
                if find_bowser_obj(&full, "Bowser::Defeated").0.is_some() {
                    ex.bowser3_defeated = Some(SavedState {
                        label: "B3_defeated".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
        }
    }

    // Steer cleanly in real WASM from lobby_0star_spawn (stars == 0) into trigger_region and to east red stairs [500, 120, -229]!
    if let Some(ref l0) = ex.lobby_0star_spawn {
        game.load_state(&l0.save)?;
        obrrt_core::mover::publish();
        let mover = obrrt_core::mover::mover().expect("mover installed");
        let mut cur = l0.st.clone();
        let mut f = l0.st.frame;
        let east_ref = [500.0f32, 120.0, -229.0];
        let waypoints = [[-200.0f32, 0.0, 900.0], [320.0, 100.0, 320.0], [500.0, 120.0, -229.0]];
        let mut wp_i = 0;
        for step in 0..320 {
            if hdist_pts(cur.pos, waypoints[wp_i]) < 150.0 && wp_i + 1 < waypoints.len() {
                wp_i += 1;
            }
            let pad = mover.control(&cur, waypoints[wp_i], Arrival::Stop, 0, step, 4, None);
            game.step_game(pad)?;
            f += 1;
            cur = read_state(&game, f, false);
            if ex.lobby_0star_in_trig.is_none() && cur.controllable() && hdist_pts(cur.pos, [320.0, 100.0, 220.0]) < 1700.0 {
                let full = read_state(&game, f, true);
                if find_obj(&full, "Trick::BljClip::lobby_jrb_3star_blj").is_some() {
                    ex.lobby_0star_in_trig = Some(SavedState {
                        label: "lobby_0star(in_trig)".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
            if ex.lobby_east_stairs.is_none() && cur.controllable() && hdist_pts(cur.pos, east_ref) < 220.0 {
                let full = read_state(&game, f, true);
                if find_obj(&full, "Trick::BljClip::lobby_jrb_3star_blj").is_some() {
                    ex.lobby_east_stairs = Some(SavedState {
                        label: "lobby_east_stairs".into(),
                        st: full,
                        save: game.save_state(),
                    });
                    break;
                }
            }
        }
    }

    // Walk cleanly in real WASM from the Castle 3F entry right up to the TTC clock face [-205, 2253, 6820]!
    if let Some(ref c3) = ex.castle_3f_ttc.clone() {
        if find_obj(&c3.st, "TtcClock::EnterAt").is_none() {
            game.load_state(&c3.save)?;
            obrrt_core::mover::publish();
            let mover = obrrt_core::mover::mover().expect("mover installed");
            let mut cur = c3.st.clone();
            let mut f = c3.st.frame;
            let ttc_wait = [-205.0f32, 2253.0, 6820.0];
            for step in 0..220 {
                let pad = mover.control(&cur, ttc_wait, Arrival::Stop, 0, step, 4, None);
                game.step_game(pad)?;
                f += 1;
                cur = read_state(&game, f, false);
                if cur.level as u32 == LEVEL_CASTLE && cur.area == 2 && cur.controllable() && hdist_pts(cur.pos, ttc_wait) < 400.0 {
                    let full = read_state(&game, f, true);
                    if find_obj(&full, "TtcClock::EnterAt").is_some() {
                        ex.castle_3f_ttc = Some(SavedState {
                            label: "castle_3f_ttc".into(),
                            st: full,
                            save: game.save_state(),
                        });
                        break;
                    }
                }
            }
        }
    }

    Ok(ex)
}

fn extract_7310(
    game_gen: &SM64GameGenerator,
    m64_path: &str,
    need_lll_volcano: bool,
) -> Result<Extracted7310> {
    let pads = load_m64(m64_path)?;
    let limit = if need_lll_volcano { pads.len() } else { pads.len().min(32_000) };
    eprintln!("[extract] Replaying 7310M (up to {} / {} frames)...", limit, pads.len());
    let mut game = game_gen.create_game()?;

    let mut ex = Extracted7310 {
        wf_spawn: None,
        wf_wet_plateau: None,
        wf_chimney: None,
        wf_tj_takeoff: None,
        lll_volcano_entry: None,
        totwc_fly_dive: None,
        totwc_fly_target: None,
        bob_hyperfly_24286: None,
        bob_hyperfly_28924: None,
        bob_hyperfly_in_air: None,
        cap_switch_state: None,
        ledge_grab_state: None,
    };

    for (i, &p) in pads[..limit].iter().enumerate() {
        game.step_game(p)?;
        let f = i as u32 + 1;
        let s = read_state(&game, f, false);
        if !s.controllable() || !s.alive() {
            continue;
        }

        if ex.ledge_grab_state.is_none() && s.action == ACT_LEDGE_GRAB {
            let full = read_state(&game, f, true);
            ex.ledge_grab_state = Some(SavedState { label: "ledge_grab_7310".into(), st: full, save: game.save_state() });
        }

        // Unpressed CapSwitch in VCutM (18) or TotWC (29) near the switch (for CapSwitch::CutsceneSkip)
        if ex.cap_switch_state.is_none()
            && matches!(s.level as u32, LEVEL_VCUTM | LEVEL_TOTWC)
            && s.action & obrrt_core::layout::ACT_FLAG_AIR == 0
        {
            let full = read_state(&game, f, true);
            let near_sw = full.objects().iter().any(|o| {
                o.bhv_name() == "bhvCapSwitch"
                    && matches!(o.action, 0 | 1)
                    && dist(full.pos, o.pos) < 900.0
            });
            if near_sw && find_obj(&full, "CapSwitch::CutsceneSkip").is_some() {
                ex.cap_switch_state = Some(SavedState {
                    label: if s.level as u32 == LEVEL_VCUTM { "vcutm_capswitch".into() } else { "totwc_capswitch".into() },
                    st: full,
                    save: game.save_state(),
                });
            }
        }

        // TotWC ACT_FLYING (around f=13758)
        if s.level as u32 == LEVEL_TOTWC && s.area == 1 && (s.mario_flags & MARIO_WING_CAP) != 0 && s.action == ACT_FLYING {
            if ex.totwc_fly_dive.is_none() && s.forward_vel < 90.0 && (s.pos[1] - s.floor_y) > 700.0 {
                let full = read_state(&game, f, true);
                if find_obj_pred(&full, |o| o.kind() == "Tech::HyperFly" && o.key().contains(" dive ")).is_some() {
                    ex.totwc_fly_dive = Some(SavedState {
                        label: "totwc_fly_dive".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
            if ex.totwc_fly_target.is_none() && s.forward_vel >= 60.0 {
                let full = read_state(&game, f, true);
                if find_obj_pred(&full, |o| {
                    o.kind() == "Tech::HyperFly" && !o.key().ends_with(" launch") && !o.key().contains(" dive ")
                })
                .is_some()
                {
                    ex.totwc_fly_target = Some(SavedState {
                        label: "totwc_fly_target".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
        }

        // WF Star 6 ClessBelow states (f=21004..21127, stars >= 18)
        if s.level as u32 == LEVEL_WF && s.area == 1 && !s.has_star(2, 5) && f >= 20_950 {
            if ex.wf_spawn.is_none() {
                let full = read_state(&game, f, true);
                if find_obj(&full, "Wf::ClessBelow").is_some() {
                    ex.wf_spawn = Some(SavedState { label: "wf_spawn".into(), st: full, save: game.save_state() });
                }
            } else {
                if ex.wf_wet_plateau.is_none() && s.pos[1] >= 900.0 && s.pos[2] < 3800.0 {
                    let full = read_state(&game, f, true);
                    if find_obj(&full, "Wf::ClessBelow").is_some() {
                        ex.wf_wet_plateau = Some(SavedState {
                            label: "wf_wet_plateau".into(),
                            st: full,
                            save: game.save_state(),
                        });
                    }
                }
                if ex.wf_chimney.is_none() && s.pos[1] >= 950.0 && s.pos[2] < 3400.0 {
                    let full = read_state(&game, f, true);
                    if find_obj(&full, "Wf::ClessBelow").is_some() {
                        ex.wf_chimney = Some(SavedState {
                            label: "wf_chimney".into(),
                            st: full,
                            save: game.save_state(),
                        });
                    }
                }
                if ex.wf_tj_takeoff.is_none() && s.action == ACT_DOUBLE_JUMP_LAND && s.pos[2] < 3400.0 {
                    let full = read_state(&game, f, true);
                    if find_obj(&full, "Wf::ClessBelow").is_some() {
                        ex.wf_tj_takeoff = Some(SavedState {
                            label: "wf_tj_takeoff".into(),
                            st: full,
                            save: game.save_state(),
                        });
                    }
                }
            }
        }

        // BoB Wing-Cap hyperspeed: f=24286 (ACT_DOUBLE_JUMP), f=24297 (ACT_FLYING), f=28924 (ACT_FREEFALL_LAND)
        if s.level as u32 == LEVEL_BOB && s.area == 1 && (s.mario_flags & MARIO_WING_CAP) != 0 && s.forward_vel >= 150.0 {
            if ex.bob_hyperfly_24286.is_none() && s.action == ACT_DOUBLE_JUMP && s.vel[1] <= 5.0 {
                let full = read_state(&game, f, true);
                if find_obj_pred(&full, |o| o.kind() == "Tech::HyperFly" && o.key().ends_with(" launch")).is_some() {
                    ex.bob_hyperfly_24286 = Some(SavedState {
                        label: "bob_wc_24286(DJ)".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
            if ex.bob_hyperfly_in_air.is_none() && s.action == ACT_FLYING {
                let full = read_state(&game, f, true);
                if find_obj_pred(&full, |o| {
                    o.kind() == "Tech::HyperFly" && !o.key().ends_with(" launch") && !o.key().contains(" dive ")
                })
                .is_some()
                {
                    ex.bob_hyperfly_in_air = Some(SavedState {
                        label: "bob_wc_24297(FLY)".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
            if ex.bob_hyperfly_28924.is_none() && f >= 28_000 && s.action == ACT_FREEFALL_LAND && s.vel[1] <= 0.1 && s.floor_normal[1] >= 0.99 {
                let full = read_state(&game, f, true);
                if find_obj_pred(&full, |o| o.kind() == "Tech::HyperFly" && o.key().ends_with(" launch")).is_some() {
                    ex.bob_hyperfly_28924 = Some(SavedState {
                        label: "bob_wc_28924(FFL)".into(),
                        st: full,
                        save: game.save_state(),
                    });
                }
            }
        }

        // LLL Volcano fallback if needed
        if need_lll_volcano
            && ex.lll_volcano_entry.is_none()
            && s.level as u32 == LEVEL_LLL
            && s.area == 2
            && !s.has_star(7, 4)
            && s.health >= 0x700
        {
            let full = read_state(&game, f, true);
            if find_obj(&full, "Lll::VolcanoShortcut").is_some() {
                ex.lll_volcano_entry = Some(SavedState {
                    label: "lll_volcano_7310".into(),
                    st: full,
                    save: game.save_state(),
                });
            }
        }

        let done_core = ex.wf_spawn.is_some()
            && ex.wf_wet_plateau.is_some()
            && ex.wf_chimney.is_some()
            && ex.wf_tj_takeoff.is_some()
            && ex.totwc_fly_dive.is_some()
            && ex.totwc_fly_target.is_some()
            && ex.bob_hyperfly_24286.is_some()
            && ex.bob_hyperfly_in_air.is_some()
            && ex.bob_hyperfly_28924.is_some()
            && ex.cap_switch_state.is_some()
            && ex.ledge_grab_state.is_some()
            && (!need_lll_volcano || ex.lll_volcano_entry.is_some());
        if done_core {
            eprintln!("[extract] 7310M all target states found by frame {f}!");
            break;
        }
    }

    Ok(ex)
}

// ---------------------------------------------------------------------------
// Test runners

struct AttemptOutcome {
    seed: u64,
    success: bool,
    played: usize,
    start_eta: f64,
    end_eta: f64,
    traj: Vec<St>,
}

fn run_seeds(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    obj: Arc<dyn Objective>,
    seeds: &[u64],
    params: GaParams,
    traj_objects: bool,
) -> Result<Vec<AttemptOutcome>> {
    let s_eta = start_eta(obj.as_ref(), &saved.st);
    par_map(
        seeds,
        || Worker::new(game_gen).expect("worker"),
        |w, &seed| {
            let mut rng = SmallRng::seed_from_u64(seed);
            let att = w.attempt(&[obj.as_ref()], &saved.st, &saved.save, &mut rng, params)?;
            let seg = att.segments.first();
            let success = seg.is_some_and(|s| s.success);
            let played = seg.map_or(0, |s| s.played);
            let end_eta = seg.map_or(f64::INFINITY, |s| if s.success { 0.0 } else { -s.progress });
            let inputs = seg.map(|s| s.inputs.as_slice()).unwrap_or(&[]);
            let traj = replay_traj(&mut w.tmp, saved, inputs, traj_objects)?;
            Ok(AttemptOutcome {
                seed,
                success,
                played,
                start_eta: s_eta,
                end_eta,
                traj,
            })
        },
    )
}

fn test_wf_cless_below(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    state_name: &str,
    params: GaParams,
) -> Result<ScoreRow> {
    let obj = find_obj(&saved.st, "Wf::ClessBelow")
        .with_context(|| format!("Wf::ClessBelow not generated at {state_name}"))?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, false)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_max_y = f32::NEG_INFINITY;
    let mut best_eta = f64::INFINITY;
    let mut pole_cnt = 0usize;
    let mut wk_cnt = 0usize;
    let mut stall_info = String::new();

    println!("\n=== [1] Wf::ClessBelow @ {state_name} ({}) ===", saved.summary());
    for r in &res {
        let max_y = r.traj.iter().map(|s| s.pos[1]).fold(f32::NEG_INFINITY, f32::max);
        let saw_pole = r.traj.iter().any(|s| s.action == ACT_HOLDING_POLE);
        let wks = r.traj.windows(2).filter(|w| w[0].action != ACT_WALL_KICK_AIR && w[1].action == ACT_WALL_KICK_AIR).count();
        let ahw = r.traj.iter().filter(|s| s.action == ACT_AIR_HIT_WALL).count();
        let end = r.traj.last().unwrap();
        if saw_pole {
            pole_cnt += 1;
        }
        if wks > 0 {
            wk_cnt += 1;
        }
        if max_y > best_max_y {
            best_max_y = max_y;
        }
        if r.end_eta < best_eta {
            best_eta = r.end_eta;
            if !r.success {
                stall_info = format!(
                    "pos=({:.0},{:.0},{:.0}) act={:#x} vy={:.1} maxY={:.0} wks={wks}",
                    end.pos[0], end.pos[1], end.pos[2], end.action, end.vel[1], max_y
                );
            }
        }
        println!(
            "  seed {:3}: {} played={:3}f eta={:5.1}->{:5.1} maxY={:6.1} pole={} ahw={} wks={} end=({:.0},{:.0},{:.0}) act={:#x}",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            r.start_eta,
            r.end_eta,
            max_y,
            saw_pole as u8,
            ahw,
            wks,
            end.pos[0],
            end.pos[1],
            end.pos[2],
            end.action
        );
    }

    Ok(ScoreRow {
        directive: "Wf::ClessBelow".into(),
        state: state_name.into(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("maxY={best_max_y:.0}, bestETA={best_eta:.1}, pole={pole_cnt}/5, wk={wk_cnt}/5"),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_lll_volcano(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    params: GaParams,
) -> Result<ScoreRow> {
    let obj = find_obj(&saved.st, "Lll::VolcanoShortcut")
        .context("Lll::VolcanoShortcut not generated")?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, false)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_max_y = f32::NEG_INFINITY;
    let mut b1_cnt = 0usize;
    let mut b2_cnt = 0usize;
    let mut best_eta = f64::INFINITY;
    let mut stall_info = String::new();

    println!("\n=== [2] Lll::VolcanoShortcut ({}) ===", saved.summary());
    for r in &res {
        let max_y = r.traj.iter().map(|s| s.pos[1]).fold(f32::NEG_INFINITY, f32::max);
        let boost1 = r.traj.iter().any(|s| s.action == ACT_LAVA_BOOST && s.pos[2] < -2300.0);
        let boost2 = r.traj.iter().any(|s| {
            (s.action == ACT_LAVA_BOOST && s.pos[1] >= 1320.0 && s.vel[1] >= 48.0)
                || (s.action == ACT_LAVA_BOOST_LAND && s.pos[1] >= 1250.0)
                || (s.pos[1] >= 1550.0 && s.pos[2] < -2300.0)
        });
        if boost1 {
            b1_cnt += 1;
        }
        if boost2 {
            b2_cnt += 1;
        }
        if max_y > best_max_y {
            best_max_y = max_y;
        }
        let end = r.traj.last().unwrap();
        if r.end_eta < best_eta {
            best_eta = r.end_eta;
            if !r.success {
                stall_info = format!(
                    "pos=({:.0},{:.0},{:.0}) maxY={:.0} hp={:#x} b1={} b2={}",
                    end.pos[0], end.pos[1], end.pos[2], max_y, end.health, boost1 as u8, boost2 as u8
                );
            }
        }
        println!(
            "  seed {:3}: {} played={:3}f eta={:5.1}->{:5.1} maxY={:6.1} B1={} B2={} endHp={:#x} end=({:.0},{:.0},{:.0})",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            r.start_eta,
            r.end_eta,
            max_y,
            boost1 as u8,
            boost2 as u8,
            end.health,
            end.pos[0],
            end.pos[1],
            end.pos[2]
        );
    }

    Ok(ScoreRow {
        directive: "Lll::VolcanoShortcut".into(),
        state: saved.label.clone(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("maxY={best_max_y:.0}, B1={b1_cnt}/5, B2_rearm={b2_cnt}/5"),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_blj_clip(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    kind: &str,
    state_name: &str,
    axis: usize,
    params: GaParams,
) -> Result<ScoreRow> {
    let Some(obj) = find_obj(&saved.st, kind) else {
        println!("\n=== [BLJ] {kind} @ {state_name} ({}) ===", saved.summary());
        println!("  NOT GENERATED by Registry at this state!");
        return Ok(ScoreRow {
            directive: kind.into(),
            state: state_name.into(),
            passed: 0,
            attempts: 5,
            best_frames: "-".into(),
            key_metrics: "NOT GENERATED".into(),
            diagnosis: format!("outside trigger_region (pos=({:.0},{:.0},{:.0}))", saved.st.pos[0], saved.st.pos[1], saved.st.pos[2]),
        });
    };
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, false)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_first_lj = Option::<usize>::None;
    let mut max_abs_fv = 0.0f32;
    let mut max_axis = f32::NEG_INFINITY;
    let mut best_eta = f64::INFINITY;
    let mut stall_info = String::new();

    println!("\n=== [BLJ] {kind} @ {state_name} ({}) ===", saved.summary());
    for r in &res {
        let first_lj = r.traj.iter().position(|s| s.action == ACT_LONG_JUMP);
        let peak_fv = r.traj.iter().map(|s| s.forward_vel.abs()).fold(0.0f32, f32::max);
        let peak_ax = r.traj.iter().map(|s| s.pos[axis]).fold(f32::NEG_INFINITY, f32::max);
        let end = r.traj.last().unwrap();
        if let Some(flj) = first_lj {
            best_first_lj = Some(best_first_lj.map_or(flj, |b| b.min(flj)));
        }
        max_abs_fv = max_abs_fv.max(peak_fv);
        max_axis = max_axis.max(peak_ax);
        if r.end_eta < best_eta {
            best_eta = r.end_eta;
            if !r.success {
                stall_info = format!(
                    "firstLJ={:?} max|fv|={peak_fv:.0} end=({:.0},{:.0},{:.0}) act={:#x}",
                    first_lj, end.pos[0], end.pos[1], end.pos[2], end.action
                );
            }
        }
        println!(
            "  seed {:3}: {} played={:3}f firstLJ={:>4} max|fv|={:6.1} maxAxis={:6.0} eta={:5.1}->{:5.1} end=({:.0},{:.0},{:.0})",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            first_lj.map_or("-".into(), |x| format!("{x}f")),
            peak_fv,
            peak_ax,
            r.start_eta,
            r.end_eta,
            end.pos[0],
            end.pos[1],
            end.pos[2]
        );
    }

    let ax_lbl = if axis == 0 { "maxX" } else { "maxZ" };
    Ok(ScoreRow {
        directive: kind.into(),
        state: state_name.into(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!(
            "firstLJ={}, max|fv|={max_abs_fv:.0}, {ax_lbl}={max_axis:.0}",
            best_first_lj.map_or("-".into(), |x| format!("{x}f"))
        ),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn bowser_pos(st: &St) -> Option<[f32; 3]> {
    st.objects().iter().find(|o| o.bhv_name() == "bhvBowser").map(|o| o.pos)
}

fn test_bowser_grab(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    stage: &str,
    params: GaParams,
) -> Result<ScoreRow> {
    let (obj_opt, from_reg) = find_bowser_obj(&saved.st, "Bowser::GrabTail");
    let obj = obj_opt.with_context(|| format!("Bowser::GrabTail not generated at {stage}"))?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, true)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut hitless = 0usize;
    let mut sum_max_hd = 0.0f32;
    let mut min_max_hd = f32::MAX;
    let mut max_max_hd = 0.0f32;
    let mut stall_info = String::new();
    let start_hd = bowser_pos(&saved.st).map_or(0.0, |bp| hdist_pts(saved.st.pos, bp));

    println!(
        "\n=== [5a] Bowser::GrabTail @ {stage} (from_registry={from_reg}) ({}) ===",
        saved.summary()
    );
    for r in &res {
        let end = r.traj.last().unwrap();
        let first_dmg = r
            .traj
            .iter()
            .enumerate()
            .find(|(_, s)| s.health < saved.st.health || (s.action & ACT_FLAG_INVULNERABLE) != 0);
        let took_dmg = first_dmg.is_some();
        let dmg_note = first_dmg.map_or_else(String::new, |(df, ds)| {
            let b_info = ds
                .objects()
                .iter()
                .find(|o| o.bhv_name() == "bhvBowser")
                .map_or("none".into(), |o| format!("bAct={} hd={:.0}", o.action, hdist_pts(ds.pos, o.pos)));
            format!(" [dmg@{df}f mAct={:#x} {b_info}]", ds.action)
        });
        if r.success && !took_dmg {
            hitless += 1;
        }
        let mut max_hd = 0.0f32;
        for s in &r.traj {
            if let Some(bp) = bowser_pos(s) {
                max_hd = max_hd.max(hdist_pts(s.pos, bp));
            }
        }
        sum_max_hd += max_hd;
        min_max_hd = min_max_hd.min(max_hd);
        max_max_hd = max_max_hd.max(max_hd);
        if !r.success && stall_info.is_empty() {
            stall_info = format!("eta={:.1} maxHd={max_hd:.0} dmg={} act={:#x}", r.end_eta, took_dmg as u8, end.action);
        }
        println!(
            "  seed {:3}: {} played={:3}f hitless={} startHd={:5.0} maxHd={:5.0} eta={:5.1}->{:5.1} endAct={:#x}{dmg_note}",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            (!took_dmg) as u8,
            start_hd,
            max_hd,
            r.start_eta,
            r.end_eta,
            end.action
        );
    }
    let avg_max_hd = sum_max_hd / res.len() as f32;
    let reg_note = if from_reg { "" } else { "[BUG:lib.rs:222 skips Registry!] " };
    Ok(ScoreRow {
        directive: "Bowser::GrabTail".into(),
        state: stage.into(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("hitless={hitless}/5, startHd={start_hd:.0}u, maxHd(avg/max)={avg_max_hd:.0}/{max_max_hd:.0}u"),
        diagnosis: if passed == res.len() && hitless == passed {
            format!("{reg_note}OK (hitless)")
        } else if passed == res.len() {
            format!("{reg_note}all grabbed; {} took dmg", passed - hitless)
        } else {
            format!("{reg_note}{stall_info}")
        },
    })
}

fn test_bowser_throw(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    stage: &str,
    params: GaParams,
) -> Result<ScoreRow> {
    let (obj_opt, from_reg) = find_bowser_obj(&saved.st, "Bowser::ThrowAtBomb");
    let obj = obj_opt.with_context(|| format!("Bowser::ThrowAtBomb not generated at {stage}"))?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, false)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_spin = 0i32;
    let mut super_cnt = 0usize;
    let mut stall_info = String::new();

    println!(
        "\n=== [5b] Bowser::ThrowAtBomb @ {stage} (from_registry={from_reg}) ({}) ===",
        saved.summary()
    );
    for r in &res {
        let max_spin = r.traj.iter().map(|s| (s.angle_vel[1] as i32).abs()).max().unwrap_or(0);
        best_spin = best_spin.max(max_spin);
        if max_spin >= 0xF12 {
            super_cnt += 1;
        }
        if !r.success && stall_info.is_empty() {
            stall_info = format!("eta={:.1} maxSpin={:#x}", r.end_eta, max_spin);
        }
        println!(
            "  seed {:3}: {} played={:3}f max|av1|={:#06x} (>=0xF12:{}) eta={:5.1}->{:5.1}",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            max_spin,
            (max_spin >= 0xF12) as u8,
            r.start_eta,
            r.end_eta
        );
    }

    let reg_note = if from_reg { "" } else { "[BUG:lib.rs:222] " };
    Ok(ScoreRow {
        directive: "Bowser::ThrowAtBomb".into(),
        state: stage.into(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("max|av1|={best_spin:#x}, >=0xF12:{super_cnt}/5"),
        diagnosis: if passed == res.len() { format!("{reg_note}OK") } else { format!("{reg_note}{stall_info}") },
    })
}

fn test_bowser3_defeated(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    params: GaParams,
) -> Result<ScoreRow> {
    let (obj_opt, from_reg) = find_bowser_obj(&saved.st, "Bowser::Defeated");
    let obj = obj_opt.context("Bowser::Defeated not generated at B3")?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, true)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let center = [0.0f32, 307.0, 0.0];
    let mut best_dc = f32::MAX;
    let mut best_db = 0.0f32;
    let mut stall_info = String::new();

    println!(
        "\n=== [5c] Bowser::Defeated @ B3 (from_registry={from_reg}) ({}) ===",
        saved.summary()
    );
    if let Some(bp) = bowser_pos(&saved.st) {
        println!(
            "  start: Bowser=({:.0},{:.0},{:.0}) d(B,center)={:.0}u d(M,center)={:.0}u",
            bp[0],
            bp[1],
            bp[2],
            hdist_pts(bp, center),
            hdist_pts(saved.st.pos, center)
        );
    }
    for r in &res {
        let end = r.traj.last().unwrap();
        let dc = hdist_pts(end.pos, center);
        let db = bowser_pos(end).map_or(-1.0, |bp| hdist_pts(end.pos, bp));
        if r.success && dc < best_dc {
            best_dc = dc;
            best_db = db;
        }
        if !r.success && stall_info.is_empty() {
            stall_info = format!("eta={:.1} dCenter={dc:.0} dBowser={db:.0} dialog={}", r.end_eta, end.dialog);
        }
        println!(
            "  seed {:3}: {} played={:3}f dCenter={:5.0}u dBowser={:5.0}u dialog={} end=({:.0},{:.0},{:.0})",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            dc,
            db,
            end.dialog,
            end.pos[0],
            end.pos[1],
            end.pos[2]
        );
    }

    let reg_note = if from_reg { "" } else { "[BUG:lib.rs:222] " };
    Ok(ScoreRow {
        directive: "Bowser::Defeated".into(),
        state: "B3_defeated".into(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: if best_dc < f32::MAX {
            format!("dCenter={best_dc:.0}u, dBowser={best_db:.0}u")
        } else {
            "-".into()
        },
        diagnosis: if passed == res.len() { format!("{reg_note}OK") } else { format!("{reg_note}{stall_info}") },
    })
}

fn test_hyperfly(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    mode_label: &str,
    pred: impl Fn(&dyn Objective) -> bool,
    params: GaParams,
) -> Result<ScoreRow> {
    let objs = gen_objs(&saved.st);
    let obj = objs
        .into_iter()
        .filter(|o| o.kind() == "Tech::HyperFly" && pred(o.as_ref()))
        .max_by(|a, b| {
            let ya = a.steer_target(&saved.st).map_or(0.0, |p| p[1]);
            let yb = b.steer_target(&saved.st).map_or(0.0, |p| p[1]);
            ya.total_cmp(&yb)
        })
        .with_context(|| format!("Tech::HyperFly ({mode_label}) not generated at {}", saved.label))?;

    let key = obj.key();
    let target_pos = obj.steer_target(&saved.st);
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, false)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut peak_fv_fly = 0.0f32;
    let mut min_d_tgt = f32::MAX;
    let mut max_y_all = f32::NEG_INFINITY;
    let mut stall_info = String::new();

    println!("\n=== [6] Tech::HyperFly ({mode_label}) key={key:?} tgt={target_pos:?} ({}) ===", saved.summary());
    for r in &res {
        let fly_fv = r
            .traj
            .iter()
            .filter(|s| s.action == ACT_FLYING)
            .map(|s| s.forward_vel)
            .fold(0.0f32, f32::max);
        let max_y = r.traj.iter().map(|s| s.pos[1]).fold(f32::NEG_INFINITY, f32::max);
        let min_d = target_pos.map_or(0.0, |tp| {
            r.traj.iter().map(|s| dist(s.pos, tp)).fold(f32::MAX, f32::min)
        });
        peak_fv_fly = peak_fv_fly.max(fly_fv);
        min_d_tgt = min_d_tgt.min(min_d);
        max_y_all = max_y_all.max(max_y);
        let end = r.traj.last().unwrap();
        if !r.success && stall_info.is_empty() {
            stall_info = format!(
                "eta={:.1} flyFv={fly_fv:.0} minD={min_d:.0} maxY={max_y:.0} act={:#x}",
                r.end_eta, end.action
            );
        }
        println!(
            "  seed {:3}: {} played={:3}f flyMaxFv={:5.1} maxY={:6.0} minD={:6.0} eta={:5.1}->{:5.1} endAct={:#x}",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            fly_fv,
            max_y,
            min_d,
            r.start_eta,
            r.end_eta,
            end.action
        );
    }

    let metrics = if mode_label.contains("Launch") {
        let fast20 = best_frames.is_some_and(|f| f <= 20);
        format!("flyMaxFv={peak_fv_fly:.1}, <=20f:{fast20}")
    } else if mode_label.contains("DiveGain") {
        format!("flyMaxFv={peak_fv_fly:.1} (>=90:{})", peak_fv_fly >= 90.0)
    } else {
        format!("minD={min_d_tgt:.0}u, maxY={max_y_all:.0}, flyFv={peak_fv_fly:.0}")
    };

    Ok(ScoreRow {
        directive: format!("Tech::HyperFly({mode_label})"),
        state: saved.label.clone(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: metrics,
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_lll_red_coins_chain(
    game_gen: &SM64GameGenerator,
    start: &SavedState,
    params: GaParams,
) -> Result<ScoreRow> {
    let star_marker = [-4400.0f32, 350.0, 250.0];
    let mut cur = start.clone();
    let mut total_frames = 0usize;
    let mut steps_ok = 0usize;
    let mut diag = String::new();
    let chain_seeds = [11u64, 22, 33];

    println!("\n=== [7] RedCoin::Next (LLL A1 TSP 8-coin chain) ({}) ===", start.summary());
    for step in 1..=8 {
        if cur.st.red_coins >= 8 {
            break;
        }
        let Some(obj) = find_obj(&cur.st, "RedCoin::Next") else {
            diag = format!("step {step}: RedCoin::Next not generated (red={})", cur.st.red_coins);
            println!("  step {step}: {diag}");
            break;
        };
        let tgt = obj.steer_target(&cur.st);
        let attempts: Vec<(u64, bool, usize, f64, Option<(St, SaveState)>)> = par_map(
            &chain_seeds,
            || Worker::new(game_gen).expect("worker"),
            |w, &seed| {
                let mut rng = SmallRng::seed_from_u64(seed + step as u64 * 100);
                let att = w.attempt(&[obj.as_ref()], &cur.st, &cur.save, &mut rng, params)?;
                let seg = att.segments.into_iter().next();
                match seg {
                    Some(s) => Ok((seed, s.success, s.played, if s.success { 0.0 } else { -s.progress }, s.end)),
                    None => Ok((seed, false, 0, f64::INFINITY, None)),
                }
            },
        )?;

        let best = attempts
            .into_iter()
            .filter(|a| a.4.is_some())
            .min_by(|a, b| {
                b.1.cmp(&a.1)
                    .then_with(|| if a.1 { a.2.cmp(&b.2) } else { a.3.total_cmp(&b.3) })
            });

        match best {
            Some((seed, ok, played, eta, Some((end_st, end_save)))) => {
                total_frames += played;
                if ok {
                    steps_ok += 1;
                } else if diag.is_empty() {
                    diag = format!("stalled at step {step} (red={}->{} eta={eta:.1})", cur.st.red_coins, end_st.red_coins);
                }
                println!(
                    "  step {step}: {} seed={seed} played={played:3}f red={}->{} tgt={:?} end=({:.0},{:.0},{:.0}) dMarker={:.0}u",
                    if ok { "PASS" } else { "FAIL" },
                    cur.st.red_coins,
                    end_st.red_coins,
                    tgt.map(|p| [p[0].round() as i32, p[1].round() as i32, p[2].round() as i32]),
                    end_st.pos[0],
                    end_st.pos[1],
                    end_st.pos[2],
                    hdist_pts(end_st.pos, star_marker)
                );
                cur = SavedState {
                    label: format!("lll_red_{}", end_st.red_coins),
                    st: end_st,
                    save: end_save,
                };
            }
            _ => {
                diag = format!("step {step}: no valid end state");
                println!("  step {step}: {diag}");
                break;
            }
        }
    }

    let final_d = hdist_pts(cur.st.pos, star_marker);
    let coins = cur.st.red_coins.max(0) as usize;
    Ok(ScoreRow {
        directive: "RedCoin::Next (LLL TSP)".into(),
        state: "lll_a1_red_entry".into(),
        passed: coins,
        attempts: 8,
        best_frames: format!("{total_frames}f"),
        key_metrics: format!("coins={coins}/8, stepsOK={steps_ok}, dMarker={final_d:.0}u"),
        diagnosis: if coins >= 8 { "OK (all 8 coins!)".into() } else { diag },
    })
}

fn policy_index(p: Policy) -> usize {
    POLICIES.iter().position(|&x| x == p).expect("policy in POLICIES")
}

fn test_policy_forward_sideflip(game_gen: &SM64GameGenerator, saved: &SavedState) -> Result<ScoreRow> {
    let mut game = game_gen.create_game()?;
    game.load_state(&saved.save)?;
    let mover = obrrt_core::mover::mover().expect("mover installed");
    let pidx = policy_index(Policy::ForwardSideFlip);

    let s0 = saved.st.clone();
    let yaw_rad = s0.yaw as f32 * TAU / 65536.0;
    let (fx, fz) = (yaw_rad.sin(), yaw_rad.cos());
    let target = [s0.pos[0] + fx * 420.0, s0.pos[1] + 280.0, s0.pos[2] + fz * 420.0];
    let plausible = mover.policy_plausible(pidx, &s0, target, Arrival::Pass);

    let mut cur = s0.clone();
    let mut turn_frames = 0usize;
    let mut sf_frame = Option::<usize>::None;
    let mut max_dy = 0.0f32;
    let mut end_fwd = 0.0f32;

    println!("\n=== [8a] Policy::ForwardSideFlip ({}) ===", saved.summary());
    println!("  plausible={plausible}, target=({:.0},{:.0},{:.0}), initial_yaw={:#06x}", target[0], target[1], target[2], s0.yaw as u16);

    for f in 0..40 {
        let pad = mover.control(&cur, target, Arrival::Pass, 0, f, 4, Some(pidx));
        game.step_game(pad)?;
        cur = read_state(&game, s0.frame + f as u32 + 1, false);
        let dy = cur.pos[1] - s0.pos[1];
        let fwd = (cur.pos[0] - s0.pos[0]) * fx + (cur.pos[2] - s0.pos[2]) * fz;
        if cur.action == ACT_TURNING_AROUND || cur.action == ACT_FINISH_TURNING_AROUND {
            turn_frames += 1;
        }
        if sf_frame.is_none() && cur.action == ACT_SIDE_FLIP {
            sf_frame = Some(f + 1);
        }
        max_dy = max_dy.max(dy);
        end_fwd = fwd;
        if f < 10 {
            println!(
                "  f+{:2}: pad=({:#06x},{:4},{:4}) act={:#010x} fv={:5.1} dy={:5.1} fwd={:6.1} yaw={:#06x}",
                f + 1,
                pad.button,
                pad.stick_x,
                pad.stick_y,
                cur.action,
                cur.forward_vel,
                dy,
                fwd,
                cur.yaw as u16
            );
        }
    }

    let ok = turn_frames == 1 && sf_frame.is_some() && end_fwd > 0.0 && max_dy > 150.0;
    Ok(ScoreRow {
        directive: "Policy::ForwardSideFlip".into(),
        state: saved.label.clone(),
        passed: usize::from(ok),
        attempts: 1,
        best_frames: sf_frame.map_or("-".into(), |f| format!("SF@{f}f")),
        key_metrics: format!("plaus={plausible}, turnF={turn_frames}, endFwd=+{end_fwd:.0}u, maxDy=+{max_dy:.0}u"),
        diagnosis: if ok {
            "OK (1f turn -> forward SF)".into()
        } else {
            format!("turnF={turn_frames} sf={sf_frame:?} endFwd={end_fwd:.0} maxDy={max_dy:.0}")
        },
    })
}

fn test_policy_air_kick(game_gen: &SM64GameGenerator, saved: &SavedState) -> Result<ScoreRow> {
    let mut game = game_gen.create_game()?;
    let mover = obrrt_core::mover::mover().expect("mover installed");
    let pidx = policy_index(Policy::AirKick);

    let s0 = saved.st.clone();
    let yaw_rad = s0.yaw as f32 * TAU / 65536.0;
    let (fx, fz) = (yaw_rad.sin(), yaw_rad.cos());
    let target = [s0.pos[0] + fx * 1500.0, s0.pos[1], s0.pos[2] + fz * 1500.0];
    let plausible = mover.policy_plausible(pidx, &s0, target, Arrival::Pass);

    game.load_state(&saved.save)?;
    let mut cur = s0.clone();
    let mut kick_vy = Option::<f32>::None;
    let mut kick_frame = Option::<usize>::None;
    let mut ak_dist = 0.0f32;
    let mut ak_air = 0usize;
    for f in 0..45 {
        let prev_vy = cur.vel[1];
        let pad = mover.control(&cur, target, Arrival::Pass, 0, f, 4, Some(pidx));
        game.step_game(pad)?;
        cur = read_state(&game, s0.frame + f as u32 + 1, false);
        ak_air = f + 1;
        if kick_frame.is_none() && cur.action == ACT_JUMP_KICK {
            kick_frame = Some(f + 1);
            kick_vy = Some(prev_vy);
        }
        ak_dist = (cur.pos[0] - s0.pos[0]) * fx + (cur.pos[2] - s0.pos[2]) * fz;
        if cur.action & obrrt_core::layout::ACT_FLAG_AIR == 0 {
            break;
        }
    }

    game.load_state(&saved.save)?;
    let mut base = s0.clone();
    let mut base_dist = 0.0f32;
    let mut base_air = 0usize;
    for f in 0..45 {
        let (sx, sy) = obrrt_objectives::moves::camera_stick(&base, target);
        let btn = if base.vel[1] > 0.0 { A_BUTTON } else { 0 };
        game.step_game(GamePad::new(btn, sx, sy))?;
        base = read_state(&game, s0.frame + f as u32 + 1, false);
        base_air = f + 1;
        base_dist = (base.pos[0] - s0.pos[0]) * fx + (base.pos[2] - s0.pos[2]) * fz;
        if base.action & obrrt_core::layout::ACT_FLAG_AIR == 0 {
            break;
        }
    }

    println!("\n=== [8b] Policy::AirKick ({}) ===", saved.summary());
    println!(
        "  plausible={plausible} kickFrame={kick_frame:?} kickTriggerVy={kick_vy:?} airKickDist={ak_dist:.1}u ({ak_air}f) vs plainJump={base_dist:.1}u ({base_air}f) gain={:+.1}u",
        ak_dist - base_dist
    );

    let ok = kick_frame.is_some() && kick_vy.is_some_and(|v| v <= 4.0) && ak_dist > base_dist;
    Ok(ScoreRow {
        directive: "Policy::AirKick".into(),
        state: saved.label.clone(),
        passed: usize::from(ok),
        attempts: 1,
        best_frames: kick_frame.map_or("-".into(), |f| format!("kick@{f}f")),
        key_metrics: format!(
            "vy={:.1}, dist={ak_dist:.0}u vs {base_dist:.0}u ({:+.0}u)",
            kick_vy.unwrap_or(99.0),
            ak_dist - base_dist
        ),
        diagnosis: if ok {
            "OK (kicked vy<=4, gained dist)".into()
        } else {
            format!("kick={kick_frame:?} vy={kick_vy:?} gain={:+.1}u", ak_dist - base_dist)
        },
    })
}

fn test_cup_braking_flat(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    params: GaParams,
) -> Result<ScoreRow> {
    let obj = find_obj_pred(&saved.st, |o| {
        o.kind() == "Tech::CUpBrakingHsg" && o.key().starts_with("cupbraking:flat:")
    })
    .context("Tech::CUpBrakingHsg (flat) not generated")?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, false)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut max_pos_fv = 0.0f32;
    let mut hit_200 = 0usize;
    let mut stall_info = String::new();

    println!("\n=== [8c] Tech::CUpBrakingHsg (flat BLJ speed reversal) ({}) ===", saved.summary());
    for r in &res {
        let peak_pos = r.traj.iter().map(|s| s.forward_vel).fold(0.0f32, f32::max);
        max_pos_fv = max_pos_fv.max(peak_pos);
        if peak_pos >= 200.0 {
            hit_200 += 1;
        }
        let end = r.traj.last().unwrap();
        if !r.success && stall_info.is_empty() {
            stall_info = format!("eta={:.1} maxPosFv={peak_pos:.1} endAct={:#x} endFv={:.1}", r.end_eta, end.action, end.forward_vel);
        }
        let acts: Vec<String> = r.traj.iter().take(10).map(|s| format!("{:#x}({:+.0})", s.action, s.forward_vel)).collect();
        println!(
            "  seed {:3}: {} played={:3}f startFv={:.1} -> maxPosFv={:+6.1} endFv={:+6.1} endAct={:#x} seq=[{}]",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            saved.st.forward_vel,
            peak_pos,
            end.forward_vel,
            end.action,
            acts.join("->")
        );
    }

    Ok(ScoreRow {
        directive: "Tech::CUpBrakingHsg(flat)".into(),
        state: saved.label.clone(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("startFv={:.0} -> maxPosFv=+{max_pos_fv:.0}, >=+200:{hit_200}/5", saved.st.forward_vel),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_ttc_clock_enter_at(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    speed_label: &str,
    target_speed: u8,
    params: GaParams,
) -> Result<ScoreRow> {
    let want_key = format!("TtcClock::EnterAt {speed_label}");
    let obj = find_obj_pred(&saved.st, |o| o.kind() == "TtcClock::EnterAt" && o.key() == want_key)
        .with_context(|| format!("{want_key} not generated at {}", saved.label))?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, true)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_eta = f64::INFINITY;
    let mut stall_info = String::new();

    println!("\n=== [9a] TtcClock::EnterAt({speed_label}) ({}) ===", saved.summary());
    for r in &res {
        let end = r.traj.last().unwrap();
        let entered_ttc = r.traj.iter().any(|s| s.level as u32 == LEVEL_TTC);
        let speed_ok = r.traj.iter().any(|s| s.level as u32 == LEVEL_TTC && s.ttc_speed == target_speed);
        if r.end_eta < best_eta {
            best_eta = r.end_eta;
            if !r.success {
                stall_info = format!(
                    "eta={:.1} L{} ttcSpd={} pos=({:.0},{:.0},{:.0})",
                    r.end_eta, end.level, end.ttc_speed, end.pos[0], end.pos[1], end.pos[2]
                );
            }
        }
        println!(
            "  seed {:3}: {} played={:3}f eta={:5.1}->{:5.1} ttc={} spdOk={} endL={} endSpd={} pos=({:.0},{:.0},{:.0})",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            r.start_eta,
            r.end_eta,
            entered_ttc as u8,
            speed_ok as u8,
            end.level,
            end.ttc_speed,
            end.pos[0],
            end.pos[1],
            end.pos[2],
        );
    }

    Ok(ScoreRow {
        directive: format!("TtcClock::EnterAt({speed_label})"),
        state: saved.label.clone(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("targetSpd={target_speed}, bestETA={best_eta:.1}"),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_wing_red_next(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    params: GaParams,
) -> Result<ScoreRow> {
    let obj = find_obj(&saved.st, "WingRed::Next")
        .with_context(|| format!("WingRed::Next not generated at {}", saved.label))?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, true)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_eta = f64::INFINITY;
    let mut max_reds = saved.st.red_coins;
    let mut stall_info = String::new();

    println!("\n=== [9b] WingRed::Next ({}) ===", saved.summary());
    for r in &res {
        let end = r.traj.last().unwrap();
        let peak_red = r.traj.iter().map(|s| s.red_coins).max().unwrap_or(saved.st.red_coins);
        max_reds = max_reds.max(peak_red);
        if r.end_eta < best_eta {
            best_eta = r.end_eta;
            if !r.success {
                stall_info = format!(
                    "eta={:.1} red={}->{} fv={:.1} act={:#x}",
                    r.end_eta, saved.st.red_coins, end.red_coins, end.forward_vel, end.action
                );
            }
        }
        println!(
            "  seed {:3}: {} played={:3}f eta={:5.1}->{:5.1} red={}->{} endFv={:.1} act={:#x}",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            r.start_eta,
            r.end_eta,
            saved.st.red_coins,
            peak_red,
            end.forward_vel,
            end.action
        );
    }

    Ok(ScoreRow {
        directive: "WingRed::Next".into(),
        state: saved.label.clone(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("red={}->{max_reds}, bestETA={best_eta:.1}", saved.st.red_coins),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_cap_switch_cutscene_skip(
    game_gen: &SM64GameGenerator,
    saved: &SavedState,
    params: GaParams,
) -> Result<ScoreRow> {
    let obj = find_obj(&saved.st, "CapSwitch::CutsceneSkip")
        .with_context(|| format!("CapSwitch::CutsceneSkip not generated at {}", saved.label))?;
    let res = run_seeds(game_gen, saved, obj, &SEEDS_5, params, true)?;
    let passed = res.iter().filter(|r| r.success).count();
    let best_frames = res.iter().filter(|r| r.success).map(|r| r.played).min();
    let mut best_eta = f64::INFINITY;
    let mut pressed_cnt = 0usize;
    let mut stall_info = String::new();

    println!("\n=== [9c] CapSwitch::CutsceneSkip ({}) ===", saved.summary());
    for r in &res {
        let end = r.traj.last().unwrap();
        let cap_set = (end.save_flags & 0x0E) != (saved.st.save_flags & 0x0E);
        if cap_set {
            pressed_cnt += 1;
        }
        if r.end_eta < best_eta {
            best_eta = r.end_eta;
            if !r.success {
                stall_info = format!(
                    "eta={:.1} capSet={} dlg={} act={:#x}",
                    r.end_eta, cap_set as u8, end.dialog, end.action
                );
            }
        }
        println!(
            "  seed {:3}: {} played={:3}f eta={:5.1}->{:5.1} capSet={} dlg={} ctrl={} act={:#x}",
            r.seed,
            if r.success { "PASS" } else { "FAIL" },
            r.played,
            r.start_eta,
            r.end_eta,
            cap_set as u8,
            end.dialog,
            end.controllable() as u8,
            end.action
        );
    }

    Ok(ScoreRow {
        directive: "CapSwitch::CutsceneSkip".into(),
        state: saved.label.clone(),
        passed,
        attempts: res.len(),
        best_frames: best_frames.map_or("-".into(), |f| format!("{f}f")),
        key_metrics: format!("capSet={pressed_cnt}/5, bestETA={best_eta:.1}"),
        diagnosis: if passed == res.len() { "OK".into() } else if passed > 0 { format!("partial; {stall_info}") } else { stall_info },
    })
}

fn test_ledge_grab_z_cancel(game_gen: &SM64GameGenerator, saved: &SavedState) -> Result<ScoreRow> {
    let mut game = game_gen.create_game()?;
    let s0 = saved.st.clone();
    // Target well below Mario (`dy = -300`): must fire instant 1-frame Z_TRIG cancel (`let_go_of_ledge`)!
    let target_low = [s0.pos[0], s0.pos[1] - 300.0, s0.pos[2] + 300.0];
    let target_high = [s0.pos[0], s0.pos[1] + 200.0, s0.pos[2] + 300.0];

    // 1. Z-cancel drop test in real WASM via moves::classify + moves::pad_for_with (same path as Library::control):
    game.load_state(&saved.save)?;
    let kind_low = obrrt_objectives::moves::classify_with(&s0, target_low, Arrival::Pass);
    let pad_z = obrrt_objectives::moves::pad_for_with(kind_low, &s0, target_low, Arrival::Pass, 0);
    game.step_game(pad_z)?;
    let after_1f = read_state(&game, s0.frame + 1, false);
    let pressed_z = (pad_z.button & Z_TRIG) != 0;
    let dropped_1f = after_1f.action == ACT_SOFT_BONK;

    // 2. Baseline climb test (target above) for frame-count comparison:
    game.load_state(&saved.save)?;
    let mut cur = s0.clone();
    let mut climb_frames = 0usize;
    for f in 0..25 {
        let kind_hi = obrrt_objectives::moves::classify_with(&cur, target_high, Arrival::Pass);
        let pad_a = obrrt_objectives::moves::pad_for_with(kind_hi, &cur, target_high, Arrival::Pass, f);
        game.step_game(pad_a)?;
        cur = read_state(&game, s0.frame + f as u32 + 1, false);
        climb_frames = f + 1;
        if cur.action != ACT_LEDGE_GRAB && !(0x0000_054C..=0x0000_054F).contains(&cur.action) {
            break;
        }
    }

    println!("\n=== [9d] ACT_LEDGE_GRAB Z-Cancel ({}) ===", saved.summary());
    println!(
        "  pad_z={:#06x} (Z={}) after1fAct={:#010x} dropped1f={} vs climbFrames={climb_frames}f",
        pad_z.button, pressed_z as u8, after_1f.action, dropped_1f as u8
    );

    let ok = pressed_z && dropped_1f && climb_frames >= 8;
    Ok(ScoreRow {
        directive: "Moves::LedgeGrabZCancel".into(),
        state: saved.label.clone(),
        passed: usize::from(ok),
        attempts: 1,
        best_frames: if ok { "1f".into() } else { "-".into() },
        key_metrics: format!("Z={}, 1fAct={:#x}, climb={climb_frames}f", pressed_z as u8, after_1f.action),
        diagnosis: if ok {
            format!("OK (1f Z-cancel -> SOFT_BONK vs {climb_frames}f climb)")
        } else {
            format!("Z={pressed_z} act={:#x} climb={climb_frames}f", after_1f.action)
        },
    })
}

fn main() -> Result<()> {
    let t0 = Instant::now();
    let (tech, tech_names) = obrrt_objectives::setup::from_env().map_err(anyhow::Error::msg)?;
    let args: Vec<String> = std::env::args().collect();
    let rom = args.get(1).map_or(DEFAULT_ROM, |s| s.as_str());
    let m64_16 = args.get(2).map_or(DEFAULT_M64_16, |s| s.as_str());
    let m64_120 = args.get(3).map_or(DEFAULT_M64_120, |s| s.as_str());

    println!("=========================================================================");
    println!("SM64 WASM DIRECTIVE & POLICY BATTLE-TEST HARNESS");
    println!("=========================================================================");
    println!("ROM: {rom}");
    println!("OBRRT_TECH={tech} ({} enabled)", tech_names.len());
    println!(
        "OBRRT_MOVES={} OBRRT_MOVE_GA={} OBRRT_MOVES_EXTRA={} OBRRT_MOVES_MODES={} OBRRT_RED_V2={} OBRRT_GOAL_WIDE={}",
        std::env::var("OBRRT_MOVES").unwrap_or_default(),
        std::env::var("OBRRT_MOVE_GA").unwrap_or_default(),
        std::env::var("OBRRT_MOVES_EXTRA").unwrap_or_default(),
        std::env::var("OBRRT_MOVES_MODES").unwrap_or_default(),
        std::env::var("OBRRT_RED_V2").unwrap_or_default(),
        std::env::var("OBRRT_GOAL_WIDE").unwrap_or_default(),
    );

    let game_gen = obrrt_core::version::generator(rom)?;
    let params = default_ga_params();
    println!("GA params: {:?}, rh_on={}", params, obrrt_search::ga::rh_on());

    let ex16 = extract_6943(&game_gen, m64_16)?;
    let ex120 = extract_7310(&game_gen, m64_120, ex16.lll_volcano_entry.is_none())?;

    obrrt_core::mover::publish();
    println!(
        "\n[extract] Done in {:.2}s. Published static floor zones: {:?}",
        t0.elapsed().as_secs_f64(),
        obrrt_core::geo::static_floor_zones()
    );

    let all_extracted: &[(&str, &Option<SavedState>)] = &[
        ("1a wf_spawn", &ex120.wf_spawn),
        ("1b wf_wet_plateau", &ex120.wf_wet_plateau),
        ("1c wf_chimney", &ex120.wf_chimney),
        ("1d wf_tj_takeoff", &ex120.wf_tj_takeoff),
        ("2  lll_volcano", &ex16.lll_volcano_entry),
        ("3a lobby_0star_spawn", &ex16.lobby_0star_spawn),
        ("3b lobby_0star_trig", &ex16.lobby_0star_in_trig),
        ("3c lobby_east_stairs", &ex16.lobby_east_stairs),
        ("4  castle_2f_entry", &ex16.castle_2f_entry),
        ("5  B1_start", &ex16.bowser1_start),
        ("5  B1_hold", &ex16.bowser1_hold),
        ("5  B2_start", &ex16.bowser2_start),
        ("5  B2_hold", &ex16.bowser2_hold),
        ("5  B3_start", &ex16.bowser3_start),
        ("5  B3_hold", &ex16.bowser3_hold),
        ("5  B3_defeated", &ex16.bowser3_defeated),
        ("6a bob_wc_24286", &ex120.bob_hyperfly_24286),
        ("6b bob_wc_28924", &ex120.bob_hyperfly_28924),
        ("6c bob_wc_24297_fly", &ex120.bob_hyperfly_in_air),
        ("6d totwc_fly_dive", &ex120.totwc_fly_dive),
        ("6e totwc_fly_target", &ex120.totwc_fly_target),
        ("7  lll_a1_red_entry", &ex16.lll_a1_red_entry),
        ("8a grounds_walk", &ex16.grounds_walk),
        ("8b grounds_jump", &ex16.grounds_jump),
        ("8c blj50_neg_hs_land", &ex16.blj50_neg_hs_land),
        ("9a castle_3f_ttc", &ex16.castle_3f_ttc),
        ("9b cap_switch_state", &ex120.cap_switch_state),
        ("9c ledge_grab_6943", &ex16.ledge_grab_state),
        ("9d ledge_grab_7310", &ex120.ledge_grab_state),
    ];
    println!("\n--- Extracted Real TAS States ---");
    for (name, opt) in all_extracted {
        match opt {
            Some(s) => println!("  {name:<22}: {}", s.summary()),
            None => println!("  {name:<22}: <NOT FOUND>"),
        }
    }

    let mut rows: Vec<ScoreRow> = Vec::new();

    // 1. Wf::ClessBelow
    if want_section("wf") {
        if let Some(ref s) = ex120.wf_spawn {
            rows.push(test_wf_cless_below(&game_gen, s, "1a: WF spawn(21004)", params)?);
        }
        if let Some(ref s) = ex120.wf_wet_plateau {
            rows.push(test_wf_cless_below(&game_gen, s, "1b: Wet plateau", params)?);
        }
        if let Some(ref s) = ex120.wf_chimney {
            rows.push(test_wf_cless_below(&game_gen, s, "1c: Chimney(21086)", params)?);
        }
        if let Some(ref s) = ex120.wf_tj_takeoff {
            rows.push(test_wf_cless_below(&game_gen, s, "1d: TJ takeoff(21090)", params)?);
        }
    }

    // 2. Lll::VolcanoShortcut
    if want_section("volcano") {
        if let Some(ref s) = ex16.lll_volcano_entry.as_ref().or(ex120.lll_volcano_entry.as_ref()) {
            rows.push(test_lll_volcano(&game_gen, s, params)?);
        } else {
            bail!("Could not extract LLL Volcano Area 2 state from either m64");
        }
    }

    // 3. Trick::BljClip::lobby_jrb_3star_blj
    if want_section("lobby") {
        if let Some(ref s) = ex16.lobby_0star_spawn {
            rows.push(test_blj_clip(&game_gen, s, "Trick::BljClip::lobby_jrb_3star_blj", "3a: Lobby 0* spawn", 0, params)?);
        }
        if let Some(ref s) = ex16.lobby_0star_in_trig {
            rows.push(test_blj_clip(&game_gen, s, "Trick::BljClip::lobby_jrb_3star_blj", "3b: Lobby 0* in-trig", 0, params)?);
        }
        if let Some(ref s) = ex16.lobby_east_stairs {
            rows.push(test_blj_clip(&game_gen, s, "Trick::BljClip::lobby_jrb_3star_blj", "3c: East red stairs", 0, params)?);
        }
    }

    // 4. Tech::Door50Blj
    if want_section("door50") {
        if let Some(ref s) = ex16.castle_2f_entry {
            rows.push(test_blj_clip(&game_gen, s, "Tech::Door50Blj", "4: Castle 2F entry", 2, params)?);
        }
    }

    // 5. Bowser 1 / 2 / 3
    if want_section("bowser") {
        for (stage, start_opt, hold_opt) in [
            ("B1 (L30)", &ex16.bowser1_start, &ex16.bowser1_hold),
            ("B2 (L33)", &ex16.bowser2_start, &ex16.bowser2_hold),
            ("B3 (L34)", &ex16.bowser3_start, &ex16.bowser3_hold),
        ] {
            if let Some(s) = start_opt {
                rows.push(test_bowser_grab(&game_gen, s, stage, params)?);
            }
            if let Some(s) = hold_opt {
                rows.push(test_bowser_throw(&game_gen, s, stage, params)?);
            }
        }
        if let Some(ref s) = ex16.bowser3_defeated {
            rows.push(test_bowser3_defeated(&game_gen, s, params)?);
        }
    }

    // 6. Tech::HyperFly (Launch, Target, DiveGain)
    if want_section("hyperfly") {
        if let Some(ref s) = ex120.bob_hyperfly_24286 {
            rows.push(test_hyperfly(&game_gen, s, "Launch-DJ", |o| o.key().ends_with(" launch"), params)?);
            rows.push(test_hyperfly(
                &game_gen,
                s,
                "Target-BoB(DJ)",
                |o| !o.key().ends_with(" launch") && !o.key().contains(" dive "),
                params,
            )?);
        }
        if let Some(ref s) = ex120.bob_hyperfly_28924 {
            rows.push(test_hyperfly(&game_gen, s, "Launch-FFL", |o| o.key().ends_with(" launch"), params)?);
        }
        if let Some(ref s) = ex120.bob_hyperfly_in_air {
            rows.push(test_hyperfly(
                &game_gen,
                s,
                "Target-BoB(FLY)",
                |o| !o.key().ends_with(" launch") && !o.key().contains(" dive "),
                params,
            )?);
        }
        if let Some(ref s) = ex120.totwc_fly_dive {
            rows.push(test_hyperfly(&game_gen, s, "DiveGain", |o| o.key().contains(" dive "), params)?);
        }
        if let Some(ref s) = ex120.totwc_fly_target {
            rows.push(test_hyperfly(
                &game_gen,
                s,
                "Target-TotWC",
                |o| !o.key().ends_with(" launch") && !o.key().contains(" dive "),
                params,
            )?);
        }
    }

    // 7. RedCoin::Next (LLL Area 1 TSP)
    if want_section("red") {
        if let Some(ref s) = ex16.lll_a1_red_entry {
            rows.push(test_lll_red_coins_chain(&game_gen, s, params)?);
        }
    }

    // 8. Movement Policies & Flat C-Up Braking HSG
    if want_section("policy") {
        if let Some(ref s) = ex16.grounds_walk {
            rows.push(test_policy_forward_sideflip(&game_gen, s)?);
        }
        if let Some(ref s) = ex16.grounds_jump {
            rows.push(test_policy_air_kick(&game_gen, s)?);
        }
        if let Some(ref s) = ex16.blj50_neg_hs_land {
            rows.push(test_cup_braking_flat(&game_gen, s, params)?);
        }
    }

    // 9. 120-Star Directives & Ledge-Grab Z-Cancel (BATTLETEST_ONLY=star120)
    if want_section("star120") {
        if let Some(ref s) = ex16.castle_3f_ttc {
            rows.push(test_ttc_clock_enter_at(&game_gen, s, "stopped", 3, params)?);
            rows.push(test_ttc_clock_enter_at(&game_gen, s, "slow", 0, params)?);
        }
        if let Some(ref s) = ex120.totwc_fly_target {
            rows.push(test_wing_red_next(&game_gen, s, params)?);
        }
        if let Some(ref s) = ex120.cap_switch_state {
            rows.push(test_cap_switch_cutscene_skip(&game_gen, s, params)?);
        }
        if let Some(ref s) = ex120.ledge_grab_state.as_ref().or(ex16.ledge_grab_state.as_ref()) {
            rows.push(test_ledge_grab_z_cancel(&game_gen, s)?);
        }
    }

    // Print Battle-Test Scorecard Table
    println!("\n===============================================================================================================================================");
    println!("BATTLE-TEST SCORECARD TABLE (total wall time: {:.1}s)", t0.elapsed().as_secs_f64());
    println!("===============================================================================================================================================");
    println!(
        "| {:<36} | {:<22} | {:>8} | {:>11} | {:<48} | {:<42} |",
        "Directive/Policy", "State", "Pass/Att", "Best Frames", "Key Metrics", "Failure Diagnosis"
    );
    println!(
        "|{:-<38}|{:-<24}|{:-<10}|{:-<13}|{:-<50}|{:-<44}|",
        "", "", "", "", "", ""
    );
    for r in &rows {
        let pa = format!("{}/{}", r.passed, r.attempts);
        println!(
            "| {:<36} | {:<22} | {:>8} | {:>11} | {:<48} | {:<42} |",
            r.directive, r.state, pa, r.best_frames, r.key_metrics, r.diagnosis
        );
    }
    println!("===============================================================================================================================================");
    Ok(())
}
