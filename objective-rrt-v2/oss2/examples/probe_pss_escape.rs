use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::read_state;
use oss2::archive::write_m64_pads;
use sm64_binds::{GamePad, SM64GameGenerator};

const ACT_BRAKING: u32 = 0x0400_0445;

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
    let base_path = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_pin_base.m64";
    let mut pads = read_m64_pads(base_path)?;
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let mut g = game_gen.create_game()?;
    for &p in &pads {
        g.step_game(p)?;
    }
    let st0 = read_state(&g, pads.len() as u32, false);
    println!(
        "Loaded pin_base @ f={}: pos=({:.2},{:.4},{:.2}) fv={:.4} yaw={} act={:#010x}",
        pads.len(), st0.pos[0], st0.pos[1], st0.pos[2], st0.forward_vel, st0.yaw, st0.action
    );

    // Charge until ACT_BRAKING ends or 4000 frames, saving checkpoints at -255, -265, and max speed!
    let mut last_braking_pads = pads.clone();
    let mut sv_260 = None;
    let mut pads_260 = Vec::new();
    let mut sv_max = g.save_state();
    let mut max_fv = st0.forward_vel;

    for step in 0..4000 {
        let p = GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0);
        g.step_game(p)?;
        pads.push(p);
        let st = read_state(&g, pads.len() as u32, false);
        if st.action == ACT_BRAKING {
            last_braking_pads = pads.clone();
            sv_max = g.save_state();
            max_fv = st.forward_vel;
            if sv_260.is_none() && st.forward_vel <= -260.0 {
                sv_260 = Some(g.save_state());
                pads_260 = pads.clone();
                println!("Reached -260 @ f={}: pos=({:.2},{:.4},{:.2}) fv={:.4}", pads.len(), st.pos[0], st.pos[1], st.pos[2], st.forward_vel);
            }
        } else {
            println!(
                "ACT_BRAKING ended @ step={step} f={}: pos=({:.2},{:.4},{:.2}) fv={:.4} vy={:.2} yaw={} act={:#010x}",
                pads.len(), st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.vel[1], st.yaw, st.action
            );
            // Print next 10 frames after natural exit!
            for k in 1..=10 {
                let pn = GamePad::new(A_BUTTON, 0, 0);
                g.step_game(pn)?;
                let sn = read_state(&g, (pads.len() + k) as u32, false);
                println!(
                    "  post+{k}: pos=({:.2},{:.2},{:.2}) fv={:.2} vy={:.2} yaw={} act={:#010x}",
                    sn.pos[0], sn.pos[1], sn.pos[2], sn.forward_vel, sn.vel[1], sn.yaw, sn.action
                );
            }
            break;
        }
    }

    // Save the max-speed pinned replay (verified 0 new A presses!)
    let mut prev_a = false;
    let mut new_a = 0u32;
    for (idx, &p) in last_braking_pads.iter().enumerate() {
        let a_now = (p.button & A_BUTTON) != 0;
        if idx >= 22325 && a_now && !prev_a { new_a += 1; }
        prev_a = a_now;
    }
    let out_max = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_hsg_max.m64";
    write_m64_pads(out_max, &last_braking_pads)?;
    println!("Saved {out_max}: f={} max_fv={:.4} new_A_presses_in_pss={new_a}", last_braking_pads.len(), max_fv);

    // Probe escapes from sv_max (and sv_260 if available)!
    for (label, sv_opt, base_len) in [
        ("MAX", Some(sv_max), last_braking_pads.len()),
        ("260", sv_260, pads_260.len()),
    ] {
        let Some(sv) = sv_opt else { continue; };
        println!("\n=== ESCAPE PROBES FROM {label} (f={base_len}) ===");
        for (name, btn0, sx0, sy0, sx1, sy1) in [
            ("B_neutral", A_BUTTON | B_BUTTON, 0, 0, 0, 0),
            ("B_up", A_BUTTON | B_BUTTON, 0, 127, 0, 127),
            ("B_down", A_BUTTON | B_BUTTON, 0, -127, 0, -127),
            ("B_left", A_BUTTON | B_BUTTON, -127, 0, -127, 0),
            ("B_right", A_BUTTON | B_BUTTON, 127, 0, 127, 0),
            ("Release_CUp_neutral", A_BUTTON, 0, 0, 0, 0),
            ("Release_CUp_stick", A_BUTTON, 0, 127, 0, 127),
            ("Z_neutral", A_BUTTON | Z_TRIG, 0, 0, 0, 0),
        ] {
            g.load_state(&sv)?;
            println!("-- {name} --");
            for k in 0..12 {
                let p = if k == 0 {
                    GamePad::new(btn0, sx0, sy0)
                } else {
                    GamePad::new(A_BUTTON, sx1, sy1)
                };
                g.step_game(p)?;
                let s = read_state(&g, (base_len + k + 1) as u32, false);
                println!(
                    "  +{:2}: pos=({:7.1},{:7.1},{:7.1}) fv={:7.2} vy={:6.2} yaw={:6} act={:#010x}",
                    k + 1, s.pos[0], s.pos[1], s.pos[2], s.forward_vel, s.vel[1], s.yaw, s.action
                );
            }
        }
    }
    Ok(())
}
