//! `cargo run --release --example save_bench -- <run.m64> [stride=128] [max_checkpoints=400]`
//!
//! Micro-benchmark of the save-state store on a real route (play an `.m64`
//! from power-on, snapshot every `stride` frames), measuring everything the
//! RAM-vs-FPS tradeoff of `docs/SAVESTATE_CELL_OPTIMIZATION.md` rests on:
//! - emulation speed (µs/frame, one thread) = the cost of ancestor replay;
//! - RSS per extra `SM64Game` instance;
//! - raw save-state size, and the packed size at diff block sizes 4096..64
//!   against the per-zone reference (`store.rs`), and against the previous
//!   checkpoint (parent delta);
//! - pack / unpack / `load_state` latency;
//! - the break-even replay length `k` where restoring a deeper ancestor and
//!   replaying beats holding a save.
//!
//! Use the ROM of the `.m64`'s version (`OSS_ROM` / `SM64_ROM`).

use std::collections::HashMap;
use std::time::Instant;

use anyhow::Result;
use obrrt_core::read_state;
use venturi::store::Packer;
use venturi::util::load_m64;

fn rss() -> u64 {
    std::fs::read_to_string("/proc/self/statm").ok().and_then(|t| t.split_whitespace().nth(1)?.parse::<u64>().ok()).map_or(0, |p| p * 4096)
}

/// XOR-diff of the blocks of `a` that differ from `b`, at `block` bytes, each
/// prefixed by its u32 index; then LZ4. Returns (diff bytes, lz4 bytes).
fn diff_size(a: &[u8], b: &[u8], block: usize, out: &mut Vec<u8>) -> (usize, usize) {
    out.clear();
    for (i, (x, y)) in a.chunks(block).zip(b.chunks(block)).enumerate() {
        if x != y {
            out.extend((i as u32).to_le_bytes());
            out.extend(x.iter().zip(y).map(|(p, q)| p ^ q));
        }
    }
    let z = lz4_flex::block::compress(out);
    (out.len(), z.len())
}

#[derive(Default)]
struct Acc {
    n: usize,
    diff: u64,
    lz4: u64,
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let m64 = args.get(1).expect("usage: save_bench <run.m64> [stride] [max_checkpoints]");
    let stride: usize = args.get(2).map_or(Ok(128), |s| s.parse())?;
    let max_ck: usize = args.get(3).map_or(Ok(400), |s| s.parse())?;
    let ggen = obrrt_core::version::generator_from_bytes(venturi::run::rom()?)?;
    let pads = load_m64(m64)?;
    println!("version {} | {} frames | stride {stride}", obrrt_core::version::current(), pads.len());

    // RSS per game instance.
    let r0 = rss();
    let mut extra = Vec::new();
    for _ in 0..4 {
        let mut g = ggen.create_game()?;
        for &p in pads.iter().take(400) {
            g.step_game(p)?;
        }
        extra.push(g);
    }
    let per_game = (rss() - r0) / 4;
    drop(extra);
    println!("RSS per SM64Game instance (after 400 frames): {:.1} MB", per_game as f64 / 1048576.0);

    // Pure emulation speed (one thread), and checkpoint states.
    let mut game = ggen.create_game()?;
    let t = Instant::now();
    let mut states = Vec::new();
    let mut zones = Vec::new();
    let mut step_ns = 0u128;
    for (f, &p) in pads.iter().enumerate() {
        let t1 = Instant::now();
        game.step_game(p)?;
        step_ns += t1.elapsed().as_nanos();
        if (f + 1) % stride == 0 && states.len() < max_ck {
            let st = read_state(&game, f as u32 + 1, false);
            states.push(game.save_state());
            zones.push(st.level as u32 * 256 + st.area as u32);
        }
        if states.len() >= max_ck {
            break;
        }
    }
    let played = (states.len() * stride).min(pads.len()).max(1);
    let us_per_frame = step_ns as f64 / 1000.0 / played as f64;
    println!("emulation: {:.1} µs/frame ({:.0} fps/thread) over {} frames ({:.1}s wall incl. snapshots)", us_per_frame, 1e6 / us_per_frame, played, t.elapsed().as_secs_f64());
    let raw = states[0].as_bytes().len();
    println!("raw save state: {} bytes ({:.2} MB), {} checkpoints, {} zones", raw, raw as f64 / 1048576.0, states.len(), zones.iter().collect::<std::collections::HashSet<_>>().len());

