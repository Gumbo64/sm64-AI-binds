"""BackboneV9 Mega-Data Trainer: Scales BackboneV8.1 from 1.18M -> ~4.8M+ Full-RAM Samples!

Ingests EVERY full-RAM data source on disk (64 live objects + 128 tris + 32-draw exogenous RNG_STREAM):
  1. Human WR TASes (1-frame exact): `tas120` (2026), `tas_2012`, `tas_rikku` (~442k frames)
  2. Autonomous 120-star `obrrt2` routes (1-frame exact): `run_t1` (726k), `run_fast120_v3` (10k)
  3. ALL `obrrt` v1/v2 branching search trees (4f-strided with exact 4-pad hops -> exact 16f chunks + 64f dynamics + 600f goals!):
       `tree14` (830k), `v7/q15-pw1-s1` + `q8-g995-s1` (140k), `mdl-off-s4/s5`, `mdl-start100-s4/s5/s6`,
       `pf-mgel-lg-pf-s3`, `pol-lgpf-pol-s1/s2/s3` (holding out `pf-mgel-lg-pf-s1` & `full-70star-U.m64`!)
  4. Brand-new Real-SM64 HER Self-Play (`v9/her_selfplay`: ~1.03M off-road exploration frames across ALL 25+ levels!)

Warm-starts directly from our EI-distilled `ckpt/backbone_v8_ei.pt` (`30.79M`, 8 heads) and trains on the full
~4.8M corpus with 6 CPU worker processes keeping RTX 4080 saturated!
"""
import argparse
import glob
import math
import os
import sys
import time
import numpy as np
import torch
from torch.utils.data import DataLoader, IterableDataset

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.data import N_GEO, N_STATIC_GEO, GOAL_GEO, Shard
from sm64bb.model import KS, N_EVENTS
from sm64bb.schema import Schema

import backbone_v8 as BV8
import env as E
import mlf
from wr_chunk_cvae import H_CHUNK, MAG_VALS, N_DIR

ANG2RAD = 2.0 * math.pi / 65536.0
STEP_ANG = 2.0 * math.pi / N_DIR
M_VALS = MAG_VALS.numpy()


def decode_pads_to_chunk_targets(pads16: np.ndarray, cam_per_hop: np.ndarray, yaw0: float):
    """Decode 16 consecutive uint32 pads into camera-invariant `(tb[16], td[16], tm[16], tr[16])` relative to `yaw0`."""
    # cam_per_hop: [4] camera yaw (rad) at t=0,4,8,12 -> repeat 4x to [16]
    cam16 = np.repeat(cam_per_hop, 4)
    _, sx_r, sy_r = E.unpack_pads(pads16)
    sx_f, sy_f = sx_r.astype(np.float32), sy_r.astype(np.float32)
    xp = np.where(sx_f >= 8.0, sx_f - 6.0, np.where(sx_f <= -8.0, sx_f + 6.0, 0.0))
    yp = np.where(sy_f >= 8.0, sy_f - 6.0, np.where(sy_f <= -8.0, sy_f + 6.0, 0.0))
    r = np.hypot(xp, yp)
    mag = np.clip((r / 64.0) ** 2, 0.0, 1.0)
    th_w = np.arctan2(xp, -yp) + cam16
    rel_pos = ((th_w - yaw0 + math.pi) % (2.0 * math.pi) - math.pi) % (2.0 * math.pi)
    td = np.round(rel_pos / STEP_ANG).astype(np.int64) % N_DIR
    tr = ((rel_pos - td * STEP_ANG + math.pi) % (2.0 * math.pi) - math.pi).astype(np.float32)
    tb = (
        ((pads16 >> 16) & E.A_BTN != 0).astype(np.int64)
        + 2 * ((pads16 >> 16) & E.B_BTN != 0).astype(np.int64)
        + 4 * ((pads16 >> 16) & E.Z_BTN != 0).astype(np.int64)
    )
    tm = np.abs(mag[:, None] - M_VALS[None, :]).argmin(axis=-1).astype(np.int64)
    return tb, td, tm, tr


