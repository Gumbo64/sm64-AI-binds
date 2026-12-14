//! Live JP WASM checks for the BitFS 0xA upper-deck audit
//! (`docs/FABLE_BITFS_0XA_UPPER_DECK.md`).
//!
//! Except for the isolated placement and PU diagnostics, each test replays power-on JP movies with **zero RAM edits** and zero A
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

/// The actual atlas binding drives every input after the prefix. This game
/// starts from power-on and has no access to the diagnostic state below.
#[test]
fn live_escort() -> anyhow::Result<()> {
    use obrrt_core::{geo, layout};
    const PREFIX: u32 = 3867;
    let Some(mut live) = load("v9_bully_pole_f4251_jp.m64")? else {
        return Ok(());
    };
    live.pads.truncate(PREFIX as usize);
    let mut prefix = replay(&mut live, A_FREE_FROM as u32, PREFIX)?;
    let mut traj = vec![prefix.pop().unwrap()];
    assert!(prefix.iter().filter(|s| s.zone() == (19, 1)).filter_map(bully).all(|o| o.pos[0] >= 2048.));
    let binding = throw_binding(1740)?;
    let obj = obrrt_objectives::inverse::bind(&traj[0], &[], &binding, None).expect("escort");
    assert!(obj.base_criteria(&traj[0]));
    let (budget, policy) = obj
        .gen0_policies_with_buttons(&traj[0], ButtonConstraints::new(A_BUTTON, 0)?)
        .remove(0);
    let mut mem = Mem::default();
    let initial = bully(&traj[0]).unwrap();
    assert_eq!((initial.slot, initial.home[0], initial.home[2]), (27, 2340., 580.));
    let mut west = (PREFIX, initial.pos);
    let mut crossing = None;
    for k in 0..budget {
        let pad = policy.pad(&traj, &live.pads[PREFIX as usize..]);
        live.game.step_game(pad)?;
        live.pads.push(pad);
        let s = read_state(&live.game, PREFIX + k as u32 + 1, true);
        assert_eq!((s.zone(), s.health), ((19, 1), traj[0].health));
        let b = bully(&s).expect("lower bully loaded");
        assert_eq!((b.slot, b.id), (27, initial.id));
        assert!((0..=3).contains(&b.action));
        if b.pos[0] < west.1[0] {
            west = (s.frame, b.pos);
        }
        if b.pos[0] < 2048. {
            crossing.get_or_insert((s.frame, b.pos));
        }
        let eta = obj.eta(&s, &traj[0], &mut mem);
        if matches!(s.frame, 3872 | 3920) {
            assert_eq!((b.action, b.timer), (bullyfst::BULLY_ACT_KNOCKBACK, 0));
            assert_eq!(s.action, if s.frame == 3872 { 0x0080_0457 } else { 0x0480_8459 });
        }
        if matches!(s.frame, 3937 | 3951 | 3969) {
            let ridge = s
                .objects()
                .iter()
                .find(|o| o.bhv_name() == "bhvBitfsSinkingPlatforms" && o.pos[1] < 0.)
                .unwrap();
            let ptr = layout::addrs().gObjectPool + u32::from(ridge.slot) * layout::OBJECT_SIZE as u32;
            let floors = live.game.with_memory(|ram| geo::platform_floors(ram, ptr));
            let [x, y, z] = b.pos;
            let floor = geo::floor_below(&floors, x.trunc(), z.trunc(), y + 78.).unwrap();
            // object_step samples the projected XZ before applying friction.
            assert!(floor > -3071. && (y - floor).abs() < 2.);
            eprintln!(
                "f{} bully {:?} action {} ridge {} floor {} Mario {:?} hp {:x}",
                s.frame, b.pos, b.action, ridge.slot, floor, s.pos, s.health
            );
        }
        traj.push(s);
        assert_ne!(eta, Eta::Lost);
        if eta == Eta::Done {
            break;
        }
    }
    let end = traj.last().unwrap();
    assert_eq!(end.frame, 3969);
    assert_eq!(bully(end).unwrap().action, bullyfst::BULLY_ACT_CHASE);
    assert_eq!(crossing, Some((3926, [2041.1924, -2768., 528.3647])));
    assert_eq!(west, (3951, [1696.0895, -3046.2085, 146.13606]));
    assert_eq!(a_presses(&live.pads), 0);
    if let Some(dir) = std::env::var_os("BITFS_0XA_EXPORT") {
        let path = PathBuf::from(dir).join("v12_bully_escort_west_jp.m64");
        venturi::archive::write_m64_pads(path.to_str().unwrap(), &live.pads)?;
        assert_eq!(venturi::util::load_m64(path.to_str().unwrap())?, live.pads);
    }
    Ok(())
}

