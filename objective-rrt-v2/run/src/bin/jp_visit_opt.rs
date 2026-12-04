//! Fast 14-thread native Rust JP Visit Repair & Speedup CLI.
//!
//! Modes:
//!   --mode jrb-s5       Optimize V65 JRB Star 5 on JP (open bhvStar, no ! box)
//!   --mode star-collect General JP star/key collection + Castle exit optimizer
//!   --mode splice       Repair any tools/jp_port/repairs/*.json + .bin bundle
//!                       (Stage 0 smart dialog/PD lockstep -> Phase A 14-thread
//!                       native Rust splice GA -> Phase B obrrt-objectives +
//!                       obrrt-search::ga::Worker objective-guided finish)
//!
//! Only writes to user-specified --out JSON; verifies every output on a fresh JP SM64Game.

use std::f32::consts::TAU;
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use anyhow::{Context, Result, bail};
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, L_CBUTTONS, R_CBUTTONS, START_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::layout::{
    ACT_FALL_AFTER_STAR_GRAB, ACT_FLAG_AIR,     ACT_READING_AUTOMATIC_DIALOG, ACT_READING_NPC_DIALOG, ACT_READING_SIGN,
    ACT_STAR_DANCE_EXIT, ACT_STAR_DANCE_NO_EXIT, ACT_STAR_DANCE_WATER, ACT_WAITING_FOR_DIALOG,
    LEVEL_CASTLE, LEVEL_JRB,
};
use obrrt_core::{
    Eta, GamePad, Generator, Mem, Obj, Objective, Precision, St, Version, check_layout, dist,
    frames_for, read_state,
};
use obrrt_objectives::Registry;
use obrrt_search::ga::{Fitness, GaParams, Worker};
use rand::rngs::SmallRng;
use rand::{Rng, SeedableRng};
use serde_json::{Value, json};
use sm64_binds::{SM64Game, SM64GameGenerator, SaveState};

const DEFAULT_JP_ROM: &str = "/workspaces/sm64-combined/baserom.jp.z64";
const DEFAULT_US_M64: &str = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64";
const DEFAULT_JRB_SAVESTATE: &str =
    "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/repairs/063_JRB_sS2.bin";

#[allow(dead_code)]
const JP_ADDR_TIME_STOP: u32 = 0xb1f0b8;
const IMPORTANT_SF_MASK: u32 = 0x1F00_033E;
const INTERACT_STAR_OR_KEY: u32 = 0x1000;

// ---------------------------------------------------------------------------
// CLI Arguments
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct Args {
    mode: String,
    rom: String,
    savestate: Option<String>,
    bundle: Option<String>,
    m64: String,
    entry_frame: usize,
    exit_frame: usize,
    course: i16,
    star_idx: u8,
    exit_level: u16,
    act: u8,
    budget: usize,
    threads: usize,
    time_limit: f64,
    out: Option<String>,
}

fn parse_args() -> Result<Args> {
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let mut args = Args {
        mode: String::new(),
        rom: DEFAULT_JP_ROM.to_string(),
        savestate: None,
        bundle: None,
        m64: DEFAULT_US_M64.to_string(),
        entry_frame: 82368,
        exit_frame: 82832,
        course: 3,
        star_idx: 4,
        exit_level: LEVEL_CASTLE as u16,
        act: 0,
        budget: 600,
        threads: 14,
        time_limit: 25.0,
        out: None,
    };
    let mut i = 0;
    while i < argv.len() {
        let k = argv[i].as_str();
        let next = |i: &mut usize| -> Result<String> {
            *i += 1;
            argv.get(*i).cloned().with_context(|| format!("missing value for {k}"))
        };
        match k {
            "--mode" => args.mode = next(&mut i)?,
            "--rom" => args.rom = next(&mut i)?,
            "--savestate" => args.savestate = Some(next(&mut i)?),
            "--bundle" => args.bundle = Some(next(&mut i)?),
            "--m64" => args.m64 = next(&mut i)?,
            "--entry-frame" => args.entry_frame = next(&mut i)?.parse()?,
            "--exit-frame" => args.exit_frame = next(&mut i)?.parse()?,
            "--course" => args.course = next(&mut i)?.parse()?,
            "--star-idx" => args.star_idx = next(&mut i)?.parse()?,
            "--exit-level" => args.exit_level = next(&mut i)?.parse()?,
            "--act" => args.act = next(&mut i)?.parse()?,
            "--budget" => args.budget = next(&mut i)?.parse()?,
            "--threads" => args.threads = next(&mut i)?.parse::<usize>()?.clamp(1, 32),
            "--time-limit" => args.time_limit = next(&mut i)?.parse()?,
            "--out" => args.out = Some(next(&mut i)?),
            "-h" | "--help" => {
                print_help();
                std::process::exit(0);
            }
            other => bail!("unknown argument: {other}"),
        }
        i += 1;
    }
    if args.mode.is_empty() {
        print_help();
        bail!("--mode is required (jrb-s5 | star-collect | splice)");
    }
    Ok(args)
}

fn print_help() {
    eprintln!(
        "jp_visit_opt — 14-thread native Rust JP Visit Repair & Speedup CLI\n\
         \n\
         Modes:\n\
           --mode jrb-s5 [--savestate <bin>] [--m64 <7310m.m64>] [--entry-frame 82368] [--exit-frame 82832] [--threads 14] [--time-limit 25] [--out <json>]\n\
           --mode star-collect --savestate <bin> --course <c> --star-idx <i> [--exit-level 6] [--act 0] [--budget 600] [--threads 14] [--time-limit 25] [--out <json>]\n\
           --mode splice --savestate <bin> --bundle <repair.json> [--threads 14] [--time-limit 25] [--out <json>]\n"
    );
}

// ---------------------------------------------------------------------------
// Savestate & M64 I/O
// ---------------------------------------------------------------------------

fn load_savestate_file(game: &mut SM64Game, path: &str) -> Result<SaveState> {
    let bytes = std::fs::read(path).with_context(|| format!("reading savestate {path}"))?;
    if bytes.len() >= 8 && &bytes[..8] == b"SM64SAVE" {
        let save = SaveState::from_bytes(bytes)?;
        game.load_state(&save)?;
        return Ok(save);
    }
    // Raw linear WASM memory dump (16,121,856 bytes from Python sm64_binds / jp_port).
    let ro = game.read_only_memory();
    let needed = bytes.len() as u64;
    let (store, _, memory) = game.wasm_parts();
    let cur = memory.view(store).data_size();
    if cur < needed {
        let pages = ((needed - cur) + 65535) / 65536;
        memory.grow(store, pages as u32)?;
    }
    let view = memory.view(store);
    let stack_end = ro.start.min(bytes.len());
    view.write(0, &bytes[..stack_end])?;
    if bytes.len() > ro.end {
        view.write(ro.end as u64, &bytes[ro.end..])?;
    }
    Ok(game.save_state())
}

fn load_m64(path: &str) -> Result<Vec<GamePad>> {
    let bytes = std::fs::read(path).with_context(|| format!("reading m64 {path}"))?;
    let body = if bytes.len() >= 0x400 && &bytes[..4] == b"M64\x1a" {
        let samples = u32::from_le_bytes(bytes[0x18..0x1C].try_into().unwrap()) as usize;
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

#[allow(dead_code)]
#[inline]
fn read_time_stop(game: &SM64Game) -> i32 {
    let mut buf = [0u8; 4];
    if game.read_memory(JP_ADDR_TIME_STOP, &mut buf).is_ok() {
        i32::from_le_bytes(buf)
    } else {
        0
    }
}

#[inline]
fn is_dialog_act(act: u32) -> bool {
    matches!(
        act,
        ACT_READING_NPC_DIALOG | ACT_READING_AUTOMATIC_DIALOG | ACT_READING_SIGN | ACT_WAITING_FOR_DIALOG
    )
}

#[inline]
fn is_star_dance_act(act: u32) -> bool {
    matches!(
        act,
        ACT_STAR_DANCE_EXIT | ACT_STAR_DANCE_WATER | ACT_STAR_DANCE_NO_EXIT | ACT_FALL_AFTER_STAR_GRAB
    )
}

#[inline]
fn is_busy(st: &St) -> bool {
    st.play_mode != 0 || st.transition != 0 || st.in_save_menu() || st.act_select || st.action == 0
}

#[inline]
fn dialog_mash_pad(st: &St, prev_btn: u16) -> GamePad {
    if st.dialog >= 0 && st.dialog != 20 && st.dialog_state == 1 {
        // For JP cap-switch save prompt (DIALOG_010/011/012), pick Don't Save (menu_line == 2) for fastest clear!
        if st.dialog_choice && st.dialog_last_page && matches!(st.dialog, 10 | 11 | 12) && st.menu_line == 1 {
            return GamePad::new(0, 80, -80);
        }
        let btn = if (prev_btn & A_BUTTON) != 0 { B_BUTTON } else { A_BUTTON };
        GamePad::new(btn, 0, 0)
    } else {
        GamePad::new(0, 0, 0)
    }
}

#[inline]
fn save_menu_mash_pad(st: &St, prev_btn: u16) -> GamePad {
    if st.in_save_menu() || st.act_select {
        let btn = if (prev_btn & A_BUTTON) == 0 { A_BUTTON } else { 0 };
        GamePad::new(btn, 0, 0)
    } else {
        dialog_mash_pad(st, prev_btn)
    }
}

#[inline]
fn is_star_or_key_obj(o: &Obj) -> bool {
    (o.interact_type & INTERACT_STAR_OR_KEY) != 0
        || matches!(
            o.bhv_name(),
            "bhvStar"
                | "bhvSpawnedStar"
                | "bhvSpawnedStarNoLevelExit"
                | "bhvStarSpawnCoordinates"
                | "bhvBowserKey"
                | "bhvGrandStar"
        )
}

fn star_obj_rest_pos(o: &Obj) -> [f32; 3] {
    if matches!(
        o.bhv_name(),
        "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit" | "bhvStarSpawnCoordinates"
    ) && (o.home[0] != 0.0 || o.home[1] != 0.0 || o.home[2] != 0.0)
    {
        o.home
    } else {
        o.pos
    }
}

/// Convert a world-space horizontal vector (dx, dz) into SM64 stick (sx, sy) given camera yaw.
#[inline]
fn world_dir_to_stick(dx: f32, dz: f32, cam_yaw: i16, mag: f32) -> (i8, i8) {
    let d = dx.hypot(dz);
    if d < 1e-4 {
        return (0, 0);
    }
    let world_ang = dx.atan2(dz); // SM64 yaw: 0 = +z, pi/2 = +x
    let cam_ang = (cam_yaw as f32) * TAU / 65536.0;
    // In SM64, intendedYaw = cam_yaw + atan2(-stick_y, stick_x) (stick_y > 0 goes away from camera = cam_yaw + pi)
    let rel = world_ang - cam_ang;
    let sx = (-rel.sin() * mag).round().clamp(-127.0, 127.0) as i8;
    let sy = (-rel.cos() * mag).round().clamp(-127.0, 127.0) as i8;
    (sx, sy)
}

fn pad_to_json(p: GamePad) -> Value {
    json!([p.button, p.stick_x, p.stick_y])
}

fn write_result_json(path: &str, val: &Value) -> Result<()> {
    if let Some(parent) = Path::new(path).parent() {
        std::fs::create_dir_all(parent)?;
    }
    let text = serde_json::to_string_pretty(val)?;
    std::fs::write(path, text)?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Goal Specification & Verification
// ---------------------------------------------------------------------------

#[allow(dead_code)]
#[derive(Debug, Clone)]
struct VisitGoal {
    start_course_stars: [u8; 25],
    start_save_flags: u32,
    start_lives: i8,
    req_course_bits: Vec<(i16, u8)>, // (course 1..=25, star_idx 0..=6)
    req_sf_mask: u32,
    expected_next_level: Option<u16>,
    expected_next_area: Option<u8>,
    visit_level: u16,
}

impl VisitGoal {
    fn stars_and_flags_met(&self, st: &St) -> bool {
        for &(course, idx) in &self.req_course_bits {
            if !st.has_star(course, idx) {
                return false;
            }
        }
        (st.save_flags & self.req_sf_mask) == self.req_sf_mask
    }

    fn area_ok(&self, st: &St, lvl: u16) -> bool {
        match self.expected_next_area {
            Some(ea) if lvl == LEVEL_CASTLE as u16 || lvl == 16 || lvl == 26 => st.area == ea,
            _ => true,
        }
    }

    fn fully_done(&self, st: &St) -> bool {
        if !st.alive() || !self.stars_and_flags_met(st) {
            return false;
        }
        match self.expected_next_level {
            None | Some(0) => true,
            Some(lvl) if self.visit_level == LEVEL_CASTLE as u16 && lvl != LEVEL_CASTLE as u16 => {
                // Castle hub -> course entry: visit ends as soon as level changes to the target course!
                st.level == lvl
            }
            Some(lvl) => st.level == lvl && self.area_ok(st, lvl) && !is_busy(st),
        }
    }

    fn star_grab_stage_done(&self, st: &St) -> bool {
        if !st.alive() || !self.stars_and_flags_met(st) {
            return false;
        }
        if self.visit_level == LEVEL_CASTLE as u16 && self.expected_next_level != Some(LEVEL_CASTLE as u16) {
            // In Castle hub (e.g. Toad2 / MIPS1 / MIPS2), star grab completes once star dance finishes!
            st.controllable()
        } else {
            self.fully_done(st)
        }
    }

    fn stars_gained_labels(&self, end: &St) -> Vec<String> {
        let mut out = Vec::new();
        for c in 0..25 {
            let diff = (end.course_stars[c] & 0x7f) & !(self.start_course_stars[c] & 0x7f);
            for b in 0..7u8 {
                if (diff & (1 << b)) != 0 {
                    out.push(format!("c{}:s{}", c + 1, b));
                }
            }
        }
        let sf_diff = (end.save_flags & IMPORTANT_SF_MASK) & !(self.start_save_flags & IMPORTANT_SF_MASK);
        for b in 0..32u32 {
            if (sf_diff & (1 << b)) != 0 {
                let name = match b {
                    1 => "WingCap".to_string(),
                    2 => "MetalCap".to_string(),
                    3 => "VanishCap".to_string(),
                    4 => "Key1".to_string(),
                    5 => "Key2".to_string(),
                    24 => "Castle:Toad1".to_string(),
                    25 => "Castle:Toad2".to_string(),
                    26 => "Castle:Toad3".to_string(),
                    27 => "Castle:MIPS1".to_string(),
                    28 => "Castle:MIPS2".to_string(),
                    _ => format!("sf:bit{b}"),
                };
                out.push(name);
            }
        }
        out
    }

    fn save_flags_gained(&self, end: &St) -> u32 {
        (end.save_flags & IMPORTANT_SF_MASK) & !(self.start_save_flags & IMPORTANT_SF_MASK)
    }
}

/// Mash cleanly through star dance, dialogs, and save menu until expected_next_level is reached.
fn finish_tail_to_exit(
    game: &mut SM64Game,
    mut st: St,
    goal: &VisitGoal,
    mut prev_btn: u16,
    max_frames: usize,
) -> Result<(Vec<GamePad>, St)> {
    let mut tail = Vec::new();
    for _ in 0..max_frames {
        if goal.star_grab_stage_done(&st) {
            break;
        }
        if !st.alive() {
            break;
        }
        let pad = if st.in_save_menu() || st.act_select {
            save_menu_mash_pad(&st, prev_btn)
        } else if st.in_dialog() || is_dialog_act(st.action) {
            dialog_mash_pad(&st, prev_btn)
        } else if is_star_dance_act(st.action) || is_busy(&st) {
            // During star dance / exit transition, neutral or dialog/save mash.
            save_menu_mash_pad(&st, prev_btn)
        } else {
            // Controllable, still in level (e.g. non-exit star or waiting for transition).
            GamePad::new(0, 0, 0)
        };
        game.step_game(pad)?;
        prev_btn = pad.button;
        tail.push(pad);
        st = read_state(game, st.frame + 1, false);
    }
    Ok((tail, st))
}

/// Verify a candidate pad sequence from scratch on a fresh JP SM64Game loaded from `savestate_path`.
fn verify_fresh(
    game_gen: &SM64GameGenerator,
    savestate_path: &str,
    pads: &[GamePad],
    goal: &VisitGoal,
) -> Result<(bool, St)> {
    let mut game = game_gen.create_game()?;
    let _ = load_savestate_file(&mut game, savestate_path)?;
    let mut frame = 0u32;
    for &p in pads {
        game.step_game(p)?;
        frame += 1;
    }
    let st = read_state(&game, frame, true);
    Ok((goal.fully_done(&st), st))
}

// ---------------------------------------------------------------------------
// Custom Objective: Live Star / Key / Point Chase for obrrt_search::ga::Worker
// ---------------------------------------------------------------------------

struct DirectStarObj {
    course: i16,
    star_idx: u8,
    req_sf_mask: u32,
    target_pos: [f32; 3],
    zone: (u16, u8),
}

impl Objective for DirectStarObj {
    fn kind(&self) -> &'static str {
        "JpOpt::DirectStar"
    }
    fn key(&self) -> String {
        format!("JpOpt::DirectStar({},{},{:#x})", self.course, self.star_idx, self.req_sf_mask)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        100.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.alive() && s.zone() == self.zone
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target_pos)
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() {
            return Eta::Lost;
        }
        let star_ok = self.course <= 0 || s.has_star(self.course, self.star_idx);
        let sf_ok = (s.save_flags & self.req_sf_mask) == self.req_sf_mask;
        if star_ok && sf_ok && (self.course > 0 || self.req_sf_mask != 0) {
            return Eta::Done;
        }
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        let d = dist(s.pos, self.target_pos);
        Eta::Frames(frames_for(d).max(1.0))
    }
}

struct DirectPointObj {
    label: String,
    target_pos: [f32; 3],
    radius: f32,
    zone: (u16, u8),
    target_level: Option<u16>,
}

impl Objective for DirectPointObj {
    fn kind(&self) -> &'static str {
        "JpOpt::DirectPoint"
    }
    fn key(&self) -> String {
        self.label.clone()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        50.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.alive() && s.zone() == self.zone
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target_pos)
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() {
            return Eta::Lost;
        }
        if let Some(lvl) = self.target_level {
            if s.level == lvl {
                return Eta::Done;
            }
        }
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        let d = dist(s.pos, self.target_pos);
        if d <= self.radius {
            return Eta::Done;
        }
        Eta::Frames(frames_for((d - self.radius).max(0.0)).max(0.5))
    }
}

struct DirectRedCoinObj {
    target_pos: [f32; 3],
    start_rc: i16,
    zone: (u16, u8),
}

impl Objective for DirectRedCoinObj {
    fn kind(&self) -> &'static str {
        "JpOpt::RedCoin"
    }
    fn key(&self) -> String {
        format!("JpOpt::RedCoin({},{:.0},{:.0})", self.start_rc, self.target_pos[0], self.target_pos[2])
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        80.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.alive() && s.zone() == self.zone && s.red_coins == self.start_rc
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target_pos)
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != self.zone {
            return Eta::Lost;
        }
        if s.red_coins > self.start_rc {
            return Eta::Done;
        }
        let d = dist(s.pos, self.target_pos);
        Eta::Frames(frames_for(d).max(1.0))
    }
}

/// Objective for JP `#if !BUGFIX_DIALOG_TIME_STOP` cap-switch unblock (e.g. V40 CotMC):
/// Swim/climb onto dry ground near `target_pos` so `mario_ready_to_speak()` triggers
/// `CUTSCENE_CAP_SWITCH_PRESS` (`DIALOG_010/011/012`), clearing `TIME_STOP_ENABLED` so
/// the 8-red-coin star can spawn!
struct ClearCapSwitchDialogObj {
    target_pos: [f32; 3],
    zone: (u16, u8),
}

impl Objective for ClearCapSwitchDialogObj {
    fn kind(&self) -> &'static str {
        "JpOpt::ClearCapSwitchDialog"
    }
    fn key(&self) -> String {
        format!("JpOpt::ClearCapSwitchDialog({:.0},{:.0})", self.target_pos[0], self.target_pos[2])
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        120.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.alive() && s.zone() == self.zone
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target_pos)
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != self.zone {
            return Eta::Lost;
        }
        let d = dist(s.pos, self.target_pos);
        // Done as soon as Mario triggers the cap-switch dialog/cutscene near the star platform!
        if (s.in_dialog() || is_dialog_act(s.action) || matches!(s.dialog, 10 | 11 | 12)) && d < 900.0 {
            return Eta::Done;
        }
        let in_water = (s.action & 0x0000_00C0) == 0x0000_00C0 || (s.action & 0x0000_2000) != 0;
        let on_dry_ground = !in_water && (s.action & ACT_FLAG_AIR) == 0;
        if on_dry_ground && d < 500.0 {
            return Eta::Done;
        }
        Eta::Frames((frames_for(d) + if in_water { 8.0 } else { 0.0 }).max(1.0))
    }
}

/// Direct chase & grab objective for MIPS (`bhvMips`) in Castle Basement.
struct DirectMipsObj {
    zone: (u16, u8),
    req_bit: u32,
}

impl Objective for DirectMipsObj {
    fn kind(&self) -> &'static str {
        "JpOpt::GrabMips"
    }
    fn key(&self) -> String {
        format!("JpOpt::GrabMips({:#x})", self.req_bit)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        110.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.alive() && s.zone() == self.zone && (s.save_flags & self.req_bit) == 0
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        s.objects()
            .iter()
            .find(|o| o.bhv_name() == "bhvMips")
            .map(|o| o.pos)
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != self.zone {
            return Eta::Lost;
        }
        if (s.save_flags & self.req_bit) != 0
            || s.in_dialog()
            || is_dialog_act(s.action)
            || s.held_slot.is_some()
        {
            return Eta::Done;
        }
        if let Some(m) = s.objects().iter().find(|o| o.bhv_name() == "bhvMips") {
            let d = dist(s.pos, m.pos);
            Eta::Frames(frames_for(d).max(1.0))
        } else {
            Eta::Lost
        }
    }
}

fn default_ga_params(scale: f64) -> GaParams {
    GaParams {
        scale,
        fitness: Fitness::Steps,
        new_ops: true,
        pink: 0.0,
        per_objective_budget: false,
    }
}

