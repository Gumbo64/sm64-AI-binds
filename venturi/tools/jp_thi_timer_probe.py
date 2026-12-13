"""Diagnostic only. Vary the timer in memory, never write movies or snapshots."""
import argparse
import ctypes
import hashlib
from pathlib import Path

from jp_slack_trials import BASE_SHA, checked
from jp_thi100c import VISITS
from seed_census import _jc, _new_game, _poke, _snap_api


def probe(base, prefix):
    jc = _jc()
    save, restore = _snap_api()
    raw = checked(base, BASE_SHA)
    data = prefix.read_bytes()
    if data[1024:1024+4*100892] != raw[1024:1024+4*100892] or len(data) != 1024+4*104007:
        raise ValueError('Expected the 13-frame SL prefix from v136')
    print('Diagnostic only, SL prefix SHA256', hashlib.sha256(data).hexdigest())
    jp = jc.load_m64(str(base))[1]
    cut = jc.load_m64(str(prefix))[1]
    game, s = _new_game('jp')
    start = VISITS[72][0]
    for pad in jp[:start]:
        game.step_game(pad)
    snap = save(game)
    for shift, pads in [(-64, jp), (-51, cut + jp[104020:])]:
        restore(game, snap)
        _poke(s, 'gGlobalTimer', s.gt + shift, ctypes.c_uint32)
        spawn = len(pads) - (len(jp) - 104020)
        print('timer shift', shift)
        for f in range(start, len(pads)):
            if f in (100892, spawn, spawn+1388):
                print(f, s.level, s.area, s.stars, s.coins, hex(s.rng), s.gt % 64)
            game.step_game(pads[f])
            if not s.camera_selection_flags & 4:
                raise ValueError(f'Camera mode changed after input {f}')
            if f+1 == spawn+1388 and s.stars < 95:
                print('SL missed', s.stars, s.coins)
                break
            if s.level == 34 and s.action == 0x1909:
                print('Grand Star action on input count', f+1, s.stars, hex(s.rng), s.gt)
                break


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('prefix', type=Path)
    args = parser.parse_args()
    probe(args.base, args.prefix)
