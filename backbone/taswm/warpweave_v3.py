"""WarpWeave v3.1: Monotonic Directional Backbone Scattershot + Gap-Driven Propagation + Ukikipedia TAS Tech!

Core architectural principles:
1. Objectives & seed trajectories are DIRECTIONS in state space (RRT philosophy):
   Every improved intermediate state along every exact rollout is inserted into the frontier.
2. Zero Bucket-Collision Overwrites (no hardcoded boss/switch schemas):
   - Local-window forward projection [node.pt_idx .. node.pt_idx + 14] prevents early-route and
     late-route states from colliding on loops or boss fights (e.g., before vs. after grabbing King Bob-omb!).
   - Phase key includes dynamic interaction state: (pt_bin, h_bin, level, area, holding, red_coins, stars, keys).
3. Gap-Driven Selection & Soft-Funnel Cascade Propagation (inspired by venturi + dense PD tracking):
   - Tracks `lead(pi) = ref_frame(pi) - best_frame(pi)` along the backbone.
   - Prioritizes frontier nodes where a lead exists but hasn't propagated downstream (`lead(pi) - lead(pi+6)`).
   - Propagates leads via BOTH verbatim suffix splice AND Closed-Loop Pure-Pursuit PD bridges (preserving
     C-buttons & action rhythm) + exact `a_mash_cushion` star-dance / painting-warp / save-menu completion!
4. HyperMarioWM + ComboProposer + Ukikipedia TAS Tech:
   - 256 shots/iter: ComboProposer modes 0..4 + Ukikipedia primitives (Dive-Slide->Rollout->Jump-Kick slope surf,
     Crouch->Slide-Kick->Rollout, Slope/Stair/Ceiling BLJ, Firsty Wall-Kick, Long-Jump chain, Triple-Jump).
   - 614k steps/s HyperMarioWM plain screening -> QD-diverse selection -> Hybrid BPTT stick polish -> 14-thread sm64env.
"""
import argparse
import json
import math
import os
import time
import numpy as np
import torch

import env as E
import geo_phys as GP
import hyper_wm as HWM
import combo_proposer as CP
import mlf
from warpweave import (
    CI_ACT, CI_ACTION, CI_AREA, CI_CAM, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_FWD, CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ,
    a_mash_cushion, bptt_polish, closed_loop_pursuit_bridges, find_goal_frame, make_goal_spec,
    rollout_world_closed_cam, splice_and_verify_full_movie,
)

CF_FNY = E.cf("floor_ny")
CI_HAS_WALL = E.ci("has_wall")
CI_HOLDING = E.ci("holding")
CI_RED_COINS = E.ci("red_coins")


def ukikipedia_tech_shots(goal_yaw: float, mario_yaw: float, floor_ny: float, has_wall: bool, H: int, n_shots: int, rng: np.random.Generator):
    """Structured TAS movement primitives from Ukikipedia (including tricks without explicit RRT objectives):
      0: Long-jump chain (Z+A every 15-22f, ~48 u/f)
      1: Dive -> Rollout chain (B then A on land, ~45-55 u/f)
      2: Crouch-Slide -> Slide-Kick -> Rollout (Z, B, A — 85-95 u/f on slopes/flat!)
      3: Dive-Slide slope accel -> Rollout -> Landing Jump-Kick (A+B short stick) -> Double Jump (90-104 u/f!)
      4: Slope / Stair / Ceiling BLJ (backward yaw, Z held, 1-frame A mash!)
      5: Firsty Wall-Kick / Triple-Jump vertical climb!
      6: Pure sprint + single/double jump (cleanest for precise doors/paintings/stars/ledges!)
      7: Hyperspeed Jump-Kick / VSC Dive-Recover burst!
    """
    th = np.zeros((n_shots, H), dtype=np.float32)
    mg = np.ones((n_shots, H), dtype=np.float32)
    btn = np.zeros((n_shots, H, 3), dtype=np.float32)

    steep = (0.01 < floor_ny < 0.90)
    for i in range(n_shots):
        if steep and i % 3 == 0:
            kind = int(rng.choice([2, 3, 4, 7]))
        elif has_wall and i % 4 == 0:
            kind = 5
        else:
            kind = i % 8

        ang_jit = float(rng.uniform(-0.20, 0.20))
        y_tgt = goal_yaw + ang_jit
        phase = int(rng.integers(0, 5))

        if kind == 0:
            th[i, :] = y_tgt
            per = int(rng.integers(15, 22))
            for t in range(phase, H, per):
                btn[i, t:min(H, t + 2), 2] = 1.0
                btn[i, min(H - 1, t + 1):min(H, t + 4), 0] = 1.0
        elif kind == 1:
            th[i, :] = y_tgt
            per = int(rng.integers(13, 21))
            dt_r = int(rng.integers(4, 8))
            for t in range(phase, H, per):
                btn[i, t:min(H, t + 2), 1] = 1.0
                if t + dt_r < H:
                    btn[i, t + dt_r:min(H, t + dt_r + 3), 0] = 1.0
        elif kind == 2:
            th[i, :] = y_tgt
            per = int(rng.integers(15, 23))
            for t in range(phase, H, per):
                btn[i, t:min(H, t + 2), 2] = 1.0
                if t + 1 < H:
                    btn[i, t + 1:min(H, t + 3), 1] = 1.0
                if t + 9 < H:
                    btn[i, t + 9:min(H, t + 12), 0] = 1.0
        elif kind == 3:
            th[i, :] = y_tgt
            btn[i, phase:min(H, phase + 2), 1] = 1.0
            r_t = min(H - 1, phase + int(rng.integers(7, 15)))
            btn[i, r_t:min(H, r_t + 3), 0] = 1.0
            jk_t = min(H - 1, r_t + int(rng.integers(5, 11)))
            btn[i, jk_t:min(H, jk_t + 2), 0] = 1.0
            btn[i, jk_t:min(H, jk_t + 2), 1] = 1.0
            mg[i, jk_t:min(H, jk_t + 2)] = 0.55
            dj_t = min(H - 1, jk_t + int(rng.integers(4, 8)))
            btn[i, dj_t:min(H, dj_t + 6), 0] = 1.0
        elif kind == 4:
            th[i, :] = goal_yaw + math.pi + float(rng.uniform(-0.18, 0.18))
            btn[i, phase:, 2] = 1.0
            btn[i, phase::2, 0] = 1.0
        elif kind == 5:
            th[i, :] = y_tgt
            if i % 2 == 0:
                wk_f = min(H - 4, phase + int(rng.integers(5, 14)))
                th[i, wk_f:] = y_tgt + math.pi + float(rng.uniform(-0.3, 0.3))
                btn[i, phase:min(H, phase + 5), 0] = 1.0
                btn[i, wk_f:min(H, wk_f + 3), 0] = 1.0
            else:
                t = phase
                for _ in range(3):
                    if t >= H:
                        break
                    btn[i, t:min(H, t + 5), 0] = 1.0
                    t += int(rng.integers(9, 15))
        elif kind == 6:
            th[i, :] = y_tgt
            if rng.random() < 0.75:
                j_t = int(rng.integers(0, max(1, H - 5)))
                btn[i, j_t:min(H, j_t + int(rng.integers(2, 8))), 0] = 1.0
        else:
            # Repeated landing Jump-Kicks (HSJK / steep slope acceleration without 48 u/f walking cap!)
            th[i, :] = y_tgt
            per = int(rng.integers(7, 13))
            for t in range(phase, H, per):
                btn[i, t:min(H, t + 2), 0] = 1.0
                btn[i, t:min(H, t + 2), 1] = 1.0
                mg[i, t:min(H, t + 2)] = 0.55
    return th, mg, btn


