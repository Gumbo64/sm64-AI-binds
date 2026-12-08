#!/usr/bin/env python3
"""1) Generate clean continuous JP seed v053_rel451_22c.m64 (from chain/v052.m64, +739f, 22c riding shell fv=66!).
   2) Build V053 LLL:100c+S5 atlas from #149's updated star120_jp.json."""
import sys, os, json, copy, math
from pathlib import Path
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = Path('/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2')
OUT_SCRIPTS = BASE / 'tools/old_star_opt/scout-1'
OUT_RUNS = BASE / 'runs/old_star_opt/scout-1'

# --- Part 1: Build clean v053_rel451_22c.m64 (exact task-279 beam to rel=451, 22c, fv=66!) ---
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr_j, pads_j = C.load_m64(str(BASE / 'tools/jp_port/chain/v052.m64'))
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_j: gj.step_game(p)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(65947): gu.step_game(pads_u[i])

spawn_u = 66234
def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

jp_pre = []
sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pre, jp_gen=jp_gen)
while True:
    if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
        if sess.u_idx - spawn_u == 275:
            break
    sess.step_once()

u_start = sess.u_idx
jp_start = C.dump_mutable(jp_gen, gj)
us_ref = {0: (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)}
for k in range(1, 220):
    gu.step_game(pads_u[u_start + k - 1])
    us_ref[k] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)

