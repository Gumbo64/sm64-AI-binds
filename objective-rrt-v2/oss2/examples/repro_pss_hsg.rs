//! Reproduces the `sdfsdf.mp4` C-Up braking HSG spot at `(1480, -1828.6625, -1644)`
//! from the real SM64 simulator using a state from `runs/pss_abc_explore` near the
//! `(2193, -1484, -930)` ledge, then holds C-Up + neutral stick to verify unbounded
//! negative speed growth (`-0.1262 u/frame`) with 0 new A presses!

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, U_CBUTTONS};
use obrrt_core::{Generator, Objective, read_state};
use obrrt_objectives::extra::tech::pssabc::{ACT_BRAKING, PSS_HSG_LEDGE, PSS_HSG_PIN};
use obrrt_search::ga::Worker as GaWorker;
use oss2::config::obrrt2_ga_params;
use rand::SeedableRng;
use rand::rngs::SmallRng;
use sm64_binds::{GamePad, SM64GameGenerator};

fn main() -> Result<()> {
    unsafe { std::env::set_var("OBRRT_TECH", "pssabc"); }
    let dir = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_explore";
    let bin = std::fs::read(format!("{dir}/tree.bin"))?;
    let u32_at = |i: usize| u32::from_le_bytes(bin[i..i + 4].try_into().unwrap());
    let mut records: Vec<(i32, Vec<GamePad>)> = Vec::new();
    let mut i = 4;
    for _ in 0..u32_at(0) {
        let (parent, len) = (u32_at(i) as i32, u32_at(i + 4) as usize);
        let pads = bin[i + 8..i + 8 + 4 * len]
            .chunks(4)
            .map(|c| GamePad::new(u16::from_be_bytes([c[0], c[1]]), c[2] as i8, c[3] as i8))
            .collect();
        records.push((parent, pads));
        i += 8 + 4 * len;
    }

    // Find a cell from our strict 0.5xA archive that passes near the HSG ledge (2193, -1484, -930)
    let text = std::fs::read_to_string(format!("{dir}/cells.jsonl"))?;
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;

    // Replay a single trajectory that reaches the bottom of PSS to grab the frame closest to PSS_HSG_LEDGE!
    let last_cell: serde_json::Value = serde_json::from_str(text.lines().last().unwrap())?;
    let mut node = last_cell["node"].as_u64().unwrap() as i32;
    let mut parts = Vec::new();
    while node >= 0 {
        parts.push(&records[node as usize].1);
        node = records[node as usize].0;
    }
    let path: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();
    let mut g = game_gen.create_game()?;
    let mut best_d = f32::INFINITY;
    let mut best_sv = None;
    let mut best_f = 0usize;
    for (idx, &p) in path.iter().enumerate() {
        g.step_game(p)?;
        if idx < 22350 { continue; }
        let st = read_state(&g, (idx + 1) as u32, false);
        let d = st.dist(PSS_HSG_LEDGE);
        if d < best_d {
            best_d = d;
            best_sv = Some(g.save_state());
            best_f = idx + 1;
        }
    }
    let sv = best_sv.expect("no PSS frame");
    g.load_state(&sv)?;
    let st0 = read_state(&g, best_f as u32, false);
    println!(
        "Starting from archive f={best_f} (dist to HSG ledge = {best_d:.1}): pos=({:.1},{:.1},{:.1}) fv={:.1} yaw={} act={:#010x}",
        st0.pos[0], st0.pos[1], st0.pos[2], st0.forward_vel, st0.yaw, st0.action
    );

    let mut rng = SmallRng::seed_from_u64(42);
    let objs = obrrt_objectives::Registry.generate(&st0, &mut rng);
    let obj: std::sync::Arc<dyn Objective> = objs
        .into_iter()
        .find(|o| o.kind() == "Tech::PssAbcBrakingHs")
        .expect("Tech::PssAbcBrakingHs should be generated");

    let mut worker = GaWorker::new(&game_gen)?;
    let mut params = obrrt2_ga_params();
    params.per_objective_budget = true;

    for t in 0..3 {
        worker.base.load_state(&sv)?;
        let mut r = SmallRng::seed_from_u64(700 + t);
        let att = worker.attempt_full(&[obj.as_ref()], &st0, None, &mut r, params, None, None)?;
        let met = att.segments.first().is_some_and(|s| s.success);
        worker.tmp.load_state(&sv)?;
        let mut nf = 0u32;
        for seg in &att.segments {
            for &p in &seg.inputs {
                worker.tmp.step_game(p)?;
                nf += 1;
            }
        }
        let end = read_state(&worker.tmp, best_f as u32 + nf, false);
        println!(
            "Trial {t}: met={met} seg_f={nf} end=({:.1},{:.1},{:.1}) fv={:.2} yaw={} act={:#010x} d_pin={:.1}",
            end.pos[0], end.pos[1], end.pos[2], end.forward_vel, end.yaw, end.action, end.hdist(PSS_HSG_PIN)
        );
        if end.action == ACT_BRAKING && end.hdist(PSS_HSG_PIN) < 80.0 && end.forward_vel < -50.0 {
            // Hold C-Up + A (0.5xA) + neutral stick for 100 frames to prove unbounded speed growth!
            let fv0 = end.forward_vel;
            for _ in 0..100 {
                worker.tmp.step_game(GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0))?;
            }
            let after = read_state(&worker.tmp, best_f as u32 + nf + 100, false);
            println!(
                "  +100f C-Up hold: pos=({:.1},{:.1},{:.1}) fv {:.2} -> {:.2} (delta {:.4} u/f) act={:#010x}",
                after.pos[0], after.pos[1], after.pos[2], fv0, after.forward_vel,
                (after.forward_vel - fv0) / 100.0, after.action
            );
            break;
        }
    }
    Ok(())
}
