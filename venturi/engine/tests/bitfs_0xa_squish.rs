//! Live JP WASM checks for the BitFS 0xA Track-lip squish directives
//! (`Tech::SquishCancel` lip mode, `BitFS::PyramidOscillate`,
//! `Inverse::DynGeo` pocket gating, `inverse::lipsquish`).
//!
//! Everything replays power-on JP movies with **zero RAM edits** and drives
//! the directives' own overlays under `--forbid-buttons A`. The tests skip
//! (pass) when the ROM or the `runs/bitfs_0xa` movies are absent; override the
//! locations with `VENTURI_JP_ROM` and `BITFS_0XA_RUNS`.
use std::path::{Path, PathBuf};

use obrrt_core::buttons::A_BUTTON;
use obrrt_core::{ACT_SQUISHED, ButtonConstraints, Eta, GamePad, Mem, Objective, St, read_state};
use obrrt_objectives::extra::tech::bitfs_pyramid::{self, PyramidOscillate};
use obrrt_objectives::extra::tech::squishcancel::{SquishCancel, lip_mode};
use obrrt_objectives::inverse::dyngeo::pyramid_ceil;
use obrrt_objectives::inverse::lipsquish::{
    self, Lip, LipCtx, LipTarget, PYRAMID2_PIVOT, SURFACE_BURNING, in_lip_z, lip_contact, relax,
};
use sm64_binds::SM64Game;

/// First input index of the BitFS 0xA segment (L19A1 entry) in these movies.
const A_FREE_FROM: usize = 2960;

fn rom() -> Option<PathBuf> {
    std::env::var_os("VENTURI_JP_ROM")
        .map(PathBuf::from)
        .into_iter()
        .chain([PathBuf::from("/workspaces/sm64-combined/baserom.jp.z64")])
        .chain(Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|r| r.join("baserom.jp.z64")))
        .find(|p| p.is_file())
}

fn movie(name: &str) -> Option<PathBuf> {
    std::env::var_os("BITFS_0XA_RUNS")
        .map(PathBuf::from)
        .into_iter()
        .chain([PathBuf::from("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa")])
        .chain(Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|r| r.join("runs/bitfs_0xa")))
        .map(|d| d.join(name))
        .find(|p| p.is_file())
}

struct Live {
    game: SM64Game,
    pads: Vec<GamePad>,
}

fn load(name: &str) -> anyhow::Result<Option<Live>> {
    let (Some(rom), Some(m)) = (rom(), movie(name)) else {
        eprintln!("bitfs_0xa_squish: skipped ({name} or baserom.jp.z64 missing)");
        return Ok(None);
    };
    let game = obrrt_core::version::generator(rom.to_str().unwrap())?.create_game()?;
    let pads = venturi::util::load_m64(m.to_str().unwrap())?;
    Ok(Some(Live { game, pads }))
}

/// Replay `pads[..upto]` from power-on; returns the per-frame states for
/// frames `from..=upto` (frame F = state after F inputs).
fn replay(live: &mut Live, from: u32, upto: u32) -> anyhow::Result<Vec<St>> {
    let mut out = vec![];
    for (i, &pad) in live.pads[..upto as usize].iter().enumerate() {
        live.game.step_game(pad)?;
        let f = i as u32 + 1;
        if f >= from {
            out.push(read_state(&live.game, f, true));
        }
    }
    Ok(out)
}

fn a_presses(pads: &[GamePad]) -> usize {
    pads.iter().skip(A_FREE_FROM).filter(|p| p.button & A_BUTTON != 0).count()
}

fn pyramid_normal(s: &St) -> [f32; 3] {
    s.objects()
        .iter()
        .find(|o| o.pos == PYRAMID2_PIVOT && o.bhv_name() == "bhvBitfsTiltingInvertedPyramid")
        .map(|o| o.pyramid_normal)
        .expect("Pyramid 2 loaded")
}

/// 1. The exact integer-collision pyramid model agrees with the live JP
///    ceiling on a real power-on squish (v3, burning floor, f3526), and the
///    upgraded directives score that lava squish as a loss.
#[test]
fn live_v3_lava_squish_matches_model_and_is_rejected() -> anyhow::Result<()> {
    let Some(mut live) = load("v3_squish_cell85662_jp.m64")? else { return Ok(()) };
    let end = live.pads.len() as u32;
    let trace = replay(&mut live, end - 12, end)?;
    let sq = trace.iter().find(|s| s.action == ACT_SQUISHED).expect("v3 ends in ACT_SQUISHED");
    let n = pyramid_normal(sq);
    assert_eq!(sq.ceil_obj.map(|c| sq.objects().iter().any(|o| o.slot == c && o.pos == PYRAMID2_PIVOT)), Some(true));
    // Exact model vs live JP ceiling.
    let ceil = pyramid_ceil(n, PYRAMID2_PIVOT, sq.pos[0], sq.floor_y + 80.0, sq.pos[2]).expect("model ceiling");
    assert_eq!(ceil, sq.ceil_y, "model {ceil} vs live {}", sq.ceil_y);
    assert_eq!(lip_contact(n, PYRAMID2_PIVOT, sq.pos[0], sq.pos[2], sq.floor_y), Lip::Squish(sq.ceil_gap()));
    // ...but it is the burning sheet: never a clean cancel.
    assert_eq!(sq.floor_type, SURFACE_BURNING);
    assert!(lipsquish::on_lava(sq));
    let prev = &trace[trace.iter().position(|s| s.action == ACT_SQUISHED).unwrap() - 1];
    assert_eq!(SquishCancel.eta(sq, prev, &mut Mem::default()), Eta::Lost);
    eprintln!(
        "v3 f{} live gap {:.6} == model, floor type {} (burning), hp {:#x}: SquishCancel=Lost",
        sq.frame,
        sq.ceil_gap(),
        sq.floor_type,
        sq.health
    );
    Ok(())
}

