#!/usr/bin/env python3
"""Launch from seed_v014_welded_0x7082_rel1075.m64 at r=1036 (f=19,598, flat top y=3584, c=87->88!),
fly directly into BC#1 (2059.8, 2556.0, -885.7) -> race to RC#8 (1277, 1350) -> +2..4f BC#2 (1120, 1569.8)
CUTSCENE CANCEL -> low-GP 100c star -> post100 at r~1360..1390 (-120f+ vs fast2)!!
"""
import math, os, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
OUT  = f"{BASE}/runs/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

BC1_X, BC1_Z = 2059.8, -885.7
RC8_X, RC8_Z = 1277.0, 1350.0
BC2_X, BC2_Z = 1120.0, 1569.8

def steer(s, tx, tz, mag=127.0):
    dx, dz = tx - s.pos[0], tz - s.pos[2]
    if dx*dx + dz*dz < 1e-9: return 0, 0
    rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx/m*mag)))), max(-128, min(127, int(round(sy/m*mag))))

def main():
    t0 = time.time()
    _, v13f = jc.load_m64(f"{WORK}/prefix_v013_fast_18266.m64")
    hdr, seed = jc.load_m64(f"{WORK}/seed_v014_welded_0x7082_rel1075.m64")
    j_ent = len(v13f) + 296 # 18,562
    r0 = 1037
    f0 = j_ent + r0 # 19,599 (ALREADY c=88, rc=7, flat top y=3584, fv=30!)

    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed[:f0]: jg.step_game(p)
    sn0 = jc.dump_mutable(gen, jg)
    print(f"Start r={r0} (f={f0}): pos={tuple(round(v,1) for v in sj.pos)} c={sj.coins} rc={sj.red_coins} fv={math.hypot(sj.vel[0],sj.vel[2]):.1f} act=0x{sj.action:x}", flush=True)

    # Phase 1: Sweep LJ angles (82..102 deg) + late west-steer onto FLAT DECK y=2560.0 at BC#1 (2059.8, 2556.0, -885.7)!
    bc1_hits = []
    for ang_deg in range(82, 102, 2):
        rad = math.radians(ang_deg)
        tx0, tz0 = 1211.2 + 2500.0 * math.sin(rad), -2552.3 + 2500.0 * math.cos(rad)
        for k_sw in (34, 37, 40, 43, 46):
            for sw_x in (1700.0, 1850.0, 1950.0):
                jc.restore_mutable(gen, jg, sn0)
                tail = []
                r_bc1 = None
                for k in range(60):
                    if sj.coins >= 93:
                        r_bc1 = r0 + len(tail); break
                    if sj.pos[1] < 2450: break
                    tx, tz = (tx0, tz0) if k < k_sw else (sw_x, -850.0)
                    sx, sy = steer(sj, tx, tz)
                    btn = 0x2000 if k == 1 else (0xA000 if k == 2 else 0)
                    p = GamePad(btn, sx, sy)
                    jg.step_game(p); tail.append(p)
                if r_bc1 is not None and sj.coins == 93 and sj.pos[1] >= 2555.0:
                    bc1_hits.append((r_bc1, (ang_deg, k_sw, sw_x), list(tail), jc.dump_mutable(gen, jg), sj.pos, math.hypot(sj.vel[0], sj.vel[2]), sj.action))

    bc1_hits.sort(key=lambda x: (x[0], -x[4][2]))
    seen = set(); top_bc1 = []
    for h in bc1_hits:
        key = (h[0], int(h[4][0]//15), int(h[4][2]//15), h[6])
        if key not in seen: seen.add(key); top_bc1.append(h)
        if len(top_bc1) >= 20: break
    print(f"Found {len(bc1_hits)} flat-deck BC#1 hits! Top 8:", flush=True)
    for h in top_bc1[:8]:
        print(f"  r_bc1={h[0]} cfg={h[1]} pos={tuple(round(v,1) for v in h[4])} fv={h[5]:.1f} act=0x{h[6]:x}", flush=True)

    # Phase 2 & 3: BC#1 (flat deck y=2560!) -> chain LJ/dive around block -> RC#8 (1277,1350) -> +2..4f BC#2 (1120,1569.8) CUTSCENE CANCEL -> post100!
    best_post = None
    for r_bc1, cfg1, tail1, sn1, _, _, _ in top_bc1[:12]:
        for wp_x in (1580.0, 1680.0, 2020.0):
            for lj_first in (True, False):
                for p2_mode in ("dive", "lj", "run"):
                    for d_trig in (0, 3):
                        jc.restore_mutable(gen, jg, sn1)
                        tail = list(tail1)
                        r_rc8 = None; r_c100 = None
                        gnd = 0
                        for k in range(130):
                            if sj.coins >= 100 and sj.red_coins >= 8:
                                r_c100 = r0 + len(tail); break
                            x, y, z = sj.pos
                            if y < 2380: break
                            if sj.time_stop != 0:
                                p = GamePad(0, 0, 0)
                            else:
                                if sj.red_coins < 8:
                                    if z < 150: tx, tz = wp_x, 350.0
                                    elif z < 980: tx, tz = 1630.0, 1100.0
                                    else: tx, tz = 1245.0, 1395.0
                                else:
                                    if r_rc8 is None: r_rc8 = r0 + len(tail)
                                    tx, tz = BC2_X, BC2_Z
                                sx, sy = steer(sj, tx, tz)
                                fv = math.hypot(sj.vel[0], sj.vel[2])
                                btn = 0
                                if sj.action in (0x00880456, 0x0080045a): btn = 0x8000 if (k % 2 == 0) else 0
                                elif sj.action == 0x00000479 and k <= 2:
                                    btn = 0xA000 if lj_first else 0
                                elif sj.red_coins >= 8:
                                    if sj.action == 0x04000440 and fv > 20 and math.hypot(x-BC2_X, z-BC2_Z) > 95: btn = 0x4000
                                elif sj.action == 0x04000440:
                                    gnd += 1
                                    if p2_mode == "dive" and gnd >= d_trig and fv > 24:
                                        btn = 0x4000
                                    elif p2_mode == "lj":
                                        if gnd == d_trig + 1 and fv > 16: btn = 0x2000
                                        elif gnd >= d_trig + 2 and fv > 16: btn = 0xA000
                                elif sj.action in (0x00800459, 0x04808459, 0x00000478, 0x00000479):
                                    btn = 0xA000
                                p = GamePad(btn, sx, sy)
                            jg.step_game(p); tail.append(p)
                        if r_c100 is None or sj.pos[1] < 2450: continue
                        dt_c = (r_c100 - r_rc8) if r_rc8 else 999
                        if dt_c > 5: continue
                        # Phase 3: grab 100c star + dance/dialog!
                        sn_c100 = jc.dump_mutable(gen, jg)
                        bt = list(tail)
                        for gp_k in (0, 1, 2):
                            jc.restore_mutable(gen, jg, sn_c100)
                            t2 = list(bt)
                            grabbed = False; r_st16 = 0; air_k = 0
                            for k in range(200):
                                if sj.stars >= 16: grabbed = True; r_st16 = r0 + len(t2); break
                                if sj.time_stop != 0: p = GamePad(0, 0, 0)
                                else:
                                    st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                                    if st100:
                                        sx, sy = steer(sj, st100[0][0], st100[0][2])
                                        d2 = math.hypot(st100[0][0]-sj.pos[0], st100[0][2]-sj.pos[2])
                                        on_g = sj.action in (0x0c400201, 0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000445)
                                        if on_g: air_k = 0; btn = 0x8000 if d2 < 180 else 0
                                        elif sj.action in (0x03000880, 0x03000881, 0x01000880):
                                            air_k += 1
                                            btn = 0x2000 if (gp_k > 0 and air_k == gp_k and d2 < 90) else (0x8000 if sj.vel[1] > 0 else 0)
                                        elif sj.action in (0x00880456, 0x0080045a): btn = 0x8000 if (k % 2 == 0) else 0
                                        else: btn = 0
                                        p = GamePad(btn, sx, sy)
                                    else: p = GamePad(0, 0, 0)
                                jg.step_game(p); t2.append(p)
                            if not grabbed: continue
                            r_post = None
                            for k in range(200):
                                if sj.time_stop == 0 and sj.action == 0x0c400201 and k > 40:
                                    r_post = r0 + len(t2); break
                                btn = 0x8000 if (sj.time_stop != 0 and k % 2 == 0) else 0
                                p = GamePad(btn, 0, 0); jg.step_game(p); t2.append(p)
                            if r_post is None: continue
                            if best_post is None or r_post < best_post[0]:
                                best_post = (r_post, r_bc1, r_rc8, r_c100, dt_c, r_st16, sj.pos, list(t2))
                                print(f"  *** NEW BEST POST100: r_post={r_post} (fast2=r1503, saved {1503-r_post:+d}f!!) | bc1=r{r_bc1} rc8=r{r_rc8} c100=r{r_c100} (dt={dt_c:+d}f!!) st16=r{r_st16} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)

    if best_post is None:
        print("No post100 found!")
        return
    r_post, r_bc1, r_rc8, r_c100, dt_c, r_st16, pos_post, tail_best = best_post
    out_pads = list(seed[:f0]) + tail_best
    out_p = f"{WORK}/seed_v014_welded_post16.m64"
    jc.save_m64(out_p, hdr, out_pads)
    print(f"\nSaved {out_p} len={len(out_pads)} (r_post={r_post}, dt_cancel={dt_c:+d}f!) in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
