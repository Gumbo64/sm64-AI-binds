"""Evaluate WorldCRL (Small / Large) on:
  1. Held-out `full-70star-U.m64` calibration & Spearman rank correlation across Short / Medium / Long horizons
     + all 4 goal modes (Full State / Pos+Flags / Pure Pos / Zero-Coord Flag-Only `m_pos=0`)
     + Hard Euclidean-Trap win rate (`euclid(s, neg) < 0.5 * euclid(s, pos)`)!
  2. Live downstream apples-to-apples benchmark:
       `SaveFork (Euclidean)` vs `SaveFork + WorldCRL (Outer-Loop Geodesic Priority)`
     on Whomp's Fortress Climb (`wf_fortress`) and Bob-omb Battlefield Summit (`bob_summit`),
     plus a Zero-Coordinate Star/Progress probe!
"""
import argparse
import os
import sys
import time
import numpy as np
import torch
from scipy.stats import spearmanr

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)
TASWM_DIR = os.path.dirname(os.path.abspath(__file__))
if TASWM_DIR not in sys.path:
    sys.path.insert(0, TASWM_DIR)

from sm64bb.schema import Schema
import env as E
import mlf
from world_crl import WorldCRL, CRLCorpus, _to_dev
from world_crl_v2 import WorldCRLTransformer
from techforge import rollout_techforge_multi
from evo_live_server import _eval_gamma_chop, _micro_ga_refine_4tip, GA_GAMMAS
from warpweave import CI_ACTION, CI_AREA, CI_CTRL, CI_LEVEL, CI_PMODE, CI_STARS, CF_PX, CF_PY, CF_PZ


class WorldCRLNavigator:
    """Fast outer-loop geodesic scorer using cached per-zone `G_zone` tokens (~0.15ms/cell!)."""

    def __init__(self, ckpt_path: str, dev: str = "cuda"):
        self.dev = torch.device(dev)
        self.sch = Schema()
        ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
        cfg = ck["cfg"]
        if ck.get("arch") in ("WorldCRLTransformer", "WorldCRLTransformerV3"):
            self.model = WorldCRLTransformer(
                self.sch, d=cfg["d"], n_layers=cfg["n_layers"], n_heads=cfg["n_heads"],
                n_geo_tok=cfg["n_geo_tok"], n_obj_tok=cfg["n_obj_tok"],
                iqe_k=cfg["iqe_k"], iqe_l=cfg["iqe_l"],
            ).to(self.dev)
        else:
            self.model = WorldCRL(self.sch, d=cfg["d"], iqe_k=cfg["iqe_k"], iqe_l=cfg["iqe_l"]).to(self.dev)
        self.model.load_state_dict(ck["model"])
        self.model.eval()
        self._psi_g = None

    @torch.no_grad()
    def set_goal_from_obs(self, obs_dict: dict, m_pos=True, m_kin=False, m_flag=True, m_geo=True, m_obj=False):
        """Precompute goal IQE embedding `psi(g)` ONCE at search start!"""
        gi = torch.from_numpy(obs_dict["gi"][:1]).to(self.dev)
        gf = torch.from_numpy(obs_dict["gf"][:1]).to(self.dev)
        oi = torch.from_numpy(obs_dict["oi"][:1]).to(self.dev)
        of = torch.from_numpy(obs_dict["of"][:1]).to(self.dev)
        om = torch.from_numpy(obs_dict["om"][:1]).to(self.dev)
        t = lambda v: torch.tensor([bool(v)], dtype=torch.bool, device=self.dev)
        with torch.autocast("cuda", torch.bfloat16):
            self._psi_g = self.model.encode_goal(gi, gf, oi, of, om, t(m_pos), t(m_kin), t(m_flag), t(m_geo), t(m_obj), use_geo_cache=True)

    @torch.no_grad()
    def set_goal_xyz(self, ref_obs: dict, goal_xyz: np.ndarray, use_flags: bool = False):
        """Construct a clean 3D target goal (with cached `G_zone` queried at `goal_xyz`!)."""
        obs = {k: v[:1].copy() for k, v in ref_obs.items() if k in ("gi", "gf", "oi", "of", "om")}
        obs["gf"][0, self.sch.gf["pos_x"]] = float(goal_xyz[0])
        obs["gf"][0, self.sch.gf["pos_y"]] = float(goal_xyz[1])
        obs["gf"][0, self.sch.gf["pos_z"]] = float(goal_xyz[2])
        self.set_goal_from_obs(obs, m_pos=True, m_kin=False, m_flag=use_flags, m_geo=True, m_obj=False)

    @torch.no_grad()
    def score_obs_batch(self, obs_dict: dict) -> np.ndarray:
        """Score a batch of newly-inserted frontier cells `[B]` -> estimated geodesic frames-to-go `[B]`."""
        gi = torch.from_numpy(obs_dict["gi"]).to(self.dev)
        gf = torch.from_numpy(obs_dict["gf"]).to(self.dev)
        oi = torch.from_numpy(obs_dict["oi"]).to(self.dev)
        of = torch.from_numpy(obs_dict["of"]).to(self.dev)
        om = torch.from_numpy(obs_dict["om"]).to(self.dev)
        with torch.autocast("cuda", torch.bfloat16):
            phi = self.model.encode_state(gi, gf, oi, of, om, use_geo_cache=True)
            d = self.model.iqe_distance(phi, self._psi_g.expand(phi.shape[0], -1, -1))
        return d.float().cpu().numpy()


