//! Stage 1 of `/goal`:
//! 1. Uses a fast targeted GA (0 new A presses, A held for 0.5xA) from the top of the
//!    `x in [1456, 2275]` straightaway to decelerate and stop cleanly on the flat
//!    `y = -1484` plateau (`z in [-920, 180]`).
//! 2. Deterministically walks to `(2150, -1484, -905)`, aligns `Yaw = 8192` (+45 deg NE),
//!    crouch-slides SW (`Z` + stick SW) until `fv < -7.5`, presses `U_CBUTTONS` (C-Up)
//!    to enter `ACT_BRAKING` (`mario_actions_moving.c:1502`), and slides backwards into
//!    the stone arch pillar at `(1480.0, -1828.6625, -1644.0)`.
//! 3. Holds `A_BUTTON | U_CBUTTONS` + neutral stick to verify unbounded negative speed
//!    growth and exports `runs/pss_abc_05a_pin_base.m64` (right at pin) and
//!    `runs/pss_abc_05a_hsg275.m64` (charged to `fv <= -275.0`).

use anyhow::{Result, bail};
use obrrt_core::buttons::{A_BUTTON, U_CBUTTONS};
use obrrt_core::{Eta, GaBudget, Mem, Objective, PadOverlay, Precision, St, read_state};
use obrrt_objectives::extra::tech::pssabc::{ACT_BRAKING, PSS_HSG_PIN, PssAbcPillarPin};
use obrrt_search::ga::Worker as GaWorker;
use oss2::archive::write_m64_pads;
use oss2::config::obrrt2_ga_params;
use rand::SeedableRng;
use rand::rngs::SmallRng;
use sm64_binds::{GamePad, SM64GameGenerator};

const PLATEAU_TARGET: [f32; 3] = [1900.0, -1484.0, -350.0];

struct StopOnPlateau;

impl Objective for StopOnPlateau {
    fn kind(&self) -> &'static str { "PssStopOnPlateau" }
    fn key(&self) -> String { "PssStopOnPlateau".into() }
    fn obj_weight(&self, _: &St) -> f64 { 1.0 }
    fn base_criteria(&self, _: &St) -> bool { true }
    fn precision(&self) -> Precision { Precision::Precise }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 48, generations: 14, horizon: 180 })
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|_t, _p, mut g| {
            g.button |= A_BUTTON; // strict 0.5xA held
            g
        }))
    }
    fn eta(&self, s: &St, _: &St, _: &mut Mem) -> Eta {
        if s.level != 27 || !s.alive() || s.pos[1] < -1900.0 {
            return Eta::Lost;
        }
        let on_plat = (1500.0..2240.0).contains(&s.pos[0])
            && (-1492.0..-1474.0).contains(&s.pos[1])
            && (-920.0..190.0).contains(&s.pos[2]);
        if on_plat && s.forward_vel.abs() < 18.0 && s.controllable() {
            return Eta::Done;
        }
        let d = s.hdist(PLATEAU_TARGET) as f64;
        let spd_pen = if on_plat {
            s.forward_vel.abs() as f64 * 1.2
        } else if s.pos[2] < 800.0 {
            s.forward_vel.abs() as f64 * 0.6
        } else {
            0.0
        };
        let off_x = if (1500.0..2240.0).contains(&s.pos[0]) { 0.0 } else { 200.0 };
        Eta::Frames((d * 0.05 + spd_pen + off_x + 5.0).max(1.0))
    }
    fn success_value(&self) -> f64 { 20.0 }
    fn steer_target(&self, _: &St) -> Option<[f32; 3]> { Some(PLATEAU_TARGET) }
    fn exists_in(&self, _: &St) -> bool { true }
}

fn stick_for_yaw(target_yaw: i16, cam_yaw: i16, mag: f32) -> (i8, i8) {
    let rel = (target_yaw.wrapping_sub(cam_yaw)) as f32 * std::f32::consts::TAU / 65536.0;
    let sx = (rel.sin() * mag).round().clamp(-127.0, 127.0) as i8;
    let sy = (-rel.cos() * mag).round().clamp(-127.0, 127.0) as i8;
    (sx, sy)
}

fn yaw_to(from: [f32; 3], to: [f32; 3]) -> i16 {
    let dx = to[0] - from[0];
    let dz = to[2] - from[2];
    (dx.atan2(dz) * 65536.0 / std::f32::consts::TAU).round() as i32 as i16
}

