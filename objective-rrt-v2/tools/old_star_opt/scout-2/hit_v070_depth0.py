#!/usr/bin/env python3
"""Surgical V070 Bob-omb S3 HOLP Clone solver!
On trel=2179 (-30, 0) (and the other 6 surviving slot-60 configs), slot 60 is FREE at rel=2213
just ~9 slots behind S3's slot (98) on gFreeObjectList!
We test:
  1) Exact gFreeObjectList walk (both nxt +0x60 and prv +0x64) to verify exact depth!
  2) Sweep ALL 1-frame/multi-frame dust-popping moves during rel=2188..2213 (jumps, skids, run direction,
     mushroom orbit delay k_delay=0..25f with full stick mag=127 & A-jumps!) to shift gFreeObjectList
     by those exact ~9 slots -> depth == 0 -> S3 (0x7f8a40) SPAWNS DIRECTLY IN slot 60!!
  3) The instant S3 == slot 60 (held_sl == 60!), finish the coin + 100c jump-drop + JP dance + S3 grab -> 73* L6A2!
"""
import math
import os
import random
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def steer(s_cur, tx, tz, mag=127.0):
    dx = tx - s_cur.pos[0]
    dz = tz - s_cur.pos[2]
    if dx * dx + dz * dz < 1e-9:
        return 0, 0
    rel = math.atan2(dx, dz) - s_cur.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx = math.sin(rel); sy = -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx / m * mag)))), max(-128, min(127, int(round(sy / m * mag))))


def slot_info(s, slot):
    pool = jc.JP["gObjectPool"]
    addr = pool + slot * 0x260
    flg = jc.read_u16(s.base, addr + 0x74)
    bhv = jc.read_u32(s.base, addr + 0x20C)
    bp = jc.read_u32(s.base, addr + 0x144)
    x = jc.read_f32(s.base, addr + 0xA0)
    y = jc.read_f32(s.base, addr + 0xA4)
    z = jc.read_f32(s.base, addr + 0xA8)
    return flg, bhv, (bp >> 24) & 0xFF, (round(x, 1), round(y, 1), round(z, 1))


