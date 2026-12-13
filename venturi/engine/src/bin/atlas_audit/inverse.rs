//! Geometry analyzer backend. Generate the same input proposals as atlas_search,
//! then measure their first volume entry by stepping from the restored source.
use anyhow::{Context, Result, bail, ensure};
use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Eta, Mem, St, read_state, read_state_for_version};
use venturi::bindings::{GuideSample, guide_transition};
use serde_json::json;
use std::collections::BTreeMap;

fn rejected_waypoint(state: &St, reason: &str) -> serde_json::Value {
    json!({"frame": state.frame, "coins": state.coins, "action": state.action, "reason": reason})
}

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
                    | "--kind"
                    | "--next-target"
                    | "--min-speed"
                    | "--target-yaw"
                    | "--required-action"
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
        kind: opts
            .get("--kind")
            .map_or(Ok(BoundKind::InverseGoTo), |name| {
                serde_json::from_value(json!(name))
            })?,
        target: serde_json::from_str(arg("--target")?)?,
        weight: 1.,
        next_target: opts
            .get("--next-target")
            .map(|target| serde_json::from_str(target))
            .transpose()?,
        min_speed: opts.get("--min-speed").map(|v| v.parse()).transpose()?,
        target_yaw: opts.get("--target-yaw").map(|v| v.parse()).transpose()?,
        actor_slot: None,
        required_action: opts
            .get("--required-action")
            .map(|v| {
                v.strip_prefix("0x")
                    .or_else(|| v.strip_prefix("0X"))
                    .map_or_else(|| v.parse::<u32>(), |h| u32::from_str_radix(h, 16))
            })
            .transpose()?,
    };
    binding.validate().map_err(anyhow::Error::msg)?;
    let first: usize = arg("--from")?.parse()?;
    let last: usize = arg("--to")?.parse()?;
    let pads = venturi::util::load_m64(arg("--m64")?)?;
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
        let pads = venturi::util::load_m64(arg("--guide-m64")?)?;
        ensure!(offset <= pads.len(), "guide anchor past movie end");
        let generator =
            sm64_binds::SM64GameGenerator::new(venturi::run::rom_at(Some(arg("--guide-rom")?))?)?;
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
        obrrt_core::version::generator_from_bytes(venturi::run::rom_at(Some(arg("--rom")?))?)?;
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
                        .is_some_and(|p| p.zone == venturi::search::zone(&start))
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
                let mut seeds = obj.gen0_seeds(&start);
                for pads in obrrt_search::ga::materialize_gen0_policies(
                    obj.as_ref(),
                    &start,
                    &game,
                    &mut probe,
                )? {
                    if !seeds.contains(&pads) {
                        seeds.push(pads);
                    }
                }
                for inputs in seeds {
                    probe.sync_from(&game)?;
                    let mut mem = Mem::default();
                    obj.eta(&start, &start, &mut mem);
                    let mut hit = None;
                    let mut rejection = None;
                    let mut contact_cost = None;
                    for (n, &input) in inputs.iter().enumerate() {
                        probe.step_game(input)?;
                        let state = read_state(&probe, (frame + n + 1) as u32, obj.needs_objects());
                        match obj.eta(&state, &start, &mut mem) {
                            Eta::Done => {
                                hit = Some(n + 1);
                                contact_cost = Some(obj.done_frames(&state, &mem));
                                break;
                            }
                            Eta::Lost => {
                                rejection = Some(rejected_waypoint(&state, "lost"));
                                break;
                            }
                            Eta::Frames(_) if n + 1 == inputs.len() => {
                                rejection = Some(rejected_waypoint(&state, "missed_at_plan_end"));
                            }
                            Eta::Frames(_) => (),
                        }
                    }
                    candidates.push(json!({"inputs":inputs,"first_hit_after":hit,
                        "first_rejected_waypoint":rejection,"post_contact_cost":contact_cost}));
                }
            }
        }
        rows.push(json!({"frame":frame,"resolved":bound.is_some(),"already_inside":already_inside,"candidates":candidates}));
    }
    println!("{}", serde_json::to_string(&rows)?);
    Ok(())
}
