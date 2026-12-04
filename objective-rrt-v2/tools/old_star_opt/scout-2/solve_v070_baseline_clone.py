#!/usr/bin/env python3
"""Solve V070 Real JP Bob-omb S3 HOLP Clone from BASELINE J0 (where slot 60 is stolen on r=2210 at depth=2)!
Goal: shift slot 60 on r=2209 by ONLY +1..+4 slots (from depth=2 -> depth=4!) so r=2210's 4 spawns
leave slot 60 at depth==0 on r=2213 -> S3 (0x7f8a40) spawns DIRECTLY into slot 60 on r=2214!!
We sweep 1-frame & 2-frame tweaks across r=2175..2213 (stick + A/B/Z + dust spawns around r=2188..2205!).
"""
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


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, v70_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    hub_pads = list(v70_ch[len(v69):125399])  # 293f J0 hub
    u_entry = 87566

    ug = us_gen.create_game()
    for p in us_pads[:u_entry]: ug.step_game(p)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v69: jg.step_game(p)
    for p in hub_pads: jg.step_game(p)
    sess = jc.LockstepSession(ug, u_entry, jg, us_pads, jp_gen=jp_gen)
    snaps = {}
    for r in range(2220):
        if 2170 <= r <= 2214:
            snaps[r] = jc.dump_mutable(jp_gen, jg)
        sess.step_once()
    base = list(sess.jp_pads)

    # 1) Print exact free-list depth of slot 60 on BASELINE J0 from r=2185..2214!
    print("=== BASELINE J0 slot 60 free-list depth (r=2185..2214) ===", flush=True)
    jc.restore_mutable(jp_gen, jg, snaps[2184])
    for r in range(2184, 2215):
        jg.step_game(base[r])
        h, d = get_free_head_and_depth(sj, 60)
        if r >= 2185 and (r <= 2190 or r >= 2205):
            a60 = jc.JP["gObjectPool"] + 60 * 0x260
            print(f"  r={r}: depth={d} (head={h}) flg60=0x{jc.read_u16(sj.base, a60+0x74):x} bhv60=0x{jc.read_u32(sj.base, a60+0x20C):x} c={sj.coins} rc={sj.red_coins} act=0x{sj.action:x}", flush=True)

    # 2) Sweep single-frame tweaks across r=2175..2213 (including subtle stick angles, A/B/Z, neutral, half-stick!)
    #    checking if slot 60 becomes S3 (bhv==0x7f8a40, star_idx==2) OR gets depth in 0..8 at r=2213!
    print("\n=== SWEEP: 1-frame tweaks across r=2175..2213 (all sticks + buttons) ===", flush=True)
    pool = jc.JP["gObjectPool"]
    close = []
    clone_hit = None
    for trel in range(2175, 2214):
        p0 = base[trel]
        cands = [
            GamePad(p0.button, 0, 0),
            GamePad(p0.button, p0.stick_x // 2, p0.stick_y // 2),
            GamePad(p0.button, -p0.stick_x, -p0.stick_y),
            GamePad(p0.button ^ jc.A_BTN, p0.stick_x, p0.stick_y),
            GamePad(p0.button ^ jc.B_BTN, p0.stick_x, p0.stick_y),
            GamePad(p0.button ^ jc.Z_TRIG, p0.stick_x, p0.stick_y),
        ]
        for sx in (-128, -80, -40, 40, 80, 127):
            cands.append(GamePad(p0.button, sx, 0))
            cands.append(GamePad(p0.button, 0, sx))
            cands.append(GamePad(p0.button, sx, sx))
            cands.append(GamePad(p0.button, sx, -sx))
        for pm in cands:
            jc.restore_mutable(jp_gen, jg, snaps[trel])
            jg.step_game(pm)
            for r in range(trel + 1, 2216):
                jg.step_game(base[r])
            hsl = (sj.held_obj - pool) // 0x260 if sj.held_obj >= pool else -1
            if hsl != 60:
                continue
            a60 = pool + 60 * 0x260
            f60 = jc.read_u16(sj.base, a60 + 0x74)
            b60 = jc.read_u32(sj.base, a60 + 0x20C)
            i60 = (jc.read_u32(sj.base, a60 + 0x144) >> 24) & 0xFF
            if f60 != 0 and b60 == 0x7f8a40 and i60 == 2:
                print(f"  *** DIRECT CLONE JACKPOT!! trel={trel} pad=({pm.button},{pm.stick_x},{pm.stick_y}) c={sj.coins} rc={sj.red_coins} ***", flush=True)
                clone_hit = (trel, pm)
                break
            # Check if slot 60 survived to r=2213!
            if sj.red_coins == 8:
                # Quick check: was slot 60 used by S3 sparkle (0x7f5210) or still FREE?
                if f60 == 0 or b60 == 0x7f5210:
                    # Re-run to r=2213 to check exact depth!
                    jc.restore_mutable(jp_gen, jg, snaps[trel])
                    jg.step_game(pm)
                    for r in range(trel + 1, 2214):
                        jg.step_game(base[r])
                    h, d = get_free_head_and_depth(sj, 60)
                    if d is not None:
                        close.append((d, trel, pm.button, pm.stick_x, pm.stick_y, sj.coins))
                        if d <= 8:
                            print(f"  CLOSE! depth={d} trel={trel} pad=({pm.button},{pm.stick_x},{pm.stick_y}) c={sj.coins}", flush=True)
        if clone_hit:
            break

    close.sort()
    print(f"Done in {time.time()-t0:.1f}s | clone_hit={clone_hit} | surviving={len(close)} | top 10:", flush=True)
    for row in close[:10]:
        print("  ", row, flush=True)


if __name__ == "__main__":
    main()
