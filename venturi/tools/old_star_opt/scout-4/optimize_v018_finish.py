#!/usr/bin/env python3
"""Ultimate V018 finish: US-style rim-clip double-dive (fv=48) to (1940..2020,-4500) before DIALOG_116 -> 83f JP DIALOG_116 -> Frame-1 Star Grab -> L6A1!"""
import json, math, os, re, sys
OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

V017_M64 = os.path.join(OBRRT, "tools/jp_port/chain/v017.m64")
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
T3_JSON = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_after_t3.json")
OUT_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_opt.m64")
TRIG_INC = "/workspaces/sm64-combined/sm64-binds/sm64-port/include/trig_tables.inc.c"

txt = open(TRIG_INC).read()
ARCTAN_TBL = [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|-?\d+", re.search(r"gArctanTable\[0x401\]\s*=\s*\{([^}]+)\}", txt, re.S).group(1))]

def sm64_atan2s(y, x):
    def lu(a, b): return ARCTAN_TBL[int(a / b * 1024.0 + 0.5)] if b != 0 else 0
    if x >= 0:
        if y >= 0: ret = lu(x, y) if y >= x else 0x4000 - lu(y, x)
        else: y = -y; ret = 0x4000 + lu(y, x) if y < x else 0x8000 - lu(x, y)
    else:
        x = -x
        if y < 0: y = -y; ret = 0x8000 + lu(x, y) if y >= x else 0xC000 - lu(y, x)
        else: ret = 0xC000 + lu(y, x) if y < x else (0x10000 - lu(x, y)) & 0xFFFF
    ret &= 0xFFFF
    return ret - 0x10000 if ret >= 0x8000 else ret

def yaw_to_stick(ty, cam, mag=127):
    rel = ((ty - cam + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rad))))), max(-128, min(127, int(round(-mag * math.cos(rad)))))