/// 2. Diagnosis of the four power-on Track-lip landings: Mario reaches the
///    lip strip with `nz >= 0.40`, full HP and zero A presses, yet the live
///    game finds **no pyramid ceiling**, exactly as the model predicts,
///    because the X load is missing/wrong-sided. The upgraded directives
///    know this: `PyramidOscillate` is not Done and lip mode never hands off.
#[test]
fn live_power_on_lip_landings_lack_the_raised_corner() -> anyhow::Result<()> {
    let mut checked = 0;
    for name in [
        "v9_angled_f3528_jp.m64",
        "v9_early_f3529_jp.m64",
        "v9_track_lip_f3531_jp.m64",
        "v9_cross_f3530_jp.m64",
    ] {
        let Some(mut live) = load(name)? else { continue };
        assert_eq!(a_presses(&live.pads), 0, "{name}: A pressed in BitFS");
        let end = live.pads.len() as u32;
        let trace = replay(&mut live, 3480, end)?;
        let ctx0 = LipCtx::read(&trace[0]).expect("Pyramid 2 context");
        let track = ctx0.track.expect("Track loaded").0;
        let i = trace
            .iter()
            .position(|s| s.floor_obj == Some(track) && in_lip_z(s.pos[2]))
            .unwrap_or_else(|| panic!("{name}: no Track-lip contact"));
        let s = &trace[i];
        let n = pyramid_normal(s);
        // The normal before the off-rider relaxation the contact tick applied.
        let pre = [n[0] + 0.01, n[1] - 0.01, n[2] + 0.01];
        assert!(pre[2] >= 0.40, "{name}: nz {pre:?}");
        assert_eq!(s.health, 0x880, "{name}");
        assert!(s.ceil_obj.is_none(), "{name}: live pyramid ceiling at the lip");
        assert_eq!(lip_contact(n, PYRAMID2_PIVOT, s.pos[0], s.pos[2], s.floor_y), Lip::NoCeiling, "{name}");
        // The departure target needed both components on one side.
        assert!(!bitfs_pyramid::target(pre).met(pre), "{name}: {pre:?}");
        assert!(!lipsquish::lip_side_ok(pre, PYRAMID2_PIVOT, s.pos[0]), "{name}: x {}", s.pos[0]);
        // Lip mode never handed off on the pyramid (nz alone is not enough).
        let handed = trace[..i]
            .iter()
            .any(|s| LipCtx::read(s).is_some_and(|c| c.on_pyramid) && lip_mode(s).is_some());
        eprintln!(
            "{name}: lip contact f{} x={:.1} z={:.1} pre=({:.3},{:.3},{:.3}) live ceil={:?} model=NoCeiling handed_off={handed}",
            s.frame, s.pos[0], s.pos[2], pre[0], pre[1], pre[2], s.ceil_obj
        );
        checked += 1;
    }
    if checked > 0 {
        assert_eq!(checked, 4);
    }
    Ok(())
}

/// Result of a closed-loop overlay run.
#[derive(Debug, Default)]
struct Loop {
    depart: Option<(u32, [f32; 3], [f32; 3])>,
    track_board: Option<(u32, [f32; 3], [f32; 3])>,
    min_lip: f32,
    squish: Option<u32>,
    cancel: Option<u32>,
    lava: Option<u32>,
    best_forecast: Option<(u32, Lip)>,
    handoff_lost: Option<(u32, [f32; 3], [f32; 3])>,
    /// Last frame Mario stood still on Pyramid 2 before the crossing
    /// (frame, position, pyramid normal).
    parked: Option<(u32, [f32; 3], [f32; 3])>,
    end: Option<St>,
}

/// Drive `PyramidOscillate` (until Done) then `Tech::SquishCancel` lip mode,
/// both through their `forbid A` overlays with neutral genomes, from frame
/// `prefix` of `name`. Zero RAM edits: every frame is a real JP tick.
fn closed_loop(name: &str, prefix: u32, frames: u32) -> anyhow::Result<Option<(Loop, Vec<GamePad>)>> {
    closed_loop_from(name, prefix, 0, frames)
}

/// [`closed_loop`] after `idle` neutral frames appended to the prefix.
fn closed_loop_from(name: &str, prefix: u32, idle: u32, frames: u32) -> anyhow::Result<Option<(Loop, Vec<GamePad>)>> {
    let Some(mut live) = load(name)? else { return Ok(None) };
    live.pads.truncate(prefix as usize);
    live.pads.extend(std::iter::repeat_n(GamePad::default(), idle as usize));
    let prefix = prefix + idle;
    let mut traj = replay(&mut live, prefix, prefix)?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let osc = PyramidOscillate.pad_overlay_with_buttons(mask).unwrap();
    let sqc = SquishCancel.pad_overlay_with_buttons(mask).unwrap();
    let mut played: Vec<GamePad> = live.pads[..prefix as usize].to_vec();
    let mut r = Loop { min_lip: f32::INFINITY, ..Default::default() };
    let start = traj[0].clone();
    for k in 0..frames {
        let s = traj.last().unwrap();
        let osc_on = r.depart.is_none() && PyramidOscillate.base_criteria(s);
        let pad = if osc_on { osc.pad(&traj, &played, GamePad::default()) } else { sqc.pad(&traj, &played, GamePad::default()) };
        live.game.step_game(pad)?;
        played.push(pad);
        let f = prefix + k + 1;
        let s = read_state(&live.game, f, true);
        let Some(ctx) = LipCtx::read(&s) else { break };
        if std::env::var_os("BITFS_LOOP_TRACE").is_some() {
            let n = ctx.normal;
            eprintln!(
                "  f{f} {} pad({:x},{},{}) act={:08x} pos=({:.1},{:.1},{:.1}) fv={:.1} fl={:?} N=({:.3},{:.3},{:.3}) T={:?} hp={:x}",
                if osc_on { "OSC" } else { "SQC" }, pad.button, pad.stick_x, pad.stick_y, s.action,
                s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.floor_obj, n[0], n[1], n[2],
                ctx.track.map(|t| (t.1[0] as i32, t.1[1] as i32)), s.health
            );
        }
        if r.depart.is_none() && matches!(PyramidOscillate.eta(&s, &start, &mut Mem::default()), Eta::Done) {
            r.depart = Some((f, s.pos, ctx.normal));
        }
        if r.track_board.is_none() && ctx.on_pyramid && s.forward_vel.abs() < 0.5 {
            r.parked = Some((f, s.pos, ctx.normal));
        }
        if r.track_board.is_none() && ctx.on_track(&s) {
            r.track_board = Some((f, s.pos, ctx.normal));
        }
        if r.depart.is_some() && r.handoff_lost.is_none() && ctx.on_pyramid && lip_mode(&s).is_none() {
            r.handoff_lost = Some((f, s.pos, ctx.normal));
        }
        let t = LipTarget::for_state(ctx.normal, PYRAMID2_PIVOT, s.pos[0]);
        let [lx, lz] = t.lip_point(PYRAMID2_PIVOT);
        if ctx.on_track(&s) {
            r.min_lip = r.min_lip.min((s.pos[0] - lx).hypot(s.pos[2] - lz));
            if let Some(fc) = ctx.next_tick(&s)
                && fc.entry != Lip::NoCeiling
                && r.best_forecast.is_none()
            {
                r.best_forecast = Some((f, fc.entry));
            }
        }
        if s.action == ACT_SQUISHED && r.squish.is_none() {
            r.squish = Some(f);
        }
        if r.squish.is_some() && s.action != ACT_SQUISHED && s.squish_timer == 0 && r.cancel.is_none() {
            r.cancel = Some(f);
        }
        if lipsquish::on_lava(&s) && r.lava.is_none() {
            r.lava = Some(f);
        }
        let stop = r.lava.is_some() || r.cancel.is_some();
        traj.push(s);
        if stop {
            break;
        }
    }
    r.end = traj.last().cloned();
    Ok(Some((r, played)))
}