fn throw_binding(x: i32) -> anyhow::Result<obrrt_core::target::BoundDirective> {
    use serde_json::Value;
    fn interaction(node: &Value) -> Option<&Value> {
        if node["name"] == "BitFSBullyInteraction" {
            return Some(&node["params"]["bound_directives"]);
        }
        node["children"].as_array()?.iter().find_map(interaction)
    }
    let atlas: Value = serde_json::from_str(include_str!("../atlases/bitfs_0xa_jp.json"))?;
    let throw = interaction(&atlas["atlas"])
        .unwrap()
        .as_array()
        .unwrap()
        .iter()
        .find(|v| v["target"]["mode"] == "Throw" && v["target"]["pos"][0] == x)
        .unwrap();
    Ok(serde_json::from_value(throw.clone())?)
}

#[test]
fn live_west_ridge() -> anyhow::Result<()> {
    use obrrt_core::{geo, layout};
    const PREFIX: u32 = 3951;
    let Some(mut live) = load("v12_bully_escort_west_jp.m64")? else { return Ok(()) };
    let trace = std::env::var_os("BITFS_0XA_TRACE").is_some();
    let mut traj = replay(&mut live, if trace { 3867 } else { PREFIX }, PREFIX)?;
    if trace {
        for s in &traj {
            let b = bully(s).unwrap();
            eprintln!("{} {:?} {} {} {:?}", s.frame, b.pos, b.action, b.timer, s.pos);
        }
    }
    live.pads.truncate(PREFIX as usize);
    let initial = bully(traj.last().unwrap()).unwrap();
    assert_eq!((initial.slot, initial.pos[0]), (27, 1696.0895));
    let mut west = (PREFIX, initial.pos);
    for (target, end) in [(320, 4322), (206, 4552)] {
        let start = traj.len() - 1;
        let obj =
            obrrt_objectives::inverse::bind(&traj[start], &[], &throw_binding(target)?, None).expect("west escort");
        let (budget, policy) =
            obj.gen0_policies_with_buttons(&traj[start], ButtonConstraints::new(A_BUTTON, 0)?).remove(0);
        let mut mem = Mem::default();
        for _ in 0..budget {
            let pad = policy.pad(&traj[start..], &live.pads[traj[start].frame as usize..]);
            live.game.step_game(pad)?;
            live.pads.push(pad);
            let s = read_state(&live.game, live.pads.len() as u32, true);
            let b = bully(&s).unwrap();
            let ridge =
                s.objects().iter().find(|o| o.slot == 81 && o.bhv_name() == "bhvBitfsSinkingPlatforms").unwrap();
            let ptr = layout::addrs().gObjectPool + u32::from(ridge.slot) * layout::OBJECT_SIZE as u32;
            let floors = live.game.with_memory(|ram| geo::platform_floors(ram, ptr));
            if trace {
                eprintln!("{} {:?} {} {} {:?}", s.frame, b.pos, b.action, b.timer, s.pos);
            }
            if matches!(s.frame, 4032 | 4306 | 4322 | 4534 | 4552) {
                let [x, y, z] = b.pos;
                let floor = geo::floor_below(&floors, x.trunc(), z.trunc(), y + 78.).unwrap();
                assert!(floor > -3071. && (floor - y).abs() < 2., "f{} y={y} floor={floor}", s.frame);
            }
            assert_eq!((s.zone(), b.slot, b.id), ((19, 1), 27, initial.id));
            assert!(s.health > 0xff && (0..=3).contains(&b.action) && !floors.is_empty());
            if b.pos[0] < west.1[0] {
                west = (s.frame, b.pos);
            }
            let eta = obj.eta(&s, &traj[start], &mut mem);
            assert_ne!(eta, Eta::Lost);
            traj.push(s);
            if eta == Eta::Done {
                break;
            }
        }
        let last = traj.last().unwrap();
        assert_eq!(last.frame, end);
        assert_eq!(bully(last).unwrap().action, bullyfst::BULLY_ACT_CHASE);
        assert_eq!(last.health, 0x880);
    }
    eprintln!("west {west:?}");
    assert_eq!(west, (4534, [206.31088, -3065., 195.85358]));
    assert_eq!(bully(traj.last().unwrap()).unwrap().pos, [211.87892, -3064.9092, 180.97302]);
    assert_eq!(a_presses(&live.pads), 0);
    if let Some(dir) = std::env::var_os("BITFS_0XA_EXPORT") {
        let path = PathBuf::from(dir).join("v13_bully_escort_shelf_jp.m64");
        venturi::archive::write_m64_pads(path.to_str().unwrap(), &live.pads)?;
        assert_eq!(venturi::util::load_m64(path.to_str().unwrap())?, live.pads);
    }
    Ok(())
}

