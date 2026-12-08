#!/usr/bin/env python3
"""Solve & Frame-0 JP WASM verify V080 THI:S6 (Wiggler, us_dur=1366f, u=99260..100625)
unlocking ALL 4 shorter JP boss dialogs (150, 151, 168, 152 -> target <= -18f, aiming -40..-70f!)
+ checking 100% RNG-free early stomp (before random_sign() split) AND left/right #211 portfolio variants!"""
from __future__ import annotations

import ctypes
import json
import math
import os
import random
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def steer(sj, tx, tz, btn=0, mag=80.0):
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def find_wiggler_and_star(sj):
    """Locate Wiggler HEAD (slot 6 in L13A3, oAction in 1..4) and spawned Star."""
    pool = sj.base + jp_core.JP["gObjectPool"]
    wiggler = None
    star = None
    for i in range(240):
        a = pool + i * 0x260
        if not ctypes.c_uint16.from_address(a + 0x74).value:
            continue
        x, y, z = struct.unpack_from("<fff", ctypes.string_at(a + 0xA0, 12))
        itype = ctypes.c_uint32.from_address(a + 0x130).value
        if itype == 0x00001000:  # INTERACT_STAR_OR_KEY
            star = (i, x, y, z)
    a6 = pool + 6 * 0x260
    if ctypes.c_uint16.from_address(a6 + 0x74).value:
        x, y, z = struct.unpack_from("<fff", ctypes.string_at(a6 + 0xA0, 12))
        oact = ctypes.c_int32.from_address(a6 + 0x14C).value
        ohp = ctypes.c_int32.from_address(a6 + 0x188).value
        if abs(x) < 1500 and 1700 < y < 2200 and abs(z) < 1500:
            wiggler = (6, x, y, z, oact, ohp)
    return wiggler, star


def verify_v080_frame0(m64_path: str, seed_m64: str):
    _, sp = jp_core.load_m64(seed_m64)
    _, mp = jp_core.load_m64(m64_path)
    n_seed = len(sp)
    pref = sum(1 for i in range(min(n_seed, len(mp))) if (sp[i].button, sp[i].stick_x, sp[i].stick_y) == (mp[i].button, mp[i].stick_x, mp[i].stick_y))
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    first_a2 = None
    first_a3 = None
    exit_f = None
    for i, p in enumerate(mp):
        g.step_game(p)
        if i >= n_seed:
            if first_a2 is None and sj.level == 13 and sj.area == 2:
                first_a2 = i
            if first_a2 is not None and first_a3 is None and sj.level == 13 and sj.area == 3:
                first_a3 = i
            if first_a3 is not None and exit_f is None and sj.level == 6 and sj.area == 2:
                exit_f = i
    gsb = sj.base + jp_core.JP["gSaveBuffer"]
    thi = ctypes.c_uint8.from_address(gsb + 0x0C + 12).value
    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]
    visit_dur = (exit_f - first_a2 + 1) if (first_a2 is not None and exit_f is not None) else None
    passed = (
        pref == n_seed
        and crc == 0x4EAA3D0E
        and cc == 0x004A
        and exit_f is not None
        and sj.stars == 80
        and (thi & 0x20) != 0
    )
    return {
        "passed": passed,
        "len": len(mp),
        "prefix_match": f"{pref}/{n_seed}",
        "first_a2": first_a2,
        "first_a3": first_a3,
        "exit_f": exit_f,
        "visit_dur": visit_dur,
        "delta_vs_us_1366": (visit_dur - 1366) if visit_dur is not None else None,
        "total_from_v078": (exit_f - n_seed + 1) if exit_f is not None else None,
        "stars": sj.stars,
        "thi_mask": f"0x{thi:02x}",
        "exit_pos": [round(x, 1) for x in sj.pos],
        "exit_act": f"0x{sj.action:x}",
        "exit_rng": f"0x{sj.rng:04x}",
    }


