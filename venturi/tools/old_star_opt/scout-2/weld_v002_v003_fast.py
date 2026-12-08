#!/usr/bin/env python3
"""Test 0..20f L6A1 micro-dials from v002_fast_seed (2,590f) AND v002_opt (2,599f, 10/10 GT) into v3s1[7334:] verbatim -> V002+V003 <= 3,505f!"""
import struct, sys, math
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

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, v3s1 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v003_opt.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    U3_START = 6798
    us_l6_l5 = list(us[U3_START:U3_START+296]) # exact 296f L6A1 -> L5A2 -> L5A1!
    v3_tail = list(v3s1[7334:]) # 620f L5A1 -> L6A1!

    for name, path in [
        ("v002_fast_2590", f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64"),
        ("v002_opt_2599_10GT", f"{BASE}/runs/old_star_opt/tas120-explorer/v002_opt.m64"),
    ]:
        hdr, v2 = jc.load_m64(path)
        g = gen.create_game(); s = jc.FastState(g, jc.JP)
        for p in v2: g.step_game(p)
        sn = jc.dump_mutable(gen, g)
        print(f"\n=== Testing {name} (len={len(v2)}, V002={len(v2)-4171}f, exit_rng=0x{s.rng:04x}) ===", flush=True)

        hits = []
        # Sweep w=0..25 neutral frames inserted in L6A1 (at k=60, 100, 140) OR L5A2 act select wait (k=260..280, ZERO dust, shifts L5A1 gt/rng!)
        for ins_k in [60, 100, 140, 265]:
            for w in range(0, 25):
                jc.restore_mutable(gen, g, sn)
                seq = us_l6_l5[:ins_k] + [make_pad(0, 0, 0)] * w + us_l6_l5[ins_k:]
                act_pre = []
                for p in seq:
                    g.step_game(p); act_pre.append(p)
                    if s.level == 5 and s.area == 1: break
                if not (s.level == 5 and s.area == 1): continue
                l5_rng = s.rng
                for p in v3_tail: g.step_game(p)
                if s.stars == 5 and s.course_stars[3] == 0x47 and s.level == 6 and s.area == 1:
                    v3_dur = len(act_pre) + len(v3_tail)
                    comb = (len(v2) - 4171) + v3_dur
                    rd = rdist(s.rng, 0x4169)
                    hits.append((comb, v3_dur, s.rng, rd, ins_k, w, act_pre))
                    print(f"  *** HIT! ins={ins_k:3d} w={w:2d} -> V003={v3_dur}f ({v3_dur-892:+d}f) COMBINED={comb}f ({comb-3454:+d}f vs US, -{3572-comb}f vs w23!) l5_rng=0x{l5_rng:04x} exit_rng=0x{s.rng:04x} (rdist_0x4169={rd}) ***", flush=True)
        if hits:
            hits.sort(key=lambda x: x[0])
            comb, v3d, erng, rd, ik, w, apre = hits[0]
            out_pads = list(v2) + apre + v3_tail
            # Trim trailing frames after L6A1 act=0x1926 at=1
            g2 = gen.create_game(); s2 = jc.FastState(g2, jc.JP)
            trim_n = len(out_pads)
            for idx, p in enumerate(out_pads):
                g2.step_game(p)
                if idx > len(v2) + 800 and s2.stars == 5 and s2.level == 6 and s2.area == 1 and s2.action == 0x1926 and s2.action_timer == 1:
                    trim_n = idx + 1; erng = s2.rng; break
            out_pads = out_pads[:trim_n]
            out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_{name}.m64"
            jc.save_m64(out_p, hdr, out_pads)
            print(f"  SAVED {out_p} len={len(out_pads)} (COMBINED={len(out_pads)-4171}f, {len(out_pads)-4171-3454:+d}f vs US!) exit_rng=0x{erng:04x}")

if __name__ == "__main__":
    main()
