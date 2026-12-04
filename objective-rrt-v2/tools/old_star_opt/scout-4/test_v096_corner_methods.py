import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 125): gj.step_game(pus[116446 + r])
st124 = jp_gen.copy(gj)

# 1) Map EXACT (x0, z0) capture zone for Rollout @ yaw=-8192 using real r0=129 r=137 ACT_DIVE_SLIDE state!
for r in range(125, 138):
    pad = pus[116446 + r]
    if r >= 129: pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
st137_ds = jp_gen.copy(gj)
print(f"Real st137_ds: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

print("\n=== 1) Exact (x0, z0) capture map for Rollout @ yaw=-8192 -> pinned at (357,-1116,3929) ===")
for z0 in range(3500, 3820, 40):
    row = []
    for x0 in range(560, 880, 40):
        jp_gen.copy_to(st137_ds, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
        ctypes.c_float.from_address(mb + 0x44).value = float(z0)
        gj.step_game(GamePad(0xc000, -128, -128))
        ok = "."
        for k in range(2, 20):
            gj.step_game(GamePad(0xc000, -128, -128))
            if sj.action == 0x0c000232:
                if abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0 and sj.fvel > 45.0:
                    ok = f"{sj.fvel:4.1f}"
                else:
                    ok = f"x{int(sj.pos[0]):3d}"
                break
            if sj.pos[1] < -1150:
                ok = "FALL"
                break
        row.append(f"{ok:>4s}")
    print(f"  z0={z0}: x=[560..840] -> {' '.join(row)}")

# 2) Method 3: ZERO-ROLLOUT! From r=124 (fv=45.28!), turn to yaw=-8192 and do ACT_JUMP + ACT_JUMP_KICK hops!
print("\n=== 2) Zero-Rollout: turn to yaw=-8192, then Jump-Kick hops into (357,-1116,3929)! ===")
# Wait: at r=124..127 Mario is in ACT_JUMP_LAND (yaw=-1022, fv=45.28). Can we cancel ACT_JUMP_LAND or turn during it?
# Let's test turning starting at r_turn in [125..129] with stick=(-128,-128), then pressing A on r_j, then A+B next frame!
for r_turn in (125, 126, 127, 128, 129):
    jp_gen.copy_to(st124, gj); sj.refresh_base()
    for r in range(125, 136):
        pad = pus[116446 + r] if r < r_turn else GamePad(0, -128, -128)
        gj.step_game(pad)
        if r in (128, 130, 131, 132, 133):
            pass
    # Find first frame where yaw == -8192
    jp_gen.copy_to(st124, gj); sj.refresh_base()
    r8192 = None
    for r in range(125, 136):
        pad = pus[116446 + r] if r < r_turn else GamePad(0, -128, -128)
        gj.step_game(pad)
        if sj.yaw == -8192 and r8192 is None:
            r8192 = (r, round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,2), f"{sj.action:x}")
    print(f"  r_turn={r_turn}: first yaw=-8192 -> {r8192}")

# 3) Test Method 2: Real ACT_DIVE from r=128..134 (when yaw=-8192 or turning) -> see where ACT_DIVE_SLIDE lands!
print("\n=== 3) Real ACT_DIVE from r_turn=125..129 at r_dive=131..136 -> where does ACT_DIVE_SLIDE land? ===")
for r_turn in (125, 128, 129):
    for r_dive in range(131, 137):
        jp_gen.copy_to(st124, gj); sj.refresh_base()
        for r in range(125, r_dive):
            pad = pus[116446 + r] if r < r_turn else GamePad(0, -128, -128)
            gj.step_game(pad)
        if sj.action == 0x100342: continue
        # Dive!
        gj.step_game(GamePad(0x4000, -128, -128))
        ds = None
        for k in range(1, 18):
            if sj.action == 0x00880456:
                ds = (r_dive + k - 1, round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,2), sj.yaw)
                break
            gj.step_game(GamePad(0, -128, -128))
        print(f"  r_turn={r_turn} r_dive={r_dive}: ACT_DIVE_SLIDE -> {ds}")
