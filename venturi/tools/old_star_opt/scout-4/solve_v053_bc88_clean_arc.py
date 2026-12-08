import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def stick_for_yaw(desired_yaw, cam_yaw):
    # SM64: intendedYaw = atan2s(-stick_y, stick_x) + cam_yaw
    rel = (desired_yaw - cam_yaw) * math.pi / 32768.0
    sx = int(round(127 * math.sin(rel)))
    sy = int(round(-127 * math.cos(rel)))
    return max(-128, min(127, sx)), max(-128, min(127, sy))

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
TGT = 1170
us_snap = {}
for i in range(US_L22A1 + TGT + 1):
    gu.step_game(pus[i])
    r = i - US_L22A1
    if r in (1112, 1136, 1170):
        us_snap[r] = (su.pos, su.yaw, su.fvel, su.action,
                      ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 1070):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

# Scan clean world-yaw steering: hold east_yaw for k_east frames at r=1081..1081+k_east, then turn north (yaw=0..1500), jump at rj!
hits = []
for east_yaw in [13000, 15000, 16384]:
    for k_east in range(1, 6):
        for north_yaw in [-1000, 0, 700, 1500, 2500]:
            for rj in range(1087, 1094):
                jp_gen.copy_to(st1070, g); sj.refresh_base()
                got_bc = False; r_got = None
                pads_seg = []
                for r in range(1070, 1116):
                    o = base_l22[r]
                    b = o.button & ~0x8000
                    if rj <= r <= rj + 4: b |= 0x8000
                    elif r >= 1111 and (o.button & 0x8000): b |= 0x8000
                    cam_yaw = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
                    # Actually gMarioStates.area->camera->yaw is in MarioState+0x94? Use lakitu or check!
                    # Let's read MarioState->area->camera yaw OR just use cam_yaw from US stick relation:
                    # Wait: gLakituState+0x5c is s16 yaw! Let's use it directly!
                    if 1081 <= r < 1081 + k_east:
                        sx, sy = stick_for_yaw(east_yaw, cam_yaw)
                    elif 1081 + k_east <= r <= rj + 4:
                        sx, sy = stick_for_yaw(north_yaw, cam_yaw)
                    else:
                        sx, sy = o.stick_x, o.stick_y
                    pads_seg.append([b, sx, sy])
                    g.step_game(GamePad(b, sx, sy))
                    if not got_bc and sj.coins >= c1069 + 5:
                        got_bc = True; r_got = r
                    if r == 1112:
                        p1112 = sj.pos; y1112 = sj.yaw; fv1112 = sj.fvel; a1112 = sj.action
                if got_bc:
                    up = us_snap[1112][0]
                    d1112 = math.hypot(p1112[0]-up[0], p1112[2]-up[2])
                    hits.append((d1112, east_yaw, k_east, north_yaw, rj, r_got, tuple(round(v,1) for v in p1112), y1112, round(fv1112,1), hex(a1112), pads_seg))
hits.sort(key=lambda x: x[0])
print(f"Found {len(hits)} northbound BC grabs! Top 10 closest to US[1112] (6604.6, 0, -1587.4):")
for h in hits[:10]:
    print(" ", h[:10])
