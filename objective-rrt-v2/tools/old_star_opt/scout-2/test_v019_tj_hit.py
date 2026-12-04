#!/usr/bin/env python3
"""Stage-targeted PD on k=184..200 (flat ground after k=166 wall-kick) -> exact match at k=202 ->
pure/gentle w19 from k=201..1827 -> hits Wing Cap triple jump k=228 -> hits BLJ k=307..354 ->
Koopa clears k=543 bridge (-45f!) -> arrives at summit at r=2058 with Mario at c=99!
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

    # Build prefix to k=183 (with cfg=(89,6,-60,-30) -> yw=-5790, wall-kick on k=166)
    jc.restore_mutable(gen, jg, sn80)
    seg = []
    for r in range(80, 214):
        wp = w19[J_ENT + r]
        p = GamePad(wp.button, max(-128,min(127,wp.stick_x-60)), max(-128,min(127,wp.stick_y-30))) if 89<=r<95 else wp
        jg.step_game(p); seg.append(p)
    yw = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0xC8, 4))[0]
    for k in range(184):
        if k <= 165:
            wp = w19[J_ENT + 214 + k]
            p = GamePad(wp.button & ~0x8000, wp.stick_x, wp.stick_y) if k == 165 else wp
        else:
            kr = k - 1
            wp = w19[J_ENT + 214 + kr]
            p = wp
        jg.step_game(p); seg.append(p)
    sn184 = jc.dump_mutable(gen, jg)
    seg184 = list(seg)
    fl184 = struct.unpack("<I", jg.read_memory(jc.JP["gMarioStates"]+0x04, 4))[0]
    print(f"Prefix @k=184: yw={yw} flags=0x{fl184:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ref=({ref_pos_post[182][0]:.1f},{ref_pos_post[182][1]:.1f},{ref_pos_post[182][2]:.1f})", flush=True)

    # Sweep ground PD on k=184..k_end (preserving full stick magnitude >= 115 on k=196..227 so fv >= 31.5 -> 0x03000894!)
    for k_end in (198, 200, 212, 227):
        for kp1, kd1, cap1 in ((0.8, 0.1, 35.0), (1.2, 0.15, 50.0), (1.8, 0.2, 70.0), (2.2, 0.25, 90.0)):
            for kp2, cap2 in ((0.0, 0.0), (0.6, 15.0), (1.0, 25.0), (1.6, 40.0)):
                jc.restore_mutable(gen, jg, sn184)
                pads = list(seg184)
                ok = True
                act228 = 0
                dp301 = dp401 = 9999.0
                pk580 = (0,0,9999)
                for k in range(184, 1827):
                    kr = k - 1
                    wp = w19[J_ENT + 214 + kr]
                    d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                    jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                    if k <= k_end:
                        ex = (ref_pos_pre[kr][0] - sj.pos[0]) + kd1 * (ref_vel_pre[kr][0] - sj.vel[0])
                        ez = (ref_pos_pre[kr][2] - sj.pos[2]) + kd1 * (ref_vel_pre[kr][2] - sj.vel[2])
                        emag = math.hypot(ex, ez)
                        if 0.6 < emag < 400.0:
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
                        act228 = sj.action
                        if act228 != 0x03000894:
                            ok = False; break
                    if k == 301:
                        dp301 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                    if k == 401:
                        dp401 = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
                        if sj.pos[1] < 1500: ok = False; break
                    if k == 580:
                        pk580 = koopa_pos()
                if act228 == 0x03000894:
                    pk = koopa_pos()
                    print(f"TJ HIT!! kend={k_end} p1=({kp1},{kd1},{cap1}) p2=({kp2},{cap2}) | dp301={dp301:5.1f} dp401={dp401:6.1f} ok={ok} k580z={pk580[2]:5.0f} | @2041: c={sj.coins} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) K=({pk[0]:.0f},{pk[1]:.0f},{pk[2]:.0f})", flush=True)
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
