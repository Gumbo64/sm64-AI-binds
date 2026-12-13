//! Live US WASM checks of `Coins::ShellMeadowSweep` on the SL k=42 meadow
//! (`seed_k42_30bags_101628.m64`: the shell lands at f101628 with 10 coins,
//! five reds and 29 awake Moneybags; the target is 93 coins and then Red #6,
//! `93 -> 95`, by f101813, which is when the v135 WR takes it).
//!
//! Frame F is the state after F inputs. Skipped unless the local US ROM and
//! the shared-notes movies are present. No test here pokes memory: every
//! state is reached by playing inputs from power-on.

use std::fmt::Write as _;
use std::path::{Path, PathBuf};

use obrrt_core::{GamePad, Obj, St, read_state};
use obrrt_objectives::extra::collectibles::{shell_route, shell_scene};
use sm64_binds::{SM64Game, SM64GameGenerator};

const NOTES: &str = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes";
const SEED: &str = "seed_k42_30bags_101628.m64";
const WR: &str = "us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64";
/// The k42 seed's shell landing; the v135 WR lands 22 frames later.
const LANDING: u32 = 101_628;
const WR_LANDING: u32 = 101_650;
/// The v135 WR's sixth red (`93 -> 95`): the frame k42 has to beat.
const WR_RED6: u32 = 101_813;

fn find_asset(relative: &str) -> Option<PathBuf> {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|root| root.join(relative))
        .chain(std::iter::once(Path::new("/workspaces/sm64-combined/sm64-AI-binds").join(relative)))
        .find(|path| path.is_file())
}

fn note(name: &str) -> Option<PathBuf> {
    let p = Path::new(NOTES).join(name);
    p.is_file().then_some(p)
}

/// The US game, or `None` (with a note) when the ROM is not here.
fn boot() -> anyhow::Result<Option<&'static SM64GameGenerator>> {
    let Some(rom) = find_asset("baserom.us.z64") else {
        eprintln!("k42 meadow live test skipped: no baserom.us.z64");
        return Ok(None);
    };
    Ok(Some(Box::leak(Box::new(obrrt_core::version::generator(rom.to_str().unwrap())?))))
}

fn is_coin(o: &Obj) -> bool {
    o.interact_type == obrrt_core::layout::INTERACT_COIN
}

fn bag(o: &Obj) -> bool {
    o.bhv_name() == "bhvMoneybag" && (1..4).contains(&o.action)
}

fn bags(s: &St) -> usize {
    s.objects().iter().filter(|o| bag(o)).count()
}

fn airborne(s: &St) -> bool {
    s.action & obrrt_core::layout::ACT_FLAG_AIR != 0
}

/// The states `from..=to` of `pads` played from power-on, with objects.
fn states(generator: &SM64GameGenerator, pads: &[GamePad], from: usize, to: usize) -> anyhow::Result<(SM64Game, Vec<St>)> {
    let mut game = generator.create_game()?;
    for &pad in &pads[..from] {
        game.step_game(pad)?;
    }
    let mut out = vec![read_state(&game, from as u32, true)];
    for (i, &pad) in pads.iter().enumerate().take(to.min(pads.len())).skip(from) {
        game.step_game(pad)?;
        out.push(read_state(&game, i as u32 + 1, true));
    }
    Ok((game, out))
}

