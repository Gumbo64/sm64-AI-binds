//! Live JP WASM smoke & proactive-coverage verification of the 5 upgraded tech directives
//! (`Tech::SquishCancel`, `Tech::SafeLand`, `WallKick::Redirect` / `WallKick::Chain`,
//! `Tech::BrakingHsg`, `Tech::PoleRedirect`) across real `master_live_120star_jp.m64` frames
//! (Castle Grounds/Lobby, BoB, WF, CCM, HMC, WDW, TTC).

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use obrrt_core::layout::{
    ACT_FLAG_AIR, ACT_FLAG_SWIMMING, INTERACT_POLE, LEVEL_BOB, LEVEL_CASTLE, LEVEL_CASTLE_GROUNDS,
    LEVEL_CCM, LEVEL_HMC, LEVEL_TTC, LEVEL_WDW,
};
use obrrt_core::{ACT_SQUISHED, Eta, Mem, Objective, St, read_state};
use obrrt_objectives::extra::tech::cupbraking::{classify_braking_bypass, is_shallow_water_state};
use obrrt_objectives::extra::tech::squishcancel::{is_laggy_or_cancelable_action, under_steep_surface};

fn find_asset(relative: &str) -> Option<PathBuf> {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|root| root.join(relative))
        .find(|path| path.is_file())
}

fn legacy_squish_applies(s: &St) -> bool {
    if !s.alive() || s.modal() || s.play_mode != 0 {
        return false;
    }
    if s.action == ACT_SQUISHED {
        return s.action_state == 0 || under_steep_surface(s);
    }
    if !s.controllable() || s.squish_timer > 0 {
        return false;
    }
    let gap = s.ceil_gap();
    let has_dyn = s.floor_obj.is_some() || s.ceil_obj.is_some();
    if (0.0..=180.0).contains(&gap) && has_dyn {
        return true;
    }
    s.ceil_obj.is_some() && (0.0..=320.0).contains(&gap) && is_laggy_or_cancelable_action(s)
}

fn legacy_safeland_applies(s: &St) -> bool {
    if !s.alive() || !s.controllable() || (s.action & ACT_FLAG_AIR == 0) {
        return false;
    }
    let h = s.pos[1] - s.floor_y;
    s.vel[1] <= -35.0 && h >= 120.0 && s.floor_y > -10500.0 && s.floor_y > s.water_level as f32 + 40.0
}

fn legacy_wall_normal(s: &St) -> bool {
    s.wall_normal.is_some_and(|n| n[1].abs() < 0.35 && n[0].hypot(n[2]) > 0.5)
}

fn legacy_braking_hsg_applies(s: &St) -> bool {
    if !s.alive() || !s.controllable() || s.action & ACT_FLAG_SWIMMING != 0 {
        return false;
    }
    let slide = matches!(s.zone(), (11, 1) | (5, 2) | (27, 1) | (36, 2));
    let shallow = is_shallow_water_state(s);
    classify_braking_bypass(s.floor_type, s.floor_normal, slide, shallow).is_some()
        || (s.floor_normal[1] >= 0.9971 && s.forward_vel <= -80.0)
}

fn legacy_poleredirect_applies(s: &St) -> bool {
    let v = s.vel[0].hypot(s.vel[2]);
    let id = s.action & 0x1FF;
    if !s.alive() || !s.controllable() || v < 150.0 {
        return false;
    }
    s.objects().iter().any(|o| {
        if o.interact_type != INTERACT_POLE {
            return false;
        }
        if s.forward_vel.abs() < 0.5 && s.hdist(o.pos) < 60.0 {
            return true;
        }
        if s.action & ACT_FLAG_AIR == 0 || !(0x80..0xA0).contains(&id) {
            return false;
        }
        let (dx, dz) = (o.pos[0] - s.pos[0], o.pos[2] - s.pos[2]);
        let d = dx.hypot(dz);
        if !(1.0..=3000.0).contains(&d) || (s.pos[1] - (o.pos[1] + 150.0)).abs() > 600.0 {
            return false;
        }
        let (ux, uz) = (s.vel[0] / v, s.vel[2] / v);
        let along = dx * ux + dz * uz;
        let miss = (dx * uz - dz * ux).abs();
        along >= 0.906 * d && miss <= 150.0
    })
}

