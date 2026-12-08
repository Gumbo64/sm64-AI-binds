#!/usr/bin/env python3
"""Build refined V053 v2 atlas:
- min_stars=56 on Course_LLL & Course_LLL_Volcano (zero V048..V052 pollution!)
- require >=92c before WarpHole::Enter into Volcano (or finish 100c in A1!)
- Star::Collect=4.0 (NOT 44.0!) + Lll::VolcanoShortcut=48.0 + Pole::Climb=28.0 in Volcano has_100c:true!"""
import json, copy
from pathlib import Path

BASE = Path('/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2')
OUT = BASE / 'tools/old_star_opt/scout-1'
star120 = json.loads((BASE / 'oss2/atlases/star120_jp.json').read_text())
by_name = {c['name']: c for c in star120['atlas']['children']}
core = [copy.deepcopy(by_name[n]) for n in ('Busy', 'Dialog', 'SaveMenu', 'ActSelect')]

lll = copy.deepcopy(by_name['Course_LLL'])
lll['params']['min_stars'] = 56
lll['params']['max_stars'] = 58
lll['params']['require_100c_first'] = True
lll['params']['stage_bonus'] = 42
lll['params']['directive_weights'] = {
    'Coins::ClusterTour': 30.0,
    'Coins::Reach100': 24.0,
    'Coins::Milestone': 18.0,
    'Coins::Spawn100NearStar': 28.0,
    'TwoStar::CoinRun': 22.0,
    'CoinFormation::Sweep': 22.0,
    'Shell::Ride': 20.0,
    'RedCoin::Next': 18.0,
    'Bully::PushOff': 12.0,
    'WarpHole::Enter': 10.0,
    'Star::Collect': 2.0,
    'Mission::ReachStar': 0.0,
    'Mission::ReachRedCoinStar': 0.0,
    'BigBully::PushOff': 0.0,
}
lll['params']['directive_rules'] = [
    {
        'has_100c': False,
        'max_coins': 91,
        'weights': {
            'Coins::ClusterTour': 34.0,
            'Coins::Reach100': 26.0,
            'Coins::Milestone': 20.0,
            'TwoStar::CoinRun': 24.0,
            'CoinFormation::Sweep': 24.0,
            'Shell::Ride': 22.0,
            'RedCoin::Next': 18.0,
            'Bully::PushOff': 12.0,
            'WarpHole::Enter': 0.0,
            'Star::Collect': 0.0,
            'Mission::ReachStar': 0.0,
            'Mission::ReachRedCoinStar': 0.0,
            'BigBully::PushOff': 0.0,
        },
    },
    {
        'has_100c': False,
        'min_coins': 92,
        'max_coins': 99,
        'weights': {
            'Coins::ClusterTour': 32.0,
            'Coins::Reach100': 30.0,
            'Coins::Spawn100NearStar': 32.0,
            'TwoStar::CoinRun': 24.0,
            'CoinFormation::Sweep': 22.0,
            'Shell::Ride': 16.0,
            'WarpHole::Enter': 28.0,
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
            'Star::Collect': 48.0,
            'WarpHole::Enter': 0.0,
        },
    },
    {
        'has_100c': True,
        'weights': {
            'WarpHole::Enter': 48.0,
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
volc['params']['min_stars'] = 56
volc['params']['max_stars'] = 58
volc['params']['require_100c_first'] = True
volc['params']['stage_bonus'] = 46
volc['params']['progress'] = {'kind': 'axis', 'axis': 'y', 'offset': 0.0, 'step': 400.0, 'weight': 4}
volc['params']['directive_weights'] = {
    'Lll::VolcanoShortcut': 42.0,
    'Pole::Climb': 26.0,
    'Platform::Ride': 22.0,
    'Platform::Board': 22.0,
    'WallKick::Climb': 12.0,
    'Coins::ClusterTour': 24.0,
    'Coins::Reach100': 24.0,
    'Coins::Spawn100NearStar': 32.0,
    'TwoStar::CoinRun': 20.0,
    'Star::Collect': 4.0,
    'Mission::ReachStar': 10.0,
}
volc['params']['directive_rules'] = [
    {
        'has_100c': False,
        'max_coins': 99,
        'weights': {
            'Coins::ClusterTour': 34.0,
            'Coins::Reach100': 32.0,
            'Coins::Spawn100NearStar': 36.0,
            'TwoStar::CoinRun': 24.0,
            'CoinFormation::Sweep': 24.0,
            'Lll::VolcanoShortcut': 26.0,
            'Pole::Climb': 20.0,
            'Platform::Ride': 16.0,
            'Platform::Board': 16.0,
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
            'Lll::VolcanoShortcut': 48.0,
            'Pole::Climb': 28.0,
            'Platform::Ride': 24.0,
            'Platform::Board': 24.0,
            'WallKick::Climb': 14.0,
            'Mission::ReachStar': 10.0,
            'Star::Collect': 4.0,
            'Coins::ClusterTour': 0.0,
            'Coins::Reach100': 0.0,
            'Coins::Milestone': 0.0,
            'TwoStar::CoinRun': 0.0,
        },
    },
]

bsmt = copy.deepcopy(by_name['Basement_33to74'])
bsmt['params']['min_stars'] = 58
bsmt['params']['max_stars'] = 120
bsmt['params']['stage_bonus'] = 60

atlas = copy.deepcopy(star120)
atlas['name'] = 'Opt_V053_LLL_100c_S5_JP_v2'
atlas['version'] = 'jp'
atlas['atlas']['name'] = 'Opt_V053_LLL_v2_Atlas'
atlas['atlas']['children'] = core + [lll, volc, bsmt]
(OUT / 'v053_lll_100c_s5_v2.json').write_text(json.dumps(atlas, indent=2))
print('Wrote', OUT / 'v053_lll_100c_s5_v2.json')
