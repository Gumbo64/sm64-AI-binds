#!/usr/bin/env python3
"""Curved approach r=45..100 so Mario enters Koopa's 360u talk radius at (-4235, 5500)
heading ENE -> JP's 1 extra slide frame lands Mario AT EXACT US (-4191.8, 5523.7) with
fv ~ 50.6 and koopa_yaw ~ -5790 -> replay US 7310M inputs -> Koopa clears bridge (-45f!)!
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

    for p in w19[:J_ENT + 45]: jg.step_game(p)
    sn45 = jc.dump_mutable(gen_j, jg)
    for p in us[:U_ENT + 202]: ug.step_game(p)
    snu202 = jc.dump_mutable(gen_u, ug)

    def koopa_yaw(): return struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0xC8, 4))[0]
    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))
    def mario_fv():  return struct.unpack("<f", jg.read_memory(FV_ADDR, 4))[0]

    # Sweep: steer slightly north/west during dive-roll (r=50..75), then curve ENE (r=82..100)
    # Remember: in w19, Mario's lakitu_yaw looks roughly north/west so stick (-71, +33) moves ENE (-x? No, +x, -z!).
    # Wait: at r=75..98, stick=(-71, +33) moved dx=+47, dz=-20 (ESE!). So more +sy moves MORE NORTH (-z), more -sy moves MORE SOUTH (+z)!
    # To hit (-4235, 5500) -> (-4191, 5523), we want to start MORE NORTH (-z) at r=55..80, then curve SOUTH (+z) at r=85..100!
    cands = []
    for ds1_x, ds1_y in ((0, 30), (0, 50), (15, 40), (20, 60), (-20, 40), (10, 25), (30, 50)):
        for r1 in (50, 56, 62, 68):
            for ds2_x, ds2_y in ((0, -40), (0, -70), (0, -100), (-20, -60), (-20, -90), (20, -60), (0, 0)):
                for r2 in (84, 88, 92):
                    jc.restore_mutable(gen_j, jg, sn45)
                    seg = []
                    ts_on = ts_off = None
                    for r in range(45, 222):
                        wp = w19[J_ENT + r]
                        sx, sy = wp.stick_x, wp.stick_y
                        if r1 <= r < r1 + 14:
                            sx = max(-128, min(127, sx + ds1_x))
                            sy = max(-128, min(127, sy + ds1_y))
                        elif r2 <= r < 101:
                            sx = max(-128, min(127, sx + ds2_x))
                            sy = max(-128, min(127, sy + ds2_y))
                        p = GamePad(wp.button, sx, sy)
                        jg.step_game(p); seg.append(p)
                        if ts_on is None and sj.time_stop != 0: ts_on = r
                        if ts_on is not None and ts_off is None and sj.time_stop == 0:
                            ts_off = r; break
                    if ts_on is not None and ts_off is not None and ts_off <= 214:
                        yw = koopa_yaw(); fv = mario_fv()
                        dp = math.hypot(sj.pos[0] - (-4191.8), sj.pos[2] - 5523.7)
                        if -6050 <= yw <= -5550 and fv >= 48.0 and dp < 45.0:
                            sc = dp + abs(fv - 50.65) * 6.0 + abs(yw - (-5790)) * 0.03 + (ts_off - 213) * 15.0
                            cands.append((sc, ts_off, yw, fv, dp, sj.pos, (r1, ds1_x, ds1_y, r2, ds2_x, ds2_y), list(seg), jc.dump_mutable(gen_j, jg)))

    cands.sort(key=lambda c: c[0])
    print(f"Found {len(cands)} curved-approach US-match candidates in {time.time()-t0:.1f}s! Top 10:", flush=True)
    for c in cands[:10]:
        print(f"  sc={c[0]:5.1f} ts={c[1]} yw={c[2]:6d} fv={c[3]:5.2f} dp={c[4]:4.1f} pos=({c[5][0]:.1f},{c[5][2]:.1f}) cfg={c[6]}", flush=True)

    # Test US replay + gentle PD on top 15!
    for idx, (sc, ts_off, yw, fv, dp, pos0, cfg, seg1, sn_ts) in enumerate(cands[:15]):
        for pd in ((0.0, 0.0, 0.0), (0.6, 0.08, 16.0), (1.0, 0.12, 26.0), (1.6, 0.18, 40.0), (2.2, 0.25, 55.0)):
            jc.restore_mutable(gen_j, jg, sn_ts)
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
                if k == 170 and sj.pos[1] < 200:
                    ok = False; break
                if k == 400 and sj.pos[1] < 1500:
                    ok = False; break
                if k == 580:
                    pk580 = koopa_pos()
                    if pk580[2] > 1000:
                        ok = False; break
            if ok:
                pk = koopa_pos()
                kact = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0x14C, 4))[0]
                print(f"  *** HIT!! [#{idx} ts={ts_off} yw={yw} fv={fv:.1f} dp={dp:.1f} pd={pd}] @k=1855: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) c={sj.coins}/{su.coins} K=({pk[0]:.1f},{pk[1]:.1f},{pk[2]:.1f}) a={kact} k580_z={pk580[2]:.0f}", flush=True)
                if sj.coins >= 98 and sj.pos[1] > 4200 and pk[1] > 4200:
                    full = list(w19[:J_ENT + 45]) + seg1 + out_pads
                    jc.save_m64(f"{WORK}/seed_v019_fast_koopa_us.m64", hdr, full)
                    print(f"  *** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_us.m64 len={len(full)} in {time.time()-t0:.1f}s ***", flush=True)
                    return

    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
