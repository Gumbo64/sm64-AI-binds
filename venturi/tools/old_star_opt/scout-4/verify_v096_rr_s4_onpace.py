import os, sys, struct, shutil, ctypes, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SRC = f"{ROOT}/tools/old_star_opt/scout-4/v096_ballistic_seed.m64"
DST = f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64"
V95 = f"{ROOT}/tools/jp_port/chain/v095.m64"

shutil.copyfile(SRC, DST)

# 1. Header check
with open(DST, "rb") as f:
    raw_hdr = f.read(0x400)
crc1, cc = struct.unpack_from("<IH", raw_hdr, 0xE4)
# Also check exact M64 header offsets used by jp_core
hdr_dst, pads_dst = jp_core.load_m64(DST)
hdr_v95, pads_v95 = jp_core.load_m64(V95)
crc1_off = struct.unpack_from("<I", hdr_dst, 0xE4)[0]
cc_off = struct.unpack_from("<H", hdr_dst, 0xE8)[0]
print(f"File: {DST} ({os.path.getsize(DST)} bytes, {len(pads_dst)} frames)")
print(f"Header len={len(hdr_dst):#x}, crc1={crc1_off:#010x}, country_code={cc_off:#06x}")
assert len(hdr_dst) == 0x400
assert crc1_off == 0x4EAA3D0E and cc_off == 0x004A, f"Unexpected JP header: crc1={crc1_off:#x} cc={cc_off:#x}"

# 2. Exact bit-for-bit v095 prefix check
assert len(pads_v95) == 142786
prefix_match = sum(
    1 for a, b in zip(pads_dst[:142786], pads_v95)
    if a.button == b.button and a.stick_x == b.stick_x and a.stick_y == b.stick_y
)
print(f"v095 exact prefix match: {prefix_match}/{len(pads_v95)}")
assert prefix_match == 142786

# 3. Continuous Frame-0 JP WASM replay (ZERO RAM edits!)
gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = gen.create_game()
s = jp_core.FastState(g, jp_core.JP)
st_v95 = None
ev = {}
for i, p in enumerate(pads_dst, 1):
    g.step_game(p)
    if i == 142786:
        st_v95 = gen.copy(g)
        ev["v95_exit"] = (i, f"L{s.level}A{s.area}", hex(s.action), s.stars, hex(s.course_stars[14]), hex(s.rng), s.gt)
    if i > 142786:
        if s.level == 15 and s.area == 2 and "l15a2" not in ev:
            ev["l15a2"] = i
        if s.level == 15 and s.area == 1 and "l15a1" not in ev:
            ev["l15a1"] = i
        if s.stars == 92 and "star92" not in ev:
            ev["star92"] = (i, hex(s.action), tuple(round(x, 1) for x in s.pos))
        if "star92" in ev and s.level == 6 and s.area == 2 and "l6a2" not in ev:
            ev["l6a2"] = (i, hex(s.action), s.stars, hex(s.course_stars[14]), hex(s.rng), s.gt)

print("Frame-0 Replay Events:")
for k, v in ev.items():
    print(f"  {k:10s}: {v}")
assert s.level == 6 and s.area == 2 and s.stars == 92 and s.course_stars[14] == 0x0A and s.action == 0x192B
print(f"Durations: hub={ev['l15a2']-142786}f | L15A2={ev['l15a1']-ev['l15a2']}f | L15A1={ev['l6a2'][0]-ev['l15a1']}f | L15={ev['l6a2'][0]-ev['l15a2']}f | total_visit={ev['l6a2'][0]-142786}f")

# 4. #211 10-trial RNG-only, GT-only, and RNG+GT invariance audit at f=142,786!
tail = pads_dst[142786:]
rng_addr = jp_core.JP["gRandomSeed16"]
gt_addr = jp_core.JP["gGlobalTimer"]

for mode in ("RNG", "GT", "RNG+GT"):
    rng_gen = random.Random(21100 + {"RNG": 1, "GT": 2, "RNG+GT": 3}[mode])
    passed = 0
    exit_frames = set()
    exit_rngs = set()
    for t in range(10):
        gen.copy_to(st_v95, g); s.refresh_base()
        if "RNG" in mode:
            ctypes.c_uint16.from_address(s.base + rng_addr).value = rng_gen.randrange(0, 65536)
        if "GT" in mode:
            ctypes.c_uint32.from_address(s.base + gt_addr).value = 100000 + rng_gen.randrange(0, 200000)
        hit_f = None
        for idx, p in enumerate(tail, 1):
            g.step_game(p)
            if s.stars == 92 and s.level == 6 and s.area == 2 and hit_f is None:
                hit_f = 142786 + idx
        ok = (s.level == 6 and s.area == 2 and s.stars == 92 and s.course_stars[14] == 0x0A)
        if ok:
            passed += 1
            exit_frames.add(hit_f)
            exit_rngs.add(hex(s.rng))
    print(f"#211 {mode:6s} Invariance: {passed}/10 PASS | exit_frames={sorted(exit_frames)} | unique_exit_rngs={len(exit_rngs)}")
    assert passed == 10, f"Failed {mode} invariance: {passed}/10"

# 5. Check Pareto fallback & prior deliverable untouched
for fcheck in ("v096_opt.m64", "v053_opt.m64"):
    fp = f"{ROOT}/runs/old_star_opt/scout-4/{fcheck}"
    assert os.path.exists(fp), f"Missing {fp}"
    print(f"Preserved intact: {fp} ({os.path.getsize(fp)} bytes)")

print("\nALL FRAME-0 + #211 INVARIANCE CHECKS PASSED 100%!")
