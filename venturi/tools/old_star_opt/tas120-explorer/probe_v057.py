#!/usr/bin/env python3
"""Diagnose exact V057 SSL:100c+S6 entry state from tools/jp_port/chain/v056.m64,
verify MATCH_RNG verbatim Lockstep pass, measure V057 RNG basin size, and check
additive L6A3 Basement RNG toggles right before SSL painting entry!
"""
import json
import os
import struct
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def write_u16(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<H", val & 0xFFFF))

# Exact SM64 random_u16() 65,114-cycle table
def _rng_step(s):
    if s == 22026: s = 0
    s0 = ((s & 0x00FF) << 8) ^ s
    s = ((s0 & 0x00FF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0x00FF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 43605 else (s1 ^ 0x1FF4)) & 0xFFFF if (s0 & 1) == 0 else (s1 ^ 0x8180) & 0xFFFF

RNG_INDEX = {}
_s = 0
for _i in range(70000):
    if _s in RNG_INDEX: break
    RNG_INDEX[_s] = _i
    _s = _rng_step(_s)
RNG_CYCLE = len(RNG_INDEX)
RNG_FROM_IDX = {v: k for k, v in RNG_INDEX.items()}

def rng_dist(a, b):
    if a not in RNG_INDEX or b not in RNG_INDEX: return None
    return (RNG_INDEX[b] - RNG_INDEX[a]) % RNG_CYCLE

def main():
    t0 = time.time()
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v56 = sr[56]
    v57 = sr[57]
    print(f"US V056 exit={v56['exit_frame']} | V057 entry={v57['entry_frame']} exit={v57['exit_frame']} stars={v57['stars_collected']}")

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    print(f"JP v056.m64 len={len(jp_v56_pads)}")

    # 1. Replay US to V056 exit (u_frame = 71022 in progress.json!)
    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    for f in range(71022):
        g_us.step_game(us_pads[f])
    print(f"US @71022: L{su.level}A{su.area} stars={su.stars} act={hex(su.action)} pos={[round(x,1) for x in su.pos]} rng=0x{su.rng:04x}")

    # 2. Replay JP v056.m64 to end (104205)
    g_jp = jp_gen.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56_pads:
        g_jp.step_game(p)
    print(f"JP @v056_end ({len(jp_v56_pads)}): L{sj.level}A{sj.area} stars={sj.stars} act={hex(sj.action)} pos={[round(x,1) for x in sj.pos]} rng=0x{sj.rng:04x} cs_ssl={hex(sj.course_stars[7])}")

    u_v56_chunks = jc.dump_mutable(us_gen, g_us)
    j_v56_chunks = jc.dump_mutable(jp_gen, g_jp)

    # 3. Run Lockstep from V056 exit to right BEFORE SSL level load (painting entry / Act Select!)
    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)
    entry_u = entry_j = None
    u_entry_chunks = j_entry_chunks = None
    us_entry_rng = jp_entry_rng = None
    while sess.u_idx < v57["exit_frame"] + 2:
        sess.step_once()
        # Capture right when level==8 starts (Act Select, BEFORE L8A1 objects spawn!)
        if entry_u is None and su.level == 8 and sj.level == 8:
            entry_u = sess.u_idx
            entry_j = len(sess.jp_pads)
            us_entry_rng = su.rng
            jp_entry_rng = sj.rng
            u_entry_chunks = jc.dump_mutable(us_gen, g_us)
            j_entry_chunks = jc.dump_mutable(jp_gen, g_jp)
            print(f"Entered SSL ActSelect: u={entry_u} j={entry_j} u_rng=0x{us_entry_rng:04x} (idx={RNG_INDEX.get(us_entry_rng)}) j_rng=0x{jp_entry_rng:04x} (idx={RNG_INDEX.get(jp_entry_rng)}) delta={rng_dist(jp_entry_rng, us_entry_rng)}")
            break

    # 4. Test oracle MATCH_RNG at pre-load Act Select + test 50 evenly spaced seeds to measure real basin size!
    def test_seed_from_entry(seed_val):
        jc.restore_mutable(us_gen, g_us, u_entry_chunks); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_entry_chunks); sj.refresh_base()
        write_u16(g_jp, jc.JP["gRandomSeed16"], seed_val)
        jp_cs0 = sj.course_stars
        jp_sf0 = sj.save_flags
        us_cs0 = su.course_stars
        us_sf0 = su.save_flags
        s2 = jc.LockstepSession(g_us, entry_u, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while s2.u_idx < 73558:
            s2.step_once()
        req_sb = jc.target_star_bits(us_cs0, su.course_stars)
        req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
        ok = jc.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3)
        if not ok:
            for _ in range(45):
                if jc.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3):
                    ok = True; break
                s2._step_jp(jc.save_menu_mash_pad(sj, s2.prev_jp_btn))
        return ok, len(s2.jp_pads) - (s2.u_idx - entry_u), round(su.pos_dist(sj), 2), sj.coins, sj.stars, hex(sj.course_stars[7])

    ok_exact, df_ex, ed_ex, c_ex, st_ex, cs_ex = test_seed_from_entry(us_entry_rng)
    print(f"Oracle EXACT us_entry_rng=0x{us_entry_rng:04x}: PASS={ok_exact} df={df_ex:+d}f end_d={ed_ex} coins={c_ex} stars={st_ex} cs_ssl={cs_ex}")

    hits = []
    u_idx_rng = RNG_INDEX[us_entry_rng]
    for k in range(1, 51):
        cand = RNG_FROM_IDX[(u_idx_rng + k * 1301) % RNG_CYCLE]
        ok, df, ed, c, st, cs = test_seed_from_entry(cand)
        if ok:
            hits.append((hex(cand), df, ed))
    print(f"Basin probe (50 evenly spaced seeds across 65114 cycle): {len(hits)}/50 passed! samples={hits[:5]}")
    print(f"Done in {time.time()-t0:.1f}s")

if __name__ == "__main__":
    main()
