#!/usr/bin/env python3
"""Build ultra-fast V014 Stage 1 (r=1075 -> BC#1 -> RC#8 -> BC#2 -> post-100c dance)!"""
import math, os, sys, time
ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT  = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def steer(s, tx, tz, mag=127.0):
    dx, dz = tx - s.pos[0], tz - s.pos[2]
    if dx*dx + dz*dz < 1e-9: return 0, 0
    rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx/m*mag)))), max(-128, min(127, int(round(sy/m*mag))))

def main():
    t0 = time.time()
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, fast14 = jc.load_m64(os.path.join(OUT, "v014_wf_100c_s4_fast.m64"))
    u_ent, j_ent = 18456, 18799

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in fast14[:j_ent + 1076]:
        jg.step_game(p)
    sn1075 = jc.dump_mutable(jp_gen, jg)

    # Collect top Phase 1 states (reaching BC#1 fast with good pos/vel)
    p1_cands = []
    for n_us in range(0, 10):
        for p1_mode in ("dive", "lj", "jump_dive"):
            for k_act in range(0, 14):
                for aim_x in (1565.5, 1610.0, 1520.0):
                    jc.restore_mutable(jp_gen, jg, sn1075)
                    tail = []
                    for k in range(n_us):
                        p = us_pads[u_ent + 1075 + k]
                        jg.step_game(p); tail.append(p)
                    r_bc1 = None
                    for k in range(52):
                        if sj.coins >= 93:
                            r_bc1 = 1075 + len(tail); break
                        sx, sy = steer(sj, aim_x, 254.0)
                        fv = math.hypot(sj.vel[0], sj.vel[2])
                        btn = 0
                        if sj.action in (0x00880456, 0x0080045a):
                            btn = 0x8000
                        elif p1_mode == "lj":
                            if sj.action == 0x04000440 and k == k_act: btn = 0x2000
                            elif sj.action in (0x00800459, 0x04808459, 0x00000478, 0x00000479) or (sj.action == 0x04000440 and k == k_act + 1): btn = 0xA000
                        elif p1_mode == "dive":
                            if sj.action == 0x04000440 and k >= k_act and fv > 24: btn = 0x4000
                        elif p1_mode == "jump_dive":
                            if sj.action == 0x04000440 and k == k_act: btn = 0x8000
                            elif (sj.action & 0x800) and k == k_act + 3: btn = 0x4000
                        p = GamePad(btn, sx, sy)
                        jg.step_game(p); tail.append(p)
                    if r_bc1 is not None and sj.pos[1] >= 2500 and r_bc1 <= 1118:
                        p1_cands.append((r_bc1, (n_us, p1_mode, k_act, aim_x), list(tail), jc.dump_mutable(jp_gen, jg), sj.pos, math.hypot(sj.vel[0], sj.vel[2]), sj.action))

    p1_cands.sort(key=lambda x: x[0])
    print(f"Found {len(p1_cands)} fast BC#1 candidates! Top 5:", flush=True)
    for c in p1_cands[:5]:
        print(f"  r_bc1={c[0]} cfg={c[1]} pos={tuple(round(v,1) for v in c[4])} fv={c[5]:.1f} act={hex(c[6])}", flush=True)

    # Deduplicate by (r_bc1, round(x/20), round(z/20), act)
    seen = set(); top_p1 = []
    for c in p1_cands:
        key = (c[0], int(c[4][0]//20), int(c[4][2]//20), c[6])
        if key not in seen:
            seen.add(key); top_p1.append(c)
        if len(top_p1) >= 20: break

    best_s1 = None
    cnt = [0, 0, 0, 0]
    for r_bc1, cfg1, tail1, sn1, _, _, _ in top_p1:
        for p2_mode in ("dive", "lj", "run_jump"):
            for d_trig in (0, 2, 5, 8, 12):
                jc.restore_mutable(jp_gen, jg, sn1)
                tail2 = list(tail1)
                r_rc8 = None
                gnd = 0
                for k in range(65):
                    if sj.red_coins >= 8:
                        r_rc8 = 1075 + len(tail2); break
                    tx, tz = (1640.0, 1120.0) if sj.pos[2] < 980 else (1277.0, 1350.0)
                    sx, sy = steer(sj, tx, tz)
                    fv = math.hypot(sj.vel[0], sj.vel[2])
                    d8 = math.hypot(sj.pos[0] - 1277.0, sj.pos[2] - 1350.0)
                    btn = 0
                    if sj.action in (0x00880456, 0x0080045a):
                        btn = 0x8000
                    elif sj.action == 0x04000440:
                        gnd += 1
                        if p2_mode == "dive" and gnd >= d_trig and fv > 24 and d8 > 140:
                            btn = 0x4000
                        elif p2_mode == "lj":
                            if gnd == d_trig + 1 and fv > 16 and d8 > 220: btn = 0x2000
                            elif gnd >= d_trig + 2 and fv > 16 and d8 > 220: btn = 0xA000
                        elif p2_mode == "run_jump" and d8 < 180:
                            btn = 0x8000
                    elif sj.action in (0x00800459, 0x04808459, 0x00000478, 0x00000479):
                        btn = 0xA000
                    p = GamePad(btn, sx, sy)
                    jg.step_game(p); tail2.append(p)
                if r_rc8 is None or sj.pos[1] < 2480:
                    continue
                cnt[0] += 1

                # Phase 3: RC#8 -> BC#2 (985.0, 1771.5) — land ON GROUND at BC#2 so 100c star spawns low (y~2700) -> 1f ground-pound land!
                sn_rc8 = jc.dump_mutable(jp_gen, jg)
                base_rc8 = list(tail2)
                for p3_dive in (False, True):
                    jc.restore_mutable(jp_gen, jg, sn_rc8)
                    tail3 = list(base_rc8)
                    r_c100 = None
                    for k in range(180):
                        if sj.coins >= 100:
                            r_c100 = 1075 + len(tail3); break
                        if sj.time_stop != 0:
                            p = GamePad(0, 0, 0)
                        else:
                            sx, sy = steer(sj, 985.0, 1771.5)
                            d2 = math.hypot(sj.pos[0] - 985.0, sj.pos[2] - 1771.5)
                            btn = 0x8000 if sj.action in (0x00880456, 0x0080045a) else 0
                            if p3_dive and sj.action == 0x04000440 and math.hypot(sj.vel[0], sj.vel[2]) > 24 and d2 > 340:
                                btn = 0x4000
                            p = GamePad(btn, sx, sy)
                        jg.step_game(p); tail3.append(p)
                    if r_c100 is None or sj.pos[1] < 2480:
                        continue
                    cnt[1] += 1

                    # Phase 4: Wait out 100c cutscene + jump+GP into low 100c star + mash dance/dialog!
                    sn_c100 = jc.dump_mutable(jp_gen, jg)
                    base_c100 = list(tail3)
                    for gp_k in (0, 1, 2, 3):
                        jc.restore_mutable(jp_gen, jg, sn_c100)
                        tail4 = list(base_c100)
                        grabbed = False
                        r_st16 = 0
                        air_k = 0
                        for k in range(200):
                            if sj.stars >= 16:
                                grabbed = True; r_st16 = 1075 + len(tail4); break
                            if sj.time_stop != 0:
                                p = GamePad(0, 0, 0)
                            else:
                                st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                                if st100:
                                    sx, sy = steer(sj, st100[0][0], st100[0][2], 127.0)
                                    d2 = math.hypot(st100[0][0] - sj.pos[0], st100[0][2] - sj.pos[2])
                                    on_g = sj.action in (0x0c400201, 0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000445)
                                    if on_g:
                                        air_k = 0
                                        btn = 0x8000 if d2 < 180.0 else 0
                                    elif sj.action in (0x03000880, 0x03000881, 0x01000880):
                                        air_k += 1
                                        if gp_k > 0 and air_k == gp_k and d2 < 90.0:
                                            btn = 0x2000 # Z ground-pound straight down into star!
                                        else:
                                            btn = 0x8000 if sj.vel[1] > 0.0 else 0
                                    elif sj.action in (0x00880456, 0x0080045a):
                                        btn = 0x8000
                                    else:
                                        btn = 0
                                    p = GamePad(btn, sx, sy)
                                else:
                                    p = GamePad(0, 0, 0)
                            jg.step_game(p); tail4.append(p)
                        if not grabbed:
                            continue
                        cnt[2] += 1
                        r_post = None
                        for k in range(200):
                            if sj.time_stop == 0 and sj.action == 0x0c400201 and k > 40:
                                r_post = 1075 + len(tail4); break
                            btn = 0x8000 if (sj.time_stop != 0 and k % 2 == 0) else 0
                            p = GamePad(btn, 0, 0)
                            jg.step_game(p); tail4.append(p)
                        if r_post is None:
                            continue
                        cnt[3] += 1
                        if best_s1 is None or r_post < best_s1[0]:
                            best_s1 = (r_post, r_bc1, r_rc8, r_c100, (cfg1, p2_mode, d_trig, p3_dive, gp_k), list(tail4), sj.pos)
                            print(f"  *** NEW BEST Stage1: post100=r{r_post} (fast14=r1527, saved {1527-r_post:+d}f!) | bc1=r{r_bc1} rc8=r{r_rc8} c100=r{r_c100} st16=r{r_st16} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
    print("Phase counts (rc8, c100, st16_frames, post100):", cnt, flush=True)

    if best_s1 is None:
        print("NO Stage 1 found!")
        return
    r_post, r_bc1, r_rc8, r_c100, cfg, tail1, pos_post = best_s1
    post16_pads = list(fast14[:j_ent + 1076]) + tail1
    out_p = os.path.join(WORK, "seed_v014_fast2_post16.m64")
    jc.save_m64(out_p, hdr, post16_pads)
    print(f"\nSaved {out_p} len={len(post16_pads)} (r_post={r_post}, {1527-r_post:+d}f vs fast14!) in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