/// One row per frame: Mario, then where the bags are relative to him
/// (centroid distance, RMS spread, how many are within the 157 contact
/// radius and how many of those overlap him vertically), then the coin
/// objects that left the pool that frame.
fn row(out: &mut String, prev: &St, s: &St, pad: GamePad) {
    let objs = s.objects();
    let coins = objs.iter().filter(|o| is_coin(o)).count();
    let near = objs.iter().filter(|o| is_coin(o) && (o.pos[1] - s.pos[1]).abs() <= 500.0 && s.hdist(o.pos) <= 1600.0).count();
    let bl: Vec<&Obj> = objs.iter().filter(|o| bag(o)).collect();
    let n = bl.len().max(1) as f32;
    let (cx, cz) = (bl.iter().map(|o| o.pos[0]).sum::<f32>() / n, bl.iter().map(|o| o.pos[2]).sum::<f32>() / n);
    let rms = (bl.iter().map(|o| (o.pos[0] - cx).powi(2) + (o.pos[2] - cz).powi(2)).sum::<f32>() / n).sqrt();
    let inr = bl.iter().filter(|o| s.hdist(o.pos) <= 157.0).count();
    let hit = bl.iter().filter(|o| s.hdist(o.pos) <= 157.0 && o.pos[1] < s.pos[1] + 160.0 && o.pos[1] + 60.0 > s.pos[1]).count();
    writeln!(
        out,
        "{} c={} r={} pos=({:.0},{:.0},{:.0}) yaw={} vel={:?} act={:#x} v={:.1} {} bags={} [d={:.0} rms={:.0} in={} hit={}] coins={}/{} cf={} rng={:04x} pad=({},{},{:04x})",
        s.frame, s.coins, s.red_coins, s.pos[0], s.pos[1], s.pos[2], s.yaw, s.vel, s.action, s.forward_vel,
        if airborne(s) { "air" } else { "gnd" }, bl.len(), (cx - s.pos[0]).hypot(cz - s.pos[2]), rms, inr, hit,
        near, coins, s.cam_selection, s.rng_seed, pad.stick_x, pad.stick_y, pad.button,
    )
    .unwrap();
    if s.coins != prev.coins {
        for o in prev.objects().iter().filter(|o| is_coin(o)) {
            let gone = !objs.iter().any(|n| n.slot == o.slot && n.bhv == o.bhv && n.timer > o.timer);
            if gone && prev.hdist(o.pos) < 400.0 {
                writeln!(out, "   +pick slot={} {} age={} at=({:.0},{:.0},{:.0}) d={:.0}", o.slot, o.bhv_name(), o.timer, o.pos[0], o.pos[1], o.pos[2], prev.hdist(o.pos)).unwrap();
            }
        }
    }
}

/// `K42_TRACE=a.m64,b.m64 [K42_FROM=101628 K42_TO=101850 K42_OUT=/tmp K42_DUMP=f1,f2]`:
/// per-frame rows and coin pickups of each movie, and at the `K42_DUMP`
/// frames every bag and every object within 450 of Mario. Diagnostic only.
#[test]
#[ignore]
fn trace() -> anyhow::Result<()> {
    let Ok(list) = std::env::var("K42_TRACE") else { return Ok(()) };
    let Some(generator) = boot()? else { return Ok(()) };
    let from: usize = std::env::var("K42_FROM").map_or(LANDING as usize, |v| v.parse().unwrap());
    let to: usize = std::env::var("K42_TO").map_or(101_850, |v| v.parse().unwrap());
    let dump: Vec<u32> = std::env::var("K42_DUMP").map_or(vec![], |v| v.split(',').map(|x| x.parse().unwrap()).collect());
    let dir = std::env::var("K42_OUT").unwrap_or_else(|_| "/tmp".into());
    for name in list.split(',') {
        let path = note(name).unwrap_or_else(|| PathBuf::from(name));
        let pads = venturi::util::load_m64(path.to_str().unwrap())?;
        let from = from.min(pads.len());
        let (_, st) = states(generator, &pads, from, to)?;
        let mut out = String::new();
        for (i, w) in st.windows(2).enumerate() {
            let s = &w[1];
            row(&mut out, &w[0], s, pads[from + i]);
            if dump.contains(&s.frame) {
                for o in s.objects().iter().filter(|o| s.hdist(o.pos) < 450.0 || o.bhv_name() == "bhvMoneybag") {
                    writeln!(
                        out,
                        "   obj slot={} {} act={} t={} pos=({:.0},{:.0},{:.0}) st={:x} it={:x} d={:.0}",
                        o.slot, o.bhv_name(), o.action, o.timer, o.pos[0], o.pos[1], o.pos[2], o.interact_status, o.interact_type, s.hdist(o.pos)
                    )
                    .unwrap();
                }
            }
        }
        let file = format!("{dir}/k42_trace_{}.txt", path.file_stem().unwrap().to_string_lossy());
        std::fs::write(&file, out)?;
        eprintln!("wrote {file} ({} inputs)", pads.len());
    }
    Ok(())
}

