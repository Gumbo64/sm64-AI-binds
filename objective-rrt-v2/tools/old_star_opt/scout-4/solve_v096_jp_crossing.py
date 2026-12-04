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
sts = {}
for r in range(1, 140):
    gj.step_game(pus[116446 + r])
    if 116 <= r <= 138: sts[r] = jp_gen.copy(gj)

# US exact air-steering + air-brake + jump-kick sequence from r=165..215!
us_dj_seq = [pus[116446 + r] for r in range(165, 215)]

# 1) Quick pure test: from x0=400, 420, 450, 480, fv=45/48, ACT_JUMP_LAND (0x4000471) + us_dj_seq!
print("=== Pure test: DJ with EXACT US air-brake + Jump-Kick (us_dj_seq) ===")
for x0, z0, fv0 in [(357, 3929, 48), (400, 3900, 48), (430, 3880, 48), (460, 3860, 48), (460, 3860, 44), (420, 3890, 42)]:
    jp_gen.copy_to(sts[124], gj); sj.refresh_base()
    gj.step_game(GamePad(0, 0, 0))
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
    ctypes.c_float.from_address(mb + 0x40).value = -1116.0
    ctypes.c_float.from_address(mb + 0x44).value = float(z0)
    ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
    ctypes.c_int16.from_address(mb + 0x2e).value = -10788
    ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471
    land = None; min_d = 1e9
    for k, pd in enumerate(us_dj_seq):
        gj.step_game(pd)
        if k > 20:
            d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
            if d < min_d: min_d = d; bp = (k, tuple(round(v,1) for v in sj.pos), hex(sj.action))
            if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
                land = (k, tuple(round(v,1) for v in sj.pos), round(sj.fvel,1), hex(sj.action)); break
    print(f"  x0={x0} z0={z0} fv0={fv0}: min_d={min_d:6.1f}@{bp} LAND={land}")

# 2) REAL ZERO-RAM-EDIT scan from sts[118..136]:
#    US r=124..137 is on flat y=-1116 with fv=45.3!
#    How do you reach (420..360, -1116, 3880..3929) in ACT_JUMP_LAND (0x4000471) with fv>=44 WITHOUT hitting the wall?!
#    -> Dive (0x4000) -> Rollout (0x8000, fv=48!) -> land (ACT_FORWARD_ROLLOUT_LAND) -> Jump-Kick hop (A+B, fv=48!) -> land (ACT_JUMP_LAND, fv=46..48!!) -> us_dj_seq!!
#    OR just Jump1 (1f A from fv=45 at r=124!) -> land (ACT_JUMP_LAND, fv=45!) -> us_dj_seq!!
print("\n=== REAL ZERO-RAM-EDIT scan: Dive-Rollout -> JK -> us_dj_seq AND Jump1 -> us_dj_seq ===")
hits = []
for r_s in range(118, 138):
    for sx, sy in ((-127, -75), (-127, -65), (-127, -55), (-127, -85), (-127, -95), (-115, -100)):
        # Method 1: Dive (B) -> Rollout (A) -> land -> immediately press A+B (JK) or A (Jump) -> land -> us_dj_seq!
        # Wait: after Rollout lands (0x0c000232), pressing A+B does Jump-Kick (0x018008ac) which lands in ACT_JUMP_LAND (0x04000471) with fv=48!!
        for w in range(0, 6):
            for mode in ("DR_JK", "DR_J1", "J1_ONLY"):
                jp_gen.copy_to(sts[r_s], gj); sj.refresh_base()
                phase = 0; seq_pre = []; dj_started = False; dj_idx = 0; t0 = 0
                for k in range(115):
                    if not dj_started:
                        if mode == "J1_ONLY":
                            if k < w: pd = GamePad(0, sx, sy)
                            elif k == w: pd = GamePad(0x8000, sx, sy); t0 = k
                            else: pd = GamePad(0, sx, sy)
                            if k >= w + 6 and -1120 <= sj.pos[1] <= -1110 and sj.action == 0x04000471:
                                dj_started = True; launch_r = r_s + k; l_pos = sj.pos; l_fv = sj.fvel
                        else:
                            if k < w: pd = GamePad(0, sx, sy)
                            elif k == w: pd = GamePad(0x4000, sx, sy)
                            elif k == w + 1: pd = GamePad(0x8000, sx, sy)
                            elif phase == 0:
                                pd = GamePad(0, sx, sy)
                                if k >= w + 6 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                                    phase = 1; t0 = k
                                    pd = GamePad(0xC000 if mode == "DR_JK" else 0x8000, sx, sy)
                            elif phase == 1:
                                pd = GamePad(0, sx, sy)
                                if k >= t0 + 5 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                                    dj_started = True; launch_r = r_s + k; l_pos = sj.pos; l_fv = sj.fvel
                    if dj_started:
                        pd = us_dj_seq[dj_idx] if dj_idx < len(us_dj_seq) else GamePad(0, -126, -67)
                        dj_idx += 1
                    gj.step_game(pd)
                    if dj_started and dj_idx > 25:
                        if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
                            hits.append((r_s + k, mode, r_s, w, sx, sy, launch_r, round(l_fv,1), tuple(round(v,1) for v in l_pos), tuple(round(v,1) for v in sj.pos)))
                            break

hits.sort(key=lambda x: x[0])
print(f"FOUND {len(hits)} REAL ZERO-RAM-EDIT JP GAP CROSSINGS!! Top 12 FASTEST:")
for h in hits[:12]:
    print(f"  r_land={h[0]:3d} (US 211 -> {h[0]-211:+d}f!!) {h[1]:7s} r_s={h[2]} w={h[3]} ({h[4]},{h[5]}) launch@r={h[6]} fv={h[7]} from={h[8]} -> land={h[9]}")