/// Isolated placements only. Never pass a modified game to the movie writer.
#[test]
fn diagnostic_bully_support() -> anyhow::Result<()> {
    use obrrt_core::layout::*;
    // Set the initial knockback only. All subsequent movement, floor
    // selection, recovery and death are performed by the JP game.
    fn knock(live: &mut Live, start: u32, pos: [f32; 3], yaw: i32, ticks: u32) -> anyhow::Result<Vec<St>> {
        let s = read_state(&live.game, start, true);
        let b = bully(&s).unwrap();
        assert_eq!(b.slot, 27);
        let base = addrs().gObjectPool as usize + b.slot as usize * OBJECT_SIZE;
        let ro = live.game.read_only_memory();
        let pristine = live.game.save_state();
        let mut bytes = pristine.as_bytes().to_vec();
        for (field, word) in [
            (OBJ_oPosX, pos[0].to_bits()),
            (OBJ_oPosY, pos[1].to_bits()),
            (OBJ_oPosZ, pos[2].to_bits()),
            (OBJ_oForwardVel, (3392. / SMALL_BULLY_RADIUS).to_bits()),
            (OBJ_oVelY, 0),
            (OBJ_oMoveAngleYaw, yaw as u32),
            (OBJ_oFaceAngleYaw, yaw as u32),
            (OBJ_oAction, bullyfst::BULLY_ACT_KNOCKBACK as u32),
        ] {
            let off = 44 + base + field - ro.len();
            bytes[off..off + 4].copy_from_slice(&word.to_le_bytes());
        }
        live.game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
        let mut trace = Vec::new();
        for f in start + 1..=start + ticks {
            live.game.step_game(GamePad::default())?;
            let s = read_state(&live.game, f, true);
            assert_eq!(bully(&s).unwrap().id, b.id);
            trace.push(s);
        }
        live.game.load_state(&pristine)?;
        Ok(trace)
    }
    if let Some(mut live) = load("v12_bully_escort_west_jp.m64")? {
        replay(&mut live, 3867, 3867)?;
        // The closest upper corner is still 983 units north of the shelf.
        // Test pure west and a diagonal toward its northeast corner.
        for yaw in [-16384, -6916] {
            let start = [768.9, -2149., -1289.];
            let flight = knock(&mut live, 3867, start, yaw, 22)?;
            for (i, s) in flight.iter().take(20).enumerate() {
                let b = bully(s).unwrap();
                let n = (i + 1) as f32;
                let distance = (b.pos[0] - start[0]).hypot(b.pos[2] - start[2]);
                assert!((distance - n * 3392. / SMALL_BULLY_RADIUS).abs() < 0.01);
                let fall = if i < 18 { 2. * n * (n + 1.) } else { 684. + 75. * (n - 18.) };
                assert_eq!(b.pos[1], start[1] - fall);
            }
            let crossing = bully(&flight[16]).unwrap();
            assert_eq!(crossing.pos[0] < 0., yaw == -16384);
            let landed = bully(&flight[21]).unwrap();
            assert_eq!((landed.action, landed.pos[1]), (100, -3071.));
            assert!(landed.pos[2] < -306.);
            eprintln!("rim yaw {yaw} tick 17 {:?}, tick 22 {:?}", crossing.pos, landed.pos);
        }
        for start in [[2860., -2764., 61.], [1200., -2457., -920.]] {
            let trace = knock(&mut live, 3867, start, -32768, 18)?;
            let peak = bully(&trace[8]).unwrap();
            assert!((peak.pos[1] - start[1] - 169.).abs() < 2.);
            assert!(bully(&trace[17]).unwrap().pos[2] > peak.pos[2]);
        }
    }
    if let Some(mut live) = load("v13_bully_escort_shelf_jp.m64")? {
        replay(&mut live, 4280, 4280)?;
        let crest = knock(&mut live, 4280, [513., -3009., 287.], -16384, 18)?;
        let death = crest.iter().find_map(|s| bully(s).filter(|b| b.action == 100).map(|b| (s.frame, b.pos)));
        eprintln!("west crest {death:?}");
        assert!(death.is_some());
        let trace = knock(&mut live, 4280, [251., -3057., 287.], -16384, 3)?;
        let b = bully(&trace[2]).unwrap();
        assert_eq!((b.action, b.pos[1]), (100, -3071.));
        assert!((135.0..136.0).contains(&b.pos[0]));
    }
    if let Some(mut live) = load("v5_track_full_hp_f3682_jp.m64")? {
        replay(&mut live, 3656, 3656)?;
        let trace = knock(&mut live, 3656, [-270., -2866., 80.], -16384, 45)?;
        let track = |s: &St| s.objects().iter().find(|o| o.bhv_name() == "bhvPlatformOnTrack").unwrap().pos;
        let east = track(&trace[0]);
        assert!(east[0] <= -608. && east[0] + 307. <= -301.);
        eprintln!("track f3657 {east:?}");
        let before = &trace[23];
        let after = &trace[33];
        let a = bully(before).unwrap();
        let b = bully(after).unwrap();
        assert!(a.pos[0] < -608. && a.pos[1] == -2867. && b.pos[1] == -2867.);
        assert!((track(before)[0] - track(after)[0] - 100.).abs() < 0.01);
        assert!((before.pos[0] - after.pos[0] - 100.).abs() < 0.01);
        assert!((a.pos[0] - b.pos[0]).abs() < 2.);
        assert_eq!(bully(&trace[44]).unwrap().action, 100);
    }
    Ok(())
}

