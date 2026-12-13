//! Set VENTURI_WASM_OVERRIDE to the ABC Trials module. By default its
//! directory also supplies the ROM and the reference input movie.
use obrrt_core::{
    ButtonConstraints, Eta, GamePad, Objective, PadOverlay, St,
    buttons::{A_BUTTON, B_BUTTON, START_BUTTON, Z_TRIG},
    read_state,
};
use obrrt_objectives::extra::tech::{pause_dir::Pause, pausebuf::*};
use serde_json::json;
use sm64_binds::SM64Game;
use venturi::{objective::Tree, validate::validate_atlas_str};

fn straight() -> PadOverlay {
    PadOverlay::new(|_, _, g| g)
}

#[test]
fn edges_and_masks() {
    for b in [A_BUTTON, B_BUTTON, Z_TRIG] {
        let overlay = wrap_edge_reset(straight(), b);
        let mut states = vec![St::default()];
        let mut played = vec![];
        for (button, pm, menu) in [
            (b | START_BUTTON, 2, -1),
            (0, 2, 1),
            (START_BUTTON, 2, -1),
            (0, 0, -1),
            (b, 0, -1),
        ] {
            let pad = overlay.pad(
                &states,
                &played,
                GamePad::new(if played.is_empty() { b } else { 0 }, 0, 0),
            );
            assert_eq!(pad.button, button);
            played.push(pad);
            states.push(St {
                prev_button: button,
                play_mode: pm,
                menu_mode: menu,
                ..Default::default()
            });
        }
    }
    let locked = ButtonConstraints::new(A_BUTTON, Z_TRIG).unwrap();
    let reset = wrap_edge_reset_with_buttons(straight(), A_BUTTON | Z_TRIG, locked);
    let masked = reset.pad(&[St::default()], &[], GamePad::new(A_BUTTON | Z_TRIG, 0, 0));
    assert_eq!(masked.button, Z_TRIG);
    for mask in [START_BUTTON, B_BUTTON] {
        assert!(
            Pause::DiveRecover
                .pad_overlay_with_buttons(ButtonConstraints::new(mask, 0).unwrap())
                .is_none()
        );
    }
    let s = St {
        holding: true,
        invinc_timer: 4,
        global_timer: 1,
        ..Default::default()
    };
    let freeze = wrap_holp_freeze(straight());
    for (timer, gt, holding, want) in [
        (4, 1, true, START_BUTTON),
        (3, 1, true, 0),
        (4, 0, true, 0),
        (4, 1, false, 0),
    ] {
        let st = St {
            invinc_timer: timer,
            global_timer: gt,
            holding,
            ..s.clone()
        };
        assert_eq!(freeze.pad(&[st], &[], GamePad::new(0, 1, 2)).button, want);
    }
}

#[test]
fn bounded_pause_lenses() {
    let spec = json!({"kind":"Root","children":[
        {"kind":"PauseGtLens","params":{"level":9,"area":1,"center":[0,0,0],"radius":750,"gt_mod":16}},
        {"kind":"HolpFreezeLens","params":{"level":9,"area":1,"center":[0,0,0],"radius":750}}]});
    let tree = Tree::load(&spec.to_string()).unwrap();
    let values = |s: &St| {
        tree.key(s)
            .into_iter()
            .filter(|e| e.0 != 0)
            .collect::<Vec<_>>()
    };
    let mut s = St {
        level: 9,
        area: 1,
        ..Default::default()
    };
    let mut phases = std::collections::HashSet::new();
    let mut tiers = std::collections::HashSet::new();
    for gt in 0..64 {
        s.global_timer = gt;
        for (h, iv) in [(false, 0), (true, 0), (false, 5), (true, 5)] {
            s.holding = h;
            s.invinc_timer = iv;
            for x in [0., 79., 80., 249., 250., 599., 600., 750.] {
                s.pos[0] = x;
                let v = values(&s);
                assert_eq!(v.len(), if h || iv > 0 { 2 } else { 1 });
                assert_eq!(v[0], (1, 0, (gt % 16) as i32));
                phases.insert(v[0]);
                if v.len() > 1 {
                    tiers.insert(v[1]);
                }
            }
        }
    }
    assert_eq!((phases.len(), tiers.len()), (16, 12));
    for bad in [
        St {
            area: 2,
            ..s.clone()
        },
        St {
            level: 6,
            ..s.clone()
        },
        St {
            pos: [0., 751., 0.],
            ..s
        },
    ] {
        assert!(values(&bad).is_empty());
    }
    for lens in spec["children"].as_array().unwrap() {
        let mut atlas = json!({"version":"us","atlas":{"kind":"Root","children":[{"kind":"Stage","params":{"level":9,"stage_bonus":10},"children":[lens]}]}});
        let validate = |a: &serde_json::Value| validate_atlas_str("pause.json", &a.to_string());
        assert!(validate(&atlas).ok, "{:?}", validate(&atlas).findings);
        for field in [
            "grid_log2",
            "boss_grid_log2",
            "yaw_sectors",
            "sectors",
            "gt_mod",
            "radius",
        ] {
            if field == "gt_mod" && lens["kind"] != "PauseGtLens" {
                continue;
            }
            let params = &mut atlas["atlas"]["children"][0]["children"][0]["params"];
            *params = lens["params"].clone();
            params[field] = if field == "radius" {
                json!(-1)
            } else {
                json!(17)
            };
            params["allow_spatial_grid"] = json!(true);
            assert!(!validate(&atlas).ok, "{field}");
        }
    }
}