/// The route planner's forecast against the real game over `st`: for every
/// window of [`shell_route::HORIZON`] grounded riding frames, the model
/// replays the movie's own yaw steps from the window's first state. Returns
/// (windows, pickups forecast, pickups made, mean end-position error).
fn fidelity(st: &[St], verbose: bool) -> (usize, usize, i32, f32) {
    let h = shell_route::HORIZON;
    let (mut n, mut model, mut real, mut err) = (0usize, 0usize, 0i32, 0.0f32);
    for i in 2..st.len().saturating_sub(h) {
        let s = &st[i];
        if !s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) || st[i..=i + h].iter().any(airborne) {
            continue;
        }
        let rates: Vec<i32> = (0..h).map(|k| st[i + k + 1].yaw.wrapping_sub(st[i + k].yaw) as i32).collect();
        let (picks, end) = shell_route::forecast(&shell_scene(s, Some(&st[i - 1]), Some(&st[i - 2])), &rates);
        let got = (st[i + h].coins - s.coins) as i32;
        let e = st[i + h].hdist(end);
        if verbose {
            eprintln!("f{} v={:.1} model={} game={} end_err={:.0}", s.frame, s.forward_vel, picks.len(), got, e);
        }
        n += 1;
        model += picks.len();
        real += got;
        err += e;
    }
    (n, model, real, err / n.max(1) as f32)
}

/// `K42_AUDIT=movie.m64 [K42_FROM K42_TO K42_VERBOSE=1]`: [`fidelity`] of any
/// movie's span. Diagnostic only.
#[test]
#[ignore]
fn model_audit() -> anyhow::Result<()> {
    let Ok(name) = std::env::var("K42_AUDIT") else { return Ok(()) };
    let Some(generator) = boot()? else { return Ok(()) };
    let from: usize = std::env::var("K42_FROM").map_or(LANDING as usize, |v| v.parse().unwrap());
    let to: usize = std::env::var("K42_TO").map_or(WR_RED6 as usize, |v| v.parse().unwrap());
    let path = note(&name).unwrap_or_else(|| PathBuf::from(&name));
    let pads = venturi::util::load_m64(path.to_str().unwrap())?;
    let (_, st) = states(generator, &pads, from, to)?;
    let (n, model, real, err) = fidelity(&st, std::env::var_os("K42_VERBOSE").is_some());
    eprintln!("audit {name}: {n} grounded windows, model picks {model} vs game {real}, mean end error {err:.1}u");
    Ok(())
}

