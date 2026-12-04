#!/usr/bin/env python3
"""Solve #226 Target 2: V070 TTM:100c+S3 Real JP Bob-omb S3 HOLP Clone (<= +30f course delta, RNG-free!).
On baseline J0 (293f hub from chain/v069.m64):
  r=2207: depth(slot 60) = 5
  r=2208: depth(slot 60) = 3 (2 landing dust puffs popped!)
  r=2209: depth(slot 60) = 3
  r=2210: RC#8 spawns 4 objects, stealing slot 60 by literally 1 single slot!
Goal:
  1. Find a tiny 1-2 frame tweak in r=2140..2211 (e.g. holding A 1f longer to skip 1 landing dust at r=2208,
     or shifting dust timing) so slot 60 is at depth==0 when S3 (0x7f8a40, idx=2) spawns -> S3 CLONES INTO HELD slot 60!!
  2. With S3 cloned in Mario's hands (c=99), grab the 100th coin -> jump into 100c star (dropping S3 at feet!)
     -> JP -10f faster 100c dance -> grab dropped S3 -> exit L6A2!
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def get_free_head_and_depth(s, target_slot):
    pool = jc.JP["gObjectPool"]
    free = {sl for sl in range(240) if jc.read_u16(s.base, pool + sl * 0x260 + 0x74) == 0}
    if target_slot not in free:
        return None, None
    nxts = {}
    for sl in free:
        nx = jc.read_u32(s.base, pool + sl * 0x260 + 0x60)
        if pool <= nx < pool + 240 * 0x260 and (nx - pool) % 0x260 == 0:
            nsl = (nx - pool) // 0x260
            if nsl in free:
                nxts[sl] = nsl
    heads = free - set(nxts.values())
    for h in heads:
        cur = h
        for d in range(240):
            if cur == target_slot:
                return h, d
            if cur not in nxts:
                break
            cur = nxts[cur]
    return None, None


def check_cloned_s3(sj, pool):
    hsl = (sj.held_obj - pool) // 0x260 if sj.held_obj >= pool else -1
    if hsl != 60:
        return False, hsl, 0, 0
    a60 = pool + 60 * 0x260
    f60 = jc.read_u16(sj.base, a60 + 0x74)
    b60 = jc.read_u32(sj.base, a60 + 0x20C)
    i60 = (jc.read_u32(sj.base, a60 + 0x144) >> 24) & 0xFF
    return (f60 != 0 and b60 == 0x7f8a40 and i60 == 2), hsl, f60, b60


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, v70_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    hub_pads = list(v70_ch[len(v69):125399])  # 293f J0 hub
    u_entry = 87566
    pool = jc.JP["gObjectPool"]

    ug = us_gen.create_game()
    for p in us_pads[:u_entry]: ug.step_game(p)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v69: jg.step_game(p)
    for p in hub_pads: jg.step_game(p)
    sess = jc.LockstepSession(ug, u_entry, jg, us_pads, jp_gen=jp_gen)
    snaps = {}
    for r in range(2230):
        if 2135 <= r <= 2214:
            snaps[r] = jc.dump_mutable(jp_gen, jg)
        sess.step_once()
    base = list(sess.jp_pads)

    # 1. Print baseline J0 r=2195..2215 actions, pos, depth(60), and spawned objects!
    print("=== BASELINE J0 r=2195..2215 ===", flush=True)
    jc.restore_mutable(jp_gen, jg, snaps[2195])
    prev_act = {sl for sl in range(240) if jc.read_u16(sj.base, pool + sl * 0x260 + 0x74) != 0}
    for r in range(2195, 2216):
        jg.step_game(base[r])
        cur_act = {sl for sl in range(240) if jc.read_u16(sj.base, pool + sl * 0x260 + 0x74) != 0}
        spawned = sorted(cur_act - prev_act)
        despawned = sorted(prev_act - cur_act)
        prev_act = cur_act
        h, d = get_free_head_and_depth(sj, 60)
        p = base[r]
        if r >= 2200 or spawned or despawned:
            sp_info = [(sl, hex(jc.read_u32(sj.base, pool + sl * 0x260 + 0x20C))) for sl in spawned]
            print(f"  r={r}: d60={d} c={sj.coins} rc={sj.red_coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) a=0x{sj.action:x} pad=({p.button:x},{p.stick_x},{p.stick_y}) +sp={sp_info} -dp={despawned}", flush=True)

    # 2. Sweep 1-frame tweaks across r=2135..2211 (checking ALL frames r=2211..2222 for DIRECT S3 CLONE into slot 60!)
    print("\n=== SWEEP 1: 1-frame tweaks across r=2135..2211 ===", flush=True)
    hits = []
    near = []
    for trel in range(2135, 2212):
        p0 = base[trel]
        cands = [
            GamePad(p0.button ^ jc.A_BTN, p0.stick_x, p0.stick_y),
            GamePad(p0.button ^ jc.B_BTN, p0.stick_x, p0.stick_y),
            GamePad(p0.button ^ jc.Z_TRIG, p0.stick_x, p0.stick_y),
            GamePad(p0.button, 0, 0),
            GamePad(p0.button, p0.stick_x // 2, p0.stick_y // 2),
            GamePad(p0.button, -p0.stick_x, -p0.stick_y),
        ]
        for sx in (-128, -64, 64, 127):
            cands.append(GamePad(p0.button, sx, 0))
            cands.append(GamePad(p0.button, 0, sx))
            cands.append(GamePad(p0.button ^ jc.A_BTN, sx, 0))
        for pm in cands:
            jc.restore_mutable(jp_gen, jg, snaps[trel])
            jg.step_game(pm)
            hit_r = None
            d_at_rc = None
            for r in range(trel + 1, 2224):
                jg.step_game(base[r])
                ok, hsl, f60, b60 = check_cloned_s3(sj, pool)
                if hsl != 60 and r >= 2200:
                    break
                if ok:
                    hit_r = r
                    break
                if r == 2209 and hsl == 60:
                    _, d_at_rc = get_free_head_and_depth(sj, 60)
            if hit_r is not None:
                print(f"  *** DIRECT S3 CLONE JACKPOT!! trel={trel} hit_r={hit_r} pad=({pm.button:x},{pm.stick_x},{pm.stick_y}) c={sj.coins} rc={sj.red_coins} pos={tuple(round(x,1) for x in sj.pos)} ***", flush=True)
                hits.append((trel, hit_r, pm))
                if len(hits) >= 8:
                    break
            elif d_at_rc is not None and d_at_rc in (4, 5, 6):
                near.append((d_at_rc, trel, pm.button, pm.stick_x, pm.stick_y))
                print(f"  NEAR! d60@2209={d_at_rc} trel={trel} pad=({pm.button:x},{pm.stick_x},{pm.stick_y})", flush=True)
        if len(hits) >= 8:
            break

    # 3. Also test 2-frame A-hold / neutral tweaks in r=2180..2210 if no direct hit yet!
    if not hits:
        print("\n=== SWEEP 2: 2-frame A/stick tweaks across r=2180..2210 ===", flush=True)
        for t1 in range(2180, 2210):
            for mod_name, fn in [
                ("hold_A_2f", lambda p: GamePad(p.button | jc.A_BTN, p.stick_x, p.stick_y)),
                ("rel_A_2f", lambda p: GamePad(p.button & ~jc.A_BTN, p.stick_x, p.stick_y)),
                ("neutral_2f", lambda p: GamePad(p.button, 0, 0)),
                ("rev_2f", lambda p: GamePad(p.button, -p.stick_x, -p.stick_y)),
                ("half_2f", lambda p: GamePad(p.button, p.stick_x // 2, p.stick_y // 2)),
            ]:
                jc.restore_mutable(jp_gen, jg, snaps[t1])
                jg.step_game(fn(base[t1]))
                jg.step_game(fn(base[t1 + 1]))
                for r in range(t1 + 2, 2224):
                    jg.step_game(base[r])
                    ok, hsl, f60, b60 = check_cloned_s3(sj, pool)
                    if ok:
                        print(f"  *** 2F DIRECT S3 CLONE JACKPOT!! t1={t1} {mod_name} hit_r={r} c={sj.coins} rc={sj.red_coins} ***", flush=True)
                        hits.append((t1, r, mod_name))
                        break
                    if r == 2209 and hsl == 60:
                        _, d60 = get_free_head_and_depth(sj, 60)
                        if d60 is not None and d60 in (4, 5):
                            print(f"  2F NEAR! d60@2209={d60} t1={t1} {mod_name}", flush=True)

    print(f"\nDone in {time.time()-t0:.1f}s | hits={len(hits)} near={len(near)}", flush=True)


if __name__ == "__main__":
    main()