// ---------------------------------------------------------------------------
// Repair Bundle Schema & Trajectory-Guided Lockstep
// ---------------------------------------------------------------------------

#[allow(dead_code)]
#[derive(Debug, Clone)]
struct TrajFrame {
    frame: u32,
    level: u16,
    area: u8,
    pos: [f32; 3],
    vel: [f32; 3],
    yaw: i16,
    action: u32,
    coins: i16,
    red_coins: i16,
    stars: i16,
    save_flags: u32,
}

#[derive(Debug, Clone)]
struct RepairBundle {
    visit_idx: i64,
    level: u16,
    level_name: String,
    act: u8,
    expected_next_level: Option<u16>,
    expected_next_area: Option<u8>,
    first_diff_rel: Option<usize>,
    root_cause: String,
    stars_collected: Vec<(i16, u8, String, Option<[f32; 3]>)>,
    us_traj: Vec<TrajFrame>,
    us_inputs: Vec<GamePad>,
    us_dialog_frames: Vec<bool>,
    dialog_starts_rel: Vec<usize>,
    act_dlg_starts_rel: Vec<usize>,
    cutscene_unfreezes_rel: Vec<usize>,
    dialog_ids: Vec<i16>,
    needs_red_coins: bool,
    target_sf_gain: u32,
}

impl RepairBundle {
    #[inline]
    fn us_in_dialog(&self, u_idx: usize) -> bool {
        self.us_dialog_frames.get(u_idx).copied().unwrap_or(false)
    }
}

fn load_repair_bundle(path: &str) -> Result<RepairBundle> {
    let txt = std::fs::read_to_string(path).with_context(|| format!("reading bundle {path}"))?;
    let v: Value = serde_json::from_str(&txt).with_context(|| format!("parsing bundle {path}"))?;

    let visit_idx = v["visit_idx"].as_i64().unwrap_or(-1);
    let level = v["level"].as_u64().unwrap_or(0) as u16;
    let level_name = v["level_name"].as_str().unwrap_or("?").to_string();
    let act = v["act"].as_u64().unwrap_or(1) as u8;
    let entry_frame = v["entry_frame"].as_u64().unwrap_or(0) as usize;
    let expected_next_level = v["expected_next_level"].as_u64().map(|x| x as u16);
    let first_diff_rel = v["stage1_first_diff"]["rel_frame"].as_u64().map(|x| x as usize);
    let root_cause = v["root_cause"].as_str().unwrap_or("").to_string();

    let mut stars_collected = Vec::new();
    if let Some(arr) = v["stars_collected"].as_array() {
        for item in arr {
            let c = item["course"].as_i64().unwrap_or(0) as i16;
            let idx = item["star_idx"].as_u64().unwrap_or(0) as u8;
            let lbl = item["star_label"].as_str().unwrap_or("?").to_string();
            let pos = item["pos"].as_array().and_then(|p| {
                if p.len() >= 3 {
                    Some([
                        p[0].as_f64()? as f32,
                        p[1].as_f64()? as f32,
                        p[2].as_f64()? as f32,
                    ])
                } else {
                    None
                }
            });
            stars_collected.push((c, idx, lbl, pos));
        }
    }

    let mut us_traj = Vec::new();
    if let Some(arr) = v["us_trajectory"].as_array() {
        us_traj.reserve(arr.len());
        for row in arr {
            if let Some(r) = row.as_array() {
                if r.len() >= 15 {
                    us_traj.push(TrajFrame {
                        frame: r[0].as_u64().unwrap_or(0) as u32,
                        level: r[1].as_u64().unwrap_or(0) as u16,
                        area: r[2].as_u64().unwrap_or(0) as u8,
                        pos: [
                            r[3].as_f64().unwrap_or(0.0) as f32,
                            r[4].as_f64().unwrap_or(0.0) as f32,
                            r[5].as_f64().unwrap_or(0.0) as f32,
                        ],
                        vel: [
                            r[6].as_f64().unwrap_or(0.0) as f32,
                            r[7].as_f64().unwrap_or(0.0) as f32,
                            r[8].as_f64().unwrap_or(0.0) as f32,
                        ],
                        yaw: r[9].as_i64().unwrap_or(0) as i16,
                        action: r[10].as_u64().unwrap_or(0) as u32,
                        coins: r[11].as_i64().unwrap_or(0) as i16,
                        red_coins: r[12].as_i64().unwrap_or(0) as i16,
                        stars: r[13].as_i64().unwrap_or(0) as i16,
                        save_flags: r[14].as_u64().unwrap_or(0) as u32,
                    });
                }
            }
        }
    }

    let mut us_inputs = Vec::new();
    if let Some(arr) = v["us_inputs"].as_array() {
        us_inputs.reserve(arr.len());
        for row in arr {
            if let Some(r) = row.as_array() {
                if r.len() >= 3 {
                    us_inputs.push(GamePad::new(
                        r[0].as_u64().unwrap_or(0) as u16,
                        r[1].as_i64().unwrap_or(0) as i8,
                        r[2].as_i64().unwrap_or(0) as i8,
                    ));
                }
            }
        }
    }

    let target_sf_gain = if us_traj.len() >= 2 {
        let sf0 = us_traj[0].save_flags;
        let sf1 = us_traj[us_traj.len() - 1].save_flags;
        (sf1 & IMPORTANT_SF_MASK) & !(sf0 & IMPORTANT_SF_MASK)
    } else {
        0
    };

    // Build per-frame US dialog mask from bundle["dialogs"]
    let mut us_dialog_frames = vec![false; us_inputs.len().max(us_traj.len())];
    let mut dialog_starts_rel = Vec::new();
    let mut dialog_ids = Vec::new();
    if let Some(dlgs) = v["dialogs"].as_array() {
        for d in dlgs {
            if let Some(id) = d["id"].as_i64() {
                dialog_ids.push(id as i16);
            }
            let sf = d["start_frame"].as_u64().unwrap_or(0) as usize;
            let ef = d["end_frame"].as_u64().unwrap_or(0) as usize;
            if sf >= entry_frame && ef >= sf {
                let rel0 = sf.saturating_sub(entry_frame);
                let rel1 = ef.saturating_sub(entry_frame).min(us_dialog_frames.len().saturating_sub(1));
                dialog_starts_rel.push(rel0);
                for flag in &mut us_dialog_frames[rel0..=rel1] {
                    *flag = true;
                }
            }
        }
    }
    let needs_red_coins = us_traj.iter().any(|t| t.red_coins >= 8);
    let expected_next_area = us_traj
        .last()
        .and_then(|t| {
            if expected_next_level.is_some_and(|el| t.level == el) {
                Some(t.area)
            } else {
                None
            }
        });

    // Detect FIRST frame of each ACT_READING_*_DIALOG block (often ~19 frames earlier than dialog box open!)
    let mut act_dlg_starts_rel = Vec::new();
    let mut prev_da = false;
    for (u, t) in us_traj.iter().enumerate() {
        let da = is_dialog_act(t.action);
        if da && !prev_da {
            act_dlg_starts_rel.push(u);
        }
        prev_da = da;
    }

    // Detect non-dialog cutscene TIME_STOP unfreeze frames (pos frozen >= 15f while vel != 0, then moves!)
    let mut cutscene_unfreezes_rel = Vec::new();
    let mut frozen_run = 0usize;
    for u in 1..us_traj.len() {
        let prev = &us_traj[u - 1];
        let cur = &us_traj[u];
        let is_f = cur.level == prev.level
            && cur.area == prev.area
            && cur.action == prev.action
            && !is_dialog_act(cur.action)
            && !is_star_dance_act(cur.action)
            && dist(cur.pos, prev.pos) < 0.01
            && (cur.vel[0].abs() + cur.vel[1].abs() + cur.vel[2].abs()) > 1.0;
        if is_f {
            frozen_run += 1;
        } else {
            if frozen_run >= 15 {
                cutscene_unfreezes_rel.push(u);
            }
            frozen_run = 0;
        }
    }

    Ok(RepairBundle {
        visit_idx,
        level,
        level_name,
        act,
        expected_next_level,
        expected_next_area,
        first_diff_rel,
        root_cause,
        stars_collected,
        us_traj,
        us_inputs,
        us_dialog_frames,
        dialog_starts_rel,
        act_dlg_starts_rel,
        cutscene_unfreezes_rel,
        dialog_ids,
        needs_red_coins,
        target_sf_gain,
    })
}

fn build_bundle_goal(bundle: &RepairBundle, start_st: &St) -> VisitGoal {
    let mut req_course_bits = Vec::new();
    let mut req_sf_mask = bundle.target_sf_gain;
    for &(c, idx, ref lbl, _) in &bundle.stars_collected {
        if c >= 1 && c <= 25 {
            req_course_bits.push((c, idx));
        } else if c == 0 {
            // Castle secret star (Toad 1/2/3 or MIPS 1/2)
            let bit = match lbl.as_str() {
                "Toad1" => Some(24),
                "Toad2" => Some(25),
                "Toad3" => Some(26),
                "MIPS1" => Some(27),
                "MIPS2" => Some(28),
                _ => None,
            };
            if let Some(b) = bit {
                req_sf_mask |= 1 << b;
            }
        }
    }
    VisitGoal {
        start_course_stars: start_st.course_stars,
        start_save_flags: start_st.save_flags,
        start_lives: start_st.lives,
        req_course_bits,
        req_sf_mask,
        expected_next_level: bundle.expected_next_level,
        expected_next_area: bundle.expected_next_area,
        visit_level: bundle.level,
    }
}

#[derive(Debug, Clone, Copy)]
struct PdConfig {
    kp: f32,
    kd: f32,
    cap: f32,
    max_dist: f32,
    dlg_exit_shift: i32,
    early_dlg_handoff: bool,
}

impl PdConfig {
    const NONE: PdConfig = PdConfig {
        kp: 0.0,
        kd: 0.0,
        cap: 0.0,
        max_dist: 0.0,
        dlg_exit_shift: 0,
        early_dlg_handoff: false,
    };
}

#[allow(dead_code)]
#[derive(Debug, Clone)]
struct ReplayOutcome {
    passed: bool,
    goals_met: bool,
    jp_pads: Vec<GamePad>,
    jp_to_u: Vec<usize>,
    end_st: St,
    first_div_u: Option<usize>,
    first_div_j: Option<usize>,
    first_div_dist: f32,
    rejoin_err: f32,
    first_dlg_stop_err: f32,
    reached_new_area: bool,
    matched_u_max: usize,
    min_dist_after_div: f32,
    min_dist_to_target: f32,
    dialogs_paired: usize,
    target_dlgs_hit: usize,
    saw_spawned_star: bool,
    max_red_coins: i16,
    max_wip: i64,
    best_u_idx: usize,
}

/// Find the exact US post-dialog release frame matching JP's state `st` right when JP exits a dialog.
fn resync_u_after_dialog(
    bundle: &RepairBundle,
    st: &St,
    u_cur: usize,
    shift: i32,
) -> usize {
    let n_u = bundle.us_inputs.len().min(bundle.us_traj.len());
    if n_u == 0 {
        return 0;
    }
    let lo = u_cur.saturating_sub(15);
    let hi = (u_cur + 55).min(n_u);
    let mut best_u = u_cur.min(n_u);
    let mut best_d = f32::INFINITY;
    let mut found_release = false;

    for u in lo..hi {
        let ut = &bundle.us_traj[u];
        if ut.level != st.level || ut.area != st.area || is_dialog_act(ut.action) {
            continue;
        }
        let d = dist(st.pos, ut.pos);
        // Check if US moves on the NEXT frame (meaning u is the exact last frozen frame before movement!)
        let moves_next = if u + 1 < n_u {
            let utn = &bundle.us_traj[u + 1];
            dist(ut.pos, utn.pos) > 0.15
                || utn.vel[0].abs() > 0.1
                || utn.vel[1].abs() > 0.1
                || utn.vel[2].abs() > 0.1
                || utn.action != ut.action
        } else {
            true
        };
        if !found_release {
            if d < best_d - 0.5 || (d <= best_d + 1.0 && moves_next) {
                best_d = d.min(best_d);
                best_u = u + 1;
                if d < 60.0 && moves_next {
                    found_release = true;
                }
            }
        } else if d < best_d - 2.0 && moves_next {
            best_d = d;
            best_u = u + 1;
        }
    }
    // Fallback: if nothing close matched, advance past dialog_act only (NOT full end_frame closing frames)
    if best_d > 300.0 {
        let mut u = u_cur;
        while u < n_u && is_dialog_act(bundle.us_traj[u].action) {
            u += 1;
        }
        best_u = u;
    }
    (best_u as isize + shift as isize).clamp(0, n_u as isize) as usize
}

/// Pure-JP trajectory-guided lockstep suffix replayer against `bundle.us_traj` + `bundle.us_inputs`.
/// Starts from the game's current state (already at `u_start`), plays `prefix_pads` first if any,
/// then replays `us_inputs[u_start..]` with JP dialog sync, busy/save-menu sync, and optional PD assist.
fn run_traj_lockstep(
    game: &mut SM64Game,
    mut st: St,
    bundle: &RepairBundle,
    goal: &VisitGoal,
    u_start: usize,
    prefix_pads: &[GamePad],
    pd: PdConfig,
    prev_btn0: u16,
    max_total_steps: usize,
) -> Result<ReplayOutcome> {
    let mut jp_pads = Vec::with_capacity(bundle.us_inputs.len() + 60);
    let mut jp_to_u = Vec::with_capacity(bundle.us_inputs.len() + 60);
    let mut prev_btn = prev_btn0;
    let mut target_dlgs_seen: Vec<i16> = Vec::new();
    let mut record_dlg = |d: i16| {
        if d >= 0 && bundle.dialog_ids.contains(&d) && !target_dlgs_seen.contains(&d) {
            target_dlgs_seen.push(d);
        }
    };

    let mut cut_early_for_dlg = false;
    for &p in prefix_pads {
        // Optional early dialog handoff during mutated splice window (half of Phase A threads)
        if pd.early_dlg_handoff && (st.in_dialog() || is_dialog_act(st.action)) {
            record_dlg(st.dialog);
            cut_early_for_dlg = true;
            break;
        }
        game.step_game(p)?;
        prev_btn = p.button;
        jp_pads.push(p);
        jp_to_u.push(u_start);
        st = read_state(game, st.frame + 1, false);
        record_dlg(st.dialog);
        if !st.alive() {
            break;
        }
    }

    let n_u = bundle.us_inputs.len().min(bundle.us_traj.len());
    let mut u_idx = if cut_early_for_dlg {
        // Align u_idx to the FIRST ACT_READING_*_DIALOG frame nearest to u_start (not dialog box open!)
        let near_act = bundle
            .act_dlg_starts_rel
            .iter()
            .copied()
            .min_by_key(|&ds| ds.abs_diff(u_start))
            .filter(|&ds| ds.abs_diff(u_start) < 90);
        near_act
            .or_else(|| {
                bundle
                    .dialog_starts_rel
                    .iter()
                    .copied()
                    .min_by_key(|&ds| ds.abs_diff(u_start))
                    .filter(|&ds| ds.abs_diff(u_start) < 90)
            })
            .unwrap_or(u_start)
            .min(n_u)
    } else {
        u_start.min(n_u)
    };
    let rejoin_err = if !prefix_pads.is_empty() && u_idx > 0 && u_idx <= n_u {
        let ut_r = &bundle.us_traj[u_idx - 1];
        if st.level == ut_r.level && st.area == ut_r.area {
            let pd_err = dist(st.pos, ut_r.pos);
            let vd_err = dist(st.vel, ut_r.vel);
            let act_pen = if st.action == ut_r.action { 0.0 } else { 25.0 };
            pd_err + 2.0 * vd_err + act_pen
        } else {
            9999.0
        }
    } else {
        0.0
    };
    let us_is_ts_frozen = |u: usize| -> bool {
        if u == 0 || u >= n_u {
            return false;
        }
        let prev = &bundle.us_traj[u - 1];
        let cur = &bundle.us_traj[u];
        cur.level == prev.level
            && cur.area == prev.area
            && cur.action == prev.action
            && !is_dialog_act(cur.action)
            && !is_star_dance_act(cur.action)
            && dist(cur.pos, prev.pos) < 0.01
            && (cur.vel[0].abs() + cur.vel[1].abs() + cur.vel[2].abs()) > 1.0
    };
    let mut in_paired_dlg = false;
    let mut in_paired_dance = false;
    let mut dance_hold_count = 0usize;
    let mut in_paired_ts = false;
    let mut ts_hold_count = 0usize;
    let mut prev_level = st.level;
    let mut prev_area = st.area;
    let mut first_dlg_stop_err = f32::INFINITY;
    let mut reached_new_area = false;
    let mut first_div_u = None;
    let mut first_div_j = None;
    let mut first_div_dist = 0.0f32;
    let mut matched_u_max = u_start;
    let mut min_dist_after_div = f32::INFINITY;
    let mut min_dist_to_target = f32::INFINITY;
    let mut dialogs_paired = 0usize;
    let mut saw_spawned_star = false;
    let target_star_pos = bundle.stars_collected.first().and_then(|x| x.3);
    let mut max_red_coins = st.red_coins;
    let mut steps = jp_pads.len();

    while u_idx < n_u && steps < max_total_steps && st.alive() {
        if goal.fully_done(&st) {
            break;
        }
        // If all target stars/save_flags are already collected and Mario is in star dance / save menu, finish immediately!
        if goal.stars_and_flags_met(&st)
            && (is_star_dance_act(st.action) || st.in_save_menu() || st.transition != 0)
            && goal.expected_next_level != Some(bundle.level)
        {
            let (tail, end_st) = finish_tail_to_exit(game, st, goal, prev_btn, 180)?;
            jp_pads.extend_from_slice(&tail);
            st = end_st;
            break;
        }

        // Area-change resync (e.g. CCM chimney warp L5 A1 -> L5 A2 resets Mario pos/vel/action cleanly!)
        if st.level == prev_level && st.area != prev_area {
            reached_new_area = true;
            if bundle.us_traj[u_idx].level != st.level || bundle.us_traj[u_idx].area != st.area {
                let lo = u_idx.saturating_sub(35);
                let hi = (u_idx + 55).min(n_u);
                if let Some(u_match) = (lo..hi).find(|&u| {
                    let t = &bundle.us_traj[u];
                    t.level == st.level && t.area == st.area && dist(st.pos, t.pos) < 120.0
                }) {
                    u_idx = (u_match as isize + pd.dlg_exit_shift as isize).clamp(0, n_u as isize) as usize;
                    if u_idx >= n_u {
                        break;
                    }
                }
            }
        }
        prev_level = st.level;
        prev_area = st.area;

        let ut = &bundle.us_traj[u_idx];
        let u_in_d = is_dialog_act(ut.action) || bundle.us_in_dialog(u_idx);
        let j_in_d = st.in_dialog() || is_dialog_act(st.action);
        let j_in_no_exit_dance = st.action == ACT_STAR_DANCE_NO_EXIT;
        let u_in_no_exit_dance = ut.action == ACT_STAR_DANCE_NO_EXIT;

        if j_in_no_exit_dance && u_in_no_exit_dance && !in_paired_dance {
            in_paired_dance = true;
            dance_hold_count = 0;
        }

        if u_in_d && j_in_d && !in_paired_dlg {
            in_paired_dlg = true;
            dialogs_paired += 1;
            if first_dlg_stop_err.is_infinite() && st.level == ut.level && st.area == ut.area {
                first_dlg_stop_err = dist(st.pos, ut.pos);
            }
        }

        // Case 1: Paired dialog finished on JP earlier than US -> exact release-frame resync!
        // IMPORTANT: if Mario is still in ACT_STAR_DANCE_NO_EXIT (e.g. 100c star DIALOG_013!),
        // do NOT skip past the remaining star-dance frames; let in_paired_dance resync on dance end!
        if in_paired_dlg && !j_in_d {
            if !j_in_no_exit_dance {
                u_idx = resync_u_after_dialog(bundle, &st, u_idx, pd.dlg_exit_shift);
            }
            in_paired_dlg = false;
            continue;
        }

        // Case 2: JP is in blocking dialog -> mash JP; advance u_idx while US is also in dialog
        if j_in_d {
            record_dlg(st.dialog);
            let pad = dialog_mash_pad(&st, prev_btn);
            game.step_game(pad)?;
            prev_btn = pad.button;
            jp_pads.push(pad);
            jp_to_u.push(u_idx);
            steps += 1;
            st = read_state(game, st.frame + 1, false);
            record_dlg(st.dialog);
            if u_in_d {
                u_idx += 1;
            }
            if in_paired_dlg && !(st.in_dialog() || is_dialog_act(st.action)) {
                if st.action != ACT_STAR_DANCE_NO_EXIT {
                    u_idx = resync_u_after_dialog(bundle, &st, u_idx, pd.dlg_exit_shift);
                }
                in_paired_dlg = false;
            }
            continue;
        }

        // Case 2.5: Paired ACT_STAR_DANCE_NO_EXIT (100c star!) sync so JP never eats post-dance inputs!
        if in_paired_dance && j_in_no_exit_dance && !u_in_no_exit_dance && dance_hold_count < 35 {
            let pad = GamePad::new(0, 0, 0);
            game.step_game(pad)?;
            prev_btn = 0;
            jp_pads.push(pad);
            jp_to_u.push(u_idx);
            steps += 1;
            dance_hold_count += 1;
            st = read_state(game, st.frame + 1, false);
            continue;
        }
        if in_paired_dance && !j_in_no_exit_dance {
            while u_idx < n_u && bundle.us_traj[u_idx].action == ACT_STAR_DANCE_NO_EXIT {
                u_idx += 1;
            }
            u_idx = (u_idx as isize + pd.dlg_exit_shift as isize).clamp(0, n_u as isize) as usize;
            in_paired_dance = false;
            if u_idx >= n_u {
                break;
            }
            continue;
        }

        // Case 3: Save menu on JP
        if st.in_save_menu() {
            let pad = save_menu_mash_pad(&st, prev_btn);
            game.step_game(pad)?;
            prev_btn = pad.button;
            jp_pads.push(pad);
            jp_to_u.push(u_idx);
            steps += 1;
            st = read_state(game, st.frame + 1, false);
            if u_idx < n_u && bundle.us_traj[u_idx].action == 0 {
                u_idx += 1;
            }
            continue;
        }

        // Case 3.5: Non-dialog cutscene TIME_STOP sync (e.g. WF 100c Red Coin Star spawn cutscene unfreeze!)
        let j_ts = (read_time_stop(game) & 0x02) != 0;
        let u_ts = us_is_ts_frozen(u_idx);
        if j_ts && u_ts && !in_paired_ts {
            in_paired_ts = true;
            ts_hold_count = 0;
        }
        if in_paired_ts && j_ts && !u_ts && ts_hold_count < 35 {
            // JP is still frozen past US's unfreeze frame: hold u_idx so unfreeze input isn't eaten!
            let pad = GamePad::new(0, 0, 0);
            game.step_game(pad)?;
            prev_btn = 0;
            jp_pads.push(pad);
            jp_to_u.push(u_idx);
            steps += 1;
            ts_hold_count += 1;
            st = read_state(game, st.frame + 1, false);
            continue;
        }
        if in_paired_ts && !j_ts {
            while u_idx < n_u && us_is_ts_frozen(u_idx) {
                u_idx += 1;
            }
            u_idx = (u_idx as isize + pd.dlg_exit_shift as isize).clamp(0, n_u as isize) as usize;
            in_paired_ts = false;
            if u_idx >= n_u {
                break;
            }
            continue;
        }

        // Normal lockstep frame: play us_inputs[u_idx] (with optional closed-loop PD stick assist!)
        // Note: us_traj[u_idx] is the state AFTER us_inputs[u_idx], so current state corresponds to us_traj[u_idx - 1].
        let mut pad = bundle.us_inputs[u_idx];
        // Prevent accidental pause-menu Exit Course (e.g. VCutM / dialog shift causing START while controllable)
        if st.play_mode == 2 && ut.action != 0 {
            pad = GamePad::new(if (prev_btn & START_BUTTON) == 0 { START_BUTTON } else { 0 }, 0, 0);
        } else if pd.kp > 0.0
            && u_idx > 0
            && st.controllable()
            && !is_busy(&st)
            && !is_star_dance_act(st.action)
            && !u_in_d
        {
            let ut_cur = &bundle.us_traj[u_idx - 1];
            if st.level == ut_cur.level && st.area == ut_cur.area && !is_dialog_act(ut_cur.action) {
                let dx = ut_cur.pos[0] - st.pos[0];
                let dz = ut_cur.pos[2] - st.pos[2];
                let hdist = dx.hypot(dz);
                if hdist > 0.5 && hdist < pd.max_dist {
                    let dvx = ut_cur.vel[0] - st.vel[0];
                    let dvz = ut_cur.vel[2] - st.vel[2];
                    let cx = dx * pd.kp + dvx * pd.kd;
                    let cz = dz * pd.kp + dvz * pd.kd;
                    let mag = cx.hypot(cz).min(pd.cap);
                    let (dsx, dsy) = world_dir_to_stick(cx, cz, st.cam_yaw, mag);
                    let sx = (pad.stick_x as i32 + dsx as i32).clamp(-127, 127) as i8;
                    let sy = (pad.stick_y as i32 + dsy as i32).clamp(-127, 127) as i8;
                    pad = GamePad::new(pad.button, sx, sy);
                }
            }
        }

        game.step_game(pad)?;
        prev_btn = pad.button;
        jp_pads.push(pad);
        let stepped_u = u_idx;
        jp_to_u.push(stepped_u + 1);
        steps += 1;
        u_idx += 1;
        let sample_objs = !saw_spawned_star && (steps % 25 == 0);
        st = read_state(game, st.frame + 1, sample_objs);
        if st.red_coins > max_red_coins {
            max_red_coins = st.red_coins;
        }
        if sample_objs {
            if st.objects().iter().any(|o| {
                o.bhv_name().contains("Spawned")
                    || o.bhv_name() == "bhvStarSpawnCoordinates"
                    || o.bhv_name() == "bhvBowserKey"
            }) {
                saw_spawned_star = true;
            }
        }
        if let Some(tp) = target_star_pos {
            if st.level == bundle.level {
                let dt = dist(st.pos, tp);
                if dt < min_dist_to_target {
                    min_dist_to_target = dt;
                }
            }
        }

        // Divergence tracking against us_traj[stepped_u] (exact same post-step frame!)
        if stepped_u < n_u
            && st.controllable()
            && !is_busy(&st)
            && st.level == bundle.level
            && bundle.us_traj[stepped_u].level == bundle.level
            && !bundle.us_in_dialog(stepped_u)
        {
            let ut2 = &bundle.us_traj[stepped_u];
            if ut2.action != 0 && !is_dialog_act(ut2.action) {
                let d = if st.area == ut2.area {
                    dist(st.pos, ut2.pos)
                } else {
                    9999.0
                };
                if first_div_u.is_none() {
                    if d > 4.0 {
                        first_div_u = Some(stepped_u);
                        first_div_j = Some(jp_pads.len());
                        first_div_dist = d;
                    } else {
                        matched_u_max = stepped_u;
                    }
                } else {
                    if d < min_dist_after_div {
                        min_dist_after_div = d;
                    }
                    if d < 15.0 && st.area == ut2.area {
                        matched_u_max = matched_u_max.max(stepped_u);
                    }
                }
            }
        }
    }

    // Automatic tail finish if goals met or mid-transition/save-menu
    if st.alive() && !goal.fully_done(&st) {
        if goal.stars_and_flags_met(&st)
            || st.in_save_menu()
            || st.in_dialog()
            || is_star_dance_act(st.action)
            || is_busy(&st)
        {
            let (tail, end_st) = finish_tail_to_exit(game, st, goal, prev_btn, 180)?;
            jp_pads.extend_from_slice(&tail);
            st = end_st;
        }
    }

    let end_with_objs = read_state(game, st.frame, true);
    if !saw_spawned_star
        && end_with_objs.objects().iter().any(|o| {
            o.bhv_name().contains("Spawned")
                || o.bhv_name() == "bhvStarSpawnCoordinates"
                || o.bhv_name() == "bhvBowserKey"
        })
    {
        saw_spawned_star = true;
    }
    let max_wip = end_with_objs.wip();
    Ok(ReplayOutcome {
        passed: goal.fully_done(&end_with_objs),
        goals_met: goal.stars_and_flags_met(&end_with_objs),
        jp_pads,
        jp_to_u,
        end_st: end_with_objs,
        first_div_u,
        first_div_j,
        first_div_dist,
        rejoin_err,
        first_dlg_stop_err,
        reached_new_area,
        matched_u_max,
        min_dist_after_div,
        min_dist_to_target,
        dialogs_paired,
        target_dlgs_hit: target_dlgs_seen.len(),
        saw_spawned_star,
        max_red_coins,
        max_wip,
        best_u_idx: u_idx,
    })
}

