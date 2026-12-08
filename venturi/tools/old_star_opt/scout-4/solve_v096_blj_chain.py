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
# Replay US V099 k=0..129 (up to AFTER k=129!)
for k in range(130): g.step_game(us_pads[119044 + k])
st_after129 = jp_gen.copy(g)
print(f"After k=129: pos=({sj.pos[0]:.4f},{sj.pos[1]:.1f},{sj.pos[2]:.4f}) fv={sj.fvel:.2f} yaw={sj.yaw} act=0x{sj.action:x} timer={sj.action_timer}")

# Note: At k=129, Mario is at x=4211.9980, y=-1833.0, z=2191.0, fv=-101.95, act=0x479 (ACT_LONG_JUMP_LAND).
# Let's see what happens for ALL sticks (sx, sy) with Z held (0x2000) on k=130!
# Specifically, we want a pad that puts Mario onto y=-1860 (x >= 4212.0001) STILL in act=0x479,
# AND THEN on k=131 Z+A (0xa000) hops back onto y=-1833 (x < 4212.0) at fv = -152!!
def find_next_blj_hop(st_in, label):
    # First find a Z-only (0x2000) frame that steps onto y=-1860 (or stays on y=-1860) in act=0x479,
    # followed by a Z+A (0xa000) frame that lands on y=-1833 in act=0x479 with fv < prev_fv * 1.3!
    jp_gen.copy_to(st_in, g); sj.refresh_base()
    fv_in = sj.fvel
    # Try 1-frame Z-only (release A) then Z+A, OR 2-frame Z-only then Z+A!
    # Wait: first check if st_in has A currently held or not. Always do at least 1 Z-only frame (0x2000).
    cands_e = []
    for sx1 in range(-120, 128, 12):
        for sy1 in (-127, -60, 0, 60, 127):
            jp_gen.copy_to(st_in, g); sj.refresh_base()
            g.step_game(GamePad(0x2000, sx1, sy1))
            if sj.action == 0x00000479 and abs(sj.pos[1] - (-1860.0)) < 1.0 and 4212.0 <= sj.pos[0] <= 4216.0:
                cands_e.append((abs(sj.pos[0] - 4212.01), sx1, sy1, sj.pos, sj.fvel, jp_gen.copy(g)))
    cands_e.sort(key=lambda x: x[0])
    print(f"  [{label}] found {len(cands_e)} y=-1860 landing frames (best x={cands_e[0][3][0]:.4f} z={cands_e[0][3][2]:.1f} fv={cands_e[0][4]:.2f})" if cands_e else f"  [{label}] 0 y=-1860 frames!")
    for _, sx1, sy1, p1, fv1, st_e in cands_e[:12]:
        for sx2 in (-127, -100, -80, -60, -40, -20, 0):
            for sy2 in (-127, -100, -60, 0, 60, 127):
                jp_gen.copy_to(st_e, g); sj.refresh_base()
                g.step_game(GamePad(0xa000, sx2, sy2))
                if sj.action == 0x00000479 and abs(sj.pos[1] - (-1833.0)) < 1.0 and sj.fvel < fv_in * 1.35:
                    print(f"  >>> [{label}] BLJ HOP SUCCESS!! pad1=(2000,{sx1},{sy1})->({p1[0]:.4f},-1860,{p1[2]:.1f}) pad2=(a000,{sx2},{sy2})->({sj.pos[0]:.4f},-1833,{sj.pos[2]:.1f}) fv={sj.fvel:.2f}!")
                    return [(0x2000, sx1, sy1), (0xa000, sx2, sy2)], jp_gen.copy(g)
    return None, None

# Chain hops from st_after129!
cur_st = st_after129
chain_pads = []
for hop in range(1, 5):
    hp, nxt = find_next_blj_hop(cur_st, f"hop{hop}")
    if hp is None: break
    chain_pads.extend(hp)
    cur_st = nxt

# ALSO test: What if we don't even hop more — what happens if from st_after129 (or cur_st!)
# we wait in ACT_LONG_JUMP_LAND (Z=0, stick=(0,0)!) until ACT_LONG_JUMP_LAND_STOP -> ACT_WALKING,
# AND THEN turn in place while keeping x < 4212.0?!
print("\n=== Test turning in place from cur_st (and st_after129) ===")
for name, st_t in [("after129 (-102)", st_after129), (f"after_{len(chain_pads)//2}_hops", cur_st)]:
    jp_gen.copy_to(st_t, g); sj.refresh_base()
    print(f"\n--- {name}: pos=({sj.pos[0]:.4f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act=0x{sj.action:x} ---")
    # Release Z, stick=(0,0) for 1..6 frames to see transition to ACT_LONG_JUMP_LAND_STOP / ACT_WALKING!
    for f in range(8):
        g.step_game(GamePad(0, 0, 0))
        print(f"  idle f={f}: pos=({sj.pos[0]:.4f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act=0x{sj.action:08x}")