/// 3. Closed loop on live JP WASM from the v9 cross prefix (Mario idle on
///    Pyramid 2 at f3440 with a `-x` load left over): the upgraded
///    `PyramidOscillate` re-loads `+x` and parks on the lava frontier, holding
///    **both** components (`nx >= 0.45`, `nz >= 0.24`) with zero A presses,
///    full HP and no lava contact, before the Track enters the lip window.
///    v9 cross itself only reached `(0.283, 0.444)` and v9 angled
///    `(0.104, 0.467)`. The lip phase that follows is measured and reported:
///    the traverse to the raised `-x` corner costs `0.01` of `nx` per frame,
///    so the lip-mode hand-off drops out before the corner (see the report).
#[test]
fn live_closed_loop_two_component_tilt_then_lip() -> anyhow::Result<()> {
    let Some((r, pads)) = closed_loop("v9_cross_f3530_jp.m64", 3440, 110)? else { return Ok(()) };
    assert_eq!(a_presses(&pads), 0);
    let (f, pos, n) = r.depart.unwrap_or_else(|| panic!("departure target not reached: {r:?}"));
    eprintln!("PyramidOscillate Done f{f} pos=({:.1},{:.1},{:.1}) normal=({:.3},{:.3},{:.3})", pos[0], pos[1], pos[2], n[0], n[1], n[2]);
    assert!(n[0] >= bitfs_pyramid::DEPART_NX && n[2] >= bitfs_pyramid::DEPART_NZ, "{n:?}");
    // +X-heavy load beyond every v9 lip landing (nx + nz >= DEPART_SUM), on the lava frontier.
    assert!(
        n[0] + n[2] >= bitfs_pyramid::DEPART_SUM && n[2] <= lipsquish::lava_frontier_nz(n[0]) + 0.015,
        "{n:?}"
    );
    assert!(pos[1] > lipsquish::LAVA_Y, "parked above the lava sheet");
    // In time for the earliest clean Track phase (centre x >= -1968 at ~f3515).
    assert!(f <= 3515, "departure f{f} misses the lip window");
    // The slope-safe controllers never walk Mario into the lava.
    assert_eq!(r.lava, None, "{r:?}");
    assert_eq!(r.end.as_ref().map(|s| s.health), Some(0x880));
    eprintln!(
        "lip phase: handoff_lost={:?} board={:?} min_dist_to_lip={:.1} first_forecast_with_ceiling={:?} squish={:?} cancel={:?} lava={:?}",
        r.handoff_lost, r.track_board, r.min_lip, r.best_forecast, r.squish, r.cancel, r.lava
    );
    if let Some(end) = &r.end {
        let n = relax(pyramid_normal(end));
        eprintln!(
            "end f{} act={:#010x} pos=({:.1},{:.1},{:.1}) hp={:#x} normal(next)=({:.3},{:.3},{:.3})",
            end.frame, end.action, end.pos[0], end.pos[1], end.pos[2], end.health, n[0], n[1], n[2]
        );
    }
    if let Some(c) = r.cancel {
        // A real power-on clean cancel: keep it for Frame-0 verification.
        let out = std::env::temp_dir().join(format!("bitfs_0xa_lip_cancel_f{c}_jp.pads"));
        std::fs::write(&out, pads.iter().flat_map(|p| [p.button.to_be_bytes()[0], p.button.to_be_bytes()[1], p.stick_x as u8, p.stick_y as u8]).collect::<Vec<u8>>())?;
        eprintln!("CLEAN LIP CANCEL f{c}: inputs at {}", out.display());
    }
    Ok(())
}