#[test]
fn live_jp_wasm_proactive_directives_fire_without_flat_ground_spam() -> anyhow::Result<()> {
    let movie = find_asset("runs/ds_swarm/master_live_120star_jp.m64")
        .or_else(|| find_asset("objective-rrt-v2/runs/ds_swarm/master_live_120star_jp.m64"));
    let rom = find_asset("baserom.jp.z64");
    let (Some(movie), Some(rom)) = (movie, rom) else {
        eprintln!("Proactive tech live JP test skipped: missing local master_live_120star_jp.m64 or baserom.jp.z64");
        return Ok(());
    };

    obrrt_core::geo::want_static_floors();
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let pads = oss2::util::load_m64(movie.to_str().unwrap())?;
    let max_frame = pads.len().min(122_000);

    let mut game = generator.create_game()?;
    let mut legacy_hits: BTreeMap<&'static str, usize> = BTreeMap::new();
    let mut proactive_hits: BTreeMap<&'static str, usize> = BTreeMap::new();
    let mut max_per_frame: BTreeMap<&'static str, usize> = BTreeMap::new();
    let mut sampled_frames = 0usize;
    let mut quiet_flat_frames = 0usize;
    let mut ttc_pre_approach_hits = 0usize;
    let mut lobby_hsg_discovered = 0usize;

    let tracked_levels = [
        LEVEL_CASTLE_GROUNDS as u16,
        LEVEL_CASTLE as u16,
        LEVEL_BOB as u16,
        LEVEL_CCM as u16,
        LEVEL_HMC as u16,
        LEVEL_WDW as u16,
        LEVEL_TTC as u16,
    ];
    let mut seen_zones = std::collections::HashSet::new();
    let mut in_ttc = false;

    for (i, &pad) in pads[..max_frame].iter().enumerate() {
        game.step_game(pad)?;
        let f = (i + 1) as u32;
        // Sample every 15th frame overall, plus every frame inside TTC (frame-number
        // independent so banking faster master_live_120star_jp.m64 never shifts TTC
        // out of a hardcoded frame window) and periodic frames for static geo caches.
        let need_quick = f % 15 == 0 || in_ttc || f % 120 == 1;
        if !need_quick {
            continue;
        }
        let st = read_state(&game, f, true);
        in_ttc = st.level == LEVEL_TTC as u16;
        seen_zones.insert(st.zone());
        if !tracked_levels.contains(&st.level) || !st.alive() || st.modal() || st.play_mode != 0 {
            continue;
        }
        if !st.controllable() && st.action != ACT_SQUISHED {
            continue;
        }
        sampled_frames += 1;

        if legacy_squish_applies(&st) {
            *legacy_hits.entry("Tech::SquishCancel").or_default() += 1;
        }
        if legacy_safeland_applies(&st) {
            *legacy_hits.entry("Tech::SafeLand").or_default() += 1;
        }
        if legacy_wall_normal(&st) && st.forward_vel >= 32.0 {
            *legacy_hits.entry("WallKick::Redirect").or_default() += 1;
        }
        if legacy_wall_normal(&st) {
            *legacy_hits.entry("WallKick::Chain").or_default() += 1;
        }
        if legacy_braking_hsg_applies(&st) {
            *legacy_hits.entry("Tech::BrakingHsg").or_default() += 1;
        }
        if legacy_poleredirect_applies(&st) {
            *legacy_hits.entry("Tech::PoleRedirect").or_default() += 1;
        }

        let mut out: Vec<std::sync::Arc<dyn Objective>> = Vec::new();
        obrrt_objectives::extra::tech::generate_level(&st, &mut out);

        let mut frame_counts: BTreeMap<&'static str, usize> = BTreeMap::new();
        for o in &out {
            let k = o.kind();
            if matches!(
                k,
                "Tech::SquishCancel"
                    | "Tech::SafeLand"
                    | "WallKick::Redirect"
                    | "WallKick::Chain"
                    | "Tech::BrakingHsg"
                    | "Tech::PoleRedirect"
            ) {
                // Every generated objective must produce finite start ETA (no NaN/inf/panic!).
                let mut mem = Mem::default();
                let e0 = o.eta(&st, &st, &mut mem);
                assert!(
                    matches!(e0, Eta::Frames(v) if v.is_finite()) || e0 == Eta::Done,
                    "non-finite start ETA for {k} at f={f} zone={:?}: {e0:?}",
                    st.zone()
                );
                *frame_counts.entry(k).or_default() += 1;
            }
        }
        for (&k, &cnt) in &frame_counts {
            *proactive_hits.entry(k).or_default() += 1;
            let m = max_per_frame.entry(k).or_default();
            if cnt > *m {
                *m = cnt;
            }
        }
        if in_ttc && st.action != ACT_SQUISHED && !legacy_squish_applies(&st) && frame_counts.contains_key("Tech::SquishCancel") {
            ttc_pre_approach_hits += 1;
        }
        if st.level == LEVEL_CASTLE as u16
            && st.area == 1
            && st.floor_normal[1] >= 0.999
            && frame_counts.contains_key("Tech::BrakingHsg")
        {
            lobby_hsg_discovered += 1;
        }
        if (st.action & ACT_FLAG_AIR == 0)
            && st.floor_normal[1] >= 0.999
            && frame_counts.is_empty()
        {
            quiet_flat_frames += 1;
        }
    }

    eprintln!("=== Live JP WASM Proactive Coverage ({sampled_frames} sampled frames across tracked levels) ===");
    for k in [
        "Tech::SquishCancel",
        "Tech::SafeLand",
        "WallKick::Redirect",
        "WallKick::Chain",
        "Tech::BrakingHsg",
        "Tech::PoleRedirect",
    ] {
        let bef = legacy_hits.get(k).copied().unwrap_or(0);
        let aft = proactive_hits.get(k).copied().unwrap_or(0);
        let pct = 100.0 * (aft as f64) / (sampled_frames.max(1) as f64);
        let max_c = max_per_frame.get(k).copied().unwrap_or(0);
        eprintln!("  {k:<20} before={bef:<5} after={aft:<5} ({pct:5.1}%)  max_objs/frame={max_c}");
    }
    eprintln!("  TTC proactive pre-squish approach frames: {ttc_pre_approach_hits}");
    eprintln!("  Castle Lobby 0x13 stair HSG proactive discoveries from flat floor: {lobby_hsg_discovered}");
    eprintln!("  Quiet flat-ground frames (0 of 5 upgraded directives firing): {quiet_flat_frames}");

    // Core assertions:
    // 1. Static geometry was loaded and all 5 upgraded directives gained real proactive coverage.
    assert!(ttc_pre_approach_hits > 0, "Tech::SquishCancel must fire proactively BEFORE a TTC squish!");
    assert!(lobby_hsg_discovered > 0, "Tech::BrakingHsg should proactively discover Castle Lobby 0x13 stair slopes!");
    for k in [
        "Tech::SquishCancel",
        "Tech::SafeLand",
        "WallKick::Redirect",
        "WallKick::Chain",
        "Tech::BrakingHsg",
        "Tech::PoleRedirect",
    ] {
        let aft = proactive_hits.get(k).copied().unwrap_or(0);
        let bef = legacy_hits.get(k).copied().unwrap_or(0);
        assert!(aft > bef, "{k} proactive coverage ({aft}) should exceed legacy ({bef})");
        // Tight non-spam ceiling: none of the specialized tech directives should blanket >50% of all gameplay frames.
        assert!(
            aft * 2 < sampled_frames,
            "{k} fired on {aft}/{sampled_frames} frames (>50%) — too broad!"
        );
    }
    // 2. Boundedness: no candidate explosion on any single frame.
    assert!(
        max_per_frame.get("Tech::BrakingHsg").copied().unwrap_or(0) <= 2,
        "Tech::BrakingHsg must stay bounded to <= 2 proactive slopes per frame"
    );
    assert!(
        max_per_frame.get("WallKick::Redirect").copied().unwrap_or(0) <= 1,
        "WallKick::Redirect must stay bounded to <= 1 per frame"
    );
    // 3. Plenty of real flat-ground frames remain completely quiet (non-spam proof).
    assert!(
        quiet_flat_frames >= 100,
        "expected >= 100 quiet flat-ground frames with 0 proactive tech spam, got {quiet_flat_frames}"
    );

    Ok(())
}
