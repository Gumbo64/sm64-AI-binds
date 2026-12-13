"""Rebase the archived THI early pickup onto v136 and check the second star."""
import argparse
from pathlib import Path

from jp_postsl_splice import BASE, BASE_SHA, checked, with_inputs
from jp_thi100c import JP_START

DONOR = 'jp_z12/thi_c29014_close87_v77/best.m64'
SHA = 'da6b8fb9e8221d86cb6281c4aa3e08483c113ddf963a7188a2d6b19a10986327'
PICKUP = JP_START + 2006


def rebase(base, donor, end):
    before = base[1024:1024+4*JP_START]
    segment = donor[1024+4*95799:]
    if not JP_START < end <= JP_START + len(segment)//4:
        raise ValueError('Outside the donor span')
    return with_inputs(base[:1024], before + segment[:4*(end-JP_START)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('notes', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    base = checked(args.notes / BASE, BASE_SHA)
    donor = checked(args.notes.parent / DONOR, SHA)
    from venturi_cli import Emu, read_m64
    emu = Emu('jp')
    pads = read_m64(str(args.notes / BASE))[1][:JP_START]
    pads += read_m64(str(args.notes.parent / DONOR))[1][95799:]
    old = None
    for f, pad in enumerate(pads, 1):
        emu.step(pad)
        if f < JP_START + 1776:
            continue
        s = emu.st
        if not s.camera_selection_flags & 4:
            raise ValueError(f'Camera changed at {f}')
        key = s.stars, s.coins, s.time_stop, s.level
        if key != old:
            print(f, key, hex(s.action), hex(s.rng))
            old = key
        if f == PICKUP and (s.stars != 86 or s.coins != 100):
            raise ValueError('Expected star 86 with 100 coins')
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'thi86.m64').write_bytes(rebase(base, donor, PICKUP))
    (args.out / 'follow.m64').write_bytes(rebase(base, donor, len(pads)))


if __name__ == '__main__':
    main()
