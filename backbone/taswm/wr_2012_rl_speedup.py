"""WR-2012 IQE-Shaped RL + Soft-Funnel Stitch Speedup Hunter (`wr_2012_rl_speedup.py`).

Directly targets real human World Record segments (`full-120star-2012-U.m64`) using:
  1. On-the-fly IQE-Shaped Residual PPO (`RLHeadV8` over `BackboneV9-EI` / `BackboneV10`) inside real SM64
     with per-frame lead reward (`progress_along_seg - elapsed_frames`) + direct star/switch/painting bonuses!
  2. Direct Exit Completion (star grab / cap switch / painting / door + `act_aware_cushion`) AND
     Soft-Funnel Tail Stitching (`rl_prefix + ref_seg[t_merge:]` whenever Mario matches a future WR anchor state
     strictly ahead in time!).
  3. Zero-Trust Power-On Auditing (`audit_speedup()` from frame 0 verifying `save_flags`, `cs0..cs24`, `level/area/stars/keys`,
     and `cont_ok` next-leg replay!).
"""
import argparse
import json
import math
import os
import sys
import time
import numpy as np
import torch
import torch.nn.functional as Fn

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.schema import Schema

import backbone_v8 as BV8
import env as E
import mlf
from train_rl_head_v8 import RLHeadV8, _to_t, ANG2RAD
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ,
    find_goal_frame, make_goal_spec,
)
from wr_recreate import segment_tas_stars
from wr_reroute_v8 import act_aware_cushion
from wr_speedup_stitch import audit_speedup


