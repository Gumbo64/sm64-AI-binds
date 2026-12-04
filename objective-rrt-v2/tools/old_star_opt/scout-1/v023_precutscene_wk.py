#!/usr/bin/env python3
"""V023 BBH:S1 Pre-Cutscene East Wall-Kick Solver (ZERO ES, deterministic 5-second sweep!).
1. Proven Stage 1 West Hit #2 -> rel=1597, BB80 settles at [757.3, 60.3, 1134.4] (850u open hall east!).
2. Mario dive-lands @ k=27, A rollout -> runs to ~(900..1000, 0, 820..920) facing yaw=21014 by k=48.
3. At k=49..53: Jump-Kick (A then B) kills BB80 #3 (triggering 32f east flight before ts=0x4a!) AND lands at ~(1260, 0, 690) in 10f!
4. Immediately Double Jump (A) -> East Wall-Kick (x=1588, y=465, z=516) -> reach 2F (y~870) BEFORE ts=0x4a freezes Mario!
5. After cutscene unfreezes: 8-12f Star 27 grab -> L26A1 exit @ ~1,920f (-77f vs v023_opt 1,997f)!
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
_, ckpt = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ckpt: gj.step_game(p)

# Proven Stage 1 West Hit #2: cfg=(600, 1720, 37, -30000, 55) -> BB80=(757.3, 60.3, 1134.4)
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
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    if bact == 1: saw_a1 = True
    if saw_a1 and bact == 3: break

ch_h2 = C.dump_mutable(jp_gen, gj)
rel2 = len(ckpt) - len(pads22) + len(h2_pads)
print(f"Stage 1 West Hit #2 @ rel={rel2}: Mario={[round(x,1) for x in sj.pos]}", flush=True)

def bb_state():
    mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x190)
    a = struct.unpack_from('<i', mem, 0x14c)[0]
    hp = struct.unpack_from('<i', mem, 0x184)[0]
    bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
    return a, hp, bx, by, bz

# Sweep Hit #3 + Pre-Cutscene Double Jump + East Wall-Kick!
best = None
for air_y in (11500, 12500, 13500, 14500, 15200):
    for jk_k in (48, 49, 50, 51):
        for dj_yaw in (19600, 20400, 21014, 21800, 22600):
            for hit_btn in (0xc000, 0xe000, 0x4000):
                C.restore_mutable(jp_gen, gj, ch_h2)
                seq = []
                saw_bb1 = False; hit3_k = None; freeze_pos = None; star_k = None; exit_k = None
                st = 0 # 0=approach+hit3, 1=wait land -> double jump, 2=in DJ -> WK, 3=post WK -> grab star
                prev_a = False
                for k in range(360):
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
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127); b = 0x2000
                        elif k == jk_k + 1:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127); b = hit_btn
                            st = 1
                        else:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127); b = 0; st = 1
                        p = GamePad(b, sx, sy)
                    elif st == 1:
                        # Land from JK/SK -> Double Jump (A) immediately!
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
                        # In Double Jump -> hit East Wall (x~1588) -> Wall Kick!
                        if act == 0x000008a7:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 3
                        elif act in (0x03000881, 0x03000880, 0x010008a6):
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            b = 0 if (px > 1490 or (py > 450 and px > 1360)) else 0x8000
                            p = GamePad(b, sx, sy)
                        elif act in (0x04000470, 0x04000471, 0x04000440, 0x0c000232) and py < 2:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                        else:
                            break
                    else: # st == 3: Post Wall-Kick -> Dive onto 2F -> Grab Star 27!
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
                    if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x1926:
                        exit_k = len(seq); break
                if exit_k is not None:
                    dur = rel2 + exit_k
                    if best is None or dur < best[0]:
                        best = (dur, rel2 + star_k, hit3_k, freeze_pos, (air_y, jk_k, dj_yaw, hex(hit_btn)), list(seq))
                        print(f"  *** WIN!! dur={dur}f (-{1997-dur}f vs v023_opt!) star={rel2+star_k} hit3={hit3_k} freeze={freeze_pos} cfg={(air_y,jk_k,dj_yaw,hex(hit_btn))} ***", flush=True)
                elif hit3_k is not None and freeze_pos is not None and freeze_pos[1] > 400:
                    print(f"  HIGH FREEZE: hit3={hit3_k} freeze={freeze_pos} end=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) st={sj.stars} cfg={(air_y,jk_k,dj_yaw,hex(hit_btn))}", flush=True)

if best is not None:
    dur, star_rel, hit3_k, freeze_pos, cfg, tail = best
    full = list(ckpt) + h2_pads + tail
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
    C.save_m64(out_p, hdr22, full)
    print(f"\nSAVED {out_p}: len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={1997-dur}f vs v023_opt!) star={star_rel}", flush=True)
else:
    print("No full win yet — checking hit3 rates...", flush=True)
