#!/usr/bin/env python3
"""Finish V019 cliff BLJ from Stage 2 LOCKED k=306 (dp=3.8u at k=346!!):
Auto-press Z+A on EVERY ACT_LONG_JUMP_LAND (0x00000479) during k=330..358 + sweep stick/A-stop frame -> launch to (6286, 2506, -4777) -> k580z < 1000 (-45f Koopa bridge!)"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def ydiff(a, b):
    return ((a - b + 32768) % 65536) - 32768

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

    ref_pos_pre=[]; ref_vel_pre=[]; ref_lak_pre=[]; ref_pos_post=[]; ref_vel_post=[]; ref_act_post=[]; ref_yaw_post=[]
    for k in range(1835):
        ref_pos_pre.append(sr.pos); ref_vel_pre.append(sr.vel); ref_lak_pre.append(sr.lakitu_yaw)
        rg.step_game(w19[J_ENT + 214 + k])
        ref_pos_post.append(sr.pos); ref_vel_post.append(sr.vel); ref_act_post.append(sr.action); ref_yaw_post.append(sr.yaw)

    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))

    # Print exact w19 BLJ frames k=330..365 so we know exact launch velocity/buttons/pos!
    print("REF BLJ k=334..360:")
    for k in range(334, 362):
        p = w19[J_ENT + 214 + k]
        if k in (334,336,338,340,342,344,346,348,350,352,354,356,358,360):
            print(f"  REF k={k} a=0x{ref_act_post[k]:08x} pos=({ref_pos_post[k][0]:7.1f},{ref_pos_post[k][1]:6.1f},{ref_pos_post[k][2]:7.1f}) v=({ref_vel_post[k][0]:6.1f},{ref_vel_post[k][1]:5.1f},{ref_vel_post[k][2]:6.1f}) pad=(0x{p.button:04x},{p.stick_x},{p.stick_y})")

    # Rebuild exact Stage 1 + Stage 2 locked state at k=307 (takes 4s)
    jc.restore_mutable(gen, jg, sn80)
    seg = []
    for r in range(80, 214):
        wp = w19[J_ENT + r]
        p = GamePad(wp.button, max(-128,min(127,wp.stick_x-60)), max(-128,min(127,wp.stick_y-30))) if 89<=r<95 else wp
        jg.step_game(p); seg.append(p)
    for k in range(173):
        if k <= 165:
            wp = w19[J_ENT + 214 + k]
            p = GamePad(wp.button & ~0x8000, wp.stick_x, wp.stick_y) if k == 165 else wp
        else:
            p = w19[J_ENT + 214 + k - 1]
        jg.step_game(p); seg.append(p)
    sn173 = jc.dump_mutable(gen, jg)
    seg173 = list(seg)

    jc.restore_mutable(gen, jg, sn173)
    seed1 = []
    for k in range(173, 229):
        kr = k - 1; wp = w19[J_ENT + 214 + kr]
        d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
        jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
        if wp.stick_x != 0 or wp.stick_y != 0:
            ex = (ref_pos_pre[kr][0] - sj.pos[0]) + 0.15 * (ref_vel_pre[kr][0] - sj.vel[0])
            ez = (ref_pos_pre[kr][2] - sj.pos[2]) + 0.15 * (ref_vel_pre[kr][2] - sj.vel[2])
            em = math.hypot(ex, ez)
            if 0.5 < em < 500.0:
                a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                c = min(18.0, 1.4 * em)
                jp_pad = GamePad(jp_pad.button, max(-127,min(127,int(round(jp_pad.stick_x+c*math.sin(a))))), max(-127,min(127,int(round(jp_pad.stick_y-c*math.cos(a))))))
        jg.step_game(jp_pad); seed1.append(jp_pad)

    def eval_228(pads):
        jc.restore_mutable(gen, jg, sn173)
        for p in pads: jg.step_game(p)
        if sj.action != 0x03000894: return 1e9
        dp = math.hypot(ref_pos_post[227][0]-sj.pos[0], ref_pos_post[227][2]-sj.pos[2]) + abs(ref_pos_post[227][1]-sj.pos[1])
        dv = math.hypot(ref_vel_post[227][0]-sj.vel[0], ref_vel_post[227][2]-sj.vel[2]) + abs(ref_vel_post[227][1]-sj.vel[1])
        dy = abs(ydiff(sj.yaw, ref_yaw_post[227])) / 30.0
        return dp + 3.0 * dv + dy + (5 - sj.coins) * 40.0

    cur1 = list(seed1); sc1 = eval_228(cur1)
    for step in (28, 12, 4, 1):
        for idx in range(len(cur1)):
            o = cur1[idx]; best_p = o
            for dx, dy in [(step,0),(-step,0),(0,step),(0,-step)]:
                p = GamePad(o.button, max(-127,min(127,o.stick_x+dx)), max(-127,min(127,o.stick_y+dy)))
                cur1[idx] = p; sc = eval_228(cur1)
                if sc < sc1 - 1e-4: sc1 = sc; best_p = p
            cur1[idx] = best_p

    jc.restore_mutable(gen, jg, sn173)
    for p in cur1: jg.step_game(p)
    sn229 = jc.dump_mutable(gen, jg)

    def eval_306(pads):
        jc.restore_mutable(gen, jg, sn229)
        for p in pads: jg.step_game(p)
        rp = ref_pos_post[305]; rv = ref_vel_post[305]
        dp = math.hypot(rp[0]-sj.pos[0], rp[2]-sj.pos[2]) + 3.0*abs(rp[1]-sj.pos[1])
        dv = math.hypot(rv[0]-sj.vel[0], rv[2]-sj.vel[2]) + abs(rv[1]-sj.vel[1])
        dy = abs(ydiff(sj.yaw, ref_yaw_post[305])) / 40.0
        pen = 0.0 if sj.action == ref_act_post[305] else 200.0
        return dp + 3.0 * dv + dy + pen

    # Seed from fl=(6, 8)
    jc.restore_mutable(gen, jg, sn229)
    cur2 = []
    for k in range(229, 307):
        kr = k - 1; wp = w19[J_ENT + 214 + kr]
        d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
        p = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
        if 241 <= k <= 284:
            p = GamePad(p.button, max(-127,min(127,p.stick_x+6)), max(-127,min(127,p.stick_y+8)))
        jg.step_game(p); cur2.append(p)
    sc2 = eval_306(cur2)
    for blk, step in [(6, 20), (6, 8), (3, 12), (1, 16), (1, 6), (1, 2), (1, 1)]:
        for idx in range(0, len(cur2), blk):
            end = min(len(cur2), idx + blk)
            orig = cur2[idx:end]; best_seg = orig
            for dx, dy in [(step,0),(-step,0),(0,step),(0,-step)]:
                cand = [GamePad(o.button, max(-127,min(127,o.stick_x+dx)), max(-127,min(127,o.stick_y+dy))) for o in orig]
                cur2[idx:end] = cand; sc = eval_306(cur2)
                if sc < sc2 - 1e-4: sc2 = sc; best_seg = cand
            cur2[idx:end] = best_seg

    jc.restore_mutable(gen, jg, sn229)
    for p in cur2: jg.step_game(p)
    sn307 = jc.dump_mutable(gen, jg)

    # Now trace k=307..356 with auto-BLJ (press 0xA000 whenever action==0x00000479!) and sweep shift_end & pre-BLJ stick!
    print("\nSweeping reactive Z+A BLJ on k=330..365...", flush=True)
    best_blj = []
    for k_shift in (-2, -1, 0, 1, 2, 3):
        for blj_stop in (350, 352, 354, 356, 358, 360):
            for dsx in (-30, -15, 0, 15, 30):
                for dsy in (-30, -15, 0, 15, 30):
                    jc.restore_mutable(gen, jg, sn307)
                    pads3 = []
                    prev_a = False
                    for k in range(307, 415):
                        kr = k - 1 - k_shift
                        kr_c = max(306, min(1800, kr))
                        wp = w19[J_ENT + 214 + kr_c]
                        d_cam = ((ref_lak_pre[kr_c] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                        p = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                        if 330 <= k <= blj_stop:
                            # Reactive BLJ mash!
                            if sj.action == 0x00000479 and not prev_a:
                                btn = 0xA000
                            elif sj.action == 0x03000888:
                                btn = 0x2000
                            else:
                                btn = p.button
                            p = GamePad(btn, max(-127,min(127,p.stick_x+dsx)), max(-127,min(127,p.stick_y+dsy)))
                        prev_a = bool(p.button & 0x8000)
                        jg.step_game(p); pads3.append(p)
                        if k == 400:
                            # Check how close to ref_pos_post[399] (6286, 2506, -4777)!
                            rp400 = ref_pos_post[399]
                            d400 = math.hypot(rp400[0]-sj.pos[0], rp400[2]-sj.pos[2]) + abs(rp400[1]-sj.pos[1])
                            if sj.pos[0] > 2800 or d400 < 2000:
                                best_blj.append((d400, k_shift, blj_stop, dsx, dsy, sj.pos, sj.vel, pads3[:401-307]))
                            break
    best_blj.sort(key=lambda x: x[0])
    print(f"Found {len(best_blj)} BLJ launches (x>2800 or d400<2000)! Top 10:", flush=True)
    for b in best_blj[:10]:
        print(f"  d400={b[0]:6.1f} sh={b[1]:+d} stop={b[2]} d=({b[3]:+d},{b[4]:+d}) M400=({b[5][0]:7.1f},{b[5][1]:6.1f},{b[5][2]:7.1f}) ref400=({ref_pos_post[399][0]:.1f},{ref_pos_post[399][1]:.1f},{ref_pos_post[399][2]:.1f})", flush=True)

    # Test full tail k=401..1827 on top 8 BLJ launches!
    for d400, k_shift, blj_stop, dsx, dsy, m400, v400, pads3 in best_blj[:8]:
        jc.restore_mutable(gen, jg, sn307)
        for p in pads3: jg.step_game(p)
        sn401 = jc.dump_mutable(gen, jg)
        for kp4, cap4 in ((0.0, 0.0), (1.0, 35.0), (2.0, 75.0)):
            jc.restore_mutable(gen, jg, sn401)
            pads4 = []; pk580 = (0,0,9999)
            for k in range(401, 1827):
                kr = k - 1 - k_shift
                kr_c = max(350, min(1830, kr))
                wp = w19[J_ENT + 214 + kr_c]
                d_cam = ((ref_lak_pre[kr_c] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                if cap4 > 0 and sj.time_stop == 0 and (wp.stick_x != 0 or wp.stick_y != 0):
                    ex = (ref_pos_pre[kr_c][0] - sj.pos[0]) + 0.12 * (ref_vel_pre[kr_c][0] - sj.vel[0])
                    ez = (ref_pos_pre[kr_c][2] - sj.pos[2]) + 0.12 * (ref_vel_pre[kr_c][2] - sj.vel[2])
                    em = math.hypot(ex, ez)
                    if 0.4 < em < 400.0:
                        a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                        c = min(cap4, kp4 * em)
                        jp_pad = GamePad(jp_pad.button, max(-127,min(127,int(round(jp_pad.stick_x+c*math.sin(a))))), max(-127,min(127,int(round(jp_pad.stick_y-c*math.cos(a))))))
                jg.step_game(jp_pad); pads4.append(jp_pad)
                if k == 580: pk580 = koopa_pos()
            pk = koopa_pos()
            print(f"  FULL sh={k_shift:+d} stop={blj_stop} pd=({kp4},{cap4}): k580z={pk580[2]:5.0f} | @2041: c={sj.coins} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) K=({pk[0]:.0f},{pk[1]:.0f},{pk[2]:.0f})", flush=True)
            if sj.coins >= 97 and sj.pos[1] > 4200 and pk580[2] < 1000:
                full = list(w19[:J_ENT + 80]) + seg173 + cur1 + cur2 + pads3 + pads4
                jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2041.m64", hdr, full)
                print(f"*** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2041.m64 len={len(full)} c={sj.coins} k580z={pk580[2]:.0f} in {time.time()-t0:.1f}s ***", flush=True)
                return

    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
