#!/usr/bin/env python3
"""Standalone Frame-0 JP WASM verification + #211 10/10 RNG & RNG+GT audit for scout-1's V023 and V019 portfolio."""
import sys, struct, ctypes
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

_, p18 = C.load_m64(f'{BASE}/tools/jp_port/chain/v018.m64')
_, p22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')

TEST_RNGS = [0x0000, 0x1234, 0x3333, 0x5555, 0x7777, 0x9999, 0xabcd, 0xbeef, 0xcafe, 0xffff]
TEST_GTS  = [1, 3, 7, 13, 21, 37, 55, 89, 144, 233]

def check_hdr(path):
    with open(path, 'rb') as f:
        h = f.read(0x400)
    assert len(h) == 0x400
    crc1 = struct.unpack('<I', h[0xE4:0xE8])[0]
    cc = struct.unpack('<H', h[0xE2:0xE4])[0]
    return crc1, cc

def verify_and_audit(label, path, pref_pads, us_dur, base_dur, target_fn, mask_idx, mask_req):
    crc1, cc = check_hdr(path)
    _, pads = C.load_m64(path)
    pref_ok = sum(1 for a, b in zip(pref_pads, pads) if a == b)
    # Full Frame-0 replay
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for f, p in enumerate(pads):
        g.step_game(p)
        if f == len(pref_pads) - 1:
            snap_bnd = C.dump_mutable(jp_gen, g)
    end_ok = target_fn(s) and ((s.course_stars[mask_idx] & mask_req) == mask_req)
    dur = len(pads) - len(pref_pads)
    delta = dur - us_dur
    saved = base_dur - dur
    end_info = (s.level, s.area, s.stars, s.course_stars[mask_idx], s.action, [round(x, 1) for x in s.pos], s.rng)

    # #211 10/10 RNG and 10/10 RNG+GT audit at boundary
    tail = pads[len(pref_pads):]
    rng_pass = 0; rng_gt_pass = 0
    gt_addr = C.JP.get('gGlobalTimer', None)
    for i, rv in enumerate(TEST_RNGS):
        C.restore_mutable(jp_gen, g, snap_bnd)
        ctypes.c_uint16.from_address(s.base + C.JP['gRandomSeed16']).value = rv
        for p in tail: g.step_game(p)
        if target_fn(s) and ((s.course_stars[mask_idx] & mask_req) == mask_req):
            rng_pass += 1
        if gt_addr is not None:
            C.restore_mutable(jp_gen, g, snap_bnd)
            ctypes.c_uint16.from_address(s.base + C.JP['gRandomSeed16']).value = rv
            cur_gt = ctypes.c_uint32.from_address(s.base + gt_addr).value
            ctypes.c_uint32.from_address(s.base + gt_addr).value = (cur_gt + TEST_GTS[i]) & 0xFFFFFFFF
            for p in tail: g.step_game(p)
            if target_fn(s) and ((s.course_stars[mask_idx] & mask_req) == mask_req):
                rng_gt_pass += 1

    print(f"[{label}] {path.split('/')[-1]}")
    print(f"  hdr: crc1={crc1:#010x} cc={cc:#06x} | pref={pref_ok}/{len(pref_pads)} ({pref_ok==len(pref_pads)})")
    print(f"  len={len(pads)} dur={dur}f (US {us_dur}f -> delta={delta:+d}f, SAVED={saved:+d}f vs baseline {base_dur}f)")
    print(f"  Frame-0 PASS={end_ok} | L{end_info[0]}A{end_info[1]} st={end_info[2]} mask[{mask_idx}]={end_info[3]:#04x} act={end_info[4]:#x} pos={end_info[5]} rng={end_info[6]:#06x}")
    print(f"  #211 Audit: RNG={rng_pass}/10, RNG+GT={rng_gt_pass}/10", flush=True)

verify_and_audit(
    'V023_BEST', f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64', p22,
    us_dur=1842, base_dur=2305,
    target_fn=lambda s: s.level == 26 and s.area == 1 and s.stars >= 27,
    mask_idx=4, mask_req=0x01
)
verify_and_audit(
    'V023_NE', f'{BASE}/runs/old_star_opt/scout-1/v023_opt_ne.m64', p22,
    us_dur=1842, base_dur=2305,
    target_fn=lambda s: s.level == 26 and s.area == 1 and s.stars >= 27,
    mask_idx=4, mask_req=0x01
)
verify_and_audit(
    'V019_V1', f'{BASE}/runs/old_star_opt/scout-1/v019_visit1_23s_opt.m64', p18,
    us_dur=2769, base_dur=3026,
    target_fn=lambda s: s.level == 6 and s.area == 1 and s.stars >= 23 and s.action == 0x1926,
    mask_idx=0, mask_req=0x63
)
verify_and_audit(
    'V019+V022', f'{BASE}/runs/old_star_opt/scout-1/v019_opt.m64', p18,
    us_dur=2769+1048, base_dur=3026+1048,
    target_fn=lambda s: s.level == 6 and s.area == 1 and s.stars >= 24 and s.action == 0x1926,
    mask_idx=0, mask_req=0x73
)
