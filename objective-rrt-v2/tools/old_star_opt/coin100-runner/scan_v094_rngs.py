#!/usr/bin/env python3
"""Scan all 65,114 SM64 RNG states for V094 RR:100c+S6 (exact 0f-lockstep on JP).

Early-exit pruning at rel=378 (Goomba check, ~76% pruned in 334f), rel=520, rel=1876.
Runs across N_WORKERS=2 (nice -n 10) and dumps passing RNGs (c==100 and c>=97) to v094_passing_rngs.json.
"""
import ctypes, json, multiprocessing as mp, pathlib, sys, time
ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT_JSON = ROOT / "tools/old_star_opt/coin100-runner/v094_passing_rngs.json"
WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

def sm64_rng_next(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        r = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        r = s1 ^ 0x8180
    return r & 0xFFFF

def build_cycle():
    cycle, seen, r = [], set(), 0
    while r not in seen:
        seen.add(r)
        cycle.append(r)
        r = sm64_rng_next(r)
    return cycle

def worker(args):
    wid, slice_items = args
    _, us_pads = jc.load_m64(str(jc.US_M64))
    _, jp93 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v093.m64"))
    gen_jp = SM64GameGenerator(open(WASM_JP, "rb").read())
    gj0 = gen_jp.create_game()
    for p in jp93:
        gj0.step_game(p)
    for i in range(42):
        gj0.step_game(us_pads[112958 + i])

    gj = gen_jp.create_game()
    sj = jc.FastState(gj, jc.JP)
    RNG_OFF = jc.JP["gRandomSeed16"]
    pad42 = us_pads[112958 + 42]
    pads_a = us_pads[112958 + 44 : 112958 + 379]
    pads_b = us_pads[112958 + 379 : 112958 + 522]
    pads_c = us_pads[112958 + 522 : 112958 + 1877]

    c100, c99, c98, c97 = [], [], [], []
    survived_378 = 0
    reached_house = 0
    t0 = time.time()
    for k, (idx, rseed) in enumerate(slice_items):
        gen_jp.copy_to(gj0, gj)
        sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + RNG_OFF).value = rseed
        gj.step_game(pad42)
        for p in pads_a:
            gj.step_game(p)
        sj.refresh_base()
        if sj.action == 0x10208B1 or sj.level != 15:
            continue
        survived_378 += 1
        for p in pads_b:
            gj.step_game(p)
        sj.refresh_base()
        if sj.level != 15 or sj.pos[1] < -3400 or sj.action == 0x10008A6:
            continue
        for p in pads_c:
            gj.step_game(p)
        sj.refresh_base()
        if sj.level == 15 and sj.pos[1] > 3500:
            reached_house += 1
            c = sj.coins
            if c >= 100 and sj.stars >= 91:
                c100.append([rseed, idx])
            elif c == 99:
                c99.append([rseed, idx])
            elif c == 98:
                c98.append([rseed, idx])
            elif c == 97:
                c97.append([rseed, idx])
        if (k + 1) % 5000 == 0 or k == len(slice_items) - 1:
            print(f"[w{wid} {time.time()-t0:5.1f}s] {k+1}/{len(slice_items)} | surv378={survived_378} house={reached_house} | c100={len(c100)} c99={len(c99)} c98={len(c98)} c97={len(c97)}", flush=True)
    return {
        "survived_378": survived_378,
        "reached_house": reached_house,
        "c100": c100, "c99": c99, "c98": c98, "c97": c97,
    }

def main():
    n_workers = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    cycle = build_cycle()
    print(f"Built SM64 RNG cycle: {len(cycle)} states; launching {n_workers} workers", flush=True)
    items = list(enumerate(cycle))
    chunks = [items[i::n_workers] for i in range(n_workers)]
    t0 = time.time()
    with mp.Pool(n_workers) as pool:
        parts = pool.map(worker, [(i, chunks[i]) for i in range(n_workers)])
    res = {
        "visit": "V094 RR:100c+S6",
        "us_rng": "0xf620",
        "verified_delta_vs_us": 25,
        "total_scanned": len(cycle),
        "survived_378": sum(p["survived_378"] for p in parts),
        "reached_house": sum(p["reached_house"] for p in parts),
        "c100": sorted(sum((p["c100"] for p in parts), []), key=lambda x: x[1]),
        "c99": sorted(sum((p["c99"] for p in parts), []), key=lambda x: x[1]),
        "c98": sorted(sum((p["c98"] for p in parts), []), key=lambda x: x[1]),
        "c97": sorted(sum((p["c97"] for p in parts), []), key=lambda x: x[1]),
    }
    res["c100_count"] = len(res["c100"])
    res["c99_count"] = len(res["c99"])
    res["c98_count"] = len(res["c98"])
    res["c97_count"] = len(res["c97"])
    OUT_JSON.write_text(json.dumps(res, indent=2))
    print(f"DONE in {time.time()-t0:.1f}s! surv378={res['survived_378']} house={res['reached_house']} c100={res['c100_count']} c99={res['c99_count']} c98={res['c98_count']} c97={res['c97_count']} -> {OUT_JSON}", flush=True)

if __name__ == "__main__":
    main()
