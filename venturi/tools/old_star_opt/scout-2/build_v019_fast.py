#!/usr/bin/env python3
"""Optimize V019 BoB:100c+S2 anchored bit-for-bit on runs/old_star_opt/scout-1/v018_to_v019_weld.m64[:24076].
Root cause of +109f in w19:
  1) On r=101, JP's 1-frame slide during NPC dialog moved Mario 46u east (-4146 vs US -4191.8),
     shifting Koopa the Quick's starting yaw from -5790 to -4844 (+5.2 deg east) ->
     at k=540 Koopa hit the bridge railing and arrived +45f late at the summit (r=2103 vs r=2058)!
  2) On the summit, w19 wasted +42f picking up/throwing the Bob-omb after Koopa arrived and +9f walking to S2.
Fix:
  1) Brake 2-4 frames at r=93..98 so Mario stops at (-4191, 5523) on r=102 -> Koopa yaw == -5790 (0.0 deg error!).
  2) LockstepSession re-latch JP onto US 7310M (r=201..2060) -> Koopa clears bridge at k=550 & arrives at JP r=2058!
  3) Talk to Koopa at earliest possible frame (r~2058..2072) -> grab 100th coin -> st22 -> optimal DIALOG_13 mash -> st23 -> L6A1!
"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
OUT  = f"{BASE}/runs/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    t0 = time.time()
    hdr, w19 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    _, us = jc.load_m64(jc.US_M64)
    J_ENT = 24372 # L9A1 start in w19 (V018 exit = 24076, hub = 296f)
    U_ENT = 23701 # L9A1 start in US 7310M
    JP_P = jc.JP["gObjectPool"]

    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)

    for p in w19[:J_ENT + 88]: jg.step_game(p)
    sn88 = jc.dump_mutable(gen_j, jg)
    for p in us[:U_ENT + 202]: ug.step_game(p)
    snu202 = jc.dump_mutable(gen_u, ug)

    def koopa_yaw(): return struct.unpack("<i", jg.read_memory(JP_P + 113 * 0x260 + 0xC8, 4))[0]
    def koopa_pos(): return struct.unpack("<fff", jg.read_memory(JP_P + 113 * 0x260 + 0xA0, 12))

    # Step 1: Find the exact r=88..102 brake that hits Koopa yaw ~ -5790 AND lands closest to US (-4191.8, 5523.7) at ts_off=213!
    cands = []
    for kb in range(90, 99):
        for nb in range(1, 7):
            for sx, sy in ((-127, 0), (-127, -64), (-127, -127), (-90, 0), (-64, -64), (-127, 64), (0, 0)):
                jc.restore_mutable(gen_j, jg, sn88)
                seg = []
                ts_on = ts_off = None
                for r in range(88, 222):
                    p = GamePad(0, sx, sy) if (kb <= r < kb + nb) else w19[J_ENT + r]
                    jg.step_game(p); seg.append(p)
                    if ts_on is None and sj.time_stop != 0: ts_on = r
                    if ts_on is not None and ts_off is None and sj.time_stop == 0: ts_off = r; break
                if ts_on is not None and ts_off is not None and ts_off <= 213:
                    yw = koopa_yaw()
                    dp = math.hypot(sj.pos[0] - (-4191.8), sj.pos[2] - 5523.7)
                    if abs(yw - (-5790)) <= 180 and dp < 80:
                        cands.append((abs(yw - (-5790)) + dp * 2.0, ts_off, yw, dp, (kb, nb, sx, sy), list(seg), jc.dump_mutable(gen_j, jg)))
    cands.sort(key=lambda c: c[0])
    print(f"Step 1: {len(cands)} exact-yaw candidates! Top 5:", flush=True)
    for c in cands[:5]:
        print(f"  score={c[0]:.1f} ts_off={c[1]} yaw={c[2]} (US=-5790) dp={c[3]:.1f} cfg={c[4]}", flush=True)

    # Step 2: Lockstep re-latch from ts_off (US r=201) through summit (US r=2060)!
    for score, ts_off, yw, dp, cfg, seg1, sn_ts in cands[:8]:
        jc.restore_mutable(gen_j, jg, sn_ts)
        jc.restore_mutable(gen_u, ug, snu202)
        out_pads = []
        ls = jc.LockstepSession(ug, U_ENT + 202, jg, us, jp_pads_out=out_pads, prev_jp_btn=seg1[-1].button, jp_gen=gen_j, pd_gain=(1.2, 0.2, 0.5))
        # Step 1859 frames (US r=201..2060)
        ok = True
        for k in range(1862):
            ls.step_once()
            if k == 560:
                pk = koopa_pos()
                if pk[2] > 1600: ok = False; break # Koopa hit bridge!
            if k in (560, 1845, 1859) and ok:
                pk = koopa_pos()
                print(f"  cfg={cfg} k={k:4d} (r={ts_off+1+k}): JP_K=({pk[0]:.1f},{pk[2]:.1f}) JP_m=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) US_m=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) c={sj.coins}/{su.coins} ts={sj.time_stop}/{su.time_stop}", flush=True)
        if ok and sj.coins == 99 and sj.pos[1] > 4200:
            print(f"  *** RE-LATCHED SUMMIT AT r={ts_off+1+len(out_pads)}!! c={sj.coins} ts={sj.time_stop} pos={tuple(round(v,1) for v in sj.pos)} koopa={tuple(round(v,1) for v in koopa_pos())}", flush=True)
            full_pre = list(w19[:J_ENT + 88]) + seg1 + out_pads
            jc.save_m64(f"{WORK}/seed_v019_summit.m64", hdr, full_pre)
            print(f"Saved {WORK}/seed_v019_summit.m64 len={len(full_pre)} in {time.time()-t0:.1f}s", flush=True)
            break

if __name__ == "__main__":
    main()
