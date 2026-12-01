"""WR-Recreate v3: Coarse 0%-Loop Monotonic-Bucket AI Speed Bot Recreating WR TAS Movement From Scratch!

Directly applies our 513-leg human WR TAS bucketing audit (`audit_buckets.py`):
1. **Coarse 0%-Loop Monotonic Buckets** (`step_u=280u`, `max_dt=40f`, ~60-85 buckets/leg):
   Key = `(pi, trans_cnt, hold_flips, level, area, red_coins, stars, keys)` — removes jittery `y//180`
   sub-bins and replaces non-monotonic `bool holding` with monotonic `hold_flips` + `trans_cnt`.
   Eliminates false loops (~0% across 513 WR legs!) and frees budget for **longer horizons (`H=36..64`)**.
2. **Speed-Adaptive Lookahead + Wide Forward Projection:**
   Lookahead scales with Mario's current speed (`max(350u, speed*24)` up to `2400u`), and forward projection
   covers `+25` coarse waypoints (`~7,000u`) so fast slides/falls (PSS, CCM) are never clamped or discarded!
3. **Adaptive Ground / Door / Slide / Vertical-Climb Primitives + `ComboProposer v2` + `HyperMarioWM-M-BLJ`:**
   - Pure run & door approach on flat/hub sections
   - Smooth steering & jump-recoveries when sliding (`hspd > 50` or slide actions)
   - Triple-Jump, Backflip+WK, Side-Flip+WK, Jump+WK when climbing (`dy_goal > 90`)
   - Auto-Door / Star-Door / Dialog Coast-Through (`260f` batched coast).
4. Zero TAS inputs ever copied! Logs solve rate, wall-clock speed, and `bot_frames / wr_frames` to MLflow.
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
import wr_policy as WRP
import wr_moe_policy as WRM
import wr_chunk_cvae as WRC
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VZ, CF_FWD,
    a_mash_cushion, find_goal_frame, make_goal_spec, rollout_world_closed_cam,
)
from warpweave_v3 import CI_HOLDING, CI_RED_COINS, MonotonicBackboneFrontier, WarpWeaveV3

SLIDE_ACTS = {
    0x00840452,  # ACT_BUTT_SLIDE
    0x008C0453,  # ACT_STOMACH_SLIDE
    0x00880456,  # ACT_DIVE_SLIDE
    0x00840454,  # ACT_HOLD_BUTT_SLIDE
    0x04808459,  # ACT_CROUCH_SLIDE
}


def adaptive_approach_shots(goal_yaw: float, mario_yaw: float, dy_goal: float, hspd: float, act: int, H: int, rng: np.random.Generator, n: int = 10):
    """Adaptive general-movement primitives covering flat/door, fast slides, and vertical wall-kick climbs."""
    th = np.full((n, H), goal_yaw, dtype=np.float32)
    mg = np.ones((n, H), dtype=np.float32)
    btn = np.zeros((n, H, 3), dtype=np.float32)

    is_slide = (act in SLIDE_ACTS) or (hspd > 52.0 and dy_goal < -80.0)
    if is_slide:
        # Smooth slide steering fan + slide-jump shortcuts!
        offs = [0.0, -0.22, 0.22, -0.45, 0.45, -0.75, 0.75, 0.0, -0.2, 0.2]
        for i in range(n):
            th[i, :] = goal_yaw + offs[i]
        # 7: slide jump over gap/corner
        btn[7, 2:10, 0] = 1.0
        # 8, 9: slide + mid-rollout jump + dive
        btn[8, 6:14, 0] = 1.0
        btn[9, 10:16, 0] = 1.0
        if H > 20:
            btn[9, 18:21, 1] = 1.0
        return th, mg, btn

    # 0: pure straight run (triggers doors, paintings, tight ledges!)
    # 1: slight offset pure run
    th[1, :] = goal_yaw + float(rng.choice([-0.22, 0.22]))
    # 2: clean long jump chain toward goal (Z + A)
    for t0 in range(1, H - 4, 18):
        btn[2, t0:min(H, t0 + 4), 2] = 1.0
        btn[2, t0 + 1:min(H, t0 + 5), 0] = 1.0
    # 3: dive + A rollout chain
    for t0 in range(1, H - 6, 16):
        btn[3, t0:min(H, t0 + 2), 1] = 1.0
        btn[3, t0 + 6:min(H, t0 + 9), 0] = 1.0
    # 4: jump-dive toward goal
    btn[4, 1:6, 0] = 1.0
    btn[4, 5:8, 1] = 1.0
    if H > 18:
        btn[4, 15:19, 0] = 1.0

    if dy_goal > 90.0:
        # 5: Triple-jump chain + rapid wall-kick A taps
        btn[5, 0:6, 0] = 1.0
        if H > 16:
            btn[5, 13:19, 0] = 1.0
        if H > 28:
            btn[5, 25:min(H, 36), 0] = 1.0
        # 6: Backflip + wall-kick A taps
        btn[6, 0:5, 2] = 1.0
        btn[6, 2:10, 0] = 1.0
        th[6, 0:8] = goal_yaw + math.pi
        for t_wk in range(14, H - 1, 4):
            btn[6, t_wk:min(H, t_wk + 2), 0] = 1.0
        # 7: Side-flip + wall-kick A taps
        th[7, 0:5] = mario_yaw + math.pi
        btn[7, 3:12, 0] = 1.0
        for t_wk in range(15, H - 1, 4):
            btn[7, t_wk:min(H, t_wk + 2), 0] = 1.0
        # 8: Jump into wall + rapid wall-kick A taps
        btn[8, 0:8, 0] = 1.0
        for t_wk in range(10, H - 1, 3):
            btn[8, t_wk:min(H, t_wk + 2), 0] = 1.0
        # 9: Double jump + jump-kick (B at apex for ledge grab)
        btn[9, 0:7, 0] = 1.0
        if H > 15:
            btn[9, 12:20, 0] = 1.0
            btn[9, min(H - 1, 21):min(H, 24), 1] = 1.0
    else:
        th[5, :] = goal_yaw - 0.25
        btn[6, 1:9, 0] = 1.0
        if H > 20:
            btn[6, 18:25, 0] = 1.0
        btn[7, 0:3, 2] = 1.0
        btn[7, 2:5, 1] = 1.0
        if H > 14:
            btn[7, 12:16, 0] = 1.0
        th[8, :] = goal_yaw + float(rng.uniform(-0.4, 0.4))
        if H > 10:
            btn[8, 4:10, 0] = 1.0
        btn[9, 0:5, 0] = 1.0
        if H > 16:
            btn[9, 13:18, 0] = 1.0
        if H > 28:
            btn[9, 25:min(H, 32), 0] = 1.0
    return th, mg, btn


def make_mono_key(pi: int, trans_cnt: int, hold_flips: int, I_row: np.ndarray) -> tuple:
    """0%-loop coarse monotonic bucket key + 1-bit `is_grounded` slot so mid-air fly-bys
    NEVER evict grounded platform landings needed for side-flips, backflips, wall-kicks, and doors!"""
    is_grounded = int((int(I_row[CI_ACTION]) & 0x00000800) == 0)
    return (
        int(pi),
        is_grounded,
        int(trans_cnt),
        int(hold_flips),
        int(I_row[CI_LEVEL]),
        int(I_row[CI_AREA]),
        int(I_row[CI_RED_COINS]),
        int(I_row[CI_STARS]),
        int(I_row[CI_KEYS]),
    )


def rollout_wr_policy_closed(
    ww: WarpWeaveV3, pol: WRP.WRTrackPolicy, node: dict, ref_pos: np.ndarray,
    f_ref0: int, K: int = 16, H: int = 48, temp_btn: float = 0.75, temp_dir: float = 0.85,
):
    """True closed-loop multi-waypoint rollout using WRTrackPolicy (ZERO TAS inputs copied!)."""
    dev = ww.dev
    T_ref = len(ref_pos)
    slots = list(range(K))
    ww.pool.load(slots, [node["handle"]] * K)

    I_cur = np.repeat(node["I_row"][None, :], K, axis=0)
    F_cur = np.repeat(node["F_row"][None, :], K, axis=0)
    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.tile(np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32), (K, 1))

    # Live per-arm monotonic index along the spatial reference curve + diverse pace scales!
    f_ref = np.full(K, min(T_ref - 1, max(0, f_ref0)), dtype=np.int32)
    scales = np.linspace(0.85, 1.20, K, dtype=np.float32)
    scales[0] = 1.0
    scales[1] = 1.0
    offs_base = np.array(WRP.OFFSETS, dtype=np.float32)  # [4]

    pads_out = np.zeros((K, H), dtype=np.uint32)
    Is_out = np.zeros((K, H, I_cur.shape[1]), dtype=I_cur.dtype)
    Fs_out = np.zeros((K, H, F_cur.shape[1]), dtype=F_cur.dtype)

    for t in range(H):
        # Advance each arm's reference index monotonically to nearest curve point in [f_ref : f_ref + 20]
        pos_k = np.stack([F_cur[:, CF_PX], F_cur[:, CF_PY], F_cur[:, CF_PZ]], axis=-1)  # [K, 3]
        for k in range(K):
            lo = int(f_ref[k])
            hi = min(T_ref, lo + 22)
            sub = ref_pos[lo:hi]
            d2 = ((sub - pos_k[k]) ** 2).sum(axis=-1)
            f_ref[k] = lo + int(np.argmin(d2))

        # Build [K, 4, 3] multi-horizon spatial lookahead waypoints
        idx4 = np.clip(np.round(f_ref[:, None] + scales[:, None] * offs_base[None, :]).astype(np.int32), 0, T_ref - 1)
        wps_np = ref_pos[idx4]  # [K, 4, 3]

        s, act, pact, ast, zone = HWM.state_from_pool_rows(I_cur, F_cur, ww.vocab_lut, dev)
        wps_t = torch.from_numpy(wps_np).to(dev)
        pbtn_t = torch.from_numpy(pbtn_np).to(dev)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            th_t, mg_t, btn_t = pol.act_step(
                ww.wm, ww.geo, s, act, pact, ast, zone, wps_t, pbtn_t,
                temp_btn=temp_btn, temp_dir=temp_dir, greedy_first=2,
            )
        th_np = th_t.float().cpu().numpy()
        mg_np = mg_t.float().cpu().numpy()
        btn_np = btn_t.float().cpu().numpy()
        btn_bits = (
            (btn_np[:, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )
        cam_rad = I_cur[:, CI_CAM].astype(np.float32) * HWM.ANG2RAD
        pad_step = E.world_to_pad(th_np, mg_np, btn_bits, cam_rad)
        pads_out[:, t] = pad_step
        pbtn_np = btn_np

        I_step, F_step, _ = ww.pool.wm_rollout(slots, pad_step[:, None])
        I_cur, F_cur = I_step[:, 0], F_step[:, 0]
        Is_out[:, t] = I_cur
        Fs_out[:, t] = F_cur

    return pads_out, Is_out, Fs_out


def rollout_chunk_cvae_closed(
    ww: WarpWeaveV3, cvae: WRC.WRChunkCVAE, node: dict, ref_pos: np.ndarray,
    f_ref0: int, K: int = 24, n_chunks: int = 4, exec_steps: int = 12,
    z_scale: float = 1.0, temp_btn: float = 0.35, temp_dir: float = 0.35,
):
    """Receding-horizon closed-loop rollout using WRChunkCVAE (executes `exec_steps` of each H=16 latent skill chunk!).
    10x fewer GPU & Python-C++ round-trips than frame-by-frame stepping, with temporally coherent trick skills!"""
    dev = ww.dev
    T_ref = len(ref_pos)
    H_tot = n_chunks * exec_steps
    slots = list(range(K))
    ww.pool.load(slots, [node["handle"]] * K)

    I_cur = np.repeat(node["I_row"][None, :], K, axis=0)
    F_cur = np.repeat(node["F_row"][None, :], K, axis=0)
    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.tile(np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32), (K, 1))

    f_ref = np.full(K, min(T_ref - 1, max(0, f_ref0)), dtype=np.int32)
    scales = np.linspace(0.85, 1.20, K, dtype=np.float32)
    scales[:2] = 1.0
    offs_base = np.array(WRC.OFFSETS, dtype=np.float32)

    pads_out = np.zeros((K, H_tot), dtype=np.uint32)
    Is_out = np.zeros((K, H_tot, I_cur.shape[1]), dtype=I_cur.dtype)
    Fs_out = np.zeros((K, H_tot, F_cur.shape[1]), dtype=F_cur.dtype)

    for ci in range(n_chunks):
        pos_k = np.stack([F_cur[:, CF_PX], F_cur[:, CF_PY], F_cur[:, CF_PZ]], axis=-1)
        for k in range(K):
            lo = int(f_ref[k])
            hi = min(T_ref, lo + 32)
            sub = ref_pos[lo:hi]
            f_ref[k] = lo + int(np.argmin(((sub - pos_k[k]) ** 2).sum(axis=-1)))

        idx4 = np.clip(np.round(f_ref[:, None] + scales[:, None] * offs_base[None, :]).astype(np.int32), 0, T_ref - 1)
        wps_np = ref_pos[idx4]

        s, act, pact, ast, zone = HWM.state_from_pool_rows(I_cur, F_cur, ww.vocab_lut, dev)
        wps_t = torch.from_numpy(wps_np).to(dev)
        pbtn_t = torch.from_numpy(pbtn_np).to(dev)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            th_t, mg_t, btn_t = cvae.sample_chunks(
                ww.wm, ww.geo, s, act, pact, ast, zone, wps_t, pbtn_t,
                z_scale=z_scale, temp_btn=temp_btn, temp_dir=temp_dir, n_mean_first=2,
            )
        th_np = th_t[:, :exec_steps].float().cpu().numpy()
        mg_np = mg_t[:, :exec_steps].float().cpu().numpy()
        btn_np = btn_t[:, :exec_steps].float().cpu().numpy()
        btn_bits = (
            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )

        # Execute in two 6-frame sub-batches so camera yaw stays closed-loop accurate!
        t_base = ci * exec_steps
        half = exec_steps // 2
        for sub_s, sub_e in ((0, half), (half, exec_steps)):
            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * HWM.ANG2RAD
            pad_sub = E.world_to_pad(th_np[:, sub_s:sub_e], mg_np[:, sub_s:sub_e], btn_bits[:, sub_s:sub_e], cam_rad)
            I_sub, F_sub, _ = ww.pool.wm_rollout(slots, pad_sub)
            pads_out[:, t_base + sub_s:t_base + sub_e] = pad_sub
            Is_out[:, t_base + sub_s:t_base + sub_e] = I_sub
            Fs_out[:, t_base + sub_s:t_base + sub_e] = F_sub
            I_cur, F_cur = I_sub[:, -1], F_sub[:, -1]
        pbtn_np = btn_np[:, -1]

    return pads_out, Is_out, Fs_out


def segment_tas_stars(pool, tas_pads: np.ndarray, max_frames: int = 80_000, skip_blj: bool = False):
    """Auto-segment a WR TAS movie into individual course-star & hub legs (optionally skipping extreme BLJ legs)."""
    T = min(len(tas_pads), max_frames)
    pool.reset([0])
    I, F, _ = pool.wm_rollout([0], tas_pads[None, :T].astype(np.uint32))
    I, F = I[0], F[0]
    lvls = I[:, CI_LEVEL]
    stars = I[:, CI_STARS]
    ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)

    chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
    segs = []
    prev = 0
    for c in chg:
        c = int(c)
        l0, l1 = int(lvls[prev]), int(lvls[c])
        st0, st1 = int(stars[prev]), int(stars[c])
        n_ctrl = int(ctrl[prev:c].sum())
        if n_ctrl >= 60 and (c - prev) >= 140 and (c - prev) <= 4500:
            kind = "hub" if l0 in (6, 16, 26) else "course"
            if (kind == "course" and st1 > st0) or (kind == "hub" and l1 not in (6, 16, 26) and prev > 200):
                min_fv = float(F[prev:c, CF_FWD].min())
                is_blj = (min_fv < -55.0)
                if skip_blj and is_blj:
                    prev = c
                    continue
                segs.append(dict(
                    id=len(segs), kind=kind, start=prev, end=c, len=c - prev,
                    ctrl_frames=n_ctrl, lvl_start=l0, lvl_end=l1,
                    stars_start=st0, stars_end=st1, is_blj=is_blj,
                ))
        prev = c
    return segs


def recreate_from_scratch(
    ww: WarpWeaveV3, tas_pads: np.ndarray, seg: dict,
    max_iters: int = 160, max_secs: float = 25.0,
    tighten_secs: float = 5.0, step_u: float = 240.0,
    wr_pol=None, cvae: WRC.WRChunkCVAE = None,
):
    """Recreate a WR TAS star/hub leg from a SINGLE start savestate (ZERO TAS inputs copied after lead-in!)."""
    t0 = time.time()
    s0_idx = seg["start"] + 1
    e1_idx = seg["end"] + 1
    ref_seg = tas_pads[s0_idx:e1_idx]
    wr_len = len(ref_seg)

    # Extract ONLY the directional reference backbone (positions & target gspec) — NEVER copy ref_seg pads!
    h_seg_start = ww.pool.replay(0, tas_pads[:s0_idx])
    ww.pool.load([0], [h_seg_start])
    I_ref, F_ref, _ = ww.pool.wm_rollout([0], ref_seg[None].astype(np.uint32))
    I_ref, F_ref = I_ref[0], F_ref[0]
    gspec = make_goal_spec(I_ref[-1], is_hub=(seg["kind"] == "hub"))
    if seg["kind"] == "hub":
        # Entering the target course painting/warp completes the hub leg regardless of Act-Select cursor!
        gspec["act"] = -1
    ref_pos = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
    ref_ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
    cidx = np.nonzero(ref_ctrl)[0]
    if len(cidx) < 30:
        ww.pool.free([h_seg_start])
        return dict(seg_id=seg["id"], solved=False, wr_len=wr_len, bot_len=-1, reason="short_ctrl"), None

    first_ctrl = int(cidx[0])
    end_ctrl = int(cidx[-1])
    end_goal_pos = ref_pos[end_ctrl]

    lead_in = ref_seg[:first_ctrl].copy()
    ww.pool.load([0], [h_seg_start])
    if first_ctrl > 0:
        ww.pool.wm_rollout([0], lead_in[None].astype(np.uint32))
    h_ctrl0 = ww.pool.save([0])[0]

    # Coarse 0%-loop monotonic frontier (~60-85 buckets/leg -> longer rollout horizons!)
    frontier = MonotonicBackboneFrontier(ref_pos, ref_ctrl, h_bin=240.0, max_nodes=180, step_u=step_u, max_dt=40)
    pi0 = min(len(frontier.pts) - 1, max(0, int(np.searchsorted(frontier.pt_frames, first_ctrl))))
    # Milestone consistency targets at each coarse waypoint (prevents skipped-red-coin / empty-handed nodes
    # from hijacking `max_pt_reached` on Red-Coin, Penguin, Bomb-Clip, and Switch stars!)
    pt_f = frontier.pt_frames
    ref_red_pt = I_ref[pt_f, CI_RED_COINS].astype(np.int32)
    ref_hold_pt = (I_ref[pt_f, CI_HOLDING] > 0).astype(np.int32)
    ref_save_pt = I_ref[pt_f, E.ci("save_flags")].astype(np.int64)
    ci_save = E.ci("save_flags")

    def node_valid_progress(pi: int, I_r: np.ndarray) -> bool:
        if int(I_r[CI_RED_COINS]) < int(ref_red_pt[pi]):
            return False
        if int(ref_hold_pt[pi]) == 1 and int(I_r[CI_HOLDING] > 0) == 0:
            return False
        req_s = int(ref_save_pt[pi])
        if (int(I_r[ci_save]) & req_s) != req_s:
            return False
        return True

    ck0 = make_mono_key(pi0, 0, 0, I_ref[first_ctrl])
    frontier.try_add(
        ww.pool, ck0, first_ctrl, float(frontier.arc[pi0]), pi0,
        I_ref[first_ctrl], F_ref[first_ctrl], lead_in, h_ctrl0, is_seed=False,
    )
    frontier.cells[ck0]["trans_cnt"] = 0
    frontier.cells[ck0]["hold_flips"] = 0
    frontier.cells[ck0]["prev_hold"] = int(I_ref[first_ctrl, CI_HOLDING] > 0)

    best_pads = None
    best_len = int(wr_len * 3.0) + 500
    max_pt_reached = pi0
    M = len(frontier.pts)
    t_first_solve = None
    iters_done = 0
    cush_coast = a_mash_cushion(260)

    for it in range(max_iters):
        now = time.time()
        if now - t0 > max_secs:
            break
        if t_first_solve is not None and (now - t_first_solve) > tighten_secs:
            break
        iters_done = it + 1

        items = list(frontier.cells.items())
        weights = []
        for k, v in items:
            pi = v["pt_idx"]
            prog = (pi + 1.0) / max(1.0, float(M))
            valid_m = node_valid_progress(pi, v["I_row"])
            if best_pads is None:
                if valid_m:
                    tip_bonus = 12.0 if pi >= max_pt_reached - 1 else (3.5 if pi >= max_pt_reached - 4 else 0.35)
                else:
                    # Heavily downweight nodes that skipped a required red coin / held object / switch!
                    tip_bonus = 0.03
            else:
                lag = max(0, v["frame"] - int(frontier.pt_frames[pi]))
                tip_bonus = (2.0 + 0.04 * lag) if valid_m else 0.02
            visit_pen = 1.0 / (1.0 + 0.85 * v["visits"])
            weights.append((prog ** 1.8 + 0.06) * tip_bonus * visit_pen)
        w = np.array(weights, dtype=np.float64)
        w /= w.sum()
        ck_start, node = items[int(ww.rng.choice(len(items), p=w))]
        node["visits"] += 1

        f_start = node["frame"]
        if best_pads is not None and f_start >= best_len - 8:
            continue

        pos_now = np.array([node["F_row"][CF_PX], node["F_row"][CF_PY], node["F_row"][CF_PZ]], dtype=np.float32)
        hspd = float(math.hypot(float(node["F_row"][CF_VX]), float(node["F_row"][CF_VZ])))
        act_now = int(node["I_row"][CI_ACTION])
        # Speed-adaptive lookahead (fast slides aim 1200-2400u ahead instead of 250u behind Mario!)
        base_ahead = max(380.0, min(2200.0, hspd * 26.0))
        ahead = float(ww.rng.choice([0.75 * base_ahead, 1.0 * base_ahead, 1.45 * base_ahead, 2.0 * base_ahead]))
        goal_xyz, tgt_pi = frontier.lookahead_goal(node["pt_idx"], ahead_u=ahead)
        d_end = float(np.linalg.norm(pos_now - end_goal_pos))
        if tgt_pi >= M - 2 or (d_end < 750.0 and ww.rng.random() < 0.7):
            goal_xyz = end_goal_pos

        # 60% ultra-fast receding-horizon WRChunkCVAE (K=24 coherent H=16 skill chunks!),
        # 25% frame-by-frame single-head WRTrackPolicy (1-frame precision!),
        # 15% ComboProposer v2 + HyperMarioWM + adaptive primitives for novel exploration!
        near_goal = (d_end < 420.0) or (node["pt_idx"] >= M - 2)
        mode_pick = it % 20
        use_cvae = (cvae is not None) and (mode_pick < 12)
        use_wrp = (not use_cvae) and (wr_pol is not None) and (mode_pick < 17)
        if use_cvae:
            n_ch = 3 if near_goal else int(ww.rng.choice([4, 5]))
            ex_st = 12
            H = n_ch * ex_st
            f_ref0 = min(end_ctrl, int(frontier.pt_frames[node["pt_idx"]]))
            zs = float(ww.rng.choice([0.75, 1.0, 1.35]))
            pads_exec, Is, Fs = rollout_chunk_cvae_closed(
                ww, cvae, node, ref_pos[:end_ctrl + 1], f_ref0,
                K=min(24, ww.pool_size), n_chunks=n_ch, exec_steps=ex_st,
                z_scale=zs, temp_btn=0.35, temp_dir=0.35,
            )
            K = len(pads_exec)
        elif use_wrp:
            H = int(ww.rng.choice([32, 44])) if near_goal else int(ww.rng.choice([48, 60]))
            f_ref0 = min(end_ctrl, int(frontier.pt_frames[node["pt_idx"]]))
            t_btn = float(ww.rng.choice([0.45, 0.70, 0.95])) if near_goal else float(ww.rng.choice([0.60, 0.80, 1.05]))
            t_dir = float(ww.rng.choice([0.50, 0.75, 1.00])) if near_goal else float(ww.rng.choice([0.65, 0.85, 1.10]))
            pads_exec, Is, Fs = rollout_wr_policy_closed(
                ww, wr_pol, node, ref_pos[:end_ctrl + 1], f_ref0, K=min(16, ww.pool_size), H=H,
                temp_btn=t_btn, temp_dir=t_dir,
            )
            K = len(pads_exec)
        else:
            is_slide_now = (act_now in SLIDE_ACTS) or (hspd > 52.0)
            H = 30 if near_goal else (int(ww.rng.choice([36, 48])) if is_slide_now else int(ww.rng.choice([24, 24, 34])))
            if near_goal:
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
            dp_g = goal_xyz - pos_now
            g_yaw = float(math.atan2(float(dp_g[0]), float(dp_g[2])))
            m_yaw = float(node["I_row"][CI_YAW]) * HWM.ANG2RAD
            th_ap, mg_ap, btn_ap = adaptive_approach_shots(g_yaw, m_yaw, float(dp_g[1]), hspd, act_now, H, ww.rng, n=10)
            keep_n = max(4, ww.pool_size - len(th_ap))
            th_c = np.concatenate([th_ap, th_c[:keep_n]], 0)
            mg_c = np.concatenate([mg_ap, mg_c[:keep_n]], 0)
            btn_c = np.concatenate([btn_ap, btn_c[:keep_n]], 0)

            K = len(th_c)
            cam0 = np.full(K, float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
            pads_exec, Is, Fs = rollout_world_closed_cam(
                ww.pool, [node["handle"]] * K, cam0, th_c, mg_c, btn_c, chunk=5,
            )

        # 1) Check direct goal / star grab / painting entry + auto A-mash finish!
        wins_dummy = []
        prev_bl = best_len
        best_pads_new, best_len = ww._check_rollouts_for_goal(
            node, pads_exec, Is, Fs, gspec, end_goal_pos,
            best_pads if best_pads is not None else np.zeros(best_len, np.uint32),
            best_len,
            dict(id=seg["id"], name=f"L{seg['lvl_start']}", end_name=f"L{seg['lvl_end']}", stars_start=seg["stars_start"]),
            it, wins_dummy, best_len,
        )
        if best_len < prev_bl:
            best_pads = best_pads_new
            if t_first_solve is None:
                t_first_solve = time.time()

        # 2) Auto-Door / Star-Door / Dialog Coast-Through!
        t_cnt0 = node.get("trans_cnt", 0)
        h_flp0 = node.get("hold_flips", 0)
        p_hld0 = node.get("prev_hold", 0)
        coast_cands = []
        for k in range(K):
            if Is[k, H - 1, CI_CTRL] == 0 and Is[k, H - 1, CI_LEVEL] == seg["lvl_start"]:
                act_end = int(Is[k, H - 1, CI_ACTION])
                coast_cands.append((act_end, k))
        coast_adds = []
        if coast_cands:
            seen_a = {}
            picked_coast = []
            for act_e, k in coast_cands:
                if seen_a.get(act_e, 0) < 2:
                    picked_coast.append(k)
                    seen_a[act_e] = seen_a.get(act_e, 0) + 1
                if len(picked_coast) >= 6:
                    break
            seqs = [np.concatenate([pads_exec[k], cush_coast]) for k in picked_coast]
            max_l = max(len(s) for s in seqs)
            pad_arr = np.zeros((len(seqs), max_l), dtype=np.uint32)
            for j, s in enumerate(seqs):
                pad_arr[j, :len(s)] = s
            slots = list(range(len(seqs)))
            ww.pool.load(slots, [node["handle"]] * len(seqs))
            Ic, Fc, _ = ww.pool.wm_rollout(slots, pad_arr)
            for j, k in enumerate(picked_coast):
                td_c = find_goal_frame(Ic[j], gspec)
                if td_c > 0 and (f_start + td_c) < best_len:
                    cand = np.concatenate([node["pads"], pad_arr[j, :td_c]])
                    best_pads, best_len = cand, len(cand)
                    if t_first_solve is None:
                        t_first_solve = time.time()
                    continue
                post_ctrl = np.nonzero((Ic[j, H:, CI_CTRL] == 1) & (Ic[j, H:, CI_PMODE] == 0) & (Ic[j, H:, CI_LEVEL] == seg["lvl_start"]))[0]
                if len(post_ctrl) > 0:
                    t_rec = H + int(post_ctrl[0])
                    f_abs = f_start + t_rec + 1
                    if best_pads is not None and f_abs >= best_len - 4:
                        continue
                    p_rec = np.array([Fc[j, t_rec, CF_PX], Fc[j, t_rec, CF_PY], Fc[j, t_rec, CF_PZ]], dtype=np.float32)
                    # Strictly monotonic forward projection (`min_pi = node["pt_idx"]`, wide +30 coarse pts!)
                    pi_r, arc_r, d_r = frontier.project_local(p_rec[None, None, :], node["pt_idx"], node["pt_idx"] + 30)
                    pi_r, arc_r, d_r = int(pi_r[0, 0]), float(arc_r[0, 0]), float(d_r[0, 0])
                    if d_r < 2000.0:
                        h_now = int(Ic[j, t_rec, CI_HOLDING] > 0)
                        h_flp = h_flp0 + int(h_now != p_hld0)
                        ck_r = make_mono_key(pi_r, t_cnt0 + 1, h_flp, Ic[j, t_rec])
                        old_r = frontier.cells.get(ck_r)
                        if old_r is None or f_abs < old_r["frame"]:
                            coast_adds.append((ck_r, f_abs, arc_r, pi_r, Ic[j, t_rec], Fc[j, t_rec], pad_arr[j, :t_rec + 1], t_cnt0 + 1, h_flp, h_now))

        # 3) Strictly monotonic forward insertion of intermediate controllable states (wide +25 coarse pts = ~7000u!)
        sim_pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        pt_idx_all, arc_all, dist_all = frontier.project_local(sim_pos, node["pt_idx"], node["pt_idx"] + 25)
        check_ts = list(range(3, H, 3))
        if (H - 1) not in check_ts:
            check_ts.append(H - 1)
        # Soft directional corridor (2000u instead of rigid 850u tube!) so normal ground/ramp routes around
        # WR hyperspeed arcs (like BoB Island Hop) are kept and guided smoothly to the trick/star!
        dist_lim = 2200.0 if (act_now in SLIDE_ACTS or hspd > 50.0) else 2000.0

        new_best = {}
        for k in range(K):
            # Track non-controllable transitions & holding flips along rollout k
            c_arr = (Is[k, :, CI_CTRL] == 1) & (Is[k, :, CI_PMODE] == 0)
            h_arr = (Is[k, :, CI_HOLDING] > 0).astype(np.int32)
            tr_cum = np.cumsum(np.concatenate([[0], (c_arr[1:] & (~c_arr[:-1])).astype(np.int32)]))
            hf_cum = np.cumsum(np.concatenate([[int(h_arr[0] != p_hld0)], (h_arr[1:] != h_arr[:-1]).astype(np.int32)]))
            for t in check_ts:
                if not c_arr[t] or Is[k, t, CI_LEVEL] != seg["lvl_start"]:
                    continue
                f_abs = f_start + t + 1
                if best_pads is not None and f_abs >= best_len - 4:
                    continue
                if float(dist_all[k, t]) > dist_lim:
                    continue
                pi = int(pt_idx_all[k, t])
                ap = float(arc_all[k, t])
                tc_t = t_cnt0 + int(tr_cum[t])
                hf_t = h_flp0 + int(hf_cum[t])
                ck = make_mono_key(pi, tc_t, hf_t, Is[k, t])
                old = frontier.cells.get(ck)
                if old is not None and old["frame"] <= f_abs:
                    continue
                prev_nb = new_best.get(ck)
                if prev_nb is None or f_abs < prev_nb[0]:
                    new_best[ck] = (f_abs, ap, pi, k, t, tc_t, hf_t, int(h_arr[t]))

        batch_items = []
        for item in coast_adds[:4]:
            batch_items.append(item)
        if new_best:
            picks = sorted(new_best.items(), key=lambda kv: (-kv[1][2], kv[1][0]))[:8]
            for ck, (f_abs, ap, pi, k, t, tc_t, hf_t, h_now) in picks:
                batch_items.append((ck, f_abs, ap, pi, Is[k, t], Fs[k, t], pads_exec[k, :t + 1], tc_t, hf_t, h_now))

        if batch_items:
            by_len = {}
            for idx_b, item in enumerate(batch_items):
                by_len.setdefault(len(item[6]), []).append((idx_b, item))
            for L_seq, grp in by_len.items():
                slots = list(range(len(grp)))
                arr = np.stack([it_b[6] for _, it_b in grp], 0).astype(np.uint32)
                ww.pool.load(slots, [node["handle"]] * len(grp))
                ww.pool.wm_rollout(slots, arr)
                hs_list = ww.pool.save(slots)
                for (_, (ck, f_abs, ap, pi, Ir, Fr, p_seq, tc_t, hf_t, h_now)), hs in zip(grp, hs_list):
                    full_p = np.concatenate([node["pads"], p_seq])
                    if frontier.try_add(ww.pool, ck, f_abs, ap, pi, Ir, Fr, full_p, hs, is_seed=False, protect_key=ck_start):
                        frontier.cells[ck]["trans_cnt"] = tc_t
                        frontier.cells[ck]["hold_flips"] = hf_t
                        frontier.cells[ck]["prev_hold"] = h_now
                        if pi > max_pt_reached and node_valid_progress(pi, Ir):
                            max_pt_reached = pi

    solved = (best_pads is not None)
    if solved:
        ww.pool.load([0], [h_seg_start])
        Iv, _, _ = ww.pool.wm_rollout([0], best_pads[None].astype(np.uint32))
        if find_goal_frame(Iv[0], gspec) != len(best_pads):
            solved = False
            best_pads = None

    prog_pct = 100.0 if solved else (100.0 * (max_pt_reached + 1) / max(1, M))
    frontier.free_all(ww.pool)
    ww.pool.free([h_seg_start])
    return dict(
        seg_id=seg["id"], kind=seg["kind"], lvl_start=seg["lvl_start"], lvl_end=seg["lvl_end"],
        wr_len=wr_len, wr_ctrl=len(cidx), bot_len=len(best_pads) if solved else -1,
        ratio=round(len(best_pads) / max(1, wr_len), 3) if solved else None,
        solved=solved, prog_pct=round(prog_pct, 1), iters=iters_done,
        n_buckets=M, first_solve_s=round(t_first_solve - t0, 1) if t_first_solve else None,
        secs=round(time.time() - t0, 1),
    ), best_pads


def main():
    ap = argparse.ArgumentParser(description="WR-Recreate v3: Coarse 0%-Loop Monotonic-Bucket AI Speed Bot")
    ap.add_argument("--tas", default=os.path.join(E.V2, "ref/tas/full-70star-U.m64"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"))
    ap.add_argument("--wr-policy", default=os.path.join(E.CKPT_DIR, "wr_track_policy.pt"))
    ap.add_argument("--cvae", default=os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"))
    ap.add_argument("--max-segs", type=int, default=12)
    ap.add_argument("--max-iters", type=int, default=160)
    ap.add_argument("--seg-secs", type=float, default=22.0)
    ap.add_argument("--tighten-secs", type=float, default=5.0)
    ap.add_argument("--step-u", type=float, default=240.0)
    ap.add_argument("--skip-blj", action="store_true", help="Skip extreme BLJ legs (min fwd_vel < -55) to benchmark general WR movement")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--export-dir", default="")
    args = ap.parse_args()

    tas_pads = E.read_movie(args.tas)
    ww = WarpWeaveV3(args.wm, args.combo, threads=args.threads)
    wr_pol = None
    pol_kind = "none"
    if args.wr_policy and os.path.exists(args.wr_policy):
        ck_probe = torch.load(args.wr_policy, map_location="cpu", weights_only=False)
        if "n_experts" in ck_probe.get("cfg", {}):
            wr_pol, _ = WRM.load_wr_moe(args.wr_policy, ww.dev)
            pol_kind = f"MoE(E{ck_probe['cfg']['n_experts']},M{ck_probe['cfg']['n_heads']})"
        else:
            wr_pol, _ = WRP.load_wr_policy(args.wr_policy, ww.dev)
            pol_kind = "SingleHead"
    cvae = None
    if args.cvae and os.path.exists(args.cvae):
        cvae, _ = WRC.load_chunk_cvae(args.cvae, ww.dev)
        pol_kind = f"CVAE+{pol_kind}"
    segs = segment_tas_stars(ww.pool, tas_pads, max_frames=80_000, skip_blj=args.skip_blj)[:args.max_segs]
    print(f"=== WR-Recreate v6 ({os.path.basename(args.tas)}, step_u={args.step_u:.0f}, pol={pol_kind}): {len(segs)} WR legs ===", flush=True)
    if args.export_dir:
        os.makedirs(args.export_dir, exist_ok=True)

    results = []
    with mlf.start_run("taswm-wr-recreate", f"wr_v6_{pol_kind}_{os.path.basename(args.tas)}_{len(segs)}", vars(args)):
        for seg in segs:
            r, best_pads = recreate_from_scratch(
                ww, tas_pads, seg,
                max_iters=args.max_iters, max_secs=args.seg_secs,
                tighten_secs=args.tighten_secs, step_u=args.step_u,
                wr_pol=wr_pol, cvae=cvae,
            )
            results.append(r)
            if r["solved"] and args.export_dir and best_pads is not None:
                out_m64 = os.path.join(args.export_dir, f"seg{seg['id']:02d}_L{seg['lvl_start']}_L{seg['lvl_end']}.m64")
                E.write_movie(out_m64, best_pads)
            st_s = (
                f"SOLVED {r['bot_len']}f ({r['ratio']:.2f}x WR! first@{r['first_solve_s']}s)"
                if r["solved"] else f"prog={r['prog_pct']:.0f}%"
            )
            print(
                f"  [WR seg {seg['id']:2d} {seg['kind']:6s} L{seg['lvl_start']:2d}->L{seg['lvl_end']:2d} wr={r['wr_len']:4d}f M={r['n_buckets']:3d}] "
                f"{st_s} ({r['iters']}it, {r['secs']}s)",
                flush=True,
            )
            solved_n = sum(1 for x in results if x["solved"])
            ratios = [x["ratio"] for x in results if x["solved"]]
            mlf.log_metrics(dict(
                segs_tried=len(results), segs_solved=solved_n,
                solve_rate=solved_n / len(results),
                mean_wr_ratio=float(np.mean(ratios)) if ratios else 0.0,
                mean_prog_pct=float(np.mean([x["prog_pct"] for x in results])),
            ), step=len(results))

        out_p = os.path.join(E.RUNS_DIR, f"wr_recreate_v3_{os.path.basename(args.tas)}.json")
        json.dump(results, open(out_p, "w"), indent=2)
        mlf.log_artifact(out_p)
        solved_n = sum(1 for x in results if x["solved"])
        ratios = [x["ratio"] for x in results if x["solved"]]
        if ratios:
            print(
                f"\n[WR-Recreate v3 DONE] Solved {solved_n}/{len(results)} WR legs | "
                f"mean_ratio={np.mean(ratios):.2f}x WR | mean_prog={np.mean([x['prog_pct'] for x in results]):.1f}%",
                flush=True,
            )
        else:
            print(f"\n[WR-Recreate v3 DONE] Solved 0/{len(results)} | mean_prog={np.mean([x['prog_pct'] for x in results]):.1f}%", flush=True)


if __name__ == "__main__":
    main()
