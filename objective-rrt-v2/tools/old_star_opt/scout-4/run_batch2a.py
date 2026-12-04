import os, sys, json, time, shutil
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-4")
import jp_core
from sm64_binds import SM64GameGenerator
from subzero_sweep_driver import run_visit, load_ledger

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"

# Auto-detect exact end state (end_l, end_a, end_st) for each chain visit before running!
CANDS = [
    (31, 30, "ddd_s2_chests", 1204, 150),
    (32, 31, "ddd_s4_rings",  1392, 150),
    (33, 32, "ddd_s6_caps",   1505, 150),
    (34, 33, "ddd_s1_sub",    1295, 150),
    (35, 34, "ddd_s5_manta",   871, 150),
    (98, 97, "rr_s3_maze",     992, 150),
    (106, 105, "wmotr_s1_reds", 1496, 150),
]

gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64")
specs = []
for vi, pvi, slug, us_dur, from_off in CANDS:
    seed_m64 = f"{ROOT}/tools/jp_port/chain/v{vi:03d}.m64"
    prev_m64 = f"{ROOT}/tools/jp_port/chain/v{pvi:03d}.m64"
    _, pads = jp_core.load_m64(seed_m64)
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    for p in pads: g.step_game(p)
    print(f"Prepared V{vi:03d} {slug}: len={len(pads)} end=L{s.level}A{s.area} st={s.stars} act={s.action:08x}", flush=True)
    specs.append({
        "vi": vi, "slug": slug,
        "seed_m64": seed_m64, "prev_m64": prev_m64,
        "us_dur": us_dur, "orig_best_dur": us_dur,
        "from_off": from_off,
        "end_l": s.level, "end_a": s.area, "end_st": s.stars,
    })

for sp in specs:
    run_visit(sp, minutes=1.5)

print("\n=== BATCH 2A COMPLETE ===")
print(json.dumps(load_ledger(), indent=2))
