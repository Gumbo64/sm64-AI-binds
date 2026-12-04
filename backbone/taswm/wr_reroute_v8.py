"""WR-Reroute-V8: Real-SM64 600f-Capable Segment Speedup & Zero-Trust Milestone-Audited Stitcher using BackboneV8.1!

Uses our 30.8M 8-head full-RAM `BackboneV8.1` (64 live objects + 128 tris + 32-draw exogenous RNG_STREAM
+ 16f Multi-Horizon CVAE + 1-Frame Precision Head) directly inside the REAL SM64 emulator (`sm64env.Pool`, 14 threads)!
ZERO world-model drift, ZERO TAS inputs copied into candidate segments!

Every claimed speedup MUST pass independent zero-trust power-on auditing (`audit_speedup` from frame 0):
  - Exact `save_flags` preservation (Wing/Metal/Vanish cap switches, moat drain, doors, secret stars)
  - Exact `cs0..cs24` course star & cannon bits
  - Exact `level`, `area`, `stars`, `keys` match
  - Next-leg continuation stitch verification (`CONT_OK`)!
"""
import argparse
import json
import math
import os
import sys
import time
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

import backbone_v8 as BV8
import env as E
import mlf
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_FWD,
    a_mash_cushion, find_goal_frame, make_goal_spec,
)
from warpweave_v3 import CI_HOLDING, CI_RED_COINS, MonotonicBackboneFrontier
from wr_recreate import make_mono_key, segment_tas_stars
from wr_speedup_stitch import audit_speedup, decode_save_diff

ANG2RAD = 2.0 * math.pi / 65536.0


def act_aware_cushion(n: int, target_act: int = 1) -> np.ndarray:
    """Alternating A-mash cushion that nudges the Act-Select cursor right `(target_act - 1)` times when `target_act > 1`."""
    p = np.zeros(n, dtype=np.uint32)
    if target_act > 1:
        # Wait ~28f for painting fade -> Act-Select menu, then pulse stick-right (sx=+80) for (target_act-1) ticks, then mash A!
        t = 28
        for _ in range(target_act - 1):
            if t + 3 < n:
                p[t:t + 2] = E.pack_pads(0, 80, 0)
            t += 6
        p[t + 4::2] = np.uint32(E.A_BTN << 16)
    else:
        p[0::2] = np.uint32(E.A_BTN << 16)
    return p


def _to_t(s_np: dict, dev: torch.device) -> dict:
    return {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}


