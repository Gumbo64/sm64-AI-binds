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
for k in range(132):
    if k >= 120: sts[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

# Test 1: Real-gamepad k=123..126 -> DJ -> TJ -> Frame-1 DIVE -> LAND ON BIG HOUSE ROOF (z>=6250, y>=-1950)!
# Notice: from k=123 (pos=(922,-1116,3287), fv=45.3, yaw=-1022, ACT_FREEFALL_LAND!) or k=124 (pos=(871,-1116,3414), fv=44.4):
# Hold A for hold_dj frames with full forward stick (m=127), land in ACT_DOUBLE_JUMP_LAND near z=3850..3900 with fv=38..40,
# then TRIPLE_JUMP -> Frame-1 DIVE (steering slightly west to aim for x=400..550 where roof is lowest: y=-1867)!
print("=== Searching REAL-GAMEPAD landing on Big House Roof (z>=6250, y>=-1950) ===")
roof_hits = []
for k0 in (123, 124, 125):
    for hold_dj in (0, 1, 2, 3, 4, 5):
        for sx_dj in (0, -25, -45, -65):
            for mag_dj in (127, 100, 80):
                jp_gen.copy_to(sts[k0], g); sj.refresh_base()
                seq = []
                # If k0=123, need 1 frame to land in ACT_FREEFALL_LAND? Check!
                if sj.action == 0x0100088c:
                    p = GamePad(0, 0, -127); g.step_game(p); seq.append(p)
                if sj.action != 0x04000471: continue
                # Launch DOUBLE_JUMP!
                p = GamePad(0x8000, sx_dj, -127); g.step_game(p); seq.append(p)
                if sj.action != 0x03000881: continue
                for f in range(30):
                    if sj.action != 0x03000881: break
                    btn = 0x8000 if f < hold_dj else 0
                    sy = -mag_dj
                    p = GamePad(btn, sx_dj, sy); g.step_game(p); seq.append(p)
                if sj.action != 0x04000472: continue
                px, py, pz = sj.pos
                if abs(py - (-1116.0)) > 1.0 or sj.fvel < 20.5: continue
                if pz < 3780 or pz > 3929.5: continue
                # Launch TRIPLE_JUMP -> Frame-1 DIVE (try different slight west steer sx_air to hit x=400..650!)
                st_djl = jp_gen.copy(g)
                for wl in (0, 1):
                    for sx_air in (-20, -40, -60, -80, 0):
                        jp_gen.copy_to(st_djl, g); sj.refresh_base()
                        seq2 = list(seq)
                        for _ in range(wl):
                            p = GamePad(0, 0, -127); g.step_game(p); seq2.append(p)
                        if sj.action != 0x04000472: continue
                        p = GamePad(0x8000, 0, -127); g.step_game(p); seq2.append(p)
                        if sj.action != 0x01000882: continue
                        # Frame 1: Press B -> ACT_DIVE!
                        p = GamePad(0xc000, sx_air, -127); g.step_game(p); seq2.append(p)
                        if sj.action != 0x0188088a: continue
                        for f in range(55):
                            p = GamePad(0x8000, sx_air, -127); g.step_game(p); seq2.append(p)
                            pos = sj.pos
                            fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                            if pos[2] >= 6240 and fh > -2000 and pos[1] <= fh + 10:
                                k_arr = k0 + len(seq2)
                                roof_hits.append((k_arr, pos[0], k0, hold_dj, sx_dj, mag_dj, wl, sx_air, (round(px,1), round(pz,1)), (round(pos[0],1), round(pos[1],1), round(pos[2],1)), round(fh,0), hex(sj.action), round(sj.fvel,1), [(q.button,q.stick_x,q.stick_y) for q in seq2]))
                                if len(roof_hits) <= 8:
                                    print(f"  *** ROOF LAND!! k_arr={k_arr} djl=({px:.0f},{pz:.0f}) land=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) fh={fh:.0f} act=0x{sj.action:x} fv={sj.fvel:.1f} ***")
                                break
                            if pos[1] < -2200 or sj.action == 0x10208b0:
                                break
print(f"Total roof hits: {len(roof_hits)}")
if roof_hits:
    roof_hits.sort(key=lambda r: (r[0], r[1])) # fastest, furthest west!
    print("BEST ROOF HIT:", roof_hits[0][:13])
    # Also check: from the roof hit, how fast can we jump to (-800..-1600, -1935, 6400)?!
    best = roof_hits[0]
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_roof_hit.json", "w") as fp:
        json.dump({"k0": best[2], "k_arr": best[0], "meta": list(best[2:13]), "pads": best[13]}, fp)
