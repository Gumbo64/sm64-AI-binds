#!/usr/bin/env python3
"""Use w23's clean ACT_IDLE state before Star 4 (with v002_fast_seed's -9f L6A1->L5A2 entry AND w23's own 10/10 GT L6A1->L5A2 entry!)
Sweep w=0..45 neutral wait + w_act=0..8 on V003 act select -> test v3s1[7334:] + w23[7122:]!"""
import struct, sys
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def rng_next(x):
    if x == 0x560a: x = 0
    s0 = (x & 0xff) << 8; s0 ^= x
    x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ x; s1 = (s0 >> 1) ^ 0xff80
    return ((0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xffff

_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_IDX[_x] = _i; _x = rng_next(_x)
def rdist(a, b): return (_RNG_IDX[b] - _RNG_IDX[a]) % 65114

def sweep_base(name, hdr, prefix_to_idle, walk_pads, us_l6_l5, tails, gen, g, s):
    g_base = gen.create_game(); s_base = jc.FastState(g_base, jc.JP)
    for p in prefix_to_idle: g_base.step_game(p)
    sn_idle = jc.dump_mutable(gen, g_base)
    print(f"\n=== Base [{name}] len={len(prefix_to_idle)} ts={s_base.time_stop} act=0x{s_base.action:08x} pos=({s_base.pos[0]:.1f},{s_base.pos[2]:.1f}) rng=0x{s_base.rng:04x} ===", flush=True)

    hits = []
    seen = set()
    for w in range(0, 48):
        jc.restore_mutable(gen, g, sn_idle)
        v2_tail = []
        for _ in range(w):
            p = make_pad(0, 0, 0); v2_tail.append(p); g.step_game(p)
        for p in walk_pads:
            v2_tail.append(p); g.step_game(p)
            if s.stars == 4: break
        if s.stars != 4:
            for _ in range(10):
                p = make_pad(0, -118, 47); v2_tail.append(p); g.step_game(p)
                if s.stars == 4: break
        if s.stars != 4: continue
        for t_ex in range(140):
            p = make_pad(0x8000 if t_ex % 2 == 0 else 0, 0, 0)
            v2_tail.append(p); g.step_game(p)
            if s.stars == 4 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                break
        if not (s.stars == 4 and s.course_stars[3] == 0x45 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1):
            continue
        v2_dur = len(prefix_to_idle) + len(v2_tail) - 4171
        sn_l6 = jc.dump_mutable(gen, g)

        for w_act in range(0, 8):
            jc.restore_mutable(gen, g, sn_l6)
            l6_pads = []
            ok_l5 = False
            for idx, p in enumerate(us_l6_l5):
                if w_act > 0 and idx == 267:
                    for _ in range(w_act):
                        np = make_pad(0, 0, 0); l6_pads.append(np); g.step_game(np)
                l6_pads.append(p); g.step_game(p)
                if s.level == 5 and s.area == 1: ok_l5 = True; break
            if not ok_l5:
                for t_ex in range(12):
                    np = make_pad(0x8000 if t_ex % 2 == 0 else 0, 0, 0)
                    l6_pads.append(np); g.step_game(np)
                    if s.level == 5 and s.area == 1: ok_l5 = True; break
            if not ok_l5: continue
            key = (s.rng, s.gt % 64)
            if key in seen: continue
            seen.add(key)
            sn_l5 = jc.dump_mutable(gen, g)
            l5_rng = s.rng
            for tname, tpads in tails:
                jc.restore_mutable(gen, g, sn_l5)
                cleared = False; used = 0
                for idx, p in enumerate(tpads):
                    g.step_game(p); used = idx + 1
                    if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                        cleared = True; break
                if cleared:
                    v3_dur = len(l6_pads) + used
                    comb = v2_dur + v3_dur
                    rd = rdist(s.rng, 0x4169)
                    print(f"  *** HIT! [{name}] w={w:2d} wa={w_act} [{tname}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) l5=0x{l5_rng:04x} exit=0x{s.rng:04x} rd4169={rd} ***", flush=True)
                    hits.append((comb, rd, v2_dur, v3_dur, s.rng, f"{name}_w{w}_wa{w_act}_{tname}", list(prefix_to_idle) + v2_tail + l6_pads + tpads[:used]))
    print(f"  [{name}] unique L5A1 states={len(seen)} -> {len(hits)} HITS!")
    return hits

def main():
    _, us = jc.load_m64(jc.US_M64)
    hdr, v2fast = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    _, v3s1 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v003_opt.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    us_l6_l5 = list(us[6798:6798+296])
    tails = [("v3s1", list(v3s1[7334:])), ("w23", list(w23[7122:]))]
    walk_pads = [make_pad(0, -118, 47) for _ in range(10)]

    # Base 1: v002_fast_seed[:4424] (fast -9f L6A1->L5A2!) + w23[4433:6653] (reaches ACT_IDLE right after Star 4 spawns!)
    # Base 2: w23[:6653] (10/10 GT L6A1->L5A2!)
    h1 = sweep_base("fastL6_w23idle", hdr, list(v2fast[:4424]) + list(w23[4433:6653]), walk_pads, us_l6_l5, tails, gen, g, s)
    h2 = sweep_base("origL6_w23idle", hdr, list(w23[:6653]), walk_pads, us_l6_l5, tails, gen, g, s)

    all_hits = sorted(h1 + h2, key=lambda x: x[0])
    print(f"\n=== ALL HITS SUMMARY: {len(all_hits)} total ===")
    for h in all_hits[:15]:
        print(f"  comb={h[0]}f ({h[0]-3454:+d}f vs US, SAVED {3572-h[0]}f vs w23!) V002={h[2]} V003={h[3]} exit=0x{h[4]:04x} rd4169={h[1]} [{h[5]}]")
    if all_hits:
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, all_hits[0][6])
        print(f"SAVED FASTEST: {out_p} len={len(all_hits[0][6])} comb={all_hits[0][0]}f")
        # Also save best origL6 (10/10 GT V002!) if different
        if h2:
            h2.sort(key=lambda x: x[0])
            out_gt = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64"
            jc.save_m64(out_gt, hdr, h2[0][6])
            print(f"SAVED GT10: {out_gt} len={len(h2[0][6])} comb={h2[0][0]}f")

if __name__ == "__main__":
    main()