/// The v135 WR's own meadow, which the k42 line has to beat: the splits the
/// report quotes, and the planner's model checked against the WR's sweep.
#[test]
fn wr_meadow_splits_and_model_fidelity() -> anyhow::Result<()> {
    let (Some(generator), Some(wr)) = (boot()?, note(WR)) else {
        eprintln!("k42 meadow live test skipped: no {WR}");
        return Ok(());
    };
    let pads = venturi::util::load_m64(wr.to_str().unwrap())?;
    let (from, to) = (WR_LANDING as usize, 102_400usize);
    let (_, st) = states(generator, &pads, from, to)?;
    let at = |f: u32| &st[(f as usize) - from];
    let first = |pred: &dyn Fn(&St) -> bool| st.iter().find(|s| pred(s)).map(|s| s.frame);
    let splits = (
        first(&|s| s.red_coins == 6),
        first(&|s| s.red_coins == 7),
        first(&|s| s.red_coins == 8),
        first(&|s| s.coins >= 100),
        first(&|s| s.level != 10),
    );
    let land = at(WR_LANDING);
    eprintln!(
        "WR: landing coins={} reds={} bags={} v={:.1} | bags t+50={} t+80={} | coins t+50={} t+80={} t+110={} t+130={} t+160={} | red6/red7/red8/100c/exit={splits:?}",
        land.coins, land.red_coins, bags(land), land.forward_vel, bags(at(WR_LANDING + 50)), bags(at(WR_LANDING + 80)),
        at(WR_LANDING + 50).coins, at(WR_LANDING + 80).coins, at(WR_LANDING + 110).coins, at(WR_LANDING + 130).coins, at(WR_LANDING + 160).coins
    );

    // The landing: all 29 bags awake, ten coins, five reds, shell nearly stopped.
    assert_eq!((land.coins, land.red_coins, bags(land)), (10, 5, 29));
    assert!(land.forward_vel < 3.0 && !airborne(land));
    // Stage 1: 93 coins, then the sixth red makes 95, 163 frames after landing.
    assert_eq!(splits.0, Some(WR_RED6));
    assert_eq!((at(WR_RED6 - 1).coins, at(WR_RED6).coins), (93, 95));
    assert_eq!((bags(at(WR_LANDING + 50)), bags(at(WR_LANDING + 80))), (9, 2));
    // Stage 2: the last two reds and the hundredth coin four frames after
    // the eighth red (one merged cutscene), then out of the course.
    assert_eq!((splits.1, splits.2, splits.3), (Some(101_831), Some(101_939), Some(101_943)));
    assert!(splits.4.is_some_and(|f| f <= 102_381), "{:?}", splits.4);

    // Model fidelity on the WR's ground sweep.
    let (n, model, real, err) = fidelity(&st[..=(WR_RED6 as usize - from)], false);
    eprintln!("WR f{WR_LANDING}..{WR_RED6}: {n} grounded windows, model picks {model} vs game {real}, mean end error {err:.1}u");
    assert!(n >= 60);
    assert!(err < 25.0, "shell kinematics drifted: {err}");
    // The forecast is conservative: it never invents pickups, and misses
    // about a tenth (bag bursts are not modelled as coin sources).
    assert!(model as i32 <= real && model as f32 >= 0.85 * real as f32, "pickup forecast {model} vs game {real}");
    Ok(())
}

fn sweep(st: &St) -> Option<std::sync::Arc<dyn obrrt_core::Objective>> {
    let mut out = Vec::new();
    obrrt_objectives::extra::collectibles::generate_level(st, &mut out);
    out.into_iter().find(|o| o.kind() == "Coins::ShellMeadowSweep" && o.base_criteria(st))
}

