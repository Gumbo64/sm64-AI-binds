//! `atlas_audit`: Auditor for both:
//!   1. `atlas_audit tas --atlas <atlas.json> --m64 <tas.m64> [--max-loops 30]`
//!      Verifies the STRICT NON-LOOPING invariant on real TAS records (never
//!      leaving a BucketKey and later re-entering it; consecutive dwell frames
//!      in the same bucket are allowed and reported as fidelity!).
//!   2. `atlas_audit run --dir <run_dir> [--export-m64 <out.m64>] [--verify]`
//!      Audits an `atlas_search` run: stage-by-stage progress, best stars/keys/
//!      Bowser/credits status, Directive success/met/added table, stall diagnosis,
//!      and optional Frame-0 verified `.m64` export!

#[path = "atlas_audit/inverse.rs"]
mod inverse;

use std::collections::{BTreeMap, HashMap, HashSet};

use anyhow::{Context, Result, bail};
use obrrt_core::read_state;
use venturi::archive::Entry;
use venturi::m64::write_m64_pads;
use venturi::lens_telemetry::LensTelemetry;
use venturi::objective::Tree;
use venturi::util::load_m64;
use sm64_binds::GamePad;

/// Count each lens once per distinct replay bucket, even for multi-field keys.
/// This is a reference-replay diagnostic, independent of archive occupancy.
fn lens_bucket_counts(tree: &Tree, keys: &HashSet<Box<[Entry]>>) -> BTreeMap<String, usize> {
    let mut counts = BTreeMap::new();
    let mut seen = HashSet::new();
    for key in keys {
        seen.clear();
        for &(id, _, _) in key.iter() {
            let inst = &tree.insts[id as usize];
            if seen.insert(id) && !matches!(inst.kind.as_str(), "Root" | "Stage") {
                *counts.entry(id).or_default() += 1;
            }
        }
    }
    counts.into_iter().map(|(id, count)| {
        let inst = &tree.insts[id as usize];
        let name = inst.name.as_deref().unwrap_or(&inst.kind);
        (format!("{name}#{id}"), count)
    }).collect()
}

#[test]
fn lens_counts_are_per_bucket() {
    let t = Tree::load(r#"{"kind":"Root","params":{},"children":[{"kind":"Lens","name":"Edge","params":{}}]}"#).unwrap();
    let keys = HashSet::from([
        vec![(0, 0, 1), (1, 0, 1), (1, 1, 0)].into_boxed_slice(),
        vec![(0, 0, 2)].into_boxed_slice(),
    ]);
    assert_eq!(lens_bucket_counts(&t, &keys), BTreeMap::from([("Edge#1".into(), 1)]));
}

fn fmt_key(tree: &Tree, key: &[Entry]) -> String {
    let mut parts = Vec::new();
    for &(oid, fld, val) in key {
        let inst = &tree.insts[oid as usize];
        let name = inst.name.as_deref().unwrap_or(&inst.kind);
        let fname = inst.obj.fields().get(fld as usize).copied().unwrap_or("?");
        parts.push(format!("{name}.{fname}={val}"));
    }
    parts.join(" ")
}

fn atlas_audit_help() -> &'static str {
    concat!(
        "atlas_audit — Venturi Atlas Linter, Reference-Replay Loop Auditor & Run Inspector\n\n",
        "USAGE:\n",
        "  atlas_audit inverse --m64 MOVIE --rom ROM --from F --to F --target JSON [--kind KIND] [--next-target JSON] [--guide-m64 MOVIE --guide-rom ROM --guide-frame F]\n",
        "  atlas_audit validate --atlas <atlas.json> [--json]\n",
        "  atlas_audit tas      --atlas <atlas.json> --m64 <tas.m64> [OPTIONS]\n",
        "  atlas_audit run      --dir <run_dir> [OPTIONS]\n\n",
        "SUBCOMMANDS:\n",
        "  validate   Static linter for Atlas JSON (syntax, lens kinds, directive typos,\n",
        "             stage filters, shadowed stages, mixed stage_bonus). Exits non-zero on error.\n",
        "    --atlas <file>             Atlas JSON path (required)\n",
        "    --json                     Emit machine-readable JSON report\n\n",
        "  tas        Replay a reference .m64 through an Atlas to measure stage coverage,\n",
        "             root fallthrough, compression, dwell fidelity, and controllable loops.\n",
        "    --atlas <file>             Atlas JSON path (required)\n",
        "    --m64 <file>               Reference .m64 replay path (required)\n",
        "    --rom <rom.z64>            SM64 ROM (overrides OSS_ROM / SM64_ROM)\n",
        "    --max-loops <N>            Max controllable loops printed (default: 30)\n",
        "    --from-frame0              Start auditing at frame 0 (default: after menu)\n",
        "    --from <F>                 First frame counted (inclusive, replay starts at power-on)\n",
        "    --to <F>                   Last frame counted (inclusive, defaults to movie end)\n",
        "    --dump <START..END>        Print per-frame state trace for frame range\n",
        "    --max-root-frames <N>      Fail (exit != 0) if root fallthrough frames > N\n",
        "    --max-loop-pct <F>         Fail (exit != 0) if controllable loop % > F\n",
        "    --json                     Emit machine-readable JSON audit summary\n\n",
        "  run        Audit an atlas_search run directory and optionally export/verify .m64.\n",
        "    --dir <run_dir>            Run directory containing stats.json & cells.jsonl\n",
        "    --export-m64 <out.m64>     Export best bucket lineage to Frame-0 .m64\n",
        "    --verify                   Frame-0 power-on replay verification\n",
        "    --rom <rom.z64>            SM64 ROM for --verify (overrides OSS_ROM / SM64_ROM)\n",
        "    --cell <id>                Export/verify a specific cell index\n",
        "    --json                     Emit machine-readable JSON summary\n\n",
        "COPY-PASTE RECIPES:\n",
        "  1) Lint an atlas before launching search:\n",
        "     ./target/release/atlas_audit validate --atlas engine/atlases/star120_jp.json\n\n",
        "  2) Gate an atlas in CI / agent loop against a reference .m64 (1 command!):\n",
        "     ./target/release/atlas_audit tas --atlas engine/atlases/star120_jp.json \\\n",
        "       --m64 runs/pass2_compile/master_pass2_120star_jp.m64 \\\n",
        "       --rom ../baserom.jp.z64 --max-root-frames 0 --max-loop-pct 1.5 --json\n\n",
        "  3) Inspect a run and export Frame-0 verified .m64:\n",
        "     ./target/release/atlas_audit run --dir runs/star16_wr_jp_mw8 \\\n",
        "       --rom ../baserom.jp.z64 --export-m64 best.m64 --verify\n"
    )
}

