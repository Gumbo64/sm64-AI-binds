//! Live JP WASM checks for the BitFS 0xA upper-deck audit
//! (`docs/FABLE_BITFS_0XA_UPPER_DECK.md`).
//!
//! Everything replays power-on JP movies with **zero RAM edits** and zero A
//! presses in BitFS. The tests skip (pass) when the ROM or the
//! `runs/bitfs_0xa` movies are absent; override the locations with
//! `VENTURI_JP_ROM` and `BITFS_0XA_RUNS`.
use std::path::{Path, PathBuf};

use obrrt_core::buttons::A_BUTTON;
use obrrt_core::{GamePad, Obj, St, read_state};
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

fn runs_dir() -> Option<PathBuf> {
    std::env::var_os("BITFS_0XA_RUNS")
        .map(PathBuf::from)
        .into_iter()
        .chain([PathBuf::from("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa")])
        .chain(Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|r| r.join("runs/bitfs_0xa")))
        .find(|p| p.is_dir())
}

struct Live {
    game: SM64Game,
    pads: Vec<GamePad>,
}

fn load(name: &str) -> anyhow::Result<Option<Live>> {
    let (Some(rom), Some(m)) = (rom(), runs_dir().map(|d| d.join(name)).filter(|p| p.is_file())) else {
        eprintln!("bitfs_0xa_upper: skipped ({name} or baserom.jp.z64 missing)");
        return Ok(None);
    };
    let game = obrrt_core::version::generator(rom.to_str().unwrap())?.create_game()?;
    let pads = venturi::util::load_m64(m.to_str().unwrap())?;
    Ok(Some(Live { game, pads }))
}

/// Replay `pads[..upto]` from power-on; returns the states for frames
/// `from..=upto` (frame F = state after F inputs).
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

fn bully(s: &St) -> Option<Obj> {
    s.objects().iter().find(|o| o.bhv_name() == "bhvSmallBully" && o.pos[1] < -2000.).cloned()
}

#[test]
#[ignore]
fn trace_dump() -> anyhow::Result<()> {
    let name = std::env::var("TRACE_MOVIE").unwrap_or("v6_bully_recovery_f3857_jp.m64".into());
    let lo: u32 = std::env::var("TRACE_LO").ok().and_then(|v| v.parse().ok()).unwrap_or(3700);
    let Some(mut live) = load(&name)? else { return Ok(()) };
    let end = live.pads.len() as u32;
    println!("{name}: {} inputs, A presses in BitFS {}", end, a_presses(&live.pads));
    let step: u32 = std::env::var("TRACE_STEP").ok().and_then(|v| v.parse().ok()).unwrap_or(1);
    for s in replay(&mut live, lo, end)? {
        if s.frame % step != 0 {
            continue;
        }
        let b = bully(&s);
        let p = live.pads[s.frame as usize - 1];
        println!(
            "f{} act={:08x} pos=({:.1},{:.1},{:.1}) fv={:.2} vy={:.1} yaw={} fl={:?}/{:.1} hp={:x} pad=({},{},{:04x}) bully={:?}",
            s.frame, s.action, s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.vel[1], s.yaw, s.floor_obj, s.floor_y,
            s.health, p.stick_x, p.stick_y, p.button,
            b.map(|b| (b.slot, b.pos, b.action, b.timer, b.yaw))
        );
    }
    Ok(())
}

use obrrt_core::{ButtonConstraints, Eta, Mem};
use obrrt_objectives::inverse::bullyfst::{self, Hit, SMALL_BULLY_RADIUS, hit_frame};

fn yaw_of(dx: f32, dz: f32) -> i16 {
    (dx.atan2(dz) * 65536. / std::f32::consts::TAU).round() as i32 as i16
}

/// Predict the hit that lands on `trace[i]` from the two states before it.
/// The bully's stored speed and move yaw are its last displacement.
fn predict(trace: &[St], i: usize) -> Option<(Hit, Obj, Obj)> {
    let (b2, b1, b0) = (bully(&trace[i - 2])?, bully(&trace[i - 1])?, bully(&trace[i])?);
    let (dx, dz) = (b1.pos[0] - b2.pos[0], b1.pos[2] - b2.pos[2]);
    let m = &trace[i - 1];
    let hit = bullyfst::knock_back(
        [m.pos[0], m.pos[2]],
        m.forward_vel,
        m.yaw,
        [b1.pos[0], b1.pos[2]],
        dx.hypot(dz),
        yaw_of(dx, dz),
        SMALL_BULLY_RADIUS,
    );
    Some((hit, b1, b0))
}