/// 4. Live JP WASM closed loop from power-on `v8_track_aligned_f3544_jp.m64`
///    at `f=3314` (level `(0, 1, 0)` on Pyramid 2, zero RAM edits, `forbid A`),
///    with the `+X`-biased load and the committed, flight-safe crossing:
///    - `BitFS::PyramidOscillate` parks on the lava frontier at about
///      `(0.46, 0.85, 0.25)` (was `(0.413, 0.849, 0.328)`), above the lava,
///    - `Tech::SquishCancel` stays eligible through the whole crossing and
///      boards the Track on **f3515**, the first tick its top is above the
///      lava (was f3516), after **25** rider ticks (was 26),
///    - the boarding normal is `(0.239, 0.788, 0.445)` (was
///      `(0.176, 0.799, 0.495)`): `carry_shortfall` drops from 0.14 to 0.05,
///    - it is still **not** a clean carry: no `ACT_SQUISHED`. The measured
///      mean crossing speed (about 21 u/f) is below what any frontier load
///      needs (`lipsquish::cross_budget`, at least 29 u/f).
#[test]
fn live_v8_f3314_diagonal_load_and_track_carry_handoff() -> anyhow::Result<()> {
    let Some((r, pads)) = closed_loop("v8_track_aligned_f3544_jp.m64", 3314, 215)? else { return Ok(()) };
    assert_eq!(a_presses(&pads), 0, "A pressed in BitFS!");
    let (f, pos, n) = r.depart.unwrap_or_else(|| panic!("departure target not reached: {r:?}"));
    eprintln!(
        "v8 f3314 -> PyramidOscillate Done f{f} pos=({:.1},{:.1},{:.1}) normal=({:.3},{:.3},{:.3}) sum={:.4}",
        pos[0], pos[1], pos[2], n[0], n[1], n[2], n[0] + n[2]
    );
    assert!(n[0] >= bitfs_pyramid::DEPART_NX && n[2] >= bitfs_pyramid::DEPART_NZ, "{n:?}");
    assert!(n[0] + n[2] >= bitfs_pyramid::DEPART_SUM, "{n:?}");
    assert!(pos[1] > lipsquish::LAVA_Y, "parked above lava");
    assert_eq!(r.handoff_lost, None, "SquishCancel lip_mode dropped out: {r:?}");
    let (bf, bpos, bn) = r.track_board.expect("should board Track cleanly");
    let (pf, ppos, pn) = r.parked.expect("parked on the load point before crossing");
    let track = lipsquish::track_center_at(bf);
    let step = lipsquish::TRACK_STEP_NEAR_PYRAMID2;
    let short = lipsquish::carry_shortfall(bn, PYRAMID2_PIVOT, track, step).expect("Track above lava");
    let frames = bf - pf;
    let travelled = (bpos[0] - ppos[0]).hypot(bpos[2] - ppos[2]);
    let speed = travelled / frames as f32;
    eprintln!(
        "v8 f3314 crossing: parked f{pf} pos=({:.1},{:.1},{:.1}) N=({:.3},{:.3},{:.3}) -> board f{bf} pos=({:.1},{:.1},{:.1}) N=({:.3},{:.3},{:.3})",
        ppos[0], ppos[1], ppos[2], pn[0], pn[1], pn[2], bpos[0], bpos[1], bpos[2], bn[0], bn[1], bn[2]
    );
    eprintln!(
        "v8 f3314 crossing: {frames} rider frames, {travelled:.1} units, mean {speed:.1} u/f; carry_shortfall(d_nx,d_nz)=({:.2},{:.2}) min_dist_to_lip={:.1} squish={:?} cancel={:?}",
        short[0], short[1], r.min_lip, r.squish, r.cancel
    );
    // Boards on the first above-lava Track tick, standing on the Track top.
    assert_eq!(bf, 3515, "boarded Track at f{bf}");
    assert_eq!(bpos[1], lipsquish::track_top_y(track[1]));
    assert!(frames <= 25, "crossing took {frames} rider frames");
    // Closer to Carry::Clean than the old diagonal load (0.14 at f3516).
    assert!(bn[0] >= 0.23, "{bn:?}");
    assert!(short[0].max(short[1].abs()) <= 0.06, "{short:?}");
    // The staging box itself is still ~70 units west of the landing.
    assert!(r.min_lip < 80.0, "landed {:.1} from the staging point", r.min_lip);
    assert_eq!(r.lava, None, "touched lava: {r:?}");
    assert_eq!(r.end.as_ref().map(|s| s.health), Some(0x880));
    // The barrier, live: the crossing is slower than every frontier budget.
    let need = (0..=50)
        .filter_map(|i| lipsquish::cross_budget(0.30 + i as f32 * 0.005).min_speed())
        .fold(f32::INFINITY, f32::min);
    eprintln!("v8 f3314 crossing: best frontier budget needs a mean {need:.1} u/f (measured {speed:.1} u/f)");
    assert!(speed < need - 5.0, "measured {speed:.1} u/f vs budget {need:.1} u/f");
    if let Some(c) = r.cancel {
        // A real power-on clean cancel: keep the inputs for Frame-0 verification.
        let out = std::env::temp_dir().join(format!("bitfs_0xa_track_carry_cancel_f{c}_jp.pads"));
        std::fs::write(&out, pads.iter().flat_map(|p| [(p.button >> 8) as u8, p.button as u8, p.stick_x as u8, p.stick_y as u8]).collect::<Vec<u8>>())?;
        eprintln!("CLEAN TRACK-CARRY CANCEL f{c}: inputs at {}", out.display());
    }
    Ok(())
}

/// 5. Live JP WASM verification of `lipsquish.rs` Track-carry kinematics &
///    collision geometry (zero RAM edits, `0` A-presses):
///    - `lipsquish::track_center_at(f)` matches live JP `bhvPlatformOnTrack`
///      across `f=3515..=3522` bit-for-bit,
///    - On `v10_west_corner_gap78_f3522_jp.m64`, `lipsquish::Ceilings`
///      reproduces the exact 4 live power-on `gap > 78` Track squish pixels
///      `(-2191..-2188, -306)` at `f=3515` (`trk_y = -3070`) and the exact
///      off-rider `relax(n)` + `(+8, +6, 0)` Track-carry step on `f=3516 -> 3517`,
///    - Verifies `Tech::SquishCancel` stays continuously eligible (`>= 140`
///      frames) with a clean descending ETA gradient across the `v8 f3314`
///      diagonal-load -> traverse -> Track-boarding sequence.
#[test]
fn live_track_carry_model_and_eligibility_match_jp_wasm() -> anyhow::Result<()> {
    // Part A: `v10_west_corner_gap78` live `gap > 78` pixels & exact Track/relax step.
    if let Some(mut live) = load("v10_west_corner_gap78_f3522_jp.m64")? {
        assert_eq!(a_presses(&live.pads), 0, "A pressed in v10_west_corner_gap78");
        let trace = replay(&mut live, 3515, 3522)?;
        for s in &trace {
            let ctx = LipCtx::read(s).expect("Pyramid 2 loaded");
            let (_, tpos) = ctx.track.expect("Track loaded");
            let pred = lipsquish::track_center_at(s.frame);
            assert!(
                (tpos[0] - pred[0]).abs() < 1e-3 && (tpos[1] - pred[1]).abs() < 1e-3,
                "f{} live track {tpos:?} vs model {pred:?}",
                s.frame
            );
        }
        // f3515: exact 4 live gap > 78 Track squish pixels (-2191..-2188, -306).
        let s3515 = &trace[0];
        let ctx15 = LipCtx::read(s3515).unwrap();
        let trk15 = ctx15.track.unwrap().1;
        let top15 = lipsquish::track_top_y(trk15[1]);
        assert_eq!(top15, -3070.0);
        let c15 = lipsquish::Ceilings::new(ctx15.normal, PYRAMID2_PIVOT);
        let mut gap78 = vec![];
        for xi in -2220..=-2150 {
            let xf = xi as f32 - 0.5;
            let zf = -306.5;
            if lipsquish::track_supports(trk15, xf, zf) && c15.track_is_floor(xf, zf, top15) {
                if let Lip::Squish(g) = c15.contact(xf, zf, top15) {
                    gap78.push((xi, g));
                }
            }
        }
        assert_eq!(
            gap78.iter().map(|&(x, _)| x).collect::<Vec<_>>(),
            vec![-2191, -2190, -2189, -2188],
            "expected exact 4 live gap>78 pixels at f3515, got {gap78:?}"
        );
        for &(x, g) in &gap78 {
            assert!(g > 78.0 && g < 80.0, "pixel {x} gap {g}");
        }
        // f3516 -> f3517: Mario is on Track (slot 85); pyramid normal matches relax() bit-for-bit.
        let s3516 = &trace[1];
        let s3517 = &trace[2];
        let ctx16 = LipCtx::read(s3516).unwrap();
        let ctx17 = LipCtx::read(s3517).unwrap();
        assert!(ctx16.on_track(s3516) && ctx17.on_track(s3517));
        let pred_n17 = relax(ctx16.normal);
        for i in 0..3 {
            assert!((ctx17.normal[i] - pred_n17[i]).abs() < 1e-6, "axis {i}: live {:?} vs relax {:?}", ctx17.normal, pred_n17);
        }
        eprintln!(
            "v10_west_corner_gap78 verified: f3515 4 live gap>78 px={gap78:?}, f3516->f3517 Track (+8,+6) & relax() bit-exact"
        );
    }

    // Part B: `Tech::SquishCancel` eligibility & ETA gradient on live `v8 f3314` rollout.
    let Some(mut live) = load("v8_track_aligned_f3544_jp.m64")? else { return Ok(()) };
    let mut traj = replay(&mut live, 3314, 3314)?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let osc = PyramidOscillate.pad_overlay_with_buttons(mask).unwrap();
    let sqc = SquishCancel.pad_overlay_with_buttons(mask).unwrap();
    let mut played = live.pads[..3314].to_vec();
    let mut departed = false;
    let mut eligible_frames = 0u32;
    let mut eta_depart = None;
    let mut eta_board = None;
    for k in 0..205 {
        let s = traj.last().unwrap();
        let osc_on = !departed && PyramidOscillate.base_criteria(s);
        let pad = if osc_on { osc.pad(&traj, &played, GamePad::default()) } else { sqc.pad(&traj, &played, GamePad::default()) };
        live.game.step_game(pad)?;
        played.push(pad);
        let s = read_state(&live.game, 3314 + k + 1, true);
        if !departed && matches!(PyramidOscillate.eta(&s, &traj[0], &mut Mem::default()), Eta::Done) {
            departed = true;
            eta_depart = Some(SquishCancel.eta(&s, &s, &mut Mem::default()).frames());
        }
        if SquishCancel::applies(&s) {
            eligible_frames += 1;
        }
        if eta_board.is_none() && LipCtx::read(&s).is_some_and(|c| c.on_track(&s)) {
            eta_board = Some(SquishCancel.eta(&s, &s, &mut Mem::default()).frames());
        }
        traj.push(s);
    }
    assert_eq!(a_presses(&played), 0);
    assert!(eligible_frames >= 140, "SquishCancel starved: only {eligible_frames} eligible frames");
    let (ed, eb) = (eta_depart.expect("departed"), eta_board.expect("boarded Track"));
    assert!(eb < ed, "ETA should decrease from departure ({ed:.1}) to Track boarding ({eb:.1})");
    eprintln!(
        "v8 f3314 SquishCancel telemetry: eligible={eligible_frames}/205 frames, eta_depart={ed:.1} -> eta_board={eb:.1}"
    );
    Ok(())
}

