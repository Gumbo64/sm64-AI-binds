#!/usr/bin/env python3
"""Wait w=0..45 on flat ground at f=6643 (pre-STAR4) in v002_fast_seed.m64 + w_act=0..6 -> test v3s1 + w23!"""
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

def main():
    _, us = jc.load_m64(jc.US_M64)
    hdr, v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, v3s1 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v003_opt.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    # Snapshot at f=6643 (ts=0, flat ground right before grabbing STAR 4!)
    for p in v2[:6643]: g.step_game(p)
    sn_6643 = jc.dump_mutable(gen, g)
    U3_START = 6798
    us_l6_l5 = list(us[U3_START:U3_START+296])
    tails = [
        ("v3s1", list(v3s1[7334:])),
        ("w23",  list(w23[7122:])),
    ]

    hits = []
    seen = set()
    # Test w=0..45 neutral wait at f=6643 (plus optional Z-crouch or A-hop at f=6643 to double RNG variety at +0..+3f!)
    # AND w_act=0..6 on V003 act select (us_l6_l5[267])!
    # Also test running v2[6643:] + extra A-mash frames after Star 4.
    for w in range(0, 46):
        for w_act in range(0, 7):
            if w + w_act > 45: continue
            jc.restore_mutable(gen, g, sn_6643)
            v2_tail = []
            for _ in range(w):
                p = make_pad(0, 0, 0); v2_tail.append(p); g.step_game(p)
            # Hold (-118, 47) until Star 4 is grabbed (up to 15f), then finish exit with A-mash!
            for _ in range(15):
                p = make_pad(0, -118, 47); v2_tail.append(p); g.step_game(p)
                if s.stars == 4:
                    break
            if s.stars != 4:
                continue
            for t_ex in range(150):
                p = make_pad(0x8000 if t_ex % 2 == 0 else 0, 0, 0)
                v2_tail.append(p); g.step_game(p)
                if s.stars == 4 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                    break
            if not (s.stars == 4 and s.course_stars[3] == 0x45 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1):
                continue
            v2_dur = 6643 + len(v2_tail) - 4171

            l6_pads = []
            ok_l5 = False
            for idx, p in enumerate(us_l6_l5):
                if w_act > 0 and idx == 267:
                    for _ in range(w_act):
                        np = make_pad(0, 0, 0); l6_pads.append(np); g.step_game(np)
                l6_pads.append(p); g.step_game(p)
                if s.level == 5 and s.area == 1:
                    ok_l5 = True; break
            if not ok_l5:
                for t_ex in range(15):
                    np = make_pad(0x8000 if t_ex % 2 == 0 else 0, 0, 0)
                    l6_pads.append(np); g.step_game(np)
                    if s.level == 5 and s.area == 1:
                        ok_l5 = True; break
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
                    print(f"  *** HIT! w={w:2d} w_act={w_act} [{tname}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f vs w23) l5=0x{l5_rng:04x} exit=0x{s.rng:04x} rd4169={rd} ***", flush=True)
                    hits.append((comb, rd, v2_dur, v3_dur, s.rng, tname, w, w_act, list(v2[:6643]) + v2_tail + l6_pads + tpads[:used]))

    print(f"\nUnique L5A1 states tested: {len(seen)} -> {len(hits)} HITS!")
    if hits:
        hits.sort(key=lambda x: x[0])
        for h in hits[:12]:
            print(f"  TOP: comb={h[0]}f ({h[0]-3454:+d}f) V002={h[2]} V003={h[3]} [{h[5]}] w={h[6]} wa={h[7]} exit=0x{h[4]:04x} rd4169={h[1]}")
        comb, rd, v2d, v3d, erng, tn, w, wa, full = hits[0]
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, full)
        print(f"SAVED: {out_p} len={len(full)} comb={comb}f")

if __name__ == "__main__":
    main()