/// Artificial one-tick lever experiments ONLY. No movie writer or shared game.
#[test]
fn diagnostic_pu_lift() -> anyhow::Result<()> {
    use obrrt_core::layout::*;
    use obrrt_objectives::inverse::{
        dyngeo::{TiltingPyramid, align_terrain_normal, pyramid_top_offset},
        lipsquish::{Ceilings, PYRAMID2_PIVOT as pivot, pyramid_carry},
    };
    let Some(mut live) = load("v9_bully_pole_f4251_jp.m64")? else {
        return Ok(());
    };
    let start = replay(&mut live, 3400, 3400)?.pop().unwrap();
    assert_eq!(start.vel, [0., -34., 0.]);
    let slot = start.floor_obj.unwrap();
    assert_eq!(start.objects().iter().find(|o| o.slot == slot).unwrap().pos, pivot);
    let p = addrs().gObjectPool as usize + slot as usize * OBJECT_SIZE;
    let m = addrs().gMarioStates as usize;
    let word = |game: &SM64Game, addr: usize| {
        game.with_memory(|ram| u32::from_le_bytes(ram[addr..addr + 4].try_into().unwrap()))
    };
    let mo = word(&live.game, m + MARIO_marioObj) as usize;
    assert_eq!(word(&live.game, mo + 0x214), p as u32);
    assert_eq!(word(&live.game, p + 0x10c), 1);
    assert_eq!(f32::from_bits(word(&live.game, p + 0x194)), 1000.);
    let pristine = live.game.save_state();
    let ro = live.game.read_only_memory();
    // Control: move only the rider state into the PU. The object used
    // for this tick's surface loading is still in the original universe.
    let mut arrival = pristine.as_bytes().to_vec();
    let off = 44 + m + MARIO_pos + 8 - ro.len();
    arrival[off..off + 4].copy_from_slice(&(start.pos[2] + 65536.).to_le_bytes());
    live.game.load_state(&sm64_binds::SaveState::from_bytes(arrival)?)?;
    for f in 3401..=3403 {
        live.game.step_game(GamePad::default())?;
        let s = read_state(&live.game, f, true);
        assert!(s.pos[2] > 64000.);
        assert_eq!(word(&live.game, mo + 0x214), if f == 3401 { p as u32 } else { 0 });
        assert_eq!(word(&live.game, p + 0x10c), u32::from(f < 3403));
        assert_eq!(s.floor_obj, if f == 3401 { Some(slot) } else { None });
    }
    for (px, pz, normal) in [
        (0, 1, [0.7, 0.1, 0.7]),
        (0, -1, [0.7, 0.1, -0.7]),
        (1, 1, [0.7, 0.1, 0.7]),
        (-1, 1, [-0.7, 0.1, 0.7]),
        (0, 2, [0.7, 0.1, 0.7]),
        (0, 3, [0.7, 0.1, 0.7]),
        (0, 4, [0.7, 0.1, 0.7]),
    ] {
        // Preserve the real pointer and latch from f3400. Inject the pose,
        // raw normal and matching old matrix, never the collision distance.
        let mut bytes = pristine.as_bytes().to_vec();
        let mut put = |addr: usize, v: f32| {
            assert!(addr >= ro.end);
            // SM64SAVE v1 omits the read-only region after its 44-byte header.
            let off = 44 + addr - ro.len();
            bytes[off..off + 4].copy_from_slice(&v.to_le_bytes());
        };
        let matrix = align_terrain_normal(normal);
        let offset = pyramid_top_offset(normal, [if px < 0 { 250. } else { -250. }, -250.]);
        let mut pos = [
            pivot[0] + offset[0] + px as f32 * 65536.,
            pivot[1] + offset[1],
            pivot[2] + offset[2] + pz as f32 * 65536.,
        ];
        pos[1] = Ceilings::new(normal, pivot).floor(pos[0], pos[1], pos[2]).unwrap();
        for i in 0..3 {
            put(m + MARIO_pos + 4 * i, pos[i]);
            put(mo + OBJ_oPosX + 4 * i, pos[i]);
            put(p + 0xf4 + 4 * i, normal[i]);
            for j in 0..3 {
                put(p + 0x21c + 16 * i + 4 * j, matrix[i][j]);
            }
        }
        live.game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
        let mut model = TiltingPyramid { normal, mario_on: true };
        let delta = pyramid_carry(&mut model, pivot, pos, true);
        live.game.step_game(GamePad::default())?;
        let s = read_state(&live.game, 3401, true);
        eprintln!(
            "PU ({px},{pz}) {normal:?} start {pos:?} delta {delta:?} live {:?} dy {} floor {} ceil {}",
            s.pos,
            s.pos[1] - pos[1],
            s.floor_y,
            s.ceil_y
        );
        assert!(f32::from_bits(word(&live.game, p + 0x15c)) > 65500.);
        assert_eq!(word(&live.game, mo + 0x214), 0);
        assert_eq!(word(&live.game, p + 0x10c), 1);
        assert!(
            live.game
                .with_memory(|ram| obrrt_core::geo::platform_floors(ram, p as u32).is_empty())
        );
        assert!(s.pos[1] > pos[1]);

        if pz == 4 {
            assert!(s.pos[1] > -1279.);
        }
        for i in 0..3 {
            assert_eq!(word(&live.game, p + 0xf4 + 4 * i), model.normal[i].to_bits());
            assert_eq!(s.pos[i], pos[i] + delta[i] + start.vel[i]);
        }
        live.game.step_game(GamePad::default())?;
        assert_eq!(word(&live.game, p + 0x10c), 0);
        assert_eq!(word(&live.game, mo + 0x214), 0);
    }
    Ok(())
}

