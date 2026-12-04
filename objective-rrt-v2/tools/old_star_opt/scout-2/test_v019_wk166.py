#!/usr/bin/env python3
"""Relatch cfg=(89, 6, -60, -30) (yw=-5790!) onto w19 after k=166 wall-kick!
At k=165 Mario hits x=718 (0x8a7), presses A on k=166 -> wall-kick -> lands k=184 ->
tracks w19 across flat ground k=184..305 (catching up 1f!) -> hits k=306..353 BLJ ->
Koopa clears k=543 bridge (-45f!) -> arrives at summit at r=2058 while Mario has c=99 at r=2040!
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
    sn_r214 = jc.dump_mutable(gen, rg)

    # First check what happens when we wall-kick on k=166 (using w19[k-1] for k=166..183, then PD to w19[k] from k=184..400!)
    # Pre-record w19 states for k=0..1830!
    ref_pos = []; ref_vel = []; ref_act = []; ref_lak = []
    for k in range(1830):
        ref_pos.append(sr.pos); ref_vel.append(sr.vel); ref_act.append(sr.action); ref_lak.append(sr.lakitu_yaw)
        rg.step_game(w19[J_ENT + 214 + k])

    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))

    # Build prefix to k=165 with cfg=(89, 6, -60, -30) + lj_shift=0 or 1
    for lj_sh in (0, 1):
        for z_aim in (0, -20, -40, -60, -80):
            jc.restore_mutable(gen, jg, sn80)
            seg = []
            for r in range(80, 214):
                wp = w19[J_ENT + r]
                p = GamePad(wp.button, max(-128,min(127,wp.stick_x-60)), max(-128,min(127,wp.stick_y-30))) if 89<=r<95 else wp
                jg.step_game(p); seg.append(p)
            yw = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0xC8, 4))[0]
            # Step k=0..165
            for k in range(166):
                wp = w19[J_ENT + 214 + k]
                if lj_sh == 1 and k == 149:
                    p = GamePad(0x2000, w19[J_ENT + 214 + 150].stick_x, w19[J_ENT + 214 + 150].stick_y)
                elif lj_sh == 1 and k == 150:
                    p = GamePad(0xa000, w19[J_ENT + 214 + 151].stick_x, w19[J_ENT + 214 + 151].stick_y)
                elif lj_sh == 1 and k == 151:
                    p = GamePad(0x2000, w19[J_ENT + 214 + 152].stick_x, w19[J_ENT + 214 + 152].stick_y)
                elif k == 165:
                    # Wait for wall hit (0x8a7), hold Z without A so A has rising edge on k=166!
                    p = GamePad(wp.button & ~0x8000, wp.stick_x, wp.stick_y)
                else:
                    p = wp
                jg.step_game(p); seg.append(p)
            if sj.action != 0x8a7:
                continue
            sn166 = jc.dump_mutable(gen, jg)
            seg166 = list(seg)

            # Now test k=166..1826: press A on k=166, steer WK toward ref_pos[183..184], then PD onto w19!
            for wk_sx, wk_sy in ((13, -122), (40, -122), (70, -122), (100, -110), (-10, -127)):
                for pd_kp, pd_kd, pd_cap in ((1.0, 0.15, 45.0), (1.8, 0.25, 70.0), (2.5, 0.35, 95.0)):
                    jc.restore_mutable(gen, jg, sn166)
                    pads = list(seg166)
                    ok = True
                    for k in range(166, 1826):
                        wp = w19[J_ENT + 214 + k]
                        if k == 166:
                            p = GamePad(0xa000, wk_sx, wk_sy)
                        elif 167 <= k <= 183:
                            # Steer toward ref_pos[k] in air
                            ex = ref_pos[k][0] - sj.pos[0]
                            ez = ref_pos[k][2] - sj.pos[2]
                            a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                            p = GamePad(wp.button & ~0x8000, max(-127,min(127,int(round(127*math.sin(a))))), max(-127,min(127,int(round(-127*math.cos(a))))))
                        elif 184 <= k <= 315:
                            # Track ref_pos[k] with PD, preserving w19 buttons (except snap A if needed)
                            d_cam = ((ref_lak[k] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                            jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                            ex = (ref_pos[k][0] - sj.pos[0]) + pd_kd * (ref_vel[k][0] - sj.vel[0])
                            ez = (ref_pos[k][2] - sj.pos[2]) + pd_kd * (ref_vel[k][2] - sj.vel[2])
                            emag = math.hypot(ex, ez)
                            if 0.6 < emag < 600.0:
                                a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                                corr = min(pd_cap, pd_kp * emag)
                                nsx = max(-127, min(127, int(round(jp_pad.stick_x + corr * math.sin(a)))))
                                nsy = max(-127, min(127, int(round(jp_pad.stick_y - corr * math.cos(a)))))
                                jp_pad = GamePad(jp_pad.button, nsx, nsy)
                            p = jp_pad
                        else:
                            # After k=315, check dp; use light PD to stay glued to w19
                            d_cam = ((ref_lak[k] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                            jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                            ex = (ref_pos[k][0] - sj.pos[0]) + 0.1 * (ref_vel[k][0] - sj.vel[0])
                            ez = (ref_pos[k][2] - sj.pos[2]) + 0.1 * (ref_vel[k][2] - sj.vel[2])
                            emag = math.hypot(ex, ez)
                            if 0.8 < emag < 250.0 and (wp.stick_x != 0 or wp.stick_y != 0):
                                a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                                corr = min(25.0, 0.8 * emag)
                                nsx = max(-127, min(127, int(round(jp_pad.stick_x + corr * math.sin(a)))))
                                nsy = max(-127, min(127, int(round(jp_pad.stick_y - corr * math.cos(a)))))
                                jp_pad = GamePad(jp_pad.button, nsx, nsy)
                            p = jp_pad
                        jg.step_game(p); pads.append(p)
                        if k == 205:
                            dp205 = math.hypot(ref_pos[k][0]-sj.pos[0], ref_pos[k][2]-sj.pos[2])
                        if k == 300:
                            dp300 = math.hypot(ref_pos[k][0]-sj.pos[0], ref_pos[k][2]-sj.pos[2])
                        if k == 400:
                            dp400 = math.hypot(ref_pos[k][0]-sj.pos[0], ref_pos[k][2]-sj.pos[2])
                            if sj.pos[1] < 1500:
                                ok = False; break
                        if k == 580:
                            pk580 = koopa_pos()
                    if dp205 < 150 or ok:
                        pk = koopa_pos()
                        print(f"lj={lj_sh} wk=({wk_sx},{wk_sy}) pd=({pd_kp},{pd_cap}) | dp205={dp205:.1f} dp300={dp300:.1f} dp400={dp400:.1f} ok={ok} | @2040: c={sj.coins} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) K=({pk[0]:.0f},{pk[1]:.0f},{pk[2]:.0f})", flush=True)
                    if ok and sj.coins >= 98 and sj.pos[1] > 4200 and pk580[2] < 1000:
                        full = list(w19[:J_ENT + 80]) + pads
                        jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2040.m64", hdr, full)
                        print(f"*** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2040.m64 len={len(full)} k580_z={pk580[2]:.0f} in {time.time()-t0:.1f}s ***", flush=True)
                        return
            break
    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
