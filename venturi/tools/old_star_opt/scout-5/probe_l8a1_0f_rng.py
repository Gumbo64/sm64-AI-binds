#!/usr/bin/env python3
"""Test 0f button/camera/stick toggles inside L8A1 BEFORE rel=485 (rel=246..480) to see if
any 0f toggle shifts L8A1 RNG while preserving exact pos (d=0.00u!) -> boosting rel=489..512 coins
from 2c -> 6..9c AND/OR hitting SW Pokey at rel=1011 automatically!
"""
import ctypes, math, os, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import find_bcs

def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    snap_250 = None; u_250 = None; ref_520_pos = None; ref_1185_pos = None
    ref_rng_480 = None
    while sess.u_idx < 72210:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 260:
            snap_250 = jc.dump_mutable(jp_gen, g_jp); u_250 = sess.u_idx
            u_snap_250 = jc.dump_mutable(us_gen, g_us)
        if rel == 480:
            ref_rng_480 = sj.rng
        if rel == 520:
            ref_520_pos = sj.pos
        if rel == 1185:
            ref_1185_pos = sj.pos
            print(f"BASE: rng480=0x{ref_rng_480:04x} c520=? c1185={sj.coins} bcs={[b[0] for b in find_bcs(sj)]}")

    # Sweep harmless button/stick toggles (C-left/right/up/down, R, L, D-pad, Start? No, pause; stick +-1 during airborne/cutscene)
    # across rel=265..475 (step 5f)!
    base_pads = us_pads[u_250 : u_250 + 925] # rel=260..1184
    hits = []
    # First scan fast to rel=520 (only 260 frames!)
    for f_off in range(5, 220, 4):
        for kind, mod_fn in [
            ("CL", lambda p: GamePad(p.button ^ 0x0002, p.stick_x, p.stick_y)),
            ("CR", lambda p: GamePad(p.button ^ 0x0001, p.stick_x, p.stick_y)),
            ("CU", lambda p: GamePad(p.button ^ 0x0008, p.stick_x, p.stick_y)),
            ("CD", lambda p: GamePad(p.button ^ 0x0004, p.stick_x, p.stick_y)),
            ("R",  lambda p: GamePad(p.button ^ 0x0010, p.stick_x, p.stick_y)),
            ("Z",  lambda p: GamePad(p.button ^ 0x2000, p.stick_x, p.stick_y)),
            ("sx+1", lambda p: GamePad(p.button, max(-127, min(127, p.stick_x + 2)), p.stick_y)),
        ]:
            jc.restore_mutable(jp_gen, g_jp, snap_250); sj.refresh_base()
            rng480 = None
            for k in range(260): # rel=260..519
                bp = base_pads[k]
                p = mod_fn(bp) if k == f_off else bp
                g_jp.step_game(p)
                if k == 219: rng480 = sj.rng
            if rng480 != ref_rng_480:
                d520 = math.dist(sj.pos, ref_520_pos)
                if d520 < 2.0:
                    hits.append((sj.coins, d520, 260 + f_off, kind, hex(rng480)))

    print(f"Found {len(hits)} 0f L8A1 RNG-shifting toggles with d520<2.0u (in {time.time()-t0:.1f}s)!")
    hits.sort(reverse=True)
    for h in hits[:15]:
        print(f"  c520={h[0]} d520={h[1]:.2f}u rel={h[2]} kind={h[3]} rng480={h[4]}")

if __name__ == "__main__":
    main()
