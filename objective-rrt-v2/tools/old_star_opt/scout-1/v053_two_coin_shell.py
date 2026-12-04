#!/usr/bin/env python3
"""3-Leg ON-SHELL FULL-HP (0x880) Solver from v053_seed_prevolc_85c.m64 (f=96,019, +1648f, c=85, hp=0x880):
  Leg 1 (EAST - no U-turn!): [-1102,154,78] -> [1500,50,-2800] -> Obj #140 (Mr. I +5 Blue Coin [6335,154,-2957]) -> c=90!
  Leg 2 (WEST): [6335,154,-2957] -> [-1000,50,-2800] -> Obj #3 (8th Red Coin [-4400,220,1000]) -> c=92!
  Leg 3 (EAST into Volcano!): [-4400,220,1000] -> [-1200,154,100] -> Volcano crater [0,350,0] -> 22.2 (c=92, hp=0x880!)
  Leg 4: Verbatim 7310M 579f Volcano Lockstep (u=67595..68179, d=0.00u) -> 58* @ 6.3!"""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads_init = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_seed_prevolc_85c.m64')
_, pads_u = C.load_m64(C.US_M64)

pads_init = pads_init[:96019]
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_init: gj.step_game(p)
ch_cur = C.dump_mutable(jp_gen, gj)
print(f'Start f={len(pads_init)} (+{len(pads_init)-94371}f): c={sj.coins} hp=0x{gj.get_game_state().health:x} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]} act=0x{sj.action:x}', flush=True)

DIRS = [(0,127),(90,90),(127,0),(90,-90),(0,-127),(-90,-90),(-127,0),(-90,90)]
OPTS = [GamePad(0, sx, sy) for sx, sy in DIRS] + [GamePad(0x8000, sx, sy) for sx, sy in DIRS]

def get_blue_coin_pos():
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    for idx in range(240):
        off = idx * 0x260
        af = struct.unpack_from('<H', mem, off + 0x74)[0]
        if not (af & 1): continue
        if struct.unpack_from('<I', mem, off + 0x130)[0] != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        if 5500.0 <= x <= 7500.0 and -4000.0 <= z <= -2000.0:
            return (x, y, z)
    return None

def yaw_diff(a, b):
    return abs((a - b + 32768) % 65536 - 32768)

