#!/usr/bin/env python3
"""Build ultra-fast Frame-0 JP V014 on the 18,266f welded prefix (prefix_v013_fast_18266.m64):
  1) 296f zero-cost hub -> L24A2 rng=0x7082 -> dk=-8 -> BC#1=(2059.8, 2556.0, -885.7), BC#2=(1120.0, 2560.0, 1569.8)
  2) r=1037..1091: LJ + late west-steer onto flat deck BC#1 (c=93, y=2560.0, act=0x479)
  3) r=1091..1185: Fast corridor -> jump/dive across gap -> tangential ACT_WALKING (or dive) into RC#8 -> +4f BC#2 CUTSCENE CANCEL (-115f!)
  4) r=1185..1435: Instant jump/backflip into 100c star right after ts=0 -> JP dance+dialog -> post100 at y=2560
  5) r=1435..1630: 41f single-LJ air-brake steep-slope S4 mega-jump -> S4 (4552.9, 256.0, 2457.2) -> L6A1!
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
S4_X, S4_Y, S4_Z = 4552.9, 256.0, 2457.2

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
    f0 = j_ent + r0 # 19,599

    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed[:f0]: jg.step_game(p)
    sn0 = jc.dump_mutable(gen, jg)

    # ── Stage 1: r=1037..1091 flat-deck BC#1 landings ──
    bc1_hits = []
    for ang_deg in (88, 90, 92, 94):
        rad = math.radians(ang_deg)
        tx0, tz0 = 1211.2 + 2500.0 * math.sin(rad), -2552.3 + 2500.0 * math.cos(rad)
        for k_sw in (35, 38, 41):
            jc.restore_mutable(gen, jg, sn0)
            tail = []; r_bc1 = None
            for k in range(58):
                if sj.coins >= 93: r_bc1 = r0 + len(tail); break
                if sj.pos[1] < 2450: break
                tx, tz = (tx0, tz0) if k < k_sw else (1950.0, -850.0)
                sx, sy = steer(sj, tx, tz)
                btn = 0x2000 if k == 1 else (0xA000 if k == 2 else 0)
                p = GamePad(btn, sx, sy)
                jg.step_game(p); tail.append(p)
            if r_bc1 is not None and sj.coins == 93 and sj.pos[1] >= 2558.0:
                bc1_hits.append((r_bc1, (ang_deg, k_sw), list(tail), jc.dump_mutable(gen, jg), sj.pos, math.hypot(sj.vel[0], sj.vel[2])))
    bc1_hits.sort(key=lambda h: (h[0], -h[5]))
    print(f"Stage 1: {len(bc1_hits)} flat-deck BC#1 hits", flush=True)

    # ── Stage 2: Fast corridor -> cross gap via JUMP (so Mario hits RC#8 -> +4f BC#2 WALKING on y=2560!) OR DIVE! ──
    c100_hits = []
    for r_bc1, cfg1, tail1, sn1, _, _ in bc1_hits[:4]:
        # Mode A: Regular A-jump over the gap at x=1660..1710 -> land at (1320, 1280..1360) -> walk tangentially through RC#8 -> +4f BC#2 in ACT_WALKING!
        for corr_lj in (True, False):
            for z_turn in (860.0, 960.0, 1060.0, 1160.0):
                for x_jmp in (1720.0, 1680.0, 1655.0):
                    for land_x, land_z in ((1280.0, 1210.0), (1220.0, 1230.0), (1180.0, 1280.0), (1340.0, 1440.0), (1240.0, 1440.0)):
                        for atk_post in ("walk", "dive"):
                            jc.restore_mutable(gen, jg, sn1)
                            tail = list(tail1)
                            r_rc8 = None; r_c100 = None; jumped = False; z_wait = 0
                            for k in range(130):
                                if sj.coins >= 100 and sj.red_coins >= 8:
                                    r_c100 = r0 + len(tail); break
                                x, y, z = sj.pos
                                if y < 2450 or sj.time_stop != 0: break
                                if sj.red_coins < 8:
                                    if z < z_turn: tx, tz = 1940.0, z_turn + 180.0
                                    elif x > 1360: tx, tz = land_x, land_z
                                    else:
                                        # Graze RC8 tangentially toward BC2!
                                        if math.hypot(x - land_x, z - land_z) > 90 and z < land_z + 30:
                                            tx, tz = land_x, land_z
                                        else:
                                            tx, tz = 1230.0, 1410.0
                                else:
                                    if r_rc8 is None: r_rc8 = r0 + len(tail)
                                    tx, tz = BC2_X, BC2_Z
                                sx, sy = steer(sj, tx, tz)
                                fv = math.hypot(sj.vel[0], sj.vel[2])
                                btn = 0
                                if corr_lj and z < z_turn - 150 and z > -350 and z < 300:
                                    if sj.action in (0x479, 0x478, 0x800459, 0x4808459): btn = 0xA000; z_wait = 0
                                    elif sj.action == 0x4000440 and fv > 18:
                                        if z_wait == 0: btn = 0x2000; z_wait = 1
                                        else: btn = 0xA000; z_wait = 0
                                elif not jumped and z >= z_turn - 40 and x <= x_jmp and sj.action == 0x4000440:
                                    btn = 0x8000; jumped = True
                                elif jumped and sj.action in (0x03000880, 0x03000881) and sj.vel[1] > 0:
                                    btn = 0x8000
                                elif sj.red_coins >= 8 and atk_post == "dive" and sj.action == 0x4000440 and fv > 20:
                                    btn = 0x4000
                                p = GamePad(btn, sx, sy)
                                jg.step_game(p); tail.append(p)
                            if r_c100 is not None and r_rc8 is not None and (r_c100 - r_rc8) == 4 and sj.pos[1] >= 2555.0:
                                c100_hits.append((r_c100, sj.action, r_bc1, r_rc8, ("jump", corr_lj, z_turn, x_jmp, (land_x, land_z), atk_post), list(tail), jc.dump_mutable(gen, jg), sj.pos))

        # Mode B: Also keep fast gap-dive exact dt=+4f on flat deck y=2560!
        for corr_lj in (True, False):
            for z_turn in (950.0, 1050.0, 1150.0):
                for x_dive in (1760.0, 1720.0, 1680.0):
                    for aim_x, aim_z in ((1175.0, 1495.0), (1215.0, 1450.0)):
                        jc.restore_mutable(gen, jg, sn1)
                        tail = list(tail1); r_rc8 = None; r_c100 = None; d_done = False; z_wait = 0
                        for k in range(120):
                            if sj.coins >= 100 and sj.red_coins >= 8: r_c100 = r0 + len(tail); break
                            x, y, z = sj.pos
                            if y < 2450 or sj.time_stop != 0: break
                            if sj.red_coins < 8:
                                tx, tz = (1940.0, z_turn + 180.0) if z < z_turn else (aim_x, aim_z)
                            else:
                                if r_rc8 is None: r_rc8 = r0 + len(tail)
                                tx, tz = BC2_X, BC2_Z
                            sx, sy = steer(sj, tx, tz)
                            fv = math.hypot(sj.vel[0], sj.vel[2])
                            btn = 0
                            if corr_lj and z < z_turn - 150 and z > -350 and z < 300:
                                if sj.action in (0x479, 0x478, 0x800459, 0x4808459): btn = 0xA000; z_wait = 0
                                elif sj.action == 0x4000440 and fv > 18:
                                    if z_wait == 0: btn = 0x2000; z_wait = 1
                                    else: btn = 0xA000; z_wait = 0
                            elif not d_done and z >= z_turn - 60 and x <= x_dive and sj.action == 0x4000440:
                                btn = 0x4000; d_done = True
                            p = GamePad(btn, sx, sy)
                            jg.step_game(p); tail.append(p)
                        if r_c100 is not None and r_rc8 is not None and (r_c100 - r_rc8) == 4 and sj.pos[1] >= 2555.0:
                            c100_hits.append((r_c100, sj.action, r_bc1, r_rc8, ("dive", corr_lj, z_turn, x_dive, (aim_x, aim_z)), list(tail), jc.dump_mutable(gen, jg), sj.pos))

    # Prefer ACT_WALKING (0x4000440) / non-dive-slide first, then earliest r_c100!
    c100_hits.sort(key=lambda h: (h[1] in (0x880456, 0x188088a), h[0], -h[7][0]))
    seen = set(); top_c100 = []
    for h in c100_hits:
        key = (h[0], h[1], int(h[7][0]//20), int(h[7][2]//20))
        if key not in seen: seen.add(key); top_c100.append(h)
        if len(top_c100) >= 24: break
    print(f"Stage 2: {len(c100_hits)} EXACT dt=+4f flat-deck c100 hits! Top 10:", flush=True)
    for h in top_c100[:10]:
        print(f"  r_c100={h[0]} act=0x{h[1]:x} rc8=r{h[3]} pos={tuple(round(v,1) for v in h[7])} cfg={h[4]}", flush=True)
    if not top_c100: return

    # ── Stage 3: Instant jump/backflip/sideflip into 100c star right after 101f cutscene! ──
    post_hits = []
    for r_c100, act_c, r_bc1, r_rc8, cfg2, tail2, sn2, _ in top_c100:
        jc.restore_mutable(gen, jg, sn2)
        t_ts = list(tail2)
        seen_ts = (sj.time_stop != 0)
        for _ in range(135):
            if sj.time_stop != 0: seen_ts = True
            elif seen_ts: break
            p = GamePad(0, 0, 0); jg.step_game(p); t_ts.append(p)
        if not seen_ts: continue
        sn_ts0 = jc.dump_mutable(gen, jg)

        for strat in ("instant_jump", "backflip", "sideflip", "brake_jump", "dive_roll"):
            jc.restore_mutable(gen, jg, sn_ts0)
            tail = list(t_ts)
            grabbed = False; r_st16 = 0
            for k in range(95):
                if sj.stars >= 16: grabbed = True; r_st16 = r0 + len(tail); break
                if sj.pos[1] < 2450 or sj.time_stop != 0: break
                st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                if not st100:
                    p = GamePad(0, 0, 0)
                else:
                    tx, tz = st100[0][0], st100[0][2]
                    d2 = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                    sx, sy = steer(sj, tx, tz)
                    btn = 0; act = sj.action
                    if act in (0x00880456, 0x0080045a):
                        if strat == "dive_roll" and k == 0: btn = 0x8000
                        else: sx, sy = 0, 0
                    elif act in (0x0c400201, 0x0c008220, 0x0c008221):
                        if strat == "backflip" and d2 < 120:
                            sx, sy = 0, 0
                            btn = 0x2000 if act == 0x0c400201 else 0xA000
                        elif d2 < 160: btn = 0x8000
                    elif act in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000445, 0x00000479):
                        if strat == "backflip" and d2 < 90:
                            sx, sy = 0, 0; btn = 0x2000
                        elif strat == "instant_jump" and d2 < 150:
                            btn = 0x8000
                        elif strat == "sideflip":
                            if k < 2: sx, sy = steer(sj, sj.pos[0] + (sj.pos[0]-tx)*5, sj.pos[2] + (sj.pos[2]-tz)*5)
                            elif k < 5: btn = 0x8000
                            else: btn = 0x8000 if d2 < 150 else 0
                        elif d2 < 150:
                            btn = 0x8000
                    elif act in (0x03000880, 0x03000881, 0x01000880, 0x01000883, 0x010008a6):
                        btn = 0x8000 if sj.vel[1] > 0 else 0
                    p = GamePad(btn, sx, sy)
                jg.step_game(p); tail.append(p)
            if not grabbed: continue
            r_post = None
            for k in range(200):
                if sj.time_stop == 0 and sj.action == 0x0c400201 and k > 40:
                    r_post = r0 + len(tail); break
                btn = 0x8000 if (sj.time_stop != 0 and k % 2 == 0) else 0
                p = GamePad(btn, 0, 0); jg.step_game(p); tail.append(p)
            if r_post is not None and sj.pos[1] >= 2550.0:
                post_hits.append((r_post, r_c100, r_st16, strat, sj.pos, list(tail), jc.dump_mutable(gen, jg)))
    post_hits.sort(key=lambda h: (h[0], -h[4][0]))
    seen = set(); top_post = []
    for h in post_hits:
        key = (h[0], int(h[4][0]//20), int(h[4][2]//20))
        if key not in seen: seen.add(key); top_post.append(h)
        if len(top_post) >= 6: break
    print(f"Stage 3: {len(post_hits)} post100 hits! Top 6 (fast2 was r1503!):", flush=True)
    for h in top_post[:6]:
        print(f"  *** r_post={h[0]} (saved {1503-h[0]:+d}f vs fast2!!) c100=r{h[1]} st16=r{h[2]} ({h[3]}) pos={tuple(round(v,1) for v in h[4])}", flush=True)
    if not top_post: return

    jc.save_m64(f"{WORK}/seed_v014_welded_post16.m64", hdr, list(seed[:f0]) + top_post[0][5])

    # ── Stage 4: 41f single-LJ air-brake steep-slope S4 mega-jump -> S4 (4552.9, 256.0, 2457.2) -> L6A1! ──
    best_l6 = None
    for r_post, r_c100, r_st16, strat, pos_post, tail_p, sn_p in top_post[:4]:
        slope_entries = []
        for n_run in (3, 4, 5, 6, 7, 8):
            for aim_z in (1060.0, 1090.0, 1120.0, 1155.0, 1190.0):
                for k_brk in (18, 22, 26, 30, 99):
                    for brk_mag in (0.0, 60.0, 127.0):
                        jc.restore_mutable(gen, jg, sn_p)
                        t4 = []
                        for k in range(58):
                            x, y, z = sj.pos
                            if sj.action == 0x00840452 and x > 2050 and y > 1800 and y < 2520:
                                slope_entries.append((r_post + len(t4), list(t4), jc.dump_mutable(gen, jg), sj.pos))
                                break
                            if y < 1700: break
                            if k < k_brk:
                                sx, sy = steer(sj, 2000.0, aim_z)
                            elif sj.action == 0x3000888:
                                sx, sy = steer(sj, 1400.0, aim_z, brk_mag) if brk_mag > 0 else (0, 0)
                            else:
                                sx, sy = steer(sj, 2400.0, 1095.0)
                            btn = 0x2000 if k == n_run else (0xA000 if k == n_run + 1 else 0)
                            p = GamePad(btn, sx, sy)
                            jg.step_game(p); t4.append(p)
        slope_entries.sort(key=lambda e: (e[0], -e[3][1]))
        seen_s = set(); top_s = []
        for e in slope_entries:
            key = (e[0], int(e[3][0]//20), int(e[3][2]//20))
            if key not in seen_s: seen_s.add(key); top_s.append(e)
            if len(top_s) >= 24: break
        print(f"  Stage 4A (r_post={r_post}): {len(slope_entries)} slope entries (earliest r={top_s[0][0] if top_s else None}, +{top_s[0][0]-r_post if top_s else -1}f)", flush=True)

        best_s4 = None
        for r_sl, t4a, sn_s, _ in top_s:
            for k_jump in range(10, 26):
                for slide_aim_z in (1900.0, 2300.0, 2650.0, 3000.0):
                    for air_mode in ("direct", "hold", "brake_late"):
                        jc.restore_mutable(gen, jg, sn_s)
                        t4b = list(t4a); hit_s4 = False; r_s4 = 0
                        for k in range(72):
                            if sj.stars >= 17: hit_s4 = True; r_s4 = r_post + len(t4b); break
                            if sj.pos[1] < 100: break
                            if k < k_jump:
                                sx, sy = steer(sj, 4600.0, slide_aim_z)
                                btn = 0
                            elif k == k_jump:
                                sx, sy = steer(sj, S4_X, S4_Z)
                                btn = 0x8000
                            else:
                                d2 = math.hypot(S4_X - sj.pos[0], S4_Z - sj.pos[2])
                                if air_mode == "direct":
                                    sx, sy = steer(sj, S4_X, S4_Z); btn = 0x8000 if sj.vel[1] > 0 else 0
                                elif air_mode == "hold":
                                    sx, sy = steer(sj, S4_X, S4_Z); btn = 0x8000
                                else:
                                    sx, sy = steer(sj, S4_X, S4_Z, 127.0 if d2 > 220 else 60.0)
                                    btn = 0x2000 if (d2 < 85 and sj.pos[1] > S4_Y + 95 and sj.vel[1] < 0) else (0x8000 if sj.vel[1] > 0 else 0)
                            p = GamePad(btn, sx, sy)
                            jg.step_game(p); t4b.append(p)
                        if hit_s4 and (best_s4 is None or r_s4 < best_s4[0]):
                            best_s4 = (r_s4, list(t4b), jc.dump_mutable(gen, jg))
        if best_s4 is None: continue
        r_s4, t4_best, sn_s4 = best_s4
        jc.restore_mutable(gen, jg, sn_s4)
        t_end = list(tail_p) + list(t4_best)
        r_l6 = None
        for k in range(260):
            if sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                r_l6 = r0 + len(t_end); break
            btn = 0x8000 if (k % 2 == 0) else 0
            p = GamePad(btn, 0, 0); jg.step_game(p); t_end.append(p)
        if r_l6 is not None:
            dur = 296 + r_l6
            print(f"  *** COMPLETE V014: dur={dur}f (US=1835f, {dur-1835:+d}f!! fast2=2031f, {dur-2031:+d}f!!) | total={len(v13f)+dur}f (chain/v014=20685f, {len(v13f)+dur-20685:+d}f!!) | post=r{r_post} st17=r{r_s4} l6=r{r_l6} rng=0x{sj.rng:04x}", flush=True)
            if best_l6 is None or dur < best_l6[0]:
                best_l6 = (dur, r_post, r_s4, r_l6, sj.rng, list(t_end))

    if best_l6 is None:
        print("No complete S4->L6A1 found!")
        return
    dur, r_post, r_s4, r_l6, end_rng, tail_final = best_l6
    full_pads = list(seed[:f0]) + tail_final
    out_p = f"{OUT}/v014_welded_fast.m64"
    jc.save_m64(out_p, hdr, full_pads)
    print(f"\nSAVED {out_p} len={len(full_pads)} dur={dur}f ({dur-1835:+d}f vs US, {len(full_pads)-20685:+d}f vs chain/v014!!) end_rng=0x{end_rng:04x} in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
