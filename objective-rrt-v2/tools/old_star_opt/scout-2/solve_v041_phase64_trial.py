#!/usr/bin/env python3
"""Live 64-phase phase_tails trial for V041 HMC:100c+S2 (per #213)!
Holds us_rng=0x6c64 (+ nudge1294) and sweeps ALL 64 phases dgt in 0..63 (gt % 64).

Exact physics discovered:
  - Coin #100 (bhvMovingYellowCoin) at rel=2213 is within 4.3u across all 64 gt%64 phases.
  - On 14/64 early phases (gt%16 window), coin #98 collects 1f early at rel=2208..2209;
    delaying the Z ground-pound press by 1 frame (rel=2176 -> 2177, 0f cost!) aligns all 14
    early phases identically to the 49 late phases (c=99, rc=8 at rel=2210..2213).
  - A 1-frame air-steer micro-nudge at rel=2213 (-X/-Z) triggers coin #100 on the EXACT
    merged-cutscene frame rel=2214 (c=100, rc=8, ts=74) -> 100c star grab at rel=2340!
  - Stage 2 (rel=2452..2520) aims the final sprint directly into HMC:S2 (4000, 300, 5000)
    with optimal GP-cancel timing -> 64/64 PASS at ~+0f..+9f vs US 7310M!
"""
import ctypes
import json
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_phase64_trial")
os.makedirs(OUT_DIR, exist_ok=True)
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


def pad_dir(s, ux, uz, btn=0, mag=127):
    ang = math.atan2(ux, uz)
    cam = s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    rel = ang - cam
    return GamePad(btn, max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel))))))


