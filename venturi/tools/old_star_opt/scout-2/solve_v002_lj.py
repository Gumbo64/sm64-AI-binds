#!/usr/bin/env python3
"""Test walk + Long Jump (Z+A) on u+802..826 to hit EXACT fk=826, rng=0xe5ef (0t error!) AND fv >= 45.0!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def rng_next(x):
    if x == 0x560a: x = 0
    s0 = (x & 0xff) << 8; s0 ^= x
    x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ x; s1 = (s0 >> 1) ^ 0xff80
    x = (0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xffff

_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_IDX[_x] = _i; _x = rng_next(_x)

def rng_dist(a, b):
    d = (_RNG_IDX[b] - _RNG_IDX[a]) % 65114
    return d - 65114 if d > 32557 else d

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, c01 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v001.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U2_L6 = 4236
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U2_L6]: ug.step_game(p)
    us_rng = su.rng; us_gt = su.gt

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    for k in range(800): jg.step_game(us[U2_L6 + k])
    sn_j800 = jc.dump_mutable(gen_j, jg)

    # Sweep: wait w_idle frames at u+802, walk w_walk frames with sy_walk, then Z+A long jump (or Z+A + dive)!
    hits = []
    for w_idle in range(0, 8):
        for w_walk in range(3, 12):
            for sy_walk in [80, 127]:
                for lj_air in [70, 127]:
                    for lj_a in [1, 4, 8]:
                        jc.restore_mutable(gen_j, jg, sn_j800)
                        fk = None
                        for k in range(800, 834):
                            btn, sx, sy = 0, 0, 0
                            t = k - 802
                            if t < 0:
                                o = us[U2_L6 + k]; btn, sx, sy = o.button, o.stick_x, o.stick_y
                            elif t < w_idle:
                                btn, sx, sy = 0, 0, 0
                            elif t < w_idle + w_walk:
                                btn, sx, sy = 0, -5, sy_walk
                            elif t == w_idle + w_walk:
                                btn, sx, sy = 0x2000, -5, 127  # Z crouch slide!
                            elif t == w_idle + w_walk + 1:
                                btn, sx, sy = 0x2000 | 0x8000, -5, 127  # Z+A long jump!
                            elif t < w_idle + w_walk + 1 + lj_a:
                                btn, sx, sy = 0x8000, -5, lj_air
                            else:
                                btn, sx, sy = 0, -5, lj_air
                            jg.step_game(make_pad(btn, sx, sy))
                            if fk is None and sj.action == 0x20001306:
                                fk = k
                            if fk is not None and k >= fk + 3:
                                break
                        if fk is not None and sj.fvel >= 42.0:
                            d = rng_dist(sj.rng, 0xe5ef)
                            hits.append((abs(d), fk, -sj.fvel, w_idle, w_walk, sy_walk, lj_air, lj_a, sj.rng, sj.fvel, sj.pos))
    hits.sort(key=lambda x: (x[0], x[1], x[2]))
    print(f"Found {len(hits)} Long-Jump high-fv hits (top 15):")
    for h in hits[:15]:
        ad, fk, _, wi, ww, syw, lja, la, rng, fv, pos = h
        print(f"  rng_diff={rng_dist(rng, 0xe5ef):+5d} fk={fk} fv={fv:5.2f} x={pos[0]:7.1f} idle={wi} walk={ww:2d} syw={syw:3d} air={lja:3d} a={la} rng=0x{rng:04x}")

if __name__ == "__main__":
    main()
