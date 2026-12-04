#!/usr/bin/env python3
"""Fine delta nudge on L5A1+90..118 for 0f-wait V003 clear on seed_v003_from_2590.m64!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def get_held(g):
    return struct.unpack("<I", g.read_memory(jc.JP["gMarioStates"] + 0x7C, 4))[0]

def main():
    hdr, seed = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/seed_v003_from_2590.m64")
    _, v3s1 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v003_opt.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    for p in v3s1[:7334]: g.step_game(p)
    tp = list(v3s1[7334:])
    for i in range(119): g.step_game(tp[i])
    ref118 = (s.pos, s.vel)

    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in seed: g.step_game(p)
    for p in tp[:92]: g.step_game(p)
    sn_92 = jc.dump_mutable(gen, g)

    grabs = []
    hits = []
    # Fine delta nudges on [t0..104] so Mario stays right on the v3s1 trajectory (just ~14u east at t=104!)
    for t0 in [94, 96, 98, 100]:
        for t1 in [103, 104]:
            for dsx in range(-45, 50, 5):
                for dsy in range(-45, 50, 5):
                    jc.restore_mutable(gen, g, sn_92)
                    mod = []
                    grabbed_t = None
                    for i in range(92, 119):
                        o = tp[i]
                        if t0 <= i <= t1:
                            p = make_pad(o.button, max(-128,min(127,o.stick_x+dsx)), max(-128,min(127,o.stick_y+dsy)))
                        else:
                            p = o
                        mod.append(p); g.step_game(p)
                        if grabbed_t is None and get_held(g) != 0:
                            grabbed_t = i
                    if grabbed_t is None:
                        continue
                    dp = math.hypot(s.pos[0]-ref118[0][0], s.pos[2]-ref118[0][2]) + abs(s.pos[1]-ref118[0][1])
                    grabs.append((dp, t0, t1, dsx, dsy, grabbed_t, s.pos))
                    # Test full replay of tp[119:]!
                    cleared = False; used = 119
                    for i in range(119, len(tp)):
                        g.step_game(tp[i]); used = i + 1
                        if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                            cleared = True; break
                    if cleared:
                        v3_dur = 296 + used
                        comb = 2590 + v3_dur
                        print(f"  *** 0f-WAIT FULL CLEAR!! [{t0},{t1}] d=({dsx:+d},{dsy:+d}) grab@{grabbed_t} dp118={dp:.1f} V002=2590 + V003={v3_dur} = {comb}f ({comb-3454:+d}f vs US, SAVED {3572-comb}f!!) exit=0x{s.rng:04x} ***", flush=True)
                        hits.append((comb, dp, v3_dur, s.rng, list(seed) + tp[:92] + mod + tp[119:used]))
                        if len(hits) >= 5: break
                if len(hits) >= 5: break
            if len(hits) >= 5: break
        if len(hits) >= 5: break

    grabs.sort(key=lambda x: x[0])
    print(f"\nTotal grabs={len(grabs)} full_hits={len(hits)}")
    for gr in grabs[:8]:
        print(f"  NEAR: dp118={gr[0]:.1f} [{gr[1]},{gr[2]}] d=({gr[3]:+d},{gr[4]:+d}) grab@{gr[5]} pos=({gr[6][0]:.1f},{gr[6][1]:.1f},{gr[6][2]:.1f})")
    if hits:
        hits.sort(key=lambda x: x[0])
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, hits[0][4])
        print(f"SAVED: {out_p} len={len(hits[0][4])} comb={hits[0][0]}f")

if __name__ == "__main__":
    main()