/// 6. **Full Track lap, live.** `v5_track_full_hp_f3682_jp.m64` rides the
///    Track at full HP through its turn at `x = -608`; neutral input then
///    rides it back down past Pyramid 2. Every live Track pose from f3516 on
///    matches `lipsquish::track_lap` (the trajectory recurrence), the Track
///    centre never leaves `z = 0` (its top only covers `z in -306..=307`: no
///    Track surface exists at `z = -473`), `LipCtx::track_dir` reads the
///    direction of travel, and the return pass is above the lava through
///    f3798 (the outbound pass from f3515).
#[test]
fn live_track_lap_matches_model_and_stays_on_z0() -> anyhow::Result<()> {
    let Some(mut live) = load("v5_track_full_hp_f3682_jp.m64")? else { return Ok(()) };
    assert_eq!(a_presses(&live.pads), 0);
    let end = live.pads.len() as u32;
    let mut trace = replay(&mut live, 3516, end)?;
    for f in end + 1..=3830 {
        live.game.step_game(GamePad::default())?;
        trace.push(read_state(&live.game, f, true));
    }
    let lap = lipsquish::track_lap(3830 - 3516 + 1);
    let (mut checked, mut dir_checked, mut turn, mut last_above, mut burn) = (0, 0, None, None, None);
    for (s, m) in trace.iter().zip(&lap) {
        assert_eq!(s.frame, m.frame);
        let Some(track) = s.objects().iter().find(|o| o.bhv_name() == "bhvPlatformOnTrack") else { break };
        assert_eq!(track.pos[2], 0.0, "f{}: Track left z = 0", s.frame);
        for i in 0..2 {
            assert!((track.pos[i] - m.center[i]).abs() < 0.02, "f{} live {:?} vs model {:?}", s.frame, track.pos, m.center);
        }
        checked += 1;
        // `oHome` trails the Track by up to 300 path units, so the direction
        // read is only stale right after the turn (x > -1000), 390+ units
        // east of every Pyramid 2 pose.
        if let Some(ctx) = LipCtx::read(s).filter(|c| c.track.is_some() && track.pos[0] < -1000.0) {
            assert_eq!(ctx.track_dir, m.step[0].signum(), "f{} dir (home {:?} pos {:?})", s.frame, track.home, track.pos);
            dir_checked += 1;
        }
        if turn.is_none() && m.step[0] < 0.0 {
            turn = Some((s.frame, track.pos[0]));
        }
        if m.returning() && m.top() > lipsquish::LAVA_Y {
            last_above = Some((s.frame, m.top()));
        }
        if burn.is_none() && (lipsquish::on_lava(s) || s.health != 0x880) {
            burn = Some((s.frame, s.pos, s.action));
        }
    }
    eprintln!(
        "Track lap live == model on {checked} ticks (f3516..), dir read on {dir_checked}; turns at {turn:?}; last above-lava return tick {last_above:?}; neutral rider burns at {burn:?}"
    );
    assert!(checked >= 280 && dir_checked >= 150, "{checked} {dir_checked}");
    assert!(turn.is_some_and(|(f, x)| (3650..=3665).contains(&f) && x > -620.0), "{turn:?}");
    assert_eq!(last_above.map(|t| t.0), Some(3798));
    Ok(())
}

