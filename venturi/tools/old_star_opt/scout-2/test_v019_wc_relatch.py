#!/usr/bin/env python3
"""Relatch cfg=(89,6,-60,-30) (yw=-5790!) onto w19:
- k=166..172: raw w19[k-1] -> grabs Wing Cap (flags & 0x08)!
- k=173..227: d_cam + PD -> grabs all 5 coins (c=5!) and hits k=228 ACT_FLYING_TRIPLE_JUMP at dp<15u!
- k=228..1827: hits BLJ at k=307..354 -> Koopa clears k=543 bridge (-45f!) -> arrives at summit r=2058 with c=99!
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
    J_ENT = 24372; JP_P = jc.JP["gObjectPool"]
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    rg = gen.create_game(); sr = jc.FastState(rg, jc.JP)

    for p in w19[:J_ENT + 80]: jg.step_game(p)
    sn80 = jc.dump_mutable(gen, jg)
    for p in w19[:J_ENT + 214]: rg.step_game(p)

    ref_pos_pre=[]; ref_vel_pre=[]; ref_lak_pre=[]; ref_pos_post=[]; ref_act_post=[]
    for k in range(1835):
        ref_pos_pre.append(sr.pos); ref_vel_pre.append(sr.vel); ref_lak_pre.append(sr.lakitu_yaw)
        rg.step_game(w19[J_ENT + 214 + k])
        ref_pos_post.append(sr.pos); ref_act_post.append(sr.action)

    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))

    # Prefix to k=172 (just grabbed Wing Cap!)
    jc.restore_mutable(gen, jg, sn80)
    seg = []
    for r in range(80, 214):
        wp = w19[J_ENT + r]
        p = GamePad(wp.button, max(-128,min(127,wp.stick_x-60)), max(-128,min(127,wp.stick_y-30))) if 89<=r<95 else wp
        jg.step_game(p); seg.append(p)
    yw = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0xC8, 4))[0]
    for k in range(173):
        if k <= 165:
            wp = w19[J_ENT + 214 + k]
            p = GamePad(wp.button & ~0x8000, wp.stick_x, wp.stick_y) if k == 165 else wp
        else:
            p = w19[J_ENT + 214 + k - 1]
        jg.step_game(p); seg.append(p)
    fl172 = struct.unpack("<I", jg.read_memory(jc.JP["gMarioStates"]+0x04, 4))[0]
    sn173 = jc.dump_mutable(gen, jg)
    seg173 = list(seg)
    print(f"Prefix @k=173: yw={yw} flags=0x{fl172:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ref=({ref_pos_post[171][0]:.1f},{ref_pos_post[171][1]:.1f},{ref_pos_post[171][2]:.1f})", flush=True)

    best_dp301 = 9999.0
    for k_end in (200, 212, 226):
        for kp1, kd1, cap1 in ((0.6, 0.08, 25.0), (1.0, 0.12, 40.0), (1.5, 0.18, 60.0), (2.2, 0.25, 85.0), (3.0, 0.30, 110.0)):
            for kp2, cap2 in ((0.0, 0.0), (0.8, 20.0), (1.5, 35.0), (2.2, 55.0)):
                jc.restore_mutable(gen, jg, sn173)
                pads = list(seg173)
                ok = True
                act228 = 0
                dp228 = dp301 = dp401 = 9999.0
                pk580 = (0,0,9999)
                c228 = 0
                for k in range(173, 1827):
                    kr = k - 1
                    wp = w19[J_ENT + 214 + kr]
                    d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                    jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                    if k <= k_end:
                        ex = (ref_pos_pre[kr][0] - sj.pos[0]) + kd1 * (ref_vel_pre[kr][0] - sj.vel[0])
                        ez = (ref_pos_pre[kr][2] - sj.pos[2]) + kd1 * (ref_vel_pre[kr][2] - sj.vel[2])
                        emag = math.hypot(ex, ez)
                        if 0.6 < emag < 500.0:
                            a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                            corr = min(cap1, kp1 * emag)
                            nsx = jp_pad.stick_x + corr * math.sin(a)
                            nsy = jp_pad.stick_y - corr * math.cos(a)
                            if 196 <= k <= 227:
                                m = max(abs(nsx), abs(nsy), 1e-6)
                                if m < 120.0:
                                    nsx = nsx / m * 127.0; nsy = nsy / m * 127.0
                            jp_pad = GamePad(jp_pad.button, max(-127,min(127,int(round(nsx)))), max(-127,min(127,int(round(nsy)))))
                    elif cap2 > 0.0 and sj.time_stop == 0 and (wp.stick_x != 0 or wp.stick_y != 0) and (k < 228 or k >= 285):
                        ex = (ref_pos_pre[kr][0] - sj.pos[0]) + 0.1 * (ref_vel_pre[kr][0] - sj.vel[0])
                        ez = (ref_pos_pre[kr][2] - sj.pos[2]) + 0.1 * (ref_vel_pre[kr][2] - sj.vel[2])
                        emag = math.hypot(ex, ez)
                        if 0.6 < emag < 300.0:
                            a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                            corr = min(cap2, kp2 * emag)
                            jp_pad = GamePad(jp_pad.button, max(-127,min(127,int(round(jp_pad.stick_x+corr*math.sin(a))))), max(-127,min(127,int(round(jp_pad.stick_y-corr*math.cos(a))))))
                    jg.step_game(jp_pad); pads.append(jp_pad)
                    if k == 228:
                        act228 = sj.action; c228 = sj.coins
                        dp228 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                        if act228 != 0x03000894:
                            ok = False; break
                    if k == 301:
                        dp301 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                    if k == 401:
                        dp401 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                        if sj.pos[1] < 1500: ok = False; break
                    if k == 580:
                        pk580 = koopa_pos()
                if act228 == 0x03000894 and (dp301 < best_dp301 or ok or dp228 < 40.0):
                    if dp301 < best_dp301: best_dp301 = dp301
                    pk = koopa_pos()
                    print(f"HIT! kend={k_end} p1=({kp1},{cap1}) p2=({kp2},{cap2}) | c228={c228} dp228={dp228:5.1f} dp301={dp301:5.1f} dp401={dp401:6.1f} ok={ok} k580z={pk580[2]:5.0f} | @2041: c={sj.coins} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) K=({pk[0]:.0f},{pk[1]:.0f},{pk[2]:.0f})", flush=True)
                    if ok and sj.coins >= 98 and sj.pos[1] > 4200 and pk580[2] < 1000:
                        full = list(w19[:J_ENT + 80]) + pads
                        jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2041.m64", hdr, full)
                        print(f"*** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2041.m64 len={len(full)} k580_z={pk580[2]:.0f} c={sj.coins} in {time.time()-t0:.1f}s ***", flush=True)
                        for dk in range(45):
                            jg.step_game(GamePad(0, 0, 0))
                            pk2 = koopa_pos()
                            kact = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0x14C, 4))[0]
                            if dk in (0, 5, 10, 14, 16, 17, 18, 20, 22, 25, 30, 35, 40):
                                print(f"  r={2041+dk+1}: K=({pk2[0]:.1f},{pk2[1]:.1f},{pk2[2]:.1f}) act={kact}", flush=True)
                        return
    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
