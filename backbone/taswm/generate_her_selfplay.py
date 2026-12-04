"""Generate ~1,000,000 Real-SM64 Off-Road Hindsight (HER) Exploration Frames across ALL 15 Courses + Bowser + Cap Stages!

Writes 100% native `sm64bb.Shard` binary format (`backbone/data/v9/her_selfplay/s0/`) sampled every 4th frame
with exact 4-frame `pads` arrays and `prev` chain pointers — directly loadable by BackboneV9 alongside
all 2.62M RRT tree samples + 1.18M WR/t1 linear samples!

Diversity portfolio per start (K=24 parallel 576-frame real-SM64 rollouts):
  - Arms 0..9  : BackboneV8-EI (`subgoal` + `far600` aimed at random 360-deg distant 3D targets!)
  - Arms 10..17: Ukikipedia Tech Shots (LJ, dive, side-flip/wall-kick, triple-jump, slide-kick across 360 deg!)
  - Arms 18..23: Pink-Noise exploratory wander (maximum spatial & wall-recovery entropy!)

Strictly uses ONLY training movies (`full-120star-2026-U.m64` + `full-120star-rikku-U.m64`) for starting states —
NEVER touches strictly held-out `full-70star-U.m64`!
"""
import argparse
import math
import os
import sys
import time
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.data import N_STATIC_GEO
from sm64bb.model import unsymlog_t
from sm64bb.schema import Schema

import backbone_v8 as BV8
import env as E
from warpweave import CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_YAW, CF_PX, CF_PY, CF_PZ
from warpweave_v3 import ukikipedia_tech_shots

ANG2RAD = 2.0 * math.pi / 65536.0
STEP_F = 4        # 4-frame stride (exact match to sm64bb tree shards!)
CHUNK_F = 16      # 4 snapshots per 16f chunk


def _to_t(s_np: dict, dev: torch.device) -> dict:
    return {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}


def collect_diverse_starts(pool, movies: list, n_starts: int = 100, seed: int = 42):
    """Collect `n_starts` balanced starting states across EVERY level/course (never letting Castle/BoB dominate!)."""
    rng = np.random.default_rng(seed)
    by_lv = {}
    movie_pads = {}
    for mp in movies:
        pads = E.read_movie(mp)
        movie_pads[mp] = pads
        pool.reset([0])
        I, F, _ = pool.wm_rollout([0], pads[None].astype(np.uint32))
        I, F = I[0], F[0]
        ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0) & (I[:, CI_LEVEL] > 2)
        for lv in np.unique(I[ctrl, CI_LEVEL]):
            lv = int(lv)
            idx = np.flatnonzero(ctrl & (I[:, CI_LEVEL] == lv))
            if len(idx) < 30:
                continue
            # Sample evenly spaced candidate frames across this level
            picks = idx[np.linspace(0, len(idx) - 1, min(12, len(idx)), dtype=int)]
            for f0 in picks:
                by_lv.setdefault(lv, []).append((mp, int(f0), I[f0].copy(), F[f0].copy()))

    lvs = sorted(by_lv.keys())
    selected = []
    # Round-robin across ALL levels so every single course, Bowser stage, and Cap stage gets equal coverage!
    idx_per = {lv: 0 for lv in lvs}
    for lv in lvs:
        rng.shuffle(by_lv[lv])
    while len(selected) < n_starts:
        added = False
        for lv in lvs:
            if idx_per[lv] < len(by_lv[lv]):
                selected.append(by_lv[lv][idx_per[lv]])
                idx_per[lv] += 1
                added = True
                if len(selected) >= n_starts:
                    break
        if not added:
            break
    print(f"[HER-Gen] Selected {len(selected)} balanced starts across {len(lvs)} distinct SM64 levels: {lvs}", flush=True)
    return selected, movie_pads


