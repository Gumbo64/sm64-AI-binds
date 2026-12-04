#!/usr/bin/env python3
"""Trace nudge1294 raw_jp around rel=2200..2380 to pick the cleanest 93c + 8/8rc seed frame!"""
import json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_j, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))
    _, us_pads = C.load_m64(C.US_M64)

    u_sync = 55083
    j_sync = 75513

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:u_sync]: gu.step_game(p)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads42[:j_sync]: gj.step_game(p)

    sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < u_sync + 1294:
        sess.step_once()
    # Apply 1-frame nudge on rel=1294
    u_pad = us_pads[sess.u_idx]
    gu.step_game(u_pad); sess.u_idx += 1
    jp_p = GamePad(u_pad.button, max(-127, min(127, u_pad.stick_x - 4)), max(-127, min(127, u_pad.stick_y - 4)))
    gj.step_game(jp_p); sess.jp_pads.append(jp_p)

    best_cut = None
    best_pads = None
    while sess.u_idx < u_sync + 2520:
        sess.step_once()
        rel = sess.u_idx - u_sync
        if 2240 <= rel <= 2460 and (rel % 10 == 0 or (sj.red_coins == 8 and best_cut is None) or sj.coins >= 93):
            if rel % 10 == 0 or rel in (2315, 2320, 2322, 2323, 2324, 2325, 2330, 2340, 2350):
                print(f"  rel={rel:4d} f={j_sync+len(sess.jp_pads)} U(c={su.coins:3d},rc={su.red_coins},st={su.stars}) J(c={sj.coins:3d},rc={sj.red_coins},st={sj.stars},act=0x{sj.action:08x},pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}))", flush=True)
        if sj.red_coins == 8 and sj.coins >= 93 and best_cut is None:
            best_cut = rel
            best_pads = list(pads42[:j_sync]) + list(sess.jp_pads)
    if best_pads:
        out_seed = os.path.join(OUT_TOOLS, "v041_93c_8rc_seed.m64")
        C.save_m64(out_seed, hdr_j, best_pads)
        print(f"SAVED {out_seed} ({len(best_pads)}f, rel={best_cut})!", flush=True)


if __name__ == "__main__":
    main()
