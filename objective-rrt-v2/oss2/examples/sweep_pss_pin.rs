//! Fast deterministic sweep from the settled plateau state (2240.8, -1483.1, -746.2)
//! to reproduce the exact `sdfsdf.mp4` C-Up braking pin at `(1480.0, -1828.6625, -1644.0)`,
//! charge to `fv <= -275.0`, export `runs/pss_abc_05a_hsg275.m64`, and test `B`-escape physics!

use anyhow::{Result, bail};
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::{Eta, GaBudget, Mem, Objective, PadOverlay, Precision, St, read_state};
use obrrt_objectives::extra::tech::pssabc::{
    ACT_BRAKING, ACT_CROUCH_SLIDE, ACT_FREEFALL, ACT_FREEFALL_LAND, PSS_HSG_PIN,
};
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
    fn ga_budget(&self) -> Option<GaBudget> { Some(GaBudget { population: 48, generations: 14, horizon: 180 }) }
    fn pad_overlay(&self) -> Option<PadOverlay> { Some(PadOverlay::new(|_t, _p, mut g| { g.button |= A_BUTTON; g })) }
    fn eta(&self, s: &St, _: &St, _: &mut Mem) -> Eta {
        if s.level != 27 || !s.alive() || s.pos[1] < -1900.0 { return Eta::Lost; }
        let on_plat = (1500.0..2240.0).contains(&s.pos[0]) && (-1492.0..-1474.0).contains(&s.pos[1]) && (-920.0..190.0).contains(&s.pos[2]);
        if on_plat && s.forward_vel.abs() < 18.0 && s.controllable() { return Eta::Done; }
        let d = s.hdist(PLATEAU_TARGET) as f64;
        let spd_pen = if on_plat { s.forward_vel.abs() as f64 * 1.2 } else if s.pos[2] < 800.0 { s.forward_vel.abs() as f64 * 0.6 } else { 0.0 };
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
    ((to[0] - from[0]).atan2(to[2] - from[2]) * 65536.0 / std::f32::consts::TAU).round() as i32 as i16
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
    while node >= 0 { parts.push(&records[node as usize].1); node = records[node as usize].0; }
    let full_path: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();

    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let mut g = game_gen.create_game()?;
    let mut cut_f = 0;
    for (idx, &p) in full_path.iter().enumerate() {
        g.step_game(p)?;
        if idx < 22350 { continue; }
        let st = read_state(&g, (idx + 1) as u32, false);
        if (1500.0..2300.0).contains(&st.pos[0]) && (-1300.0..-700.0).contains(&st.pos[1]) && (2400.0..3800.0).contains(&st.pos[2]) {
            cut_f = idx + 1;
            break;
        }
    }
    let mut pads = full_path[..cut_f].to_vec();
    let sv_cut = g.save_state();
    let st_cut = read_state(&g, pads.len() as u32, false);

    // Stop on plateau (Trial 0 succeeds in 48f)
    let mut worker = GaWorker::new(&game_gen)?;
    let mut params = obrrt2_ga_params();
    params.per_objective_budget = true;
    let obj = StopOnPlateau;
    worker.base.load_state(&sv_cut)?;
    let mut r = SmallRng::seed_from_u64(4200);
    let att = worker.attempt_full(&[&obj], &st_cut, None, &mut r, params, None, None)?;
    for seg in &att.segments {
        for &p in &seg.inputs { g.step_game(p)?; pads.push(p); }
    }
    // Settle + walk slowly to (2248, -1483, -755)
    for _ in 0..40 {
        g.step_game(GamePad::new(A_BUTTON, 0, 0))?; pads.push(GamePad::new(A_BUTTON, 0, 0));
        let s = read_state(&g, pads.len() as u32, false);
        if s.forward_vel.abs() < 0.5 && s.action == 0x0c40_0201 { break; }
    }
    let edge_pt = [2200.0, -1483.0, -785.0];
    for _ in 0..260 {
        let s = read_state(&g, pads.len() as u32, false);
        let d = s.hdist(edge_pt);
        if d < 12.0 && s.forward_vel.abs() < 3.0 { break; }
        let ty = yaw_to(s.pos, edge_pt);
        let mag = if d < 50.0 { 16.0 } else { 28.0 };
        let (sx, sy) = stick_for_yaw(ty, s.cam_yaw, mag);
        let p = GamePad::new(A_BUTTON, sx, sy);
        g.step_game(p)?; pads.push(p);
    }
    for _ in 0..20 {
        let p = GamePad::new(A_BUTTON, 0, 0);
        g.step_game(p)?; pads.push(p);
    }
    let sv_edge = g.save_state();
    let st_edge = read_state(&g, pads.len() as u32, false);
    println!("At edge base @ f={}: pos=({:.2},{:.2},{:.2}) fv={:.2} yaw={} act={:#010x}",
        pads.len(), st_edge.pos[0], st_edge.pos[1], st_edge.pos[2], st_edge.forward_vel, st_edge.yaw, st_edge.action);

    // Sweep (walk_yaw, walk_mag, walk_frames, then coast neutral off x=2275 edge)
    let mut neg_cs_pads: Option<Vec<GamePad>> = None;
    let mut fell_cnt = 0u32;
    let mut land_cnt = 0u32;
    'outer: for &walk_yaw in &[14998i16, 18000, 21000, 12000] {
        for &walk_mag in &[45.0f32, 70.0, 95.0, 127.0] {
            for walk_frames in 5..24 {
                for &pull_yaw in &[-18000i16, -24576, -16384] {
                    g.load_state(&sv_edge)?;
                    let mut local = Vec::new();
                    let mut fell = false;
                    let dbg_walk = walk_yaw == 14998 && walk_mag == 70.0 && walk_frames == 6 && pull_yaw == -18000;
                    for wf in 0..45 {
                        let s = read_state(&g, (pads.len() + local.len()) as u32, false);
                        if dbg_walk && wf < 15 {
                            println!("  walk wf={wf}: pos=({:.2},{:.2},{:.2}) fv={:.2} yaw={} act={:#010x}",
                                s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.yaw, s.action);
                        }
                        if s.action == ACT_FREEFALL { fell = true; break; }
                        if s.pos[1] < -1540.0 { break; }
                        let p = if wf < walk_frames {
                            let (sx, sy) = stick_for_yaw(walk_yaw, s.cam_yaw, walk_mag);
                            GamePad::new(A_BUTTON, sx, sy)
                        } else {
                            GamePad::new(A_BUTTON, 0, 0)
                        };
                        g.step_game(p)?; local.push(p);
                    }
                    if !fell { continue; }
                    fell_cnt += 1;
                    let mut ff_land_f = 0u32;
                    let mut dbg_land = false;
                    for k in 0..25 {
                        let s = read_state(&g, (pads.len() + local.len()) as u32, false);
                        if s.action == ACT_FREEFALL_LAND && land_cnt == 0 { dbg_land = true; }
                        if dbg_land && k < 15 {
                            println!("  land k={k} ff={ff_land_f}: pos=({:.2},{:.2},{:.2}) fv={:.2} vy={:.1} yaw={} act={:#010x}",
                                s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.vel[1], s.yaw, s.action);
                        }
                        if s.pos[1] < -1560.0 { break; }
                        let p = if s.action == ACT_FREEFALL_LAND {
                            land_cnt += 1;
                            ff_land_f += 1;
                            if ff_land_f >= 4 {
                                // Frame 4 of ACT_FREEFALL_LAND: transitions to ACT_WALKING & runs act_walking SAME FRAME!
                                // Fresh Z press + nonzero stick -> instant negative ACT_CROUCH_SLIDE (sdfsdf.mp4 f_0088 -> f_0090)!
                                let (sx, sy) = stick_for_yaw(pull_yaw, s.cam_yaw, 127.0);
                                GamePad::new(A_BUTTON | Z_TRIG, sx, sy)
                            } else {
                                GamePad::new(A_BUTTON, 0, 0)
                            }
                        } else if ff_land_f > 0 {
                            // First frame of ACT_WALKING: fresh Z press -> negative ACT_CROUCH_SLIDE!
                            let (sx, sy) = stick_for_yaw(pull_yaw, s.cam_yaw, 127.0);
                            GamePad::new(A_BUTTON | Z_TRIG, sx, sy)
                        } else {
                            let (sx, sy) = stick_for_yaw(pull_yaw, s.cam_yaw, 127.0);
                            GamePad::new(A_BUTTON, sx, sy)
                        };
                        g.step_game(p)?; local.push(p);
                        let s2 = read_state(&g, (pads.len() + local.len()) as u32, false);
                        if s2.action == ACT_CROUCH_SLIDE && s2.forward_vel < -0.1 && s2.forward_vel > -5.5 {
                            println!(
                                "SUCCESS NEGATIVE ACT_CROUCH_SLIDE! walk=({walk_yaw},{walk_mag},{walk_frames}f) pull={pull_yaw} -> pos=({:.2},{:.2},{:.2}) fv={:.2} yaw={}",
                                s2.pos[0], s2.pos[1], s2.pos[2], s2.forward_vel, s2.yaw
                            );
                            neg_cs_pads = Some(local);
                            break 'outer;
                        }
                    }
                }
            }
        }
    }
    println!("Sweep stats: fell_cnt={fell_cnt} land_cnt={land_cnt}");

    let local = neg_cs_pads.expect("Sweep did not find negative ACT_CROUCH_SLIDE");
    g.load_state(&sv_edge)?;
    for &p in &local { g.step_game(p)?; pads.push(p); }
    let sv_cs = g.save_state();

    // Stage 2: Closed-loop PD controller in ACT_CROUCH_SLIDE to steer onto diag (x - z == 3124)
    // and then 1-frame fine stick search to lock EXACT yaw == 8192 in ACT_BRAKING!
    let mut pin_local: Option<Vec<GamePad>> = None;
    let mut best_pin_streak = 0u32;
    let mut best_pin_info = String::new();
    'pin: for &diag_target in &[3124.0f32, 3120.0, 3128.0, 3115.0, 3133.0, 3105.0, 3143.0] {
        for &gain in &[70.0f32, 40.0, 100.0, 140.0, 200.0, 20.0, 0.0] {
            for &bias in &[0.0f32, 1200.0, -1200.0, 2500.0, -2500.0] {
                let dbg_pd = diag_target == 3124.0 && gain == 70.0 && bias == 0.0;
                g.load_state(&sv_cs)?;
                let mut loc = Vec::new();
                for step_i in 0..55 {
                    let s = read_state(&g, (pads.len() + loc.len()) as u32, false);
                    if s.action != ACT_CROUCH_SLIDE || s.forward_vel >= -1.0 { break; }
                    let diag = s.pos[0] - s.pos[2];
                    let err_diag = diag - diag_target;
                    if dbg_pd && step_i % 4 == 0 {
                        println!("  pd step={step_i}: pos=({:.1},{:.1},{:.1}) fv={:.2} yaw={} diag={diag:.1}",
                            s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.yaw);
                    }

                    // Test triggering U_CBUTTONS from here if close to diagonal and yaw ~ 8192
                    if step_i >= 8 && err_diag.abs() < 40.0 && s.yaw.wrapping_sub(8192).abs() < 2000 {
                        let sv_pre = g.save_state();
                        let mut best_last_p: Option<GamePad> = None;
                        let mut best_dyaw = i32::MAX;
                        let mut best_sy = -24576i32;
                        let mut best_mag = 127.0f32;
                        for deg in 0..16 {
                            let test_sy = deg * 4096 - 32768;
                            g.load_state(&sv_pre)?;
                            let (sx, sty) = stick_for_yaw(test_sy as i16, s.cam_yaw, 127.0);
                            let p1 = GamePad::new(A_BUTTON | Z_TRIG, sx, sty);
                            g.step_game(p1)?;
                            let s1 = read_state(&g, (pads.len() + loc.len() + 1) as u32, false);
                            if s1.action != ACT_CROUCH_SLIDE || s1.forward_vel >= -1.0 { continue; }
                            let p_cu = GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0);
                            g.step_game(p_cu)?;
                            g.step_game(p_cu)?;
                            let s2 = read_state(&g, (pads.len() + loc.len() + 3) as u32, false);
                            if s2.action != ACT_BRAKING { continue; }
                            let dy = (s2.yaw.wrapping_sub(8192) as i32).abs();
                            if dy < best_dyaw {
                                best_dyaw = dy;
                                best_last_p = Some(p1);
                                best_sy = test_sy;
                            }
                        }
                        for off in -4..=4 {
                            for &mag in &[127.0f32, 80.0, 45.0] {
                                let test_sy = (best_sy + off * 512) as i16;
                                g.load_state(&sv_pre)?;
                                let (sx, sty) = stick_for_yaw(test_sy, s.cam_yaw, mag);
                                let p1 = GamePad::new(A_BUTTON | Z_TRIG, sx, sty);
                                g.step_game(p1)?;
                                let s1 = read_state(&g, (pads.len() + loc.len() + 1) as u32, false);
                                if s1.action != ACT_CROUCH_SLIDE || s1.forward_vel >= -1.0 { continue; }
                                let p_cu = GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0);
                                g.step_game(p_cu)?;
                                g.step_game(p_cu)?;
                                let s2 = read_state(&g, (pads.len() + loc.len() + 3) as u32, false);
                                if s2.action != ACT_BRAKING { continue; }
                                let dy = (s2.yaw.wrapping_sub(8192) as i32).abs();
                                if dy < best_dyaw {
                                    best_dyaw = dy;
                                    best_last_p = Some(p1);
                                    best_sy = test_sy as i32;
                                    best_mag = mag;
                                }
                            }
                        }
                        for off in -8..=8 {
                            let test_sy = (best_sy + off * 64) as i16;
                            g.load_state(&sv_pre)?;
                            let (sx, sty) = stick_for_yaw(test_sy, s.cam_yaw, best_mag);
                            let p1 = GamePad::new(A_BUTTON | Z_TRIG, sx, sty);
                            g.step_game(p1)?;
                            let s1 = read_state(&g, (pads.len() + loc.len() + 1) as u32, false);
                            if s1.action != ACT_CROUCH_SLIDE || s1.forward_vel >= -1.0 { continue; }
                            let p_cu = GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0);
                            g.step_game(p_cu)?;
                            g.step_game(p_cu)?;
                            let s2 = read_state(&g, (pads.len() + loc.len() + 3) as u32, false);
                            if s2.action != ACT_BRAKING { continue; }
                            let dy = (s2.yaw.wrapping_sub(8192) as i32).abs();
                            if dy < best_dyaw {
                                best_dyaw = dy;
                                best_last_p = Some(p1);
                            }
                        }
                        if let Some(p_last) = best_last_p {
                            if dbg_pd { println!("    -> step={step_i} best_dyaw={best_dyaw} diag={diag:.1}"); }
                            if best_dyaw <= 40 {
                                g.load_state(&sv_pre)?;
                                let mut cand = loc.clone();
                                g.step_game(p_last)?; cand.push(p_last);
                                let s_trig = read_state(&g, (pads.len() + cand.len()) as u32, false);
                                let mut pin_streak = 0u32;
                                let mut hit_pin_trace: Vec<String> = Vec::new();
                                let mut local_best_streak = 0u32;
                                let mut local_best_hdr = String::new();
                                for step_b in 0..240 {
                                    let p = GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0);
                                    g.step_game(p)?; cand.push(p);
                                    let sb = read_state(&g, (pads.len() + cand.len()) as u32, false);
                                    let dp = sb.hdist(PSS_HSG_PIN);
                                    if dp < 80.0 || !hit_pin_trace.is_empty() {
                                        if hit_pin_trace.len() < 15 {
                                            hit_pin_trace.push(format!(
                                                "  sb={step_b} pos=({:.2},{:.4},{:.2}) fv={:.3} vy={:.2} yaw={} act={:#010x} dp={dp:.2}",
                                                sb.pos[0], sb.pos[1], sb.pos[2], sb.forward_vel, sb.vel[1], sb.yaw, sb.action
                                            ));
                                        }
                                    }
                                    if sb.action == ACT_BRAKING && dp < 60.0 && sb.forward_vel < -50.0 {
                                        pin_streak += 1;
                                        if pin_streak > local_best_streak {
                                            local_best_streak = pin_streak;
                                            local_best_hdr = format!(
                                                "dt={diag_target} g={gain} b={bias} step={step_i} diag={diag:.1} dyaw={best_dyaw} trig=({:.1},{:.1}) -> streak={pin_streak} pos=({:.2},{:.4},{:.2}) fv={:.2} yaw={} d_pin={dp:.1}",
                                                s_trig.pos[0], s_trig.pos[2], sb.pos[0], sb.pos[1], sb.pos[2], sb.forward_vel, sb.yaw
                                            );
                                        }
                                        if pin_streak >= 100 {
                                            println!(
                                                "STABLE PIN AT PILLAR (100f+)!! dt={diag_target} g={gain} b={bias} step={step_i} diag={diag:.1} dyaw={best_dyaw} -> pos=({:.2},{:.4},{:.2}) fv={:.4} yaw={}",
                                                sb.pos[0], sb.pos[1], sb.pos[2], sb.forward_vel, sb.yaw
                                            );
                                            pin_local = Some(cand);
                                            break 'pin;
                                        }
                                    } else {
                                        pin_streak = 0;
                                    }
                                    if sb.action != ACT_BRAKING && step_b > 3 { break; }
                                    if sb.pos[1] < -2000.0 { break; }
                                }
                                if local_best_streak > best_pin_streak {
                                    best_pin_streak = local_best_streak;
                                    best_pin_info = format!("{local_best_hdr}\n{}", hit_pin_trace.join("\n"));
                                }
                            }
                        }
                        g.load_state(&sv_pre)?;
                    }

                    // Advance PD steering step
                    let sy = (-24576.0 + bias + (err_diag * gain).clamp(-8000.0, 8000.0)) as i16;
                    let (sx, sty) = stick_for_yaw(sy, s.cam_yaw, 127.0);
                    let p = GamePad::new(A_BUTTON | Z_TRIG, sx, sty);
                    g.step_game(p)?; loc.push(p);
                }
            }
        }
    }
    println!("Best pin attempt: {best_pin_info}");

    let ploc = pin_local.expect("Did not pin at pillar in sweep");
    g.load_state(&sv_cs)?;
    for &p in &ploc { g.step_game(p)?; pads.push(p); }
    write_m64_pads("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_pin_base.m64", &pads)?;

    // Charge to forward_vel <= -275.0!
    let f_pin = pads.len();
    let mut st = read_state(&g, pads.len() as u32, false);
    let fv0 = st.forward_vel;
    while st.forward_vel > -275.0 && pads.len() - f_pin < 3000 {
        let p = GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0);
        g.step_game(p)?; pads.push(p);
        st = read_state(&g, pads.len() as u32, false);
        if st.action != ACT_BRAKING { bail!("Lost ACT_BRAKING at f={}", pads.len()); }
    }
    let dt = pads.len() - f_pin;
    println!(
        "CHARGED TO -275 (+{dt}f): pos=({:.2},{:.4},{:.2}) fv {:.4} -> {:.4} ({:.4} u/f)",
        st.pos[0], st.pos[1], st.pos[2], fv0, st.forward_vel, (st.forward_vel - fv0) / dt as f32
    );

    // Verify 0 new A presses in PSS!
    let mut prev_a = false;
    let mut new_a = 0u32;
    let mut g_ver = game_gen.create_game()?;
    for (idx, &p) in pads.iter().enumerate() {
        g_ver.step_game(p)?;
        let a_now = (p.button & A_BUTTON) != 0;
        if idx >= 22325 && a_now && !prev_a { new_a += 1; }
        prev_a = a_now;
    }
    let out_m64 = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_hsg275.m64";
    write_m64_pads(out_m64, &pads)?;
    println!("VERIFIED & SAVED {out_m64}: total_f={} new_A_presses_in_pss={new_a} fv={:.2}", pads.len(), st.forward_vel);

    // Quick Stage-3 probe: what happens on pressing B (with A held) from the -275 pinned state?
    let sv_275 = g.save_state();
    for &esc_btn in &[A_BUTTON | B_BUTTON, A_BUTTON | Z_TRIG, A_BUTTON] {
        g.load_state(&sv_275)?;
        println!("--- Escape test btn={:#06x} ---", esc_btn);
        for k in 0..8 {
            let p = if k == 0 { GamePad::new(esc_btn, 0, 0) } else { GamePad::new(A_BUTTON, 0, 0) };
            g.step_game(p)?;
            let s = read_state(&g, (pads.len() + k + 1) as u32, false);
            println!("  +{k}f: pos=({:.1},{:.1},{:.1}) fv={:.1} vy={:.1} yaw={} act={:#010x}",
                s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.vel[1], s.yaw, s.action);
        }
    }
    Ok(())
}
