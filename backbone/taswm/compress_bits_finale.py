"""0%-GPU Savestate-Fork (TechForge) + ga.rs Micro-GA Finale Compressor (`compress_bits_finale.py`).

Uses ZERO GPU (keeps live viewer `:8092` 100% idle/responsive!) and abuses `sm64env` instant savestates
via `rollout_techforge_multi` (16f speculative rollback + 12 state-reactive 30Hz SM64 speedrun skills +
1f wall-kick reflex) + 4-gen CPU `ga.rs` Micro-GA to compress the TWO final gameplay segments of
`warpweave_120star_v13_verified.m64` (724,983f, already -256f verified from Frame 0):
  1. `L21 (BitS) -> L34 (Bowser 3)` (`9,310f`, stars=120->120) — backward-DP staged from late checkpoints!
  2. `L6 (Castle) -> L21 (BitS)` (`2,227f`, stars=120->120) — direct sprint to the BitS pipe with phase alignment!

EVERY single commit passes a ZERO-TRUST POWER-ON AUDIT from Frame 0 through all 120 stars, 2 keys,
`save_flags`, and the authentic credits sequence (`{9, 24, 12} -> L16`).
"""
import os
import sys
import time
import numpy as np

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

import env as E
import mlf
from evo_live_server import _eval_gamma_chop, _micro_ga_refine_4tip, GA_GAMMAS
from techforge import rollout_techforge_multi
from warpweave import (
    CI_ACTION, CI_AREA, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS,
    CF_PX, CF_PY, CF_PZ,
)


def extract_landmarks(pos_seg: np.ndarray, ctrl_seg: np.ndarray, step_u: float = 650.0) -> list:
    """Extract clean loop-free monotonically-advancing 3D checkpoints from segment start to exit."""
    N = len(pos_seg)
    kept = [N - 1]
    cur = N - 1
    while cur > 0:
        dists = np.linalg.norm(pos_seg[:cur] - pos_seg[cur][None, :], axis=-1)
        near = np.flatnonzero((dists < 340.0) & ctrl_seg[:cur])
        if len(near) > 0 and near[0] < cur - 24:
            cur = int(near[0])
        nxt = cur - 1
        while nxt > 0 and float(np.linalg.norm(pos_seg[nxt] - pos_seg[cur])) < step_u:
            nxt -= 1
        while nxt > 0 and not ctrl_seg[nxt]:
            nxt -= 1
        if nxt > 12:
            kept.append(nxt)
        cur = nxt
    kept.reverse()
    return [pos_seg[i].astype(np.float32) for i in kept]


