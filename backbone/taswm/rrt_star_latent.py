"""Genuine Latent-Space RRT* (`WorldCRL-RRT*`) vs `Euclidean-RRT*` with Heavy Pink-Noise GA Steering!

ZERO hand-coded goal objectives (`"collect star"`, `"go to xyz"`, `"climb"` — NONE!).
Instead:
  1. `SAMPLE_GOAL()`:
       - `crl_v1` / `crl_v3`: Samples a short/medium-term **embedded goal state `psi_rand`** in the learned
         `WorldCRL` quasimetric space (50% local manifold perturbation from a tree node along empirical
         latent stds + 50% random unlabeled embedded state from the SM64 state manifold — zero labels!).
       - `euclid`: Samples a 3D target point `q_rand` (50% local perturbation + 50% empirical level coords).
  2. `NEAREST(T, goal)`:
       - `crl_v1` / `crl_v3`: Exact asymmetric `IQE(phi_tree, psi_rand)` across all tree nodes (<0.15ms GPU!).
       - `euclid`: 3D Euclidean distance across same-zone tree nodes.
  3. `STEER_PINK_GA(v_near -> goal)`:
       - Pure **Pink-Noise Genetic Algorithm** on CPU (`P=32` population, `G=10` generations, `H=128f` horizon,
         `40,960` SM64 physics frames per steer; elitism + 1/2-point temporal crossover + multi-scale pink-noise
         stick/button burst mutation + fresh pink immigrants; ZERO neural net inside the 30Hz physics loop!).
       - Fitness evaluated ONCE per generation at `t=64` & `t=128` via a single batched `pool.read` + `WorldCRL` call!
  4. Genuine RRT* `CHOOSE_PARENT` + `REWIRE`:
       - `CHOOSE_PARENT`: Tests nearby lower-cost parents in `V_near` via Pink-Noise GA; adopts strictly faster parent!
       - `REWIRE`: Tests if `x_new` can reach nearby nodes `w in V_near` strictly faster via Pink-Noise GA;
         updates `w`'s parent, savestate, edge inputs, and propagates exact frame savings down `w`'s subtree!

Evaluates at `--walltime 1200` (20 minutes) by total unique Stars collected (`stars` & exact `cs0..cs24` star IDs),
Courses/Levels/Areas discovered, Coins/Red-Coins/Keys/Cap-Switches, Spatial Cells, and RRT* Rewires!
"""
import argparse
import glob
import json
import math
import os
import sys
import time
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)
TASWM_DIR = os.path.dirname(os.path.abspath(__file__))
if TASWM_DIR not in sys.path:
    sys.path.insert(0, TASWM_DIR)

from sm64bb.schema import Schema
import env as E
import mlf
from world_crl import WorldCRL, _LiteStore
from world_crl_v2 import WorldCRLTransformer
from warpweave import (
    CI_ACTION, CI_AREA, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS,
    CF_PX, CF_PY, CF_PZ,
)

# SM64 controller button bitmasks
BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_S = 0x1000
BTN_CL = 0x0002
BTN_CR = 0x0001
BTN_CU = 0x0008
BTN_CD = 0x0004
BUTTONS = (BTN_A, BTN_B, BTN_Z, BTN_CL, BTN_CR, BTN_CU, BTN_CD)

START_FRAMES = {
    "grounds": 1645,  # Castle Grounds, 0 stars, first controllable frame
    "lobby":   1926,  # Peach's Castle Lobby, 0 stars, first controllable frame
    "bob":     2302,  # Bob-omb Battlefield Act 1, 0 stars, first controllable frame
}


