#!/usr/bin/env python3
"""1) Test if 7310M V053 Volcano (22.2, rel=1360..1944, 584f) is 100% Trivial Lockstep on JP from arbitrary GT/RNG!
   2) Save clean continuous rel=451 (22c, riding shell!) seed from chain/v052.m64 for 1T atlas_search!"""
import sys, math
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

# Test 1: Does 7310M Volcano (u=67594..68180) pass Lockstep on JP from chain/v053.m64's Volcano entry (+4933, c=88 -> test with +4c or see how many coins Volcano has!)?
hdr_j, pads_j53 = C.load_m64(f'{BASE}/tools/jp_port/chain/v053.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
# Replay chain/v053.m64 up to Volcano entry (94371 + 4933 = 99304)
for i in range(94371 + 4933):
    gj.step_game(pads_j53[i])
print(f'JP v053 Volcano entry @99304: z={sj.level}.{sj.area} c={sj.coins} st={sj.stars} pos={sj.pos} act=0x{sj.action:x} gt={sj.gt} rng=0x{sj.rng:04x}')
jp_volc = C.dump_mutable(jp_gen, gj)

gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(67594):
    gu.step_game(pads_u[i])
print(f'US 7310M Volcano entry @67594: z={su.level}.{su.area} c={su.coins} st={su.stars} pos={su.pos} act=0x{su.action:x} gt={su.gt} rng=0x{su.rng:04x}')
us_volc = C.dump_mutable(us_gen, gu)

# Check how many coins Lockstep collects in Volcano (u=67594..68180)!
for extra_c in (0, 4):
    C.restore_mutable(jp_gen, gj, jp_volc); sj.refresh_base()
    C.restore_mutable(us_gen, gu, us_volc); su.refresh_base()
    if extra_c > 0:
        # pure diagnostic: check what happens if JP entered Volcano with 92c instead of 88c!
        C.write_bytes(gj, C.JP['gMarioStates'] + C.MARIO_numCoins, (sj.coins + extra_c).to_bytes(2, 'little'))
    jp_out = []
    sess = C.LockstepSession(gu, 67594, gj, pads_u, jp_pads_out=jp_out, jp_gen=jp_gen)
    while sess.u_idx < 68182 and len(jp_out) < 800:
        sess.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 57:
            break
    print(f'  Volcano Lockstep (entry_c={88+extra_c}): dur={len(jp_out)}f stars={sj.stars} end_c={sj.coins} z={sj.level}.{sj.area} lll_mask=0x{sj.course_stars[6]:02x} d_end={math.dist(su.pos, sj.pos) if su.level==sj.level else 99999:.1f}')
