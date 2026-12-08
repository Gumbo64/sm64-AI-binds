#!/usr/bin/env python3
"""Climb V096 stepping blocks (-1935 -> -1750 -> -1494 -> -1238 -> -1116) cleanly on baserom.jp.z64 and cross to Star 4!"""
import sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

def steer(s, btn, tx, tz, mag=127):
    # At this region of RR, we already verified: stick=(0, 127) -> -Z (yaw=32768), stick=(-128, 0) -> -X (yaw=-16384)!
    # Wait: let us use exact cam-aligned approximation: +sx -> +X, +sy -> -Z!
    dx = tx - s.pos[0]; dz = tz - s.pos[2]
    d = math.hypot(dx, dz) + 1e-9
    sx = int(round(mag * dx / d))
    sy = int(round(-mag * dz / d))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))

def hop_to_box(gen, g, s, st_in, x_lo, x_hi, y_tgt, z_lo, z_hi, max_f=55):
    """Find fastest hop (J, DJ, BF_REV, SF_REV, LJ) from st_in onto target flat box."""
    tx = 0.5 * (x_lo + x_hi); tz = 0.5 * (z_lo + z_hi)
    best = None
    for wait_f in range(0, 12, 2):
        for mode in ("J", "DJ", "BF_REV", "SF_REV", "LJ"):
            for steer_bias in ((0, 0), (-40, 0), (40, 0), (0, -40)):
                gen.copy_to(st_in, g); s.refresh_base()
                pads = []
                btx = tx + steer_bias[0]; btz = tz + steer_bias[1]
                # Opposite point for turning away (needed for Backflip / Sideflip!)
                otx = s.pos[0] - (btx - s.pos[0]); otz = s.pos[2] - (btz - s.pos[2])
                if mode == "BF_REV":
                    # Turn away from target (south) until facing away, crouch Z, Z+A backflip toward target!
                    for w in range(max(2, wait_f)):
                        p = steer(s, 0, otx, otz, 60); g.step_game(p); pads.append(p)
                    for _ in range(3):
                        p = GamePad(0x2000, 0, 0); g.step_game(p); pads.append(p)
                    p1 = steer(s, 0xA000, btx, btz, 127); g.step_game(p1); pads.append(p1)
                elif mode == "SF_REV":
                    # Run away from target (south) for wait_f+4 frames, then snap stick toward target + A for Sideflip!
                    for w in range(wait_f + 5):
                        p = steer(s, 0, otx, otz, 127); g.step_game(p); pads.append(p)
                    p0 = steer(s, 0, btx, btz, 127); g.step_game(p0); pads.append(p0)
                    p1 = steer(s, 0x8000, btx, btz, 127); g.step_game(p1); pads.append(p1)
                elif mode == "LJ":
                    for w in range(wait_f):
                        p = steer(s, 0, btx, btz, 127); g.step_game(p); pads.append(p)
                    p0 = steer(s, 0x2000, btx, btz, 127); g.step_game(p0); pads.append(p0)
                    p1 = steer(s, 0xA000, btx, btz, 127); g.step_game(p1); pads.append(p1)
                elif mode == "DJ":
                    for w in range(wait_f):
                        p = steer(s, 0, btx, btz, 127); g.step_game(p); pads.append(p)
                    p0 = steer(s, 0x8000, btx, btz, 127); g.step_game(p0); pads.append(p0)
                    for _ in range(20):
                        p = steer(s, 0, btx, btz, 127); g.step_game(p); pads.append(p)
                        if (s.action & 0x800) == 0: break
                    p1 = steer(s, 0x8000, btx, btz, 127); g.step_game(p1); pads.append(p1)
                else:
                    for w in range(wait_f):
                        p = steer(s, 0, btx, btz, 127); g.step_game(p); pads.append(p)
                    p0 = steer(s, 0x8000, btx, btz, 127); g.step_game(p0); pads.append(p0)
                if s.pos[1] < y_tgt - 500: continue
                for k in range(max_f):
                    btn = 0x8000 if k < 18 else 0
                    p = steer(s, btn, btx, btz, 127)
                    g.step_game(p); pads.append(p)
                    if k >= 6 and (s.action & 0x800) == 0:
                        if x_lo - 10 <= s.pos[0] <= x_hi + 10 and z_lo - 10 <= s.pos[2] <= z_hi + 10 and abs(s.pos[1] - y_tgt) < 25.0:
                            is_ledge = (s.action == 0x0800034b)
                            score = (1 if is_ledge else 0, len(pads))
                            if best is None or score < best[0]:
                                best = (score, pads, tuple(round(v,1) for v in s.pos), hex(s.action), mode, wait_f)
                            break
                    if s.pos[1] < y_tgt - 500: break
    return best