    // Packed size by block size vs zone reference, and vs the previous checkpoint.
    let mut refs: HashMap<u32, usize> = HashMap::new();
    let blocks = [4096usize, 2048, 1024, 512, 256, 128, 64];
    let mut zr: Vec<Acc> = blocks.iter().map(|_| Acc::default()).collect();
    let mut pd: Vec<Acc> = blocks.iter().map(|_| Acc::default()).collect();
    let mut dense = Acc::default();
    let mut buf = Vec::new();
    for i in 0..states.len() {
        let r = *refs.entry(zones[i]).or_insert(i);
        if r == i {
            continue; // the reference itself
        }
        let (a, b) = (states[i].as_bytes(), states[r].as_bytes());
        for (j, &bl) in blocks.iter().enumerate() {
            let (d, z) = diff_size(a, b, bl, &mut buf);
            zr[j].n += 1;
            zr[j].diff += d as u64;
            zr[j].lz4 += z as u64;
        }
        // Dense XOR of the whole state, then LZ4 (no block selection).
        let x: Vec<u8> = a.iter().zip(b).map(|(p, q)| p ^ q).collect();
        dense.n += 1;
        dense.lz4 += lz4_flex::block::compress(&x).len() as u64;
        if i > 0 && zones[i - 1] == zones[i] {
            let p = states[i - 1].as_bytes();
            for (j, &bl) in blocks.iter().enumerate() {
                let (d, z) = diff_size(a, p, bl, &mut buf);
                pd[j].n += 1;
                pd[j].diff += d as u64;
                pd[j].lz4 += z as u64;
            }
        }
    }
    println!("\nblock | vs zone ref: diff KB -> lz4 KB (n) | vs previous checkpoint ({stride}f earlier, same zone): diff KB -> lz4 KB (n)");
    for (j, &bl) in blocks.iter().enumerate() {
        let f = |a: &Acc| if a.n == 0 { (0.0, 0.0) } else { (a.diff as f64 / a.n as f64 / 1024.0, a.lz4 as f64 / a.n as f64 / 1024.0) };
        let (zd, zz) = f(&zr[j]);
        let (pdd, pz) = f(&pd[j]);
        println!("{bl:5} | {zd:8.1} -> {zz:7.1} ({:3}) | {pdd:8.1} -> {pz:7.1} ({:3})", zr[j].n, pd[j].n);
    }
    println!("dense | xor+lz4 vs zone ref: {:.1} KB", dense.lz4 as f64 / dense.n.max(1) as f64 / 1024.0);

    // Pack / unpack / load latency with the real Packer.
    let packer = Packer::new(&states[0], zones[0]);
    let t = Instant::now();
    let packed: Vec<Box<[u8]>> = states.iter().zip(&zones).map(|(s, &z)| packer.pack(s, z)).collect();
    let pack_us = t.elapsed().as_secs_f64() * 1e6 / states.len() as f64;
    let total: usize = packed.iter().map(|p| p.len()).sum();
    let t = Instant::now();
    let mut unpacked = Vec::with_capacity(8);
    for p in &packed {
        unpacked.push(packer.unpack(p)?);
        if unpacked.len() == 8 {
            unpacked.clear();
        }
    }
    let unpack_us = t.elapsed().as_secs_f64() * 1e6 / packed.len() as f64;
    let s = packer.unpack(&packed[packed.len() / 2])?;
    let t = Instant::now();
    for _ in 0..50 {
        game.load_state(&s)?;
    }
    let load_us = t.elapsed().as_secs_f64() * 1e6 / 50.0;
    // Bit-exact round trip on every checkpoint.
    let exact = packed.iter().zip(&states).all(|(p, s)| packer.unpack(p).map(|u| u.as_bytes() == s.as_bytes()).unwrap_or(false));
    let (nref, ref_bytes) = packer.references();
    println!(
        "\nPacker (4 KB pages, LZ4): {:.1} KB/save avg ({} saves, {} refs = {:.1} MB) | pack {:.0} µs | unpack {:.0} µs | load_state {:.0} µs | round-trip exact: {exact}",
        total as f64 / packed.len() as f64 / 1024.0,
        packed.len(),
        nref,
        ref_bytes as f64 / 1048576.0,
        pack_us,
        unpack_us,
        load_us
    );
    let restore_us = unpack_us + load_us;
    println!(
        "restore from a save = {:.0} µs = {:.1} frames of replay; replaying k frames costs k x {:.1} µs\n  => a save is worth holding only where the nearest retained ancestor is > {:.0} frames back (per restore)",
        restore_us,
        restore_us / us_per_frame,
        us_per_frame,
        restore_us / us_per_frame
    );