def solve_seg_savefork(pool, h_start, I0, F0, lv0: int, target_lv: int, landmarks: list,
                       max_waves: int = 160, seed: int = 2026):
    """0%-GPU SaveFork + 4-gen CPU `ga.rs` Micro-GA landmark-guided frontier search for `lv0 -> target_lv`!"""
    rng = np.random.default_rng(seed)
    K = 24
    H_use = 96
    n_lm = len(landmarks)
    exit_xyz = landmarks[-1]

    def lm_progress(p: np.ndarray):
        ds = [float(np.linalg.norm(p - lm)) for lm in landmarks]
        best_i = int(np.argmin(ds))
        tgt_i = min(n_lm - 1, best_i + 1) if ds[best_i] < 520.0 else best_i
        rem = float(np.linalg.norm(p - landmarks[tgt_i]))
        for j in range(tgt_i, n_lm - 1):
            rem += float(np.linalg.norm(landmarks[j + 1] - landmarks[j]))
        return tgt_i, rem

    def cell_key(Ir, Fr):
        g = int((int(Ir[CI_ACTION]) & 0x00000800) == 0)
        return (int(Ir[CI_LEVEL]), int(Ir[CI_AREA]), g, int(Fr[CF_PX] // 180), int(Fr[CF_PY] // 120), int(Fr[CF_PZ] // 180))

    start_xyz = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    ti0, rem0 = lm_progress(start_xyz)
    ck0 = cell_key(I0, F0)
    pool.load([0], [h_start])
    h_root = pool.save([0])[0]
    frontier = {
        ck0: dict(
            ck=ck0, frame=0, dist=rem0, lm_i=ti0, gamma_fit=0.0, visits=0,
            pos=start_xyz.copy(), I_row=I0.copy(), F_row=F0.copy(),
            pads=np.zeros(0, dtype=np.uint32), handle=h_root,
        )
    }

    best_pads = None
    best_frames = 10**9
    best_rem = rem0
    t0 = time.time()

    for wv in range(1, max_waves + 1):
        nodes = list(frontier.values())
        rems = np.array([n["dist"] for n in nodes], dtype=np.float64)
        frames = np.array([n["frame"] for n in nodes], dtype=np.float64)
        vis = np.array([n["visits"] for n in nodes], dtype=np.float64)
        gfits = np.array([n["gamma_fit"] for n in nodes], dtype=np.float64)
        ys = np.array([n["pos"][1] for n in nodes], dtype=np.float64)
        lms = np.array([n["lm_i"] for n in nodes], dtype=np.float64)

        budget_ok = (frames < best_frames - 24) if best_pads is not None else np.ones(len(nodes), dtype=bool)
        if not budget_ok.any():
            break

        def pick_min(sc, ex):
            sc2 = np.where(budget_ok, sc, 1e12).copy()
            for e in ex:
                if len(nodes) > len(ex):
                    sc2[e] = 1e12
            return int(np.argmin(sc2))

        picked, parent_nodes, tip_targets = [], [], []

        # Tip 0: Strict Polyline-Remaining Leader
        i0 = pick_min(rems - 25.0 * gfits + 1.2 * frames + 260.0 * vis, picked)
        picked.append(i0); parent_nodes.append(nodes[i0]); tip_targets.append(landmarks[nodes[i0]["lm_i"]].copy())

        # Tip 1: Highest Landmark Index / Highest Y climber!
        i1 = pick_min(-1400.0 * lms - 0.6 * ys + 340.0 * vis, picked)
        picked.append(i1); parent_nodes.append(nodes[i1])
        tip_targets.append(landmarks[min(n_lm - 1, nodes[i1]["lm_i"] + (1 if rng.random() < 0.4 else 0))].copy())

        # Tip 2: Least-visited fast advancing leaf
        i2 = pick_min(rems + 900.0 * vis + 1.0 * frames, picked)
        picked.append(i2); parent_nodes.append(nodes[i2]); tip_targets.append(landmarks[nodes[i2]["lm_i"]].copy())

        # Tip 3: Frontier diversity near leading landmarks
        front_lm = int(lms.max())
        i3 = pick_min(np.abs(lms - max(0, front_lm - int(rng.integers(0, 3)))) * 1400.0 + 450.0 * vis + rng.normal(0, 200, len(nodes)), picked)
        picked.append(i3); parent_nodes.append(nodes[i3]); tip_targets.append(landmarks[nodes[i3]["lm_i"]].copy())

        for nd in parent_nodes:
            nd["visits"] += 1

        M = len(parent_nodes)
        targets_K = np.stack([tip_targets[k % M] for k in range(K)], 0).astype(np.float32)
        wseed = int(rng.integers(1, 10_000_000))

        # 0%-GPU SaveFork (16f speculative savestate rollback + 12 30Hz SM64 speedrun skills + 1f WK reflex!)
        Is, Fs, pads, p_idx, _ = rollout_techforge_multi(pool, parent_nodes, targets_K, K=K, H=H_use, seed=wseed, no_goal=False)
        pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        same_lv = (Is[:, :, CI_LEVEL] == lv0)
        d0_x = np.array([float(np.linalg.norm(parent_nodes[p_idx[k]]["pos"] - targets_K[k])) for k in range(K)], dtype=np.float64)
        dists_x = np.where(same_lv, np.linalg.norm(pos - targets_K[:, None, :], axis=-1), 1e9)
        gfits_x, tstars_x, V_x = _eval_gamma_chop(dists_x, same_lv, d0_x, gammas=GA_GAMMAS, regret_n=18, return_curves=True)

        # + 3-gen CPU `ga.rs` Micro-GA refinement!
        Is, Fs, pads, _, _, _, gfits_x, tstars_x, V_x, _ = _micro_ga_refine_4tip(
            pool, parent_nodes, p_idx, targets_K, exit_xyz, lv0,
            Is, Fs, pads, d0_x, d0_x, gfits_x, tstars_x, gfits_x, tstars_x, rng, n_gens=3,
        )
        pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        same_lv = (Is[:, :, CI_LEVEL] == lv0)

        # Check if ANY arm reached `target_lv`!
        hit = (Is[:, :, CI_LEVEL] == target_lv)
        if hit.any():
            for k in np.flatnonzero(hit.any(axis=1)):
                t_hit = int(np.flatnonzero(hit[k])[0])
                nd_k = parent_nodes[p_idx[k]]
                f_tot = nd_k["frame"] + t_hit + 1
                if f_tot < best_frames:
                    best_frames = f_tot
                    best_pads = np.concatenate([nd_k["pads"], pads[k, :t_hit + 1]]).astype(np.uint32)
                    print(f"  [SaveFork-SOLVE L{lv0}->L{target_lv} wv={wv:3d} | {time.time()-t0:5.1f}s] HIT L{target_lv} IN {best_frames:,d}f!!", flush=True)

        # Insert advancing frontier cells!
        new_cands = {}
        for k in range(K):
            nd_k = parent_nodes[p_idx[k]]
            cand_ts = set(range(15, H_use, 16))
            for gi in range(len(GA_GAMMAS)):
                cand_ts.add(int(tstars_x[gi, k]))
            for t in cand_ts:
                if t < 4 or t >= H_use or not same_lv[k, t] or int(Is[k, t, CI_CTRL]) != 1 or int(Is[k, t, CI_PMODE]) != 0:
                    continue
                f_abs = nd_k["frame"] + t + 1
                if f_abs >= best_frames - 12:
                    continue
                ck = cell_key(Is[k, t], Fs[k, t])
                old = frontier.get(ck)
                if old is not None and old["frame"] <= f_abs:
                    continue
                ti_t, rem_t = lm_progress(pos[k, t])
                if rem_t < best_rem:
                    best_rem = rem_t
                disc_p = float(0.99 ** min(nd_k["frame"], 1500))
                gf_kt = float(nd_k["gamma_fit"]) + disc_p * float(max(V_x[0, k, t], V_x[1, k, t]))
                prev = new_cands.get(ck)
                if prev is None or f_abs < prev[0]:
                    new_cands[ck] = (f_abs, rem_t, ti_t, k, t, gf_kt)

        if new_cands:
            items = list(new_cands.items())
            by_rem = sorted(items, key=lambda kv: kv[1][1])[:10]
            by_lm = sorted(items, key=lambda kv: (-kv[1][2], kv[1][1]))[:6]
            by_y = sorted(items, key=lambda kv: -float(pos[kv[1][3], kv[1][4], 1]))[:4]
            by_gam = sorted(items, key=lambda kv: -kv[1][5])[:4]
            picks = {}
            for ck, tup in by_rem + by_lm + by_y + by_gam:
                picks[ck] = tup

            by_len = {}
            to_free = []
            for ck, tup in picks.items():
                by_len.setdefault(tup[4] + 1, []).append((ck, *tup))
            for _, grp in by_len.items():
                for i0_g in range(0, len(grp), K):
                    sub = grp[i0_g:i0_g + K]
                    sl_ids = list(range(len(sub)))
                    hs_in = [parent_nodes[p_idx[x[4]]]["handle"] for x in sub]
                    arr = np.stack([pads[x[4], :x[5] + 1] for x in sub], 0).astype(np.uint32)
                    pool.load(sl_ids, hs_in)
                    pool.wm_rollout(sl_ids, arr)
                    hs_l = pool.save(sl_ids)
                    for (ck, f_abs, rem_t, ti_t, k, t, gf_kt), hs in zip(sub, hs_l):
                        nd_k = parent_nodes[p_idx[k]]
                        old = frontier.get(ck)
                        if old is not None:
                            to_free.append(old["handle"])
                        frontier[ck] = dict(
                            ck=ck, frame=f_abs, dist=rem_t, lm_i=ti_t, gamma_fit=gf_kt, visits=0,
                            pos=pos[k, t].copy(), I_row=Is[k, t].copy(), F_row=Fs[k, t].copy(),
                            pads=np.concatenate([nd_k["pads"], pads[k, :t + 1]]),
                            handle=hs,
                        )
            if to_free:
                pool.free(to_free)

        if len(frontier) > 520:
            all_k = list(frontier.keys())
            keep = set(sorted(all_k, key=lambda c: frontier[c]["dist"])[:180])
            keep.update(sorted(all_k, key=lambda c: (-frontier[c]["lm_i"], frontier[c]["dist"]))[:120])
            keep.update(sorted(all_k, key=lambda c: -float(frontier[c]["pos"][1]))[:100])
            rest = [c for c in all_k if c not in keep]
            rest.sort(key=lambda c: (frontier[c]["visits"], frontier[c]["frame"]))
            for ev in rest[120:]:
                pool.free([frontier[ev]["handle"]])
                del frontier[ev]

        if wv % 20 == 0:
            max_lm = max(n["lm_i"] for n in frontier.values())
            max_y = max(n["pos"][1] for n in frontier.values())
            print(
                f"  [L{lv0}->L{target_lv} wv={wv:3d}/{max_waves} | {time.time()-t0:5.1f}s] frontier={len(frontier):3d} | "
                f"lm={max_lm:2d}/{n_lm-1} | best_rem={best_rem:6.0f}u | maxY={max_y:5.0f} | solved={best_frames if best_pads is not None else 'no'}",
                flush=True,
            )
            if best_pads is not None and wv >= 40:
                break

    for n in frontier.values():
        pool.free([n["handle"]])
    return best_pads, best_frames


def main():
    in_movie = os.path.join(E.RUNS_DIR, "warpweave_120star_v13_verified.m64")
    out_movie = in_movie
    pool = E.make_pool(28, threads=12)

    orig_pads = E.read_movie(in_movie)
    orig_len = len(orig_pads)
    print(f"=== 0%-GPU SAVEFORK FINALE COMPRESSOR on {os.path.basename(in_movie)} ({orig_len:,d}f) ===", flush=True)

    pool.reset([0])
    I_gt, F_gt, _ = pool.wm_rollout([0], orig_pads[None].astype(np.uint32))
    I_gt, F_gt = I_gt[0], F_gt[0]
    I_end = I_gt[-1].copy()
    lv = I_gt[:, CI_LEVEL]
    chgs = np.flatnonzero(lv[1:] != lv[:-1]) + 1

    # Locate BOTH `L21 -> L34` AND `L6 -> L21` right before credits!
    s_l6 = e_l6 = s_l21 = e_l21 = None
    for j in range(len(chgs) - 1):
        s0, c = int(chgs[j]), int(chgs[j + 1])
        if s0 > 690000 and int(lv[s0]) == 6 and int(lv[c]) == 21:
            s_l6, e_l6 = s0, c
        if s0 > 690000 and int(lv[s0]) == 21 and int(lv[c]) == 34:
            s_l21, e_l21 = s0, c

    print(f"    L6->L21 : [{s_l6:,d}..{e_l6:,d}] dur={e_l6-s_l6:,d}f | L21->L34: [{s_l21:,d}..{e_l21:,d}] dur={e_l21-s_l21:,d}f", flush=True)

    cur_pads = orig_pads.copy()
    cur_e21 = e_l21
    cur_e6 = e_l6
    total_saved = 0

    def try_commit(stage_name: str, t_start: int, seg_end: int, best_pads: np.ndarray, h_st):
        nonlocal cur_pads, cur_e21, cur_e6, total_saved
        tail = cur_pads[seg_end + 1:]
        for wait_f in (0, 1, 2, 3, 4, 5, 6, 7, 8):
            mid_p = best_pads if wait_f == 0 else np.concatenate([best_pads[:-1], np.zeros(wait_f, np.uint32), best_pads[-1:]])
            cand = np.concatenate([cur_pads[:t_start + 1], mid_p, tail]).astype(np.uint32)
            saved = len(cur_pads) - len(cand)
            if saved <= 0:
                continue
            pool.load([0], [h_st])
            Ic, _, _ = pool.wm_rollout([0], cand[None, t_start + 1:].astype(np.uint32))
            rc = Ic[0, -1]
            tlv = set(int(x) for x in Ic[0, -8000:, CI_LEVEL])
            ok1 = (
                int(rc[CI_STARS]) >= int(I_end[CI_STARS])
                and int(rc[CI_KEYS]) >= int(I_end[CI_KEYS])
                and ((int(rc[CI_SAVE]) & int(I_end[CI_SAVE])) == int(I_end[CI_SAVE]))
                and int(rc[CI_LEVEL]) == int(I_end[CI_LEVEL])
                and ({9, 24, 12}.issubset(tlv))
            )
            print(f"    [{stage_name}] wait=+{wait_f}f (save=-{saved:,d}f): Tier-1={ok1} (end_lv={int(rc[CI_LEVEL])}, stars={int(rc[CI_STARS])})", flush=True)
            if ok1:
                print(f"    [{stage_name}] Running ZERO-TRUST FRAME-0 POWER-ON AUDIT...", flush=True)
                pool.reset([0])
                Ifull, _, _ = pool.wm_rollout([0], cand[None].astype(np.uint32))
                rf = Ifull[0, -1]
                tlv2 = set(int(x) for x in Ifull[0, -8000:, CI_LEVEL])
                ok_full = (
                    int(rf[CI_STARS]) >= int(I_end[CI_STARS])
                    and int(rf[CI_KEYS]) >= int(I_end[CI_KEYS])
                    and ((int(rf[CI_SAVE]) & int(I_end[CI_SAVE])) == int(I_end[CI_SAVE]))
                    and int(rf[CI_LEVEL]) == int(I_end[CI_LEVEL])
                    and ({9, 24, 12}.issubset(tlv2))
                )
                if ok_full:
                    cur_pads = cand
                    if seg_end == cur_e21:
                        cur_e21 -= saved
                    elif seg_end == cur_e6:
                        cur_e6 -= saved
                        cur_e21 -= saved
                    total_saved += saved
                    E.write_movie(out_movie, cur_pads, header_from=in_movie)
                    print(
                        f"\n==> NEW VERIFIED 120-STAR CREDITS RECORD on warpweave_120star_v13_verified.m64: "
                        f"{orig_len:,d}f -> {len(cur_pads):,d}f (STAGE=-{saved:,d}f, TOTAL SAVED=-{total_saved:,d}f)!!",
                        flush=True,
                    )
                    with mlf.start_run("taswm-compress-120star", f"savefork_{stage_name}", dict(wait_f=wait_f)):
                        mlf.log_metrics(dict(orig_frames=orig_len, new_frames=len(cur_pads), stage_saved=saved, total_saved=total_saved))
                    return True
        return False

    # STAGE A: Compress late L21 (BitS) -> L34 (Bowser 3) using 0%-GPU SaveFork!
    pos_21 = np.stack([F_gt[s_l21:e_l21, CF_PX], F_gt[s_l21:e_l21, CF_PY], F_gt[s_l21:e_l21, CF_PZ]], -1)
    ctrl_21 = (I_gt[s_l21:e_l21, CI_CTRL] == 1) & (I_gt[s_l21:e_l21, CI_PMODE] == 0)
    for rel_off in (8200, 7400, 6000, 4800):
        if rel_off >= (cur_e21 - s_l21) - 250:
            continue
        cand_c = np.flatnonzero(ctrl_21[rel_off:])
        if len(cand_c) == 0:
            continue
        t_rel = rel_off + int(cand_c[0])
        t_start = s_l21 + t_rel
        rem_orig = cur_e21 - t_start
        lms = extract_landmarks(pos_21[t_rel:], ctrl_21[t_rel:], step_u=600.0)
        print(f"\n--- Stage L21@{t_rel} (frame {t_start:,d}, orig_rem={rem_orig:,d}f, {len(lms)} lms -> L34) ---", flush=True)
        pool.reset([0])
        Ip0, Fp0, _ = pool.wm_rollout([0], cur_pads[None, :t_start + 1].astype(np.uint32))
        h_st = pool.save([0])[0]
        bp, bf = solve_seg_savefork(pool, h_st, Ip0[0, -1].copy(), Fp0[0, -1].copy(), 21, 34, lms, max_waves=140, seed=777 + t_rel)
        if bp is not None and bf < rem_orig - 16:
            try_commit(f"L21_{t_rel}", t_start, cur_e21, bp, h_st)
        pool.free([h_st])

    # STAGE B: Compress L6 (Castle 3F) -> L21 (BitS) (`2,227f` -> target ~700f = -1,500f!)
    pos_6 = np.stack([F_gt[s_l6:e_l6, CF_PX], F_gt[s_l6:e_l6, CF_PY], F_gt[s_l6:e_l6, CF_PZ]], -1)
    ctrl_6 = (I_gt[s_l6:e_l6, CI_CTRL] == 1) & (I_gt[s_l6:e_l6, CI_PMODE] == 0)
    first_c6 = int(np.flatnonzero(ctrl_6)[0])
    t_start6 = s_l6 + first_c6
    rem_orig6 = cur_e6 - t_start6
    lms6 = extract_landmarks(pos_6[first_c6:], ctrl_6[first_c6:], step_u=600.0)
    print(f"\n--- Stage L6->L21 (frame {t_start6:,d}, orig_rem={rem_orig6:,d}f, {len(lms6)} lms -> L21) ---", flush=True)
    pool.reset([0])
    Ip6, Fp6, _ = pool.wm_rollout([0], cur_pads[None, :t_start6 + 1].astype(np.uint32))
    h_st6 = pool.save([0])[0]
    bp6, bf6 = solve_seg_savefork(pool, h_st6, Ip6[0, -1].copy(), Fp6[0, -1].copy(), 6, 21, lms6, max_waves=140, seed=999)
    if bp6 is not None and bf6 < rem_orig6 - 16:
        try_commit("L6_L21", t_start6, cur_e6, bp6, h_st6)
    pool.free([h_st6])

    print(f"\n[SAVEFORK FINALE DONE] Total verified saved = -{total_saved:,d}f ({orig_len:,d}f -> {len(cur_pads):,d}f)", flush=True)


if __name__ == "__main__":
    main()
