//! Test what Mario can actually do after landing in ACT_FREEFALL_LAND on the
//! flat -2866.0 hexagon (-2687..-2328, -2866.0, -5233..-5105) with 0.5xA (A held)!

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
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
    for &p in &pads { g.step_game(p)?; }
    let sv_max = g.save_state();

    // Reproduce the NE-most landing on the hexagon: B(sy=-32768) at f=24877, then fly NE (8192)
    // and also B(sy=20480), fly N (0) for fastest landing (-189.1)
    for &(label, rel_sy, fly_sy) in &[
        ("NE-most (-171.9)", -32768i16, 8192i16),
        ("Fastest (-183.1)", -32768i16, 0i16),
        ("Fastest-B20480 (-189)", 20480i16, 0i16),
    ] {
        g.load_state(&sv_max)?;
        let s0 = read_state(&g, pads.len() as u32, false);
        let (sx0, sy0) = stick_for_yaw(rel_sy, s0.cam_yaw, 127.0);
        g.step_game(GamePad::new(A_BUTTON | B_BUTTON, sx0, sy0))?;
        let mut landed = false;
        let mut land_f = 0;
        for f in 1..=35 {
            let s = read_state(&g, (pads.len() + 1 + f) as u32, false);
            let (sx, sy) = stick_for_yaw(fly_sy, s.cam_yaw, 127.0);
            g.step_game(GamePad::new(A_BUTTON, sx, sy))?;
            let sn = read_state(&g, (pads.len() + 1 + f) as u32, false);
            if sn.action == 0x0400_0471 {
                landed = true;
                land_f = pads.len() + 1 + f;
                println!("\n=== {label}: LANDED @ f={land_f} pos=({:.1},{:.1},{:.1}) fv={:.2} yaw={} ===",
                    sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.yaw);
                break;
            }
        }
        if !landed { println!("\n=== {label}: did not land ==="); continue; }
        let sv_land = g.save_state();

        // Test 1: Neutral stick for 4f then steer SE (+24576 -> moves NW toward Platform 2 / box!)
        for &(mode, wait_n, btn_f) in &[
            ("neutral_only", 20usize, 0u16),
            ("3f_neutral_then_steer_NW", 3, 0),
            ("3f_neutral_then_B_jumpkick", 3, B_BUTTON),
            ("Z_crouchslide_on_f1", 0, Z_TRIG),
        ] {
            g.load_state(&sv_land)?;
            println!("  -- {mode} --");
            for k in 0..12 {
                let s = read_state(&g, (land_f + k) as u32, false);
                let p = if k < wait_n {
                    GamePad::new(A_BUTTON, 0, 0)
                } else {
                    // Want to move NW (-X, +Z -> yaw = +24576 facing SE so negative fv moves NW!)
                    let (sx, sy) = stick_for_yaw(24576, s.cam_yaw, 127.0);
                    let b = if k == wait_n { A_BUTTON | btn_f } else { A_BUTTON };
                    GamePad::new(b, sx, sy)
                };
                g.step_game(p)?;
                let sn = read_state(&g, (land_f + k + 1) as u32, false);
                println!("    +{:2}: pos=({:7.1},{:7.1},{:7.1}) flr={:7.1} fv={:7.2} vy={:5.1} yaw={:6} act={:#010x}",
                    k+1, sn.pos[0], sn.pos[1], sn.pos[2], sn.floor_y, sn.forward_vel, sn.vel[1], sn.yaw, sn.action);
                if sn.pos[1] < -4500.0 { break; }
            }
        }
    }
    Ok(())
}