fn step(
    g: &mut SM64Game,
    t: &mut Vec<St>,
    p: &mut Vec<GamePad>,
    o: &PadOverlay,
    genome: GamePad,
) -> anyhow::Result<()> {
    let pad = o.pad(t, p, genome);
    assert_eq!(pad.button & A_BUTTON, 0);
    g.step_game(pad)?;
    p.push(pad);
    t.push(read_state(g, t.last().unwrap().frame + 1, false));
    Ok(())
}

fn dive(g: &mut SM64Game, pads: &[GamePad]) -> anyhow::Result<()> {
    let save = g.save_state();
    let start = read_state(g, 133, false);
    assert!(Pause::DiveRecover.base_criteria(&start));
    let mut slow = 0.;
    for i in [133, 134, 137] {
        let mut pad = pads[i];
        pad.button &= !START_BUTTON;
        g.step_game(pad)?;
        if i == 134 {
            slow = read_state(g, 135, false).hdist(start.pos);
        }
    }
    for o in [
        wrap_b_dive_recover(straight()),
        Pause::DiveRecover.pad_overlay().unwrap(),
    ] {
        g.load_state(&save)?;
        let mut t = vec![start.clone()];
        let mut p = vec![];
        for i in 133..=137 {
            let mut genome = pads[i];
            genome.button = if i == 133 { B_BUTTON | A_BUTTON } else { 0 };
            step(g, &mut t, &mut p, &o, genome)?;
            let s = t.last().unwrap();
            assert_eq!(p.last().unwrap().button, pads[i].button);
            if i < 137 {
                assert_eq!(s.pos, t[1].pos);
                assert_eq!(s.action, 0x0088_0456);
            }
        }
        assert_eq!(t[5].action, 0x0100_08a6);
        // Compare at the same event, immediately before the second B.
        assert!(t[4].hdist(start.pos) < slow);
        eprintln!(
            "distance before second B: {} vs {slow}",
            t[4].hdist(start.pos)
        );
        assert_eq!(
            Pause::DiveRecover.eta(&t[5], &start, &mut Default::default()),
            Eta::Done
        );
    }
    g.load_state(&save)
}

fn phase(g: &mut SM64Game) -> anyhow::Result<()> {
    let save = g.save_state();
    let start = read_state(g, 443, false);
    for target_rem in 0..8 {
        let d = Pause::GtPhase {
            gt_mod: 8,
            target_rem,
        };
        for o in [
            wrap_gt_pause(straight(), 8, target_rem),
            d.pad_overlay().unwrap(),
        ] {
            g.load_state(&save)?;
            let mut t = vec![start.clone()];
            let mut p = vec![];
            while d.eta(t.last().unwrap(), &start, &mut Default::default()) != Eta::Done {
                assert!(p.len() < 11, "target {target_rem}: {p:?}");
                step(g, &mut t, &mut p, &o, GamePad::new(0, 0, 0))?;
                let s = t.last().unwrap();
                assert_eq!(s.pos, start.pos);
                assert_eq!(s.action_timer, t[1].action_timer);
                assert_eq!(s.action, t[1].action);
                assert_eq!(s.global_timer, start.global_timer + p.len() as u32);
            }
            assert_eq!(t.last().unwrap().global_timer % 8, target_rem);
            let delta = (target_rem + 8 - start.global_timer % 8) % 8;
            assert_eq!(
                p.len() as u32,
                if (1..4).contains(&delta) {
                    delta + 8
                } else {
                    delta
                }
            );
            assert_eq!(
                p.iter().filter(|p| p.button & START_BUTTON != 0).count(),
                if p.is_empty() { 0 } else { 2 }
            );
        }
    }
    g.load_state(&save)
}

