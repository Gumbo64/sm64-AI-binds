use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::LEVEL_PSS;
use obrrt_core::read_state;
use obrrt_objectives::extra::tech::pssabc::{
    ACT_BRAKING, ACT_BUTT_SLIDE_AIR, ACT_FREEFALL, ACT_GROUND_POUND, PSS_BOX_POS,
};
use oss2::util::load_m64;
use sm64_binds::SM64GameGenerator;

fn main() -> Result<()> {
    let m64_path = std::env::args().nth(1).unwrap_or_else(|| {
        "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_explore/best.m64".into()
    });
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let pads = load_m64(&m64_path)?;
    let mut g = game_gen.create_game()?;

    let mut in_pss = false;
    let mut prev_a = false;
    let mut a_presses_in_pss = 0u32;
    let mut a_releases_in_pss = 0u32;
    let mut b_presses_in_pss = 0u32;
    let mut prev_b = false;
    let mut z_presses_in_pss = 0u32;
    let mut prev_z = false;
    let mut bounces = 0u32;
    let mut max_post_bounce_y = -10000.0f32;
    let mut max_post_bounce_af = 0.0f32;
    let mut bounced_any = false;
    let mut prev_st = read_state(&g, 0, false);
    let mut star_box_f = None;
    let mut star_u21_f = None;
    let mut max_fv = 0.0f32;
    let mut braking_frames = 0u32;
    let mut min_box_dist = f32::INFINITY;

    for (i, &p) in pads.iter().enumerate() {
        let f = i + 1;
        g.step_game(p)?;
        let st = read_state(&g, f as u32, false);
        let a_now = (p.button & A_BUTTON) != 0;
        let b_now = (p.button & B_BUTTON) != 0;
        let z_now = (p.button & Z_TRIG) != 0;

        if st.level as u32 == LEVEL_PSS {
            if !in_pss {
                in_pss = true;
                println!("Entered PSS at f={f} stars={} has_box={} has_u21={} A_held={a_now}",
                    st.stars, st.has_star(19, 0), st.has_star(19, 1));
            } else {
                if a_now && !prev_a {
                    a_presses_in_pss += 1;
                    println!("  [A PRESS #{a_presses_in_pss}] f={f} pos=({:.0},{:.0},{:.0}) act={:#010x}",
                        st.pos[0], st.pos[1], st.pos[2], st.action);
                }
                if !a_now && prev_a {
                    a_releases_in_pss += 1;
                }
                if b_now && !prev_b { b_presses_in_pss += 1; }
                if z_now && !prev_z { z_presses_in_pss += 1; }
            }
            if st.forward_vel.abs() > max_fv { max_fv = st.forward_vel.abs(); }
            if st.action == ACT_BRAKING { braking_frames += 1; }
            let d_box = st.dist(PSS_BOX_POS);
            if d_box < min_box_dist { min_box_dist = d_box; }

            if prev_st.action == ACT_BUTT_SLIDE_AIR
                && st.action == ACT_BUTT_SLIDE_AIR
                && prev_st.vel[1] < -5.0
                && st.vel[1] > 5.0
            {
                bounces += 1;
                bounced_any = true;
                println!("  [BOUNCE #{bounces}] f={f} pos=({:.0},{:.0},{:.0}) vy {:.1}->{:.1} fv={:.1} ny={:.4}",
                    st.pos[0], st.pos[1], st.pos[2], prev_st.vel[1], st.vel[1], st.forward_vel, st.floor_normal[1]);
            }
            if bounced_any {
                if st.pos[1] > max_post_bounce_y { max_post_bounce_y = st.pos[1]; }
                let af = st.pos[1] - st.floor_y;
                if af > max_post_bounce_af { max_post_bounce_af = af; }
                if prev_st.action == ACT_BUTT_SLIDE_AIR && st.action == ACT_FREEFALL {
                    println!("  [FREEFALL AFTER BOUNCE] f={f} pos=({:.0},{:.0},{:.0}) above_floor={:.1}",
                        st.pos[0], st.pos[1], st.pos[2], af);
                }
            }
            if st.action == ACT_GROUND_POUND && st.hdist(PSS_BOX_POS) < 300.0 {
                println!("  [GROUND POUND] f={f} pos=({:.0},{:.0},{:.0}) hdist={:.1}",
                    st.pos[0], st.pos[1], st.pos[2], st.hdist(PSS_BOX_POS));
            }
            if star_box_f.is_none() && st.has_star(19, 0) {
                star_box_f = Some(f);
                println!("  [GOT PSS BOX STAR (19,0)] f={f} pos=({:.0},{:.0},{:.0})",
                    st.pos[0], st.pos[1], st.pos[2]);
            }
            if star_u21_f.is_none() && st.has_star(19, 1) {
                star_u21_f = Some(f);
                println!("  [GOT PSS UNDER-21 STAR (19,1)] f={f} pos=({:.0},{:.0},{:.0})",
                    st.pos[0], st.pos[1], st.pos[2]);
            }
        }
        prev_a = a_now;
        prev_b = b_now;
        prev_z = z_now;
        prev_st = st;
    }

    println!("AUDIT SUMMARY ({m64_path}):");
    println!("  total_frames={} stars_end={} box_star={:?} u21_star={:?}",
        pads.len(), prev_st.stars, star_box_f, star_u21_f);
    println!("  in_pss: A_presses={} A_releases={} B_presses={} Z_presses={}",
        a_presses_in_pss, a_releases_in_pss, b_presses_in_pss, z_presses_in_pss);
    println!("  physics: max_|fv|={:.1} braking_frames={} bounces={} max_post_bounce_y={:.1} max_af={:.1} min_box_dist={:.1}",
        max_fv, braking_frames, bounces, max_post_bounce_y, max_post_bounce_af, min_box_dist);
    Ok(())
}
