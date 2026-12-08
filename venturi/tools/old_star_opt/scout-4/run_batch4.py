import os, sys, json, time, shutil
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-4")
import jp_core
from sm64_binds import SM64GameGenerator
from run_batch3 import run_targeted
from subzero_sweep_driver import load_ledger, JP_ROM

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"

# Check exact V100 chain file and V049/V050 end states
gen = SM64GameGenerator.from_file(JP_ROM)
specs = [
    # 1. V048 LLL:S3 Round 2 (seeded from our -8f 562f!)
    {
        "vi": 48, "slug": "lll_s3_puzzle",
        "seed_m64": f"{ROOT}/runs/old_star_opt/scout-4/subzero_bank/v048_lll_s3_puzzle_fast.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v047.m64",
        "us_dur": 560, "speed_from": 90555, "speed_to": 91115,
        "end_l": 6, "end_a": 3, "end_st": 52, "minutes": 2.0,
        "allow_gt_phased": True,
    },
    # 2. V049 LLL:S6
    {
        "vi": 49, "slug": "lll_s6_volcano",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v049.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v048.m64",
        "us_dur": 886, "speed_from": 91270, "speed_to": 92011,
        "end_l": 6, "end_a": 3, "end_st": 53, "minutes": 1.5,
        "allow_gt_phased": True,
    },
    # 3. V050 LLL:S4
    {
        "vi": 50, "slug": "lll_s4_log",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v050.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v049.m64",
        "us_dur": 614, "speed_from": 92160, "speed_to": 92626,
        "end_l": 6, "end_a": 3, "end_st": 54, "minutes": 1.5,
        "allow_gt_phased": True,
    },
]

# Also check if chain/v100.m64 exists and add V100 TTC:S3!
p99 = f"{ROOT}/tools/jp_port/chain/v099.m64"
p100 = f"{ROOT}/tools/jp_port/chain/v100.m64"
if os.path.exists(p99) and os.path.exists(p100):
    _, a99 = jp_core.load_m64(p99)
    _, a100 = jp_core.load_m64(p100)
    if len(a100) > len(a99):
        g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
        for p in a100: g.step_game(p)
        specs.append({
            "vi": 100, "slug": "ttc_s3_hand",
            "seed_m64": p100, "prev_m64": p99,
            "us_dur": len(a100) - len(a99) - 1,
            "speed_from": len(a99) + 150, "speed_to": len(a100),
            "end_l": s.level, "end_a": s.area, "end_st": s.stars,
            "minutes": 1.5,
        })

for sp in specs:
    run_targeted(sp)

print("\n=== BATCH 4 COMPLETE ===")
print(json.dumps(load_ledger(), indent=2))
