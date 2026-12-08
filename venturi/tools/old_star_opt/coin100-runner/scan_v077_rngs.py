#!/usr/bin/env python3
"""Full 65,114-state SM64 RNG cycle scan for V077 THI:100c+S3 (r=43..1107).

Uses 2 worker processes (budget: 2T, nice -n 10).
Early-aborts at r=166 (c < 5) and r=185 (c < 10) to finish all 65,114 states in ~2-3 min.
Saves all r=1107 passing seeds with c >= 50 (plus exact step distance from Frame-0 0x74e7).
"""
import ctypes, json, math, multiprocessing as mp, pathlib, struct, sys, time
ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
REP_JSON = ROOT / "tools/jp_port/repairs/077_THI_s100c.json"
REP_BIN = ROOT / "tools/jp_port/repairs/077_THI_s100c.bin"
OUT_JSON = ROOT / "tools/old_star_opt/coin100-runner/v077_passing_rngs.json"

def next_rng(x):
    if x == 0x560a: x = 0
    s0 = (x << 8) & 0xFFFF
    s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        x = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        x = s1 ^ 0x8180
    return x & 0xFFFF

def build_cycle():
    idx = {}; rev = []
    cur = 0
    for i in range(65536):
        if cur in idx: break
        idx[cur] = i; rev.append(cur)
        cur = next_rng(cur)
    return idx, rev

def worker(args):
    wid, seeds = args
    d = json.load(open(REP_JSON))
    inps = d["us_inputs"]
    gen = SM64GameGenerator(open(WASM_JP, "rb").read())
    g = gen.create_game()
    raw = open(REP_BIN, "rb").read()
    ctypes.memmove(jc._base_ptr(g), raw, len(raw))
    for r in range(43):
        g.step_game(GamePad(*inps[r]))
    s43 = jc.dump_mutable(gen, g)
    b = jc._base_ptr(g); m = jc.JP["gMarioStates"]
    rng_addr = b + jc.JP["gRandomSeed16"]
    coin_off = m + jc.MARIO_numCoins
    act_off = m + 0x0c

    seq_a = [GamePad(*p) for p in inps[43:167]]   # 124f -> Goomba #1 (r=165)
    seq_b = [GamePad(*p) for p in inps[167:186]]  # 19f  -> Goombas #2,3 (r=182,183)
    seq_c = [GamePad(*p) for p in inps[186:500]]  # 314f -> Shell mount check
    seq_d = [GamePad(*p) for p in inps[500:1107]] # 607f -> Koopa DIALOG 9 trigger

    hits = []
    n_a, n_b, n_c = 0, 0, 0
    t0 = time.time()
    for k, rv in enumerate(seeds):
        jc.restore_mutable(gen, g, s43)
        ctypes.memmove(rng_addr, struct.pack("<H", rv), 2)
        for p in seq_a: g.step_game(p)
        if jc.read_i16(b, coin_off) < 5:
            continue
        n_a += 1
        for p in seq_b: g.step_game(p)
        c185 = jc.read_i16(b, coin_off)
        if c185 < 10:
            continue
        n_b += 1
        for p in seq_c: g.step_game(p)
        if jc.read_u32(b, act_off) != 0x20810446:
            continue
        n_c += 1
        for p in seq_d: g.step_game(p)
        if jc.read_u32(b, act_off) == 0x20001306:
            c1106 = jc.read_i16(b, coin_off)
            if c1106 >= 50:
                hits.append((rv, c185, c1106))
        if (k + 1) % 5000 == 0:
            dt = time.time() - t0
            print(f"[w{wid}] {k+1}/{len(seeds)} ({(k+1)/dt:.0f}/s) pass166={n_a} pass185={n_b} pass500={n_c} hits(c>=50)={len(hits)}", flush=True)
    return hits, n_a, n_b, n_c

def main():
    idx, rev = build_cycle()
    cyc = len(rev)
    mid = cyc // 2
    t0 = time.time()
    print(f"Scanning all {cyc} SM64 RNG states on 2 workers...", flush=True)
    with mp.Pool(2) as pool:
        res = pool.map(worker, [(0, rev[:mid]), (1, rev[mid:])])
    all_hits = res[0][0] + res[1][0]
    n_a = res[0][1] + res[1][1]
    n_b = res[0][2] + res[1][2]
    n_c = res[0][3] + res[1][3]
    # Compute forward distance from Frame-0 bin-equiv seed 0x74e7 (and also 0xa125, 0xdf6e)
    base_idx = idx[0x74e7]
    enriched = []
    for rv, c185, c1106 in all_hits:
        dist = (idx[rv] - base_idx) % cyc
        enriched.append({"rng": f"{rv:#06x}", "rng_int": rv, "c185": c185, "c1106": c1106, "dist_from_0x74e7": dist})
    enriched.sort(key=lambda x: (-x["c1106"], x["dist_from_0x74e7"]))
    dt = time.time() - t0
    from collections import Counter
    hist = sorted(Counter(x["c1106"] for x in enriched).items(), reverse=True)
    out = {
        "total_states": cyc,
        "elapsed_s": round(dt, 1),
        "pass_r166_c5": n_a,
        "pass_r185_c10": n_b,
        "pass_r500_shell": n_c,
        "hits_c50plus": len(enriched),
        "coin_hist": hist,
        "top_by_coins": enriched[:50],
        "closest_c58plus": sorted([x for x in enriched if x["c1106"] >= 58], key=lambda x: x["dist_from_0x74e7"])[:30],
        "closest_c55plus": sorted([x for x in enriched if x["c1106"] >= 55], key=lambda x: x["dist_from_0x74e7"])[:30],
        "all_c55plus": [x for x in enriched if x["c1106"] >= 55],
    }
    json.dump(out, open(OUT_JSON, "w"), indent=2)
    print(f"DONE in {dt:.1f}s! pass166={n_a} pass185={n_b} pass500={n_c} hits(c>=50)={len(enriched)}", flush=True)
    print("Coin hist:", hist[:20], flush=True)
    print("Top 10 by coins:", [(x["rng"], x["c1106"], x["dist_from_0x74e7"]) for x in enriched[:10]], flush=True)
    print("Closest c>=58:", [(x["rng"], x["c1106"], x["dist_from_0x74e7"]) for x in out["closest_c58plus"][:10]], flush=True)
    print("Closest c>=55:", [(x["rng"], x["c1106"], x["dist_from_0x74e7"]) for x in out["closest_c55plus"][:10]], flush=True)

if __name__ == "__main__":
    main()
