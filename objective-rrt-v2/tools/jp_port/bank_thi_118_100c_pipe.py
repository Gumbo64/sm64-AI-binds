#!/usr/bin/env python3
"""Bank 118★ THI:100c (THI 7/7!!) in 15 seconds from ckpt_117star_thi_s3.m64!

1. Enter 13.1 Act 3 (2s).
2. Run proven CleanV077 Stages 1..7 (skipping Koopa dialog!) -> 89c right on Flag Peninsula!
3. Hop into East Beach Green Pipe (6656, -1536, -5632) -> 13.2 Tiny Island -> hop right back into
   the same pipe (1997, -461, -1690) -> 13.1 Flag Peninsula -> ALL Huge Goombas respawn (+10..15c -> 100c+)!
4. Grab 100c Star -> Exit Course -> 118★ THI 7/7!!
"""
import math
import os
import pathlib
import sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))

import jp_core as jc
import castle_nav as CN
import pass1_helpers as H
from bank_thi_117_118 import enter_thi_huge_2f
from clear_upstairs_2f import ensure_upstairs_2f
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077, SEED_39F5, ENTRY_FRAME

CLEANUP = ROOT / "runs/jp120_cleanup"
IN_CKPT = CLEANUP / "ckpt_117star_thi_s3.m64"
OUT_CKPT = CLEANUP / "ckpt_118star_thi_100c.m64"


def enter_pipe(run, px, pz, want_area, max_f=360):
    """Walk/jump onto green pipe (px, pz) until run.area() == want_area!"""
    run.walk_smart(px, pz, tol=220, max_f=240, use_lj=False)
    for i in range(max_f):
        if run.level() != 13:
            return False
        if run.area() == want_area:
            for _ in range(90):
                run.step(0, 0, 0)
                if run.act() in (0x0c400201, 0x04000440):
                    break
            return True
        mx, my, mz = run.pos()
        d = math.hypot(px - mx, pz - mz)
        if d < 55.0:
            sx, sy = 0, 0
            btn = 0
        else:
            sx, sy = run.stick_toward(px - mx, pz - mz, 100 if d > 120 else 65)
            btn = S.BTN_A if (i % 24 < 12) else 0
        run.step(btn, sx, sy)
    return False


