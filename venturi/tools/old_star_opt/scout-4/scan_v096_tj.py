import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 136):
    gj.step_game(pus[116446 + r])
    if r == 117: st117 = jp_gen.copy(gj)
    if r == 124: st124 = jp_gen.copy(gj)

# Wait: what is the floor at y=-1116 around (922, 3105) -> (357, 3929)?
# In US, Mario stayed at y=-1116 from r=117 (921, 2966) -> r=128 (860, 3543) -> r=135 (737, 3760) -> r=137 (705, 3779) -> r=143 (462, 3929) -> r=147 (357, 3929)!
# Let's check a Jump1 -> DoubleJump -> TripleJump starting from st117 (at r=117, pos=(921,-1116,2966), fv=49.8!) OR st124!
# First check what actions happen on a simple 1-frame A taps at r=125 (Jump1), land -> 1-frame A tap (DoubleJump), land -> hold A (TRIPLE JUMP!)
# AND steer smoothly from (922, 3287) -> (737, 3760) -> (357, 3929) -> (-1205, 4619)!
print("Testing smooth-steered Jump1 -> DoubleJump -> TripleJump -> Kick from st124:")
best = (1e9, None)
for j1_w in range(0, 12):
    for j1_h in (1, 3):
        for j2_h in (1, 3):
            for s1 in ((-50, -127), (-80, -127), (-100, -127), (-127, -110)):
                for s2 in ((-127, -85), (-127, -70), (-127, -55)):
                    jp_gen.copy_to(st124, gj); sj.refresh_base()
                    stage = 0; t_start = 0; tj_k = None; tj_act = 0; tj_pos = None
                    for k in range(130):
                        if stage == 0:
                            pd = GamePad(0, s1[0], s1[1])
                            if k == j1_w:
                                pd = GamePad(0x8000, s1[0], s1[1]); stage = 1; t_start = k
                        elif stage == 1:
                            b = 0x8000 if k < t_start + j1_h else 0
                            pd = GamePad(b, s1[0], s1[1])
                            if k >= t_start + j1_h + 4 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                                stage = 2; t_start = k
                                pd = GamePad(0x8000, s2[0], s2[1])
                        elif stage == 2:
                            b = 0x8000 if k < t_start + j2_h else 0
                            pd = GamePad(b, s2[0], s2[1])
                            if k >= t_start + j2_h + 5 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                                stage = 3; tj_k = k
                                pd = GamePad(0x8000, -126, -67)
                        else:
                            if k == tj_k + 33: pd = GamePad(0xC000, -126, -67)
                            elif k < tj_k + 33: pd = GamePad(0x8000, -126, -67)
                            else: pd = GamePad(0, -126, -67)
                        gj.step_game(pd)
                        if stage == 3 and k == tj_k + 1:
                            tj_act = sj.action; tj_pos = sj.pos; tj_fv = sj.fvel
                        if stage == 3 and k > tj_k + 15:
                            d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                            if d < best[0]:
                                best = (d, (j1_w, j1_h, j2_h, s1, s2, 124 + tj_k, hex(tj_act), tuple(round(v,1) for v in tj_pos), round(tj_fv,1), 124 + k, tuple(round(v,1) for v in sj.pos), hex(sj.action)))
                            if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
                                print(f"  *** LANDED ON TARGET!! r={124+k} ({124+k-211:+d}f!!) tj@r={124+tj_k} act=0x{tj_act:x} fv={tj_fv:.1f} land=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) params={(j1_w,j1_h,j2_h,s1,s2)} ***")
                                break
print(f"\nBest TJ approach: d={best[0]:.1f} info={best[1]}")