def solve_window(start_chunks, k0, k1, B=14):
    beam = [(0.0, start_chunks, [])]
    for k in range(k0, k1):
        up = pads_u[u_start + k]
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[k + 1]
        opts = [up]
        if up.stick_x != 0 or up.stick_y != 0:
            for da in (-4096, -2400, -1800, -1200, -600, -256, 256, 600, 1200, 2400, 4096):
                opts.append(rot_pad(up, da))
            for dsx, dsy in [(-15,0),(15,0),(0,-15),(0,15),(-5,0),(5,0),(0,-5),(0,5)]:
                opts.append(GamePad(up.button, clamp(up.stick_x+dsx), clamp(up.stick_y+dsy)))
        seen_p = set(); uopts = []
        for o in opts:
            pk = (o.button, o.stick_x, o.stick_y)
            if pk not in seen_p: seen_p.add(pk); uopts.append(o)
        cands = []
        for _, ch, pl in beam:
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if (sj.level, sj.area) != (ulv, uar): sc = 50000.0
                else:
                    sc = math.dist(sj.pos, upos) + 6.0*abs(sj.fvel-ufv) + 0.3*yaw_diff(sj.yaw, uyaw)/200.0 + (0.0 if sj.action==uact else 300.0) + max(0, uc-sj.coins)*150.0 + (2000.0 if (ufv>40 and sj.fvel<30) else 0.0)
                bkey = (int(sj.pos[0]//2), int(sj.pos[1]//4), int(sj.pos[2]//2), sj.coins, sj.action)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o]))
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
    return beam[0]

cur_ch = jp_start; cur_k = 0; all_pads = list(jp_pre); target_k = 452 - 275
while cur_k < target_k:
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    hist = [(cur_k, cur_ch)]; div_k = None
    while cur_k < target_k:
        up = pads_u[u_start + cur_k]; gj.step_game(up); cur_k += 1; all_pads.append(up)
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[cur_k]
        ch_now = C.dump_mutable(jp_gen, gj); hist.append((cur_k, ch_now))
        if len(hist) > 15: hist.pop(0)
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        if d > 2.5 or sj.action != uact or sj.coins < uc or (ufv > 40 and sj.fvel < ufv - 5.0):
            div_k = cur_k; break
        cur_ch = ch_now
    if div_k is None: break
    bk_k, bk_ch = hist[max(0, len(hist) - 10)]
    del all_pads[-(cur_k - bk_k):]
    end_k = min(target_k, div_k + 16)
    _, new_ch, new_pads = solve_window(bk_ch, bk_k, end_k, B=14)
    all_pads.extend(new_pads); cur_ch = new_ch; cur_k = end_k

C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
seed_path = OUT_RUNS / 'v053_seed_rel452_23c.m64'
C.save_m64(str(seed_path), hdr_j, pads_j + all_pads)
print(f'Saved {seed_path}: total_f={len(pads_j)+len(all_pads)} (+{len(all_pads)}f from v052) z={sj.level}.{sj.area} c={sj.coins} rc={sj.red_coins} st={sj.stars} fv={sj.fvel:.1f} act=0x{sj.action:x}')

# --- Part 2: Build V053 atlas from #149's updated star120_jp.json ---
star120 = json.loads((BASE / 'oss2/atlases/star120_jp.json').read_text())
by_name = {c['name']: c for c in star120['atlas']['children']}
core = [copy.deepcopy(by_name[n]) for n in ('Busy', 'Dialog', 'SaveMenu', 'ActSelect')]

lll = copy.deepcopy(by_name['Course_LLL'])
lll['params']['min_stars'] = 0
lll['params']['max_stars'] = 120
lll['params']['require_100c_first'] = True
lll['params']['stage_bonus'] = 42
lll['params']['directive_weights'] = {
    'Coins::ClusterTour': 28.0,
    'Coins::Reach100': 24.0,
    'Coins::Milestone': 16.0,
    'Coins::Spawn100NearStar': 32.0,
    'TwoStar::CoinRun': 24.0,
    'CoinFormation::Sweep': 16.0,
    'Shell::Ride': 18.0,
    'RedCoin::Next': 18.0,
    'WarpHole::Enter': 14.0,
    'Star::Collect': 2.0,
    'Mission::ReachStar': 0.0,
    'Mission::ReachRedCoinStar': 0.0,
    'BigBully::PushOff': 0.0,
}
lll['params']['directive_rules'] = [
    {
        'has_100c': False,
        'max_coins': 84,
        'weights': {
            'Coins::ClusterTour': 32.0,
            'Coins::Reach100': 28.0,
            'Coins::Milestone': 18.0,
            'TwoStar::CoinRun': 28.0,
            'CoinFormation::Sweep': 18.0,
            'Shell::Ride': 20.0,
            'RedCoin::Next': 16.0,
            'WarpHole::Enter': 0.0,
            'Star::Collect': 0.0,
            'Mission::ReachStar': 0.0,
            'Mission::ReachRedCoinStar': 0.0,
            'BigBully::PushOff': 0.0,
        },
    },
    {
        'has_100c': False,
        'min_coins': 85,
        'max_coins': 99,
        'weights': {
            'Coins::ClusterTour': 28.0,
            'Coins::Reach100': 28.0,
            'Coins::Spawn100NearStar': 32.0,
            'TwoStar::CoinRun': 24.0,
            'Shell::Ride': 16.0,
            'WarpHole::Enter': 26.0,
            'Star::Collect': 0.0,
            'Mission::ReachStar': 0.0,
            'Mission::ReachRedCoinStar': 0.0,
            'BigBully::PushOff': 0.0,
        },
    },
    {
        'has_100c': False,
        'min_coins': 100,
        'weights': {
            'Star::Collect': 45.0,
            'WarpHole::Enter': 0.0,
        },
    },
    {
        'has_100c': True,
        'weights': {
            'WarpHole::Enter': 40.0,
            'Shell::Ride': 12.0,
            'Star::Collect': 0.0,
            'Coins::ClusterTour': 0.0,
            'Coins::Reach100': 0.0,
            'RedCoin::Next': 0.0,
            'BigBully::PushOff': 0.0,
        },
    },
]

volc = copy.deepcopy(by_name['Course_LLL_Volcano'])
volc['params']['min_stars'] = 0
volc['params']['max_stars'] = 120
volc['params']['require_100c_first'] = True
volc['params']['stage_bonus'] = 46
volc['params']['directive_weights'] = {
    'Lll::VolcanoShortcut': 28.0,
    'Coins::ClusterTour': 24.0,
    'Coins::Reach100': 28.0,
    'Coins::Spawn100NearStar': 36.0,
    'TwoStar::CoinRun': 24.0,
    'Pole::Climb': 18.0,
    'Platform::Ride': 16.0,
    'Platform::Board': 16.0,
    'Star::Collect': 4.0,
    'Mission::ReachStar': 18.0,
}
volc['params']['directive_rules'] = [
    {
        'has_100c': False,
        'max_coins': 99,
        'weights': {
            'Coins::ClusterTour': 32.0,
            'Coins::Reach100': 32.0,
            'Coins::Spawn100NearStar': 36.0,
            'TwoStar::CoinRun': 28.0,
            'CoinFormation::Sweep': 20.0,
            'Lll::VolcanoShortcut': 18.0,
            'Pole::Climb': 14.0,
            'Star::Collect': 0.0,
            'Mission::ReachStar': 0.0,
        },
    },
    {
        'has_100c': False,
        'min_coins': 100,
        'weights': {
            'Star::Collect': 48.0,
        },
    },
    {
        'has_100c': True,
        'weights': {
            'Lll::VolcanoShortcut': 36.0,
            'Mission::ReachStar': 36.0,
            'Star::Collect': 44.0,
            'Pole::Climb': 20.0,
            'Platform::Ride': 16.0,
            'Platform::Board': 16.0,
            'Coins::ClusterTour': 0.0,
            'Coins::Reach100': 0.0,
        },
    },
]

bsmt = copy.deepcopy(by_name['Basement_33to74'])
bsmt['params']['min_stars'] = 58
bsmt['params']['max_stars'] = 120
bsmt['params']['stage_bonus'] = 55

atlas = copy.deepcopy(star120)
atlas['name'] = 'Opt_V053_LLL_100c_S5_JP'
atlas['version'] = 'jp'
atlas['atlas']['name'] = 'Opt_V053_LLL_Atlas'
atlas['atlas']['children'] = core + [lll, volc, bsmt]
atlas_path = OUT_SCRIPTS / 'v053_lll_100c_s5.json'
atlas_path.write_text(json.dumps(atlas, indent=2))
print('Saved', atlas_path)