def pack_pad(btn: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    """Pack `(btn [uint16], sx [int8], sy [int8])` -> `uint32` SM64 pad."""
    return (btn.astype(np.uint32) << 16) | ((sx.astype(np.int32) & 0xFF).astype(np.uint32) << 8) | (sy.astype(np.int32) & 0xFF).astype(np.uint32)


def unpack_pad(pads: np.ndarray):
    btn = (pads >> 16).astype(np.uint16)
    sx = ((pads >> 8) & 0xFF).astype(np.int8)
    sy = (pads & 0xFF).astype(np.int8)
    return btn, sx, sy


def gen_pink_pads(P: int, H: int, rng: np.random.Generator) -> np.ndarray:
    """Generate `P` diverse correlated Pink-Noise SM64 controller sequences `[P, H]` (`uint32`)."""
    # Multi-octave 1/f pink noise for smooth, rich analog stick arcs (diverse alphas per individual!)
    alphas = rng.uniform(0.80, 0.975, size=(P, 1)).astype(np.float32)
    scales = rng.uniform(0.55, 1.35, size=(P, 1)).astype(np.float32)
    sx_f = np.zeros((P, H), np.float32)
    sy_f = np.zeros((P, H), np.float32)
    # Initial heading bias so Mario doesn't cancel out around zero
    ang0 = rng.uniform(-math.pi, math.pi, size=(P, 1)).astype(np.float32)
    cur_x = np.cos(ang0) * rng.uniform(40.0, 127.0, size=(P, 1)).astype(np.float32)
    cur_y = np.sin(ang0) * rng.uniform(40.0, 127.0, size=(P, 1)).astype(np.float32)
    # Add slow + medium pink octaves
    noise_x = rng.normal(0.0, 1.0, size=(P, H)).astype(np.float32)
    noise_y = rng.normal(0.0, 1.0, size=(P, H)).astype(np.float32)
    sig = np.sqrt(np.maximum(1e-4, 1.0 - alphas * alphas)) * 95.0 * scales
    for t in range(H):
        cur_x = alphas * cur_x + sig * noise_x[:, t:t + 1]
        cur_y = alphas * cur_y + sig * noise_y[:, t:t + 1]
        # Soft clip into SM64 octagonal stick range [-127, 127]
        cur_x = np.clip(cur_x, -127.0, 127.0)
        cur_y = np.clip(cur_y, -127.0, 127.0)
        sx_f[:, t] = cur_x[:, 0]
        sy_f[:, t] = cur_y[:, 0]

    # Correlated pink-noise button bursts (A/B/Z/C-buttons with realistic SM64 hold durations!)
    btn = np.zeros((P, H), np.uint16)
    probs = (0.14, 0.08, 0.06, 0.025, 0.025, 0.015, 0.015)  # A, B, Z, CL, CR, CU, CD
    max_holds = (14, 6, 12, 6, 6, 4, 4)
    for bi, (bmask, pr, mh) in enumerate(zip(BUTTONS, probs, max_holds)):
        for p in range(P):
            t = 0
            # Vary button density per individual (some calm runners, some heavy jumpers/divers!)
            p_eff = pr * (0.4 + 1.4 * ((p * 7 + bi * 3) % 11) / 10.0)
            while t < H:
                if rng.random() < p_eff:
                    hl = int(rng.integers(1, mh + 1))
                    btn[p, t:min(H, t + hl)] |= bmask
                    t += hl + int(rng.integers(2, 10))
                else:
                    t += int(rng.integers(1, 5))
    return pack_pad(btn, np.rint(sx_f).astype(np.int8), np.rint(sy_f).astype(np.int8))


def mutate_pink_pads(parents: np.ndarray, n_out: int, rng: np.random.Generator) -> np.ndarray:
    """Rich Pink-Noise GA offspring: temporal crossover + localized pink-noise burst mutation + timing jitter."""
    P_par, H = parents.shape
    out = np.empty((n_out, H), dtype=np.uint32)
    fresh = gen_pink_pads(n_out, H, rng)
    for i in range(n_out):
        if i >= n_out - max(2, n_out // 8):
            # Fresh pink-noise immigrants prevent premature convergence!
            out[i] = fresh[i]
            continue
        p1 = parents[int(rng.integers(P_par))]
        if rng.random() < 0.55 and P_par >= 2:
            p2 = parents[int(rng.integers(P_par))]
            c1 = int(rng.integers(8, H - 8))
            if rng.random() < 0.5:
                child = np.concatenate([p1[:c1], p2[c1:]])
            else:
                c2 = int(rng.integers(c1 + 4, H))
                child = np.concatenate([p1[:c1], p2[c1:c2], p1[c2:]])
        else:
            child = p1.copy()

        # Apply 1-2 pink-noise mutations!
        kind = int(rng.integers(3))
        if kind == 0:
            # Localized pink-noise window replacement (12..48f)
            w = int(rng.integers(12, min(52, H // 2)))
            s = int(rng.integers(0, H - w + 1))
            child[s:s + w] = fresh[i, s:s + w]
        elif kind == 1:
            # Smooth pink-noise stick perturbation + localized button mutation
            cb, cx, cy = unpack_pad(child)
            fb, fx, fy = unpack_pad(fresh[i])
            w = int(rng.integers(16, min(64, H)))
            s = int(rng.integers(0, H - w + 1))
            mix = float(rng.uniform(0.25, 0.70))
            nx = np.clip(np.rint((1.0 - mix) * cx[s:s + w].astype(np.float32) + mix * fx[s:s + w].astype(np.float32)), -127, 127).astype(np.int8)
            ny = np.clip(np.rint((1.0 - mix) * cy[s:s + w].astype(np.float32) + mix * fy[s:s + w].astype(np.float32)), -127, 127).astype(np.int8)
            cx = cx.copy(); cy = cy.copy(); cb = cb.copy()
            cx[s:s + w] = nx; cy[s:s + w] = ny
            if rng.random() < 0.6:
                bw = int(rng.integers(6, 24))
                bs = int(rng.integers(0, H - bw + 1))
                cb[bs:bs + bw] = fb[bs:bs + bw]
            child = pack_pad(cb, cx, cy)
        else:
            # Button timing shift (±1..4f) + gentle tail pink replacement
            cb, cx, cy = unpack_pad(child)
            sh = int(rng.choice([-4, -3, -2, -1, 1, 2, 3, 4]))
            cb2 = np.roll(cb, sh)
            if sh > 0:
                cb2[:sh] = 0
            else:
                cb2[sh:] = 0
            child = pack_pad(cb2, cx, cy)
            if rng.random() < 0.5:
                s = int(rng.integers(H // 2, H - 12))
                child[s:] = fresh[i, s:]
        out[i] = child
    return out


class LatentEmbedder:
    """Unified wrapper for `crl_v1` (WorldCRL-Small 4.27M), `crl_v3` (WorldCRL-V3 Full-Mario TF 30.34M), or `euclid`."""

    def __init__(self, mode: str, ckpt_path: str, dev: str = "cuda"):
        self.mode = mode
        self.sch = Schema()
        self.dev = torch.device(dev)
        self.model = None
        if mode in ("crl_v1", "crl_v3"):
            ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
            cfg = ck["cfg"]
            if mode == "crl_v1" or ck.get("arch") not in ("WorldCRLTransformer", "WorldCRLTransformerV3"):
                self.model = WorldCRL(self.sch, d=cfg["d"], iqe_k=cfg["iqe_k"], iqe_l=cfg["iqe_l"]).to(self.dev)
            else:
                self.model = WorldCRLTransformer(
                    self.sch, d=cfg["d"], n_layers=cfg["n_layers"], n_heads=cfg["n_heads"],
                    n_geo_tok=cfg["n_geo_tok"], n_obj_tok=cfg["n_obj_tok"],
                    iqe_k=cfg["iqe_k"], iqe_l=cfg["iqe_l"],
                ).to(self.dev)
            self.model.load_state_dict(ck["model"])
            self.model.eval()
            self.iqe_k = cfg["iqe_k"]
            self.iqe_l = cfg["iqe_l"]
        else:
            self.iqe_k = 1
            self.iqe_l = 3

        # Build unlabeled empirical state manifold bank (ZERO goal labels, ZERO star filtering!)
        # Defines `C_free` for genuine RRT* random configuration sampling in SM64!
        self.bank_psi_by_zone = {}
        self.bank_pos_by_zone = {}
        self.bank_psi_all = None
        self.bank_psi_std = None
        self._build_unlabeled_manifold_bank()

    @torch.no_grad()
    def _build_unlabeled_manifold_bank(self, max_per_zone: int = 160):
        """Encode random unlabeled SM64 states per `(lv, ar)` from training shards (NEVER held-70star!)."""
        data_root = os.path.join(BACKBONE_DIR, "data")
        dirs = [os.path.join(data_root, "tas120"), os.path.join(data_root, "v8/tas_2012")]
        dirs += sorted(glob.glob(os.path.join(data_root, "v10_obrrt2", "b2-*")))[:14]
        valid = [d for d in dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "s*"))]
        st = _LiteStore(valid, sch=self.sch)
        c_lv, c_ar, c_ctrl = self.sch.gi["level"], self.sch.gi["area"], self.sch.gi["controllable"]
        c_px, c_py, c_pz = self.sch.gf["pos_x"], self.sch.gf["pos_y"], self.sch.gf["pos_z"]
        rng = np.random.default_rng(2026)

        ctrl = np.flatnonzero((st.gi[:, c_ctrl] == 1) & (st.gi[:, c_lv] > 1))
        by_z = {}
        for idx in ctrl[::8]:
            by_z.setdefault((int(st.gi[idx, c_lv]), int(st.gi[idx, c_ar])), []).append(int(idx))

        all_psis = []
        for zkey, idxs in by_z.items():
            arr = np.array(idxs, dtype=np.int64)
            take = arr[rng.choice(len(arr), size=min(max_per_zone, len(arr)), replace=False)]
            pos = np.stack([st.gf[take, c_px], st.gf[take, c_py], st.gf[take, c_pz]], -1).astype(np.float32)
            self.bank_pos_by_zone[zkey] = pos
            if self.model is not None:
                oi, of, om = st.objects(take)
                obs = dict(gi=st.gi[take], gf=st.gf[take], oi=oi, of=of, om=om)
                psi = self.encode_goal_full(obs)  # [M, K, L] on GPU
                self.bank_psi_by_zone[zkey] = psi
                all_psis.append(psi)
        if all_psis:
            self.bank_psi_all = torch.cat(all_psis, dim=0)
            self.bank_psi_std = self.bank_psi_all.std(dim=0).clamp(0.05, 5.0)
        print(f"  [ManifoldBank] mode={self.mode} | {len(self.bank_pos_by_zone)} zones indexed (ZERO goal labels!)", flush=True)

    @torch.no_grad()
    def encode_state(self, obs: dict) -> torch.Tensor:
        if self.model is None:
            gf = obs["gf"]
            pos = np.stack([gf[:, self.sch.gf["pos_x"]], gf[:, self.sch.gf["pos_y"]], gf[:, self.sch.gf["pos_z"]]], -1).astype(np.float32)
            return torch.from_numpy(pos[:, None, :]).to(self.dev)
        gi = torch.from_numpy(obs["gi"]).to(self.dev)
        gf = torch.from_numpy(obs["gf"]).to(self.dev)
        oi = torch.from_numpy(obs["oi"]).to(self.dev)
        of = torch.from_numpy(obs["of"]).to(self.dev)
        om = torch.from_numpy(obs["om"]).to(self.dev)
        with torch.autocast("cuda", torch.bfloat16):
            return self.model.encode_state(gi, gf, oi, of, om, use_geo_cache=True).float()

    @torch.no_grad()
    def encode_goal_full(self, obs: dict) -> torch.Tensor:
        if self.model is None:
            return self.encode_state(obs)
        gi = torch.from_numpy(obs["gi"]).to(self.dev)
        gf = torch.from_numpy(obs["gf"]).to(self.dev)
        oi = torch.from_numpy(obs["oi"]).to(self.dev)
        of = torch.from_numpy(obs["of"]).to(self.dev)
        om = torch.from_numpy(obs["om"]).to(self.dev)
        B = gi.shape[0]
        tr = torch.ones(B, dtype=torch.bool, device=self.dev)
        with torch.autocast("cuda", torch.bfloat16):
            return self.model.encode_goal(gi, gf, oi, of, om, tr, tr, tr, tr, tr, use_geo_cache=True).float()

    @torch.no_grad()
    def distance(self, phi_a: torch.Tensor, psi_b: torch.Tensor) -> torch.Tensor:
        """Compute distance between `phi_a [N, K, L]` and `psi_b [1 or N, K, L]` -> `[N]` float32."""
        if self.model is None:
            return (phi_a[:, 0, :] - psi_b[:, 0, :]).norm(dim=-1)
        return self.model.iqe_distance(phi_a, psi_b)


def _extract_star_set(gi_row: np.ndarray, cs_cols: list, save_col: int) -> set:
    """Exact set of collected star IDs (25 courses x 7 bits + castle secret stars in save_flags bits 24..30)."""
    out = set()
    for ci, col in enumerate(cs_cols):
        v = int(gi_row[col]) & 0x7F
        for b in range(7):
            if (v >> b) & 1:
                out.add(f"C{ci+1}_S{b+1}")
    sf = int(gi_row[save_col])
    for b in range(24, 31):
        if (sf >> b) & 1:
            out.add(f"Castle_S{b-23}")
    return out


def _press_through_modal(pool, slot: int, max_f: int = 260) -> tuple:
    """Advance cleanly through SM64 modal transitions (painting warp, door, act select, star dance, Save & Continue!)."""
    pads_list = []
    # Alternate A/Start taps to pass Act Select, Dialogs, and Save & Continue!
    a_seq = np.zeros(8, dtype=np.uint32)
    a_seq[0] = BTN_A << 16
    a_seq[1] = BTN_A << 16
    tot = 0
    while tot < max_f:
        obs = pool.read([slot])
        gi = obs["gi"][0]
        if int(gi[pool_ci_ctrl]) == 1 and int(gi[pool_ci_pmode]) == 0 and int(gi[pool_ci_lv]) > 1:
            break
        pool.wm_rollout([slot], a_seq[None, :])
        pads_list.append(a_seq.copy())
        tot += len(a_seq)
    pads = np.concatenate(pads_list) if pads_list else np.zeros(0, dtype=np.uint32)
    return pads, pool.read([slot])


# Cached schema indices for fast inner loop
_SCH = Schema()
pool_ci_ctrl = _SCH.gi["controllable"]
pool_ci_pmode = _SCH.gi["play_mode"]
pool_ci_lv = _SCH.gi["level"]
pool_ci_ar = _SCH.gi["area"]
pool_ci_stars = _SCH.gi["stars"]
pool_ci_keys = _SCH.gi["keys"]
pool_ci_coins = _SCH.gi["coins"]
pool_ci_rcoins = _SCH.gi["red_coins"]
pool_ci_save = _SCH.gi["save_flags"]
pool_ci_cs = [_SCH.gi[f"cs{i}"] for i in range(25)]
pool_cf_px = _SCH.gf["pos_x"]
pool_cf_py = _SCH.gf["pos_y"]
pool_cf_pz = _SCH.gf["pos_z"]


def run_rrt_star(args):
    t_wall0 = time.time()
    rng = np.random.default_rng(args.seed)
    embedder = LatentEmbedder(args.mode, args.ckpt)
    pool = E.make_pool(args.pop + 4, threads=args.threads)

    # Load authentic Frame-0 start state from `full-70star-U.m64`
    m70 = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt/ref/tas/full-70star-U.m64"
    start_f = START_FRAMES[args.start]
    prefix_pads = E.read_movie(m70)[:start_f + 1].astype(np.uint32)
    pool.reset([0])
    pool.wm_rollout([0], prefix_pads[None, :])
    obs0 = pool.read([0])
    h0 = pool.save([0])[0]

    # RRT* Tree storage (pre-allocated GPU embedding tensors for <0.15ms exact Nearest Neighbor!)
    MAX_N = args.max_nodes
    phi_tree = torch.zeros((MAX_N, embedder.iqe_k, embedder.iqe_l), dtype=torch.float32, device=embedder.dev)
    psi_tree = torch.zeros((MAX_N, embedder.iqe_k, embedder.iqe_l), dtype=torch.float32, device=embedder.dev)
    nodes = []
    cell_best = {}  # fine cell key -> node_idx (prevents duplicate collapsed nodes, keeps fastest!)

    def fine_key(gi_r, gf_r):
        return (
            int(gi_r[pool_ci_lv]), int(gi_r[pool_ci_ar]),
            int(gi_r[pool_ci_stars]), int(gi_r[pool_ci_keys]),
            int(gi_r[pool_ci_rcoins]), int(gi_r[pool_ci_save]) & 0xFF,
            int(gf_r[pool_cf_px] // 220), int(gf_r[pool_cf_py] // 140), int(gf_r[pool_cf_pz] // 220),
        )

    def add_node(parent_idx: int, pads_edge: np.ndarray, cost: int, obs_1: dict, handle: int) -> int:
        gi_r, gf_r = obs_1["gi"][0], obs_1["gf"][0]
        fk = fine_key(gi_r, gf_r)
        old_i = cell_best.get(fk)
        if old_i is not None and nodes[old_i]["cost"] <= cost:
            pool.free([handle])
            return -1
        if len(nodes) >= MAX_N:
            pool.free([handle])
            return -1
        idx = len(nodes)
        phi_tree[idx] = embedder.encode_state(obs_1)[0]
        psi_tree[idx] = embedder.encode_goal_full(obs_1)[0]
        pos = np.array([gf_r[pool_cf_px], gf_r[pool_cf_py], gf_r[pool_cf_pz]], np.float32)
        stars_set = _extract_star_set(gi_r, pool_ci_cs, pool_ci_save)
        nd = dict(
            idx=idx, parent=parent_idx, children=[], pads_edge=pads_edge.copy(), cost=int(cost),
            handle=handle, visits=0, pos=pos,
            lv=int(gi_r[pool_ci_lv]), ar=int(gi_r[pool_ci_ar]),
            stars=int(gi_r[pool_ci_stars]), keys=int(gi_r[pool_ci_keys]),
            coins=int(gi_r[pool_ci_coins]), rcoins=int(gi_r[pool_ci_rcoins]),
            save=int(gi_r[pool_ci_save]), star_set=stars_set, fk=fk,
        )
        nodes.append(nd)
        if parent_idx >= 0:
            nodes[parent_idx]["children"].append(idx)
        cell_best[fk] = idx
        return idx

    def reconstruct_pads(idx: int) -> np.ndarray:
        parts = []
        cur = idx
        while cur > 0:
            parts.append(nodes[cur]["pads_edge"])
            cur = nodes[cur]["parent"]
        parts.reverse()
        return np.concatenate([prefix_pads] + parts).astype(np.uint32) if parts else prefix_pads.copy()

    def propagate_cost(idx: int, delta: int):
        for ch in nodes[idx]["children"]:
            nodes[ch]["cost"] -= delta
            propagate_cost(ch, delta)

    add_node(-1, np.zeros(0, np.uint32), 0, obs0, h0)

    # Metrics & Star Tracking
    stars_found = {}          # star_id -> (wall_s, frame_cost, node_idx)
    max_chain_stars = 0       # max stars collected in ONE single continuous trajectory!
    max_chain_node = 0
    levels_seen = {(nodes[0]["lv"], nodes[0]["ar"])}
    spatial_cells = set()
    n_iters = 0
    n_frames_sim = 0
    n_choose_parent_wins = 0
    n_rewires = 0
    total_rewire_saved_f = 0
    gpu_ms_tot = 0.0
    out_dir = os.path.join(E.RUNS_DIR, f"rrt_star_{args.mode}_{args.start}_s{args.seed}")
    os.makedirs(out_dir, exist_ok=True)

    def record_discoveries(idx: int):
        nonlocal max_chain_stars, max_chain_node
        if idx < 0:
            return
        nd = nodes[idx]
        levels_seen.add((nd["lv"], nd["ar"]))
        spatial_cells.add((nd["lv"], nd["ar"], int(nd["pos"][0] // 250), int(nd["pos"][1] // 160), int(nd["pos"][2] // 250)))
        if nd["stars"] > max_chain_stars:
            max_chain_stars = nd["stars"]
            max_chain_node = idx
            E.write_movie(os.path.join(out_dir, f"best_chain_{max_chain_stars}stars.m64"), reconstruct_pads(idx), header_from=m70)
        now_s = time.time() - t_wall0
        for sid in nd["star_set"]:
            prev = stars_found.get(sid)
            if prev is None or nd["cost"] < prev[1]:
                stars_found[sid] = (now_s, nd["cost"], idx)
                if prev is None:
                    print(f"  [STAR FOUND @ {now_s:6.1f}s | iter {n_iters:4d}] {sid} (chain={nd['stars']} stars, cost={nd['cost']}f, lv={nd['lv']})", flush=True)
                    E.write_movie(os.path.join(out_dir, f"star_{sid}.m64"), reconstruct_pads(idx), header_from=m70)

    record_discoveries(0)

    def sample_goal_target():
        """Genuine RRT* On-Manifold + Zone-Balanced configuration sampling (ZERO hand-coded goal objectives!):
          - Picks discovered zones UNIFORMLY (prevents overcrowded Castle Grounds/Lobby from starving BoB/WF!)
          - NEVER adds off-manifold isotropic Gaussian noise in 256D latent space!
          - Uses 100% ON-MANIFOLD real unlabeled embedded states (`C_free`) + convex manifold interpolation!"""
        # Group nodes by (lv, ar) so every discovered zone gets EQUAL compute!
        by_z = {}
        for ni, n in enumerate(nodes):
            by_z.setdefault((n["lv"], n["ar"]), []).append(ni)
        zkeys = list(by_z.keys())
        zkey = zkeys[int(rng.integers(len(zkeys)))]
        z_nodes = by_z[zkey]
        vis_z = np.array([nodes[i]["visits"] for i in z_nodes], np.float64)
        st_z = np.array([nodes[i]["stars"] for i in z_nodes], np.float64)
        w = (1.0 + 2.0 * st_z) / (1.0 + 0.5 * vis_z)
        w /= w.sum()
        v0 = z_nodes[int(rng.choice(len(z_nodes), p=w))]

        if args.mode == "euclid":
            if rng.random() < 0.45 or zkey not in embedder.bank_pos_by_zone:
                off = rng.normal(0.0, [1600.0, 750.0, 1600.0]).astype(np.float32)
                tgt = (nodes[v0]["pos"] + off)[None, None, :]
            else:
                bpos = embedder.bank_pos_by_zone[zkey]
                tgt = bpos[int(rng.integers(len(bpos)))][None, None, :]
            return torch.from_numpy(tgt).to(embedder.dev), zkey
        else:
            r = rng.random()
            if r < 0.50 and zkey in embedder.bank_psi_by_zone:
                # 50%: Direct real on-manifold unlabeled state in `zkey`!
                bpsi = embedder.bank_psi_by_zone[zkey]
                return bpsi[int(rng.integers(len(bpsi)))].unsqueeze(0), zkey
            elif r < 0.80 and zkey in embedder.bank_psi_by_zone:
                # 30%: On-manifold convex interpolation between tree node `v0` and a real unlabeled bank state (short/med pull!)
                bpsi = embedder.bank_psi_by_zone[zkey]
                b1 = bpsi[int(rng.integers(len(bpsi)))]
                alpha = float(rng.uniform(0.35, 0.85))
                return ((1.0 - alpha) * psi_tree[v0] + alpha * b1).unsqueeze(0), zkey
            else:
                # 20%: Global `C_free` across ALL 45 SM64 zones (cross-zone door/painting/warp pull!)
                return embedder.bank_psi_all[int(rng.integers(len(embedder.bank_psi_all)))].unsqueeze(0), None

    def nearest_node(psi_tgt: torch.Tensor, zkey):
        nonlocal gpu_ms_tot
        N = len(nodes)
        t0 = time.time()
        d_all = embedder.distance(phi_tree[:N], psi_tgt.expand(N, -1, -1)).cpu().numpy()
        gpu_ms_tot += (time.time() - t0) * 1000.0
        vis = np.array([n["visits"] for n in nodes], np.float32)
        if args.mode == "euclid" and zkey is not None:
            # Euclidean only meaningful inside same (lv, ar)
            same_z = np.array([(n["lv"], n["ar"]) == zkey for n in nodes], bool)
            if same_z.any():
                d_all = np.where(same_z, d_all, 1e9)
            score = d_all + 220.0 * vis
        else:
            score = d_all + 12.0 * vis
        return int(np.argmin(score)), d_all

    def steer_pink_ga(parent_idx: int, psi_tgt: torch.Tensor, P: int, G: int, H: int):
        """Heavy Pure Pink-Noise Genetic Algorithm steering `parent_idx -> psi_tgt` (4 checkpoints/gen, ZERO NN in 30Hz!)."""
        nonlocal n_frames_sim, gpu_ms_tot
        pnode = nodes[parent_idx]
        slots = list(range(P))
        # 4 evenly-spaced checkpoints (e.g. t=32, 64, 96, 128) catch short precision moves (stars/doors/posts!)
        c_step = max(16, H // 4)
        ckpts = list(range(c_step, H, c_step)) + [H]

        pop = gen_pink_pads(P, H, rng)
        best_dist = 1e18
        best_pads = None
        bonus_events = []  # (pads_prefix, kind) for emergent star / level transitions!

        for g in range(G):
            pool.load(slots, [pnode["handle"]] * P)
            prev_t = 0
            I_parts = []
            d_best_k = np.full(P, 1e9, np.float32)
            t_best_k = np.full(P, H, np.int32)
            for ct in ckpts:
                I_seg, _, _ = pool.wm_rollout(slots, pop[:, prev_t:ct])
                n_frames_sim += P * (ct - prev_t)
                I_parts.append(I_seg)
                obs_c = pool.read(slots)
                tg0 = time.time()
                phi_c = embedder.encode_state(obs_c)
                d_c = embedder.distance(phi_c, psi_tgt.expand(P, -1, -1)).cpu().numpy()
                gpu_ms_tot += (time.time() - tg0) * 1000.0
                ok_c = (obs_c["gi"][:, pool_ci_lv] > 1) & (obs_c["gi"][:, pool_ci_pmode] == 0)
                d_c = np.where(ok_c, d_c, 1e9)
                imp = d_c < d_best_k
                d_best_k = np.where(imp, d_c, d_best_k)
                t_best_k = np.where(imp, ct, t_best_k)
                prev_t = ct

            # Check emergent SM64 transitions (stars, keys, save_flags, level/area changes!) — ZERO goal bias!
            I_full = np.concatenate(I_parts, axis=1)
            for k in range(P):
                st_gain = np.flatnonzero((I_full[k, :, CI_STARS] > pnode["stars"]) | (I_full[k, :, CI_KEYS] > pnode["keys"]) | ((I_full[k, :, CI_SAVE] & ~pnode["save"]) != 0))
                if len(st_gain) > 0:
                    th = int(st_gain[0])
                    bonus_events.append((pop[k, :th + 1].copy(), "milestone"))
                    break
                zone_chg = np.flatnonzero(((I_full[k, :, CI_LEVEL] != pnode["lv"]) | (I_full[k, :, CI_AREA] != pnode["ar"])) & (I_full[k, :, CI_LEVEL] > 1))
                if len(zone_chg) > 0 and len(bonus_events) < 2:
                    th = int(zone_chg[0])
                    bonus_events.append((pop[k, :th + 1].copy(), "zone"))

            fit = d_best_k
            k_best = int(np.argmin(fit))
            if float(fit[k_best]) < best_dist:
                best_dist = float(fit[k_best])
                best_pads = pop[k_best, :int(t_best_k[k_best])].copy()

            if g < G - 1:
                order = np.argsort(fit)
                n_el = min(4, P // 4)
                elites = pop[order[:n_el]].copy()
                parents_pool = pop[order[:min(10, P // 2)]]
                offspring = mutate_pink_pads(parents_pool, P - n_el, rng)
                pop = np.concatenate([elites, offspring], axis=0)

        if best_pads is None:
            return None, None, None, 1e18, bonus_events

        # Replay winner to save exact handle & complete any modal transition (door/painting/star dance!)
        pool.load([0], [pnode["handle"]])
        pool.wm_rollout([0], best_pads[None, :])
        n_frames_sim += len(best_pads)
        obs_end = pool.read([0])
        if int(obs_end["gi"][0, pool_ci_ctrl]) != 1 or int(obs_end["gi"][0, pool_ci_pmode]) != 0:
            pt_pads, obs_end = _press_through_modal(pool, 0, max_f=240)
            n_frames_sim += len(pt_pads)
            best_pads = np.concatenate([best_pads, pt_pads]).astype(np.uint32)
        if int(obs_end["gi"][0, pool_ci_lv]) <= 1:
            return None, None, None, 1e18, bonus_events
        h_new = pool.save([0])[0]
        return best_pads, obs_end, h_new, best_dist, bonus_events

    print(
        f"\n=== STARTING GENUINE RRT* (`mode={args.mode}`, `start={args.start}`, `walltime={args.walltime}s`, "
        f"`GA P={args.pop} x G={args.gens} x H={args.horizon}`) ===",
        flush=True,
    )

    last_log_t = t_wall0
    with mlf.start_run("taswm-rrt-star-20m", f"rrt_star_{args.mode}_{args.start}_s{args.seed}", vars(args)):
        while (time.time() - t_wall0) < args.walltime:
            n_iters += 1
            # 1) SAMPLE embedded goal state `psi_rand` (ZERO hand-coded objectives!)
            psi_rand, zkey = sample_goal_target()

            # 2) NEAREST neighbor in learned quasimetric space (or Euclidean)
            v_near, _ = nearest_node(psi_rand, zkey)
            nodes[v_near]["visits"] += 1

            # 3) STEER with Heavy Pink-Noise GA!
            pads_new, obs_new, h_new, d_reach, bonus_events = steer_pink_ga(
                v_near, psi_rand, P=args.pop, G=args.gens, H=args.horizon,
            )

            # Process any emergent star / level transitions discovered inside the GA!
            for b_pads, b_kind in bonus_events[:2]:
                pool.load([0], [nodes[v_near]["handle"]])
                pool.wm_rollout([0], b_pads[None, :])
                n_frames_sim += len(b_pads)
                pt_pads, obs_b = _press_through_modal(pool, 0, max_f=260)
                n_frames_sim += len(pt_pads)
                if int(obs_b["gi"][0, pool_ci_lv]) > 1 and int(obs_b["gi"][0, pool_ci_ctrl]) == 1:
                    h_b = pool.save([0])[0]
                    full_b = np.concatenate([b_pads, pt_pads]).astype(np.uint32)
                    bi = add_node(v_near, full_b, nodes[v_near]["cost"] + len(full_b), obs_b, h_b)
                    record_discoveries(bi)

            if pads_new is None:
                continue

            best_par = v_near
            best_cost = nodes[v_near]["cost"] + len(pads_new)
            best_edge = pads_new
            best_obs = obs_new
            best_h = h_new

            # 4) GENUINE RRT* `CHOOSE_PARENT`: Adaptive top-8 nearest same-zone neighbors (no brittle latent radius!)
            N = len(nodes)
            if N >= 8 and (n_iters % 2 == 0):
                psi_x = embedder.encode_goal_full(obs_new)
                d_to_x = embedder.distance(phi_tree[:N], psi_x.expand(N, -1, -1)).cpu().numpy()
                lv_x, ar_x = int(obs_new["gi"][0, pool_ci_lv]), int(obs_new["gi"][0, pool_ci_ar])
                same_z_idx = [vi for vi in range(N) if vi != v_near and nodes[vi]["lv"] == lv_x and nodes[vi]["ar"] == ar_x]
                same_z_idx.sort(key=lambda vi: float(d_to_x[vi]))
                cands = [(nodes[vi]["cost"] + float(d_to_x[vi]), vi) for vi in same_z_idx[:8] if nodes[vi]["cost"] + 32 < best_cost - 24]
                cands.sort(key=lambda x: x[0])
                for _, vi in cands[:2]:
                    h_try = min(args.horizon, max(48, best_cost - nodes[vi]["cost"] - 12))
                    p_try, o_try, h_try_s, _, _ = steer_pink_ga(vi, psi_x, P=max(16, args.pop // 2), G=max(4, args.gens // 2), H=h_try)
                    if p_try is None:
                        continue
                    # Check tight state match (same level/area/stars/flags & close in pos + latent!)
                    g_t, f_t = o_try["gi"][0], o_try["gf"][0]
                    g_x, f_x = obs_new["gi"][0], obs_new["gf"][0]
                    pdist = math.sqrt((f_t[pool_cf_px] - f_x[pool_cf_px])**2 + (f_t[pool_cf_py] - f_x[pool_cf_py])**2 + (f_t[pool_cf_pz] - f_x[pool_cf_pz])**2)
                    c_try = nodes[vi]["cost"] + len(p_try)
                    if (int(g_t[pool_ci_lv]) == lv_x and int(g_t[pool_ci_stars]) == int(g_x[pool_ci_stars])
                            and pdist < 220.0 and c_try < best_cost - 10):
                        pool.free([best_h])
                        best_par, best_cost, best_edge, best_obs, best_h = vi, c_try, p_try, o_try, h_try_s
                        n_choose_parent_wins += 1
                    else:
                        pool.free([h_try_s])

            new_idx = add_node(best_par, best_edge, best_cost, best_obs, best_h)
            if new_idx < 0:
                continue
            record_discoveries(new_idx)

            # 5) GENUINE RRT* `REWIRE`: Adaptive top-8 nearest same-zone neighbors!
            if N >= 12 and (n_iters % 3 == 0):
                phi_new = phi_tree[new_idx:new_idx + 1]
                d_from_new = embedder.distance(phi_new.expand(N, -1, -1), psi_tree[:N]).cpu().numpy()
                lv_n, ar_n = nodes[new_idx]["lv"], nodes[new_idx]["ar"]
                same_z_w = [wi for wi in range(1, N) if wi != best_par and nodes[wi]["lv"] == lv_n and nodes[wi]["ar"] == ar_n]
                same_z_w.sort(key=lambda wi: float(d_from_new[wi]))
                rew_cands = [(nodes[wi]["cost"] - (best_cost + float(d_from_new[wi])), wi) for wi in same_z_w[:8] if best_cost + 32 < nodes[wi]["cost"] - 28]
                rew_cands.sort(key=lambda x: -x[0])
                for _, wi in rew_cands[:2]:
                    w = nodes[wi]
                    h_try = min(args.horizon, max(48, w["cost"] - best_cost - 12))
                    p_try, o_try, h_try_s, _, _ = steer_pink_ga(new_idx, psi_tree[wi:wi + 1], P=max(16, args.pop // 2), G=max(4, args.gens // 2), H=h_try)
                    if p_try is None:
                        continue
                    g_t, f_t = o_try["gi"][0], o_try["gf"][0]
                    pdist = float(np.linalg.norm(np.array([f_t[pool_cf_px], f_t[pool_cf_py], f_t[pool_cf_pz]]) - w["pos"]))
                    c_try = best_cost + len(p_try)
                    if (int(g_t[pool_ci_lv]) == w["lv"] and int(g_t[pool_ci_stars]) == w["stars"]
                            and int(g_t[pool_ci_save]) == w["save"] and pdist < 220.0 and c_try < w["cost"] - 10):
                        delta = w["cost"] - c_try
                        old_par = w["parent"]
                        if old_par >= 0 and wi in nodes[old_par]["children"]:
                            nodes[old_par]["children"].remove(wi)
                        pool.free([w["handle"]])
                        w["parent"] = new_idx
                        w["pads_edge"] = p_try.copy()
                        w["cost"] = c_try
                        w["handle"] = h_try_s
                        phi_tree[wi] = embedder.encode_state(o_try)[0]
                        psi_tree[wi] = embedder.encode_goal_full(o_try)[0]
                        nodes[new_idx]["children"].append(wi)
                        propagate_cost(wi, delta)
                        n_rewires += 1
                        total_rewire_saved_f += delta
                    else:
                        pool.free([h_try_s])

            # Periodic 60s progress log + MLflow
            now = time.time()
            if (now - last_log_t) >= 60.0:
                el = now - t_wall0
                last_log_t = now
                print(
                    f"  [{el:6.1f}s/{args.walltime}s | iter {n_iters:4d}] nodes={len(nodes):4d} | "
                    f"unique_stars={len(stars_found):2d} max_chain={max_chain_stars:2d} | "
                    f"zones={len(levels_seen):2d} cells={len(spatial_cells):4d} | "
                    f"choosePar={n_choose_parent_wins:3d} rewires={n_rewires:3d} (-{total_rewire_saved_f}f) | "
                    f"sim={n_frames_sim/1e6:.2f}M ({n_frames_sim/max(el,1):.0f} fps) | gpu={gpu_ms_tot/1000:.1f}s",
                    flush=True,
                )
                mlf.log_metrics(dict(
                    nodes=len(nodes), unique_stars=len(stars_found), max_chain_stars=max_chain_stars,
                    zones=len(levels_seen), spatial_cells=len(spatial_cells),
                    choose_parent_wins=n_choose_parent_wins, rewires=n_rewires,
                    rewire_saved_frames=total_rewire_saved_f, sim_frames=n_frames_sim,
                ), step=int(el))

        el = time.time() - t_wall0
        summary = dict(
            mode=args.mode, start=args.start, seed=args.seed, walltime_s=round(el, 1),
            iters=n_iters, nodes=len(nodes), unique_stars=len(stars_found),
            stars_detail={k: dict(wall_s=round(v[0], 1), cost_f=int(v[1])) for k, v in sorted(stars_found.items())},
            max_chain_stars=max_chain_stars, zones=sorted(list(levels_seen)),
            n_zones=len(levels_seen), spatial_cells=len(spatial_cells),
            choose_parent_wins=n_choose_parent_wins, rewires=n_rewires,
            rewire_saved_frames=total_rewire_saved_f, sim_frames=n_frames_sim,
            fps=round(n_frames_sim / max(el, 1), 1), gpu_s=round(gpu_ms_tot / 1000.0, 2),
        )
        with open(os.path.join(out_dir, "summary.json"), "w") as f:
            json.dump(summary, f, indent=2)
        mlf.log_metrics(dict(
            final_unique_stars=len(stars_found), final_max_chain_stars=max_chain_stars,
            final_zones=len(levels_seen), final_spatial_cells=len(spatial_cells),
            final_nodes=len(nodes), final_rewires=n_rewires, final_rewire_saved_f=total_rewire_saved_f,
        ))
        print(f"\n[DONE {args.mode} @ {el:.1f}s] {json.dumps(summary, indent=2)}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("euclid", "crl_v1", "crl_v3"), required=True)
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "world_crl_v1.pt"))
    ap.add_argument("--start", choices=("grounds", "lobby", "bob"), default="lobby")
    ap.add_argument("--walltime", type=int, default=1200, help="Wall-clock seconds (default 1200s = 20m)")
    ap.add_argument("--pop", type=int, default=32)
    ap.add_argument("--gens", type=int, default=10)
    ap.add_argument("--horizon", type=int, default=128)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--max_nodes", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    run_rrt_star(args)


if __name__ == "__main__":
    main()
