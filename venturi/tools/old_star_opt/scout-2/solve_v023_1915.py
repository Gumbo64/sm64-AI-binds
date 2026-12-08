#!/usr/bin/env python3
"""V023 BBH:S1 Pre-Cutscene East Wall-Kick Solver -> ~1,910..1,920f (-60..-70f vs v023_opt_v2 1,979f!).
Uses clean chain/v021 prefix + Stage 1 West Hit #2 -> BB80=(757,60,1134) -> Hit #3 NE + 32f flight + East WK -> 2F S1 -> L26A1 (0x192b)!
"""
import sys, math, struct, json
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack("<I", g.read_memory(C.JP["gCamera"], 4))[0]
    return struct.unpack("<h", g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr21, pads21 = C.load_m64(f"{BASE}/tools/jp_port/chain/v021.m64")
    _, ckpt = C.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64")
    V23_0 = 42373
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in ckpt: gj.step_game(p)

    # Stage 1 West Hit #2 -> BB80=(757.3, 60.3, 1134.4)
    wx, wz, br, face, atk_k = 600, 1720, 37, -30000, 55
    h2_pads = []
    saw_a1 = False
    for k in range(60):
        cy = cam_yaw(gj)
        if k < 13: p = GamePad(0,0,0)
        elif k == 13: p = GamePad(0x4000,0,0)
        elif k < br:
            ty = int(math.atan2(wx - sj.pos[0], wz - sj.pos[2]) * 32768 / math.pi)
            sx, sy = stick_for_yaw(ty, cy, 127)
            p = GamePad(0x2000 if k==16 else (0xa000 if k==17 else 0), sx, sy)
        elif k < atk_k - 2:
            sx, sy = stick_for_yaw(-32768, cy, 127); p = GamePad(0, sx, sy)
        else:
            sx, sy = stick_for_yaw(face, cy, 127)
            p = GamePad(0x8000 if k==atk_k-1 else (0x4000 if k==atk_k else 0), sx, sy)
        gj.step_game(p); h2_pads.append(p)
        bact = struct.unpack_from("<I", gj.read_memory(C.JP["gObjectPool"] + 80*0x260, 0x160), 0x14c)[0]
        if bact == 1: saw_a1 = True
        if saw_a1 and bact == 3: break

    ch_h2 = C.dump_mutable(jp_gen, gj)
    rel2 = len(ckpt) - V23_0 + len(h2_pads)
    print(f"Stage 1 West Hit #2 @ rel={rel2}: Mario={[round(x,1) for x in sj.pos]}", flush=True)

    def bb_state():
        mem = gj.read_memory(C.JP["gObjectPool"] + 80*0x260, 0x190)
        a = struct.unpack_from("<i", mem, 0x14c)[0]
        hp = struct.unpack_from("<i", mem, 0x184)[0]
        bx, by, bz = struct.unpack_from("<3f", mem, 0xa0)
        return a, hp, bx, by, bz

    best = None
    for air_y in (11500, 12500, 13500, 14500, 15200):
        for jk_k in (47, 48, 49, 50, 51):
            for dj_yaw in (19600, 20400, 21014, 21800, 22600):
                for mode_h3 in ("sk", "dive", "jk"):
                    C.restore_mutable(jp_gen, gj, ch_h2)
                    seq = []
                    saw_bb1 = False; hit3_k = None; freeze_pos = None; star_k = None; exit_k = None
                    st = 0; prev_a = False
                    for k in range(380):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        ba, bhp, bx, by, bz = bb_state()
                        if ba == 1: saw_bb1 = True
                        if saw_bb1 and hit3_k is None and ba == 3:
                            hit3_k = k
                        if freeze_pos is None and (sj.time_stop & 0x48):
                            freeze_pos = (round(px,1), round(py,1), round(pz,1), k)
                        if sj.stars >= 27:
                            if star_k is None: star_k = k
                            p = GamePad(0, 0, 0)
                        elif sj.time_stop & 0x48:
                            p = GamePad(0, 0, 0)
                        elif st == 0:
                            if k < 27:
                                sx, sy = stick_for_yaw(air_y, cy, 127); b = 0
                            elif act == 0x00880456:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127); b = 0x8000
                            elif k < jk_k:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127); b = 0
                            elif k == jk_k:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                b = 0x2000 if mode_h3 == "sk" else (0x4000 if mode_h3 == "dive" else 0x8000)
                                if mode_h3 == "dive": st = 1
                            elif k == jk_k + 1:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                b = 0x4000 # B alone from crouch-slide = ACT_SLIDE_KICK! B from jump = ACT_JUMP_KICK!
                                st = 1
                            else:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127); b = 0; st = 1
                            p = GamePad(b, sx, sy)
                        elif st == 1:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            if act in (0x04000470, 0x04000471, 0x04000472, 0x04000440, 0x0080045a) and py < 2:
                                b = 0x8000 if not prev_a else 0
                                if b: st = 2
                            elif act == 0x00880456:
                                b = 0x8000 if not prev_a else 0
                            else:
                                b = 0
                            p = GamePad(b, sx, sy)
                        elif st == 2:
                            if act == 0x000008a7:
                                sx, sy = stick_for_yaw(-21014, cy, 127)
                                p = GamePad(0x8000, sx, sy); st = 3
                            elif act in (0x03000881, 0x03000880, 0x010008a6, 0x018008ac, 0x018008aa, 0x018008ac, 0x0188088a):
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                b = 0 if (px > 1490 or (py > 450 and px > 1360)) else 0x8000
                                p = GamePad(b, sx, sy)
                            elif act in (0x04000470, 0x04000471, 0x04000440, 0x0c000232, 0x00880456, 0x00800457) and py < 2:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            else:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                p = GamePad(0x8000 if (py < 2 and not prev_a) else 0, sx, sy)
                        else:
                            if act == 0x03000886:
                                sx, sy = stick_for_yaw(-21014, cy, 127)
                                b = 0xc000 if (py >= 845 and px < 1410) else 0x8000
                                p = GamePad(b, sx, sy)
                            elif py >= 800 and px < 1410:
                                dx = 981.0 - px; dz = 220.0 - pz
                                dist = math.hypot(dx, dz)
                                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                if act in (0x00880456, 0x00000478, 0x0188088a):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                elif act == 0x0100088c and dist < 95:
                                    p = GamePad(0xa000, sx, sy)
                                elif act in (0x04000470, 0x04000471, 0x03000880, 0x03000881):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                elif dist < 130 and not prev_a:
                                    p = GamePad(0x8000, sx, sy)
                                else:
                                    p = GamePad(0, sx, sy)
                            else:
                                if py < 350 and freeze_pos is not None: break
                                sx, sy = stick_for_yaw(-21014, cy, 127)
                                p = GamePad(0, sx, sy)
                        prev_a = bool(p.button & 0x8000)
                        gj.step_game(p); seq.append(p)
                        # FIXED: L26A1 exit action is 0x192b (ACT_EXIT_AIRBORNE)!
                        if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x192b:
                            exit_k = len(seq); break
                    if exit_k is not None:
                        dur = rel2 + exit_k
                        if best is None or dur < best[0]:
                            best = (dur, rel2 + star_k, hit3_k, freeze_pos, (air_y, jk_k, dj_yaw, mode_h3), list(seq))
                            print(f"  *** WIN!! dur={dur}f (US=1842f {dur-1842:+d}f!! vs v023_opt_v2=1979f {dur-1979:+d}f!!) star={rel2+star_k} hit3={hit3_k} freeze={freeze_pos} cfg={(air_y,jk_k,dj_yaw,mode_h3)} ***", flush=True)
                    elif hit3_k is not None and freeze_pos is not None and freeze_pos[1] > 200:
                        print(f"  HIGH FREEZE: hit3={hit3_k} freeze={freeze_pos} end=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) st={sj.stars} cfg={(air_y,jk_k,dj_yaw,mode_h3)}", flush=True)

    if best is not None:
        dur, star_rel, hit3_k, freeze_pos, cfg, tail = best
        full = list(ckpt) + h2_pads + tail
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v023_bbh_s1_fast.m64"
        C.save_m64(out_p, hdr21, full)
        print(f"\nSAVED {out_p}: len={len(full)} dur={dur}f (US=1842f -> {dur-1842:+d}f, SAVED={1979-dur}f vs v023_opt_v2!) star={star_rel}", flush=True)
    else:
        print("No win yet — check HIGH FREEZE lines above!", flush=True)

if __name__ == "__main__":
    main()
