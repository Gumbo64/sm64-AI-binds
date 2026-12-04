//! Short-horizon `--matrix-seeds <dir>` batch runner for `(State Hash x Target)`
//! combinatorial matrices (`#81`, `#82`).
//!
//! Reads `<dir>/manifest.json` exported by `tools/gpu_matrix/matrix_runner.py`,
//! deduplicates entry seeds by canonical 64-bit `StateHash` (`obrrt_core::state_hash`),
//! runs short-horizon searches (reusing a single shared-ref `Packer` + `sync_from`
//! dirty-page resets + optional `OSS_GPU_SIDECAR` Op 9 Gen-0 seeds), verifies
//! every solved `(start_hash, target)` from Frame 0, exports `.m64` files, and
//! emits `<dir>/matrix_results.jsonl` ready for `tools/gpu_matrix/dp_stitcher.py`.

use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

use anyhow::{Context, Result, bail};
use obrrt_core::state_hash::{CourseProfile, profile_by_name, read_state_hash};
use obrrt_core::{St, check_layout, read_state};
use serde::{Deserialize, Serialize};
use sm64_ai::noise::Variant;
use sm64_binds::SM64GameGenerator;

use crate::archive::write_m64_pads;
use crate::config::Config;
use crate::objective::Tree;
use crate::search::Search;
use crate::util::load_m64;

#[derive(Deserialize, Debug)]
pub struct MatrixSeed {
    pub start_hash: String,
    #[serde(default)]
    pub start_hash_u64: Option<u64>,
    pub seed_m64: String,
    #[serde(default)]
    pub hub_cost_frames: u32,
    #[serde(default)]
    pub rng_seed: u16,
    #[serde(default)]
    pub gt_raw: u32,
    #[serde(default)]
    pub ttc_speed: i16,
    #[serde(default)]
    pub obj_sig_u32: u32,
}

#[derive(Deserialize, Debug)]
pub struct MatrixManifest {
    pub course: String,
    pub level_id: i16,
    #[serde(default)]
    pub gt_modulus: u32,
    #[serde(default = "default_true")]
    pub use_rng: bool,
    #[serde(default)]
    pub use_gt: bool,
    #[serde(default)]
    pub use_ttc_speed: bool,
    #[serde(default = "default_true")]
    pub use_obj_sig: bool,
    #[serde(default = "default_horizon")]
    pub horizon_frames: u32,
    pub targets: Vec<String>,
    #[serde(default)]
    pub results_jsonl: Option<String>,
    pub seeds: Vec<MatrixSeed>,
}

fn default_true() -> bool {
    true
}
fn default_horizon() -> u32 {
    360
}

#[derive(Serialize, Debug)]
pub struct MatrixResultLine {
    pub start_hash: String,
    pub start_hash_u64: u64,
    pub star: String,
    pub stars_gained: Vec<String>,
    pub frames: u32,
    pub end_hash: String,
    pub end_hash_u64: u64,
    pub end_rng: u16,
    pub end_gt: u32,
    pub end_gt_phase: u32,
    pub verified: bool,
    pub m64_path: String,
}

/// Parses target label (`"S1"`..`"S6"`, `"100c"`, `"100c+S6"`).
/// Returns `(need_100c, optional_course_star_idx_0_to_5)`.
pub fn parse_target(label: &str) -> Result<(bool, Option<u8>)> {
    let s = label.trim();
    if s.eq_ignore_ascii_case("100c") {
        return Ok((true, None));
    }
    if let Some(rest) = s.strip_prefix("100c+").or_else(|| s.strip_prefix("100C+")) {
        let (_, idx) = parse_target(rest)?;
        let Some(i) = idx else {
            bail!("invalid 100c companion target {label:?}");
        };
        return Ok((true, Some(i)));
    }
    if let Some(d) = s.strip_prefix('S').or_else(|| s.strip_prefix('s'))
        && let Ok(n) = d.parse::<u8>()
        && (1..=6).contains(&n)
    {
        return Ok((false, Some(n - 1)));
    }
    bail!("unsupported matrix target {label:?} (expected S1..S6, 100c, or 100c+S1..S6)")
}

fn target_met(st: &St, course: i16, need_100c: bool, star_idx: Option<u8>) -> bool {
    let ok_100c = !need_100c || st.has_star(course, 6);
    let ok_star = star_idx.is_none_or(|i| st.has_star(course, i));
    ok_100c && ok_star
}

fn stars_gained_labels(before: &St, after: &St, course: i16) -> Vec<String> {
    let mut out = Vec::new();
    if !before.has_star(course, 6) && after.has_star(course, 6) {
        out.push("100c".to_string());
    }
    for i in 0..6u8 {
        if !before.has_star(course, i) && after.has_star(course, i) {
            out.push(format!("S{}", i + 1));
        }
    }
    out
}

fn resolve_path(dir: &Path, p: &str) -> PathBuf {
    let pb = PathBuf::from(p);
    if pb.is_absolute() { pb } else { dir.join(pb) }
}

