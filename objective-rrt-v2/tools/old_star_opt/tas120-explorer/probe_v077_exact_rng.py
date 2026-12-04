#!/usr/bin/env python3
"""Probe US 7310M exact-RNG (L13A2 rng=0x8a22) replay of V077 THI:100c+S3 on live JP WASM!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in jp_v076: g.step_game(p)
    at_off = jc.JP["gMarioStates"] + 0x1A
    gt_off = jc.JP["gGlobalTimer"]
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 12  # THI = course 13 -> index 12
    print(f"chain/v076 end ({len(jp_v076)}f): L{s.level}A{s.area} st={s.stars} cs_thi=0x{ctypes.c_uint8.from_address(s.base+cs_addr).value:02x} act=0x{s.action:x} at={ctypes.c_uint16.from_address(s.base+at_off).value} rng=0x{s.rng:04x} gt={ctypes.c_uint32.from_address(s.base+gt_off).value}", flush=True)

    # Check if US hub pads 94300..94629 enter L13A2 from chain/v076!
    # First check alignment: US f=94300 was L6A2 act=0x192d at=0!
    at0 = ctypes.c_uint16.from_address(s.base + at_off).value
    # Advance US hub from 94300 + at0 to 94629!
    hub_start = 94300 + at0
    for ui in range(hub_start, 94629):
        g.step_game(us_pads[ui])
    print(f"After US hub ({94629-hub_start}f): L{s.level}A{s.area} act=0x{s.action:x} rng=0x{s.rng:04x} gt={ctypes.c_uint32.from_address(s.base+gt_off).value}", flush=True)

    # Set L13A2 rng = 0x8a22 (diagnostic!) and replay US V077 course pads 94629..96900 with JP dialog sync!
    sn_l13a2 = jc.dump_mutable(jp_gen, g)
    # US dialog frame ranges (1-indexed f):
    #   DIALOG_09: US enters f=95755, closes f=95794 (39f)
    #   DIALOG_31: US enters f=96493, closes f=96523 (30f)
    #   DIALOG_13: US enters f=96741, closes f=96762 (21f)
    us_dlg_end = {9: 95794, 31: 96523, 13: 96762}

    # Test with base GT AND with exact US GT (94630)!
    for gt_mode, gt_val in [("natural_gt", None), ("us_gt_94630", 94630)]:
        jc.restore_mutable(jp_gen, g, sn_l13a2); s.refresh_base()
        ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x8A22
        if gt_val is not None:
            ctypes.c_uint32.from_address(s.base + gt_off).value = gt_val
        print(f"\n=== Replay V077 @ 0x8a22 ({gt_mode}, gt={ctypes.c_uint32.from_address(s.base+gt_off).value}) ===", flush=True)
        ui = 94629
        f_in = 0
        prev_l, prev_a, prev_d, prev_st = s.level, s.area, s.dialog, s.stars
        dlgs_synced = set()
        while ui < 96910 and f_in < 2600:
            # Handle JP dialog sync cleanly: when JP enters a known dialog, advance JP pressing A/B until dialog closes,
            # then snap ui to the exact US close frame!
            if s.dialog in us_dlg_end and s.dialog not in dlgs_synced:
                did = s.dialog
                dlgs_synced.add(did)
                d_start_f = f_in
                d_start_ui = ui
                dk = 0
                while s.dialog == did and dk < 120:
                    # For DIALOG_09 (Koopa yes/no!), A selects "Yes" (option 0) once choice appears!
                    p = GamePad(0x8000 if (dk % 2 == 0) else 0, 0, 0)
                    g.step_game(p); f_in += 1; dk += 1
                print(f"  SYNC DIALOG_{did:02d}: JP={dk}f (US={us_dlg_end[did]-d_start_ui}f, delta={dk-(us_dlg_end[did]-d_start_ui):+d}f) @ f_in={f_in} ui->{us_dlg_end[did]} st={s.stars} c={s.coins} rng=0x{s.rng:04x}", flush=True)
                ui = us_dlg_end[did]
                prev_d = s.dialog
                continue
            p = us_pads[ui]
            g.step_game(p); f_in += 1; ui += 1
            if (s.level, s.area) != (prev_l, prev_a) or s.stars != prev_st or (s.dialog >= 0 and s.dialog != prev_d):
                print(f"  f_in={f_in:4d} (ui={ui}): L{s.level:2d}A{s.area} st={s.stars} c={s.coins:3d} dlg={s.dialog:3d} act=0x{s.action:8x} rng=0x{s.rng:04x} pos=({s.pos[0]:7.1f},{s.pos[1]:6.1f},{s.pos[2]:7.1f})", flush=True)
                prev_l, prev_a, prev_d, prev_st = s.level, s.area, s.dialog, s.stars
            if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
                cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
                print(f">>> V077 COMPLETE ({gt_mode})!! course={f_in}f (US=2266f, delta={f_in-2266:+d}f!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} <<<", flush=True)
                break
        else:
            print(f"  ENDED @ f_in={f_in} ui={ui}: L{s.level}A{s.area} st={s.stars} c={s.coins} pos={tuple(round(v,1) for v in s.pos)} rng=0x{s.rng:04x}", flush=True)


if __name__ == "__main__":
    main()