struct TasAuditOpts<'a> {
    atlas_path: &'a str,
    m64_path: &'a str,
    rom_path: Option<&'a str>,
    max_loops: usize,
    start_after_menu: bool,
    from: Option<usize>,
    to: Option<usize>,
    dump: Option<(usize, usize)>,
    json: bool,
    max_root_frames: Option<usize>,
    max_loop_pct: Option<f64>,
}

fn audit_tas(opts: TasAuditOpts<'_>) -> Result<()> {
    let TasAuditOpts {
        atlas_path,
        m64_path,
        rom_path,
        max_loops,
        start_after_menu,
        from,
        to,
        dump,
        json,
        max_root_frames,
        max_loop_pct,
    } = opts;
    let game_gen = obrrt_core::version::generator_from_bytes(venturi::run::rom_at(rom_path)?)?;
    let rom_version = obrrt_core::version::current().to_string();
    let schema = std::fs::read_to_string(atlas_path).with_context(|| format!("reading {atlas_path}"))?;
    let schema = venturi::rng_lut::expand_atlas(&schema,
        std::path::Path::new(atlas_path).parent().unwrap_or(std::path::Path::new(".")))?;
    let tree = Tree::load(&schema)?;
    let pads = load_m64(m64_path).with_context(|| format!("reading {m64_path}"))?;
    let last = to.unwrap_or(pads.len());
    let first = from.unwrap_or(usize::from(start_after_menu && last != 0));
    anyhow::ensure!(first <= last && last <= pads.len(),
        "invalid audit window {first}..={last} for a {}-input movie", pads.len());
    let mut game = game_gen.create_game()?;
    let root_name = tree.insts[0].name.clone().unwrap_or_else(|| format!("{}#0", tree.insts[0].kind));
    let mut root_fallthrough_frames = 0usize;

    let mut last_seen: HashMap<Box<[Entry]>, (usize, usize)> = HashMap::new(); // key -> (first_f, last_f)
    let mut cur_key: Option<Box<[Entry]>> = None;
    let mut cur_run: usize = 0;
    let mut dwells: Vec<usize> = Vec::new();
    let mut loops: Vec<(usize, usize, usize, u16, u8, i16, u8, bool, u32, [f32; 3], [f32; 3], String)> = Vec::new();
    let mut ctrl_seen: HashMap<Box<[Entry]>, (usize, usize)> = HashMap::new();
    let mut cur_ctrl_key: Option<Box<[Entry]>> = None;
    let mut ctrl_loops: Vec<(usize, usize, usize, u16, u8, i16, u8, u32, [f32; 3], [f32; 3], String)> = Vec::new();
    let mut per_stage: BTreeMap<String, (usize, HashSet<Box<[Entry]>>)> = BTreeMap::new();
    let mut active_frames = 0usize;
    let mut ctrl_frames = 0usize;
    let mut started = from.is_some() || !start_after_menu;
    let mut visited_bowser3 = false;
    let mut max_stars = 0i16;
    let mut max_keys = 0u8;
    let mut prev_cs = [0u8; 25];
    let mut prev_lives: i8 = 4;
    let mut prev_lv: u16 = 0;
    let mut star_log: Vec<(usize, i16, u16, i16, u8, u8, i16, i16)> = Vec::new();
    let mut death_log: Vec<(usize, u16, u8, i16, u8, i8, i16, u32, [f32; 3])> = Vec::new();
    let mut long_jump_frames = 0usize;
    let mut dive_frames = 0usize;
    let mut lens_tel = LensTelemetry::new(&tree);
    let mut clock = venturi::search::ZoneClock::default();

    for f in 0..=last {
        if f > 0 {
            game.step_game(pads[f - 1])?;
        }
        // Every state advances the zone clock; the last one before the window also
        // sets the counters, so a star or life carried in is not a new event.
        let st = read_state(&game, f as u32, f >= first && tree.objects);
        let zone_frames = clock.tick(&st);
        if f < first {
            prev_lives = st.lives;
            prev_lv = st.level;
            prev_cs = st.course_stars;
            max_stars = st.stars;
            max_keys = st.keys;
            continue;
        }
        if let Some((df0, df1)) = dump {
            if f >= df0 && f <= df1 {
                println!(
                    "f{:5} L{:2}A{} {:2}* pos=({:7.1},{:6.1},{:7.1}) fy={:6.1} cy={:7.1} fv={:7.1} vy={:5.1} yaw={:6} act={:#010x}",
                    f, st.level, st.area, st.stars, st.pos[0], st.pos[1], st.pos[2], st.floor_y, st.ceil_y, st.forward_vel, st.vel[1], st.yaw, st.action
                );
            }
        }
        if started {
            if st.action == 0x0300_0888 { long_jump_frames += 1; }
            if st.action == 0x0188_088A { dive_frames += 1; }
        }
        if started && (st.lives < prev_lives || (st.wedges() == 0 && prev_lv == st.level && death_log.last().is_none_or(|d| f - d.0 > 120))) {
            death_log.push((f, st.level, st.area, st.stars, st.keys, st.lives, st.health, st.action, st.pos));
        }
        prev_lives = st.lives;
        prev_lv = st.level;
        if st.stars > max_stars {
            let mut gained_bit = 255u8;
            let mut gained_course = st.course;
            for (ci, (&old, &new)) in prev_cs.iter().zip(st.course_stars.iter()).enumerate() {
                let diff = new & !old;
                if diff != 0 {
                    gained_course = (ci + 1) as i16;
                    gained_bit = diff.trailing_zeros() as u8;
                    break;
                }
            }
            star_log.push((f, st.stars, st.level, gained_course, gained_bit, st.act, st.red_coins, st.coins));
            max_stars = st.stars;
        }
        prev_cs = st.course_stars;
        if st.keys > max_keys { max_keys = st.keys; }
        if !started {
            if st.controllable() && st.level != 1 {
                started = true;
            } else {
                continue;
            }
        }
        if st.level == 34 {
            visited_bowser3 = true;
        }
        // Stop once Bowser 3 credits scenes begin (after level==34 is left into credits roll).
        if from.is_none() && to.is_none() && visited_bowser3 && matches!(st.level, 15 | 24 | 12 | 9) && st.play_mode == 0 && !st.controllable() {
            continue;
        }
        active_frames += 1;
        let key: Box<[Entry]> = tree.key_with_zone_frames(&st, Some(zone_frames)).into();
        lens_tel.observe(&st, &key);
        let grp = tree.group(&st) as usize;
        if grp == 0 {
            root_fallthrough_frames += 1;
        }
        let gname = tree.insts[grp].name.clone().unwrap_or_else(|| format!("{}#{grp}", tree.insts[grp].kind));
        let e = per_stage.entry(gname).or_insert_with(|| (0, HashSet::new()));
        e.0 += 1;
        e.1.insert(key.clone());

        if cur_key.as_ref() == Some(&key) {
            cur_run += 1;
            if let Some(v) = last_seen.get_mut(&key) {
                v.1 = f;
            }
        } else {
            if cur_run > 0 {
                dwells.push(cur_run);
            }
            if let Some(&(first_f, prev_end)) = last_seen.get(&key) {
                loops.push((prev_end, f, first_f, st.level, st.area, st.stars, st.keys, st.controllable(), st.action, st.pos, st.vel, fmt_key(&tree, &key)));
            }
            last_seen.entry(key.clone()).and_modify(|v| v.1 = f).or_insert((f, f));
            cur_key = Some(key.clone());
            cur_run = 1;
        }

        if st.controllable() {
            ctrl_frames += 1;
            if cur_ctrl_key.as_ref() == Some(&key) {
                if let Some(v) = ctrl_seen.get_mut(&key) {
                    v.1 = f;
                }
            } else {
                if let Some(&(first_f, prev_end)) = ctrl_seen.get(&key) {
                    ctrl_loops.push((prev_end, f, first_f, st.level, st.area, st.stars, st.keys, st.action, st.pos, st.vel, fmt_key(&tree, &key)));
                }
                ctrl_seen.entry(key.clone()).and_modify(|v| v.1 = f).or_insert((f, f));
                cur_ctrl_key = Some(key);
            }
        }
    }
    if cur_run > 0 {
        dwells.push(cur_run);
    }
    lens_tel.finish();

    dwells.sort_unstable();
    let distinct = last_seen.len();
    let mean_dwell = if dwells.is_empty() { 0.0 } else { active_frames as f64 / dwells.len() as f64 };
    let p50 = dwells.get(dwells.len() / 2).copied().unwrap_or(0);
    let p95 = dwells.get((dwells.len() * 95) / 100).copied().unwrap_or(0);
    let pmax = dwells.last().copied().unwrap_or(0);
    let comp = if distinct > 0 { active_frames as f64 / distinct as f64 } else { 0.0 };
    let ctrl_loop_pct = if ctrl_frames > 0 {
        100.0 * ctrl_loops.len() as f64 / ctrl_frames as f64
    } else {
        0.0
    };
    let mut gate_failures: Vec<String> = Vec::new();
    if let Some(lim) = max_root_frames
        && root_fallthrough_frames > lim
    {
        gate_failures.push(format!(
            "root fallthrough ({root_name}) = {root_fallthrough_frames} frames > --max-root-frames {lim}"
        ));
    }
    if let Some(lim) = max_loop_pct
        && ctrl_loop_pct > lim
    {
        gate_failures.push(format!(
            "controllable loops = {ctrl_loop_pct:.3}% ({}/{ctrl_frames}) > --max-loop-pct {lim:.3}%",
            ctrl_loops.len()
        ));
    }
    let pass = gate_failures.is_empty();

    if json {
        let stages_json: BTreeMap<&String, serde_json::Value> = per_stage
            .iter()
            .map(|(name, (fr, set))| {
                (
                    name,
                    serde_json::json!({
                        "frames": fr,
                        "distinct_buckets": set.len(),
                        "lens_bucket_counts": lens_bucket_counts(&tree, set),
                        "compression": *fr as f64 / set.len().max(1) as f64,
                    }),
                )
            })
            .collect();
        let mut by_loc: BTreeMap<String, usize> = BTreeMap::new();
        for &(_, _, _, lv, ar, st, ky, _, _, _, _) in &ctrl_loops {
            *by_loc.entry(format!("L{lv}A{ar}_{st}s_{ky}k")).or_default() += 1;
        }
        let report = serde_json::json!({
            "atlas": atlas_path,
            "lenses": tree.insts.len(),
            "m64": m64_path,
            "rom_version": rom_version,
            "total_frames": pads.len(),
            "from_frame": first,
            "to_frame": last,
            "active_frames": active_frames,
            "controllable_frames": ctrl_frames,
            "stars": max_stars,
            "keys": max_keys,
            "distinct_buckets": distinct,
            "controllable_buckets": ctrl_seen.len(),
            "transitions": dwells.len(),
            "compression": comp,
            "dwell": {"mean": mean_dwell, "p50": p50, "p95": p95, "max": pmax},
            "controllable_loops": ctrl_loops.len(),
            "controllable_loop_pct": ctrl_loop_pct,
            "all_frame_loops": loops.len(),
            "root_stage_name": root_name,
            "root_fallthrough_frames": root_fallthrough_frames,
            "long_jump_frames": long_jump_frames,
            "dive_frames": dive_frames,
            "deaths": death_log.len(),
            "stages_visited": per_stage.len(),
            "per_stage": stages_json,
            "loops_by_location": by_loc,
            "lens_telemetry": lens_tel.to_json(),
            "pass": pass,
            "failures": gate_failures,
        });
        println!("{}", serde_json::to_string_pretty(&report)?);
        if !pass {
            bail!("atlas_audit tas gate failed: {}", gate_failures.join("; "));
        }
        return Ok(());
    }

    println!("=== ATLAS TAS NON-LOOPING AUDIT ===");
    println!("Atlas:             {atlas_path} ({} Lenses)", tree.insts.len());
    println!("TAS:               {m64_path} ({} total, {active_frames} active, {ctrl_frames} controllable, stars={max_stars}, keys={max_keys})", pads.len());
    if from.is_some() || to.is_some() {
        println!("Audit window:      {first}..={last}");
    }
    println!("Buckets visited:   {distinct} distinct ({} controllable, {} transitions, {:.2}x compression)", ctrl_seen.len(), dwells.len(), comp);
    println!("Dwell fidelity:    mean={mean_dwell:.2}f | p50={p50}f | p95={p95}f | max={pmax}f");
    println!(
        "CONTROLLABLE LOOPS: {} ({ctrl_loop_pct:.2}%) {}",
        ctrl_loops.len(),
        if ctrl_loops.is_empty() { "PASS (STRICTLY NON-LOOPING!)" } else { "FAIL" }
    );
    println!("ALL-FRAME LOOPS:    {} (includes cutscenes/menus)", loops.len());
    println!("ROOT FALLTHROUGH:   {root_fallthrough_frames}f ({root_name})");
    println!("Movement tech:      long_jump={long_jump_frames}f | dive={dive_frames}f");

    if !star_log.is_empty() {
        println!("\nStars collected (frame | star# | level | course.idx | act | red_coins | coins):");
        for &(f, s, lv, c, idx, act, rc, co) in &star_log {
            println!("  f{:5} | #{:2} | L{:2} | C{:2}.{} | act={} | red_coins={} | coins={}", f, s, lv, c, idx, act, rc, co);
        }
    }
    if !death_log.is_empty() {
        println!("\nDeaths / Life Losses ({}):", death_log.len());
        for &(f, lv, ar, s, k, lives, hp, act, pos) in &death_log {
            println!(
                "  f{:5} | L{:2}A{} | {:2}* {}k | lives={} health={:#x} act={:#010x} pos=({:.0},{:.0},{:.0})",
                f, lv, ar, s, k, lives, hp, act, pos[0], pos[1], pos[2]
            );
        }
    }

    println!("\nPer-Stage compression (stage: frames / distinct_buckets = ratio):");
    for (name, (fr, set)) in &per_stage {
        println!("  {name:24}: {fr:6}f / {:5} buckets = {:5.2}x", set.len(), *fr as f64 / set.len().max(1) as f64);
    }

    if !ctrl_loops.is_empty() {
        println!("\nFirst {} CONTROLLABLE loops (prev_exit -> reenter | gap | act | vel | pos | BucketKey):", ctrl_loops.len().min(max_loops));
        for (i, (prev_end, f, _first_f, lv, ar, st, ky, act, pos, vel, ks)) in ctrl_loops.iter().take(max_loops).enumerate() {
            println!(
                "  #{:2} f{:5} -> f{:5} (gap={:4}f) L{:2}A{} {:2}* {}k act={:#010x} vy={:5.1} pos=({:6.0},{:5.0},{:6.0}) | {}",
                i + 1, prev_end, f, f - prev_end, lv, ar, st, ky, act, vel[1], pos[0], pos[1], pos[2], ks
            );
        }
        let mut by_loc: BTreeMap<(u16, u8, i16, u8), usize> = BTreeMap::new();
        for &(_, _, _, lv, ar, st, ky, _, _, _, _) in &ctrl_loops {
            *by_loc.entry((lv, ar, st, ky)).or_default() += 1;
        }
        println!("\nControllable loops by (level, area, stars, keys):");
        for ((lv, ar, st, ky), cnt) in by_loc {
            println!("  L{lv:2} A{ar} {st:2}* {ky}k : {cnt} loops");
        }
    }
    lens_tel.print_human();
    if !pass {
        eprintln!("\nGATE FAILED:");
        for msg in &gate_failures {
            eprintln!("  - {msg}");
        }
        bail!("atlas_audit tas gate failed: {}", gate_failures.join("; "));
    }
    Ok(())
}

