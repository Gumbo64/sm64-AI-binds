//! Input-only US SL meadow checks. The live tests require the shared k42 prefix.
use obrrt_core::buttons::{
    B_BUTTON, D_CBUTTONS, L_CBUTTONS, R_CBUTTONS, R_TRIG, U_CBUTTONS, Z_TRIG,
};
use obrrt_core::{GamePad, St, read_state};
use obrrt_objectives::extra::collectibles::{
    generate_level, shell_kin,
    shell_route::{coins_potential, potential_tier, projected_exit_frames},
};
use sm64_binds::SM64Game;

const ROOT: &str = "/workspaces/sm64-combined/sm64-AI-binds";
const LANDING: u32 = 101628;

fn landing() -> anyhow::Result<Option<SM64Game>> {
    let rom = format!("{ROOT}/baserom.us.z64");
    let seed = format!("{ROOT}/venturi/runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64");
    if !std::path::Path::new(&rom).is_file() || !std::path::Path::new(&seed).is_file() {
        eprintln!("skipping live SL check without US ROM and k42 prefix");
        return Ok(None);
    }
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let pads = venturi::util::load_m64(&seed)?;
    assert_eq!(pads.len(), LANDING as usize);
    for pad in pads {
        game.step_game(pad)?;
    }
    Ok(Some(game))
}

fn sweep(s: &St) -> std::sync::Arc<dyn obrrt_core::Objective> {
    let mut out = Vec::new();
    generate_level(s, &mut out);
    out.into_iter()
        .find(|o| o.kind() == "Coins::ShellMeadowSweep" && o.base_criteria(s))
        .unwrap()
}

#[test]
fn red6_projection_charges_the_shortest_turn() {
    let red = [-529., 1000., -5329.];
    let pos = [-529., 1100., -4769.];
    assert_eq!(projected_exit_frames(pos, i16::MIN, red), 10.);
    assert_eq!(projected_exit_frames(pos, 0, red), 26.);
    assert_eq!(projected_exit_frames(pos, i16::MAX, red), 10. + 1. / 2048.);
}

#[test]
fn snow_genes_change_rng_without_switching_camera() -> anyhow::Result<()> {
    let Some(mut game) = landing()? else {
        return Ok(());
    };
    let save = game.save_state();
    let s = read_state(&game, LANDING, true);
    assert_eq!(s.cam_selection & 4, 4);
    let overlay = sweep(&s).pad_overlay().unwrap();
    let pad = |button, x, y| overlay.pad(std::slice::from_ref(&s), &[], GamePad::new(button, x, y));
    let straight = pad(B_BUTTON, 0, 0);
    let angle = s.yaw as f32 * std::f32::consts::TAU / 65536.;
    assert_eq!(
        (straight.stick_x, straight.stick_y),
        shell_kin::stick_towards(angle, s.cam_yaw, 76.)
    );

    for (x, y, c) in [
        (-80, 0, L_CBUTTONS),
        (80, 0, R_CBUTTONS),
        (0, 80, U_CBUTTONS),
        (0, -80, D_CBUTTONS),
    ] {
        let base = pad(0, x, y);
        let tapped = pad(Z_TRIG | R_TRIG, x, y);
        assert_eq!(tapped.button, base.button | c);
        assert_eq!(tapped.button & R_TRIG, 0);
        assert_eq!(
            (tapped.stick_x, tapped.stick_y),
            (base.stick_x, base.stick_y)
        );
        let held = overlay.pad(
            std::slice::from_ref(&s),
            &[tapped],
            GamePad::new(Z_TRIG, x, y),
        );
        assert_eq!(held.button & c, 0);
        let mut trace = |first| -> anyhow::Result<Vec<u16>> {
            game.load_state(&save)?;
            let mut seeds = Vec::new();
            for i in 1..=24 {
                game.step_game(if i == 1 { first } else { GamePad::new(0, 0, 0) })?;
                let st = read_state(&game, LANDING + i, false);
                assert_eq!(st.cam_selection & 4, 4);
                seeds.push(st.rng_seed);
            }
            Ok(seeds)
        };
        let delta = trace(base)? != trace(tapped)?;
        if c == R_CBUTTONS {
            assert!(delta, "C-right must change the snow RNG trace");
        }
    }

    Ok(())
}

