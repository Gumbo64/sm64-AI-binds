"""Reproduce the two-input exit turn on the archived US k42 harvest.

This export uses the original, synchronous landing. The separate Rust test
covers natural and diagnostic timer changes. No states are imported here.
"""
import argparse
from pathlib import Path

from jp_port import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

ROOT = Path("/workspaces/sm64-combined")
NOTES = ROOT / "sm64-AI-binds/venturi/runs/ds_swarm/shared_notes"
SOURCE = NOTES / "astra_k42_pre1714_red6_101834_95c_cf4.m64"
OUTPUT = NOTES / "astra_us_sl_staggered_red6_101834_cf4.m64"


def orange_six(state):
    for i in range(240):
        obj = jc.US["gObjectPool"] + i * jc.OBJECT_SIZE
        if (jc.read_i16(state.base, obj + jc.OBJ_activeFlags)
                and jc.read_u32(state.base, obj + jc.OBJ_behavior) == 0x7FB770
                and jc.read_u32(state.base, obj + jc.OBJ_oBehParams) == 0x60000):
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", action="store_true", help="write the verified prefix")
    args = parser.parse_args()
    hdr, pads = jc.load_m64(SOURCE)
    if len(pads) != 101834 or any(p.button for p in pads[-2:]):
        raise ValueError("unexpected source tail")
    pads[101832] = pads[101833] = GamePad(0, 85, 84)
    gen = SM64GameGenerator((ROOT / "sm64-binds/WASM/sm64_headless.us.wasm").read_bytes())
    game = gen.create_game()
    s = jc.FastState(game, jc.US)
    for f, pad in enumerate(pads, 1):
        game.step_game(pad)
        if f >= 100990 and (s.level, s.area, s.camera_selection_flags & 4) != (10, 1, 4):
            raise ValueError(f"wrong area or camera at {f}")
        if f >= 101628:
            if not s.action & 0x10000 or s.red_coins != (6 if f == 101834 else 5):
                raise ValueError(f"shell or red mismatch at {f}")
            if orange_six(s) != (f == 101834):
                raise ValueError(f"unexpected orange number at {f}")
        if f == 101833 and s.coins != 93:
            raise ValueError("incomplete harvest")
    if (s.stars, s.coins) != (89, 95):
        raise ValueError("unexpected final counts")
    print(f"f{f} orange 6, {s.coins} coins, {s.stars} stars, {s.pos}")
    if args.export:
        if OUTPUT.exists():
            raise FileExistsError(OUTPUT)
        jc.save_m64(OUTPUT, hdr, pads, rom="us")
        print(OUTPUT)


if __name__ == "__main__":
    main()