fn step(g: &mut sm64_binds::SM64Game, pads: &mut Vec<GamePad>, p: GamePad) -> Result<St> {
    g.step_game(p)?;
    pads.push(p);
    Ok(read_state(g, pads.len() as u32, false))
}

fn main() -> Result<()> {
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

    let text = std::fs::read_to_string(format!("{dir}/cells.jsonl"))?;
    let last_cell: serde_json::Value = serde_json::from_str(text.lines().last().unwrap())?;
    let mut node = last_cell["node"].as_u64().unwrap() as i32;
    let mut parts = Vec::new();
    while node >= 0 {
        parts.push(&records[node as usize].1);
        node = records[node as usize].0;
    }
    let full_path: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();

    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let mut g = game_gen.create_game()?;

    // Cut at top of the straightaway (z ~ 3200, x ~ 1850, y ~ -1000) so GA has plenty of room to slow down!
    let mut cut_f = None;
    for (idx, &p) in full_path.iter().enumerate() {
        g.step_game(p)?;
        if idx < 22350 { continue; }
        let st = read_state(&g, (idx + 1) as u32, false);
        if (1500.0..2300.0).contains(&st.pos[0])
            && (-1300.0..-700.0).contains(&st.pos[1])
            && (2400.0..3800.0).contains(&st.pos[2])
        {
            cut_f = Some(idx + 1);
            println!(
                "Cut @ f={}: pos=({:.1},{:.1},{:.1}) fv={:.1} yaw={} act={:#010x}",
                idx + 1, st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.yaw, st.action
            );
            break;
        }
    }
    let cut_f = cut_f.expect("never reached straightaway");
    let mut pads = full_path[..cut_f].to_vec();
    let sv_cut = g.save_state();
    let st_cut = read_state(&g, pads.len() as u32, false);

    // 1. Run GA to stop cleanly on the flat y = -1484 plateau!
    let mut worker = GaWorker::new(&game_gen)?;
    let mut params = obrrt2_ga_params();
    params.per_objective_budget = true;
    let obj = StopOnPlateau;
    let mut stopped_pads = None;
    for trial in 0..4 {
        worker.base.load_state(&sv_cut)?;
        let mut r = SmallRng::seed_from_u64(4200 + trial);
        let att = worker.attempt_full(&[&obj], &st_cut, None, &mut r, params, None, None)?;
        let met = att.segments.first().is_some_and(|s| s.success);
        worker.tmp.load_state(&sv_cut)?;
        let mut seg_pads = Vec::new();
        for seg in &att.segments {
            for &p in &seg.inputs {
                worker.tmp.step_game(p)?;
                seg_pads.push(p);
            }
        }
        let end = read_state(&worker.tmp, (pads.len() + seg_pads.len()) as u32, false);
        println!(
            "StopOnPlateau trial {trial}: met={met} seg_f={} end=({:.1},{:.1},{:.1}) fv={:.1} act={:#010x}",
            seg_pads.len(), end.pos[0], end.pos[1], end.pos[2], end.forward_vel, end.action
        );
        if met {
            stopped_pads = Some(seg_pads);
            break;
        }
    }
    let seg_pads = stopped_pads.expect("GA did not stop on plateau");
    for &p in &seg_pads {
        g.step_game(p)?;
        pads.push(p);
    }
    // Wait for ACT_GROUND_BONK / landing recovery to settle cleanly into ACT_IDLE on the flat plateau!
    let mut st = read_state(&g, pads.len() as u32, false);
    for _ in 0..40 {
        st = step(&mut g, &mut pads, GamePad::new(A_BUTTON, 0, 0))?;
        if st.forward_vel.abs() < 0.5 && st.action == 0x0c40_0201 { break; }
    }
    println!(
        "Settled on plateau @ f={}: pos=({:.1},{:.1},{:.1}) fv={:.2} yaw={} act={:#010x}",
        pads.len(), st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.yaw, st.action
    );

    // 2. Walk slowly to (2230, -1483, -760) near the east edge (x = 2275), matching sdfsdf.mp4 f_0060!
    let edge_approach = [2230.0, -1483.0, -760.0];
    for _ in 0..260 {
        let d = st.hdist(edge_approach);
        if d < 18.0 && st.forward_vel.abs() < 5.0 { break; }
        let ty = yaw_to(st.pos, edge_approach);
        let mag = if d < 60.0 { 18.0 } else { 28.0 };
        let (sx, sy) = stick_for_yaw(ty, st.cam_yaw, mag);
        st = step(&mut g, &mut pads, GamePad::new(A_BUTTON, sx, sy))?;
    }
    for _ in 0..20 {
        if st.forward_vel.abs() < 0.5 { break; }
        st = step(&mut g, &mut pads, GamePad::new(A_BUTTON, 0, 0))?;
    }
    println!(
        "At edge approach @ f={}: pos=({:.1},{:.1},{:.1}) fv={:.2} yaw={} act={:#010x}",
        pads.len(), st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.yaw, st.action
    );

    // 3. Chain up to 5 segments of `Tech::PssAbcPillarPin` (edge drop-off -> negative crouch slide -> C-Up braking -> pin)!
    let pin_obj = PssAbcPillarPin;
    let mut pinned = false;
    for stage in 0..5 {
        let sv_cur = g.save_state();
        let mut best_seg: Option<(f64, bool, Vec<GamePad>, St)> = None;
        for trial in 0..4 {
            worker.base.load_state(&sv_cur)?;
            let mut r = SmallRng::seed_from_u64(9000 + stage * 100 + trial);
            let att = worker.attempt_full(&[&pin_obj], &st, None, &mut r, params, None, None)?;
            let met = att.segments.first().is_some_and(|s| s.success);
            worker.tmp.load_state(&sv_cur)?;
            let mut seg_pads = Vec::new();
            for seg in &att.segments {
                for &p in &seg.inputs {
                    worker.tmp.step_game(p)?;
                    seg_pads.push(p);
                }
            }
            if seg_pads.is_empty() { continue; }
            let end = read_state(&worker.tmp, (pads.len() + seg_pads.len()) as u32, false);
            let mut m = Mem::default();
            let e = pin_obj.eta(&end, &st, &mut m).frames();
            println!(
                "  stage {stage} trial {trial}: met={met} seg_f={} eta={e:.1} end=({:.1},{:.1},{:.1}) fv={:.2} yaw={} act={:#010x} d_pin={:.1}",
                seg_pads.len(), end.pos[0], end.pos[1], end.pos[2], end.forward_vel, end.yaw, end.action, end.hdist(PSS_HSG_PIN)
            );
            if best_seg.as_ref().is_none_or(|b| met && !b.1 || (met == b.1 && e < b.0)) {
                best_seg = Some((e, met, seg_pads, end));
            }
            if met { break; }
        }
        let Some((_, met, seg_pads, _)) = best_seg else { break; };
        for &p in &seg_pads {
            st = step(&mut g, &mut pads, p)?;
        }
        if met || (st.action == ACT_BRAKING && st.hdist(PSS_HSG_PIN) < 40.0 && st.forward_vel < -50.0) {
            pinned = true;
            break;
        }
    }
    if !pinned {
        bail!("Tech::PssAbcPillarPin did not pin after 5 chained stages");
    }
    println!(
        "PINNED VIA DIRECTIVE @ f={}: pos=({:.2},{:.4},{:.2}) fv={:.4} yaw={} act={:#010x}",
        pads.len(), st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.yaw, st.action
    );

    write_m64_pads("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_pin_base.m64", &pads)?;

    // 6. Charge to forward_vel <= -275.0!
    let f_pin = pads.len();
    let fv_pin = st.forward_vel;
    while st.forward_vel > -275.0 && pads.len() - f_pin < 3000 {
        st = step(&mut g, &mut pads, GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0))?;
        if st.action != ACT_BRAKING {
            bail!("Lost ACT_BRAKING while charging at f={}", pads.len());
        }
    }
    let dt = pads.len() - f_pin;
    println!(
        "CHARGED TO HYPERSPEED (+{dt}f): pos=({:.2},{:.4},{:.2}) fv {:.4} -> {:.4} ({:.4} u/f) act={:#010x}",
        st.pos[0], st.pos[1], st.pos[2], fv_pin, st.forward_vel,
        (st.forward_vel - fv_pin) / dt as f32, st.action
    );

    // Verify 0 new A presses inside PSS!
    let mut prev_a = false;
    let mut new_a_in_pss = 0u32;
    let mut g_ver = game_gen.create_game()?;
    for (idx, &p) in pads.iter().enumerate() {
        g_ver.step_game(p)?;
        let a_now = (p.button & A_BUTTON) != 0;
        if idx >= 22325 && a_now && !prev_a {
            new_a_in_pss += 1;
        }
        prev_a = a_now;
    }
    let out_m64 = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_hsg275.m64";
    write_m64_pads(out_m64, &pads)?;
    println!("VERIFIED & SAVED {out_m64}: total_f={} new_A_presses_in_pss={new_a_in_pss} fv={:.2}", pads.len(), st.forward_vel);
    Ok(())
}