def _closed_loop_funnel_bridge(
    pool, bb: BV8.BackboneV8, sch: Schema, dev: torch.device,
    h_cur, ref_slice: np.ndarray, ref_vel_s: np.ndarray, ref_act_s: np.ndarray,
    j_ahead: int, t_next: int, s_off: int, ref_seg: np.ndarray, goal: dict,
    slots_br: list, H_br: int = 32,
):
    """28-32f Closed-Loop 1f-Precision Soft-Funnel Bridge (`BackboneV13` `prec1f`) converging tightly (<22u)
    onto the WR tail `ref_slice[j_merge]` strictly ahead in time before splicing `ref_seg[s_off + j_merge:]`!"""
    K_br = len(slots_br)
    G, Fc = sch.gi, sch.gf
    pool.load(slots_br, [h_cur] * K_br)
    zero_zg = torch.zeros(K_br, bb.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K_br,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
    pads_br = np.zeros((K_br, H_br), dtype=np.uint32)
    h_gi_r = h_gf_r = h_pad_r = None
    best_cand = None  # (saved_est, br_pads, j_merge_or_None)

    for tb in range(H_br):
        s_np = pool.read(slots_br)
        s_t = _to_t(s_np, dev)
        if bb.use_temporal:
            if h_gi_r is None:
                h_gi_r = s_t["gi"][:, None, :].expand(K_br, BV8.N_HIST, -1).clone()
                h_gf_r = s_t["gf"][:, None, :].expand(K_br, BV8.N_HIST, -1).clone()
                h_pad_r = s_t["pad_prev"][:, None].expand(K_br, BV8.N_HIST).clone()
            else:
                h_gi_r = torch.cat([h_gi_r[:, 1:], s_t["gi"][:, None, :]], dim=1)
                h_gf_r = torch.cat([h_gf_r[:, 1:], s_t["gf"][:, None, :]], dim=1)
                h_pad_r = torch.cat([h_pad_r[:, 1:], s_t["pad_prev"][:, None]], dim=1)
            s_t["hist_gi"], s_t["hist_gf"], s_t["hist_pad"] = h_gi_r, h_gf_r, h_pad_r
            s_t["hist_m"] = torch.ones((K_br, BV8.N_HIST), dtype=torch.bool, device=dev)

        pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
        yaw_a = s_t["gi"][:, G["yaw"]]
        pp = s_t["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
        # Aim strictly at `j_ahead + tb + off` along the WR trajectory!
        j_t = min(len(ref_slice) - 1, j_ahead + tb)
        wps_np = np.zeros((K_br, 4, 3), dtype=np.float32)
        for oi, off in enumerate((2, 6, 12, 20)):
            wps_np[:, oi] = ref_slice[min(len(ref_slice) - 1, j_t + off)]
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = bb.encode_state(s_t)
            wp_f = BV8.dense_wp_vec(pos_a, yaw_a, torch.from_numpy(wps_np).to(dev))
            g_ctx = bb.build_goal_ctx(
                torch.zeros(K_br, dtype=torch.long, device=dev), wp_f, torch.zeros(K_br, 12, device=dev),
                zero_zg, no_star, torch.ones(K_br, device=dev), torch.zeros(K_br, device=dev), torch.zeros(K_br, device=dev),
            )
            th1, mg1, btn1 = bb.sample_step1f_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, temp_btn=0.40, temp_dir=0.30, n_greedy=2)
        th_n, mg_n, btn_n = th1.float().cpu().numpy(), mg1.float().cpu().numpy(), btn1.float().cpu().numpy()
        bb_n = (btn_n[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_n[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_n[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
        pad_1f = E.world_to_pad(th_n[:, None], mg_n[:, None], bb_n[:, None], cam_rad)
        I_1, F_1, _ = pool.wm_rollout(slots_br, pad_1f)
        pads_br[:, tb] = pad_1f[:, 0]

        for kb in range(K_br):
            if find_goal_frame(I_1[kb], goal) > 0:
                return pads_br[kb, :tb + 1], None
            p_b = np.array([F_1[kb, 0, CF_PX], F_1[kb, 0, CF_PY], F_1[kb, 0, CF_PZ]], np.float32)
            v_b = np.array([F_1[kb, 0, CF_VX], F_1[kb, 0, CF_VY], F_1[kb, 0, CF_VZ]], np.float32)
            t_abs = t_next + tb + 1
            if t_abs + 2 >= len(ref_slice):
                continue
            ds_b = np.linalg.norm(ref_slice[t_abs + 2:] - p_b[None, :], axis=-1)
            j_rel = int(np.argmin(ds_b))
            j_m = t_abs + 2 + j_rel
            d_m = float(ds_b[j_rel])
            dv_m = float(np.linalg.norm(ref_vel_s[j_m] - v_b))
            air_match = ((int(I_1[kb, 0, CI_ACTION]) & 0x00000800) == (int(ref_act_s[j_m]) & 0x00000800))
            if d_m < 28.0 and dv_m < 18.0 and air_match:
                lead_m = j_m - t_abs
                if best_cand is None or lead_m > best_cand[0]:
                    best_cand = (lead_m, pads_br[kb, :tb + 1].copy(), j_m)
    if best_cand is not None:
        return best_cand[1], best_cand[2]
    return None, None


def hunt_wr_segment_rl(
    pool, bb: BV8.BackboneV8, sch: Schema, dev: torch.device,
    tas_pads: np.ndarray, seg: dict, next_seg: dict = None,
    iters: int = 28, K: int = 24, frame_skip: int = 2, max_secs: float = 35.0,
):
    """Run IQE-shaped Residual PPO directly on a human WR segment with direct-goal & soft-funnel tail stitching!"""
    t0 = time.time()
    G, Fc = sch.gi, sch.gf
    a, b = seg["start"] + 1, seg["end"] + 1
    orig_len = b - a
    ref_seg = tas_pads[a:b]

    h_seg0 = pool.replay(0, tas_pads[:a])
    pool.load([0], [h_seg0])
    I_ref, F_ref, _ = pool.wm_rollout([0], ref_seg[None].astype(np.uint32))
    I_ref, F_ref = I_ref[0], F_ref[0]
    I_start0, I_end = I_ref[0].copy(), I_ref[-1].copy()

    ref_ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
    cidx_all = np.flatnonzero(ref_ctrl)
    if len(cidx_all) < 30:
        pool.free([h_seg0])
        return dict(seg_idx=seg["id"], orig_len=orig_len, saved=0, audit=None, secs=0.0)

    first_ctrl = int(cidx_all[0])
    start_lvl = int(I_ref[first_ctrl, CI_LEVEL])
    cidx_same = np.flatnonzero(ref_ctrl & (I_ref[:, CI_LEVEL] == start_lvl))
    end_ctrl = int(cidx_same[-1]) if len(cidx_same) else int(cidx_all[-1])
    active_len = end_ctrl - first_ctrl + 1

    # Encode goal state `z_goal`
    pool.load([0], [h_seg0])
    pool.wm_rollout([0], ref_seg[:end_ctrl + 1][None].astype(np.uint32))
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        z_goal, _, _ = bb.encode_state(_to_t(pool.read([0]), dev))
    z_goal = z_goal[0].detach()
    goal_xyz = np.array([F_ref[end_ctrl, CF_PX], F_ref[end_ctrl, CF_PY], F_ref[end_ctrl, CF_PZ]], np.float32)

    # Pre-replay next WR segment for continuation audit
    next_pads = I_next_end = None
    if next_seg is not None:
        na, nb = next_seg["start"] + 1, next_seg["end"] + 1
        if na == b and (nb - na) > 10:
            next_pads = tas_pads[na:nb]
            pool.reset([0])
            Inx, _, _ = pool.wm_rollout([0], tas_pads[None, :nb].astype(np.uint32))
            I_next_end = Inx[0, -1].copy()

    goal = make_goal_spec(I_end, is_hub=(seg["kind"] == "hub"))
    ref_pos_all = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
    ref_vel_all = np.stack([F_ref[:, CF_VX], F_ref[:, CF_VY], F_ref[:, CF_VZ]], -1)
    ref_act_all = I_ref[:, CI_ACTION].copy()

    # Branch off multiple sub-window starts along the controllable region (0%, 25%, 50%) so RL hunts local & global shortcuts!
    start_fracs = [0.0, 0.25, 0.50] if active_len > 360 else [0.0]
    win_specs = []
    for fr in start_fracs:
        s_off = int(cidx_same[min(len(cidx_same) - 1, int(fr * len(cidx_same)))])
        if end_ctrl - s_off < 80:
            continue
        pref = ref_seg[:s_off].copy()
        h_s = pool.replay(0, np.concatenate([tas_pads[:a], pref]))
        win_specs.append(dict(s_off=s_off, pref=pref, handle=h_s, n_steps=min(180, (end_ctrl - s_off + 20) // frame_skip)))

    rl_head = RLHeadV8(d=bb.d).to(dev)
    opt = torch.optim.AdamW(rl_head.parameters(), lr=3.5e-4, weight_decay=1e-4)

    slots = list(range(1, K + 1))  # Reserve slot 0 strictly for audit_speedup()!
    zero_zg = torch.zeros(K, bb.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)

    best_len = orig_len
    best_audit = None
    best_pads = None
    best_lead = -999
    n_stitch_tries = 0

    for it in range(iters):
        if time.time() - t0 > max_secs:
            break
        ws = win_specs[it % len(win_specs)]
        s_off = ws["s_off"]
        pref = ws["pref"]
        n_steps = ws["n_steps"]
        pool.load(slots, [ws["handle"]] * K)

        buf_feat, buf_blb, buf_bld, buf_blm = [], [], [], []
        buf_ab, buf_ad, buf_am, buf_lp, buf_val, buf_rew, buf_done = [], [], [], [], [], [], []
        buf_pads = []

        prev_phi = None
        alive = np.ones(K, dtype=bool)
        # Track max matched ref index per arm
        ref_slice = ref_pos_all[s_off:end_ctrl + 1]
        ref_vel_s = ref_vel_all[s_off:end_ctrl + 1]
        ref_act_s = ref_act_all[s_off:end_ctrl + 1]
        h_gi_ring = h_gf_ring = h_pad_ring = None

        for st in range(n_steps):
            s_np = pool.read(slots)
            s_t = _to_t(s_np, dev)
            if bb.use_temporal:
                if h_gi_ring is None:
                    h_gi_ring = s_t["gi"][:, None, :].expand(K, BV8.N_HIST, -1).clone()
                    h_gf_ring = s_t["gf"][:, None, :].expand(K, BV8.N_HIST, -1).clone()
                    h_pad_ring = s_t["pad_prev"][:, None].expand(K, BV8.N_HIST).clone()
                else:
                    h_gi_ring = torch.cat([h_gi_ring[:, 1:], s_t["gi"][:, None, :]], dim=1)
                    h_gf_ring = torch.cat([h_gf_ring[:, 1:], s_t["gf"][:, None, :]], dim=1)
                    h_pad_ring = torch.cat([h_pad_ring[:, 1:], s_t["pad_prev"][:, None]], dim=1)
                s_t["hist_gi"], s_t["hist_gf"], s_t["hist_pad"] = h_gi_ring, h_gf_ring, h_pad_ring
                s_t["hist_m"] = torch.ones((K, BV8.N_HIST), dtype=torch.bool, device=dev)
            pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
            yaw_a = s_t["gi"][:, G["yaw"]]
            pp = s_t["pad_prev"]
            pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
            pos_np = pos_a.float().cpu().numpy()

            # Build dense 4-waypoint lookahead shifted +6f AHEAD to encourage beating the WR pace!
            wps_np = np.zeros((K, 4, 3), dtype=np.float32)
            cur_ref_j = np.zeros(K, dtype=np.int32)
            cur_ref_d = np.zeros(K, dtype=np.float32)
            for k in range(K):
                ds = np.linalg.norm(ref_slice - pos_np[k], axis=-1)
                j = int(np.argmin(ds))
                cur_ref_j[k] = j
                cur_ref_d[k] = float(ds[j])
                for oi, off in enumerate((6, 14, 24, 42)):
                    wps_np[k, oi] = ref_slice[min(len(ref_slice) - 1, j + off)]

            with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                za, ha, _ = bb.encode_state(s_t)
                wp_f = BV8.dense_wp_vec(pos_a, yaw_a, torch.from_numpy(wps_np).to(dev))
                g_ctx = bb.build_goal_ctx(
                    torch.zeros(K, dtype=torch.long, device=dev), wp_f, torch.zeros(K, 12, device=dev),
                    zero_zg, no_star, torch.ones(K, device=dev), torch.zeros(K, device=dev), torch.zeros(K, device=dev),
                )
                blb, bld, blm, _ = bb.forward_prec1f(za, ha[:, 1], g_ctx, pbtn)
                iqe_d = bb.distance(za, z_goal[None, :].expand(K, -1))
                feat = torch.cat([za, ha[:, 1], g_ctx, pbtn], dim=-1).float()
                blb, bld, blm = blb.float(), bld.float(), blm.float()

            # Potential = WR progress ahead of clock + IQE closeness!
            t_elap = st * frame_skip
            lead_f = cur_ref_j.astype(np.float32) - float(t_elap)
            iqe_np = iqe_d.float().cpu().numpy()
            phi_now = 0.04 * cur_ref_j.astype(np.float32) - 0.008 * iqe_np - 0.002 * cur_ref_d
            if prev_phi is not None:
                buf_rew[-1] = np.where(alive, (0.99 * phi_now - prev_phi) - 0.04, 0.0).astype(np.float32)
            prev_phi = phi_now

            with torch.no_grad():
                lb, ld, lm, v = rl_head(feat, blb, bld, blm)
                db = torch.distributions.Categorical(logits=lb)
                dd = torch.distributions.Categorical(logits=ld)
                dm = torch.distributions.Categorical(logits=lm)
                ab, ad, am = db.sample(), dd.sample(), dm.sample()
                lp = db.log_prob(ab) + dd.log_prob(ad) + dm.log_prob(am)

            ab_n, ad_n, am_n = ab.cpu().numpy(), ad.cpu().numpy(), am.cpu().numpy()
            yaw_rad = yaw_a.float().cpu().numpy() * ANG2RAD
            th_w = yaw_rad + (ad_n.astype(np.float32) / 16.0) * (2.0 * math.pi)
            mg_w = np.array([0.0, 0.35, 0.72, 1.0], np.float32)[am_n]
            bb_w = ((ab_n & 1) != 0).astype(np.uint32) * E.A_BTN + ((ab_n & 2) != 0).astype(np.uint32) * E.B_BTN + ((ab_n & 4) != 0).astype(np.uint32) * E.Z_BTN
            cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
            pad_sub = E.world_to_pad(
                np.repeat(th_w[:, None], frame_skip, 1),
                np.repeat(mg_w[:, None], frame_skip, 1),
                np.repeat(bb_w[:, None], frame_skip, 1),
                cam_rad,
            )
            I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
            buf_pads.append(pad_sub)

            rew_bonus = np.zeros(K, dtype=np.float32)
            done_now = np.zeros(K, dtype=bool)
            t_next = (st + 1) * frame_skip

            # Check direct goal completion OR Soft-Funnel Tail Stitch!
            for k in range(K):
                if not alive[k]:
                    continue
                gf = find_goal_frame(I_sub[k], goal)
                if gf > 0:
                    pads_k = np.concatenate([bp[k] for bp in buf_pads])
                    cand_p = np.concatenate([pref, pads_k[:st * frame_skip + gf]])
                    rew_bonus[k] += 10.0
                    done_now[k] = True
                    if len(cand_p) < best_len:
                        aud = audit_speedup(pool, tas_pads, a, b, cand_p, I_start0, I_end, next_pads, I_next_end)
                        if aud["seg_ok"] and aud["saved"] > 0:
                            prev_ok = bool(best_audit is not None and best_audit["cont_ok"])
                            if (aud["cont_ok"] and not prev_ok) or (aud["cont_ok"] == prev_ok and len(cand_p) < best_len):
                                best_len, best_audit, best_pads = len(cand_p), aud, cand_p.copy()
                                print(f"    [WR-RL DIRECT AUDIT PASS it={it}] -{aud['saved']}f cont_ok={aud['cont_ok']}", flush=True)
                elif (I_sub[k, :, CI_STARS] > int(I_start0[CI_STARS])).any() or (I_sub[k, -1, CI_LEVEL] != start_lvl) or (I_sub[k, -1, CI_CTRL] == 0):
                    # Try appending act-aware cushion to finish transition!
                    pads_k = np.concatenate([bp[k] for bp in buf_pads])
                    rem = best_len - (s_off + len(pads_k))
                    if rem > 2:
                        cush = act_aware_cushion(min(rem + 20, 200), target_act=goal["act"] if goal["is_hub"] else 1)
                        seq_try = np.concatenate([pads_k, cush])
                        pool.load([K + 1], [ws["handle"]])
                        Ic_r, _, _ = pool.wm_rollout([K + 1], seq_try[None].astype(np.uint32))
                        gf2 = find_goal_frame(Ic_r[0], goal)
                        if gf2 > 0 and (s_off + gf2) < best_len:
                            cand_p = np.concatenate([pref, seq_try[:gf2]])
                            aud = audit_speedup(pool, tas_pads, a, b, cand_p, I_start0, I_end, next_pads, I_next_end)
                            if aud["seg_ok"] and aud["saved"] > 0:
                                prev_ok = bool(best_audit is not None and best_audit["cont_ok"])
                                if (aud["cont_ok"] and not prev_ok) or (aud["cont_ok"] == prev_ok and len(cand_p) < best_len):
                                    best_len, best_audit, best_pads = len(cand_p), aud, cand_p.copy()
                                    print(f"    [WR-RL TRANS AUDIT PASS it={it}] -{aud['saved']}f cont_ok={aud['cont_ok']}", flush=True)
                else:
                    # Soft-Funnel Tail Stitch check whenever Mario is strictly AHEAD of WR clock & close to WR trajectory!
                    p_now = np.array([F_sub[k, -1, CF_PX], F_sub[k, -1, CF_PY], F_sub[k, -1, CF_PZ]], np.float32)
                    v_now = np.array([F_sub[k, -1, CF_VX], F_sub[k, -1, CF_VY], F_sub[k, -1, CF_VZ]], np.float32)
                    ds = np.linalg.norm(ref_slice - p_now[None, :], axis=-1)
                    # Only look strictly ahead of `t_next + 2`!
                    if t_next + 3 < len(ref_slice):
                        j_ahead = (t_next + 3) + int(np.argmin(ds[t_next + 3:]))
                        d_a = float(ds[j_ahead])
                        lead_a = j_ahead - t_next
                        if lead_a > best_lead and d_a < 180.0:
                            best_lead = lead_a
                        dv = float(np.linalg.norm(ref_vel_s[j_ahead] - v_now))
                        if d_a < 150.0 and lead_a >= 2 and n_stitch_tries < 140:
                            n_stitch_tries += 1
                            pads_k = np.concatenate([bp[k] for bp in buf_pads])
                            # 1) Try direct open-loop tail splice when already very close
                            tried_ok = False
                            if d_a < 95.0 and dv < 35.0:
                                cand_p = np.concatenate([pref, pads_k, ref_seg[s_off + j_ahead:]])
                                if len(cand_p) < best_len:
                                    aud = audit_speedup(pool, tas_pads, a, b, cand_p, I_start0, I_end, next_pads, I_next_end, h_prefix=h_seg0)
                                    if aud["seg_ok"] and aud["saved"] > 0:
                                        tried_ok = True
                                        rew_bonus[k] += 12.0
                                        prev_ok = bool(best_audit is not None and best_audit["cont_ok"])
                                        if (aud["cont_ok"] and not prev_ok) or (aud["cont_ok"] == prev_ok and len(cand_p) < best_len):
                                            best_len, best_audit, best_pads = len(cand_p), aud, cand_p.copy()
                                            print(f"    [WR-RL DIRECT STITCH PASS it={it}] -{aud['saved']}f (d={d_a:.0f}u dv={dv:.0f}) cont_ok={aud['cont_ok']}", flush=True)
                            # 2) If direct open-loop missed, run 32f Closed-Loop 1f-Precision Soft-Funnel Bridge!
                            if not tried_ok and lead_a >= 3:
                                h_k_cur = pool.save([slots[k]])[0]
                                br_pads, j_m = _closed_loop_funnel_bridge(
                                    pool, bb, sch, dev, h_k_cur, ref_slice, ref_vel_s, ref_act_s,
                                    j_ahead, t_next, s_off, ref_seg, goal, slots_br=list(range(K + 2, K + 10)), H_br=32,
                                )
                                pool.free([h_k_cur])
                                if br_pads is not None:
                                    cand_p = np.concatenate([pref, pads_k, br_pads]) if j_m is None else np.concatenate([pref, pads_k, br_pads, ref_seg[s_off + j_m:]])
                                    if len(cand_p) < best_len:
                                        aud = audit_speedup(pool, tas_pads, a, b, cand_p, I_start0, I_end, next_pads, I_next_end, h_prefix=h_seg0)
                                        if aud["seg_ok"] and aud["saved"] > 0:
                                            rew_bonus[k] += 14.0
                                            prev_ok = bool(best_audit is not None and best_audit["cont_ok"])
                                            if (aud["cont_ok"] and not prev_ok) or (aud["cont_ok"] == prev_ok and len(cand_p) < best_len):
                                                best_len, best_audit, best_pads = len(cand_p), aud, cand_p.copy()
                                                print(f"    [WR-RL 1F-FUNNEL BRIDGE PASS it={it}] -{aud['saved']}f (br={len(br_pads)}f) cont_ok={aud['cont_ok']}", flush=True)

            alive = alive & (~done_now)
            buf_feat.append(feat); buf_blb.append(blb); buf_bld.append(bld); buf_blm.append(blm)
            buf_ab.append(ab); buf_ad.append(ad); buf_am.append(am); buf_lp.append(lp); buf_val.append(v)
            buf_rew.append(rew_bonus); buf_done.append(done_now.astype(np.float32))
            if not alive.any():
                break

        # Fast PPO update
        T_ep = len(buf_rew)
        rews = np.stack(buf_rew, 0); dones = np.stack(buf_done, 0)
        vals = torch.stack(buf_val, 0).detach().cpu().numpy()
        adv = np.zeros_like(rews); gae = np.zeros(K, np.float32)
        for t in reversed(range(T_ep)):
            nv = vals[t + 1] if t + 1 < T_ep else np.zeros(K, np.float32)
            delta = rews[t] + 0.99 * nv * (1.0 - dones[t]) - vals[t]
            gae = delta + 0.99 * 0.95 * (1.0 - dones[t]) * gae
            adv[t] = gae
        ret = adv + vals

        F_all_t = torch.cat(buf_feat, 0)
        BLB_t = torch.cat(buf_blb, 0); BLD_t = torch.cat(buf_bld, 0); BLM_t = torch.cat(buf_blm, 0)
        AB_t = torch.cat(buf_ab, 0); AD_t = torch.cat(buf_ad, 0); AM_t = torch.cat(buf_am, 0)
        LP_t = torch.cat(buf_lp, 0)
        ADV_t = torch.from_numpy(adv.reshape(-1)).to(dev)
        ADV_t = (ADV_t - ADV_t.mean()) / (ADV_t.std() + 1e-6)
        RET_t = torch.from_numpy(ret.reshape(-1)).to(dev)

        for _ in range(2):
            perm = torch.randperm(len(F_all_t), device=dev)
            for i0 in range(0, len(F_all_t), 256):
                idx = perm[i0:i0 + 256]
                lb, ld, lm, v = rl_head(F_all_t[idx], BLB_t[idx], BLD_t[idx], BLM_t[idx])
                db, dd, dm = torch.distributions.Categorical(logits=lb), torch.distributions.Categorical(logits=ld), torch.distributions.Categorical(logits=lm)
                lp_n = db.log_prob(AB_t[idx]) + dd.log_prob(AD_t[idx]) + dm.log_prob(AM_t[idx])
                ratio = (lp_n - LP_t[idx]).exp()
                surr = torch.min(ratio * ADV_t[idx], ratio.clamp(0.8, 1.2) * ADV_t[idx]).mean()
                kl = (
                    Fn.kl_div(Fn.log_softmax(lb, -1), Fn.softmax(BLB_t[idx], -1), reduction="batchmean")
                    + Fn.kl_div(Fn.log_softmax(ld, -1), Fn.softmax(BLD_t[idx], -1), reduction="batchmean")
                    + Fn.kl_div(Fn.log_softmax(lm, -1), Fn.softmax(BLM_t[idx], -1), reduction="batchmean")
                )
                loss = -surr + 0.5 * Fn.smooth_l1_loss(v, RET_t[idx]) + 0.03 * kl - 0.015 * (db.entropy() + dd.entropy() + dm.entropy()).mean()
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(rl_head.parameters(), 1.0)
                opt.step()

    for ws in win_specs:
        pool.free([ws["handle"]])
    pool.free([h_seg0])
    saved = (orig_len - best_len) if best_audit is not None else 0
    return dict(
        seg_idx=seg["id"], orig_len=orig_len, best_len=best_len, saved=saved,
        best_lead_f=int(best_lead), stitch_tries=n_stitch_tries, audit=best_audit, secs=round(time.time() - t0, 1),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v13_wholegeo.pt"))
    ap.add_argument("--movie", default=os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"))
    ap.add_argument("--segs", default="1,3,4,13,15")
    ap.add_argument("--iters", type=int, default=28)
    ap.add_argument("--max-secs", type=float, default=35.0)
    args = ap.parse_args()

    dev = torch.device("cuda")
    bb, sch, _ = BV8.load_backbone_v8(args.ckpt, dev)
    bb.eval()
    for p in bb.parameters():
        p.requires_grad_(False)
    pool = E.make_pool(36, threads=14)
    tas_pads = E.read_movie(args.movie)
    segs = segment_tas_stars(pool, tas_pads, max_frames=min(len(tas_pads), 45_000))
    pick_ids = [int(x) for x in args.segs.split(",") if x.strip()]
    mbase = os.path.basename(args.movie)
    print(f"=== WR-2012 IQE-SHAPED RL + SOFT-FUNNEL STITCH HUNTER on {mbase} ===", flush=True)

    results = []
    tot_saved = 0
    for sid in pick_ids:
        if sid >= len(segs):
            continue
        seg = segs[sid]
        nxt = segs[sid + 1] if sid + 1 < len(segs) else None
        print(f"\n[{mbase}] SEG {sid}: {seg['kind']} L{seg['lvl_start']}->L{seg['lvl_end']} s{seg['stars_start']}->{seg['stars_end']} (orig={seg['len']}f)", flush=True)
        r = hunt_wr_segment_rl(pool, bb, sch, dev, tas_pads, seg, nxt, iters=args.iters, max_secs=args.max_secs)
        results.append(r)
        tot_saved += r["saved"]
        print(f"  => saved=-{r['saved']}f | best_lead={r['best_lead_f']:+d}f | stitch_tries={r['stitch_tries']} ({r['secs']}s)", flush=True)

    out_p = os.path.join(E.RUNS_DIR, f"wr_rl_speedup_{mbase}.json")
    json.dump(dict(movie=args.movie, ckpt=args.ckpt, total_verified_saved=tot_saved, results=results), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-wr-rl-speedup", f"wr_rl_{mbase}", vars(args)):
        mlf.log_metrics(dict(total_verified_saved=tot_saved, n_segs=len(results)))
        mlf.log_artifact(out_p)
    print(f"\n[WR-RL-SPEEDUP DONE on {mbase}] Total verified saved=-{tot_saved}f -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
