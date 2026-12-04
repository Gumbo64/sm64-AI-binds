#!/usr/bin/env python3
"""Test replaying US 7310M inputs (with exact Koopa yaw=-5790 + fv>=48 + closest pos to US (-4191.8, 5523.7))
from k=0..1860 so Mario hits k=164 wall-kick & k=353 BLJ ON TIME AND Koopa clears bridge at k=543 (-45f!).
"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    t0 = time.time()
    hdr, w19 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    _, us = jc.load_m64(jc.US_M64)
    J_ENT, U_ENT = 24372, 23701
    JP_P = jc.JP["gObjectPool"]
    FV_ADDR = jc.JP["gMarioStates"] + 0x54

    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)

    for p in w19[:J_ENT + 75]: jg.step_game(p)
    sn75 = jc.dump_mutable(gen_j, jg)
    for p in us[:U_ENT + 202]: ug.step_game(p)
    snu202 = jc.dump_mutable(gen_u, ug)

    def koopa_yaw(): return struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0xC8, 4))[0]
    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))
    def mario_fv():  return struct.unpack("<f", jg.read_memory(FV_ADDR, 4))[0]

    # Step 1: Scan r=78..100 stick tweaks preserving w19 buttons to match US pos (-4191.8, 5523.7), yaw=-5790, fv=49.6!
    # Also check what US fv is at U_ENT+202!
    us_fv = struct.unpack("<f", ug.read_memory(jc.US["gMarioStates"] + 0x54, 4))[0]
    print(f"US @ U_ENT+202: pos={tuple(round(v,1) for v in su.pos)} fv={us_fv:.2f} act=0x{su.action:x} lak={su.lakitu_yaw}", flush=True)

    cands = []
    for kb in range(82, 99):
        for nb in (2, 3, 4, 5, 6, 7):
            for sx, sy in ((-127, 0), (-127, -40), (-127, 40), (-90, -30), (-90, 30), (-60, 0), (-60, 40), (-40, 60), (-80, 60), (-100, 80), (-127, 80)):
                jc.restore_mutable(gen_j, jg, sn75)
                seg = []
                ts_on = ts_off = None
                for r in range(75, 222):
                    wp = w19[J_ENT + r]
                    if kb <= r < kb + nb:
                        p = GamePad(wp.button, sx, sy)
                    else:
                        p = wp
                    jg.step_game(p); seg.append(p)
                    if ts_on is None and sj.time_stop != 0: ts_on = r
                    if ts_on is not None and ts_off is None and sj.time_stop == 0:
                        ts_off = r; break
                if ts_on is not None and ts_off == 213:
                    yw = koopa_yaw(); fv = mario_fv()
                    dp = math.hypot(sj.pos[0] - (-4191.8), sj.pos[2] - 5523.7)
                    if -5950 <= yw <= -5600 and fv >= 46.5 and dp < 40.0:
                        sc = dp + abs(fv - us_fv) * 8.0 + abs(yw - (-5790)) * 0.04
                        cands.append((sc, yw, fv, dp, sj.pos, (kb, nb, sx, sy), list(seg), jc.dump_mutable(gen_j, jg)))

    cands.sort(key=lambda c: c[0])
    print(f"Found {len(cands)} US-match candidates! Top 10:", flush=True)
    for c in cands[:10]:
        print(f"  sc={c[0]:5.1f} yw={c[1]:6d} fv={c[2]:5.2f} dp_us={c[3]:4.1f} pos=({c[4][0]:.1f},{c[4][2]:.1f}) cfg={c[5]}", flush=True)

    # Step 2: Replay US inputs with camera rotation + optional gentle PD from k=0..1860!
    for idx, (sc, yw, fv, dp, pos0, cfg, seg1, sn214) in enumerate(cands[:15]):
        for pd in ((0.0, 0.0, 0.0), (0.8, 0.1, 18.0), (1.2, 0.15, 28.0), (1.8, 0.2, 42.0), (2.5, 0.3, 60.0)):
            jc.restore_mutable(gen_j, jg, sn214)
            jc.restore_mutable(gen_u, ug, snu202)
            out_pads = []
            kp, kd, cap = pd
            ok = True
            for k in range(1855):
                up = us[U_ENT + 202 + k]
                d_cam = ((su.lakitu_yaw - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                jp_pad = jc.turned_pad(up, d_cam) if abs(d_cam) >= 16 else up
                if cap > 0.0 and (up.stick_x != 0 or up.stick_y != 0) and sj.time_stop == 0:
                    ex = (su.pos[0] - sj.pos[0]) + kd * (su.vel[0] - sj.vel[0])
                    ez = (su.pos[2] - sj.pos[2]) + kd * (su.vel[2] - sj.vel[2])
                    emag = math.hypot(ex, ez)
                    if 0.6 < emag < 350.0:
                        a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                        corr = min(cap, kp * emag)
                        nsx = max(-127, min(127, int(round(jp_pad.stick_x + corr * math.sin(a)))))
                        nsy = max(-127, min(127, int(round(jp_pad.stick_y - corr * math.cos(a)))))
                        jp_pad = GamePad(jp_pad.button, nsx, nsy)
                ug.step_game(up)
                jg.step_game(jp_pad); out_pads.append(jp_pad)
                if k == 400 and sj.pos[1] < 1500:
                    ok = False; break
                if k == 580:
                    pk580 = koopa_pos()
                    if pk580[2] > 1000:
                        ok = False; break
            if ok:
                pk = koopa_pos()
                kact = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0x14C, 4))[0]
                print(f"  *** HIT! [#{idx} cfg={cfg} pd={pd}] @k=1855 (r={214+1855}): M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) c={sj.coins}/{su.coins} K=({pk[0]:.1f},{pk[1]:.1f},{pk[2]:.1f}) a={kact} k580_z={pk580[2]:.0f}", flush=True)
                if sj.coins == 99 and sj.pos[1] > 4200 and pk[1] > 4200:
                    full = list(w19[:J_ENT + 75]) + seg1 + out_pads
                    jc.save_m64(f"{WORK}/seed_v019_fast_koopa_us.m64", hdr, full)
                    print(f"  *** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_us.m64 len={len(full)} in {time.time()-t0:.1f}s ***", flush=True)
                    return
    print(f"No full hit yet in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