@torch.no_grad()
def run_heldout_diagnostics(nav: WorldCRLNavigator):
    """Test calibration, Spearman rank correlation across horizons, all 4 goal modes, and true wall/cliff traps."""
    va = CRLCorpus([("held_70star", [os.path.join(BACKBONE_DIR, "data/v8/held_70star")], 1.0)], nav.sch)
    rng = np.random.default_rng(777)
    model = nav.model
    dev = nav.dev

    modes = [
        ("Full State",       (True,  True,  True,  True,  True)),
        ("Pos + Flags",      (True,  False, True,  True,  False)),
        ("Pure 3D Pos+Geo",  (True,  False, False, True,  False)),
        ("Zero-Coord Flags", (False, False, True,  False, False)),
    ]
    print("\n=== HELD-OUT `full-70star-U.m64` DIAGNOSTIC PROBES ===", flush=True)
    results = {}
    for mname, (mp_v, mk_v, mf_v, mg_v, mo_v) in modes:
        all_dt, all_dp, all_dr, all_dh, all_eu_p, all_eu_h = [], [], [], [], [], []
        for _ in range(16):
            bt = _to_dev(va.sample_batch(128, rng), dev)
            B = bt["dt"].shape[0]
            mk_t = lambda v: torch.full((B,), bool(v), dtype=torch.bool, device=dev)
            mp, mk, mf, mg, mo = mk_t(mp_v), mk_t(mk_v), mk_t(mf_v), mk_t(mg_v), mk_t(mo_v)
            with torch.autocast("cuda", torch.bfloat16):
                s, p, r, h = bt["s"], bt["pos"], bt["rev"], bt["hard"]
                phi = model.encode_state(s["gi"], s["gf"], s["oi"], s["of"], s["om"], use_geo_cache=True)
                psi_p = model.encode_goal(p["gi"], p["gf"], p["oi"], p["of"], p["om"], mp, mk, mf, mg, mo, use_geo_cache=True)
                psi_r = model.encode_goal(r["gi"], r["gf"], r["oi"], r["of"], r["om"], mp, mk, mf, mg, mo, use_geo_cache=True)
                psi_h = model.encode_goal(h["gi"], h["gf"], h["oi"], h["of"], h["om"], mp, mk, mf, mg, mo, use_geo_cache=True)
                dp = model.iqe_distance(phi, psi_p)
                dr = model.iqe_distance(phi, psi_r)
                dh = model.iqe_distance(phi, psi_h)
            cpx, cpy, cpz = model.c_px, model.c_py, model.c_pz
            ps = torch.stack([s["gf"][:, cpx], s["gf"][:, cpy], s["gf"][:, cpz]], -1)
            pp = torch.stack([p["gf"][:, cpx], p["gf"][:, cpy], p["gf"][:, cpz]], -1)
            ph = torch.stack([h["gf"][:, cpx], h["gf"][:, cpy], h["gf"][:, cpz]], -1)
            all_dt.append(bt["dt"].cpu().numpy())
            all_dp.append(dp.float().cpu().numpy())
            all_dr.append(dr.float().cpu().numpy())
            all_dh.append(dh.float().cpu().numpy())
            all_eu_p.append((ps - pp).norm(dim=-1).float().cpu().numpy())
            all_eu_h.append((ps - ph).norm(dim=-1).float().cpu().numpy())

        dt = np.concatenate(all_dt); dp = np.concatenate(all_dp)
        dr = np.concatenate(all_dr); dh = np.concatenate(all_dh)
        eu_p = np.concatenate(all_eu_p); eu_h = np.concatenate(all_eu_h)

        rho_all = float(spearmanr(dt, dp).statistic)
        rho_short = float(spearmanr(dt[dt <= 100], dp[dt <= 100]).statistic)
        rho_med = float(spearmanr(dt[(dt > 100) & (dt <= 300)], dp[(dt > 100) & (dt <= 300)]).statistic)
        rho_long = float(spearmanr(dt[dt > 300], dp[dt > 300]).statistic)
        asym = float((dp < dr).mean())
        hard = float((dp < dh).mean())
        # Strict Euclidean trap: negative is <0.5x closer in 3D Euclidean distance than true positive!
        trap = (eu_h < 0.5 * eu_p) & (eu_p > 400.0)
        trap_win = float((dp[trap] < dh[trap]).mean()) if trap.any() else 0.0
        eu_rho = float(spearmanr(dt, eu_p).statistic)

        print(
            f"  [{mname:16s}] Spearman rho={rho_all:.3f} (short={rho_short:.3f} med={rho_med:.3f} long={rho_long:.3f} | euclid={eu_rho:.3f}) | "
            f"asym={100*asym:4.1f}% | hardEuclid={100*hard:4.1f}% | strictWallTrap({int(trap.sum())})={100*trap_win:4.1f}%",
            flush=True,
        )
        results[mname] = dict(rho=rho_all, rho_short=rho_short, rho_med=rho_med, rho_long=rho_long, asym=asym, hard=hard, trap_win=trap_win)
    return results


