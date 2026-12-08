import os, sys, ctypes, struct
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
M64 = f"{ROOT}/runs/old_star_opt/scout-4/v053_opt.m64"
_, p52 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v052.m64")
raw = open(M64, "rb").read()
crc1 = struct.unpack_from("<I", raw, 0xe4)[0]
cc = struct.unpack_from("<H", raw, 0xe8)[0]
hdr_nf = struct.unpack_from("<I", raw, 0x18)[0]
_, pads = jp_core.load_m64(M64)
pref = sum(1 for a, b in zip(pads[:len(p52)], p52) if a.button == b.button and a.stick_x == b.stick_x and a.stick_y == b.stick_y)
print(f"FILE: {M64} ({len(raw)} bytes) crc1=0x{crc1:08x} cc=0x{cc:04x} hdr_frames={hdr_nf} pads={len(pads)} prefix={pref}/{len(p52)}")
assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref == len(p52) == 94371

def get_rng(s): return ctypes.c_uint16.from_address(s.base + jp_core.JP["gRandomSeed16"]).value
def get_gt(s): return ctypes.c_uint32.from_address(s.base + jp_core.JP["gGlobalTimer"]).value
def get_lll(s): return ctypes.c_uint8.from_address(s.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

l22a1_f = l22a2_f = exit_f = s57_f = s58_f = None
volc_c = max_c = 0
st_hub = st_volc = None
for i, pd in enumerate(pads):
    if i == 94371: st_hub = jp_gen.copy(g)
    g.step_game(pd)
    if i >= 94371:
        if l22a1_f is None and sj.level == 22 and sj.area == 1: l22a1_f = i
        if l22a1_f is not None and l22a2_f is None and sj.level == 22 and sj.area == 2:
            l22a2_f = i; volc_c = sj.coins; st_volc = jp_gen.copy(g)
        if l22a2_f is not None and exit_f is None and sj.level == 6 and sj.area == 3:
            exit_f = i
        if s57_f is None and sj.stars >= 57: s57_f = i
        if s58_f is None and sj.stars >= 58: s58_f = i
        if sj.coins > max_c: max_c = sj.coins

print(f"TIMELINE: hub=94371 -> L22A1={l22a1_f} ({l22a1_f-94371}f) -> L22A2={l22a2_f} ({l22a2_f-l22a1_f}f, volc_c={volc_c}) -> 100c={s57_f} -> S5={s58_f} -> L6A3={exit_f} ({len(pads)-l22a2_f}f)")
print(f"TOTAL VISIT DUR: {len(pads)-94371}f (US 2,233f -> delta={len(pads)-94371-2233:+d}f, SAVED -{2617-(len(pads)-94371)}f vs scout-1 2,617f!)")
print(f"EXIT STATE @ f={len(pads)}: L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{get_lll(sj):02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng(sj):04x} gt={get_gt(sj)}")
assert sj.level == 6 and sj.area == 3 and sj.stars == 58 and get_lll(sj) == 0x7f and max_c >= 100 and volc_c == 92

SEEDS = [0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0x6666, 0x7777, 0x8888, 0x9999, 0xabcd]
GTS = [1, 2, 3, 5, 7, 11, 13, 17, 19, 23]
rng_ok = gt_ok = both_ok = volc_rng_ok = volc_both_ok = 0
for k in range(10):
    jp_gen.copy_to(st_hub, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    for pd in pads[94371:]: g.step_game(pd)
    if sj.level == 6 and sj.area == 3 and sj.stars == 58 and get_lll(sj) == 0x7f: rng_ok += 1

    jp_gen.copy_to(st_hub, g); sj.refresh_base()
    bgt = get_gt(sj)
    ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value = bgt + GTS[k]
    for pd in pads[94371:]: g.step_game(pd)
    if sj.level == 6 and sj.area == 3 and sj.stars == 58 and get_lll(sj) == 0x7f: gt_ok += 1

    jp_gen.copy_to(st_hub, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value = bgt + GTS[k]
    for pd in pads[94371:]: g.step_game(pd)
    if sj.level == 6 and sj.area == 3 and sj.stars == 58 and get_lll(sj) == 0x7f: both_ok += 1

    jp_gen.copy_to(st_volc, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    for pd in pads[l22a2_f + 1:]: g.step_game(pd)
    if sj.level == 6 and sj.area == 3 and sj.stars == 58 and get_lll(sj) == 0x7f: volc_rng_ok += 1

    jp_gen.copy_to(st_volc, g); sj.refresh_base()
    vgt = get_gt(sj)
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = SEEDS[k]
    ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value = vgt + GTS[k]
    for pd in pads[l22a2_f + 1:]: g.step_game(pd)
    if sj.level == 6 and sj.area == 3 and sj.stars == 58 and get_lll(sj) == 0x7f: volc_both_ok += 1

print(f"#211 AUDIT @ hub f=94,371: RNG={rng_ok}/10 | GT={gt_ok}/10 | RNG+GT={both_ok}/10")
print(f"#211 AUDIT @ L22A2 Volcano f={l22a2_f}: RNG={volc_rng_ok}/10 | RNG+GT={volc_both_ok}/10")
