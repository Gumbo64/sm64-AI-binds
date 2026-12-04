#!/usr/bin/env python3
"""V023 BBH:S1 Fast Closer from v023_hit3_ne_dead.m64 (rel=1653, t_a4=31f, Mario=[1380, 88, 1133]):
Run straight NORTH during the 31f Big Boo death shrink so Mario is ALREADY at ~(1050..1277, 0, 687..820)
when cutscene starts (or climbs to 2F BEFORE/RIGHT AFTER cutscene!) -> East Wall-Kick -> Star S1 -> L26A1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT = f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_ne_dead.m64'

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck_pads = C.load_m64(CKPT)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck_pads: gj.step_game(p)
ch3 = C.dump_mutable(jp_gen, gj)
rel3 = len(ck_pads) - len(pads22)

# Check Mario's recovery k=0..10 and run straight to (645..950, 900..1000) OR (1277, 687) during the 31f death shrink!
# Notice: from (1380, 88, 1133) with fv=-14.4, yaw=-22460 (moving SE!), Mario lands around k=8 at (1420, 0, 1180)!
# Wait: press B on frame 5 of landing (k=12) -> cancel negative fv! OR just steer straight toward (1277, 687) / (950, 840)!
UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

# Strategy: During the 31f pre-cutscene + immediately post-cutscene, run to (wp_x, wp_z), jump over stairs / directly at (1277, 687),
# Double Jump -> East Wall (1588, 465+, 515) -> Wall-Kick -> 2F -> Star S1 -> L26A1!
best = None
for t_wp in (580, 640, 700):
    wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
    for trig_x in (720, 750, 780):
        for dj_yaw in (20000, 20500, 21014, 21500):
            for b_cancel in (0, 12, 13):
                C.restore_mutable(jp_gen, gj, ch3)
                seq = []; st = 0; prev_a = False; star_k = None; exit_k = None; on2f_k = None
                for k in range(360):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if sj.stars >= 27:
                        if star_k is None: star_k = k
                        p = GamePad(0, 0, 0)
                    elif b_cancel > 0 and k == b_cancel:
                        p = GamePad(0x4000, 0, 0)
                    elif st == 0:
                        if math.hypot(wp_x - px, wp_z - pz) < 65 and act == 0x04000440:
                            st = 1
                        ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                    elif st == 1:
                        dx = UX - px; dz = UZ - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi) if math.hypot(dx, dz) > 40 else dj_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if px >= trig_x and act == 0x04000440 and not prev_a:
                            p = GamePad(0x8000, sx, sy); st = 2
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 2:
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        if act in (0x04000470, 0x04000471):
                            p = GamePad(0x8000, sx, sy); st = 3
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 3:
                        if act == 0x000008a7:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 4
                        elif act == 0x03000881:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            b = 0 if (px > 1480 or (py > 450 and px > 1350)) else 0x8000
                            p = GamePad(b, sx, sy)
                        else:
                            break
                    elif st == 4:
                        if act == 0x03000886:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            b = 0xc000 if (py >= 845 and px < 1400) else 0x8000
                            p = GamePad(b, sx, sy)
                        elif py >= 800 and px < 1400:
                            if on2f_k is None: on2f_k = k
                            dx = 980.0 - px; dz = 250.0 - pz
                            dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            if act in (0x00880456, 0x00000478, 0x0188088a):
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            elif act == 0x0100088c and dist < 95:
                                p = GamePad(0xa000, sx, sy)
                            elif act in (0x04000470, 0x04000471):
                                p = GamePad(0x8000, sx, sy)
                            elif act in (0x03000880, 0x03000881):
                                p = GamePad(0x8000, sx, sy)
                            elif dist < 120 and not prev_a:
                                p = GamePad(0x8000, sx, sy)
                            else:
                                p = GamePad(0, sx, sy)
                        else:
                            if py < 400: break
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)
                    if sj.level == 26:
                        exit_k = len(seq); break
                if exit_k is not None:
                    dur = rel3 + exit_k
                    if best is None or dur < best[0]:
                        best = (dur, seq, on2f_k, star_k, (t_wp, trig_x, dj_yaw, b_cancel))

if best is not None:
    dur, seq, on2f_k, star_k, cfg = best
    full = list(ck_pads) + seq
    out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_ne.m64'
    C.save_m64(out, hdr22, full)
    print(f"*** BANKED FASTER V023 {out}!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) on2f={on2f_k} star={star_k} cfg={cfg} ***", flush=True)
else:
    print("Did not reach L26A1 from v023_hit3_ne_dead.m64", flush=True)