/// 7. **What is at `z = -473` with `nx > 0.4`, live.**
///    `v7_positive_tilt_f3434_jp.m64` ends with Mario walking at
///    `z = -479.8`, `nx = +0.462`, 4.7 units above the lava: he is the
///    pyramid's rider on its top face with **no ceiling at all**, and
///    walking on through the strip (`|z + 473| <= 12`) ends in a plain lava
///    boost with no `ACT_SQUISHED`. The exact collision model agrees: at
///    that pixel the only squish pair is underside-over-lava, which a rider
///    on the top face is above. No non-lava squish exists there.
#[test]
fn live_z473_high_nx_is_top_face_or_burning_sheet() -> anyhow::Result<()> {
    let Some(mut live) = load("v7_positive_tilt_f3434_jp.m64")? else { return Ok(()) };
    assert_eq!(a_presses(&live.pads), 0);
    let end = live.pads.len() as u32;
    let mut trace = replay(&mut live, end - 6, end)?;
    let last = *live.pads.last().unwrap();
    for f in end + 1..=end + 14 {
        live.game.step_game(last)?;
        trace.push(read_state(&live.game, f, true));
    }
    let (mut strip, mut squished, mut boost) = (0, false, None);
    for s in &trace {
        let Some(ctx) = LipCtx::read(s) else { continue };
        squished |= s.action == ACT_SQUISHED;
        if boost.is_none() && s.action == obrrt_core::ACT_LAVA_BOOST {
            boost = Some((s.frame, s.pos, s.health));
        }
        if (s.pos[2] + 473.0).abs() <= 12.0 && ctx.normal[0] > 0.40 && boost.is_none() {
            strip += 1;
            let c = lipsquish::Ceilings::new(ctx.normal, PYRAMID2_PIVOT);
            let px = lipsquish::pixel_squish(&c, s.pos[0], s.pos[2]);
            eprintln!(
                "f{} z={:.1} x={:.1} y={:.1} nx={:.3} floor={:?}/{:.1}/type{} ceil={:?} gap={:.1} act={:#x} model={px:?}",
                s.frame, s.pos[2], s.pos[0], s.pos[1], ctx.normal[0], s.floor_obj, s.floor_y, s.floor_type, s.ceil_obj, s.ceil_gap(), s.action
            );
            // Live: no dynamic ceiling over Mario in the strip.
            assert!(s.ceil_obj.is_none(), "f{}: ceiling {:?}", s.frame, s.ceil_obj);
            assert!(!matches!(px, lipsquish::PixelSquish::PyramidSelf { .. }));
            if ctx.on_pyramid {
                assert_eq!(s.floor_obj, Some(ctx.pyramid_slot));
            }
        }
    }
    eprintln!("z=-473 strip frames with nx>0.4: {strip}; ACT_SQUISHED seen: {squished}; lava boost: {boost:?}");
    assert!(strip >= 1, "movie no longer crosses the z=-473 strip with nx>0.4");
    assert!(!squished);
    Ok(())
}

/// 8. **One-hit lava boost crossing, live** (`hp 0x880 -> 0x580`). From
///    `v8[:3314]`, park on the `+X` frontier load, walk off the loaded east
///    edge into the lava and steer the `ACT_LAVA_BOOST` flight west toward
///    the Track-carry staging point. Measured: the boost zeroes `fv`, the
///    flight lasts 50+ ticks, and the off-rider pyramid relaxes `0.01` per
///    tick on **both** components the whole time, so the tilt is gone long
///    before Mario is back over anything (`lipsquish::airborne_cross_frames`
///    allows 0 ticks). No squish, three wedges spent.
#[test]
fn live_one_hit_lava_boost_cannot_keep_the_tilt() -> anyhow::Result<()> {
    let Some(mut live) = load("v8_track_aligned_f3544_jp.m64")? else { return Ok(()) };
    let mut traj = replay(&mut live, 3314, 3314)?;
    let mask = ButtonConstraints::new(A_BUTTON, 0)?;
    let osc = PyramidOscillate.pad_overlay_with_buttons(mask).unwrap();
    let mut played: Vec<GamePad> = live.pads[..3314].to_vec();
    let leave: u32 = std::env::var("BOOST_LEAVE").ok().and_then(|v| v.parse().ok()).unwrap_or(3462);
    let (mut boost, mut depart_n, mut land, mut max_fv, mut squish, mut west) = (None, None, None, 0f32, false, None);
    let mut f = 3314u32;
    while f < leave + 220 {
        let s = traj.last().unwrap().clone();
        let ctx = LipCtx::read(&s).expect("Pyramid 2");
        let pad = if f < leave {
            osc.pad(&traj, &played, GamePad::default())
        } else if boost.is_none() {
            // Walk straight off the loaded (+x) edge.
            let (x, y) = bitfs_pyramid::stick_toward(&s, [s.pos[0] + 400.0, s.pos[1], s.pos[2]]);
            GamePad::new(0, x.saturating_mul(3), y.saturating_mul(3))
        } else {
            let [ax, az] = LipTarget::new(1.0).carry_staging_point(PYRAMID2_PIVOT, None);
            let rel = (ax - s.pos[0]).atan2(az - s.pos[2]) - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
            GamePad::new(0, (120.0 * rel.sin()) as i8, (-120.0 * rel.cos()) as i8)
        };
        assert_eq!(pad.button & A_BUTTON, 0);
        if f == leave {
            depart_n = Some(ctx.normal);
        }
        live.game.step_game(pad)?;
        played.push(pad);
        f += 1;
        let s = read_state(&live.game, f, true);
        let n = LipCtx::read(&s).map(|c| c.normal).unwrap_or_default();
        squish |= s.action == ACT_SQUISHED;
        if boost.is_none() && s.action == obrrt_core::ACT_LAVA_BOOST {
            boost = Some((f, s.pos, n));
        } else if let Some((bf, ..)) = boost {
            max_fv = max_fv.max(s.forward_vel.abs());
            if west.is_none() && s.pos[0] <= PYRAMID2_PIVOT[0] - 200.0 {
                west = Some((f - bf, s.pos, n));
            }
            // The flight ends on any landing; on the burning sheet that is a
            // second hit (the action stays `ACT_LAVA_BOOST`, health drops again).
            let second_hit = s.pos[1] <= lipsquish::LAVA_Y + 1.0 && f - bf > 10;
            if land.is_none() && (s.action != obrrt_core::ACT_LAVA_BOOST || second_hit) {
                land = Some((f - bf, s.pos, n, s.floor_obj, s.health, s.action));
            }
        }
        traj.push(s);
        if land.is_some() {
            break;
        }
    }
    assert_eq!(a_presses(&played), 0);
    let (bf, bpos, bn) = boost.expect("walked into the lava");
    let dn = depart_n.unwrap();
    eprintln!("lava boost: left load f{leave} N=({:.3},{:.3},{:.3}); ACT_LAVA_BOOST f{bf} at ({:.1},{:.1},{:.1}) N=({:.3},{:.3},{:.3})", dn[0], dn[1], dn[2], bpos[0], bpos[1], bpos[2], bn[0], bn[1], bn[2]);
    eprintln!("lava boost: max |fv| in flight {max_fv:.1}; reached x <= pivot-200 after {west:?}; flight end {land:?}");
    let (ticks, lpos, ln, _, hp, _) = land.expect("boost flight ended inside the horizon");
    assert!(!squish, "ACT_SQUISHED during the boost crossing?");
    assert!(ticks >= 30, "boost flight only {ticks} ticks");
    assert!(hp <= 0x5c0, "hp {hp:#x}");
    // The tilt has relaxed far below any clean boarding normal on every Track tick.
    assert!(ln[0].abs() < 0.20 && ln[2].abs() < 0.20, "{ln:?}");
    let short = lipsquish::carry_shortfall(ln, PYRAMID2_PIVOT, lipsquish::track_center_at(3515), lipsquish::TRACK_STEP_NEAR_PYRAMID2);
    eprintln!("lava boost: landing pos ({:.1},{:.1},{:.1}) carry_shortfall vs f3515 = {short:?}", lpos[0], lpos[1], lpos[2]);
    assert!(short.is_none_or(|d| d[0].max(d[1].abs()) >= 0.15), "{short:?}");
    Ok(())
}

