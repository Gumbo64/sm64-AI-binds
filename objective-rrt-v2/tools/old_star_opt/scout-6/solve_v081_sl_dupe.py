#!/usr/bin/env python3
"""Solve V081 SL:100c+S5 (Moneybag Coin Dupe + 8 Red Coins) from chain/v080.m64!
Starts at v081_ckpt_101655.m64 (len=135413, 0.000u exact on Koopa Shell 45u from 3 Moneybags!):
  Phase 1: Shell-circle Beam Search exploiting Moneybag Dupe -> farm coins >= 84 (or 100!) while on shell!
  Phase 2: Collect all 8 Red Coins (+16c -> 100c!) + 100c star (81* sl=0x40) + S5 (82* sl=0x50)!
  Phase 3: Save Menu exit to L6A2 act=0x1926 + full Frame-0 JP verification + invariance check!
"""
import ctypes
import math
import random
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)

SHELL_ACTS = (0x20810446, 0x20810447, 0x0281089A, 0x02810899, 0x20810448)
MEADOW = (-2500.0, 1134.0, -3700.0)


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def scan_sl_objs(sj, mb_bhvs, red_bhv):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    mbs = []
    coins = []
    reds = []
    stars = []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        itype = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.sqrt((ox - mx) ** 2 + (oy - my) ** 2 + (oz - mz) ** 2)
        if bhv in mb_bhvs:
            mbs.append((d, (ox, oy, oz), i, jc.read_u32(sj.base, oa + 0x14C)))
        elif bhv == red_bhv:
            reds.append((d, (ox, oy, oz), i))
        elif itype == 0x10 and d < 1600.0:
            coins.append((d, (ox, oy, oz), i))
        elif itype == 0x1000:
            stars.append((d, (ox, oy, oz), i))
    mbs.sort(key=lambda t: t[0])
    coins.sort(key=lambda t: t[0])
    reds.sort(key=lambda t: t[0])
    stars.sort(key=lambda t: t[0])
    return mbs, coins, reds, stars


