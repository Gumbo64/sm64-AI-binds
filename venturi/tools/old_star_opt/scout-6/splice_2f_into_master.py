#!/usr/bin/env python3
"""Splice a 2F block (fast_2f_all4_onpace_vN.m64, built on the old 97,685f V073 anchor) into a COPY of the current master.
The master carries V073 exit at frame 96,607 and a tail whose V077 (L13A2) / V081 (L10A2) act-select waits were
adjusted (d77, d81) to match the gt phase; this replicates compile_master_120star_v3.try_splice_tail_with_act_adjust
(without its stale 136,150f asserts). Usage: splice_2f_into_master.py <2f.m64> <out.m64>"""
import sys, itertools
import ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as C
from sm64_binds import GamePad
def read_save_stars_bytes(sj):
    raw = bytearray(ctypes.string_at(sj.base + C.JP["gSaveBuffer"] + C.SAVE_FILE_COURSE_STARS - 1, 25))
    for i in range(1, 16): raw[i] &= 0x7F
    return bytes(raw)
R = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/"
MASTER = R + "runs/pass2_compile/master_pass2_120star_jp.m64"
V5 = R + "runs/old_star_opt/scout-6/2f_onpace/fast_2f_all4_onpace_v5.m64"
V073_END = 96607; ANCHOR = 97685
key = lambda p: (p.button, p.stick_x, p.stick_y)
gen = C.SM64GameGenerator.from_file(C.JP_ROM)

def adjust(v073, tail, anchor_pads):
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in anchor_pads: g.step_game(p)
    assert sj.rng == 0x7703 and sj.gt == 97686
    v77 = v81 = s77 = s81 = None
    for i, p in enumerate(tail):
        g.step_game(p)
        if sj.level == 13 and sj.area == 2 and sj.stars == 85:
            s77 = i if s77 is None else s77
            if (p.button & 0x8000) and v77 is None and i > s77 + 15: v77 = (s77, i)
        if sj.level == 10 and sj.area == 2 and sj.stars == 89:
            s81 = i if s81 is None else s81
            if (p.button & 0x8000) and v81 is None and i > s81 + 15: v81 = (s81, i)
    print("  V077 L13A2", v77, "V081 L10A2", v81)
    g2 = gen.create_game(); s2 = C.FastState(g2, C.JP)
    for p in v073: g2.step_game(p)
    assert s2.rng == 0x7703 and s2.stars == 81
    snap = bytes(g2.memory.read(g2.store, 0, g2.memory.data_len(g2.store)))
    neutral = lambda seg: not any(p.button or p.stick_x or p.stick_y for p in seg)
    best = None
    for d77 in range(-3, 4):
        if (len(v073) + d77 - ANCHOR) % 4: continue
        rem81 = (ANCHOR - (len(v073) + d77)) % 64
        for d81 in (rem81 - 64, rem81):
            i77, i81 = v77[1], v81[1]
            if d77 < 0 and (not neutral(tail[i77 + d77:i77]) or i77 + d77 < v77[0] + 15): continue
            if d81 < 0 and (not neutral(tail[i81 + d81:i81]) or i81 + d81 < v81[0] + 15): continue
            p1 = list(tail[:i77]); p1 = p1 + [GamePad(0, 0, 0)] * d77 if d77 > 0 else p1[:d77] if d77 < 0 else p1
            p2 = list(tail[i77:i81]); p2 = p2 + [GamePad(0, 0, 0)] * d81 if d81 > 0 else p2[:d81] if d81 < 0 else p2
            cand = p1 + p2 + list(tail[i81:])
            g2.memory.write(g2.store, snap, 0)
            for p in cand: g2.step_game(p)
            sb = read_save_stars_bytes(s2)
            ok = s2.stars == 120 and s2.level == 34 and s2.area == 1 and s2.action == 0x1909 and all(sb[c] == 0x7F for c in range(1, 16))
            print(f"  [TRY d77={d77:+d} d81={d81:+d}] len={len(cand)} ok={ok}")
            if ok and (best is None or len(cand) < len(best[0])): best = (cand, d77, d81)
    return best

if __name__ == "__main__":
    hm, mp = C.load_m64(MASTER); _, v5 = C.load_m64(V5); h2, new = C.load_m64(sys.argv[1])
    v073 = list(mp[:V073_END]); rest = list(mp[len(mp) - (38465 - (len(v5) - ANCHOR)):])   # V093+ onward (verbatim)
    # sanity: old block through the same adjust reproduces the master exactly
    chk = adjust(v073, list(v5[ANCHOR:]) + rest, v5[:ANCHOR])
    assert [key(p) for p in v073 + chk[0]] == [key(p) for p in mp], "reconstruction of current master FAILED"
    print("reconstruction of current master OK", chk[1:])
    best = adjust(v073, list(new[ANCHOR:]) + rest, new[:ANCHOR])
    assert best, "no valid adjusted tail"
    out = v073 + best[0]
    C.save_m64(sys.argv[2], hm, out)
    print("wrote", sys.argv[2], len(out), "vs master", len(mp), "delta", len(out) - len(mp), "d77,d81", best[1:])