/// Follow the short-hop genome while it is offered. Use the raw policy
/// list because materialization coalesces identical inputs at rebinds.
#[test]
fn short_hop_cloud_from_k42_landing() -> anyhow::Result<()> {
    let (Some(generator), Some(seed)) = (boot()?, note(SEED)) else { return Ok(()) };
    let pads = venturi::util::load_m64(seed.to_str().unwrap())?;
    let (mut game, mut history) = states(generator, &pads, LANDING as usize, LANDING as usize)?;
    let mut played = Vec::new();
    while played.len() < 520 && history.last().unwrap().red_coins == 5 {
        let start = played.len();
        let obj = sweep(&history[start]).expect("active sweep");
        let policies = obj.gen0_policies(&history[start]);
        let (limit, policy) = if bags(&history[start]) > 12 {
            policies.get(2).unwrap_or(&policies[0])
        } else {
            &policies[0]
        };
        let mut mem = obrrt_core::Mem::default();
        obj.eta(&history[start], &history[start], &mut mem);
        while played.len() < 520 && played.len() - start < *limit {
            let pad = policy.pad(&history[start..], &played[start..]);
            game.step_game(pad)?;
            played.push(pad);
            let s = read_state(&game, LANDING + played.len() as u32, true);
            assert_eq!(s.cam_selection & 4, 4);
            assert!(s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL));
            let eta = obj.eta(&s, &history[start], &mut mem);
            history.push(s);
            if !matches!(eta, obrrt_core::Eta::Frames(_)) {
                break;
            }
        }
    }
    for t in [33, 38, 50, 80, 110, 130, 160] {
        let s = &history[t];
        eprintln!("short hop t+{t}: {} coins, {} bags, fv={:.1}", s.coins, bags(s), s.forward_vel);
    }
    let end = history.last().unwrap();
    let before = &history[history.len() - 2];
    eprintln!("short hop f{} {}c r{} -> f{} {}c r{}", before.frame, before.coins, before.red_coins, end.frame, end.coins, end.red_coins);
    assert_eq!((before.coins, before.red_coins, end.coins, end.red_coins), (93, 5, 95, 6));
    assert_eq!(end.frame, before.frame + 1);
    assert_eq!((end.level, end.area, end.stars), (10, 1, 89));
    let mut movie = pads;
    movie.extend_from_slice(&played);
    replay_parity(generator, &movie, end)?;
    if let Ok(dir) = std::env::var("K42_OUT") {
        venturi::speed::write_m64(&format!("{dir}/k42_short.m64"), &movie)?;
    }
    assert!(history[15..33].iter().all(airborne));
    assert!(history[33..38].iter().all(|s| !airborne(s)));
    assert!(history[38..50].iter().all(airborne));
    assert!(history[50..=160].iter().all(|s| !airborne(s)));
    assert!(history[50].forward_vel >= 28.0);
    assert!(history[80].coins >= 35 && history[110].coins >= 57);
    Ok(())
}

/// A run of the sweep's routed gen-0 policy from the k42 landing.
struct Run {
    /// Every input from power-on.
    pads: Vec<GamePad>,
    /// The state after each frame from the landing on.
    states: Vec<St>,
    /// The frame of the sixth red.
    red6: Option<u32>,
}

/// Chains the sweep's own gen-0 policy from the k42 landing: the first
/// individual the GA evaluates at each re-bind of the directive, replayed
/// through the directive's overlay, with no search at all.
fn routed_run(limit: u32) -> anyhow::Result<Option<Run>> {
    let (Some(generator), Some(seed)) = (boot()?, note(SEED)) else {
        eprintln!("k42 meadow live test skipped: no {SEED}");
        return Ok(None);
    };
    let mut pads = venturi::util::load_m64(seed.to_str().unwrap())?;
    assert_eq!(pads.len(), LANDING as usize);
    let (mut game, mut states) = states(generator, &pads, LANDING as usize, LANDING as usize)?;
    let mut probe = generator.create_game()?;
    let mut log = String::new();
    let mut red6 = None;
    loop {
        let st = states.last().unwrap().clone();
        if st.frame >= LANDING + limit || st.red_coins != 5 {
            break;
        }
        let Some(obj) = sweep(&st) else {
            eprintln!("the sweep dropped out at f{} (coins {}, action {:#x})", st.frame, st.coins, st.action);
            break;
        };
        let plans = obrrt_search::ga::materialize_gen0_policies(obj.as_ref(), &st, &game, &mut probe)?;
        if st.frame == LANDING {
            assert!(plans.len() >= 2, "stack policies collapsed to one input sequence");
        }
        let Some(plan) = plans.first().filter(|p| !p.is_empty()) else { break };
        for &pad in plan {
            game.step_game(pad)?;
            pads.push(pad);
            let prev = states.last().unwrap();
            let next = read_state(&game, prev.frame + 1, true);
            row(&mut log, prev, &next, pad);
            if next.red_coins == 6 && red6.is_none() {
                red6 = Some(next.frame);
            }
            states.push(next);
        }
    }
    if let Ok(dir) = std::env::var("K42_OUT") {
        std::fs::write(format!("{dir}/k42_routed.txt"), &log)?;
        venturi::speed::write_m64(&format!("{dir}/k42_routed.m64"), &pads)?;
    }
    Ok(Some(Run { pads, states, red6 }))
}