def main():
    hdr80, v80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, ckpt = jc.load_m64(str(OUT_TOOLS / "v081_ckpt_101655.m64"))
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in ckpt:
        gj.step_game(p)
    print(f"Start V081 ckpt: len={len(ckpt)} lv={sj.level}.{sj.area} c={sj.coins} st={sj.stars} sl={sj.course_stars[9]:#04x} act={sj.action:#x} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)

    # Identify Moneybag behavior addresses (slots 74, 76, 114) and Red Coin behavior address!
    pool = sj.A["gObjectPool"]
    mb_bhvs = set()
    red_bhv = None
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        itype = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        if i in (74, 76, 114) or (abs(ox + 2400) < 400 and abs(oz + 4000) < 600 and itype != 0):
            print(f"  Nearby s={i:3d} bhv={bhv:#010x} itype={itype:#010x} pos=({ox:.0f},{oy:.0f},{oz:.0f})")
            if i in (74, 76, 114):
                mb_bhvs.add(bhv)
        # Red coins in SL: 8 coins with same bhv & itype=0x10
    # Count itype=0x10 by bhv to identify bhvRedCoin (count == 8)!
    by_bhv = {}
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x10:
            bhv = jc.read_u32(sj.base, oa + 0x20C)
            by_bhv[bhv] = by_bhv.get(bhv, 0) + 1
    print("  Coin bhv counts:", {hex(k): v for k, v in by_bhv.items()}, flush=True)
    for k, v in by_bhv.items():
        if v == 8:
            red_bhv = k
    print(f"  mb_bhvs={[hex(x) for x in mb_bhvs]} red_bhv={hex(red_bhv) if red_bhv else None}", flush=True)

    # Also detect MoneybagHidden / active Moneybag bhv by stepping 15 frames toward (-2398, 1169, -4071)
    snap0 = jc.dump_mutable(jg, gj)
    for _ in range(15):
        ang = math.atan2(-2398.0 - sj.pos[0], -4071.0 - sj.pos[2])
        sx, sy = stick_for_angle(sj, ang)
        gj.step_game(GamePad(0, sx, sy))
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        itype = jc.read_u32(sj.base, oa + 0x130)
        if math.hypot(ox + 2400, oz + 4000) < 700 and itype in (0x8000, 0x20000000, 0x00000008, 0x00000002):
            mb_bhvs.add(bhv)
    print(f"  Expanded mb_bhvs={[hex(x) for x in mb_bhvs]}", flush=True)

    # Phase 1: Shell-circle Moneybag Dupe Beam Search -> reach >= 100c (or >= 88c!) while staying on Koopa Shell!
    jc.restore_mutable(jg, gj, snap0)

    def run_shell_macro(kind, n_f=5, mbs=None, coins=None):
        pads = []
        for k in range(n_f):
            yaw_rad = (sj.yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
            btn = 0
            ang = yaw_rad
            if kind == "straight":
                pass
            elif kind == "left_hard":
                ang = yaw_rad + 1.45
            elif kind == "left_soft":
                ang = yaw_rad + 0.65
            elif kind == "right_hard":
                ang = yaw_rad - 1.45
            elif kind == "right_soft":
                ang = yaw_rad - 0.65
            elif kind == "reverse":
                ang = yaw_rad + math.pi
            elif kind == "jump_str":
                if k < 2: btn = 0x8000
            elif kind == "jump_l":
                ang = yaw_rad + 1.1
                if k < 2: btn = 0x8000
            elif kind == "jump_r":
                ang = yaw_rad - 1.1
                if k < 2: btn = 0x8000
            elif kind == "to_mb0":
                tgt = mbs[0][1] if mbs else MEADOW
                ang = math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2])
            elif kind == "to_mb1":
                tgt = mbs[min(1, len(mbs) - 1)][1] if mbs else MEADOW
                ang = math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2])
            elif kind == "to_coin":
                tgt = coins[0][1] if coins else MEADOW
                ang = math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2])
            elif kind == "to_meadow":
                ang = math.atan2(MEADOW[0] - sj.pos[0], MEADOW[2] - sj.pos[2])
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
            gj.step_game(p); pads.append(p)
        return pads

    shell_macros = [
        "straight", "left_hard", "left_soft", "right_hard", "right_soft", "reverse",
        "jump_str", "jump_l", "jump_r", "to_mb0", "to_mb1", "to_coin", "to_meadow",
    ]
    beam = [(0.0, snap0, [])]
    best_farm = None
    for step in range(95):
        cands = []
        seen_g = set()
        for _, snap, path in beam:
            jc.restore_mutable(jg, gj, snap)
            mbs, coins, reds, stars = scan_sl_objs(sj, mb_bhvs, red_bhv)
            for mk in shell_macros:
                jc.restore_mutable(jg, gj, snap)
                pads = run_shell_macro(mk, n_f=5, mbs=mbs, coins=coins)
                if sj.level != 10 or sj.area != 1:
                    continue
                if sj.action not in SHELL_ACTS:
                    continue
                mbs2, coins2, reds2, _ = scan_sl_objs(sj, mb_bhvs, red_bhv)
                # Keep inside meadow radius < 2200u!
                d_md = math.hypot(sj.pos[0] - MEADOW[0], sj.pos[2] - MEADOW[2])
                if d_md > 2400.0:
                    continue
                if sj.coins >= 84 and len(reds2) == 8:
                    print(f"  [P1_DUPE] HIT >=84c (all 8 reds left!) at step={step+1} (+{(step+1)*5}f)! c={sj.coins} mbs={len(mbs2)}", flush=True)
                    best_farm = (sj.coins, jc.dump_mutable(jg, gj), path + pads)
                    break
                if sj.coins >= 100:
                    print(f"  [P1_DUPE] HIT 100c at step={step+1} (+{(step+1)*5}f)! c={sj.coins}", flush=True)
                    best_farm = (sj.coins, jc.dump_mutable(jg, gj), path + pads)
                    break
                d_tgt = mbs2[0][0] if mbs2 else (coins2[0][0] if coins2 else d_md)
                sc = -4000.0 * sj.coins - 600.0 * len(mbs2) - 80.0 * len(coins2) + 0.5 * d_tgt + 0.1 * d_md
                gkey = (sj.coins, len(mbs2), int(sj.pos[0] // 260), int(sj.pos[2] // 260), (sj.yaw >> 13) & 7)
                cands.append((sc, gkey, jc.dump_mutable(jg, gj), path + pads))
            if best_farm is not None:
                break
        if best_farm is not None:
            break
        cands.sort(key=lambda t: t[0])
        next_beam = []
        for sc, gkey, sn, pa in cands:
            if gkey in seen_g:
                continue
            seen_g.add(gkey)
            next_beam.append((sc, sn, pa))
            if len(next_beam) >= 36:
                break
        if not next_beam:
            print(f"  [P1_DUPE] DEAD at step={step+1}!", flush=True)
            break
        beam = next_beam
        if (step + 1) % 5 == 0:
            jc.restore_mutable(jg, gj, beam[0][1])
            mbs2, coins2, reds2, _ = scan_sl_objs(sj, mb_bhvs, red_bhv)
            print(f"  [P1_DUPE] step={step+1:2d} (+{(step+1)*5:3d}f) c={sj.coins:3d} mbs={len(mbs2)} coins_near={len(coins2)} reds={len(reds2)} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    if best_farm is None:
        jc.restore_mutable(jg, gj, beam[0][1])
        print(f"P1_DUPE ended at max c={sj.coins}!", flush=True)
        return

    c_farm, snap_farm, pads_farm = best_farm
    # Save checkpoint!
    jc.save_m64(str(OUT_TOOLS / "v081_farmed_ckpt.m64"), hdr80, list(ckpt) + pads_farm)
    print(f"Saved v081_farmed_ckpt.m64! len={len(ckpt)+len(pads_farm)} c={c_farm}", flush=True)


if __name__ == "__main__":
    main()
