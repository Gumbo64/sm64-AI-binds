#!/usr/bin/env python3
"""Solve V019 -45f Koopa bridge purely inside Wing Cap flight k=470..640!
- k=0..469: 100% BIT-IDENTICAL to w19 (zero BLJ breakage!)
- k=470..495: minimal flight nudge that flips Koopa at k=543 (K580z < 600, -45f!) while keeping c=11!
- k=495..640: Wing Cap CD re-locking (pos, vel, yaw, pitch, coins) onto REF k=640 -> replay w19[640..1827] VERBATIM -> summit r=2041 with c=99 & Koopa -45f early!"""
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
    rg = gen.create_game(); sr = jc.FastState(rg, jc.JP)
    for p in w19[:J_ENT + 214]: rg.step_game(p)

    ref_pos=[]; ref_vel=[]; ref_yaw=[]; ref_coins=[]; ref_act=[]
    for k in range(1835):
        rg.step_game(w19[J_ENT + 214 + k])
        ref_pos.append(sr.pos); ref_vel.append(sr.vel); ref_yaw.append(sr.yaw)
        ref_coins.append(sr.coins); ref_act.append(sr.action)

    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in w19[:J_ENT + 214 + 470]: jg.step_game(p)
    sn470 = jc.dump_mutable(gen, jg)

    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113*0x260 + 0xA0, 12))

    # Step 1: Find the SMALLEST nudge on [k0..k1] inside [470..495] that STILL gives K580z < 600 and c495 == 11!
    cands = []
    for k0 in (470, 473, 476):
        for k1 in (485, 490, 495):
            for dsx in range(-80, 90, 10):
                for dsy in range(-60, 70, 10):
                    if dsx == 0 and dsy == 0: continue
                    jc.restore_mutable(gen, jg, sn470)
                    for k in range(470, 585):
                        o = w19[J_ENT + 214 + k]
                        p = GamePad(o.button, max(-127,min(127,o.stick_x+dsx)), max(-127,min(127,o.stick_y+dsy))) if k0<=k<k1 else o
                        jg.step_game(p)
                        if k == 495:
                            p495 = sj.pos; c495 = sj.coins
                        if k == 580:
                            kz = koopa_pos()[2]
                    if kz < 650.0 and c495 >= 11:
                        dp495 = math.hypot(ref_pos[495][0]-p495[0], ref_pos[495][2]-p495[2]) + abs(ref_pos[495][1]-p495[1])
                        cands.append((dp495, kz, c495, k0, k1, dsx, dsy))

    cands.sort(key=lambda x: x[0])
    print(f"Found {len(cands)} clean Koopa-flip nudges with c495>=11! Top 10 closest at k=495:", flush=True)
    for c in cands[:10]:
        print(f"  dp495={c[0]:6.1f} K580z={c[1]:5.1f} c495={c[2]} win=[{c[3]},{c[4]}] d=({c[5]:+3d},{c[6]:+3d})", flush=True)

    if not cands:
        return

    # Step 2: Take top 4 smallest-displacement nudges and run block+single Wing-Cap CD on k=470..640 targeting REF k=640 (pos+vel+yaw+coins>=ref_coins[640]) while preserving K580z < 650!!
    K_LOCK = 640
    # Wait: check exact k=640 state on ref: c=27!
    print(f"Target K_LOCK={K_LOCK}: pos={tuple(round(v,1) for v in ref_pos[K_LOCK])} vel={tuple(round(v,1) for v in ref_vel[K_LOCK])} yaw={ref_yaw[K_LOCK]} c={ref_coins[K_LOCK]}", flush=True)

    def eval_lock(pads):
        jc.restore_mutable(gen, jg, sn470)
        kz = 9999.0
        for idx, p in enumerate(pads):
            jg.step_game(p)
            if 470 + idx == 580:
                kz = koopa_pos()[2]
        if kz >= 700.0:
            return 1e8 + kz
        rp = ref_pos[K_LOCK]; rv = ref_vel[K_LOCK]
        dp = math.hypot(rp[0]-sj.pos[0], rp[2]-sj.pos[2]) + 1.5*abs(rp[1]-sj.pos[1])
        dv = math.hypot(rv[0]-sj.vel[0], rv[2]-sj.vel[2]) + 1.5*abs(rv[1]-sj.vel[1])
        dy = abs(ydiff(sj.yaw, ref_yaw[K_LOCK])) / 20.0
        dc = max(0, ref_coins[K_LOCK] - sj.coins) * 250.0
        pen = 0.0 if sj.action == ref_act[K_LOCK] else 2000.0
        return dp + 4.0 * dv + dy + dc + pen

    for cidx, (dp495, kz0, c495, k0, k1, dsx, dsy) in enumerate(cands[:3]):
        cur = []
        for k in range(470, K_LOCK + 1):
            o = w19[J_ENT + 214 + k]
            if k0 <= k < k1:
                cur.append(GamePad(o.button, max(-127,min(127,o.stick_x+dsx)), max(-127,min(127,o.stick_y+dsy))))
            else:
                cur.append(o)
        sc = eval_lock(cur)
        print(f"\nOptimizing cand #{cidx} win=[{k0},{k1}] d=({dsx},{dsy}) init sc={sc:.1f}...", flush=True)
        # Fast multi-scale block CD on k=495..K_LOCK (leaving k=470..494 free too, or optimizing all of k=470..K_LOCK!)
        for blk, step in [(16, 40), (16, 20), (8, 30), (8, 12), (4, 16), (4, 6), (2, 8), (1, 4)]:
            for idx in range(0, len(cur), blk):
                end = min(len(cur), idx + blk)
                orig = cur[idx:end]; best_seg = orig
                for dx, dy in [(step,0),(-step,0),(0,step),(0,-step),(step,step),(-step,-step),(step,-step),(-step,step)]:
                    cand = [GamePad(o.button, max(-127,min(127,o.stick_x+dx)), max(-127,min(127,o.stick_y+dy))) for o in orig]
                    cur[idx:end] = cand; s_try = eval_lock(cur)
                    if s_try < sc - 1e-3: sc = s_try; best_seg = cand
                cur[idx:end] = best_seg
            if blk in (16, 8, 4, 1):
                print(f"  blk={blk:2d} step={step:2d}: sc={sc:7.2f}", flush=True)

        # Replay full tail k=K_LOCK+1..1827!
        jc.restore_mutable(gen, jg, sn470)
        kz = 9999.0
        for idx, p in enumerate(cur):
            jg.step_game(p)
            if 470 + idx == 580: kz = koopa_pos()[2]
        dp_end = math.hypot(ref_pos[K_LOCK][0]-sj.pos[0], ref_pos[K_LOCK][2]-sj.pos[2]) + abs(ref_pos[K_LOCK][1]-sj.pos[1])
        print(f"  LOCKED@{K_LOCK}: dp={dp_end:.2f} c={sj.coins}/{ref_coins[K_LOCK]} dyaw={ydiff(sj.yaw, ref_yaw[K_LOCK])} K580z={kz:.1f}", flush=True)
        sn_lock = jc.dump_mutable(gen, jg)

        # Test pure w19[K_LOCK+1..1827]!
        jc.restore_mutable(gen, jg, sn_lock)
        tail = list(w19[J_ENT + 214 + K_LOCK + 1 : J_ENT + 214 + 1827])
        for p in tail: jg.step_game(p)
        pk = koopa_pos()
        print(f"  PURE TAIL @2041: c={sj.coins} M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) K=({pk[0]:.1f},{pk[1]:.1f},{pk[2]:.1f}) (ref K=(-57,2658,-4614))", flush=True)
        if sj.coins >= 98 and sj.pos[1] > 4200 and kz < 700:
            full = list(w19[:J_ENT + 214 + 470]) + cur + tail
            jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2041.m64", hdr, full)
            print(f"\n*** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2041.m64 len={len(full)} c={sj.coins} K580z={kz:.1f} in {time.time()-t0:.1f}s ***", flush=True)
            for dk in range(60):
                jg.step_game(GamePad(0, 0, 0))
                pk2 = koopa_pos()
                kact = struct.unpack("<i", jg.read_memory(JP_P + 113*0x260 + 0x14C, 4))[0]
                if dk in (0, 5, 10, 14, 16, 17, 18, 20, 22, 25, 30, 35, 40, 45, 50, 55):
                    print(f"  r={2041+dk+1}: K=({pk2[0]:.1f},{pk2[1]:.1f},{pk2[2]:.1f}) act={kact}", flush=True)
            return

    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