#[test]
#[ignore]
fn hit_table() -> anyhow::Result<()> {
    let name = std::env::var("TRACE_MOVIE").unwrap_or("v9_bully_pole_f4251_jp.m64".into());
    let Some(mut live) = load(&name)? else { return Ok(()) };
    let end = live.pads.len() as u32;
    let trace = replay(&mut live, 3700, end)?;
    for i in 2..trace.len() {
        let s = &trace[i];
        let Some(b) = bully(s) else { continue };
        if !hit_frame(s, &b) {
            continue;
        }
        let (hit, b1, b0) = predict(&trace, i).unwrap();
        let p = &trace[i - 1];
        println!(
            "f{} prev act={:08x} fv={:.3} yaw={} pos=({:.1},{:.1}) bully1=({:.1},{:.1}) act{} t{} | live act={:08x} fv={:.3} yaw={} pos=({:.2},{:.2}) bstep={:.3} | model raw={:.3} fv={:.3} yaw={} pos=({:.2},{:.2}) bully={:.3}*0.91={:.3}",
            s.frame, p.action, p.forward_vel, p.yaw, p.pos[0], p.pos[2], b1.pos[0], b1.pos[2], b1.action, b1.timer,
            s.action, s.forward_vel, s.yaw, s.pos[0], s.pos[2],
            (b0.pos[0] - b1.pos[0]).hypot(b0.pos[2] - b1.pos[2]),
            hit.raw_fv, hit.frame_fv(s.action & 0x800 != 0), hit.mario_yaw, hit.frame_pos()[0], hit.frame_pos()[1],
            hit.bully_fv, hit.bully_fv * 0.91
        );
    }
    Ok(())
}

const ACT_IDLE: u32 = 0x0c40_0201;
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TOP_OF_POLE: u32 = 0x0010_0345;

fn yaw_gap(a: i16, b: i16) -> u16 {
    a.wrapping_sub(b).unsigned_abs()
}

/// Every hit in `trace` as `(index, model, live bully step)`, each checked
/// against the live end-of-frame state.
fn check_hits(trace: &[St]) -> Vec<(usize, Hit)> {
    let mut hits = vec![];
    for i in 2..trace.len() {
        let s = &trace[i];
        let Some(b) = bully(s) else { continue };
        if !hit_frame(s, &b) {
            continue;
        }
        let (hit, b1, b0) = predict(trace, i).expect("bully loaded before the hit");
        let grounded = matches!(s.action, bullyfst::SOFT_BACKWARD_GROUND_KB | bullyfst::SOFT_FORWARD_GROUND_KB);
        // A ledge-climbing Mario leaves the ground inside the same knockback
        // step, so the 0.9 factor still applies before the air action starts.
        assert!((s.forward_vel - hit.frame_fv(false)).abs() < 0.01, "f{}: live fv {} vs {hit:?}", s.frame, s.forward_vel);
        // The bully's move yaw is recovered from its last step and the game's
        // atan2s is table-driven: allow 0.2 degrees.
        assert!(yaw_gap(s.yaw, hit.mario_yaw) <= 36, "f{}: live yaw {} vs {hit:?}", s.frame, s.yaw);
        if grounded {
            let p = hit.frame_pos();
            assert!((s.pos[0] - p[0]).hypot(s.pos[2] - p[1]) < 0.5, "f{}: live pos {:?} vs {p:?}", s.frame, s.pos);
        }
        // bully_act_knockback restarts a bully slower than 10 at 1.0, and
        // object_step then applies its 0.91 friction.
        let step = (b0.pos[0] - b1.pos[0]).hypot(b0.pos[2] - b1.pos[2]);
        let stored = if hit.bully_fv < 10. { 1. } else { hit.bully_fv };
        assert!((step - stored * bullyfst::SMALL_FRICTION).abs() < 0.01, "f{}: bully step {step} vs {hit:?}", s.frame);
        eprintln!(
            "f{} hit: raw {:.3} -> live fv {:.3} (clamp discards {:.3}), yaw {} (model {}), bully keeps {:.3}",
            s.frame, hit.raw_fv, s.forward_vel, hit.clamped_away(), s.yaw, hit.mario_yaw, hit.bully_fv
        );
        hits.push((i, hit));
    }
    hits
}

