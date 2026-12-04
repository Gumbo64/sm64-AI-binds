"""WR-Speedup-Stitch: Strictly Milestone-Audited WR TAS Segment Speedup & Soft-Funnel Stitcher!

Zero-trust auditing invariant (NEVER claims a fake speedup that skips a cap switch, cannon, key, or star!):
Every single candidate speedup MUST pass `audit_speedup()` from power-on (frame 0):
  1. Power-on exact replay `[tas[:s0] + new_seg]` in `sm64env` from frame 0.
  2. ALL `save_flags` bits preserved: Wing Cap (0x2), Metal Cap (0x4), Vanish/Invisibility Cap (0x8),
     Moat Drain (0x200), unlocked doors (0x10..0x2000), castle secret stars (MIPS/Toads).
  3. ALL 25 `cs0..cs24` course star & cannon-open (0x80) bitmasks preserved.
  4. Exact `level`, `area`, `stars`, and `keys` match at segment exit.
  5. Continuation stitch audit: replays `seg + 1` (the next WR leg) after `new_seg` and checks whether
     it ALSO completes cleanly (with Boundary-RNG portfolio support across top candidates!).

Combines TWO engines on 14 CPU threads + RTX 4080:
  - Seeded 0%-loop Monotonic Backbone Frontier (`WRChunkCVAE` + `ComboProposer v2` + `Ukikipedia Tech` +
    `HyperMarioWM-M-BLJ` + Gap-Driven Selection) pushing leads to direct goal/star/painting cuts.
  - Closed-Loop Soft-Funnel PD + `HyperMarioWM` Stitching merging fast mid-segment leads cleanly back
    onto the WR TAS tail (`ref_seg[t_merge:]`) whenever a lead reaches within soft-funnel radius!
"""
import argparse
import json
import math
import os
import time
import numpy as np
import torch

import env as E
import hyper_wm as HWM
import mlf
import wr_chunk_cvae as WRC
import wr_policy as WRP
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ, CF_FWD,
    a_mash_cushion, closed_loop_pursuit_bridges, find_goal_frame, make_goal_spec, rollout_world_closed_cam,
)
from warpweave_v3 import CI_HOLDING, CI_RED_COINS, MonotonicBackboneFrontier, WarpWeaveV3
from wr_recreate import adaptive_approach_shots, make_mono_key, rollout_chunk_cvae_closed, rollout_wr_policy_closed, segment_tas_stars

SAVE_FLAG_NAMES = {
    0x000002: "WING_CAP_SWITCH",
    0x000004: "METAL_CAP_SWITCH",
    0x000008: "VANISH_CAP_SWITCH",
    0x000010: "KEY_1",
    0x000020: "KEY_2",
    0x000040: "UNLOCKED_BASEMENT_DOOR",
    0x000080: "UNLOCKED_UPSTAIRS_DOOR",
    0x000100: "DDD_MOVED_BACK",
    0x000200: "MOAT_DRAINED",
    0x000400: "UNLOCKED_PSS_DOOR",
    0x000800: "UNLOCKED_WF_DOOR",
    0x001000: "UNLOCKED_CCM_DOOR",
    0x002000: "UNLOCKED_JRB_DOOR",
    0x004000: "UNLOCKED_BITDW_DOOR",
    0x008000: "UNLOCKED_BITFS_DOOR",
    0x010000: "CAP_ON_GROUND",
    0x020000: "CAP_ON_KLEPTO",
    0x040000: "CAP_ON_UKIKI",
    0x080000: "CAP_ON_MR_BLIZZARD",
    0x100000: "UNLOCKED_50_STAR_DOOR",
    0x1000000: "TOAD_STAR_1",
    0x2000000: "TOAD_STAR_2",
    0x4000000: "TOAD_STAR_3",
    0x8000000: "MIPS_STAR_1",
    0x10000000: "MIPS_STAR_2",
}


