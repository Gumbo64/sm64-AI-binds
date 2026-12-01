use anyhow::Result;
use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::LEVEL_PSS;
use obrrt_core::read_state;
use oss2::archive::write_m64_pads;
use oss2::util::load_m64;
use sm64_binds::SM64GameGenerator;

fn main() -> Result<()> {
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let m64_path = std::env::args().nth(1).unwrap_or_else(|| {
        "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/v26_14star_pssbox.m64".into()
    });
    let pads = load_m64(&m64_path)?;
    let mut g = game_gen.create_game()?;
    let mut pss_enter = None;
    let mut pss_ctrl = None;
    let mut pss_end = None;
    let mut a_presses_in_pss = 0u32;
    let mut prev_a = false;

    for (i, &p) in pads.iter().enumerate() {
        g.step_game(p)?;
        let f = i + 1;
        let st = read_state(&g, f as u32, false);
        if st.level as u32 == LEVEL_PSS {
            if pss_enter.is_none() {
                pss_enter = Some(f);
                println!("Entered PSS at f={f} pos=({:.1},{:.1},{:.1}) act={:#010x} stars={}",
                    st.pos[0], st.pos[1], st.pos[2], st.action, st.stars);
            }
            let a_now = (p.button & A_BUTTON) != 0;
            if a_now && !prev_a {
                a_presses_in_pss += 1;
            }
            if pss_ctrl.is_none() && st.controllable() {
                pss_ctrl = Some(f);
                println!("First controllable in PSS at f={f} pos=({:.1},{:.1},{:.1}) yaw={} act={:#010x} floor_y={:.1}",
                    st.pos[0], st.pos[1], st.pos[2], st.yaw, st.action, st.floor_y);
            }
            if st.pos[2] > 2800.0 && st.pos[1] < -4000.0 && pss_end.is_none() {
                pss_end = Some(f);
                println!("Reached bottom of slide at f={f} pos=({:.1},{:.1},{:.1}) fv={:.1} vy={:.1} act={:#010x}",
                    st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.vel[1], st.action);
            }
        }
        prev_a = (p.button & A_BUTTON) != 0;
    }
    println!("Total frames={}, pss_enter={:?}, pss_ctrl={:?}, pss_end={:?}, a_presses_in_pss={}",
        pads.len(), pss_enter, pss_ctrl, pss_end, a_presses_in_pss);

    // If requested, export a truncated replay right up to PSS controllable with A held from before PSS entry (0.5xA)!
    if let (Some(enter_f), Some(ctrl_f), Some(out_path)) = (pss_enter, pss_ctrl, std::env::args().nth(2)) {
        let mut out_pads = pads[..ctrl_f].to_vec();
        // Hold A continuously from 30 frames before PSS entry (during warp/load transition) for 0.5xA!
        let hold_start = enter_f.saturating_sub(30);
        for p in &mut out_pads[hold_start..] {
            p.button |= A_BUTTON;
        }
        // Verify that holding A across the PSS load transition still reaches controllable PSS cleanly!
        let mut g2 = game_gen.create_game()?;
        for &p in &out_pads {
            g2.step_game(p)?;
        }
        let st2 = read_state(&g2, out_pads.len() as u32, false);
        println!("Verified 0.5xA PSS entry replay ({} frames): L{}A{} pos=({:.1},{:.1},{:.1}) act={:#010x} ctrl={} A_held={}",
            out_pads.len(), st2.level, st2.area, st2.pos[0], st2.pos[1], st2.pos[2], st2.action, st2.controllable(),
            (out_pads.last().unwrap().button & A_BUTTON) != 0);
        write_m64_pads(&out_path, &out_pads)?;
        println!("Saved 0.5xA PSS entry replay to {out_path}");
    }
    Ok(())
}