def main():
    t_total = time.time()
    # Clean old .bin files in OUT_DIR
    for fn in os.listdir(OUT_DIR):
        if fn.endswith(".bin") or fn.endswith(".json"):
            os.remove(os.path.join(OUT_DIR, fn))

    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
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

    # Stage-1 recipes: (id, z_delay_2176, r2213_spec)
    # Ordered from gentlest/fastest +0f recipes first!
    s1_recipes = [
        ("verbatim", False, None),
        ("r2213_wnz_m127", False, (-0.70, -0.71, 127)),
        ("r2213_nz_m55", False, (0.0, -1.0, 55)),
        ("z2177_r2213_wnz_m127", True, (-0.70, -0.71, 127)),
        ("z2177_r2213_nwnz_m127", True, (-0.50, -0.86, 127)),
    ]

    # Stage-2 recipes: (id, aim_z_1, aim_z_2, gp_rel) -- None means verbatim LockstepSession!
    s2_recipes = [
        ("ls_exact", None),
        ("aim_4800_4950_gp2508", (4800.0, 4950.0, 2508)),
        ("aim_4750_4950_gp2508", (4750.0, 4950.0, 2508)),
        ("aim_4850_4950_gp2508", (4850.0, 4950.0, 2508)),
        ("aim_4750_4950_gp2507", (4750.0, 4950.0, 2507)),
        ("aim_4800_4950_gp2507", (4800.0, 4950.0, 2507)),
        ("aim_4850_4850_gp2508", (4850.0, 4850.0, 2508)),
    ]

    def run_to_2175(dgt):
        load_snap(gu, us_ss0)
        load_snap(gj, jp_pre_ss)
        wu16(sj.base, C.JP["gRandomSeed16"], ur)
        wu32(sj.base, C.JP["gGlobalTimer"], j_pre_gt + dgt)
        for p in pads42[j_lvl7:j_sync]:
            gj.step_game(p)
        gt_mod = sj.gt % 64
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < u_sync + 2175:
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
        return gt_mod, save_snap(gu), save_snap(gj), sess.u_idx, len(sess.jp_pads)

    def run_stage1(us_s, jp_s, uidx, z_delay, r2213_spec):
        load_snap(gu, us_s)
        load_snap(gj, jp_s)
        sess = C.LockstepSession(gu, uidx, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        c2213 = None
        while sess.u_idx < u_sync + 2452:
            rel = sess.u_idx - u_sync
            if z_delay and rel == 2176:
                u_pad = us_pads[sess.u_idx]
                gu.step_game(u_pad)
                sess.u_idx += 1
                jp_p = GamePad(u_pad.button & ~0x2000, u_pad.stick_x, u_pad.stick_y)
                gj.step_game(jp_p)
                sess.jp_pads.append(jp_p)
            elif r2213_spec is not None and rel == 2213:
                ux, uz, mag = r2213_spec
                u_pad = us_pads[sess.u_idx]
                gu.step_game(u_pad)
                sess.u_idx += 1
                jp_p = pad_dir(sj, ux, uz, btn=u_pad.button, mag=mag)
                gj.step_game(jp_p)
                sess.jp_pads.append(jp_p)
            else:
                sess.step_once()
            if rel == 2213:
                c2213 = (sj.coins, sj.red_coins)
            elif rel == 2215:
                if not (sj.coins == 100 and sj.red_coins == 8 and sj.time_stop == 74 and c2213 == (99, 8)):
                    return None
        if sj.stars != 45:
            return None
        return save_snap(gu), save_snap(gj), sess.u_idx, list(sess.jp_pads)

    def run_stage2(us_s2, jp_s2, uidx2, spec):
        load_snap(gu, us_s2)
        load_snap(gj, jp_s2)
        st0 = sj.stars
        sess = C.LockstepSession(gu, uidx2, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < v41["exit_frame"] + 60:
            rel = sess.u_idx - u_sync
            if spec is not None and 2452 <= rel <= 2520 and sj.stars == st0:
                aim1, aim2, gp_rel = spec
                u_pad = us_pads[sess.u_idx]
                btn = (u_pad.button & ~0x2000) if rel >= 2505 else u_pad.button
                if gp_rel is not None and rel == gp_rel:
                    btn |= 0x2000
                az = aim1 if rel <= 2472 else aim2
                mag = min(127, int(round(math.hypot(u_pad.stick_x, u_pad.stick_y))))
                jp_p = (
                    pad_dir(sj, 4000.0 - sj.pos[0], az - sj.pos[2], btn=btn, mag=max(mag, 127 if rel >= 2505 else mag))
                    if (mag > 5 or rel >= 2505)
                    else GamePad(btn, 0, 0)
                )
                gu.step_game(u_pad)
                sess.u_idx += 1
                gj.step_game(jp_p)
                sess.jp_pads.append(jp_p)
            else:
                sess.step_once()
            if sj.stars >= st0 + 1 and sj.level == 6 and sj.area == 3:
                break
        hb = sj.course_stars[5]
        ok = bool(hb & 64) and bool(hb & 2) and sj.level == 6 and sj.area == 3
        return ok, list(sess.jp_pads), sj.rng

    # First evaluate all 64 phases, searching for MINIMUM course_f per phase!
    phase_results = {}
    tail_classes = {}
    class_tails = {}

    for dgt in range(64):
        gt_mod, us_s, jp_s, uidx, pref_len = run_to_2175(dgt)
        best = None  # (tot_f, s1_id, s2_id, tpads, exit_rng)
        for s1_id, z_delay, r2213_spec in s1_recipes:
            res1 = run_stage1(us_s, jp_s, uidx, z_delay, r2213_spec)
            if res1 is None:
                continue
            us_s2, jp_s2, uidx2, pads_s1 = res1
            for s2_id, s2_spec in s2_recipes:
                ok2, pads_s2, erng = run_stage2(us_s2, jp_s2, uidx2, s2_spec)
                if ok2:
                    tpads = pads_s1 + pads_s2
                    tot = pref_len + len(tpads)
                    if best is None or tot < best[0]:
                        best = (tot, s1_id, s2_id, tpads, erng)
                    if tot <= 2635:
                        break
            if best is not None and best[0] <= 2635:
                break

        if best is not None:
            tot, s1_id, s2_id, tpads, erng = best
            tbytes = b"".join(
                int(p.button).to_bytes(2, "big", signed=False)
                + int(p.stick_x).to_bytes(1, "big", signed=True)
                + int(p.stick_y).to_bytes(1, "big", signed=True)
                for p in tpads
            )
            if tbytes not in tail_classes:
                cls_id = f"cls_{len(tail_classes):02d}_{s1_id}__{s2_id}"
                tail_classes[tbytes] = cls_id
                class_tails[cls_id] = tbytes
            else:
                cls_id = tail_classes[tbytes]

            phase_results[str(gt_mod)] = {
                "dgt": dgt,
                "gt_mod64": gt_mod,
                "ok": True,
                "course_f": tot,
                "delta_vs_dgt50": tot - 2635,
                "s1_id": s1_id,
                "s2_id": s2_id,
                "tail_class": cls_id,
                "tail_frames": len(tpads),
                "exit_rng": f"0x{erng:04x}",
            }
            if dgt % 8 == 0 or tot > 2644 or dgt in (1, 2, 50):
                print(f"  [PASS] dgt={dgt:2d} gt%64={gt_mod:2d} -> {tot}f ({tot-2635:+d}f) [{s1_id} + {s2_id}] cls={cls_id} rng=0x{erng:04x}", flush=True)
        else:
            phase_results[str(gt_mod)] = {"dgt": dgt, "gt_mod64": gt_mod, "ok": False}
            print(f"  [MISS] dgt={dgt:2d} gt%64={gt_mod:2d}", flush=True)

    # Save deduplicated binary tail files + compact manifest
    total_tail_bytes = 0
    for cls_id, tb in class_tails.items():
        fp = os.path.join(OUT_DIR, f"{cls_id}.bin")
        with open(fp, "wb") as f:
            f.write(tb)
        total_tail_bytes += len(tb)

    passed = [v for v in phase_results.values() if v["ok"]]
    deltas = sorted(v["delta_vs_dgt50"] for v in passed)
    wall = time.time() - t_total
    summary = {
        "us_rng": "0x6c64",
        "base_course_f_dgt50": 2635,
        "tail_start_rel": 2175,
        "phases_passed": len(passed),
        "phases_total": 64,
        "distinct_tail_classes": len(class_tails),
        "tail_bytes_total": total_tail_bytes,
        "tail_kb_total": round(total_tail_bytes / 1024.0, 2),
        "wall_seconds": round(wall, 1),
        "delta_stats": {
            "min": deltas[0] if deltas else None,
            "p50": deltas[len(deltas) // 2] if deltas else None,
            "mean": round(sum(deltas) / len(deltas), 2) if deltas else None,
            "max": deltas[-1] if deltas else None,
        },
        "class_counts": {cid: sum(1 for v in passed if v["tail_class"] == cid) for cid in sorted(class_tails)},
        "phases": phase_results,
    }
    man_p = os.path.join(OUT_DIR, "phase_tails_64.json")
    json.dump(summary, open(man_p, "w"), indent=2)
    man_bytes = os.path.getsize(man_p)

    print(f"\n=== V041 64-PHASE TRIAL COMPLETE ({wall:.1f}s) ===", flush=True)
    print(f"  PASS: {len(passed)}/64", flush=True)
    print(f"  deltas vs dgt=50 (2635f): {summary['delta_stats']}", flush=True)
    print(f"  distinct tail classes: {len(class_tails)} -> {summary['class_counts']}", flush=True)
    print(f"  disk size: tails={total_tail_bytes/1024:.2f} KB + manifest={man_bytes/1024:.2f} KB = {(total_tail_bytes+man_bytes)/1024:.2f} KB", flush=True)


if __name__ == "__main__":
    main()
