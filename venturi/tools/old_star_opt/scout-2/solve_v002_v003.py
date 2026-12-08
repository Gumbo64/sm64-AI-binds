#!/usr/bin/env python3
"""Test exact-RNG US 7310M replay of V002 (CCM:100c+S3) + V003 (CCM:S2) on JP WASM."""
import struct, sys, json, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, c01 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v001.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U2_L6 = 4236 # L6A1 act=0x1926 at=1, rng=0xa0b9
    U3_END = 7690 # L6A1 act=0x1926 at=1, rng=0x4169
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U2_L6]: ug.step_game(p)
    sn_u2 = jc.dump_mutable(gen_u, ug)
    us_entry_rng = su.rng
    print(f"Aligned US @ {U2_L6}: L{su.level}A{su.area} st={su.stars} act={hex(su.action)} at={su.action_timer} rng=0x{us_entry_rng:04x} gt={su.gt}", flush=True)

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    sn_j2 = jc.dump_mutable(gen_j, jg)
    real_rng = sj.rng
    print(f"Aligned JP @ 4171: L{sj.level}A{sj.area} st={sj.stars} act={hex(sj.action)} at={sj.action_timer} rng=0x{real_rng:04x} gt={sj.gt}", flush=True)

    for label, rng_val in [("EXACT_US_0xa0b9", us_entry_rng), ("REAL_c01_0x68c5", real_rng)]:
        print(f"\n=== Testing {label} (rng=0x{rng_val:04x}) ===", flush=True)
        jc.restore_mutable(gen_j, jg, sn_j2)
        jc.restore_mutable(gen_u, ug, sn_u2)
        jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", rng_val))
        sess = jc.LockstepSession(ug, U2_L6, jg, us, jp_gen=gen_j)
        st_prev = sj.stars
        v2_end = None; v3_end = None
        for step in range(U3_END - U2_L6 + 200):
            sess.step_once()
            if sj.stars != st_prev:
                print(f"  JP f+{len(sess.jp_pads):4d} (u+{sess.u_idx-U2_L6:4d}): STAR {sj.stars} ccm=0x{sj.course_stars[3]:02x} c={sj.coins} rng=0x{sj.rng:04x} (U=0x{su.rng:04x})", flush=True)
                st_prev = sj.stars
            if v2_end is None and sj.stars >= 4 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                v2_end = len(sess.jp_pads)
                print(f"  *** JP V002 COMPLETE @ +{v2_end}f (US=2562f, {v2_end-2562:+d}f!!) st={sj.stars} ccm=0x{sj.course_stars[3]:02x} rng=0x{sj.rng:04x} (U=0x{su.rng:04x}) ***", flush=True)
            if v2_end is not None and v3_end is None and sj.stars >= 5 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                v3_end = len(sess.jp_pads)
                print(f"  *** JP V003 COMPLETE @ +{v3_end}f (V003={v3_end-v2_end}f vs US 892f -> {v3_end-v2_end-892:+d}f!! TOTAL={v3_end}f vs US 3454f -> {v3_end-3454:+d}f!!) st={sj.stars} ccm=0x{sj.course_stars[3]:02x} rng=0x{sj.rng:04x} (U=0x{su.rng:04x}) ***", flush=True)
                break
        if v3_end is None:
            print(f"  End without V003: j={len(sess.jp_pads)} u={sess.u_idx-U2_L6} L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)} (U L{su.level}A{su.area} st={su.stars} pos={tuple(round(v,1) for v in su.pos)})", flush=True)

if __name__ == "__main__":
    main()
