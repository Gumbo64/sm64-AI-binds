#!/usr/bin/env python3
"""Close V053 LLL:100c+S5 from verified v053_mri3_76c.m64 (rel=1493, c=76/76, hp=0x880, ON SHELL!)
using live nearest-active-coin targeting for 8-coin ring (76->84) + 5-coin line (84->89) + 3 Volcano coins (89->92)
-> ON-SHELL Volcano 22.2 (c=92, hp=0x880) -> verbatim 579f 7310M Volcano (d=0.00u) -> 58* @ L6A3!"""
import sys, math, time, struct, shutil, os
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads76 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_mri3_76c.m64')
_, pads_u = C.load_m64(C.US_M64)
assert pads76[:len(pads52)] == pads52

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads76: gj.step_game(p)
cur_ch = C.dump_mutable(jp_gen, gj)
print(f'Loaded v053_mri3_76c: f={len(pads76)} (+{len(pads76)-94371}f) c={sj.coins} hp=0x{gj.get_game_state().health:x} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]}', flush=True)

DIRS = [(0,127),(90,90),(127,0),(90,-90),(0,-127),(-90,-90),(-127,0),(-90,90)]
SOPTS = [GamePad(0, sx, sy) for sx, sy in DIRS] + [GamePad(0x8000, sx, sy) for sx, sy in DIRS]

def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)

def nearest_coin_in(box, fallback):
    xmin, xmax, zmin, zmax = box
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    px, py, pz = sj.pos
    best = None; bd = 1e18
    for idx in range(240):
        off = idx * 0x260
        if not (struct.unpack_from('<H', mem, off + 0x74)[0] & 1): continue
        if struct.unpack_from('<I', mem, off + 0x130)[0] != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        if xmin <= x <= xmax and zmin <= z <= zmax:
            d = math.dist((px, py, pz), (x, y, z))
            if d < bd: bd = d; best = (x, y, z)
    return best if best is not None else fallback

