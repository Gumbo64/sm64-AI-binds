//! Live JP WASM verification of `St::{squish_timer, ceil_gap, ceil_normal, ceil_obj}`,
//! `Tech::SquishCancel`, and the `SquishState` / `SquishCancel` lens against the real
//! TTC 100-coin squish cancels in `master_live_120star_jp.m64` around `f=121105` and `f=121159`.

use std::path::{Path, PathBuf};

use obrrt_core::layout::ACT_IDLE;
use obrrt_core::{ACT_SQUISHED, Eta, fold, read_state};
use obrrt_objectives::extra::tech::squishcancel::{SquishCancel, under_steep_surface};
use objective_scattershot::objective::Tree;
use objective_scattershot::objectives::lenses120::squish_state_bin;

fn find_asset(relative: &str) -> Option<PathBuf> {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|root| root.join(relative))
        .find(|path| path.is_file())
}

#[test]
fn ttc_live_jp_wasm_squish_cancel_and_lens_bins() -> anyhow::Result<()> {
    let movie = find_asset("runs/ds_swarm/master_live_120star_jp.m64")
        .or_else(|| find_asset("venturi/runs/ds_swarm/master_live_120star_jp.m64"));
    let rom = find_asset("baserom.jp.z64");
    let (Some(movie), Some(rom)) = (movie, rom) else {
        eprintln!("TTC squish-cancel live JP test skipped: missing local master_live_120star_jp.m64 or baserom.jp.z64");
        return Ok(());
    };

    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let pads = venturi::util::load_m64(movie.to_str().unwrap())?;
    assert!(pads.len() > 121_162, "movie too short: {}", pads.len());

    let mut game = generator.create_game()?;
    let scan_end = pads.len().min(122_000);
    let scan_start = scan_end.saturating_sub(4_000);
    let mut trace = std::collections::BTreeMap::new();
    let mut squish_f: Option<u32> = None;
    let mut instant_cancel_f: Option<u32> = None;
    for (i, &pad) in pads[..scan_end].iter().enumerate() {
        game.step_game(pad)?;
        let f = (i + 1) as u32;
        if i >= scan_start {
            let st = read_state(&game, f, false);
            if (st.level, st.area) == (14, 1) {
                if squish_f.is_none() && st.action == ACT_SQUISHED {
                    squish_f = Some(f);
                }
                if squish_f.is_some()
                    && instant_cancel_f.is_none()
                    && st.action == ACT_IDLE
                    && st.prev_action == ACT_SQUISHED
                {
                    instant_cancel_f = Some(f);
                }
                trace.insert(f, st);
            }
        }
    }
    let f_squish = squish_f.expect("TTC ACT_SQUISHED frame in master_live_120star_jp.m64");
    let f_instant = instant_cancel_f.expect("TTC instant squish cancel frame in master_live_120star_jp.m64");

    let tree = Tree::load(
        r#"{"kind":"Root","params":{"grid_log2":10},"children":[
            {"kind":"SquishState","name":"Squish","params":{"level":14,"area":1}}
        ]}"#,
    )?;
    let lens_bin = |st: &obrrt_core::St| {
        tree.key(st).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)
    };

    // 1. Pre-pinch frame (f_squish - 1: ACT_DIVE_SLIDE under steep moving TTC ceiling).
    let s104 = &trace[&(f_squish - 1)];
    assert_eq!((s104.level, s104.area), (14, 1));
    assert_eq!(s104.squish_timer, 0);
    assert!(s104.ceil_gap() > 0.0 && s104.ceil_gap() <= 180.0, "gap={}", s104.ceil_gap());
    assert!(s104.floor_obj.is_some() && s104.ceil_obj.is_some());
    assert!(SquishCancel::applies(s104), "must activate on pre-pinch frame {}", f_squish - 1);
    assert_eq!(squish_state_bin(s104), 0);
    assert_eq!(lens_bin(s104), None, "SquishState must stay silent on normal non-squish frames");

    // 2. Active squish frame (f_squish: ACT_SQUISHED, squishTimer == 0xFF, steep ceiling).
    let s105 = &trace[&f_squish];
    assert_eq!(s105.action, ACT_SQUISHED);
    assert!(s105.is_squished());
    assert_eq!(s105.squish_timer, 0xFF);
    assert!(s105.ceil_gap() < 160.0, "gap={}", s105.ceil_gap());
    assert!(under_steep_surface(s105), "ceil_normal={:?}", s105.ceil_normal);
    assert!(SquishCancel::applies(s105), "must activate on ACT_SQUISHED frame {f_squish}");
    assert_eq!(squish_state_bin(s105), 1);
    assert_eq!(lens_bin(s105), Some(1));

    // 3. 1-frame space-release cancel frame (f_squish + 1: ACT_WALKING, squishTimer == 0, zero damage).
    let s106 = &trace[&(f_squish + 1)];
    assert_ne!(s106.action, ACT_SQUISHED);
    assert_eq!(s106.squish_timer, 0);
    assert_eq!(s106.health, s104.health);
    assert!(s106.ceil_gap() > 160.0);

    let (met_from_pinch, etas_pinch) = fold(&SquishCancel, &[s104.clone(), s105.clone(), s106.clone()]);
    assert_eq!(met_from_pinch, Some(2), "pre-pinch -> ACT_SQUISHED -> 1-frame cancel must be met");
    assert!(etas_pinch[0].frames() > etas_pinch[1].frames());
    assert_eq!(etas_pinch[2], Eta::Done);

    let (met_from_squish, etas_squish) = fold(&SquishCancel, &[s105.clone(), s106.clone()]);
    assert_eq!(met_from_squish, Some(1), "ACT_SQUISHED -> 1-frame cancel must be met");
    assert_eq!(etas_squish[1], Eta::Done);

    // 4. Same-frame instant squish cancel (ACT_IDLE with prev_action == ACT_SQUISHED, squishTimer == 0).
    let s158 = &trace[&(f_instant - 1)];
    let s159 = &trace[&f_instant];
    assert_eq!(s159.action, ACT_IDLE);
    assert_eq!(s159.prev_action, ACT_SQUISHED);
    assert_eq!(s159.squish_timer, 0);
    assert_eq!(s159.health, s158.health);
    assert_eq!(squish_state_bin(s159), 3);
    assert_eq!(lens_bin(s159), Some(3));

    let (met_same_frame, etas_sf) = fold(&SquishCancel, &[s158.clone(), s159.clone()]);
    assert_eq!(met_same_frame, Some(1), "same-frame squish cancel f={f_instant} must be met");
    assert_eq!(etas_sf[1], Eta::Done);

    Ok(())
}
