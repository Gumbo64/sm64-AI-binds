#!/usr/bin/env python3
"""Solve #226 Target 2: V070 TTM:100c+S3 via REAL JP Bob-omb S3 HOLP Clone!
Starts from chain/v069.m64 (125,106f) + chain/v070 hub (293f, J0 w=0 so c=99 at rel=2210).
Key breakthrough from prior probe:
  - At rel=2186, Mario grabs an exploding Bob-omb in slot 60 (held_slot=60, flg=0x0).
  - A 1-frame tweak trel=2179 (-30, 0) makes slot 60 SURVIVE rel=2210 at depth=9 on gFreeObjectList!
  - Shifting gFreeObjectList by ~9 slots (via trel=2170..2185 tweaks OR calibrated mushroom walk delay k_delay=1..20f
    before RC#8 at rel=2207) puts slot 60 at depth==0 -> S3 (idx=2) SPAWNS DIRECTLY INTO slot 60!
  - Mario is holding S3! Grab 1 coin (or let slot 213 auto-hit c=100) -> jump into 100c star (drops S3 at feet!)
    -> mash JP 100c dance (-10f vs US!) -> grab cloned S3 1f later -> 73* L6A2 at <= +15f course delta!!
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
    x = jc.read_f32(s.base, addr + 0xA0)
    y = jc.read_f32(s.base, addr + 0xA4)
    z = jc.read_f32(s.base, addr + 0xA8)
    bp = jc.read_u32(s.base, addr + 0x144)
    return flg, bhv, (bp >> 24) & 0xFF, (round(x, 1), round(y, 1), round(z, 1))


def free_list_distance(s, from_slot, target_slot):
    """Walk gFreeObjectList next pointer (+0x60) from from_slot to target_slot."""
    pool = jc.JP["gObjectPool"]
    cur_addr = pool + from_slot * 0x260
    target_addr = pool + target_slot * 0x260
    for d in range(250):
        if cur_addr == target_addr:
            return d
        nxt = jc.read_u32(s.base, cur_addr + 0x60)
        if nxt == 0 or nxt < pool or nxt >= pool + 240 * 0x260:
            break
        cur_addr = nxt
    return None


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, v70_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    hub_pads = list(v70_ch[len(v69):125399])  # 293f J0 (w=0) hub!
    u_entry = 87566

    # Build Lockstep base J0 pads from rel=0..2220
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_entry]: ug.step_game(p)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v69: jg.step_game(p)
    for p in hub_pads: jg.step_game(p)
    sess = jc.LockstepSession(ug, u_entry, jg, us_pads, jp_gen=jp_gen)
    snaps = {}
    for r in range(2220):
        if 2165 <= r <= 2212:
            snaps[r] = jc.dump_mutable(jp_gen, jg)
        sess.step_once()
    base_pads = list(sess.jp_pads)
    print(f"Built J0 base ({len(base_pads)}f) in {time.time()-t0:.1f}s: rel=2219 c={sj.coins} rc={sj.red_coins} held=0x{sj.held_obj:x}", flush=True)

    # Check exact held_slot & RC#8 position at rel=2207!
    jc.restore_mutable(jp_gen, jg, snaps[2207])
    rc8_objs = [o for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f8a90]
    held_sl = (sj.held_obj - jc.JP["gObjectPool"]) // 0x260 if sj.held_obj >= jc.JP["gObjectPool"] else -1
    print(f"At rel=2207: M={tuple(round(v,1) for v in sj.pos)} c={sj.coins} rc={sj.red_coins} held_sl={held_sl} flg60={slot_info(sj, 60)[0]:#x} rc8={[tuple(round(v,1) for v in o['pos']) for o in rc8_objs]}", flush=True)

    # Sweep 1: trel in 2166..2185 x stick perturbations -> check if slot 60 survives rel=2210 (flg==0) & spawns S3 (idx=2)!
    print("\n=== SWEEP 1: trel=2166..2185 single-frame tweaks for S3 == slot 60 ===", flush=True)
    surviving = []  # (trel, sx, sy, s3_slot, dist_to_60)
    clone_hits = []
    for trel in range(2166, 2186):
        p_orig = base_pads[trel]
        for sx, sy in [(-128, 0), (-96, 0), (-64, 0), (-30, 0), (0, 0), (30, 0), (64, 0), (127, 0),
                       (0, -128), (0, -64), (0, 64), (0, 127), (-64, 64), (64, 64), (-64, -64), (64, -64)]:
            pm = GamePad(p_orig.button, sx, sy)
            jc.restore_mutable(jp_gen, jg, snaps[trel])
            jg.step_game(pm)
            for r in range(trel + 1, 2216):
                jg.step_game(base_pads[r])
            hsl = (sj.held_obj - jc.JP["gObjectPool"]) // 0x260 if sj.held_obj >= jc.JP["gObjectPool"] else -1
            if hsl != 60:
                continue
            flg60, bhv60, idx60, pos60 = slot_info(sj, 60)
            # Check if S3 spawned anywhere (star_idx == 2, bhv == 0x7f8a40 — NOT the hidden spawner 0x7f8a70!)
            s3s = [o for o in jc.scan_jp_objects(sj) if o["star_idx"] == 2 and o["bhv"] == 0x7f8a40]
            if flg60 != 0 and idx60 == 2 and bhv60 == 0x7f8a40:
                print(f"  *** DIRECT CLONE JACKPOT!! trel={trel} ({sx},{sy}): slot 60 IS S3! c={sj.coins} rc={sj.red_coins} pos60={pos60} ***", flush=True)
                clone_hits.append((trel, pm, 0, None))
            elif s3s:
                s3_sl = s3s[0]["slot"]
                # Re-check at rel=2213 (just BEFORE S3 spawns at 2214!) to measure free-list distance!
                jc.restore_mutable(jp_gen, jg, snaps[trel])
                jg.step_game(pm)
                for r in range(trel + 1, 2213):
                    jg.step_game(base_pads[r])
                if slot_info(sj, 60)[0] == 0:
                    d60 = free_list_distance(sj, s3_sl, 60)
                    surviving.append((d60 if d60 is not None else 999, trel, sx, sy, pm, s3_sl, sj.coins))
                    if d60 is not None and d60 <= 12:
                        print(f"  SURVIVED! trel={trel} ({sx},{sy}): slot60 FREE at 2213! depth={d60} (s3_sl={s3_sl}) c={sj.coins}", flush=True)

    surviving.sort(key=lambda x: x[0])
    print(f"Sweep 1 done in {time.time()-t0:.1f}s: {len(clone_hits)} direct clones, {len(surviving)} surviving slot60 (best depth={surviving[0][0] if surviving else None})!", flush=True)

    # Sweep 2: Take top surviving configs (e.g. depth=1..12!) and delay RC#8 at rel=2207 on the mushroom using calibrated steer()!
    if not clone_hits and surviving:
        print("\n=== SWEEP 2: Mushroom RC#8 delay (k_delay=1..24f) on top surviving slot60 configs ===", flush=True)
        # RC#8 is at rc8_pos; mushroom center is slightly offset! Let's check Mario's position at rel=2207 and steer 120u away from RC#8, then straight into RC#8!
        rc8_pos = rc8_objs[0]["pos"] if rc8_objs else (-2300.0, -2500.0, -3400.0)
        for d60, trel, sx, sy, pm, s3_sl, c0 in surviving[:8]:
            jc.restore_mutable(jp_gen, jg, snaps[trel])
            jg.step_game(pm)
            for r in range(trel + 1, 2206):
                jg.step_game(base_pads[r])
            sn2206 = jc.dump_mutable(jp_gen, jg)
            # Orbit/step away from RC#8 for k_delay frames, then steer straight into RC#8!
            for dir_ang in (0, 60, 120, 180, 240, 300):
                for k_delay in range(1, 22):
                    jc.restore_mutable(jp_gen, jg, sn2206)
                    dseq = []
                    hit_early = False
                    # Walk away from RC#8 at dir_ang for k_delay frames
                    tx_away = sj.pos[0] + 300.0 * math.sin(math.radians(dir_ang))
                    tz_away = sj.pos[2] + 300.0 * math.cos(math.radians(dir_ang))
                    for kd in range(k_delay):
                        # Small stick (65) so Mario stays on the mushroom & spawns dust!
                        dsx, dsy = steer(sj, tx_away, tz_away, mag=75.0)
                        p = GamePad(0, dsx, dsy)
                        jg.step_game(p); dseq.append(p)
                        if sj.red_coins == 8:
                            hit_early = True; break
                    if hit_early or sj.pos[1] < rc8_pos[1] - 250:
                        continue
                    # Check if slot 60 is STILL free & held_sl == 60!
                    hsl = (sj.held_obj - jc.JP["gObjectPool"]) // 0x260 if sj.held_obj >= jc.JP["gObjectPool"] else -1
                    if hsl != 60 or slot_info(sj, 60)[0] != 0:
                        continue
                    # Now steer straight into RC#8 (collect RC#8 -> wait 8f for S3 spawn!)
                    rc8_hit = False
                    for kf in range(24):
                        dsx, dsy = steer(sj, rc8_pos[0], rc8_pos[2], mag=127.0)
                        p = GamePad(0, dsx, dsy)
                        jg.step_game(p); dseq.append(p)
                        if sj.red_coins == 8 and not rc8_hit:
                            rc8_hit = True
                        if rc8_hit:
                            flg60, bhv60, idx60, pos60 = slot_info(sj, 60)
                            if flg60 != 0 and idx60 == 2 and bhv60 == 0x7f8a40:
                                print(f"  *** SWEEP 2 CLONE JACKPOT!! trel={trel} ({sx},{sy}) ang={dir_ang} k_delay={k_delay}f: slot60 IS S3! c={sj.coins} rc={sj.red_coins} pos60={pos60} M={tuple(round(v,1) for v in sj.pos)} ***", flush=True)
                                clone_hits.append((trel, pm, k_delay, dseq))
                                break
                    if clone_hits:
                        break
                if clone_hits:
                    break
            if clone_hits:
                break

    print(f"Total time: {time.time()-t0:.1f}s | CLONE HITS: {len(clone_hits)}", flush=True)
    if clone_hits:
        trel, pm, k_delay, dseq = clone_hits[0]
        # Save seed right when Mario is HOLDING cloned S3!
        seed_pads = list(v69) + hub_pads + base_pads[:trel] + [pm]
        if dseq is None:
            seed_pads += base_pads[trel + 1:2216]
        else:
            seed_pads += base_pads[trel + 1:2206] + dseq
        out_s = os.path.join(WORK, "seed_v070_cloned_s3.m64")
        jc.save_m64(out_s, hdr, seed_pads)
        print(f"SAVED CLONED S3 SEED: {out_s} ({len(seed_pads)}f)!", flush=True)


if __name__ == "__main__":
    main()
