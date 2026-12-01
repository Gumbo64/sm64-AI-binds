//! Sweep pressing B / D_CBUTTONS + 32 stick directions on frames BEFORE auto-release
//! from Arch3-W (runs/pss_abc_05a_hsg_max.m64) to map the exact reachable (yaw, fv, action, pos)
//! set from early button/stick releases!

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, D_CBUTTONS, U_CBUTTONS};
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

    // Save checkpoints at f = max - 200, max - 50, max - 10, max - 2, max - 1, max
    let n = pads.len();
    let targets = [n - 500, n - 100, n - 20, n - 5, n - 2, n - 1, n];
    let mut saves = Vec::new();
    for (idx, &p) in pads.iter().enumerate() {
        g.step_game(p)?;
        let f = idx + 1;
        if targets.contains(&f) {
            let s = read_state(&g, f as u32, false);
            saves.push((f, s.forward_vel, s.cam_yaw, g.save_state()));
        }
    }

    println!("=== EARLY RELEASE SWEEP (B + 32 stick angles & D_CBUTTONS + 32 stick angles) ===");
    for (f, fv0, cam_yaw, sv) in &saves {
        let mut air_escapes = Vec::new();
        let mut min_yaw = i32::MAX;
        let mut max_yaw = i32::MIN;
        let mut max_spd = 0.0f32;
        let mut landings = Vec::new();

        for &(btn_name, btn) in &[("B", A_BUTTON | B_BUTTON), ("CDown", A_BUTTON | D_CBUTTONS)] {
            for i in 0..32 {
                let sy_w = (i * 2048 - 32768) as i16;
                let (sx, sy) = stick_for_yaw(sy_w, *cam_yaw, 127.0);
                g.load_state(sv)?;
                // Step 3 frames: frame 0 presses btn+stick, frames 1-2 hold A+stick
                let mut escaped_air = None;
                for k in 0..4 {
                    let p = if k == 0 {
                        GamePad::new(btn, sx, sy)
                    } else {
                        GamePad::new(A_BUTTON, sx, sy)
                    };
                    g.step_game(p)?;
                    let s = read_state(&g, (*f + k + 1) as u32, false);
                    if (s.action & 0x0000_0800) != 0 && s.forward_vel.abs() > 110.0 {
                        escaped_air = Some((k + 1, s));
                        break;
                    }
                }
                if let Some((kf, s)) = escaped_air {
                    let y = s.yaw as i32;
                    if y < min_yaw { min_yaw = y; }
                    if y > max_yaw { max_yaw = y; }
                    if s.forward_vel.abs() > max_spd { max_spd = s.forward_vel.abs(); }
                    air_escapes.push((btn_name, sy_w, kf, s.yaw, s.forward_vel, s.action));
                    // Trace 30 frames with minimal drag (SW) and with NE braking to see if it lands anywhere!
                    for &fly_sy in &[-24576i16, 8192, 0] {
                        let sv_air = g.save_state();
                        for ff in 1..=32 {
                            let sc = read_state(&g, (*f + kf + ff) as u32, false);
                            let (fsx, fsy) = stick_for_yaw(fly_sy, sc.cam_yaw, 127.0);
                            g.step_game(GamePad::new(A_BUTTON, fsx, fsy))?;
                            let sn = read_state(&g, (*f + kf + ff) as u32, false);
                            if (sn.action & 0x0000_0800) == 0 && sn.pos[1] > -5000.0 {
                                landings.push(format!(
                                    "{btn_name}(sy={sy_w},fly={fly_sy}) -> pos=({:.0},{:.0},{:.0}) fv={:.1} act={:#010x}",
                                    sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.action
                                ));
                                break;
                            }
                            if sn.pos[1] < -5000.0 { break; }
                        }
                        g.load_state(&sv_air)?;
                    }
                }
            }
        }
        if air_escapes.is_empty() {
            println!("f={f} (fv={fv0:7.2}): 0 hyperspeed air escapes (all capped to <=100 in ACT_BUTT_SLIDE)");
        } else {
            println!(
                "f={f} (fv={fv0:7.2}): {} hyperspeed air escapes | yaw=[{min_yaw}, {max_yaw}] max_|fv|={max_spd:.2} | landings={}",
                air_escapes.len(), landings.len()
            );
            for l in landings.iter().take(4) {
                println!("    LAND: {l}");
            }
        }
    }
    Ok(())
}
