"""Replay the v136/v135 THI race and fixed input transplants. Optionally write SL prefixes for verification."""
import argparse
import csv
import struct
from pathlib import Path

from jp_slack_trials import BASE, BASE_SHA, US, US_SHA, checked
from jp_port import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

JP_START = 95767
US_START = 94673
# Castle return, level load, first gameplay state for v136.
VISITS = {
    71: (95394, 95723, 95767), 72: (98110, 98374, 98418),
    73: (99701, 100030, 100074), 74: (100892, 101243, 101290),
    75: (101632, 101884, 101928), 76: (102199, 102451, 102495),
    77: (102968, 103220, 103264), 78: (103724, 103976, 104020),
}


def cuts(jp, us):
    j = jp[JP_START:98110]
    u = us[US_START:96895]
    yield 'direct', u
    yield 'dialog', j[:1208] + u[1203:]
    yield 'stomp', j[:1259] + u[1253:]


def koopa(s):
    """Locate the THI racer by spawn parameters, independent of pool order."""
    for i in range(jc.OBJECT_COUNT):
        off = s.A['gObjectPool'] + i * jc.OBJECT_SIZE
        if (jc.read_i16(s.base, off + jc.OBJ_activeFlags)
                and jc.read_u32(s.base, off + jc.OBJ_oBehParams) == 0x02030000):
            return off
    raise ValueError('THI racer absent')


def row(s, t, racer):
    data = dict(t=t, level=s.level, area=s.area, stars=s.stars, coins=s.coins,
                action=hex(s.action), stop=hex(s.time_stop), cf=s.camera_selection_flags,
                rng=hex(s.rng), gt=s.gt, x=s.pos[0], y=s.pos[1], z=s.pos[2], speed=s.fvel)
    if racer is not None:
        parent = jc.read_u32(s.base, racer + jc.OBJ_parentObj)
        if jc.object_slot(s.A['gObjectPool'], parent) is None:
            raise ValueError('Invalid racer parent')
        data.update(kspeed=jc.read_f32(s.base, racer + jc.OBJ_oForwardVel),
                    sub=jc.read_i32(s.base, racer + jc.OBJ_oSubAction),
                    race=jc.read_i32(s.base, racer + jc.OBJ_oAction),
                    agility=jc.read_f32(s.base, racer + 0xf4),
                    flag=jc.read_i32(s.base, parent + 0xfc) if t >= 1142 else None,
                    kx=jc.read_f32(s.base, racer + jc.OBJ_oPosX),
                    kz=jc.read_f32(s.base, racer + jc.OBJ_oPosZ))
    return data


def trace(game, s, pads, path):
    from seed_census import _objects
    from live_geom_analyzer import behavior_names
    names = behavior_names(path.stem) if path.stem in ('jp', 'us') else {}
    racer = None
    with path.open('w', newline='') as file:
        for t in range(len(pads)+1):
            if t == 1000:
                racer = koopa(s)
            if s.level != 13 or s.area != 1:
                racer = None
            data = row(s, t, racer)
            if names and t in (1226, 1232, 1253, 1259, 1270, 1275, 1294, 1528, 1616, 1656, 1721):
                center = (data['kx'], jc.read_f32(s.base, racer + jc.OBJ_oPosY), data['kz']) if t > 1300 else s.pos
                near = _objects(s, center, 700)
                print(path.stem, t, [(names.get(v['bhv']), round(v['dist']))
                                    for v in near.values() if names.get(v['bhv'])
                                    in ('bhvBowlingBall','bhvGoomba','bhvBlueCoinJumping')])
            if not t:
                writer = csv.DictWriter(file, [*data, 'race', 'agility', 'flag', 'kx', 'kz', 'kspeed', 'sub'])
                writer.writeheader()
            writer.writerow(data)
            if not data['cf'] & 4:
                raise ValueError(f'Camera mode changed at {path} +{t}')
            if t < len(pads):
                game.step_game(pads[t])
    print(path.stem, s.level, s.area, s.stars, s.coins, hex(s.rng), s.gt)


def absorb(game, part, ref, start, stop, delay):
    """Feed US checkpoints to the existing JP absorber, accounting for star order."""
    from midlevel_0f import _absorb_worker, parse_modes
    from port_cf0_lockstep import _save_snap

    for p in part[:start]:
        game.step_game(p)
    target = ref[stop-delay]
    checkpoint = (13, 1, int(target['stars'])+1, int(target['coins']),
                  tuple(float(target[k]) for k in 'xyz'), int(target['action'], 16))
    raw = [(p.button, p.stick_x, p.stick_y) for p in part[start:stop]]
    hits, tested = _absorb_worker((
        'jp', start, stop, list(range(start, stop)), _save_snap(game), raw,
        {stop: checkpoint}, 4, True, parse_modes('all'), (), 100., True))
    print('absorb', start, stop, 'tested', tested, 'best', hits[:1], flush=True)


def archived(root, source):
    """Find JP THI segments using an exact 64-input anchor, deduplicate by payload."""
    anchor = source[800:1056]
    for path in sorted(root.rglob('*.m64')):
        try:
            if not 375000 <= path.stat().st_size <= 650000:
                continue
            raw = path.read_bytes()
        except OSError as error:
            print('skipped', path, error)
            continue
        if len(raw) < 1024 or raw[0xe8] != ord('J'):
            continue
        data = raw[1024:]
        at = data.find(anchor)-800
        if at < 0 or at % 4 or data.find(anchor, at+801) >= 0:
            continue
        segment = data[at:at+2343*4]
        if len(segment) == 2343*4:
            yield path, segment