    // The allocation-free paths: incremental `with_unpacked` restores (in a
    // shuffled order, as selection does) and `pack_game` from a live game.
    let mut order: Vec<usize> = (0..packed.len()).collect();
    let mut x = 0x9E37_79B9u64;
    for i in (1..order.len()).rev() {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        order.swap(i, (x % (i as u64 + 1)) as usize);
    }
    let t = Instant::now();
    for &i in &order {
        packer.restore_into(&mut game, &packed[i])?;
    }
    let inc_us = t.elapsed().as_secs_f64() * 1e6 / order.len() as f64;
    let mut exact_inc = true;
    for &i in &order {
        packer.restore_into(&mut game, &packed[i])?;
        exact_inc &= game.save_state().as_bytes() == states[i].as_bytes();
        // Step 2 live frames between restores to stress-test DirtyWindow reversion!
        let _ = game.step_game(sm64_binds::GamePad::new(0, 60, 60));
        let _ = game.step_game(sm64_binds::GamePad::new(0, -60, 60));
    }
    // Same-zone burst benchmark (simulating within-stage search restores):
    let mut by_zone: Vec<usize> = (0..packed.len()).collect();
    by_zone.sort_by_key(|&i| zones[i]);
    let t = Instant::now();
    for &i in &by_zone {
        packer.restore_into(&mut game, &packed[i])?;
        let _ = game.step_game(sm64_binds::GamePad::default());
    }
    let same_zone_us = t.elapsed().as_secs_f64() * 1e6 / by_zone.len() as f64 - us_per_frame;
    // Verify bit-exactness on same-zone burst after stepping!
    for &i in &by_zone {
        packer.restore_into(&mut game, &packed[i])?;
        exact_inc &= game.save_state().as_bytes() == states[i].as_bytes();
        let _ = game.step_game(sm64_binds::GamePad::new(0, 80, 0));
    }
    println!("same-zone restore_into (with 1f step between): {:.0} µs ({:.1}f replay) | bit-exact after stepping: {exact_inc}", same_zone_us, same_zone_us / us_per_frame);
    let mut g2 = ggen.create_game()?;
    let (mut pg_us, mut pg_ok, mut n) = (0.0, true, 0);
    for (f, &p) in pads.iter().enumerate().take(played) {
        g2.step_game(p)?;
        if (f + 1) % (stride * 8) == 0 {
            let st = read_state(&g2, f as u32 + 1, false);
            let z = st.level as u32 * 256 + st.area as u32;
            let t = Instant::now();
            let a = packer.pack_game(&g2, z);
            pg_us += t.elapsed().as_secs_f64() * 1e6;
            n += 1;
            pg_ok &= a == packer.pack(&g2.save_state(), z);
        }
    }
    let t = Instant::now();
    for _ in 0..20 {
        let _ = packer.pack(&g2.save_state(), 0x0601);
    }
    let old_pack_us = t.elapsed().as_secs_f64() * 1e6 / 20.0;
    println!(
        "\nallocation-free: restore_into (load ref + write pages) {:.0} µs = {:.1}x faster ({:.1} frames of replay) | exact: {exact_inc}\n                 pack_game {:.0} µs vs pack(save_state()) {:.0} µs | identical bytes: {pg_ok} ({n} checks)",
        inc_us,
        restore_us / inc_us,
        inc_us / us_per_frame,
        pg_us / n.max(1) as f64,
        old_pack_us
    );

