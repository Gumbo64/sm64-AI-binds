use std::path::{Path, PathBuf};

use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Eta, Generator, Mem, read_state};
use rand::SeedableRng;

const MOVIE: &str = "runs/ds_swarm/pool_v3_slot_tail_and_ttc_s3_003_01/TTC_S3_STOPPED_152f.m64";

fn find_asset(relative: &str) -> Option<PathBuf> {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|root| root.join(relative))
        .chain(std::env::var_os("VENTURI_INVERSE_ASSETS").into_iter().flat_map(|root| {
            let root = PathBuf::from(root);
            [root.join(relative), root.join("sm64-AI-binds/venturi").join(relative)]
        }))
        .find(|path| path.is_file())
}

#[test]
fn ttc_s3_star_collect_stays_live_until_touch() -> anyhow::Result<()> {
    let (Some(movie), Some(rom)) = (find_asset(MOVIE), find_asset("baserom.jp.z64")) else {
        eprintln!("TTC S3 collect regression skipped: missing local stopped movie or JP ROM");
        return Ok(());
    };
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let pads = venturi::util::load_m64(movie.to_str().unwrap())?;
    let mut game = generator.create_game()?;
    let at = 121276;
    for &pad in &pads[..at] {
        game.step_game(pad)?;
    }
    let start = read_state(&game, at as u32, true);
    let collect = obrrt_objectives::Registry
        .generate(&start, &mut rand::rngs::SmallRng::seed_from_u64(146))
        .into_iter()
        .find(|o| o.kind() == "Star::Collect" && o.target_star() == Some((14, 2)))
        .expect("loaded TTC S3");
    assert!(collect.base_criteria(&start));
    let mut mem = Mem::default();
    for (i, &pad) in pads.iter().enumerate().skip(at) {
        game.step_game(pad)?;
        let s = read_state(&game, i as u32 + 1, false);
        let eta = collect.eta(&s, &start, &mut mem);
        if s.has_star(14, 2) {
            assert!(matches!(eta, Eta::Done));
            return Ok(());
        }
        assert!(matches!(eta, Eta::Frames(_)), "premature stop at {}", s.frame);
    }
    panic!("reference did not collect S3")
}

#[test]
fn ttc_s3_analytical_seeds_collect_the_live_star() -> anyhow::Result<()> {
    // The movie and retail ROM are local assets, shared by isolated worktrees.
    let movie = find_asset(MOVIE);
    let rom = find_asset("baserom.jp.z64");
    let (Some(movie), Some(rom)) = (movie, rom) else {
        eprintln!("TTC S3 live regression skipped: missing local stopped movie or JP ROM");
        return Ok(());
    };
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let pads = venturi::util::load_m64(movie.to_str().unwrap())?;
    let mut source = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let mut frame = 0;
    for (kind, at) in [(BoundKind::Wallkick, 121276), (BoundKind::Arc, 121277)] {
        for &pad in &pads[frame..at] {
            source.step_game(pad)?;
        }
        frame = at;
        let start = read_state(&source, frame as u32, true);
        assert_eq!((start.level, start.ttc_speed, start.stars), (14, 3, 111));
        assert!(!start.has_star(14, 2));
        let binding = BoundDirective {
            kind,
            target: TargetVolume::ActiveStar,
            weight: 1.,
            next_target: None,
            min_speed: None,
            target_yaw: None,
            actor_slot: None,
            required_action: None,
        };
        let obj = source
            .with_memory(|mem| {
                obrrt_objectives::inverse::bind_for_search(&start, mem, &binding, None, false)
            })
            .expect("resolve the live TTC S3 pickup");
        let mut seeds = obj.gen0_seeds(&start);
        seeds.extend(obrrt_search::ga::materialize_gen0_policies(
            obj.as_ref(),
            &start,
            &source,
            &mut probe,
        )?);
        let mut hit = None;
        for inputs in seeds {
            probe.sync_from(&source)?;
            let mut mem = Mem::default();
            obj.eta(&start, &start, &mut mem);
            for (n, input) in inputs.into_iter().enumerate() {
                probe.step_game(input)?;
                let state = read_state(&probe, (frame + n + 1) as u32, true);
                match obj.eta(&state, &start, &mut mem) {
                    Eta::Done => {
                        assert!(state.has_star(14, 2));
                        hit = Some(state.frame);
                        break;
                    }
                    Eta::Lost => break,
                    Eta::Frames(_) => (),
                }
            }
        }
        assert!(
            hit.is_some(),
            "{} at frame {frame} never collected TTC S3",
            kind.name()
        );
        eprintln!("{} collected TTC S3 at frame {}", kind.name(), hit.unwrap());
    }
    Ok(())
}
