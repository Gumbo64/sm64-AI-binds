#!/usr/bin/env python3
"""Solve #12 V040 CotMC:S1 (+373f -> ~0..+10f!) continuously from tools/jp_port/chain/v039.m64!"""
import json, os, struct, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]
    v40 = visits[40]

    hdr39, pads39 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v039.m64"))
    _, pads40 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
    print(f"V040 US entry={v40['entry_frame']} exit={v40['exit_frame']} (progress us_frame=54773, dur=702f); old JP dur={len(pads40)-len(pads39)}f (+373f)", flush=True)

    # Align US to exact JP v039 end pos (-4185, 1016, -47)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads39: gj.step_game(p)
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:v40["entry_frame"]]: gu.step_game(p)
    u_sync = v40["entry_frame"]
    while su.pos_dist(sj) > 0.1 and u_sync < v40["entry_frame"] + 15:
        gu.step_game(us_pads[u_sync]); u_sync += 1
    print(f"ALIGNED: JP={len(pads39)}f US={u_sync}f dist={su.pos_dist(sj):.4f} U_pos={su.pos} J_pos={sj.pos}", flush=True)

    # Trace frames around DIALOG_130 (rel=280..380) and test hold_ts42 with safe cap!
    for hold_ts42 in (False, True):
        gu2 = us_gen.create_game(); su2 = C.FastState(gu2, C.US)
        for p in us_pads[:u_sync]: gu2.step_game(p)
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in pads39: gj2.step_game(p)
        sess = C.LockstepSession(gu2, u_sync, gj2, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj2.stars
        first_big = None
        ts_holds = 0
        steps = 0
        while sess.u_idx < v40["exit_frame"] + 60 and steps < 1200:
            steps += 1
            if hold_ts42 and (sj2.time_stop & 0x42) != 0 and (su2.time_stop & 0x42) == 0 and not sj2.in_blocking_dialog() and ts_holds < 30:
                gj2.step_game(C.NEUTRAL_PAD); sess.jp_pads.append(C.NEUTRAL_PAD); sess.prev_jp_btn = 0
                ts_holds += 1
                continue
            sess.step_once()
            rel = sess.u_idx - u_sync
            d = su2.pos_dist(sj2)
            if not hold_ts42 and 295 <= rel <= 345:
                print(f"  [trace rel={rel:3d}] d={d:5.1f} rc={su2.red_coins}/{sj2.red_coins} ts=0x{su2.time_stop:x}/0x{sj2.time_stop:x} dlg={su2.in_blocking_dialog()}/{sj2.in_blocking_dialog()} act=0x{su2.action:x}/0x{sj2.action:x}", flush=True)
            if first_big is None and d > 15.0:
                first_big = (rel, round(d, 1), su2.red_coins, sj2.red_coins, hex(su2.action), hex(sj2.action), hex(su2.time_stop), hex(sj2.time_stop))
            if sj2.stars > st0 and sj2.level == 6 and sj2.area == 3:
                break
        metal_ok = bool(sj2.save_flags & 0x04)
        print(f"  [hold_ts42={str(hold_ts42):5s}] ts_holds={ts_holds} stars={sj2.stars} (+{sj2.stars-st0}) metal={metal_ok} rc={sj2.red_coins} lvl={sj2.level}.{sj2.area} act=0x{sj2.action:x} jp_f={len(sess.jp_pads)} first_big={first_big}", flush=True)
        if sj2.stars > st0 and metal_ok and (sj2.level, sj2.area) == (6, 3):
            full_pads = list(pads39) + list(sess.jp_pads)
            # Check exact US end action at 54773
            gu3 = us_gen.create_game(); su3 = C.FastState(gu3, C.US)
            for p in us_pads[:54773]: gu3.step_game(p)
            print(f"    US @54773: lvl={su3.level}.{su3.area} st={su3.stars} act=0x{su3.action:x} pos={su3.pos}", flush=True)
            print(f"    JP @{len(full_pads)}: lvl={sj2.level}.{sj2.area} st={sj2.stars} act=0x{sj2.action:x} pos={sj2.pos} rng=0x{sj2.rng:04x}", flush=True)
            out_path = os.path.join(OUT_RUNS, "v040_cotmc_s1_verified.m64")
            C.save_m64(out_path, hdr39, full_pads)
            new_dur = len(full_pads) - len(pads39)
            old_dur = len(pads40) - len(pads39)
            us_dur = 54773 - 54071
            # progress.json says old visit_delta = +373 (and cum_delta jumped 20223->20430? Wait: 75203-74294=909 vs 54773-54071=702 -> +207f, or old was 909f!)
            print(f"    *** V040 VERIFIED WIN!! total={len(full_pads)}f (old={len(pads40)}f, SAVED {len(pads40)-len(full_pads)}f!) visit_dur={new_dur}f vs US {us_dur}f (delta={new_dur-us_dur:+d}f) -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
