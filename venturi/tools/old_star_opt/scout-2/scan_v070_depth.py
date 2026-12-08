#!/usr/bin/env python3
"""Scan trel=2140..2185 (and 2-frame tweaks / r=2198..2213 dust pops!) measuring EXACT
gFreeObjectList (+0x60) depth from S3's slot (0x7f8a40) to slot 60!
Find depth==0 -> REAL JP BOB-OMB S3 HOLP CLONE -> finish to 73* L6A2!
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


def slot_info(s, slot):
    pool = jc.JP["gObjectPool"]
    addr = pool + slot * 0x260
    flg = jc.read_u16(s.base, addr + 0x74)
    bhv = jc.read_u32(s.base, addr + 0x20C)
    bp = jc.read_u32(s.base, addr + 0x144)
    return flg, bhv, (bp >> 24) & 0xFF


def depth_nxt(s, start_slot, target_slot):
    pool = jc.JP["gObjectPool"]
    cur = pool + start_slot * 0x260
    tgt = pool + target_slot * 0x260
    if cur == tgt:
        return 0
    seen = {start_slot}
    for d in range(1, 120):
        nxt = jc.read_u32(s.base, cur + 0x60)
        if nxt == tgt:
            return d
        if nxt < pool or nxt >= pool + 240 * 0x260 or (nxt - pool) % 0x260 != 0:
            return None
        sl = (nxt - pool) // 0x260
        if sl in seen:
            return None
        seen.add(sl)
        cur = nxt
    return None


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
        if 2140 <= r <= 2212:
            snaps[r] = jc.dump_mutable(jp_gen, jg)
        sess.step_once()
    base = list(sess.jp_pads)
    print(f"Built J0 base in {time.time()-t0:.1f}s", flush=True)

    # Scan trel in 2140..2185 x stick tweaks + button tweaks!
    results = []
    sticks = [(-128, 0), (-96, 0), (-64, 0), (-30, 0), (0, 0), (30, 0), (64, 0), (127, 0),
              (0, -128), (0, -64), (0, 64), (0, 127), (-64, 64), (64, 64), (-64, -64), (64, -64)]
    for trel in range(2140, 2186):
        p0 = base[trel]
        for sx, sy in sticks:
            pm = GamePad(p0.button, sx, sy)
            jc.restore_mutable(jp_gen, jg, snaps[trel])
            jg.step_game(pm)
            s3_sl = None
            s3_r = None
            snap_pre = None
            for r in range(trel + 1, 2218):
                if r >= 2208:
                    snap_pre = jc.dump_mutable(jp_gen, jg)
                jg.step_game(base[r])
                if r >= 2210 and sj.red_coins == 8:
                    s3s = [o for o in jc.scan_jp_objects(sj) if o["star_idx"] == 2 and o["bhv"] == 0x7f8a40]
                    if s3s:
                        s3_sl = s3s[0]["slot"]
                        s3_r = r
                        break
            if s3_sl is None:
                continue
            hsl = (sj.held_obj - jc.JP["gObjectPool"]) // 0x260 if sj.held_obj >= jc.JP["gObjectPool"] else -1
            if hsl != 60:
                continue
            if s3_sl == 60:
                print(f"  *** DIRECT CLONE JACKPOT!! trel={trel} ({sx},{sy}) s3_r={s3_r} c={sj.coins} ***", flush=True)
                results.append((0, trel, sx, sy, s3_sl, s3_r, sj.coins))
                continue
            # Check slot 60 at s3_r - 1!
            jc.restore_mutable(jp_gen, jg, snap_pre)
            if slot_info(sj, 60)[0] == 0:
                d = depth_nxt(sj, s3_sl, 60)
                if d is not None:
                    results.append((d, trel, sx, sy, s3_sl, s3_r, sj.coins))
                    if d <= 5:
                        print(f"  ULTRA CLOSE! d={d} trel={trel} ({sx},{sy}) s3_sl={s3_sl} s3_r={s3_r} c={sj.coins}", flush=True)

    results.sort()
    print(f"\nDone in {time.time()-t0:.1f}s: {len(results)} surviving slot60! Top 15 smallest depths:", flush=True)
    for row in results[:15]:
        print("  ", row, flush=True)


if __name__ == "__main__":
    main()
