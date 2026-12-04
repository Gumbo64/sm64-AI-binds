import inspect
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator

def load_bhv_map():
    bhv_map = {}
    p = os.path.join(OBRRT, "core/src/layout/jp.rs")
    txt = open(p).read()
    for m in re.finditer(r'(0x[0-9a-fA-F_]+)\s*,\s*"(bhv\w+)"', txt):
        val = int(m.group(1).replace("_", ""), 16)
        bhv_map[val] = m.group(2)
    for m in re.finditer(r'"(bhv\w+)"\s*,\s*(0x[0-9a-fA-F_]+)', txt):
        val = int(m.group(2).replace("_", ""), 16)
        bhv_map[val] = m.group(1)
    print(f"Loaded {len(bhv_map)} bhv entries from jp.rs")
    return bhv_map

def main():
    bhv_map = load_bhv_map()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

    targets = [
        ("v3_thi_s3_start", "runs/jp120_cleanup/v3_step_01_thi_s3_koopa/course_start.m64"),
        ("v2_thi_s3_start", "runs/jp120_cleanup/v2_step_02_thi_s3_koopa/course_start.m64"),
        ("v3_wdw_s3_start", "runs/jp120_cleanup/v3_step_03_wdw_s3/course_start.m64"),
        ("v3_wdw_s5_start", "runs/jp120_cleanup/v3_step_04_wdw_s5/course_start.m64"),
        ("v3_sl_s5_seed", "runs/jp120_cleanup/v3_step_06_sl_s5/seed_idle.m64"),
        ("chain_v080_pre_sl", "tools/jp_port/chain/v080.m64"),
        ("chain_v081_post_sl", "tools/jp_port/chain/v081.m64"),
    ]
    for name, rel in targets:
        path = os.path.join(OBRRT, rel)
        g = jp_gen.create_game()
        _, pads = C.load_m64(path)
        for p in pads:
            g.step_game(p)
        st = C.FastState(g, C.JP)
        print(f"\n=== {name} ({len(pads)}f) ===")
        print(
            f"  lvl={st.level} area={st.area} act={st.act} stars={st.stars} "
            f"coins={st.coins} red={st.red_coins} pos={[round(x, 1) for x in st.pos]} "
            f"action={hex(st.action)} sf={hex(st.save_flags)}"
        )
        for c_idx, cname in [(10, "SL"), (11, "WDW"), (13, "THI")]:
            b = C.read_u16(st.base, C.JP["gSaveBuffer"] + 0x0C + (c_idx - 1)) & 0xFF
            print(f"  {cname}(c={c_idx}) stars=0x{b:02x}")
        # Scan gObjectPool directly (240 slots, stride 0x260)
        pool = C.JP["gObjectPool"]
        found = 0
        for i in range(240):
            base = pool + i * 0x260
            active = C.read_i16(st.base, base + 0x74)
            if active == 0:
                continue
            found += 1
            bhv = C.read_u32(st.base, base + 0x20C)
            bname = bhv_map.get(bhv, hex(bhv))
            if any(
                k in bname
                for k in [
                    "Koopa",
                    "Cannon",
                    "Bobomb",
                    "HiddenStar",
                    "RedCoin",
                    "Exclamation",
                    "WaterLevel",
                    "Moneybag",
                    "Star",
                    "Pushable",
                    "PurpleSwitch",
                ]
            ):
                act = C.read_i32(st.base, base + 0x14C)
                bp = C.read_u32(st.base, base + 0x144)
                px = C.read_f32(st.base, base + 0xA0)
                py = C.read_f32(st.base, base + 0xA4)
                pz = C.read_f32(st.base, base + 0xA8)
                print(f"    [{i:3d}] {bname:30s} act={act} bp=0x{bp:08x} pos={[round(px,1), round(py,1), round(pz,1)]}")
        print(f"  (total active objs: {found})")

if __name__ == "__main__":
    main()