// ---------------------------------------------------------------------------
// Fast Direct Evolutionary Star/Point Chase GA (pure Rust, sync_from)
// ---------------------------------------------------------------------------

#[allow(dead_code)]
#[derive(Clone)]
struct ChaseGenome {
    pads: Vec<GamePad>,
}

fn random_chase_pad(rng: &mut SmallRng, st: &St, target: [f32; 3], jitter: f32) -> GamePad {
    let dx = target[0] - st.pos[0];
    let dz = target[2] - st.pos[2];
    let (bsx, bsy) = world_dir_to_stick(dx, dz, st.cam_yaw, 127.0);
    let sx = (bsx as f32 + rng.random_range(-jitter..=jitter)).round().clamp(-127.0, 127.0) as i8;
    let sy = (bsy as f32 + rng.random_range(-jitter..=jitter)).round().clamp(-127.0, 127.0) as i8;
    let mut btn = 0u16;
    let r: f32 = rng.random();
    if r < 0.22 {
        btn |= A_BUTTON;
    } else if r < 0.30 {
        btn |= B_BUTTON;
    } else if r < 0.36 {
        btn |= Z_TRIG;
    }
    GamePad::new(btn, sx, sy)
}

fn mutate_pads(base: &[GamePad], rng: &mut SmallRng, rate: f64, stick_sigma: f32) -> Vec<GamePad> {
    let mut out = base.to_vec();
    if out.is_empty() {
        return out;
    }
    let op = rng.random_range(0..6);
    match op {
        0 => {
            // Segment stick + button perturbation
            let len = out.len();
            let a = rng.random_range(0..len);
            let span = rng.random_range(1..=16.min(len - a));
            let dsx = rng.random_range(-stick_sigma..=stick_sigma);
            let dsy = rng.random_range(-stick_sigma..=stick_sigma);
            let toggle_btn = match rng.random_range(0..8) {
                0 => A_BUTTON,
                1 => B_BUTTON,
                2 => Z_TRIG,
                3 => U_CBUTTONS,
                4 => L_CBUTTONS,
                5 => R_CBUTTONS,
                _ => 0,
            };
            let set_mode = rng.random_bool(0.5);
            for p in &mut out[a..a + span] {
                p.stick_x = (p.stick_x as f32 + dsx).round().clamp(-127.0, 127.0) as i8;
                p.stick_y = (p.stick_y as f32 + dsy).round().clamp(-127.0, 127.0) as i8;
                if toggle_btn != 0 {
                    if set_mode {
                        p.button |= toggle_btn;
                    } else {
                        p.button &= !toggle_btn;
                    }
                }
            }
        }
        1 => {
            // Delete 1..=4 frames (speedup / phase advance)
            let k = rng.random_range(1..=4.min(out.len().saturating_sub(2).max(1)));
            if out.len() > k + 1 {
                let pos = rng.random_range(0..out.len() - k);
                out.drain(pos..pos + k);
            }
        }
        2 => {
            // Duplicate / insert 1..=3 frames (phase delay)
            let k = rng.random_range(1..=3);
            let pos = rng.random_range(0..out.len());
            let pad = out[pos];
            for _ in 0..k {
                out.insert(pos, pad);
            }
        }
        3 => {
            // Single-frame A/B/Z button injection (jump / dive / kick / ground-pound)
            let pos = rng.random_range(0..out.len());
            let span = rng.random_range(1..=4.min(out.len() - pos));
            let b = [A_BUTTON, B_BUTTON, Z_TRIG, A_BUTTON | Z_TRIG][rng.random_range(0..4)];
            for p in &mut out[pos..pos + span] {
                p.button ^= b;
            }
        }
        4 => {
            // Per-frame fine polish
            for p in &mut out {
                if rng.random_bool(rate) {
                    p.stick_x = (p.stick_x as f32 + rng.random_range(-stick_sigma..=stick_sigma))
                        .round()
                        .clamp(-127.0, 127.0) as i8;
                    p.stick_y = (p.stick_y as f32 + rng.random_range(-stick_sigma..=stick_sigma))
                        .round()
                        .clamp(-127.0, 127.0) as i8;
                }
                if rng.random_bool(rate * 0.25) {
                    let b = [A_BUTTON, B_BUTTON, Z_TRIG][rng.random_range(0..3)];
                    p.button ^= b;
                }
            }
        }
        _ => {
            // Replace a short span with a held stick direction + optional button
            let len = out.len();
            let a = rng.random_range(0..len);
            let span = rng.random_range(1..=12.min(len - a));
            let ang = rng.random_range(0.0..TAU);
            let mag = rng.random_range(40.0..127.0f32);
            let sx = (ang.sin() * mag).round().clamp(-127.0, 127.0) as i8;
            let sy = (ang.cos() * mag).round().clamp(-127.0, 127.0) as i8;
            let b = if rng.random_bool(0.3) {
                [A_BUTTON, B_BUTTON, Z_TRIG][rng.random_range(0..3)]
            } else {
                0
            };
            for p in &mut out[a..a + span] {
                *p = GamePad::new(b, sx, sy);
            }
        }
    }
    out
}

