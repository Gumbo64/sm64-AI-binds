import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p95 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

# 1) Check US V095 -> V096 hub duration!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(116250): gu.step_game(pus[i])
print("=== US V095 exit -> V096 L15A2/L15A1 entry ===")
prev_la = None
for i in range(116250, 116460):
    gu.step_game(pus[i])
    la = (su.level, su.area)
    if la != prev_la or i in (116403, 116404, 116446):
        print(f"  US f={i}: L{su.level}A{su.area} stars={su.stars} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) act={su.action:x}")
        prev_la = la

# 2) Fix l15_enter = 143101 for real st164 @ (357,-1116,3929), fv=51.10, yaw=-8192!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 129): gj.step_game(pus[116446 + r])
for r in range(129, 138): gj.step_game(GamePad(pus[116446 + r].button, -128, -128))
for r in range(138, 154):
    p = pus[116446 + r]
    gj.step_game(GamePad(p.button, -108, -67) if r <= 146 else GamePad(p.button, -128, -128))
gj.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 165): gj.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
st164 = jp_gen.copy(gj)
print(f"\nREAL st164: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Test chaining from REAL st164 (fv=51.10, ACT_JUMP_LAND):
print("=== Chaining from REAL st164 (fv=51.10, ACT_JUMP_LAND) ===")
for name, btn, st in [
    ("0x4000 (-128,-128)", 0x4000, (-128, -128)),
    ("0x4000 (-48,-29)",   0x4000, (-48, -29)),
    ("0x4000 (0,0)",       0x4000, (0, 0)),
    ("0xc000 (-48,-29)",   0xc000, (-48, -29)),
    ("0xc000 (0,0)",       0xc000, (0, 0)),
]:
    jp_gen.copy_to(st164, gj); sj.refresh_base()
    gj.step_game(GamePad(btn, st[0], st[1]))
    print(f"  {name:20s} -> +1f act={sj.action:08x} fv={sj.fvel:.2f} vy={sj.vel[1]:.1f} yaw={sj.yaw}")

# 3) Check exact min fv0 at yaw=-8192 to LAND on (-1205..-1400, -1116, 4600..5200)!
print("\n=== Exact min fv0 at yaw=-8192 to LAND on target platform (REAL st164) ===")
for fv0 in (58.0, 60.0, 62.0, 63.0, 64.0, 65.0, 66.0):
    best = None
    for s1 in ((-128, -40), (-128, 0), (-128, 40), (-128, 80), (-128, 128)):
        for r_b in range(16, 30, 2):
            for s2 in ((128, 128), (64, 128), (0, 128), (-64, 128)):
                jp_gen.copy_to(st164, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                for k in range(r_b): gj.step_game(GamePad(0x8000, s1[0], s1[1]))
                k_cur = r_b
                while sj.fvel >= 27.9 and k_cur < 44:
                    gj.step_game(GamePad(0x8000, s2[0], s2[1]))
                    k_cur += 1
                if sj.fvel >= 27.9 or sj.pos[1] < -1115.0: continue
                gj.step_game(GamePad(0xc000, -128, 128))
                if sj.action != 0x018008ac: continue
                st_jk = jp_gen.copy(gj)
                for s3 in ((-128, 128), (-128, 80), (-128, 40), (-128, 0)):
                    jp_gen.copy_to(st_jk, gj); sj.refresh_base()
                    for k2 in range(1, 25):
                        gj.step_game(GamePad(0xc000, s3[0], s3[1]))
                        if sj.pos[1] <= -1115.5:
                            landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1190.0)
                            cand = (1 if landed else 0, -sj.pos[0], round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), k_cur+k2, s1, r_b, s2, s3)
                            if best is None or cand > best: best = cand
                            break
    print(f"  fv0={fv0:4.1f} -> {best}")
