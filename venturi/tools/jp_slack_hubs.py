"""Report camera mode intervals and neutral L6 idle inputs after SL."""
import argparse
from pathlib import Path

from jp_postsl_splice import BASE, BASE_SHA, checked


def audit(notes):
    import venturi_cli as cli

    path = notes / BASE
    checked(path, BASE_SHA)
    _, pads = cli.read_m64(str(path))
    emu = cli.Emu("jp")
    state = emu.st
    clear = None
    neutral = []
    for i, pad in enumerate(pads):
        if (i >= 105408 and state.level == 6 and state.action == 0x0C400201
                and pad == (0, 0, 0)):
            neutral.append(i)
        emu.step(pad)
        if not state.camera_selection_flags & 4:
            if clear is None:
                clear = emu.frame
        elif clear is not None:
            print("cf clear", clear, emu.frame-1)
            clear = None
    if clear is not None:
        print("cf clear", clear, emu.frame)
    print("neutral L6 idle", neutral)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path)
    audit(parser.parse_args().notes)
