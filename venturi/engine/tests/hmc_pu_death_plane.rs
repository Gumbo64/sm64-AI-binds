//! Validate the atlas without assets. Where the reference is available,
//! replay each prefix from power-on and hand the outbound jump to the
//! directive. No inputs from the movie after the handoff, no RAM edits.
use obrrt_core::{Eta, GamePad, Generator, Mem, St, geo, read_state};
use obrrt_objectives::Registry;
use rand::SeedableRng;
use venturi::{objective::Tree, validate::validate_atlas_str};

#[test]
fn hmc_reserves_both_exit_directives() {
    let raw = include_str!("../atlases/star120_us.json");
    let report = validate_atlas_str("star120_us.json", raw);
    assert!(report.ok, "{:?}", report.findings);
    let tree = Tree::load(raw).unwrap();
    for inst in &tree.insts {
        if !matches!(inst.kind.as_str(), "Stage" | "Root") {
            for key in ["grid_log2", "yaw_sectors", "boss_grid_log2", "sectors"] {
                assert_eq!(inst.params[key].as_u64().unwrap_or(0), 0, "{}", inst.kind);
            }
        }
    }
    let s = St {
        level: 7,
        area: 1,
        course: 6,
        stars: 48,
        health: 0x880,
        action: 0x04000440,
        dialog: -1,
        menu_mode: -1,
        ..Default::default()
    };
    assert_eq!(
        tree.rare_directives(&s),
        ["Tech::FastExit", "Inverse::PuDeathPlaneHop"]
    );
}

#[test]
fn v135_exits_from_last_walk_before_plane() -> anyhow::Result<()> {
    let rom = std::env::var("US120_ROM")
        .unwrap_or_else(|_| "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64".into());
    let movie = std::env::var("US120_MOVIE").unwrap_or_else(|_| {
        "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64".into()
    });
    if !std::path::Path::new(&movie).is_file() || !std::path::Path::new(&rom).is_file() {
        eprintln!("Set US120_ROM and US120_MOVIE for the HMC replay check");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(&rom)?;
    let pads = venturi::util::load_m64(&movie)?;
    for (frame, bit) in [(59180, 2), (59912, 3), (60644, 4), (61376, 5)] {
        let mut game = generator.create_game()?;
        for &p in &pads[..frame] {
            game.step_game(p)?;
        }
        let start = read_state(&game, frame as u32, true);
        assert_eq!(start.delayed_warp_op, 0);
        let obj = Registry
            .generate(&start, &mut rand::rngs::SmallRng::seed_from_u64(1))
            .into_iter()
            .find(|o| o.kind() == "Inverse::PuDeathPlaneHop" && o.target_star() == Some((6, bit)))
            .unwrap();
        assert!(obj.base_criteria(&start));
        game.with_memory(|m| geo::observe_floors(m, &start));
        let ov = obj.pad_overlay().unwrap();
        let mut mem = Mem::default();
        let mut traj = vec![start.clone()];
        let mut played = Vec::new();
        for i in 0..=21 {
            let s = traj.last().unwrap();
            if i == 1 {
                assert!(s.in_pu() && s.floor_type == 10);
            }
            if i >= 2 {
                assert_eq!((s.delayed_warp_op, s.delayed_warp_timer), (19, 21 - i));
            }
            let eta = obj.eta(s, &start, &mut mem);
            if i == 21 {
                assert_eq!(eta, Eta::Done);
                assert!(s.has_star(6, bit) && s.stars == start.stars + 1);
                break;
            }
            assert!(
                matches!(eta, Eta::Frames(_)),
                "star {bit}, tick {i}: {eta:?}"
            );
            let (p, free) = ov.pad_keyed(&traj, &played, GamePad::default());
            assert!(!free, "no analytical input for star {bit}, tick {i}");
            game.step_game(p)?;
            played.push(p);
            traj.push(read_state(&game, s.frame + 1, true));
        }
    }
    Ok(())
}
