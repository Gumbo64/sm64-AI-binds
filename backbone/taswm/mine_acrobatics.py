"""Mine High-Purity Acrobatics (Wall-Kick Climbs, Island-Hop Leaps, Steep Slopes, Wing Flight & BLJ)
strictly from TRAINING 1f shards (`tas120`, `tas_2012`, `tas_rikku`, `run_t1` — ZERO held-out `full-70star-U.m64`!)
into a balanced native 1f `sm64bb` shard `backbone/data/v15/acrobatics/s0/` for `BackboneV15-Large` (`62M`)!"""
import os
import sys
import time
import numpy as np

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.data import Shard
from sm64bb.schema import Schema

# SM64 Action IDs
ACT_WALL_KICK_AIR = 0x03000886
ACT_AIR_HIT_WALL  = 0x000008A7
ACT_LONG_JUMP     = 0x03000888
ACT_TRIPLE_JUMP   = 0x01000882
ACT_FLYING        = 0x10880899
ACT_FLAG_AIR      = 0x00000800


def mine_shard(shard_dir: str, sch: Schema, is_wr: bool = True, max_per_cat: int = 120):
    s = Shard(os.path.join(shard_dir, "s0"), sch)
    G, F = sch.gi, sch.gf
    gi, gf = s.gi, s.gf
    N = s.n
    act = gi[:, G["action"]]
    lv = gi[:, G["level"]]
    ar = gi[:, G["area"]]
    ctrl = (gi[:, G["controllable"]] == 1) & (gi[:, G["play_mode"]] == 0)
    pos = np.stack([gf[:, F["pos_x"]], gf[:, F["pos_y"]], gf[:, F["pos_z"]]], -1)
    fv = gf[:, F["fwd_vel"]]
    fny = gf[:, F["floor_ny"]]

    cats = dict(wall_kick=[], island_leap=[], steep_slope=[], blj_hyper=[], wing_flight=[])

    def add_win(cat: str, a: int, b: int):
        a = max(0, a)
        b = min(N - 1, b)
        if b - a < 48 or b - a > 180:
            return
        if (lv[a:b + 1] != lv[a]).any() or (ar[a:b + 1] != ar[a]).any():
            return
        if ctrl[a:b + 1].mean() < 0.70:
            return
        # Deduplicate overlapping windows in same category
        for pa, pb in cats[cat]:
            if not (b + 16 < pa or a > pb + 16):
                return
        cats[cat].append((a, b))

    # 1) Wall-Kick Climbs: frames with ACT_WALL_KICK_AIR or ACT_AIR_HIT_WALL followed by upward climb!
    wk_idx = np.flatnonzero(ctrl & ((act == ACT_WALL_KICK_AIR) | (act == ACT_AIR_HIT_WALL)))
    for t in wk_idx[::4]:
        if len(cats["wall_kick"]) >= max_per_cat:
            break
        t0, t1 = max(0, int(t) - 24), min(N - 1, int(t) + 96)
        dy = float(pos[t1, 1] - pos[t0, 1])
        if dy >= (180.0 if is_wr else 360.0):
            add_win("wall_kick", t0, t1)

    # 2) Island-Hop Airborne Leaps: sustained air >= 24f covering horizontal >= 750u and landing cleanly!
    is_air = ((act & ACT_FLAG_AIR) != 0) & ctrl
    t = 24
    while t < N - 110 and len(cats["island_leap"]) < max_per_cat:
        if is_air[t]:
            t_end = t
            while t_end < N - 24 and is_air[t_end]:
                t_end += 1
            air_len = t_end - t
            if air_len >= 24 and lv[t_end] == lv[t]:
                dh = float(np.hypot(pos[t_end, 0] - pos[t, 0], pos[t_end, 2] - pos[t, 2]))
                dy = float(pos[t_end, 1] - pos[t, 1])
                if dh >= (750.0 if is_wr else 1100.0) and dy > -1800.0:
                    add_win("island_leap", t - 24, min(t_end + 32, t + 128))
            t = t_end + 8
        else:
            t += 1

    # 3) Steep-Slope Skips: walkable/steep slope `0.35 < floor_ny < 0.78` with high speed or climb!
    if is_wr:
        sl_idx = np.flatnonzero(ctrl & (fny > 0.35) & (fny < 0.78) & (np.abs(fv) > 36.0))
        for t in sl_idx[::16]:
            if len(cats["steep_slope"]) >= max_per_cat:
                break
            t0, t1 = max(0, int(t) - 20), min(N - 1, int(t) + 88)
            disp = float(np.linalg.norm(pos[t1] - pos[t0]))
            if disp >= 700.0:
                add_win("steep_slope", t0, t1)

    # 4) BLJ / Hyperspeed (`|fwd_vel| > 60` or `fwd_vel < -45`!)
    if is_wr:
        blj_idx = np.flatnonzero(ctrl & ((fv < -45.0) | (fv > 75.0)))
        for t in blj_idx[::12]:
            if len(cats["blj_hyper"]) >= max_per_cat:
                break
            add_win("blj_hyper", int(t) - 24, int(t) + 88)

    # 5) Wing Cap Flight (`ACT_FLYING`)
    if is_wr:
        fl_idx = np.flatnonzero(ctrl & (act == ACT_FLYING))
        for t in fl_idx[::24]:
            if len(cats["wing_flight"]) >= max_per_cat:
                break
            add_win("wing_flight", int(t) - 16, int(t) + 112)

    all_wins = []
    for cname, ws in cats.items():
        for a, b in ws:
            all_wins.append((cname, a, b))
    print(f"  [{os.path.basename(shard_dir):12s}] " + " ".join(f"{k}={len(v)}" for k, v in cats.items()), flush=True)
    return s, all_wins