def decode_save_diff(before: int, after: int) -> list:
    added = after & (~before)
    names = [name for bit, name in SAVE_FLAG_NAMES.items() if added & bit]
    rem = added & (~sum(SAVE_FLAG_NAMES.keys()))
    if rem:
        names.append(f"RAW_FLAG_{hex(rem)}")
    return names


def audit_speedup(pool, tas_pads: np.ndarray, s0_idx: int, e1_idx: int, cand_seg: np.ndarray,
                  I_ref_start: np.ndarray, I_ref_end: np.ndarray, next_seg_pads: np.ndarray = None,
                  I_next_end: np.ndarray = None, is_hub: bool = False, h_prefix=None) -> dict:
    """Zero-trust power-on audit from frame 0 (or verified power-on prefix savestate `h_prefix`) verifying EVERY milestone bit + optional next-leg continuation!"""
    if h_prefix is not None:
        pool.load([0], [h_prefix])
        Iv, _, _ = pool.wm_rollout([0], cand_seg[None].astype(np.uint32))
    else:
        full_movie = np.concatenate([tas_pads[:s0_idx], cand_seg])
        pool.reset([0])
        Iv, _, _ = pool.wm_rollout([0], full_movie[None].astype(np.uint32))
    Iv = Iv[0]
    row_end = Iv[-1]

    req_save = int(I_ref_end[CI_SAVE])
    got_save = int(row_end[CI_SAVE])
    missing_save = req_save & (~got_save)
    missing_save_names = decode_save_diff(got_save, req_save)

    ref_cs = I_ref_end[CI_CS0:CI_CS_END].astype(np.int32)
    got_cs = row_end[CI_CS0:CI_CS_END].astype(np.int32)
    missing_cs = [(c, int(ref_cs[c] & (~got_cs[c]))) for c in range(25) if (ref_cs[c] & (~got_cs[c])) != 0]

    lvl_ok = int(row_end[CI_LEVEL]) == int(I_ref_end[CI_LEVEL])
    area_ok = int(row_end[CI_AREA]) == int(I_ref_end[CI_AREA])
    stars_ok = int(row_end[CI_STARS]) >= int(I_ref_end[CI_STARS])
    keys_ok = int(row_end[CI_KEYS]) >= int(I_ref_end[CI_KEYS])
    save_ok = (missing_save == 0)
    cs_ok = (len(missing_cs) == 0)
    seg_ok = bool(lvl_ok and area_ok and stars_ok and keys_ok and save_ok and cs_ok)

    # Check continuation on `seg + 1` (proves stitch doesn't break next WR leg!)
    cont_ok = False
    if seg_ok and next_seg_pads is not None and I_next_end is not None and len(next_seg_pads) > 0:
        if h_prefix is not None:
            pool.load([0], [h_prefix])
            Ic, _, _ = pool.wm_rollout([0], np.concatenate([cand_seg, next_seg_pads])[None].astype(np.uint32))
        else:
            full_cont = np.concatenate([tas_pads[:s0_idx], cand_seg, next_seg_pads])
            pool.reset([0])
            Ic, _, _ = pool.wm_rollout([0], full_cont[None].astype(np.uint32))
        rc = Ic[0, -1]
        n_save_ok = (int(rc[CI_SAVE]) & int(I_next_end[CI_SAVE])) == int(I_next_end[CI_SAVE])
        n_cs_ok = ((rc[CI_CS0:CI_CS_END].astype(np.int32) & I_next_end[CI_CS0:CI_CS_END].astype(np.int32)) == I_next_end[CI_CS0:CI_CS_END].astype(np.int32)).all()
        cont_ok = bool(
            int(rc[CI_LEVEL]) == int(I_next_end[CI_LEVEL])
            and int(rc[CI_STARS]) >= int(I_next_end[CI_STARS])
            and int(rc[CI_KEYS]) >= int(I_next_end[CI_KEYS])
            and n_save_ok and n_cs_ok
        )

    return dict(
        seg_ok=seg_ok,
        cont_ok=cont_ok,
        saved=int((e1_idx - s0_idx) - len(cand_seg)),
        new_len=len(cand_seg),
        orig_len=int(e1_idx - s0_idx),
        lvl_ok=lvl_ok, area_ok=area_ok, stars_ok=stars_ok, keys_ok=keys_ok,
        save_ok=save_ok, cs_ok=cs_ok,
        milestones_gained=decode_save_diff(int(I_ref_start[CI_SAVE]), got_save),
        missing_save_names=missing_save_names,
        missing_cs=missing_cs,
    )