class Strided4fCorpus:
    """Fast memory-mapped corpus over 4-frame-strided RRT tree shards & HER self-play shards (millions of samples!)."""

    def __init__(self, dir_specs: list, sch: Schema, shared_zones: dict, include_hist: bool = False):
        """dir_specs: list of (dir_path, weight)."""
        self.sch = sch
        self.zones = shared_zones
        self.include_hist = include_hist
        self.recs = []
        self.weights = []
        G, Fc = sch.gi, sch.gf

        for dpath, w in dir_specs:
            s_dirs = sorted(glob.glob(os.path.join(dpath, "s*")), key=lambda p: int(os.path.basename(p)[1:]) if os.path.basename(p)[1:].isdigit() else 0)
            if not s_dirs:
                continue
            for zf in glob.glob(os.path.join(dpath, "zones", "*.f32")):
                lv, ar = map(int, os.path.basename(zf)[:-4].split("_"))
                t = np.fromfile(zf, np.float32).reshape(-1, sch.n_tri)
                if len(t) > len(self.zones.get((lv, ar), ())):
                    self.zones[(lv, ar)] = t
            for sd in s_dirs:
                if not os.path.exists(os.path.join(sd, "meta.i64")):
                    continue
                sh = Shard(sd, sch)
                N = sh.n
                if N < 100:
                    continue
                # Build fast forward pointer `nxt[i]` (4 frames later along same branch) + chain length `clen[i]`!
                prev = sh.meta[:, 2]
                nxt = np.full(N, -1, dtype=np.int32)
                ok = (prev >= 0) & (prev < N)
                # Note: in branching trees, multiple children can share a prev -> last write wins for linear chain; good & fast!
                nxt[prev[ok]] = np.flatnonzero(ok).astype(np.int32)
                # Require at least 4 hops (16 frames!) forward for clean 16f CVAE chunk supervision
                h1 = nxt
                h2 = np.where(h1 >= 0, nxt[np.maximum(h1, 0)], -1)
                h3 = np.where(h2 >= 0, nxt[np.maximum(h2, 0)], -1)
                h4 = np.where(h3 >= 0, nxt[np.maximum(h3, 0)], -1)
                gi = sh.gi
                ctrl = (gi[:, G["controllable"]] == 1) & (gi[:, G["play_mode"]] == 0) & (gi[:, G["level"]] > 2)
                valid = np.flatnonzero(ctrl & (h4 >= 0))
                if len(valid) < 50:
                    continue
                pos = np.stack([sh.gf[:, Fc["pos_x"]], sh.gf[:, Fc["pos_y"]], sh.gf[:, Fc["pos_z"]]], -1)
                za_code = (gi[:, G["level"]].astype(np.int32) << 4) | gi[:, G["area"]].astype(np.int32)
                self.recs.append(dict(
                    name=f"{os.path.basename(dpath)}/{os.path.basename(sd)}",
                    sh=sh, nxt=nxt, pos=pos, za_code=za_code, valid=valid,
                    events=sh.meta[:, 3].astype(np.int64),
                ))
                self.weights.append(w * len(valid))

        tot_s = sum(r["sh"].n for r in self.recs)
        tot_v = sum(len(r["valid"]) for r in self.recs)
        self.weights = np.array(self.weights, dtype=np.float64)
        self.weights /= self.weights.sum()
        self.zone_cent = {k: (t[:, 0:3] + t[:, 3:6] + t[:, 6:9]) / 3.0 for k, t in self.zones.items()}
        print(f"  [Strided4fCorpus] Loaded {len(self.recs)} shards: {tot_s:,d} full-RAM samples ({tot_v:,d} valid 16f-chunk anchors!)", flush=True)

    def read_states(self, rec: dict, idx: np.ndarray, goal_pos: np.ndarray = None) -> dict:
        sh = rec["sh"]
        sch = self.sch
        B = len(idx)
        oi = np.zeros((B, sch.max_obj, sch.n_oi), np.int32)
        of = np.zeros((B, sch.max_obj, sch.n_of), np.float32)
        om = np.zeros((B, sch.max_obj), bool)
        tri = np.zeros((B, N_GEO, sch.n_tri), np.float32)
        tm = np.zeros((B, N_GEO), bool)
        G = sch.gi
        gi_b = sh.gi[idx]
        gf_b = sh.gf[idx]
        pos_b = rec["pos"][idx]
        for b, i in enumerate(idx):
            a_o, n_o = int(sh.ooff[i]), int(sh.on[i])
            if n_o > 0:
                oi[b, :n_o] = sh.oi[a_o:a_o + n_o]
                of[b, :n_o] = sh.of[a_o:a_o + n_o]
                om[b, :n_o] = True
            key = (int(gi_b[b, G["level"]]), int(gi_b[b, G["area"]]))
            t = self.zones.get(key)
            if t is not None and len(t):
                c = self.zone_cent[key]
                p = pos_b[b]
                d = np.linalg.norm(c - p, axis=1)
                chosen = []
                if goal_pos is not None and np.isfinite(goal_pos[b]).all():
                    seg = goal_pos[b] - p
                    L = float(np.linalg.norm(seg))
                    if L > 60.0:
                        u = seg / L
                        tpar = np.clip((c - p) @ u, 0.0, min(L, 3500.0))
                        ds = np.linalg.norm(c - p - tpar[:, None] * u, axis=1) + 0.1 * tpar
                        k = min(GOAL_GEO, len(t))
                        chosen = np.argpartition(ds, k - 1)[:k]
                        d = d.copy(); d[chosen] = np.inf
                rest = min(N_STATIC_GEO - len(chosen), len(t) - len(chosen))
                near = np.argpartition(d, rest - 1)[:rest] if rest > 0 else np.zeros(0, np.int64)
                sel = np.concatenate([np.asarray(chosen, np.int64), near])
                tri[b, :len(sel)] = t[sel]
                tm[b, :len(sel)] = True
            a_t, n_t = int(sh.toff[i]), int(sh.tn[i])
            if n_t > 0:
                n_t = min(n_t, N_GEO - N_STATIC_GEO)
                tri[b, N_STATIC_GEO:N_STATIC_GEO + n_t] = sh.tri[a_t:a_t + n_t]
                tm[b, N_STATIC_GEO:N_STATIC_GEO + n_t] = True
        out = dict(gi=gi_b, gf=gf_b, pad_prev=sh.pads[idx, 3].astype(np.int64), oi=oi, of=of, om=om, tri=tri, tm=tm)
        if self.include_hist:
            # Walk `prev` tree pointers backwards up to N_HIST=16 hops (exact branch-safe history!)
            NH = BV8.N_HIST
            prev_arr = sh.meta[:, 2]
            h_idx = np.zeros((B, NH), dtype=np.int64)
            h_m = np.zeros((B, NH), dtype=bool)
            cur = idx.astype(np.int64).copy()
            valid = np.ones(B, dtype=bool)
            for slot in range(NH - 1, -1, -1):
                h_idx[:, slot] = np.where(valid, cur, idx)
                h_m[:, slot] = valid
                nxt_p = np.where(valid, prev_arr[np.maximum(cur, 0)], -1)
                valid = valid & (nxt_p >= 0) & (nxt_p < sh.n)
                cur = np.where(valid, nxt_p, cur)
            out["hist_gi"] = sh.gi[h_idx]
            out["hist_gf"] = sh.gf[h_idx]
            out["hist_pad"] = sh.pads[h_idx, 3].astype(np.int64)
            out["hist_m"] = h_m
        return out

    def sample_batch(self, B: int, rng: np.random.Generator) -> dict:
        """Sample B multi-head 4f-strided off-policy/HER examples (up to 600f distant goals!)."""
        sch = self.sch
        Oi, Of, G = sch.oi, sch.of, sch.gi
        r_ids = rng.choice(len(self.recs), size=B, p=self.weights)

        sa_parts, sb_parts, sg_parts = [], [], []
        k_idx_all = np.zeros(B, np.int64)
        k_val_all = np.zeros(B, np.int64)
        pads64_all = np.zeros((B, 64), np.uint32)
        pmask64_all = np.zeros((B, 64), bool)
        ev_all = np.zeros((B, len(KS), N_EVENTS), np.float32)
        obj_d_all = np.zeros((B, sch.max_obj, 3), np.float32)
        obj_alive_all = np.zeros((B, sch.max_obj), np.float32)
        obj_dm_all = np.zeros((B, sch.max_obj), bool)

        dist_all = np.zeros(B, np.float32)
        star_id_all = np.full(B, BV8.NO_STAR_ID, np.int64)
        star_dt_all = np.zeros(B, np.float32)
        star_m_all = np.zeros(B, bool)
        mode_all = np.zeros(B, np.int64)
        wps_all = np.zeros((B, 4, 3), np.float32)
        far_goal_all = np.zeros((B, 3), np.float32)
        pbtn_all = np.zeros((B, 3), np.float32)
        tb_all = np.zeros((B, H_CHUNK), np.int64)
        td_all = np.zeros((B, H_CHUNK), np.int64)
        tm_all = np.zeros((B, H_CHUNK), np.int64)
        tr_all = np.zeros((B, H_CHUNK), np.float32)
        sub_h_idx_all = np.zeros(B, np.int64)
        sub_dp_all = np.zeros((B, 3), np.float32)
        sub_zone_all = np.zeros(B, np.float32)
        sub_m_all = np.zeros(B, bool)
        obj_ptr_tgt_all = np.full(B, -1, np.int64)
        reach_bud_all = np.zeros(B, np.float32)
        reach_lbl_all = np.zeros(B, np.float32)

        out_pos = 0
        for ri in np.unique(r_ids):
            cnt = int((r_ids == ri).sum())
            rec = self.recs[int(ri)]
            sh = rec["sh"]
            nxt = rec["nxt"]
            a_idx = rec["valid"][rng.integers(0, len(rec["valid"]), size=cnt)]

            # Walk forward along `nxt` up to 150 hops (600 frames!) per sample
            b_idx = np.empty(cnt, np.int64)
            g_idx = np.empty(cnt, np.int64)
            far_pos = np.empty((cnt, 3), np.float32)
            sl = slice(out_pos, out_pos + cnt)

            for j in range(cnt):
                ai = int(a_idx[j])
                # Walk forward up to 150 hops (600f)
                chain = [ai]
                cur = ai
                for _ in range(150):
                    nx = int(nxt[cur])
                    if nx < 0:
                        break
                    chain.append(nx)
                    cur = nx
                L_h = len(chain) - 1  # >= 4 guaranteed!

                # 1) k-step forward dynamics (4, 16, or 64f -> 1, 4, or 16 hops)
                avail_k = [ki for ki, kv in enumerate(KS) if (kv // 4) <= L_h]
                ki = avail_k[int(rng.integers(len(avail_k)))]
                kv = KS[ki]
                hops_k = kv // 4
                b_idx[j] = chain[hops_k]
                k_idx_all[out_pos + j] = ki
                k_val_all[out_pos + j] = kv
                for h_i in range(hops_k):
                    pads64_all[out_pos + j, h_i * 4:(h_i + 1) * 4] = sh.pads[chain[h_i + 1]]
                    pmask64_all[out_pos + j, h_i * 4:(h_i + 1) * 4] = True
                for hi, hk in enumerate(KS):
                    hh = min(L_h, hk // 4)
                    acc = 0
                    for h_i in range(1, hh + 1):
                        acc |= int(rec["events"][chain[h_i]])
                    for eb in range(N_EVENTS):
                        if (acc >> eb) & 1:
                            ev_all[out_pos + j, hi, eb] = 1.0

                # 2) Multi-horizon goal mode (heavily favoring long-horizon 48..600f wall-detour HER!)
                u = rng.random()
                if L_h >= 40 and u < 0.45:
                    m_j = 2  # FAR600 (160..600f)
                    gh = int(rng.integers(40, L_h + 1))
                elif L_h >= 12 and u < 0.75:
                    m_j = 1  # mid160 (48..160f)
                    gh = int(rng.integers(12, min(40, L_h) + 1))
                elif u < 0.88:
                    m_j = 3  # GOAL_STATE(z_g)
                    gh = int(rng.integers(min(12, L_h), L_h + 1))
                else:
                    m_j = 0  # dense tracking (+4, +12, +20, +32f)
                    gh = int(rng.integers(min(8, L_h), min(24, L_h) + 1))
                g_idx[j] = chain[gh]
                mode_all[out_pos + j] = m_j
                dist_all[out_pos + j] = float(gh * 4)

                # Same-zone far goal clamp
                za0 = rec["za_code"][ai]
                fg_h = gh
                while fg_h > 1 and rec["za_code"][chain[fg_h]] != za0:
                    fg_h -= 1
                far_pos[j] = rec["pos"][chain[fg_h]]
                far_goal_all[out_pos + j] = far_pos[j]

                # Dense 4 waypoints (+4, +12, +20, +32f -> hops 1, 3, 5, 8)
                for oi, hh in enumerate((1, 3, 5, 8)):
                    wh = min(fg_h, min(L_h, hh))
                    wps_all[out_pos + j, oi] = rec["pos"][chain[wh]]

                # Exact 16-frame action chunk from hops 1..4!
                p16 = np.concatenate([sh.pads[chain[1]], sh.pads[chain[2]], sh.pads[chain[3]], sh.pads[chain[4]]], 0)
                cam4 = np.array([sh.gi[chain[h], G["cam_yaw"]] for h in range(4)], np.float32) * ANG2RAD
                yaw0 = float(sh.gi[ai, G["yaw"]]) * ANG2RAD
                tb, td, tm, tr = decode_pads_to_chunk_targets(p16, cam4, yaw0)
                tb_all[out_pos + j], td_all[out_pos + j], tm_all[out_pos + j], tr_all[out_pos + j] = tb, td, tm, tr

                pp = int(sh.pads[ai, 3])
                pbtn_all[out_pos + j, 0] = float((pp >> 16) & E.A_BTN != 0)
                pbtn_all[out_pos + j, 1] = float((pp >> 16) & E.B_BTN != 0)
                pbtn_all[out_pos + j, 2] = float((pp >> 16) & E.Z_BTN != 0)

                # Subgoal target strictly < gh*4
                avail_sub = [hi for hi, hh_f in enumerate(BV8.SUB_HORIZONS) if (hh_f // 4) < gh and (hh_f // 4) <= L_h]
                if avail_sub:
                    hi = avail_sub[int(rng.integers(len(avail_sub)))]
                    sh_i = chain[BV8.SUB_HORIZONS[hi] // 4]
                    sub_h_idx_all[out_pos + j] = hi
                    sub_dp_all[out_pos + j] = rec["pos"][sh_i] - rec["pos"][ai]
                    sub_zone_all[out_pos + j] = float(rec["za_code"][sh_i] != za0)
                    sub_m_all[out_pos + j] = True

                # Reachability
                pos_r = rng.random() < 0.5
                d_f = float(gh * 4)
                reach_bud_all[out_pos + j] = d_f * (rng.uniform(1.1, 2.2) if pos_r else rng.uniform(0.15, 0.48))
                reach_lbl_all[out_pos + j] = 1.0 if pos_r else 0.0

            sa = self.read_states(rec, a_idx, goal_pos=far_pos)
            sb = self.read_states(rec, b_idx)
            sg = self.read_states(rec, g_idx)
            sa_parts.append(sa); sb_parts.append(sb); sg_parts.append(sg)

            # Match objects a -> b for 64-object dynamics!
            for j in range(cnt):
                om_a, om_b = sa["om"][j], sb["om"][j]
                if om_a.any():
                    slots_a = sa["oi"][j, :, Oi["slot"]]
                    bhv_a = sa["oi"][j, :, Oi["bhv"]]
                    pos_oa = sa["of"][j][:, [Of["pos_x"], Of["pos_y"], Of["pos_z"]]]
                    map_b = {(int(sb["oi"][j, ob, Oi["slot"]]), int(sb["oi"][j, ob, Oi["bhv"]])): int(ob) for ob in np.flatnonzero(om_b)}
                    for oa in np.flatnonzero(om_a):
                        obj_dm_all[out_pos + j, oa] = True
                        ob = map_b.get((int(slots_a[oa]), int(bhv_a[oa])))
                        if ob is not None:
                            obj_d_all[out_pos + j, oa] = sb["of"][j, ob][[Of["pos_x"], Of["pos_y"], Of["pos_z"]]] - pos_oa[oa]
                            obj_alive_all[out_pos + j, oa] = 1.0

            out_pos += cnt

        def cat_d(parts):
            return {k: np.concatenate([p[k] for p in parts], axis=0) for k in parts[0].keys()}

        return dict(
            a=cat_d(sa_parts), b=cat_d(sb_parts), g=cat_d(sg_parts),
            k_idx=k_idx_all, k_val=k_val_all, pads64=pads64_all, pmask64=pmask64_all,
            ev=ev_all, obj_d=obj_d_all, obj_alive=obj_alive_all, obj_dm=obj_dm_all,
            dist=dist_all, star_id=star_id_all, star_dt=star_dt_all, star_m=star_m_all,
            mode=mode_all, wps=wps_all, far_goal=far_goal_all, pbtn=pbtn_all,
            tb=tb_all, td=td_all, tm=tm_all, tr=tr_all,
            sub_h_idx=sub_h_idx_all, sub_dp=sub_dp_all, sub_zone=sub_zone_all, sub_m=sub_m_all,
            obj_ptr=obj_ptr_tgt_all, reach_bud=reach_bud_all, reach_lbl=reach_lbl_all,
        )


def merge_batches(b1: dict, b2: dict) -> dict:
    out = {}
    for k in b1:
        if isinstance(b1[k], dict):
            out[k] = {sk: np.concatenate([b1[k][sk], b2[k][sk]], axis=0) for sk in b1[k]}
        else:
            out[k] = np.concatenate([b1[k], b2[k]], axis=0)
    return out


class V9MegaStream(IterableDataset):
    """Mixes:
      - 50% Fast Expert WR+fast120_v3 (`is_expert=True`: trains ALL 8 heads incl. CVAE, prec1f, subgoal, obj_ptr!)
      - 50% Offline/Physics RRT-Trees + t1 + 30-level HER Self-Play (`is_expert=False`: trains ONLY physics/dynamics/
            64-obj/masked-obj/events/IQE(tau=0.2)/reachability — ZERO slow imitation dilution!)"""

    def __init__(self, exp_corpus: BV8.V8Corpus, t1_corpus: BV8.V8Corpus, tree_corpus: Strided4fCorpus, batch: int = 96, seed: int = 777):
        self.exp, self.t1, self.tree, self.batch, self.seed = exp_corpus, t1_corpus, tree_corpus, batch, seed

    def __iter__(self):
        wi = torch.utils.data.get_worker_info()
        rng = np.random.default_rng(self.seed * 1000 + (wi.id if wi else 0))
        b_exp = self.batch // 2          # 48 pure fast-expert WR/fast120_v3 samples
        b_t1 = self.batch // 8           # 12 t1 offline/physics samples
        b_tree = self.batch - b_exp - b_t1  # 36 RRT-tree + 30-level HER offline/physics samples
        while True:
            be = self.exp.sample_batch(b_exp, rng)
            be["is_expert"] = np.ones(b_exp, dtype=bool)
            bt1 = self.t1.sample_batch(b_t1, rng)
            bt1["is_expert"] = np.zeros(b_t1, dtype=bool)
            btr = self.tree.sample_batch(b_tree, rng)
            btr["is_expert"] = np.zeros(b_tree, dtype=bool)
            yield merge_batches(merge_batches(be, bt1), btr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", default=os.path.join(E.CKPT_DIR, "backbone_v8_ei.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "backbone_v9.pt"))
    ap.add_argument("--batch", type=int, default=96)
    ap.add_argument("--steps", type=int, default=4200)
    ap.add_argument("--warmup", type=int, default=150)
    ap.add_argument("--eval-every", type=int, default=600)
    ap.add_argument("--lr", type=float, default=3.0e-4)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--include-v10-data", action="store_true", help="Also load all v10_obrrt2 trees + v10 HER self-play (offline/physics/IQE only!)")
    ap.add_argument("--temporal", action="store_true", help="Enable BackboneV11 Full-Game-Info + 16-Step Temporal Input/State History tokens!")
    ap.add_argument("--wall-radar", action="store_true", help="Enable BackboneV12 16-Sector GPU 3D Wall/Ledge/Cliff Radar + 6h Campaign Wall-Escape Curriculum!")
    ap.add_argument("--whole-geo", action="store_true", help="Enable BackboneV13 100% Whole-Level Geometry Perceiver Cross-Attention (ALL 886..2976 zone tris!)")
    ap.add_argument("--geo-v2", action="store_true", help="Enable BackboneV14 2-Hop Perceiver IO Whole-Level Geometry (all 18 floats incl. moving platform vel + area + latent self-attn!)")
    ap.add_argument("--include-v13-rl", action="store_true", help="Include v13/rl_winners in expert mix (off by default to keep WR purity!)")
    ap.add_argument("--include-acrobatics", action="store_true", help="Include v15/acrobatics (1,330 pure WR/fast wall-kick, leap, slope, BLJ & flight episodes!)")
    ap.add_argument("--ema", type=float, default=0.0, help="Optional EMA weight decay (e.g. 0.997) for smoother generalization!")
    ap.add_argument("--mlf-exp", default="taswm-backbone-v9")
    ap.add_argument("--mlf-run", default="backbone_v9_mega_4M_HER")
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.benchmark = True
    sch = Schema()
    data_root = os.path.join(BACKBONE_DIR, "data")

    print("=== LOADING BACKBONE V9/V10 MEGA-CORPUS (Policy=EXPERT-ONLY, Physics/IQE=ALL SNAPSHOTS!) ===", flush=True)
    exp_specs = [
        (os.path.join(data_root, "tas120"), 0.32),
        (os.path.join(data_root, "v8/tas_2012"), 0.28),
        (os.path.join(data_root, "v8/tas_rikku"), 0.28),
        (os.path.join(data_root, "v8/run_fast120_v3"), 0.05),
    ]
    if args.include_v10_data and os.path.isdir(os.path.join(data_root, "v10/rl_winners/s0")):
        exp_specs.append((os.path.join(data_root, "v10/rl_winners"), 0.07))
    if args.wall_radar and os.path.isdir(os.path.join(data_root, "v12/wall_escapes/s0")):
        exp_specs.append((os.path.join(data_root, "v12/wall_escapes"), 0.11))
    if args.include_acrobatics and os.path.isdir(os.path.join(data_root, "v15/acrobatics/s0")):
        exp_specs.append((os.path.join(data_root, "v15/acrobatics"), 0.13))
    if args.include_v13_rl and os.path.isdir(os.path.join(data_root, "v13/rl_winners/s0")):
        exp_specs.append((os.path.join(data_root, "v13/rl_winners"), 0.06))
    exp_corpus = BV8.V8Corpus(exp_specs, sch, include_hist=args.temporal)
    t1_corpus = BV8.V8Corpus([(os.path.join(data_root, "v8/run_t1"), 1.0)], sch, include_hist=args.temporal)
    exp_corpus.zones.update({k: v for k, v in t1_corpus.zones.items() if k not in exp_corpus.zones})

    # All RRT search trees (excluding held-out pf-mgel-lg-pf-s1!) + fresh Real-SM64 HER Self-Play!
    tree_specs = [
        (os.path.join(data_root, "v9/her_selfplay"), 3.5),
        (os.path.join(data_root, "v7/q15-pw1-s1"), 2.0),
        (os.path.join(data_root, "v7/q8-g995-s1"), 2.0),
        (os.path.join(data_root, "tree14"), 1.0),
        (os.path.join(data_root, "mdl-off-s4"), 0.8),
        (os.path.join(data_root, "mdl-off-s5"), 0.8),
        (os.path.join(data_root, "mdl-start100-s4"), 0.8),
        (os.path.join(data_root, "mdl-start100-s5"), 0.8),
        (os.path.join(data_root, "mdl-start100-s6"), 0.8),
        (os.path.join(data_root, "pf-mgel-lg-pf-s3"), 0.8),
        (os.path.join(data_root, "pol-lgpf-pol-s1"), 0.8),
        (os.path.join(data_root, "pol-lgpf-pol-s2"), 0.8),
        (os.path.join(data_root, "pol-lgpf-pol-s3"), 0.8),
    ]
    if args.include_v10_data:
        v10_her = os.path.join(data_root, "v10/her_selfplay_v2")
        if os.path.isdir(v10_her):
            tree_specs.append((v10_her, 3.5))
        v10_dir = os.path.join(data_root, "v10_obrrt2")
        if os.path.isdir(v10_dir):
            # Strictly exclude any held-out test traces!
            held_ban = {"q15-pw1-s3", "legs-fast-king-walk-s3", "pf-mgel-lg-pf-s1"}
            for sub in sorted(os.listdir(v10_dir)):
                sp = os.path.join(v10_dir, sub)
                if sub in held_ban or not os.path.isdir(sp) or not os.path.isdir(os.path.join(sp, "s0")):
                    continue
                tree_specs.append((sp, 1.5))
    tree_corpus = Strided4fCorpus(tree_specs, sch, exp_corpus.zones, include_hist=args.temporal)
    exp_corpus.zone_cent = tree_corpus.zone_cent
    t1_corpus.zones = exp_corpus.zones
    t1_corpus.zone_cent = tree_corpus.zone_cent

    va_corpus = BV8.V8Corpus([(os.path.join(data_root, "v8/held_70star"), 1.0)], sch, include_hist=args.temporal)
    va_corpus.zones.update({k: v for k, v in exp_corpus.zones.items() if k not in va_corpus.zones})
    va_corpus.zone_cent = {k: (t[:, 0:3] + t[:, 3:6] + t[:, 6:9]) / 3.0 for k, t in va_corpus.zones.items()}

    ck_init = torch.load(args.init, map_location=dev, weights_only=False)
    cfg = dict(ck_init["cfg"])
    if args.temporal:
        cfg["use_temporal"] = True
    if args.wall_radar:
        cfg["use_wall_radar"] = True
    if args.whole_geo:
        cfg["use_whole_geo"] = True
    if args.geo_v2:
        cfg["use_whole_geo"] = True
        cfg["use_geo_v2"] = True
    model = BV8.BackboneV8(
        sch, d=cfg["d"], layers=cfg["layers"], heads=cfg["heads"],
        iqe_k=cfg.get("iqe_k", 16), iqe_l=cfg.get("iqe_l", 32),
        z_act_dim=cfg.get("z_act_dim", BV8.Z_DIM), H=cfg.get("H", BV8.H_CHUNK),
        use_temporal=cfg.get("use_temporal", False),
        use_wall_radar=cfg.get("use_wall_radar", False),
        use_whole_geo=cfg.get("use_whole_geo", False),
        use_geo_v2=cfg.get("use_geo_v2", False),
    ).to(dev)
    sd_cur = model.state_dict()
    sd_load = {k: v for k, v in ck_init["model"].items() if k in sd_cur and sd_cur[k].shape == v.shape}
    missing, unexpected = model.load_state_dict(sd_load, strict=False)
    model.train()
    for p in model.parameters():
        p.requires_grad_(True)
    print(
        f"[BackboneV9..V14] Warm-started from {args.init} (params={sum(p.numel() for p in model.parameters())/1e6:.2f}M, "
        f"temporal={cfg.get('use_temporal', False)}, wall_radar={cfg.get('use_wall_radar', False)}, "
        f"whole_geo={cfg.get('use_whole_geo', False)}, geo_v2={cfg.get('use_geo_v2', False)}, new_keys={len(missing)})",
        flush=True,
    )

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=2e-4)
    def lr_fn(step):
        if step < args.warmup:
            return (step + 1) / max(1, args.warmup)
        p = (step - args.warmup) / max(1, args.steps - args.warmup)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * p))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_fn)

    loader = DataLoader(
        V9MegaStream(exp_corpus, t1_corpus, tree_corpus, batch=args.batch, seed=999),
        batch_size=None, collate_fn=BV8.keep_numpy, num_workers=args.workers, prefetch_factor=2, pin_memory=False,
    )
    it_loader = iter(loader)

    t0 = time.time()
    best_score = -1.0
    best_m = {}
    ema_sd = {k: v.detach().clone().float() for k, v in model.state_dict().items()} if args.ema > 0.0 else None
    with mlf.start_run(args.mlf_exp, args.mlf_run, vars(args)):
        for step in range(1, args.steps + 1):
            bt = BV8.to_dev(next(it_loader), dev)
            with torch.autocast("cuda", torch.bfloat16):
                loss, losses, metrics = BV8.compute_all_heads(model, sch, bt, mask_rate=0.15, beta_kl=0.04, train=True)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
            sched.step()
            if ema_sd is not None:
                d_ema = min(args.ema, (1.0 + step) / (10.0 + step))
                with torch.no_grad():
                    for k, v in model.state_dict().items():
                        if v.is_floating_point():
                            ema_sd[k].mul_(d_ema).add_(v.detach().float(), alpha=1.0 - d_ema)
                        else:
                            ema_sd[k].copy_(v)

            if step % 150 == 0:
                dt = time.time() - t0
                print(
                    f"  tr {step:4d}/{args.steps} ({dt:5.1f}s, {step/dt:4.1f}it/s) loss={float(loss.detach()):.2f} "
                    f"dynAct={100*metrics['dyn_act_acc']:.1f}% ptr={100*metrics.get('obj_ptr_acc',0):.1f}% "
                    f"subErr={metrics.get('sub_err_u',0):.0f}u p1f={100*metrics.get('prec1f_btn',0):.1f}% kl={metrics['cvae_kl']:.1f}",
                    flush=True,
                )

            if step % args.eval_every == 0 or step == args.steps:
                orig_sd = None
                if ema_sd is not None:
                    orig_sd = {k: v.detach().clone() for k, v in model.state_dict().items()}
                    model.load_state_dict({k: v.to(orig_sd[k].dtype) for k, v in ema_sd.items()}, strict=True)
                mv = BV8.eval_held_out(model, sch, va_corpus, dev, n_batches=8, B=args.batch)
                dt = time.time() - t0
                score = (
                    mv["bo12_btn"] + mv["bo12_dir_dense32"] + mv["bo12_dir_mid160"]
                    + 1.5 * mv["bo12_dir_far600"] + mv["bo12_dir_state_star"]
                    + 0.6 * mv.get("prec1f_btn", 0.0) + 0.5 * mv.get("prec1f_edge", 0.0)
                    + 0.4 * mv.get("obj_ptr_acc", 0.0) - 0.3 * mv["iqe_rel_err"]
                )
                print(
                    f"  [HELD-70star @ {step:4d}, {dt:5.1f}s] Bo12: btn={100*mv['bo12_btn']:.1f}% | "
                    f"dense32={100*mv['bo12_dir_dense32']:.1f}% mid160={100*mv['bo12_dir_mid160']:.1f}% "
                    f"FAR600={100*mv['bo12_dir_far600']:.1f}% state/star={100*mv['bo12_dir_state_star']:.1f}% | "
                    f"p1f={100*mv.get('prec1f_btn',0):.1f}%/edge={100*mv.get('prec1f_edge',0):.1f}% "
                    f"ptr={100*mv.get('obj_ptr_acc',0):.1f}% subErr={mv.get('sub_err_u',0):.0f}u iqe={mv['iqe_rel_err']:.2f}",
                    flush=True,
                )
                mlf.log_metrics({f"held_{k}": v for k, v in mv.items()}, step=step)
                if score > best_score:
                    best_score = score
                    best_m = mv
                    torch.save(dict(cfg=cfg, model=model.state_dict(), metrics=mv, step=step), args.out)
                if orig_sd is not None:
                    model.load_state_dict(orig_sd, strict=True)
        mlf.log_metrics({f"best_held_{k}": v for k, v in best_m.items()})
        print(f"[BackboneV9 DONE] Saved best checkpoint -> {args.out} ({time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
