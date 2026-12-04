#!/usr/bin/env python3
"""Probe V102 TTC:S4 (446f in-course / 713f total US) and V105 TTC:S5 (364f in-course / 631f total US)
in RANDOM=2 on JP baserom.jp.z64!
1. Extracts exact US 7310M V102 & V105 hub + in-course slices and exact L14A1 entry RNG/GT/speed.
2. Builds a clean JP L14A1 (gTTCSpeedSetting=2, Act 1) entry snapshot from chain/v100.m64.
3. Tests US exact RNG, GT invariance, and a 1,000-seed RNG sample for BOTH V102 and V105!
"""
import sys, os, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'
US_ROM = '/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64'

us_hdr, us_pads = C.load_m64(US_TAS)
gen_us = SM64GameGenerator.from_file(US_ROM)
gu = gen_us.create_game()
su = C.FastState(gu, C.US)

def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_u32(g, addr): return struct.unpack('<I', g.read_memory(addr, 4))[0]
def read_ttc_stars(g, syms): return g.read_memory(syms['gSaveBuffer'] + 0x0C + 13, 1)[0] # COURSE_TTC - 1 = 13

# Replay US 7310M through V102 and V105!
us_info = {}
for f in range(124320):
    if f in (121776, 122044, 122489, 123680, 123948, 124311):
        spd = read_i16(gu, C.US['gTTCSpeedSetting'])
        actn = read_i16(gu, C.US['gCurrActNum'])
        ttc_m = read_ttc_stars(gu, C.US)
        print(f"US f={f:6d}: L{su.level}A{su.area} st={su.stars} ttc=0x{ttc_m:02x} act={su.action:08x} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) spd={spd} actNum={actn} rng=0x{su.rng:04x} gt={su.gt}")
        us_info[f] = dict(lv=su.level, ar=su.area, st=su.stars, ttc=ttc_m, act=su.action, pos=su.pos, spd=spd, actn=actn, rng=su.rng, gt=su.gt)
    gu.step_game(us_pads[f])

# Locate exact L14A1 entry (act=0x1924) around 122044 and 123948 on US
v102_in = us_pads[122044:122495]
v105_in = us_pads[123948:124318]

# Now replay JP chain/v100.m64 -> check state at end of v100.m64!
gen_jp = SM64GameGenerator.from_file(C.JP_ROM)
gj = gen_jp.create_game()
sj = C.FastState(gj, C.JP)
hdr100, c100 = C.load_m64(f'{BASE}/tools/jp_port/chain/v100.m64')
for p in c100:
    gj.step_game(p)
print(f"\nJP chain/v100 end f={len(c100)}: L{sj.level}A{sj.area} st={sj.stars} ttc=0x{read_ttc_stars(gj, C.JP):02x} act={sj.action:08x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{sj.rng:04x} gt={sj.gt}")

# Also check scout-3 v102_ttc_s4_fast1_rocket_opt.m64 hub walk length & TTC entry!
_, s3_102 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-3/v102_ttc_s4_fast1_rocket_opt.m64')
print(f"scout-3 v102 len={len(s3_102)}, c100 len={len(c100)}, diff={len(s3_102)-len(c100)}")

# Try US V102 hub walk (121776..122044) directly on JP chain/v100 end to see if it enters L14A1!
snap_v100 = C.dump_mutable(gen_jp, gj)
us_hub_102 = us_pads[121776:122044]
# Check when US L14A1 entry happens relative to 121776
entered_idx = None
for k, p in enumerate(us_hub_102):
    gj.step_game(p)
    if sj.level == 14 and sj.action == 0x1924 and entered_idx is None:
        entered_idx = k + 1
        print(f"JP US-hub entered L14A1 at +{entered_idx}: spd={read_i16(gj, C.JP['gTTCSpeedSetting'])} actNum={read_i16(gj, C.JP['gCurrActNum'])} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{sj.rng:04x} gt={sj.gt}")
        break
if entered_idx is None:
    print(f"JP US-hub did not enter L14A1 directly: end L{sj.level}A{sj.area} act={sj.action:08x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    # Use scout-3's hub walk up to L14A1 entry (or backflip into clock) just to get a clean L14A1 snapshot!
    C.restore_mutable(gen_jp, gj, snap_v100)
    for k in range(len(c100), len(s3_102)):
        gj.step_game(s3_102[k])
        if sj.level == 14 and sj.action == 0x1924:
            print(f"JP scout-3 hub entered L14A1 at +{k+1-len(c100)}: spd={read_i16(gj, C.JP['gTTCSpeedSetting'])} actNum={read_i16(gj, C.JP['gCurrActNum'])} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{sj.rng:04x} gt={sj.gt}")
            break

# Force gTTCSpeedSetting = 2 on our JP L14A1 entry snapshot to test US V102 & V105 in-course pads!
gj.memory.write(gj.store, struct.pack('<h', 2), C.JP['gTTCSpeedSetting'])
snap_l14 = C.dump_mutable(gen_jp, gj)
base_st = sj.stars
base_ttc = read_ttc_stars(gj, C.JP)
base_gt = sj.gt

def test_in_course(name, in_pads, target_bit, rng_val, gt_val=None):
    C.restore_mutable(gen_jp, gj, snap_l14)
    gj.memory.write(gj.store, struct.pack('<H', rng_val & 0xFFFF), C.JP['gRandomSeed16'])
    if gt_val is not None:
        gj.memory.write(gj.store, struct.pack('<I', gt_val & 0xFFFFFFFF), C.JP['gGlobalTimer'])
    star_f = None
    exit_f = None
    for i, p in enumerate(in_pads):
        gj.step_game(p)
        if star_f is None and (read_ttc_stars(gj, C.JP) & target_bit):
            star_f = i + 1
        if sj.level == 6 and sj.area == 2 and exit_f is None:
            exit_f = i + 1
            break
    ok = (star_f is not None) and (exit_f is not None)
    return ok, star_f, exit_f, sj.pos, sj.action

print("\n=== Testing US exact RNG on JP L14A1 (gTTCSpeedSetting=2) ===")
for name, pads, bit, uf in [
    ("V102 TTC:S4", v102_in, 0x08, 122044),
    ("V105 TTC:S5", v105_in, 0x10, 123948),
]:
    ur = us_info[uf]['rng']
    ugt = us_info[uf]['gt']
    r1 = test_in_course(name, pads, bit, ur, None)
    r2 = test_in_course(name, pads, bit, ur, ugt)
    r3 = test_in_course(name, pads, bit, ur, base_gt + 17)
    r4 = test_in_course(name, pads, bit, ur, base_gt + 53)
    print(f"  {name} (US rng=0x{ur:04x}): JP_GT={r1[:3]} | US_GT={r2[:3]} | GT+17={r3[:3]} | GT+53={r4[:3]}")

print("\n=== 1,000-seed Random RNG Density Sample on JP (gTTCSpeedSetting=2) ===")
rng_gen = random.Random(102105)
sample_seeds = rng_gen.sample(range(1, 65536), 1000)
for name, pads, bit in [("V102 TTC:S4", v102_in, 0x08), ("V105 TTC:S5", v105_in, 0x10)]:
    hits = []
    for seed in sample_seeds:
        ok, sf, ef, _, _ = test_in_course(name, pads, bit, seed, None)
        if ok:
            hits.append((seed, sf, ef))
    print(f"  {name}: {len(hits)}/1000 passed ({100.0*len(hits)/1000:.2f}%, est ~{int(65114*len(hits)/1000)}/65114)! First 8: {[(f'0x{h[0]:04x}', h[1], h[2]) for h in hits[:8]]}")
