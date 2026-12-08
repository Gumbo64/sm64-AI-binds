#!/usr/bin/env python3
"""Optimized V019 BoB:100c+S2 summit solver anchored bit-for-bit on scout-1/v018_to_v019_weld.m64[:24372+2040].
Improvements over 2,857f (-21f):
  1) Clean slow-approach pickup (no accidental dive at d=140!) -> grabs Bob-omb slot=63 ~8f earlier (r~2055 vs 2063!).
  2) Optional 0..8f SW carry + exact throw angle sweep (280..350 deg) + hop-delay sweep (r_hop=None or 2100..2116)
     -> lands coin right inside Koopa's 360u circle & close to S2 (3025, 4500, -4608) at r_talk=2116..2122 (-22..28f vs w19!).
  3) Optimal A/0 win-dialog & DIALOG_13 mash (dk>=2 / d_dk>=1) + TAS A->Z Ground-Pound star grab on BOTH st22 (100c) and st23 (S2)!
  4) Fast dive-rollout or direct walk to S2 after DIALOG_13!
"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
OUT  = f"{BASE}/runs/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

KOOPA_STOP = (3183.7, -4357.3)
S2_POS     = (3025.0, 4500.0, -4608.2)

def steer(s, tx, tz, mag=127.0):
    dx, dz = tx - s.pos[0], tz - s.pos[2]
    if dx*dx + dz*dz < 1e-9: return 0, 0
    rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx/m*mag)))), max(-128, min(127, int(round(sy/m*mag))))

def run_stage2(gen, jg, sj, sn_talk, r_talk, pads_talk, r0):
    best = None
    for ph in (0, 1):
        for s2_jump_d in (82.0, 96.0):
            for dive_s2 in (False, True):
                jc.restore_mutable(gen, jg, sn_talk)
                pads = list(pads_talk)
                dk = 0
                while dk < 80 and sj.time_stop != 0:
                    btn = 0x8000 if (dk >= 2 and (dk + ph) % 2 == 0) else 0
                    p = GamePad(btn, 0, 0)
                    jg.step_game(p); pads.append(p); dk += 1
                r_dlg_end = r0 + len(pads)
                r_c100 = r_st22 = r_st23 = r_l6 = d13_on = None
                d13_end_k = None
                for k2 in range(440):
                    r = r0 + len(pads)
                    if sj.stars >= 23 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                        r_l6 = r; break
                    if sj.stars >= 23:
                        p = GamePad(0x8000 if k2 % 2 == 0 else 0, 0, 0)
                    elif sj.stars == 22:
                        if sj.time_stop != 0:
                            if d13_on is None: d13_on = r
                            d_dk = r - d13_on
                            p = GamePad(0x8000 if (d_dk >= 1 and (d_dk + ph) % 2 == 0) else 0, 0, 0)
                        else:
                            if d13_end_k is None: d13_end_k = k2
                            sts = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f8a40]
                            if sts:
                                sx, sy = steer(sj, sts[0][0], sts[0][2])
                                d_s = math.hypot(sts[0][0] - sj.pos[0], sts[0][2] - sj.pos[2])
                                if sj.action == 0x03000880 and d_s < 110:
                                    btn = 0x2000 # TAS GP star grab!
                                elif d_s < s2_jump_d and sj.action in (0x0c400201, 0x04000440, 0x04000470):
                                    btn = 0x8000
                                elif dive_s2 and d_s > 130 and k2 - d13_end_k == 4 and sj.action == 0x04000440:
                                    btn = 0x4000 # fast dive toward S2!
                                elif sj.action == 0x00880456:
                                    btn = 0x8000 # rollout!
                                else:
                                    btn = 0
                                p = GamePad(btn, sx, sy)
                            else:
                                p = GamePad(0, 0, 0)
                    elif sj.coins >= 100:
                        if r_c100 is None: r_c100 = r
                        if sj.time_stop != 0:
                            p = GamePad(0, 0, 0)
                        else:
                            st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                            if st100:
                                sx, sy = steer(sj, st100[0][0], st100[0][2])
                                d_s = math.hypot(st100[0][0] - sj.pos[0], st100[0][2] - sj.pos[2])
                                if sj.action == 0x03000880 and d_s < 110:
                                    btn = 0x2000 # TAS GP star grab!
                                elif d_s < s2_jump_d and sj.action in (0x0c400201, 0x04000440, 0x04000470):
                                    btn = 0x8000
                                else:
                                    btn = 0
                                p = GamePad(btn, sx, sy)
                            else:
                                p = GamePad(0, 0, 0)
                    else:
                        cs2 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                        if cs2:
                            sx, sy = steer(sj, cs2[0][0], cs2[0][2])
                            d2 = math.hypot(cs2[0][0]-sj.pos[0], cs2[0][2]-sj.pos[2])
                            btn = 0x8000 if (cs2[0][1] > 4370 and d2 < 90) else 0
                            p = GamePad(btn, sx, sy)
                        else:
                            p = GamePad(0, 0, 0)
                    jg.step_game(p); pads.append(p)
                    if r_st22 is None and sj.stars >= 22: r_st22 = r0 + len(pads)
                    if r_st23 is None and sj.stars >= 23: r_st23 = r0 + len(pads)
                if r_l6 is not None:
                    dur = 296 + r_l6
                    if best is None or dur < best[0]:
                        best = (dur, r_talk, r_dlg_end, r_c100, r_st22, r_st23, r_l6, sj.rng, list(pads), (ph, s2_jump_d, dive_s2))
    return best

def main():
    t0 = time.time()
    hdr, w19 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    J_ENT = 24372; JP_P = jc.JP["gObjectPool"]
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    def obj_pos(sl): return struct.unpack("<fff", jg.read_memory(JP_P + sl * 0x260 + 0xA0, 12))

    r0 = 2040; f0 = J_ENT + r0
    for p in w19[:f0]: jg.step_game(p)
    sn40 = jc.dump_mutable(gen, jg)

    s1_hits = []
    # Sweep both pickup styles (clean slow-pickup vs direct) + SW carry 0..8f + throw ang + hop!
    for pick_slow in (True, False):
        for sb in (0, 4, 8):
            for ang_deg in range(285, 355, 5):
                ang = math.radians(ang_deg % 360)
                for r_hop in (None, 2104, 2107, 2110, 2113, 2115):
                    jc.restore_mutable(gen, jg, sn40)
                    pads = []
                    holding = False; hold_k = 0; thrown = False; r_talk = None; r_pick = None
                    for k in range(100):
                        r = r0 + k
                        if sj.coins >= 100: break
                        if sj.time_stop != 0: r_talk = r; break
                        bx, by, bz = obj_pos(63)
                        if not thrown:
                            low = sj.action & 0xfff
                            if low in (0x383, 0x207, 0x588, 0x442):
                                if not holding: r_pick = r
                                holding = True
                            if holding:
                                if low in (0x207, 0x442): hold_k += 1
                                if hold_k <= sb:
                                    sx, sy = steer(sj, 2650.0, -4150.0); btn = 0
                                else:
                                    tx, tz = sj.pos[0] + 500*math.cos(ang), sj.pos[2] + 500*math.sin(ang)
                                    sx, sy = steer(sj, tx, tz)
                                    btn = 0x4000 if (low in (0x207, 0x442) and (hold_k - sb) % 2 == 1) else 0
                                if hold_k > sb and low not in (0x383, 0x207, 0x588, 0x442): thrown = True
                            else:
                                d_b = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
                                if pick_slow:
                                    mag = 35.0 if d_b < 115 else 127.0
                                    sx, sy = steer(sj, bx, bz, mag)
                                    btn = 0x4000 if (d_b < 105 and sj.action == 0x04000440 and k % 2 == 0) else 0
                                else:
                                    sx, sy = steer(sj, bx, bz, 127.0)
                                    btn = 0x4000 if (d_b < 145 and sj.action == 0x04000440 and k % 2 == 0) else 0
                        else:
                            cs = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                            if cs:
                                cx, cy, cz = cs[0]
                                vx, vz = KOOPA_STOP[0] - cx, KOOPA_STOP[1] - cz
                                vm = max(math.hypot(vx, vz), 1e-6)
                                wx, wz = cx + vx/vm * 60.0, cz + vz/vm * 60.0
                            else:
                                wx, wz = 2940.0 + 480.0*math.cos(ang), -4370.0 + 480.0*math.sin(ang)
                            dk = math.hypot(wx - KOOPA_STOP[0], wz - KOOPA_STOP[1])
                            if dk > 350.0:
                                wx = KOOPA_STOP[0] + (wx - KOOPA_STOP[0]) * (344.0 / dk)
                                wz = KOOPA_STOP[1] + (wz - KOOPA_STOP[1]) * (344.0 / dk)
                            dt = math.hypot(wx - sj.pos[0], wz - sj.pos[2])
                            sx, sy = steer(sj, wx, wz, min(127.0, max(40.0, dt * 3.0))) if dt > 8.0 else (0, 0)
                            btn = 0x8000 if (r_hop is not None and r == r_hop) else 0
                        p = GamePad(btn, sx, sy)
                        jg.step_game(p); pads.append(p)
                    if r_talk is not None and r_talk <= 2128 and sj.coins == 99:
                        cs = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                        if cs:
                            cx, cy, cz = cs[0]
                            dc = math.hypot(cx - sj.pos[0], cz - sj.pos[2])
                            ds2 = math.hypot(cx - S2_POS[0], cz - S2_POS[2])
                            if dc < 105.0:
                                sc = (r_talk - 2116) * 20.0 + ds2 * 0.55 + dc * 0.9
                                s1_hits.append((sc, r_talk, dc, ds2, r_pick, (pick_slow, sb, ang_deg % 360, r_hop), list(pads), jc.dump_mutable(gen, jg)))

    s1_hits.sort(key=lambda x: x[0])
    print(f"Stage 1: {len(s1_hits)} hits (r_talk<=2128 & dc<105u)! Top 12:", flush=True)
    for h in s1_hits[:12]:
        print(f"  sc={h[0]:5.1f} r_talk={h[1]} (-{2144-h[1]}f!) dc={h[2]:5.1f} ds2={h[3]:5.1f} pick={h[4]} cfg={h[5]}", flush=True)

    best_all = None
    for idx, (sc, r_talk, dc, ds2, r_pick, cfg, pads1, sn_talk) in enumerate(s1_hits[:24]):
        res = run_stage2(gen, jg, sj, sn_talk, r_talk, pads1, r0)
        if res is not None:
            if best_all is None or res[0] < best_all[0]:
                best_all = (*res, cfg)
                dur, rt, rde, rc, rs22, rs23, rl6, erng, _, s2m, tag = best_all
                print(f"  *** NEW BEST V019: dur={dur}f (US=2769f, {dur-2769:+d}f! w19=2878f, {dur-2878:+d}f!!) | talk=r{rt} dlg=r{rde} c100=r{rc} st22=r{rs22} st23=r{rs23} l6=r{rl6} tag={tag} s2={s2m}", flush=True)

    if best_all is None:
        print(f"No complete V019 found in {time.time()-t0:.1f}s!", flush=True)
        return
    dur, rt, rde, rc, rs22, rs23, rl6, erng, tail_best, s2m, tag = best_all
    if dur < 2857:
        full_pads = list(w19[:f0]) + tail_best
        out_p = f"{OUT}/v019_bob_100c_s2_welded_fast.m64"
        jc.save_m64(out_p, hdr, full_pads)
        print(f"\nSAVED NEW RECORD {out_p} len={len(full_pads)} dur={dur}f ({dur-2769:+d}f vs US, {dur-2878:+d}f vs w19!!) end_rng=0x{erng:04x} tag={tag} s2={s2m} in {time.time()-t0:.1f}s", flush=True)
    else:
        print(f"\nBest was {dur}f (not faster than 2857f) in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
