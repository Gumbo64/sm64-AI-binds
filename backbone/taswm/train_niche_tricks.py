"""NicheTrickPolicy: Targeted Specialist Skill Model for the 4 Measured Blindspot Regimes (STRICTLY holding out 70-star!).

Trained specifically on the 4 failure modes exposed by `mine_blindspots.py`:
  1. Wall-kick climbs & chains (`wall_kick_timer > 0` / `ACT_WALL_KICK_AIR` / `dy > 200` near walls)
  2. Precision edge takeoffs & long airborne leaps (BoB Island Hop, PSS/CCM/HMC leaps)
  3. Steep-slope superjumps, HSJK & hyperspeed (`floor_ny < 0.86` or `|fv| > 52`)
  4. Precision Ground-Pound / Cap-Switch drops & final 65f Star Grabs!

Uses **1-frame closed-loop control** (zero 12-frame open-loop lag that misses 5-frame wall-kick windows & 2-frame
ledge takeoffs!) with compact dense architecture (`d=384, L=5`, ~3.8M params, trained in ~25s on RTX 4080),
then immediately re-evaluates on the exact same 36 held-out `full-70star-U.m64` blindspot windows in MLflow!
"""
import argparse
import collections
import json
import math
import os
import time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn

import env as E
import geo_phys as GP
import hyper_wm as HWM
import mlf
import wr_policy as WRP
import wr_chunk_cvae as WRC
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VY, CF_FWD,
)
from warpweave_v3 import CI_HOLDING, CF_FNY, WarpWeaveV3
from mine_blindspots import mine_tricks_from_tas, test_window

ACT_WALL_KICK = 0x03000886
ACT_GROUND_POUND = 0x008008A9
ACT_SIDE_FLIP = 0x01000887
ACT_BACKFLIP = 0x01000883
ACT_TRIPLE_JUMP = 0x01000882
ACT_LONG_JUMP = 0x03000888
ACT_DIVE = 0x0188088A
N_BTN = WRP.N_BTN
N_DIR = WRP.N_DIR
N_MAG = WRP.N_MAG
MAG_VALS = WRP.MAG_VALS
OFFSETS = (3, 8, 16, 28)  # tight short-horizon lookahead for frame-exact wall-kicks, takeoffs & ground-pounds!


