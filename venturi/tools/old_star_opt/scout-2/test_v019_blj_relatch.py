#!/usr/bin/env python3
"""3-stage precision lock on V019 (-45f Koopa bridge!):
- Stage 1 (k=173..228): get c=5 (all 5 coins!) + dp228 < 2u
- Stage 2 (k=229..306): block+single CD onto REF k=305 (dp306 < 5u, act=0x04808459)
- Stage 3 (k=307..360): CD onto REF k=355 (pos=(3017.5, 852.0, 3992.1), BLJ launch!) -> replay k=361..1827 -> c>=99 & k580z<1000!"""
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

    # Replay r=80..213 with cfg=(89,6,-60,-30) -> yw=-5790!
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

    # Stage 1: Use the proven cap1=18.0, kp1=1.4 seed that hit sc306=48.02 (act=0x04808459)!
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
    dp228 = math.hypot(ref_pos_post[227][0]-sj.pos[0], ref_pos_post[227][2]-sj.pos[2])
    print(f"Stage 1 LOCKED: sc={sc1:.2f} c={sj.coins} dp228={dp228:.2f} dyaw={ydiff(sj.yaw, ref_yaw_post[227])}", flush=True)

    # Stage 2: Fine flight grid + block CD on k=229..306 to crush dp306 < 2u!
    def eval_306(pads):
        jc.restore_mutable(gen, jg, sn229)
        for p in pads: jg.step_game(p)
        rp = ref_pos_post[305]; rv = ref_vel_post[305]
        dp = math.hypot(rp[0]-sj.pos[0], rp[2]-sj.pos[2]) + 3.0*abs(rp[1]-sj.pos[1])
        dv = math.hypot(rv[0]-sj.vel[0], rv[2]-sj.vel[2]) + abs(rv[1]-sj.vel[1])
        dy = abs(ydiff(sj.yaw, ref_yaw_post[305])) / 40.0
        pen = 0.0 if sj.action == ref_act_post[305] else 200.0
        return dp + 3.0 * dv + dy + pen

    best_306 = (1e9, None)
    for fl_sx in range(-18, 26, 4):
        for fl_sy in range(-12, 24, 4):
            jc.restore_mutable(gen, jg, sn229)
            pads2 = []
            for k in range(229, 307):
                kr = k - 1; wp = w19[J_ENT + 214 + kr]
                d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                p = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                if 241 <= k <= 284:
                    p = GamePad(p.button, max(-127,min(127,p.stick_x+fl_sx)), max(-127,min(127,p.stick_y+fl_sy)))
                jg.step_game(p); pads2.append(p)
            sc = eval_306(pads2)
            if sc < best_306[0]: best_306 = (sc, pads2)

    cur2 = list(best_306[1]); sc2 = best_306[0]
    print(f"Stage 2 grid best sc306={sc2:.2f}", flush=True)
    # 6-frame block CD on flight (k=241..285) + 1-frame CD on full k=229..306!
    for blk, step in [(6, 20), (6, 8), (3, 12), (1, 16), (1, 6), (1, 2), (1, 1)]:
        for idx in range(0, len(cur2), blk):
            end = min(len(cur2), idx + blk)
            orig = cur2[idx:end]
            best_seg = orig
            for dx, dy in [(step,0),(-step,0),(0,step),(0,-step)]:
                cand = [GamePad(o.button, max(-127,min(127,o.stick_x+dx)), max(-127,min(127,o.stick_y+dy))) for o in orig]
                cur2[idx:end] = cand
                sc = eval_306(cur2)
                if sc < sc2 - 1e-4: sc2 = sc; best_seg = cand
            cur2[idx:end] = best_seg
        if blk in (6, 3) or step in (6, 1):
            print(f"  Stage 2 blk={blk} step={step:2d}: sc306={sc2:.2f}", flush=True)

    jc.restore_mutable(gen, jg, sn229)
    for p in cur2: jg.step_game(p)
    sn307 = jc.dump_mutable(gen, jg)
    dp306 = math.hypot(ref_pos_post[305][0]-sj.pos[0], ref_pos_post[305][2]-sj.pos[2]) + abs(ref_pos_post[305][1]-sj.pos[1])
    print(f"Stage 2 LOCKED k=306: sc={sc2:.2f} dp306={dp306:.2f} dyaw={ydiff(sj.yaw, ref_yaw_post[305])} act=0x{sj.action:08x}", flush=True)

    # Stage 3: Check PURE w19[k-1] on k=307..360, AND run CD on k=307..356 targeting REF k=355 (BLJ launch!) if needed!
    jc.restore_mutable(gen, jg, sn307)
    base3 = []
    for k in range(307, 360):
        kr = k - 1; wp = w19[J_ENT + 214 + kr]
        d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
        p = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
        jg.step_game(p); base3.append(p)
        if k in (311, 321, 336, 346, 356):
            dp = math.hypot(ref_pos_post[kr][0]-sj.pos[0], ref_pos_post[kr][2]-sj.pos[2])
            print(f"  BLJ k={k:3d} a=0x{sj.action:08x} (ref=0x{ref_act_post[kr]:08x}) M=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:7.1f}) ref=({ref_pos_post[kr][0]:7.1f},{ref_pos_post[kr][1]:6.1f},{ref_pos_post[kr][2]:7.1f}) dp={dp:6.1f}", flush=True)

    # Also test shifting BLJ A-press timing by -1, 0, +1 frames OR CD on k=307..356!
    best_356 = (1e9, None)
    def eval_356(pads):
        jc.restore_mutable(gen, jg, sn307)
        for p in pads: jg.step_game(p)
        rp = ref_pos_post[355]; rv = ref_vel_post[355]
        dp = math.hypot(rp[0]-sj.pos[0], rp[2]-sj.pos[2]) + 2.0*abs(rp[1]-sj.pos[1])
        dv = math.hypot(rv[0]-sj.vel[0], rv[2]-sj.vel[2])
        return dp + 1.5 * dv

    cur3 = list(base3[:357-307]); sc3 = eval_356(cur3)
    if sc3 > 40.0:
        for step in (24, 10, 4, 1):
            for idx in range(len(cur3)):
                o = cur3[idx]; best_p = o
                for dx, dy in [(step,0),(-step,0),(0,step),(0,-step)]:
                    p = GamePad(o.button, max(-127,min(127,o.stick_x+dx)), max(-127,min(127,o.stick_y+dy)))
                    cur3[idx] = p; sc = eval_356(cur3)
                    if sc < sc3 - 1e-4: sc3 = sc; best_p = p
                cur3[idx] = best_p
        print(f"Stage 3 BLJ CD: sc356={sc3:.2f}", flush=True)

    jc.restore_mutable(gen, jg, sn307)
    for p in cur3: jg.step_game(p)
    sn357 = jc.dump_mutable(gen, jg)
    dp355 = math.hypot(ref_pos_post[355][0]-sj.pos[0], ref_pos_post[355][2]-sj.pos[2])
    print(f"At k=357: dp355={dp355:.1f} M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) V=({sj.vel[0]:.1f},{sj.vel[1]:.1f},{sj.vel[2]:.1f})", flush=True)

    # Now replay k=357..1827!
    for kp4, cap4 in ((0.0, 0.0), (0.8, 25.0), (1.5, 45.0), (2.2, 70.0)):
        jc.restore_mutable(gen, jg, sn357)
        pads4 = []; pk580 = (0,0,9999)
        for k in range(357, 1827):
            kr = k - 1; wp = w19[J_ENT + 214 + kr]
            d_cam = ((ref_lak_pre[kr] - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
            jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
            if k >= 365 and cap4 > 0 and sj.time_stop == 0 and (wp.stick_x != 0 or wp.stick_y != 0):
                ex = (ref_pos_pre[kr][0] - sj.pos[0]) + 0.12 * (ref_vel_pre[kr][0] - sj.vel[0])
                ez = (ref_pos_pre[kr][2] - sj.pos[2]) + 0.12 * (ref_vel_pre[kr][2] - sj.vel[2])
                em = math.hypot(ex, ez)
                if 0.4 < em < 300.0:
                    a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                    c = min(cap4, kp4 * em)
                    jp_pad = GamePad(jp_pad.button, max(-127,min(127,int(round(jp_pad.stick_x+c*math.sin(a))))), max(-127,min(127,int(round(jp_pad.stick_y-c*math.cos(a))))))
            jg.step_game(jp_pad); pads4.append(jp_pad)
            if k == 580: pk580 = koopa_pos()
        pk = koopa_pos()
        print(f"  TAIL pd=({kp4},{cap4}): k580z={pk580[2]:5.0f} | @2041: c={sj.coins} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) K=({pk[0]:.0f},{pk[1]:.0f},{pk[2]:.0f})", flush=True)
        if sj.coins >= 98 and sj.pos[1] > 4200 and pk580[2] < 1000:
            full = list(w19[:J_ENT + 80]) + seg173 + cur1 + cur2 + cur3 + pads4
            jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2041.m64", hdr, full)
            print(f"*** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2041.m64 len={len(full)} c={sj.coins} k580z={pk580[2]:.0f} in {time.time()-t0:.1f}s ***", flush=True)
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
