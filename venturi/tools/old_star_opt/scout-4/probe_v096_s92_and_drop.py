import os, sys, math, ctypes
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
st_entry = jp_gen.copy(g)

# 1. Track slot 92 (bhv 0x7f5b90) & slot 91 & slot 104 over k=0..500!
print("=== Tracking moving platforms slot 91, 92, 104, 103, 51 ===")
for k in range(520):
    g.step_game(jp_pads[143102 + k])
    if k % 40 == 0:
        objs = {o["slot"]: o["pos"] for o in jp_core.scan_jp_objects(sj) if o["slot"] in (91, 92, 104, 103, 51, 45)}
        s = " ".join(f"s{sl}=({p[0]:.0f},{p[1]:.0f},{p[2]:.0f})" for sl, p in sorted(objs.items()))
        print(f"  k={k:3d}: {s}")

# 2. Check REAL-GAMEPAD direct jump from k=130..135 (turn toward -7500 -> JUMP/DJ/TJ+DIVE from (440,-1116,3850))
# straight to (-400..-700, -2959, 6300..6750)!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

jp_gen.copy_to(st_entry, g); sj.refresh_base()
for k in range(134): g.step_game(us_pads[116447 + k])
st134 = jp_gen.copy(g)

# Remember from diag_free_dj.py: from k=130 holding (-114,-56) gave free-DJ -> DJL at (422,-1116,3895)!
# Now let's do the EXACT same thing aiming toward (-550, -2959, 6500):
# From (440, 3850) to (-550, 6500): dx = -990, dz = +2650 -> atan2(-990, 2650) = -20.5 deg = -3730!
# Wait: from (866, 3458) (k=125!) to (-550, 6500): dx = -1416, dz = +3042 -> atan2(-1416, 3042) = -25 deg = -4550!!
print("\n=== Test 2: REAL-GAMEPAD direct jump from k=123..131 straight to (-400..-700, -2959, 6300..6750)! ===")
jp_gen.copy_to(st_entry, g); sj.refresh_base()
sts = {}
for k in range(135):
    if k >= 122: sts[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

hits = []
for k0 in (124, 125, 126, 127, 128, 129, 130):
    for ys in (-3500, -4500, -5500, -6500, -7500):
        # Walk/turn until close to z=3800..3880 (avoiding z=3929 wall), then JUMP -> Frame-1 DIVE (or DOUBLE_JUMP -> DIVE, or LONG_JUMP)!
        jp_gen.copy_to(sts[k0], g); sj.refresh_base()
        seq = []
        for t in range(14):
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
            px, py, pz = sj.pos
            if abs(py - (-1116.0)) > 1.0: break
            if pz >= 3720 and pz <= 3890 and sj.action in (0x04000440, 0x04000471):
                st_l = jp_gen.copy(g)
                # Try JUMP+Frame1 DIVE (or DJ+Frame1 DIVE!)
                for mode in ("J_DIVE", "DJ_KICK"):
                    jp_gen.copy_to(st_l, g); sj.refresh_base()
                    seq2 = list(seq)
                    sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                    g.step_game(GamePad(0x8000, sx, sy)); seq2.append(GamePad(0x8000, sx, sy))
                    if mode == "J_DIVE":
                        g.step_game(GamePad(0xc000, sx, sy)); seq2.append(GamePad(0xc000, sx, sy))
                    for f in range(85):
                        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                        btn = 0x8000
                        if mode == "DJ_KICK" and f == 45: btn = 0xc000
                        g.step_game(GamePad(btn, sx, sy)); seq2.append(GamePad(btn, sx, sy))
                        pos = sj.pos
                        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                        if -950 <= pos[0] <= -350 and 6250 <= pos[2] <= 6850 and fh > -3100 and pos[1] <= fh + 20:
                            hits.append((k0+len(seq2), mode, k0, ys, t, (round(px,0), round(pz,0)), (round(pos[0],0), round(pos[1],0), round(pos[2],0)), round(fh,0), hex(sj.action)))
                            break
                        if pos[1] < -3200 or sj.action == 0x10208b0: break
hits.sort()
print(f"Direct hits to Maze Floor (-400..-950, -2959, 6250..6850): {len(hits)}")
for h in hits[:8]:
    print(" ", h)
