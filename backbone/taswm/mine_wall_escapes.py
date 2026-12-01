"""Mine Verified Fast Wall-Collision & Hard-Stop Escape Sequences from the 6-Hour 120-Star Campaign (`run_t1`)!

Scans all 726,376 exact 1-frame full-RAM snapshots of `backbone/data/v8/run_t1/s0/` for frames where Mario
experiences a wall contact, bonk, knockback, ledge grab, steep-slope slip, or corner hard-stop AND cleanly
escapes over the next 64-96 frames (net displacement >= 550u OR altitude climb >= +260u, fast speed >= 24 u/f,
no stalling).

Exports ONLY those fast verified recovery windows into a native 1f `sm64bb` shard (`backbone/data/v12/wall_escapes/s0/`)
with clean episode boundaries (`meta[:, 0] = ep_id`) so `BackboneV12-WallRadar` learns real wall-detour & hard-stop
recovery skills WITHOUT any slow wandering dilution!
"""
import os
import sys
import time
import numpy as np

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.data import Shard
from sm64bb.schema import Schema

# Hard-stop / collision / bonk / ledge / wall-kick SM64 action IDs
HARD_STOP_ACTIONS = {
    0x03000886,  # ACT_WALL_KICK_AIR
    0x010208B0,  # ACT_GROUND_BONK
    0x010208B1,  # ACT_BACKWARD_GROUND_KB
    0x010208B2,  # ACT_HARD_BACKWARD_GROUND_KB
    0x010208B3,  # ACT_SOFT_BACKWARD_GROUND_KB
    0x010208B4,  # ACT_HARD_FORWARD_GROUND_KB
    0x010208B5,  # ACT_FORWARD_GROUND_KB
    0x010208B6,  # ACT_SOFT_FORWARD_GROUND_KB
    0x010208B7,  # ACT_BACKWARD_AIR_KB
    0x010208B8,  # ACT_FORWARD_AIR_KB
    0x010208B9,  # ACT_HARD_FORWARD_AIR_KB
    0x010208BA,  # ACT_HARD_BACKWARD_AIR_KB
    0x010208BB,  # ACT_AIR_HIT_WALL
    0x000008A7,  # ACT_LEDGE_GRAB
    0x000008A8,  # ACT_LEDGE_CLIMB_SLOW_1
    0x000008A9,  # ACT_LEDGE_CLIMB_SLOW_2
    0x000008AA,  # ACT_LEDGE_CLIMB_FAST
    0x04000440,  # ACT_BRAKING
    0x04000441,  # ACT_BRAKING_STOP
    0x00020460,  # ACT_DECELERATING
    0x00800445,  # ACT_START_CROUCHING
}