    // Cold pool options: zstd on the raw page diffs (zone ref and parent delta),
    // and a disk spill (write all packed saves, read them back at random).
    let mut raw_zr = Vec::new();
    let mut raw_pd = Vec::new();
    let mut seen_zone: HashMap<u32, usize> = HashMap::new();
    for i in 0..states.len() {
        let r = *seen_zone.entry(zones[i]).or_insert(i);
        if r != i && raw_zr.len() < 120 {
            let mut d = Vec::new();
            diff_size(states[i].as_bytes(), states[r].as_bytes(), 4096, &mut d);
            raw_zr.push(d);
        }
        if i > 0 && zones[i - 1] == zones[i] && raw_pd.len() < 120 {
            let mut d = Vec::new();
            diff_size(states[i].as_bytes(), states[i - 1].as_bytes(), 4096, &mut d);
            raw_pd.push(d);
        }
    }
    for (name, set) in [("zone-ref", &raw_zr), ("parent-delta", &raw_pd)] {
        let raw: usize = set.iter().map(|d| d.len()).sum();
        let t = Instant::now();
        let l: usize = set.iter().map(|d| lz4_flex::block::compress(d).len()).sum();
        let lz_us = t.elapsed().as_secs_f64() * 1e6 / set.len() as f64;
        for lvl in [1, 3, 9] {
            let t = Instant::now();
            let zs: Vec<Vec<u8>> = set.iter().map(|d| zstd::bulk::compress(d, lvl).unwrap()).collect();
            let c_us = t.elapsed().as_secs_f64() * 1e6 / set.len() as f64;
            let t = Instant::now();
            for (z, d) in zs.iter().zip(set.iter()) {
                let _ = zstd::bulk::decompress(z, d.len()).unwrap();
            }
            let d_us = t.elapsed().as_secs_f64() * 1e6 / set.len() as f64;
            let zb: usize = zs.iter().map(|z| z.len()).sum();
            println!(
                "{name:12} n={:3}: raw {:6.1} KB | lz4 {:5.1} KB ({lz_us:4.0} µs) | zstd-{lvl} {:5.1} KB ({:.2}x smaller than lz4), compress {c_us:5.0} µs, decompress {d_us:4.0} µs",
                set.len(),
                raw as f64 / set.len() as f64 / 1024.0,
                l as f64 / set.len() as f64 / 1024.0,
                zb as f64 / set.len() as f64 / 1024.0,
                l as f64 / zb.max(1) as f64
            );
        }
    }
    let spill = std::env::temp_dir().join(format!("save_bench_spill_{}.bin", std::process::id()));
    {
        use std::io::Write;
        let t = Instant::now();
        let mut f = std::io::BufWriter::new(std::fs::File::create(&spill)?);
        for p in &packed {
            f.write_all(p)?;
        }
        f.into_inner()?.sync_all()?;
        let w = t.elapsed().as_secs_f64();
        let mut offs = Vec::with_capacity(packed.len());
        let mut o = 0u64;
        for p in &packed {
            offs.push((o, p.len()));
            o += p.len() as u64;
        }
        use std::os::unix::fs::FileExt;
        let f = std::fs::File::open(&spill)?;
        let mut buf = vec![0u8; 1 << 21];
        let t = Instant::now();
        for &i in &order {
            let (o, l) = offs[i];
            f.read_exact_at(&mut buf[..l], o)?;
        }
        let r_us = t.elapsed().as_secs_f64() * 1e6 / order.len() as f64;
        println!(
            "disk spill: wrote {:.1} MB + fsync in {:.0} ms ({:.0} MB/s) | random read of one packed save (page cache) {:.0} µs = {:.1} frames of replay",
            o as f64 / 1048576.0,
            w * 1e3,
            o as f64 / 1048576.0 / w,
            r_us,
            r_us / us_per_frame
        );
    }
    let _ = std::fs::remove_file(&spill);
    Ok(())
}