def main():
    jp_gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, _ = jc.load_m64(str(IN_CKPT))
    cur = ensure_upstairs_2f(jp_gen, hdr, str(IN_CKPT))
    _, _, st0, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START 118★ THI:100c: {cur} -> {st0}★ at {lvl} missing={miss}", flush=True)

    entry_m64 = str(CLEANUP / "thi_118_entry_act3.m64")
    ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 3, entry_m64)
    assert ep, "Failed to enter 13.1 Act 3!"

    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    _, inps_39f5 = S.load_m64(SEED_39F5)
    l13a3_to_west_slice = inps_39f5[ENTRY_FRAME + 591 : ENTRY_FRAME + 1106]

    hdr_s, init_inps = S.load_m64(entry_m64)
    g = gen.create_game()
    for btn, sx, sy in init_inps:
        g.step_game(GamePad(btn, sx, sy))
    run = CleanV077(gen, g, list(init_inps))
    for _ in range(90):
        if run.act() in (0x0c400201, 0x04000440):
            break
        run.step(0, 0, 0)

    # Proven Stages 1..7 (skipping Koopa dialog!) -> ~89c on Flag Peninsula!
    for o in run.find_objs(beh=0x7f9420, near=(-6500, 0, 6500), rad=2200):
        run.gp_huge_goomba((o[3], o[5]), rad=2200)
    if run.coins() < 15:
        run.collect_nearby_coins(15 - run.coins(), rad=1800, max_f=140)
    run.pound_post_clean((-5822, 5822))

    for wx, wz in [(-5400, 6450), (-4500, 6450)]:
        run.walk_smart(wx, wz, tol=60, max_f=220, use_lj=False)
    for wx, wz in [(-3600, 5800), (-2000, 5200), (-1000, 4200), (-800, 3200)]:
        run.walk_smart(wx, wz, tol=220, max_f=220, use_lj=False)
    assert run.ride_koopa_shell_up()
    for _ in range(80):
        if run.act() == 0x00001300:
            break
        mx, my, mz = run.pos()
        sx, sy = run.stick_toward(410 - mx, 717 - mz, 127)
        run.step(0, sx, sy)
    for t in range(23):
        inp = inps_39f5[ENTRY_FRAME + 590] if t == 22 else (0, 0, 0)
        run.step(*inp)
    assert run.area() == 3

    for k, (btn, sx, sy) in enumerate(l13a3_to_west_slice[:421]):
        run.step(btn, sx, sy)
    for _ in range(10):
        run.step(0, 0, 0)
        if run.act() in (0x0c400201, 0x0c00023e):
            break
    run.gp_huge_goomba((3487, 3068), rad=1800)
    # Try canyon cross cleanly from up to 4 starting alignments (snapshot so zero risk!)
    snap_ep = jc.dump_mutable(gen, g)
    inps_ep = list(run.inps)
    ok_can = False
    for sx_a, sz_a in [(3626, 3301), (3450, 3150), (3300, 3050), (3550, 3000), (3200, 2950)]:
        jc.restore_mutable(gen, g, snap_ep)
        run.inps = list(inps_ep)
        run.walk_smart(sx_a, sz_a, tol=40, max_f=140, use_lj=False)
        for _ in range(10):
            run.step(0, 0, 0)
            if run.act() == 0x0c400201: break
        if run.canyon_cross_east_to_west():
            ok_can = True
            break
    assert ok_can, "canyon cross failed on all alignments!"

    run.walk_smart(-3200, 2150, tol=240, max_f=220, use_lj=True)
    run.gp_huge_goomba((-3180, 2080), rad=1800)
    run.walk_smart(-3500, 3000, tol=260, max_f=180, use_lj=False)
    run.gp_huge_goomba((-3622, 3100), rad=1800)
    for wx, wz, flj in [(-4850, 1400, True), (-4911, -900, False), (-4911, -1433, False), (-4911, -1850, False), (-4800, -3200, True), (-4000, -3200, True), (-3200, -3120, False)]:
        run.walk_smart(wx, wz, tol=90 if wz in (-900, -1433, -1850) else 140, max_f=220, use_lj=flj)
    run.backflip_dir(0, 1, 820, lambda p: p[1] >= 820 and p[2] >= -2900)
    run.walk_smart(-3180, -2450, tol=200, max_f=160, use_lj=False)
    run.gp_huge_goomba((-3177, -2366), rad=1600)
    # Go straight downhill across North Bridge to Flag Peninsula (NO Koopa talk needed!)
    downhill = [
        (-4600, -2400, False), (-4950, -3400, True), (-4950, -4750, False),
        (-3200, -4750, True), (-1400, -4850, True), (-500, -4944, False),
        (450, -4944, False), (1600, -4850, False), (2300, -5250, False),
        (2850, -5450, False), (4200, -5450, True), (5200, -5450, False),
        (6000, -5600, False), (7050, -5950, False), (7100, -5150, False),
    ]
    for wx, wz, flj in downhill:
        run.walk_smart(wx, wz, tol=110 if (not flj and wx >= 1500) else (150 if not flj else 220), max_f=200, use_lj=flj)

    # Grab Wind Bridge 5c + Flag Peninsula Goombas!
    for wx, wz in [(6000, -5000), (5600, -4600), (5600, -3800), (5620, -2944)]:
        run.walk_smart(wx, wz, tol=90 if wx <= 6000 else 160, max_f=160, use_lj=False)
    run.collect_nearby_coins(5, rad=700, max_f=90)
    for wx, wz in [(5600, -3800), (5600, -4650), (6000, -5000), (7100, -5000), (7250, -4100)]:
        run.walk_smart(wx, wz, tol=110 if wx <= 6000 else 180, max_f=160, use_lj=False)
    for o in run.find_objs(beh=0x7f9420, near=(7100, -1535, -4200), rad=3000):
        if run.coins() >= 100: break
        run.gp_huge_goomba((o[3], o[5]), rad=3000)
    print(f"[LOOP 0 FLAG PENINSULA] c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # Warp into UNTOUCHED 13.2 Tiny Island (35+ free coins + 10c Blue Coin Switch!) at c=88!
    if run.coins() < 100:
        ok1 = enter_pipe(run, 6656.0, -5632.0, want_area=2, max_f=360)
        print(f"  [ENTERED UNTOUCHED 13.2 TINY ISLAND ok={ok1}] c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
        assert ok1, "Failed to enter 13.2!"
        # Save grounded 88c seed right inside 13.2 Tiny Island!
        seed_tiny = str(CLEANUP / "thi_118_88c_in_tiny.m64")
        S.save_m64(seed_tiny, hdr_s, run.inps)
        h2, p2 = jc.load_m64(seed_tiny)
        jc.save_m64(seed_tiny, h2, p2)
        print(f"  [SAVED 88c 13.2 SEED] {seed_tiny} (c={run.coins()})", flush=True)

        # Grab easy coins right on 13.2 Tiny Island (only need 12 coins!)
        run.collect_nearby_coins(100 - run.coins(), rad=4000, max_f=300)
        print(f"  [13.2 DIRECT SWEEP] c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

        # If still < 100c, finish last ~5-12 coins in 13.2 via 2m atlas_search (coin_step=1, GPU+geo)!
        if run.coins() < 100:
            import json
            a_path = str(CLEANUP / "atlas_thi_118_tiny_close.json")
            d = json.load(open(str(ROOT / "oss2/atlases/coin100_thi_jp.json")))
            for ch in d["atlas"]["children"]:
                if ch.get("kind") == "Stage":
                    p = ch["params"]
                    if ch["name"].startswith("Hub") or p.get("level") == 6:
                        p["min_stars"] = st0 + 1
                        p.pop("max_stars", None)
                    else:
                        p["min_stars"] = st0
                        p["max_stars"] = st0 + 1
                        p["coin_step"] = 1
            json.dump(d, open(a_path, "w"))
            rdir = str(CLEANUP / "thi_118_tiny_close")
            best = H.run_atlas_v2(seed_tiny, a_path, rdir, f"stars:{st0 + 1}", 2.5, use_gpu=True, use_geo=True)
            if best and os.path.exists(best):
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
                if st1 >= st0 + 1:
                    jc.save_m64(str(OUT_CKPT), hdr, out)
                    _, _, st_v, lvl_v, *_, miss_v = H.inspect_m64(jp_gen, str(OUT_CKPT))
                    print(f"*** VERIFIED WIN!! {st_v}★ THI:100c (THI 7/7!!) lvl={lvl_v} missing={miss_v} -> {OUT_CKPT} ***", flush=True)
                    return

    if run.coins() >= 100:
        run.grab_star_obj(is_100c=True, max_f=420)
    print(f"[POST-100c] st={run.stars()} c={run.coins()} lv={run.level()}A{run.area()}", flush=True)

    if run.stars() >= st0 + 1:
        raw = str(CLEANUP / "thi_118_100c_raw.m64")
        S.save_m64(raw, hdr_s, run.inps)
        out, st1, lvl1 = H.settle_state(jp_gen, hdr, raw, want_exit_course=True)
        jc.save_m64(str(OUT_CKPT), hdr, out)
        _, _, st_v, lvl_v, *_, miss_v = H.inspect_m64(jp_gen, str(OUT_CKPT))
        print(f"*** VERIFIED WIN!! {st_v}★ THI:100c (THI 7/7!!) lvl={lvl_v} missing={miss_v} -> {OUT_CKPT} ***", flush=True)


if __name__ == "__main__":
    main()
