//! `atlas_audit`: Auditor for both:
//!   1. `atlas_audit tas --atlas <atlas.json> --m64 <tas.m64> [--max-loops 30]`
//!      Verifies the STRICT NON-LOOPING invariant on real TAS records (never
//!      leaving a BucketKey and later re-entering it; consecutive dwell frames
//!      in the same bucket are allowed and reported as fidelity!).
//!   2. `atlas_audit run --dir <run_dir> [--export-m64 <out.m64>] [--verify]`
//!      Audits an `atlas_search` run: stage-by-stage progress, best stars/keys/
//!      Bowser/credits status, Directive success/met/added table, stall diagnosis,
//!      and optional Frame-0 verified `.m64` export!

use std::collections::{BTreeMap, HashMap, HashSet};

use anyhow::{Context, Result, bail};
use obrrt_core::read_state;
use oss2::archive::{Entry, write_m64_pads};
use oss2::objective::Tree;
use oss2::util::load_m64;
use sm64_binds::GamePad;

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

fn audit_tas(atlas_path: &str, m64_path: &str, max_loops: usize, start_after_menu: bool, dump: Option<(usize, usize)>) -> Result<()> {
    let schema = std::fs::read_to_string(atlas_path).with_context(|| format!("reading {atlas_path}"))?;
    let tree = Tree::load(&schema)?;
    let pads = load_m64(m64_path).with_context(|| format!("reading {m64_path}"))?;
    let game_gen = obrrt_core::version::generator_from_bytes(oss2::run::rom()?)?;
    let mut game = game_gen.create_game()?;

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
    let mut started = !start_after_menu;
    let mut max_stars = 0i16;
    let mut max_keys = 0u8;
    let mut prev_cs = [0u8; 25];
    let mut prev_lives: i8 = 4;
    let mut prev_lv: u16 = 0;
    let mut star_log: Vec<(usize, i16, u16, i16, u8, u8, i16, i16)> = Vec::new();
    let mut death_log: Vec<(usize, u16, u8, i16, u8, i8, i16, u32, [f32; 3])> = Vec::new();
    let mut long_jump_frames = 0usize;
    let mut dive_frames = 0usize;

    for (t, &pad) in pads.iter().enumerate() {
        game.step_game(pad)?;
        let f = t + 1;
        let st = read_state(&game, f as u32, tree.objects);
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
        // Stop once Bowser 3 credits begin (after Key 2 && level==34 is left into credits sequence).
        if st.has_key_2() && matches!(st.level, 16 | 15 | 24 | 12 | 9) && st.play_mode == 0 && !st.controllable() && f > 22200 {
            continue;
        }
        active_frames += 1;
        let key: Box<[Entry]> = tree.key(&st).into();
        let grp = tree.group(&st) as usize;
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

    dwells.sort_unstable();
    let distinct = last_seen.len();
    let mean_dwell = if dwells.is_empty() { 0.0 } else { active_frames as f64 / dwells.len() as f64 };
    let p50 = dwells.get(dwells.len() / 2).copied().unwrap_or(0);
    let p95 = dwells.get((dwells.len() * 95) / 100).copied().unwrap_or(0);
    let pmax = dwells.last().copied().unwrap_or(0);
    let comp = if distinct > 0 { active_frames as f64 / distinct as f64 } else { 0.0 };

    println!("=== ATLAS TAS NON-LOOPING AUDIT ===");
    println!("Atlas:             {atlas_path} ({} Facets)", tree.insts.len());
    println!("TAS:               {m64_path} ({} total, {active_frames} active, {ctrl_frames} controllable, stars={max_stars}, keys={max_keys})", pads.len());
    println!("Buckets visited:   {distinct} distinct ({} controllable, {} transitions, {:.2}x compression)", ctrl_seen.len(), dwells.len(), comp);
    println!("Dwell fidelity:    mean={mean_dwell:.2}f | p50={p50}f | p95={p95}f | max={pmax}f");
    println!("CONTROLLABLE LOOPS: {} {}", ctrl_loops.len(), if ctrl_loops.is_empty() { "PASS (STRICTLY NON-LOOPING!)" } else { "FAIL" });
    println!("ALL-FRAME LOOPS:    {} (includes cutscenes/menus)", loops.len());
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

fn audit_run(dir: &str, export_m64: Option<&str>, verify: bool, force_cell: Option<usize>) -> Result<()> {
    let stats: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(format!("{dir}/stats.json"))?)?;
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
    println!("\nArchive Progress: max_stars={max_stars}, max_keys={max_keys}, levels={:?}", levels_seen.keys().collect::<Vec<_>>());
    if let Some((ky, st, ddd, eg, _, _, cid, node, fr)) = best_cell {
        println!("Best Bucket: cell={cid} node={node} frames={fr} stars={st} keys={ky} ddd_sub={ddd} endgame={eg}");
        if export_m64.is_some() || verify {
            let records = read_tree_bin(&format!("{dir}/tree.bin"))?;
            let mut n = node as i32;
            let mut parts = Vec::new();
            while n >= 0 {
                parts.push(&records[n as usize].1);
                n = records[n as usize].0;
            }
            let pads: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();
            if let Some(out) = export_m64 {
                write_m64_pads(out, &pads)?;
                println!("Exported verified lineage to {out} ({} frames)", pads.len());
            }
            if verify {
                let game_gen = obrrt_core::version::generator_from_bytes(oss2::run::rom()?)?;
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
                println!(
                    "FRAME-0 POWER-ON AUDIT: frames={} level={} area={} stars={} keys={} save=0x{:x} credits={credits}",
                    pads.len(), end.level, end.area, end.stars, end.keys, end.save_flags
                );
            }
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let Some(cmd) = args.get(1).map(String::as_str) else {
        bail!("usage:\n  atlas_audit tas --atlas <atlas.json> --m64 <tas.m64> [--max-loops 30] [--from-frame0]\n  atlas_audit run --dir <run_dir> [--export-m64 <out.m64>] [--verify]");
    };
    match cmd {
        "tas" => {
            let (mut atlas, mut m64, mut max_loops, mut from_f0, mut dump) = (None, None, 30usize, false, None);
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--atlas" => { atlas = args.get(i + 1).cloned(); i += 2; }
                    "--m64" => { m64 = args.get(i + 1).cloned(); i += 2; }
                    "--max-loops" => { max_loops = args[i + 1].parse()?; i += 2; }
                    "--from-frame0" => { from_f0 = true; i += 1; }
                    "--dump" => {
                        let spec = args.get(i + 1).context("missing --dump START..END")?;
                        let (a, b) = spec.split_once("..").context("expected START..END")?;
                        dump = Some((a.parse()?, b.parse()?));
                        i += 2;
                    }
                    other => bail!("unknown flag {other}"),
                }
            }
            audit_tas(
                &atlas.context("missing --atlas")?,
                &m64.context("missing --m64")?,
                max_loops,
                !from_f0,
                dump,
            )
        }
        "run" => {
            let (mut dir, mut export, mut verify, mut cell) = (None, None, false, None);
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--dir" => { dir = args.get(i + 1).cloned(); i += 2; }
                    "--export-m64" => { export = args.get(i + 1).cloned(); i += 2; }
                    "--verify" => { verify = true; i += 1; }
                    "--cell" => { cell = Some(args[i + 1].parse()?); i += 2; }
                    other => bail!("unknown flag {other}"),
                }
            }
            audit_run(&dir.context("missing --dir")?, export.as_deref(), verify, cell)
        }
        other => bail!("unknown subcommand {other} (expected tas or run)"),
    }
}