@torch.no_grad()
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v8_ei.pt"))
    ap.add_argument("--out-dir", default=os.path.join(BACKBONE_DIR, "data/v9/her_selfplay/s0"))
    ap.add_argument("--starts", type=int, default=96)
    ap.add_argument("--horizon", type=int, default=576, help="Frames per rollout (must be multiple of 16)")
    ap.add_argument("--keep-arms", type=int, default=16, help="Top diverse arms kept per start out of K=24")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    dev = torch.device("cuda")
    sch = Schema()
    G, Fc = sch.gi, sch.gf
    bb, _, _ = BV8.load_backbone_v8(args.ckpt, dev)
    bb.eval()

    pool = E.make_pool(24, threads=14)
    movies = [
        os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64"),
        os.path.join(E.V2, "ref/tas/full-120star-rikku-U.m64"),
    ]
    starts, movie_pads = collect_diverse_starts(pool, movies, n_starts=args.starts, seed=2026)

    K = 24
    n_v8 = 10
    n_uk = 8
    n_pk = K - n_v8 - n_uk
    n_chunks = args.horizon // CHUNK_F
    n_snaps = args.horizon // STEP_F  # 144 snapshots per arm!
    slots = list(range(K))
    rng = np.random.default_rng(777)

    # Open binary shard files for streaming writes (zero RAM bloat!)
    f_meta = open(os.path.join(args.out_dir, "meta.i64"), "wb")
    f_gi = open(os.path.join(args.out_dir, "gi.i32"), "wb")
    f_gf = open(os.path.join(args.out_dir, "gf.f32"), "wb")
    f_pads = open(os.path.join(args.out_dir, "pads.u32"), "wb")
    f_on = open(os.path.join(args.out_dir, "on.u16"), "wb")
    f_tn = open(os.path.join(args.out_dir, "tn.u16"), "wb")
    f_oi = open(os.path.join(args.out_dir, "oi.i32"), "wb")
    f_of = open(os.path.join(args.out_dir, "of.f32"), "wb")
    f_tri = open(os.path.join(args.out_dir, "tri.f32"), "wb")

    zero_wp = torch.zeros(n_v8, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(n_v8, bb.d, dtype=torch.float32, device=dev)
    no_star = torch.full((n_v8,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    total_snaps = 0
    total_frames = 0
    t0 = time.time()

    for si, (mp, f0, I0, F0) in enumerate(starts):
        h0 = pool.replay(0, movie_pads[mp][:f0 + 1])
        pool.load(slots, [h0] * K)
        p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
        lv0 = int(I0[CI_LEVEL])
        my0 = float(I0[CI_YAW]) * ANG2RAD
        fny0 = float(F0[E.cf("floor_ny")])
        hw0 = bool(I0[E.ci("has_wall")] > 0)

        # Random 360-deg distant 3D goals for the 10 BackboneV8-EI arms (forces walls/ramps/ledges/cliffs exploration!)
        r_ang = rng.uniform(-math.pi, math.pi, size=n_v8).astype(np.float32)
        r_dist = rng.uniform(1600.0, 5200.0, size=n_v8).astype(np.float32)
        r_dy = rng.uniform(-900.0, 1400.0, size=n_v8).astype(np.float32)
        goals_np = np.stack([p0[0] + r_dist * np.sin(r_ang), p0[1] + r_dy, p0[2] + r_dist * np.cos(r_ang)], -1).astype(np.float32)
        goals_t = torch.from_numpy(goals_np).to(dev)

        # Pre-generate 576f Ukikipedia Tech shots for arms 10..17 & Pink Noise for arms 18..23!
        th_uk, mg_uk, btn_uk = ukikipedia_tech_shots(float(rng.uniform(-math.pi, math.pi)), my0, fny0, hw0, args.horizon, n_uk, rng)
        # Rotate each Ukikipedia arm to a distinct 360-deg sector for max spatial entropy!
        for k in range(n_uk):
            th_uk[k] += float(k * (2.0 * math.pi / n_uk))

        th_pk = np.zeros((n_pk, args.horizon), np.float32)
        mg_pk = np.ones((n_pk, args.horizon), np.float32)
        btn_pk = np.zeros((n_pk, args.horizon, 3), np.float32)
        for k in range(n_pk):
            ang = float(rng.uniform(-math.pi, math.pi))
            for t in range(args.horizon):
                ang += float(rng.normal(0.0, 0.13))
                th_pk[k, t] = ang
            for b in range(3):
                t = 0
                while t < args.horizon:
                    if rng.random() < (0.08 if b == 0 else 0.04):
                        dur = int(rng.integers(2, 9))
                        btn_pk[k, t:min(args.horizon, t + dur), b] = 1.0
                        t += dur + int(rng.integers(3, 10))
                    else:
                        t += 1

        # Record full-RAM snapshots every 4 frames: [n_snaps + 1] states & [n_snaps] 4-frame pad groups!
        snaps = [pool.read(slots)]  # snapshot 0 (at t=0)
        pad4_list = []              # pad4_list[j] = [K, 4] pads transitioning snap[j] -> snap[j+1]

        for ci in range(n_chunks):
            s_cur = snaps[-1]
            # Query BackboneV8-EI for arms 0..n_v8-1
            s_v8 = {k_: torch.from_numpy(np.ascontiguousarray(s_cur[k_][:n_v8])).to(dev, non_blocking=True) for k_ in BV8.STATE_KEYS}
            pos_a = torch.stack([s_v8["gf"][:, Fc["pos_x"]], s_v8["gf"][:, Fc["pos_y"]], s_v8["gf"][:, Fc["pos_z"]]], -1)
            yaw_a = s_v8["gi"][:, G["yaw"]]
            pp = s_v8["pad_prev"]
            pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
            with torch.autocast("cuda", torch.bfloat16):
                za, ha, _ = bb.encode_state(s_v8)
                d_now = (goals_t - pos_a).norm(dim=-1)
                m_id = torch.where(d_now > 1200.0, 2, 1)
                far_f = BV8.mario_goal_vec(pos_a, yaw_a, goals_t)
                g_ctx = bb.build_goal_ctx(m_id, zero_wp, far_f, zero_zg, no_star,
                                          torch.zeros(n_v8, device=dev), torch.ones(n_v8, device=dev), torch.zeros(n_v8, device=dev))
                th_v8, mg_v8, btn_v8 = bb.sample_chunks_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, z_scale=1.55, temp_btn=0.45, temp_dir=0.45, n_mean_first=1)

            t_c = ci * CHUNK_F
            th_chunk = np.concatenate([th_v8.float().cpu().numpy(), th_uk[:, t_c:t_c + CHUNK_F], th_pk[:, t_c:t_c + CHUNK_F]], 0)
            mg_chunk = np.concatenate([mg_v8.float().cpu().numpy(), mg_uk[:, t_c:t_c + CHUNK_F], mg_pk[:, t_c:t_c + CHUNK_F]], 0)
            btn_chunk = np.concatenate([btn_v8.float().cpu().numpy(), btn_uk[:, t_c:t_c + CHUNK_F], btn_pk[:, t_c:t_c + CHUNK_F]], 0)
            btn_bits = (btn_chunk[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_chunk[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_chunk[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN

            # Step 4x4 frames, recording full RAM `pool.read(slots)` after every 4 frames!
            I_cur = s_cur["gi"]
            for sub in range(4):
                s0, s1 = sub * 4, (sub + 1) * 4
                cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                p4 = E.world_to_pad(th_chunk[:, s0:s1], mg_chunk[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
                I_sub, _, _ = pool.wm_rollout(slots, p4)
                I_cur = I_sub[:, -1]
                pad4_list.append(p4)
                snaps.append(pool.read(slots))

        # Score arms by spatial travel + vertical exploration + unique 300u cells visited -> keep top `keep_arms`!
        arm_scores = np.zeros(K, dtype=np.float32)
        for k in range(K):
            cells = set()
            max_r = 0.0
            max_dy = 0.0
            for j in range(1, len(snaps)):
                gi_k, gf_k = snaps[j]["gi"][k], snaps[j]["gf"][k]
                if int(gi_k[CI_LEVEL]) == lv0 and int(gi_k[CI_CTRL]) == 1:
                    px, py, pz = float(gf_k[CF_PX]), float(gf_k[CF_PY]), float(gf_k[CF_PZ])
                    cells.add((int(px // 300), int(py // 200), int(pz // 300)))
                    r = math.sqrt((px - p0[0]) ** 2 + (py - p0[1]) ** 2 + (pz - p0[2]) ** 2)
                    if r > max_r:
                        max_r = r
                    if py - p0[1] > max_dy:
                        max_dy = py - p0[1]
            arm_scores[k] = len(cells) * 150.0 + max_r + 1.5 * max_dy
        kept_arms = np.argsort(-arm_scores)[:args.keep_arms]

        # Stream kept arms directly to sm64bb binary shard files!
        for k in kept_arms:
            k = int(k)
            prev_idx = -1
            for j in range(len(snaps)):
                sn = snaps[j]
                gi_row = sn["gi"][k].astype(np.int32)
                gf_row = sn["gf"][k].astype(np.float32)
                if j == 0:
                    pp0 = np.uint32(int(sn["pad_prev"][k]) & 0xFFFFFFFF)
                    p4_row = np.array([pp0, pp0, pp0, pp0], dtype=np.uint32)
                else:
                    p4_row = pad4_list[j - 1][k].astype(np.uint32)

                # Pack active objects (om) & dynamic object triangles (slots N_STATIC_GEO..128)
                om_k = sn["om"][k]
                n_o = int(om_k.sum())
                tm_dyn = sn["tm"][k, N_STATIC_GEO:]
                n_t = int(tm_dyn.sum())

                # meta: [node(-1 = continuous/HER), frame, prev_local, events(0), npad(4), source(9)]
                meta_row = np.array([-1, j * STEP_F, prev_idx, 0, 4, 9], dtype=np.int64)
                f_meta.write(meta_row.tobytes())
                f_gi.write(gi_row.tobytes())
                f_gf.write(gf_row.tobytes())
                f_pads.write(p4_row.tobytes())
                f_on.write(np.uint16(n_o).tobytes())
                f_tn.write(np.uint16(n_t).tobytes())
                if n_o > 0:
                    f_oi.write(np.ascontiguousarray(sn["oi"][k, om_k], dtype=np.int32).tobytes())
                    f_of.write(np.ascontiguousarray(sn["of"][k, om_k], dtype=np.float32).tobytes())
                if n_t > 0:
                    f_tri.write(np.ascontiguousarray(sn["tri"][k, N_STATIC_GEO:][tm_dyn], dtype=np.float32).tobytes())

                prev_idx = total_snaps
                total_snaps += 1
            total_frames += args.horizon

        pool.free([h0])
        if (si + 1) % 16 == 0 or (si + 1) == len(starts):
            dt = time.time() - t0
            print(f"  [HER-Gen] start {si+1:3d}/{len(starts)} ({dt:5.1f}s) | {total_snaps:7,d} full-RAM 4f snapshots (= {total_frames:9,d} real SM64 frames!)", flush=True)

    for fh in (f_meta, f_gi, f_gf, f_pads, f_on, f_tn, f_oi, f_of, f_tri):
        fh.close()
    print(f"[HER-Gen DONE] Saved {total_snaps:,d} full-RAM snapshots ({total_frames:,d} real SM64 frames) -> {args.out_dir} in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