/// 14-thread direct star/key grabber from a checkpoint state, combining:
/// - Half the threads: `obrrt_objectives::Registry` (`Star::Collect`) / `DirectStarObj` via `obrrt_search::ga::Worker::attempt_full`
/// - Half the threads: fast direct evolutionary target-chase GA with `sync_from`
fn parallel_collect_star_from_checkpoint(
    game_gen: &SM64GameGenerator,
    start_save: &SaveState,
    start_st: &St,
    goal: &VisitGoal,
    target_pos: [f32; 3],
    seed_pads: Option<&[GamePad]>,
    horizon: usize,
    threads: usize,
    time_limit_sec: f64,
) -> Result<Option<(Vec<GamePad>, St)>> {
    let t0 = Instant::now();
    let best: Arc<Mutex<Option<(usize, Vec<GamePad>, St)>>> = Arc::new(Mutex::new(None));
    let best_len = Arc::new(AtomicUsize::new(usize::MAX));
    let found_any = Arc::new(AtomicBool::new(false));
    let first_found_ms = Arc::new(AtomicUsize::new(0));

    let (course, star_idx) = goal
        .req_course_bits
        .iter()
        .copied()
        .find(|&(c, i)| !start_st.has_star(c, i))
        .or_else(|| goal.req_course_bits.first().copied())
        .unwrap_or((0, 0));

    std::thread::scope(|sc| {
        for tid in 0..threads {
            let best = Arc::clone(&best);
            let best_len = Arc::clone(&best_len);
            let found_any = Arc::clone(&found_any);
            let first_found_ms = Arc::clone(&first_found_ms);
            sc.spawn(move || {
                let mut rng = SmallRng::seed_from_u64(0x9E37_79B9_7F4A_7C15u64 ^ ((tid as u64 + 1) * 0xBF58_476D_1CE4_E5B9));

                if tid < threads / 2 {
                    // Worker::attempt_full with Registry Star::Collect OR DirectStarObj
                    let Ok(mut worker) = Worker::new(game_gen) else { return };
                    let Ok(mut eval_game) = game_gen.create_game() else { return };

                    // Find Registry Star::Collect matching target star or key if present
                    let mut objs: Vec<Arc<dyn Objective>> = Vec::new();
                    let reg_objs = Registry.generate(start_st, &mut rng);
                    for o in reg_objs {
                        if o.kind() == "Star::Collect" && o.base_criteria(start_st) && !o.modal() {
                            if let Some(tp) = o.steer_target(start_st) {
                                if dist(tp, target_pos) < 350.0 {
                                    objs.push(o);
                                }
                            }
                        }
                    }
                    objs.push(Arc::new(DirectStarObj {
                        course,
                        star_idx,
                        req_sf_mask: goal.req_sf_mask,
                        target_pos,
                        zone: start_st.zone(),
                    }));

                    let mut round = 0usize;
                    while t0.elapsed().as_secs_f64() < time_limit_sec {
                        if found_any.load(Ordering::Relaxed) {
                            let fm = first_found_ms.load(Ordering::Relaxed) as u128;
                            if fm > 0 && t0.elapsed().as_millis().saturating_sub(fm) > 2500 {
                                break;
                            }
                        }
                        let obj = &objs[round % objs.len()];
                        let scale = if round == 0 { 2.0 } else { 3.5 };
                        let seed = if tid % 2 == 0 { seed_pads } else { None };
                        if let Ok(att) = worker.attempt_full(
                            &[obj.as_ref()],
                            start_st,
                            Some(start_save),
                            &mut rng,
                            default_ga_params(scale),
                            seed,
                            None,
                        ) {
                            let mut combined: Vec<GamePad> = Vec::new();
                            let mut ok = false;
                            for seg in &att.segments {
                                combined.extend_from_slice(&seg.inputs);
                                if seg.success {
                                    ok = true;
                                }
                            }
                            if ok || !combined.is_empty() {
                                if eval_game.load_state(start_save).is_ok() {
                                    let mut f = start_st.frame;
                                    let mut prev_b = 0u16;
                                    let mut met_at_i = None;
                                    for (i, &p) in combined.iter().enumerate() {
                                        if eval_game.step_game(p).is_err() {
                                            break;
                                        }
                                        prev_b = p.button;
                                        f += 1;
                                        let st = read_state(&eval_game, f, false);
                                        if goal.stars_and_flags_met(&st) {
                                            met_at_i = Some((i + 1, st));
                                            break;
                                        }
                                    }
                                    if let Some((cut, st_met)) = met_at_i {
                                        combined.truncate(cut);
                                        if let Ok((tail, end_st)) =
                                            finish_tail_to_exit(&mut eval_game, st_met, goal, prev_b, 200)
                                        {
                                            combined.extend_from_slice(&tail);
                                            if goal.star_grab_stage_done(&end_st) {
                                                let len = combined.len();
                                                if len < best_len.load(Ordering::Relaxed) {
                                                    best_len.fetch_min(len, Ordering::Relaxed);
                                                    let mut g = best.lock().unwrap();
                                                    if g.as_ref().is_none_or(|b| len < b.0) {
                                                        *g = Some((len, combined, end_st));
                                                    }
                                                }
                                                if !found_any.swap(true, Ordering::Relaxed) {
                                                    first_found_ms.store(t0.elapsed().as_millis() as usize, Ordering::Relaxed);
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        round += 1;
                    }
                } else {
                    // Direct fast evolutionary star-chase GA using sync_from
                    let Ok(mut base_g) = game_gen.create_game() else { return };
                    let Ok(mut tmp_g) = game_gen.create_game() else { return };
                    if base_g.load_state(start_save).is_err() {
                        return;
                    }

                    let pop_size = 24usize;
                    let mut pop: Vec<(f64, Vec<GamePad>)> = Vec::with_capacity(pop_size);

                    // Initialize population with steered rollouts + seed variants
                    for k in 0..pop_size {
                        let pads = if k == 0 && seed_pads.is_some() {
                            seed_pads.unwrap().to_vec()
                        } else if k < 6 && seed_pads.is_some() {
                            mutate_pads(seed_pads.unwrap(), &mut rng, 0.2, 35.0)
                        } else {
                            // Closed-loop steered rollout toward target_pos with randomized actions
                            if tmp_g.sync_from(&base_g).is_err() {
                                continue;
                            }
                            let mut st = start_st.clone();
                            let mut seq = Vec::with_capacity(horizon);
                            let jitter = [5.0, 20.0, 45.0, 80.0][k % 4];
                            let mut hold_left = 0usize;
                            let mut held_pad = GamePad::new(0, 0, 0);
                            for _ in 0..horizon {
                                if hold_left == 0 {
                                    held_pad = random_chase_pad(&mut rng, &st, target_pos, jitter);
                                    hold_left = rng.random_range(1..=6);
                                }
                                hold_left -= 1;
                                if tmp_g.step_game(held_pad).is_err() {
                                    break;
                                }
                                seq.push(held_pad);
                                st = read_state(&tmp_g, st.frame + 1, false);
                                if !st.alive() || goal.stars_and_flags_met(&st) {
                                    break;
                                }
                            }
                            seq
                        };
                        pop.push((f64::INFINITY, pads));
                    }

                    while t0.elapsed().as_secs_f64() < time_limit_sec {
                        if found_any.load(Ordering::Relaxed) {
                            let fm = first_found_ms.load(Ordering::Relaxed) as u128;
                            if fm > 0 && t0.elapsed().as_millis().saturating_sub(fm) > 2500 {
                                break;
                            }
                        }
                        for item in &mut pop {
                            if tmp_g.sync_from(&base_g).is_err() {
                                continue;
                            }
                            let mut st = start_st.clone();
                            let mut min_d = dist(st.pos, target_pos);
                            let mut met_i = None;
                            let mut prev_b = 0u16;
                            for (i, &p) in item.1.iter().enumerate() {
                                if tmp_g.step_game(p).is_err() {
                                    break;
                                }
                                prev_b = p.button;
                                st = read_state(&tmp_g, st.frame + 1, false);
                                if !st.alive() {
                                    min_d += 5000.0;
                                    break;
                                }
                                if st.zone() == start_st.zone() {
                                    let d = dist(st.pos, target_pos);
                                    if d < min_d {
                                        min_d = d;
                                    }
                                }
                                if goal.stars_and_flags_met(&st) {
                                    met_i = Some((i + 1, st.clone()));
                                    break;
                                }
                            }
                            if let Some((cut, st_met)) = met_i {
                                let mut full = item.1[..cut].to_vec();
                                if let Ok((tail, end_st)) =
                                    finish_tail_to_exit(&mut tmp_g, st_met, goal, prev_b, 200)
                                {
                                    full.extend_from_slice(&tail);
                                    if goal.star_grab_stage_done(&end_st) {
                                        let len = full.len();
                                        item.0 = -(1_000_000.0 - len as f64);
                                        if len < best_len.load(Ordering::Relaxed) {
                                            best_len.fetch_min(len, Ordering::Relaxed);
                                            let mut g = best.lock().unwrap();
                                            if g.as_ref().is_none_or(|b| len < b.0) {
                                                *g = Some((len, full, end_st));
                                            }
                                        }
                                        if !found_any.swap(true, Ordering::Relaxed) {
                                            first_found_ms
                                                .store(t0.elapsed().as_millis() as usize, Ordering::Relaxed);
                                        }
                                    } else {
                                        item.0 = -500_000.0 + cut as f64;
                                    }
                                }
                            } else {
                                item.0 = min_d as f64;
                            }
                        }

                        pop.sort_by(|a, b| a.0.total_cmp(&b.0));
                        let elites = 6.min(pop.len());
                        for i in elites..pop.len() {
                            let parent = &pop[rng.random_range(0..elites)].1;
                            let sigma = if pop[0].0 < 0.0 { 22.0 } else { 45.0 };
                            let mut child = mutate_pads(parent, &mut rng, 0.15, sigma);
                            // Occasionally extend toward target if still far
                            if pop[0].0 > 120.0 && child.len() < horizon && rng.random_bool(0.3) {
                                let ext = rng.random_range(5..=25);
                                for _ in 0..ext {
                                    if child.len() >= horizon {
                                        break;
                                    }
                                    child.push(GamePad::new(
                                        if rng.random_bool(0.2) { A_BUTTON } else { 0 },
                                        rng.random_range(-127..=127),
                                        rng.random_range(-127..=127),
                                    ));
                                }
                            }
                            if child.len() > horizon + 30 {
                                child.truncate(horizon + 30);
                            }
                            pop[i] = (f64::INFINITY, child);
                        }
                    }
                }
            });
        }
    });

    let res = best.lock().unwrap().take().map(|(_, p, s)| (p, s));
    Ok(res)
}

// ---------------------------------------------------------------------------
// MODE 1: --mode jrb-s5 (V65 JRB Star 5 JP Open-Star Speedup Optimizer)
// ---------------------------------------------------------------------------

fn run_mode_jrb_s5(game_gen: &SM64GameGenerator, args: &Args) -> Result<()> {
    let t0 = Instant::now();
    let savestate_path = args
        .savestate
        .as_deref()
        .unwrap_or(DEFAULT_JRB_SAVESTATE);
    let us_m64 = load_m64(&args.m64)?;
    if args.exit_frame >= us_m64.len() || args.entry_frame > args.exit_frame {
        bail!(
            "invalid entry/exit frame range {}..={} (m64 len {})",
            args.entry_frame,
            args.exit_frame,
            us_m64.len()
        );
    }
    let us_visit_pads = &us_m64[args.entry_frame..=args.exit_frame];
    let us_frames = us_visit_pads.len();
    eprintln!(
        "[jrb-s5] JP ROM loaded | savestate={} | US V65={}..={} ({}f) | threads={}",
        savestate_path, args.entry_frame, args.exit_frame, us_frames, args.threads
    );

    let mut game = game_gen.create_game()?;
    let start_save = load_savestate_file(&mut game, savestate_path)?;
    check_layout(&game)?;
    let start_st = read_state(&game, 0, true);
    eprintln!(
        "[jrb-s5] start: L{} A{} act={} stars={} jrb_bits={:#04x} act_select={} pos=({:.1},{:.1},{:.1})",
        start_st.level,
        start_st.area,
        start_st.act,
        start_st.stars,
        start_st.course_stars[2],
        start_st.act_select,
        start_st.pos[0],
        start_st.pos[1],
        start_st.pos[2]
    );

    let goal = VisitGoal {
        start_course_stars: start_st.course_stars,
        start_save_flags: start_st.save_flags,
        start_lives: start_st.lives,
        req_course_bits: vec![(3, 4)], // Course 3 = JRB, star_idx 4 = Star 5
        req_sf_mask: 0,
        expected_next_level: Some(args.exit_level),
        expected_next_area: None,
        visit_level: LEVEL_JRB as u16,
    };

    // Step 1: Replay US V65 inputs on JP to inspect exact live open bhvStar coords + baseline grab!
    let mut baseline_pads: Vec<GamePad> = Vec::with_capacity(us_frames + 60);
    let mut checkpoints: Vec<(usize, St, SaveState)> = Vec::new();
    let mut open_star_pos: Option<[f32; 3]> = None;
    let mut open_star_bhv: Option<String> = None;
    let mut grab_frame: Option<usize> = None;
    let mut ctrl_frame: Option<usize> = None;
    let mut st = start_st.clone();
    let mut prev_btn = 0u16;

    for (i, &pad) in us_visit_pads.iter().enumerate() {
        game.step_game(pad)?;
        prev_btn = pad.button;
        baseline_pads.push(pad);
        let need_objs = open_star_pos.is_none() && (i % 5 == 0 || i == 40 || i == 60);
        st = read_state(&game, (i + 1) as u32, need_objs);

        if ctrl_frame.is_none() && st.level == LEVEL_JRB as u16 && st.area == 1 && st.controllable() {
            ctrl_frame = Some(i + 1);
            let st_full = read_state(&game, (i + 1) as u32, true);
            for o in st_full.objects() {
                if is_star_or_key_obj(o) && ((o.beh_params >> 24) as u8) == 4 {
                    open_star_pos = Some(o.pos);
                    open_star_bhv = Some(o.bhv_name().to_string());
                }
            }
            checkpoints.push((i + 1, st_full, game.save_state()));
        } else if open_star_pos.is_none() && st.level == LEVEL_JRB as u16 && st.area == 1 {
            for o in st.objects() {
                if is_star_or_key_obj(o) && ((o.beh_params >> 24) as u8) == 4 {
                    open_star_pos = Some(o.pos);
                    open_star_bhv = Some(o.bhv_name().to_string());
                }
            }
        }

        if ctrl_frame.is_some() && st.controllable() && (i + 1) % 20 == 0 {
            let st_full = read_state(&game, (i + 1) as u32, true);
            checkpoints.push((i + 1, st_full, game.save_state()));
        }

        if goal.stars_and_flags_met(&st) || is_star_dance_act(st.action) {
            grab_frame = Some(i + 1);
            eprintln!(
                "[jrb-s5] JP OPEN STAR GRABBED at rel_frame={} (US grabbed at 350f!) act={:#x} pos=({:.1},{:.1},{:.1}) floor_y={:.1} air={}",
                i + 1,
                st.action,
                st.pos[0],
                st.pos[1],
                st.pos[2],
                st.floor_y,
                (st.action & ACT_FLAG_AIR) != 0
            );
            break;
        }
    }

    if let (Some(pos), Some(bhv)) = (open_star_pos, &open_star_bhv) {
        eprintln!(
            "[jrb-s5] Live JP RAM Star 5: {} at ({:.1}, {:.1}, {:.1}) (NO ! box!)",
            bhv, pos[0], pos[1], pos[2]
        );
    } else {
        eprintln!("[jrb-s5] Note: Star 5 object not found during early scan, using known pillar coords (1479, 2000, 2162)");
    }
    let star_pos = open_star_pos.unwrap_or([1479.0, 2000.0, 2162.0]);

    // Finish baseline tail to Castle
    let mut best_pads: Vec<GamePad> = Vec::new();
    let mut best_method = "direct_jp_open_star_mash".to_string();
    let mut baseline_total: Option<usize> = None;
    if grab_frame.is_some() {
        let (tail, end_st) = finish_tail_to_exit(&mut game, st.clone(), &goal, prev_btn, 220)?;
        baseline_pads.extend_from_slice(&tail);
        if goal.fully_done(&end_st) {
            baseline_total = Some(baseline_pads.len());
            best_pads = baseline_pads.clone();
            eprintln!(
                "[jrb-s5] Baseline JP direct+mash: {}f vs US {}f (delta = {}f, SAVED {}f!)",
                best_pads.len(),
                us_frames,
                best_pads.len() as isize - us_frames as isize,
                us_frames as isize - best_pads.len() as isize
            );
        }
    }

    // Step 2: 14-Thread Native Rust Speedup Optimizer on the approach!
    // Try shaving frames from multiple checkpoints before grab_frame (including right after BLJ takeoff,
    // mid-ramp jump, and final approach to pillar so Mario clips the open star earlier AND lands faster!)
    let g_frame = grab_frame.unwrap_or(240);
    let mut opt_cuts: Vec<(usize, St, SaveState)> = checkpoints
        .into_iter()
        .filter(|(f, _, _)| *f + 10 < g_frame)
        .collect();
    // Also add exact dense cuts at g_frame - 15, g_frame - 30, g_frame - 50, g_frame - 80, g_frame - 120
    for back in [15usize, 30, 50, 80, 120, 160] {
        if g_frame > back + 30 {
            let cut = g_frame - back;
            if !opt_cuts.iter().any(|(f, _, _)| f.abs_diff(cut) <= 4) {
                game.load_state(&start_save)?;
                let mut cst = start_st.clone();
                for (i, &p) in us_visit_pads[..cut].iter().enumerate() {
                    game.step_game(p)?;
                    cst = read_state(&game, (i + 1) as u32, i + 1 == cut);
                }
                if cst.level == LEVEL_JRB as u16 && cst.area == 1 && cst.controllable() {
                    opt_cuts.push((cut, cst, game.save_state()));
                }
            }
        }
    }
    opt_cuts.sort_by_key(|(f, _, _)| std::cmp::Reverse(*f)); // Start closest to grab first, then wider!
    eprintln!(
        "[jrb-s5] Running 14-thread approach shaver across {} checkpoints: {:?}",
        opt_cuts.len(),
        opt_cuts.iter().map(|x| x.0).collect::<Vec<_>>()
    );

    let global_best_len = Arc::new(AtomicUsize::new(
        if best_pads.is_empty() { usize::MAX } else { best_pads.len() },
    ));
    let global_best_pads: Arc<Mutex<Vec<GamePad>>> = Arc::new(Mutex::new(best_pads.clone()));
    let global_best_method: Arc<Mutex<String>> = Arc::new(Mutex::new(best_method.clone()));

    let opt_start = Instant::now();
    let per_worker_budget = (args.time_limit - t0.elapsed().as_secs_f64()).max(6.0);

    // 14 threads work in parallel across all cut checkpoints:
    // - Threads 0..10: ultra-fast native Rust GA shaver (frame deletion, stick steering, jump/dive/kick/Z GP catch)
    // - Threads 10..14: obrrt_objectives::Registry + obrrt_search::ga::Worker::attempt_full seeded with baseline!
    std::thread::scope(|sc| {
        for tid in 0..args.threads {
            let opt_cuts = &opt_cuts;
            let global_best_len = Arc::clone(&global_best_len);
            let global_best_pads = Arc::clone(&global_best_pads);
            let global_best_method = Arc::clone(&global_best_method);
            let goal_ref = &goal;
            sc.spawn(move || {
                if opt_cuts.is_empty() {
                    return;
                }
                let mut rng = SmallRng::seed_from_u64(
                    0xD1B5_4A32_D192_ED03u64 ^ ((tid as u64 + 1) * 0x94D0_49BB_1331_11EBu64),
                );
                let cut_idx = tid % opt_cuts.len();
                let (cut_f, ref cut_st, ref cut_save) = opt_cuts[cut_idx];
                let seed_slice = &us_visit_pads[cut_f..g_frame.min(us_visit_pads.len())];

                if tid >= (args.threads * 3) / 4 {
                    // obrrt_search::ga::Worker::attempt_full with Registry Star::Collect / DirectStarObj
                    let Ok(mut worker) = Worker::new(game_gen) else { return };
                    let Ok(mut eval_g) = game_gen.create_game() else { return };
                    let mut objs: Vec<Arc<dyn Objective>> = Vec::new();
                    for o in Registry.generate(cut_st, &mut rng) {
                        if o.kind() == "Star::Collect" && o.base_criteria(cut_st) {
                            if let Some(tp) = o.steer_target(cut_st) {
                                if dist(tp, star_pos) < 400.0 {
                                    objs.push(o);
                                }
                            }
                        }
                    }
                    objs.push(Arc::new(DirectStarObj {
                        course: 3,
                        star_idx: 4,
                        req_sf_mask: 0,
                        target_pos: star_pos,
                        zone: cut_st.zone(),
                    }));
                    let mut iter = 0usize;
                    while opt_start.elapsed().as_secs_f64() < per_worker_budget {
                        let obj = &objs[iter % objs.len()];
                        if let Ok(att) = worker.attempt_full(
                            &[obj.as_ref()],
                            cut_st,
                            Some(cut_save),
                            &mut rng,
                            default_ga_params(2.5),
                            Some(seed_slice),
                            None,
                        ) {
                            let mut suffix = Vec::new();
                            for seg in &att.segments {
                                suffix.extend_from_slice(&seg.inputs);
                            }
                            if eval_g.load_state(cut_save).is_ok() {
                                let mut f = cut_st.frame;
                                let mut prev_b = 0u16;
                                let mut grabbed = None;
                                for (i, &p) in suffix.iter().enumerate() {
                                    if eval_g.step_game(p).is_err() {
                                        break;
                                    }
                                    prev_b = p.button;
                                    f += 1;
                                    let st = read_state(&eval_g, f, false);
                                    if goal_ref.stars_and_flags_met(&st) {
                                        grabbed = Some((i + 1, st));
                                        break;
                                    }
                                }
                                if let Some((gi, st_g)) = grabbed {
                                    suffix.truncate(gi);
                                    if let Ok((tail, end_st)) =
                                        finish_tail_to_exit(&mut eval_g, st_g, goal_ref, prev_b, 200)
                                    {
                                        suffix.extend_from_slice(&tail);
                                        if goal_ref.fully_done(&end_st) {
                                            let total = cut_f + suffix.len();
                                            if total < global_best_len.load(Ordering::Relaxed) {
                                                global_best_len.fetch_min(total, Ordering::Relaxed);
                                                let mut bp = global_best_pads.lock().unwrap();
                                                if bp.is_empty() || total < bp.len() {
                                                    let mut full = Vec::with_capacity(total);
                                                    full.extend_from_slice(&us_visit_pads[..cut_f]);
                                                    full.extend_from_slice(&suffix);
                                                    *bp = full;
                                                    *global_best_method.lock().unwrap() =
                                                        format!("obrrt_worker_cut{cut_f}");
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        iter += 1;
                    }
                } else {
                    // Ultra-fast native Rust GA shaver (targets earliest grab + earliest landing/exit!)
                    let Ok(mut base_g) = game_gen.create_game() else { return };
                    let Ok(mut tmp_g) = game_gen.create_game() else { return };
                    if base_g.load_state(cut_save).is_err() {
                        return;
                    }

                    // Each thread rotates through its assigned cut and neighboring cuts!
                    let pop_size = 28usize;
                    let mut pop: Vec<(f64, Vec<GamePad>)> = Vec::with_capacity(pop_size);
                    pop.push((f64::INFINITY, seed_slice.to_vec()));
                    for k in 1..pop_size {
                        let mut c = if k < 10 {
                            // Try aggressive frame deletions + steering early
                            let mut v = seed_slice.to_vec();
                            let dels = rng.random_range(1..=6.min(v.len().saturating_sub(3).max(1)));
                            for _ in 0..dels {
                                if v.len() > 4 {
                                    let idx = rng.random_range(0..v.len());
                                    v.remove(idx);
                                }
                            }
                            mutate_pads(&v, &mut rng, 0.2, 30.0)
                        } else {
                            mutate_pads(seed_slice, &mut rng, 0.25, 45.0)
                        };
                        // Pad a few frames at end so delayed grabs still register
                        for _ in 0..10 {
                            c.push(GamePad::new(0, 0, 0));
                        }
                        pop.push((f64::INFINITY, c));
                    }

                    while opt_start.elapsed().as_secs_f64() < per_worker_budget {
                        let cur_global = global_best_len.load(Ordering::Relaxed);
                        for item in &mut pop {
                            if tmp_g.sync_from(&base_g).is_err() {
                                continue;
                            }
                            let mut st = cut_st.clone();
                            let mut min_d = dist(st.pos, star_pos);
                            let mut grab = None;
                            let mut prev_b = 0u16;
                            let max_step = (cur_global.saturating_sub(cut_f + 105)).max(seed_slice.len() + 12);
                            let lim = item.1.len().min(max_step);
                            for (i, &p) in item.1[..lim].iter().enumerate() {
                                if tmp_g.step_game(p).is_err() {
                                    break;
                                }
                                prev_b = p.button;
                                st = read_state(&tmp_g, st.frame + 1, false);
                                if !st.alive() || st.level != LEVEL_JRB as u16 {
                                    min_d += 5000.0;
                                    break;
                                }
                                let d = dist(st.pos, star_pos);
                                if d < min_d {
                                    min_d = d;
                                }
                                if goal_ref.stars_and_flags_met(&st) {
                                    grab = Some((i + 1, st.clone()));
                                    break;
                                }
                            }
                            if let Some((gi, st_g)) = grab {
                                if let Ok((tail, end_st)) =
                                    finish_tail_to_exit(&mut tmp_g, st_g, goal_ref, prev_b, 190)
                                {
                                    if goal_ref.fully_done(&end_st) {
                                        let total = cut_f + gi + tail.len();
                                        item.0 = -(1_000_000.0 - total as f64);
                                        if total < global_best_len.load(Ordering::Relaxed) {
                                            global_best_len.fetch_min(total, Ordering::Relaxed);
                                            let mut bp = global_best_pads.lock().unwrap();
                                            if bp.is_empty() || total < bp.len() {
                                                let mut full = Vec::with_capacity(total);
                                                full.extend_from_slice(&us_visit_pads[..cut_f]);
                                                full.extend_from_slice(&item.1[..gi]);
                                                full.extend_from_slice(&tail);
                                                *bp = full;
                                                *global_best_method.lock().unwrap() =
                                                    format!("rust_ga_shave_cut{cut_f}");
                                            }
                                        }
                                    } else {
                                        item.0 = -100_000.0 + gi as f64;
                                    }
                                }
                            } else {
                                item.0 = min_d as f64;
                            }
                        }

                        pop.sort_by(|a, b| a.0.total_cmp(&b.0));
                        let elites = 6.min(pop.len());
                        for i in elites..pop.len() {
                            let parent = &pop[rng.random_range(0..elites)].1;
                            let sigma = if pop[0].0 < 0.0 { 24.0 } else { 42.0 };
                            let mut child = mutate_pads(parent, &mut rng, 0.16, sigma);
                            // Bias toward trimming 1-2 frames once we have a valid grab!
                            if pop[0].0 < 0.0 && rng.random_bool(0.35) && child.len() > 6 {
                                let idx = rng.random_range(0..child.len() - 2);
                                child.remove(idx);
                            }
                            pop[i] = (f64::INFINITY, child);
                        }
                    }
                }
            });
        }
    });

    best_pads = global_best_pads.lock().unwrap().clone();
    best_method = global_best_method.lock().unwrap().clone();

    if best_pads.is_empty() {
        bail!("[jrb-s5] Failed to find a valid JP V65 JRB S5 solution");
    }

    let (verified, end_st) = verify_fresh(game_gen, savestate_path, &best_pads, &goal)?;
    // Also measure exact first frame level == exit_level (matches 7310M route JSON exit_frame boundary!)
    let mut first_exit_level_frame = best_pads.len();
    {
        let mut vg = game_gen.create_game()?;
        let _ = load_savestate_file(&mut vg, savestate_path)?;
        for (i, &p) in best_pads.iter().enumerate() {
            vg.step_game(p)?;
            let vst = read_state(&vg, (i + 1) as u32, false);
            if vst.level == args.exit_level && goal.stars_and_flags_met(&vst) {
                first_exit_level_frame = i + 1;
                break;
            }
        }
    }
    let elapsed = t0.elapsed().as_secs_f64();
    let jp_frames = best_pads.len();
    let delta = jp_frames as isize - us_frames as isize;
    let delta_to_exit = first_exit_level_frame as isize - us_frames as isize;
    let stars_gained = goal.stars_gained_labels(&end_st);

    eprintln!(
        "[jrb-s5] FINAL VERIFIED={} | method={} | jp_frames={} (to_L{}={}f) vs us_frames={} (delta={}f, to_L{}_delta={}f, baseline_jp={:?}) | stars={:?} | elapsed={:.2}s",
        verified, best_method, jp_frames, args.exit_level, first_exit_level_frame, us_frames, delta, args.exit_level, delta_to_exit, baseline_total, stars_gained, elapsed
    );
    if !verified {
        bail!("[jrb-s5] Fresh JP verification FAILED!");
    }

    let out_val = json!({
        "ok": verified,
        "mode": "jrb-s5",
        "savestate": savestate_path,
        "method": best_method,
        "jp_frames": jp_frames,
        "jp_frames_to_exit_level": first_exit_level_frame,
        "us_frames": us_frames,
        "baseline_jp_frames": baseline_total,
        "delta": delta,
        "delta_to_exit_level": delta_to_exit,
        "frames_saved_vs_us": us_frames as isize - jp_frames as isize,
        "frames_saved_to_exit_level": us_frames as isize - first_exit_level_frame as isize,
        "open_star_pos": star_pos,
        "stars_gained": stars_gained,
        "save_flags_gained": format!("{:#x}", goal.save_flags_gained(&end_st)),
        "end_level": end_st.level,
        "end_pos": end_st.pos,
        "elapsed_sec": (elapsed * 100.0).round() / 100.0,
        "pads": best_pads.iter().map(|&p| pad_to_json(p)).collect::<Vec<_>>(),
    });
    if let Some(ref out_path) = args.out {
        write_result_json(out_path, &out_val)?;
        eprintln!("[jrb-s5] Wrote verified JSON to {out_path}");
    } else {
        println!("{}", serde_json::to_string(&out_val)?);
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// MODE 2: --mode star-collect (General JP Star/Key Collection + Exit)
// ---------------------------------------------------------------------------

fn run_mode_star_collect(game_gen: &SM64GameGenerator, args: &Args) -> Result<()> {
    let t0 = Instant::now();
    let savestate_path = args
        .savestate
        .as_deref()
        .context("--savestate is required for --mode star-collect")?;

    let mut game = game_gen.create_game()?;
    let _start_save = load_savestate_file(&mut game, savestate_path)?;
    check_layout(&game)?;
    let start_st = read_state(&game, 0, true);

    let goal = VisitGoal {
        start_course_stars: start_st.course_stars,
        start_save_flags: start_st.save_flags,
        start_lives: start_st.lives,
        req_course_bits: if args.course > 0 {
            vec![(args.course, args.star_idx)]
        } else {
            vec![]
        },
        req_sf_mask: 0,
        expected_next_level: if args.exit_level > 0 {
            Some(args.exit_level)
        } else {
            None
        },
        expected_next_area: None,
        visit_level: start_st.level,
    };

    // Advance past act select / entry cutscene until controllable
    let mut prefix = Vec::new();
    let mut st = start_st.clone();
    let mut prev_btn = 0u16;
    while !st.controllable() && prefix.len() < 160 {
        let pad = if st.act_select {
            let want_cursor = args.act.saturating_sub(1) as i8;
            if args.act > 0 && st.act_cursor != want_cursor {
                let dir = if st.act_cursor < want_cursor { 80 } else { -80 };
                let sx = if prefix.last().is_some_and(|p: &GamePad| p.stick_x == dir) {
                    0
                } else {
                    dir
                };
                GamePad::new(0, sx, 0)
            } else {
                save_menu_mash_pad(&st, prev_btn)
            }
        } else {
            save_menu_mash_pad(&st, prev_btn)
        };
        game.step_game(pad)?;
        prev_btn = pad.button;
        prefix.push(pad);
        st = read_state(&game, prefix.len() as u32, false);
    }
    st = read_state(&game, prefix.len() as u32, true);
    let ctrl_save = game.save_state();

    // Find target star object in live JP RAM
    let target_obj = st
        .objects()
        .iter()
        .find(|o| is_star_or_key_obj(o) && ((o.beh_params >> 24) as u8) == args.star_idx)
        .or_else(|| st.objects().iter().find(|o| is_star_or_key_obj(o)));

    let target_pos = target_obj
        .map(star_obj_rest_pos)
        .unwrap_or([st.pos[0], st.pos[1], st.pos[2]]);
    eprintln!(
        "[star-collect] L{} A{} course={} star_idx={} | prefix={}f | target_pos=({:.1},{:.1},{:.1}) obj={:?}",
        st.level,
        st.area,
        args.course,
        args.star_idx,
        prefix.len(),
        target_pos[0],
        target_pos[1],
        target_pos[2],
        target_obj.map(|o| o.bhv_name())
    );

    let solved = parallel_collect_star_from_checkpoint(
        game_gen,
        &ctrl_save,
        &st,
        &goal,
        target_pos,
        None,
        args.budget,
        args.threads,
        args.time_limit,
    )?;

    let Some((suffix, _)) = solved else {
        let out_val = json!({
            "ok": false,
            "mode": "star-collect",
            "savestate": savestate_path,
            "elapsed_sec": t0.elapsed().as_secs_f64(),
        });
        if let Some(ref out_path) = args.out {
            write_result_json(out_path, &out_val)?;
        }
        bail!("[star-collect] Could not collect target star within budget");
    };

    let mut full = prefix;
    full.extend_from_slice(&suffix);
    let (verified, end_st) = verify_fresh(game_gen, savestate_path, &full, &goal)?;
    let elapsed = t0.elapsed().as_secs_f64();
    eprintln!(
        "[star-collect] FINAL VERIFIED={} | jp_frames={} | stars={:?} | elapsed={:.2}s",
        verified,
        full.len(),
        goal.stars_gained_labels(&end_st),
        elapsed
    );

    let out_val = json!({
        "ok": verified,
        "mode": "star-collect",
        "savestate": savestate_path,
        "jp_frames": full.len(),
        "us_frames": args.budget,
        "delta": full.len() as isize - args.budget as isize,
        "stars_gained": goal.stars_gained_labels(&end_st),
        "save_flags_gained": format!("{:#x}", goal.save_flags_gained(&end_st)),
        "end_level": end_st.level,
        "elapsed_sec": (elapsed * 100.0).round() / 100.0,
        "pads": full.iter().map(|&p| pad_to_json(p)).collect::<Vec<_>>(),
    });
    if let Some(ref out_path) = args.out {
        write_result_json(out_path, &out_val)?;
    } else {
        println!("{}", serde_json::to_string(&out_val)?);
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// MODE 3: --mode splice (14-Thread JP Repair Bundle Splicer + Objective Finisher)
// ---------------------------------------------------------------------------

fn score_splice_outcome(out: &ReplayOutcome, bundle: &RepairBundle, goal: &VisitGoal) -> f64 {
    if out.passed {
        return -10_000_000.0 + out.jp_pads.len() as f64;
    }
    if out.goals_met {
        let exit_pen = if let Some(el) = goal.expected_next_level {
            if out.end_st.level == el && goal.area_ok(&out.end_st, el) {
                0.0
            } else {
                5000.0
            }
        } else {
            0.0
        };
        return -5_000_000.0 + exit_pen + out.jp_pads.len() as f64;
    }
    if !out.end_st.alive() {
        return 1_000_000.0;
    }
    let mut s = 0.0;
    // Huge reward if a star or Bowser key spawned during this rollout (ready for Phase B grab!)
    if out.saw_spawned_star {
        s -= 400_000.0;
    }
    if out.reached_new_area {
        s -= 80_000.0;
    }
    s -= (out.target_dlgs_hit as f64) * 50_000.0;
    s -= (out.dialogs_paired as f64) * 15_000.0;
    s -= (out.matched_u_max as f64) * 45.0;
    s -= (out.max_red_coins as f64) * 4000.0;
    s -= (out.max_wip as f64) * 3000.0;
    if out.first_dlg_stop_err.is_finite() {
        // Directly rewards landing at exact US dialog-stop position (fixes BUGFIX_DIALOG_TIME_STOP +1f slide!)
        s += out.first_dlg_stop_err.min(300.0) as f64 * 40.0;
    }
    if out.min_dist_to_target.is_finite() {
        s += out.min_dist_to_target.min(8000.0) as f64 * 1.5;
    }
    if out.end_st.objects().iter().any(is_star_or_key_obj) {
        if let Some(star) = out.end_st.objects().iter().find(|o| is_star_or_key_obj(o)) {
            s += dist(out.end_st.pos, star_obj_rest_pos(star)) as f64 * 0.5;
        }
    } else if let Some((_, _, _, Some(pos))) = bundle.stars_collected.first() {
        if out.end_st.level == bundle.level {
            s += dist(out.end_st.pos, *pos) as f64 * 0.3;
        }
    }
    if out.min_dist_after_div.is_finite() {
        s += out.min_dist_after_div.min(500.0) as f64 * 2.0;
    }
    if out.rejoin_err > 0.0 {
        s += out.rejoin_err.min(1000.0) as f64 * 8.0;
    }
    s
}

/// Phase B: Multi-stage 14-thread objective-guided finish from a checkpoint state using
/// `obrrt_objectives::Registry` + `obrrt_search::ga::Worker::attempt_full` + direct star/key chase!
fn run_phase_b_objective_finish(
    game_gen: &SM64GameGenerator,
    prefix_pads: &[GamePad],
    start_save: &SaveState,
    start_st: &St,
    bundle: &RepairBundle,
    goal: &VisitGoal,
    u_hint: Option<usize>,
    threads: usize,
    time_limit_sec: f64,
) -> Result<Option<(Vec<GamePad>, String)>> {
    let t0 = Instant::now();
    let mut game = game_gen.create_game()?;
    game.load_state(start_save)?;

    let mut cur_pads = prefix_pads.to_vec();
    let mut cur_st = start_st.clone();
    let mut prev_btn = cur_pads.last().map(|p| p.button).unwrap_or(0);

    for stage in 0..12 {
        if t0.elapsed().as_secs_f64() >= time_limit_sec {
            break;
        }
        // Step 1: Drain any dialogs / cutscenes / save menus immediately
        let mut drained = 0;
        while !cur_st.controllable() && drained < 220 && cur_st.alive() && !goal.fully_done(&cur_st) {
            let pad = if cur_st.in_save_menu() || cur_st.act_select {
                save_menu_mash_pad(&cur_st, prev_btn)
            } else if cur_st.in_dialog() || is_dialog_act(cur_st.action) {
                dialog_mash_pad(&cur_st, prev_btn)
            } else {
                save_menu_mash_pad(&cur_st, prev_btn)
            };
            game.step_game(pad)?;
            prev_btn = pad.button;
            cur_pads.push(pad);
            drained += 1;
            cur_st = read_state(&game, cur_st.frame + 1, false);
        }
        cur_st = read_state(&game, cur_st.frame, true);
        let mut cur_save = game.save_state();

        if goal.fully_done(&cur_st) {
            return Ok(Some((cur_pads, format!("phase_b_stage{stage}_exit"))));
        }
        if !cur_st.alive() {
            break;
        }

        // Step 2: Check if an UNCOLLECTED target star or Bowser key is ALREADY spawned in live JP RAM!
        let target_star_idx = goal
            .req_course_bits
            .iter()
            .find(|&&(c, i)| !cur_st.has_star(c, i))
            .map(|x| x.1);
        let need_key = ((goal.req_sf_mask & !cur_st.save_flags) & 0x30) != 0;
        let find_live_target = |s: &St| -> Option<Obj> {
            s.objects()
                .iter()
                .find(|o| {
                    if need_key {
                        o.bhv_name() == "bhvBowserKey"
                    } else if (goal.req_sf_mask & 0x1F00_0000) != 0 {
                        o.bhv_name() == "bhvSpawnedStarNoLevelExit"
                            || o.bhv_name() == "bhvSpawnedStar"
                            || o.bhv_name() == "bhvStarSpawnCoordinates"
                    } else if let Some(sidx) = target_star_idx {
                        is_star_or_key_obj(o)
                            && (((o.beh_params >> 24) as u8) == sidx
                                || o.bhv_name().contains("Spawned")
                                || o.bhv_name() == "bhvStarSpawnCoordinates")
                    } else {
                        o.bhv_name().contains("Spawned")
                            || o.bhv_name() == "bhvStarSpawnCoordinates"
                            || o.bhv_name() == "bhvBowserKey"
                    }
                })
                .cloned()
        };

        let mut spawned_target = if !goal.stars_and_flags_met(&cur_st) {
            find_live_target(&cur_st)
        } else {
            None
        };

        // After a dialog or boss defeat (e.g. Eyerok / Whomp King / Tuxie's Mother), a spawned star may appear 10..120 frames later!
        if spawned_target.is_none() && !goal.stars_and_flags_met(&cur_st) {
            let probe_g = game.save_state();
            let mut wait_pads = Vec::new();
            let mut pst = cur_st.clone();
            let mut pb = prev_btn;
            let wait_lim = if stage == 0 { 75 } else { 130 };
            for _ in 0..wait_lim {
                let pad = save_menu_mash_pad(&pst, pb);
                game.step_game(pad)?;
                pb = pad.button;
                wait_pads.push(pad);
                pst = read_state(&game, pst.frame + 1, true);
                if let Some(found) = find_live_target(&pst) {
                    // Wait out spawn cutscene until controllable
                    while !pst.controllable() && wait_pads.len() < 220 && pst.alive() {
                        let pad2 = save_menu_mash_pad(&pst, pb);
                        game.step_game(pad2)?;
                        pb = pad2.button;
                        wait_pads.push(pad2);
                        pst = read_state(&game, pst.frame + 1, false);
                    }
                    pst = read_state(&game, pst.frame, true);
                    cur_pads.extend_from_slice(&wait_pads);
                    prev_btn = pb;
                    cur_st = pst;
                    cur_save = game.save_state();
                    spawned_target = find_live_target(&cur_st).or(Some(found));
                    break;
                }
            }
            if spawned_target.is_none() {
                game.load_state(&probe_g)?;
            }
        }

        if let Some(star_obj) = spawned_target {
            let sp = star_obj_rest_pos(&star_obj);
            let star_seed: Option<&[GamePad]> = if stage == 0 {
                u_hint.and_then(|uh| {
                    if uh < bundle.us_inputs.len() {
                        let end = (uh + 180).min(bundle.us_inputs.len());
                        if end > uh + 4 {
                            Some(&bundle.us_inputs[uh..end])
                        } else {
                            None
                        }
                    } else {
                        None
                    }
                })
            } else {
                None
            };
            eprintln!(
                "[splice:phaseB] stage {stage}: LIVE JP STAR/KEY {} at ({:.1},{:.1},{:.1}) dist={:.1} seed={}f -> {threads}-thread collect!",
                star_obj.bhv_name(),
                sp[0],
                sp[1],
                sp[2],
                dist(cur_st.pos, sp),
                star_seed.map_or(0, |s| s.len())
            );
            let rem = (time_limit_sec - t0.elapsed().as_secs_f64()).max(2.0);
            if let Some((seg_pads, end_st)) = parallel_collect_star_from_checkpoint(
                game_gen,
                &cur_save,
                &cur_st,
                goal,
                sp,
                star_seed,
                320,
                threads,
                rem,
            )? {
                cur_pads.extend_from_slice(&seg_pads);
                if goal.fully_done(&end_st) {
                    return Ok(Some((cur_pads, format!("phase_b_live_star_stage{stage}"))));
                }
                // Replay into game and continue (e.g., Castle Toad2 star grabbed -> now enter THI painting!)
                game.load_state(&cur_save)?;
                for &p in &seg_pads {
                    game.step_game(p)?;
                    prev_btn = p.button;
                }
                cur_st = read_state(&game, cur_st.frame + seg_pads.len() as u32, true);
                continue;
            }
        }

        // Step 3: Select the highest-priority Registry objective for this visit (boss / red coin / NPC / painting)!
        let mut rng = SmallRng::seed_from_u64(0x1234_5678 + stage as u64);
        let reg_objs = Registry.generate(&cur_st, &mut rng);

        let mut picked: Vec<Arc<dyn Objective>> = Vec::new();
        let goals_met = goal.stars_and_flags_met(&cur_st);
        // JP Cap-Switch TIME_STOP_ENABLED unblock (e.g. V40 CotMC):
        // ONLY when this visit actually requires a cap switch bit (0x0E)!
        let ts_now = read_time_stop(&game);
        let need_cap_sw = (goal.req_sf_mask & 0x0E) != 0;
        let cap_sw_gained = (cur_st.save_flags & 0x0E) != (goal.start_save_flags & 0x0E);
        if !goals_met && need_cap_sw && bundle.needs_red_coins && (cur_st.red_coins >= 8 || cap_sw_gained) && (ts_now & 0x02) != 0 && (ts_now & 0x08) == 0 {
            let sp = bundle
                .stars_collected
                .first()
                .and_then(|x| x.3)
                .unwrap_or(cur_st.pos);
            eprintln!(
                "[splice:phaseB] stage {stage}: JP CAP-SWITCH TIME_STOP_ENABLED ({:#x}) with rc={} cap_sw={} -> steering onto star platform ({:.1},{:.1},{:.1}) to clear DIALOG_011!",
                ts_now, cur_st.red_coins, cap_sw_gained, sp[0], sp[1], sp[2]
            );
            // Aim right at the dry star platform (e.g. CotMC (-56, -303, -6898)) and just behind it!
            picked.push(Arc::new(ClearCapSwitchDialogObj {
                target_pos: sp,
                zone: cur_st.zone(),
            }));
            picked.push(Arc::new(ClearCapSwitchDialogObj {
                target_pos: [sp[0], sp[1] + 50.0, sp[2] - 100.0],
                zone: cur_st.zone(),
            }));
        } else if goals_met {
            // Fast path for Castle hub exits (e.g. Toad2 -> THI, MIPS -> next painting!):
            // Find the closest matching post-goal frame in bundle.us_traj and replay US suffix with PD tracking + splice GA!
            if cur_st.level == bundle.level && goal.expected_next_level != Some(bundle.level) {
                let post_u = bundle
                    .us_traj
                    .iter()
                    .enumerate()
                    .filter(|(_, t)| {
                        t.level == cur_st.level
                            && t.area == cur_st.area
                            && !is_dialog_act(t.action)
                            && !is_star_dance_act(t.action)
                            && (t.save_flags & goal.req_sf_mask) == goal.req_sf_mask
                    })
                    .min_by(|(_, a), (_, b)| dist(cur_st.pos, a.pos).total_cmp(&dist(cur_st.pos, b.pos)))
                    .map(|(i, _)| i);
                if let Some(u0) = post_u {
                    let pd_try = [
                        PdConfig { kp: 3.0, kd: 1.0, cap: 80.0, max_dist: 250.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                        PdConfig { kp: 5.0, kd: 1.5, cap: 110.0, max_dist: 350.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                        PdConfig { kp: 7.0, kd: 2.0, cap: 127.0, max_dist: 500.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                        PdConfig::NONE,
                    ];
                    for &shift in &[0isize, -3, 3, -6, 6, -10, 10] {
                        let u_try = (u0 as isize + shift).clamp(0, bundle.us_inputs.len() as isize) as usize;
                        for &pd_c in &pd_try {
                            game.load_state(&cur_save)?;
                            if let Ok(out) = run_traj_lockstep(
                                &mut game,
                                cur_st.clone(),
                                bundle,
                                goal,
                                u_try,
                                &[],
                                pd_c,
                                prev_btn,
                                bundle.us_inputs.len().saturating_sub(u_try) + 120,
                            ) {
                                if out.passed {
                                    let mut full = cur_pads.clone();
                                    full.extend_from_slice(&out.jp_pads);
                                    return Ok(Some((full, format!("phase_b_post_goal_pd_u{u_try}"))));
                                }
                            }
                        }
                    }
                    game.load_state(&cur_save)?;
                }
            }
            // Need to reach expected_next_level (e.g. Castle hub -> Door + Painting!)
            if let Some(el) = goal.expected_next_level {
                let ut_exit_pos = bundle
                    .us_traj
                    .iter()
                    .rev()
                    .find(|t| t.level == cur_st.level && t.area == cur_st.area)
                    .map(|t| t.pos);
                let mut paint_objs: Vec<Arc<dyn Objective>> = reg_objs
                    .iter()
                    .filter(|o| {
                        matches!(
                            o.kind(),
                            "Painting::Enter" | "Warp::Enter" | "SecretEntrance::Enter" | "WarpFloor::Enter"
                        ) && o.base_criteria(&cur_st)
                    })
                    .cloned()
                    .collect();
                let mut door_objs: Vec<Arc<dyn Objective>> = reg_objs
                    .iter()
                    .filter(|o| {
                        matches!(o.kind(), "Door::Enter" | "StarDoor::Enter" | "KeyDoor::Enter")
                            && o.base_criteria(&cur_st)
                    })
                    .cloned()
                    .collect();
                if let Some(ep) = ut_exit_pos {
                    paint_objs.sort_by(|a, b| {
                        let da = a.steer_target(&cur_st).map_or(99999.0, |p| dist(p, ep));
                        let db = b.steer_target(&cur_st).map_or(99999.0, |p| dist(p, ep));
                        da.total_cmp(&db)
                    });
                    paint_objs.truncate(2);
                    door_objs.sort_by(|a, b| {
                        let da = a.steer_target(&cur_st).map_or(99999.0, |p| dist(p, ep));
                        let db = b.steer_target(&cur_st).map_or(99999.0, |p| dist(p, ep));
                        da.total_cmp(&db)
                    });
                    door_objs.truncate(2);
                }
                picked.extend(paint_objs);
                picked.extend(door_objs);
                if let Some(ep) = ut_exit_pos {
                    picked.push(Arc::new(DirectPointObj {
                        label: format!("ExitToL{el}"),
                        target_pos: ep,
                        radius: 120.0,
                        zone: cur_st.zone(),
                        target_level: Some(el),
                    }));
                }
            }
        } else {
            // Bosses / Red Coins / NPCs (do NOT pick unrelated course Star::Collect!)
            for want_kind in [
                "Bowser::Defeated",
                "Bowser::ThrowAtBomb",
                "Bowser::GrabTail",
                "Boss::GrabRelease",
                "Boss::WhompFast",
                "WhompKing::Pound",
                "Boss::Hit",
                "BigBoo::Hit",
                "Boo::GhostHunt",
                "Boo::HitFromBehind",
                "Wiggler::Stomp",
                "Eyerok::PunchEye",
                "Eyerok::Wake",
                "RedCoin::Next",
                "RedCoins::CollectNext",
                "Npc::Talk",
            ] {
                for o in &reg_objs {
                    if o.kind() == want_kind && o.base_criteria(&cur_st) && !o.modal() {
                        picked.push(Arc::clone(o));
                    }
                }
            }
            // Only chase red coins if this visit ACTUALLY collects 8 red coins (e.g. CotMC)!
            if picked.is_empty() && bundle.needs_red_coins && cur_st.red_coins < 8 {
                let mut rcs: Vec<&Obj> = cur_st
                    .objects()
                    .iter()
                    .filter(|o| o.bhv_name() == "bhvRedCoin")
                    .collect();
                rcs.sort_by(|a, b| dist(cur_st.pos, a.pos).total_cmp(&dist(cur_st.pos, b.pos)));
                for rc in rcs.into_iter().take(2) {
                    picked.push(Arc::new(DirectRedCoinObj {
                        target_pos: rc.pos,
                        start_rc: cur_st.red_coins,
                        zone: cur_st.zone(),
                    }));
                }
            }
            // If Castle Toad / MIPS star still needed, target ONLY the remaining uncollected Toad/MIPS!
            let remaining_sf = goal.req_sf_mask & !cur_st.save_flags;
            if (remaining_sf & 0x1F00_0000) != 0 {
                let rem_mips = remaining_sf & ((1 << 27) | (1 << 28));
                let rem_toad_dlg: Option<u32> = if (remaining_sf & (1 << 24)) != 0 {
                    Some(82)
                } else if (remaining_sf & (1 << 25)) != 0 {
                    Some(76)
                } else if (remaining_sf & (1 << 26)) != 0 {
                    Some(83)
                } else {
                    None
                };
                if rem_mips != 0 {
                    if cur_st.objects().iter().any(|o| o.bhv_name() == "bhvMips") {
                        picked.insert(
                            0,
                            Arc::new(DirectMipsObj {
                                zone: cur_st.zone(),
                                req_bit: rem_mips,
                            }),
                        );
                    }
                } else if let Some(tdlg) = rem_toad_dlg {
                    if let Some(toad) = cur_st
                        .objects()
                        .iter()
                        .find(|o| o.bhv_name() == "bhvToadMessage" && (o.beh_params >> 24) == tdlg)
                    {
                        let tpos = toad.pos;
                        picked.retain(|o| {
                            o.kind() != "Npc::Talk"
                                || o.steer_target(&cur_st).is_some_and(|p| dist(p, tpos) < 120.0)
                        });
                        picked.push(Arc::new(DirectPointObj {
                            label: format!("ReachToad{tdlg}"),
                            target_pos: tpos,
                            radius: 90.0,
                            zone: cur_st.zone(),
                            target_level: None,
                        }));
                    }
                }
            }
        }

        if picked.is_empty() {
            // Wait up to 75 frames if a boss is mid-recovery or a star is about to spawn!
            let has_boss = cur_st.objects().iter().any(|o| {
                matches!(
                    o.bhv_name(),
                    "bhvWhompKingBoss" | "bhvKingBobomb" | "bhvBowser" | "bhvWigglerHead" | "bhvEyerokHand"
                )
            });
            if has_boss && stage < 7 {
                for _ in 0..45 {
                    let pad = save_menu_mash_pad(&cur_st, prev_btn);
                    game.step_game(pad)?;
                    prev_btn = pad.button;
                    cur_pads.push(pad);
                    cur_st = read_state(&game, cur_st.frame + 1, false);
                }
                cur_st = read_state(&game, cur_st.frame, true);
                continue;
            }
            break;
        }
        eprintln!(
            "[splice:phaseB] stage {stage}: L{} A{} running {} objectives across {} threads (top={})",
            cur_st.level,
            cur_st.area,
            picked.len(),
            threads,
            picked[0].kind()
        );

        let stage_limit = ((time_limit_sec - t0.elapsed().as_secs_f64()) / 2.5).clamp(2.0, 7.0);
        let stage_best: Arc<Mutex<Option<(f64, Vec<GamePad>, St, SaveState)>>> =
            Arc::new(Mutex::new(None));
        let stage_done = Arc::new(AtomicBool::new(false));
        let st_t0 = Instant::now();

        std::thread::scope(|sc| {
            for tid in 0..threads {
                let picked = &picked;
                let cur_st = &cur_st;
                let cur_save = &cur_save;
                let stage_best = Arc::clone(&stage_best);
                let stage_done = Arc::clone(&stage_done);
                sc.spawn(move || {
                    let Ok(mut worker) = Worker::new(game_gen) else { return };
                    let mut trng = SmallRng::seed_from_u64(
                        0xCAFE_BABEu64 ^ ((stage as u64 + 1) * 997) ^ ((tid as u64 + 1) * 1337),
                    );
                    let obj = &picked[tid % picked.len()];
                    if st_t0.elapsed().as_secs_f64() >= stage_limit || stage_done.load(Ordering::Relaxed) {
                        return;
                    }
                    if let Ok(att) = worker.attempt_full(
                        &[obj.as_ref()],
                        cur_st,
                        Some(cur_save),
                        &mut trng,
                        default_ga_params(2.5),
                        None,
                        None,
                    ) {
                        let mut pads = Vec::new();
                        let mut ok = false;
                        let mut end_pair = None;
                        for seg in att.segments {
                            pads.extend_from_slice(&seg.inputs);
                            if seg.success {
                                ok = true;
                            }
                            if seg.end.is_some() {
                                end_pair = seg.end;
                            }
                        }
                        if ok {
                            if let Some((est, esave)) = end_pair {
                                // If we already met star/flag goals and are entering a painting, reject wrong levels!
                                if goals_met {
                                    if let Some(el) = goal.expected_next_level {
                                        if est.level != el && est.level != bundle.level {
                                            return;
                                        }
                                    }
                                }
                                let score = if goal.fully_done(&est) {
                                    -1_000_000.0 + pads.len() as f64
                                } else if goal.stars_and_flags_met(&est) {
                                    -500_000.0 + pads.len() as f64
                                } else {
                                    -(est.wip() as f64) * 1000.0 + pads.len() as f64
                                };
                                let mut g = stage_best.lock().unwrap();
                                if g.as_ref().is_none_or(|b| score < b.0) {
                                    *g = Some((score, pads, est, esave));
                                }
                                if !goals_met || goal.fully_done(&g.as_ref().unwrap().2) {
                                    stage_done.store(true, Ordering::Relaxed);
                                }
                            }
                        }
                    }
                });
            }
        });

        let taken = stage_best.lock().unwrap().take();
        if let Some((_, seg_pads, est, esave)) = taken {
            cur_pads.extend_from_slice(&seg_pads);
            prev_btn = cur_pads.last().map(|p| p.button).unwrap_or(0);
            cur_st = est;
            game.load_state(&esave)?;
            if goal.fully_done(&cur_st) {
                return Ok(Some((cur_pads, format!("phase_b_obj_stage{stage}"))));
            }
            if goal.stars_and_flags_met(&cur_st) && goal.expected_next_level != Some(bundle.level) {
                let (tail, end_st) = finish_tail_to_exit(&mut game, cur_st.clone(), goal, prev_btn, 200)?;
                cur_pads.extend_from_slice(&tail);
                if goal.fully_done(&end_st) {
                    return Ok(Some((cur_pads, format!("phase_b_obj_tail_stage{stage}"))));
                }
            }
        } else {
            break;
        }
    }

    Ok(None)
}

fn run_mode_splice(game_gen: &SM64GameGenerator, args: &Args) -> Result<()> {
    let t0 = Instant::now();
    let bundle_path = args
        .bundle
        .as_deref()
        .context("--bundle is required for --mode splice")?;
    let bundle = load_repair_bundle(bundle_path)?;
    let savestate_path = args
        .savestate
        .as_deref()
        .context("--savestate is required for --mode splice")?;

    let mut game = game_gen.create_game()?;
    let start_save = load_savestate_file(&mut game, savestate_path)?;
    check_layout(&game)?;
    let start_st = read_state(&game, 0, true);
    let goal = build_bundle_goal(&bundle, &start_st);
    let us_frames = bundle.us_inputs.len();

    eprintln!(
        "[splice] V{:03} {} (L{} act={}) | us={}f exp_next={:?} req_stars={:?} req_sf={:#x} | root_cause={}",
        bundle.visit_idx,
        bundle.level_name,
        bundle.level,
        bundle.act,
        us_frames,
        goal.expected_next_level,
        goal.req_course_bits,
        goal.req_sf_mask,
        bundle.root_cause
    );

    // -----------------------------------------------------------------------
    // Stage 0: 14-Thread Instant Sweep (Pure Lockstep + PD Tracking + Dialog Shift)
    // -----------------------------------------------------------------------
    let pd_configs: Vec<(&'static str, PdConfig)> = vec![
        ("lockstep_pure", PdConfig::NONE),
        ("lockstep_dlg_m1", PdConfig { kp: 0.0, kd: 0.0, cap: 0.0, max_dist: 0.0, dlg_exit_shift: -1, early_dlg_handoff: false }),
        ("lockstep_dlg_p1", PdConfig { kp: 0.0, kd: 0.0, cap: 0.0, max_dist: 0.0, dlg_exit_shift: 1, early_dlg_handoff: false }),
        ("lockstep_dlg_m2", PdConfig { kp: 0.0, kd: 0.0, cap: 0.0, max_dist: 0.0, dlg_exit_shift: -2, early_dlg_handoff: false }),
        ("lockstep_dlg_p2", PdConfig { kp: 0.0, kd: 0.0, cap: 0.0, max_dist: 0.0, dlg_exit_shift: 2, early_dlg_handoff: false }),
        ("pd_gentle", PdConfig { kp: 1.5, kd: 0.5, cap: 35.0, max_dist: 80.0, dlg_exit_shift: 0, early_dlg_handoff: false }),
        ("pd_med", PdConfig { kp: 3.0, kd: 1.0, cap: 60.0, max_dist: 120.0, dlg_exit_shift: 0, early_dlg_handoff: false }),
        ("pd_strong", PdConfig { kp: 5.0, kd: 1.5, cap: 90.0, max_dist: 160.0, dlg_exit_shift: 0, early_dlg_handoff: false }),
        ("pd_med_m1", PdConfig { kp: 3.0, kd: 1.0, cap: 60.0, max_dist: 120.0, dlg_exit_shift: -1, early_dlg_handoff: false }),
        ("pd_med_p1", PdConfig { kp: 3.0, kd: 1.0, cap: 60.0, max_dist: 120.0, dlg_exit_shift: 1, early_dlg_handoff: false }),
        ("pd_strong_m1", PdConfig { kp: 5.0, kd: 1.5, cap: 90.0, max_dist: 160.0, dlg_exit_shift: -1, early_dlg_handoff: false }),
        ("pd_strong_p1", PdConfig { kp: 5.0, kd: 1.5, cap: 90.0, max_dist: 160.0, dlg_exit_shift: 1, early_dlg_handoff: false }),
        ("pd_wide", PdConfig { kp: 4.0, kd: 1.2, cap: 110.0, max_dist: 350.0, dlg_exit_shift: 0, early_dlg_handoff: false }),
        ("pd_wide_m1", PdConfig { kp: 4.0, kd: 1.2, cap: 110.0, max_dist: 350.0, dlg_exit_shift: -1, early_dlg_handoff: false }),
        ("pd_wide_p1", PdConfig { kp: 4.0, kd: 1.2, cap: 110.0, max_dist: 350.0, dlg_exit_shift: 1, early_dlg_handoff: false }),
        ("pd_wide_m2", PdConfig { kp: 4.0, kd: 1.2, cap: 110.0, max_dist: 350.0, dlg_exit_shift: -2, early_dlg_handoff: false }),
        ("pd_wide_p2", PdConfig { kp: 4.0, kd: 1.2, cap: 110.0, max_dist: 350.0, dlg_exit_shift: 2, early_dlg_handoff: false }),
        ("pd_snappy", PdConfig { kp: 7.0, kd: 2.0, cap: 120.0, max_dist: 200.0, dlg_exit_shift: 0, early_dlg_handoff: false }),
    ];

    let s0_results: Vec<Mutex<Option<(String, ReplayOutcome)>>> =
        pd_configs.iter().map(|_| Mutex::new(None)).collect();

    let next = AtomicUsize::new(0);
    std::thread::scope(|sc| {
        for _ in 0..args.threads.min(pd_configs.len()) {
            sc.spawn(|| {
                let Ok(mut g) = game_gen.create_game() else { return };
                loop {
                    let idx = next.fetch_add(1, Ordering::Relaxed);
                    if idx >= pd_configs.len() {
                        break;
                    }
                    let (name, cfg) = pd_configs[idx];
                    if g.load_state(&start_save).is_err() {
                        continue;
                    }
                    if let Ok(out) = run_traj_lockstep(
                        &mut g,
                        start_st.clone(),
                        &bundle,
                        &goal,
                        0,
                        &[],
                        cfg,
                        0,
                        us_frames + 220,
                    ) {
                        *s0_results[idx].lock().unwrap() = Some((name.to_string(), out));
                    }
                }
            });
        }
    });

    let mut stage0_all: Vec<(String, ReplayOutcome)> = s0_results
        .into_iter()
        .filter_map(|m| m.into_inner().unwrap())
        .collect();

    // Check if Stage 0 already solved it!
    if let Some((method, win)) = stage0_all
        .iter()
        .filter(|(_, o)| o.passed)
        .min_by_key(|(_, o)| o.jp_pads.len())
    {
        let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win.jp_pads, &goal)?;
        if verified {
            let elapsed = t0.elapsed().as_secs_f64();
            let delta = win.jp_pads.len() as isize - us_frames as isize;
            eprintln!(
                "[splice] STAGE 0 INSTANT WIN ({method})! jp={}f vs us={}f (delta={}f) stars={:?} elapsed={:.2}s",
                win.jp_pads.len(),
                us_frames,
                delta,
                goal.stars_gained_labels(&end_st),
                elapsed
            );
            return write_splice_output(args, &bundle, savestate_path, &goal, &win.jp_pads, &end_st, method, elapsed);
        }
    }

    // Pick best Stage 0 replay for divergence analysis & Phase B checkpoint seeding
    stage0_all.sort_by(|a, b| {
        score_splice_outcome(&a.1, &bundle, &goal).total_cmp(&score_splice_outcome(&b.1, &bundle, &goal))
    });
    let pure_out = stage0_all
        .iter()
        .find(|(n, _)| n == "lockstep_pure")
        .or_else(|| stage0_all.first())
        .map(|(_, o)| o)
        .unwrap();
    let best_s0 = &stage0_all[0].1;

    let t_div = pure_out
        .first_div_u
        .or(bundle.first_diff_rel)
        .unwrap_or(us_frames / 2);
    eprintln!(
        "[splice] Stage 0 best ({}) matched_u={} first_div_u={:?} (dist={:.1}) red_coins={} wip={} goals_met={} -> launching Stage 0.5/0.7 + Phase A",
        stage0_all[0].0,
        best_s0.matched_u_max,
        t_div,
        pure_out.first_div_dist,
        best_s0.max_red_coins,
        best_s0.max_wip,
        best_s0.goals_met
    );

    // -----------------------------------------------------------------------
    // Stage 0.5: Optimal JP Early Cap-Switch Ledge Dialog Strategy (e.g. V040 CotMC!)
    // Instead of diving into water while TIME_STOP_ENABLED is armed, stand on the dry
    // cap-switch ledge right at sw_u so CUTSCENE_CAP_SWITCH_PRESS + DIALOG_011 fires
    // immediately, pick "Don't Save", clear TIME_STOP, then splice back into US suffix!
    // -----------------------------------------------------------------------
    let mut early_cap_sw_ckpt: Option<(usize, Vec<GamePad>, St, SaveState)> = None;
    if (goal.req_sf_mask & 0x0E) != 0 && bundle.needs_red_coins {
        let sf0 = bundle.us_traj.first().map(|t| t.save_flags).unwrap_or(0);
        if let Some(sw_u) = bundle
            .us_traj
            .iter()
            .position(|t| (t.save_flags & 0x0E) != (sf0 & 0x0E))
        {
            let sw_j_base = pure_out
                .jp_to_u
                .iter()
                .position(|&u| u >= sw_u)
                .unwrap_or_else(|| sw_u.min(pure_out.jp_pads.len()));
            eprintln!(
                "[splice:cap-sw] Detected US cap-switch press at u={sw_u} (jp~{sw_j_base}) -> testing dry-ledge early DIALOG_011 clear!"
            );
            // Try cutting 0..=4 frames before sw_j_base and braking/standing on the switch ledge (keep Mario at y~610!)
            let mut best_clear: Option<(usize, usize, Vec<GamePad>, St, SaveState)> = None;
            let brake_pads = [
                GamePad::new(0, 0, 0),
                GamePad::new(0, 0, -80),
                GamePad::new(0, -80, 0),
                GamePad::new(0, 0, 80),
                GamePad::new(0, 80, 0),
                GamePad::new(0, -127, 0),
                GamePad::new(0, 127, 0),
                GamePad::new(0, 0, -127),
                GamePad::new(0, 0, 127),
                GamePad::new(Z_TRIG, 0, 0),
                GamePad::new(Z_TRIG, -80, 0),
                GamePad::new(Z_TRIG, 0, -80),
            ];
            for back in 0..=4usize {
                let cj = sw_j_base.saturating_sub(back).min(pure_out.jp_pads.len());
                game.load_state(&start_save)?;
                let mut cst = start_st.clone();
                for (i, &p) in pure_out.jp_pads[..cj].iter().enumerate() {
                    game.step_game(p)?;
                    cst = read_state(&game, (i + 1) as u32, false);
                }
                let ckpt_sv = game.save_state();
                for &bpad in &brake_pads {
                    game.load_state(&ckpt_sv)?;
                    let mut seq = pure_out.jp_pads[..cj].to_vec();
                    let mut st = cst.clone();
                    let mut pb = seq.last().map(|p| p.button).unwrap_or(0);
                    let mut saw_cap_dlg = false;
                    let mut cleared = false;
                    for step_k in 0..150 {
                        let sw_set = (st.save_flags & 0x0E) != (goal.start_save_flags & 0x0E);
                        let in_d = st.in_dialog() || is_dialog_act(st.action);
                        if in_d && matches!(st.dialog, 10 | 11 | 12) {
                            saw_cap_dlg = true;
                        }
                        if sw_set && saw_cap_dlg && !in_d && (read_time_stop(&game) & 0x02) == 0 && st.controllable() {
                            cleared = true;
                            break;
                        }
                        let pad = if in_d {
                            dialog_mash_pad(&st, pb)
                        } else if !sw_set && step_k < 5 {
                            // Keep pressing onto the switch if we cut 1-4f early
                            let idx = cj + step_k;
                            if idx < pure_out.jp_pads.len() {
                                GamePad::new(0, pure_out.jp_pads[idx].stick_x / 2, pure_out.jp_pads[idx].stick_y / 2)
                            } else {
                                bpad
                            }
                        } else if step_k < 12 {
                            bpad
                        } else {
                            GamePad::new(0, 0, 0)
                        };
                        game.step_game(pad)?;
                        pb = pad.button;
                        seq.push(pad);
                        st = read_state(&game, st.frame + 1, false);
                        if !st.alive() || st.pos[1] < cst.pos[1] - 120.0 {
                            break;
                        }
                    }
                    if cleared {
                        let st_full = read_state(&game, st.frame, true);
                        let sv_full = game.save_state();
                        let extra = seq.len().saturating_sub(sw_j_base);
                        if best_clear.as_ref().is_none_or(|b| seq.len() < b.0) {
                            best_clear = Some((seq.len(), extra, seq, st_full, sv_full));
                        }
                    }
                }
            }

            if let Some((cl_len, extra_f, cl_pads, cl_st, cl_save)) = best_clear {
                eprintln!(
                    "[splice:cap-sw] DRY-LEDGE DIALOG_011 CLEARED at jp={}f (+{}f)! pos=({:.1},{:.1},{:.1}) rc={} sf={:#x} ts={:#x}",
                    cl_len,
                    extra_f,
                    cl_st.pos[0],
                    cl_st.pos[1],
                    cl_st.pos[2],
                    cl_st.red_coins,
                    cl_st.save_flags,
                    { game.load_state(&cl_save)?; read_time_stop(&game) }
                );
                // Immediate direct lockstep + PD sweep rejoining US right at sw_u-4..sw_u+10!
                let pb0 = cl_pads.last().map(|p| p.button).unwrap_or(0);
                let rejoin_pds = [
                    PdConfig::NONE,
                    PdConfig { kp: 2.0, kd: 0.7, cap: 55.0, max_dist: 160.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                    PdConfig { kp: 4.0, kd: 1.2, cap: 95.0, max_dist: 260.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                    PdConfig { kp: 6.5, kd: 1.8, cap: 127.0, max_dist: 420.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                ];
                let mut direct_best: Option<(usize, Vec<GamePad>, String)> = None;
                for u_r in sw_u.saturating_sub(4)..=(sw_u + 10).min(bundle.us_inputs.len()) {
                    for (pi, &pd_c) in rejoin_pds.iter().enumerate() {
                        game.load_state(&cl_save)?;
                        if let Ok(out) = run_traj_lockstep(
                            &mut game,
                            cl_st.clone(),
                            &bundle,
                            &goal,
                            u_r,
                            &[],
                            pd_c,
                            pb0,
                            us_frames + 220 - cl_len.min(us_frames),
                        ) {
                            if out.passed {
                                let total = cl_pads.len() + out.jp_pads.len();
                                if direct_best.as_ref().is_none_or(|b| total < b.0) {
                                    let mut full = cl_pads.clone();
                                    full.extend_from_slice(&out.jp_pads);
                                    direct_best = Some((total, full, format!("cap_sw_ledge_direct_u{u_r}_pd{pi}")));
                                }
                            }
                        }
                    }
                }
                if let Some((_, win_pads, method)) = direct_best {
                    let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win_pads, &goal)?;
                    if verified {
                        let elapsed = t0.elapsed().as_secs_f64();
                        let delta = win_pads.len() as isize - us_frames as isize;
                        eprintln!(
                            "[splice:cap-sw] DIRECT SOLVED ({method})! jp={}f vs us={}f (delta={}f) stars={:?} sf={:#x} elapsed={:.2}s",
                            win_pads.len(),
                            us_frames,
                            delta,
                            goal.stars_gained_labels(&end_st),
                            goal.save_flags_gained(&end_st),
                            elapsed
                        );
                        return write_splice_output(args, &bundle, savestate_path, &goal, &win_pads, &end_st, &method, elapsed);
                    }
                }
                // 14-thread Phase A GA directly from the post-DIALOG_011 dry ledge rejoining us_traj[sw_u..]!!
                eprintln!("[splice:cap-sw] Launching 14-thread ledge-rejoin GA into US rel={sw_u}..{us_frames}...");
                let cap_t0 = Instant::now();
                let cap_limit = (args.time_limit * 0.45).clamp(4.0, 12.0);
                let cap_solved = Arc::new(AtomicBool::new(false));
                let cap_solved_ms = Arc::new(AtomicUsize::new(0));
                let cap_best: Arc<Mutex<Option<(usize, Vec<GamePad>, String)>>> = Arc::new(Mutex::new(None));
                std::thread::scope(|sc| {
                    for tid in 0..args.threads {
                        let bundle = &bundle;
                        let goal = &goal;
                        let cl_pads = &cl_pads;
                        let cl_st = &cl_st;
                        let cl_save = &cl_save;
                        let cap_solved = Arc::clone(&cap_solved);
                        let cap_solved_ms = Arc::clone(&cap_solved_ms);
                        let cap_best = Arc::clone(&cap_best);
                        sc.spawn(move || {
                            let Ok(mut base_g) = game_gen.create_game() else { return };
                            let Ok(mut tmp_g) = game_gen.create_game() else { return };
                            if base_g.load_state(cl_save).is_err() {
                                return;
                            }
                            let mut rng = SmallRng::seed_from_u64(
                                0xC07C_1234_5678u64 ^ ((tid as u64 + 1) * 0x9E37_79B9_7F4A_7C15),
                            );
                            let win_len = [18usize, 26, 36, 48, 64, 22, 30][tid % 7];
                            let u_base = sw_u.saturating_sub([0usize, 1, 2, 0][tid % 4]);
                            let pd_suffix = match tid % 4 {
                                0 => PdConfig::NONE,
                                1 => PdConfig { kp: 2.5, kd: 0.8, cap: 65.0, max_dist: 180.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                                2 => PdConfig { kp: 5.0, kd: 1.5, cap: 110.0, max_dist: 300.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                                _ => PdConfig { kp: 7.0, kd: 2.0, cap: 127.0, max_dist: 450.0, dlg_exit_shift: 0, early_dlg_handoff: false },
                            };
                            let u_end = (u_base + win_len).min(bundle.us_inputs.len());
                            let seed_win = bundle.us_inputs[u_base..u_end].to_vec();
                            let pop_size = 16usize;
                            let mut pop: Vec<(f64, Vec<GamePad>, i32)> = Vec::with_capacity(pop_size);
                            for k in 0..pop_size {
                                let shift: i32 = match k {
                                    0 => 0,
                                    1 => -2,
                                    2 => 2,
                                    3 => -4,
                                    4 => 4,
                                    _ => rng.random_range(-10i32..=10i32),
                                };
                                let w = if k == 0 {
                                    seed_win.clone()
                                } else {
                                    mutate_pads(&seed_win, &mut rng, 0.25, 48.0)
                                };
                                pop.push((f64::INFINITY, w, shift));
                            }
                            while cap_t0.elapsed().as_secs_f64() < cap_limit {
                                if cap_solved.load(Ordering::Relaxed) {
                                    let sm = cap_solved_ms.load(Ordering::Relaxed) as u128;
                                    if sm > 0 && cap_t0.elapsed().as_millis().saturating_sub(sm) > 2500 {
                                        break;
                                    }
                                }
                                for item in &mut pop {
                                    if tmp_g.sync_from(&base_g).is_err() {
                                        continue;
                                    }
                                    let u_rejoin = ((u_base as isize + item.1.len() as isize + item.2 as isize)
                                        .clamp(u_base as isize, bundle.us_inputs.len() as isize)) as usize;
                                    if let Ok(out) = run_traj_lockstep(
                                        &mut tmp_g,
                                        cl_st.clone(),
                                        bundle,
                                        goal,
                                        u_rejoin,
                                        &item.1,
                                        pd_suffix,
                                        pb0,
                                        us_frames + 220 - cl_len.min(us_frames),
                                    ) {
                                        let sc = score_splice_outcome(&out, bundle, goal);
                                        item.0 = sc;
                                        if out.passed {
                                            let total = cl_pads.len() + out.jp_pads.len();
                                            let mut g = cap_best.lock().unwrap();
                                            if g.as_ref().is_none_or(|b| total < b.0) {
                                                let mut full = Vec::with_capacity(total);
                                                full.extend_from_slice(cl_pads);
                                                full.extend_from_slice(&out.jp_pads);
                                                *g = Some((total, full, format!("cap_sw_ledge_ga_w{win_len}")));
                                            }
                                            if !cap_solved.swap(true, Ordering::Relaxed) {
                                                cap_solved_ms.store(cap_t0.elapsed().as_millis() as usize, Ordering::Relaxed);
                                            }
                                        }
                                    }
                                }
                                pop.sort_by(|a, b| a.0.total_cmp(&b.0));
                                let elites = 4.min(pop.len());
                                for i in elites..pop.len() {
                                    let p = &pop[rng.random_range(0..elites)];
                                    let sigma = if p.0 < -10000.0 { 22.0 } else { 48.0 };
                                    let mut child_w = mutate_pads(&p.1, &mut rng, 0.18, sigma);
                                    if child_w.len() > win_len + 24 {
                                        child_w.truncate(win_len + 24);
                                    }
                                    let child_sh = if rng.random_bool(0.35) {
                                        (p.2 + rng.random_range(-3i32..=3i32)).clamp(-16, 16)
                                    } else {
                                        p.2
                                    };
                                    pop[i] = (f64::INFINITY, child_w, child_sh);
                                }
                            }
                        });
                    }
                });
                if let Some((_, win_pads, method)) = cap_best.lock().unwrap().take() {
                    let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win_pads, &goal)?;
                    if verified {
                        let elapsed = t0.elapsed().as_secs_f64();
                        let delta = win_pads.len() as isize - us_frames as isize;
                        eprintln!(
                            "[splice:cap-sw] GA SOLVED ({method})! jp={}f vs us={}f (delta={}f) stars={:?} sf={:#x} elapsed={:.2}s",
                            win_pads.len(),
                            us_frames,
                            delta,
                            goal.stars_gained_labels(&end_st),
                            goal.save_flags_gained(&end_st),
                            elapsed
                        );
                        return write_splice_output(args, &bundle, savestate_path, &goal, &win_pads, &end_st, &method, elapsed);
                    }
                }
                early_cap_sw_ckpt = Some((cl_len, cl_pads, cl_st, cl_save));
            }
        }
    }

    // -----------------------------------------------------------------------
    // Stage 0.7: 14-Thread Fast Pre-Divergence Micro-Nudge & RNG Sweep
    // Tests tiny 1-3f stick/jump/camera/RNG nudges BEFORE t_div (fixes V002 CCM baby penguin
    // push, V027 BBH Boo, V018/V019/V011 1f dialog slide, TTC random object RNG!)
    // Uses fast 2-stage screening (short horizon first, full rollout only on breakthrough!)
    // and promotes any breakthrough prefix directly into Phase A!
    // -----------------------------------------------------------------------
    let base_pads_src = if best_s0.matched_u_max >= pure_out.matched_u_max {
        best_s0
    } else {
        pure_out
    };
    let mut base_pads = base_pads_src.jp_pads.clone();
    let mut base_j2u = base_pads_src.jp_to_u.clone();
    let mut base_matched_u = base_pads_src.matched_u_max;
    let mut base_div_j = base_pads_src.first_div_j.unwrap_or_else(|| {
        base_j2u
            .iter()
            .position(|&u| u >= t_div)
            .unwrap_or_else(|| t_div.min(base_pads.len()))
    });

    // -----------------------------------------------------------------------
    // Stage 0.6: 14-Thread Act-Select Wait & Zero-Cost RNG-Manip Sweep
    // Shifts gGlobalTimer & gRandomSeed16 on level load by waiting k=1..35f on Act Select
    // (or wiggling stick/buttons during Act Select frames 16..27 at 0 extra frame cost!).
    // Fixes V002 CCM baby penguin RNG, V101..105 TTC random cube RNG, V027 BBH Boo, V096 RR!
    // -----------------------------------------------------------------------
    let starts_on_act_select = start_st.act_select
        || bundle
            .us_traj
            .first()
            .is_some_and(|t| t.area == 2 && (t.action == 0x1300 || t.action == 0x1535));
    if starts_on_act_select && bundle.us_inputs.len() > 50 {
        // Build Act-Select jobs: (label, prefix_pads, u_start, pd_cfg)
        let mut act_jobs: Vec<(String, Vec<GamePad>, usize, PdConfig)> = Vec::new();
        let pd_none = PdConfig::NONE;
        let pd_soft = PdConfig {
            kp: 2.5,
            kd: 0.8,
            cap: 55.0,
            max_dist: 120.0,
            dlg_exit_shift: 0,
            early_dlg_handoff: false,
        };
        // (A) Zero-frame-cost Act-Select RNG manip (mutate frames 16..30 AFTER act is locked at frame 15!)
        for pat in 0..24u32 {
            let mut pref = bundle.us_inputs[..32].to_vec();
            for f in 16..30 {
                let bit = (pat >> ((f - 16) % 5)) & 1;
                let sx = if ((pat + f as u32) % 3) == 0 {
                    -128i8
                } else if ((pat + f as u32) % 3) == 1 {
                    127i8
                } else {
                    0i8
                };
                let btn = if bit != 0 {
                    if f % 2 == 0 { A_BUTTON } else { START_BUTTON }
                } else {
                    0
                };
                pref[f] = GamePad::new(btn, sx, 0);
            }
            act_jobs.push((format!("actsel_0f_rng{pat}"), pref, 32, pd_none));
        }
        // (B) Insert k = 1..=35 neutral frames at rel=0 (shifts gGlobalTimer & gRandomSeed16 cleanly!)
        for k in 1..=35usize {
            let pref = vec![GamePad::new(0, 0, 0); k];
            act_jobs.push((format!("actsel_wait{k}"), pref.clone(), 0, pd_none));
            act_jobs.push((format!("actsel_wait{k}_pd"), pref, 0, pd_soft));
        }

        let act_t0 = Instant::now();
        let act_limit = (args.time_limit * 0.16).clamp(1.5, 3.5);
        let act_next = AtomicUsize::new(0);
        let act_win: Arc<Mutex<Option<(usize, Vec<GamePad>, String)>>> = Arc::new(Mutex::new(None));
        let act_found = Arc::new(AtomicBool::new(false));
        let act_best_prog: Arc<Mutex<Option<(f64, Vec<GamePad>, Vec<usize>, usize, Option<usize>, String)>>> =
            Arc::new(Mutex::new(None));

        std::thread::scope(|sc| {
            for _ in 0..args.threads {
                let bundle = &bundle;
                let goal = &goal;
                let start_save = &start_save;
                let start_st = &start_st;
                let act_jobs = &act_jobs;
                let act_next = &act_next;
                let act_win = Arc::clone(&act_win);
                let act_found = Arc::clone(&act_found);
                let act_best_prog = Arc::clone(&act_best_prog);
                sc.spawn(move || {
                    let Ok(mut base_g) = game_gen.create_game() else { return };
                    let Ok(mut tmp_g) = game_gen.create_game() else { return };
                    if base_g.load_state(start_save).is_err() {
                        return;
                    }
                    loop {
                        if act_t0.elapsed().as_secs_f64() >= act_limit || act_found.load(Ordering::Relaxed) {
                            break;
                        }
                        let jidx = act_next.fetch_add(1, Ordering::Relaxed);
                        if jidx >= act_jobs.len() {
                            break;
                        }
                        let (ref lbl, ref pref, u0, pd_c) = act_jobs[jidx];
                        if tmp_g.sync_from(&base_g).is_err() {
                            continue;
                        }
                        // Stage 1: Fast screen past base_div_j + 80!
                        let short_lim = (base_div_j + 80 + pref.len()).min(us_frames + 120);
                        let Ok(scr) = run_traj_lockstep(
                            &mut tmp_g,
                            start_st.clone(),
                            bundle,
                            goal,
                            u0,
                            pref,
                            pd_c,
                            0,
                            short_lim,
                        ) else {
                            continue;
                        };
                        let promising = scr.passed
                            || scr.reached_new_area
                            || scr.matched_u_max > base_matched_u + 20;
                        if !promising {
                            continue;
                        }
                        // Stage 2: Full rollout for promising Act-Select RNG shift!
                        let out = if scr.passed {
                            scr
                        } else {
                            if tmp_g.sync_from(&base_g).is_err() {
                                continue;
                            }
                            let Ok(full_o) = run_traj_lockstep(
                                &mut tmp_g,
                                start_st.clone(),
                                bundle,
                                goal,
                                u0,
                                pref,
                                pd_c,
                                0,
                                us_frames + 220,
                            ) else {
                                continue;
                            };
                            full_o
                        };
                        if out.passed {
                            let total = out.jp_pads.len();
                            let mut g = act_win.lock().unwrap();
                            if g.as_ref().is_none_or(|b| total < b.0) {
                                *g = Some((total, out.jp_pads, lbl.clone()));
                            }
                            act_found.store(true, Ordering::Relaxed);
                        } else if out.matched_u_max > base_matched_u + 35 {
                            let sc = score_splice_outcome(&out, bundle, goal);
                            let mut gp = act_best_prog.lock().unwrap();
                            if gp.as_ref().is_none_or(|b| sc < b.0) {
                                *gp = Some((
                                    sc,
                                    out.jp_pads,
                                    out.jp_to_u,
                                    out.matched_u_max,
                                    out.first_div_j,
                                    lbl.clone(),
                                ));
                            }
                        }
                    }
                });
            }
        });

        if let Some((_, win_pads, method)) = act_win.lock().unwrap().take() {
            let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win_pads, &goal)?;
            if verified {
                let elapsed = t0.elapsed().as_secs_f64();
                let delta = win_pads.len() as isize - us_frames as isize;
                eprintln!(
                    "[splice] STAGE 0.6 ACT-SELECT RNG WIN ({method})! jp={}f vs us={}f (delta={}f) stars={:?} elapsed={:.2}s",
                    win_pads.len(),
                    us_frames,
                    delta,
                    goal.stars_gained_labels(&end_st),
                    elapsed
                );
                return write_splice_output(args, &bundle, savestate_path, &goal, &win_pads, &end_st, &method, elapsed);
            }
        }
        if let Some((_, npads, nj2u, nmatch, ndiv_j, nlbl)) = act_best_prog.lock().unwrap().take() {
            eprintln!(
                "[splice] Stage 0.6 ACT-SELECT ({nlbl}) PROMOTED! matched_u {} -> {} (len={}f, new_div_j={:?})",
                base_matched_u, nmatch, npads.len(), ndiv_j
            );
            base_pads = npads;
            base_j2u = nj2u;
            base_matched_u = nmatch;
            if let Some(dj) = ndiv_j {
                base_div_j = dj;
            }
        }
    }

    if base_div_j >= 8 && base_div_j < base_pads.len() {
        let mut nudge_frames: Vec<usize> = Vec::new();
        // Priority 1: frames right before first ACT_READING_*_DIALOG (BUGFIX_DIALOG_TIME_STOP 1f slide!)
        for &ds in &bundle.act_dlg_starts_rel {
            if ds > 10 && ds <= t_div + 30 {
                let dj = base_j2u
                    .iter()
                    .position(|&u| u >= ds)
                    .unwrap_or_else(|| ds.min(base_pads.len()));
                for back in [1usize, 2, 3, 4, 5, 7, 10] {
                    if dj > back + 3 {
                        nudge_frames.push(dj - back);
                    }
                }
            }
        }
        // Priority 2: closest frames right before base_div_j (reverse order: closest first!)
        for back in [1usize, 2, 3, 4, 5, 6, 8, 10, 13, 17, 22, 30, 42, 60, 90, 140, 210, 300] {
            if base_div_j > back + 5 {
                nudge_frames.push(base_div_j - back);
            }
        }
        // Priority 3: early frames to perturb gRandomSeed16 (e.g. CCM baby penguin walk / TTC random cube!)
        for early in [180usize, 120, 80, 50, 30, 15] {
            if early + 15 < base_div_j {
                nudge_frames.push(early);
            }
        }
        // Deduplicate while PRESERVING priority order (closest to divergence FIRST!)
        let mut seen_nf = Vec::new();
        for nf in nudge_frames {
            if !seen_nf.contains(&nf) {
                seen_nf.push(nf);
            }
        }
        let nudge_frames = seen_nf;

        // Build candidate micro-nudges: (frame_idx, dur, d_btn, dsx, dsy)
        let mut nudge_jobs: Vec<(usize, usize, u16, i16, i16)> = Vec::new();
        for &nf in &nudge_frames {
            for &(dur, dbtn, dsx, dsy) in &[
                (1usize, 0u16, 20i16, 0i16),
                (1, 0, -20, 0),
                (1, 0, 0, 20),
                (1, 0, 0, -20),
                (1, 0, 65, 0),
                (1, 0, -65, 0),
                (1, 0, 0, -65),
                (1, 0, 0, 65),
                (2, 0, 50, 0),
                (2, 0, -50, 0),
                (2, 0, 0, -50),
                (3, 0, 90, 0),
                (3, 0, -90, 0),
                (1, A_BUTTON, 0, 0),
                (2, A_BUTTON, 0, 0),
                (1, L_CBUTTONS, 0, 0),
                (1, R_CBUTTONS, 0, 0),
                (1, U_CBUTTONS, 0, 0),
                (1, B_BUTTON, 0, 0),
                (1, Z_TRIG, 0, 0),
            ] {
                nudge_jobs.push((nf, dur, dbtn, dsx, dsy));
            }
        }
        let nudge_t0 = Instant::now();
        let nudge_limit = (args.time_limit * 0.16).clamp(1.5, 3.5);
        let nudge_next = AtomicUsize::new(0);
        let nudge_win: Arc<Mutex<Option<(usize, Vec<GamePad>, String)>>> = Arc::new(Mutex::new(None));
        let nudge_found = Arc::new(AtomicBool::new(false));
        let nudge_best_prog: Arc<Mutex<Option<(f64, Vec<GamePad>, Vec<usize>, usize, Option<usize>)>>> =
            Arc::new(Mutex::new(None));

        // Pre-save checkpoint at every distinct nudge_frame's nearest bucket (or min_nf) for fast replay!
        let min_nf = nudge_frames.iter().copied().min().unwrap_or(0);
        // Save checkpoints every 64 frames from min_nf up to base_div_j so each job replays <= 64f before nudge!
        let mut ckpts: Vec<(usize, St, SaveState, u16)> = Vec::new();
        game.load_state(&start_save)?;
        let mut r_st = start_st.clone();
        let mut r_pb = 0u16;
        for (i, &p) in base_pads[..base_div_j].iter().enumerate() {
            if i == min_nf || (i > min_nf && (i - min_nf) % 64 == 0) {
                ckpts.push((i, r_st.clone(), game.save_state(), r_pb));
            }
            game.step_game(p)?;
            r_pb = p.button;
            r_st = read_state(&game, (i + 1) as u32, false);
        }
        if ckpts.is_empty() {
            ckpts.push((0, start_st.clone(), start_save.clone(), 0));
        }
        let screen_steps_past = 90usize;

        std::thread::scope(|sc| {
            for _ in 0..args.threads {
                let bundle = &bundle;
                let goal = &goal;
                let base_pads = &base_pads;
                let base_j2u = &base_j2u;
                let ckpts = &ckpts;
                let nudge_jobs = &nudge_jobs;
                let nudge_next = &nudge_next;
                let nudge_win = Arc::clone(&nudge_win);
                let nudge_found = Arc::clone(&nudge_found);
                let nudge_best_prog = Arc::clone(&nudge_best_prog);
                sc.spawn(move || {
                    let Ok(mut tmp_g) = game_gen.create_game() else { return };
                    let pd_nudge = PdConfig {
                        kp: 2.5,
                        kd: 0.8,
                        cap: 55.0,
                        max_dist: 120.0,
                        dlg_exit_shift: 0,
                        early_dlg_handoff: true,
                    };
                    loop {
                        if nudge_t0.elapsed().as_secs_f64() >= nudge_limit || nudge_found.load(Ordering::Relaxed) {
                            break;
                        }
                        let jidx = nudge_next.fetch_add(1, Ordering::Relaxed);
                        if jidx >= nudge_jobs.len() {
                            break;
                        }
                        let (nf, dur, dbtn, dsx, dsy) = nudge_jobs[jidx];
                        // Pick closest checkpoint <= nf
                        let (ck_f, ck_st, ck_sv, ck_pb) = ckpts
                            .iter()
                            .rev()
                            .find(|c| c.0 <= nf)
                            .unwrap_or(&ckpts[0]);
                        if tmp_g.load_state(ck_sv).is_err() {
                            continue;
                        }
                        let end_w = (nf + dur).min(base_pads.len());
                        let mut win = base_pads[*ck_f..end_w].to_vec();
                        for k in (nf - *ck_f)..(end_w - *ck_f) {
                            let p = &mut win[k];
                            p.button ^= dbtn;
                            p.stick_x = (p.stick_x as i16 + dsx).clamp(-127, 127) as i8;
                            p.stick_y = (p.stick_y as i16 + dsy).clamp(-127, 127) as i8;
                        }
                        let u_rejoin = base_j2u
                            .get(end_w.saturating_sub(1))
                            .copied()
                            .unwrap_or(end_w)
                            .min(bundle.us_inputs.len());
                        // Stage 1: Fast screen (just past base_div_j + 90f!)
                        let short_lim = (base_div_j + screen_steps_past).saturating_sub(*ck_f).max(win.len() + 30);
                        let Ok(scr) = run_traj_lockstep(
                            &mut tmp_g,
                            ck_st.clone(),
                            bundle,
                            goal,
                            u_rejoin,
                            &win,
                            pd_nudge,
                            *ck_pb,
                            short_lim,
                        ) else {
                            continue;
                        };
                        let promising = scr.passed
                            || scr.reached_new_area
                            || scr.matched_u_max > base_matched_u + 12
                            || (scr.first_dlg_stop_err.is_finite() && scr.first_dlg_stop_err < 12.0);
                        if !promising {
                            continue;
                        }
                        // Stage 2: Full rollout for promising micro-nudges!
                        let out = if scr.passed {
                            scr
                        } else {
                            if tmp_g.load_state(ck_sv).is_err() {
                                continue;
                            }
                            let Ok(full_o) = run_traj_lockstep(
                                &mut tmp_g,
                                ck_st.clone(),
                                bundle,
                                goal,
                                u_rejoin,
                                &win,
                                pd_nudge,
                                *ck_pb,
                                us_frames + 180 - (*ck_f).min(us_frames),
                            ) else {
                                continue;
                            };
                            full_o
                        };
                        if out.passed {
                            let total = *ck_f + out.jp_pads.len();
                            let mut g = nudge_win.lock().unwrap();
                            if g.as_ref().is_none_or(|b| total < b.0) {
                                let mut full = Vec::with_capacity(total);
                                full.extend_from_slice(&base_pads[..*ck_f]);
                                full.extend_from_slice(&out.jp_pads);
                                *g = Some((total, full, format!("micro_nudge_f{nf}_d{dur}_b{dbtn:#x}_s{dsx}_{dsy}")));
                            }
                            nudge_found.store(true, Ordering::Relaxed);
                        } else if out.matched_u_max > base_matched_u + 25 {
                            let sc = score_splice_outcome(&out, bundle, goal);
                            let mut gp = nudge_best_prog.lock().unwrap();
                            if gp.as_ref().is_none_or(|b| sc < b.0) {
                                let mut full = Vec::with_capacity(*ck_f + out.jp_pads.len());
                                full.extend_from_slice(&base_pads[..*ck_f]);
                                full.extend_from_slice(&out.jp_pads);
                                let mut full_j2u = Vec::with_capacity(*ck_f + out.jp_to_u.len());
                                full_j2u.extend_from_slice(&base_j2u[..*ck_f]);
                                full_j2u.extend_from_slice(&out.jp_to_u);
                                let new_div_j = out.first_div_j.map(|dj| *ck_f + dj);
                                *gp = Some((sc, full, full_j2u, out.matched_u_max, new_div_j));
                            }
                        }
                    }
                });
            }
        });

        if let Some((_, win_pads, method)) = nudge_win.lock().unwrap().take() {
            let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win_pads, &goal)?;
            if verified {
                let elapsed = t0.elapsed().as_secs_f64();
                let delta = win_pads.len() as isize - us_frames as isize;
                eprintln!(
                    "[splice] STAGE 0.7 MICRO-NUDGE INSTANT WIN ({method})! jp={}f vs us={}f (delta={}f) stars={:?} elapsed={:.2}s",
                    win_pads.len(),
                    us_frames,
                    delta,
                    goal.stars_gained_labels(&end_st),
                    elapsed
                );
                return write_splice_output(args, &bundle, savestate_path, &goal, &win_pads, &end_st, &method, elapsed);
            }
        }
        if let Some((_, npads, nj2u, nmatch, ndiv_j)) = nudge_best_prog.lock().unwrap().take() {
            eprintln!(
                "[splice] Stage 0.7 micro-nudge PROMOTED! matched_u {} -> {} (len={}f, new_div_j={:?})",
                base_matched_u, nmatch, npads.len(), ndiv_j
            );
            base_pads = npads;
            base_j2u = nj2u;
            let _ = nmatch;
            if let Some(dj) = ndiv_j {
                base_div_j = dj;
            }
        }
    }

    // -----------------------------------------------------------------------
    // Phase A: 14-Thread Native Rust Re-Converge Splice GA around t_div
    // -----------------------------------------------------------------------
    // Build EXACT (cj, u_cut) prefix checkpoints from base_pads using its recorded jp_to_u!
    let find_cj_for_u = |target_u: usize| -> usize {
        base_j2u
            .iter()
            .position(|&u| u >= target_u)
            .unwrap_or_else(|| target_u.min(base_pads.len()))
    };
    let mut cut_specs: Vec<(usize, usize, Vec<GamePad>, St, SaveState)> = Vec::new();
    let mut candidate_cuts: Vec<usize> = Vec::new();
    // Priority 1: Pre-ACT_READING_*_DIALOG cuts (EXACT fix for BUGFIX_DIALOG_TIME_STOP +1f slide in BoB S1, BoB 100c, WF S1!)
    for &ds in &bundle.act_dlg_starts_rel {
        if ds > 12 && ds <= t_div + 40 {
            candidate_cuts.push(find_cj_for_u(ds.saturating_sub(4)));
            candidate_cuts.push(find_cj_for_u(ds.saturating_sub(10)));
            candidate_cuts.push(find_cj_for_u(ds.saturating_sub(18)));
        }
    }
    // Priority 2: Cutscene unfreeze cuts (e.g. WF 100c rel=1276 right after Red Coin Star spawn cutscene!)
    for &uf in &bundle.cutscene_unfreezes_rel {
        if uf > 10 && uf <= t_div + 30 {
            candidate_cuts.push(find_cj_for_u(uf));
            candidate_cuts.push(find_cj_for_u(uf.saturating_sub(2)));
        }
    }
    // Priority 3: Right at & just before base_div_j (including 0 frames back for post-dialog/post-star-dance cuts like WF 100c @ 1392!)
    candidate_cuts.push(base_div_j);
    candidate_cuts.push(base_div_j.saturating_sub(6));
    candidate_cuts.push(base_div_j.saturating_sub(15));
    candidate_cuts.push(base_div_j.saturating_sub(30));
    if let Some(fdr) = bundle.first_diff_rel {
        candidate_cuts.push(find_cj_for_u(fdr.saturating_sub(6)));
        candidate_cuts.push(find_cj_for_u(fdr.saturating_sub(15)));
    }
    // Keep top 7 deduplicated cuts so every cut gets >= 1-2 dedicated threads!
    let mut dedup_cuts = Vec::new();
    for c in candidate_cuts {
        let c = c.min(base_pads.len());
        if !dedup_cuts.iter().any(|&x: &usize| x.abs_diff(c) <= 3) {
            dedup_cuts.push(c);
            if dedup_cuts.len() >= 7 {
                break;
            }
        }
    }
    let candidate_cuts = dedup_cuts;

    for &cj in &candidate_cuts {
        let cj = cj.min(base_pads.len());
        game.load_state(&start_save)?;
        let mut cst = start_st.clone();
        for (i, &p) in base_pads[..cj].iter().enumerate() {
            game.step_game(p)?;
            cst = read_state(&game, (i + 1) as u32, i + 1 == cj);
        }
        let u_exact = if cj == 0 {
            0
        } else {
            base_j2u
                .get(cj - 1)
                .copied()
                .unwrap_or(cj)
                .min(bundle.us_inputs.len())
        };
        cut_specs.push((cj, u_exact, base_pads[..cj].to_vec(), cst, game.save_state()));
    }

    let s0_has_spawned_star = best_s0.saw_spawned_star
        || (bundle.needs_red_coins
            && (best_s0.max_red_coins >= 8
                || pure_out.max_red_coins >= 8
                || (best_s0.end_st.save_flags & 0x0E) != (goal.start_save_flags & 0x0E)))
        || best_s0.end_st.objects().iter().any(|o| {
            o.bhv_name().contains("Spawned")
                || o.bhv_name() == "bhvStarSpawnCoordinates"
                || o.bhv_name() == "bhvBowserKey"
        });
    let phase_a_limit = if s0_has_spawned_star {
        (args.time_limit * 0.25).clamp(2.5, 5.0)
    } else {
        (args.time_limit * 0.55).clamp(4.0, 14.0)
    };
    let phase_a_t0 = Instant::now();
    let solved_flag = Arc::new(AtomicBool::new(false));
    let solved_ms = Arc::new(AtomicUsize::new(0));
    let best_pass: Arc<Mutex<Option<(usize, Vec<GamePad>, String)>>> = Arc::new(Mutex::new(None));
    let best_progress: Arc<Mutex<Option<(f64, Vec<GamePad>, St)>>> = Arc::new(Mutex::new(None));

    std::thread::scope(|sc| {
        for tid in 0..args.threads {
            let cut_specs = &cut_specs;
            let bundle = &bundle;
            let goal = &goal;
            let solved_flag = Arc::clone(&solved_flag);
            let solved_ms = Arc::clone(&solved_ms);
            let best_pass = Arc::clone(&best_pass);
            let best_progress = Arc::clone(&best_progress);
            sc.spawn(move || {
                if cut_specs.is_empty() {
                    return;
                }
                let Ok(mut base_g) = game_gen.create_game() else { return };
                let Ok(mut tmp_g) = game_gen.create_game() else { return };
                let mut rng = SmallRng::seed_from_u64(
                    0x517C_C1B7_2722_0A95u64 ^ ((tid as u64 + 1) * 0x2545_F491_4F6C_DD1Du64),
                );

                let (cj, u_cut, ref pref_pads, ref cut_st, ref cut_save) =
                    cut_specs[tid % cut_specs.len()];
                if base_g.load_state(cut_save).is_err() {
                    return;
                }
                let prev_b0 = pref_pads.last().map(|p| p.button).unwrap_or(0);

                // Window size and PD suffix config vary across the 14 threads!
                let win_len = [24usize, 36, 48, 64, 80, 30, 44][tid % 7];
                let early_handoff = tid % 2 == 0;
                let pd_suffix = match tid % 4 {
                    0 => PdConfig { early_dlg_handoff: early_handoff, ..PdConfig::NONE },
                    1 => PdConfig { kp: 2.5, kd: 0.8, cap: 55.0, max_dist: 120.0, dlg_exit_shift: 0, early_dlg_handoff: early_handoff },
                    2 => PdConfig { kp: 4.5, kd: 1.4, cap: 95.0, max_dist: 180.0, dlg_exit_shift: 0, early_dlg_handoff: early_handoff },
                    _ => PdConfig { kp: 3.0, kd: 1.0, cap: 70.0, max_dist: 140.0, dlg_exit_shift: if tid % 2 == 0 { -1 } else { 1 }, early_dlg_handoff: early_handoff },
                };

                let u_end = (u_cut + win_len).min(bundle.us_inputs.len());
                let seed_win = bundle.us_inputs[u_cut..u_end].to_vec();

                // Each individual is (window_pads, u_rejoin_shift)
                let pop_size = 16usize;
                let mut pop: Vec<(f64, Vec<GamePad>, i32)> = Vec::with_capacity(pop_size);
                for k in 0..pop_size {
                    let shift: i32 = match k {
                        0 => 0,
                        1 => -1,
                        2 => 1,
                        3 => -2,
                        4 => 2,
                        _ => rng.random_range(-6i32..=6i32),
                    };
                    let w = if k == 0 {
                        seed_win.clone()
                    } else {
                        mutate_pads(&seed_win, &mut rng, 0.22, 42.0)
                    };
                    pop.push((f64::INFINITY, w, shift));
                }

                while phase_a_t0.elapsed().as_secs_f64() < phase_a_limit {
                    if solved_flag.load(Ordering::Relaxed) {
                        let sm = solved_ms.load(Ordering::Relaxed) as u128;
                        if sm > 0 && phase_a_t0.elapsed().as_millis().saturating_sub(sm) > 1500 {
                            break;
                        }
                    }

                    for item in &mut pop {
                        if tmp_g.sync_from(&base_g).is_err() {
                            continue;
                        }
                        let u_rejoin = ((u_cut as isize + item.1.len() as isize + item.2 as isize)
                            .clamp(u_cut as isize, bundle.us_inputs.len() as isize)) as usize;
                        if let Ok(out) = run_traj_lockstep(
                            &mut tmp_g,
                            cut_st.clone(),
                            bundle,
                            goal,
                            u_rejoin,
                            &item.1,
                            pd_suffix,
                            prev_b0,
                            us_frames + 220 - cj.min(us_frames),
                        ) {
                            let sc = score_splice_outcome(&out, bundle, goal);
                            item.0 = sc;
                            if out.passed {
                                let total = pref_pads.len() + out.jp_pads.len();
                                let mut g = best_pass.lock().unwrap();
                                if g.as_ref().is_none_or(|b| total < b.0) {
                                    let mut full = Vec::with_capacity(total);
                                    full.extend_from_slice(pref_pads);
                                    full.extend_from_slice(&out.jp_pads);
                                    *g = Some((total, full, format!("phase_a_ga_cut{cj}_w{win_len}")));
                                }
                                if !solved_flag.swap(true, Ordering::Relaxed) {
                                    solved_ms.store(
                                        phase_a_t0.elapsed().as_millis() as usize,
                                        Ordering::Relaxed,
                                    );
                                }
                            } else {
                                let mut gp = best_progress.lock().unwrap();
                                if gp.as_ref().is_none_or(|b| sc < b.0) {
                                    let mut full = Vec::with_capacity(pref_pads.len() + out.jp_pads.len());
                                    full.extend_from_slice(pref_pads);
                                    full.extend_from_slice(&out.jp_pads);
                                    *gp = Some((sc, full, out.end_st));
                                }
                            }
                        }
                    }

                    pop.sort_by(|a, b| a.0.total_cmp(&b.0));
                    let elites = 4.min(pop.len());
                    for i in elites..pop.len() {
                        let p = &pop[rng.random_range(0..elites)];
                        let sigma = if p.0 < -10000.0 { 22.0 } else { 48.0 };
                        let mut child_w = mutate_pads(&p.1, &mut rng, 0.18, sigma);
                        if child_w.len() > win_len + 24 {
                            child_w.truncate(win_len + 24);
                        }
                        let child_sh = if rng.random_bool(0.3) {
                            (p.2 + rng.random_range(-2i32..=2i32)).clamp(-12, 12)
                        } else {
                            p.2
                        };
                        pop[i] = (f64::INFINITY, child_w, child_sh);
                    }
                }
            });
        }
    });

    if let Some((_, win_pads, method)) = best_pass.lock().unwrap().take() {
        let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win_pads, &goal)?;
        if verified {
            let elapsed = t0.elapsed().as_secs_f64();
            let delta = win_pads.len() as isize - us_frames as isize;
            eprintln!(
                "[splice] PHASE A SOLVED ({method})! jp={}f vs us={}f (delta={}f) stars={:?} elapsed={:.2}s",
                win_pads.len(),
                us_frames,
                delta,
                goal.stars_gained_labels(&end_st),
                elapsed
            );
            return write_splice_output(args, &bundle, savestate_path, &goal, &win_pads, &end_st, &method, elapsed);
        }
    }

    // -----------------------------------------------------------------------
    // Phase B: Objective-Guided Finish (obrrt_objectives + Worker::attempt_full + live star chase)
    // -----------------------------------------------------------------------
    let rem_time = (args.time_limit - t0.elapsed().as_secs_f64()).max(6.0);
    eprintln!(
        "[splice] Phase A did not finish full visit; launching Phase B (objective-guided finish, {:.1}s left)...",
        rem_time
    );

    // Find the best checkpoint along the best progress trajectory where either:
    // (a) a star/key JUST spawned in live JP RAM (e.g., Tuxie's Mother JP star at (3500,-4300,4650)!), OR
    // (b) Mario is right before divergence / post-dialog with highest progress!
    let best_traj_pads = best_progress
        .lock()
        .unwrap()
        .as_ref()
        .map(|x| x.1.clone())
        .unwrap_or_else(|| best_s0.jp_pads.clone());

    let mut phase_b_candidates: Vec<(String, Vec<GamePad>, St, SaveState, Option<usize>)> = Vec::new();
    // Scan best_traj_pads AND pure_out.jp_pads to find:
    // (1) first frame where a live star/key is spawned & Mario is controllable,
    // (2) JP cap-switch TIME_STOP_ENABLED with rc >= 8 (V40 CotMC!),
    // (3) post-dialog checkpoint!
    let us_rc8_u = bundle.us_traj.iter().position(|t| t.red_coins >= 8).unwrap_or(usize::MAX);
    let mut scan_sources: Vec<(&[GamePad], &[usize])> = vec![(&best_traj_pads, &[])];
    scan_sources.push((&best_s0.jp_pads, &best_s0.jp_to_u));
    if pure_out.jp_pads != best_s0.jp_pads {
        scan_sources.push((&pure_out.jp_pads, &pure_out.jp_to_u));
    }
    let mut star_spawn_ckpt: Option<(usize, Vec<GamePad>, St, SaveState, Option<usize>)> = None;
    let mut rc8_ts_ckpt: Option<(usize, Vec<GamePad>, St, SaveState, Option<usize>)> = None;
    let mut post_dlg_ckpt: Option<(usize, Vec<GamePad>, St, SaveState, Option<usize>)> = None;
    let mut post_star_ckpt: Option<(usize, Vec<GamePad>, St, SaveState, Option<usize>)> = None;
    for (src_pads, src_j2u) in scan_sources {
        game.load_state(&start_save)?;
        let mut was_in_dlg = false;
        for (i, &p) in src_pads.iter().enumerate() {
            game.step_game(p)?;
            let check_objs = (i % 4 == 0) || (was_in_dlg && i % 2 == 0);
            let st = read_state(&game, (i + 1) as u32, check_objs);
            let u_here = src_j2u.get(i).copied().unwrap_or(i);
            let cap_sw_done = (st.save_flags & 0x0E) != (goal.start_save_flags & 0x0E);
            if st.stars > start_st.stars && st.controllable() {
                if post_star_ckpt.as_ref().is_none_or(|b| st.stars > b.2.stars) {
                    let st_full = read_state(&game, (i + 1) as u32, true);
                    post_star_ckpt = Some((i + 1, src_pads[..=i].to_vec(), st_full, game.save_state(), Some(u_here)));
                }
            }
            if rc8_ts_ckpt.is_none()
                && (goal.req_sf_mask & 0x0E) != 0
                && bundle.needs_red_coins
                && (st.red_coins >= 8 || (cap_sw_done && u_here >= us_rc8_u))
                && (read_time_stop(&game) & 0x02) != 0
                && st.controllable()
            {
                let st_full = read_state(&game, (i + 1) as u32, true);
                rc8_ts_ckpt = Some((i + 1, src_pads[..=i].to_vec(), st_full, game.save_state(), Some(u_here)));
            }
            if st.in_dialog() || is_dialog_act(st.action) {
                was_in_dlg = true;
            } else if was_in_dlg && st.controllable() {
                was_in_dlg = false;
                let st_full = read_state(&game, (i + 1) as u32, true);
                // Keep the LATEST post-dialog checkpoint with >= stars collected!
                let replace_dlg = post_dlg_ckpt
                    .as_ref()
                    .is_none_or(|b| st_full.stars >= b.2.stars && (i + 1) >= b.0);
                if replace_dlg {
                    post_dlg_ckpt = Some((i + 1, src_pads[..=i].to_vec(), st_full.clone(), game.save_state(), Some(u_here)));
                }
                if star_spawn_ckpt.is_none()
                    && st_full.objects().iter().any(|o| {
                        is_star_or_key_obj(o)
                            && (o.bhv_name().contains("Spawned")
                                || o.bhv_name() == "bhvStarSpawnCoordinates"
                                || o.bhv_name() == "bhvBowserKey")
                    })
                {
                    star_spawn_ckpt = Some((i + 1, src_pads[..=i].to_vec(), st_full, game.save_state(), Some(u_here)));
                }
            }
            if star_spawn_ckpt.is_none() && check_objs && st.controllable() {
                if st.objects().iter().any(|o| {
                    o.bhv_name().contains("Spawned")
                        || o.bhv_name() == "bhvStarSpawnCoordinates"
                        || o.bhv_name() == "bhvBowserKey"
                }) {
                    let st_full = read_state(&game, (i + 1) as u32, true);
                    star_spawn_ckpt = Some((i + 1, src_pads[..=i].to_vec(), st_full, game.save_state(), Some(u_here)));
                }
            }
        }
    }
    if let Some((idx, pref, st_c, sv_c)) = early_cap_sw_ckpt {
        // When early dry-ledge cap-switch clear succeeded (ts=0), give it the FULL Phase B budget!
        phase_b_candidates.push((format!("early_cap_sw@{idx}"), pref, st_c, sv_c, None));
    } else {
        if let Some((idx, pref, st_c, sv_c, uh)) = post_star_ckpt {
            phase_b_candidates.push((format!("post_star@{idx}"), pref, st_c, sv_c, uh));
        }
        if let Some((idx, pref, st_c, sv_c, uh)) = rc8_ts_ckpt {
            phase_b_candidates.push((format!("rc8_timestop@{idx}"), pref, st_c, sv_c, uh));
        }
        if let Some((idx, pref, st_c, sv_c, uh)) = post_dlg_ckpt {
            phase_b_candidates.push((format!("post_dlg@{idx}"), pref, st_c, sv_c, uh));
        }
        if let Some((cj, u_ex, pref, cst, csave)) = cut_specs.first() {
            phase_b_candidates.push((
                format!("div_cut@{cj}"),
                pref.clone(),
                cst.clone(),
                csave.clone(),
                Some(*u_ex),
            ));
        }
        if let Some((idx, pref, st_c, sv_c, uh)) = star_spawn_ckpt {
            phase_b_candidates.push((format!("star_spawn@{idx}"), pref, st_c, sv_c, uh));
        }
        // Prioritize checkpoints that ALREADY collected more of our required stars!
        let req_done_cnt = |s: &St| -> usize {
            goal.req_course_bits
                .iter()
                .filter(|&&(c, b)| s.has_star(c, b))
                .count()
        };
        phase_b_candidates.sort_by(|a, b| req_done_cnt(&b.2).cmp(&req_done_cnt(&a.2)));
        // Deduplicate checkpoints within 12 frames of each other
        let mut dedup_pb: Vec<(String, Vec<GamePad>, St, SaveState, Option<usize>)> = Vec::new();
        for c in phase_b_candidates {
            if !dedup_pb.iter().any(|x| x.1.len().abs_diff(c.1.len()) <= 12) {
                dedup_pb.push(c);
            }
        }
        phase_b_candidates = dedup_pb;
    }

    let per_cand = (rem_time / phase_b_candidates.len().max(1) as f64).max(3.0);
    for (lbl, pref, cst, csave, uh) in phase_b_candidates {
        eprintln!("[splice:phaseB] Trying checkpoint {lbl} (L{} A{} stars={} pos=({:.0},{:.0},{:.0}) u={:?})", cst.level, cst.area, cst.stars, cst.pos[0], cst.pos[1], cst.pos[2], uh);
        if let Some((win_pads, method)) = run_phase_b_objective_finish(
            game_gen,
            &pref,
            &csave,
            &cst,
            &bundle,
            &goal,
            uh,
            args.threads,
            per_cand,
        )? {
            let (verified, end_st) = verify_fresh(game_gen, savestate_path, &win_pads, &goal)?;
            if verified {
                let elapsed = t0.elapsed().as_secs_f64();
                let delta = win_pads.len() as isize - us_frames as isize;
                eprintln!(
                    "[splice] PHASE B SOLVED ({lbl}/{method})! jp={}f vs us={}f (delta={}f) stars={:?} elapsed={:.2}s",
                    win_pads.len(),
                    us_frames,
                    delta,
                    goal.stars_gained_labels(&end_st),
                    elapsed
                );
                return write_splice_output(
                    args,
                    &bundle,
                    savestate_path,
                    &goal,
                    &win_pads,
                    &end_st,
                    &format!("{lbl}_{method}"),
                    elapsed,
                );
            }
        }
    }

    let elapsed = t0.elapsed().as_secs_f64();
    let out_val = json!({
        "ok": false,
        "mode": "splice",
        "visit_idx": bundle.visit_idx,
        "level_name": bundle.level_name,
        "savestate": savestate_path,
        "us_frames": us_frames,
        "elapsed_sec": (elapsed * 100.0).round() / 100.0,
    });
    if let Some(ref out_path) = args.out {
        write_result_json(out_path, &out_val)?;
    }
    bail!("[splice] V{:03} {} did not converge within {:.1}s", bundle.visit_idx, bundle.level_name, elapsed)
}

fn write_splice_output(
    args: &Args,
    bundle: &RepairBundle,
    savestate_path: &str,
    goal: &VisitGoal,
    pads: &[GamePad],
    end_st: &St,
    method: &str,
    elapsed: f64,
) -> Result<()> {
    let us_frames = bundle.us_inputs.len();
    let jp_frames = pads.len();
    let delta = jp_frames as isize - us_frames as isize;
    let out_val = json!({
        "ok": true,
        "mode": "splice",
        "visit_idx": bundle.visit_idx,
        "level": bundle.level,
        "level_name": bundle.level_name,
        "savestate": savestate_path,
        "method": method,
        "jp_frames": jp_frames,
        "us_frames": us_frames,
        "delta": delta,
        "stars_gained": goal.stars_gained_labels(end_st),
        "save_flags_gained": format!("{:#x}", goal.save_flags_gained(end_st)),
        "end_level": end_st.level,
        "end_area": end_st.area,
        "expected_next_area": goal.expected_next_area,
        "lives_delta": end_st.lives as i32 - goal.start_lives as i32,
        "end_pos": end_st.pos,
        "elapsed_sec": (elapsed * 100.0).round() / 100.0,
        "pads": pads.iter().map(|&p| pad_to_json(p)).collect::<Vec<_>>(),
    });
    if let Some(ref out_path) = args.out {
        write_result_json(out_path, &out_val)?;
        eprintln!("[splice] Wrote verified JSON to {out_path}");
    } else {
        println!("{}", serde_json::to_string(&out_val)?);
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Entry Point
// ---------------------------------------------------------------------------

fn main() -> Result<()> {
    let args = parse_args()?;
    let game_gen = obrrt_core::version::generator(&args.rom)
        .with_context(|| format!("loading ROM {}", args.rom))?;
    if obrrt_core::version::current() != Version::Jp {
        bail!(
            "jp_visit_opt requires a JP ROM (got {} from {})",
            obrrt_core::version::current(),
            args.rom
        );
    }
    match args.mode.as_str() {
        "jrb-s5" => run_mode_jrb_s5(&game_gen, &args),
        "star-collect" => run_mode_star_collect(&game_gen, &args),
        "splice" => run_mode_splice(&game_gen, &args),
        other => bail!("unknown --mode {other:?} (expected jrb-s5 | star-collect | splice)"),
    }
}
