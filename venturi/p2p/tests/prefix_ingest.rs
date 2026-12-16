//! Prefix-skipping ingest (`bridge::ingest_pads`) keeps the same cells, at the
//! same frames, as playing the whole replay from power-on (`Search::seed`).
//!
//! Needs the ROM (`OSS_ROM`, else `sm64-AI-binds/baserom.us.z64`), so it is
//! ignored by default:
//!
//! ```sh
//! RAYON_NUM_THREADS=1 cargo test --release -p venturi-p2p --test prefix_ingest -- --ignored --nocapture
//! ```
//!
//! `P2P_REPLAYS=<dir>` adds cases from `.m64` files there (`fast16_5star.m64`
//! extended by `fast16_key1_raw.m64`, and `fast16_p1.m64` then the first 12k
//! frames of `best_16star_venturi.m64`), if present.

use std::time::Instant;

use venturi::config::Config;
use venturi::objective::Tree;
use venturi::search::Search;
use venturi_p2p::bridge::{ingest_pads, shared_prefix};
use obrrt_core::noise::Variant;
use obrrt_core::util::skip_menu_pads;
use sm64_binds::{GamePad, SM64GameGenerator};

const ATLAS: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../engine/atlases/bob_rush.json");

fn search(games: &SM64GameGenerator) -> Search {
    let tree = Tree::load(&std::fs::read_to_string(ATLAS).unwrap()).unwrap();
    Search::new(games, tree, Config::new(Variant::named("pink").unwrap()), 1).unwrap()
}

/// Every cell's key and frames, in index order.
fn cells(s: &Search) -> Vec<(Vec<venturi::archive::Entry>, u32)> {
    s.archive.cells.iter().map(|c| (c.key.to_vec(), c.frames)).collect()
}

/// After the menu skip, `n` frames of held stick directions and A/B presses
/// from an LCG seeded with `seed`.
fn wander(seed: u64, n: usize) -> Vec<GamePad> {
    let mut x = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
    let mut pad = GamePad::default();
    (0..n)
        .map(|i| {
            if i % 20 == 0 {
                x = x.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
                let b = [0u16, 0x8000, 0x4000, 0][(x >> 60) as usize & 3];
                pad = GamePad::new(b, (x >> 24) as i8, (x >> 40) as i8);
            }
            pad
        })
        .collect()
}

/// Seeds `first`, then plays `second` both ways and checks the archives match.
fn case(games: &SM64GameGenerator, name: &str, first: &[GamePad], second: &[GamePad]) {
    let mut full = search(games);
    full.seed(first.to_vec()).unwrap();
    let t = Instant::now();
    let full_changed = full.seed(second.to_vec()).unwrap();
    let full_t = t.elapsed();

    let mut skip = search(games);
    skip.seed(first.to_vec()).unwrap();
    skip.archive.keep_kids();
    let (cell, len) = shared_prefix(&skip.archive, second);
    let t = Instant::now();
    let (changed, frames, skipped) = ingest_pads(&mut skip, second.to_vec()).unwrap();
    let skip_t = t.elapsed();

    let (a, b) = (cells(&full), cells(&skip));
    println!(
        "{name}: replay {} frames, shared prefix {len} (cell {cell} of {}), emulated {frames} ({} saved, {:.0}%), {:.0?} vs {:.0?} | cells {} vs {}, changed {full_changed} vs {changed}",
        second.len(),
        a.len(),
        second.len() as u64 - frames,
        100.0 * (second.len() as u64 - frames) as f64 / second.len() as f64,
        full_t,
        skip_t,
        a.len(),
        b.len(),
    );
    assert_eq!(skipped, len);
    assert_eq!(a.len(), b.len(), "{name}: cell counts differ");
    for (i, (x, y)) in a.iter().zip(&b).enumerate() {
        assert_eq!(x, y, "{name}: cell {i} differs");
    }
    assert_eq!(full_changed, changed, "{name}: changed counts differ");
}

#[test]
#[ignore = "needs the ROM"]
fn prefix_ingest_matches_a_full_seed() {
    let games = obrrt_core::version::generator_from_bytes(venturi::run::rom().unwrap()).unwrap();
    let menu = skip_menu_pads();
    let a: Vec<GamePad> = menu.iter().copied().chain(wander(1, 3000)).collect();
    let b: Vec<GamePad> = menu.iter().copied().chain(wander(2, 3000)).collect();

    // An extension of what we have.
    case(&games, "extension", &a[..menu.len() + 2000], &a);
    // A branch partway through: our first 1500 wandering frames, then another wander.
    let branch: Vec<GamePad> = a[..menu.len() + 1500].iter().copied().chain(wander(3, 1500)).collect();
    case(&games, "branch", &a, &branch);
    // Only the menu skip in common.
    case(&games, "menu only", &a, &b);
    // Nothing new: a prefix of what we have (nothing emulated).
    case(&games, "prefix", &a, &a[..menu.len() + 1000]);

    if let Ok(dir) = std::env::var("P2P_REPLAYS") {
        let m64 = |f: &str| venturi::util::load_m64(&format!("{dir}/{f}")).ok();
        if let (Some(x), Some(y)) = (m64("fast16_5star.m64"), m64("fast16_key1_raw.m64")) {
            case(&games, "fast16_5star -> fast16_key1_raw", &x, &y);
        }
        if let (Some(x), Some(y)) = (m64("fast16_p1.m64"), m64("best_16star_venturi.m64")) {
            case(&games, "fast16_p1 -> best_16star_venturi[..12000]", &x, &y[..12000.min(y.len())]);
        }
    }
}