/// 1. The transfer model reproduces every bully hit of two power-on movies:
///    end-of-frame speed, yaw and position of Mario and the bully's next
///    step. Two of the hits are full charges into an idle Mario: 75.2 u/f
///    raw, 28.8 u/f once the same-frame knockback action has clamped it.
#[test]
fn live_bully_hits_match_the_transfer_model() -> anyhow::Result<()> {
    let Some(mut live) = load("v9_bully_pole_f4251_jp.m64")? else { return Ok(()) };
    assert_eq!(a_presses(&live.pads), 0);
    let end = live.pads.len() as u32;
    let trace = replay(&mut live, 3700, end)?;
    let hits = check_hits(&trace);
    assert_eq!(hits.len(), 3);
    let full: Vec<_> = hits.iter().filter(|(i, _)| trace[i - 1].action == ACT_IDLE).collect();
    assert_eq!(full.len(), 2);
    for (i, hit) in full {
        assert!((hit.raw_fv.abs() - bullyfst::full_charge_fst()).abs() < 0.01, "{hit:?}");
        assert!((trace[*i].forward_vel.abs() - 28.8).abs() < 1e-3);
        assert!(hit.clamped_away() > 43.);
        // Two frames later nothing above 32 * 0.9^2 is left.
        assert!(trace[i + 1].forward_vel.abs() < 26.);
    }
    let Some(mut live) = load("v6_bully_recovery_f3857_jp.m64")? else { return Ok(()) };
    let end = live.pads.len() as u32;
    let trace = replay(&mut live, 3700, end)?;
    let hits = check_hits(&trace);
    assert_eq!(hits.len(), 1);
    assert_eq!(hits[0].1.clamped_away(), 0.);
    Ok(())
}

/// 2. Stationary actions keep `vel[1]`: Mario idles on Pyramid 2 for over a
///    hundred frames with the -34 he landed with, and the first walking
///    frame clears it (`apply_slope_accel`).
#[test]
fn live_idle_keeps_vertical_speed_until_walking() -> anyhow::Result<()> {
    let Some(mut live) = load("v9_bully_pole_f4251_jp.m64")? else { return Ok(()) };
    let trace = replay(&mut live, 3330, 3470)?;
    let idle: Vec<_> = trace.iter().filter(|s| s.action == ACT_IDLE).collect();
    assert!(idle.len() > 100);
    assert!(idle.iter().all(|s| s.vel[1] == -34. && s.pos[1] == s.floor_y));
    let walk = trace.iter().find(|s| s.action == ACT_WALKING).expect("walks off");
    assert_eq!(walk.vel[1], 0.);
    Ok(())
}

/// 3. The pole-top recording ends in the handstand 130 above the deck floor,
///    centred in the 307-unit shaft: 112 units from the nearest floor edge.
#[test]
fn live_pole_top_is_above_the_deck_but_inside_the_shaft() -> anyhow::Result<()> {
    let Some(mut live) = load("v5_pole_top_f3703_jp.m64")? else { return Ok(()) };
    assert_eq!(a_presses(&live.pads), 0);
    let end = live.pads.len() as u32;
    let s = replay(&mut live, end, end)?.pop().unwrap();
    assert_eq!((s.action, s.pos), (ACT_TOP_OF_POLE, [3890., -1149., 266.]));
    const DECK_Y: f32 = -1279.;
    const SHAFT: [[f32; 2]; 2] = [[3738., 4045.], [154., 461.]];
    assert_eq!(s.pos[1] - DECK_Y, 130.);
    let edge = [s.pos[0] - SHAFT[0][0], SHAFT[0][1] - s.pos[0], s.pos[2] - SHAFT[1][0], SHAFT[1][1] - s.pos[2]];
    assert_eq!(edge.into_iter().fold(f32::INFINITY, f32::min), 112.);
    assert_eq!(s.floor_y, -2042.);
    Ok(())
}