def run_savefork_bench(pool, nav: WorldCRLNavigator, task_name: str, movie_path: str, start_f: int,
                       goal_xyz: np.ndarray, use_crl: bool, goal_obs: dict = None, n_waves: int = 40, seed: int = 42):
    """Apples-to-apples Obj-RRT (+GA3) benchmark: SaveFork (Euclidean) vs SaveFork + WorldCRL!"""
    pads_gt = E.read_movie(movie_path)
    pool.reset([0])
    Ip0, Fp0, _ = pool.wm_rollout([0], pads_gt[None, :start_f + 1].astype(np.uint32))
    h0 = pool.save([0])[0]
    obs0 = pool.read([0])
    I0, F0 = Ip0[0, -1].copy(), Fp0[0, -1].copy()
    lv0 = int(I0[CI_LEVEL])
    start_xyz = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    goal_xyz = np.asarray(goal_xyz, np.float32)
    d_start = float(np.linalg.norm(start_xyz - goal_xyz))

    if use_crl:
        if goal_obs is not None:
            nav.set_goal_from_obs(goal_obs, m_pos=True, m_kin=True, m_flag=True, m_geo=True, m_obj=True)
        else:
            nav.set_goal_xyz(obs0, goal_xyz, use_flags=False)
        crl0 = float(nav.score_obs_batch(obs0)[0])
    else:
        crl0 = d_start

    def ck_fn(Ir, Fr):
        return (int(Ir[CI_LEVEL]), int(Ir[CI_AREA]), int((int(Ir[CI_ACTION]) & 0x800) == 0),
                int(Fr[CF_PX] // 160), int(Fr[CF_PY] // 110), int(Fr[CF_PZ] // 160))

    pool.load([0], [h0])
    frontier = {ck_fn(I0, F0): dict(
        ck=ck_fn(I0, F0), frame=0, dist=d_start, crl=crl0, gamma_fit=0.0, visits=0,
        pos=start_xyz.copy(), I_row=I0.copy(), F_row=F0.copy(),
        pads=np.zeros(0, np.uint32), handle=pool.save([0])[0],
    )}

    rng = np.random.default_rng(seed)
    K, H_use = 24, 96
    t0 = time.time()
    crl_ms_tot = 0.0
    crl_cells_tot = 0
    best_dist = d_start
    best_dy = 0.0
    hit_f = None

    for wv in range(1, n_waves + 1):
        nodes = list(frontier.values())
        dists = np.array([n["dist"] for n in nodes], np.float64)
        crls = np.array([n["crl"] for n in nodes], np.float64)
        frames = np.array([n["frame"] for n in nodes], np.float64)
        vis = np.array([n["visits"] for n in nodes], np.float64)
        gfits = np.array([n["gamma_fit"] for n in nodes], np.float64)
        ys = np.array([n["pos"][1] for n in nodes], np.float64)

        def pmin(sc, ex):
            s2 = sc.copy()
            for e in ex:
                if len(nodes) > len(ex):
                    s2[e] = 1e12
            return int(np.argmin(s2))

        picked = []
        if use_crl:
            # Geodesic priority! Tip 0 = pure WorldCRL + time; Tip 1 = WorldCRL + climb; Tip 2 = low-visit WorldCRL; Tip 3 = Euclidean tiebreak
            i0 = pmin(crls + 0.5 * frames + 35.0 * vis, picked); picked.append(i0)
            i1 = pmin(crls - 0.08 * ys + 45.0 * vis, picked); picked.append(i1)
            i2 = pmin(crls + 120.0 * vis + 0.3 * frames, picked); picked.append(i2)
            i3 = pmin(dists - 20.0 * gfits + 350.0 * vis, picked); picked.append(i3)
        else:
            # Pure Euclidean baseline (identical SaveFork search!)
            i0 = pmin(dists - 20.0 * gfits + 1.0 * frames + 260.0 * vis, picked); picked.append(i0)
            i1 = pmin(dists - 0.6 * ys + 320.0 * vis, picked); picked.append(i1)
            i2 = pmin(dists + 900.0 * vis + frames, picked); picked.append(i2)
            i3 = pmin(dists + 450.0 * vis + rng.normal(0, 250, len(nodes)), picked); picked.append(i3)

        pnodes = [nodes[i] for i in picked]
        for nd in pnodes:
            nd["visits"] += 1
        tgs_K = np.broadcast_to(goal_xyz[None, :], (K, 3)).copy()
        Is, Fs, pads, p_idx, _ = rollout_techforge_multi(pool, pnodes, tgs_K, K=K, H=H_use, seed=int(rng.integers(1, 10_000_000)), no_goal=False)
        pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        same = (Is[:, :, CI_LEVEL] == lv0)
        d0x = np.array([float(np.linalg.norm(pnodes[p_idx[k]]["pos"] - goal_xyz)) for k in range(K)], np.float64)
        dx = np.where(same, np.linalg.norm(pos - goal_xyz[None, None, :], axis=-1), 1e9)
        gx, tx, Vx = _eval_gamma_chop(dx, same, d0x, gammas=GA_GAMMAS, regret_n=18, return_curves=True)
        Is, Fs, pads, _, _, _, gx, tx, Vx, _ = _micro_ga_refine_4tip(pool, pnodes, p_idx, tgs_K, goal_xyz, lv0, Is, Fs, pads, d0x, d0x, gx, tx, gx, tx, rng, n_gens=3)
        pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        same = (Is[:, :, CI_LEVEL] == lv0)
        dx = np.where(same, np.linalg.norm(pos - goal_xyz[None, None, :], axis=-1), 1e9)

        if dx.min() < best_dist:
            best_dist = float(dx.min())
        best_dy = max(best_dy, float(np.where(same, pos[:, :, 1] - start_xyz[1], -1e9).max()))
        if best_dist < 220.0 and hit_f is None:
            k_h, t_h = np.unravel_index(int(np.argmin(dx)), dx.shape)
            hit_f = int(pnodes[p_idx[k_h]]["frame"] + t_h + 1)

        nc = {}
        for k in range(K):
            nd = pnodes[p_idx[k]]
            for t in set(range(15, H_use, 16)) | {int(tx[0, k]), int(tx[1, k])}:
                if t < 4 or t >= H_use or not same[k, t] or int(Is[k, t, CI_CTRL]) != 1 or int(Is[k, t, CI_PMODE]) != 0:
                    continue
                fa = nd["frame"] + t + 1
                ck = ck_fn(Is[k, t], Fs[k, t])
                old = frontier.get(ck)
                if old is not None and old["frame"] <= fa:
                    continue
                d_t = float(dx[k, t])
                gf = float(nd["gamma_fit"]) + float(0.99 ** min(nd["frame"], 1500)) * float(max(Vx[0, k, t], Vx[1, k, t]))
                if ck not in nc or fa < nc[ck][0]:
                    nc[ck] = (fa, d_t, k, t, gf)

        if nc:
            items = list(nc.items())
            # Keep top 16 closest + 8 highest-Y/diverse cells per wave!
            picks = dict(sorted(items, key=lambda kv: kv[1][1])[:12] + sorted(items, key=lambda kv: -pos[kv[1][2], kv[1][3], 1])[:8])
            by_len = {}
            tf = []
            for ck, tup in picks.items():
                by_len.setdefault(tup[3] + 1, []).append((ck, *tup))
            for _, grp in by_len.items():
                sl = list(range(len(grp)))
                pool.load(sl, [pnodes[p_idx[x[3]]]["handle"] for x in grp])
                pool.wm_rollout(sl, np.stack([pads[x[3], :x[4] + 1] for x in grp], 0).astype(np.uint32))
                hs_l = pool.save(sl)
                if use_crl:
                    ts_c = time.time()
                    obs_g = pool.read(sl)
                    crls_g = nav.score_obs_batch(obs_g)
                    crl_ms_tot += (time.time() - ts_c) * 1000.0
                    crl_cells_tot += len(grp)
                else:
                    crls_g = [x[2] for x in grp]
                for (ck, fa, d_t, k, t, gf), hs, c_val in zip(grp, hs_l, crls_g):
                    nd = pnodes[p_idx[k]]
                    if ck in frontier:
                        tf.append(frontier[ck]["handle"])
                    frontier[ck] = dict(
                        ck=ck, frame=fa, dist=d_t, crl=float(c_val), gamma_fit=gf, visits=0,
                        pos=pos[k, t].copy(), I_row=Is[k, t].copy(), F_row=Fs[k, t].copy(),
                        pads=np.concatenate([nd["pads"], pads[k, :t + 1]]), handle=hs,
                    )
            if tf:
                pool.free(tf)

    for n in frontier.values():
        pool.free([n["handle"]])
    pool.free([h0])
    prog = 100.0 * (1.0 - best_dist / max(d_start, 1.0))
    dt_s = time.time() - t0
    tag = ("SaveFork + CRL(Full)" if goal_obs is not None else "SaveFork + CRL(Pos) ") if use_crl else "SaveFork (Euclid)   "
    print(
        f"  [{task_name:12s} | {tag}] prog={prog:5.1f}% best={best_dist:6.0f}u (dy=+{best_dy:5.0f}u) "
        f"hit={str(hit_f):>5s}f | cells={len(frontier):4d} | wall={dt_s:4.1f}s "
        f"(CRL={crl_ms_tot:.0f}ms / {crl_cells_tot} cells)",
        flush=True,
    )
    return dict(prog=prog, best_dist=best_dist, best_dy=best_dy, hit_f=hit_f, cells=len(frontier), wall=dt_s, crl_ms=crl_ms_tot)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "world_crl_v1.pt"))
    ap.add_argument("--waves", type=int, default=40)
    args = ap.parse_args()

    nav = WorldCRLNavigator(args.ckpt)
    diag = run_heldout_diagnostics(nav)

    print(f"\n=== APPLES-TO-APPLES LIVE BENCHMARK (`SaveFork (Euclid)` vs `SaveFork + WorldCRL`, {args.waves} waves) ===", flush=True)
    pool = E.make_pool(28, threads=12)
    m70 = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt/ref/tas/full-70star-U.m64"
    # Extract exact WF & BoB start/goal (incl. full goal_obs!) from held-out `full-70star-U.m64`
    pads70 = E.read_movie(m70)
    pool.reset([0])
    I70, F70, _ = pool.wm_rollout([0], pads70[None, :15000].astype(np.uint32))
    I70, F70 = I70[0], F70[0]
    tasks = []
    for name, lv_id in (("bob_summit", 9), ("wf_fortress", 24)):
        idxs = np.flatnonzero((I70[:, CI_LEVEL] == lv_id) & (I70[:, CI_CTRL] == 1) & (I70[:, CI_PMODE] == 0))
        if len(idxs) > 400:
            s0 = int(idxs[30])
            vis1 = idxs[idxs < s0 + 2400]
            gi = int(vis1[int(np.argmax(F70[vis1, CF_PY]))])
            gxyz = np.array([F70[gi, CF_PX], F70[gi, CF_PY], F70[gi, CF_PZ]], np.float32)
            pool.reset([0])
            pool.wm_rollout([0], pads70[None, :gi + 1].astype(np.uint32))
            gobs = {k: v.copy() for k, v in pool.read([0]).items() if k in ("gi", "gf", "oi", "of", "om")}
            tasks.append((name, m70, s0, gxyz, gobs))

    with mlf.start_run("taswm-world-crl", "eval_world_crl_v1", dict(ckpt=args.ckpt, waves=args.waves)):
        for mname, d in diag.items():
            k = mname.lower().replace(" ", "_").replace("+", "_").replace("-", "_")
            mlf.log_metrics({f"diag_{k}_{kk}": vv for kk, vv in d.items()})
        for name, mp, sf, gxyz, gobs in tasks:
            r_eu = run_savefork_bench(pool, nav, name, mp, sf, gxyz, use_crl=False, goal_obs=None, n_waves=args.waves, seed=101)
            r_cp = run_savefork_bench(pool, nav, name, mp, sf, gxyz, use_crl=True,  goal_obs=None, n_waves=args.waves, seed=101)
            r_cf = run_savefork_bench(pool, nav, name, mp, sf, gxyz, use_crl=True,  goal_obs=gobs, n_waves=args.waves, seed=101)
            mlf.log_metrics({
                f"{name}_euclid_prog": r_eu["prog"], f"{name}_crl_pos_prog": r_cp["prog"], f"{name}_crl_full_prog": r_cf["prog"],
                f"{name}_euclid_best": r_eu["best_dist"], f"{name}_crl_pos_best": r_cp["best_dist"], f"{name}_crl_full_best": r_cf["best_dist"],
            })


if __name__ == "__main__":
    main()