class MonotonicBackboneFrontier:
    """Monotonic phase-keyed QD frontier with Gap-Driven Selection (zero loop/boss bucket collisions!)."""

    def __init__(self, ref_pos: np.ndarray, ref_ctrl: np.ndarray, h_bin: float = 180.0, max_nodes: int = 110, step_u: float = 95.0, max_dt: int = 18):
        pts, pt_frames = [], []
        for t in range(len(ref_pos)):
            if not ref_ctrl[t] and t < len(ref_pos) - 1:
                continue
            if not pts or np.linalg.norm(ref_pos[t] - pts[-1]) >= step_u or (t - pt_frames[-1]) >= max_dt:
                pts.append(ref_pos[t].copy())
                pt_frames.append(t)
        if not pts:
            pts = [ref_pos[0].copy(), ref_pos[-1].copy()]
            pt_frames = [0, len(ref_pos) - 1]
        self.pts = np.stack(pts, axis=0).astype(np.float32)     # [M, 3]
        self.pt_frames = np.array(pt_frames, dtype=np.int32)    # [M]
        segs = np.linalg.norm(np.diff(self.pts, axis=0), axis=-1)
        self.arc = np.concatenate([[0.0], np.cumsum(segs)]).astype(np.float32)
        self.total_arc = float(self.arc[-1]) if len(self.arc) else 1.0
        self.h_bin = h_bin
        self.max_nodes = max_nodes
        self.cells = {}
        # Best (earliest) arrival frame per waypoint index `pi` (for venturi-style gap computation!)
        self.best_f_at_pi = self.pt_frames.copy()

    def project_local(self, pos_xyz: np.ndarray, min_pi: int, max_pi: int):
        """Project positions [..., 3] strictly within forward backbone window [min_pi .. max_pi]!"""
        orig_shp = pos_xyz.shape[:-1]
        p = pos_xyz.reshape(-1, 3)
        lo = max(0, min_pi)
        hi = min(len(self.pts), max_pi + 1)
        sub = self.pts[lo:hi]
        d2 = ((p[:, None, :] - sub[None, :, :]) ** 2).sum(-1)
        rel = np.argmin(d2, axis=1)
        idx = rel + lo
        dist = np.sqrt(d2[np.arange(len(p)), rel])
        arc_p = self.arc[idx]
        return idx.reshape(orig_shp), arc_p.reshape(orig_shp), dist.reshape(orig_shp)

    def lookahead_goal(self, pt_idx: int, ahead_u: float = 500.0):
        cur_a = self.arc[pt_idx]
        j = int(np.searchsorted(self.arc, cur_a + ahead_u))
        j = min(len(self.pts) - 1, max(pt_idx + 1, j))
        return self.pts[j], j

    def make_key(self, pi: int, y: float, I_row: np.ndarray) -> tuple:
        """Dynamic interaction-aware key: exact waypoint `pi` (never collides outside/inside doors or ledges!)."""
        return (
            int(pi),
            int(y // self.h_bin),
            int(I_row[CI_LEVEL]),
            int(I_row[CI_AREA]),
            int(I_row[CI_HOLDING] > 0),
            int(I_row[CI_RED_COINS]),
            int(I_row[CI_STARS]),
            int(I_row[CI_KEYS]),
        )

    def try_add(self, pool, cell_key, frame: int, arc_p: float, pt_idx: int, I_row, F_row, pads_from_start: np.ndarray, handle, is_seed: bool = False, protect_key=None):
        old = self.cells.get(cell_key)
        if old is not None and old["frame"] <= frame:
            if handle is not None:
                pool.free([handle])
            return False
        if cell_key == protect_key:
            # Don't free the active node's handle mid-iteration!
            if handle is not None:
                pool.free([handle])
            return False
        if old is not None and old["handle"] is not None:
            pool.free([old["handle"]])
        self.cells[cell_key] = dict(
            frame=frame, arc_p=arc_p, pt_idx=pt_idx, handle=handle,
            I_row=I_row.copy(), F_row=F_row.copy(), pads=pads_from_start.copy(),
            visits=0, is_seed=is_seed,
        )
        if frame < self.best_f_at_pi[pt_idx]:
            self.best_f_at_pi[pt_idx] = frame
        if len(self.cells) > self.max_nodes:
            keys = [k for k in self.cells.keys() if k != protect_key and k != cell_key]
            if keys:
                keys.sort(key=lambda k: (self.cells[k]["is_seed"], -(self.pt_frames[self.cells[k]["pt_idx"]] - self.cells[k]["frame"]), self.cells[k]["visits"]))
                ev = keys[-1]
                if self.cells[ev]["handle"] is not None:
                    pool.free([self.cells[ev]["handle"]])
                del self.cells[ev]
        return True

    def pick_start(self, rng: np.random.Generator):
        """venturi-inspired Gap-Driven UCB selection:
        Prioritizes nodes with a positive lead over seed that hasn't propagated 6 waypoints ahead yet!"""
        items = list(self.cells.items())
        weights = []
        M = len(self.pts)
        for k, v in items:
            pi = v["pt_idx"]
            lead_here = max(0, int(self.pt_frames[pi]) - v["frame"])
            pi_fwd = min(M - 1, pi + 6)
            lead_fwd = max(0, int(self.pt_frames[pi_fwd]) - int(self.best_f_at_pi[pi_fwd]))
            gap = max(0, lead_here - lead_fwd)
            # Huge priority to pushing an existing lead across a gap, plus final approach cells!
            near_end_w = 2.5 if (M - 1 - pi) <= 6 else 1.0
            gap_w = 1.0 + 0.35 * gap + (2.5 if (not v["is_seed"] and lead_here > 0) else 0.0)
            visit_pen = 1.0 / (1.0 + 0.9 * v["visits"])
            weights.append(gap_w * near_end_w * visit_pen)
        w = np.array(weights, dtype=np.float64)
        w /= w.sum()
        idx = int(rng.choice(len(items), p=w))
        k, v = items[idx]
        v["visits"] += 1
        return k, v

    def free_all(self, pool):
        hs = [v["handle"] for v in self.cells.values() if v["handle"] is not None]
        if hs:
            pool.free(hs)
        self.cells.clear()


class WarpWeaveV3:
    """Monotonic Directional Backbone Scattershot + Gap-Driven Propagation + Ukikipedia Tech Engine."""

    def __init__(self, wm_ckpt: str, combo_ckpt: str, threads: int = 14, pool_size: int = 28, device: str = "cuda"):
        self.dev = torch.device(device)
        torch.backends.cuda.matmul.allow_tf32 = True
        self.zt = E.zone_tris()
        self.geo = GP.FastGeo(self.zt, self.dev, zones=set(self.zt))
        self.phys = GP.FastPhys(self.geo)
        self.wm, self.vocab, self.vocab_lut, _ = HWM.load_hyper_wm(wm_ckpt, self.dev, geo=self.geo, phys=self.phys)
        self.cp, _ = CP.load_combo_proposer(combo_ckpt, self.dev)
        self.pool_size = pool_size
        self.pool = E.make_pool(pool_size, threads=threads)
        self.rng = np.random.default_rng(777)
        self.stats = dict(
            shots_screened=0, shots_simmed=0, frontier_adds=0,
            menu_wins=0, direct_goal_wins=0, stitch_wins=0, pd_cascade_wins=0, total_saved=0,
        )

    def _generate_and_screen(self, I_row, F_row, pbtn_np, goal_xyz, H: int = 36, n_cp: int = 96, n_tech: int = 160, do_bptt: bool = False):
        dev = self.dev
        s0, act0, pact0, ast0, zone = HWM.state_from_pool_rows(I_row[None], F_row[None], self.vocab_lut, dev)
        pbtn = torch.tensor(pbtn_np[None], dtype=torch.float32, device=dev)
        goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)
        pos0 = np.array([F_row[CF_PX], F_row[CF_PY], F_row[CF_PZ]], dtype=np.float32)
        dp = goal_xyz - pos0
        goal_yaw = float(math.atan2(float(dp[0]), float(dp[2])))
        mario_yaw = float(I_row[CI_YAW]) * HWM.ANG2RAD
        fny = float(F_row[CF_FNY])
        hwall = bool(I_row[CI_HAS_WALL] > 0)

        mode_np = self.rng.choice([0, 4, 2, 3, 1], size=n_cp, p=[0.35, 0.25, 0.15, 0.12, 0.13])
        mode_t = torch.tensor(mode_np, dtype=torch.long, device=dev)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            g0 = self.geo.query_with_probes(s0[:, :3], s0[:, 11], s0[:, 12], zone)
            g0_c = {k: v.expand(n_cp, *([-1] * (v.dim() - 1))) for k, v in g0.items()}
            # Single fast ComboProposer pass (tiled to H if H > cp.H) -> ~0.08s!
            hc = min(self.cp.H, H)
            tc, mc, bc, _ = self.cp.sample(
                self.wm, s0.expand(n_cp, -1), act0.expand(n_cp), g0_c,
                goal_t[None].expand(n_cp, -1), mode_t, pbtn.expand(n_cp, -1),
                H=hc, temp_btn=1.1, temp_dir=0.95, jitter_std=0.14,
            )
            if H > hc:
                reps = (H + hc - 1) // hc
                th_cp = tc.float().repeat(1, reps)[:, :H]
                mg_cp = mc.float().repeat(1, reps)[:, :H]
                btn_cp = bc.float().repeat(1, reps, 1)[:, :H]
            else:
                th_cp, mg_cp, btn_cp = tc.float(), mc.float(), bc.float()

        th_uk, mg_uk, btn_uk = ukikipedia_tech_shots(goal_yaw, mario_yaw, fny, hwall, H, n_tech, self.rng)
        th_all = torch.cat([th_cp, torch.tensor(th_uk, device=dev)], 0)
        mg_all = torch.cat([mg_cp, torch.tensor(mg_uk, device=dev)], 0)
        btn_all = torch.cat([btn_cp, torch.tensor(btn_uk, device=dev)], 0)
        P = len(th_all)

        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            outs = self.wm.rollout_actions(
                self.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
                zone.expand(P), pbtn.expand(P, -1), th_all, mg_all, btn_all, use_hybrid=False,
            )
            pos_seq = torch.stack([o[0][:, :3].float() for o in outs], 1)
            fwd_seq = torch.stack([o[0][:, 6].float() for o in outs], 1)
            ev_seq = torch.stack([o[3].float() for o in outs], 1)
            diff = pos_seq - goal_t[None, None, :]
            climbing = float(dp[1]) > 110.0
            if climbing:
                # Climbing vertical walls/ledges: emphasize vertical gain (2.5x y) and don't penalize lower-speed flips/WKs!
                dists = torch.sqrt(diff[..., 0] ** 2 + (2.5 * diff[..., 1]) ** 2 + diff[..., 2] ** 2 + 1e-6)
                spd_bonus = 0.0
            else:
                dists = diff.norm(dim=-1)
                spd_bonus = 1.5 * fwd_seq.abs().max(1).values
            pdie = torch.sigmoid(ev_seq[:, :, 0]).max(1).values
            time_pen = torch.arange(H, device=dev, dtype=torch.float32)[None, :] * 4.5
            score = (dists + time_pen).min(1).values - spd_bonus + 900.0 * pdie
            _, best_t = dists.min(1)
        self.stats["shots_screened"] += P

        order = torch.argsort(score).cpu().numpy()
        btn_sig = (btn_all.sum(1) > 0.5).cpu().numpy()
        picked = []
        bcnt = {}
        for idx in order:
            key = (int(idx >= n_cp), tuple(btn_sig[idx].tolist()), int(best_t[idx].item() // 10))
            if bcnt.get(key, 0) < 2 or len(picked) < 4:
                picked.append(int(idx))
                bcnt[key] = bcnt.get(key, 0) + 1
            if len(picked) >= self.pool_size:
                break

        # Fast plain BPTT polish (0.9s) ONLY when explicitly requested on final-approach shots!
        if do_bptt and H <= 38:
            bp_idx = picked[:4]
            th_bp, mg_bp, _ = bptt_polish(
                self.wm, self.geo,
                s0.expand(len(bp_idx), -1), act0.expand(len(bp_idx)), pact0.expand(len(bp_idx)),
                ast0.expand(len(bp_idx)), zone.expand(len(bp_idx)), pbtn.expand(len(bp_idx), -1),
                th_all[bp_idx], mg_all[bp_idx], btn_all[bp_idx],
                goal_t[None].expand(len(bp_idx), -1),
                iters=5, lr=0.08, use_hybrid=False,
            )
            raw_keep = picked[: self.pool_size - len(bp_idx)]
            th_fin = torch.cat([th_bp, th_all[raw_keep]], 0).cpu().numpy()
            mg_fin = torch.cat([mg_bp, mg_all[raw_keep]], 0).cpu().numpy()
            btn_fin = torch.cat([btn_all[bp_idx], btn_all[raw_keep]], 0).cpu().numpy()
            return th_fin, mg_fin, btn_fin

        return th_all[picked].cpu().numpy(), mg_all[picked].cpu().numpy(), btn_all[picked].cpu().numpy()

    def _try_finish_cutscene(self, handle, prefix_pads: np.ndarray, shot_pads: np.ndarray, f_start: int, gspec: dict, best_len: int):
        """After star grab or painting/door entry (ctrl==0), finish cutscene/menu with A-mash cushion!"""
        cush = a_mash_cushion(280)
        test_p = np.concatenate([shot_pads, cush])
        self.pool.load([0], [handle])
        Ifin, _, _ = self.pool.wm_rollout([0], test_p[None].astype(np.uint32))
        td2 = find_goal_frame(Ifin[0], gspec)
        if td2 > 0 and (f_start + td2) < best_len:
            return np.concatenate([prefix_pads, test_p[:td2]])
        return None

    def _check_rollouts_for_goal(self, node, pads_exec, Is, Fs, gspec, end_goal_pos, best_pads, best_len, seg, it, wins, orig_len, cand_pool=None):
        """Check all K rollouts for direct goal hit, star grab, or painting/door warp (ctrl==0 near end)!"""
        f_start = node["frame"]
        K, H = pads_exec.shape
        pos_all = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)

        # Collect candidates that triggered a star/warp/non-controllable transition near goal to test in ONE batch!
        cut_cands = []
        for k in range(K):
            td = find_goal_frame(Is[k], gspec)
            if td > 0 and (f_start + td) < orig_len:
                cand = np.concatenate([node["pads"], pads_exec[k, :td]])
                if cand_pool is not None:
                    cand_pool.append(cand)
                if len(cand) < best_len:
                    sv = best_len - len(cand)
                    best_pads, best_len = cand, len(cand)
                    self.stats["direct_goal_wins"] += 1
                    self.stats["total_saved"] += sv
                    wins.append(dict(it=it, saved=sv, new_len=best_len, how="direct_goal"))
                    print(
                        f"  [WarpWeaveV3 seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                        f"it {it:2d}: -{sv:3d}f (DIRECT GOAL!) | {orig_len}->{best_len} (tot -{orig_len - best_len}f)",
                        flush=True,
                    )
                continue

            t_trig = -1
            if not gspec["is_hub"] and gspec["stars"] > seg["stars_start"]:
                st_hit = np.nonzero(Is[k, :, CI_STARS] >= gspec["stars"])[0]
                if len(st_hit) > 0:
                    t_trig = int(st_hit[0]) + 1
            if t_trig < 0:
                # Painting entry / warp door / star dance / key grab -> Mario immediately loses control (ctrl==0) near goal!
                d_end = np.linalg.norm(pos_all[k] - end_goal_pos[None, :], axis=-1)
                lost_ctrl = np.nonzero((Is[k, :, CI_CTRL] == 0) & (d_end < 320.0))[0]
                if len(lost_ctrl) > 0:
                    t_trig = int(lost_ctrl[0]) + 1
            if t_trig > 0 and (f_start + t_trig) < orig_len - 2:
                cut_cands.append((t_trig, k))

        if cut_cands:
            cut_cands.sort(key=lambda x: x[0])
            cut_cands = cut_cands[:min(12, self.pool_size)]
            cush = a_mash_cushion(280)
            seqs = [np.concatenate([pads_exec[k, :tt], cush]) for tt, k in cut_cands]
            max_l = max(len(s) for s in seqs)
            bt = np.zeros((len(seqs), max_l), dtype=np.uint32)
            for bi, s in enumerate(seqs):
                bt[bi, :len(s)] = s
            self.pool.load(list(range(len(seqs))), [node["handle"]] * len(seqs))
            Ic, _, _ = self.pool.wm_rollout(list(range(len(seqs))), bt)
            for bi, (tt, k) in enumerate(cut_cands):
                td2 = find_goal_frame(Ic[bi], gspec)
                if td2 > 0 and (f_start + td2) < orig_len:
                    cand = np.concatenate([node["pads"], bt[bi, :td2]])
                    if cand_pool is not None:
                        cand_pool.append(cand)
                    if len(cand) < best_len:
                        sv = best_len - len(cand)
                        best_pads, best_len = cand, len(cand)
                        self.stats["direct_goal_wins"] += 1
                        self.stats["total_saved"] += sv
                        wins.append(dict(it=it, saved=sv, new_len=best_len, how="star_or_warp_cut"))
                        print(
                            f"  [WarpWeaveV3 seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                            f"it {it:2d}: -{sv:3d}f (STAR/WARP CUT!) | {orig_len}->{best_len} (tot -{orig_len - best_len}f)",
                            flush=True,
                        )
        return best_pads, best_len

    def optimize_segment(self, full_pads: np.ndarray, seg: dict, max_iters: int = 35, max_secs: float = 25.0):
        t0 = time.time()
        s0_idx = min(len(full_pads), seg["start"] + 1)
        e1_idx = min(len(full_pads), seg["end"] + 1)
        orig_seg = full_pads[s0_idx:e1_idx].copy()
        orig_len = len(orig_seg)

        h_start = self.pool.replay(0, full_pads[:s0_idx])
        self.pool.load([0], [h_start])
        I_ref, F_ref, _ = self.pool.wm_rollout([0], orig_seg[None].astype(np.uint32))
        I_ref, F_ref = I_ref[0], F_ref[0]
        gspec = make_goal_spec(I_ref[-1], is_hub=(seg["kind"] == "hub"))
        t0_ex = find_goal_frame(I_ref, gspec)
        if 0 < t0_ex < orig_len:
            orig_seg = orig_seg[:t0_ex]
            I_ref, F_ref = I_ref[:t0_ex], F_ref[:t0_ex]

        best_pads = orig_seg.copy()
        best_len = len(best_pads)

        ref_pos = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
        ref_ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
        ctrl_idx = np.nonzero(ref_ctrl)[0]
        if len(ctrl_idx) < 20:
            self.pool.free([h_start])
            return best_pads, orig_len, orig_len - best_len, dict(seg_id=seg["id"], saved=orig_len - best_len, secs=round(time.time() - t0, 1))

        end_ctrl_f = int(ctrl_idx[-1])
        end_goal_pos = ref_pos[end_ctrl_f]
        wins = []
        cand_pool = []  # Diverse faster solutions (distinct lengths & boundary RNG seeds!)

        # === STAGE 0: Instant Star-Dance / Save-Menu / Cutscene Slack Trim (0.05s!) ===
        if end_ctrl_f + 4 < best_len:
            cand_menu = np.concatenate([orig_seg[:end_ctrl_f + 1], a_mash_cushion(280)])
            self.pool.load([0], [h_start])
            Im, _, _ = self.pool.wm_rollout([0], cand_menu[None].astype(np.uint32))
            td_m = find_goal_frame(Im[0], gspec)
            if 0 < td_m < best_len:
                sv = best_len - td_m
                best_pads, best_len = cand_menu[:td_m], td_m
                self.stats["menu_wins"] += 1
                self.stats["total_saved"] += sv
                wins.append(dict(it=-1, saved=sv, new_len=best_len, how="cutscene_a_mash"))
                print(
                    f"  [WarpWeaveV3 seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                    f"stage0: -{sv:3d}f (CUTSCENE/MENU TRIM!) | {orig_len}->{best_len}",
                    flush=True,
                )

        # Build Monotonic Phase-Keyed Backbone Frontier!
        frontier = MonotonicBackboneFrontier(ref_pos, ref_ctrl, h_bin=180.0, max_nodes=160)

        # Seed denser savestates on long segments (up to 42!), ALWAYS including dense final-approach starts!
        n_even = min(42, max(6, len(ctrl_idx) // 45))
        seed_set = set(np.linspace(int(ctrl_idx[0]), end_ctrl_f, n_even).round().astype(int).tolist())
        for off in (24, 42, 65, 95, 130):
            f_e = end_ctrl_f - off
            if f_e >= int(ctrl_idx[0]) and ref_ctrl[f_e]:
                seed_set.add(f_e)
        seed_frames = sorted(seed_set)

        self.pool.load([0], [h_start])
        prev_f = 0
        seed_nodes_end = []
        for sf in seed_frames:
            if sf > prev_f:
                self.pool.wm_rollout([0], orig_seg[None, prev_f:sf].astype(np.uint32))
            hs = self.pool.save([0])[0]
            p_sf = ref_pos[sf]
            # Exact monotonic waypoint lookup by frame!
            pi = int(np.searchsorted(frontier.pt_frames, sf))
            pi = min(len(frontier.pts) - 1, max(0, pi))
            ap = float(frontier.arc[pi])
            ck = frontier.make_key(pi, float(p_sf[1]), I_ref[sf])
            if frontier.try_add(self.pool, ck, sf, ap, pi, I_ref[sf], F_ref[sf], orig_seg[:sf], hs, is_seed=True):
                if end_ctrl_f - sf <= 80:
                    seed_nodes_end.append(ck)
            prev_f = sf

        # === STAGE 1 + 2: End-Approach Focus (first 3 iters) -> Gap-Driven Backbone Scattershot + Propagation ===
        for it in range(max_iters):
            if time.time() - t0 > max_secs:
                break

            # First 3 iterations: focus on final-approach seed nodes (highest ROI, zero suffix drift!)
            if it < len(seed_nodes_end) and seed_nodes_end[it] in frontier.cells:
                ck_start = seed_nodes_end[it]
                node = frontier.cells[ck_start]
                node["visits"] += 1
                goal_xyz = end_goal_pos
                H = min(56, max(24, end_ctrl_f - node["frame"] + 12))
            else:
                ck_start, node = frontier.pick_start(self.rng)
                f_start = node["frame"]
                if f_start >= best_len - 8:
                    continue
                ahead = float(self.rng.choice([350.0, 550.0, 850.0, 1200.0]))
                goal_xyz, tgt_pi = frontier.lookahead_goal(node["pt_idx"], ahead_u=ahead)
                d_to_end = float(np.linalg.norm(
                    np.array([node["F_row"][CF_PX], node["F_row"][CF_PY], node["F_row"][CF_PZ]]) - end_goal_pos
                ))
                if tgt_pi >= len(frontier.pts) - 2 or (d_to_end < 750.0 and self.rng.random() < 0.65):
                    goal_xyz = end_goal_pos
                H = int(self.rng.choice([30, 42, 54]))
                H = min(H, max(16, best_len - f_start - 1))
                if H < 14:
                    continue

            f_start = node["frame"]
            p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
            pbtn_np = np.array([
                float((p_prev >> 16) & E.A_BTN != 0),
                float((p_prev >> 16) & E.B_BTN != 0),
                float((p_prev >> 16) & E.Z_BTN != 0),
            ], dtype=np.float32)

            th_c, mg_c, btn_c = self._generate_and_screen(
                node["I_row"], node["F_row"], pbtn_np, goal_xyz, H=H, do_bptt=(it < 2),
            )
            K = len(th_c)
            cam0 = np.full(K, float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
            pads_exec, Is, Fs = rollout_world_closed_cam(
                self.pool, [node["handle"]] * K, cam0, th_c, mg_c, btn_c, chunk=5,
            )
            self.stats["shots_simmed"] += K

            # 1) Direct goal + star-grab + painting/door warp (ctrl==0) check!
            best_pads, best_len = self._check_rollouts_for_goal(
                node, pads_exec, Is, Fs, gspec, end_goal_pos, best_pads, best_len, seg, it, wins, orig_len, cand_pool=cand_pool,
            )

            # 2) Add EVERY improved intermediate state along EVERY rollout to the monotonic phase-keyed frontier!
            sim_pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
            # Local forward window projection prevents loop/boss bucket collisions!
            pt_idx_all, arc_all, dist_all = frontier.project_local(sim_pos, node["pt_idx"], node["pt_idx"] + 16)
            check_ts = list(range(3, H, 4))
            if (H - 1) not in check_ts:
                check_ts.append(H - 1)

            new_best_per_cell = {}
            stitch_attempts = []
            for k in range(K):
                for t in check_ts:
                    if Is[k, t, CI_CTRL] != 1 or Is[k, t, CI_PMODE] != 0:
                        continue
                    f_abs = f_start + t + 1
                    if f_abs >= best_len - 4:
                        continue
                    d_bb = float(dist_all[k, t])
                    if d_bb > 850.0:
                        continue
                    ap = float(arc_all[k, t])
                    pi = int(pt_idx_all[k, t])
                    ck = frontier.make_key(pi, float(sim_pos[k, t, 1]), Is[k, t])
                    old = frontier.cells.get(ck)
                    if old is not None and old["frame"] <= f_abs:
                        continue
                    prev_nb = new_best_per_cell.get(ck)
                    if prev_nb is None or f_abs < prev_nb[0]:
                        new_best_per_cell[ck] = (f_abs, ap, pi, k, t)

                    sf_match = int(frontier.pt_frames[pi])
                    # Queue BOTH close raw splices (<130u) AND soft-funnel PD cascades (<260u) when lead >= 4f!
                    if d_bb < 260.0 and sf_match > f_abs + 4 and sf_match < orig_len - 4:
                        # Must match dynamic phase (holding, red_coins, stars) of reference at sf_match!
                        if (
                            int(Is[k, t, CI_HOLDING] > 0) == int(I_ref[sf_match, CI_HOLDING] > 0)
                            and int(Is[k, t, CI_RED_COINS]) >= int(I_ref[sf_match, CI_RED_COINS])
                            and int(Is[k, t, CI_STARS]) >= int(I_ref[sf_match, CI_STARS])
                        ):
                            stitch_attempts.append((sf_match - f_abs, d_bb, k, t, sf_match))

            # Save top 8 newly improved frontier cells
            if new_best_per_cell:
                picks = sorted(new_best_per_cell.items(), key=lambda kv: -(int(frontier.pt_frames[kv[1][2]]) - kv[1][0]))[:8]
                for ck, (f_abs, ap, pi, k, t) in picks:
                    self.pool.load([0], [node["handle"]])
                    self.pool.wm_rollout([0], pads_exec[k:k + 1, :t + 1].astype(np.uint32))
                    hs = self.pool.save([0])[0]
                    full_p = np.concatenate([node["pads"], pads_exec[k, :t + 1]])
                    if frontier.try_add(self.pool, ck, f_abs, ap, pi, Is[k, t], Fs[k, t], full_p, hs, is_seed=False, protect_key=ck_start):
                        self.stats["frontier_adds"] += 1

            # 3) Fast parallel Soft-Funnel Cascade Propagation:
            #    (a) Verbatim suffix splice for close hits (<140u)
            #    (b) Closed-Loop Pure-Pursuit PD bridge (20f) + suffix for best lead up to 260u!
            if stitch_attempts:
                stitch_attempts.sort(key=lambda x: (-x[0], x[1]))
                top_st = stitch_attempts[:min(8, self.pool_size)]
                tail_list = []
                for sv_est, d_bb, k, t, sf_m in top_st:
                    tail_list.append(np.concatenate([pads_exec[k, :t + 1], orig_seg[sf_m:]]))
                max_tl = max(len(x) for x in tail_list) + 60
                cush = a_mash_cushion(max_tl)
                bt = np.zeros((len(tail_list), max_tl), dtype=np.uint32)
                for bi, tl in enumerate(tail_list):
                    bt[bi, :len(tl)] = tl
                    bt[bi, len(tl):] = cush[:max_tl - len(tl)]
                self.pool.load(list(range(len(tail_list))), [node["handle"]] * len(tail_list))
                Ist, _, _ = self.pool.wm_rollout(list(range(len(tail_list))), bt)
                raw_won = False
                for bi, (sv_est, d_bb, k, t, sf_m) in enumerate(top_st):
                    td = find_goal_frame(Ist[bi], gspec)
                    if td > 0 and (f_start + td) < orig_len:
                        cand = np.concatenate([node["pads"], bt[bi, :td]])
                        cand_pool.append(cand)
                        if len(cand) < best_len:
                            sv = best_len - len(cand)
                            best_pads, best_len = cand, len(cand)
                            self.stats["stitch_wins"] += 1
                            self.stats["total_saved"] += sv
                            raw_won = True
                            wins.append(dict(it=it, saved=sv, new_len=best_len, how=f"backbone_splice(d={d_bb:.0f}u)"))
                            print(
                                f"  [WarpWeaveV3 seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                                f"it {it:2d}: -{sv:3d}f (BACKBONE SPLICE d={d_bb:.0f}u!) | {orig_len}->{best_len} (tot -{orig_len - best_len}f)",
                                flush=True,
                            )

                # If raw suffix didn't win on the top lead, try Closed-Loop Pure-Pursuit PD Soft-Funnel Bridge!
                if not raw_won:
                    sv_est, d_bb, k, t, sf_m = top_st[0]
                    br_len = min(24, orig_len - sf_m - 6)
                    if br_len >= 10:
                        self.pool.load([0], [node["handle"]])
                        self.pool.wm_rollout([0], pads_exec[k:k + 1, :t + 1].astype(np.uint32))
                        h_br = self.pool.save([0])[0]
                        pads_pd, _ = closed_loop_pursuit_bridges(
                            self.pool, h_br, Is[k, t], Fs[k, t],
                            orig_seg[sf_m:sf_m + br_len], I_ref[sf_m:sf_m + br_len], F_ref[sf_m:sf_m + br_len],
                            br_len, n_arms=10,
                        )
                        rem_tail = orig_seg[sf_m + br_len:]
                        cush60 = a_mash_cushion(60)
                        tails_pd = np.stack([np.concatenate([pads_pd[a], rem_tail, cush60]) for a in range(len(pads_pd))])
                        self.pool.load(list(range(len(pads_pd))), [h_br] * len(pads_pd))
                        Ipd, _, _ = self.pool.wm_rollout(list(range(len(pads_pd))), tails_pd.astype(np.uint32))
                        for a in range(len(pads_pd)):
                            td = find_goal_frame(Ipd[a], gspec)
                            if td > 0 and (f_start + t + 1 + td) < orig_len:
                                cand = np.concatenate([node["pads"], pads_exec[k, :t + 1], tails_pd[a, :td]])
                                cand_pool.append(cand)
                                if len(cand) < best_len:
                                    sv = best_len - len(cand)
                                    best_pads, best_len = cand, len(cand)
                                    self.stats["pd_cascade_wins"] += 1
                                    self.stats["total_saved"] += sv
                                    wins.append(dict(it=it, saved=sv, new_len=best_len, how=f"pd_soft_funnel(d={d_bb:.0f}u)"))
                                    print(
                                        f"  [WarpWeaveV3 seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                                        f"it {it:2d}: -{sv:3d}f (PD SOFT-FUNNEL d={d_bb:.0f}u!) | {orig_len}->{best_len} (tot -{orig_len - best_len}f)",
                                        flush=True,
                                    )
                                    break
                        self.pool.free([h_br])

        saved = orig_len - best_len
        if saved > 0:
            self.pool.load([0], [h_start])
            Iv, _, _ = self.pool.wm_rollout([0], best_pads[None].astype(np.uint32))
            if find_goal_frame(Iv[0], gspec) != len(best_pads):
                best_pads, best_len, saved = orig_seg, orig_len, 0

        # Deduplicate & retain top-14 diverse faster candidates (distinct paths -> distinct boundary RNG seeds!)
        uniq = []
        seen_sig = set()
        for cp_arr in sorted(cand_pool, key=len):
            sig = (len(cp_arr), int(cp_arr[-1]) if len(cp_arr) else 0, int(cp_arr.sum()))
            if sig not in seen_sig and len(cp_arr) < orig_len:
                seen_sig.add(sig)
                uniq.append(cp_arr)
            if len(uniq) >= 14:
                break
        self.last_cands = uniq

        frontier.free_all(self.pool)
        self.pool.free([h_start])
        # Keep top unique faster candidates (different lengths/boundary RNGs!) for downstream RNG resilience!
        rep = dict(
            seg_id=seg["id"], name=f"{seg['name']}->{seg['end_name']}", kind=seg["kind"],
            orig_len=orig_len, new_len=best_len, saved=saved,
            wins=wins, secs=round(time.time() - t0, 1),
        )
        return best_pads, orig_len, saved, rep


def main():
    ap = argparse.ArgumentParser(description="WarpWeave v3.1: Monotonic Directional Backbone Scattershot + Gap Propagation")
    ap.add_argument("--movie", default=os.path.join(E.V2, "logs/campaign/t1/final.m64"))
    ap.add_argument("--segments", default=os.path.join(E.RUNS_DIR, "t1_segments.json"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer.pt"))
    ap.add_argument("--out", default=os.path.join(E.RUNS_DIR, "warpweave_120star.m64"))
    ap.add_argument("--top-segs", type=int, default=20)
    ap.add_argument("--max-seg-len", type=int, default=4500)
    ap.add_argument("--iters", type=int, default=30)
    ap.add_argument("--seg-secs", type=float, default=22.0)
    ap.add_argument("--passes", type=int, default=1)
    ap.add_argument("--threads", type=int, default=14)
    ap.add_argument("--seg-ids", default="")
    args = ap.parse_args()

    meta = json.load(open(args.segments))
    segments = meta["segments"]
    orig_pads = E.read_movie(args.movie)
    ww = WarpWeaveV3(args.wm, args.combo, threads=args.threads)

    improved_segs = {}
    reports = []
    with mlf.start_run("taswm-warpweave", f"warpweave_v3_1_top{args.top_segs}_it{args.iters}", vars(args)):
        for p_idx in range(1, max(1, args.passes) + 1):
            if args.seg_ids:
                wanted = [int(x) for x in args.seg_ids.split(",") if x.strip()]
                targets = [s for s in segments if s["id"] in wanted]
            else:
                pool_s = [s for s in segments if s["len"] <= args.max_seg_len and s["ctrl_frames"] >= 100]
                targets = sorted(pool_s, key=lambda s: -(s["slack_est"] / math.sqrt(s["start"] + 15000.0)))[:args.top_segs]

            print(f"\n=== WarpWeave v3.1 (Monotonic Backbone + Gap Propagation) Pass {p_idx}: {len(targets)} segments ===", flush=True)
            for seg in targets:
                new_seg, orig_l, saved, rep = ww.optimize_segment(orig_pads, seg, max_iters=args.iters, max_secs=args.seg_secs)
                reports.append(rep)
                print(
                    f"[seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                    f"len {orig_l}->{len(new_seg)} saved={saved}f ({rep['secs']}s)",
                    flush=True,
                )
                if saved > 0:
                    improved_segs[seg["id"]] = new_seg
                    seg_dir = os.path.join(E.RUNS_DIR, "improved_segs")
                    os.makedirs(seg_dir, exist_ok=True)
                    E.write_movie(os.path.join(seg_dir, f"seg_{seg['id']:04d}_{seg['name']}_m{saved}f.m64"), new_seg)
                mlf.log_metrics(dict(ww.stats, seg_saved=saved, n_improved_segs=len(improved_segs)), step=len(reports))

            rep_path = os.path.join(E.RUNS_DIR, "warpweave_v3_report.json")
            json.dump(dict(stats=ww.stats, reports=reports), open(rep_path, "w"), indent=2)
            mlf.log_artifact(rep_path)
            print(f"[WarpWeave v3.1 Pass {p_idx}] Stats: {ww.stats}", flush=True)

            if improved_segs:
                full_new, acc, rev = splice_and_verify_full_movie(orig_pads, segments, improved_segs, args.out, ww.pool)
                if full_new is not None and len(full_new) < len(orig_pads):
                    mlf.log_metrics(dict(
                        full_movie_orig_frames=len(orig_pads),
                        full_movie_new_frames=len(full_new),
                        full_movie_saved_frames=len(orig_pads) - len(full_new),
                        full_movie_accepted_segs=len(acc),
                        full_movie_reverted_segs=len(rev),
                    ), step=p_idx)


if __name__ == "__main__":
    main()