#[test]
fn live_dry_ramp() -> anyhow::Result<()> {
    let Some(mut live) = load("v13_bully_escort_shelf_jp.m64")? else {
        return Ok(());
    };
    const PREFIX: u32 = 3815;
    let mut traj = replay(&mut live, PREFIX, PREFIX)?;
    live.pads.truncate(PREFIX as usize);
    let id = bully(&traj[0]).unwrap().id;
    // Check the static route against the loaded JP partition, including both
    // gaps in the deck and the difference in Z between the rim and shelf.
    live.game.with_memory(|ram| {
        use obrrt_core::geo::floor_at;
        for (x, z, y) in [
            (2860., 150., -2764.), (2860., -500., -2457.), (2450., -750., -2457.),
            (2450., -500., -3071.), (1600., -500., -2457.), (1600., -750., -3071.),
            (768., -1289., -2149.), (0., -1289., -3071.), (0., -306., -2866.),
        ] {
            let floor = floor_at(ram, x, -2100., z).unwrap();
            assert!((floor.y - y).abs() < 0.001, "({x}, {z}) floor {}", floor.y);
        }
        for (x, z) in [(2860., -125.), (1200., -1100.)] {
            let floor = floor_at(ram, x, -2100., z).unwrap();
            assert!((0.766..0.769).contains(&floor.normal[1]));
        }
    });
    let mut west = (PREFIX, f32::INFINITY);
    let trace = std::env::var_os("BITFS_0XA_TRACE").is_some();
    for (target, end) in [(2990, 4008), (768, 4475)] {
        let start = traj.len() - 1;
        let obj = obrrt_objectives::inverse::bind(&traj[start], &[], &throw_binding(target)?, None).unwrap();
        let (budget, policy) =
            obj.gen0_policies_with_buttons(&traj[start], ButtonConstraints::new(A_BUTTON, 0)?).remove(0);
        let mut mem = Mem::default();
        for _ in 0..budget {
            let pad = policy.pad(&traj[start..], &live.pads[traj[start].frame as usize..]);
            live.game.step_game(pad)?;
            live.pads.push(pad);
            let s = read_state(&live.game, live.pads.len() as u32, true);
            let b = bully(&s).unwrap();
            let [x, y, z] = b.pos;
            assert_eq!((s.zone(), b.slot, b.id), ((19, 1), 27, id));
            assert!((0..=3).contains(&b.action) && s.health > 0xff);
            if x < west.1 {
                west = (s.frame, x);
            }
            if trace {
                eprintln!(
                    "f{} {:?} {} {} Mario {:?} {:x} hp {:x} coins {}",
                    s.frame, b.pos, b.action, b.timer, s.pos, s.action, s.health, s.coins
                );
            }
            if matches!(s.frame, 3977 | 4008 | 4399 | 4457 | 4475) {
                let floor = live.game.with_memory(|ram| obrrt_core::geo::floor_at(ram, x, y, z)).unwrap();
                let deck = if s.frame <= 4008 { -2457. } else { -2149. };
                assert_eq!(y, deck);
                assert!((floor.y - y).abs() < 0.001);
                assert!(z <= if deck == -2457. { -306. } else { -1289. });
            }
            let eta = obj.eta(&s, &traj[start], &mut mem);
            assert_ne!(eta, Eta::Lost);
            traj.push(s);
            if eta == Eta::Done {
                break;
            }
        }
        let s = traj.last().unwrap();
        let b = bully(s).unwrap();
        assert_eq!((s.frame, b.action, b.timer), (end, bullyfst::BULLY_ACT_CHASE, 0));
    }
    let last = traj.last().unwrap();
    assert_eq!((last.health, last.coins, last.stars), (0x780, 4, 0));
    assert_eq!(west.0, 4457);
    assert!((768. ..769.).contains(&west.1));
    assert_eq!(a_presses(&live.pads), 0);
    if let Some(dir) = std::env::var_os("BITFS_0XA_EXPORT") {
        let path = PathBuf::from(dir).join("v14_bully_dry_ramp_jp.m64");
        venturi::archive::write_m64_pads(path.to_str().unwrap(), &live.pads)?;
        assert_eq!(venturi::util::load_m64(path.to_str().unwrap())?, live.pads);
    }
    Ok(())
}

