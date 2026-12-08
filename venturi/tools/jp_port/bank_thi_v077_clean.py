#!/usr/bin/env python3
"""Bank 117★ THI:S3 immediately (12 seconds!) AND save grounded 89c seed (or win BOTH 117★+118★ in 1 shot!)."""
import math
import os
import pathlib
import sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))

import jp_core as jc
import pass1_helpers as H
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077, SEED_39F5, ENTRY_FRAME

CLEANUP = ROOT / "runs/jp120_cleanup"
ENTRY_M64 = CLEANUP / "thi_118_s3_explore/thi_entry_act3.m64"


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    _, inps_39f5 = S.load_m64(SEED_39F5)
    l13a3_to_west_slice = inps_39f5[ENTRY_FRAME + 591 : ENTRY_FRAME + 1106]

    hdr, init_inps = S.load_m64(ENTRY_M64)
    g = gen.create_game()
    for btn, sx, sy in init_inps:
        g.step_game(GamePad(btn, sx, sy))
    run = CleanV077(gen, g, list(init_inps))
    st0 = run.stars()
    for _ in range(90):
        if run.act() in (0x0c400201, 0x04000440):
            break
        run.step(0, 0, 0)

    # Exact verified task-4979 Stages 1..7 -> c=89 + flag_won=True!
    gs = run.find_objs(beh=0x7f9420, near=(-6500, 0, 6500), rad=2200)
    for o in gs:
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
    assert run.canyon_cross_east_to_west()

    run.walk_smart(-3200, 2150, tol=240, max_f=220, use_lj=True)
    run.gp_huge_goomba((-3180, 2080), rad=1800)
    run.walk_smart(-3500, 3000, tol=260, max_f=180, use_lj=False)
    run.gp_huge_goomba((-3622, 3100), rad=1800)
    for wx, wz, flj in [(-4850, 1400, True), (-4911, -900, False), (-4911, -1433, False), (-4911, -1850, False), (-4800, -3200, True), (-4000, -3200, True), (-3200, -3120, False)]:
        run.walk_smart(wx, wz, tol=90 if wz in (-900, -1433, -1850) else 140, max_f=220, use_lj=flj)
    run.backflip_dir(0, 1, 820, lambda p: p[1] >= 820 and p[2] >= -2900)
    run.walk_smart(-3180, -2450, tol=200, max_f=160, use_lj=False)
    run.gp_huge_goomba((-3177, -2366), rad=1600)
    for wx, wz, flj in [(-4600, -2400, False), (-4850, -1000, False), (-4850, 1200, True), (-3600, 2850, False), (-2600, 2750, False)]:
        run.walk_smart(wx, wz, tol=220, max_f=220, use_lj=flj)

    run.walk_smart(-2200, 2550, tol=160, max_f=220, use_lj=False)
    assert run.talk_koopa_and_mash(target_dialog=9, max_walk=180)
    race_wps = [
        (-3600, 2100, True), (-4850, 1200, True), (-4911, -1400, True),
        (-4950, -3400, True), (-4950, -4750, False), (-3200, -4750, True), (-1400, -4850, True),
        (-500, -4944, False), (450, -4944, False), (1600, -4850, False), (2300, -5250, False),
        (2850, -5450, False), (4200, -5450, True), (5200, -5450, False),
        (6000, -5600, False), (7050, -5950, False), (7250, -6150, False),
    ]
    for wx, wz, flj in race_wps:
        run.walk_smart(wx, wz, tol=110 if (not flj and wx >= 1500) else (150 if not flj else 220), max_f=200, use_lj=flj)

    for wx, wz in [(7100, -5150), (6000, -5000), (5600, -4600), (5600, -3800), (5620, -2944)]:
        run.walk_smart(wx, wz, tol=90 if wx <= 6000 else 160, max_f=160, use_lj=False)
    run.collect_nearby_coins(max(0, min(5, 91 - run.coins())), rad=700, max_f=90)
    for wx, wz in [(5600, -3800), (5600, -4650), (6000, -5000), (7100, -5000), (7250, -4100)]:
        run.walk_smart(wx, wz, tol=110 if wx <= 6000 else 180, max_f=160, use_lj=False)
    run.gp_huge_goomba((7177, -3522), rad=1800)
    for o in run.find_objs(beh=0x7f9420, near=(7000, -1535, -4500), rad=3000):
        run.gp_huge_goomba((o[3], o[5]), rad=3000)
    print(f"[BANKING POINT] c={run.coins()} flag_won={run.flag_won()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # Save the grounded 89c seed BEFORE claiming S3 (so we can close 100c in 60s too!)
    for _ in range(15):
        run.step(0, 0, 0)
        if run.act() == 0x0c400201:
            break
    seed89 = CLEANUP / "thi_89c_flag_seed.m64"
    S.save_m64(seed89, hdr, run.inps)
    print(f"[SAVED 89c SEED] {seed89} (c={run.coins()}, n={len(run.inps)})", flush=True)

    # Now IMMEDIATELY claim S3 from Koopa at Flag (7400, -1535, -6300) -> 117★ THI:S3!!
    for wx, wz, flj in [(7200, -5600, True), (7400, -6300, False)]:
        run.walk_smart(wx, wz, tol=160, max_f=180, use_lj=flj)
    for wf in range(900):
        ks = [o for o in run.find_objs(beh=0x7f9250) if o[7] == 3]
        if ks and ks[0][6] == 6:
            break
        run.step(0, 0, 0)
    run.talk_koopa_and_mash(target_dialog=31, max_walk=260)
    run.grab_star_obj(is_100c=False, max_f=450)
    for _ in range(260):
        if run.level() == 6 and run.act() == 0x0c400201:
            break
        run.step(0, 0, 0)

    thi_mask = jc.read_i8(run.b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff
    print(f"=== S3 RESULT: len={len(run.inps)} lv={run.level()}A{run.area()} st={run.stars()} thi_mask={thi_mask:#04x} ===", flush=True)
    if run.level() == 6 and run.stars() >= st0 + 1:
        out_ckpt = CLEANUP / f"ckpt_{run.stars()}star_thi_s3.m64"
        S.save_m64(out_ckpt, hdr, run.inps)
        jp_gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
        h2, p2 = jc.load_m64(str(out_ckpt))
        jc.save_m64(str(out_ckpt), h2, p2)
        _, _, st_v, lvl_v, *_, miss_v = H.inspect_m64(jp_gen, str(out_ckpt))
        print(f"*** VERIFIED WIN!! {st_v}★ THI:S3!! lvl={lvl_v} missing={miss_v} -> {out_ckpt} ***", flush=True)


if __name__ == "__main__":
    main()