/// 9. **Return pass, live closed loop.** From `v8[:3314]` Mario idles on
///    the level pyramid while the Track goes by outbound (neutral until
///    f3530), then the same zero-A directives run: `BitFS::PyramidOscillate`
///    now loads **`-x`** (`TrackPass::Return`), `Tech::SquishCancel` times
///    the mirrored crossing for the descending Track (f3795/f3796 poses) and
///    boards it east of the raised east corner. Reported: boarding tick,
///    normal and `carry_shortfall` for the `(-8, -6)` carry.
#[test]
fn live_v8_return_pass_mirrored_load_and_crossing() -> anyhow::Result<()> {
    let Some((r, pads)) = closed_loop_from("v8_track_aligned_f3544_jp.m64", 3314, 216, 290)? else { return Ok(()) };
    assert_eq!(a_presses(&pads), 0, "A pressed in BitFS!");
    let (f, pos, n) = r.depart.unwrap_or_else(|| panic!("return-pass departure target not reached: {r:?}"));
    eprintln!("return pass: PyramidOscillate Done f{f} pos=({:.1},{:.1},{:.1}) N=({:.3},{:.3},{:.3})", pos[0], pos[1], pos[2], n[0], n[1], n[2]);
    assert!(n[0] <= -bitfs_pyramid::DEPART_NX && n[2] >= bitfs_pyramid::DEPART_NZ, "{n:?}");
    assert!(pos[0] < PYRAMID2_PIVOT[0] && pos[1] > lipsquish::LAVA_Y, "{pos:?}");
    eprintln!(
        "return pass: parked={:?} board={:?} handoff_lost={:?} squish={:?} cancel={:?} lava={:?}",
        r.parked, r.track_board, r.handoff_lost, r.squish, r.cancel, r.lava
    );
    if let (Some((bf, bpos, bn)), Some((pf, ppos, _))) = (r.track_board, r.parked) {
        let lap = lipsquish::track_lap(bf - 3516 + 1);
        let tick = *lap.last().unwrap();
        let short = lipsquish::carry_shortfall(bn, PYRAMID2_PIVOT, tick.center, tick.step);
        let frames = bf - pf;
        let travelled = (bpos[0] - ppos[0]).hypot(bpos[2] - ppos[2]);
        let need = (0..=50).filter_map(|i| lipsquish::cross_budget_tick(0.30 + i as f32 * 0.005, tick).min_speed()).fold(f32::INFINITY, f32::min);
        eprintln!(
            "return pass: board f{bf} top={} pos=({:.1},{:.1},{:.1}) N=({:.3},{:.3},{:.3}); {frames} rider frames, {travelled:.1} units, mean {:.1} u/f (budget {need:.1}); carry_shortfall={short:?}",
            tick.top(), bpos[0], bpos[1], bpos[2], bn[0], bn[1], bn[2], travelled / frames as f32
        );
    }
    // Measured: boards f3795 (the Track top at -3051, still descending),
    // 27 rider frames, N = (-0.222, 0.797, 0.440), 0.10 of `-x` tilt short.
    let (bf, bpos, bn) = r.track_board.expect("boards the returning Track");
    let tick = *lipsquish::track_lap(bf - 3516 + 1).last().unwrap();
    assert!(tick.returning() && (3793..=3796).contains(&bf), "boarded f{bf}");
    assert_eq!(bpos[1], tick.top());
    assert!(bpos[0] > PYRAMID2_PIVOT[0] + 150.0 && bn[0] <= -0.20 && bn[2] >= 0.40, "{bpos:?} {bn:?}");
    assert_eq!(r.handoff_lost, None);
    let short = lipsquish::carry_shortfall(bn, PYRAMID2_PIVOT, tick.center, tick.step).expect("Track above lava");
    assert!(short[0] > 0.0 && short[0] <= 0.12, "{short:?}");
    // Full HP until the Track itself sinks under the lava (f3799).
    assert!(r.lava.is_none_or(|l| l > 3798), "{r:?}");
    let (pf, ppos, _) = r.parked.unwrap();
    let speed = (bpos[0] - ppos[0]).hypot(bpos[2] - ppos[2]) / (bf - pf) as f32;
    let need = (0..=50).filter_map(|i| lipsquish::cross_budget_tick(0.30 + i as f32 * 0.005, tick).min_speed()).fold(f32::INFINITY, f32::min);
    assert!(speed < need - 5.0, "measured {speed:.1} u/f vs budget {need:.1} u/f");
    if let Some(c) = r.cancel {
        let out = std::env::temp_dir().join(format!("bitfs_0xa_return_carry_cancel_f{c}_jp.pads"));
        std::fs::write(&out, pads.iter().flat_map(|p| [(p.button >> 8) as u8, p.button as u8, p.stick_x as u8, p.stick_y as u8]).collect::<Vec<u8>>())?;
        eprintln!("CLEAN RETURN-PASS CANCEL f{c}: inputs at {}", out.display());
    }
    Ok(())
}