def extract_blindspot_frames(pool, movies: list, out_npz: str, max_frames: int = 160_000):
    """Extract ALL frames belonging to the 4 blindspot regimes (+/- 30f around every wall-kick, leap takeoff,
    steep-slope/hyperspeed, ground-pound/cap-switch, and final 70f star grab) from training WR TASes!"""
    ci_map = {n: E.ci(n) for n in E.INT_COLS}
    cf_map = {n: E.cf(n) for n in E.FLT_COLS}
    all_s, all_act, all_pact, all_ast, all_z = [], [], [], [], []
    all_wps, all_pbtn = [], []
    all_tb, all_td, all_tm, all_tr, all_ed = [], [], [], [], []

    for mp in movies:
        pads = E.read_movie(mp)
        T = min(len(pads), max_frames)
        pool.reset([0])
        I, F, _ = pool.wm_rollout([0], pads[None, :T].astype(np.uint32))
        I, F = I[0], F[0]

        lvls = I[:, CI_LEVEL]
        ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)
        acts = I[:, CI_ACTION]
        S_all = HWM.build_state_np(I, F, ci_map, cf_map)
        pos_all = S_all[:, :3]
        fv = F[:, CF_FWD]
        vy = F[:, CF_VY]
        fny = F[:, CF_FNY]
        save = I[:, CI_SAVE]
        stars = I[:, CI_STARS]
        wk_tmr = I[:, ci_map["wall_kick_timer"]]
        has_wall = I[:, ci_map["has_wall"]]

        # Mark blindspot trigger frames!
        trig = np.zeros(T, dtype=bool)
        # 1) Wall-kicks, flips, and wall contacts
        trig |= (acts == ACT_WALL_KICK) | (wk_tmr > 0) | ((has_wall > 0) & (vy > -10))
        trig |= (acts == ACT_SIDE_FLIP) | (acts == ACT_BACKFLIP) | (acts == ACT_TRIPLE_JUMP) | (acts == ACT_GROUND_POUND)
        # 2) Steep slopes & hyperspeed & BLJ!
        trig |= (fny < 0.86) | (np.abs(fv) > 52.0)
        # 3) Cap switches, doors, star grabs!
        save_chg = np.zeros(T, dtype=bool)
        save_chg[1:] = (save[1:] != save[:-1])
        star_chg = np.zeros(T, dtype=bool)
        star_chg[1:] = (stars[1:] > stars[:-1])
        trig |= save_chg | star_chg
        # 4) Long airborne leaps (>24f airborne)
        is_air = (acts & 0x00000800) != 0
        run = 0
        for t in range(T):
            if ctrl[t] and is_air[t]:
                run += 1
                if run == 24:
                    trig[max(0, t - 30):min(T, t + 10)] = True
            else:
                run = 0

        # Dilate trigger mask by [-25, +20] frames so setups & recoveries are included!
        mask = np.zeros(T, dtype=bool)
        t_idx = np.nonzero(trig)[0]
        for ti in t_idx:
            mask[max(0, ti - 25):min(T, ti + 20)] = True
        # Extra [-65, +5] around star grabs & cap switches!
        for ti in np.nonzero(star_chg | save_chg)[0]:
            mask[max(0, ti - 65):min(T, ti + 5)] = True

        chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
        bounds = [0] + [int(c) for c in chg] + [T]

        act_all = acts.astype(np.int64)
        pact_all = I[:, ci_map["prev_action"]].astype(np.int64)
        ast_all = np.clip(I[:, ci_map["action_state"]], 0, HWM.N_AST - 1).astype(np.int64)
        z_all = (lvls.astype(np.int64) << 4) | I[:, CI_AREA].astype(np.int64)
        cam_all = I[:, CI_CAM].astype(np.float32) * HWM.ANG2RAD
        yaw_all = I[:, CI_YAW].astype(np.float32) * HWM.ANG2RAD

        pad_next = np.zeros(T, dtype=np.uint32)
        pad_next[:-1] = pads[1:T]
        _, sx_raw, sy_raw = E.unpack_pads(pad_next)
        sx_f, sy_f = sx_raw.astype(np.float32), sy_raw.astype(np.float32)
        xp = np.where(sx_f >= 8.0, sx_f - 6.0, np.where(sx_f <= -8.0, sx_f + 6.0, 0.0))
        yp = np.where(sy_f >= 8.0, sy_f - 6.0, np.where(sy_f <= -8.0, sy_f + 6.0, 0.0))
        mag_all = np.clip((np.hypot(xp, yp) / 64.0) ** 2, 0.0, 1.0)
        th_w_all = np.arctan2(xp, -yp) + cam_all
        btn_n_all = (
            ((pad_next >> 16) & E.A_BTN != 0).astype(np.int64)
            + 2 * ((pad_next >> 16) & E.B_BTN != 0).astype(np.int64)
            + 4 * ((pad_next >> 16) & E.Z_BTN != 0).astype(np.int64)
        )
        m_vals = MAG_VALS.numpy()
        m_bin_all = np.abs(mag_all[:, None] - m_vals[None, :]).argmin(axis=-1).astype(np.int64)
        step_ang = 2.0 * math.pi / N_DIR

        n_kept = 0
        for a, b in zip(bounds[:-1], bounds[1:]):
            if b - a < 30 or int(lvls[a]) in (0, 1, 2):
                continue
            c_idx = np.nonzero(ctrl[a:b - 1] & mask[a:b - 1])[0] + a
            if len(c_idx) < 5:
                continue
            wps = np.zeros((len(c_idx), len(OFFSETS), 3), dtype=np.float32)
            for oi, off in enumerate(OFFSETS):
                wps[:, oi, :] = pos_all[np.minimum(c_idx + off, b - 1)]

            pp = pads[c_idx]
            pbtn = np.stack([
                ((pp >> 16) & E.A_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.B_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.Z_BTN != 0).astype(np.float32),
            ], axis=-1)
            pbtn_cls = ((pp >> 16) & E.A_BTN != 0).astype(np.int64) + 2 * ((pp >> 16) & E.B_BTN != 0).astype(np.int64) + 4 * ((pp >> 16) & E.Z_BTN != 0).astype(np.int64)

            rel_m = (th_w_all[c_idx] - yaw_all[c_idx] + math.pi) % (2.0 * math.pi) - math.pi
            rel_pos = rel_m % (2.0 * math.pi)
            td = np.round(rel_pos / step_ang).astype(np.int64) % N_DIR
            dr = ((rel_pos - td * step_ang + math.pi) % (2.0 * math.pi) - math.pi).astype(np.float32)

            all_s.append(S_all[c_idx])
            all_act.append(act_all[c_idx])
            all_pact.append(pact_all[c_idx])
            all_ast.append(ast_all[c_idx])
            all_z.append(z_all[c_idx])
            all_wps.append(wps)
            all_pbtn.append(pbtn)
            all_tb.append(btn_n_all[c_idx])
            all_td.append(td)
            all_tm.append(m_bin_all[c_idx])
            all_tr.append(dr)
            all_ed.append((btn_n_all[c_idx] != pbtn_cls).astype(np.float32))
            n_kept += len(c_idx)
        print(f"  [niche_data] {os.path.basename(mp):28s}: {n_kept:6d} blindspot-regime frames", flush=True)

    np.savez(
        out_npz,
        s=np.concatenate(all_s, 0), act=np.concatenate(all_act, 0), pact=np.concatenate(all_pact, 0),
        ast=np.concatenate(all_ast, 0), zone=np.concatenate(all_z, 0),
        wps=np.concatenate(all_wps, 0), pbtn=np.concatenate(all_pbtn, 0),
        tbtn=np.concatenate(all_tb, 0).astype(np.uint8), tdir=np.concatenate(all_td, 0).astype(np.uint8),
        tmag=np.concatenate(all_tm, 0).astype(np.uint8), tres=np.concatenate(all_tr, 0).astype(np.float16),
        edge=np.concatenate(all_ed, 0).astype(np.float16),
    )
    print(f"  -> saved {out_npz} ({sum(len(x) for x in all_s):,} total blindspot frames)", flush=True)


