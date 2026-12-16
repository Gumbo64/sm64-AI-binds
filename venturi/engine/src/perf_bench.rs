//! Release microbenchmarks. Only bench_primitives requires a JP ROM.
//!
//! ```text
//! cargo test --release -p venturi --lib perf_bench -- --ignored --nocapture --test-threads 1
//! ```
//!
//! Results and what they led to: `docs/FABLE_PERF_AND_DIRECTIVES.md`.

use std::hint::black_box;
use std::path::PathBuf;
use std::time::Instant;

use anyhow::Result;
use obrrt_core::{St, read_state};
use obrrt_core::util::skip_menu_pads;
use sm64_binds::{GamePad, SM64Game, SM64GameGenerator};

use crate::objective::Tree;

fn jp_rom() -> Option<PathBuf> {
    std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .map(|p| p.join("baserom.jp.z64"))
        .chain(std::env::var_os("SM64_ROM_JP").map(PathBuf::from))
        .find(|p| p.is_file())
}

fn jp_atlas() -> Result<Tree> {
    Tree::from_atlas_file(concat!(env!("CARGO_MANIFEST_DIR"), "/atlases/star120_jp.json"))
}

/// Boots to a controllable Mario on Castle Grounds; returns the game and the pads played.
fn boot(game_gen: &SM64GameGenerator) -> Result<(SM64Game, Vec<GamePad>)> {
    let mut game = game_gen.create_game()?;
    let mut pads = skip_menu_pads();
    for &p in &pads {
        game.step_game(p)?;
    }
    while !read_state(&game, pads.len() as u32, false).controllable() && pads.len() < 3000 {
        let p = GamePad::new(if pads.len() % 2 == 0 { obrrt_core::buttons::A_BUTTON } else { 0 }, 0, 0);
        game.step_game(p)?;
        pads.push(p);
    }
    for _ in 0..40 {
        let p = GamePad::new(0, 0, 120);
        game.step_game(p)?;
        pads.push(p);
    }
    Ok((game, pads))
}

/// Nanoseconds per call of `f`, the best of 5 batches of `n`.
fn ns_per<R>(n: usize, mut f: impl FnMut(usize) -> R) -> f64 {
    let mut best = f64::INFINITY;
    for _ in 0..5 {
        let t = Instant::now();
        for i in 0..n {
            black_box(f(i));
        }
        best = best.min(t.elapsed().as_nanos() as f64 / n as f64);
    }
    best
}

/// A wandering stick so frames aren't all the same standing state.
fn wander(i: usize) -> GamePad {
    let a = i as f32 * 0.07;
    GamePad::new(if i % 37 == 0 { obrrt_core::buttons::A_BUTTON } else { 0 }, (a.cos() * 110.0) as i8, (a.sin() * 110.0) as i8)
}

#[test]
#[ignore]
fn bench_primitives() -> Result<()> {
    let Some(rom) = jp_rom() else {
        eprintln!("skipped: baserom.jp.z64 not found");
        return Ok(());
    };
    let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let (base, pads) = boot(&game_gen)?;
    let f0 = pads.len() as u32;
    let mut tmp = game_gen.create_game()?;
    let tree = jp_atlas()?;
    println!("atlas star120_jp: {} lenses, {} groups, objects={}", tree.insts.len(), tree.groups.len(), tree.objects);

    // 1. The emulator itself.
    tmp.sync_from(&base)?;
    let step = ns_per(600, |i| tmp.step_game(wander(i)).is_ok());
    println!("step_game                      {step:>10.0} ns");
    let sync = ns_per(50, |_| tmp.sync_from(&base).is_ok());
    println!("sync_from                      {sync:>10.0} ns");
    let save_t = ns_per(50, |_| base.save_state());
    println!("save_state                     {save_t:>10.0} ns");
    let sv = base.save_state();
    let load = ns_per(50, |_| tmp.load_state(&sv).is_ok());
    println!("load_state                     {load:>10.0} ns");

    // 2. Reading the state.
    let rd = ns_per(20_000, |_| read_state(&base, f0, false));
    println!("read_state(objects=false)      {rd:>10.0} ns");
    let rdo = ns_per(20_000, |_| read_state(&base, f0, true));
    println!("read_state(objects=true)       {rdo:>10.0} ns");
    let st: St = read_state(&base, f0, true);
    println!("  ({} objects loaded)", st.objects.as_ref().map_or(0, |o| o.len()));

    // 3. The atlas, per keyed frame.
    let key = ns_per(20_000, |_| tree.key_with_zone_frames(&st, Some(40)));
    println!("Tree::key_with_zone_frames     {key:>10.0} ns  ({} entries)", tree.key(&st).len());
    let busy = ns_per(20_000, |_| tree.busy(&st));
    println!("Tree::busy                     {busy:>10.0} ns");
    let group = ns_per(20_000, |_| tree.group(&st));
    println!("Tree::group                    {group:>10.0} ns  (group {})", tree.group(&st));
    let coins = ns_per(20_000, |_| tree.tracks_coins(&st));
    println!("Tree::tracks_coins             {coins:>10.0} ns");
    let r100 = ns_per(20_000, |_| tree.require_100c_first(&st));
    println!("Tree::require_100c_first       {r100:>10.0} ns");
    Ok(())
}