def fight_wiggler(g, sj, start_pads, seed_m64, hdr, mode="direct"):
    """Closed-loop fast Wiggler boss fight inside L13A3 (after DIALOG_150 -18f save!)."""
    out = list(start_pads)
    prev_btn = 0
    hits = 0
    prev_oact = -1
    for t in range(950):
        if sj.level == 6 and sj.area == 2:
            return True, out
        # Mash A/B cleanly through Wiggler dialogs (151, 168, 152)!
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001307, 0x00001302, 0x00001303, 0x00001304, 0x00001305):
            p = jp_core.dialog_mash_pad(sj, prev_btn)
            prev_btn = p.button
            g.step_game(p); out.append(p); continue

        wig, star = find_wiggler_and_star(sj)
        if star is not None:
            # Grab star immediately!
            _, sx, sy, sz = star
            d_xz = math.hypot(sj.pos[0] - sx, sj.pos[2] - sz)
            btn = 0x8000 if (sj.pos[1] + 80.0 < sy and d_xz < 260.0 and not (sj.action & 0x00000800)) else 0
            p = steer(sj, sx, sz, btn=btn, mag=80.0)
            prev_btn = p.button
            g.step_game(p); out.append(p); continue

        if wig is None:
            p = GamePad(0, 0, 0)
            prev_btn = 0
            g.step_game(p); out.append(p); continue

        _, wx, wy, wz, oact, ohp = wig
        if oact == 3 and prev_oact != 3:
            hits += 1
        prev_oact = oact

        # In Wiggler's fight:
        # oact == 1: WIGGLER_ACT_WALK (vulnerable to head stomp!)
        # oact == 3: WIGGLER_ACT_JUMPED_ON (squishing + dialog -> stay right near/above Wiggler head!)
        d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
        if mode == "early_gp" and t < 35 and sj.pos[1] > 2050.0 and oact == 1:
            # Ground-pound straight down onto Wiggler BEFORE random_sign() split!
            if t == 8:
                p = GamePad(0x2000, 0, 0)
            else:
                p = steer(sj, wx, wz, btn=0, mag=80.0)
        elif oact == 1:
            # Vulnerable! Steer onto Wiggler's head (wx, wz) and stomp!
            if sj.action & 0x00000800:
                p = steer(sj, wx, wz, btn=0, mag=80.0)
            else:
                # Jump into Wiggler's head! Hold A for 6f to clear body height
                btn = 0x8000 if (d_xz < 340.0 and (t % 12 < 6)) else 0
                p = steer(sj, wx, wz, btn=btn, mag=80.0)
        else:
            # WIGGLER_ACT_JUMPED_ON (oact == 3) or shrinking (oact == 4):
            # Steer 260u AWAY from Wiggler's head so Mario lands on the floor IMMEDIATELY
            # to trigger DIALOG_151 / 168 / 152 (no infinite head-bouncing!), while staying close!
            dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
            norm = max(1.0, math.hypot(dx, dz))
            if d_xz < 240.0:
                tx_away = wx + (dx / norm) * 280.0
                tz_away = wz + (dz / norm) * 280.0
                p = steer(sj, tx_away, tz_away, btn=0, mag=80.0)
            else:
                # Already on/landing on ground next to Wiggler — stop so mario_ready_to_speak() fires on Frame 1!
                p = GamePad(0, 0, 0)
        prev_btn = p.button
        g.step_game(p); out.append(p)
    return False, out


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    # Walk from chain/v078.m64 south into thi_tiny (-4682, 1306, 3064) -> L13A2!
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p78: g.step_game(p)
    out = list(p78)
    for t in range(400):
        if sj.level == 13 and sj.area == 2:
            print(f"[V080] hit L13A2 at +{t}f pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
            break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            btn = 0x8000 if (sj.pos[2] > 2600 and t % 16 < 6) else 0
            p = steer(sj, -4682.0, 3150.0, btn=btn, mag=80.0)
        g.step_game(p); out.append(p)

    # Lockstep from u=99260 up to rel=555 (right after DIALOG_150 -18f save, while falling at y=2800!)
    a2_idx = len(out)
    gu = gen_us.create_game()
    for i in range(99260): gu.step_game(us_pads[i])
    ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp)
    while ls.u_idx < 99260 + 555:
        ls.step_once()
    print(f"[V080] @rel=555: jp_dt={len(out)-a2_idx}f (already {len(out)-a2_idx-555:+d}f!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dlgs={ls.dialogs_synced}", flush=True)
    snap555 = jp_core.dump_mutable(gen_jp, g)

    # Test both normal homing ("direct") AND early ground-pound ("early_gp")!
    for mode in ("direct", "early_gp"):
        jp_core.restore_mutable(gen_jp, g, snap555)
        ok, full = fight_wiggler(g, sj, out, seed_m64, hdr, mode=mode)
        visit_dur = len(full) - a2_idx
        print(f"  [mode={mode}] ok={ok} visit_dur={visit_dur}f vs US 1366f (delta={visit_dur-1366:+d}f) stars={sj.stars} rng=0x{sj.rng:04x}", flush=True)
        if ok:
            out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_{mode}.m64"
            sv87.save_jp_m64(out_p, hdr, full)
            v = verify_v080_frame0(out_p, seed_m64)
            print(f"    VERIFY: {v}", flush=True)
            # Test 10-trial open-loop RNG & RNG+GT coverage on the exact fixed course tail!
            g2 = gen_jp.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
            for p in full[:a2_idx]: g2.step_game(p)
            snap_a2 = jp_core.dump_mutable(gen_jp, g2)
            tail = full[a2_idx:]
            rp, rgp = 0, 0; rr = random.Random(42)
            for _ in range(10):
                jp_core.restore_mutable(gen_jp, g2, snap_a2)
                ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
                for p in tail:
                    g2.step_game(p)
                    if sj2.level == 6 and sj2.area == 2: break
                if sj2.level == 6 and sj2.area == 2 and sj2.stars == 80: rp += 1
                jp_core.restore_mutable(gen_jp, g2, snap_a2)
                ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
                ga = sj2.base + jp_core.JP["gGlobalTimer"]
                ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
                for p in tail:
                    g2.step_game(p)
                    if sj2.level == 6 and sj2.area == 2: break
                if sj2.level == 6 and sj2.area == 2 and sj2.stars == 80: rgp += 1
            print(f"    COVERAGE: rng={rp}/10 rng+gt={rgp}/10", flush=True)


if __name__ == "__main__":
    main()