/// Rebuild the entire extension from the v15 shelf, without reading a
/// v16 input. The reference is optional so a fresh checkout can replay it.
#[test]
fn v16_track_to_pyramid() -> anyhow::Result<()> {
    let Some(mut live) = load("../ds_swarm/shared_notes/v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64")? else {
        return Ok(());
    };
    assert_eq!(live.pads.len(), 4726);
    let mut traj = replay(&mut live, 4726, 4726)?;
    let binding = throw_binding(-1945)?;
    let obj = obrrt_objectives::inverse::bind(&traj[0], &[], &binding, None).expect("shelf binds");
    let Some(obrrt_core::Budget::Policy { limit, policy }) = obj.fixed() else {
        panic!("expected a fixed zero-A policy");
    };
    assert!(limit >= 6000 - 4726);
    let mut done = None;
    for f in 4727..=6000 {
        let pad = policy.pad(&traj, &live.pads[4726..]);
        live.game.step_game(pad)?;
        live.pads.push(pad);
        let s = read_state(&live.game, f, true);
        let b = bully(&s).expect("live bully");
        assert_eq!(b.slot, 27);
        assert!((0..=3).contains(&b.action) && s.health >= 0x100, "f{f}");
        if f == 5832 || f == 5916 {
            assert_eq!(s.floor_obj, Some(85), "f{f} Mario {:?} bully {:?}", s.pos, b.pos);
            let t = s.objects().iter().find(|o| o.slot == 85).unwrap();
            assert!(obrrt_objectives::inverse::lipsquish::track_supports(t.pos, b.pos[0], b.pos[2]));
            assert_eq!(b.pos[1], -2867.);
        }
        if f == 5926 {
            assert!((b.pos[0] + 1645.545).abs() < 0.01 && (b.pos[2] + 410.049).abs() < 0.01);
            assert_eq!(b.pos[1], -2918.);
        }
        if f == 5948 || f == 6000 {
            assert_eq!(s.floor_obj, Some(84));
            assert_eq!(s.health, 0x280);
        }
        match obj.eta(&s, &traj[0], &mut Mem::default()) {
            Eta::Done => { done.get_or_insert(f); }
            Eta::Lost => panic!("lost f{f}, Mario {:?}, bully {:?}", s.pos, b.pos),
            _ => {}
        }
        traj.push(s);
    }
    assert_eq!(a_presses(&live.pads), 0);
    assert_eq!(done, Some(5996));
    if let Some(dir) = runs_dir() {
        let file = dir.join("../ds_swarm/shared_notes/v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64");
        if file.is_file() {
            let reference = venturi::util::load_m64(file.to_str().unwrap())?;
            assert_eq!(live.pads.len(), reference.len());
            assert_eq!(live.pads.iter().zip(&reference).position(|(a, b)| a != b), None);
        }
    }
    Ok(())
}

