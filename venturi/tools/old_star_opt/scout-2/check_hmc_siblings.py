#!/usr/bin/env python3
"""Test all 5 standalone HMC visits (V042:S1, V043:S3, V044:S4, V045:S5, V046:S6) directly from chain/v040.m64!
Checks:
1. Does each visit replay cleanly via LockstepSession from v040.m64 (0f hub overhead, Act 1 select)?
2. What is its JP duration & delta vs US 7310M?
3. What is its RNG transfer function (in_rng -> out_rng) across 4 different input RNGs (constant dk or nonlinear scrambler?)?
"""
import ctypes
import json
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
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
    return ((0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF


def save_snap(g):
    ro = g.read_only
    total = g.memory.data_len(g.store)
    base = int(ctypes.cast(g.memory.data_ptr(g.store), ctypes.c_void_p).value)
    return (ctypes.string_at(base, ro.start), ctypes.string_at(base + ro.stop, total - ro.stop), ro.stop)


def load_snap(g, snap):
    stk, hp, off = snap
    base = int(ctypes.cast(g.memory.data_ptr(g.store), ctypes.c_void_p).value)
    ctypes.memmove(base, stk, len(stk))
    ctypes.memmove(base + off, hp, len(hp))


def main():
    r_idx = {}
    r = 0
    for k in range(65114):
        r_idx[r] = k
        r = next_rng(r)

    rt = json.load(open(C.ROUTE_JSON))
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    _, v40_pads = C.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v040.m64"))
    _, s5_pads = C.load_m64(os.path.join(ROOT, "tools/old_star_opt/scout-5/v041_93c_8rc_seed.m64"))

    # JP hub entry from v40.m64 (75203) -> L7A1 entry (75513) is s5_pads[75203:75513] (310f, Act 1)!
    jp_hub_pads = list(s5_pads[75203:75513])

    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    for p in v40_pads:
        gj.step_game(p)
    snap_hub = save_snap(gj)
    for p in jp_hub_pads:
        gj.step_game(p)
    snap_l7 = save_snap(gj)
    print(f"JP L7A1 Act-1 entry from v40: f={len(v40_pads)+len(jp_hub_pads)} L{sj.level}A{sj.area} rng=0x{sj.rng:04x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # For each sibling V042..V046, find exact US L7A1 first-ctrl frame (u_sync) and test LockstepSession from snap_l7!
    gu_scan = us_gen.create_game()
    su_scan = C.FastState(gu_scan, C.US)
    gu = us_gen.create_game()
    su = C.FastState(gu, C.US)
    u_i = 0
    for vi, star_bit, sname in [(42, 0x01, "S1"), (43, 0x04, "S3"), (44, 0x08, "S4"), (45, 0x10, "S5"), (46, 0x20, "S6")]:
        v = rt["visits"][vi]
        en, ex = v["entry_frame"], v["exit_frame"]
        while u_i < en:
            gu_scan.step_game(us_pads[u_i])
            u_i += 1
        while u_i < ex and not (su_scan.level == 7 and su_scan.area == 1 and su_scan.action == 0x1924):
            gu_scan.step_game(us_pads[u_i])
            u_i += 1
        u_sync = u_i
        us_snap = save_snap(gu_scan)

        # Test across 3 input RNGs!
        res = []
        for test_r in [0xDA85, 0x1234, 0x5678]:
            load_snap(gu, us_snap)
            load_snap(gj, snap_l7)
            wu16(sj.base, C.JP["gRandomSeed16"], test_r)
            sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
            while sess.u_idx < ex + 40:
                sess.step_once()
                if sj.level == 6 and sj.area == 3 and (sj.course_stars[5] & star_bit):
                    break
            ok = bool(sj.course_stars[5] & star_bit) and sj.level == 6 and sj.area == 3
            dk = (r_idx[sj.rng] - r_idx[test_r]) % 65114 if sj.rng in r_idx else -1
            res.append((hex(test_r), ok, len(sess.jp_pads), hex(sj.rng), dk, hex(sj.action)))
        us_course = ex - u_sync
        print(f"V{vi:03d} ({sname:2s}, act={v['act']}, US={us_course:4d}f): {res}", flush=True)


if __name__ == "__main__":
    main()
