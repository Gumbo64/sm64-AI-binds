#!/usr/bin/env python3
"""Start from _v101_bottomup_101c_rc8.m64[:148360] (visit=2410f, c=99, rem_red=1 @ East platform),
grab 8th Red Coin (1780,-3300,1000) WHILE STAYING ON THE EAST PLATFORM (y >= -3580 after the 222f
back-to-back 100c + S6 spawn cutscenes!), then immediately grab 100c (96*) -> DIALOG_13 -> S6 (97*)
-> Save & Continue -> L6A2! Saves _v101_4box_tight_raw.m64 (~2,950f raw, already -3,175f vs 6,125f!).
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
SRC_RC8 = os.path.join(OUT_DIR, "_v101_bottomup_101c_rc8.m64")

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from solve_v101_bottom_up_direct import active_stars
from sweep_fast_bottom_97c import steer, active_reds


def wait_stars_live(jp_gen, g, s, sn0):
    jc.restore_mutable(jp_gen, g, sn0); s.refresh_base()
    wait_p = []
    for k in range(300):
        # Steer gently onto East RC platform center (1700, 1020) on any unfrozen frame!
        p = steer(s, 1700.0, 1020.0, 0, 90)
        g.step_game(p); wait_p.append(p)
        sts = active_stars(s)
        live = [t for t in sts if t[1] == 3]
        if len(live) >= 2:
            p_prev = s.pos
            p2 = steer(s, 1700.0, 1020.0, 0, 90)
            g.step_game(p2); wait_p.append(p2)
            if s.pos != p_prev or (s.action & 0x800) == 0:
                return wait_p, jc.dump_mutable(jp_gen, g), s.pos, live
    return wait_p, jc.dump_mutable(jp_gen, g), s.pos, []


def grab_star(jp_gen, g, s, sn0, want_stars, target_bhv=None, steps=55, clen=6, width=44):
    jc.restore_mutable(jp_gen, g, sn0); s.refresh_base()
    beam = [(9999.0, sn0, [], tuple(round(v, 1) for v in s.pos))]
    for step in range(steps):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            sts = active_stars(s)
            if target_bhv is not None:
                m = [t for t in sts if t[0] == target_bhv]
                if m: sts = m
            if sts:
                tx, ty, tz = sts[0][2], sts[0][3], sts[0][4]
            else:
                tx, ty, tz = 1815.0, -3200.0, 800.0
            ang0 = math.atan2(tx - s.pos[0], tz - s.pos[2])
            for rad in (ang0, ang0 + 0.45, ang0 - 0.45, ang0 + 1.0, ang0 - 1.0, ang0 + math.pi):
                for btn0 in (0, 0x8000, 0xA000, 0x4000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x2000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2, 3, 4) else 0)
                        elif btn0 == 0x8000: b = 0x8000 if j < 5 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if (btn0 == 0x2000 and j < 2) else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if s.stars >= want_stars:
                            return ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos)
                    if not ok: continue
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.4) ** 2 + (s.pos[2] - tz) ** 2)
                    key = (int(s.pos[0] // 140), int(s.pos[1] // 140), int(s.pos[2] // 140))
                    if key not in nxt or d3 < nxt[key][0]:
                        nxt[key] = (d3, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
        if step % 10 == 0 and beam:
            print(f"   grab st={want_stars} step={step:2d}: best_d3={beam[0][0]:.1f} pos={beam[0][3]}", flush=True)
        if not beam: break
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, all_pads = jc.load_m64(SRC_RC8)
    pads = list(all_pads[:148360])
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in pads: g.step_game(p)
    sn0 = jc.dump_mutable(jp_gen, g)
    print(f"Start pre-RC8 @ 148360 (visit={len(pads)-145950}f): c={s.coins} reds={active_reds(s)} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # 1) Beam-collect RC#8 (1780,-3300,1000) SUCH THAT after waiting out the 222f cutscenes, Mario stays ON the East platform (y >= -3580)!
    rx, ry, rz = 1780.0, -3300.0, 1000.0
    beam = [(9999.0, sn0, [], tuple(round(v, 1) for v in s.pos))]
    safe_hit = None
    for step in range(28):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang0 = math.atan2(rx - s.pos[0], rz - s.pos[2])
            for rad in (ang0, ang0 + 0.4, ang0 - 0.4, ang0 + 0.9, ang0 - 0.9, ang0 + math.pi):
                for btn0 in (0, 0x8000, 0xA000, 0x4000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(6):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x2000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2, 3, 4) else 0)
                        elif btn0 == 0x8000: b = 0x8000 if j < 5 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if (btn0 == 0x2000 and j < 2) else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -3750 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if len(active_reds(s)) == 0 and s.coins >= 100:
                            # Test if Mario stays SAFELY GROUNDED on the East RC platform (y >= -3580 for 12 frames after unfreezing!)
                            sn_hit = jc.dump_mutable(jp_gen, g)
                            wp, sn_live, pos_live, live = wait_stars_live(jp_gen, g, s, sn_hit)
                            ok_stay = (len(live) >= 2 and pos_live[1] >= -3580.0 and math.hypot(pos_live[0] - 1700.0, pos_live[2] - 1020.0) < 380.0)
                            if ok_stay:
                                # Step up to 16 frames steering to platform center & require grounded with y >= -3580!
                                stay_p = []
                                for _sk in range(16):
                                    ps = steer(s, 1700.0, 1020.0, 0, 100); g.step_game(ps); stay_p.append(ps)
                                    if s.pos[1] < -3620.0:
                                        ok_stay = False; break
                                    if (s.action & 0x800) == 0 and s.pos[1] >= -3580.0:
                                        break
                                if ok_stay and (s.action & 0x800) == 0 and s.pos[1] >= -3580.0:
                                    safe_hit = (ps_b + chunk + wp + stay_p, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos), live)
                                    break
                            ok = False; break
                    if safe_hit: break
                    if not ok: continue
                    d3 = math.sqrt((s.pos[0] - rx) ** 2 + ((s.pos[1] - ry) * 1.4) ** 2 + (s.pos[2] - rz) ** 2)
                    key = (int(s.pos[0] // 140), int(s.pos[1] // 140), int(s.pos[2] // 140))
                    if key not in nxt or d3 < nxt[key][0]:
                        nxt[key] = (d3, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                if safe_hit: break
            if safe_hit: break
        if safe_hit: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:44]
    assert safe_hit is not None, "Could not land safely on East RC platform after RC#8!"
    pads += safe_hit[0]; sn = safe_hit[1]
    print(f"1) SAFE RC#8 + BOTH STARS LIVE @ visit={len(pads)-145950}f!! pos={safe_hit[2]} stars={safe_hit[3]}", flush=True)

    # 2) Grab 100c star (96*) FIRST (bhv=0x7f5250)!
    r96 = grab_star(jp_gen, g, s, sn, want_stars=96, target_bhv=0x007F5250, steps=45, clen=6, width=44)
    assert r96 is not None, "Failed to grab 100c star (96*)!"
    pads += r96[0]; sn = r96[1]
    print(f"2) GRABBED 100c STAR (96*)!! (+{len(r96[0]):3d}f, visit={len(pads)-145950:4d}f!!) pos={r96[2]}", flush=True)

    # 3) Advance through 100c dance + JP DIALOG_13 until Mario is free!
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    dp = []
    for k in range(180):
        p = GamePad(0x8000 if (s.dialog >= 0 and k % 2 == 0) else 0, 0, 0)
        g.step_game(p); dp.append(p)
        if s.dialog < 0 and s.action in (0x0C400201, 0x0C400202, 0x0C400203, 0x04000440):
            break
    pads += dp; sn = jc.dump_mutable(jp_gen, g)
    print(f"3) Post-100c free (+{len(dp)}f, visit={len(pads)-145950}f): pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x}", flush=True)
    out_96 = os.path.join(OUT_DIR, "_v101_4box_96s_ready.m64")
    jc.save_m64(out_96, hdr_jp, pads)
    print(f">>> SAVED {out_96} (len={len(pads)}, visit={len(pads)-145950}f, st=96, S6 LIVE @ (1815,-3200,800)!) <<<", flush=True)
    return

    # 4) Grab S6 star (97*) (bhv=0x7f8a40 at (1815,-3200,800))!
    r97 = grab_star(jp_gen, g, s, sn, want_stars=97, target_bhv=0x007F8A40, steps=45, clen=6, width=44)
    assert r97 is not None, "Failed to grab S6 star (97*)!"
    pads += r97[0]; sn = r97[1]
    print(f"4) GRABBED S6 STAR (97*)!! (+{len(r97[0]):3d}f, visit={len(pads)-145950:4d}f!!) pos={r97[2]}", flush=True)

    # 5) Save & Continue -> L6A2!
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    ex = []
    for k in range(260):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        g.step_game(p); ex.append(p)
        if s.level == 6 and s.area == 2 and not s.in_save_menu():
            break
    for _ in range(5):
        g.step_game(GamePad(0, 0, 0)); ex.append(GamePad(0, 0, 0))
    pads += ex
    cs_end = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 13).value
    out_raw = os.path.join(OUT_DIR, "_v101_4box_tight_raw.m64")
    jc.save_m64(out_raw, hdr_jp, pads)
    print(f"\n>>> BOOOOOOOOM!! COMPLETE V101 4-BOX RAW: len={len(pads)} (visit={len(pads)-145950}f!!, SAVED {6125-(len(pads)-145950):+d}f!!) end=L{s.level}A{s.area} st={s.stars} cs=0x{cs_end:02x} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