/// Backward diagnostic only. Start each experiment from the full f6000
/// game. Place the pair under the east face and let the engine compute
/// the collision, floor, ceiling, input bits and action transitions.
#[test]
fn v16_diagnostic_steep_hit() -> anyhow::Result<()> {
    use obrrt_core::layout::*;
    let Some(mut live) = load("../ds_swarm/shared_notes/v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64")? else {
        return Ok(());
    };
    let start = replay(&mut live, 6000, 6000)?.pop().unwrap();
    assert_eq!(start.floor_obj, Some(84));
    assert_eq!(bully(&start).unwrap().action, 0);
    let m = addrs().gMarioStates as usize;
    let pool = addrs().gObjectPool as usize;
    let b = pool + 27 * OBJECT_SIZE;
    let mo = live.game.with_memory(|ram| {
        let i = m + MARIO_marioObj;
        u32::from_le_bytes(ram[i..i + 4].try_into().unwrap()) as usize
    });
    let ro = live.game.read_only_memory();
    let pristine = live.game.save_state();
    for (slot, pivot) in [(84, -1945f32), (83, -2866.)] {
        let p = pool + slot * OBJECT_SIZE;
        let mut shot = |dx: i32, dy: i32, gap: i32, tilt: f32, pu: i32| -> anyhow::Result<bool> {
            let mut bytes = pristine.as_bytes().to_vec();
            let mut put = |addr: usize, word: u32| {
                assert!(addr >= ro.end);
                let off = 44 + addr - ro.len();
                bytes[off..off + 4].copy_from_slice(&word.to_le_bytes());
            };
            // Rotate to the south face for the artificial PU-speed control.
            let axis = if pu == 0 { 0 } else { 2 };
            let speed = if pu == 0 { 18.2f32 } else {
                ((65536. * pu as f64 + 2.35) * 53. / 219.) as f32
            };
            let mut pos = [pivot, -3071. + dy as f32, -715.];
            pos[axis] += dx as f32;
            let mut normal = [0., 0.93, 0.];
            normal[axis] = -tilt;
            for (i, v) in pos.into_iter().enumerate() {
                for base in [m + MARIO_pos, mo + OBJ_oPosX, mo + 0x20] {
                    put(base + 4 * i, v.to_bits());
                }
                put(b + OBJ_oPosX + 4 * i, (v - if i == axis { gap as f32 } else { 0. }).to_bits());
                put(b + OBJ_oVelX + 4 * i, (if i == axis { speed } else { 0. }).to_bits());
                put(p + 0xf4 + 4 * i, normal[i].to_bits());
            }
            put(mo + 0x214, 0);
            put(m + MARIO_action, 0x0400_0440);
            put(m + MARIO_forwardVel, 0);
            put(b + OBJ_oForwardVel, speed.to_bits());
            put(b + OBJ_oMoveAngleYaw, if pu == 0 { 0x4000 } else { 0 });
            live.game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
            live.game.step_game(GamePad::default())?;
            let s = read_state(&live.game, 6001, true);
            let (input, prev) = live.game.with_memory(|ram| {
                let i = m + MARIO_prevAction;
                (ram[m + 2], u32::from_le_bytes(ram[i..i + 4].try_into().unwrap()))
            });
            if dx == 160 && tilt < 0.27 {
                assert_ne!(input & 0x40, 0);
                assert_eq!(s.ceil_normal[1] > -0.5, tilt == 0.263);
            }
            let released = input & 0x40 != 0 && prev == 0x20339 && s.action == ACT_IDLE
                && s.forward_vel.abs() > 32.;
            if released {
                assert_eq!(s.ceil_obj, Some(slot as u16));
                assert!(s.ceil_normal[axis] > 0.4 && s.ceil_normal[1] > -0.5);
                assert_eq!(s.vel[1], 0.);
                if pu == 0 {
                    assert!((s.forward_vel.abs() - bullyfst::full_charge_fst()).abs() < 0.01);
                } else {
                    assert!((s.forward_vel + 65536. * pu as f32 + 2.35).abs() < 0.1);
                }
                live.game.step_game(GamePad::default())?;
                let next = read_state(&live.game, 6002, true);
                assert_eq!(next.action, 0x0100_088c);
                assert!(next.floor_obj.is_none() && next.pos[1] <= s.pos[1]);
                if pu > 0 {
                    let z = if pu == 4 { 261621.53 } else { -522.5 };
                    assert!((next.pos[2] - z).abs() < 0.1);
                }
            }
            Ok(released)
        };
        for pu in 1..=4 {
            assert!(shot(125, 101, 50, 0.36, pu)?);
        }
        // Both set INPUT_SQUISHED. Only the steeper face releases.
        assert!(!shot(160, 101, 50, 0.262, 0)?);
        assert!(shot(160, 101, 50, 0.263, 0)?);
        // Independent one-unit slices, not a Cartesian product.
        for dx in 70..=164 {
            assert_eq!(shot(dx, 101, 50, 0.36, 0)?, (114..=139).contains(&dx), "dx {dx}");
        }
        for dy in 95..=145 {
            assert_eq!(shot(125, dy, 50, 0.36, 0)?, (101..=142).contains(&dy), "dy {dy}");
        }
        for gap in 1..=110 {
            assert_eq!(shot(125, 101, gap, 0.36, 0)?, (1..=61).contains(&gap), "gap {gap}");
        }
        for tilt in 20..=54 {
            assert_eq!(shot(125, 101, 50, tilt as f32 / 100., 0)?, (33..=40).contains(&tilt), "tilt {tilt}");
        }
    }
    // Separate lever control. Keep the genuine f6000 pointer and latch.
    // Displace the rider and object, leaving the graphics position alone.
    let p = pool + 84 * OBJECT_SIZE;
    for (k, expected) in [-2473.144, -2006.471, -1539.798, -1073.124].into_iter().enumerate() {
        for normal in [None, Some([-0.35, 0.94, 0.]), Some([0.7, 0.1, 0.7])] {
            let mut bytes = pristine.as_bytes().to_vec();
            let mut put = |addr: usize, v: f32| {
                assert!(addr >= ro.end);
                let off = 44 + addr - ro.len();
                bytes[off..off + 4].copy_from_slice(&v.to_le_bytes());
            };
            if let Some(n) = normal {
                let matrix = obrrt_objectives::inverse::dyngeo::align_terrain_normal(n);
                for i in 0..3 {
                    put(p + 0xf4 + 4 * i, n[i]);
                    for j in 0..3 {
                        put(p + 0x21c + 16 * i + 4 * j, matrix[i][j]);
                    }
                }
            }
            for base in [m + MARIO_pos, mo + OBJ_oPosX] {
                put(base + 8, start.pos[2] + 65536. * (k + 1) as f32);
            }
            live.game.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
            live.game.step_game(GamePad::default())?;
            let s = read_state(&live.game, 6001, true);
            let y = if normal == Some([0.7, 0.1, 0.7]) { expected } else { start.pos[1] };
            assert!((s.pos[1] - y).abs() < 0.02, "PU {} {normal:?} {:?}", k + 1, s.pos);
            assert_eq!(s.action, 0x0100_088c);
            assert!(s.floor_obj.is_none());
        }
    }
    Ok(())
}
