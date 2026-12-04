"""Collect high-value TAS-tech + campaign + counterfactual transitions for HyperMarioWM & ComboProposer.

Key improvements over legacy collect.py:
- Records real `pad_prev` (actual frame t-1 pad before rollout t=0, eliminating zero-padding bug).
- Oversamples advanced TAS techniques:
    * BLJ / backwards speed (fwd_vel < -25 or > 52, long jump actions)
    * Steep slopes / slope superjumps (floor_ny < 0.88)
    * Wall kicks / air-wall interactions / ledge grabs / dive-rollouts / triple jumps / slide kicks
- Includes 0-star TAS (BLJs!), 16-star TAS (BLJs + slopes!), 120-star TASes (2012, 2026, rikku),
  IL TASes (WKWW, Wild Blue, Chomp, etc.), AND our own 120-star campaign `t1/final.m64`.
- Strictly holds out `full-70star-U.m64` and `q15-pw1-s3` for honest evaluation!
"""
import argparse
import glob
import json
import os
import time
import numpy as np
import env as E

KEEP_I = [
    "action", "prev_action", "action_state", "action_arg", "action_timer", "mario_flags",
    "health", "cap_timer", "invinc_timer", "hurt_counter", "wall_kick_timer", "double_jump_timer",
    "frames_since_a", "frames_since_b", "yaw", "pitch", "angvel_y", "twirl_yaw", "slide_yaw",
    "intended_yaw", "holding", "floor_type", "floor_is_obj", "has_wall", "water_level",
    "cam_yaw", "level", "area", "controllable", "collided_types", "global_timer", "play_mode",
]
KEEP_F = E.FLT_COLS[:22] + ["w0_y"]
II = [E.ci(n) for n in KEEP_I]
FI = [E.cf(n) for n in KEEP_F]

CI_ACTION = E.ci("action")
CI_CTRL = E.ci("controllable")
CI_HAS_WALL = E.ci("has_wall")
CI_WK_TMR = E.ci("wall_kick_timer")
CF_FWD = E.cf("fwd_vel")
CF_FNY = E.cf("floor_ny")

# Special SM64 actions worth oversampling
TECH_ACTIONS = {
    0x03000888,  # ACT_LONG_JUMP
    0x0000047F,  # ACT_LONG_JUMP_LAND
    0x03000886,  # ACT_WALL_KICK_AIR
    0x01000882,  # ACT_TRIPLE_JUMP
    0x01000887,  # ACT_SIDE_FLIP
    0x01000883,  # ACT_BACKFLIP
    0x0188088A,  # ACT_DIVE
    0x00880456,  # ACT_DIVE_SLIDE
    0x018008AC,  # ACT_SLIDE_KICK
    0x0080045A,  # ACT_SLIDE_KICK_SLIDE
    0x03000889,  # ACT_SPECIAL_TRIPLE_JUMP
    0x0000034B,  # ACT_LEDGE_GRAB
    0x01000894,  # ACT_FLYING
    0x00840452,  # ACT_BUTT_SLIDE
    0x008C0454,  # ACT_CROUCH_SLIDE
}


def noisy(p, rng, sig, flip):
    btn, x, y = E.unpack_pads(p)
    x = np.clip(x + rng.normal(0, sig, x.shape), -128, 127).round()
    y = np.clip(y + rng.normal(0, sig, y.shape), -128, 127).round()
    for bit in (E.A_BTN, E.B_BTN, E.Z_BTN):
        m = rng.random(btn.shape) < flip * (1.0 if bit == E.A_BTN else 0.5)
        btn = np.where(m, btn ^ bit, btn)
    return E.pack_pads(btn, x, y)


def tech_perturb(p, rng):
    """Structured button-timing & BLJ/slope perturbation around a movie clip."""
    btn, x, y = E.unpack_pads(p)
    mode = int(rng.integers(0, 4))
    if mode == 0:
        # Shift button presses by ±1..3 frames (frame-exact timing counterfactuals!)
        sh = int(rng.choice([-3, -2, -1, 1, 2, 3]))
        btn = np.roll(btn, sh)
        if sh > 0:
            btn[:sh] = 0
        else:
            btn[sh:] = 0
    elif mode == 1:
        # BLJ A-mash burst with Z held
        s = int(rng.integers(0, max(1, len(p) - 16)))
        d = int(rng.integers(8, min(28, len(p) - s + 1)))
        btn[s:s + d] |= E.Z_BTN
        btn[s:s + d:2] |= E.A_BTN
        btn[s + 1:s + d:2] &= np.uint32(0xFFFF ^ E.A_BTN)
    elif mode == 2:
        # Insert dive-rollout or jump-kick burst
        s = int(rng.integers(0, max(1, len(p) - 10)))
        btn[s:s + 2] |= E.B_BTN
        btn[s + 3:s + 5] |= E.A_BTN
    else:
        # Rotate stick by random angle offset (slope/wall-kick angle counterfactual!)
        ang = rng.uniform(-0.7, 0.7)
        c, sn = np.cos(ang), np.sin(ang)
        nx = np.clip(np.round(x * c - y * sn), -128, 127)
        ny = np.clip(np.round(x * sn + y * c), -128, 127)
        x, y = nx, ny
    return E.pack_pads(btn, x, y)


