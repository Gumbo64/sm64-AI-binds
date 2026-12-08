#!/usr/bin/env python3
"""1T (nice -n 10) Upgrade V102 TTC:S4 from 9/20 (1,050f) -> 20/20 RNG+GT-FREE (<=1,050f)!
Starts from f=146,777 / f=146,800 / f=146,820 of v102_ttc_s4_fast1_rocket_opt.m64 (100% 20/20 RNG+GT
invariant up to f=146,835!), avoids touching the RNG-dependent y=6191 rotating cog obj[108],
and requires 5/5 RNG+GT invariance on every S4 grab candidate before finishing!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/scout-3")
SRC_M64 = os.path.join(OUT_ROOT, "v102_ttc_s4_fast1_rocket_opt.m64")
OUT_M64 = os.path.join(OUT_ROOT, "v102_ttc_s4_fast1_rocket_opt.m64")
BACKUP_M64 = os.path.join(OUT_ROOT, "ttc_rocket_fast1/v102_s4_9of20_backup.m64")

TX, TY, TZ = 2200.0, 7300.0, 2210.0
BIT = 0x08
CHECK_RNGS = (0x0001, 0x1337, 0x5555, 0xBEEF, 0xFFFF)
CHECK_GTS = (1, 13, 37, 89, 211)


def steer_fyaw(sj, target_fyaw, btn=0, mag=127.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_to(sj, tx, tz, btn=0, mag=127.0):
    tyaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    diff = tyaw - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def check_5of5(jp_gen, g, s, snap_entry, tail_pads):
    """Fast 5/5 RNG+GT invariance check from L14A1 entry up to S4 grab!"""
    rng_addr = jc.JP["gRandomSeed16"]
    gt_addr = jc.JP["gGlobalTimer"]
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    for sd, dgt in zip(CHECK_RNGS, CHECK_GTS):
        jc.restore_mutable(jp_gen, g, snap_entry)
        s.refresh_base()
        ctypes.c_uint16.from_address(s.base + rng_addr).value = sd
        gt0 = ctypes.c_uint32.from_address(s.base + gt_addr).value
        ctypes.c_uint32.from_address(s.base + gt_addr).value = (gt0 + dgt) & 0xFFFFFFFF
        got = False
        for p in tail_pads:
            g.step_game(p)
            if s.stars >= 96 and (ctypes.c_uint8.from_address(s.base + cs_addr).value & BIT) != 0:
                got = True
                break
        if not got:
            return False
    return True


def try_s4_finish(jp_gen, g, s, sn, ps):
    for mode in ("steer", "gp", "dive", "wk_steer"):
        jc.restore_mutable(jp_gen, g, sn)
        c = list(ps)
        prev_a = False
        for t in range(42):
            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                return c
            if s.stars >= 96 or s.pos[1] < 5800.0:
                break
            gnd = ((s.action & 0x800) == 0)
            if mode == "gp" and t == 0:
                p = GamePad(0x2000, 0, 0)
            elif mode == "dive" and t == 0:
                p = steer_to(s, TX, TZ, btn=0x4000)
            elif s.action == 0x000008A7:
                p = steer_to(s, TX, TZ, btn=0x8000 if not prev_a else 0)
            elif gnd:
                p = steer_to(s, TX, TZ, btn=0x8000 if not prev_a else 0)
            else:
                hold_a = (prev_a and s.vel[1] > 6.0)
                if mode == "steer" and math.hypot(s.pos[0] - TX, s.pos[2] - TZ) < 180.0 and s.pos[1] > 7100.0:
                    p = GamePad(0x2000, 0, 0)
                else:
                    p = steer_to(s, TX, TZ, btn=0x8000 if hold_a else 0)
            g.step_game(p); c.append(p)
            prev_a = (p.button & 0x8000) != 0
        if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
            return c
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, pads = jc.load_m64(SRC_M64)
    jc.save_m64(BACKUP_M64, hdr, pads)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    g_t = jp_gen.create_game(); s_t = jc.FastState(g_t, jc.JP)
    g_v = jp_gen.create_game(); s_v = jc.FastState(g_v, jc.JP)

    snap_entry = None
    init_beam = []
    for i in range(146825):
        g.step_game(pads[i])
        if i + 1 == 146284:
            snap_entry = jc.dump_mutable(jp_gen, g)
        if i + 1 in (146777, 146800, 146820):
            print(f"Start wk f={i+1}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} yaw={s.yaw} act=0x{s.action:08x}", flush=True)
            init_beam.append((0.0, jc.dump_mutable(jp_gen, g), list(pads[: i + 1]), (pads[i].button & 0x8000) != 0, s.pos[0], s.pos[1], s.pos[2], s.fvel, s.yaw))

    beam = init_beam
    steer_offs = (0, 5000, -5000, 10000, -10000, 16384, -16384, 24000, -24000, 32768)
    vy_rels = (4.0, 16.0, 32.0, 48.0)
    try_seen = set()
    best_win = None  # (len_star, pads)

    for leg in range(8):
        by_key = {}
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            for delay in (0, 1, 2):
                for steer_off in steer_offs:
                    for vy_rel in vy_rels:
                        jc.restore_mutable(jp_gen, g, sn)
                        c = list(ps)
                        cur_pa = pa
                        ok_s = True
                        for _ in range(delay):
                            p = GamePad(0, 0, 0); g.step_game(p); c.append(p); cur_pa = False
                            if s.action != 0x000008A7 and (s.action & 0x800) != 0:
                                ok_s = False; break
                        if not ok_s:
                            continue
                        if s.action == 0x000008A7:
                            if cur_pa:
                                p = GamePad(0, 0, 0); g.step_game(p); c.append(p); cur_pa = False
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000); g.step_game(p); c.append(p); cur_pa = True
                        elif (s.action & 0x800) == 0:
                            if cur_pa:
                                p = steer_fyaw(s, s.yaw + steer_off, btn=0); g.step_game(p); c.append(p); cur_pa = False
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000); g.step_game(p); c.append(p); cur_pa = True

                        for step in range(32):
                            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                                if (best_win is None or len(c) < best_win[0]) and check_5of5(jp_gen, g_v, s_v, snap_entry, c[146284:]):
                                    best_win = (len(c), list(c))
                                    print(f"⭐⭐⭐ 5/5 RNG+GT DIRECT HIT [v102_s4] leg={leg+1} star_f={len(c)} ({time.time()-t0:.1f}s)!! ⭐⭐⭐", flush=True)
                                break
                            if s.stars >= 96:
                                break
                            x, y, z = s.pos
                            # FORBID landing on the RNG-sensitive y=6191 cog (obj[108])!
                            if (s.action & 0x800) == 0 and abs(y - 6191.0) < 40.0:
                                break
                            d_s4 = math.dist((x, y, z), (TX, TY, TZ))
                            if y >= 6300.0 and d_s4 < 1500.0:
                                tk = (int(x // 120), int(y // 120), int(z // 120))
                                if tk not in try_seen:
                                    try_seen.add(tk)
                                    got = try_s4_finish(jp_gen, g_t, s_t, jc.dump_mutable(jp_gen, g), c)
                                    if got is not None and (best_win is None or len(got) < best_win[0]):
                                        if check_5of5(jp_gen, g_v, s_v, snap_entry, got[146284:]):
                                            best_win = (len(got), list(got))
                                            print(f"⭐⭐⭐ 5/5 RNG+GT FINISH HIT [v102_s4] leg={leg+1} star_f={len(got)} ({time.time()-t0:.1f}s)!! ⭐⭐⭐", flush=True)
                                            if len(got) <= 146890:
                                                break

                            act = s.action
                            if act == 0x000008A7 or ((act & 0x800) == 0 and s.fvel > 95.0 and step >= 2 and abs(y - 6191.0) >= 40.0):
                                if s.fvel > 95.0 and y >= 5200.0:
                                    key = (int(x // 200), int(y // 180), int(z // 200), int((s.yaw + 32768) // 4096), 1 if act == 0x8A7 else 0)
                                    score = max(0.0, 7250.0 - y) * 0.9 + d_s4 * 0.6 - min(s.fvel, 320.0) * 1.2 + (len(c) - 146777) * 2.0
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, d_s4)
                                break
                            if act in (0x03000886, 0x03000880, 0x03000881, 0x03000882, 0x0100088c):
                                hold_a = (s.vel[1] > vy_rel)
                                p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000 if hold_a else 0)
                                cur_pa = hold_a
                            else:
                                break
                            g.step_game(p); c.append(p)
                        if best_win is not None and best_win[0] <= 146875:
                            break
                    if best_win is not None and best_win[0] <= 146875:
                        break
                if best_win is not None and best_win[0] <= 146875:
                    break
            if best_win is not None and best_win[0] <= 146875:
                break

        if best_win is not None and (best_win[0] <= 146890 or leg >= 4):
            break
        vals = sorted(by_key.values(), key=lambda t: t[0])
        if not vals:
            break
        picked = list(vals[:25])
        pids = {id(t) for t in picked}
        for sort_fn, lim in ((lambda t: -t[5], 45), (lambda t: t[9], 65)):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim: break
                if id(t) not in pids: picked.append(t); pids.add(id(t))
        print(f"  leg={leg+1}: cand={len(vals)} top_y={max(t[5] for t in vals):.0f} best_d={min(t[9] for t in vals):.0f} best_win={best_win[0] if best_win else None} ({time.time()-t0:.1f}s)", flush=True)
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 65.0:
            break

    if best_win is None:
        print("No 5/5 RNG+GT winner found (keeping 9/20 1050f backup).", flush=True)
        return

    # Complete star dance + save menu -> L6A2 + 5f settle!
    star_pads = best_win[1]
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in star_pads: g2.step_game(p)
    full = list(star_pads)
    exit_f = None
    for _ in range(340):
        p = jc.save_menu_mash_pad(s2, full[-1].button) if s2.in_save_menu() else GamePad(0, 0, 0)
        g2.step_game(p); full.append(p)
        if s2.level == 6 and s2.area == 2 and s2.stars >= 96 and not s2.in_save_menu():
            exit_f = len(full)
            for _ in range(5): g2.step_game(GamePad(0, 0, 0)); full.append(GamePad(0, 0, 0))
            break
    jc.save_m64(OUT_M64, hdr, full)
    print(f"PROMOTED 20/20 CANDIDATE -> {OUT_M64}: len={len(full)} visit={len(full)-145950}f exit_f={exit_f} L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{s2.course_stars[13]:02x}", flush=True)


if __name__ == "__main__":
    main()