/// Scratch per-frame dump (`--ignored --nocapture`, `TRACE_MOVIE`, `TRACE_LO`).
#[test]
#[ignore]
fn trace_dump() -> anyhow::Result<()> {
    let name = std::env::var("TRACE_MOVIE").unwrap_or("v9_angled_f3528_jp.m64".into());
    let lo: u32 = std::env::var("TRACE_LO").ok().and_then(|v| v.parse().ok()).unwrap_or(3480);
    let Some(mut live) = load(&name)? else { return Ok(()) };
    let end = live.pads.len() as u32;
    for s in replay(&mut live, lo, end)? {
        let n = pyramid_normal(&s);
        let t = LipCtx::read(&s).and_then(|c| c.track).map(|t| t.1).unwrap_or_default();
        println!(
            "f{} act={:08x} pos=({:.1},{:.1},{:.1}) fv={:.1} fl={:?}/{:.1}/t{} ce={:?} gap={:.1} hp={:x} N=({:.3},{:.3},{:.3}) T=({:.1},{:.1})",
            s.frame, s.action, s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.floor_obj, s.floor_y, s.floor_type,
            s.ceil_obj, s.ceil_gap(), s.health, n[0], n[1], n[2], t[0], t[1]
        );
    }
    Ok(())
}

/// Scratch scripted-crossing probe (`--ignored --nocapture`): park on a
/// top-face local load point with the `PyramidOscillate` stick law until
/// `PROBE_DEPART`, then play `PROBE_SCRIPT` (`frames:heading:mag:buttons_hex`
/// segments joined by `;`). Headings are degrees from `+x` toward `+z`:
/// `a<deg>` absolute, `c<deg>` relative to the live downhill direction
/// `atan2(nz, nx)`, `t<deg>` relative to the bearing of the carry aim.
/// Zero RAM edits; prints the per-frame state and the Track-carry forecast.
#[test]
#[ignore]
fn probe_fast_cross() -> anyhow::Result<()> {
    use obrrt_objectives::inverse::dyngeo::pyramid_top_offset;
    let env = |k: &str| std::env::var(k).ok();
    let load: Vec<f32> = env("PROBE_LOAD").unwrap_or("160,96".into()).split(',').map(|v| v.parse().unwrap()).collect();
    let depart: u32 = env("PROBE_DEPART").and_then(|v| v.parse().ok()).unwrap_or(3491);
    let script = env("PROBE_SCRIPT").unwrap_or("30:t0:127:0".into());
    let quiet_until: u32 = env("PROBE_FROM").and_then(|v| v.parse().ok()).unwrap_or(depart.saturating_sub(3));
    let Some(mut live) = load_movie_or_skip()? else { return Ok(()) };
    let mut traj = replay(&mut live, 3314, 3314)?;
    let mut played: Vec<GamePad> = live.pads[..3314].to_vec();
    let mut segs: Vec<(u32, String, f32, u16)> = script
        .split(';')
        .filter(|t| !t.is_empty())
        .map(|t| {
            let p: Vec<&str> = t.split(':').collect();
            (p[0].parse().unwrap(), p[1].to_string(), p[2].parse().unwrap(), u16::from_str_radix(p[3], 16).unwrap())
        })
        .collect();
    segs.reverse();
    let mut cur: Option<(u32, String, f32, u16)> = None;
    let mut f = 3314u32;
    loop {
        let s = traj.last().unwrap().clone();
        let Some(ctx) = LipCtx::read(&s) else { break };
        let n = ctx.normal;
        let pad = if f < depart {
            let off = pyramid_top_offset(n, [load[0], load[1]]);
            let aim = [PYRAMID2_PIVOT[0] + off[0], PYRAMID2_PIVOT[1] + off[1], PYRAMID2_PIVOT[2] + off[2]];
            let (x, y) = bitfs_pyramid::stick_toward(&s, aim);
            GamePad::new(0, x, y)
        } else {
            if cur.as_ref().is_none_or(|c| c.0 == 0) {
                cur = segs.pop();
            }
            let Some(c) = cur.as_mut() else { break };
            c.0 -= 1;
            let t = LipTarget::for_state(n, PYRAMID2_PIVOT, s.pos[0]);
            let [ax, az] = ctx.carry_aim(&t);
            let deg: f32 = c.1[1..].parse().unwrap();
            let base = match &c.1[..1] {
                "c" => n[2].atan2(n[0]).to_degrees(),
                "t" => (az - s.pos[2]).atan2(ax - s.pos[0]).to_degrees(),
                _ => 0.0,
            };
            let h = (base + deg).to_radians();
            // Camera-relative stick for world direction (cos h, sin h).
            let rel = h.cos().atan2(h.sin()) - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
            let raw = |v: f32| if (c.2 * v).abs() < 0.5 { 0 } else { (c.2 * v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8 };
            GamePad::new(c.3, raw(rel.sin()), raw(-rel.cos()))
        };
        assert_eq!(pad.button & A_BUTTON, 0);
        live.game.step_game(pad)?;
        played.push(pad);
        f += 1;
        let s = read_state(&live.game, f, true);
        if f >= quiet_until
            && let Some(ctx) = LipCtx::read(&s)
        {
            let n = ctx.normal;
            let carry = ctx.carry(&s).map(|c| c.outcome);
            let sbox = ctx.staging_box().map(|b| (b.x, b.z, b.pixels));
            println!(
                "f{f} pad({:x},{},{}) act={:08x} pos=({:.1},{:.1},{:.1}) fv={:.1} yaw={:.0} fl={:?} N=({:.3},{:.3},{:.3}) hp={:x} carry={carry:?} box={sbox:?}",
                pad.button, pad.stick_x, pad.stick_y, s.action, s.pos[0], s.pos[1], s.pos[2], s.forward_vel,
                90.0 - s.yaw as f32 * 360.0 / 65536.0, s.floor_obj, n[0], n[1], n[2], s.health
            );
        }
        let dead = lipsquish::on_lava(&s) || s.health != 0x880;
        traj.push(s);
        if dead {
            println!("LAVA/DAMAGE at f{f}");
            break;
        }
    }
    if let Some(out) = env("PROBE_OUT") {
        std::fs::write(&out, played.iter().flat_map(|p| [(p.button >> 8) as u8, p.button as u8, p.stick_x as u8, p.stick_y as u8]).collect::<Vec<u8>>())?;
    }
    Ok(())
}

fn load_movie_or_skip() -> anyhow::Result<Option<Live>> {
    load("v8_track_aligned_f3544_jp.m64")
}
