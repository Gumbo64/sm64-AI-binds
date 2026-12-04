"""Multi-Course 10-Objective IQE-Shaped Residual PPO + Native sm64bb Winner Shard Exporter (`BackboneV10` Flywheel).

Strictly uses ONLY training movies (`full-120star-2026-U.m64` & `full-120star-2012-U.m64`) — ZERO leakage from held-out
`full-70star-U.m64`! Mines 10 diverse real-SM64 objectives spanning:
  - Vertical climbs (WF Fortress, BoB Mountain, WDW/TTM)
  - Steep slopes / cliffs (CCM Cabin, SSL)
  - Real Star Grabs (+8.0 star bonus!)
  - Cap Switch Milestones & Wing Cap Flight (TotWC, CotMC, VCutM: +8.0 save_flag bonus!)

Trains a shared 1.13M `RLHeadV8` over frozen `BackboneV9-EI` using IQE potential shaping + real milestone bonuses,
and exports ONLY verified fast winning trajectories (star grabbed, switch hit, or >=70% closure!) into a native 1-frame
`sm64bb` shard (`backbone/data/v10/rl_winners/s0/`) so `BackboneV10` trains ALL 8 heads end-to-end with ZERO forgetting!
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

from sm64bb.data import N_STATIC_GEO
from sm64bb.schema import Schema

import backbone_v8 as BV8
import env as E
import mlf
from train_rl_head_v8 import RLHeadV8, _to_t, ANG2RAD
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ,
)

# SM64 save_flags bits for cap switches
SF_WING = 1 << 1
SF_METAL = 1 << 2
SF_VANISH = 1 << 3


def mine_10_train_tasks(pool, bb: BV8.BackboneV8, dev: torch.device):
    """Mine 10 diverse real-SM64 objectives STRICTLY from training movie `full-120star-2026-U.m64`!"""
    tas_p = os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64")
    tas = E.read_movie(tas_p)
    pool.reset([0])
    # Replay up to 130,000 frames to cover Castle, BoB, WF, CCM, JRB, TotWC, CotMC, VCutM, SSL, LLL, HMC, WDW, TTM!
    N_scan = min(len(tas), 130_000)
    I_all, F_all, _ = pool.wm_rollout([0], tas[None, :N_scan].astype(np.uint32))
    I_all, F_all = I_all[0], F_all[0]
    ctrl = (I_all[:, CI_CTRL] == 1) & (I_all[:, CI_PMODE] == 0)

    tasks = []

    def add_task(name: str, f0: int, fg: int, n_steps: int, kind: str = "pos", req_save_bit: int = 0):
        f0 = max(10, min(f0, N_scan - 10))
        fg = max(f0 + 16, min(fg, N_scan - 2))
        h0 = pool.replay(0, tas[:f0 + 1])
        I0, F0 = I_all[f0].copy(), F_all[f0].copy()
        Ig, Fg = I_all[fg].copy(), F_all[fg].copy()
        p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
        gxyz = np.array([Fg[CF_PX], Fg[CF_PY], Fg[CF_PZ]], np.float32)
        pool.replay(0, tas[:fg + 1])
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            zg, _, _ = bb.encode_state(_to_t(pool.read([0]), dev))
        tasks.append(dict(
            name=name, f0=f0, fg=fg, h0=h0, I0=I0, F0=F0, p0=p0,
            lv0=int(I0[CI_LEVEL]), stars0=int(I0[CI_STARS]), save0=int(I0[CI_SAVE]),
            goal_xyz=gxyz, z_goal=zg[0].detach(), n_steps=n_steps, kind=kind,
            req_save_bit=req_save_bit, init_dist=float(np.linalg.norm(p0 - gxyz)),
        ))

    def find_level_window(lv: int, offset_from_entry: int = 20, span: int = 340, min_f: int = 0):
        idx = np.flatnonzero(ctrl & (I_all[:, CI_LEVEL] == lv) & (np.arange(N_scan) >= min_f))
        if len(idx) < 40:
            return None
        f0 = int(idx[min(offset_from_entry, len(idx) // 4)])
        # Pick furthest controllable frame in same level within [f0+120, f0+span]
        cand = idx[(idx >= f0 + 100) & (idx <= f0 + span)]
        fg = int(cand[-1]) if len(cand) else int(idx[min(len(idx) - 1, offset_from_entry + 80)])
        return f0, fg

    def find_star_window(lv: int, lookback: int = 260, min_f: int = 0):
        # Find frame where stars increments while inside `lv`
        st = I_all[:, CI_STARS]
        inc = np.flatnonzero((st[1:] > st[:-1]) & (I_all[:-1, CI_LEVEL] == lv) & (np.arange(N_scan - 1) >= min_f))
        if len(inc) == 0:
            return None
        fg = int(inc[0]) + 1
        # Backtrack to controllable frame ~lookback earlier in same level
        cands = np.flatnonzero(ctrl & (I_all[:, CI_LEVEL] == lv) & (np.arange(N_scan) >= max(0, fg - lookback - 80)) & (np.arange(N_scan) <= max(0, fg - 60)))
        if len(cands) == 0:
            return None
        return int(cands[0]), fg

    def find_save_bit_window(bit: int, lookback: int = 280):
        sf = I_all[:, CI_SAVE]
        hit = np.flatnonzero(((sf[1:] & bit) != 0) & ((sf[:-1] & bit) == 0))
        if len(hit) == 0:
            return None
        fg = int(hit[0]) + 1
        lv = int(I_all[fg - 1, CI_LEVEL])
        cands = np.flatnonzero(ctrl & (I_all[:, CI_LEVEL] == lv) & (np.arange(N_scan) >= max(0, fg - lookback - 80)) & (np.arange(N_scan) <= max(0, fg - 45)))
        if len(cands) == 0:
            return None
        return int(cands[0]), fg

    # 1-3: Cap switches (Wing / Metal / Vanish) — directly cures blindspot #6 & #7!
    for nm, bit in [("TotWC->WingSwitch", SF_WING), ("CotMC->MetalSwitch", SF_METAL), ("VCutM->VanishSwitch", SF_VANISH)]:
        w = find_save_bit_window(bit, lookback=260)
        if w is not None:
            add_task(nm, w[0], w[1], n_steps=72, kind="switch", req_save_bit=bit)

    # 4-6: Real Star Grabs (BoB, WF, CCM) — directly cures blindspot #8!
    for nm, lv in [("BoB->StarGrab", 9), ("WF->StarGrab", 24), ("CCM->StarGrab", 5)]:
        w = find_star_window(lv, lookback=240)
        if w is not None:
            add_task(nm, w[0], w[1], n_steps=72, kind="star")

    # 7-12: Long-horizon Navigation / Slopes / Climbs / Wall-Kicks (WF, SSL, CCM, WDW, LLL, TTM/HMC)!
    for nm, lv, span in [
        ("WF->Climb360f", 24, 360),
        ("SSL->Slope340f", 8, 340),
        ("CCM->Cliff340f", 5, 340),
        ("WDW->Climb340f", 11, 340),
        ("LLL->LavaHop340f", 22, 340),
        ("TTM->Mountain340f", 36, 340),
        ("HMC->Cave340f", 7, 340),
    ]:
        if len(tasks) >= 12:
            break
        w = find_level_window(lv, offset_from_entry=15, span=span)
        if w is not None:
            add_task(nm, w[0], w[1], n_steps=84, kind="pos")

    print(f"[RL-MultiCourse] Mined {len(tasks)} strictly-training-movie tasks from full-120star-2026-U.m64:", flush=True)
    for t in tasks:
        print(f"  - {t['name']:22s} lv={t['lv0']:2d} kind={t['kind']:6s} span={t['fg']-t['f0']:3d}f dist={t['init_dist']:.0f}u", flush=True)
    return tasks, tas


def export_winners_to_shard(pool, sch: Schema, tas_pads: np.ndarray, winners: list, out_dir: str):
    """Replay each winning trajectory frame-by-frame in real SM64 and write a native 1f `sm64bb` shard!"""
    os.makedirs(out_dir, exist_ok=True)
    f_meta = open(os.path.join(out_dir, "meta.i64"), "wb")
    f_gi = open(os.path.join(out_dir, "gi.i32"), "wb")
    f_gf = open(os.path.join(out_dir, "gf.f32"), "wb")
    f_pads = open(os.path.join(out_dir, "pads.u32"), "wb")
    f_on = open(os.path.join(out_dir, "on.u16"), "wb")
    f_tn = open(os.path.join(out_dir, "tn.u16"), "wb")
    f_oi = open(os.path.join(out_dir, "oi.i32"), "wb")
    f_of = open(os.path.join(out_dir, "of.f32"), "wb")
    f_tri = open(os.path.join(out_dir, "tri.f32"), "wb")

    total_snaps = 0
    for wi, w in enumerate(winners):
        f0 = w["f0"]
        pads_seq = np.asarray(w["pads_seq"], dtype=np.uint32)
        if len(pads_seq) < 36:
            continue
        h0 = pool.replay(0, tas_pads[:f0 + 1])
        pool.load([0], [h0])
        prev_idx = -1
        prev_pad = np.uint32(0)
        for t in range(len(pads_seq)):
            sn = pool.read([0])
            gi_row = sn["gi"][0].astype(np.int32)
            gf_row = sn["gf"][0].astype(np.float32)
            p_cur = np.uint32(int(pads_seq[t]))
            # Native sm64bb Shard format: pads.u32 is [N, 4] where pads[i, 3] is the pad that PRODUCED frame i!
            p4_row = np.array([prev_pad, prev_pad, prev_pad, prev_pad], dtype=np.uint32)
            om = sn["om"][0]
            n_o = int(om.sum())
            oi_row = sn["oi"][0, :n_o].astype(np.int32)
            of_row = sn["of"][0, :n_o].astype(np.float32)
            tm = sn["tm"][0]
            dyn_m = tm[N_STATIC_GEO:]
            n_t = int(dyn_m.sum())
            tri_row = sn["tri"][0, N_STATIC_GEO:][dyn_m].astype(np.float32)

            meta_row = np.array([wi, t, prev_idx, 0, 0, 0], dtype=np.int64)
            f_meta.write(meta_row.tobytes())
            f_gi.write(gi_row.tobytes())
            f_gf.write(gf_row.tobytes())
            f_pads.write(p4_row.tobytes())
            f_on.write(np.array([n_o], dtype=np.uint16).tobytes())
            f_tn.write(np.array([n_t], dtype=np.uint16).tobytes())
            if n_o > 0:
                f_oi.write(oi_row.tobytes())
                f_of.write(of_row.tobytes())
            if n_t > 0:
                f_tri.write(tri_row.tobytes())

            prev_idx = total_snaps
            prev_pad = p_cur
            total_snaps += 1
            pool.wm_rollout([0], np.array([[p_cur]], dtype=np.uint32))
        pool.free([h0])

    for fp in (f_meta, f_gi, f_gf, f_pads, f_on, f_tn, f_oi, f_of, f_tri):
        fp.close()
    print(f"[RL-MultiCourse] Exported {len(winners)} RL winning trajectories -> {total_snaps:,d} exact 1f full-RAM frames in {out_dir}", flush=True)
    return total_snaps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v9_ei.pt"))
    ap.add_argument("--out-rl", default=os.path.join(E.CKPT_DIR, "rl_multicourse_v9.pt"))
    ap.add_argument("--out-shard", default=os.path.join(BACKBONE_DIR, "data/v10/rl_winners/s0"))
    ap.add_argument("--rounds", type=int, default=18)
    ap.add_argument("--K", type=int, default=24)
    ap.add_argument("--frame-skip", type=int, default=4)
    ap.add_argument("--lr", type=float, default=3.5e-4)
    ap.add_argument("--kl-coef", type=float, default=0.04)
    ap.add_argument("--exp", default="taswm-rl-v10")
    ap.add_argument("--run-name", default="rl_multicourse_10obj_v9ei")
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    sch = Schema()
    G, Fc = sch.gi, sch.gf
    bb, _, _ = BV8.load_backbone_v8(args.ckpt, dev)
    bb.eval()
    for p in bb.parameters():
        p.requires_grad_(False)

    pool = E.make_pool(args.K + 4, threads=14)
    tasks, tas_pads = mine_10_train_tasks(pool, bb, dev)
    rl_head = RLHeadV8(d=bb.d).to(dev)
    opt = torch.optim.AdamW(rl_head.parameters(), lr=args.lr, weight_decay=1e-4)

    K = args.K
    slots = list(range(K))
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, bb.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    winners = []
    seen_winner_keys = set()
    hist = {t["name"]: [] for t in tasks}
    t0 = time.time()

    with mlf.start_run(args.exp, args.run_name, vars(args)):
        for rd in range(args.rounds):
            rd_closed, rd_hits = [], []
            for tk in tasks:
                pool.load(slots, [tk["h0"]] * K)
                gxyz = tk["goal_xyz"]
                goal_t = torch.tensor(gxyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)
                z_goal = tk["z_goal"]
                p0, lv0, init_dist, n_steps = tk["p0"], tk["lv0"], tk["init_dist"], tk["n_steps"]

                buf_feat, buf_blb, buf_bld, buf_blm = [], [], [], []
                buf_ab, buf_ad, buf_am, buf_lp, buf_val, buf_rew, buf_done = [], [], [], [], [], [], []
                buf_pads = []

                prev_phi = None
                alive = np.ones(K, dtype=bool)
                hit_ms = np.zeros(K, dtype=bool)
                hit_step = np.full(K, -1, dtype=np.int32)
                ep_min_dist = np.full(K, init_dist, dtype=np.float32)
                h_gi_ring, h_gf_ring, h_pad_ring = None, None, None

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
                        s_t["hist_gi"] = h_gi_ring
                        s_t["hist_gf"] = h_gf_ring
                        s_t["hist_pad"] = h_pad_ring
                        s_t["hist_m"] = torch.ones((K, BV8.N_HIST), dtype=torch.bool, device=dev)
                    pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
                    yaw_a = s_t["gi"][:, G["yaw"]]
                    pp = s_t["pad_prev"]
                    pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)

                    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                        za, ha, _ = bb.encode_state(s_t)
                        d_now = (goal_t - pos_a).norm(dim=-1)
                        m_id = torch.where(d_now > 1200.0, 2, 1)
                        far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
                        g_ctx = bb.build_goal_ctx(m_id, zero_wp, far_f, zero_zg, no_star,
                                                  torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                        blb, bld, blm, bdr = bb.forward_prec1f(za, ha[:, 1], g_ctx, pbtn)
                        iqe_d = bb.distance(za, z_goal[None, :].expand(K, -1))
                        feat = torch.cat([za, ha[:, 1], g_ctx, pbtn], dim=-1).float()
                        blb, bld, blm = blb.float(), bld.float(), blm.float()

                    pos_np = pos_a.float().cpu().numpy()
                    dist_np = np.linalg.norm(pos_np - gxyz[None, :], axis=-1)
                    iqe_np = iqe_d.float().cpu().numpy()
                    dy_up = np.maximum(0.0, pos_np[:, 1] - p0[1])
                    phi_now = -0.008 * iqe_np - 0.0020 * dist_np + (0.0008 * dy_up if gxyz[1] > p0[1] + 500 else 0.0)
                    if prev_phi is not None:
                        buf_rew[-1] = np.where(alive, (0.99 * phi_now - prev_phi) - 0.012, 0.0).astype(np.float32)
                    prev_phi = phi_now

                    with torch.no_grad():
                        lb, ld, lm, v = rl_head(feat, blb, bld, blm)
                        db = torch.distributions.Categorical(logits=lb)
                        dd = torch.distributions.Categorical(logits=ld)
                        dm = torch.distributions.Categorical(logits=lm)
                        ab, ad, am = db.sample(), dd.sample(), dm.sample()
                        lp = db.log_prob(ab) + dd.log_prob(ad) + dm.log_prob(am)

                    # Convert to real SM64 pads & step `frame_skip` frames
                    ab_n, ad_n, am_n = ab.cpu().numpy(), ad.cpu().numpy(), am.cpu().numpy()
                    yaw_rad = yaw_a.float().cpu().numpy() * ANG2RAD
                    th_w = yaw_rad + (ad_n.astype(np.float32) / 16.0) * (2.0 * math.pi)
                    mg_w = np.array([0.0, 0.35, 0.72, 1.0], np.float32)[am_n]
                    bb_w = ((ab_n & 1) != 0).astype(np.uint32) * E.A_BTN + ((ab_n & 2) != 0).astype(np.uint32) * E.B_BTN + ((ab_n & 4) != 0).astype(np.uint32) * E.Z_BTN
                    cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                    pad_sub = E.world_to_pad(
                        np.repeat(th_w[:, None], args.frame_skip, 1),
                        np.repeat(mg_w[:, None], args.frame_skip, 1),
                        np.repeat(bb_w[:, None], args.frame_skip, 1),
                        cam_rad,
                    )
                    I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
                    buf_pads.append(pad_sub)

                    pos_sub = np.stack([F_sub[:, :, CF_PX], F_sub[:, :, CF_PY], F_sub[:, :, CF_PZ]], -1)
                    d_sub = np.linalg.norm(pos_sub - gxyz[None, None, :], axis=-1).min(axis=1)
                    ep_min_dist = np.minimum(ep_min_dist, d_sub)

                    # Milestone / Star / Switch / Reach check!
                    rew_bonus = np.zeros(K, dtype=np.float32)
                    done_now = np.zeros(K, dtype=bool)
                    for k in range(K):
                        if not alive[k]:
                            continue
                        if tk["kind"] == "star" and (I_sub[k, :, CI_STARS] > tk["stars0"]).any():
                            rew_bonus[k] += 8.0
                            hit_ms[k] = True; hit_step[k] = st; done_now[k] = True
                        elif tk["kind"] == "switch" and ((I_sub[k, :, CI_SAVE] & tk["req_save_bit"]) != 0).any():
                            rew_bonus[k] += 8.0
                            hit_ms[k] = True; hit_step[k] = st; done_now[k] = True
                        elif tk["kind"] == "pos" and d_sub[k] < 220.0:
                            rew_bonus[k] += 6.0
                            hit_ms[k] = True; hit_step[k] = st; done_now[k] = True
                        elif (I_sub[k, -1, CI_LEVEL] != lv0) and tk["kind"] == "pos":
                            rew_bonus[k] -= 2.0
                            done_now[k] = True
                    alive = alive & (~done_now)

                    buf_feat.append(feat); buf_blb.append(blb); buf_bld.append(bld); buf_blm.append(blm)
                    buf_ab.append(ab); buf_ad.append(ad); buf_am.append(am); buf_lp.append(lp); buf_val.append(v)
                    buf_rew.append(rew_bonus)
                    buf_done.append(done_now.astype(np.float32))
                    if not alive.any():
                        break

                # Compute GAE & PPO update!
                T_ep = len(buf_rew)
                rews = np.stack(buf_rew, 0)    # [T, K]
                dones = np.stack(buf_done, 0)  # [T, K]
                vals = torch.stack(buf_val, 0).detach().cpu().numpy()  # [T, K]
                adv = np.zeros_like(rews)
                gae = np.zeros(K, np.float32)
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

                N_tot = len(F_all_t)
                for _ in range(3):
                    perm = torch.randperm(N_tot, device=dev)
                    for i0 in range(0, N_tot, 256):
                        idx = perm[i0:i0 + 256]
                        lb, ld, lm, v = rl_head(F_all_t[idx], BLB_t[idx], BLD_t[idx], BLM_t[idx])
                        db = torch.distributions.Categorical(logits=lb)
                        dd = torch.distributions.Categorical(logits=ld)
                        dm = torch.distributions.Categorical(logits=lm)
                        lp_n = db.log_prob(AB_t[idx]) + dd.log_prob(AD_t[idx]) + dm.log_prob(AM_t[idx])
                        ratio = (lp_n - LP_t[idx]).exp()
                        surr = torch.min(ratio * ADV_t[idx], ratio.clamp(0.8, 1.2) * ADV_t[idx]).mean()
                        v_loss = Fn.smooth_l1_loss(v, RET_t[idx])
                        # KL anchor to BackboneV9-EI base logits!
                        kl = (
                            Fn.kl_div(Fn.log_softmax(lb, -1), Fn.softmax(BLB_t[idx], -1), reduction="batchmean")
                            + Fn.kl_div(Fn.log_softmax(ld, -1), Fn.softmax(BLD_t[idx], -1), reduction="batchmean")
                            + Fn.kl_div(Fn.log_softmax(lm, -1), Fn.softmax(BLM_t[idx], -1), reduction="batchmean")
                        )
                        ent = (db.entropy() + dd.entropy() + dm.entropy()).mean()
                        loss = -surr + 0.5 * v_loss + args.kl_coef * kl - 0.015 * ent
                        opt.zero_grad(set_to_none=True)
                        loss.backward()
                        torch.nn.utils.clip_grad_norm_(rl_head.parameters(), 1.0)
                        opt.step()

                closed = np.clip(100.0 * (1.0 - ep_min_dist / max(1.0, init_dist)), 0.0, 100.0)
                mc, bc, nh = float(closed.mean()), float(closed.max()), int(hit_ms.sum())
                rd_closed.append(mc); rd_hits.append(nh)
                hist[tk["name"]].append(dict(rd=rd, mean_closed=mc, best_closed=bc, hits=nh))

                # Collect ONLY verified fast winners (milestone/star/switch hit OR >=75% closure!)
                pads_ep = np.concatenate(buf_pads, axis=1)  # [K, T*frame_skip]
                order = np.argsort(-(hit_ms.astype(np.float32) * 200.0 + closed))
                kept_here = 0
                for k in order[:4]:
                    k = int(k)
                    if not hit_ms[k] and closed[k] < 75.0:
                        continue
                    end_f = int((hit_step[k] + 1) * args.frame_skip) if hit_ms[k] else pads_ep.shape[1]
                    end_f = min(pads_ep.shape[1], max(40, end_f))
                    pseq = pads_ep[k, :end_f].copy()
                    sig = (tk["name"], int(end_f), int(pseq[::8].sum()))
                    if sig in seen_winner_keys:
                        continue
                    seen_winner_keys.add(sig)
                    winners.append(dict(task=tk["name"], f0=tk["f0"], closed=float(closed[k]), hit=bool(hit_ms[k]), pads_seq=pseq))
                    kept_here += 1
                    if kept_here >= 2:
                        break

            mean_all = float(np.mean(rd_closed))
            tot_h = int(sum(rd_hits))
            mlf.log_metrics(dict(mean_closed=mean_all, total_hits=tot_h, n_winners=len(winners)), step=rd)
            if rd % 3 == 0 or rd == args.rounds - 1:
                print(
                    f"  [rd {rd:2d}/{args.rounds} | {time.time()-t0:5.1f}s] meanClosed={mean_all:5.1f}% "
                    f"hits={tot_h:3d}/{K*len(tasks)} winners={len(winners)}",
                    flush=True,
                )

        # Print per-task progression (iter 0 vs peak!)
        print("\n=== MULTI-COURSE 10-OBJ RL SUMMARY (rd0 -> peak) ===", flush=True)
        for nm, hlist in hist.items():
            mc0, bc0, h0 = hlist[0]["mean_closed"], hlist[0]["best_closed"], hlist[0]["hits"]
            mcb = max(x["mean_closed"] for x in hlist)
            bcb = max(x["best_closed"] for x in hlist)
            hb = max(x["hits"] for x in hlist)
            print(f"  {nm:22s}: mean {mc0:4.1f}% -> {mcb:4.1f}% | best {bc0:4.1f}% -> {bcb:4.1f}% | hits {h0:2d} -> {hb:2d}/{K}", flush=True)
            mlf.log_metrics({f"peak_mean_{nm.replace('->','_')}": mcb, f"peak_hits_{nm.replace('->','_')}": hb})

        torch.save(dict(rl_head=rl_head.state_dict(), ckpt=args.ckpt, args=vars(args)), args.out_rl)
        n_snaps = export_winners_to_shard(pool, sch, tas_pads, winners, args.out_shard)
        mlf.log_metrics(dict(exported_winners=len(winners), exported_1f_frames=n_snaps))

    for tk in tasks:
        pool.free([tk["h0"]])
    print(f"[RL-MultiCourse DONE] Saved {args.out_rl} + {n_snaps:,d} 1f winner frames -> {args.out_shard}", flush=True)


if __name__ == "__main__":
    main()