def main():
    t0 = time.time()
    sch = Schema()
    data_root = os.path.join(BACKBONE_DIR, "data")
    out_dir = os.path.join(data_root, "v15/acrobatics/s0")
    os.makedirs(out_dir, exist_ok=True)
    z_dst = os.path.join(data_root, "v15/acrobatics/zones")
    if not os.path.exists(z_dst):
        os.symlink("../../tas120/zones", z_dst)

    sources = [
        (os.path.join(data_root, "tas120"), True, 110),
        (os.path.join(data_root, "v8/tas_2012"), True, 110),
        (os.path.join(data_root, "v8/tas_rikku"), True, 110),
        (os.path.join(data_root, "v8/run_t1"), False, 90),
    ]

    f_meta = open(os.path.join(out_dir, "meta.i64"), "wb")
    f_gi = open(os.path.join(out_dir, "gi.i32"), "wb")
    f_gf = open(os.path.join(out_dir, "gf.f32"), "wb")
    f_pads = open(os.path.join(out_dir, "pads.u32"), "wb")
    f_on = open(os.path.join(out_dir, "on.u16"), "wb")
    f_tn = open(os.path.join(out_dir, "tn.u16"), "wb")
    f_oi = open(os.path.join(out_dir, "oi.i32"), "wb")
    f_of = open(os.path.join(out_dir, "of.f32"), "wb")
    f_tri = open(os.path.join(out_dir, "tri.f32"), "wb")

    ep_id = 0
    total_snaps = 0
    for src_dir, is_wr, cap in sources:
        s, wins = mine_shard(src_dir, sch, is_wr=is_wr, max_per_cat=cap)
        for cname, a, b in wins:
            prev_idx = -1
            for local_t, idx in enumerate(range(a, b + 1)):
                meta_row = np.array([ep_id, local_t, prev_idx, 0, 0, 0], dtype=np.int64)
                f_meta.write(meta_row.tobytes())
                f_gi.write(np.ascontiguousarray(s.gi[idx]).tobytes())
                f_gf.write(np.ascontiguousarray(s.gf[idx]).tobytes())
                f_pads.write(np.ascontiguousarray(s.pads[idx]).tobytes())
                o0, o1 = int(s.ooff[idx]), int(s.ooff[idx + 1])
                t0_i, t1_i = int(s.toff[idx]), int(s.toff[idx + 1])
                n_o, n_t = o1 - o0, t1_i - t0_i
                f_on.write(np.array([n_o], dtype=np.uint16).tobytes())
                f_tn.write(np.array([n_t], dtype=np.uint16).tobytes())
                if n_o > 0:
                    f_oi.write(np.ascontiguousarray(s.oi[o0:o1]).tobytes())
                    f_of.write(np.ascontiguousarray(s.of[o0:o1]).tobytes())
                if n_t > 0:
                    f_tri.write(np.ascontiguousarray(s.tri[t0_i:t1_i]).tobytes())
                prev_idx = total_snaps
                total_snaps += 1
            ep_id += 1

    for fp in (f_meta, f_gi, f_gf, f_pads, f_on, f_tn, f_oi, f_of, f_tri):
        fp.close()
    print(f"[MineAcrobatics DONE in {time.time()-t0:.1f}s] Exported {ep_id} episodes -> {total_snaps:,d} exact 1f frames in {out_dir}", flush=True)


if __name__ == "__main__":
    main()
