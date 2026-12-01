//! Test harness for the ABC PSS Butt-Bounce Directive (`Tech::PssAbcButtBounce`).
//!
//! Loads `runs/pss_abc_05a_entry.m64` (enters PSS normally with A held across the
//! transition for 0.5xA; set `PSS_ABC_NO_A=1` for strict 0xA with A never held),
//! chains `Tech::PssAbcButtBounce` down the slide into the bottom room, verifies
//! ZERO new A presses inside PSS, and reports butt-bounce stats (bounce count,
//! peak post-bounce Y, peak height above floor, freefall transition, box distance).

use std::sync::Arc;

use anyhow::Result;
use obrrt_core::buttons::A_BUTTON;
use obrrt_core::{Generator, Objective, read_state};
use obrrt_objectives::extra::tech::pssabc::{
    ACT_BUTT_SLIDE_AIR, ACT_FREEFALL, ACT_GROUND_POUND, PSS_BOX_POS,
};
use obrrt_search::ga::Worker as GaWorker;
use oss2::archive::write_m64_pads;
use oss2::config::obrrt2_ga_params;
use oss2::util::load_m64;
use rand::SeedableRng;
use rand::rngs::SmallRng;
use sm64_binds::{GamePad, SM64GameGenerator};

fn main() -> Result<()> {
    unsafe {
        std::env::set_var("OBRRT_TECH", "pssabc");
    }
    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    let entry_m64 = std::env::args().nth(1).unwrap_or_else(|| {
        "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_entry.m64".into()
    });
    let base_pads = load_m64(&entry_m64)?;
    let mut g = game_gen.create_game()?;
    for &p in &base_pads {
        g.step_game(p)?;
    }
    let mut cur_save = g.save_state();
    let st0 = read_state(&g, base_pads.len() as u32, true);
    println!(
        "Loaded {} ({} frames): L{}A{} pos=({:.0},{:.0},{:.0}) act={:#010x} A_held={}",
        entry_m64,
        base_pads.len(),
        st0.level,
        st0.area,
        st0.pos[0],
        st0.pos[1],
        st0.pos[2],
        st0.action,
        (base_pads.last().unwrap().button & A_BUTTON) != 0
    );

    let mut rng = SmallRng::seed_from_u64(42);
    let objs = obrrt_objectives::Registry.generate(&st0, &mut rng);
    let obj: Arc<dyn Objective> = objs
        .into_iter()
        .find(|o| o.kind() == "Tech::PssAbcButtBounce")
        .expect("Tech::PssAbcButtBounce should be generated on PSS entry");
    println!("Verified Directive generated: {} ({})", obj.kind(), obj.key());

    let mut worker = GaWorker::new(&game_gen)?;
    let mut params = obrrt2_ga_params();
    params.per_objective_budget = true;

    let mut full_pads: Vec<GamePad> = base_pads.clone();
    let mut total_a_presses_in_pss = 0u32;
    let mut prev_a = (base_pads.last().unwrap().button & A_BUTTON) != 0;
    let mut total_bounces = 0u32;
    let mut max_post_bounce_y = -10000.0f32;
    let mut max_post_bounce_above_floor = 0.0f32;
    let mut freed_after_bounce = false;
    let mut min_box_dist = f32::INFINITY;
    let mut got_star = false;

    // Chain up to 4 segments down the slide and into the bounce/box room.
    for step in 0..4 {
        worker.base.load_state(&cur_save)?;
        let st = read_state(&worker.base, full_pads.len() as u32, false);
        let mut r = SmallRng::seed_from_u64(2026 + step as u64);
        let att = worker.attempt_full(&[obj.as_ref()], &st, None, &mut r, params, None, None)?;
        let seg = att.segments.first();
        let met = seg.is_some_and(|s| s.success);

        worker.tmp.load_state(&cur_save)?;
        let mut prev_st = st.clone();
        let mut bounced_this_seg = false;
        let mut seg_frames = 0u32;
        for s in &att.segments {
            for &p in &s.inputs {
                let a_now = (p.button & A_BUTTON) != 0;
                if a_now && !prev_a {
                    total_a_presses_in_pss += 1;
                }
                prev_a = a_now;
                worker.tmp.step_game(p)?;
                full_pads.push(p);
                seg_frames += 1;

                let cur = read_state(&worker.tmp, full_pads.len() as u32, false);
                if prev_st.action == ACT_BUTT_SLIDE_AIR
                    && cur.action == ACT_BUTT_SLIDE_AIR
                    && prev_st.vel[1] < -5.0
                    && cur.vel[1] > 5.0
                {
                    total_bounces += 1;
                    bounced_this_seg = true;
                    println!(
                        "  [BOUNCE #{total_bounces}] f={} pos=({:.0},{:.0},{:.0}) vy {:.1}->{:.1} floor_ny={:.4}",
                        full_pads.len(),
                        cur.pos[0], cur.pos[1], cur.pos[2],
                        prev_st.vel[1], cur.vel[1], cur.floor_normal[1]
                    );
                }
                if bounced_this_seg {
                    if cur.pos[1] > max_post_bounce_y {
                        max_post_bounce_y = cur.pos[1];
                    }
                    let af = cur.pos[1] - cur.floor_y;
                    if af > max_post_bounce_above_floor {
                        max_post_bounce_above_floor = af;
                    }
                    if prev_st.action == ACT_BUTT_SLIDE_AIR && cur.action == ACT_FREEFALL {
                        freed_after_bounce = true;
                        println!(
                            "  [FREEFALL AFTER BOUNCE] f={} pos=({:.0},{:.0},{:.0}) above_floor={:.1}",
                            full_pads.len(), cur.pos[0], cur.pos[1], cur.pos[2], af
                        );
                    }
                }
                let d_box = cur.dist(PSS_BOX_POS);
                if d_box < min_box_dist {
                    min_box_dist = d_box;
                }
                if cur.action == ACT_GROUND_POUND && cur.hdist(PSS_BOX_POS) < 200.0 {
                    println!(
                        "  [GROUND POUND NEAR BOX] f={} pos=({:.0},{:.0},{:.0}) hdist={:.1}",
                        full_pads.len(), cur.pos[0], cur.pos[1], cur.pos[2], cur.hdist(PSS_BOX_POS)
                    );
                }
                if cur.has_star(19, 0) {
                    got_star = true;
                }
                prev_st = cur;
            }
        }
        cur_save = worker.tmp.save_state();
        println!(
            "Segment {step}: met={met} seg_f={seg_frames} sim_f={} end=({:.0},{:.0},{:.0}) fv={:.1} act={:#010x} box_dist={:.0}",
            att.frames, prev_st.pos[0], prev_st.pos[1], prev_st.pos[2],
            prev_st.forward_vel, prev_st.action, prev_st.dist(PSS_BOX_POS)
        );
        if got_star || met {
            break;
        }
    }

    let out_m64 = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_best.m64";
    write_m64_pads(out_m64, &full_pads)?;
    println!(
        "SUMMARY: total_f={} new_A_presses_in_pss={} bounces={} max_post_bounce_y={:.1} max_above_floor={:.1} freed_after_bounce={} min_box_dist={:.1} got_star={} saved={}",
        full_pads.len(),
        total_a_presses_in_pss,
        total_bounces,
        max_post_bounce_y,
        max_post_bounce_above_floor,
        freed_after_bounce,
        min_box_dist,
        got_star,
        out_m64
    );
    Ok(())
}
