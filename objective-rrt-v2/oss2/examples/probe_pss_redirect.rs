//! Test landing on the 100% flat hexagonal platform at (-2538, -2866.0, -5000) (n=(0,1,0))
//! from the verified 0.5xA -272.93 auto-release at f=24878, to see if Mario can HyperWalk
//! and redirect his hyperspeed toward Platform 2 (-4792, -3057, -2985) or psscorner (-6819, -3821, -1543)!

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
    for &p in &pads { g.step_game(p)?; }
    g.step_game(GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0))?;
    let sv_rel = g.save_state();

    // Sweep: dive_frame (0 = no dive, 1..20 = press B on frame f) x stick_dir (braking NE/N/E/NW)
    let mut best_land: Vec<String> = Vec::new();
    let mut min_y_above_plat = f32::INFINITY;
    let mut best_close = String::new();

    for dive_f in [0usize, 1, 2, 3, 5, 8, 12, 16] {
        for &sy_w in &[8192i16, 4096, 12288, 0, 16384, -4096, -8192, -16384] {
            g.load_state(&sv_rel)?;
            for f in 1..=35 {
                let s = read_state(&g, (pads.len() + 1 + f) as u32, false);
                let (sx, sy) = stick_for_yaw(sy_w, s.cam_yaw, 127.0);
                let btn = if f == dive_f { A_BUTTON | B_BUTTON } else { A_BUTTON };
                g.step_game(GamePad::new(btn, sx, sy))?;
                let sn = read_state(&g, (pads.len() + 1 + f) as u32, false);
                // Check if over the flat platform (-2800..-2200, -5300..-4700) or ANY floor
                if sn.floor_y > -4000.0 && sn.pos[1] - sn.floor_y < min_y_above_plat && sn.pos[1] >= sn.floor_y - 5.0 {
                    min_y_above_plat = sn.pos[1] - sn.floor_y;
                    best_close = format!(
                        "dive={dive_f} sy={sy_w} f+{f:2}: pos=({:.1},{:.1},{:.1}) flr={:.1} (dy={:.1}) fv={:.2} vy={:.1} act={:#010x}",
                        sn.pos[0], sn.pos[1], sn.pos[2], sn.floor_y, sn.pos[1] - sn.floor_y, sn.forward_vel, sn.vel[1], sn.action
                    );
                }
                if (sn.action & 0x0000_0800) == 0 && sn.action != 0x0100_088c && sn.action != 0x0188_088a {
                    best_land.push(format!(
                        "LANDED!! dive={dive_f} sy={sy_w} f+{f:2}: pos=({:.1},{:.1},{:.1}) flr={:.1} fv={:.2} vy={:.1} act={:#010x}",
                        sn.pos[0], sn.pos[1], sn.pos[2], sn.floor_y, sn.forward_vel, sn.vel[1], sn.action
                    ));
                    break;
                }
                if sn.pos[1] < -4500.0 { break; }
            }
        }
    }
    println!("Closest to any floor: {best_close}");
    println!("Total landings found: {}", best_land.len());
    for l in best_land.iter().take(15) {
        println!("  {l}");
    }
    Ok(())
}
