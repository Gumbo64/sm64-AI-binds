import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
sts = {}
for k in range(135):
    if k >= 122: sts[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

# Test 1: From k=123..126, check where DJ lands AND test TJ->Frame-1 DIVE vs DJ->BRAKE->JUMP_KICK toward Big House roof (z>=6250, y>=-1950)!
print("=== Test 1: Real-gamepad k=123..126 -> DJ -> TJ -> Frame-1 DIVE (with best z at y=-1867) ===")
best_tj = (0, None)
for k0 in (123, 124, 125):
    for hold_dj in (0, 1, 2, 3, 4, 5):
        for mag_dj in (127, 90, 60, 30, 0, -40):
            jp_gen.copy_to(sts[k0], g); sj.refresh_base()
            seq = []
            if sj.action == 0x0100088c:
                p = GamePad(0, 0, -127); g.step_game(p); seq.append(p)
            if sj.action != 0x04000471: continue
            p = GamePad(0x8000, 0, -127); g.step_game(p); seq.append(p)
            if sj.action != 0x03000881: continue
            for f in range(30):
                if sj.action != 0x03000881: break
                btn = 0x8000 if f < hold_dj else 0
                p = GamePad(btn, 0, max(-128, min(127, -mag_dj))); g.step_game(p); seq.append(p)
            if sj.action != 0x04000472: continue
            px, py, pz = sj.pos
            if abs(py - (-1116.0)) > 1.0 or sj.fvel < 20.5: continue
            # Launch TJ -> Frame-1 DIVE (try sx_air = -50 to aim at x=400 where roof is y=-1867!)
            st_djl = jp_gen.copy(g)
            fv_djl = sj.fvel
            for sx_air in (0, -30, -60):
                jp_gen.copy_to(st_djl, g); sj.refresh_base()
                seq2 = list(seq)
                p = GamePad(0x8000, 0, -127); g.step_game(p); seq2.append(p)
                if sj.action != 0x01000882: continue
                p = GamePad(0xc000, sx_air, -127); g.step_game(p); seq2.append(p)
                if sj.action != 0x0188088a: continue
                for f in range(60):
                    p = GamePad(0x8000, sx_air, -127); g.step_game(p); seq2.append(p)
                    pos = sj.pos
                    fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                    if pos[2] >= 6240 and fh > -2000 and pos[1] <= fh + 15:
                        print(f"  *** TJ->DIVE ROOF HIT!! k_arr={k0+len(seq2)} djl=({px:.0f},{pz:.0f},fv={fv_djl:.1f}) land=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) fh={fh:.0f} ***")
                        sys.exit(0)
                    if pos[1] >= -1900 and pos[2] > best_tj[0]:
                        best_tj = (pos[2], (k0, hold_dj, mag_dj, sx_air, round(px,0), round(pz,0), round(fv_djl,1), (round(pos[0],0), round(pos[1],0), round(pos[2],0)), round(sj.fvel,1)))
                    if pos[1] < -2000 or sj.action == 0x10208b0: break
print("Best TJ->DIVE at y>=-1900:", best_tj)

# Test 2: What about ACT_DOUBLE_JUMP + BRAKE + ACT_JUMP_KICK straight south from z=3880..3929?!
# Wait: at k=134..136, if we go straight SOUTH (yaw=0) with ACT_DIVE -> ACT_DIVE_SLIDE -> ACT_FORWARD_ROLLOUT -> ACT_JUMP_KICK -> ACT_DOUBLE_JUMP
# OR just ACT_DOUBLE_JUMP from (600..860, -1116, 3929) with fv=48..51!
print("\n=== Test 2: DOUBLE_JUMP (fv_g=44..51) + BRAKE + JUMP_KICK from (600, -1116, 3929) straight SOUTH (yaw=0) to Roof ===")
for fv_g in (36.0, 40.0, 44.0, 48.0, 51.0):
    best_jk = (0, None)
    for bf in (24, 28, 32, 36, 40):
        jp_gen.copy_to(sts[125], g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = 600.0
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = fv_g
        ctypes.c_float.from_address(base + m + 0x54).value = fv_g
        ctypes.c_int16.from_address(base + m + 0x2e).value = 0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        # Need A not held on prev frame!
        g.step_game(GamePad(0x8000, 0, -127))
        kicked = False
        for f in range(1, 75):
            if not kicked and f >= bf:
                if sj.fvel <= 28.5:
                    p = GamePad(0xc000, 0, -127); kicked = True
                else:
                    p = GamePad(0x8000, 0, 127)
            else:
                p = GamePad(0x8000, -30, -127)
            g.step_game(p)
            pos = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if pos[2] >= 6240 and fh > -2000 and pos[1] <= fh + 15:
                best_jk = (9999, ("ROOF LAND!", bf, f, (round(pos[0],1), round(pos[1],1), round(pos[2],1)), round(fh,0)))
                break
            if pos[1] >= -1900 and pos[2] > best_jk[0]:
                best_jk = (pos[2], (bf, f, (round(pos[0],0), round(pos[1],0), round(pos[2],0)), round(sj.fvel,1)))
            if pos[1] < -2000: break
        if best_jk[0] == 9999: break
    print(f"  fv_g={fv_g:4.1f}: {best_jk}")