/// 4. Closed loop from power-on: the bound `Inverse::EnemyLure` bully
///    receiver walks onto the line from bully 27 to the bridge, stops, and
///    takes a full charge toward it with zero A presses and zero RAM edits.
#[test]
fn live_receiver_takes_a_full_charge_toward_the_bridge() -> anyhow::Result<()> {
    const PREFIX: u32 = 3822;
    const BRIDGE: [f32; 3] = [3072., -2764., 266.];
    let Some(mut live) = load("v9_bully_pole_f4251_jp.m64")? else { return Ok(()) };
    live.pads.truncate(PREFIX as usize);
    let mut traj = replay(&mut live, PREFIX - 1, PREFIX)?;
    let slot = bully(&traj[1]).expect("bully 27").slot;
    let binding = serde_json::from_value(serde_json::json!({
        "kind": "Inverse::EnemyLure", "weight": 12,
        "target": {"kind": "Contact", "slot": slot, "behavior": "bhvSmallBully", "mode": "Launch", "pos": BRIDGE}
    }))?;
    let obj = obrrt_objectives::inverse::bind(&traj[1], &[], &binding, None).expect("receiver binds");
    assert_eq!(obj.kind(), "Inverse::EnemyLure");
    let start = traj[1].clone();
    assert!(obj.base_criteria(&start));
    let (budget, policy) = obj.gen0_policies_with_buttons(&start, ButtonConstraints::new(A_BUTTON, 0)?).remove(0);
    let mut played = live.pads.clone();
    let mut mem = Mem::default();
    let mut done = None;
    for k in 0..budget as u32 {
        let pad = policy.pad(&traj[1..], &played[PREFIX as usize..]);
        live.game.step_game(pad)?;
        played.push(pad);
        let s = read_state(&live.game, PREFIX + k + 1, true);
        let eta = obj.eta(&s, &start, &mut mem);
        if std::env::var_os("BITFS_LOOP_TRACE").is_some() {
            eprintln!(
                "  f{} pad({},{}) act={:08x} pos=({:.1},{:.1},{:.1}) fv={:.2} bully={:?} {eta:?}",
                s.frame, pad.stick_x, pad.stick_y, s.action, s.pos[0], s.pos[1], s.pos[2], s.forward_vel,
                bully(&s).map(|b| (b.pos[0] as i32, b.pos[2] as i32, b.action, b.timer))
            );
        }
        traj.push(s);
        match eta {
            Eta::Done => {
                done = Some(traj.len() - 1);
                break;
            }
            Eta::Lost => panic!("receiver lost at f{}", PREFIX + k + 1),
            Eta::Frames(_) => (),
        }
    }
    let i = done.expect("full-charge hit inside the policy budget");
    assert_eq!(a_presses(&played), 0);
    let (s, p) = (&traj[i], &traj[i - 1]);
    let hits = check_hits(&traj[i - 2..=i]);
    assert_eq!(hits.len(), 1);
    let hit = hits[0].1;
    assert_eq!(p.forward_vel, 0., "braced to an exact stop");
    // Slightly off-axis, so a sliver of the charge stays with the bully.
    assert!(hit.raw_fv.abs() > 74. && hit.raw_fv.abs() <= bullyfst::full_charge_fst() + 0.01, "{hit:?}");
    assert!(hit.clamped_away() > 42.);
    assert!((s.forward_vel.abs() - 28.8).abs() < 1e-3);
    // Launched toward the bridge, still on the bully platform.
    let (dx, dz) = (BRIDGE[0] - p.pos[0], BRIDGE[2] - p.pos[2]);
    let step = [s.pos[0] - hit.mario_pos[0], s.pos[2] - hit.mario_pos[1]];
    assert!((step[0] * dx + step[1] * dz) / dx.hypot(dz) > 30., "step {step:?}");
    assert_eq!((s.floor_y, s.health), (-2764., start.health));
    eprintln!(
        "receiver: f{} pos ({:.1},{:.1},{:.1}) fv {:.3} yaw {} hp {:#x}; raw {:.3}, {} inputs",
        s.frame, s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.yaw, s.health, hit.raw_fv, played.len()
    );
    if let Some(dir) = std::env::var_os("BITFS_0XA_EXPORT") {
        let path = PathBuf::from(dir).join(format!("v11_bully_fst_f{}_jp.m64", played.len()));
        venturi::archive::write_m64_pads(path.to_str().unwrap(), &played)?;
        eprintln!("wrote {}", path.display());
    }
    Ok(())
}
