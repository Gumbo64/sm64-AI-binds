import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
us_tr = {}
for rel in range(300):
    gu.step_game(pus[US_L22A1 + rel])
    if 260 <= rel <= 295:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(264): g.step_game(pus[US_L22A1 + rel])
st264 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Start turning left 1..3 frames earlier (at rel=267..269!) so we reach yaw ~ -15185 by rel=277..278,
# jump at rel=277..279 -> land on y=307 at rel=284..285 with fv >= 62.0 AND coins == 5!!
hits = []
for turn_start in (267, 268, 269):
    for jrel in (277, 278, 279):
        for target_jyaw in (-17233, -15185, -13137, -14500, -16000):
            jp_gen.copy_to(st264, g); sj.refresh_base()
            for rel in range(264, 286):
                orig = pus[US_L22A1 + rel]
                cam_b = orig.button & ~0x8000
                btn = cam_b | (0x8000 if jrel <= rel < jrel + 5 else 0)
                if turn_start <= rel < jrel:
                    # Turn toward target_jyaw at max rate (+2048/f)!
                    sx, sy = stick_for_yaw(target_jyaw, sj.lakitu_yaw)
                elif rel >= jrel:
                    # Hold target_jyaw (forward) in air, then turn toward US[285..286]
                    sx, sy = stick_for_yaw(target_jyaw, sj.lakitu_yaw)
                else:
                    sx, sy = orig.stick_x, orig.stick_y
                g.step_game(GamePad(btn, sx, sy))
            if sj.fvel >= 61.0 and sj.pos[1] >= 300.0 and sj.coins >= 5:
                up, ufv, uy, _, _ = us_tr[285]
                d = math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2])
                dy = abs(((sj.yaw - uy + 32768) % 65536) - 32768)
                hits.append((d, dy, round(sj.fvel, 2), turn_start, jrel, target_jyaw, sj.coins, tuple(round(v,1) for v in sj.pos), sj.yaw))

hits.sort()
print(f"Found {len(hits)} FULL-SPEED (fv>=61.0, c=5) +0f wall clears at rel=285! Top 15:")
for h in hits[:15]:
    print(" ", h)
