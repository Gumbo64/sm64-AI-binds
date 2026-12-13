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
    end: Option<St>,
}

/// Drive `PyramidOscillate` (until Done) then `Tech::SquishCancel` lip mode,
/// both through their `forbid A` overlays with neutral genomes, from frame
/// `prefix` of `name`. Zero RAM edits: every frame is a real JP tick.
fn closed_loop(name: &str, prefix: u32, frames: u32) -> anyhow::Result<Option<(Loop, Vec<GamePad>)>> {
    let Some(mut live) = load(name)? else { return Ok(None) };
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
///    **both** components (`nx >= 0.30`, `nz >= 0.42`) with zero A presses,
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
    // Two components beyond every v9 lip landing, on the lava frontier.
    assert!(n[0] > 0.283 && n[2] > 0.42 && n[2] <= lipsquish::lava_frontier_nz(n[0]) + 0.01, "{n:?}");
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