def random_ctrl(T, rng):
    out, t = [], 0
    while t < T:
        d = int(rng.integers(4, 24))
        ang = rng.uniform(0, 2 * np.pi)
        mag = rng.choice([0, 40, 80, 127], p=[0.08, 0.12, 0.2, 0.6])
        x = np.full(d, np.cos(ang) * mag)
        y = np.full(d, np.sin(ang) * mag)
        btn = np.zeros(d, np.uint32)
        if rng.random() < 0.65:
            s = int(rng.integers(0, d))
            btn[s:s + int(rng.integers(1, 10))] |= E.A_BTN
        if rng.random() < 0.25:
            btn[int(rng.integers(0, d))] |= E.B_BTN
        if rng.random() < 0.20:
            s = int(rng.integers(0, d))
            btn[s:s + int(rng.integers(1, 8))] |= E.Z_BTN
        out.append(E.pack_pads(btn, x, y))
        t += d
    return np.concatenate(out)[:T]


def classify_tech(I_win, F_win):
    """Classify a window into tech tags (bitmask):
    1=BLJ/fast, 2=steep_slope, 4=wall_kick/wall, 8=advanced_action."""
    fv = F_win[:, CF_FWD]
    fny = F_win[:, CF_FNY]
    acts = I_win[:, CI_ACTION]
    hw = I_win[:, CI_HAS_WALL]
    wk = I_win[:, CI_WK_TMR]
    tag = 0
    if (fv < -20.0).any() or (fv > 52.0).any():
        tag |= 1
    if ((fny > 0.01) & (fny < 0.88)).any():
        tag |= 2
    if (wk > 0).any() or (hw > 0).any():
        tag |= 4
    if any(int(a) in TECH_ACTIONS for a in acts):
        tag |= 8
    return tag


