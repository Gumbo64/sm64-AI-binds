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