fn read_tree_bin(path: &str) -> Result<Vec<(i32, Vec<GamePad>)>> {
    let bin = std::fs::read(path).with_context(|| format!("reading {path}"))?;
    let u32_at = |i: usize| u32::from_le_bytes(bin[i..i + 4].try_into().unwrap());
    let mut records = Vec::new();
    let mut i = 4;
    for _ in 0..u32_at(0) {
        let (parent, len) = (u32_at(i) as i32, u32_at(i + 4) as usize);
        let pads = bin[i + 8..i + 8 + 4 * len]
            .chunks(4)
            .map(|c| GamePad::new(u16::from_be_bytes([c[0], c[1]]), c[2] as i8, c[3] as i8))
            .collect();
        records.push((parent, pads));
        i += 8 + 4 * len;
    }
    Ok(records)
}

fn audit_run(
    dir: &str,
    export_m64: Option<&str>,
    verify: bool,
    rom_path: Option<&str>,
    force_cell: Option<usize>,
    json: bool,
) -> Result<()> {
    let stats: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(format!("{dir}/stats.json"))?)?;
    if !json {
        println!("=== ATLAS-DIRECTIVE RUN AUDIT: {dir} ===");
        println!(
            "Buckets: {} | Frames: {} | Replaced: {} | Elapsed: {:.1}s",
            stats["cells"], stats["frames"], stats["replaced"], stats["elapsed_s"].as_f64().unwrap_or(0.0)
        );
        if let Some(groups) = stats["groups"].as_array() {
            println!("\nStage Groups (cells / visits / succ / best_f):");
            for g in groups {
                let v = g["visits"].as_f64().unwrap_or(0.0);
                let s = g["succ"].as_f64().unwrap_or(0.0);
                let pct = if v > 0.0 { 100.0 * s / v } else { 0.0 };
                println!(
                    "  {:24}: cells={:6} visits={:7.0} succ={:5.1}% best_f={}",
                    g["name"].as_str().unwrap_or("?"),
                    g["cells"],
                    v,
                    pct,
                    g["best_frames"]
                );
            }
        }
        if let Some(kinds) = stats["ga"]["kinds"].as_object() {
            let mut rows: Vec<(&String, u64, u64, u64, u64, u64)> = kinds
                .iter()
                .map(|(k, v)| {
                    (
                        k,
                        v["tried"].as_u64().unwrap_or(0),
                        v["met"].as_u64().unwrap_or(0),
                        v["succ"].as_u64().unwrap_or(0),
                        v["added"].as_u64().unwrap_or(0),
                        v["improved"].as_u64().unwrap_or(0),
                    )
                })
                .collect();
            rows.sort_by(|a, b| b.1.cmp(&a.1));
            println!("\nTop Directives (tried | met | succ | +added | ^improved):");
            for (k, tr, mt, su, ad, im) in rows.iter().take(25) {
                println!("  {:32}: tried={:5} met={:4} succ={:4} +{:<5} ^{}", k, tr, mt, su, ad, im);
            }
        }
        if let Some(sp) = stats.get("speed")
            && !sp.is_null()
        {
            println!("\nSpeedup Milestones:");
            if let Some(ms) = sp["milestones"].as_array() {
                for m in ms {
                    println!(
                        "  {:20}: route={} best={} saved={}",
                        m["name"].as_str().unwrap_or("?"),
                        m["route_frame"],
                        m["best_frame"],
                        m["saved_frames"]
                    );
                }
            }
        }
    }

    // Scan cells.jsonl to find highest-progress bucket!
    let text = std::fs::read_to_string(format!("{dir}/cells.jsonl"))?;
    let mut best_cell: Option<(i32, i32, i32, i32, i32, i64, usize, i64, u64)> = None;
    let mut max_stars = 0i32;
    let mut max_keys = 0i32;
    let mut levels_seen: BTreeMap<i32, (usize, u64)> = BTreeMap::new();
    for (idx, line) in text.lines().enumerate() {
        let c: serde_json::Value = serde_json::from_str(line)?;
        let key = c["key"].as_array().unwrap();
        let mut lv_ar = 0i32;
        let mut keys = 0i32;
        let mut stars = 0i32;
        let mut ddd = 0i32;
        for e in key {
            let oid = e[0].as_i64().unwrap_or(-1);
            let fld = e[1].as_i64().unwrap_or(-1);
            let val = e[2].as_i64().unwrap_or(0) as i32;
            if oid == 0 {
                match fld {
                    0 => lv_ar = val,
                    1 => keys = val,
                    2 => stars = val,
                    6 => ddd = val,
                    _ => {}
                }
            }
        }
        let lv = lv_ar >> 8;
        let fr = c["frames"].as_u64().unwrap_or(u64::MAX);
        let nd = c["node"].as_i64().unwrap_or(0);
        if stars > max_stars { max_stars = stars; }
        if keys > max_keys { max_keys = keys; }
        let le = levels_seen.entry(lv).or_insert((0, u64::MAX));
        le.0 += 1;
        le.1 = le.1.min(fr);
        let is_busy = c["busy"].as_bool().unwrap_or(false);
        let endgame = if matches!(lv, 12 | 24 | 9) && keys >= 1 && stars >= 16 && is_busy {
            7
        } else if lv == 16 && keys >= 1 && stars >= 16 && is_busy {
            6
        } else if lv == 34 {
            5
        } else if lv == 21 {
            4
        } else if lv == 33 {
            3
        } else if lv == 19 {
            2
        } else if lv == 23 && (lv_ar & 0xFF) == 2 && ddd == 0 {
            1
        } else {
            0
        };
        let ctrl_bonus = (!is_busy) as i32;
        let fr_key = if endgame >= 6 { fr as i64 } else { -(fr as i64) };
        let cand = (keys, stars, ddd, endgame, ctrl_bonus, fr_key, idx, nd, fr);
        if force_cell.map_or_else(|| best_cell.is_none_or(|b| cand > b), |fc| idx == fc) {
            best_cell = Some(cand);
        }
    }
    let mut verify_json = serde_json::Value::Null;
    if !json {
        println!("\nArchive Progress: max_stars={max_stars}, max_keys={max_keys}, levels={:?}", levels_seen.keys().collect::<Vec<_>>());
    }
    if let Some((ky, st, ddd, eg, _, _, cid, node, fr)) = best_cell {
        if !json {
            println!("Best Bucket: cell={cid} node={node} frames={fr} stars={st} keys={ky} ddd_sub={ddd} endgame={eg}");
        }
        if export_m64.is_some() || verify {
            let records = read_tree_bin(&format!("{dir}/tree.bin"))?;
            let mut n = node as i32;
            let mut parts = Vec::new();
            while n >= 0 {
                parts.push(&records[n as usize].1);
                n = records[n as usize].0;
            }
            let pads: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();
            let game_gen = if verify {
                Some(obrrt_core::version::generator_from_bytes(venturi::run::rom_at(rom_path)?)?)
            } else {
                // Adopt the run's recorded ROM version so `write_m64_pads` emits the
                // matching US/JP Mupen64 header even without `--verify`.
                let saved_ver = std::fs::read_to_string(format!("{dir}/game_version"))
                    .ok()
                    .map(|s| s.trim().to_string())
                    .or_else(|| stats["version"].as_str().map(str::to_string));
                if let Ok(v) = obrrt_core::Version::from_saved(saved_ver.as_deref()) {
                    let _ = obrrt_core::version::try_set(v);
                }
                None
            };
            if let Some(out) = export_m64 {
                write_m64_pads(out, &pads)?;
                if !json {
                    println!("Exported verified lineage to {out} ({} frames)", pads.len());
                }
            }
            if let Some(game_gen) = game_gen {
                let mut game = game_gen.create_game()?;
                let mut seen_lv = HashSet::new();
                for (t, &pad) in pads.iter().enumerate() {
                    game.step_game(pad)?;
                    if t + 8000 >= pads.len() {
                        let s = read_state(&game, t as u32 + 1, false);
                        seen_lv.insert(s.level);
                    }
                }
                let end = read_state(&game, pads.len() as u32, false);
                let credits = [9u16, 24, 12].iter().all(|l| seen_lv.contains(l));
                verify_json = serde_json::json!({
                    "frames": pads.len(),
                    "level": end.level,
                    "area": end.area,
                    "stars": end.stars,
                    "keys": end.keys,
                    "save_flags": format!("0x{:x}", end.save_flags),
                    "credits": credits,
                });
                if !json {
                    println!(
                        "FRAME-0 POWER-ON AUDIT: frames={} level={} area={} stars={} keys={} save=0x{:x} credits={credits}",
                        pads.len(), end.level, end.area, end.stars, end.keys, end.save_flags
                    );
                }
            }
        }
    }
    if json {
        let best_json = best_cell.map(|(ky, st, ddd, eg, _, _, cid, node, fr)| {
            serde_json::json!({
                "cell": cid, "node": node, "frames": fr, "stars": st, "keys": ky, "ddd_sub": ddd, "endgame": eg
            })
        });
        println!(
            "{}",
            serde_json::to_string_pretty(&serde_json::json!({
                "dir": dir,
                "buckets": stats["cells"],
                "frames": stats["frames"],
                "replaced": stats["replaced"],
                "elapsed_s": stats["elapsed_s"],
                "max_stars": max_stars,
                "max_keys": max_keys,
                "levels": levels_seen.keys().collect::<Vec<_>>(),
                "best_bucket": best_json,
                "verify": verify_json,
            }))?
        );
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    if args.iter().skip(1).any(|a| a == "-h" || a == "--help") {
        print!("{}", atlas_audit_help());
        return Ok(());
    }
    venturi::build_guard::enforce("atlas_audit");
    let Some(cmd) = args.get(1).map(String::as_str) else {
        print!("{}", atlas_audit_help());
        bail!("missing subcommand (expected validate, tas, or run)");
    };
    match cmd {
        "inverse" => inverse::run(&args[2..]),
        "validate" => {
            let (mut atlas, mut json) = (None, false);
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--atlas" | "--schema" => { atlas = args.get(i + 1).cloned(); i += 2; }
                    "--json" => { json = true; i += 1; }
                    s if !s.starts_with("--") && atlas.is_none() => { atlas = Some(s.to_string()); i += 1; }
                    other => bail!("unknown flag {other} (run `atlas_audit --help`)"),
                }
            }
            let rep = venturi::validate::validate_atlas_file(&atlas.context("missing --atlas <atlas.json>")?)?;
            if json {
                println!("{}", serde_json::to_string_pretty(&rep)?);
            } else {
                rep.print_human();
            }
            if !rep.ok {
                bail!("atlas validation failed with {} error(s)", rep.errors);
            }
            Ok(())
        }
        "tas" => {
            let (mut atlas, mut m64, mut rom, mut max_loops, mut from_f0, mut dump) =
                (None, None, None, 30usize, false, None);
            let (mut json, mut max_root_frames, mut max_loop_pct) = (false, None, None);
            let (mut from, mut to) = (None, None);
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--atlas" => { atlas = args.get(i + 1).cloned(); i += 2; }
                    "--m64" => { m64 = args.get(i + 1).cloned(); i += 2; }
                    "--rom" => { rom = args.get(i + 1).cloned(); i += 2; }
                    "--max-loops" => { max_loops = args.get(i + 1).context("missing --max-loops N")?.parse()?; i += 2; }
                    "--from-frame0" => { from_f0 = true; i += 1; }
                    "--from" => { from = Some(args.get(i + 1).context("missing --from F")?.parse()?); i += 2; }
                    "--to" => { to = Some(args.get(i + 1).context("missing --to F")?.parse()?); i += 2; }
                    "--json" => { json = true; i += 1; }
                    "--max-root-frames" => { max_root_frames = Some(args.get(i + 1).context("missing --max-root-frames N")?.parse()?); i += 2; }
                    "--max-loop-pct" => { max_loop_pct = Some(args.get(i + 1).context("missing --max-loop-pct F")?.parse()?); i += 2; }
                    "--dump" => {
                        let spec = args.get(i + 1).context("missing --dump START..END")?;
                        let (a, b) = spec.split_once("..").context("expected START..END")?;
                        dump = Some((a.parse()?, b.parse()?));
                        i += 2;
                    }
                    other => bail!("unknown flag {other} (run `atlas_audit --help`)"),
                }
            }
            audit_tas(TasAuditOpts {
                atlas_path: &atlas.context("missing --atlas")?,
                m64_path: &m64.context("missing --m64")?,
                rom_path: rom.as_deref(),
                max_loops,
                start_after_menu: !from_f0,
                from,
                to,
                dump,
                json,
                max_root_frames,
                max_loop_pct,
            })
        }
        "run" => {
            let (mut dir, mut export, mut verify, mut rom, mut cell, mut json) =
                (None, None, false, None, None, false);
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--dir" => { dir = args.get(i + 1).cloned(); i += 2; }
                    "--export-m64" => { export = args.get(i + 1).cloned(); i += 2; }
                    "--verify" => { verify = true; i += 1; }
                    "--rom" => { rom = args.get(i + 1).cloned(); i += 2; }
                    "--cell" => { cell = Some(args.get(i + 1).context("missing --cell ID")?.parse()?); i += 2; }
                    "--json" => { json = true; i += 1; }
                    other => bail!("unknown flag {other} (run `atlas_audit --help`)"),
                }
            }
            audit_run(&dir.context("missing --dir")?, export.as_deref(), verify, rom.as_deref(), cell, json)
        }
        other => bail!("unknown subcommand {other} (expected validate, tas, or run; run `atlas_audit --help`)"),
    }
}
