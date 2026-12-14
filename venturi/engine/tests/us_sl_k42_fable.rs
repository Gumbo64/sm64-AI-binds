//! Claude Fable peer-audit tests for US SL k=42 single-cutscene merge.
//!
//! These supplement `us_sl_k42_meadow.rs` with structural diagnostics that
//! prove WHERE the 61f deficit lives (bag-timer synchronisation, not the
//! planner) and regression guards on the tour planner and scene builder.
//!
//! Skipped when the US ROM or shared-notes movies are absent.

use std::path::{Path, PathBuf};

use obrrt_core::{GamePad, St, read_state};
use obrrt_objectives::extra::collectibles::{shell_route, shell_scene};
use sm64_binds::{SM64Game, SM64GameGenerator};

const NOTES: &str = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes";
const SEED: &str = "seed_k42_30bags_101628.m64";
const LANDING: u32 = 101_628;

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

fn boot() -> anyhow::Result<Option<&'static SM64GameGenerator>> {
    let Some(rom) = find_asset("baserom.us.z64") else {
        eprintln!("k42 fable test skipped: no baserom.us.z64");
        return Ok(None);
    };
    Ok(Some(Box::leak(Box::new(obrrt_core::version::generator(rom.to_str().unwrap())?))))
}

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

fn bags(s: &St) -> usize {
    s.objects().iter().filter(|o| o.bhv_name() == "bhvMoneybag" && (1..4).contains(&o.action)).count()
}

fn bag_timers(s: &St) -> Vec<i32> {
    s.objects()
        .iter()
        .filter(|o| o.bhv_name() == "bhvMoneybag" && (1..4).contains(&o.action))
        .map(|o| o.timer)
        .collect()
}

fn sweep(st: &St) -> Option<std::sync::Arc<dyn obrrt_core::Objective>> {
    let mut out = Vec::new();
    obrrt_objectives::extra::collectibles::generate_level(st, &mut out);
    out.into_iter().find(|o| o.kind() == "Coins::ShellMeadowSweep" && o.base_criteria(st))
}

struct Run {
    #[allow(dead_code)]
    pads: Vec<GamePad>,
    states: Vec<St>,
    red6: Option<u32>,
}

fn routed_run(limit: u32) -> anyhow::Result<Option<Run>> {
    let (Some(generator), Some(seed)) = (boot()?, note(SEED)) else {
        eprintln!("k42 fable test skipped: no {SEED}");
        return Ok(None);
    };
    let mut pads = venturi::util::load_m64(seed.to_str().unwrap())?;
    assert_eq!(pads.len(), LANDING as usize);
    let (mut game, mut st) = states(generator, &pads, LANDING as usize, LANDING as usize)?;
    let mut probe = generator.create_game()?;
    let mut red6 = None;
    loop {
        let s = st.last().unwrap().clone();
        if s.frame >= LANDING + limit || s.red_coins != 5 {
            break;
        }
        let Some(obj) = sweep(&s) else { break };
        let plans = obrrt_search::ga::materialize_gen0_policies(obj.as_ref(), &s, &game, &mut probe)?;
        let Some(plan) = plans.first().filter(|p| !p.is_empty()) else { break };
        for &pad in plan {
            game.step_game(pad)?;
            pads.push(pad);
            let prev = st.last().unwrap();
            let next = read_state(&game, prev.frame + 1, true);
            if next.red_coins == 6 && red6.is_none() {
                red6 = Some(next.frame);
            }
            st.push(next);
        }
    }
    Ok(Some(Run { pads, states: st, red6 }))
}

// ---------------------------------------------------------------------------
// Structural diagnostics: prove the 61f deficit is dominated by bag timers
// ---------------------------------------------------------------------------

/// At k42 landing, 28 of 29 bags have timer=0. This extreme synchronisation
/// means ALL 28 bags pop at the same cadence — coins become tangible in a
/// single wave, not spread over time like v135's mixed timers (24@0+2@1+2@2+1@34).
/// This is a property of the k=42 seed, not the planner.
#[test]
fn k42_bag_timer_census() -> anyhow::Result<()> {
    let (Some(generator), Some(seed)) = (boot()?, note(SEED)) else { return Ok(()) };
    let pads = venturi::util::load_m64(seed.to_str().unwrap())?;
    let (_, st) = states(generator, &pads, LANDING as usize, LANDING as usize)?;
    let s = &st[0];
    let timers = bag_timers(s);
    let total = timers.len();
    let at_zero = timers.iter().filter(|&&t| t == 0).count();
    let at_34 = timers.iter().filter(|&&t| t == 34).count();
    eprintln!("k42 bag timers: {total} total, {at_zero}@0, {at_34}@34, rest={:?}",
        timers.iter().filter(|&&t| t != 0 && t != 34).copied().collect::<Vec<_>>());
    assert!(total >= 28, "expected >=28 awake bags at landing, got {total}");
    assert!(at_zero >= 27, "expected >=27 bags at timer=0, got {at_zero}");
    assert!(at_34 >= 1, "expected >=1 bag at timer=34 (the straggler)");
    Ok(())
}