def walk_freelist(s, start_slot, target_slot, off=0x60):
    pool = jc.JP["gObjectPool"]
    cur = pool + start_slot * 0x260
    tgt = pool + target_slot * 0x260
    chain = [start_slot]
    for d in range(1, 100):
        nxt = jc.read_u32(s.base, cur + off)
        if nxt == tgt:
            chain.append(target_slot)
            return d, chain
        if nxt < pool or nxt >= pool + 240 * 0x260 or (nxt - pool) % 0x260 != 0:
            return None, chain
        sl = (nxt - pool) // 0x260
        if sl in chain:
            return None, chain
        chain.append(sl)
        cur = nxt
    return None, chain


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
    sn2179 = None
    for r in range(2220):
        if r == 2179:
            sn2179 = jc.dump_mutable(jp_gen, jg)
        sess.step_once()
    base = list(sess.jp_pads)

    # Check exact freelist chain on trel=2179 (-30, 0) at rel=2213!
    jc.restore_mutable(jp_gen, jg, sn2179)
    p2179 = GamePad(base[2179].button, -30, 0)
    jg.step_game(p2179)
    snaps = {}
    for r in range(2180, 2214):
        if 2188 <= r <= 2213:
            snaps[r] = jc.dump_mutable(jp_gen, jg)
        jg.step_game(base[r])
    d_nxt, ch_nxt = walk_freelist(sj, 98, 60, 0x60)
    d_prv, ch_prv = walk_freelist(sj, 98, 60, 0x64)
    print(f"At rel=2213 on trel=2179(-30,0): d_nxt={d_nxt} chain={ch_nxt[:15]} | d_prv={d_prv} chain={ch_prv[:15]}", flush=True)
    # Also check rel=2206..2213 Mario actions & positions!
    jc.restore_mutable(jp_gen, jg, snaps[2205])
    for r in range(2205, 2215):
        print(f"  r={r}: M={tuple(round(v,1) for v in sj.pos)} act=0x{sj.action:x} c={sj.coins} rc={sj.red_coins} flg60=0x{slot_info(sj,60)[0]:x}", flush=True)
        jg.step_game(base[r])

    # TEST A: Right AFTER RC#8 is collected (r=2210..2213, 4 frames BEFORE S3 spawns on r=2214!)
    # AND right BEFORE RC#8 (r=2188..2210)!
    # Remember: Mario is ALREADY grounded on the mushroom at r=2206..2213 (y=-1740.0, act=ACT_HOLD_WALKING)!
    # Can Mario pop 9 free-list slots during r=2195..2213 via skidding / jumping / landing / running on mushroom?
    print("\n=== TEST A: Sweep dust-popping tweaks in r=2190..2213 on trel=2179(-30,0) ===", flush=True)
    rng = random.Random(2026)
    best_depth = 999
    clone_win = None

    # First: try single/short bursts of (A jump / full stick / skid reverse) starting at r0 in 2195..2212!
    # Also try walking AROUND RC#8 on the mushroom (r=2205..2209): mushroom center is around (-1580, -1740, -2630),
    # RC#8 is at (-1600, -1650, -2500) -> +Z from Mario! So steering -Z (toward (-1580, -2780)) moves AWAY from RC#8!
    rc8_x, rc8_z = -1600.0, -2500.0
    for trial in range(400):
        # Pick either: (a) tweak r=2205..2213 (after landing on mushroom!) or (b) tweak r=2188..2205 (before landing!)
        if trial < 250:
            # Delay RC#8 by k_d frames at r=2205 (steering AWAY from RC#8 with skids/jumps to pop dust!), then hit RC#8!
            jc.restore_mutable(jp_gen, jg, snaps[2205])
            seq = []
            k_d = rng.randint(1, 28)
            jump_f = rng.randint(-1, k_d)
            # Alternate away direction to trigger skid dust (ACT_HOLD_DECELERATING spawns dust every frame!)
            ang1 = rng.uniform(130, 230)  # generally -Z away from RC#8 (-1600, -2500)!
            ang2 = ang1 + rng.choice([-180, -150, 150, 180])
            sw = rng.randint(2, max(2, k_d - 1))
            for k in range(k_d):
                ang = ang1 if (k // sw) % 2 == 0 else ang2
                tx = sj.pos[0] + 400.0 * math.sin(math.radians(ang))
                tz = sj.pos[2] + 400.0 * math.cos(math.radians(ang))
                sx, sy = steer(sj, tx, tz, mag=127.0)
                btn = jc.A_BTN if (k == jump_f) else 0
                p = GamePad(btn, sx, sy)
                jg.step_game(p); seq.append(p)
                if sj.red_coins == 8 or sj.pos[1] < -1900:
                    break
            if sj.pos[1] < -1900:
                continue
            hsl = (sj.held_obj - jc.JP["gObjectPool"]) // 0x260 if sj.held_obj >= jc.JP["gObjectPool"] else -1
            if hsl != 60 or slot_info(sj, 60)[0] != 0:
                continue
            # Now steer into RC#8 & wait up to 10f for S3 spawn!
            rc8_f = None
            for k in range(25):
                sx, sy = steer(sj, rc8_x, rc8_z, mag=127.0)
                btn = jc.A_BTN if (sj.red_coins == 8 and k % 4 == 0 and rng.random() < 0.3) else 0
                p = GamePad(btn, sx, sy)
                jg.step_game(p); seq.append(p)
                if sj.red_coins == 8 and rc8_f is None:
                    rc8_f = k
                if rc8_f is not None:
                    f60, b60, i60, p60 = slot_info(sj, 60)
                    if f60 != 0 and i60 == 2 and b60 == 0x7f8a40:
                        print(f"  *** JACKPOT S3 CLONE!! trial={trial} k_d={k_d}f c={sj.coins} rc={sj.red_coins} M={tuple(round(v,1) for v in sj.pos)} pos60={p60} ***", flush=True)
                        clone_win = (2205, seq)
                        break
                    s3s = [o for o in jc.scan_jp_objects(sj) if o["star_idx"] == 2 and o["bhv"] == 0x7f8a40]
                    if s3s:
                        # Measure how close slot 60 was right before spawn (check 1f before)
                        break
            if clone_win:
                break
        else:
            # Random 3..8f stick/A burst on r=2208..2213 (just before & right after RC#8!)
            jc.restore_mutable(jp_gen, jg, snaps[2207])
            seq = []
            for k in range(14):
                if k < 8:
                    sx = rng.randint(-128, 127); sy = rng.randint(-128, 127)
                    btn = jc.A_BTN if rng.random() < 0.2 else 0
                    p = GamePad(btn, sx, sy)
                else:
                    sx, sy = steer(sj, rc8_x, rc8_z, mag=127.0)
                    p = GamePad(0, sx, sy)
                jg.step_game(p); seq.append(p)
                if sj.red_coins == 8:
                    f60, b60, i60, p60 = slot_info(sj, 60)
                    if f60 != 0 and i60 == 2 and b60 == 0x7f8a40:
                        print(f"  *** JACKPOT S3 CLONE (burst)!! trial={trial} c={sj.coins} rc={sj.red_coins} pos60={p60} ***", flush=True)
                        clone_win = (2207, seq)
                        break
            if clone_win:
                break

    print(f"Test A done in {time.time()-t0:.1f}s | clone_win={clone_win is not None}", flush=True)
    if clone_win:
        r_start, seq = clone_win
        out_s = os.path.join(WORK, "seed_v070_cloned_s3.m64")
        seed_pads = list(v69) + hub_pads + base[:2179] + [p2179] + base[2180:r_start] + seq
        jc.save_m64(out_s, hdr, seed_pads)
        print(f"SAVED REAL JP BOB-OMB S3 CLONE SEED: {out_s} ({len(seed_pads)}f)!!", flush=True)


if __name__ == "__main__":
    main()
