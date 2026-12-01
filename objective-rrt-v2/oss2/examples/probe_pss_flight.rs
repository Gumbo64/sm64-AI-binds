//! Explore everything reachable from the verified 0.5xA auto-release at f=24878 (fv=-272.93)!
//! Tests pure air steering, landing + HyperWalk steering, B-hops (ACT_JUMP_KICK with A held!),
//! and wall/slope bounces, checking how close Mario gets to:
//!  (1) psscorner release (-6819, -3821.2, -1542.79)
//!  (2) PSS bottom bounce & box room (-6385, -4200, 5770)

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS};
use obrrt_core::read_state;
use sm64_binds::{GamePad, SM64GameGenerator};

fn read_m64_pads(path: &str) -> Result<Vec<GamePad>> {
    let data = std::fs::read(path)?;
    let body = &data[1024..];
    let mut pads = Vec::with_capacity(body.len() / 4);
    for ch in body.chunks_exact(4) {
        let btn = u16::from_be_bytes([ch[0], ch[1]]);
        pads.push(GamePad::new(btn, ch[2] as i8, ch[3] as i8));
    }
    Ok(pads)
}

fn stick_for_yaw(target_yaw: i16, cam_yaw: i16, mag: f32) -> (i8, i8) {
    let rel = (target_yaw.wrapping_sub(cam_yaw) as f32) * std::f32::consts::TAU / 65536.0;
    let sx = (rel.sin() * mag).round().clamp(-127.0, 127.0) as i8;
    let sy = (-rel.cos() * mag).round().clamp(-127.0, 127.0) as i8;
    (sx, sy)
}

fn main() -> Result<()> {
    let path = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_hsg_max.m64";
    let pads = read_m64_pads(path)?;
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let mut g = game_gen.create_game()?;
    for &p in &pads {
        g.step_game(p)?;
    }
    // Step 1 more frame of C-Up to trigger the natural auto-release at f=24878!
    g.step_game(GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0))?;
    let sv_rel = g.save_state();
    let s0 = read_state(&g, (pads.len() + 1) as u32, false);
    println!(
        "Auto-release @ f={}: pos=({:.2},{:.2},{:.2}) fv={:.4} vy={:.2} yaw={} act={:#010x}",
        pads.len() + 1, s0.pos[0], s0.pos[1], s0.pos[2], s0.forward_vel, s0.vel[1], s0.yaw, s0.action
    );

    // 1) Trace 50 frames of air flight with 16 constant stick directions (A held!)
    println!("\n=== 1. AIR FLIGHT SWEEP (16 world stick directions, 50f) ===");
    for i in 0..16 {
        g.load_state(&sv_rel)?;
        let sy_w = (i * 4096 - 32768) as i16;
        let mut landed = None;
        let mut min_d_corner = f32::INFINITY;
        let mut best_corner_info = String::new();
        for f in 1..=60 {
            let s = read_state(&g, (pads.len() + 1 + f) as u32, false);
            let (sx, sy) = stick_for_yaw(sy_w, s.cam_yaw, 127.0);
            g.step_game(GamePad::new(A_BUTTON, sx, sy))?;
            let sn = read_state(&g, (pads.len() + 1 + f) as u32, false);
            let dc = ((sn.pos[0] + 6819.0).powi(2) + (sn.pos[2] + 1542.8).powi(2)).sqrt();
            if dc < min_d_corner {
                min_d_corner = dc;
                best_corner_info = format!(
                    "f+{f:2} pos=({:7.1},{:7.1},{:7.1}) fv={:7.2} vy={:6.1} act={:#010x}",
                    sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.vel[1], sn.action
                );
            }
            if landed.is_none() && (sn.action & 0x0000_0800) == 0 && sn.action != 0x0100_088c {
                landed = Some(format!(
                    "LAND f+{f:2} pos=({:7.1},{:7.1},{:7.1}) fv={:7.2} vy={:6.1} yaw={:6} act={:#010x}",
                    sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.vel[1], sn.yaw, sn.action
                ));
                break;
            }
            if sn.pos[1] < -5500.0 || sn.health <= 0 {
                landed = Some(format!("OOB/DEAD f+{f:2} pos=({:.0},{:.0},{:.0}) fv={:.1}", sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel));
                break;
            }
        }
        println!("sy_w={:6}: {} | min_d_corner={:6.0} ({})", sy_w, landed.unwrap_or_else(|| "STILL_AIR".into()), min_d_corner, best_corner_info);
    }

    // 2) Detailed trace for stick straight SW (-24576, minimum air drag!) and W (-16384) and NW (-8192)
    for &(label, sy_w) in &[("SW(-24576)", -24576i16), ("W(-16384)", -16384i16), ("NW(-8192)", -8192i16), ("N(0)", 0i16)] {
        g.load_state(&sv_rel)?;
        println!("\n=== 2. TRACE {label} ===");
        for f in 1..=45 {
            let s = read_state(&g, (pads.len() + 1 + f) as u32, false);
            let (sx, sy) = stick_for_yaw(sy_w, s.cam_yaw, 127.0);
            g.step_game(GamePad::new(A_BUTTON, sx, sy))?;
            let sn = read_state(&g, (pads.len() + 1 + f) as u32, false);
            if f <= 15 || f % 3 == 0 || (sn.action & 0x0000_0800) == 0 {
                println!(
                    "  +{f:2}: pos=({:7.1},{:7.1},{:7.1}) fv={:7.2} vy={:6.1} yaw={:6} act={:#010x} flr={:.1}",
                    sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.vel[1], sn.yaw, sn.action, sn.floor_y
                );
            }
            if sn.health <= 0 || sn.pos[1] < -5500.0 { break; }
        }
    }

    // 3) Check what happens if we press B on f+1..f+5 (ACT_DIVE? No, A is held, B in FREEFALL is ACT_DIVE!)
    //    OR press Z in FREEFALL -> ACT_GROUND_POUND (stops speed)
    //    OR wait 1 frame before auto-release and release C-Up + press B / stick?
    println!("\n=== 3. B-DIVE IN AIR AT f+1 ===");
    g.load_state(&sv_rel)?;
    for f in 1..=8 {
        let btn = if f == 1 { A_BUTTON | B_BUTTON } else { A_BUTTON };
        g.step_game(GamePad::new(btn, 0, 0))?;
        let sn = read_state(&g, (pads.len() + 1 + f) as u32, false);
        println!(
            "  +{f:2}: pos=({:7.1},{:7.1},{:7.1}) fv={:7.2} vy={:6.1} yaw={:6} act={:#010x}",
            sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.vel[1], sn.yaw, sn.action
        );
    }

    Ok(())
}
