#!/usr/bin/env python3
"""ON-SHELL FULL-HP (0x880) 92c Volcano Solver from v053_slip_best_85c.m64[:95875] (+1504f, 77c, hp=0x880):
Waypoints (all ON SHELL, zero lava damage!):
  1. 5-coin line [5676, 235, 1210] -> [5546, 382, 1045] (+5c -> 82c)
  2. 5-coin line [3357, 36, 548] -> [2727, 30, 410] (+5c -> 87c)
  3. 3 Volcano-ring coins [1200,200,0] -> [0,200,1200] -> [-1200,200,0] (+3c -> 90c)
  4. 8th Red Coin [-4400, 220, 1000] (+2c -> 92c!)
  5. Volcano hole [0, 102, 0] -> enter 22.2 with c=92, hp=0x880!
  6. Verbatim 7310M 579f Volcano Lockstep (u=67595..68179, d=0.00u) -> 58* @ 6.3!"""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads85 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_slip_best_85c.m64')
_, pads_u = C.load_m64(C.US_M64)

pads_init = pads85[:95875]
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_init: gj.step_game(p)
ch_cur = C.dump_mutable(jp_gen, gj)
print(f'Start f={len(pads_init)} (+{len(pads_init)-94371}f): c={sj.coins} hp=0x{gj.get_game_state().health:x} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]} act=0x{sj.action:x}', flush=True)

# 8 stick dirs + A jump options (on shell, steering is camera-relative!)
DIRS = [(0,127),(90,90),(127,0),(90,-90),(0,-127),(-90,-90),(-127,0),(-90,90)]
OPTS = [GamePad(0, sx, sy) for sx, sy in DIRS] + [GamePad(0x8000, sx, sy) for sx, sy in DIRS]

def shell_beam(start_ch, target_xyz, min_coins, max_steps=95, B=24, arrive_dist=180.0, enter_volc=False, require_shell=True):
    C.restore_mutable(jp_gen, gj, start_ch); sj.refresh_base()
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
                if require_shell and sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                if not enter_volc and sj.coins > 92: continue  # stay exact at <=92c!
                if sj.fvel < 15.0 and require_shell: continue
                hp = gj.get_game_state().health
                if hp < 0x380: continue
                d = math.dist(sj.pos, target_xyz)
                # Reward reaching coin target + approaching waypoint + keeping speed!
                c_bonus = -500.0 * min(sj.coins, min_coins)
                sc = d + c_bonus - 2.0 * sj.fvel
                bkey = (sj.coins, int(sj.pos[0]//96), int(sj.pos[1]//96), int(sj.pos[2]//96), sj.action == 0x20810446)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, sj.pos, sj.fvel))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
        if not enter_volc and cands[0][5] >= min_coins and cands[0][4] <= arrive_dist:
            print(f'  Reached {target_xyz} in {step+1}f: c={cands[0][5]} d={cands[0][4]:.0f} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]}', flush=True)
            return (beam[0][1], beam[0][2], True)
        if step % 25 == 24:
            print(f'    step {step+1:2d}: best c={cands[0][5]}/{min_coins} d={cands[0][4]:.0f} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]}', flush=True)
    C.restore_mutable(jp_gen, gj, beam[0][1]); sj.refresh_base()
    print(f'  Segment end ({max_steps}f): c={sj.coins}/{min_coins} d={math.dist(sj.pos, target_xyz):.0f} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]}', flush=True)
    return (beam[0][1], beam[0][2], False)

all_extra = []
waypoints = [
    ('5-coin arch [5676,235,1210]', (5676, 235, 1210), 80, 50, 260.0),
    ('5-coin arch end [5546,382,1045]', (5546, 382, 1045), 82, 35, 300.0),
    ('5-coin line start [3357,36,548]', (3357, 36, 548), 84, 65, 280.0),
    ('5-coin line end [2727,30,410]', (2727, 30, 410), 87, 35, 280.0),
    ('Volcano ring 1 [1200,200,0]', (1200, 200, 0), 88, 50, 250.0),
    ('Volcano ring 2 [0,200,1200]', (0, 200, 1200), 89, 50, 250.0),
    ('Volcano ring 3 [-1200,200,0]', (-1200, 200, 0), 90, 50, 250.0),
    ('8th Red Coin [-4400,220,1000]', (-4400, 220, 1000), 92, 90, 300.0),
]

t0 = time.time()
for label, tgt, mc, ms, ad in waypoints:
    print(f'\n--- {label} (target c>={mc}) ---', flush=True)
    ch_cur, seg, ok = shell_beam(ch_cur, tgt, mc, max_steps=ms, B=24, arrive_dist=ad)
    all_extra.extend(seg)

print('\n--- Final dive into Volcano [0, 350, 0] (c=92, hp>=0x380) ---', flush=True)
ch_cur, seg, ok = shell_beam(ch_cur, (0, 350, 0), 92, max_steps=130, B=28, enter_volc=True, require_shell=False)
all_extra.extend(seg)

C.restore_mutable(jp_gen, gj, ch_cur); sj.refresh_base()
print(f'\nTotal pre-Volcano ({time.time()-t0:.1f}s): f={len(pads_init)+len(all_extra)} (+{len(pads_init)+len(all_extra)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x} pos={[round(x) for x in sj.pos]}', flush=True)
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
    print(f'Spliced 7310M Volcano: len={len(full)} (+{len(full)-94371}f) z={sj.level}.{sj.area} st={sj.stars} lll=0x{lll_mask:02x} sf=0x{sf:x} pos={[round(x,1) for x in sj.pos]} rng=0x{rng:04x}')
    if sj.stars == 58 and sj.level == 6 and sj.area == 3 and lll_mask == 0x7f:
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        C.save_m64(out_p, hdr52, full)
        dur = len(full) - 94371
        print(f'\n*** JACKPOT!! SINGLE-TRIP ON-SHELL V053_OPT #2!! dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) ***')