def rollout_niche_closed(ww: WarpWeaveV3, pol: WRP.WRTrackPolicy, node: dict, ref_pos: np.ndarray,
                         K: int = 24, H: int = 80, temp_btn: float = 0.65, temp_dir: float = 0.70):
    """1-frame closed-loop rollout with NicheTrickPolicy (tight OFFSETS=(3,8,16,28) + wall-kick precision!)."""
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

    f_ref = np.zeros(K, dtype=np.int32)
    scales = np.linspace(0.85, 1.18, K, dtype=np.float32)
    scales[:2] = 1.0
    offs_base = np.array(OFFSETS, dtype=np.float32)

    pads_out = np.zeros((K, H), dtype=np.uint32)
    Is_out = np.zeros((K, H, I_cur.shape[1]), dtype=I_cur.dtype)
    Fs_out = np.zeros((K, H, F_cur.shape[1]), dtype=F_cur.dtype)

    for t in range(H):
        pos_k = np.stack([F_cur[:, CF_PX], F_cur[:, CF_PY], F_cur[:, CF_PZ]], axis=-1)
        for k in range(K):
            lo = int(f_ref[k])
            hi = min(T_ref, lo + 18)
            sub = ref_pos[lo:hi]
            f_ref[k] = lo + int(np.argmin(((sub - pos_k[k]) ** 2).sum(axis=-1)))

        idx4 = np.clip(np.round(f_ref[:, None] + scales[:, None] * offs_base[None, :]).astype(np.int32), 0, T_ref - 1)
        wps_np = ref_pos[idx4]
        s, act, pact, ast, zone = HWM.state_from_pool_rows(I_cur, F_cur, ww.vocab_lut, dev)
        wps_t = torch.from_numpy(wps_np).to(dev)
        pbtn_t = torch.from_numpy(pbtn_np).to(dev)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            th_t, mg_t, btn_t = pol.act_step(
                ww.wm, ww.geo, s, act, pact, ast, zone, wps_t, pbtn_t,
                temp_btn=temp_btn, temp_dir=temp_dir, greedy_first=2,
            )
        th_np, mg_np, btn_np = th_t.float().cpu().numpy(), mg_t.float().cpu().numpy(), btn_t.float().cpu().numpy()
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "niche_trick_policy.pt"))
    ap.add_argument("--steps", type=int, default=2000)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--d", type=int, default=384)
    ap.add_argument("--layers", type=int, default=5)
    ap.add_argument("--threads", type=int, default=14)
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True

    ww = WarpWeaveV3(args.wm, os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"), threads=args.threads, pool_size=28)
    tr_npz = os.path.join(E.DATA_DIR, "niche_tricks_train.npz")
    if args.rebuild or not os.path.exists(tr_npz):
        print("=== Extracting Blindspot-Regime Dataset from 2012/2026/rikku (HOLDING OUT 70-star!) ===", flush=True)
        extract_blindspot_frames(ww.pool, [
            os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"),
            os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64"),
            os.path.join(E.V2, "ref/tas/full-120star-rikku-U.m64"),
        ], tr_npz)

    d = np.load(tr_npz)
    act_t = torch.tensor([ww.vocab_lut.get(int(a), 0) for a in d["act"]], dtype=torch.long)
    pact_t = torch.tensor([ww.vocab_lut.get(int(a), 0) for a in d["pact"]], dtype=torch.long)
    s_t = torch.from_numpy(d["s"])
    ast_t = torch.from_numpy(d["ast"])
    z_t = torch.from_numpy(d["zone"])
    wps_t = torch.from_numpy(d["wps"])
    pbtn_t = torch.from_numpy(d["pbtn"])
    tb_t = torch.from_numpy(d["tbtn"]).long()
    td_t = torch.from_numpy(d["tdir"]).long()
    tm_t = torch.from_numpy(d["tmag"]).long()
    tr_t = torch.from_numpy(d["tres"]).float()
    ed_t = torch.from_numpy(d["edge"]).float()
    N_tr = len(s_t)

    pol = WRP.WRTrackPolicy(len(ww.vocab), d=args.d, layers=args.layers).to(dev)
    print(f"[NicheTrickPolicy] Params={sum(p.numel() for p in pol.parameters())/1e6:.2f}M (d={args.d}, L={args.layers}, tight OFFSETS={OFFSETS}) | Train={N_tr:,} frames", flush=True)

    opt = torch.optim.AdamW(pol.parameters(), lr=1.2e-3, weight_decay=3e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=6e-5)

    t0 = time.time()
    pol.train()
    for step in range(1, args.steps + 1):
        ii = torch.randint(0, N_tr, (args.batch,))
        s, act, pact, ast, z = s_t[ii].to(dev), act_t[ii].to(dev), pact_t[ii].to(dev), ast_t[ii].to(dev), z_t[ii].to(dev)
        wps, pbtn = wps_t[ii].to(dev), pbtn_t[ii].to(dev)
        tb, td, tm, tres, ed = tb_t[ii].to(dev), td_t[ii].to(dev), tm_t[ii].to(dev), tr_t[ii].to(dev), ed_t[ii].to(dev)
        if step < int(args.steps * 0.9):
            jm = (torch.rand(len(ii), 1, 1, device=dev) < 0.45).float()
            wps = wps + jm * torch.randn_like(wps) * torch.tensor([35.0, 18.0, 35.0], device=dev)
        with torch.no_grad():
            g = ww.geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)
        with torch.autocast("cuda", torch.bfloat16):
            lb, ld, lm, d_res = pol(ww.wm, s, act, pact, ast, g, wps, pbtn)
            w_b = 1.0 + 1.8 * ed  # 2.8x weight on crisp A/B/Z trick edges!
            loss_b = (Fn.cross_entropy(lb.float(), tb, reduction="none") * w_b).mean()
            mov = (tm > 0).float()
            loss_d = (Fn.cross_entropy(ld.float(), td, reduction="none") * mov).sum() / mov.sum().clamp_min(1.0)
            loss_m = Fn.cross_entropy(lm.float(), tm)
            loss_r = (Fn.smooth_l1_loss(d_res.float(), tres, reduction="none") * mov).sum() / mov.sum().clamp_min(1.0)
            loss = 1.4 * loss_b + 1.0 * loss_d + 0.5 * loss_m + 2.0 * loss_r
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(pol.parameters(), 2.0)
        opt.step()
        sched.step()
        if step % 500 == 0 or step == args.steps:
            print(f"  step {step:4d}/{args.steps} ({time.time()-t0:4.1f}s) loss={loss.item():.3f}", flush=True)

    pol.eval()
    torch.save(dict(cfg=dict(n_actions=len(ww.vocab), d=args.d, layers=args.layers, offsets=OFFSETS), model=pol.state_dict()), args.out)
    print(f"[NicheTrickPolicy] Saved -> {args.out} ({time.time()-t0:.1f}s)\n", flush=True)

    # IMMEDIATELY re-benchmark on the EXACT SAME 36 strictly held-out `full-70star-U.m64` blindspot windows!
    cvae, _ = WRC.load_chunk_cvae(os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"), dev)
    tas_held = os.path.join(E.V2, "ref/tas/full-70star-U.m64")
    wins, pads, I_all, F_all = mine_tricks_from_tas(ww.pool, tas_held, max_frames=80_000, max_per_cat=5)

    by_cat = collections.defaultdict(lambda: dict(n=0, niche_pass=0, cvae_pass=0, union_pass=0))
    t_ev = time.time()
    print(f"=== EVALUATING NicheTrickPolicy (1-frame closed-loop) vs WRChunkCVAE ON 36 HELD-OUT 70-STAR BLINDSPOTS ===", flush=True)
    for w in wins:
        # Test NicheTrickPolicy directly!
        f_s, f_e = w["f_start"], w["f_end"]
        H_win = f_e - f_s
        ref_pos = np.stack([F_all[f_s:f_e + 1, CF_PX], F_all[f_s:f_e + 1, CF_PY], F_all[f_s:f_e + 1, CF_PZ]], -1)
        tgt_pos = ref_pos[-1]
        req_stars, req_save, req_lv = int(I_all[f_e, CI_STARS]), int(I_all[f_e, CI_SAVE]), int(I_all[f_e, CI_LEVEL])
        need_star = req_stars > int(I_all[f_s, CI_STARS])
        need_save = (req_save & (~int(I_all[f_s, CI_SAVE]))) != 0

        h0 = ww.pool.replay(0, pads[:f_s + 1])
        node = dict(handle=h0, I_row=I_all[f_s], F_row=F_all[f_s], pads=pads[max(0, f_s - 1):f_s + 1])
        n_pass, n_reason, n_best = False, "", float(np.linalg.norm(ref_pos[0] - tgt_pos))
        for it in range(5):
            _, Is, Fs = rollout_niche_closed(
                ww, pol, node, ref_pos, K=24, H=H_win + 8,
                temp_btn=float(ww.rng.choice([0.45, 0.70, 0.95])), temp_dir=float(ww.rng.choice([0.50, 0.75, 1.0])),
            )
            pos_all = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
            dists = np.linalg.norm(pos_all - tgt_pos[None, None, :], axis=-1)
            n_best = min(n_best, float(dists.min()))
            if need_star:
                if ((Is[:, :, CI_STARS] >= req_stars) & ((Is[:, :, CI_SAVE] & req_save) == req_save)).any():
                    n_pass, n_reason = True, "STAR_GRABBED"; break
            elif need_save:
                if ((Is[:, :, CI_SAVE] & req_save) == req_save).any():
                    n_pass, n_reason = True, "MILESTONE_HIT"; break
            else:
                if ((dists < 260.0) & ((Is[:, :, CI_SAVE] & req_save) == req_save) & (Is[:, :, CI_LEVEL] == req_lv)).any():
                    n_pass, n_reason = True, f"REACHED({n_best:.0f}u)"; break
        ww.pool.free([h0])

        rc = test_window(ww, cvae, pads, I_all, F_all, w, mode="cvae", K=24, iters=6)
        u_ok = n_pass or rc["passed"]
        d_c = by_cat[w["cat"]]
        d_c["n"] += 1; d_c["niche_pass"] += int(n_pass); d_c["cvae_pass"] += int(rc["passed"]); d_c["union_pass"] += int(u_ok)
        ns = f"PASS({n_reason})" if n_pass else f"FAIL(d={n_best:.0f}u)"
        cs = f"PASS({rc['reason']})" if rc["passed"] else f"FAIL(d={rc['best_dist']:.0f}u)"
        print(f"  [{w['cat']:22s}] {w['desc']:36s} | Niche1f: {ns:19s} | CVAE: {cs:19s}", flush=True)

    print(f"\n=== AFTER NicheTrickPolicy: 36 HELD-OUT 70-STAR BLINDSPOTS ({time.time()-t_ev:.1f}s) ===")
    print(f"{'Trick Category':24s} {'N':>3s} {'Niche1f':>12s} {'WRChunkCVAE':>12s} {'Combined(U)':>13s}")
    tn = tni = tc = tu = 0
    for cat in sorted(by_cat.keys()):
        d_c = by_cat[cat]
        tn += d_c["n"]; tni += d_c["niche_pass"]; tc += d_c["cvae_pass"]; tu += d_c["union_pass"]
        print(
            f"{cat:24s} {d_c['n']:3d} {d_c['niche_pass']:4d}/{d_c['n']:<2d} ({100*d_c['niche_pass']/d_c['n']:4.0f}%) "
            f"{d_c['cvae_pass']:4d}/{d_c['n']:<2d} ({100*d_c['cvae_pass']/d_c['n']:4.0f}%) "
            f"{d_c['union_pass']:4d}/{d_c['n']:<2d} ({100*d_c['union_pass']/d_c['n']:4.0f}%)"
        )
    print(f"{'TOTAL':24s} {tn:3d} {tni:4d}/{tn:<2d} ({100*tni/max(1,tn):4.0f}%) {tc:4d}/{tn:<2d} ({100*tc/max(1,tn):4.0f}%) {tu:4d}/{tn:<2d} ({100*tu/max(1,tn):4.0f}%)")

    with mlf.start_run("taswm-blindspots", "niche_trick_policy_vs_cvae_36held", vars(args)):
        mlf.log_metrics(dict(
            niche_pass_rate=tni / max(1, tn),
            cvae_pass_rate=tc / max(1, tn),
            combined_pass_rate=tu / max(1, tn),
        ))
        for cat, d_c in by_cat.items():
            mlf.log_metrics({f"{cat}_niche": d_c["niche_pass"] / d_c["n"], f"{cat}_combined": d_c["union_pass"] / d_c["n"]})


if __name__ == "__main__":
    main()