/// Same key writer in both passes. The full index list models a scan of every
/// lens, including the cost of indirect indexing. Also time the original direct
/// predicate scans separately.
#[test]
#[ignore = "release microbenchmark"]
fn bench_lens_scans() -> Result<()> {
    let tree = jp_atlas()?;
    let mut full = jp_atlas()?;
    full.busy_scan = (0..full.insts.len() as u32).collect();
    let states: Vec<_> = (4..=36).map(|level| {
        let mut s = crate::testutil::st([0.; 3], 0., level, 1, 0);
        s.course = (level % 15 + 1) as i16;
        s
    }).collect();
    for st in &states {
        assert_eq!(full.key(st), tree.key(st));
    }
    let state = |i: usize| black_box(&states[i % states.len()]);
    let n = 50_000;
    let all = ns_per(n, |i| full.key(state(i)));
    let key = ns_per(n, |i| tree.key(state(i)));
    let busy_all = ns_per(n, |i| {
        let st = state(i);
        tree.insts.iter().any(|x| x.obj.busy(st))
            || (tree.config.root_busy && !matches!(objective_scattershot::objectives::busy::busy_kind(st), 0 | 7))
            || objective_scattershot::objectives::busy::is_pure_time_stop_cutscene(st)
            || st.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB
    });
    let busy = ns_per(n, |i| tree.busy(state(i)));
    let coins_all = ns_per(n, |i| {
        let st = state(i);
        tree.insts.iter().any(|x| x.obj.tracks_coins(st))
    });
    let coins = ns_per(n, |i| tree.tracks_coins(state(i)));
    println!("{} lenses: key {all:.1} -> {key:.1}, busy {busy_all:.1} -> {busy:.1}, coins {coins_all:.1} -> {coins:.1} ns", tree.insts.len());
    Ok(())
}

/// `Tree::busy` / `Tree::tracks_coins` ask only the lenses that declared they can answer
/// (`can_be_busy`, `tracks_coins_anywhere`). For every shipped atlas, over states in every
/// course (with and without the 100-coin star, in dialogs, menus and cutscenes), that must
/// equal asking every lens; and only `Busy` lenses may be busy.
#[test]
fn fast_lens_scans_match_asking_every_lens_in_every_atlas() -> Result<()> {
    let dir = std::path::Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/atlases"));
    let mut atlases = 0;
    for entry in std::fs::read_dir(dir)? {
        let path = entry?.path();
        if path.extension().is_none_or(|e| e != "json") {
            continue;
        }
        let Ok(tree) = Tree::from_atlas_file(&path) else { continue };
        atlases += 1;
        for &i in &tree.busy_scan {
            assert_eq!(tree.insts[i as usize].kind, "Busy", "{}", path.display());
        }
        assert_eq!(tree.busy_scan.len(), tree.insts.iter().filter(|i| i.kind == "Busy").count());
        let mut states = Vec::new();
        for level in 4..=36u16 {
            for area in 1..=3u8 {
                for course in [0i16, 1, 5, 8, 10, 14, 15, 16] {
                    let mut s = crate::testutil::st([0.0, 0.0, 0.0], 0.0, level, area, 0);
                    s.course = course;
                    s.act = 1 + (level % 6) as u8;
                    states.push(s.clone());
                    let mut done = s.clone();
                    if (1..=15).contains(&course) {
                        done.course_stars[(course - 1) as usize] = 0x40;
                    }
                    done.coins = 100;
                    states.push(done);
                    let mut dialog = s.clone();
                    dialog.dialog = 17;
                    dialog.action = obrrt_core::layout::ACT_READING_NPC_DIALOG;
                    states.push(dialog);
                    let mut frozen = s.clone();
                    frozen.time_stop = 0x4a;
                    states.push(frozen);
                    let mut menu = s;
                    menu.act_select = true;
                    menu.menu_mode = 2;
                    menu.transition = 12;
                    states.push(menu);
                }
            }
        }
        let (mut busy, mut coins) = (0, 0);
        for s in &states {
            let lens_busy = tree.insts.iter().any(|i| i.obj.busy(s));
            let extra = (tree.config.root_busy && !matches!(objective_scattershot::objectives::busy::busy_kind(s), 0 | 7))
                || objective_scattershot::objectives::busy::is_pure_time_stop_cutscene(s)
                || s.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
            assert_eq!(tree.busy(s), lens_busy || extra, "{} busy", path.display());
            let all = tree.insts.iter().any(|i| i.obj.tracks_coins(s));
            assert_eq!(tree.tracks_coins(s), all, "{} tracks_coins", path.display());
            busy += tree.busy(s) as usize;
            coins += all as usize;
        }
        if path.file_name().is_some_and(|n| n == "star120_jp.json") {
            assert!(busy > 0 && coins > 0, "the probe states exercise both answers: busy={busy} coins={coins}");
        }
    }
    assert!(atlases >= 10, "atlases loaded: {atlases}");
    Ok(())
}