/// Runs the short-horizon `--matrix-seeds <dir>` batch mode.
pub fn run_matrix_seeds(
    dir_str: &str,
    atlas_path: Option<&str>,
    rom_path: Option<&str>,
    noise: &str,
    seed_rng: u64,
    minutes_budget: f64,
) -> Result<()> {
    let dir = Path::new(dir_str);
    let manifest_path = dir.join("manifest.json");
    let raw = fs::read_to_string(&manifest_path)
        .with_context(|| format!("reading {}", manifest_path.display()))?;
    let manifest: MatrixManifest = serde_json::from_str(&raw)
        .with_context(|| format!("parsing {}", manifest_path.display()))?;

    let game_gen: SM64GameGenerator =
        obrrt_core::version::generator_from_bytes(crate::run::rom_at(rom_path)?)?;
    // Enable Directive GA + geo steering for short-horizon matrix searches.
    for (k, v) in [("OBRRT_GEO", "1"), ("OBRRT_GEO_STEER", "1"), ("OBRRT_GP_CATCH", "1"), ("OBRRT_GA_BUDGET", "1")] {
        if std::env::var_os(k).is_none() {
            unsafe { std::env::set_var(k, v) };
        }
    }
    obrrt_objectives::setup::from_env().map_err(anyhow::Error::msg)?;
    let gpu_client = crate::gpu_seed::maybe_install_from_env();

    let base_profile = profile_by_name(&manifest.course).unwrap_or(CourseProfile {
        name: Box::leak(manifest.course.clone().into_boxed_str()),
        level_id: manifest.level_id,
        use_rng: manifest.use_rng,
        use_gt: manifest.use_gt,
        gt_modulus: manifest.gt_modulus,
        use_ttc_speed: manifest.use_ttc_speed,
        use_obj_sig: manifest.use_obj_sig,
    });
    let profile = CourseProfile {
        name: base_profile.name,
        level_id: manifest.level_id,
        use_rng: manifest.use_rng,
        use_gt: manifest.use_gt,
        gt_modulus: manifest.gt_modulus,
        use_ttc_speed: manifest.use_ttc_speed,
        use_obj_sig: manifest.use_obj_sig,
    };

    // Load the provided atlas (or minimal Root + Course Stage fallback).
    let schema = if let Some(ap) = atlas_path {
        fs::read_to_string(ap).with_context(|| format!("reading atlas {ap}"))?
    } else {
        serde_json::json!({
            "kind": "Root",
            "name": "MatrixRoot",
            "version": obrrt_core::version::current().as_str(),
            "params": {"grid_log2": 10},
            "children": [
                {"kind": "Stage", "name": manifest.course, "params": {"level": manifest.level_id, "grid_log2": 7, "key_coins": true}}
            ]
        })
        .to_string()
    };

    let variant = Variant::named(noise).with_context(|| format!("unknown noise {noise}"))?;
    let results_path = manifest
        .results_jsonl
        .as_deref()
        .map(|p| resolve_path(dir, p))
        .unwrap_or_else(|| dir.join("matrix_results.jsonl"));
    let m64_dir = dir.join("m64");
    fs::create_dir_all(&m64_dir)?;

    let per_cell_secs: f64 = std::env::var("OSS_MATRIX_SECS_PER_CELL")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or_else(|| {
            let total_pairs = (manifest.seeds.len() * manifest.targets.len()).max(1) as f64;
            ((minutes_budget * 60.0) / total_pairs).clamp(1.0, 30.0)
        });

    let mut seen_hashes: HashSet<u64> = HashSet::new();
    let mut out_file = BufWriter::new(File::create(&results_path)?);
    let mut solved = 0usize;
    let mut attempted = 0usize;

    let t_all = Instant::now();
    println!(
        "matrix-seeds: course={} L{} seeds={} targets={:?} horizon={}f per_cell={:.1}s -> {}",
        manifest.course,
        manifest.level_id,
        manifest.seeds.len(),
        manifest.targets,
        manifest.horizon_frames,
        per_cell_secs,
        results_path.display()
    );

    for (si, seed) in manifest.seeds.iter().enumerate() {
        let seed_path = resolve_path(dir, &seed.seed_m64);
        let prefix_pads = load_m64(seed_path.to_str().unwrap())
            .with_context(|| format!("loading seed {}", seed_path.display()))?;

        // Replay seed from power-on once to read exact start state & canonical StateHash.
        let mut g = game_gen.create_game()?;
        for &p in &prefix_pads {
            g.step_game(p)?;
        }
        check_layout(&g)?;
        let start_st = read_state(&g, prefix_pads.len() as u32, true);
        let start_info = read_state_hash(&g, &profile, None);
        let dedup_hash = seed.start_hash_u64.unwrap_or(start_info.hash_u64);
        if !seen_hashes.insert(dedup_hash) {
            continue;
        }
        let start_course = start_st.course;

        for (ti, target) in manifest.targets.iter().enumerate() {
            let (need_100c, star_idx) = parse_target(target)?;
            attempted += 1;

            let tree = Tree::load(&schema)?;
            let mut cfg = Config::from_env(variant)?;
            if std::env::var_os("OSS_GA").is_none() {
                cfg.ga.share = 0.85;
                cfg.ga.by_frames = true;
            }
            if std::env::var_os("OSS_FRONTIER").is_none() {
                cfg.frontier_bias = 0.65;
            }
            cfg.replay_max = manifest.horizon_frames.min(256);
            let mut search = Search::new(&game_gen, tree, cfg, seed_rng ^ ((si as u64) << 16) ^ (ti as u64))?;
            search.archive.enforce_stage_barriers = false;
            search.archive.trial_cap = prefix_pads.len() as u32 + manifest.horizon_frames + 1;
            let _ = search.seed(prefix_pads.clone())?;

            let t0 = Instant::now();
            let mut best_cell: Option<(usize, u32)> = None;
            while t0.elapsed().as_secs_f64() < per_cell_secs {
                search.iterate()?;
                // Scan newly added/improved cells in the horizon window for target completion.
                for (cid, c) in search.archive.cells.iter().enumerate() {
                    if c.frames <= prefix_pads.len() as u32 {
                        continue;
                    }
                    let rel = c.frames - prefix_pads.len() as u32;
                    if rel > manifest.horizon_frames {
                        continue;
                    }
                    if best_cell.is_some_and(|(_, bf)| rel >= bf) {
                        continue;
                    }
                    // Quick pre-check: star count must have increased in Root key `(0, 2, stars)`.
                    let cell_stars = c.key.iter().find(|e| e.0 == 0 && e.1 == 2).map_or(0, |e| e.2);
                    let need_delta = (need_100c as i32) + (star_idx.is_some() as i32);
                    if cell_stars < start_st.stars as i32 + need_delta {
                        continue;
                    }
                    // Exact check via restore.
                    let mut vg = game_gen.create_game()?;
                    search.archive.restore(&mut vg, c.node as usize)?;
                    let st = read_state(&vg, c.frames, false);
                    if target_met(&st, start_course, need_100c, star_idx) {
                        best_cell = Some((cid, rel));
                        search.archive.trial_cap = c.frames;
                    }
                }
            }

            if let Some((cid, rel_frames)) = best_cell {
                let node = search.archive.cells[cid].node as usize;
                let full_pads = search.archive.path(node);
                // Frame-0 exact verification + end StateHash extraction.
                let mut vg = game_gen.create_game()?;
                for &p in &full_pads {
                    vg.step_game(p)?;
                }
                let end_st = read_state(&vg, full_pads.len() as u32, false);
                let verified = target_met(&end_st, start_course, need_100c, star_idx);
                let end_info = read_state_hash(&vg, &profile, None);
                let gained = stars_gained_labels(&start_st, &end_st, start_course);
                let safe_hash = seed.start_hash.replace(':', "_");
                let safe_star = target.replace('+', "_");
                let m64_out = m64_dir.join(format!("{safe_hash}_{safe_star}.m64"));
                write_m64_pads(m64_out.to_str().unwrap(), &full_pads)?;
                let rec = MatrixResultLine {
                    start_hash: seed.start_hash.clone(),
                    start_hash_u64: dedup_hash,
                    star: target.clone(),
                    stars_gained: gained,
                    frames: rel_frames,
                    end_hash: end_info.hash_key,
                    end_hash_u64: end_info.hash_u64,
                    end_rng: end_info.rng_seed,
                    end_gt: end_info.gt_raw,
                    end_gt_phase: end_info.gt_phase,
                    verified,
                    m64_path: m64_out.to_string_lossy().to_string(),
                };
                serde_json::to_writer(&mut out_file, &rec)?;
                out_file.write_all(b"\n")?;
                out_file.flush()?;
                solved += 1;
                println!(
                    "  [solved {solved}/{attempted}] {} x {} -> {}f (end={} rng={} gt={} verified={})",
                    rec.start_hash, rec.star, rec.frames, rec.end_hash, rec.end_rng, rec.end_gt, rec.verified
                );
            }
        }
    }
    if let Some(gc) = &gpu_client {
        println!(
            "  gpu_sidecar stats: op8={} op9={} seeds={} gpu_ms={:.2} errs={}",
            gc.stats.op8_calls.load(std::sync::atomic::Ordering::Relaxed),
            gc.stats.op9_calls.load(std::sync::atomic::Ordering::Relaxed),
            gc.stats.op9_seeds.load(std::sync::atomic::Ordering::Relaxed),
            gc.stats.gpu_us.load(std::sync::atomic::Ordering::Relaxed) as f64 / 1000.0,
            gc.stats.errors.load(std::sync::atomic::Ordering::Relaxed),
        );
    }
    println!(
        "matrix-seeds done in {:.1}s: {solved}/{attempted} cells solved -> {}",
        t_all.elapsed().as_secs_f64(),
        results_path.display()
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_target_handles_stars_and_100c_pairs() {
        assert_eq!(parse_target("S1").unwrap(), (false, Some(0)));
        assert_eq!(parse_target("S6").unwrap(), (false, Some(5)));
        assert_eq!(parse_target("100c").unwrap(), (true, None));
        assert_eq!(parse_target("100c+S6").unwrap(), (true, Some(5)));
        assert!(parse_target("S7").is_err());
    }
}
