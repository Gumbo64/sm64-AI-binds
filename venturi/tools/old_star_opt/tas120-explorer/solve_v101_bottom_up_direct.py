#!/usr/bin/env python3
"""From _v101_tight_75c_post_bs.m64 (len=147798, visit=1848f, c=75):
  1) Direct drop to BOX -4920 (280, -4920, 1660) -> smash & collect 10c (75c -> 85c!)
  2) Climb BOTTOM-TO-TOP collecting 7 Red Coins (leaving (1780,-3300,1000) for #8!) -> 99c, rem_red=1!
  3) Collect 8th Red Coin (1780,-3300,1000) -> 101c! (Spawns 100c right overhead AND S6 202u away at (1815,-3200,800)!)
  4) Grab 100c (96*) -> DIALOG_13 -> step 200u into S6 (97*) -> Save & Continue -> L6A2!
Saves _v101_4box_tight_raw.m64 ready for 5.5m guided --mode speedup!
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
SRC_75C = os.path.join(OUT_DIR, "_v101_tight_75c_post_bs.m64")

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from sweep_fast_bottom_97c import steer, active_reds, box4920_oact, nearby_coins


def active_stars(s):
    pool = jc.JP["gObjectPool"]
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if (ctypes.c_uint32.from_address(a + 0x130).value & 0x1000) == 0:
            continue
        y = ctypes.c_float.from_address(a + 0xA4).value
        if y < -2600.0:
            x = ctypes.c_float.from_address(a + 0xA0).value
            z = ctypes.c_float.from_address(a + 0xA8).value
            bhv = ctypes.c_uint32.from_address(a + 0x20C).value
            oact = ctypes.c_int32.from_address(a + 0x14C).value
            out.append((bhv, oact, x, y, z))
    return out


def beam_grab_star(jp_gen, g, s, sn0, want_stars, steps=55, clen=6, width=42):
    jc.restore_mutable(jp_gen, g, sn0); s.refresh_base()
    # First advance any cutscene / dialog / star-dance freeze!
    pre = []
    for k in range(180):
        if s.stars >= want_stars:
            return pre, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos)
        # Press A/B alternating during dialog/text/freeze so dialog closes immediately!
        if (s.dialog >= 0) or (s.action in (0x1307, 0x1302, 0x1904, 0x1303, 0x20001305)) or (s.action & 0x3FF) in (0x307, 0x302, 0x303):
            p = GamePad(0x8000 if (k % 2 == 0) else 0x4000, 0, 0)
            g.step_game(p); pre.append(p)
        else:
            break
    sn1 = jc.dump_mutable(jp_gen, g)
    beam = [(9999.0, sn1, [], tuple(round(v, 1) for v in s.pos))]
    for step in range(steps):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            sts = active_stars(s)
            if sts:
                # Prefer 100c star (bhv != 0x7f8a40) if want_stars==96, else S6 (1815,-3200,800)
                if want_stars == 96:
                    sts.sort(key=lambda t: (0 if t[0] != 0x7F8A40 else 1, math.hypot(t[2] - s.pos[0], t[4] - s.pos[2])))
                else:
                    sts.sort(key=lambda t: math.hypot(t[2] - 1815.0, t[4] - 800.0))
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
                        elif btn0 == 0x2000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2, 3) else 0)
                        elif btn0 == 0x8000: b = 0x8000 if j < 5 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if (btn0 == 0x2000 and j < 2) else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if s.stars >= want_stars:
                            return pre + ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos)
                    if not ok: continue
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.4) ** 2 + (s.pos[2] - tz) ** 2)
                    key = (int(s.pos[0] // 140), int(s.pos[1] // 140), int(s.pos[2] // 140))
                    if key not in nxt or d3 < nxt[key][0]:
                        nxt[key] = (d3, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
        if not beam: break
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    if "--from-rc8" in sys.argv:
        hdr_jp, pads = jc.load_m64(os.path.join(OUT_DIR, "_v101_bottomup_101c_rc8.m64"))
        for p in pads: g.step_game(p)
        sn = jc.dump_mutable(jp_gen, g)
        print(f"Resumed _v101_bottomup_101c_rc8: len={len(pads)} (visit={len(pads)-145950}f) c={s.coins} st={s.stars} pos={tuple(round(v,1) for v in s.pos)}", flush=True)
    else:
        hdr_jp, p75 = jc.load_m64(SRC_75C)
        for p in p75: g.step_game(p)
        sn = jc.dump_mutable(jp_gen, g)
        print(f"Start 75c: len={len(p75)} (visit={len(p75)-145950}f) c={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)
        return  # unused when --from-rc8

    # Phase 1: Drop STRAIGHT to BOX -4920 (280, -4920, 1660) -> smash & collect 10c (75c -> 85c!)
    goal_box = s.coins + 10
    beam = [(9999.0, sn, [], s.coins, tuple(round(v, 1) for v in s.pos))]
    done_box = None; best_box = None
    for step in range(42):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            br = (box4920_oact(s) >= 3)
            angs = []
            if br:
                for _, cx, cy, cz in nearby_coins(s)[:2]:
                    angs.append(math.atan2(cx - s.pos[0], cz - s.pos[2]))
            else:
                angs.append(math.atan2(280.0 - s.pos[0], 1660.0 - s.pos[2]))
            for deg in range(0, 360, 72): angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and ((s.action & 0x800) == 0 or s.pos[1] > -3500): continue
                    chunk = []; ok = True
                    for j in range(7):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x2000: b = 0x2000 if j < 2 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if btn0 == 0x2000 else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        non_red = s.coins - 2 * (8 - len(active_reds(s)))
                        if non_red >= goal_box and box4920_oact(s) >= 3:
                            done_box = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done_box: break
                    if not ok: continue
                    br2 = (box4920_oact(s) >= 3)
                    non_red2 = s.coins - 2 * (8 - len(active_reds(s)))
                    if br2:
                        cs2 = nearby_coins(s)
                        md = cs2[0][0] if cs2 else 0.0
                        sc = -(non_red2 - 75) * 1000.0 - 800.0 + md
                    else:
                        sc = -(non_red2 - 75) * 1000.0 + math.hypot(s.pos[0] - 280.0, s.pos[2] - 1660.0) + max(0.0, s.pos[1] + 4920.0) * 0.35
                    if best_box is None or non_red2 > (best_box[0] - 2 * (8 - best_box[4])):
                        best_box = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos), len(active_reds(s)))
                    key = (non_red2, int(br2), int(s.pos[0] // 220), int(s.pos[1] // 260), int(s.pos[2] // 220))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done_box: break
            if done_box: break
        if done_box: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
    rbox = done_box if done_box else best_box
    assert rbox and rbox[0] >= 84, f"BOX -4920 failed: {rbox[0] if rbox else None}"
    pads = list(p75) + rbox[1]; sn = rbox[2]
    print(f"1) BOX -4920: c={rbox[0]:2d} (+{len(rbox[1]):3d}f, visit={len(pads)-145950:4d}f!!) pos={rbox[3]}", flush=True)

    # Phase 2: Climb BOTTOM-TO-TOP collecting ALL 8 Red Coins, saving (1780,-3300,1000) for LAST (#8)!
    # Target lowest y first, and NEVER pick (1780,-3300,1000) until it's the only red coin left!
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    beam = [(0.0, sn, [], s.coins, len(active_reds(s)), tuple(round(v, 1) for v in s.pos))]
    done_rc8 = None
    for step in range(95):
        nxt = {}
        for _, sn_b, ps_b, _, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            reds = active_reds(s)
            if not reds:
                continue
            # Sort: non-east reds first (lowest y first, then nearest), east RC (1780,-3300,1000) strictly LAST!
            reds.sort(key=lambda r: (1 if (abs(r[0] - 1780) < 80 and abs(r[2] - 1000) < 80) else 0, int(r[1] // 400), math.hypot(r[0] - s.pos[0], r[2] - s.pos[2])))
            angs = [math.atan2(rx - s.pos[0], rz - s.pos[2]) for rx, ry, rz in reds[:2]]
            for deg in range(0, 360, 72): angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(7):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x2000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2, 3, 4) else 0)
                        elif btn0 == 0x8000: b = 0x8000 if j < 5 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if (btn0 == 0x2000 and j < 2) else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        nred = len(active_reds(s))
                        if nred == 0 and s.coins >= 100:
                            done_rc8 = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done_rc8: break
                    if not ok: continue
                    reds2 = active_reds(s)
                    nred2 = len(reds2)
                    if nred2 == 0: continue
                    # Penalize collecting east RC before it's last!
                    east_alive = any(abs(r[0] - 1780) < 80 and abs(r[2] - 1000) < 80 for r in reds2)
                    reds2.sort(key=lambda r: (1 if (abs(r[0] - 1780) < 80 and abs(r[2] - 1000) < 80) else 0, int(r[1] // 400), math.hypot(r[0] - s.pos[0], r[2] - s.pos[2])))
                    tx, ty, tz = reds2[0]
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.4) ** 2 + (s.pos[2] - tz) ** 2)
                    sc = -(8 - nred2) * 2200.0 + d3 + (0.0 if east_alive else 1200.0)
                    key = (nred2, int(east_alive), int(s.pos[0] // 200), int(s.pos[1] // 200), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, nred2, tuple(round(v, 1) for v in s.pos))
                if done_rc8: break
            if done_rc8: break
        if done_rc8: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:48]
        if step % 10 == 0 and beam:
            print(f"  climb step={step:2d} c={beam[0][3]} rem_red={beam[0][4]} pos={beam[0][5]}", flush=True)

    assert done_rc8 is not None, f"Bottom-up 8 RCs failed! best={beam[0][3:6] if beam else None}"
    pads += done_rc8[1]; sn = done_rc8[2]
    print(f"2) ALL 8 RED COINS + 100c SPAWNED!! c={done_rc8[0]} (+{len(done_rc8[1]):3d}f, visit={len(pads)-145950:4d}f!!) pos={done_rc8[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_bottomup_101c_rc8.m64"), hdr_jp, pads)

    # Phase 3: Grab 100c Star (96*) -> S6 (97*) -> Save & Continue -> L6A2!
    r96 = beam_grab_star(jp_gen, g, s, sn, want_stars=96, steps=55, clen=6, width=44)
    assert r96 is not None, "Failed to grab 100c star (96*)!"
    pads += r96[0]; sn = r96[1]
    print(f"3) GRABBED 100c STAR (96*)!! (+{len(r96[0]):3d}f, visit={len(pads)-145950:4d}f!!) pos={r96[2]}", flush=True)

    r97 = beam_grab_star(jp_gen, g, s, sn, want_stars=97, steps=55, clen=6, width=44)
    assert r97 is not None, "Failed to grab S6 star (97*)!"
    pads += r97[0]; sn = r97[1]
    print(f"4) GRABBED S6 STAR (97*)!! (+{len(r97[0]):3d}f, visit={len(pads)-145950:4d}f!!) pos={r97[2]}", flush=True)

    # Save & Continue -> L6A2!
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    ex_pads = []
    for k in range(260):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        g.step_game(p); ex_pads.append(p)
        if s.level == 6 and s.area == 2 and not s.in_save_menu():
            break
    for _ in range(5):
        g.step_game(GamePad(0, 0, 0)); ex_pads.append(GamePad(0, 0, 0))
    pads += ex_pads
    cs_end = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 13).value
    out_raw = os.path.join(OUT_DIR, "_v101_4box_tight_raw.m64")
    jc.save_m64(out_raw, hdr_jp, pads)
    print(f"\n>>> BOOOOOOOOM!! COMPLETE V101 4-BOX RAW: len={len(pads)} (visit={len(pads)-145950}f!!, SAVED {6125-(len(pads)-145950):+d}f!!) end=L{s.level}A{s.area} st={s.stars} cs=0x{cs_end:02x} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