def main():
    t3 = json.load(open(T3_JSON))
    v017_hdr, v017_pads = C.load_m64(V017_M64)
    _, pre_pads = C.load_m64(PREFIX_M64)
    assert len(v017_pads) == 22807 and pre_pads[:22807] == v017_pads

    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = jp_gen.create_game()
    all_pre_m3 = list(pre_pads) + [GamePad(b, sx, sy) for b, sx, sy in t3["pads"][:-1]]
    for p in all_pre_m3: g.step_game(p)
    sj = C.FastState(g, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]
    def get_kbb():
        for i in range(240):
            b = pool + i * 0x260
            if C.read_i16(sj.base, b + 0x74) and C.read_u32(sj.base, b + 0x20C) == kbb_jp:
                return (C.read_i32(sj.base, b+332), C.read_f32(sj.base, b+0xA0), C.read_f32(sj.base, b+0xA8))
        return None
    snap_pre_m3 = C.dump_mutable(jp_gen, g)

    # 1. Find M3 dive stick that lands tightly on M3.x in [1298.001, 1298.35] so f=0 clips west into ACT_FREEFALL!
    tight_m3 = []
    seen = set()
    for deg in range(0, 360, 3):
        rad = deg * math.pi / 180.0
        sx, sy = int(round(127 * math.cos(rad))), int(round(127 * math.sin(rad)))
        if (sx, sy) in seen: continue
        seen.add((sx, sy))
        C.restore_mutable(jp_gen, g, snap_pre_m3); sj.refresh_base()
        g.step_game(GamePad(0x4000, sx, sy))
        kb = get_kbb()
        if kb and kb[0] == 4 and 1298.001 <= sj.pos[0] <= 1298.35 and abs(sj.pos[1]-4293.0) < 0.5 and sj.action == 0x00880456:
            tight_m3.append((sj.pos[0], sx, sy, sj.yaw))
    tight_m3.sort()
    print(f"Found {len(tight_m3)} tight M3 dive sticks (x in 1298.001..1298.35)! Top 5: {tight_m3[:5]}")

    # 2. On top tight_m3 starts, find 1f west-clip -> air-dive boost (fv=31.3!) -> land -> turn -> 2nd dive (fv=47.5!) right onto star (2022.9, -4497.8)!
    star_x, star_z = 2022.9, -4497.8
    best_arr = None
    for mx3, sx3, sy3, y3 in tight_m3[:6]:
        p_m3 = (0x4000, sx3, sy3)
        C.restore_mutable(jp_gen, g, snap_pre_m3); sj.refresh_base()
        g.step_game(GamePad(*p_m3))
        snap_m3 = C.dump_mutable(jp_gen, g)
        # Find f=0 clip stick (ACT_FREEFALL 0x100088c at x in [1297.6, 1297.999])!
        clips = []
        for deg0 in range(0, 360, 6):
            r0 = deg0 * math.pi / 180.0
            sx0, sy0 = int(round(127 * math.cos(r0))), int(round(127 * math.sin(r0)))
            C.restore_mutable(jp_gen, g, snap_m3); sj.refresh_base()
            g.step_game(GamePad(0, sx0, sy0))
            if sj.action == 0x0100088c and 1297.5 <= sj.pos[0] < 1298.0:
                clips.append((sj.pos[0], sx0, sy0))
        if not clips: continue
        clips.sort(reverse=True) # closest to 1298.0 first!
        for mx0, sx0, sy0 in clips[:3]:
            C.restore_mutable(jp_gen, g, snap_m3); sj.refresh_base()
            g.step_game(GamePad(0, sx0, sy0))
            snap_clip = C.dump_mutable(jp_gen, g)
            # f=1: B air-dive ALONG the west rim (y_ad in [-600..+600]!) so Mario stays at x~1298.05 with fv=31.3!
            # f=2: steer slightly west -> 2nd clip to ACT_FREEFALL (0x100088c) -> cancels ACT_DIVE straight into ACT_FREEFALL_LAND (0x4000471) at fv=30.4!
            for y_ad in (-400, -200, 0, 200, 400, 600):
                C.restore_mutable(jp_gen, g, snap_clip); sj.refresh_base()
                p1 = GamePad(0x4000, *yaw_to_stick(y_ad, sj.lakitu_yaw, 127))
                g.step_game(p1)
                if sj.fvel < 28.0 or sj.pos[1] < 4288.0: continue
                snap_f2 = C.dump_mutable(jp_gen, g)
                # Sweep f=2 stick to trigger 2nd clip (0x100088c) -> then f=3 land on summit (0x4000471)!
                for y_c2 in (-2500, -1200, -600, -200, 0, 400):
                    C.restore_mutable(jp_gen, g, snap_f2); sj.refresh_base()
                    p2 = GamePad(0, *yaw_to_stick(y_c2, sj.lakitu_yaw, 127))
                    g.step_game(p2)
                    if sj.action != 0x0100088c or sj.pos[1] < 4288.0: continue
                    snap_f3 = C.dump_mutable(jp_gen, g)
                    for y_l3 in (2000, 5000, 8000, 11000):
                        C.restore_mutable(jp_gen, g, snap_f3); sj.refresh_base()
                        p3 = GamePad(0, *yaw_to_stick(y_l3, sj.lakitu_yaw, 127))
                        g.step_game(p3)
                        if sj.action != 0x04000471 or sj.pos[0] < 1298.0: continue
                        snap_f4 = C.dump_mutable(jp_gen, g)
                        # Now Mario is in ACT_FREEFALL_LAND at fv=30.4! Walk/turn toward star, then B-dive at dive2_f (fv=47.5!)!
                        for dive2_f in (10, 11, 12, 13, 14, 15, 16):
                            C.restore_mutable(jp_gen, g, snap_f4); sj.refresh_base()
                            seg25 = [p_m3, (0, sx0, sy0), (p1.button, p1.stick_x, p1.stick_y),
                                     (p2.button, p2.stick_x, p2.stick_y), (p3.button, p3.stick_x, p3.stick_y)]
                            ok = True
                            for f in range(4, 32):
                                if sj.action == 0x20001306: break
                                if sj.pos[1] < 4285.0: ok = False; break
                                ang_st = sm64_atan2s(star_z - sj.pos[2], star_x - sj.pos[0])
                                btn = 0x4000 if (f == dive2_f and sj.action == 0x04000440 and sj.fvel > 28.5) else 0
                                p = GamePad(btn, *yaw_to_stick(ang_st, sj.lakitu_yaw, 127))
                                g.step_game(p); seg25.append((p.button, p.stick_x, p.stick_y))
                            if ok and sj.action == 0x20001306:
                                dist = math.hypot(sj.pos[0] - star_x, sj.pos[2] - star_z)
                                if best_arr is None or dist < best_arr[0]:
                                    best_arr = (dist, sj.pos[0], sj.pos[2], sj.pos[1], len(seg25), seg25, C.dump_mutable(jp_gen, g))
                                    print(f"  *** [DOUBLE-CLIP fv=48 ARRIVAL!!] dist={dist:.1f}u M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) f_dlg={len(seg25)} y_ad={y_ad} y_c2={y_c2} d2={dive2_f}")

    assert best_arr is not None, "No rim-clip boost arrival found!"
    dist, ax, az, ay, f_dlg, seg25, snap_dlg = best_arr
    print(f"\nBEST PRE-DIALOG ARRIVAL: dist={dist:.1f}u M=({ax:.1f},{ay:.1f},{az:.1f}) f_dlg={f_dlg}")

    # 3. Verified 83f JP DIALOG_116 mash (A_B alternating!)
    C.restore_mutable(jp_gen, g, snap_dlg); sj.refresh_base()
    dlg_seg = []
    for f in range(110):
        if sj.action != 0x20001306: break
        p = GamePad(0x8000 if f % 2 == 0 else 0x4000, 0, 0)
        g.step_game(p); dlg_seg.append((p.button, p.stick_x, p.stick_y))
    print(f"DIALOG_116 duration: {len(dlg_seg)}f (US=100f -> -{100-len(dlg_seg)}f!)")
    snap_post_dlg = C.dump_mutable(jp_gen, g)

    # Find exact unlock frame!
    x0 = sj.pos[0]
    unlock_f = 0
    for f in range(130):
        g.step_game(GamePad(0, 0, 127))
        if abs(sj.pos[0] - x0) > 0.01 or sj.action != 0xc400201:
            unlock_f = f; break
    C.restore_mutable(jp_gen, g, snap_post_dlg); sj.refresh_base()
    wait_seg = [(0, 0, 0)] * unlock_f
    for _ in range(unlock_f): g.step_game(GamePad(0, 0, 0))
    snap_unlock = C.dump_mutable(jp_gen, g)
    print(f"At unlock (f={unlock_f}): M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dist_to_star={math.hypot(sj.pos[0]-star_x, sj.pos[2]-star_z):.1f}u")

    # 4. Sweep EVERY fast star grab strategy (jump, jump+GP at f=1..6, walk+jump+GP, dive, backflip) + Save Menu phase!
    best_end = None
    for walk_f in range(0, 8):
        for gp_delay in (None, 1, 2, 3, 4, 5, 6, 7):
            for dive_catch in (False, True):
                if dive_catch and gp_delay is not None: continue
                for sm in (0, 1):
                    C.restore_mutable(jp_gen, g, snap_unlock); sj.refresh_base()
                    end_seg = []
                    grab_f = None
                    dance_f = None
                    for f in range(160):
                        if sj.level == 6 and sj.area == 1 and sj.stars == 21 and sj.action == 0x1926:
                            tot = len(all_pre_m3) + len(seg25) + len(dlg_seg) + len(wait_seg) + len(end_seg)
                            dur = tot - 22807
                            delta = dur - 1295
                            if best_end is None or tot < best_end[0]:
                                best_end = (tot, delta, list(end_seg), walk_f, gp_delay, dive_catch, sm, grab_f, dance_f, sj.rng)
                                print(f"  *** [FINAL BEST!!] total={tot} dur={dur} DELTA={delta:+d}f (SAVED={24924-tot}f!) walk={walk_f} gp={gp_delay} dive={dive_catch} sm={sm} grab={grab_f} dance={dance_f} rng={hex(sj.rng)}")
                            break
                        if sj.stars == 21 or sj.action in (0x1302, 0x1303, 0x1307, 0x1904):
                            if grab_f is None: grab_f = f
                            if dance_f is None and sj.action in (0x1302, 0x1303, 0x1307): dance_f = f
                            p = GamePad(0x8000 if ((f + sm) % 2 == 0) else 0, 0, 0)
                        else:
                            ang = sm64_atan2s(star_z - sj.pos[2], star_x - sj.pos[0])
                            dist = math.hypot(star_x - sj.pos[0], star_z - sj.pos[2])
                            sx, sy = yaw_to_stick(ang, sj.lakitu_yaw, 127 if dist > 5 else 0)
                            if dive_catch:
                                btn = 0x4000 if (f >= walk_f and sj.action == 0x04000440 and sj.fvel > 28) else 0
                            elif f < walk_f:
                                btn = 0
                            elif f == walk_f:
                                btn = 0x8000 # JUMP!
                            elif gp_delay is not None and f == walk_f + gp_delay:
                                btn = 0x2000 # GROUND POUND!
                            else:
                                btn = 0x8000 if (f == walk_f + 1 and gp_delay is None) else 0
                            p = GamePad(btn, sx, sy)
                        g.step_game(p); end_seg.append((p.button, p.stick_x, p.stick_y))

    assert best_end is not None, "No finish found!"
    tot, delta, end_seg, wf, gpd, dc, sm, gf, df, rng = best_end
    final_pads = all_pre_m3 + [GamePad(b, sx, sy) for b, sx, sy in (seg25 + dlg_seg + wait_seg + end_seg)]
    os.makedirs(os.path.dirname(OUT_M64), exist_ok=True)
    C.save_m64(OUT_M64, v017_hdr, final_pads)
    print(f"\n>>> SAVED {OUT_M64}! total={len(final_pads)}f dur={len(final_pads)-22807}f DELTA={delta:+d}f (SAVED={24924-len(final_pads)}f vs old v018.m64!) exit_rng={hex(rng)} <<<")

if __name__ == "__main__":
    main()