#[test]
fn live_cloud_phases() -> anyhow::Result<()> {
    let Some(mut game) = landing()? else {
        return Ok(());
    };
    let mut history = vec![read_state(&game, LANDING, true)];
    let mut played = Vec::new();
    let policy = sweep(&history[0]).gen0_policies(&history[0]).remove(0).1;
    let mut seen = [false; 3];
    assert_eq!(coins_potential(&history[0]), None);
    for i in 1..=110 {
        let pad = policy.pad(&history, &played);
        game.step_game(pad)?;
        played.push(pad);
        let s = read_state(&game, LANDING + i, true);
        let moving = s
            .objects()
            .iter()
            .filter(|o| {
                o.bhv_name() == "bhvMovingYellowCoin"
                    && (-3800. ..=-800.).contains(&o.pos[0])
                    && (-5400. ..=-2400.).contains(&o.pos[2])
            })
            .count();
        if moving >= 4 {
            let total = s.coins as usize + moving;
            let tier = match total {
                0..=59 => 0,
                60..=139 => 1,
                _ => 2,
            };
            assert_eq!(coins_potential(&s), Some(total));
            assert_eq!(potential_tier(&s), Some(tier));
            if s.coins < 30 {
                seen[tier as usize] = true;
            }
        }
        if i == 4 {
            assert_eq!(coins_potential(&s), Some(15));
            assert!(
                s.objects()
                    .iter()
                    .any(|o| o.bhv_name() == "bhvMovingYellowCoin" && o.timer < 10)
            );
            let mut outside = s.clone();
            outside.level = 5;
            assert_eq!(potential_tier(&outside), None);
            outside = s.clone();
            outside.pos[0] = 0.;
            assert_eq!(potential_tier(&outside), None);
            outside = s.clone();
            outside.course_stars[9] |= 1 << 6;
            assert_eq!(potential_tier(&outside), None);
        }
        history.push(s);
    }
    assert_eq!(seen, [true; 3]);
    Ok(())
}

/// `SLMeadowHarvest` with `potential_tiers` fires before 30 banked coins and
/// distinguishes all 3 `coins_potential` buckets with total cardinality `<= 12v`.
/// Credit: community SL 100c meadow brute-forcer (`sm64_us_gfxtest_260125`).
#[test]
fn archive_potential_tiers_fire_early_and_bounded() -> anyhow::Result<()> {
    let Some(mut game) = landing()? else {
        return Ok(());
    };
    let tree = venturi::objective::Tree::load(
        r#"{"kind":"Root","params":{},"children":[
            {"kind":"SLMeadowHarvest","name":"SLMeadowHarvest","params":{
                "pop_tiers":true,"potential_tiers":true,"coin_tier":false,
                "min_coins":10,"shell_only":true}}]}"#,
    )?;
    let harvest_id = tree
        .insts
        .iter()
        .find(|i| i.name.as_deref() == Some("SLMeadowHarvest"))
        .unwrap()
        .id as u16;
    let mut seen_tiers = [false; 3];
    let mut fired_before_30 = false;
    let mut all_values = std::collections::HashSet::new();
    let history = vec![obrrt_core::read_state(&game, LANDING, true)];
    let policy = sweep(&history[0]).gen0_policies(&history[0]).remove(0).1;
    let mut played = Vec::new();
    let mut history = history;
    for i in 1..=110 {
        let pad = policy.pad(&history, &played);
        game.step_game(pad)?;
        played.push(pad);
        let s = obrrt_core::read_state(&game, LANDING + i, true);
        let key = tree.key(&s);
        if let Some(entry) = key.iter().find(|e| e.0 == harvest_id) {
            let v = entry.2;
            all_values.insert(v);
            let pt = v % 3;
            if pt < 3 {
                seen_tiers[pt as usize] = true;
            }
            if s.coins < 30 {
                fired_before_30 = true;
            }
        }
        history.push(s);
    }
    assert!(fired_before_30, "SLMeadowHarvest must fire before 30 banked coins");
    assert_eq!(seen_tiers, [true; 3], "must hit all 3 potential tiers");
    assert!(
        all_values.len() <= 12,
        "cardinality must be <= 12, got {}",
        all_values.len()
    );
    Ok(())
}

/// Count distinct reference keys, not search archive occupancy.
#[test]
fn us_reference_meadow_keys_are_bounded() -> anyhow::Result<()> {
    use std::collections::HashSet;
    let rom = format!("{ROOT}/baserom.us.z64");
    let movie = format!(
        "{ROOT}/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
    );
    if !std::path::Path::new(&rom).is_file() || !std::path::Path::new(&movie).is_file() {
        eprintln!("skipping reference key counts without US ROM and v135");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let tree = venturi::objective::Tree::load(include_str!("../atlases/star120_us.json"))?;
    let mut keys = HashSet::new();
    for (i, pad) in venturi::util::load_m64(&movie)?.into_iter().enumerate() {
        game.step_game(pad)?;
        let st = read_state(&game, i as u32 + 1, false);
        if st.level == 10 {
            keys.insert(tree.key(&read_state(&game, st.frame, true)));
        }
    }
    for name in ["SLMeadowHarvest", "SLMeadowRed6Exit", "SLMeadowLastCoin"] {
        let id = tree
            .insts
            .iter()
            .find(|i| i.name.as_deref() == Some(name))
            .unwrap()
            .id as u16;
        let values: Vec<_> = keys
            .iter()
            .filter_map(|k| k.iter().find(|e| e.0 == id).map(|e| e.2))
            .collect();
        let distinct = values.iter().collect::<HashSet<_>>().len();
        eprintln!(
            "{name} {distinct} values on {}/{} SL keys",
            values.len(),
            keys.len()
        );
        assert!((1..=16).contains(&distinct));
        if name == "SLMeadowHarvest" {
            assert!(100 * values.len() <= 35 * keys.len());
        }
    }
    Ok(())
}