def shell_leg(start_ch, target_xyz, target_coins, max_steps=160, B=32, stop_dist=350.0, enter_volc=False, track_blue=False, stop_on_coins=False, grid=160):
    C.restore_mutable(jp_gen, gj, start_ch); sj.refresh_base()
    start_c = sj.coins
    beam = [(0.0, start_ch, [])]
    for step in range(max_steps):
        cands = []
        for _, ch, pl in beam:
            for o in OPTS:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if enter_volc and sj.level == 22 and sj.area == 2:
                    hp = gj.get_game_state().health
                    if sj.coins == 92 and hp >= 0x380:
                        print(f'  >>> VOLCANO 22.2 ENTERED in {step+1}f!! c={sj.coins} hp=0x{hp:x} <<<', flush=True)
                        return (C.dump_mutable(jp_gen, gj), pl + [o], True)
                    continue
                if sj.level != 22 or sj.area != 1: continue
                hp = gj.get_game_state().health
                if hp < 0x380: continue
                if sj.coins > 92: continue
                on_shell = sj.action in (0x20810446, 0x281089a, 0x81089b)
                if not on_shell: continue
                tgt = target_xyz
                if track_blue and sj.coins < target_coins:
                    op = get_blue_coin_pos()
                    if op is not None: tgt = op
                d = math.dist(sj.pos, tgt)
                if enter_volc:
                    dh = math.hypot(sj.pos[0], sj.pos[2])
                    tyaw = int(math.atan2(-sj.pos[0], -sj.pos[2]) * 32768.0 / math.pi)
                    herr = (yaw_diff(sj.yaw, tyaw) / 32768.0) * 600.0 if dh > 300 else 0.0
                    # Ride straight up Volcano cone ON SHELL and jump into crater!
                    sc = dh + herr - 2.5 * sj.fvel - (0.6 * sj.pos[1] if dh < 1100 else 0.0)
                else:
                    c_rew = -1500.0 * (sj.coins - start_c)
                    slow_p = max(0.0, 35.0 - sj.fvel) * 18.0
                    r_volc = math.hypot(sj.pos[0], sj.pos[2])
                    volc_p = max(0.0, 1300.0 - r_volc) * 4.0
                    tyaw = int(math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2]) * 32768.0 / math.pi)
                    herr = (yaw_diff(sj.yaw, tyaw) / 32768.0) * 1400.0
                    sc = d + herr + c_rew - 3.0 * sj.fvel + slow_p + volc_p
                bkey = (sj.coins, int(sj.pos[0]//grid), int(sj.pos[1]//grid), int(sj.pos[2]//grid), sj.action == 0x20810446)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, sj.pos, sj.fvel, hp))
        if not cands:
            print(f'  [WARN] empty cands at step {step+1}', flush=True)
            break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
        if not enter_volc and cands[0][5] >= target_coins and (stop_on_coins or cands[0][4] <= stop_dist):
            print(f'  DONE leg in {step+1}f: c={cands[0][5]} hp=0x{cands[0][8]:x} d={cands[0][4]:.0f} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]}', flush=True)
            return (beam[0][1], beam[0][2], True)
        if step % 30 == 29:
            print(f'    step {step+1:3d}: c={cands[0][5]}/{target_coins} hp=0x{cands[0][8]:x} d={cands[0][4]:.0f} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]}', flush=True)
    C.restore_mutable(jp_gen, gj, beam[0][1]); sj.refresh_base()
    print(f'  Leg end ({max_steps}f): c={sj.coins}/{target_coins} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, target_xyz):.0f} pos={[round(x) for x in sj.pos]}', flush=True)
    return (beam[0][1], beam[0][2], False)

t0 = time.time()
all_extra = []

print('\n=== Leg 1: Grab 8th Red Coin ([-4400, 220, 1000], +2c -> 87c!) ===', flush=True)
ch_cur, seg, _ = shell_leg(ch_cur, (-4400, 220, 1000), 87, max_steps=110, B=24, stop_on_coins=True, grid=160)
all_extra.extend(seg)

# Fast-forward past FULL 8-red-coin star spawn cutscene
C.restore_mutable(jp_gen, gj, ch_cur); sj.refresh_base()
cs_pads = []
frozen_started = False
for _ in range(150):
    p0 = sj.pos
    gj.step_game(GamePad(0,0,0)); cs_pads.append(GamePad(0,0,0))
    moved = math.dist(p0, sj.pos) > 0.1
    if not moved:
        frozen_started = True
    elif frozen_started and moved:
        break
all_extra.extend(cs_pads)
ch_cur = C.dump_mutable(jp_gen, gj)
print(f'  Past 8-red cutscene (+{len(cs_pads)}f): c={sj.coins} pos={[round(x) for x in sj.pos]} blue_coin={get_blue_coin_pos()}', flush=True)

print('\n=== Leg 2a: Cruise far NORTH of Volcano to [0, 50, -3500] ===', flush=True)
ch_cur, seg, _ = shell_leg(ch_cur, (0, 50, -3500), 87, max_steps=190, B=24, stop_dist=700.0, grid=220)
all_extra.extend(seg)

print('\n=== Leg 2b: Grab Mr. I +5 Blue Coin ([6240, 132, -2940], +5c -> 92c!) ===', flush=True)
ch_cur, seg, _ = shell_leg(ch_cur, (6240, 132, -2940), 92, max_steps=260, B=28, track_blue=True, stop_on_coins=True, grid=160)
all_extra.extend(seg)

print('\n=== Leg 3a: Cruise to Volcano east rim [1200, 154, 0] (c=92, hp=0x880!) ===', flush=True)
ch_cur, seg, _ = shell_leg(ch_cur, (1200, 154, 0), 92, max_steps=220, B=24, stop_dist=400.0, grid=180)
all_extra.extend(seg)

print('\n=== Leg 3b: Ride ON SHELL up Volcano cone into crater [0, 350, 0] -> 22.2 (c=92, hp=0x880!) ===', flush=True)
ch_cur, seg, ok_v = shell_leg(ch_cur, (0, 350, 0), 92, max_steps=110, B=32, enter_volc=True, grid=128)
all_extra.extend(seg)

C.restore_mutable(jp_gen, gj, ch_cur); sj.refresh_base()
print(f'\nPre-Volcano total ({time.time()-t0:.1f}s): f={len(pads_init)+len(all_extra)} (+{len(pads_init)+len(all_extra)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x} pos={[round(x) for x in sj.pos]}', flush=True)

if sj.level == 22 and sj.area == 2 and sj.coins == 92:
    pre_volc = pads_init + all_extra
    tail = []
    for k in range(600):
        p = pads_u[67595 + k]
        gj.step_game(p); tail.append(p)
        if sj.stars == 58 and sj.level == 6 and sj.area == 3:
            break
    lll_mask = gj.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
    sf = struct.unpack_from('<I', gj.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
    rng = struct.unpack_from('<H', gj.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
    full = pre_volc + tail
    dur = len(full) - 94371
    print(f'Spliced 7310M Volcano: len={len(full)} (dur={dur}f, delta={dur-2233:+d}f) z={sj.level}.{sj.area} st={sj.stars} lll=0x{lll_mask:02x} sf=0x{sf:x} pos={[round(x,1) for x in sj.pos]} rng=0x{rng:04x}')
    if sj.stars == 58 and sj.level == 6 and sj.area == 3 and lll_mask == 0x7f:
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        C.save_m64(out_p, hdr52, full)
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in full: gj2.step_game(p)
        lll2 = gj2.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
        sf2 = struct.unpack_from('<I', gj2.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
        rng2 = struct.unpack_from('<H', gj2.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
        assert full[:len(pads52)] == pads52 and sj2.stars == 58 and sj2.level == 6 and sj2.area == 3 and lll2 == 0x7f and sf2 == 0x1900012f
        print(f'\n*** 100% FRAME-0 VERIFIED V053_OPT #2!! dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) rng=0x{rng2:04x} ***')