def get_movie_list(split: str):
    tas_dir = os.path.join(E.V2, "ref/tas")
    binds_tas = "/workspaces/sm64-combined/sm64-binds/tas"
    if split == "held":
        return [
            (os.path.join(tas_dir, "full-70star-U.m64"), 1.0),
        ] + [(p, 1.0) for p in sorted(glob.glob(os.path.join(E.V2, "runs/q15-pw1-s3/frontier-*.m64")))[:8]]

    # Train: diverse TASes (including 0-star BLJ, 16-star, 120-star, ILs) + our own t1/final.m64!
    movies = [
        (os.path.join(binds_tas, "tasvideos-2016M-0star.m64"), 3.0),     # dense BLJs!
        (os.path.join(binds_tas, "tasvideos-6943M-16star.m64"), 2.0),    # BLJs + slopes!
        (os.path.join(tas_dir, "full-120star-2026-U.m64"), 1.5),
        (os.path.join(tas_dir, "full-120star-2012-U.m64"), 1.0),
        (os.path.join(tas_dir, "full-120star-rikku-U.m64"), 1.0),
        (os.path.join(E.V2, "logs/campaign/t1/final.m64"), 1.0),         # our own 120-star campaign!
    ]
    for il in sorted(glob.glob(os.path.join(tas_dir, "il-*.m64"))):
        movies.append((il, 2.0))
    return [(m, w) for m, w in movies if os.path.exists(m)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="train", choices=["train", "held"])
    ap.add_argument("--frames", type=float, default=2.5e6)
    ap.add_argument("--T", type=int, default=48)
    ap.add_argument("--games", type=int, default=64)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    out_dir = os.path.join(E.DATA_DIR, f"tech_{args.split}")
    os.makedirs(out_dir, exist_ok=True)
    movies = get_movie_list(args.split)
    print(f"[collect_tech] split={args.split} movies={len(movies)} target={args.frames/1e6:.2f}M frames", flush=True)

    pool = E.make_pool(args.games, args.threads)
    T = args.T
    # 4 branches per state for train (movie, tech_perturb, noise16, rand), 2 for held (movie, noise16)
    kinds = ["movie", "tech", "noise16", "rand"] if args.split == "train" else ["movie", "noise16"]
    nb = len(kinds)
    per_slot = args.games // nb

    buf = dict(ints=[], flts=[], pads=[], pad_prev=[], ev=[], src=[], tech=[])
    total = 0
    shard = 0
    tech_counts = {0: 0, 1: 0, 2: 0, 4: 0, 8: 0}
    t0 = time.time()

    def flush():
        nonlocal shard, buf
        if not buf["ints"]:
            return
        np.savez(
            os.path.join(out_dir, f"s{args.seed}_{shard:04d}.npz"),
            **{k: np.concatenate(v) for k, v in buf.items()},
        )
        shard += 1
        buf = dict(ints=[], flts=[], pads=[], pad_prev=[], ev=[], src=[], tech=[])

    # Walk each movie, sampling EVERY tech-rich frame window heavily and regular frames sparsely
    stride_base = 24 if args.split == "train" else 48
    for mi, (mpath, weight) in enumerate(movies):
        if total >= args.frames:
            break
        pads = E.read_movie(mpath)
        if len(pads) < 400:
            continue
        is_t1 = "t1/final.m64" in mpath
        # For very long movies (t1 is 726k frames), cap stride so we cover ALL 120 stars evenly
        chunk = 180 if is_t1 else max(16, int(stride_base / weight))
        pool.reset([0])
        pos = 180 if len(pads) > 600 else 20
        h = pool.replay(0, pads[:pos])
        pool.load([0], [h])
        pool.free([h])

        branch = []  # (handle, pos, ri, rf, prev_pad, tech_tag)
        while pos + chunk + T < len(pads) and total < args.frames:
            I, F, _ = pool.wm_rollout([0], pads[None, pos:pos + chunk])
            pos += chunk
            # Check if controllable and interesting
            if I[0, -1, CI_CTRL]:
                tag = classify_tech(I[0], F[0])
                keep_prob = 1.0 if (tag & 1) else (0.95 if (tag & 2) else (0.75 if (tag & 12) else (0.25 if not is_t1 else 0.35)))
                if rng.random() < keep_prob:
                    hh = pool.save([0])[0]
                    pprev = int(pads[pos - 1]) if pos > 0 else 0
                    branch.append((hh, pos, I[0, -1].copy(), F[0, -1].copy(), pprev, tag))
                    if tag == 0:
                        tech_counts[0] += 1
                    else:
                        for bit in (1, 2, 4, 8):
                            if tag & bit:
                                tech_counts[bit] += 1

            if len(branch) >= per_slot or (pos + chunk + T >= len(pads) and branch):
                # Save walker position before using slots 0..G-1
                walker_h = pool.save([0])[0]
                ids, hs, pl, pprevs, s0i, s0f, srcs, techs = [], [], [], [], [], [], [], []
                for hh, p0, ri, rf, pprev, tag in branch:
                    base = pads[p0:p0 + T]
                    for ki, k in enumerate(kinds):
                        if k == "movie":
                            pp = base
                        elif k == "tech":
                            pp = tech_perturb(base, rng)
                        elif k == "noise16":
                            pp = noisy(base, rng, 16, 0.04)
                        else:
                            pp = random_ctrl(T, rng)
                        ids.append(len(ids))
                        hs.append(hh)
                        pl.append(pp)
                        pprevs.append(pprev)
                        s0i.append(ri)
                        s0f.append(rf)
                        srcs.append(ki)
                        techs.append(tag)
                pool.load(ids, hs)
                I2, F2, E2 = pool.wm_rollout(ids, np.stack(pl).astype(np.uint32))
                ints = np.concatenate([np.stack(s0i)[:, None], I2], 1)[:, :, II]
                flts = np.concatenate([np.stack(s0f)[:, None], F2], 1)[:, :, FI]
                buf["ints"].append(ints.astype(np.int32))
                buf["flts"].append(flts.astype(np.float32))
                buf["pads"].append(np.stack(pl).astype(np.uint32))
                buf["pad_prev"].append(np.array(pprevs, np.uint32))
                buf["ev"].append(E2.astype(np.uint32))
                buf["src"].append(np.array(srcs, np.int8))
                buf["tech"].append(np.array(techs, np.uint8))
                total += len(ids) * T
                pool.free([b[0] for b in branch])
                branch = []
                # Restore walker cleanly without full replay!
                pool.load([0], [walker_h])
                pool.free([walker_h])
                if sum(len(x) for x in buf["src"]) >= 3000:
                    flush()
        if branch:
            pool.free([b[0] for b in branch])
        el = time.time() - t0
        print(
            f"  movie {mi+1}/{len(movies)} ({os.path.basename(mpath)}): "
            f"{total/1e6:.2f}M frames ({total/max(el,1e-3):.0f} f/s) "
            f"tags[blj={tech_counts[1]} slope={tech_counts[2]} wall={tech_counts[4]} act={tech_counts[8]} plain={tech_counts[0]}]",
            flush=True,
        )
    flush()
    meta = dict(KEEP_I=KEEP_I, KEEP_F=KEEP_F, kinds=kinds, T=T, tech_counts=tech_counts, total_frames=total)
    json.dump(meta, open(os.path.join(out_dir, "meta.json"), "w"), indent=2)
    print(f"[collect_tech] DONE {total/1e6:.2f}M frames in {time.time()-t0:.1f}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