fn carry(g: &mut SM64Game, f: u32, stick: (i8, i8), extended: bool) -> anyhow::Result<()> {
    let save = g.save_state();
    let start = read_state(g, f, false);
    assert!(Pause::HolpFreeze.base_criteria(&start));
    let spec = json!({"kind":"Root","children":[
        {"kind":"HolpFreezeLens","params":{"level":start.level}}
    ]});
    let tree = Tree::load(&spec.to_string())?;
    for o in [
        wrap_holp_freeze(straight()),
        Pause::HolpFreeze.pad_overlay().unwrap(),
    ] {
        g.load_state(&save)?;
        let mut t = vec![start.clone()];
        let mut p = vec![];
        let mut keys = std::collections::HashSet::new();
        while t.last().unwrap().invinc_timer > 3 || t.last().unwrap().play_mode == 2 {
            assert!(p.len() < 160);
            step(g, &mut t, &mut p, &o, GamePad::new(0, stick.0, stick.1))?;
            let s = t.last().unwrap();
            assert!(
                s.holding,
                "f{} {:08x} {:?} dist {} iv{}",
                s.frame,
                s.action,
                s.pos,
                s.hdist(start.pos),
                s.invinc_timer
            );
            assert_eq!(s.holp, start.holp, "frame {}", s.frame);
            keys.extend(tree.key(s).into_iter().filter(|e| e.0 == 1));
        }
        let end = t.last().unwrap();
        eprintln!(
            "carry f{f} timer {} moved {} separation {} -> {} keys {keys:?}",
            start.invinc_timer,
            end.hdist(start.pos),
            start.hdist(start.holp),
            end.hdist(end.holp)
        );
        if extended {
            assert!(end.hdist(start.pos) > 200. && keys.len() >= 2);
            assert_eq!(
                Pause::HolpFreeze.eta(end, &start, &mut Default::default()),
                Eta::Done
            );
        } else {
            assert!(end.hdist(start.pos) > 60.);
            if f == 16794 {
                assert_eq!(keys.len(), 2);
            }
        }
        step(g, &mut t, &mut p, &o, GamePad::new(0, stick.0, stick.1))?;
        assert_ne!(t.last().unwrap().holp, start.holp);
    }
    g.load_state(&save)
}

fn fixture() -> anyhow::Result<Option<(SM64Game, Vec<GamePad>)>> {
    let Some(wasm) = std::env::var_os("VENTURI_WASM_OVERRIDE") else {
        return Ok(None);
    };
    let dir = std::path::Path::new(&wasm).parent().unwrap();
    let rom = std::env::var_os("ABC_TRIALS_ROM")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| dir.join("abc_trials.z64"));
    let movie = std::env::var_os("ABC_TRIALS_REFERENCE")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| dir.join("jongyon_iCantTurnBackTime61b_3rdEra_2.m64"));
    let g = obrrt_core::version::generator(rom.to_str().unwrap())?.create_game()?;
    let pads = venturi::util::load_m64(movie.to_str().unwrap())?;
    Ok(Some((g, pads)))
}

#[test]
fn live_abc_trials() -> anyhow::Result<()> {
    let Some((mut g, pads)) = fixture()? else {
        return Ok(());
    };
    for (f, &pad) in pads[..31468].iter().enumerate() {
        match f {
            133 => dive(&mut g, &pads)?,
            443 => phase(&mut g)?,
            16794 => {
                carry(&mut g, 16794, (0, 127), false)?;
            }
            _ => (),
        }
        g.step_game(pad)?;
    }
    carry(&mut g, 31468, (65, 127), false)?;

    // Omit all recorded STARTs. Reproduce the pickup and remote Z drop
    // with the overlay generating every pause from live state.
    let start = read_state(&g, 31468, false);
    let mut t = vec![start.clone()];
    let mut p = vec![];
    let overlay = Pause::HolpFreeze.pad_overlay().unwrap();
    for pad in &pads[31468..31520] {
        step(
            &mut g,
            &mut t,
            &mut p,
            &overlay,
            GamePad::new(pad.button & !START_BUTTON, 0, 0),
        )?;
        assert_eq!(t.last().unwrap().holp, start.holp);
        assert_eq!(
            p.last().unwrap().button & START_BUTTON,
            pad.button & START_BUTTON
        );
    }
    assert!(t[1].holding && t[48].holding && !t[49].holding);
    assert!(t[49].hdist(start.holp) > 1400.);
    assert_eq!(obrrt_core::met_at(&Pause::HolpFreeze, &t), Some(52));
    Ok(())
}

#[test]
fn live_diagnostic_extended_flash_window() -> anyhow::Result<()> {
    let Some((mut g, pads)) = fixture()? else {
        return Ok(());
    };
    for &pad in &pads[..16794] {
        g.step_game(pad)?;
    }
    // Diagnostic fixture only. Extend the flash window to exercise
    // long walks across tiers. This isolated game is discarded afterwards.

    let mut bytes = g.save_state().into_bytes();
    let addr =
        obrrt_core::layout::addrs().gMarioStates as usize + obrrt_core::layout::MARIO_invincTimer;
    let i = 44 + addr - g.read_only_memory().len();
    assert_eq!(
        &bytes[i..i + 2],
        &read_state(&g, 16794, false).invinc_timer.to_le_bytes()
    );
    bytes[i..i + 2].copy_from_slice(&27i16.to_le_bytes());
    g.load_state(&sm64_binds::SaveState::from_bytes(bytes)?)?;
    carry(&mut g, 16794, (0, 127), true)?;
    Ok(())
}
