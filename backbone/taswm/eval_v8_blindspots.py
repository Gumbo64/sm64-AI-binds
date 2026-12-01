"""Evaluate BackboneV8.1 (30.8M 8-Head: 64-Obj + 128-Tri + 32-RNG + 16f CVAE + 1-Frame Precision Head!)
on all 36 Strictly Held-Out 70-Star Blindspot Trick Windows!
Apples-to-apples comparison vs WRChunkCVAE (44%), BackboneV8 12f-only (33%), and WRChunkCVAE+NicheTrickPolicy (61%)!"""
import argparse
import collections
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
from mine_blindspots import mine_tricks_from_tas, CI_SAVE, CI_STARS
from warpweave import CI_CAM, CI_LEVEL, CF_PX, CF_PY, CF_PZ

ANG2RAD = 2.0 * math.pi / 65536.0


@torch.no_grad()
def test_v8_window(pool, model: BV8.BackboneV8, sch, dev: torch.device, pads, I_all, F_all, win: dict,
                   K: int = 24, use_prec1f: bool = True):
    """Test both 12f Chunk CVAE (fast exploration) and 1-Frame Closed-Loop Precision Head (frame-exact tricks!)."""
    t0 = time.time()
    f0, f1 = win["f_start"], win["f_end"]
    H_win = min(112, max(64, f1 - f0 + 16))
    h0 = pool.replay(0, pads[:f0 + 1])
    goal_xyz = np.array([F_all[f1, CF_PX], F_all[f1, CF_PY], F_all[f1, CF_PZ]], dtype=np.float32)
    req_save = int(I_all[f1, CI_SAVE])
    req_stars = int(I_all[f1, CI_STARS])
    req_lv = int(I_all[f1, CI_LEVEL])
    need_star = req_stars > int(I_all[f0, CI_STARS])
    need_save = (req_save & ~int(I_all[f0, CI_SAVE])) != 0

    ref_pos = np.stack([F_all[f0:f1 + 1, CF_PX], F_all[f0:f1 + 1, CF_PY], F_all[f0:f1 + 1, CF_PZ]], axis=-1)
    G, Fc = sch.gi, sch.gf
    slots = list(range(K))
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)

    best_dist = float(np.linalg.norm(ref_pos[0] - goal_xyz))
    passed = False
    reason = "MISS"

    def check_hit(I_sub, F_sub):
        nonlocal best_dist, passed, reason
        pos_s = np.stack([F_sub[:, :, CF_PX], F_sub[:, :, CF_PY], F_sub[:, :, CF_PZ]], -1)
        dists = np.linalg.norm(pos_s - goal_xyz[None, None, :], axis=-1)
        d_min = float(dists.min())
        if d_min < best_dist:
            best_dist = d_min
        if need_star and (I_sub[:, :, CI_STARS] >= req_stars).any():
            passed, reason = True, "STAR_GRABBED"
            return True
        elif need_save and ((I_sub[:, :, CI_SAVE] & req_save) == req_save).any():
            passed, reason = True, "MILESTONE_HIT"
            return True
        elif not need_star and not need_save:
            ok_ms = ((I_sub[:, :, CI_SAVE] & req_save) == req_save) & (I_sub[:, :, CI_LEVEL] == req_lv)
            if ((dists < 260.0) & ok_ms).any():
                passed, reason = True, f"REACHED({d_min:.0f}u)"
                return True
        return False

    # Pre-seed a 16-frame exact rolling history buffer from the 16 frames leading up to `f0` for BackboneV11-Temporal!
    use_temp = getattr(model, "use_temporal", False)

    def make_hbuf():
        if not use_temp:
            return None
        hb = BV8.HistoryRingBuffer(K, I_all.shape[1], F_all.shape[1])
        t_lo = max(0, f0 - BV8.N_HIST + 1)
        for tt in range(t_lo, f0 + 1):
            hb.push_step(np.repeat(I_all[tt][None, :], K, 0), np.repeat(F_all[tt][None, :], K, 0), np.full(K, int(pads[tt]), np.int64))
        return hb

    # Pass 1: Fast 12f Chunk CVAE (2 dense + 1 sparse = 3 quick iters)
    n_chunks = (H_win + 11) // 12
    exec_steps = 12
    for it in range(3):
        pool.load(slots, [h0] * K)
        hbuf = make_hbuf()
        use_dense = (it < 2)
        for ci in range(n_chunks):
            s_np = pool.read(slots)
            if hbuf is not None:
                s_np = hbuf.attach(s_np)
            keys = [k for k in BV8.STATE_KEYS + BV8.TEMP_STATE_KEYS if k in s_np]
            s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in keys}
            pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
            yaw_a = s_t["gi"][:, G["yaw"]]
            pp = s_t["pad_prev"]
            pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
            with torch.autocast("cuda", torch.bfloat16):
                za, ha, _ = model.encode_state(s_t)
                if use_dense:
                    pos_np = pos_a.float().cpu().numpy()
                    wps_np = np.zeros((K, 4, 3), dtype=np.float32)
                    for k in range(K):
                        j = int(np.argmin(np.linalg.norm(ref_pos - pos_np[k], axis=-1)))
                        for oi, off in enumerate((4, 10, 18, 32)):
                            wps_np[k, oi] = ref_pos[min(len(ref_pos) - 1, j + off)]
                    wp_f = BV8.dense_wp_vec(pos_a, yaw_a, torch.from_numpy(wps_np).to(dev))
                    g_ctx = model.build_goal_ctx(torch.zeros(K, dtype=torch.long, device=dev), wp_f, torch.zeros(K, 12, device=dev), zero_zg, no_star,
                                                 torch.ones(K, device=dev), torch.zeros(K, device=dev), torch.zeros(K, device=dev))
                else:
                    far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
                    g_ctx = model.build_goal_ctx(torch.ones(K, dtype=torch.long, device=dev), torch.zeros(K, 24, device=dev), far_f, zero_zg, no_star,
                                                 torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                th_t, mg_t, btn_t = model.sample_chunks_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, z_scale=1.1 + 0.3 * it, temp_btn=0.35, temp_dir=0.35, n_mean_first=2)
            th_np, mg_np, btn_np = th_t[:, :exec_steps].float().cpu().numpy(), mg_t[:, :exec_steps].float().cpu().numpy(), btn_t[:, :exec_steps].float().cpu().numpy()
            btn_bits = (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
            I_cur = s_np["gi"]
            for s0, s1 in ((0, 6), (6, exec_steps)):
                cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                pad_sub = E.world_to_pad(th_np[:, s0:s1], mg_np[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
                I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
                if hbuf is not None:
                    hbuf.push_chunk(I_sub, F_sub, pad_sub)
                I_cur = I_sub[:, -1]
                if check_hit(I_sub, F_sub):
                    break
            if passed:
                break
        if passed:
            break

    # Pass 2: TRUE 1-Frame Closed-Loop Precision Head + 24f Elite Beam Reseeding
    # (Preserves SM64's exact 5f wall-kick rising edge & chains consecutive frame-exact leaps/wall-kicks!)
    if not passed and use_prec1f:
        for it in range(2):
            pool.load(slots, [h0] * K)
            hbuf = make_hbuf()
            for t in range(0, H_win + 12):
                s_np = pool.read(slots)
                if hbuf is not None:
                    s_np = hbuf.attach(s_np)
                keys = [k for k in BV8.STATE_KEYS + BV8.TEMP_STATE_KEYS if k in s_np]
                s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in keys}
                pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
                yaw_a = s_t["gi"][:, G["yaw"]]
                pp = s_t["pad_prev"]
                pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
                pos_np = pos_a.float().cpu().numpy()
                wps_np = np.zeros((K, 4, 3), dtype=np.float32)
                j_prog = np.zeros(K, dtype=np.int32)
                for k in range(K):
                    j = int(np.argmin(np.linalg.norm(ref_pos - pos_np[k], axis=-1)))
                    j_prog[k] = j
                    for oi, off in enumerate((4, 10, 18, 32)):
                        wps_np[k, oi] = ref_pos[min(len(ref_pos) - 1, j + off)]
                with torch.autocast("cuda", torch.bfloat16):
                    za, ha, _ = model.encode_state(s_t)
                    wp_f = BV8.dense_wp_vec(pos_a, yaw_a, torch.from_numpy(wps_np).to(dev))
                    g_ctx = model.build_goal_ctx(torch.zeros(K, dtype=torch.long, device=dev), wp_f, torch.zeros(K, 12, device=dev), zero_zg, no_star,
                                                 torch.ones(K, device=dev), torch.zeros(K, device=dev), torch.zeros(K, device=dev))
                    th1, mg1, btn1 = model.sample_step1f_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, temp_btn=0.45 + 0.25 * it, temp_dir=0.40 + 0.20 * it, n_greedy=3)
                th_np = th1.float().cpu().numpy()[:, None]
                mg_np = mg1.float().cpu().numpy()[:, None]
                btn_np = btn1.float().cpu().numpy()
                bb = ((btn_np[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_np[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_np[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN)[:, None]
                cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                pad_sub = E.world_to_pad(th_np, mg_np, bb, cam_rad)
                I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
                if hbuf is not None:
                    hbuf.push_chunk(I_sub, F_sub, pad_sub)
                if check_hit(I_sub, F_sub):
                    reason = "1F_" + reason
                    break
                # 24-frame Elite Beam Reseeding: clone top-6 advancing arms across all 24 slots!
                if t > 0 and (t % 24 == 23) and t < H_win - 12:
                    p_cur = np.stack([F_sub[:, 0, CF_PX], F_sub[:, 0, CF_PY], F_sub[:, 0, CF_PZ]], -1)
                    alive = (I_sub[:, 0, CI_LEVEL] == req_lv)
                    d_tgt = np.linalg.norm(p_cur - ref_pos[-1][None, :], axis=-1)
                    d_ref = np.linalg.norm(p_cur - ref_pos[np.minimum(len(ref_pos) - 1, j_prog)], axis=-1)
                    sc = np.where(alive, 12.0 * j_prog - 0.5 * d_ref - 0.35 * d_tgt, -1e9)
                    elites = [int(i) for i in np.argsort(-sc)[:6] if alive[i]]
                    if elites:
                        hs_e = pool.save(elites)
                        src = [elites[k % len(elites)] for k in range(K)]
                        pool.load(slots, [hs_e[k % len(hs_e)] for k in range(K)])
                        pool.free(hs_e)
                        if hbuf is not None:
                            hbuf.reorder(src)
            if passed:
                break

    pool.free([h0])
    return dict(passed=passed, reason=reason, best_dist=round(best_dist, 0), secs=round(time.time() - t0, 2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v8_1.pt"))
    ap.add_argument("--no-1f", action="store_true")
    ap.add_argument("--with-niche", action="store_true", help="Also evaluate Backbone + NicheTrickPolicy portfolio union!")
    args = ap.parse_args()

    dev = torch.device("cuda")
    model, sch, ck = BV8.load_backbone_v8(args.ckpt, dev)
    ww = niche_pol = None
    if args.with_niche:
        import wr_policy as WRP
        from warpweave_v3 import WarpWeaveV3
        from train_niche_tricks import rollout_niche_closed
        ww = WarpWeaveV3(os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"), os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"))
        pool = ww.pool
        nck = torch.load(os.path.join(E.CKPT_DIR, "niche_trick_policy.pt"), map_location=dev, weights_only=False)
        ncfg = nck["cfg"]
        niche_pol = WRP.WRTrackPolicy(ncfg["n_actions"], d=ncfg["d"], layers=ncfg["layers"]).to(dev)
        niche_pol.load_state_dict(nck["model"])
        niche_pol.eval()
    else:
        pool = E.make_pool(28, threads=14)
    tas_p = os.path.join(E.V2, "ref/tas/full-70star-U.m64")
    wins, pads, I_all, F_all = mine_tricks_from_tas(pool, tas_p, max_frames=80_000, max_per_cat=5)

    by_cat = collections.defaultdict(lambda: dict(n=0, v8_pass=0, port_pass=0))
    t0 = time.time()
    cname = os.path.basename(args.ckpt)
    print(f"=== BACKBONE ({cname}) ON {len(wins)} HELD-OUT 70-STAR BLINDSPOT WINDOWS ===", flush=True)
    for w in wins:
        r = test_v8_window(pool, model, sch, dev, pads, I_all, F_all, w, K=24, use_prec1f=not args.no_1f)
        p_ok = r["passed"]
        n_tag = ""
        if args.with_niche and not p_ok:
            f_s, f_e = w["f_start"], w["f_end"]
            H_win = f_e - f_s
            ref_pos = np.stack([F_all[f_s:f_e + 1, CF_PX], F_all[f_s:f_e + 1, CF_PY], F_all[f_s:f_e + 1, CF_PZ]], -1)
            tgt_pos = ref_pos[-1]
            req_stars, req_save, req_lv = int(I_all[f_e, CI_STARS]), int(I_all[f_e, CI_SAVE]), int(I_all[f_e, CI_LEVEL])
            need_star = req_stars > int(I_all[f_s, CI_STARS])
            need_save = (req_save & (~int(I_all[f_s, CI_SAVE]))) != 0
            h0 = pool.replay(0, pads[:f_s + 1])
            node = dict(handle=h0, I_row=I_all[f_s], F_row=F_all[f_s], pads=pads[max(0, f_s - 1):f_s + 1])
            for tb_t, td_t in ((0.45, 0.50), (0.70, 0.75), (0.95, 1.0), (0.55, 0.60)):
                _, Is, Fs = rollout_niche_closed(ww, niche_pol, node, ref_pos, K=24, H=H_win + 8, temp_btn=tb_t, temp_dir=td_t)
                pos_all = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
                dists = np.linalg.norm(pos_all - tgt_pos[None, None, :], axis=-1)
                if need_star and ((Is[:, :, CI_STARS] >= req_stars) & ((Is[:, :, CI_SAVE] & req_save) == req_save)).any():
                    p_ok, n_tag = True, "+NICHE(STAR)"; break
                elif need_save and ((Is[:, :, CI_SAVE] & req_save) == req_save).any():
                    p_ok, n_tag = True, "+NICHE(MS)"; break
                elif not need_star and not need_save and ((dists < 260.0) & ((Is[:, :, CI_SAVE] & req_save) == req_save) & (Is[:, :, CI_LEVEL] == req_lv)).any():
                    p_ok, n_tag = True, f"+NICHE({dists.min():.0f}u)"; break
            pool.free([h0])
        by_cat[w["cat"]]["n"] += 1
        by_cat[w["cat"]]["v8_pass"] += int(r["passed"])
        by_cat[w["cat"]]["port_pass"] += int(p_ok)
        st = f"PASS({r['reason']})" if r["passed"] else (f"PORT({n_tag})" if p_ok else f"FAIL(d={r['best_dist']:.0f}u)")
        print(f"  [{w['cat']:22s}] {w['desc']:36s} | {cname:18s}: {st:22s} ({r['secs']}s)", flush=True)

    print(f"\n=== {cname} BLINDSPOT SUMMARY ({time.time()-t0:.1f}s total) ===")
    tot_n = tot_p = tot_u = 0
    for cat in sorted(by_cat):
        d = by_cat[cat]
        tot_n += d["n"]; tot_p += d["v8_pass"]; tot_u += d["port_pass"]
        extra = f" | Portfolio: {d['port_pass']:2d}/{d['n']:<2d} ({100*d['port_pass']/d['n']:4.0f}%)" if args.with_niche else ""
        print(f"  {cat:24s}: {d['v8_pass']:2d}/{d['n']:<2d} ({100*d['v8_pass']/d['n']:4.0f}%){extra}")
    extra_t = f" | Portfolio: {tot_u:2d}/{tot_n:<2d} ({100*tot_u/max(1,tot_n):4.0f}%)" if args.with_niche else ""
    print(f"  {'TOTAL':24s}: {tot_p:2d}/{tot_n:<2d} ({100*tot_p/max(1,tot_n):4.0f}%){extra_t}")
    with mlf.start_run("taswm-blindspots", f"{cname.replace('.pt','')}_36windows", dict(ckpt=args.ckpt, step=ck.get("step"), with_niche=args.with_niche)):
        mlf.log_metrics(dict(v8_pass_rate=tot_p / max(1, tot_n), v8_passed=tot_p, port_pass_rate=tot_u / max(1, tot_n), port_passed=tot_u, total=tot_n))
        for cat, d in by_cat.items():
            mlf.log_metrics({f"{cat}_v8": d["v8_pass"] / d["n"]})


if __name__ == "__main__":
    main()
