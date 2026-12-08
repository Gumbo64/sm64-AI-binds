#!/usr/bin/env python3
"""Audit tas120-explorer/v002_opt.m64 (+36f), check RNG/GT invariance, test US V003 (+0f!) replay on JP, and check exit RNG!"""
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
    return ((0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xffff

_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_IDX[_x] = _i; _x = rng_next(_x)
def rdist(a, b): return (_RNG_IDX[b] - _RNG_IDX[a]) % 65114

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/tas120-explorer/v002_opt.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    # 1. Check v002_opt.m64 RNG & GT invariance from f=4171!
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v2[:4171]: jg.step_game(p)
    sn_4171 = jc.dump_mutable(gen_j, jg)
    base_rng, base_gt = sj.rng, sj.gt
    print(f"v002_opt @ 4171: L{sj.level}A{sj.area} st={sj.stars} act={sj.action:08x} at={sj.action_timer} rng=0x{base_rng:04x} gt={base_gt}")

    # GT-only test (10 GTs) + Random RNG+GT test (10 combos)
    gt_ok = 0
    for dgt in [0, 1, 2, 3, 5, 11, 29, 64, 127, 255]:
        jc.restore_mutable(gen_j, jg, sn_4171)
        jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", base_gt + dgt))
        for p in v2[4171:]: jg.step_game(p)
        ok = (sj.stars == 4 and sj.course_stars[3] == 0x45 and sj.level == 6 and sj.area == 1)
        gt_ok += ok
    rng_ok = 0
    for idx, rval in enumerate([0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0xa0b9, 0x4169, 0x7316, 0x3333, 0xbeef]):
        jc.restore_mutable(gen_j, jg, sn_4171)
        jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", rval))
        jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", base_gt + idx * 17))
        for p in v2[4171:]: jg.step_game(p)
        ok = (sj.stars == 4 and sj.course_stars[3] == 0x45 and sj.level == 6 and sj.area == 1)
        rng_ok += ok
        if not ok:
            print(f"  v002_opt FAIL rng=0x{rval:04x}: L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} ccm=0x{sj.course_stars[3]:02x}")
    print(f"v002_opt invariance: GT-only = {gt_ok}/10, Random RNG+GT = {rng_ok}/10!")

    # 2. Check US V003 lockstep replay directly from v002_opt end (f=6769 -> L6A1 act=0x1926 at=1)!
    jc.restore_mutable(gen_j, jg, sn_4171)
    for i in range(4171, len(v2)):
        jg.step_game(v2[i])
        if sj.stars == 4 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926 and sj.action_timer == 1:
            v2_at1 = i + 1
            break
    print(f"\nv002_opt L6A1 at=1 @ f={v2_at1} (dur={v2_at1-4171}f vs US 2562f -> {v2_at1-4171-2562:+d}f) rng=0x{sj.rng:04x} gt={sj.gt}")
    sn_v2end = jc.dump_mutable(gen_j, jg)

    # Align US to V003 start (6798 = L6A1 act=0x1926 at=1, st=4)
    U3_START = 6798; U3_END = 7690
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U3_START]: ug.step_game(p)
    sn_u3 = jc.dump_mutable(gen_u, ug)
    print(f"US V003 start @ {U3_START}: L{su.level}A{su.area} st={su.stars} act={su.action:08x} at={su.action_timer} rng=0x{su.rng:04x} gt={su.gt}")

    # Test US V003 lockstep replay on JP across 10 random RNG+GT states!
    v3_ok = 0; v3_durs = []; v3_pads_0 = None
    for idx, (rval, dgt) in enumerate([(sj.rng, 0), (su.rng, 0), (0x1234, 7), (0x5678, 19), (0x9abc, 33), (0xdef0, 51), (0x0000, 100), (0x7777, 13), (0xbeef, 41), (0x2468, 88)]):
        jc.restore_mutable(gen_j, jg, sn_v2end)
        jc.restore_mutable(gen_u, ug, sn_u3)
        if idx > 0:
            jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", rval))
            jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", sj.gt + dgt))
        sess = jc.LockstepSession(ug, U3_START, jg, us, jp_gen=gen_j)
        done = None
        for step in range(U3_END - U3_START + 150):
            sess.step_once()
            if sj.stars == 5 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926 and sj.action_timer == 1:
                done = len(sess.jp_pads)
                break
        if done is not None:
            v3_ok += 1; v3_durs.append(done)
            if idx == 0: v3_pads_0 = list(sess.jp_pads)
            print(f"  V003 [{idx}] rng=0x{rval:04x} dgt={dgt:3d}: PASS dur={done}f ({done-892:+d}f vs US 892f!) exit_rng=0x{sj.rng:04x} (rdist_0x4169={rdist(sj.rng, 0x4169)})")
        else:
            print(f"  V003 [{idx}] rng=0x{rval:04x} dgt={dgt:3d}: FAIL L{sj.level}A{sj.area} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:08x}")
    print(f"US V003 Lockstep on JP: {v3_ok}/10 PASS! durs={v3_durs}")

if __name__ == "__main__":
    main()
