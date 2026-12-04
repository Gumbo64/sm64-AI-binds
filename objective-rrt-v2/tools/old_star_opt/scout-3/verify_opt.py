#!/usr/bin/env python3
"""Continuous Frame-0 JP WASM verifier + exact 26.1 ACT_STAR_DANCE_EXIT (0x192b) trimmer for V027 & V023."""
import os
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"


def verify_and_trim(in_m64, out_m64, prev_chain_m64, cur_chain_m64, us_len, req_stars, req_bbh_mask, target_lvl=26, target_area=1):
    hdr_prev, prev_pads = C.load_m64(prev_chain_m64)
    _, cur_pads = C.load_m64(cur_chain_m64)
    hdr_in, pads = C.load_m64(in_m64)

    # Check prefix match vs prev_chain_m64
    n_prev = len(prev_pads)
    mismatches = sum(
        1 for i in range(n_prev)
        if i >= len(pads)
        or pads[i].button != prev_pads[i].button
        or pads[i].stick_x != prev_pads[i].stick_x
        or pads[i].stick_y != prev_pads[i].stick_y
    )
    print(f"Prefix check vs {os.path.basename(prev_chain_m64)} ({n_prev}f): mismatches={mismatches}/{n_prev}")
    assert mismatches == 0, f"PREFIX MISMATCH: {mismatches}!"

    # Replay continuously from Frame 0 on baserom.jp.z64
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    first_exit = None
    first_idle = None
    for idx, p in enumerate(pads, 1):
        g.step_game(p)
        if idx > n_prev and sj.stars == req_stars and sj.level == target_lvl and sj.area == target_area:
            if (sj.course_stars[4] & req_bbh_mask) == req_bbh_mask:
                if first_exit is None and sj.action in (0x0000192b, 0x00001926, 0x00001307, 0x0c400201):
                    first_exit = (idx, sj.pos, sj.action, sj.rng, sj.course_stars[4])
                if first_idle is None and sj.action == 0x0c400201:
                    first_idle = (idx, sj.pos, sj.action, sj.rng, sj.course_stars[4])

    print(f"End of input ({len(pads)}f): lvl={sj.level}.{sj.area} st={sj.stars} bbh=0x{sj.course_stars[4]:02x} pos={tuple(round(x,1) for x in sj.pos)} act=0x{sj.action:08x} rng=0x{sj.rng:04x}")
    print(f"First clean hub exit (26.1): {first_exit}")
    print(f"First ACT_IDLE in hub (26.1): {first_idle}")
    assert first_exit is not None, "FAILED to reach target stars + bbh_mask in 26.1!"

    trim_f = first_exit[0]
    trimmed = pads[:trim_f]
    # Emit clean JP 0x400 header from prev_chain_m64 (CRC 0x4EAA3D0E / Country 0x004A)
    C.save_m64(out_m64, hdr_prev, trimmed)

    # Re-verify saved file from Frame 0!
    raw_hdr = open(out_m64, "rb").read(0x400)
    crc = struct.unpack_from("<I", raw_hdr, 0xE4)[0]
    cc = struct.unpack_from("<H", raw_hdr, 0xE8)[0]
    g2 = jp_gen.create_game()
    sj2 = C.FastState(g2, C.JP)
    _, chk_pads = C.load_m64(out_m64)
    for p in chk_pads:
        g2.step_game(p)
    old_len = len(cur_pads) - n_prev
    new_len = len(chk_pads) - n_prev
    old_delta = old_len - us_len
    new_delta = new_len - us_len
    saved = old_len - new_len
    print(f"\n=== VERIFIED {os.path.basename(out_m64)} ===")
    print(f"  Header: len=0x{len(raw_hdr):x} CRC=0x{crc:08x} country=0x{cc:04x} frames={len(chk_pads)}")
    print(f"  Prefix: {n_prev}/{n_prev} exact match (0 mismatches)")
    print(f"  End state: L{sj2.level}A{sj2.area} {sj2.stars}* bbh=0x{sj2.course_stars[4]:02x} pos={tuple(round(x,1) for x in sj2.pos)} act=0x{sj2.action:08x} rng=0x{sj2.rng:04x}")
    print(f"  Visit len: {old_len}f -> {new_len}f (US={us_len}f)")
    print(f"  Delta: {old_delta:+d}f -> {new_delta:+d}f (SAVED={saved:+d}f)")
    return saved, new_delta


if __name__ == "__main__":
    mode = sys.argv[1]
    in_m64 = sys.argv[2]
    out_m64 = sys.argv[3]
    if mode == "v027":
        verify_and_trim(
            in_m64, out_m64,
            os.path.join(OBRRT, "tools/jp_port/chain/v026.m64"),
            os.path.join(OBRRT, "tools/jp_port/chain/v027.m64"),
            us_len=2874, req_stars=32, req_bbh_mask=0x6f,
        )
    elif mode == "v023":
        verify_and_trim(
            in_m64, out_m64,
            os.path.join(OBRRT, "tools/jp_port/chain/v022.m64"),
            os.path.join(OBRRT, "tools/jp_port/chain/v023.m64"),
            us_len=1842, req_stars=27, req_bbh_mask=0x01,
        )
    else:
        raise ValueError(mode)
