import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p95 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)

# 1) Exact v095 -> v096_opt timeline!
for i in range(len(p95)): gj.step_game(p95[i])
print(f"v095 end (f={len(p95)}): L{sj.level}A{sj.area} stars={sj.stars} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:x}")
l15_enter = None
star_grab = None
l6_exit = None
for i in range(len(p95), len(p96_opt)):
    gj.step_game(p96_opt[i])
    if l15_enter is None and sj.level == 15:
        l15_enter = i
        print(f"v096_opt enter L15A{sj.area} at f={i} (hub={i-len(p95)}f) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    if star_grab is None and l15_enter is not None and sj.stars >= 92:
        star_grab = i
        print(f"v096_opt grab star (92★) at f={i} (course_r={i-l15_enter}f)")
    if l6_exit is None and star_grab is not None and sj.level == 6:
        l6_exit = i
        print(f"v096_opt exit to L6A{sj.area} at f={i} (course_dur={i-l15_enter}f, total_visit={i-len(p95)}f)")
        break
print(f"v096_opt total len = {len(p96_opt)} (total_visit={len(p96_opt)-len(p95)}f)")

# 2) Check repeated Jump-Kick speed building at (357,-1116,3929) @ yaw=-8192 AND exact min fv0 to land on (-1205,-1116,4619..5000)!
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(l15_enter + 1): gj2.step_game(p96_opt[i])
for r in range(1, 129): gj2.step_game(pus[116446 + r])
for r in range(129, 138): gj2.step_game(GamePad(pus[116446 + r].button, -128, -128))
for r in range(138, 154):
    p = pus[116446 + r]
    gj2.step_game(GamePad(p.button, -108, -67) if r <= 146 else GamePad(p.button, -128, -128))
gj2.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 165): gj2.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
st164 = jp_gen.copy(gj2)
print(f"\nst164: pos=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) fv={sj2.fvel:.2f} yaw={sj2.yaw} act={sj2.action:x}")

# Test: from ACT_JUMP_LAND (0x04000471), can you chain ANOTHER ACT_JUMP_KICK (0x018008ac)??
print("=== Test chaining ACT_JUMP_KICK from ACT_JUMP_LAND (st164) ===")
for btn_name, btn, st in [
    ("0x4000 (-48,-29)", 0x4000, (-48, -29)),
    ("0x4000 (0,0)",     0x4000, (0, 0)),
    ("0xc000 (-48,-29)", 0xc000, (-48, -29)),
    ("0xc000 (0,0)",     0xc000, (0, 0)),
]:
    jp_gen.copy_to(st164, gj2); sj2.refresh_base()
    gj2.step_game(GamePad(btn, st[0], st[1]))
    print(f"  {btn_name:18s} -> +1f act={sj2.action:08x} fv={sj2.fvel:.2f} vy={sj2.vel[1]:.1f} yaw={sj2.yaw}")

# 3) Check exact min fv0 at yaw=-8192 to land on x<=-1205, z>=4600, y==-1116 using optimal (-128,+128) lateral drift!
print("\n=== Exact min fv0 at yaw=-8192 to LAND on (-1205..-1400, -1116, 4600..5200) ===")
for fv0 in (56.0, 58.0, 60.0, 62.0, 63.0, 64.0, 65.0, 66.0, 68.0):
    best = None
    for s1 in ((-128, -40), (-128, 0), (-128, 40), (-128, 80), (-128, 128)):
        for r_b in range(16, 30, 2):
            for s2 in ((128, 128), (64, 128), (0, 128), (-64, 128)):
                jp_gen.copy_to(st164, gj2); sj2.refresh_base()
                mb = sj2.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                for k in range(r_b):
                    gj2.step_game(GamePad(0x8000, s1[0], s1[1]))
                k_cur = r_b
                while sj2.fvel >= 27.9 and k_cur < 44:
                    gj2.step_game(GamePad(0x8000, s2[0], s2[1]))
                    k_cur += 1
                if sj2.fvel >= 27.9 or sj2.pos[1] < -1115.0: continue
                gj2.step_game(GamePad(0xc000, -128, 128))
                if sj2.action != 0x018008ac: continue
                st_jk = jp_gen.copy(gj2)
                for s3 in ((-128, 128), (-128, 80), (-128, 40), (-128, 0)):
                    jp_gen.copy_to(st_jk, gj2); sj2.refresh_base()
                    for k2 in range(1, 25):
                        gj2.step_game(GamePad(0xc000, s3[0], s3[1]))
                        if sj2.pos[1] <= -1115.5:
                            landed = (abs(sj2.pos[1] - (-1116.0)) < 0.6 and sj2.pos[0] < -1190.0)
                            cand = (1 if landed else 0, -sj2.pos[0], round(sj2.pos[0],1), round(sj2.pos[1],1), round(sj2.pos[2],1), k_cur+k2, s1, r_b, s2, s3)
                            if best is None or cand > best: best = cand
                            break
    print(f"  fv0={fv0:4.1f} -> {best}")