/// The routed sweep, live from the k42 landing with no search:
///
/// - it is never knocked off the shell (hidden bags, snowmen, signs, walls);
/// - it reaches exactly 93 coins and then takes Red #6 for 95;
/// - the recorded inputs replay to the same state from power-on.
///
/// It does not reach the red by the WR's f101813: see
/// `docs/ASTRA_US_SL_K42_HOP1_SYNC.md` for the measured gap. The frame
/// asserted here is a regression bound on the zero-search seed, not a claim.
#[test]
fn routed_sweep_from_k42_landing() -> anyhow::Result<()> {
    let Some(run) = routed_run(520)? else { return Ok(()) };
    let at = |t: u32| &run.states[(t as usize).min(run.states.len() - 1)];
    let end = run.states.last().unwrap();
    eprintln!(
        "routed k42 (no search): coins t+50={} t+80={} t+110={} t+130={} t+160={} | bags t+30={} t+45={} t+50={} t+80={} | red6={:?} end f{} coins={} reds={}",
        at(50).coins, at(80).coins, at(110).coins, at(130).coins, at(160).coins,
        bags(at(30)), bags(at(45)), bags(at(50)), bags(at(80)), run.red6, end.frame, end.coins, end.red_coins
    );
    let land = at(0);
    assert_eq!((land.level, land.coins, land.red_coins, bags(land)), (10, 10, 5, 29));

    // Check both supply and pickups. Chasing the last bags alone can
    // leave the rider well outside the falling coins.
    assert!(bags(at(45)) <= 14, "lost the stack: {} bags at t+45", bags(at(45)));
    assert!(bags(at(50)) <= 12 && bags(at(80)) <= 3);
    assert!(at(50).coins >= 22 && at(80).coins >= 26);
    assert!(at(110).coins >= 48 && at(130).coins >= 56 && at(160).coins >= 78);
    // Never off the shell, never out of the course.
    for s in &run.states {
        assert_eq!(s.cam_selection & 4, 4, "camera mode at f{}", s.frame);
        assert!(s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL), "off the shell at f{} (action {:#x})", s.frame, s.action);
        assert_eq!(s.level, 10);
    }
    // The count is exact: 93, then the red.
    let red6 = run.red6.expect("the sixth red");
    let before = at(red6 - LANDING - 1);
    assert_eq!((before.coins, before.red_coins), (93, 5));
    assert_eq!((end.frame, end.coins, end.red_coins), (red6, 95, 6));
    assert_eq!((end.area, end.stars), (1, 89));
    let [x, y, z] = end.pos;
    assert!((-690.0..=-360.0).contains(&x) && (900.0..=1150.0).contains(&y) && (-5490.0..=-5160.0).contains(&z));
    assert!(red6 <= 101_882, "the zero-search seed regressed: Red #6 at f{red6}");

    // The inputs alone reproduce it from power-on.
    let Some(generator) = boot()? else { return Ok(()) };
    replay_parity(generator, &run.pads, end)
}

fn replay_parity(generator: &SM64GameGenerator, pads: &[GamePad], end: &St) -> anyhow::Result<()> {
    let mut game = generator.create_game()?;
    for &pad in pads {
        game.step_game(pad)?;
    }
    assert_eq!(pads.len(), end.frame as usize);
    let replay = read_state(&game, pads.len() as u32, false);
    assert_eq!((replay.coins, replay.red_coins, replay.pos, replay.rng_seed), (end.coins, end.red_coins, end.pos, end.rng_seed));
    assert_eq!((replay.stars, replay.cam_selection & 4), (89, 4));
    Ok(())
}