def main():
    hdr, p96 = C.load_m64(f"{BASE}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64")
    _, pus = C.load_m64(C.US_M64)
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game(); s = C.FastState(g, C.JP)
    pads = list(p96[:143102])
    for p in pads: g.step_game(p)
    for r in range(1, 125):
        p = pus[116446 + r]; g.step_game(p); pads.append(p)
    # Leg 1: Donut Block ledge grab
    for _ in range(11): p = GamePad(0, -44, -128); g.step_game(p); pads.append(p)
    for btn in (0x2000, 0xA000): p = GamePad(btn, -44, -128); g.step_game(p); pads.append(p)
    for k in range(2, 52):
        p = GamePad(0x8000, -44, -128); g.step_game(p); pads.append(p)
        if k > 25 and (s.action & 0x800) == 0: break
    for j in range(1, 25):
        btn = 0x8000 if (j % 2 == 1 and s.action == 0x0800034b) else 0
        p = GamePad(btn, -128, -32); g.step_game(p); pads.append(p)
        if s.action in (0x04000440, 0x0c400201): break
    # Leg 2: LJ onto (-1200, -1935, 6282) -> wait 5f to finish LJ land!
    for _ in range(5): p = GamePad(0, -128, 0); g.step_game(p); pads.append(p)
    for btn in (0x2000, 0xA000): p = GamePad(btn, -128, 0); g.step_game(p); pads.append(p)
    for k in range(2, 45):
        p = GamePad(0x8000, -128, 0); g.step_game(p); pads.append(p)
        if k > 8 and (s.action & 0x800) == 0: break
    for _ in range(6): p = GamePad(0, 0, 127); g.step_game(p); pads.append(p)
    print(f"Base ready at r={len(pads)-143102}: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} fv={s.fvel:.1f}")

    # Step 1 -> Step 2 -> Step 3 -> TOP!
    steps = [
        ("Step1 (-1750)", -1509, -1304, -1750, 6025, 6217),
        ("Step2 (-1494)", -1714, -1509, -1494, 5705, 5910),
        ("Step3 (-1238)", -1509, -1304, -1238, 5398, 5603),
        ("TOP   (-1116)", -2482, -1202, -1116, 4619, 5233),
    ]
    for name, xl, xh, yt, zl, zh in steps:
        st_cur = gen.copy(g)
        res = hop_to_box(gen, g, s, st_cur, xl, xh, yt, zl, zh)
        if not res:
            print(f"  FAILED {name} from pos={tuple(round(v,1) for v in s.pos)}")
            return
        score, dpads, pos_e, act_e, mode, wf = res
        gen.copy_to(st_cur, g); s.refresh_base()
        for p in dpads: g.step_game(p); pads.append(p)
        # If ledge grab, fast climb!
        if s.action == 0x0800034b:
            for j in range(1, 25):
                btn = 0x8000 if (j % 2 == 1 and s.action == 0x0800034b) else 0
                p = steer(s, btn, 0.5*(xl+xh), 0.5*(zl+zh), 127)
                g.step_game(p); pads.append(p)
                if s.action in (0x04000440, 0x0c400201): break
        print(f"  REACHED {name} at r={len(pads)-143102:3d} (+{len(dpads)}f, {mode}, wf={wf}): pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} fv={s.fvel:.1f}")

    out_top = f"{BASE}/runs/old_star_opt/scout-2/jp_exclusive_saves/v096_ramp_work/v096_on_top_seed.m64"
    C.save_m64(out_top, hdr, pads)
    print(f"\nSAVED ON-TOP SEED: {out_top} (r={len(pads)-143102} vs scout-4 STAR=568!!)")

if __name__ == "__main__":
    main()