def donors(notes, game, s, reset):

    seen = set()
    count = 0
    for path, data in archived(notes.parents[1], (notes / BASE).read_bytes()[1024+JP_START*4:]):
        count += 1
        if data in seen:
            continue
        seen.add(data)
        reset()
        first = {}
        for t, pad in enumerate(struct.iter_unpack('>Hbb', data), 1):
            game.step_game(GamePad(*pad))
            if not s.camera_selection_flags & 4:
                break
            if s.stars > 85:
                first.setdefault(s.stars, t)
        print('donor', path, t, first, s.coins, s.level, s.camera_selection_flags)
    print('archive', count, 'unique', len(seen))


def sl_trials(jp, us, donor):
    hub = jp[100892:101243]
    selector = jp[101243:101269] + jp[101272:101290]
    play = us[103395:103623]
    exit_pads = jp[101519:104020]
    yield 'hub', us[100626:100968] + jp[101243:104020]
    yield 'selector', hub + selector + jp[101290:104020]
    yield 'play', jp[100892:101290] + play + exit_pads
    yield 'hub-selector', us[100626:100968] + selector + jp[101290:104020]
    # Retain v136 camera buttons at each gameplay offset, including R on input 227.
    jp_play = [GamePad((d.button & ~0x1f) | (j.button & 0x1f), d.stick_x, d.stick_y)
               for d, j in zip(donor[103624:103852], jp[101290:101518], strict=True)]
    yield 'jp-play', us[100626:100968] + selector + jp_play + exit_pads
    yield 'combined', us[100626:100968] + selector + play + exit_pads


def sl_check(gen, game, s, jp, us, donor, out, header):
    snap = jc.dump_mutable(gen, game)
    for name, part in sl_trials(jp, us, donor):
        jc.restore_mutable(gen, game, snap)
        events = []
        for t, pad in enumerate(part, 1):
            old = s.level, s.stars
            game.step_game(pad)
            if not s.camera_selection_flags & 4:
                raise ValueError(f'{name} camera change at {t}')
            if old != (s.level, s.stars):
                events.append((t, s.level, s.stars))
        if out and (s.level, s.area, s.stars) == (10, 1, 93) and name in ('hub-selector', 'jp-play'):
            jc.save_m64(out / f'{name}.m64', header, jp[:100892] + part)
        print('SL', name, len(part), events, s.level, s.area, hex(s.rng), s.gt % 64)
        if s.stars == 93:
            for pad in jp[104020:105408]:
                game.step_game(pad)
            print('SL-end', name, s.level, s.area, s.stars, s.coins)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('notes', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--absorb', action='store_true')
    parser.add_argument('--archive', action='store_true', help='Replay matching segments under runs/')
    parser.add_argument('--sl-prefix', action='store_true')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    from venturi_cli import WASM

    def load(name, digest):
        checked(args.notes / name, digest)
        return jc.load_m64(str(args.notes / name))[1]

    jp, us = load(BASE, BASE_SHA), load(US, US_SHA)
    donor = load('sl_s1_v45_minus1f_prefix103852.m64',
                 '997ba0ef2c4ac009d495af5a6ca5a30a2263c7dfa8b51b2bb4f29f17b1d80c53')
    # Keep JP live after both traces to reuse its unmodified spawn state.
    for rom, pads, start, end in [('us', us, US_START, 96895), ('jp', jp, JP_START, 98110)]:
        gen = SM64GameGenerator(Path(WASM[rom]).read_bytes())
        game = gen.create_game()
        s = jc.FastState(game, getattr(jc, rom.upper()))
        for p in pads[:start]:
            game.step_game(p)
        snap = jc.dump_mutable(gen, game)
        if rom == 'us':
            us_gen, us_game, us_snap = gen, game, snap
        trace(game, s, pads[start:end], args.out / f'{rom}.csv')
    checkpoints = {f for visit in VISITS.values() for f in visit}
    jc.restore_mutable(gen, game, snap)
    for f in range(JP_START, 105409):
        if f == 100892:
            hub = jc.dump_mutable(gen, game)
            sl_check(gen, game, s, jp, us, donor, args.out if args.sl_prefix else None,
                     (args.notes / BASE).read_bytes()[:1024])
            jc.restore_mutable(gen, game, hub)
        if f in checkpoints or f == 105408:
            print(f, s.level, s.area, s.stars, hex(s.rng), s.gt, s.gt % 64, s.camera_selection_flags)
        if not s.camera_selection_flags & 4:
            raise ValueError(f'Camera mode changed at {f}')
        game.step_game(jp[f])

    def reset():
        jc.restore_mutable(gen, game, snap)

    for gain in (None, (0.45, 2.0, 65.0)):
        reset()
        jc.restore_mutable(us_gen, us_game, us_snap)
        session = jc.LockstepSession(us_game, US_START, game, us, jp_gen=gen,
                                     prev_jp_btn=jp[JP_START-1].button, pd_gain=gain)
        for _ in range(2500):
            if session.u_idx >= 96895 or len(session.jp_pads) >= 2343:
                break
            session.step_once()
        print('lockstep', gain, session.u_idx, len(session.jp_pads), s.stars, s.coins)
        reset()
        trace(game, s, session.jp_pads, args.out / ('pd.csv' if gain else 'sync.csv'))

    if args.archive:
        donors(args.notes, game, s, reset)
    with (args.out / 'us.csv').open() as file:
        ref = list(csv.DictReader(file))
    for name, part in cuts(jp, us):
        jc.restore_mutable(gen, game, snap)
        trace(game, s, part, args.out / f'{name}.csv')
        if args.absorb and name in ('dialog', 'stomp'):
            reset()
            delay = 5 if name == 'dialog' else 6
            absorb(game, part, ref, 1203+delay, 1275+delay, delay)


if __name__ == '__main__':
    main()