def optimize_and_stitch_wr_seg(
    ww: WarpWeaveV3, cvae: WRC.WRChunkCVAE, wr_pol: WRP.WRTrackPolicy,
    tas_pads: np.ndarray, seg: dict, next_seg: dict = None,
    max_iters: int = 120, max_secs: float = 20.0,
):
    """Speed up a real human WR TAS segment & soft-funnel stitch back onto the WR tail — with ZERO-TRUST MILESTONE AUDIT!"""
    t0 = time.time()
    s0_idx = seg["start"] + 1
    e1_idx = seg["end"] + 1
    ref_seg = tas_pads[s0_idx:e1_idx]
    wr_len = len(ref_seg)

    h_seg_start = ww.pool.replay(0, tas_pads[:s0_idx])
    ww.pool.load([0], [h_seg_start])
    I_ref, F_ref, _ = ww.pool.wm_rollout([0], ref_seg[None].astype(np.uint32))
    I_ref, F_ref = I_ref[0], F_ref[0]

    # Pre-replay next WR segment for continuation stitch verification
    next_seg_pads = None
    I_next_end = None
    if next_seg is not None:
        ns0, ne1 = next_seg["start"] + 1, next_seg["end"] + 1
        if ns0 == e1_idx and (ne1 - ns0) > 10:
            next_seg_pads = tas_pads[ns0:ne1]
            In_r, _, _ = ww.pool.wm_rollout([0], next_seg_pads[None].astype(np.uint32))
            I_next_end = In_r[0, -1].copy()

    # Exact milestone spec (STRICTLY enforces EVERY save_flag bit — Wing/Metal/Vanish Cap, doors, moat — AND cs0..cs24!)
    gspec = make_goal_spec(I_ref[-1], is_hub=(seg["kind"] == "hub"))
    # Keep exact act for hub legs too so stitching into the next WR leg selects the exact same Act!
    ref_pos = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
    ref_ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
    cidx = np.nonzero(ref_ctrl)[0]
    if len(cidx) < 30:
        ww.pool.free([h_seg_start])
        return dict(seg_id=seg["id"], saved=0, reason="short_ctrl"), None

    first_ctrl = int(cidx[0])
    end_ctrl = int(cidx[-1])
    end_goal_pos = ref_pos[end_ctrl]
    milestones_req = decode_save_diff(int(I_ref[0, CI_SAVE]), int(I_ref[-1, CI_SAVE]))

    # Seed coarse 0%-loop monotonic frontier with WR checkpoints every ~35 frames so we optimize ANY part of the leg
    # AND immediately attempt soft-funnel stitches back onto ref_seg[t_merge:] whenever a lead appears!
    frontier = MonotonicBackboneFrontier(ref_pos, ref_ctrl, h_bin=240.0, max_nodes=180, step_u=220.0, max_dt=35)
    M = len(frontier.pts)
    pt_f = frontier.pt_frames
    ref_red_pt = I_ref[pt_f, CI_RED_COINS].astype(np.int32)
    ref_hold_pt = (I_ref[pt_f, CI_HOLDING] > 0).astype(np.int32)
    ref_save_pt = I_ref[pt_f, CI_SAVE].astype(np.int64)

    def valid_ms(pi: int, Ir: np.ndarray) -> bool:
        if int(Ir[CI_RED_COINS]) < int(ref_red_pt[pi]):
            return False
        if int(ref_hold_pt[pi]) == 1 and int(Ir[CI_HOLDING] > 0) == 0:
            return False
        rs = int(ref_save_pt[pi])
        return (int(Ir[CI_SAVE]) & rs) == rs

    # Seed ~16 evenly-spaced WR checkpoints into frontier
    seed_pis = sorted(set(np.linspace(0, max(0, M - 2), min(16, max(2, M - 1))).astype(int).tolist()))
    for pi in seed_pis:
        f_pt = int(pt_f[pi])
        if f_pt <= 0 or f_pt >= end_ctrl:
            continue
        ww.pool.load([0], [h_seg_start])
        ww.pool.wm_rollout([0], ref_seg[:f_pt][None].astype(np.uint32))
        hs = ww.pool.save([0])[0]
        # Count transitions & hold flips up to f_pt
        c_sub = ref_ctrl[:f_pt + 1]
        tr_c = int(((c_sub[1:]) & (~c_sub[:-1])).sum())
        h_sub = (I_ref[:f_pt + 1, CI_HOLDING] > 0).astype(np.int32)
        hf_c = int((h_sub[1:] != h_sub[:-1]).sum())
        ck = make_mono_key(pi, tr_c, hf_c, I_ref[f_pt])
        if frontier.try_add(ww.pool, ck, f_pt, float(frontier.arc[pi]), pi, I_ref[f_pt], F_ref[f_pt], ref_seg[:f_pt], hs, is_seed=True):
            frontier.cells[ck]["trans_cnt"] = tr_c
            frontier.cells[ck]["hold_flips"] = hf_c
            frontier.cells[ck]["prev_hold"] = int(h_sub[-1])

    best_pads = ref_seg.copy()
    best_len = wr_len
    cand_portfolio = []  # collect top verified faster candidates (for Boundary-RNG continuation audit!)
    stitch_wins = 0
    direct_wins = 0
    cush_coast = a_mash_cushion(260)

    for it in range(max_iters):
        if time.time() - t0 > max_secs:
            break
        if not frontier.cells:
            break

        # Gap-Driven Selection: prioritize non-seed cells with a POSITIVE lead over WR (`pt_frames[pi] - frame > 0`)
        # that hasn't propagated forward yet, plus fresh WR seed checkpoints!
        items = list(frontier.cells.items())
        ws = []
        for k, v in items:
            pi = v["pt_idx"]
            if not valid_ms(pi, v["I_row"]):
                ws.append(0.01)
                continue
            lead = max(0, int(pt_f[pi]) - v["frame"])
            pi_fwd = min(M - 1, pi + 4)
            lead_fwd = max(0, int(pt_f[pi_fwd]) - int(frontier.best_f_at_pi[pi_fwd]))
            gap = max(0, lead - lead_fwd)
            w_val = (1.0 + 0.5 * gap + (4.0 if (not v["is_seed"] and lead > 0) else 0.0)) / (1.0 + 0.9 * v["visits"])
            if M - 1 - pi <= 4:
                w_val *= 2.0
            ws.append(w_val)
        w = np.array(ws, dtype=np.float64)
        w /= w.sum()
        ck_start, node = items[int(ww.rng.choice(len(items), p=w))]
        node["visits"] += 1
        f_start = node["frame"]
        if f_start >= best_len - 4:
            continue

        pos_now = np.array([node["F_row"][CF_PX], node["F_row"][CF_PY], node["F_row"][CF_PZ]], dtype=np.float32)
        hspd = float(math.hypot(float(node["F_row"][CF_VX]), float(node["F_row"][CF_VZ])))
        act_now = int(node["I_row"][CI_ACTION])
        d_end = float(np.linalg.norm(pos_now - end_goal_pos))
        lead_now = int(pt_f[node["pt_idx"]]) - f_start

        # 1) If we ALREADY hold a >=1f lead on a non-seed node, attempt CLOSED-LOOP SOFT-FUNNEL STITCH back onto WR tail!
        if (not node["is_seed"]) and lead_now >= 1 and node["pt_idx"] < M - 2:
            # Target WR frame slightly ahead (`+20..+36` frames along WR!) for closed-loop pursuit merge
            f_tgt_ref = min(end_ctrl - 4, int(pt_f[node["pt_idx"]]) + int(ww.rng.choice([20, 30])))
            B_br = max(12, min(32, f_tgt_ref - f_start - 1))
            if f_tgt_ref > f_start + B_br and f_tgt_ref < wr_len - 5:
                sub_ref_pads = ref_seg[f_tgt_ref - B_br:f_tgt_ref]
                sub_I = I_ref[f_tgt_ref - B_br:f_tgt_ref]
                sub_F = F_ref[f_tgt_ref - B_br:f_tgt_ref]
                br_pads, br_errs = closed_loop_pursuit_bridges(
                    ww.pool, node["handle"], node["I_row"], node["F_row"],
                    sub_ref_pads, sub_I, sub_F, B_frames=B_br, n_arms=min(10, ww.pool_size),
                )
                # Test top-4 lowest (pos + 2*vel) error bridges spliced directly onto ref_seg[f_tgt_ref:]!
                best_k = np.argsort(br_errs)[:4]
                tail = ref_seg[f_tgt_ref:]
                seqs = [np.concatenate([br_pads[k], tail]) for k in best_k]
                pad_arr = np.stack(seqs, 0).astype(np.uint32)
                slots = list(range(len(seqs)))
                ww.pool.load(slots, [node["handle"]] * len(seqs))
                Is_st, _, _ = ww.pool.wm_rollout(slots, pad_arr)
                for j in range(len(seqs)):
                    td = find_goal_frame(Is_st[j], gspec)
                    if td > 0 and (f_start + td) < wr_len:
                        cand = np.concatenate([node["pads"], pad_arr[j, :td]])
                        cand_portfolio.append(cand)
                        if len(cand) < best_len:
                            sv = best_len - len(cand)
                            best_pads, best_len = cand, len(cand)
                            stitch_wins += 1
                            print(
                                f"    [STITCH WIN seg {seg['id']:2d}] it {it:3d}: {wr_len}f -> {best_len}f (-{wr_len - best_len}f!) via soft-funnel @ f_ref={f_tgt_ref}",
                                flush=True,
                            )

        # 2) Portfolio exploration from `node`: 55% WRChunkCVAE (K=24) + 25% ComboProposer+Ukikipedia+WM + 20% WRTrackPolicy!
        m_pick = it % 10
        if m_pick < 6:
            n_ch = int(ww.rng.choice([3, 4]))
            H = n_ch * 12
            f_ref0 = min(end_ctrl, int(pt_f[node["pt_idx"]]))
            pads_exec, Is, Fs = rollout_chunk_cvae_closed(
                ww, cvae, node, ref_pos[:end_ctrl + 1], f_ref0,
                K=min(24, ww.pool_size), n_chunks=n_ch, exec_steps=12,
                z_scale=float(ww.rng.choice([0.85, 1.15, 1.45])), temp_btn=0.40, temp_dir=0.40,
            )
            K = len(pads_exec)
        elif m_pick < 8:
            H = int(ww.rng.choice([24, 34]))
            goal_xyz, tgt_pi = frontier.lookahead_goal(node["pt_idx"], ahead_u=float(ww.rng.choice([350.0, 650.0, 1000.0])))
            if tgt_pi >= M - 2 or d_end < 600.0:
                goal_xyz = end_goal_pos
            p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
            pbtn_np = np.array([
                float((p_prev >> 16) & E.A_BTN != 0),
                float((p_prev >> 16) & E.B_BTN != 0),
                float((p_prev >> 16) & E.Z_BTN != 0),
            ], dtype=np.float32)
            th_c, mg_c, btn_c = ww._generate_and_screen(
                node["I_row"], node["F_row"], pbtn_np, goal_xyz, H=H, n_cp=80, n_tech=140, do_bptt=False,
            )
            K = len(th_c)
            cam0 = np.full(K, float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
            pads_exec, Is, Fs = rollout_world_closed_cam(ww.pool, [node["handle"]] * K, cam0, th_c, mg_c, btn_c, chunk=5)
        else:
            H = int(ww.rng.choice([36, 48]))
            f_ref0 = min(end_ctrl, int(pt_f[node["pt_idx"]]))
            pads_exec, Is, Fs = rollout_wr_policy_closed(
                ww, wr_pol, node, ref_pos[:end_ctrl + 1], f_ref0,
                K=min(16, ww.pool_size), H=H, temp_btn=0.75, temp_dir=0.85,
            )
            K = len(pads_exec)

        # 3) Check direct goal / star grab / painting entry (strict `gspec` with ALL save_flags & cs0..cs24!)
        wins_dummy = []
        prev_bl = best_len
        best_pads_new, best_len = ww._check_rollouts_for_goal(
            node, pads_exec, Is, Fs, gspec, end_goal_pos, best_pads, best_len,
            dict(id=seg["id"], name=f"L{seg['lvl_start']}", end_name=f"L{seg['lvl_end']}", stars_start=seg["stars_start"]),
            it, wins_dummy, wr_len, cand_pool=cand_portfolio,
        )
        if best_len < prev_bl:
            best_pads = best_pads_new
            direct_wins += 1

        # 4) Insert faster intermediate states into our 0%-loop coarse monotonic `is_grounded` frontier!
        t_cnt0 = node.get("trans_cnt", 0)
        h_flp0 = node.get("hold_flips", 0)
        p_hld0 = node.get("prev_hold", 0)
        sim_pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        pt_idx_all, arc_all, dist_all = frontier.project_local(sim_pos, node["pt_idx"], node["pt_idx"] + 24)
        check_ts = list(range(3, H, 4))
        if (H - 1) not in check_ts:
            check_ts.append(H - 1)

        new_best = {}
        for k in range(K):
            c_arr = (Is[k, :, CI_CTRL] == 1) & (Is[k, :, CI_PMODE] == 0)
            h_arr = (Is[k, :, CI_HOLDING] > 0).astype(np.int32)
            tr_cum = np.cumsum(np.concatenate([[0], (c_arr[1:] & (~c_arr[:-1])).astype(np.int32)]))
            hf_cum = np.cumsum(np.concatenate([[int(h_arr[0] != p_hld0)], (h_arr[1:] != h_arr[:-1]).astype(np.int32)]))
            for t in check_ts:
                if not c_arr[t] or Is[k, t, CI_LEVEL] != seg["lvl_start"]:
                    continue
                f_abs = f_start + t + 1
                if f_abs >= best_len - 2:
                    continue
                if float(dist_all[k, t]) > 1400.0:
                    continue
                pi = int(pt_idx_all[k, t])
                # ONLY insert states that are strictly faster than WR at waypoint `pi` (or within +6f near a branch!)
                if f_abs > int(pt_f[pi]) + 6:
                    continue
                if not valid_ms(pi, Is[k, t]):
                    continue
                tc_t = t_cnt0 + int(tr_cum[t])
                hf_t = h_flp0 + int(hf_cum[t])
                ck = make_mono_key(pi, tc_t, hf_t, Is[k, t])
                old = frontier.cells.get(ck)
                if old is not None and old["frame"] <= f_abs:
                    continue
                prev_nb = new_best.get(ck)
                if prev_nb is None or f_abs < prev_nb[0]:
                    new_best[ck] = (f_abs, float(arc_all[k, t]), pi, k, t, tc_t, hf_t, int(h_arr[t]))

        if new_best:
            # Prioritize largest positive lead over WR!
            picks = sorted(new_best.items(), key=lambda kv: (kv[1][0] - int(pt_f[kv[1][2]]), kv[1][0]))[:8]
            by_len = {}
            for ck, tup in picks:
                by_len.setdefault(tup[4] + 1, []).append((ck, tup))
            for L_seq, grp in by_len.items():
                slots = list(range(len(grp)))
                arr = np.stack([pads_exec[tup[3], :tup[4] + 1] for _, tup in grp], 0).astype(np.uint32)
                ww.pool.load(slots, [node["handle"]] * len(grp))
                ww.pool.wm_rollout(slots, arr)
                hs_list = ww.pool.save(slots)
                for (ck, (f_abs, ap, pi, k, t, tc_t, hf_t, h_now)), hs in zip(grp, hs_list):
                    full_p = np.concatenate([node["pads"], pads_exec[k, :t + 1]])
                    if frontier.try_add(ww.pool, ck, f_abs, ap, pi, Is[k, t], Fs[k, t], full_p, hs, is_seed=False, protect_key=ck_start):
                        frontier.cells[ck]["trans_cnt"] = tc_t
                        frontier.cells[ck]["hold_flips"] = hf_t
                        frontier.cells[ck]["prev_hold"] = h_now

    frontier.free_all(ww.pool)
    ww.pool.free([h_seg_start])

    # ZERO-TRUST INDEPENDENT POWER-ON MILESTONE + CONTINUATION AUDIT across top candidates!
    # Deduplicate & sort candidates fastest-first
    uniq = {}
    for c in cand_portfolio:
        if len(c) < wr_len:
            uniq.setdefault(len(c), c)
    sorted_cands = [uniq[L] for L in sorted(uniq.keys())[:8]]

    best_audited = None
    best_cont_audited = None
    for c in sorted_cands:
        aud = audit_speedup(ww.pool, tas_pads, s0_idx, e1_idx, c, I_ref[0], I_ref[-1], next_seg_pads, I_next_end, is_hub=(seg["kind"] == "hub"))
        if aud["seg_ok"]:
            if best_audited is None or aud["saved"] > best_audited[0]["saved"]:
                best_audited = (aud, c)
            if aud["cont_ok"] and (best_cont_audited is None or aud["saved"] > best_cont_audited[0]["saved"]):
                best_cont_audited = (aud, c)

    chosen = best_cont_audited if best_cont_audited is not None else best_audited
    if chosen is not None:
        aud, c_best = chosen
        res = dict(
            seg_id=seg["id"], kind=seg["kind"], lvl_start=seg["lvl_start"], lvl_end=seg["lvl_end"],
            wr_len=wr_len, new_len=aud["new_len"], saved=aud["saved"],
            seg_ok=aud["seg_ok"], cont_ok=aud["cont_ok"],
            milestones_req=milestones_req, milestones_gained=aud["milestones_gained"],
            stitch_wins=stitch_wins, direct_wins=direct_wins,
            secs=round(time.time() - t0, 1),
        )
        return res, c_best
    return dict(
        seg_id=seg["id"], kind=seg["kind"], lvl_start=seg["lvl_start"], lvl_end=seg["lvl_end"],
        wr_len=wr_len, new_len=wr_len, saved=0, seg_ok=False, cont_ok=False,
        milestones_req=milestones_req, milestones_gained=[],
        stitch_wins=stitch_wins, direct_wins=direct_wins,
        secs=round(time.time() - t0, 1),
    ), None


def main():
    ap = argparse.ArgumentParser(description="WR-Speedup-Stitch: Milestone-Audited WR TAS Speedup & Stitching")
    ap.add_argument("--tas", default=os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"))
    ap.add_argument("--cvae", default=os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"))
    ap.add_argument("--wr-policy", default=os.path.join(E.CKPT_DIR, "wr_track_policy.pt"))
    ap.add_argument("--max-segs", type=int, default=16)
    ap.add_argument("--seg-secs", type=float, default=18.0)
    ap.add_argument("--threads", type=int, default=14)
    args = ap.parse_args()

    tas_pads = E.read_movie(args.tas)
    ww = WarpWeaveV3(args.wm, args.combo, threads=args.threads, pool_size=28)
    cvae, _ = WRC.load_chunk_cvae(args.cvae, ww.dev)
    wr_pol, _ = WRP.load_wr_policy(args.wr_policy, ww.dev)

    # Include ALL legs (including cap switch courses like VCutM/TotWC/CotMC!) to verify zero-trust milestone audit!
    all_segs = segment_tas_stars(ww.pool, tas_pads, max_frames=80_000, skip_blj=False)
    segs = all_segs[:args.max_segs]
    print(f"=== WR-Speedup-Stitch ({os.path.basename(args.tas)}, 14 threads): {len(segs)} WR legs (ZERO-TRUST MILESTONE AUDIT!) ===", flush=True)

    results = []
    tot_seg_saved = 0
    tot_cont_saved = 0
    with mlf.start_run("taswm-wr-speedup", f"wr_speedup_{os.path.basename(args.tas)}_{len(segs)}", vars(args)):
        for idx, seg in enumerate(segs):
            nxt = all_segs[idx + 1] if idx + 1 < len(all_segs) else None
            r, cand = optimize_and_stitch_wr_seg(
                ww, cvae, wr_pol, tas_pads, seg, next_seg=nxt,
                max_iters=140, max_secs=args.seg_secs,
            )
            results.append(r)
            if r["seg_ok"] and r["saved"] > 0:
                tot_seg_saved += r["saved"]
                if r["cont_ok"]:
                    tot_cont_saved += r["saved"]
            ms_s = f" ms={r['milestones_req']}" if r["milestones_req"] else ""
            if r["seg_ok"] and r["saved"] > 0:
                tag = "CONT_VERIFIED!" if r["cont_ok"] else "SEG_VERIFIED (next RNG shift)"
                print(
                    f"  [WR seg {seg['id']:2d} {seg['kind']:6s} L{seg['lvl_start']:2d}->L{seg['lvl_end']:2d} wr={r['wr_len']:4d}f] "
                    f"BEAT WR -{r['saved']:3d}f -> {r['new_len']}f [{tag}]{ms_s} ({r['secs']}s)",
                    flush=True,
                )
            else:
                print(
                    f"  [WR seg {seg['id']:2d} {seg['kind']:6s} L{seg['lvl_start']:2d}->L{seg['lvl_end']:2d} wr={r['wr_len']:4d}f] "
                    f"matched WR (0f saved){ms_s} ({r['secs']}s)",
                    flush=True,
                )
            mlf.log_metrics(dict(
                segs_done=len(results),
                tot_seg_saved=tot_seg_saved,
                tot_cont_saved=tot_cont_saved,
                segs_beaten=sum(1 for x in results if x["seg_ok"] and x["saved"] > 0),
                cont_beaten=sum(1 for x in results if x["cont_ok"] and x["saved"] > 0),
            ), step=len(results))

        out_p = os.path.join(E.RUNS_DIR, f"wr_speedup_{os.path.basename(args.tas)}.json")
        json.dump(results, open(out_p, "w"), indent=2)
        mlf.log_artifact(out_p)
        print(
            f"\n[WR-Speedup-Stitch DONE] {len(results)} WR legs audited | "
            f"SEG_VERIFIED: -{tot_seg_saved}f ({sum(1 for x in results if x['seg_ok'] and x['saved']>0)} legs) | "
            f"CONT_STITCHED: -{tot_cont_saved}f ({sum(1 for x in results if x['cont_ok'] and x['saved']>0)} legs)",
            flush=True,
        )


if __name__ == "__main__":
    main()