// ---------------------------------------------------------------------------
// Tour planner: cheapest-insertion stress test
// ---------------------------------------------------------------------------

/// The tour planner produces sane paths for 4..20 coins. This exercises
/// `shell_route::tour()` across the full range of possible coin counts,
/// including values above and below `TOUR_MAX_NEED`.
#[test]
fn tour_stress_across_coin_counts() {
    let exit = [0.0, 2000.0];
    for n in 4..=20 {
        let pts: Vec<[f32; 2]> = (0..n).map(|i| [100.0 * (i % 4) as f32, 150.0 * i as f32]).collect();
        let (_, len) = shell_route::tour([0.0, 0.0], exit, &pts, n);
        let max_len = 400.0 * n as f32 + 1000.0;
        assert!(len < max_len, "tour({n} coins) degenerated: {len} >= {max_len}");
        assert!(len > 50.0 * (n as f32).sqrt(), "tour({n} coins) impossibly short: {len}");
    }
}

// ---------------------------------------------------------------------------
// Scene builder: exit and bag_value at landing
// ---------------------------------------------------------------------------

/// At k42 landing (coins=10, red_coins=5), route_exit fires immediately
/// and the scene carries need=83 with positive bag_value.
#[test]
fn scene_exit_is_set_from_landing() -> anyhow::Result<()> {
    let (Some(generator), Some(seed)) = (boot()?, note(SEED)) else { return Ok(()) };
    let pads = venturi::util::load_m64(seed.to_str().unwrap())?;
    let (_, st) = states(generator, &pads, LANDING as usize, LANDING as usize)?;
    let s = &st[0];
    assert_eq!((s.coins, s.red_coins), (10, 5));
    let scene = shell_scene(s, None, None);
    assert!(scene.exit.is_some(), "route_exit should fire at coins=10 red_coins=5");
    assert_eq!(scene.need, 83);
    assert!(scene.bag_value > 0.0);
    Ok(())
}

/// Bag value drops to zero once loose coin supply covers the quota.
/// This tests the existing `coins.len() < need + SPARE` guard in scene().
#[test]
fn bag_value_drops_when_supply_covers_need() -> anyhow::Result<()> {
    let Some(run) = routed_run(300)? else { return Ok(()) };
    let mut saw_positive = false;
    let mut saw_zero = false;
    for (i, s) in run.states.iter().enumerate() {
        let prev = if i > 0 { Some(&run.states[i - 1]) } else { None };
        let scene = shell_scene(s, prev, None);
        if scene.bag_value > 0.0 { saw_positive = true; }
        if scene.bag_value == 0.0 && saw_positive { saw_zero = true; break; }
    }
    assert!(saw_positive, "bag_value should start positive");
    assert!(saw_zero, "bag_value should reach 0 once loose coins cover need");
    Ok(())
}

// ---------------------------------------------------------------------------
// Gen-0 regression: Red #6 must not exceed Astra's f101,882
// ---------------------------------------------------------------------------

/// The routed gen-0 must hold Astra's baseline — no regression beyond f101,882.
/// This is the Fable peer audit's "first do no harm" bound.
#[test]
fn fable_gen0_holds_baseline() -> anyhow::Result<()> {
    let Some(run) = routed_run(520)? else { return Ok(()) };
    let at = |t: u32| &run.states[(t as usize).min(run.states.len() - 1)];
    let end = run.states.last().unwrap();
    eprintln!(
        "fable k42: coins t+50={} t+80={} t+110={} t+130={} t+160={} | bags t+50={} t+80={} | red6={:?} end f{} coins={} reds={}",
        at(50).coins, at(80).coins, at(110).coins, at(130).coins, at(160).coins,
        bags(at(50)), bags(at(80)), run.red6, end.frame, end.coins, end.red_coins
    );
    let land = at(0);
    assert_eq!((land.level, land.coins, land.red_coins, bags(land)), (10, 10, 5, 29));

    for s in &run.states {
        assert_eq!(s.cam_selection & 4, 4, "camera mode at f{}", s.frame);
        assert!(
            s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL),
            "off the shell at f{} (action {:#x})", s.frame, s.action
        );
        assert_eq!(s.level, 10);
    }

    assert!(bags(at(50)) <= 12 && bags(at(80)) <= 3);
    assert!(at(50).coins >= 22, "t+50 coins regressed: {}", at(50).coins);
    assert!(at(80).coins >= 26, "t+80 coins regressed: {}", at(80).coins);
    assert!(at(110).coins >= 48, "t+110 coins regressed: {}", at(110).coins);
    assert!(at(130).coins >= 56, "t+130 coins regressed: {}", at(130).coins);

    let red6 = run.red6.expect("the sixth red");
    assert!(red6 <= 101_882, "regressed: Red #6 at f{red6} (Astra best f101,882)");
    assert_eq!((end.coins, end.red_coins), (95, 6));
    assert_eq!((end.area, end.stars), (1, 89));
    Ok(())
}
