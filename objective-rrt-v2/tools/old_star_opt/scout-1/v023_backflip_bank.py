#!/usr/bin/env python3
"""V023 BBH:S1 Fast Bank via West Hit #2 -> sk@49 (HIT3@51, 32f flight, FREEZE@83 near East Wall!)
-> Sideflip (0x443 -> A -> 0x3000887) -> East Wall-Kick (x=1588, y~480) -> 2F -> Star 27 -> L26A1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck2 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_west_h2_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck2: gj.step_game(p)
ch_h2 = C.dump_mutable(jp_gen, gj)
rel2 = len(ck2) - len(pads22)

# Check where East Wall is: x=1588, z in [450..650]!
# Notice from our trace:
#   air_y=12500 -> k=200 Mario lands at (1629, 78, 320) -> runs WEST to (1334, 0, 496) at k=235 ->
#   holds EAST (+16384) -> ACT_TURNING_AROUND (0x443) -> presses A -> ACT_SIDE_FLIP (0x3000887) ->
#   hits East Wall x=1588 at y~500 -> Wall Kick (0x8a7 -> 0x8000) -> 2F -> Star 27!
# Even faster: if during k=51..83 we hold stick SOUTH-WEST (-8000..-16384) so Mario slows down BEFORE x=1588!
best = None
for air_y in (11000, 12000, 12800, 13500):
    for brake_y in (-16384, -8000, 0, 16384):
        for sf_x in (1320, 1370, 1420, 1460):
            for sf_z in (500, 560, 620):
                for wk_yaw in (-21014, -22500, -19500):
                    C.restore_mutable(jp_gen, gj, ch_h2)
                    seq = []; st = 0; prev_a = False; star_k = None; exit_k = None; saw_fr = False; wk_k = None
                    for k in range(360):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.time_stop & 0x48:
                            saw_fr = True
                            p = GamePad(0, 0, 0)
                        elif sj.stars >= 27:
                            if star_k is None: star_k = k
                            p = GamePad(0, 0, 0)
                        elif not saw_fr:
                            if k < 27:
                                sx, sy = stick_for_yaw(air_y, cy, 127); b = 0
                            elif act == 0x880456:
                                sx, sy = stick_for_yaw(21014, cy, 127); b = 0x8000
                            elif k < 49:
                                sx, sy = stick_for_yaw(21014, cy, 127); b = 0
                            elif k == 49:
                                sx, sy = stick_for_yaw(21014, cy, 127); b = 0x2000
                            elif k == 50:
                                sx, sy = stick_for_yaw(21014, cy, 127); b = 0x4000
                            elif act == 0x80045a:
                                sx, sy = stick_for_yaw(brake_y, cy, 127); b = 0x8000 if not prev_a else 0
                            else:
                                sx, sy = stick_for_yaw(brake_y, cy, 127); b = 0
                            p = GamePad(b, sx, sy)
                        else:
                            if st == 0:
                                # Run to (sf_x, sf_z) while moving WEST so we can turn EAST (0x443) and Sideflip into x=1588!
                                if act == 0x80045a:
                                    sx, sy = stick_for_yaw(-16384, cy, 127); p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                elif px < sf_x + 40 and abs(pz - sf_z) < 90 and act == 0x4000440 and sj.fvel > 16 and abs(yaw_diff(sj.yaw, -16384)) < 5000:
                                    # Trigger turn-around (hold EAST +16384)!
                                    sx, sy = stick_for_yaw(16384, cy, 127); p = GamePad(0, sx, sy); st = 1
                                else:
                                    # Run to (sf_x - 80, sf_z) if we are east of sf_x, else run to (sf_x + 180, sf_z) first!
                                    tx = (sf_x - 100) if px >= sf_x else (sf_x + 180)
                                    ty = int(math.atan2(tx - px, sf_z - pz) * 32768 / math.pi)
                                    sx, sy = stick_for_yaw(ty, cy, 127); p = GamePad(0, sx, sy)
                            elif st == 1:
                                # Hold EAST (+16384) -> on ACT_TURNING_AROUND (0x443) press A -> SIDEFLIP (0x01000887)!
                                sx, sy = stick_for_yaw(16384, cy, 127)
                                if (act & 0xFF) in (0x43, 0x44):
                                    p = GamePad(0x8000, sx, sy); st = 2
                                elif (act & 0xFF) == 0x87:
                                    p = GamePad(0x8000, sx, sy); st = 2
                                else:
                                    p = GamePad(0, sx, sy)
                            elif st == 2:
                                # In Sideflip -> hit East Wall (0x8a7) -> Wall Kick!
                                if (act & 0xFFF) == 0x8a7:
                                    sx, sy = stick_for_yaw(wk_yaw, cy, 127)
                                    p = GamePad(0x8000, sx, sy); st = 3; wk_k = k
                                elif (act & 0xFF) == 0x87:
                                    sx, sy = stick_for_yaw(16384, cy, 127)
                                    p = GamePad(0x8000 if px < 1520 else 0, sx, sy)
                                else:
                                    if py < 2 and k > 220: break
                                    sx, sy = stick_for_yaw(16384, cy, 127); p = GamePad(0, sx, sy)
                            elif st == 3:
                                if act == 0x03000886:
                                    sx, sy = stick_for_yaw(wk_yaw, cy, 127)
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
                                    if py < 350: break
                                    sx, sy = stick_for_yaw(wk_yaw, cy, 127); p = GamePad(0, sx, sy)
                        prev_a = bool(p.button & 0x8000)
                        gj.step_game(p); seq.append(p)
                        if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x1926:
                            exit_k = len(seq); break
                    if exit_k is not None:
                        dur = rel2 + exit_k
                        if best is None or dur < best[0]:
                            best = (dur, rel2 + star_k, rel2 + wk_k, (air_y, brake_y, sf_x, sf_z, wk_yaw), list(seq))
                            print(f"*** BANKED!! dur={dur}f (-{1997-dur}f vs v023_opt!) star={rel2+star_k} wk={rel2+wk_k} cfg={best[3]} ***", flush=True)

if best is not None:
    dur, star_rel, wk_rel, cfg, tail = best
    full = list(ck2) + tail
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
    C.save_m64(out_p, hdr22, full)
    print(f"\nSAVED {out_p}: len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={1997-dur}f vs v023_opt!) star={star_rel}", flush=True)
else:
    print("No sideflip win yet", flush=True)