def main():
    t0 = time.time()
    sch = Schema()
    G, Fc = sch.gi, sch.gf
    in_dir = os.path.join(BACKBONE_DIR, "data/v8/run_t1/s0")
    out_dir = os.path.join(BACKBONE_DIR, "data/v12/wall_escapes/s0")
    os.makedirs(out_dir, exist_ok=True)

    sh = Shard(in_dir, sch)
    N = sh.n
    gi, gf = sh.gi, sh.gf
    pos = np.stack([gf[:, Fc["pos_x"]], gf[:, Fc["pos_y"]], gf[:, Fc["pos_z"]]], -1)
    fv = np.abs(gf[:, Fc["fwd_vel"]])
    fny = gf[:, Fc["floor_ny"]]
    lvls = gi[:, G["level"]]
    areas = gi[:, G["area"]]
    ctrl = (gi[:, G["controllable"]] == 1) & (gi[:, G["play_mode"]] == 0) & (lvls > 2)
    has_wall = gi[:, G["has_wall"]] > 0
    wk_tmr = gi[:, G["wall_kick_timer"]] > 0
    acts = gi[:, G["action"]]
    is_hard_act = np.isin(acts, list(HARD_STOP_ACTIONS))

    # Collision / hard-stop trigger frame
    trig = ctrl & (has_wall | wk_tmr | is_hard_act | ((fv < 6.0) & (fny < 0.85)))
    trig_idx = np.flatnonzero(trig)
    print(f"[WallMine] Loaded run_t1 ({N:,d}f) -> {len(trig_idx):,d} wall/hard-stop frames", flush=True)

    # Filter for FAST, CLEAN ESCAPES: over next 64f (same level/area, controllable),
    # Mario travels >= 550u OR climbs dy >= +260u with fast recovery speed >= 24 u/f!
    windows = []  # (start_f, end_f) non-overlapping recovery episodes (incl. 16f pre-context + 112f recovery!)
    last_end = -1
    for t in trig_idx:
        t = int(t)
        if t < 20 or t + 112 >= N or t < last_end:
            continue
        if not ctrl[t:t + 72].all():
            continue
        if (lvls[t:t + 96] != lvls[t]).any() or (areas[t:t + 96] != areas[t]).any():
            continue
        disp64 = float(np.linalg.norm(pos[t + 64] - pos[t]))
        dy64 = float(pos[t + 64, 1] - pos[t, 1])
        mean_spd = float(fv[t + 16:t + 64].mean())
        stuck_cnt = int((fv[t + 16:t + 64] < 4.0).sum())
        if ((disp64 >= 550.0) or (dy64 >= 260.0)) and (mean_spd >= 24.0) and (stuck_cnt <= 8):
            s_w = max(0, t - 16)
            e_w = min(N - 1, t + 112)
            # Ensure whole window stays in same level/area
            if (lvls[s_w:e_w + 1] == lvls[t]).all() and (areas[s_w:e_w + 1] == areas[t]).all():
                windows.append((s_w, e_w))
                last_end = e_w + 1

    print(f"[WallMine] Found {len(windows):,d} verified fast wall/hard-stop escape episodes (~{sum(e-s+1 for s,e in windows):,d} frames)!", flush=True)

    # Cap at ~85,000 frames (uniformly subsampled across all courses if more) so it's super rich & balanced
    if len(windows) > 650:
        picks = np.linspace(0, len(windows) - 1, 650, dtype=int)
        windows = [windows[i] for i in picks]

    # Write native sm64bb 1f shard (with exact ep_id in meta[:, 0] and prev chain in meta[:, 2]!)
    f_meta = open(os.path.join(out_dir, "meta.i64"), "wb")
    f_gi = open(os.path.join(out_dir, "gi.i32"), "wb")
    f_gf = open(os.path.join(out_dir, "gf.f32"), "wb")
    f_pads = open(os.path.join(out_dir, "pads.u32"), "wb")
    f_on = open(os.path.join(out_dir, "on.u16"), "wb")
    f_tn = open(os.path.join(out_dir, "tn.u16"), "wb")
    f_oi = open(os.path.join(out_dir, "oi.i32"), "wb")
    f_of = open(os.path.join(out_dir, "of.f32"), "wb")
    f_tri = open(os.path.join(out_dir, "tri.f32"), "wb")

    tot = 0
    for epi, (s_w, e_w) in enumerate(windows):
        prev_idx = -1
        for i in range(s_w, e_w + 1):
            a_o, n_o = int(sh.ooff[i]), int(sh.on[i])
            a_t, n_t = int(sh.toff[i]), int(sh.tn[i])
            m_row = np.array([epi, i - s_w, prev_idx, int(sh.meta[i, 3]), 0, 0], dtype=np.int64)
            f_meta.write(m_row.tobytes())
            f_gi.write(sh.gi[i].tobytes())
            f_gf.write(sh.gf[i].tobytes())
            f_pads.write(sh.pads[i].tobytes())
            f_on.write(np.array([n_o], dtype=np.uint16).tobytes())
            f_tn.write(np.array([n_t], dtype=np.uint16).tobytes())
            if n_o > 0:
                f_oi.write(sh.oi[a_o:a_o + n_o].tobytes())
                f_of.write(sh.of[a_o:a_o + n_o].tobytes())
            if n_t > 0:
                f_tri.write(sh.tri[a_t:a_t + n_t].tobytes())
            prev_idx = tot
            tot += 1

    for fp in (f_meta, f_gi, f_gf, f_pads, f_on, f_tn, f_oi, f_of, f_tri):
        fp.close()
    # Symlink zones from run_t1 so V8Corpus finds every zone!
    z_dst = os.path.join(BACKBONE_DIR, "data/v12/wall_escapes/zones")
    z_src = os.path.join(BACKBONE_DIR, "data/v8/run_t1/zones")
    if os.path.isdir(z_src) and not os.path.exists(z_dst):
        os.symlink(z_src, z_dst)
    print(f"[WallMine DONE in {time.time()-t0:.1f}s] Wrote {len(windows)} episodes ({tot:,d} exact 1f frames) -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
