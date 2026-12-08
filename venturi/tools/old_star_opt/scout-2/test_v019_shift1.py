#!/usr/bin/env python3
"""Test lj_sh=1 (hits x=718 at k=165 with y=156.0 vs w19 154.0!) + 1-frame shift (k_ref = k - 1)
from k=166..1827 with gentle PD onto w19!
Mario arrives at summit at r=2041 with c=99 (17f BEFORE Koopa!), while Koopa has yw=-5790,
clears the k=543 bridge (-45f!), and arrives at summit at r=2058!!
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

    # Pre-record w19 states AFTER stepping k_ref=0..1835 (plus before-step lakitu/pos for PD!)
    ref_pos_pre = []; ref_vel_pre = []; ref_lak_pre = []
    ref_pos_post = []; ref_act_post = []
    for k in range(1835):
        ref_pos_pre.append(sr.pos); ref_vel_pre.append(sr.vel); ref_lak_pre.append(sr.lakitu_yaw)
        rg.step_game(w19[J_ENT + 214 + k])
        ref_pos_post.append(sr.pos); ref_act_post.append(sr.action)

    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))

    # Try lj_sh=0 (11u horizontal match at k=165!) with yw=-5790 (ds=-60,-30) and nearby ds values
    for dsx, dsy in ((-60,-30), (-50,-30), (-40,-30), (-40,-40)):
        for lj_sh in (0,):
            jc.restore_mutable(gen, jg, sn80)
            seg = []
            for r in range(80, 214):
                wp = w19[J_ENT + r]
                p = GamePad(wp.button, max(-128,min(127,wp.stick_x+dsx)), max(-128,min(127,wp.stick_y+dsy))) if 89<=r<95 else wp
                jg.step_game(p); seg.append(p)
            yw = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0xC8, 4))[0]
            # Step k=0..165
            for k in range(166):
                wp = w19[J_ENT + 214 + k]
                if k == 165:
                    p = GamePad(wp.button & ~0x8000, wp.stick_x, wp.stick_y)
                else:
                    p = wp
                jg.step_game(p); seg.append(p)
            if sj.action != 0x8a7:
                continue
            sn166 = jc.dump_mutable(gen, jg)
            seg166 = list(seg)
            # Now replay w19 shifted by +1 (k_ref = k - 1) from k=166..1827 with gentle PD!
            for kp, kd, cap in ((0.0,0.0,0.0), (0.6,0.08,18.0), (1.0,0.12,30.0), (1.5,0.18,45.0), (2.0,0.22,60.0), (0.4,0.05,12.0)):
                jc.restore_mutable(gen, jg, sn166)
                pads = list(seg166)
                ok = True
                dp300 = dp400 = 9999.0
                pk580 = (0,0,9999)
                for k in range(166, 1827):
                    kr = k - 1
                    wp = w19[J_ENT + 214 + kr]
                    d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                    jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                    if cap > 0.0 and (wp.stick_x != 0 or wp.stick_y != 0) and sj.time_stop == 0:
                        ex = (ref_pos_pre[kr][0] - sj.pos[0]) + kd * (ref_vel_pre[kr][0] - sj.vel[0])
                        ez = (ref_pos_pre[kr][2] - sj.pos[2]) + kd * (ref_vel_pre[kr][2] - sj.vel[2])
                        emag = math.hypot(ex, ez)
                        if 0.6 < emag < 400.0:
                            a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                            corr = min(cap, kp * emag)
                            nsx = max(-127, min(127, int(round(jp_pad.stick_x + corr * math.sin(a)))))
                            nsy = max(-127, min(127, int(round(jp_pad.stick_y - corr * math.cos(a)))))
                            jp_pad = GamePad(jp_pad.button, nsx, nsy)
                    jg.step_game(jp_pad); pads.append(jp_pad)
                    if k == 301:
                        dp300 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                    if k == 401:
                        dp400 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                        if sj.pos[1] < 1500: ok = False; break
                    if k == 580:
                        pk580 = koopa_pos()
                pk = koopa_pos()
                if dp300 < 80.0 or ok:
                    print(f"ds=({dsx},{dsy}) yw={yw} lj={lj_sh} pd=({kp},{cap}) | dp300={dp300:5.1f} dp400={dp400:6.1f} ok={ok} k580z={pk580[2]:5.0f} | @2041: c={sj.coins} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) K=({pk[0]:.0f},{pk[1]:.0f},{pk[2]:.0f})", flush=True)
                if ok and sj.coins >= 98 and sj.pos[1] > 4200 and pk580[2] < 1000:
                    full = list(w19[:J_ENT + 80]) + pads
                    jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2041.m64", hdr, full)
                    print(f"*** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2041.m64 len={len(full)} k580_z={pk580[2]:.0f} c={sj.coins} in {time.time()-t0:.1f}s ***", flush=True)
                    # Check exact Koopa arrival frame!
                    for dk in range(45):
                        jg.step_game(GamePad(0, 0, 0))
                        pk2 = koopa_pos()
                        kact = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0x14C, 4))[0]
                        if dk in (0, 5, 10, 14, 16, 18, 20, 22, 25, 30, 35, 40):
                            print(f"  r={2041+dk+1}: K=({pk2[0]:.1f},{pk2[1]:.1f},{pk2[2]:.1f}) act={kact}", flush=True)
                    return

    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
