#!/usr/bin/env python3
"""Standalone Frame-0 JP WASM + #211 (10/10 RNG, 10/10 GT, 10/10 RNG+GT) Audit
for scout-1's #284/#287 4-visit Pass-2 bundle:
  1) V088 WDW:S1   -> runs/old_star_opt/scout-1/v088_opt.m64
  2) V040 CotMC:S1 -> runs/old_star_opt/scout-1/v040_opt.m64
  3) V023 BBH:S1   -> runs/old_star_opt/scout-1/v023_opt_v2.m64
(Plus verifies Pareto backups v023_opt.m64 & v023_opt_ne.m64 are intact.)
"""
import sys, os, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
gen = SM64GameGenerator.from_file(C.JP_ROM)

# Deterministic 10-seed #211 perturbation sets (diverse non-zero RNG values & GT offsets)
TEST_RNGS = [0x1234, 0x5678, 0x9ABC, 0xDEF0, 0x2468, 0xACE1, 0x3141, 0x7777, 0xB00B, 0xFEED]
TEST_GTS  = [17, 53, 129, 251, 509, 1021, 2039, 4093, 8191, 16381]

def check_header(path, pads):
    raw = open(path, 'rb').read()
    assert len(raw) == 0x400 + 4 * len(pads), f"Bad file len: {len(raw)}"
    crc1 = struct.unpack_from('<I', raw, 0xE4)[0]
    cc   = struct.unpack_from('<H', raw, 0xE8)[0]
    assert crc1 == 0x4EAA3D0E, f"Bad crc1: 0x{crc1:08x}"
    assert cc == 0x004A, f"Bad cc@0xE8: 0x{cc:04x}"
    return f"0x400 crc1=0x{crc1:08x} cc=0x{cc:04x}"

def read_course_stars(g, course_idx):
    # JP gSaveBuffer.files[0][0].courseStars[course_idx] (offset +0x0C in SaveFile)
    sb = C.JP['gSaveBuffer']
    return g.read_memory(sb + 0x0C + course_idx, 1)[0]

def read_save_flags(g):
    sb = C.JP['gSaveBuffer']
    return struct.unpack('<I', g.read_memory(sb + 0x08, 4))[0]

def read_gt(g):
    return struct.unpack('<I', g.read_memory(C.JP['gGlobalTimer'], 4))[0]

def write_rng(g, val):
    g.memory.write(g.store, struct.pack('<H', val & 0xFFFF), C.JP['gRandomSeed16'])

def write_gt(g, val):
    g.memory.write(g.store, struct.pack('<I', val & 0xFFFFFFFF), C.JP['gGlobalTimer'])

TESTS = [
    dict(
        name='V023 BBH:S1',
        m64=f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64',
        prefix=f'{BASE}/tools/jp_port/chain/v022.m64',
        course_idx=4,  # COURSE_BBH - 1 = 4 (0-indexed: BoB=0, WF=1, JRB=2, CCM=3, BBH=4)
        exp_stars=27,
        exp_mask_bit=0x01,
        exp_sf_bit=0x0,
        exp_lvl=26, exp_area=1, exp_act=0x0000192b,
    ),
    dict(
        name='V040 CotMC:S1',
        m64=f'{BASE}/runs/old_star_opt/scout-1/v040_opt.m64',
        prefix=f'{BASE}/tools/jp_port/chain/v039.m64',
        course_idx=None,  # CotMC star is in save_flags!
        exp_stars=44,
        exp_mask_bit=0x0,
        exp_sf_bit=0x04,  # SAVE_FLAG_HAVE_METAL_CAP = 0x04
        exp_lvl=6, exp_area=3, exp_act=0x0000192b,
    ),
    dict(
        name='V088 WDW:S1',
        m64=f'{BASE}/runs/old_star_opt/scout-1/v088_opt.m64',
        prefix=f'{BASE}/tools/jp_port/chain/v087.m64',
        course_idx=10,  # COURSE_WDW - 1 = 10
        exp_stars=86,
        exp_mask_bit=0x01,
        exp_sf_bit=0x0,
        exp_lvl=6, exp_area=2, exp_act=0x00001926,
    ),
]