def shell_leg(start_ch, target_xyz, target_coins, max_steps=100, B=26, stop_dist=200.0, stop_on_coins=False, min_y_near=None, coin_box=None, enter_volc=False, grid=110):
    C.restore_mutable(jp_gen, gj, start_ch); sj.refresh_base()
    c0 = sj.coins
    beam = [(0.0, start_ch, [])]
    for step in range(max_steps):
        cands = []
        for _, ch, pl in beam:
            # Read active coin target ONCE per parent state (16x faster!)
            tgt = target_xyz
            if coin_box is not None:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                if sj.coins < target_coins:
                    tgt = nearest_coin_in(coin_box, target_xyz)
            for o in SOPTS:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                hp = gj.get_game_state().health
                if hp < 0x480: continue
                if enter_volc and sj.level == 22 and sj.area == 2:
                    if sj.coins == 92:
                        print(f'  >>> VOLCANO 22.2 ENTERED in {step+1}f!! c={sj.coins} hp=0x{hp:x} <<<', flush=True)
                        return C.dump_mutable(jp_gen, gj), pl + [o], True
                    continue
                if sj.level != 22 or sj.area != 1 or sj.coins > 92: continue
                if sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                d = math.dist(sj.pos, tgt)
                if enter_volc:
                    dh = math.hypot(sj.pos[0], sj.pos[2])
                    tyaw = int(math.atan2(-sj.pos[0], -sj.pos[2]) * 32768.0 / math.pi)
                    herr = (yaw_diff(sj.yaw, tyaw) / 32768.0) * 600.0 if dh > 300 else 0.0
                    sc = dh + herr - 2.5 * sj.fvel - (0.9 * sj.pos[1] if dh < 1100 else 0.0)
                else:
                    tyaw = int(math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2]) * 32768.0 / math.pi)
                    herr = (yaw_diff(sj.yaw, tyaw) / 32768.0) * 700.0 if d > 220 else 0.0
                    yp = 0.0
                    if min_y_near is not None and d < 1000.0:
                        yp = max(0.0, min_y_near - sj.pos[1]) * 3.5
                    sc = d + herr + yp - 2200.0 * (sj.coins - c0) - 2.5 * sj.fvel + max(0.0, 42.0 - sj.fvel) * 12.0
                bkey = (sj.coins, int(sj.pos[0]//grid), int(sj.pos[1]//grid), int(sj.pos[2]//grid), sj.action == 0x20810446)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, sj.pos, sj.fvel))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
        if not enter_volc and cands[0][5] >= target_coins and (stop_on_coins or cands[0][4] <= stop_dist):
            print(f'  Leg DONE in {step+1}f: c={cands[0][5]}/{target_coins} d={cands[0][4]:.0f} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]}', flush=True)
            return beam[0][1], beam[0][2], True
    C.restore_mutable(jp_gen, gj, beam[0][1]); sj.refresh_base()
    print(f'  Leg END ({max_steps}f): c={sj.coins}/{target_coins} d={math.dist(sj.pos, target_xyz):.0f} pos={[round(x) for x in sj.pos]}', flush=True)
    return beam[0][1], beam[0][2], False

t0 = time.time()
extra = []

print('\n=== 1. Jump onto y=307 8-coin ring & sweep ALL 8/8 coins (76 -> 84!) ===', flush=True)
RING_BOX = (6500, 7700, 900, 2100)
cur_ch, seg, _ = shell_leg(cur_ch, (6766, 307, 1410), 77, max_steps=110, B=26, stop_on_coins=True, min_y_near=320.0, grid=140); extra.extend(seg)
cur_ch, seg, _ = shell_leg(cur_ch, (7150, 307, 1500), 84, max_steps=85, B=26, stop_on_coins=True, min_y_near=305.0, coin_box=RING_BOX, grid=80); extra.extend(seg)

print('\n=== 2. Sweep ALL 5/5 coins on WEST 5-coin line [3284..2665, 30, 541..391] (84 -> 89!) ===', flush=True)
LINE_BOX = (2400, 3600, 150, 800)
# First clear the wall south of the bridge via US waypoint [5400, 350, 940] (staying high above wall)!
cur_ch, seg, _ = shell_leg(cur_ch, (5400, 380, 940), 84, max_steps=50, B=24, stop_dist=400.0, min_y_near=320.0, grid=140); extra.extend(seg)
cur_ch, seg, _ = shell_leg(cur_ch, (3284, 30, 541), 85, max_steps=60, B=24, stop_on_coins=True, grid=130); extra.extend(seg)
cur_ch, seg, _ = shell_leg(cur_ch, (2665, 24, 391), 89, max_steps=45, B=24, stop_on_coins=True, coin_box=LINE_BOX, grid=90); extra.extend(seg)

print('\n=== 3. Sweep 3 Volcano-ring coins [1200,200,0] -> [0,200,1200] -> [-1200,200,0] (89 -> 92!) ===', flush=True)
cur_ch, seg, _ = shell_leg(cur_ch, (1200, 200, 0), 90, max_steps=55, B=24, stop_on_coins=True, grid=110); extra.extend(seg)
cur_ch, seg, _ = shell_leg(cur_ch, (0, 200, 1200), 91, max_steps=55, B=24, stop_on_coins=True, grid=110); extra.extend(seg)
cur_ch, seg, _ = shell_leg(cur_ch, (-1200, 200, 0), 92, max_steps=55, B=24, stop_on_coins=True, grid=110); extra.extend(seg)

print('\n=== 4. Ride ON SHELL up Volcano cone into 22.2 (c=92, hp=0x880!) ===', flush=True)
cur_ch, seg, ok_v = shell_leg(cur_ch, (0, 350, 0), 92, max_steps=95, B=32, enter_volc=True, grid=90); extra.extend(seg)

C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
pre_volc = list(pads76) + extra
print(f'\nPre-Volcano ({time.time()-t0:.1f}s): f={len(pre_volc)} (+{len(pre_volc)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x} pos={[round(x) for x in sj.pos]}', flush=True)

if ok_v and sj.level == 22 and sj.area == 2 and sj.coins == 92:
    tail = []
    for k in range(600):
        p = pads_u[67595 + k]
        gj.step_game(p); tail.append(p)
        if sj.stars == 58 and sj.level == 6 and sj.area == 3: break
    full = pre_volc + tail
    dur = len(full) - 94371
    lll_mask = gj.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
    sf = struct.unpack_from('<I', gj.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
    rng = struct.unpack_from('<H', gj.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
    print(f'Spliced 7310M Volcano: len={len(full)} (dur={dur}f, delta={dur-2233:+d}f) z={sj.level}.{sj.area} st={sj.stars} lll=0x{lll_mask:02x} sf=0x{sf:x} pos={[round(x,1) for x in sj.pos]} rng=0x{rng:04x}')
    if sj.stars == 58 and sj.level == 6 and sj.area == 3 and lll_mask == 0x7f and sf == 0x1900012f:
        rngfree_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_rngfree_p1183.m64'
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        exact_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_mri3_92c.m64'
        if os.path.exists(out_p) and not os.path.exists(rngfree_p):
            shutil.copy2(out_p, rngfree_p)
        C.save_m64(exact_p, hdr52, full)
        C.save_m64(out_p, hdr52, full)
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in full: gj2.step_game(p)
        lll2 = gj2.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
        sf2 = struct.unpack_from('<I', gj2.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
        rng2 = struct.unpack_from('<H', gj2.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
        assert full[:len(pads52)] == pads52 and sj2.stars == 58 and sj2.level == 6 and sj2.area == 3 and lll2 == 0x7f and sf2 == 0x1900012f
        print(f'\n*** 100% FRAME-0 VERIFIED V053_OPT #2!! len={len(full)} dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) act=0x{sj2.action:x} pos={[round(x,1) for x in sj2.pos]} rng=0x{rng2:04x} ***')
else:
    C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_76to92_progress.m64', hdr52, pre_volc)
