#!/usr/bin/env python3
"""Analyze V102 TTC:S4 (0x953f) & V105 TTC:S5 (0x5a07) RANDOM=2 on JP baserom.jp.z64:
1. Extract exact US 7310M L6A2-exit -> L14A2 (spd=2) -> L14A1 -> Star -> L6A2-exit slices for V102 and V105.
2. Verify BOTH V102 (0x953f) and V105 (0x5a07) in-course replays on JP baserom.jp.z64 (with exact dur, exit RNG, GT invariance!).
3. Measure exact JP L6A2 star-exit -> L14A2 (spd=2) hub walk (0f clock-hand wait!) RNG tick count & 0..15f micro-dial range!
4. Check exact distance from V104 JP exit (0x1f5a) -> V105 (0x5a07) [114 ticks] and V102 JP exit (0xf8fb) -> V103 (0xea26) [122 ticks].
"""
import sys, os, struct, json
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'
US_ROM = '/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64'

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8
    s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        x = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        x = s1 ^ 0x8180
    return x & 0xFFFF

# Precompute 65,114 RNG cycle table
rng_idx = {}
cur = 0
for i in range(65114):
    rng_idx[cur] = i
    cur = rng_step(cur)

def rng_dist(a, b):
    return (rng_idx[b] - rng_idx[a]) % 65114

def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_ttc(g, syms): return g.read_memory(syms['gSaveBuffer'] + 0x0C + 13, 1)[0]

# 1. Inspect exact US 7310M boundaries for V102 (around 121776..122760) & V105 (around 123680..124585)
_, us_pads = C.load_m64(US_TAS)
gen_us = SM64GameGenerator.from_file(US_ROM)
gu = gen_us.create_game(); su = C.FastState(gu, C.US)

events = []
prev_lv = None; prev_ar = None; prev_ttc = 0
for f in range(124585):
    if f >= 121770:
        lv, ar, act, ttc = su.level, su.area, su.action, read_ttc(gu, C.US)
        if lv != prev_lv or ar != prev_ar or ttc != prev_ttc or (lv == 6 and ar == 2 and act in (0x1926, 0x192b) and len(events) and events[-1][1] != f'L6A2_{act:x}'):
            spd = read_i16(gu, C.US['gTTCSpeedSetting'])
            actn = read_i16(gu, C.US['gCurrActNum'])
            tag = f"L{lv}A{ar}_act={act:08x}_ttc={ttc:02x}_spd={spd}_an={actn}_rng=0x{su.rng:04x}_pos=({su.pos[0]:.0f},{su.pos[1]:.0f},{su.pos[2]:.0f})"
            if lv != prev_lv or ar != prev_ar or ttc != prev_ttc:
                print(f"US f={f:6d}: {tag}")
                events.append((f, tag))
        prev_lv, prev_ar, prev_ttc = lv, ar, ttc
    gu.step_game(us_pads[f])

# 2. Load JP chain/v100.m64 end -> test US V102 hub walk (from L6A2 arrival after V101 to L14A2!)
gen_jp = SM64GameGenerator.from_file(C.JP_ROM)
gj = gen_jp.create_game(); sj = C.FastState(gj, C.JP)
_, c100 = C.load_m64(f'{BASE}/tools/jp_port/chain/v100.m64')
for p in c100: gj.step_game(p)
snap_v100 = C.dump_mutable(gen_jp, gj)
print(f"\nJP chain/v100 end f={len(c100)}: L{sj.level}A{sj.area} st={sj.stars} ttc=0x{read_ttc(gj, C.JP):02x} act={sj.action:08x} at={sj.action_timer} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{sj.rng:04x} gt={sj.gt}")

# Find exact US L6A2 landing frame (act==0x1926) after V101, V102, V104!
gu2 = gen_us.create_game(); su2 = C.FastState(gu2, C.US)
us_l6_starts = {}
for f in range(124585):
    if f in range(121776, 122045) and su2.level == 6 and su2.area == 2 and su2.action == 0x1926 and 'v102_l6' not in us_l6_starts:
        us_l6_starts['v102_l6'] = (f, su2.rng, su2.pos, su2.action_timer)
    if f in range(122489, 122758) and su2.level == 6 and su2.area == 2 and su2.action == 0x1926 and 'v103_l6' not in us_l6_starts:
        us_l6_starts['v103_l6'] = (f, su2.rng, su2.pos, su2.action_timer)
    if f in range(123680, 123949) and su2.level == 6 and su2.area == 2 and su2.action == 0x1926 and 'v105_l6' not in us_l6_starts:
        us_l6_starts['v105_l6'] = (f, su2.rng, su2.pos, su2.action_timer)
    if f in range(124311, 124585) and su2.level == 6 and su2.area == 2 and su2.action == 0x1926 and 'v106_l6' not in us_l6_starts:
        us_l6_starts['v106_l6'] = (f, su2.rng, su2.pos, su2.action_timer)
    gu2.step_game(us_pads[f])

print("\nUS L6A2 landing frames:")
for k, v in us_l6_starts.items():
    print(f"  {k}: f={v[0]} rng=0x{v[1]:04x} pos=({v[2][0]:.1f},{v[2][1]:.1f},{v[2][2]:.1f}) at={v[3]}")

