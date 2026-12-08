#!/usr/bin/env python3
"""Scan ALL 65,114 SM64 RNG states for V041 HMC:100c+S2 (nudge1294, dgt-independent!)
Uses exact rel=35 snapshot (0 RNG calls in rel=0..35!) + early-exit coin funnel:
  - Stage 1 (rel=35..85):   require c == 3 (necessary for 100c; US=3, ~17.5% pass)
  - Stage 2 (rel=85..520):  require c >= 13 (necessary for 99c/100c if rel=85==3; US=14)
  - Stage 3 (rel=520..1260): require c >= 66 (US=67)
  - Stage 4 (rel=1260..1940): require c >= 84 (US=85)
  - Stage 5 (rel=1940..2369): collect all c >= 99 and c == 100 with rc == 8!
Also records exact distance k from JP entry rng=0xda85 (and US entry rng=0x6c64),
and dumps tools/old_star_opt/scout-2/v041_passing_rngs.json for @gpu-matrix!
"""
import ctypes
import json
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def wu16(b, a, v):
    ctypes.c_uint16.from_address(b + a).value = v & 0xFFFF


def next_rng(r):
    if r == 0x560A:
        r = 0
    s0 = (((r & 0xFF) << 8) ^ r) & 0xFFFF
    r = (((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)) & 0xFFFF
    s0 = (((s0 & 0xFF) << 1) ^ r) & 0xFFFF
    s1 = ((s0 >> 1) ^ 0xFF80) & 0xFFFF
    if (s0 & 1) == 0:
        r = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        r = s1 ^ 0x8180
    return r & 0xFFFF


def build_cycle():
    cyc = []
    idx = {}
    r = 0x0000
    for k in range(65114):
        idx[r] = k
        cyc.append(r)
        r = next_rng(r)
    return cyc, idx


def main():
    t_start = time.time()
    cyc, idx = build_cycle()
    jp_idx = idx[0xDA85]
    us_idx = idx[0x6C64]

    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, s5_pads = C.load_m64(os.path.join(ROOT, "tools/old_star_opt/scout-5/v041_93c_8rc_seed.m64"))
    tail = list(s5_pads[75513:]) + [GamePad(0, 0, 0)] * 16  # rel=0..2370

    g = jp_gen.create_game()
    s = C.FastState(g, C.JP)
    for p in s5_pads[:75513]:
        g.step_game(p)
    for p in tail[:35]:
        g.step_game(p)
    assert s.rng == 0xDA85, f"Expected 0xda85 at rel=35, got {hex(s.rng)}"

    total = g.memory.data_len(g.store)
    base = int(ctypes.cast(g.memory.data_ptr(g.store), ctypes.c_void_p).value)
    ro = g.read_only
    m35 = ctypes.string_at(base, total)
    stk35 = m35[: ro.start]

    # Build tight dirty-page list for Stage 1 (rel=35..85) AND full dirty-page list (rel=35..2370)
    # over 16 diverse RNG seeds, padded by +/-2 pages for 100% trap safety!
    dirty85 = set()
    dirty_full = set()
    sample_seeds = [0xDA85, 0x6C64] + [cyc[(k * 4001) % 65114] for k in range(14)]
    for seed in sample_seeds:
        ctypes.memmove(base, stk35, len(stk35))
        ctypes.memmove(base + ro.stop, m35[ro.stop:], total - ro.stop)
        wu16(base, C.JP["gRandomSeed16"], seed)
        for p in tail[35:85]:
            g.step_game(p)
        m_a = ctypes.string_at(base, total)
        for pg in range(ro.stop, total, 4096):
            if m35[pg : pg + 4096] != m_a[pg : pg + 4096]:
                for d in (-2, -1, 0, 1, 2):
                    q = pg + d * 4096
                    if ro.stop <= q < total:
                        dirty85.add(q)
        for p in tail[85:]:
            g.step_game(p)
        m_b = ctypes.string_at(base, total)
        for pg in range(ro.stop, total, 4096):
            if m35[pg : pg + 4096] != m_b[pg : pg + 4096]:
                for d in (-2, -1, 0, 1, 2):
                    q = pg + d * 4096
                    if ro.stop <= q < total:
                        dirty_full.add(q)

    def coalesce(pages):
        out = []
        for pg in sorted(pages):
            end = min(total, pg + 4096)
            if out and out[-1][0] + len(out[-1][1]) == pg:
                out[-1] = (out[-1][0], m35[out[-1][0] : end])
            else:
                out.append((pg, m35[pg:end]))
        return out

    chunks85 = coalesce(dirty85)
    chunks_full = coalesce(dirty_full)
    print(
        f"Dirty chunks: stage1={len(chunks85)} ({sum(len(c[1]) for c in chunks85)//1024} KB), "
        f"full={len(chunks_full)} ({sum(len(c[1]) for c in chunks_full)//1024} KB)",
        flush=True,
    )

    # Sanity check us_rng=0x6c64 with chunks_full!
    ctypes.memmove(base, stk35, len(stk35))
    for pg, dat in chunks_full:
        ctypes.memmove(base + pg, dat, len(dat))
    wu16(base, C.JP["gRandomSeed16"], 0x6C64)
    for p in tail[35:]:
        g.step_game(p)
    print(f"Sanity us_rng=0x6c64 from rel=35: c={s.coins} rc={s.red_coins}", flush=True)
    assert s.coins == 100 and s.red_coins == 8

    # Scan ALL 65,114 RNG states starting at jp_idx (so smallest k ahead of 0xda85 comes first)!
    hits_100 = []
    hits_99 = []
    hits_98 = []
    p85 = p520 = p1260 = p1940 = 0
    last_deep = True  # whether last trial went past rel=85

    t_scan = time.time()
    out_json = os.path.join(WORK, "v041_passing_rngs.json")

    def restore(deep):
        ctypes.memmove(base, stk35, len(stk35))
        for pg, dat in (chunks_full if deep else chunks85):
            ctypes.memmove(base + pg, dat, len(dat))

    for k in range(65114):
        seed = cyc[(jp_idx + k) % 65114]
        restore(last_deep)
        last_deep = False
        wu16(base, C.JP["gRandomSeed16"], seed)
        for p in tail[35:85]:
            g.step_game(p)
        if s.coins == 3:
            p85 += 1
            last_deep = True
            for p in tail[85:520]:
                g.step_game(p)
            if s.coins >= 13:
                p520 += 1
                for p in tail[520:1260]:
                    g.step_game(p)
                if s.coins >= 66:
                    p1260 += 1
                    for p in tail[1260:1940]:
                        g.step_game(p)
                    if s.coins >= 84:
                        p1940 += 1
                        for p in tail[1940:]:
                            g.step_game(p)
                        if s.red_coins == 8:
                            rec = {"rng": f"0x{seed:04x}", "rng_u16": seed, "k_from_jp": k, "cyc_idx": idx[seed], "coins": int(s.coins)}
                            if s.coins >= 100:
                                hits_100.append(rec)
                                print(f"  [100c HIT #{len(hits_100)}!!] k={k:5d} rng=0x{seed:04x} c={s.coins}", flush=True)
                            elif s.coins == 99:
                                hits_99.append(rec)
                            elif s.coins == 98:
                                hits_98.append(rec)

        if (k + 1) % 5000 == 0 or k == 65113:
            dt = time.time() - t_scan
            rate = (k + 1) / dt
            eta = (65114 - k - 1) / rate
            print(
                f"  [{k+1:5d}/65114] {dt:5.1f}s ({rate:5.0f}/s, ETA {eta:4.0f}s) | "
                f"funnel: p85={p85} p520={p520} p1260={p1260} p1940={p1940} | "
                f"100c={len(hits_100)} 99c={len(hits_99)} 98c={len(hits_98)}",
                flush=True,
            )
            json.dump(
                {
                    "scanned": k + 1,
                    "jp_entry_rng": "0xda85",
                    "us_entry_rng": "0x6c64",
                    "funnel": {"p85_eq3": p85, "p520_ge13": p520, "p1260_ge66": p1260, "p1940_ge84": p1940},
                    "hits_100c": hits_100,
                    "hits_99c": hits_99,
                    "hits_98c": hits_98,
                },
                open(out_json, "w"),
                indent=2,
            )

    print(f"\nDONE in {time.time()-t_start:.1f}s! Saved {out_json}", flush=True)


if __name__ == "__main__":
    main()
