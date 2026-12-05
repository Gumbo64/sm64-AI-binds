//! Geometry analyzer backend. Generate the same input proposals as atlas_search,
//! then measure their first volume entry by stepping from the restored source.
use anyhow::{Context, Result, bail, ensure};
use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Eta, Mem, Objective, read_state, read_state_for_version};
use oss2::bindings::{GuideSample, guide_transition};
use serde_json::json;
use std::collections::BTreeMap;

pub(super) fn run(args: &[String]) -> Result<()> {
    let mut opts = BTreeMap::new();
    for pair in args.chunks(2) {
        let [key, val] = pair else {
            bail!("missing value for {}", pair[0])
        };
        ensure!(
            matches!(
                key.as_str(),
                "--target"
                    | "--m64"
                    | "--rom"
                    | "--from"
                    | "--to"
                    | "--guide-m64"
                    | "--guide-frame"
                    | "--guide-rom"
            ),
            "unknown inverse argument {key}"
        );
        ensure!(
            opts.insert(key.as_str(), val.as_str()).is_none(),
            "duplicate {key}"
        );
    }
    let arg = |name: &str| {
        opts.get(name)
            .copied()
            .with_context(|| format!("missing {name}"))
    };
    let binding = BoundDirective {
        kind: BoundKind::InverseGoTo,
        target: serde_json::from_str(arg("--target")?)?,
        weight: 1.,
    };
    binding.validate().map_err(anyhow::Error::msg)?;
    let first: usize = arg("--from")?.parse()?;
    let last: usize = arg("--to")?.parse()?;
    let pads = oss2::util::load_m64(arg("--m64")?)?;
    ensure!(
        first <= last && last <= pads.len() && last <= u32::MAX as usize,
        "invalid source frame range"
    );

    let mut guide = Vec::new();
    if let TargetVolume::GuideTransition { lookahead_max, .. } = binding.target {
        let offset: usize = opts
            .get("--guide-frame")
            .map(|f| f.parse())
            .transpose()?
            .unwrap_or(first);
        let pads = oss2::util::load_m64(arg("--guide-m64")?)?;
        ensure!(offset <= pads.len(), "guide anchor past movie end");
        let generator =
            sm64_binds::SM64GameGenerator::new(oss2::run::rom_at(Some(arg("--guide-rom")?))?)?;
        let version = generator.get_version().into();
        let mut game = generator.create_game()?;
        let end = offset
            .saturating_add(last - first)
            .saturating_add(lookahead_max as usize)
            .min(pads.len());
        for f in 0..=end {
            if f > 0 {
                game.step_game(pads[f - 1])?;
            }
            if f >= offset {
                guide.push(GuideSample::from(&read_state_for_version(
                    &game, f as u32, false, version,
                )));
            }
        }
    }

    let generator =
        obrrt_core::version::generator_from_bytes(oss2::run::rom_at(Some(arg("--rom")?))?)?;
    let mut game = generator.create_game()?;
    let mut probe = generator.create_game()?;
    let mut rows = Vec::new();
    for frame in 0..=last {
        if frame > 0 {
            game.step_game(pads[frame - 1])?;
        }
        if frame < first {
            continue;
        }
        let start = read_state(&game, frame as u32, true);
        let volume = if let TargetVolume::GuideTransition {
            lookahead_min,
            lookahead_max,
            pad,
        } = binding.target
        {
            guide
                .get(frame - first..)
                .filter(|pts| {
                    pts.first()
                        .is_some_and(|p| p.zone == oss2::search::zone(&start))
                })
                .and_then(|pts| {
                    guide_transition(pts.iter().copied(), lookahead_min, lookahead_max, pad)
                })
        } else {
            None
        };
        let bound =
            game.with_memory(|m| obrrt_objectives::inverse::bind(&start, m, &binding, volume));
        let mut candidates = Vec::new();
        let mut already_inside = false;
        if let Some(ref obj) = bound {
            already_inside = obj.eta(&start, &start, &mut Mem::default()) == Eta::Done;
            if !already_inside {
                for inputs in obj.gen0_seeds(&start) {
                    probe.copy_from(&game)?;
                    let mut mem = Mem::default();
                    obj.eta(&start, &start, &mut mem);
                    let mut hit = None;
                    for (n, &input) in inputs.iter().enumerate() {
                        probe.step_game(input)?;
                        let state = read_state(&probe, (frame + n + 1) as u32, obj.needs_objects());
                        match obj.eta(&state, &start, &mut mem) {
                            Eta::Done => {
                                hit = Some(n + 1);
                                break;
                            }
                            Eta::Lost => break,
                            Eta::Frames(_) => (),
                        }
                    }
                    candidates.push(json!({"inputs":inputs,"first_hit_after":hit}));
                }
            }
        }
        rows.push(json!({"frame":frame,"resolved":bound.is_some(),"already_inside":already_inside,"candidates":candidates}));
    }
    println!("{}", serde_json::to_string(&rows)?);
    Ok(())
}
