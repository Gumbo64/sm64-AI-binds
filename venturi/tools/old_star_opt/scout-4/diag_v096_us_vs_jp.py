import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sr = json.load(open(f"{ROOT}/tools/jp_port/sync_report.json"))
vlist = sr["per_visit_audit"]
for v in vlist:
    if v.get("visit_idx") in (96, 103, 104) or v.get("idx") in (96, 103, 104) or v.get("name", "").startswith(("V096", "V103", "V104")):
        print(v)
v96_sr = next(v for v in vlist if v.get("visit_idx") == 96 or v.get("idx") == 96 or v.get("name", "").startswith("V096"))
us_start = v96_sr.get("us_enter", v96_sr.get("us_start", v96_sr.get("us_hub_start")))
us_end = v96_sr.get("us_exit", v96_sr.get("us_end"))
if us_start is None: print("v96_sr keys:", v96_sr); sys.exit(1)

_, p95 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)

# Find exact L15A1 entry frame on JP (from v096_opt) and on US (from sync_report / US_M64)!
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
jp_l15 = None
for i, pd in enumerate(p96_opt):
    gj.step_game(pd)
    if i >= len(p95) and jp_l15 is None and sj.level == 15 and sj.area == 1:
        jp_l15 = i
        jp_gt0 = ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value
        jp_rng0 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        print(f"\nJP V096 L15A1 entry: f={jp_l15} (hub={jp_l15-len(p95)}f) gt={jp_gt0} rng=0x{jp_rng0:04x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        break

# Find US V096 entry & duration!
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
us_l15 = None; us_exit = None
for i in range(us_end + 10):
    gu.step_game(pus[i])
    if i >= us_start and us_l15 is None and su.level == 15 and su.area == 1:
        us_l15 = i
        us_gt0 = ctypes.c_uint32.from_address(su.base + jp_core.US["gGlobalTimer"]).value
        us_rng0 = ctypes.c_uint16.from_address(su.base + jp_core.US["gRandomSeed16"]).value
        print(f"US V096 L15A1 entry: f={us_l15} (hub={us_l15-us_start}f) gt={us_gt0} rng=0x{us_rng0:04x} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f})")
    if us_l15 is not None and us_exit is None and su.level == 6:
        us_exit = i
        print(f"US V096 L6A2 exit: f={us_exit} (course_dur={us_exit-us_l15}f, total_dur={us_exit-us_start}f)")

# Compare US vs JP verbatim replay of pus[us_l15 : us_exit + 5] starting from jp_l15!
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(jp_l15 + 1): gj2.step_game(p96_opt[i])
gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(us_l15 + 1): gu2.step_game(pus[i])

print(f"\nVerbatim pus[us_l15+1 : us_exit+20] replay on JP vs US (gt_diff = {jp_gt0 - us_gt0}):")
first_div = None
for r in range(1, (us_exit - us_l15) + 25):
    pd = pus[us_l15 + r] if us_l15 + r < len(pus) else GamePad(0, 0, 0)
    gj2.step_game(pd); gu2.step_game(pd)
    dp = math.dist(sj2.pos, su2.pos)
    if (dp > 0.1 or sj2.action != su2.action) and first_div is None:
        first_div = r
    if (first_div is not None and r < first_div + 25) or r % 50 == 0 or sj2.level != 15 or su2.level != 15:
        print(f"  r={r:3d}: dp={dp:7.2f} JP=({sj2.pos[0]:7.1f},{sj2.pos[1]:7.1f},{sj2.pos[2]:7.1f}) a=0x{sj2.action:x} st={sj2.stars} L{sj2.level} | US=({su2.pos[0]:7.1f},{su2.pos[1]:7.1f},{su2.pos[2]:7.1f}) a=0x{su2.action:x} st={su2.stars} L{su2.level}")
        if sj2.level == 6 and su2.level == 6: break
