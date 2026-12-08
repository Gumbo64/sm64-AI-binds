#!/usr/bin/env python3
"""From v057_1A_52c/best.m64 f=107,850 (57c, pos=(-1692,1350,-581)):
1. Jump onto the flat y=1103 south ledge (-1952, 1103, -351).
2. Run north past S2 star (-2050,1200,-580) along x=-1890 -> (-1951, 1103, -720).
3. Backflip / Double-Jump 177u up onto the flat y=1280 under-cap bay (-1951, 1280, -860)!
4. Execute verified 2-frame SE-corner standing Top Clip -> L8A2 [0,5500,256]!
5. Splice verbatim 1,179f 7310M L8A2 -> Frame-0 JP WASM verification -> runs/old_star_opt/scout-5/v057_opt2.m64!"""
import json, math, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_opt2 as S
from sm64_binds import SM64GameGenerator, GamePad


def main():
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    _, bpads = C.load_m64(os.path.join(OUT_RUNS, "v057_1A_52c/best.m64"))

    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in bpads[:107850]:
        g.step_game(p)

    # Step 1: Hop onto flat y=1103 south ledge (-1952, 1103, -351) (exact 25f)
    b1 = []
    prev_btn = 0
    for k in range(32):
        btn = C.A_BTN if ((k == 0 or s.action in (0x840452, 0x4000470, 0x4000440)) and not (prev_btn & C.A_BTN)) else 0
        p = S.walk_step(g, s, -1955.0, -820.0, btn=btn, mag=127.0)
        b1.append(p); prev_btn = btn
        fy = C.read_f32(s.base, C.JP["gMarioStates"] + 112)
        if abs(fy - 1103.0) < 2.0 and abs(s.pos[1] - 1103.0) < 5.0:
            break
    print(f"Step 1 landed on y=1103 ledge (+{len(b1)}f): pos={tuple(round(v) for v in s.pos)} act=0x{s.action:x} st={s.stars} c={s.coins}", flush=True)
    snap_ledge = C.dump_mutable(jp_gen, g)

    # Step 2: From (-1944, 1103, -374) cancel butt-slide -> jump/backflip OVER S2 star (-2050,1200,-580) onto y=1280 bay!
    best_win = None
    for x_lane in (-1951.1, -1920.0, -2120.0, -2150.0):
        for climb_mode in ("dj_over", "crouch_backflip", "sideflip_over", "wallkick_over"):
            for z_jump in (-380.0, -410.0, -440.0, -470.0):
                C.restore_mutable(jp_gen, g, snap_ledge); s.refresh_base()
                b2 = []
                prev_btn = 0
                phase = 0
                for k in range(135):
                    mx, my, mz = s.pos
                    fy = C.read_f32(s.base, C.JP["gMarioStates"] + 112)
                    if s.stars > 61 or my < 900.0:
                        break
                    # Reached y=1280 flat bay!
                    if abs(fy - 1280.0) < 2.0 and abs(my - 1280.0) < 12.0 and -2120 < mx < -1850 and -940 < mz < -760:
                        cpads = S.try_pyramid_top_clip(jp_gen, g, s)
                        if cpads is not None:
                            l8a1 = list(bpads[:107850]) + b1 + b2 + cpads
                            print(f"*** TOP CLIP WIN!! lane={x_lane} mode={climb_mode} zj={z_jump}: L8A2@{len(l8a1)}f (+{len(l8a1)-104205}f) c={s.coins} ***", flush=True)
                            if best_win is None or len(l8a1) < best_win[0]:
                                best_win = (len(l8a1), l8a1)
                        break

                    tx, tz = (x_lane, -860.0)
                    btn = 0
                    if k in (4, 6) and s.action == 0x840452 and not (prev_btn & C.A_BTN):
                        btn = C.A_BTN
                    elif k >= 18 and mz <= z_jump:
                        if climb_mode == "dj_over":
                            if (s.action in (0x4000440, 0x4000470, 0x4000472, 0x840452, 0xc400201)) and not (prev_btn & C.A_BTN):
                                btn = C.A_BTN
                        elif climb_mode == "crouch_backflip":
                            if phase < 8:
                                p = S.walk_step(g, s, mx, mz + 300.0, btn=0, mag=127.0)
                                b2.append(p); prev_btn = 0; phase += 1; continue
                            elif phase < 12:
                                p = GamePad(C.Z_TRIG, 0, 0)
                                g.step_game(p); b2.append(p); prev_btn = C.Z_TRIG; phase += 1; continue
                            elif phase == 12:
                                p = S.walk_step(g, s, -1951.1, -860.0, btn=C.Z_TRIG | C.A_BTN, mag=127.0)
                                b2.append(p); prev_btn = C.Z_TRIG | C.A_BTN; phase += 1; continue
                            else:
                                phase += 1
                                if phase > 35 and s.action in (0x4000440, 0x4000470) and not (prev_btn & C.A_BTN):
                                    btn = C.A_BTN
                        elif climb_mode == "sideflip_over":
                            if phase < 10:
                                p = S.walk_step(g, s, mx, mz + 300.0, btn=0, mag=127.0)
                                b2.append(p); prev_btn = 0; phase += 1; continue
                            elif phase == 10:
                                p = S.walk_step(g, s, -1951.1, -860.0, btn=C.A_BTN, mag=127.0)
                                b2.append(p); prev_btn = C.A_BTN; phase += 1; continue
                            else:
                                phase += 1
                        elif climb_mode == "wallkick_over":
                            # Jump into east wall (-1960, -450) and wall-kick up!
                            if (k % 10 == 0 or s.action in (0x4000440, 0x4000470, 0x4000472, 0x8a7)) and not (prev_btn & C.A_BTN):
                                btn = C.A_BTN
                    p = S.walk_step(g, s, tx, tz, btn=btn, mag=127.0)
                    b2.append(p); prev_btn = btn

    if best_win is None:
        print("Trace lane=-1900 walk_and_dj zj=-640:", flush=True)
        C.restore_mutable(jp_gen, g, snap_ledge); s.refresh_base()
        prev_btn = 0
        for k in range(75):
            mx, my, mz = s.pos
            tx, tz = (-1900.0, -650.0) if mz > -610.0 else (-1951.1, -860.0)
            btn = C.A_BTN if ((k in (4, 6) and s.action == 0x840452) or (mz <= -640.0 and s.action in (0x4000440, 0x4000470, 0x4000472, 0x840452, 0xc400201))) and not (prev_btn & C.A_BTN) else 0
            S.walk_step(g, s, tx, tz, btn=btn, mag=127.0); prev_btn = btn
            if k % 3 == 0:
                fy = C.read_f32(s.base, C.JP["gMarioStates"] + 112)
                print(f"  k={k:2d} pos=({s.pos[0]:6.0f},{s.pos[1]:4.0f},{s.pos[2]:6.0f}) fy={fy:6.1f} act=0x{s.action:x} st={s.stars}")
        return

    l8a2_f, l8a1 = best_win
    out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
    ok, info = S.splice_l8a2_and_verify(hdr56, l8a1, us_gen, jp_gen, us_pads, pads56, v57, out_path)
    print(f"\n*** FINAL FRAME-0 VERIFY: ***\n{json.dumps(info, indent=2)}", flush=True)


if __name__ == "__main__":
    main()
