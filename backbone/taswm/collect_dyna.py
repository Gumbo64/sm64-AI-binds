"""Collect Online Dyna Counterfactual + Ukikipedia TAS Tech Rollouts from our 120-star campaign!

Generates fresh off-policy & on-policy recovery transitions across ALL 120 stars (Castle hubs, slopes,
walls, moving-platform levels like BitS, DDD, RR, WDW, HMC, SSL, TTM, CCM, WF, BoB) using our full
suite of Ukikipedia TAS tech primitives:
  - Dive-Slide -> Rollout -> Landing Jump-Kick -> Double Jump (90-104 u/f slope surf!)
  - Crouch-Slide -> Slide-Kick -> Rollout (85-95 u/f!)
  - Slope / Stair / Ceiling BLJ (1-frame A mash + Z)
  - Firsty Wall-Kicks & Triple-Jumps
  - Hyperspeed Jump-Kick (HSJK)
  - VSC Dive-Recover & Long-Jump chains

Writes exact schema-compatible shards (`dyna_*.npz`) into `data/tech_train/` so `train_hyper_wm.py`
automatically trains on them in the next Dyna iteration!
"""
import argparse
import math
import os
import time
import numpy as np

import env as E
from collect_tech import (
    CI_CTRL, CF_FNY, CI_HAS_WALL, II, FI, classify_tech,
)
from warpweave_v3 import ukikipedia_tech_shots
import hyper_wm as HWM

CI_CAM = E.ci("cam_yaw")
CI_YAW = E.ci("yaw")
CI_PMODE = E.ci("play_mode")


def main():
    ap = argparse.ArgumentParser(description="Collect Online Dyna + Ukikipedia TAS Tech rollouts")
    ap.add_argument("--movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star.m64"))
    ap.add_argument("--out-dir", default=os.path.join(E.DATA_DIR, "tech_train"))
    ap.add_argument("--frames", type=float, default=400_000)
    ap.add_argument("--T", type=int, default=48)
    ap.add_argument("--branches", type=int, default=8, help="Ukikipedia tech branches per sampled state")
    ap.add_argument("--threads", type=int, default=14)
    ap.add_argument("--seed", type=int, default=909)
    args = ap.parse_args()

    if not os.path.exists(args.movie):
        args.movie = os.path.join(E.V2, "logs/campaign/t1/final.m64")

    rng = np.random.default_rng(args.seed)
    os.makedirs(args.out_dir, exist_ok=True)
    pads = E.read_movie(args.movie)
    T = args.T
    B_per = args.branches
    games = 64
    per_slot = games // B_per

    pool = E.make_pool(games, threads=args.threads)
    buf = dict(ints=[], flts=[], pads=[], pad_prev=[], ev=[], src=[], tech=[])
    total = 0
    shard = 0
    t0 = time.time()

    def flush():
        nonlocal shard, buf
        if not buf["ints"]:
            return
        out_p = os.path.join(args.out_dir, f"dyna_s{args.seed}_{shard:04d}.npz")
        np.savez(out_p, **{k: np.concatenate(v) for k, v in buf.items()})
        shard += 1
        buf = dict(ints=[], flts=[], pads=[], pad_prev=[], ev=[], src=[], tech=[])

    # Walk across the entire 120-star movie with stride ~420f (~1,700 diverse states across all 120 stars!)
    pos = 240
    h0 = pool.replay(0, pads[:pos])
    pool.load([0], [h0])
    pool.free([h0])
    stride = 380

    branch = []
    print(f"[collect_dyna] movie={os.path.basename(args.movie)} ({len(pads)}f) target={args.frames/1e3:.0f}k frames", flush=True)
    while pos + stride + T < len(pads) and total < args.frames:
        I, F, _ = pool.wm_rollout([0], pads[None, pos:pos + stride].astype(np.uint32))
        pos += stride
        ri, rf = I[0, -1], F[0, -1]
        if ri[CI_CTRL] == 1 and ri[CI_PMODE] == 0:
            hh = pool.save([0])[0]
            pprev = int(pads[pos - 1])
            branch.append((hh, ri.copy(), rf.copy(), pprev))

        if len(branch) >= per_slot or (pos + stride + T >= len(pads) and branch):
            walker_h = pool.save([0])[0]
            ids, hs, pl, pprevs, s0i, s0f, srcs = [], [], [], [], [], [], []
            for hh, r_i, r_f, pp in branch:
                myaw = float(r_i[CI_YAW]) * HWM.ANG2RAD
                cam = float(r_i[CI_CAM]) * HWM.ANG2RAD
                fny = float(r_f[CF_FNY])
                hw = bool(r_i[CI_HAS_WALL] > 0)
                # Random target direction biased forward/uphill/backward to exercise ALL 8 Ukikipedia tech families!
                gyaw = myaw + float(rng.uniform(-math.pi, math.pi))
                th, mg, btn = ukikipedia_tech_shots(gyaw, myaw, fny, hw, T, B_per, rng)
                for b in range(B_per):
                    bmask = (
                        (btn[b, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
                        | (btn[b, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
                        | (btn[b, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
                    )
                    p_seq = E.world_to_pad(th[b], mg[b], bmask, np.full(T, cam, np.float32))
                    ids.append(len(ids))
                    hs.append(hh)
                    pl.append(p_seq)
                    pprevs.append(pp)
                    s0i.append(r_i)
                    s0f.append(r_f)
                    srcs.append(4)  # src=4 -> online Dyna Ukikipedia counterfactual!

            pool.load(ids, hs)
            I2, F2, E2 = pool.wm_rollout(ids, np.stack(pl).astype(np.uint32))
            techs = np.array([classify_tech(I2[i], F2[i]) for i in range(len(ids))], dtype=np.uint8)
            ints = np.concatenate([np.stack(s0i)[:, None], I2], 1)[:, :, II]
            flts = np.concatenate([np.stack(s0f)[:, None], F2], 1)[:, :, FI]
            buf["ints"].append(ints.astype(np.int32))
            buf["flts"].append(flts.astype(np.float32))
            buf["pads"].append(np.stack(pl).astype(np.uint32))
            buf["pad_prev"].append(np.array(pprevs, np.uint32))
            buf["ev"].append(E2.astype(np.uint32))
            buf["src"].append(np.array(srcs, np.int8))
            buf["tech"].append(techs)
            total += len(ids) * T
            pool.free([b[0] for b in branch])
            branch = []
            pool.load([0], [walker_h])
            pool.free([walker_h])
            if sum(len(x) for x in buf["src"]) >= 2500:
                flush()
                print(f"  [collect_dyna] {total/1e3:.0f}k frames ({total/max(time.time()-t0,1e-3):.0f} f/s) pos={pos}/{len(pads)}", flush=True)

    if branch:
        pool.free([b[0] for b in branch])
    flush()
    print(f"[collect_dyna] DONE {total/1e3:.0f}k frames in {time.time()-t0:.1f}s -> {args.out_dir} (shards={shard})", flush=True)


if __name__ == "__main__":
    main()
