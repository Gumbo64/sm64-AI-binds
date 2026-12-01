//! Check FinalJamb-W (-6869, -4030.5, -1778) and FinalJamb-E (-5845, -4030.8, -1778)
//! using real 0.5xA PSS states from runs/pss_abc_05a_best.m64, plus test D_CBUTTONS
//! release from Arch3-W (runs/pss_abc_05a_hsg_max.m64).

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, D_CBUTTONS, U_CBUTTONS, Z_TRIG};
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

fn main() -> Result<()> {
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;

    // 1. Test D_CBUTTONS (exit C-Up camera) from Arch3-W max speed (-272.81)
    let pads_hsg = read_m64_pads("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_hsg_max.m64")?;
    let mut g = game_gen.create_game()?;
    for &p in &pads_hsg { g.step_game(p)?; }
    let sv_hsg = g.save_state();
    println!("=== 1. D_CBUTTONS ESCAPE FROM ARCH3-W (-272.81) ===");
    for &(label, b0, sx, sy) in &[
        ("D_CBUTTONS neutral", A_BUTTON | D_CBUTTONS, 0i8, 0i8),
        ("D_CBUTTONS stick_up", A_BUTTON | D_CBUTTONS, 0, 127),
        ("D_CBUTTONS + B", A_BUTTON | D_CBUTTONS | B_BUTTON, 0, 0),
        ("D_CBUTTONS + Z", A_BUTTON | D_CBUTTONS | Z_TRIG, 0, 0),
    ] {
        g.load_state(&sv_hsg)?;
        println!("-- {label} --");
        for k in 0..6 {
            let p = if k == 0 { GamePad::new(b0, sx, sy) } else { GamePad::new(A_BUTTON, sx, sy) };
            g.step_game(p)?;
            let s = read_state(&g, (pads_hsg.len() + k + 1) as u32, false);
            println!("  +{}: pos=({:7.1},{:7.1},{:7.1}) fv={:7.2} vy={:5.1} yaw={:6} act={:#010x}",
                k+1, s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.vel[1], s.yaw, s.action);
        }
    }

    // 2. Inspect where pss_abc_05a_best.m64 passes z = -2600..-1600 (FinalJamb-W / FinalJamb-E)
    let pads_best = read_m64_pads("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_best.m64")?;
    let mut g2 = game_gen.create_game()?;
    println!("\n=== 2. PSS_ABC_05A_BEST PASSING FINAL JAMB ===");
    for (idx, &p) in pads_best.iter().enumerate() {
        g2.step_game(p)?;
        if idx < 22325 { continue; }
        let s = read_state(&g2, (idx + 1) as u32, false);
        if s.pos[0] < -5500.0 && (-2800.0..-1400.0).contains(&s.pos[2]) && s.pos[1] < -3500.0 {
            if idx % 3 == 0 {
                println!("  f={}: pos=({:7.1},{:7.1},{:7.1}) fv={:6.2} vy={:5.1} yaw={:6} act={:#010x}",
                    idx+1, s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.vel[1], s.yaw, s.action);
            }
        }
    }
    Ok(())
}