@torch.no_grad()
def rollout_v8_hybrid(
    pool, model: BV8.BackboneV8, sch, dev: torch.device,
    h_start, I_start, F_start, prev_pad: int,
    ref_pos: np.ndarray, goal_xyz: np.ndarray,
    mode: str = "dense", K: int = 24, n_chunks: int = 4, exec_steps: int = 12,
    z_scale: float = 1.2,
):
    """Run K parallel closed-loop real-SM64 rollouts using BackboneV8.1 (dense tracking, far600 explore, or 1f precision!)."""
    G, Fc = sch.gi, sch.gf
    slots = list(range(K))
    pool.load(slots, [h_start] * K)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)

    if mode == "prec1f":
        H_tot = n_chunks * exec_steps
        pads_out = np.zeros((K, H_tot), dtype=np.uint32)
        Is_out = np.zeros((K, H_tot, len(I_start)), dtype=I_start.dtype)
        Fs_out = np.zeros((K, H_tot, len(F_start)), dtype=F_start.dtype)
        for t in range(0, H_tot, 2):
            s_np = pool.read(slots)
            s_t = _to_t(s_np, dev)
            pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
            yaw_a = s_t["gi"][:, G["yaw"]]
            pp = s_t["pad_prev"]
            pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
            pos_np = pos_a.float().cpu().numpy()
            wps_np = np.zeros((K, 4, 3), dtype=np.float32)
            for k in range(K):
                j = int(np.argmin(np.linalg.norm(ref_pos - pos_np[k], axis=-1)))
                for oi, off in enumerate((4, 10, 18, 32)):
                    wps_np[k, oi] = ref_pos[min(len(ref_pos) - 1, j + off)]
            with torch.autocast("cuda", torch.bfloat16):
                za, ha, _ = model.encode_state(s_t)
                wp_f = BV8.dense_wp_vec(pos_a, yaw_a, torch.from_numpy(wps_np).to(dev))
                g_ctx = model.build_goal_ctx(torch.zeros(K, dtype=torch.long, device=dev), wp_f, torch.zeros(K, 12, device=dev), zero_zg, no_star,
                                             torch.ones(K, device=dev), torch.zeros(K, device=dev), torch.zeros(K, device=dev))
                th1, mg1, btn1 = model.sample_step1f_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, temp_btn=0.45, temp_dir=0.40, n_greedy=2)
            th_np = np.repeat(th1.float().cpu().numpy()[:, None], 2, axis=1)
            mg_np = np.repeat(mg1.float().cpu().numpy()[:, None], 2, axis=1)
            btn_np = btn1.float().cpu().numpy()
            bb = np.repeat(((btn_np[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_np[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_np[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN)[:, None], 2, axis=1)
            cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
            pad_sub = E.world_to_pad(th_np, mg_np, bb, cam_rad)
            I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
            pads_out[:, t:t + 2] = pad_sub
            Is_out[:, t:t + 2] = I_sub
            Fs_out[:, t:t + 2] = F_sub
        return pads_out, Is_out, Fs_out

    H_tot = n_chunks * exec_steps
    pads_out = np.zeros((K, H_tot), dtype=np.uint32)
    Is_out = np.zeros((K, H_tot, len(I_start)), dtype=I_start.dtype)
    Fs_out = np.zeros((K, H_tot, len(F_start)), dtype=F_start.dtype)

    for ci in range(n_chunks):
        s_np = pool.read(slots)
        s_t = _to_t(s_np, dev)
        pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
        yaw_a = s_t["gi"][:, G["yaw"]]
        pp = s_t["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)

        with torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_t)
            if mode == "dense":
                pos_np = pos_a.float().cpu().numpy()
                wps_np = np.zeros((K, 4, 3), dtype=np.float32)
                for k in range(K):
                    j = int(np.argmin(np.linalg.norm(ref_pos - pos_np[k], axis=-1)))
                    # Push half the arms +6..+14f ahead of ref pace to actively shave frames!
                    lead = 0 if k < K // 2 else (6 + (k % 3) * 4)
                    for oi, off in enumerate((4, 10, 18, 32)):
                        wps_np[k, oi] = ref_pos[min(len(ref_pos) - 1, j + off + lead)]
                wp_f = BV8.dense_wp_vec(pos_a, yaw_a, torch.from_numpy(wps_np).to(dev))
                g_ctx = model.build_goal_ctx(torch.zeros(K, dtype=torch.long, device=dev), wp_f, torch.zeros(K, 12, device=dev), zero_zg, no_star,
                                             torch.ones(K, device=dev), torch.zeros(K, device=dev), torch.zeros(K, device=dev))
            else:
                # Sparse long-horizon wall-detour exploration directly toward segment goal_xyz (ZERO intermediate waypoints!)
                dist_now = (goal_t - pos_a).norm(dim=-1)
                m_id = torch.where(dist_now > 1200.0, 2, 1)
                far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
                g_ctx = model.build_goal_ctx(m_id, torch.zeros(K, 24, device=dev), far_f, zero_zg, no_star,
                                             torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
            th_t, mg_t, btn_t = model.sample_chunks_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, z_scale=z_scale, temp_btn=0.38, temp_dir=0.38, n_mean_first=2)

        th_np, mg_np, btn_np = th_t[:, :exec_steps].float().cpu().numpy(), mg_t[:, :exec_steps].float().cpu().numpy(), btn_t[:, :exec_steps].float().cpu().numpy()
        btn_bits = (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        t_base = ci * exec_steps
        half = exec_steps // 2
        I_cur = s_np["gi"]
        for s0, s1 in ((0, half), (half, exec_steps)):
            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
            pad_sub = E.world_to_pad(th_np[:, s0:s1], mg_np[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
            I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
            pads_out[:, t_base + s0:t_base + s1] = pad_sub
            Is_out[:, t_base + s0:t_base + s1] = I_sub
            Fs_out[:, t_base + s0:t_base + s1] = F_sub
            I_cur = I_sub[:, -1]

    return pads_out, Is_out, Fs_out


def reroute_segment_v8(
    pool, model: BV8.BackboneV8, sch, dev: torch.device,
    movie_pads: np.ndarray, seg: dict, next_seg: dict = None,
    max_iters: int = 90, max_secs: float = 25.0, K: int = 24,
):
    """Reroute & speed up a real movie segment from scratch (ZERO controllable TAS inputs copied!)
    with BackboneV8.1 + Zero-Trust Power-On Milestone Audit!"""
    t0 = time.time()
    rng = np.random.default_rng(42)
    a, b = seg["start"] + 1, seg["end"] + 1
    orig_len = b - a
    ref_seg = movie_pads[a:b]

    h_seg0 = pool.replay(0, movie_pads[:a])
    pool.load([0], [h_seg0])
    I_ref, F_ref, _ = pool.wm_rollout([0], ref_seg[None].astype(np.uint32))
    I_ref, F_ref = I_ref[0], F_ref[0]
    I_start0, I_end = I_ref[0].copy(), I_ref[-1].copy()

    ref_ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
    cidx = np.nonzero(ref_ctrl)[0]
    if len(cidx) < 20:
        pool.free([h_seg0])
        return dict(seg_idx=seg["id"], desc="short_ctrl", orig_len=orig_len, best_len=orig_len, saved=0, prog_pct=0.0, audit=None, secs=0.0, best_pads=None)
    first_ctrl = int(cidx[0])
    end_ctrl = int(cidx[-1])
    # Replay only the non-controllable fade-in/menu prefix (0 controllable inputs copied!)
    prefix_unskippable = ref_seg[:first_ctrl].copy()
    pool.load([0], [h_seg0])
    if len(prefix_unskippable) > 0:
        pool.wm_rollout([0], prefix_unskippable[None].astype(np.uint32))
    h_start = pool.save([0])[0]
    I_start, F_start = I_ref[first_ctrl].copy(), F_ref[first_ctrl].copy()

    # Next-segment reference for continuation stitch audit!
    next_pads = I_next_end = None
    if next_seg is not None:
        na, nb = next_seg["start"] + 1, next_seg["end"] + 1
        if na == b and (nb - na) > 10:
            next_pads = movie_pads[na:nb]
            pool.load([0], [h_seg0])
            Inx, _, _ = pool.wm_rollout([0], np.concatenate([ref_seg, next_pads])[None].astype(np.uint32))
            I_next_end = Inx[0, -1].copy()

    goal = make_goal_spec(I_end, is_hub=(seg["kind"] == "hub"))
    ref_pos_full = np.stack([F_ref[:end_ctrl + 1, CF_PX], F_ref[:end_ctrl + 1, CF_PY], F_ref[:end_ctrl + 1, CF_PZ]], axis=-1)
    goal_xyz = ref_pos_full[-1].copy()

    # Build monotonic 0%-loop backbone over the controllable trajectory
    bb = MonotonicBackboneFrontier(ref_pos_full, ref_ctrl[:end_ctrl + 1], h_bin=240.0, max_nodes=160, step_u=220.0, max_dt=35)
    pt_f = bb.pt_frames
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

    k0 = make_mono_key(0, 0, 0, I_start)
    frontier = {k0: dict(
        pt=0, frame=first_ctrl, visits=0, trans_cnt=0, hold_flips=0,
        I_row=I_start.copy(), F_row=F_start.copy(),
        pads=prefix_unskippable.copy(), handle=h_start,
    )}

    best_len = orig_len
    best_pads = None
    best_audit = None
    max_pt = 0

    for it in range(max_iters):
        if time.time() - t0 > max_secs:
            break
        # Select frontier node favoring high progress + low visits + ahead-of-WR lead!
        nodes = list(frontier.values())
        scores = []
        for nd in nodes:
            ref_f = int(pt_f[min(nd["pt"], len(pt_f) - 1)])
            lead = ref_f - nd["frame"]
            sc = 2.2 * (nd["pt"] / max(1, len(bb.pts) - 1)) + 0.005 * max(-200, min(200, lead)) - 0.18 * nd["visits"]
            scores.append(sc)
        scores = np.array(scores, dtype=np.float64)
        probs = np.exp((scores - scores.max()) * 3.0)
        probs /= probs.sum()
        nd = nodes[int(rng.choice(len(nodes), p=probs))]
        nd["visits"] += 1

        dist_to_goal = float(np.linalg.norm([nd["F_row"][CF_PX] - goal_xyz[0], nd["F_row"][CF_PY] - goal_xyz[1], nd["F_row"][CF_PZ] - goal_xyz[2]]))
        if dist_to_goal < 450.0 and (it % 3 == 2):
            mode, nc, es, zs = "prec1f", 4, 12, 1.1
        elif it % 4 == 1:
            mode, nc, es, zs = "far600", 8, 16, 1.45
        else:
            mode, nc, es, zs = "dense", 4, 12, 1.15 + 0.25 * (it % 2)

        prev_p = int(nd["pads"][-1]) if len(nd["pads"]) else 0
        pads, Is, Fs = rollout_v8_hybrid(
            pool, model, sch, dev, nd["handle"], nd["I_row"], nd["F_row"], prev_p,
            ref_pos_full, goal_xyz, mode=mode, K=K, n_chunks=nc, exec_steps=es, z_scale=zs,
        )

        # Check direct goal completion OR transition/door/star trigger + fast-forward through door/cutscene!
        extra_post_door = []  # (f_abs, I_row, F_row, seq_pads)
        for k in range(K):
            gf = find_goal_frame(Is[k], goal)
            cand_p = None
            if gf > 0:
                cand_tot = nd["frame"] + gf
                if cand_tot < best_len:
                    cand_p = np.concatenate([nd["pads"], pads[k, :gf]])
            else:
                # Check if star grabbed, level changed, OR door/cutscene transition started (CI_CTRL == 0)!
                trig = np.nonzero((Is[k, :, CI_STARS] > int(I_start0[CI_STARS])) | (Is[k, :, CI_LEVEL] != int(I_start0[CI_LEVEL])) | (Is[k, :, CI_CTRL] == 0))[0]
                if len(trig) > 0:
                    # Never truncate an earlier door animation! Append cushion at rollout end if still in CI_CTRL==0, else at last trigger!
                    t_tr = (Is.shape[1] - 1) if int(Is[k, -1, CI_CTRL]) == 0 else int(trig[-1])
                    rem = best_len - (nd["frame"] + t_tr + 1)
                    if rem > 4:
                        cush = act_aware_cushion(min(rem + 25, 220), target_act=goal["act"] if goal["is_hub"] else 1)
                        seq_try = np.concatenate([pads[k, :t_tr + 1], cush])
                        pool.load([0], [nd["handle"]])
                        Ic_r, Fc_r, _ = pool.wm_rollout([0], seq_try[None].astype(np.uint32))
                        Ic_r, Fc_r = Ic_r[0], Fc_r[0]
                        gf2 = find_goal_frame(Ic_r, goal)
                        if gf2 > 0 and (nd["frame"] + gf2) < best_len:
                            cand_p = np.concatenate([nd["pads"], seq_try[:gf2]])
                        elif int(Is[k, -1, CI_CTRL]) == 0:
                            # Door animation finished inside the same level -> recover the post-door controllable state!
                            after_c = np.nonzero((np.arange(len(Ic_r)) > t_tr) & (Ic_r[:, CI_CTRL] == 1) & (Ic_r[:, CI_PMODE] == 0) & (Ic_r[:, CI_LEVEL] == int(I_start[CI_LEVEL])))[0]
                            if len(after_c) > 0:
                                t_ok = int(after_c[0])
                                f_ok = nd["frame"] + t_ok + 1
                                if f_ok < best_len:
                                    extra_post_door.append((f_ok, Ic_r[t_ok].copy(), Fc_r[t_ok].copy(), seq_try[:t_ok + 1]))
            if cand_p is not None and (len(cand_p) < best_len or (best_audit is not None and not best_audit["cont_ok"] and len(cand_p) < orig_len)):
                aud = audit_speedup(pool, movie_pads, a, b, cand_p, I_start0, I_end, next_pads, I_next_end, h_prefix=h_seg0)
                if aud["seg_ok"] and aud["saved"] > 0:
                    prev_ok = bool(best_audit is not None and best_audit["cont_ok"])
                    new_ok = bool(aud["cont_ok"])
                    if (new_ok and not prev_ok) or (new_ok == prev_ok and len(cand_p) < best_len):
                        best_len = len(cand_p)
                        best_pads = cand_p
                        best_audit = aud
                        print(
                            f"    [AUDIT PASS @ it={it} mode={mode}] -{aud['saved']}f ({aud['new_len']}/{aud['orig_len']}f) "
                            f"cont_ok={aud['cont_ok']} ms={aud['milestones_gained']}",
                            flush=True,
                        )

        # Insert recovered post-door states straight into the frontier!
        for f_ok, Ir_ok, Fr_ok, seq_ok in extra_post_door[:4]:
            pos_ok = np.array([Fr_ok[CF_PX], Fr_ok[CF_PY], Fr_ok[CF_PZ]], dtype=np.float32)
            d_bb = np.linalg.norm(bb.pts - pos_ok[None, :], axis=-1)
            pi_ok = int(np.argmin(d_bb))
            if d_bb[pi_ok] <= 2200.0 and valid_ms(pi_ok, Ir_ok):
                tc_ok = nd["trans_cnt"] + 2
                mk_ok = make_mono_key(pi_ok, tc_ok, nd["hold_flips"], Ir_ok)
                old = frontier.get(mk_ok)
                if old is None or old["frame"] > f_ok:
                    pool.load([0], [nd["handle"]])
                    pool.wm_rollout([0], seq_ok[None].astype(np.uint32))
                    hs_ok = pool.save([0])[0]
                    if old is not None:
                        pool.free([old["handle"]])
                    frontier[mk_ok] = dict(
                        pt=pi_ok, frame=f_ok, visits=0, trans_cnt=tc_ok, hold_flips=nd["hold_flips"],
                        I_row=Ir_ok, F_row=Fr_ok, pads=np.concatenate([nd["pads"], seq_ok]), handle=hs_ok,
                    )
                    if pi_ok > max_pt:
                        max_pt = pi_ok

        # Update monotonic 0%-loop frontier (milestone-consistent!)
        new_cands = {}
        H_cur = pads.shape[1]
        for k in range(K):
            prev_ctrl = int(nd["I_row"][CI_CTRL])
            prev_hold = int(nd["I_row"][CI_HOLDING])
            tc, hf = nd["trans_cnt"], nd["hold_flips"]
            for t in range(11, H_cur, 12):
                c_now = int(Is[k, t, CI_CTRL])
                h_now = int(Is[k, t, CI_HOLDING])
                if c_now != prev_ctrl:
                    tc += 1
                    prev_ctrl = c_now
                if h_now != prev_hold:
                    hf += 1
                    prev_hold = h_now
                if c_now != 1 or int(Is[k, t, CI_PMODE]) != 0:
                    continue
                if int(Is[k, t, CI_LEVEL]) != int(I_start[CI_LEVEL]):
                    continue
                f_abs = nd["frame"] + t + 1
                if f_abs >= best_len:
                    continue
                pos_kt = np.array([Fs[k, t, CF_PX], Fs[k, t, CF_PY], Fs[k, t, CF_PZ]], dtype=np.float32)
                d_bb = np.linalg.norm(bb.pts - pos_kt[None, :], axis=-1)
                pi = int(np.argmin(d_bb))
                if d_bb[pi] > 2200.0 or not valid_ms(pi, Is[k, t]):
                    continue
                mk = make_mono_key(pi, tc, hf, Is[k, t])
                old = frontier.get(mk)
                if old is not None and old["frame"] <= f_abs:
                    continue
                prev = new_cands.get(mk)
                if prev is None or f_abs < prev[0]:
                    new_cands[mk] = (f_abs, pi, tc, hf, k, t)

        if new_cands:
            picks = sorted(new_cands.items(), key=lambda kv: (-kv[1][1], kv[1][0]))[:8]
            by_len = {}
            for mk, tup in picks:
                by_len.setdefault(tup[5] + 1, []).append((mk, tup))
            for L_seq, grp in by_len.items():
                sl_ids = list(range(len(grp)))
                arr = np.stack([pads[tup[4], :tup[5] + 1] for _, tup in grp], 0).astype(np.uint32)
                pool.load(sl_ids, [nd["handle"]] * len(grp))
                pool.wm_rollout(sl_ids, arr)
                hs_l = pool.save(sl_ids)
                for (mk, (f_abs, pi, tc, hf, k, t)), hs in zip(grp, hs_l):
                    old = frontier.get(mk)
                    if old is not None:
                        pool.free([old["handle"]])
                    frontier[mk] = dict(
                        pt=pi, frame=f_abs, visits=0, trans_cnt=tc, hold_flips=hf,
                        I_row=Is[k, t].copy(), F_row=Fs[k, t].copy(),
                        pads=np.concatenate([nd["pads"], pads[k, :t + 1]]), handle=hs,
                    )
                    if pi > max_pt:
                        max_pt = pi

            if len(frontier) > 100:
                ks = sorted(frontier.keys(), key=lambda k: (-frontier[k]["pt"], frontier[k]["frame"]))
                for ev in ks[100:]:
                    pool.free([frontier[ev]["handle"]])
                    del frontier[ev]

    for v in frontier.values():
        pool.free([v["handle"]])
    pool.free([h_seg0])
    prog_pct = round(100.0 * max_pt / max(1, len(bb.pts) - 1), 1)
    return dict(
        seg_idx=seg["id"],
        desc=f"{seg['kind']} L{seg['lvl_start']}->L{seg['lvl_end']} s{seg['stars_start']}->{seg['stars_end']}",
        orig_len=orig_len,
        best_len=best_len,
        saved=orig_len - best_len,
        prog_pct=prog_pct,
        audit=best_audit,
        secs=round(time.time() - t0, 2),
        best_pads=best_pads,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v8_1.pt"))
    ap.add_argument("--movie", default=os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"))
    ap.add_argument("--segs", default="0,1,2,7,9,11,13,14", help="Comma-separated segment indices")
    ap.add_argument("--max-secs", type=float, default=20.0)
    args = ap.parse_args()

    dev = torch.device("cuda")
    model, sch, ck = BV8.load_backbone_v8(args.ckpt, dev)
    pool = E.make_pool(28, threads=14)
    movie_pads = E.read_movie(args.movie)
    segs = segment_tas_stars(pool, movie_pads, max_frames=min(len(movie_pads), 40_000))
    pick_ids = [int(x) for x in args.segs.split(",") if x.strip()]
    print(f"=== WR-REROUTE-V8 (ZERO-TRUST MILESTONE AUDITED) on {os.path.basename(args.movie)} ===", flush=True)

    results = []
    tot_saved = 0
    for sid in pick_ids:
        if sid >= len(segs):
            continue
        seg = segs[sid]
        nxt = segs[sid + 1] if sid + 1 < len(segs) else None
        desc = f"{seg['kind']} L{seg['lvl_start']}->L{seg['lvl_end']} s{seg['stars_start']}->{seg['stars_end']}"
        print(f"\nSEG {sid}: {desc} (orig={seg['end']-seg['start']}f)", flush=True)
        r = reroute_segment_v8(pool, model, sch, dev, movie_pads, seg, nxt, max_iters=80, max_secs=args.max_secs)
        aud = r["audit"]
        r_save = {k: v for k, v in r.items() if k != "best_pads"}
        results.append(r_save)
        if aud and aud["seg_ok"]:
            tot_saved += aud["saved"]
            print(f"  => VERIFIED SPEEDUP: -{aud['saved']}f ({aud['new_len']}/{aud['orig_len']}f) cont_ok={aud['cont_ok']} ({r['secs']}s)", flush=True)
        else:
            print(f"  => No faster milestone-valid route yet (max_prog={r['prog_pct']}%, {r['secs']}s)", flush=True)

    out_p = os.path.join(E.RUNS_DIR, f"wr_reroute_v8_{os.path.basename(args.movie)}.json")
    json.dump(dict(movie=args.movie, ckpt=args.ckpt, total_verified_saved=tot_saved, results=results), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-wr-reroute", f"reroute_v8_{os.path.basename(args.movie)}", vars(args)):
        mlf.log_metrics(dict(total_verified_saved=tot_saved, n_segs=len(results), n_improved=sum(1 for r in results if r["saved"] > 0)))
        mlf.log_artifact(out_p)
    print(f"\n[WR-Reroute-V8 DONE] Total verified frames saved: -{tot_saved}f -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
