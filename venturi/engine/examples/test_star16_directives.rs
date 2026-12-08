//! Unit-tests ALL 5 16-star skip Directives (`Tech::Door30Blj`, `Tech::MipsClip`,
//! `Tech::Door50Blj`, `Tech::Climb3F`, `Tech::EndlessStairsBlj`) on real game
//! states extracted from SM64 TASes (for geometry/checkpoint setup ONLY — testing
//! autonomous GA execution from each real pre-skip state!).

use std::sync::Arc;

use anyhow::Result;
use obrrt_core::{Generator, Objective, read_state};
use obrrt_search::ga::Worker as GaWorker;
use venturi::config::obrrt2_ga_params;
use venturi::util::load_m64;
use rand::SeedableRng;
use rand::rngs::SmallRng;
use sm64_binds::{SM64GameGenerator, SaveState};

fn run_ga_test(
    label: &str,
    game_gen: &SM64GameGenerator,
    save: &SaveState,
    kind_name: &str,
    trials: usize,
) -> Result<Option<SaveState>> {
    let mut worker = GaWorker::new(game_gen)?;
    worker.base.load_state(save)?;
    let st = read_state(&worker.base, 0, true);
    let mut rng = SmallRng::seed_from_u64(42);
    let objs = obrrt_objectives::Registry.generate(&st, &mut rng);
    let obj: Option<Arc<dyn Objective>> = objs.into_iter().find(|o| o.kind() == kind_name);
    let Some(obj) = obj else {
        println!(
            "[{label}] NOT GENERATED at L{}A{} {}* {}k hold={} pos=({:.0},{:.0},{:.0})",
            st.level, st.area, st.stars, st.keys, st.holding, st.pos[0], st.pos[1], st.pos[2]
        );
        return Ok(None);
    };
    let mut params = obrrt2_ga_params();
    params.per_objective_budget = true;
    let mut wins = 0;
    let mut win_save: Option<SaveState> = None;
    for t in 0..trials {
        worker.base.load_state(save)?;
        let mut r = SmallRng::seed_from_u64(1000 + t as u64);
        let att = worker.attempt_full(&[obj.as_ref()], &st, None, &mut r, params, None, None)?;
        let met = att.segments.first().is_some_and(|s| s.success);
        worker.tmp.load_state(save)?;
        let mut nf = 0u32;
        for seg in &att.segments {
            for &p in &seg.inputs {
                worker.tmp.step_game(p)?;
                nf += 1;
            }
        }
        let end = read_state(&worker.tmp, nf, false);
        if met {
            wins += 1;
            if win_save.is_none() {
                // Step 30 neutral frames to settle if needed before chaining!
                for _ in 0..30 {
                    let s2 = read_state(&worker.tmp, nf, false);
                    if s2.controllable() && s2.forward_vel.abs() < 40.0 {
                        break;
                    }
                    worker.tmp.step_game(sm64_binds::GamePad::new(0, 0, 0))?;
                }
                win_save = Some(worker.tmp.save_state());
            }
        }
        println!(
            "  [{label}] trial {t}: met={met} seg_f={nf} sim_f={} end=L{}A{} pos=({:.0},{:.0},{:.0}) fv={:.1}",
            att.frames, end.level, end.area, end.pos[0], end.pos[1], end.pos[2], end.forward_vel
        );
    }
    println!("[{label}] SUMMARY: {wins}/{trials} passed ({kind_name})");
    Ok(win_save)
}