# Replay US V102 L6A2 hub walk (v102_l6 -> 122044) onto JP chain/v100 end!
f_l6_102 = us_l6_starts['v102_l6'][0]
f_l6_105 = us_l6_starts['v105_l6'][0]
print(f"\nUS V102 L6A2->L14A2 len = {122044 - f_l6_102}f, US ticks = {rng_dist(us_l6_starts['v102_l6'][1], 0x953f)}")
print(f"US V105 L6A2->L14A2 len = {123948 - f_l6_105}f, US ticks = {rng_dist(us_l6_starts['v105_l6'][1], 0x5a07)}")

# Check how JP behaves on US V102 L6A2->L14A2 walk + L14A2->L6A2!
for name, f_l6, f_a2, f_next_l6, target_rng, target_bit in [
    ("V102 TTC:S4", f_l6_102, 122044, us_l6_starts['v103_l6'][0], 0x953f, 0x08),
    ("V105 TTC:S5", f_l6_105, 123948, us_l6_starts['v106_l6'][0], 0x5a07, 0x10),
]:
    C.restore_mutable(gen_jp, gj, snap_v100)
    r0 = sj.rng
    # Check clock hand (gTTCSpeedSetting) vs wait frames w in 0..30 at L6A2!
    entered = None
    for k, p in enumerate(us_pads[f_l6 : f_a2 + 10]):
        gj.step_game(p)
        if sj.level == 14 and sj.area == 2 and entered is None:
            entered = (k + 1, read_i16(gj, C.JP['gTTCSpeedSetting']), sj.rng, rng_dist(r0, sj.rng))
            break
    print(f"\n=== JP {name} verbatim US hub walk ===")
    print(f"  Entered L14A2: {entered} (wait=0f)")
    if entered:
        # Check clock-hand phase over w=0..15 idle frames before hub walk!
        spds = []
        for w in range(0, 16):
            C.restore_mutable(gen_jp, gj, snap_v100)
            for _ in range(w): gj.step_game(GamePad(0, 0, 0))
            for p in us_pads[f_l6 : f_a2 + 5]:
                gj.step_game(p)
                if sj.level == 14 and sj.area == 2:
                    spds.append((w, read_i16(gj, C.JP['gTTCSpeedSetting']), rng_dist(r0, sj.rng)))
                    break
        print(f"  w=0..15 (w, spd, ticks): {spds}")

        # Now test exact L14A2 -> Star -> L6A2 at target_rng (0x953f / 0x5a07) with gTTCSpeedSetting=2!
        C.restore_mutable(gen_jp, gj, snap_v100)
        for p in us_pads[f_l6 : f_a2]:
            gj.step_game(p)
            if sj.level == 14 and sj.area == 2:
                break
        # Find exact wait w_spd for organic spd==2 on chain/v100!
        w_spd2 = next((x[0] for x in spds if x[1] == 2), None)
        print(f"  Organic w for spd==2 from chain/v100: {w_spd2}")
        # Replay to L14A2 with spd==2 (organic if found, else test directly)
        C.restore_mutable(gen_jp, gj, snap_v100)
        if w_spd2 is not None:
            for _ in range(w_spd2): gj.step_game(GamePad(0, 0, 0))
        for p in us_pads[f_l6 : f_a2 + 5]:
            gj.step_game(p)
            if sj.level == 14 and sj.area == 2:
                break
        if read_i16(gj, C.JP['gTTCSpeedSetting']) != 2:
            gj.memory.write(gj.store, struct.pack('<h', 2), C.JP['gTTCSpeedSetting'])
        snap_a2 = C.dump_mutable(gen_jp, gj)

        # Test US in-course pads starting from f_a2 at target_rng (and test +0, +1, +2 offset on Act Select A-press & GT invariance!)
        for off in (-1, 0, 1, 2):
            for gt_d in (0, 17, 53):
                C.restore_mutable(gen_jp, gj, snap_a2)
                gj.memory.write(gj.store, struct.pack('<H', target_rng), C.JP['gRandomSeed16'])
                if gt_d:
                    gj.memory.write(gj.store, struct.pack('<I', (sj.gt + gt_d) & 0xFFFFFFFF), C.JP['gGlobalTimer'])
                if off > 0:
                    for _ in range(off): gj.step_game(GamePad(0, 0, 0))
                star_rel = None; l6_rel = None
                slice_in = us_pads[f_a2 + (0 if off >= 0 else -off) : f_next_l6 + 15]
                for idx, p in enumerate(slice_in):
                    gj.step_game(p)
                    if star_rel is None and (read_ttc(gj, C.JP) & target_bit):
                        star_rel = idx + 1 + max(0, off)
                    if star_rel is not None and sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and l6_rel is None:
                        l6_rel = idx + 1 + max(0, off)
                        print(f"    PASS off={off:+d} gt+{gt_d:2d}: star=+{star_rel} L6A2=+{l6_rel} (US={f_next_l6 - f_a2}f, delta={l6_rel-(f_next_l6-f_a2):+d}f) exit_rng=0x{sj.rng:04x}")
                        break
                if l6_rel is None and gt_d == 0:
                    print(f"    FAIL off={off:+d} gt+0: star={star_rel} end=L{sj.level}A{sj.area} act={sj.action:08x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
