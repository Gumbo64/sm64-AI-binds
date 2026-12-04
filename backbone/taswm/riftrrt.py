"""RiftRRT: Self-Mending Exploration & Frame-Specific Trick Discovery Engine.

Decoupled from WarpWeave's pure speed-polishing loop, RiftRRT handles:
1. Frame-Specific Trick Discovery (TrickScanner):
   - Scans slopes (steep-slope superjumps), stairs/ceilings (BLJs), walls (wall-kicks), and flat bursts
     using ComboProposer conditional modes (1=BLJ, 2=steep_slope, 3=wall_kick, 4=flat_tech) + frame-exact
     timing phase sweeps (0..3 frame offsets & 12 angles), screened in <15 ms by HyperMarioWM and
     exact-verified in parallel on sm64env!
2. WM-Assisted Self-Mending Rewiring:
   - Given a faster prefix arriving near a downstream trajectory state s_ref(t_k) with displacement/angle
     mismatch (soft funnel!), mends the faster prefix onto s_ref(t_k + B) using HyperMarioWM-BPTT +
     ComboProposer Track bridges and verifies exact preservation of the downstream star/exit suffix!
3. Bounded obrrt2 Exploration Integration:
   - Launches our audited/fixed `obrrt2` binary with OBRRT_BEAT=1, OBRRT_BNB=1, OBRRT_GA_REGRET=15,
     OBRRT_SAMPLER=rate, OBRRT_RATE_ROUTE=1.0, OBRRT_RRT_STAR=1 to discover alternate routes & deposit
     verified faster exits into the shared Funnel Segment Library (`runs/funnel_lib.jsonl`).
"""
import argparse
import json
import math
import os
import subprocess
import time
import numpy as np
import torch

import env as E
import geo_phys as GP
import hyper_wm as HWM
import combo_proposer as CP
import mlf
from warpweave import (
    CI_ACTION as CI_ACT, CI_AREA, CI_CAM, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_FWD, CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ,
    a_mash_cushion, bptt_polish, bptt_track_dense, closed_loop_pursuit_bridges, find_goal_frame, make_goal_spec,
    milestone_sig, rollout_world_closed_cam,
)

CF_FNY = E.cf("floor_ny")
CI_HAS_WALL = E.ci("has_wall")
CI_WK_TMR = E.ci("wall_kick_timer")

ACT_WALL_KICK_AIR = 0x03000886
ACT_LONG_JUMP = 0x03000888
ACT_TRIPLE_JUMP = 0x01000882
ACT_DIVE = 0x0188088A
ACT_DIVE_SLIDE = 0x00880456
ACT_SLIDE_KICK = 0x018008AC
ACT_JUMP_KICK = 0x018008AC  # also 0x018008AC / 0x018008B0
ACT_JUMP_KICK_AIR = 0x018008AC
ACT_FREEFALL_LAND = 0x04000471
ACT_ROLLOUT = 0x010008A2