all_ok = True
for t in TESTS:
    print(f"\n================ {t['name']} ================")
    hdr, pads = C.load_m64(t['m64'])
    phdr, ppads = C.load_m64(t['prefix'])
    hinfo = check_header(t['m64'], pads)
    P0 = len(ppads)
    assert pads[:P0] == ppads, f"Prefix mismatch on {t['name']}!"
    dur = len(pads) - P0
    print(f"File:   {os.path.relpath(t['m64'], BASE)}")
    print(f"Header: {hinfo} | Prefix bit-exact: {os.path.basename(t['prefix'])} ({P0}f) | len={len(pads)}f | dur={dur}f")

    # Frame-0 continuous replay!
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    for i in range(P0):
        g.step_game(pads[i])
    snap_entry = C.dump_mutable(gen, g)
    entry_st = s.stars
    entry_rng = s.rng
    entry_gt = read_gt(g)
    entry_sf = read_save_flags(g)
    entry_cm = read_course_stars(g, t['course_idx']) if t['course_idx'] is not None else 0

    star_frame = None
    for i in range(P0, len(pads)):
        g.step_game(pads[i])
        if star_frame is None and s.stars >= t['exp_stars']:
            star_frame = i + 1

    ex_lvl, ex_area, ex_st, ex_act, ex_pos, ex_rng = s.level, s.area, s.stars, s.action, s.pos, s.rng
    ex_sf = read_save_flags(g)
    ex_cm = read_course_stars(g, t['course_idx']) if t['course_idx'] is not None else 0
    ok_exit = (
        ex_lvl == t['exp_lvl'] and ex_area == t['exp_area'] and
        ex_st == t['exp_stars'] and ex_act == t['exp_act'] and
        (t['exp_mask_bit'] == 0 or (ex_cm & t['exp_mask_bit']) != 0) and
        (t['exp_sf_bit'] == 0 or (ex_sf & t['exp_sf_bit']) != 0)
    )
    print(f"Entry:  f={P0} st={entry_st} sf=0x{entry_sf:08x} cm=0x{entry_cm:02x} rng=0x{entry_rng:04x} gt={entry_gt}")
    print(f"Star@:  f={star_frame} (+{star_frame - P0 if star_frame else -1}f)")
    print(f"Exit:   L{ex_lvl}A{ex_area} st={ex_st} sf=0x{ex_sf:08x} cm=0x{ex_cm:02x} act=0x{ex_act:08x} pos=({ex_pos[0]:.1f},{ex_pos[1]:.1f},{ex_pos[2]:.1f}) rng=0x{ex_rng:04x} OK={ok_exit}")
    if not ok_exit:
        all_ok = False

    # #211 Robustness Audit at visit entry frame P0: 10x RNG-only, 10x GT-only, 10x RNG+GT
    def check_perturb(rng_val, gt_off):
        C.restore_mutable(gen, g, snap_entry)
        if rng_val is not None:
            write_rng(g, rng_val)
        if gt_off is not None:
            write_gt(g, entry_gt + gt_off)
        for i in range(P0, len(pads)):
            g.step_game(pads[i])
        sf2 = read_save_flags(g)
        cm2 = read_course_stars(g, t['course_idx']) if t['course_idx'] is not None else 0
        return (
            s.level == t['exp_lvl'] and s.area == t['exp_area'] and
            s.stars == t['exp_stars'] and s.action == t['exp_act'] and
            (t['exp_mask_bit'] == 0 or (cm2 & t['exp_mask_bit']) != 0) and
            (t['exp_sf_bit'] == 0 or (sf2 & t['exp_sf_bit']) != 0)
        )

    rng_pass = sum(check_perturb(r, None) for r in TEST_RNGS)
    gt_pass  = sum(check_perturb(None, dt) for dt in TEST_GTS)
    both_pass = sum(check_perturb(r, dt) for r, dt in zip(TEST_RNGS, TEST_GTS))
    print(f"#211 Audit: RNG={rng_pass}/10 | GT={gt_pass}/10 | RNG+GT={both_pass}/10")

# Check Pareto backups intact
print("\n================ Pareto Backups Check ================")
for relp in ['runs/old_star_opt/scout-1/v023_opt.m64', 'runs/old_star_opt/scout-1/v023_opt_ne.m64']:
    fullp = f'{BASE}/{relp}'
    exists = os.path.exists(fullp)
    sz = os.path.getsize(fullp) if exists else 0
    print(f"  {relp}: exists={exists} size={sz} frames={(sz-0x400)//4 if exists else 0}")

print(f"\nALL_FRAME0_VERIFIED={all_ok}")
