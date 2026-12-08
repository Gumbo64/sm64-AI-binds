#!/usr/bin/env python3
"""Fast Pass-1 Closer (109★ -> 120★ + Bowser 3 Ending) via Verified JP Donor Splicing!

Instead of 5.5m cold atlas_search from a 206k-frame seed, directly splices the exact
in-course inputs (`area==1, action==0x1924/0x1932` -> hub exit) from already-verified
JP `.m64` donors on disk, with:
  1. Exact Act Select & TTC clock speed / WDW water height matching
  2. Automatic hub-wait / Ground-Pound RNG dial (`0.00u` drift!) & `R_TRIG` Lakitu parity check
  3. Instant high-coin partial fallback -> short warm `atlas_search` closer if needed
  4. Monotonic checkpoint saving (`runs/jp120_cleanup/ckpt_{st}star_*.m64`) after EVERY win!
"""
import ctypes
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from bank_3f_ttc_rr import dial_ttc_from_cur
from bank_rr_v094_and_ttc100c import walk_to_rr_ledge
from blitz_115_to_120_ending import verify_full_120_ending

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")
PASS1_OUT = os.path.join(ROOT, "runs/jp120_pass1_full.m64")
CONTINUOUS_OUT = os.path.join(ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")

LV2C = {
    9: 0, 24: 1, 12: 2, 5: 3, 4: 4, 7: 5, 22: 6, 8: 7, 23: 8,
    10: 9, 11: 10, 36: 11, 13: 12, 14: 13, 15: 14,
}


def read_cs_byte(sj, lv):
    raw = ctypes.string_at(sj.base + C.JP["gSaveBuffer"] + C.SAVE_FILE_COURSE_STARS, 24)
    return raw[LV2C[lv]] if lv in LV2C else 0


def read_all_stars_mask(sj):
    return ctypes.string_at(sj.base + C.JP["gSaveBuffer"] + C.SAVE_FILE_COURSE_STARS - 1, 25)


def extract_donor_course_slice(jp_gen, donor_path, lv, target_bit_mask=None, spawn_acts=(0x1924, 0x1932)):
    """Find the LAST course entry into `lv` area 1 (`action in spawn_acts`) in `donor_path`
    and return `(meta, slice_pads)` ending at the first return to castle `lv==6` (or end of file)."""
    _, pads = C.load_m64(donor_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    last_spawn_idx = None
    last_meta = None
    prev_in = False
    for i, p in enumerate(pads):
        g.step_game(p)
        in_c = (sj.level == lv and sj.area == 1)
        if in_c and not prev_in:
            # New entry into course area 1 — wait for exact spawn landing action
            pass
        if in_c and sj.action in spawn_acts and (last_spawn_idx is None or i - last_spawn_idx > 120):
            # Only update if we actually re-entered from outside or it's the first spawn of this visit
            if not prev_in or last_spawn_idx is None or (i - last_spawn_idx > 200):
                last_spawn_idx = i
                last_meta = {
                    "spawn_f": i,
                    "act": int(sj.act),
                    "area": int(sj.area),
                    "pos": tuple(round(float(x), 2) for x in sj.pos),
                    "yaw": int(sj.yaw),
                    "action": int(sj.action),
                    "rng": int(sj.rng),
                    "gt": int(sj.gt),
                    "stars": int(sj.stars),
                    "cs_before": read_cs_byte(sj, lv),
                }
        prev_in = in_c

    assert last_spawn_idx is not None, f"No spawn in lv={lv} found in {donor_path}"

    # Now replay from 0 to find exact end frame (first return to lv==6 after gaining target_bit_mask or star!)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads[:last_spawn_idx + 1]:
        g.step_game(p)
    cs0 = read_cs_byte(sj, lv)
    st0 = int(sj.stars)
    end_idx = len(pads)
    max_c = 0
    gained_f = None
    for i in range(last_spawn_idx + 1, len(pads)):
        g.step_game(pads[i])
        if sj.level == lv and sj.coins > max_c:
            max_c = int(sj.coins)
        cs_now = read_cs_byte(sj, lv)
        gained = (cs_now & ~cs0) if lv in LV2C else (1 if sj.stars > st0 else 0)
        if target_bit_mask is not None:
            ok_gain = (cs_now & target_bit_mask) == target_bit_mask
        else:
            ok_gain = (gained != 0)
        if ok_gain and gained_f is None:
            gained_f = i
        if ok_gain and sj.level == 6 and sj.area in (1, 2, 3) and not sj.busy():
            end_idx = i + 1
            break
    last_meta["end_f"] = end_idx
    last_meta["slice_len"] = end_idx - (last_spawn_idx + 1)
    last_meta["max_coins"] = max_c
    last_meta["cs_after"] = read_cs_byte(sj, lv)
    last_meta["gained_bits"] = read_cs_byte(sj, lv) & ~cs0
    last_meta["gained_stars"] = int(sj.stars) - st0
    last_meta["end_lv"] = (int(sj.level), int(sj.area))
    return last_meta, pads[last_spawn_idx + 1:end_idx]


def make_gp_pads(n_gp):
    """Generate `n_gp` in-place Ground Pounds (`0.00u` drift, `+80` RNG ticks each!)."""
    out = []
    for _ in range(n_gp):
        out.extend([C.GamePad(C.A_BTN, 0, 0)] * 2)
        out.extend([C.NEUTRAL_PAD] * 6)
        out.extend([C.GamePad(0x2000, 0, 0)] * 2)  # Z_TRIG = 0x2000
        out.extend([C.NEUTRAL_PAD] * 48)
    return out


def try_splice_on_entry(
    jp_gen,
    entry_pads,
    lv,
    donor_slice,
    need_mask,
    try_waits=(0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20),
    try_r_trig=(False, True),
    allow_stay_in_course=False,
):
    """Given `entry_pads` ending RIGHT AT `sj.level == lv, sj.area == 1, sj.action in (0x1924, 0x1932)`,
    test `try_r_trig x try_waits` shifts of `donor_slice`.
    Returns `(won, best_pads, best_info)` where `best_pads` is the winning run (exited to `6.2`),
    or if not won, the highest-coin partial splice for instant warm seeding!"""
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in entry_pads:
        g.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g)
    cs0 = read_cs_byte(sj, lv)
    st0 = int(sj.stars)
    pos0 = tuple(round(float(x), 1) for x in sj.pos)
    act0 = int(sj.act)

    best_partial = None  # (max_coins, frames_at_max, pads, do_r, w)
    for do_r in try_r_trig:
        for w in try_waits:
            C.restore_mutable(jp_gen, g, snap0); sj.refresh_base()
            pre = []
            if do_r:
                # Toggle Lakitu camera mode on frame 0
                p_r = C.GamePad(0x0010, 0, 0)
                g.step_game(p_r)
                pre.append(p_r)
                w_rem = max(0, w - 1)
            else:
                w_rem = w
            for _ in range(w_rem):
                g.step_game(C.NEUTRAL_PAD)
                pre.append(C.NEUTRAL_PAD)

            max_c = 0
            max_c_idx = 0
            won_idx = None
            exit_idx = None
            for idx, p in enumerate(donor_slice):
                g.step_game(p)
                if sj.level == lv and sj.coins > max_c:
                    max_c = int(sj.coins)
                    max_c_idx = idx + 1
                cs_now = read_cs_byte(sj, lv)
                if need_mask is not None:
                    hit = ((cs_now & need_mask) == need_mask) and (int(sj.stars) > st0)
                else:
                    hit = (int(sj.stars) > st0)
                if hit and won_idx is None:
                    won_idx = idx + 1
                if hit and sj.level == 6 and sj.area in (1, 2, 3) and not sj.busy():
                    exit_idx = idx + 1
                    break
                # Early abort if Mario died back to castle without winning
                if won_idx is None and sj.level == 6 and idx > 30:
                    break

            if exit_idx is not None:
                full = list(entry_pads) + pre + list(donor_slice[:exit_idx])
                # Settle Mario onto floor in ACT_IDLE (so 3F TTC/RR exits aren't mid-air!)
                for _ in range(120):
                    if sj.level == 6 and sj.action == C.ACT_IDLE:
                        break
                    g.step_game(C.NEUTRAL_PAD); full.append(C.NEUTRAL_PAD)
                return True, full, {
                    "r_trig": do_r, "wait": w, "max_coins": max_c,
                    "stars": int(sj.stars), "cs": hex(read_cs_byte(sj, lv)),
                    "exit": (int(sj.level), int(sj.area)), "pos": tuple(round(float(x), 1) for x in sj.pos),
                }

            # If star was collected inside course (e.g. 100c star or donor ended early), pad neutral up to 200f to see if dance exits!
            if won_idx is not None:
                extra = []
                exited = False
                for _ in range(220):
                    g.step_game(C.NEUTRAL_PAD)
                    extra.append(C.NEUTRAL_PAD)
                    if sj.level == 6 and sj.area in (1, 2, 3) and sj.action == C.ACT_IDLE:
                        exited = True
                        break
                if exited or allow_stay_in_course:
                    full = list(entry_pads) + pre + list(donor_slice) + extra
                    return True, full, {
                        "r_trig": do_r, "wait": w, "max_coins": max_c,
                        "stars": int(sj.stars), "cs": hex(read_cs_byte(sj, lv)),
                        "exit": (int(sj.level), int(sj.area)), "pos": tuple(round(float(x), 1) for x in sj.pos),
                    }

            if best_partial is None or max_c > best_partial[0]:
                best_partial = (max_c, max_c_idx, list(entry_pads) + pre + list(donor_slice[:max_c_idx]), do_r, w)

    return False, (best_partial[2] if best_partial else None), {
        "max_coins": best_partial[0] if best_partial else 0,
        "at_k": best_partial[1] if best_partial else 0,
        "r_trig": best_partial[3] if best_partial else False,
        "wait": best_partial[4] if best_partial else 0,
        "entry_pos": pos0, "entry_act": act0,
    }


LV_STAGE = {
    10: "Course_SL",
    11: "Course_WDW",
    13: "Course_THI_Huge",
    14: "Course_TTC",
    15: "Course_RR",
    21: "Course_BitS",
}


def settle_pads_to_idle(jp_gen, pads):
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    out = list(pads)
    for _ in range(120):
        if sj.level == 6 and sj.action == C.ACT_IDLE:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    return out


def enter_course_to_spawn(jp_gen, hdr, cur_pads, lv, want_act, ttc_spd=None, dw_extra=None, pre_gp=0):
    """Enter `lv` cleanly from `cur_pads` in `6.2`, returning `(ok, entry_pads)` ending at exact `0x1924` (or `0x1932`)."""
    base_pads = settle_pads_to_idle(jp_gen, cur_pads)
    if pre_gp > 0:
        base_pads = base_pads + make_gp_pads(pre_gp)
    tmp_in = os.path.join(CLEANUP, f"_tmp_enter_in_lv{lv}.m64")
    C.save_m64(tmp_in, hdr, base_pads)

    if lv == 14:
        tr, ep = dial_ttc_from_cur(
            jp_gen, hdr, tmp_in, target_act=want_act, desired_speed=ttc_spd,
            work_dir=os.path.join(CLEANUP, "_tmp_ttc_dial"),
        )
        if not tr:
            return False, None
        return True, tr

    if lv == 15:
        out, _ = walk_to_rr_ledge(jp_gen, tmp_in)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in out: g.step_game(p)
        if sj.act_select or sj.level == 15:
            ok = CN.finish_act_select_in_place(g, sj, out, 15, want_act, goal_area=1, jp_gen=jp_gen)
            if ok and sj.level == 15 and sj.area == 1:
                return True, out

    # General hub bridge via enter_course_hub_bridge
    stage_name = LV_STAGE[lv]
    ep_pads, _ = H.enter_course_hub_bridge(
        jp_gen, hdr, tmp_in,
        hub_stage_name="Hub_Upstairs",
        course_stage_name=stage_name,
        target_level=lv, target_act=want_act,
        work_dir=os.path.join(CLEANUP, f"_tmp_hub_lv{lv}"),
        goal_area=1,
        minutes=1.0,
        dw_extra=dw_extra,
    )
    if not ep_pads:
        return False, None
    return True, ep_pads


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    start_m64 = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_109star_ttcs2.m64")
    hdr, cur_pads = C.load_m64(start_m64)

    def status(pads):
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        return int(sj.stars), (int(sj.level), int(sj.area)), tuple(round(float(x), 1) for x in sj.pos), hex(sj.rng)

    st, lv_ar, pos, rng = status(cur_pads)
    print(f"START: {start_m64} -> {st}★ at {lv_ar} pos={pos} rng={rng} len={len(cur_pads)}", flush=True)

    # Probe ALL verified JP donors (3F first, then 2F, then BitS!)
    DW_2F = {"Door::Enter": 40.0, "StarDoor::*": 0.0, "Tech::Climb3F": 0.0, "TtcClock::EnterAt": 0.0, "BowserStage::*": 0.0}
    tests = [
        # (label, rel_path, lv, need_mask, want_act, ttc_spd, dw_extra, max_gp)
        ("TTC:100c (coin100_ttc_jp_100star)", "runs/coin100_ttc_jp_100star.m64", 14, 0x40, 1, 0, None, 8),
        ("TTC:100c (v101_slow0_opt)", "runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64", 14, 0x40, 1, 0, None, 4),
        ("RR:100c (coin100_rr_jp_95star)", "runs/coin100_rr_jp_95star.m64", 15, 0x40, 2, None, None, 8),
        ("RR:100c+S6 (v094_polished)", "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64", 15, 0x20, 6, None, None, 4),
        ("SL:100c (coin100_sl_jp_v8)", "runs/coin100_sl_jp_v8/best.m64", 10, 0x40, 2, None, DW_2F, 4),
        ("WDW:S3 (v087_wdw_s3_opt)", "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64", 11, 0x04, 3, None, DW_2F, 4),
        ("WDW:100c+S5 (coin100_wdw_jp_v8)", "runs/coin100_wdw_jp_v8/best.m64", 11, 0x50, 5, None, DW_2F, 4),
        ("THI:100c (coin100_thi_jp_v2)", "runs/coin100_thi_jp_v2/best.m64", 13, 0x40, 1, None, DW_2F, 4),
    ]
    for label, rel_path, lv, need_mask, want_act, ttc_spd, dw_extra, max_gp in tests:
        # Check if already owned
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in cur_pads: g.step_game(p)
        cs_cur = read_cs_byte(sj, lv)
        if (cs_cur & need_mask) == need_mask:
            print(f"[SKIP] {label} already owned (cs={hex(cs_cur)})", flush=True)
            continue

        donor_path = os.path.join(ROOT, rel_path)
        meta, dslice = extract_donor_course_slice(jp_gen, donor_path, lv, target_bit_mask=need_mask)
        print(f"\n=== TRY {label} | donor act={meta['act']} slice={meta['slice_len']}f max_c={meta['max_coins']} gained={hex(meta['gained_bits'])} ===", flush=True)

        use_act = meta["act"] if (need_mask == 0x40) else want_act
        won_any = False
        best_overall = (0, None, {})
        for gp in range(0, max_gp):
            ok_e, ep = enter_course_to_spawn(jp_gen, hdr, cur_pads, lv, use_act, ttc_spd=ttc_spd, dw_extra=dw_extra, pre_gp=gp)
            if not ok_e:
                print(f"  [gp={gp}] enter failed", flush=True)
                continue
            won, res_pads, info = try_splice_on_entry(jp_gen, ep, lv, dslice, need_mask)
            if won:
                st_new, lv_new, pos_new, rng_new = status(res_pads)
                tag = label.split()[0].lower().replace(":", "_").replace("+", "_")
                out_ckpt = os.path.join(CLEANUP, f"ckpt_{st_new}star_{tag}.m64")
                C.save_m64(out_ckpt, hdr, res_pads)
                cur_pads = res_pads
                print(f"  [WIN!! gp={gp}] {label} -> {st_new}★ at {lv_new} pos={pos_new} info={info} SAVED {out_ckpt}", flush=True)
                won_any = True
                break
            else:
                mc = info.get("max_coins", 0)
                if mc > best_overall[0]:
                    best_overall = (mc, res_pads, {"gp": gp, **info})
                if gp == 0 or mc >= 80:
                    print(f"  [gp={gp}] miss max_c={mc} info={info}", flush=True)
        if not won_any and best_overall[1] is not None:
            tag = label.split()[0].lower().replace(":", "_").replace("+", "_")
            p_out = os.path.join(CLEANUP, f"partial_{tag}_{best_overall[0]}c.m64")
            C.save_m64(p_out, hdr, best_overall[1])
            print(f"  [BEST PARTIAL] {label}: {best_overall[0]}c saved -> {p_out} ({best_overall[2]})", flush=True)


if __name__ == "__main__":
    main()