class RiftRRT:
    """Self-Mending Exploration & Frame-Specific Trick Discovery Engine."""

    def __init__(self, wm_ckpt: str, combo_ckpt: str, threads: int = 8, pool_size: int = 32, device: str = "cuda"):
        self.dev = torch.device(device)
        torch.backends.cuda.matmul.allow_tf32 = True
        self.zt = E.zone_tris()
        self.geo = GP.FastGeo(self.zt, self.dev, zones=set(self.zt))
        self.phys = GP.FastPhys(self.geo)
        self.wm, self.vocab, self.vocab_lut, _ = HWM.load_hyper_wm(wm_ckpt, self.dev, geo=self.geo, phys=self.phys)
        self.cp, _ = CP.load_combo_proposer(combo_ckpt, self.dev)
        self.pool_size = pool_size
        self.pool = E.make_pool(pool_size, threads=threads)
        self.rng = np.random.default_rng(2026)

    def discover_tricks_at_state(
        self, start_h, I_row: np.ndarray, F_row: np.ndarray, pbtn_np: np.ndarray,
        goal_xyz: np.ndarray, mode: str = "all", H: int = 32, n_screen: int = 384,
    ):
        """Frame-specific trick scanner at state `start_h`!
        Combines ComboProposer trick modes (BLJ, steep-slope, wall-kick, flat-tech) with 1-frame
        button-timing sweeps and stick-angle sweeps -> fast HyperMarioWM screen -> exact sm64env verify."""
        dev = self.dev
        s0, act0, pact0, ast0, zone = HWM.state_from_pool_rows(I_row[None], F_row[None], self.vocab_lut, dev)
        pbtn = torch.tensor(pbtn_np[None], dtype=torch.float32, device=dev)
        goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)
        pos0 = np.array([F_row[CF_PX], F_row[CF_PY], F_row[CF_PZ]], dtype=np.float32)
        dp = goal_xyz - pos0
        goal_yaw = float(math.atan2(float(dp[0]), float(dp[2])))

        n_cp = int(n_screen * 0.65)
        n_sweep = n_screen - n_cp

        # 1. Conditional ComboProposer samples
        if mode == "blj":
            m_arr = np.full(n_cp, 1, dtype=np.int64)
        elif mode == "slope":
            m_arr = np.full(n_cp, 2, dtype=np.int64)
        elif mode == "wall":
            m_arr = np.full(n_cp, 3, dtype=np.int64)
        else:
            m_arr = self.rng.choice([1, 2, 3, 4, 0], size=n_cp, p=[0.25, 0.25, 0.20, 0.20, 0.10])
        mode_t = torch.tensor(m_arr, dtype=torch.long, device=dev)

        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            g0 = self.geo.query_with_probes(s0[:, :3], s0[:, 11], s0[:, 12], zone)
            g0_c = {k: v.expand(n_cp, *([-1] * (v.dim() - 1))) for k, v in g0.items()}
            th_parts, mg_parts, btn_parts = [], [], []
            rem = H
            while rem > 0:
                hc = min(self.cp.H, rem)
                tc, mc, bc, _ = self.cp.sample(
                    self.wm, s0.expand(n_cp, -1), act0.expand(n_cp), g0_c,
                    goal_t[None].expand(n_cp, -1), mode_t, pbtn.expand(n_cp, -1),
                    H=hc, temp_btn=1.15, temp_dir=1.05, jitter_std=0.18,
                )
                th_parts.append(tc.float())
                mg_parts.append(mc.float())
                btn_parts.append(bc.float())
                rem -= hc
            th_cp = torch.cat(th_parts, 1)
            mg_cp = torch.cat(mg_parts, 1)
            btn_cp = torch.cat(btn_parts, 1)

        # 2. Frame-exact timing & angle sweeps covering wide Ukikipedia TAS tech (even without RRT objectives!):
        #    0: Slope/Stair/Ceiling BLJ (1-frame A mash + Z)
        #    1: Steep-slope Superjump / Dive-Slide->Rollout->Jump-Kick Surf (90-104 u/f!)
        #    2: Firsty Wall-Kick / Hyperspeed Wall-Kick (frame-exact A on wall contact!)
        #    3: Crouch-Slide -> Slide-Kick -> Rollout (85-95 u/f!)
        #    4: Hyperspeed Jump-Kick (HSJK: A held + B with short stick <= 48!)
        #    5: VSC Dive-Recover / Triple-Jump burst!
        th_sw = np.zeros((n_sweep, H), dtype=np.float32)
        mg_sw = np.ones((n_sweep, H), dtype=np.float32)
        btn_sw = np.zeros((n_sweep, H, 3), dtype=np.float32)
        for i in range(n_sweep):
            ang_off = (i % 12) * (2 * math.pi / 12.0) + self.rng.uniform(-0.08, 0.08)
            phase = (i // 12) % 4  # exact 0, 1, 2, 3 frame trigger offset!
            kind = (i // 24) % 6
            if mode == "blj" or (mode == "all" and kind == 0):
                # Frame-exact BLJ: hold Z, 1-frame A mash starting at `phase`, facing backward!
                th_sw[i, :] = goal_yaw + math.pi + (ang_off if i % 2 else 0.0)
                btn_sw[i, phase:, 2] = 1.0  # Z held
                btn_sw[i, phase::2, 0] = 1.0  # 1-frame A mash
            elif mode == "slope" or (mode == "all" and kind == 1):
                # Steep-slope superjump OR Dive-Slide->Rollout->Jump-Kick slope surf!
                th_sw[i, :] = goal_yaw + ang_off
                if i % 2 == 0:
                    btn_sw[i, phase:phase + 3, 2] = 1.0  # Z crouch/BLJ into slope
                    btn_sw[i, phase + 1:phase + 5, 0] = 1.0  # A jump out of slope!
                    if phase + 8 < H:
                        btn_sw[i, phase + 8:phase + 11, 0] = 1.0
                else:
                    btn_sw[i, phase:phase + 2, 1] = 1.0  # Dive onto slope
                    r_t = min(H - 1, phase + 9)
                    btn_sw[i, r_t:min(H, r_t + 3), 0] = 1.0  # Rollout
                    jk_t = min(H - 1, r_t + 7)
                    btn_sw[i, jk_t:min(H, jk_t + 2), 0] = 1.0
                    btn_sw[i, jk_t:min(H, jk_t + 2), 1] = 1.0  # Landing Jump-Kick
                    mg_sw[i, jk_t:min(H, jk_t + 2)] = 0.55
            elif mode == "wall" or (mode == "all" and kind == 2):
                # Frame-exact Firsty Wall Kick: jump into wall, 1-frame A on contact, flip stick away!
                th_sw[i, :phase + 8] = goal_yaw + ang_off
                th_sw[i, phase + 8:] = goal_yaw + ang_off + math.pi
                btn_sw[i, phase:phase + 3, 0] = 1.0
                wk_f = min(H - 2, phase + 6 + (i % 7))
                btn_sw[i, wk_f:wk_f + 2, 0] = 1.0
            elif kind == 3:
                # Crouch-Slide -> Slide-Kick -> Rollout (85-95 u/f Ukikipedia speed chain!)
                th_sw[i, :] = goal_yaw + ang_off * 0.35
                btn_sw[i, phase:phase + 2, 2] = 1.0
                if phase + 1 < H:
                    btn_sw[i, phase + 1:phase + 3, 1] = 1.0
                if phase + 10 < H:
                    btn_sw[i, phase + 10:phase + 13, 0] = 1.0
            elif kind == 4:
                # Hyperspeed Jump-Kick (HSJK: A held + B with short stick <= 48!)
                th_sw[i, :] = goal_yaw + ang_off * 0.5
                for t in range(phase, H, 9):
                    btn_sw[i, t:min(H, t + 2), 0] = 1.0
                    btn_sw[i, t:min(H, t + 2), 1] = 1.0
                    mg_sw[i, t:min(H, t + 2)] = 0.55
            else:
                # VSC Dive-Recover / Dive-Rollout / Triple-Jump burst!
                th_sw[i, :] = goal_yaw + ang_off * 0.35
                btn_sw[i, phase:phase + 2, 1] = 1.0
                if phase + 4 < H:
                    btn_sw[i, phase + 4:phase + 6, 0] = 1.0
                if phase + 12 < H:
                    btn_sw[i, phase + 12:phase + 15, 1] = 1.0  # Dive recover / punch VSC!

        th_all = torch.cat([th_cp, torch.tensor(th_sw, device=dev)], 0)
        mg_all = torch.cat([mg_cp, torch.tensor(mg_sw, device=dev)], 0)
        btn_all = torch.cat([btn_cp, torch.tensor(btn_sw, device=dev)], 0)
        P = len(th_all)

        # 3. Fast HyperMarioWM batched screening (<15 ms for 384 candidates!)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            outs = self.wm.rollout_actions(
                self.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
                zone.expand(P), pbtn.expand(P, -1), th_all, mg_all, btn_all, use_hybrid=False,
            )
            pos_seq = torch.stack([o[0][:, :3].float() for o in outs], 1)
            vel_seq = torch.stack([o[0][:, 3:6].float() for o in outs], 1)
            fwd_seq = torch.stack([o[0][:, 6].float() for o in outs], 1)
            ev_seq = torch.stack([o[3].float() for o in outs], 1)
            pdie = torch.sigmoid(ev_seq[:, :, 0]).max(1).values

            # Multi-niche trick scores (QD discovery!):
            # Niche 0: Backwards speed (BLJ!)
            s_blj = (-fwd_seq.min(1).values) - 500.0 * pdie
            # Niche 1: Vertical launch (steep-slope superjump / wall-kick!)
            s_vert = (pos_seq[:, :, 1].max(1).values - s0[0, 1]) + 2.0 * vel_seq[:, :, 1].max(1).values - 500.0 * pdie
            # Niche 2: Max horizontal burst speed!
            disp_h = (pos_seq[:, -1, [0, 2]] - s0[0, None, [0, 2]]).norm(dim=-1)
            s_spd = disp_h + 3.0 * fwd_seq.max(1).values - 500.0 * pdie
            # Niche 3: Goal progress!
            s_goal = -(pos_seq - goal_t[None, None, :]).norm(dim=-1).min(1).values - 500.0 * pdie

        # Pick top 8 from each niche (deduplicated, up to pool_size=32!)
        picked = []
        for sc in (s_blj, s_vert, s_spd, s_goal):
            for idx in torch.argsort(sc, descending=True).cpu().tolist():
                if idx not in picked:
                    picked.append(idx)
                if len(picked) >= min(self.pool_size, 32):
                    break
            if len(picked) >= min(self.pool_size, 32):
                break

        # 4. Exact parallel sm64env verification!
        K = len(picked)
        cam0 = np.full(K, float(I_row[CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
        pads_exec, Is, Fs = rollout_world_closed_cam(
            self.pool, [start_h] * K, cam0,
            th_all[picked].cpu().numpy(), mg_all[picked].cpu().numpy(), btn_all[picked].cpu().numpy(), chunk=4,
        )

        # Measure real verified tricks!
        tricks = []
        for k in range(K):
            fv = Fs[k, :, CF_FWD]
            ys = Fs[k, :, CF_PY]
            vy = Fs[k, :, CF_VY]
            acts = Is[k, :, CI_ACT]
            min_fv = float(fv.min())
            max_fv = float(fv.max())
            y_gain = float(ys.max() - pos0[1])
            max_vy = float(vy.max())
            p_end = np.array([Fs[k, -1, CF_PX], Fs[k, -1, CF_PY], Fs[k, -1, CF_PZ]], dtype=np.float32)
            disp = float(np.linalg.norm(p_end[[0, 2]] - pos0[[0, 2]]))
            mean_hspd = disp / H
            d_goal = float(np.linalg.norm(np.stack([Fs[k, :, CF_PX], Fs[k, :, CF_PY], Fs[k, :, CF_PZ]], -1) - goal_xyz[None], axis=-1).min())

            tags = []
            if min_fv < -32.0:
                tags.append(f"BLJ(min_fv={min_fv:.1f})")
            if y_gain > 260.0 or max_vy > 58.0:
                tags.append(f"SUPERJUMP_OR_CLIMB(dy={y_gain:.0f},vy={max_vy:.1f})")
            if (acts == ACT_WALL_KICK_AIR).any():
                tags.append("WALL_KICK")
            if (acts == ACT_LONG_JUMP).any() and (max_fv > 46.0 or min_fv < -20.0):
                tags.append(f"LONG_JUMP(fv={max_fv:.1f}/{min_fv:.1f})")
            if (acts == ACT_TRIPLE_JUMP).any():
                tags.append("TRIPLE_JUMP")
            if (acts == ACT_DIVE).any() and mean_hspd > 36.0:
                tags.append(f"DIVE_BURST({mean_hspd:.1f}u/f)")
            if (acts == ACT_SLIDE_KICK).any() and max_fv > 38.0:
                tags.append(f"SLIDE_KICK(fv={max_fv:.1f})")
            if (acts == ACT_DIVE_SLIDE).any() and max_fv > 52.0:
                tags.append(f"SLOPE_SURF(fv={max_fv:.1f})")
            if max_fv > 62.0:
                tags.append(f"HYPERSPEED(fv={max_fv:.1f})")
            if mean_hspd > 42.0:
                tags.append(f"HIGH_SPEED({mean_hspd:.1f}u/f)")

            if tags:
                tricks.append(dict(
                    tags=tags, min_fv=round(min_fv, 2), max_fv=round(max_fv, 2),
                    y_gain=round(y_gain, 1), max_vy=round(max_vy, 1),
                    mean_hspd=round(mean_hspd, 2), min_d_goal=round(d_goal, 1),
                    pads=pads_exec[k],
                ))

        tricks.sort(key=lambda x: (-abs(min(0.0, x["min_fv"])) * 2.0 - x["y_gain"] * 0.5 - x["mean_hspd"] * 4.0))
        return tricks

    def self_mend_rewire(
        self, h_fast, I_fast, F_fast, pbtn_fast,
        ref_pads_suffix: np.ndarray, I_ref_suffix: np.ndarray, F_ref_suffix: np.ndarray,
        target_sig: tuple, bridge_frames: int = 32,
    ):
        """WM-assisted Self-Mending Rewiring (Dense Trajectory Tracking + Closed-Loop PD + Hybrid BPTT):
        Mends a perturbed/faster prefix state (h_fast) onto a downstream subtree trajectory at offset
        `bridge_frames`, preserving reference buttons and verifying exact milestone completion!"""
        for br_len in (bridge_frames, min(len(ref_pads_suffix) - 5, bridge_frames * 2)):
            if br_len < 12 or len(ref_pads_suffix) <= br_len + 4:
                continue
            dev = self.dev
            # 1) Closed-loop pure-pursuit PD bridges (12 arms preserving reference buttons!)
            pads_pd, errs_pd = closed_loop_pursuit_bridges(
                self.pool, h_fast, I_fast, F_fast,
                ref_pads_suffix[:br_len], I_ref_suffix[:br_len], F_ref_suffix[:br_len], br_len, n_arms=12,
            )

            # 2) Reference-button seeded + ComboProposer Hybrid BPTT dense trajectory tracking!
            s0, act0, pact0, ast0, zone = HWM.state_from_pool_rows(I_fast[None], F_fast[None], self.vocab_lut, dev)
            pbtn = torch.tensor(pbtn_fast[None], dtype=torch.float32, device=dev)
            ref_pos_np = np.stack([F_ref_suffix[:br_len, CF_PX], F_ref_suffix[:br_len, CF_PY], F_ref_suffix[:br_len, CF_PZ]], -1).astype(np.float32)
            tgt_pos = ref_pos_np[-1]
            tgt_vel = np.array([F_ref_suffix[br_len - 1, CF_VX], F_ref_suffix[br_len - 1, CF_VY], F_ref_suffix[br_len - 1, CF_VZ]], dtype=np.float32)
            tgt_yaw = float(I_ref_suffix[br_len - 1, CI_YAW]) * HWM.ANG2RAD
            ref_cam = I_ref_suffix[:br_len, CI_CAM].astype(np.float32) * HWM.ANG2RAD
            th_r, mg_r, btn_r = HWM.pads_to_world_actions_np(ref_pads_suffix[:br_len], ref_cam)

            K_bp = 8
            th_seed = np.tile(th_r[None], (K_bp, 1))
            mg_seed = np.tile(mg_r[None], (K_bp, 1))
            btn_seed = np.tile(btn_r[None], (K_bp, 1, 1))
            for si in range(1, K_bp):
                th_seed[si] += self.rng.normal(0, 0.1 * si, size=br_len).astype(np.float32)
            btn_seed[2] = np.roll(btn_r, -1, axis=0)
            btn_seed[3] = np.roll(btn_r, 1, axis=0)

            th_bp, mg_bp, _ = bptt_track_dense(
                self.wm, self.geo,
                s0.expand(K_bp, -1), act0.expand(K_bp), pact0.expand(K_bp), ast0.expand(K_bp),
                zone.expand(K_bp), pbtn.expand(K_bp, -1),
                torch.tensor(th_seed, device=dev), torch.tensor(mg_seed, device=dev), torch.tensor(btn_seed, device=dev),
                torch.tensor(ref_pos_np, dtype=torch.float32, device=dev),
                torch.tensor(tgt_vel, dtype=torch.float32, device=dev),
                torch.tensor(tgt_yaw, dtype=torch.float32, device=dev),
                iters=12, lr=0.09, use_hybrid=False,
            )
            cam0 = np.full(K_bp, float(I_fast[CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
            pads_bp, _, Fb = rollout_world_closed_cam(
                self.pool, [h_fast] * K_bp, cam0,
                th_bp.cpu().numpy(), mg_bp.cpu().numpy(), btn_seed, chunk=3,
            )
            end_pos = np.stack([Fb[:, -1, CF_PX], Fb[:, -1, CF_PY], Fb[:, -1, CF_PZ]], -1)
            end_vel = np.stack([Fb[:, -1, CF_VX], Fb[:, -1, CF_VY], Fb[:, -1, CF_VZ]], -1)
            errs_bp = np.linalg.norm(end_pos - tgt_pos[None], axis=-1) + 2.0 * np.linalg.norm(end_vel - tgt_vel[None], axis=-1)

            all_pads = np.concatenate([pads_pd, pads_bp], axis=0)
            all_errs = np.concatenate([errs_pd, errs_bp], axis=0)
            order = np.argsort(all_errs)

            # Verify top 12 mended bridges + exact remaining suffix (+ A-mash cushion!) in parallel!
            rem = ref_pads_suffix[br_len:]
            cush = a_mash_cushion(48)
            gspec = make_goal_spec(I_ref_suffix[-1], is_hub=False)
            n_chk = min(12, len(all_pads))
            tails = np.stack([np.concatenate([all_pads[order[i]], rem, cush]) for i in range(n_chk)])
            self.pool.load(list(range(n_chk)), [h_fast] * n_chk)
            Ic, _, _ = self.pool.wm_rollout(list(range(n_chk)), tails.astype(np.uint32))
            for i in range(n_chk):
                td = find_goal_frame(Ic[i], gspec)
                if td > 0 or milestone_sig(Ic[i, len(rem) + br_len - 1]) == target_sig:
                    src_tag = "PD" if order[i] < len(pads_pd) else "BPTT"
                    out_s = tails[i, :td] if td > 0 else tails[i, :len(rem) + br_len]
                    return dict(mended_suffix=out_s, bridge_err=round(float(all_errs[order[i]]), 1), how=f"{src_tag}({br_len}f)")
        return None

    def run_bounded_obrrt2(self, seed_m64: str, out_dir: str, budget_frames: int = 12_000_000, seed: int = 1):
        """Launch audited/fixed `obrrt2` with bounded Beat + BNB + Regret + RRT* + Rate-Route credit."""
        obrrt2_bin = os.path.join(E.V2, "target/release/obrrt2")
        if not os.path.exists(obrrt2_bin):
            raise FileNotFoundError(f"Release obrrt2 not found at {obrrt2_bin}")
        env = dict(os.environ, **E.ENV)
        env.update({
            "OBRRT_ZONE_LOCK": "1",
            "OBRRT_BEAT": "1",
            "OBRRT_BNB": "1",
            "OBRRT_GA_REGRET": "15",
            "OBRRT_SAMPLER": "rate",
            "OBRRT_RATE_ROUTE": "1.0",
            "OBRRT_RRT_STAR": "1",
            "OBRRT_MAX_FRAMES": str(budget_frames),
            "OBRRT_THREADS": "8",
        })
        os.makedirs(out_dir, exist_ok=True)
        cmd = ["nice", "-n", "10", obrrt2_bin, E.ROM, out_dir, str(seed), "60", seed_m64]
        t0 = time.time()
        rc = subprocess.run(cmd, env=env, stdout=open(os.path.join(out_dir, "run.log"), "w"), stderr=subprocess.STDOUT).returncode
        summary = {}
        sp = os.path.join(out_dir, "summary.json")
        if os.path.exists(sp):
            summary = json.load(open(sp))
        return dict(rc=rc, secs=round(time.time() - t0, 1), summary=summary, out_dir=out_dir)


def run_exploration_benchmark(args):
    """Test RiftRRT on real 120-star campaign states:
    1) Frame-specific trick discovery (BLJs on Castle stairs / slopes, steep-slope superjumps, wall-kicks)
    2) WM-assisted Self-Mending Rewiring under soft-funnel displacement perturbations
    3) Bounded obrrt2 alternate-route exploration on a live course entry!"""
    rift = RiftRRT(args.wm, args.combo, threads=args.threads)
    meta = json.load(open(args.segments))
    full_pads = E.read_movie(args.movie)
    segs = meta["segments"]

    # Pick diverse exploration spots: Castle hub (BLJ stairs!), steep-slope courses (BoB, CCM, WF, TTM, SSL, RR)
    report = dict(tricks_found=[], mend_tests=[], obrrt2_runs=[])

    # 1. Scan for frame-specific tricks across steep-slope, wall, and stair states in t1/final.m64!
    target_names = {"Castle", "BoB", "WF", "CCM", "SSL", "TTM", "HMC", "BitS"}
    chosen_segs = []
    seen = set()
    for s in segs:
        if s["name"] in target_names and s["ctrl_frames"] >= 120 and s["name"] not in seen:
            chosen_segs.append(s)
            seen.add(s["name"])
        if len(chosen_segs) >= args.n_spots:
            break

    print(f"=== RiftRRT Trick Discovery across {len(chosen_segs)} zones ===", flush=True)
    for s in chosen_segs:
        h_seg = rift.pool.replay(0, full_pads[:s["start"]])
        rift.pool.load([0], [h_seg])
        seg_pads = full_pads[s["start"]:s["end"]]
        Is, Fs, _ = rift.pool.wm_rollout([0], seg_pads[None].astype(np.uint32))
        Is, Fs = Is[0], Fs[0]
        ctrl = (Is[:, CI_CTRL] == 1) & (Is[:, CI_PMODE] == 0)
        fny = Fs[:, CF_FNY]
        # Prefer steep-slope or wall-adjacent controllable frames!
        interesting = np.nonzero(ctrl & ((fny > 0.01) & (fny < 0.90) | (Is[:, CI_HAS_WALL] > 0)))[0]
        if len(interesting) == 0:
            interesting = np.nonzero(ctrl)[0]
        if len(interesting) < 40:
            rift.pool.free([h_seg])
            continue
        t_spot = int(interesting[len(interesting) // 3])
        t_goal = min(len(seg_pads) - 1, t_spot + 48)
        rift.pool.load([0], [h_seg])
        if t_spot > 0:
            rift.pool.wm_rollout([0], seg_pads[None, :t_spot].astype(np.uint32))
        h_spot = rift.pool.save([0])[0]
        goal_xyz = np.array([Fs[t_goal, CF_PX], Fs[t_goal, CF_PY], Fs[t_goal, CF_PZ]], dtype=np.float32)
        pbtn = np.zeros(3, dtype=np.float32)
        t0 = time.time()
        tricks = rift.discover_tricks_at_state(h_spot, Is[t_spot], Fs[t_spot], pbtn, goal_xyz, mode="all", H=32)
        dt = time.time() - t0
        top_tags = [t["tags"] for t in tricks[:3]]
        entry = dict(
            seg_id=s["id"], zone=s["name"], frame=s["start"] + t_spot,
            floor_ny=round(float(fny[t_spot]), 3), n_verified=len(tricks),
            best=dict(
                tags=tricks[0]["tags"], min_fv=tricks[0]["min_fv"], max_fv=tricks[0]["max_fv"],
                y_gain=tricks[0]["y_gain"], mean_hspd=tricks[0]["mean_hspd"],
            ) if tricks else None,
            secs=round(dt, 2),
        )
        report["tricks_found"].append(entry)
        print(
            f"  [RiftRRT {s['name']:9s} f={s['start']+t_spot:6d} ny={fny[t_spot]:.2f}] "
            f"{len(tricks):2d} verified tricks in {dt:.1f}s | top={top_tags[:2]}",
            flush=True,
        )

        # 2. Test Self-Mending Rewiring at this spot: perturb Mario sideways by 6 frames (soft funnel mismatch!)
        # and verify RiftRRT can mend back onto the segment trajectory and STILL finish the exact milestone!
        if len(seg_pads) - t_spot > 80 and len(seg_pads) - t_spot < 2500:
            target_sig = milestone_sig(Is[-1])
            # Perturb Mario with 6 frames of perpendicular run to create a genuine soft-funnel displacement!
            pert_yaw = float(Is[t_spot, CI_YAW]) * HWM.ANG2RAD + math.pi * 0.45
            pert_cam = float(Is[t_spot, CI_CAM]) * HWM.ANG2RAD
            pert_pads = E.world_to_pad(np.full(6, pert_yaw), np.ones(6), np.zeros(6, np.uint32), np.full(6, pert_cam))
            rift.pool.load([0], [h_spot])
            Ip, Fp, _ = rift.pool.wm_rollout([0], pert_pads[None].astype(np.uint32))
            h_pert = rift.pool.save([0])[0]
            disp_err = float(np.linalg.norm(
                np.array([Fp[0, -1, CF_PX], Fp[0, -1, CF_PY], Fp[0, -1, CF_PZ]])
                - np.array([Fs[t_spot + 6, CF_PX], Fs[t_spot + 6, CF_PY], Fs[t_spot + 6, CF_PZ]])
            ))
            # Check raw graft (baseline) vs RiftRRT self-mending!
            rift.pool.load([0], [h_pert])
            Ir, _, _ = rift.pool.wm_rollout([0], seg_pads[None, t_spot + 6:].astype(np.uint32))
            raw_ok = (milestone_sig(Ir[0, -1]) == target_sig)
            mend_res = rift.self_mend_rewire(
                h_pert, Ip[0, -1], Fp[0, -1], np.zeros(3, np.float32),
                seg_pads[t_spot + 6:], Is[t_spot + 6:], Fs[t_spot + 6:], target_sig, bridge_frames=24,
            )
            mend_ok = mend_res is not None
            report["mend_tests"].append(dict(
                zone=s["name"], disp_err=round(disp_err, 1), raw_graft_ok=raw_ok,
                rift_mend_ok=mend_ok, bridge_err=mend_res["bridge_err"] if mend_res else None,
            ))
            print(
                f"    [Self-Mend test] perturbed={disp_err:.0f}u -> raw_graft={'OK' if raw_ok else 'FAIL'} | "
                f"RiftRRT_mend={'OK (err=' + str(mend_res['bridge_err']) + 'u)' if mend_ok else 'FAIL'}",
                flush=True,
            )
            rift.pool.free([h_pert])

        rift.pool.free([h_spot, h_seg])

    # 3. Also run a quick bounded fixed-obrrt2 exploration test on a real course entry from t1!
    if args.run_obrrt2:
        test_seg = next((s for s in segs if s["kind"] == "course" and s["name"] == "BoB" and s.get("spans")), segs[1])
        seed_path = os.path.join(E.RUNS_DIR, "riftrrt_obrrt2_seed.m64")
        # Start at a grounded controllable frame (first controllable span + 15 frames) so obrrt2 boots cleanly!
        boot_f = test_seg["spans"][0][0] + 15 if test_seg.get("spans") else test_seg["start"] + 80
        E.write_movie(seed_path, full_pads[:boot_f])
        out_d = os.path.join(E.RUNS_DIR, "riftrrt_obrrt2_test")
        print(f"\n=== RiftRRT Bounded obrrt2 Test on {test_seg['name']} (4M frames) ===", flush=True)
        res = rift.run_bounded_obrrt2(seed_path, out_d, budget_frames=4_000_000, seed=7)
        report["obrrt2_runs"].append(res)
        print(f"  [obrrt2] rc={res['rc']} secs={res['secs']} nodes={res['summary'].get('nodes')} frames={res['summary'].get('frames')}", flush=True)

    out_json = os.path.join(E.RUNS_DIR, "riftrrt_report.json")
    json.dump(report, open(out_json, "w"), indent=2)
    with mlf.start_run("taswm-riftrrt", f"riftrrt_spots{args.n_spots}", vars(args)):
        tot_tricks = sum(t["n_verified"] for t in report["tricks_found"])
        mend_n = len(report["mend_tests"])
        raw_ok_n = sum(1 for m in report["mend_tests"] if m["raw_graft_ok"])
        mend_ok_n = sum(1 for m in report["mend_tests"] if m["rift_mend_ok"])
        mlf.log_metrics(dict(
            spots_scanned=len(report["tricks_found"]),
            total_verified_tricks=tot_tricks,
            mend_tests=mend_n,
            raw_graft_rate=raw_ok_n / max(mend_n, 1),
            rift_mend_rate=mend_ok_n / max(mend_n, 1),
        ))
        mlf.log_artifact(out_json)
    print(f"\n[RiftRRT] Saved exploration report -> {out_json}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="RiftRRT: Self-Mending Exploration & Frame-Specific Trick Discovery")
    ap.add_argument("--movie", default=os.path.join(E.V2, "logs/campaign/t1/final.m64"))
    ap.add_argument("--segments", default=os.path.join(E.RUNS_DIR, "t1_segments.json"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer.pt"))
    ap.add_argument("--n-spots", type=int, default=6)
    ap.add_argument("--run-obrrt2", action="store_true")
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()
    run_exploration_benchmark(args)


if __name__ == "__main__":
    main()
