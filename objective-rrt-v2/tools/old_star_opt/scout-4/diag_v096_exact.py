import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p95 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)

# Exact JP L15A1 entry
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i, pd in enumerate(p96_opt):
    gj.step_game(pd)
    if i >= len(p95) and sj.level == 15 and sj.area == 1:
        jp_l15 = i; st_jp = jp_gen.copy(gj)
        jp_gt0 = ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value
        jp_rng0 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        print(f"JP L15A1 first frame: f={jp_l15} (hub={jp_l15-len(p95)}f) gt={jp_gt0} rng=0x{jp_rng0:04x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        break

# Exact US L15A1 entry (scan from 116400..116500!)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
us_l15 = None
for i in range(116500):
    gu.step_game(pus[i])
    if i >= 116390 and us_l15 is None and su.level == 15 and su.area == 1:
        us_l15 = i; st_us = us_gen.copy(gu)
        us_gt0 = ctypes.c_uint32.from_address(su.base + jp_core.US["gGlobalTimer"]).value
        us_rng0 = ctypes.c_uint16.from_address(su.base + jp_core.US["gRandomSeed16"]).value
        print(f"US L15A1 first frame: f={us_l15} gt={us_gt0} rng=0x{us_rng0:04x} act=0x{su.action:x} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f})")
        break

# Aligned comparison!
us_traj = []
first_div = None
us_ex = None
for r in range(1, 500):
    pd = pus[us_l15 + r]
    gu.step_game(pd); gj.step_game(pd)
    us_traj.append((su.pos, su.yaw, su.fvel, su.action, su.stars, su.level))
    dp = math.dist(sj.pos, su.pos)
    if (dp > 0.05 or sj.action != su.action) and first_div is None:
        first_div = r
    if (first_div is not None and r < first_div + 25) or r % 60 == 0 or (su.stars == 108 and us_ex is None and su.level == 15 and r < 330):
        print(f"  r={r:3d}: dp={dp:7.2f} JP=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) a=0x{sj.action:x} st={sj.stars} L{sj.level} | US=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:7.1f}) a=0x{su.action:x} st={su.stars} L{su.level}")
    if su.level == 6 and us_ex is None:
        us_ex = r
        print(f"  US EXITED L15A1 at r={r} (course_dur={r}f), JP: L{sj.level} st={sj.stars} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        break

# Test RNG & GT sensitivity at aligned L15A1 entry!
print("\nTesting RNG & GT sensitivity at aligned L15A1 entry (us_ex={}):".format(us_ex))
for label, rng_v, gt_add in [
    ("base", jp_rng0, 0),
    ("us_rng", us_rng0, 0),
    ("rng=0x1234", 0x1234, 0),
    ("gt+1", jp_rng0, 1),
    ("gt+2", jp_rng0, 2),
    ("gt+3", jp_rng0, 3),
    ("gt+4", jp_rng0, 4),
    ("gt+10", jp_rng0, 10),
    ("gt+20", jp_rng0, 20),
    ("us_exact_gt", jp_rng0, us_gt0 - jp_gt0),
]:
    jp_gen.copy_to(st_jp, gj); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_v
    ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value = (jp_gt0 + gt_add) & 0xffffffff
    st_r = ex_r = None
    for r in range(1, us_ex + 20):
        gj.step_game(pus[us_l15 + r])
        if first_div and r == first_div: dp_d = math.dist(sj.pos, us_traj[r - 1][0])
        if st_r is None and sj.stars >= 92: st_r = r
        if ex_r is None and sj.level == 6: ex_r = r
    print(f"  {label:14s}: dp@{first_div}={dp_d if first_div else 0:6.2f} star_r={st_r} exit_r={ex_r}")
