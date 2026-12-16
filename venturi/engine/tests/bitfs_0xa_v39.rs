//! The v38 prefix cannot exercise the upper route through the pipe.
use obrrt_core::{St, target::TargetVolume};
use venturi::{objective::Tree, validate::validate_atlas_str};

const ATLAS: &str = include_str!("../atlases/bitfs_0xa_jp.json");

#[test]
fn unified_stage_gates_and_pipe_handoff() {
    let report = validate_atlas_str("bitfs_0xa_jp.json", ATLAS);
    assert!(
        report.ok && report.findings.is_empty(),
        "{:?}",
        report.findings
    );
    let tree = Tree::load(ATLAS).unwrap();
    for inst in &tree.insts {
        if !matches!(inst.kind.as_str(), "Stage" | "Root") {
            for key in ["grid_log2", "yaw_sectors", "boss_grid_log2", "sectors"] {
                assert_eq!(inst.params[key].as_u64().unwrap_or(0), 0, "{}", inst.kind);
            }
        }
    }
    let mut s = St {
        level: 19,
        area: 1,
        pos: [-7577., -2900., 0.],
        health: 0x880,
        dialog: -1,
        menu_mode: -1,
        action: 0x0400_0440,
        ..Default::default()
    };
    let course = tree.group(&s) as usize;
    assert_eq!(tree.rare_directives(&s), ["Tech::SquishCancel"]);
    for kind in ["Tech::DiveRollout", "Tech::SlideKick", "Mario::PosDist"] {
        let weight = tree.stage_directive_weight(&s, kind).unwrap();
        assert!(weight > 0.0 && weight < 1.0, "{kind}: {weight}");
    }
    let active = |s: &St, name: &str| {
        tree.key(s)
            .iter()
            .any(|e| tree.insts[e.0 as usize].name.as_deref() == Some(name))
    };
    assert!(!active(&s, "BitFSDryTiltExit"));
    assert!(!active(&s, "BitFSPipeApproach"));
    s.pos = [2867., -1279., 307.];
    s.floor_y = s.pos[1];
    assert!(active(&s, "BitFSUpperDeck"));
    assert!(active(&s, "BitFSDryTiltExit"));
    assert!(!active(&s, "BitFSPipeApproach"));
    s.pos = [6400., 3500., 100.];
    assert!(active(&s, "BitFSPipeApproach"));
    assert!(tree.active_bindings(&s, course, None, &tree.key(&s)).any(|b| {
        matches!(&b.target, TargetVolume::Box { min, max, .. } if min[1] >= 3500. && max[0] >= 6735.)
    }));
    s.level = 33;
    assert_ne!(tree.group(&s) as usize, course);
    assert!(tree.rare_directives(&s).is_empty());
    assert!(!active(&s, "BitFSPipeApproach"));
}

#[test]
fn v38_lens_values_and_squish_eligibility() -> anyhow::Result<()> {
    use obrrt_objectives::extra::tech::squishcancel::{SquishCancel, stomp_squish_mode};
    use std::collections::BTreeSet;

    let rom = std::env::var("JP_ROM")
        .unwrap_or_else(|_| "/workspaces/sm64-combined/baserom.jp.z64".into());
    let movie = std::env::var("BITFS_V38_M64").unwrap_or_else(|_| {
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/v38_bitfs_0xa_slbb_176fv_jp.m64".into()
    });
    if !std::path::Path::new(&rom).is_file() || !std::path::Path::new(&movie).is_file() {
        eprintln!("Set JP_ROM and BITFS_V38_M64 for the BitFS replay check");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(&rom)?;
    let mut game = generator.create_game()?;
    let tree = Tree::load(ATLAS)?;
    let mut cells = BTreeSet::new();
    let mut values = vec![BTreeSet::new(); tree.insts.len()];
    let mut counts = vec![0; tree.insts.len()];
    let (mut eligible, mut rims) = (0, 0);
    for (i, pad) in venturi::util::load_m64(&movie)?.into_iter().enumerate() {
        game.step_game(pad)?;
        let s = obrrt_core::read_state(&game, i as u32 + 1, true);
        if !s.controllable() {
            continue;
        }
        if s.zone() == (19, 1) && SquishCancel::applies(&s) {
            eligible += 1;
            rims += usize::from(stomp_squish_mode(&s).is_some());
        }
        let key = tree.key(&s);
        if !cells.insert(key.to_vec()) {
            continue;
        }
        for group in key.chunk_by(|a, b| a.0 == b.0) {
            let id = group[0].0 as usize;
            let lens = &tree.insts[id];
            if !matches!(lens.kind.as_str(), "Stage" | "Root") {
                values[id].insert(group.to_vec());
                counts[id] += 1;
            }
        }
    }
    eprintln!(
        "v38 eligible={eligible}, rims={rims}, cells={}",
        cells.len()
    );
    assert!(eligible > 0 && rims > 0, "missing v38 squish opportunities");
    for (id, vals) in values.iter().enumerate().filter(|(_, v)| !v.is_empty()) {
        let name = &tree.insts[id].name;
        eprintln!("{name:?} {} values in {} cells", vals.len(), counts[id]);
        assert!(vals.len() <= 16, "{name:?}");
        assert!(counts[id] * 5 <= cells.len() * 2, "{name:?}");
    }
    Ok(())
}