fn main() -> Result<()> {
    // Enable all tech directives (including star16).
    unsafe { std::env::set_var("OBRRT_TECH", "all"); }
    let game_gen = obrrt_core::version::generator_from_bytes(venturi::run::rom()?)?;

    // Extract real pre-skip states from 16-star TAS (for testing autonomous GA skip reliability).
    let tas16 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-6943M-16star.m64";
    let pads16 = load_m64(tas16)?;
    let mut g = game_gen.create_game()?;
    let mut s_mips_door1: Option<SaveState> = None;
    let mut s_mips_held: Option<SaveState> = None;
    let mut s_basement_stairs: Option<SaveState> = None;
    let mut s_upstairs_stairs: Option<SaveState> = None;

    let trace_mips = std::env::var("TRACE_MIPS").is_ok();
    let trace_paths = std::env::var("TRACE_PATHS").is_ok();
    for (t, &p) in pads16.iter().enumerate() {
        g.step_game(p)?;
        let f = t + 1;
        if trace_paths {
            if f % 20 == 0 && (18300..=23000).contains(&f) {
                let st = read_state(&g, f as u32, false);
                if matches!(st.level, 19 | 21) || (st.level == 6 && st.area == 2) {
                    println!(
                        "PATH f={f} L{}A{} pos=[{:.1}, {:.1}, {:.1}]",
                        st.level, st.area, st.pos[0], st.pos[1], st.pos[2]
                    );
                }
            }
            continue;
        }
        if !(16800..=21275).contains(&f) {
            continue;
        }
        let st = read_state(&g, f as u32, trace_mips && (16815..=16895).contains(&f));
        if trace_mips && (16815..=16895).contains(&f) {
            let mp = st.objects().iter().find(|o| o.bhv_name() == "bhvMips").map(|o| o.pos);
            println!(
                "TAS f={f} pos=({:.0},{:.0},{:.0}) fv={:.1} yaw={} act=0x{:08x} hold={} pad=({},{},0x{:04x}) mips={:?}",
                st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.yaw, st.action, st.holding,
                p.stick_x, p.stick_y, p.button, mp
            );
        }
        if s_mips_door1.is_none()
            && st.level == 6 && st.area == 3 && st.stars >= 15 && st.holding && st.controllable()
            && st.pos[2] > 900.0 && st.pos[2] < 1350.0
        {
            s_mips_door1 = Some(g.save_state());
            println!("Captured mips_door1 @ f={f} pos=({:.0},{:.0},{:.0})", st.pos[0], st.pos[1], st.pos[2]);
        }
        if s_mips_held.is_none()
            && st.level == 6 && st.area == 3 && st.stars >= 15 && st.holding && st.controllable()
            && st.pos[0] > -200.0 && st.pos[0] < 250.0
        {
            s_mips_held = Some(g.save_state());
            println!("Captured mips_held @ f={f} pos=({:.0},{:.0},{:.0})", st.pos[0], st.pos[1], st.pos[2]);
        }
        if s_upstairs_stairs.is_none()
            && st.level == 6 && st.area == 2 && st.keys >= 2 && st.controllable()
            && st.hdist([-180.0, 1203.0, 1558.0]) < 260.0
        {
            s_upstairs_stairs = Some(g.save_state());
            println!("Captured upstairs_stairs @ f={f} pos=({:.0},{:.0},{:.0})", st.pos[0], st.pos[1], st.pos[2]);
        }
    }

    if trace_mips || trace_paths {
        return Ok(());
    }
    // Grab 0-star TAS Basement SBLJ state right before the jump (f=3999, walking on floor).
    let tas0 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-2016M-0star.m64";
    if let Ok(pads0) = load_m64(tas0) {
        let mut g0 = game_gen.create_game()?;
        for (t, &p) in pads0.iter().enumerate() {
            g0.step_game(p)?;
            let f = t + 1;
            if f == 3999 {
                let st = read_state(&g0, f as u32, false);
                s_basement_stairs = Some(g0.save_state());
                println!("Captured basement_stairs (0star) @ f={f} pos=({:.0},{:.0},{:.0})", st.pos[0], st.pos[1], st.pos[2]);
                break;
            }
        }
    }

    if let Some(ref sv) = s_basement_stairs {
        let _ = run_ga_test("Door30Blj", &game_gen, sv, "Tech::Door30Blj", 4)?;
    }
    if let Some(ref sv) = s_mips_door1 {
        let _ = run_ga_test("MipsDoor1Clip", &game_gen, sv, "Tech::MipsDoor1Clip", 4)?;
    }
    if let Some(ref sv) = s_mips_held {
        let _ = run_ga_test("MipsClip", &game_gen, sv, "Tech::MipsClip", 4)?;
    }
    // End-to-end Upstairs 2F -> 50-Star Door BLJ -> Climb3F -> Door::Enter -> EndlessStairsBlj -> BitS!
    if let Some(ref sv) = s_upstairs_stairs {
        if let Some(sv3f) = run_ga_test("Door50Blj(stairs)", &game_gen, sv, "Tech::Door50Blj", 4)? {
            if let Some(sv_land) = run_ga_test("Climb3F(chained)", &game_gen, &sv3f, "Tech::Climb3F", 4)? {
                if let Some(sv_endless) = run_ga_test("Door70(chained)", &game_gen, &sv_land, "Door::Enter", 3)? {
                    let _ = run_ga_test("EndlessStairsBlj(chained)", &game_gen, &sv_endless, "Tech::EndlessStairsBlj", 4)?;
                }
            }
        }
    }
    Ok(())
}
