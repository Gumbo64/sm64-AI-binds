#!/usr/bin/env python3
"""Inspect ALL 64 gt%64 phases (dgt=0..63) of V041 with us_rng=0x6c64 + nudge1294,
and build an exact <= +20f micro-tail for EVERY single gt%64 phase (per #212)!
"""
import ctypes
import json
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def wu16(b, a, v):
    ctypes.c_uint16.from_address(b + a).value = v & 0xFFFF


def wu32(b, a, v):
    ctypes.c_uint32.from_address(b + a).value = v & 0xFFFFFFFF


def save_snap(g):
    ro = g.read_only
    total = g.memory.data_len(g.store)
    base = int(ctypes.cast(g.memory.data_ptr(g.store), ctypes.c_void_p).value)
    return (ctypes.string_at(base, ro.start), ctypes.string_at(base + ro.stop, total - ro.stop), ro.stop)


def load_snap(g, snap):
    stk, hp, off = snap
    base = int(ctypes.cast(g.memory.data_ptr(g.store), ctypes.c_void_p).value)
    ctypes.memmove(base, stk, len(stk))
    ctypes.memmove(base + off, hp, len(hp))


def pad_toward(s, tx, tz, btn=0, mag=127):
    dx = tx - s.pos[0]
    dz = tz - s.pos[2]
    if dx * dx + dz * dz < 1.0:
        return GamePad(btn, 0, 0)
    ang = math.atan2(dx, dz)
    cam = s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    rel = ang - cam
    return GamePad(btn, max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel))))))


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    _, s5_pads = C.load_m64(os.path.join(ROOT, "tools/old_star_opt/scout-5/v041_93c_8rc_seed.m64"))
    _, pads42 = C.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v042.m64"))
    v41 = json.load(open(C.ROUTE_JSON))["visits"][41]

    u_lvl7, u_sync = 55038, 55083
    j_lvl7, j_sync = 75469, 75513

    gu = us_gen.create_game()
    su = C.FastState(gu, C.US)
    for p in us_pads[:u_lvl7]:
        gu.step_game(p)
    ur = su.rng
    for p in us_pads[u_lvl7:u_sync]:
        gu.step_game(p)
    us_ss0 = save_snap(gu)

    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    for p in pads42[:j_lvl7]:
        gj.step_game(p)
    j_pre_gt = sj.gt
    jp_pre_ss = save_snap(gj)

    # Check ALL 64 dgt phases at rel=2335..2375!
    # Wait: why did dgt=50 collect 100c at rel=2340 while dgt=0 collected 100c at rel=2366?
    # Let's check exact frame coin#100 is collected AND finish each phase cleanly to 46*@L6A3!
    results = {}
    t0 = time.time()
    for dgt in range(64):
        load_snap(gu, us_ss0)
        load_snap(gj, jp_pre_ss)
        wu16(sj.base, C.JP["gRandomSeed16"], ur)
        wu32(sj.base, C.JP["gGlobalTimer"], j_pre_gt + dgt)
        for p in pads42[j_lvl7:j_sync]:
            gj.step_game(p)
        gt_mod = sj.gt % 64
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj.stars
        c100_rel = None
        # First try verbatim LockstepSession with nudge1294 (exact +0f if it passes directly!)
        while sess.u_idx < v41["exit_frame"] + 60:
            rel = sess.u_idx - u_sync
            if rel == 1294:
                u_pad = us_pads[sess.u_idx]
                gu.step_game(u_pad)
                sess.u_idx += 1
                jp_p = GamePad(u_pad.button, max(-127, min(127, u_pad.stick_x - 4)), max(-127, min(127, u_pad.stick_y - 4)))
                gj.step_game(jp_p)
                sess.jp_pads.append(jp_p)
            else:
                sess.step_once()
            if c100_rel is None and sj.coins >= 100:
                c100_rel = len(sess.jp_pads)
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hb = sj.course_stars[5]
        if bool(hb & 64) and bool(hb & 2) and sj.level == 6:
            results[gt_mod] = {"dgt": dgt, "mode": "exact_0f", "course_f": len(sess.jp_pads), "delta_vs_dgt50": len(sess.jp_pads) - 2635, "c100_rel": c100_rel}
            continue

        # Otherwise: replay to rel=2366 (c=100, rc=8, standing at (6123,0,4979)), jump to grab 100c star -> long-jump to S2 (4000,300,5000) -> L6A3!
        load_snap(gu, us_ss0)
        load_snap(gj, jp_pre_ss)
        wu16(sj.base, C.JP["gRandomSeed16"], ur)
        wu32(sj.base, C.JP["gGlobalTimer"], j_pre_gt + dgt)
        for p in pads42[j_lvl7:j_sync]:
            gj.step_game(p)
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < u_sync + 2368:
            rel = sess.u_idx - u_sync
            if rel == 1294:
                u_pad = us_pads[sess.u_idx]
                gu.step_game(u_pad)
                sess.u_idx += 1
                jp_p = GamePad(u_pad.button, max(-127, min(127, u_pad.stick_x - 4)), max(-127, min(127, u_pad.stick_y - 4)))
                gj.step_game(jp_p)
                sess.jp_pads.append(jp_p)
            else:
                sess.step_once()
            if sj.stars >= st0 + 1 and sj.coins >= 100:
                break

        # Micro-tail from c=100, rc=8: grab 100c star (if st==44), mash 100c dance, long-jump to S2 (4000,300,5000), mash S2 exit!
        tail_pads = []
        lj_phase = 0
        for t in range(420):
            if sj.level == 6 and sj.area == 3 and sj.stars >= st0 + 2:
                break
            if sj.stars == st0:
                # 100c star spawned directly above Mario (or at ~y=300): wait until idle/land, jump straight up (or toward star)!
                sj.refresh_base()
                st_pos = None
                for o in C.scan_jp_objects(sj):
                    if o["interact_type"] == 0x1000 and abs(o["pos"][0] - sj.pos[0]) < 500 and abs(o["pos"][2] - sj.pos[2]) < 500:
                        st_pos = o["pos"]
                        break
                if st_pos is not None:
                    dxy = math.hypot(st_pos[0] - sj.pos[0], st_pos[2] - sj.pos[2])
                    btn = 0x8000 if (sj.action in (0xC400201, 0x4000440, 0xC00023E) and t % 2 == 0) else (0x8000 if sj.action in (0x3000880, 0x3000881) else 0)
                    p = pad_toward(sj, st_pos[0], st_pos[2], btn=btn) if dxy > 25 else GamePad(btn, 0, 0)
                else:
                    p = GamePad(0, 0, 0)
            elif sj.stars == st0 + 1:
                if sj.action in (0x1307, 0x1904) or sj.time_stop != 0:
                    p = GamePad(0x8000 if (t % 2 == 0) else 0, 0, 0)
                else:
                    # Run + long-jump straight to HMC:S2 (4000, 300, 5000)!
                    dist = math.hypot(4000.0 - sj.pos[0], 5000.0 - sj.pos[2])
                    if dist < 240 and sj.pos[1] < 240 and sj.action in (0x4000440, 0x4000470, 0x4000471):
                        p = pad_toward(sj, 4000.0, 5000.0, btn=0x8000)
                    elif dist > 500 and sj.action == 0x4000440 and lj_phase >= 6:
                        p = pad_toward(sj, 4000.0, 5000.0, btn=0x2000)  # Z crouch -> next frame A long jump!
                        lj_phase = -1
                    elif lj_phase == -1:
                        p = pad_toward(sj, 4000.0, 5000.0, btn=0xA000)  # Z+A long jump!
                        lj_phase = 0
                    else:
                        if sj.action == 0x4000440:
                            lj_phase += 1
                        p = pad_toward(sj, 4000.0, 5000.0, btn=0)
            else:
                p = GamePad(0x8000 if (t % 2 == 0) else 0, 0, 0)
            gj.step_game(p)
            tail_pads.append(p)
        hb2 = sj.course_stars[5]
        ok2 = bool(hb2 & 64) and bool(hb2 & 2) and sj.level == 6 and sj.area == 3
        tot_f = len(sess.jp_pads) + len(tail_pads)
        results[gt_mod] = {
            "dgt": dgt,
            "mode": "micro_tail" if ok2 else "fail",
            "ok": ok2,
            "course_f": tot_f,
            "delta_vs_dgt50": tot_f - 2635,
            "c100_rel": c100_rel,
            "tail_len": len(tail_pads),
            "end_st": sj.stars,
            "end_c": sj.coins,
        }

    ok_cnt = sum(1 for v in results.values() if v.get("ok", True))
    deltas = sorted(v["delta_vs_dgt50"] for v in results.values() if v.get("ok", True))
    print(f"Done 64/64 gt%64 phases in {time.time()-t0:.1f}s: PASS={ok_cnt}/64!", flush=True)
    if deltas:
        print(f"  delta_vs_dgt50 (2635f): min={deltas[0]:+d}f, median={deltas[len(deltas)//2]:+d}f, max={deltas[-1]:+d}f", flush=True)
    # Show summary histogram of deltas!
    hist = {}
    for k, v in sorted(results.items()):
        d = v["delta_vs_dgt50"] if v.get("ok", True) else "FAIL"
        hist[d] = hist.get(d, 0) + 1
    print("  delta histogram:", sorted((str(k), v) for k, v in hist.items()), flush=True)
    out_p = os.path.join(WORK, "v041_phase_tails_64.json")
    json.dump({"us_rng": "0x6c64", "base_course_f": 2635, "pass_count": ok_cnt, "phases": results}, open(out_p, "w"), indent=2)
    print(f"Saved {out_p}", flush=True)


if __name__ == "__main__":
    main()
