//! Separate binary because atlas_args installs process-wide GA defaults.
use obrrt_core::{buttons::A_BUTTON, read_state};
use venturi::objective::Tree;

#[test]
fn default_frontier_from_power_on() -> anyhow::Result<()> {
    let Ok(rom) = std::env::var("ABC_TRIALS_ROM") else {
        return Ok(());
    };
    assert!(std::env::var_os("VENTURI_WASM_OVERRIDE").is_some());
    let generator = obrrt_core::version::generator(&rom)?;
    let tree = Tree::load(include_str!("../atlases/abc_trials_0xa.json"))?;

    let args = venturi::run::Args::parse(
        venturi::run::atlas_args(
            vec![
                "atlas_search",
                "abc_trials_0xa.json",
                "--trial-from",
                "0",
                "--trial-goal",
                "zone:25.1",
                "--forbid-buttons",
                "0x8000",
                "--no-auto-speed",
                "--ts-frontier",
                "--ts-arrivals",
                "--only-kinds",
                "Inverse::*,Pause::*",
                "--threads",
                "1",
            ]
            .into_iter()
            .map(String::from)
            .collect(),
        )
        .into_iter(),
    )?;
    rayon::ThreadPoolBuilder::new()
        .num_threads(args.threads.unwrap())
        .build_global()?;
    obrrt_objectives::setup::configure(&Default::default()).map_err(anyhow::Error::msg)?;
    venturi::ga::set_only_kinds(args.only_kinds.clone());
    let (mut cfg, _) = venturi::run::config_from_args(
        &args,
        obrrt_core::noise::Variant::named("pink").unwrap(),
        &|_| None,
    )?;
    cfg.speed
        .apply_regime_defaults(venturi::speed::AdaptiveRegime::Explore);
    assert!(cfg.ga.params.per_objective_budget);
    assert_eq!(cfg.ga.params.scale, 1.5);
    assert!(cfg.ga.by_frames && cfg.speed.no_auto_speed);
    let mut search = venturi::search::Search::new(&generator, tree, cfg, 1)?;
    search.set_thompson_frontier(args.ts_frontier, args.ts_arrivals);
    search.seed_boot()?;
    for it in 1..=500 {
        search.iterate()?;
        let best = search.best();
        let has = |name: &str| best.iter().any(|(k, v)| *k == name && v.is_some());
        // Uncapped trial telemetry uses a 1000-frame window. Ascent05
        // itself can be in Q2, so require an actual later expansion too.
        let late = search
            .archive
            .cells
            .iter()
            .any(|c| c.frames >= 750 && c.beta.visits > 0.);
        if it % 100 == 0 || (late && has("Ascent05")) {
            eprintln!(
                "default {it} {} {}",
                search.operators_line(),
                search.thompson_telemetry()
            );
        }
        if late && has("Ascent05") {
            for lens in ["Ascent04", "RunwayEdge", "StepRunway", "StepEdge"] {
                assert!(has(lens), "missing {lens}");
            }
            let cell = search
                .archive
                .cells
                .iter()
                .find(|c| {
                    c.key.iter().any(|&(id, _, _)| {
                        search.tree.insts[id as usize].name.as_deref() == Some("Ascent05")
                    })
                })
                .unwrap();
            eprintln!(
                "Replaying Ascent05 from power-on through frame {}",
                cell.frames
            );
            let mut game = generator.create_game()?;
            for pad in search.archive.path(cell.node as usize) {
                assert_eq!(pad.button & A_BUTTON, 0);
                game.step_game(pad)?;
            }
            let end = read_state(&game, cell.frames, true);
            assert!(
                search
                    .tree
                    .key(&end)
                    .iter()
                    .any(|&(id, _, _)| search.tree.insts[id as usize].name.as_deref()
                        == Some("Ascent05"))
            );
            return Ok(());
        }
    }
    anyhow::bail!("expected Ascent05 and a Q4 expansion")
}
