"""Live 3D-Viewer Sessions for Genuine RRT* (Pink-Noise GA) & Informed Quasimetric RRT*!

Plugs directly into `evo_live_server.py` so the user can inspect ALL trees side-by-side in 3D inside
`http://localhost:5180/sm64-viewer/?evo=`, spot blind spots directly on the SM64 level mesh, and watch
clickable `▶ SM64` Frame-0 power-on replays!

Supports side-by-side comparison of:
  - `pink` / `techforge` -> Euclidean 3D RRT* / Informed RRT* + Pink-Noise GA
  - `ref_graph`          -> Parameter-Free kNN + Directed Dijkstra Reference Graph (`SoRB`, 0% GPU!)
  - `crl_v4`             -> `WorldCRL-V4-SameZone` (`18.4M` Full-Mario Joint World Transformer)
  - `crl_v5`             -> `WorldCRL-V5-TiedQMet` (`18.4M` Tied phi===psi, 100% exact triangle inequality!)

Every tree node's `cost` (`g(v)`) and every `REWIRE` / goal cut is strictly the EXACT game-confirmed SM64 frame count!
"""
import glob
import math
import os
import time
import numpy as np
import torch

import env as E
from sm64bb.schema import Schema
from export_evo_viz import OUT_DIR
from world_crl import _LiteStore
from world_crl_v2 import WorldCRLTransformer
from world_crl_v5_true_qmet import TiedWorldCRL
from rrt_star_latent import gen_pink_pads, mutate_pink_pads, _press_through_modal
from ref_graph_informed_rrt import ZoneReferenceGraph, _state_vec_12d
from hnsw_memory import _PadStore, ZoneHNSWMemory, load_all_training_pad_stores
from warpweave import CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_STARS, CF_PX, CF_PY, CF_PZ

LIVE_REPLAY_DIR = os.path.join(OUT_DIR, "live_replays")
BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOAL_HIT_RADIUS = 220.0
ANG2RAD = 2.0 * math.pi / 65536.0
CRL_IDS = ("crl_v4", "crl_v5", "hnsw_crl")


class SharedMetricHub:
    """Lazy-loaded, VRAM-frugal shared cache of `WorldCRL-V4`, `WorldCRL-V5`, unlabeled manifold bank,
    per-zone Parameter-Free `ZoneReferenceGraph` (`SoRB`), and Cell-Deduplicated `ZoneHNSWMemory` (`hnsw_crl`)."""

    def __init__(self, dev: torch.device):
        self.dev = dev
        self.sch = Schema()
        self._stores = None
        self._pad_stores = None
        self._zone_graphs = {}     # (lv, ar) -> ZoneReferenceGraph
        self._zone_hnsws = {}      # (lv, ar) -> ZoneHNSWMemory
        self._crl_models = {}      # 'crl_v4' | 'crl_v5' -> nn.Module
        self._bank_pos = {}        # (lv, ar) -> np.ndarray [M, 3]
        self._bank_psi = {}        # (mid, lv, ar) -> torch.Tensor [M, K, L]

    def _ensure_stores(self):
        if self._stores is not None:
            return
        data_root = os.path.join(BACKBONE_DIR, "data")
        obrrt2_dirs = sorted(glob.glob(os.path.join(data_root, "v10_obrrt2", "b2-*")))[:14]
        self._stores = []
        for name, dirs in [
            ("tas120", [os.path.join(data_root, "tas120")]),
            ("tas_2012", [os.path.join(data_root, "v8/tas_2012")]),
            ("tas_rikku", [os.path.join(data_root, "v8/tas_rikku")]),
            ("obrrt2_trees", obrrt2_dirs),
            ("wall_escapes", [os.path.join(data_root, "v12/wall_escapes")]),
            ("acrobatics", [os.path.join(data_root, "v15/acrobatics")]),
        ]:
            vdirs = [d for d in dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "s*"))]
            if vdirs:
                self._stores.append((name, _LiteStore(vdirs, sch=self.sch)))
        print(f"  [SharedMetricHub] Loaded {len(self._stores)} training stores (ZERO held_70star!)", flush=True)

    def get_zone_graph(self, lv: int, ar: int) -> ZoneReferenceGraph:
        key = (lv, ar)
        if key not in self._zone_graphs:
            self._ensure_stores()
            g = ZoneReferenceGraph(lv, ar, self.sch, max_nodes=24000, stitch_k=6, stitch_r=0.85)
            g.build_from_stores(self._stores)
            self._zone_graphs[key] = g
        return self._zone_graphs[key]

    def _ensure_pad_stores(self):
        if self._pad_stores is not None:
            return
        self._pad_stores = load_all_training_pad_stores(self.sch)
        print(f"  [SharedMetricHub] Loaded {len(self._pad_stores)} PadStores ({sum(s.N for s in self._pad_stores):,d} states, ZERO held_70star!)", flush=True)

    def get_zone_hnsw(self, lv: int, ar: int) -> ZoneHNSWMemory:
        key = (lv, ar)
        if key not in self._zone_hnsws:
            m5 = self.get_crl("crl_v5")
            mem = ZoneHNSWMemory(lv, ar, m5, self.sch, self.dev, max_base=65000, live_headroom=16384)
            # Instant `<0.15s` disk cache hit skips loading 1.62M PadStores completely!
            if not mem.try_load_cache():
                self._ensure_pad_stores()
                mem.build_from_pad_stores(self._pad_stores, use_cache=True)
            self._zone_hnsws[key] = mem
        return self._zone_hnsws[key]

    def get_crl(self, mid: str):
        key = "crl_v5" if mid in ("crl_v5", "hnsw_crl") else "crl_v4"
        if key in self._crl_models:
            return self._crl_models[key]
        ckpt_name = "world_crl_v5_true_qmet.pt" if key == "crl_v5" else "world_crl_v4_samezone_tf.pt"
        cp = os.path.join(E.CKPT_DIR, ckpt_name)
        if not os.path.isfile(cp):
            cp = os.path.join(E.CKPT_DIR, "world_crl_v4_samezone_tf.pt")
        ck = torch.load(cp, map_location="cpu", weights_only=False)
        cfg = ck["cfg"]
        cls = TiedWorldCRL if ck.get("arch") == "TiedWorldCRL" else WorldCRLTransformer
        m = cls(self.sch, d=cfg["d"], n_layers=cfg["n_layers"], n_heads=cfg["n_heads"],
                n_geo_tok=cfg["n_geo_tok"], n_obj_tok=cfg["n_obj_tok"],
                iqe_k=cfg["iqe_k"], iqe_l=cfg["iqe_l"]).to(self.dev)
        m.load_state_dict(ck["model"])
        m.eval()
        self._crl_models[key] = m
        print(f"  [SharedMetricHub] Loaded {key} ({cls.__name__}) from {os.path.basename(cp)}", flush=True)
        return m

    @torch.no_grad()
    def get_zone_manifold_bank(self, mid: str, lv: int, ar: int, max_m: int = 200):
        """Return unlabeled reference positions `[M, 3]` (for `euclid`) or goal embeddings `[M, K, L]` (for `crl_*`)."""
        self._ensure_stores()
        c_lv, c_ar, c_ctrl = self.sch.gi["level"], self.sch.gi["area"], self.sch.gi["controllable"]
        c_px, c_py, c_pz = self.sch.gf["pos_x"], self.sch.gf["pos_y"], self.sch.gf["pos_z"]

        if mid not in CRL_IDS:
            zkey = (lv, ar)
            if zkey not in self._bank_pos:
                pts = []
                for _, st in self._stores:
                    idxs = np.flatnonzero((st.gi[:, c_lv] == lv) & (st.gi[:, c_ar] == ar) & (st.gi[:, c_ctrl] == 1))
                    if len(idxs) > 0:
                        step = max(1, len(idxs) // 60)
                        sel = idxs[::step]
                        pts.append(np.stack([st.gf[sel, c_px], st.gf[sel, c_py], st.gf[sel, c_pz]], -1).astype(np.float32))
                self._bank_pos[zkey] = np.concatenate(pts, 0)[:max_m] if pts else np.zeros((1, 3), np.float32)
            return self._bank_pos[zkey]

        bkey = (mid, lv, ar)
        if bkey not in self._bank_psi:
            m = self.get_crl(mid)
            gi_l, gf_l, oi_l, of_l, om_l = [], [], [], [], []
            rng = np.random.default_rng(lv * 31 + ar)
            for _, st in self._stores:
                idxs = np.flatnonzero((st.gi[:, c_lv] == lv) & (st.gi[:, c_ar] == ar) & (st.gi[:, c_ctrl] == 1))
                if len(idxs) == 0:
                    continue
                take = idxs[rng.choice(len(idxs), size=min(48, len(idxs)), replace=False)]
                gi_l.append(st.gi[take]); gf_l.append(st.gf[take])
                oi, of, om = st.objects(take)
                oi_l.append(oi); of_l.append(of); om_l.append(om)
            if not gi_l:
                self._bank_psi[bkey] = torch.zeros((1, m.iqe_k, m.iqe_l), device=self.dev)
            else:
                gi = torch.from_numpy(np.concatenate(gi_l, 0)[:max_m]).to(self.dev)
                gf = torch.from_numpy(np.concatenate(gf_l, 0)[:max_m]).to(self.dev)
                oi = torch.from_numpy(np.concatenate(oi_l, 0)[:max_m]).to(self.dev)
                of = torch.from_numpy(np.concatenate(of_l, 0)[:max_m]).to(self.dev)
                om = torch.from_numpy(np.concatenate(om_l, 0)[:max_m]).to(self.dev)
                tr = torch.ones(gi.shape[0], dtype=torch.bool, device=self.dev)
                with torch.autocast("cuda", torch.bfloat16):
                    self._bank_psi[bkey] = m.encode_goal(gi, gf, oi, of, om, tr, tr, tr, tr, tr, use_geo_cache=True).float()
        return self._bank_psi[bkey]


class RrtStarLiveSession:
    """Interactive Live 3D-Viewer Session for BOTH:
      - `algo == "rrtstar"` (Pure Genuine RRT* + Pink-Noise GA, NO goal objective!)
      - `algo == "informed_rrt"` (Goal-Directed Informed Quasimetric RRT* + Pink-Noise GA with Ellipsoid Pruning!)
    Runs side-by-side across ALL checked models (`pink`, `ref_graph`, `crl_v4`, `crl_v5`, `techforge`, etc.)!"""

    def __init__(self, sid: str, server, lv: int, ar: int, start_id: str, prefix_pads: np.ndarray,
                 I0: np.ndarray, F0: np.ndarray, start_xyz: np.ndarray, goal_xyz, models: list, algo: str = "rrtstar"):
        self.sid = sid
        self.server = server
        self.hub: SharedMetricHub = server.metric_hub
        self.sch = self.hub.sch
        self.lv = lv
        self.ar = ar
        self.zone = lv * 256 + ar
        self.start_id = start_id
        self.prefix_pads = prefix_pads.astype(np.uint32)
        self.base_frame = len(prefix_pads)
        self.start_xyz = start_xyz.astype(np.float32)
        self.algo = algo
        self.no_goal = (algo == "rrtstar")
        self.goal_xyz = None if self.no_goal else np.asarray(goal_xyz, np.float32)
        self.start_dist = 0.0 if self.no_goal else float(np.linalg.norm(self.start_xyz - self.goal_xyz))
        self.models = list(models)
        self.last_payload = None

        pool = server.pool
        pool.reset([0])
        pool.wm_rollout([0], self.prefix_pads[None, :])
        self.obs0 = {k: v.copy() for k, v in pool.read([0]).items() if k in ("gi", "gf", "oi", "of", "om")}
        self.root_handle = pool.save([0])[0]

        # Precompute session-local Reference Graph (cloned so live online updates never pollute base cache!)
        self.ref_graph = None
        self.d_bwd_goal = None
        self.d_fwd_start = None
        self._v0_24 = _state_vec_12d(self.obs0["gi"], self.obs0["gf"], self.sch)[0]
        self._vg_24 = None
        self._root_gid = -1
        if "ref_graph" in self.models:
            self.ref_graph = self.hub.get_zone_graph(lv, ar).clone_for_session()
            vl0 = np.array([self.obs0["gf"][0, self.sch.gf["vel_x"]], self.obs0["gf"][0, self.sch.gf["vel_y"]], self.obs0["gf"][0, self.sch.gf["vel_z"]]], np.float32)
            self._root_gid = self.ref_graph.add_live_nodes_batch(self._v0_24[None], self.start_xyz[None], vl0[None], [])
            if not self.no_goal and len(self.ref_graph.vecs) > 0:
                g_gi = self.obs0["gi"].copy(); g_gf = self.obs0["gf"].copy()
                g_gf[0, self.sch.gf["pos_x"]] = float(self.goal_xyz[0])
                g_gf[0, self.sch.gf["pos_y"]] = float(self.goal_xyz[1])
                g_gf[0, self.sch.gf["pos_z"]] = float(self.goal_xyz[2])
                self._vg_24 = _state_vec_12d(g_gi, g_gf, self.sch)[0]
                self.d_fwd_start = self.ref_graph.shortest_from(self._v0_24, self.start_xyz, k=8)
                self.d_bwd_goal = self.ref_graph.shortest_to(self._vg_24, self.goal_xyz, k=8)

        # Session-local HNSW-CRL memory (cloned so O(log N) live transitions stay isolated per search!)
        self.hnsw_mem = None
        self._hnsw_f_hat = None
        if "hnsw_crl" in self.models:
            self.hnsw_mem = self.hub.get_zone_hnsw(lv, ar).clone_for_session()

        self.psi_goal_by_m = {}
        if not self.no_goal:
            g_gi = self.obs0["gi"].copy(); g_gf = self.obs0["gf"].copy()
            g_gf[0, self.sch.gf["pos_x"]] = float(self.goal_xyz[0])
            g_gf[0, self.sch.gf["pos_y"]] = float(self.goal_xyz[1])
            g_gf[0, self.sch.gf["pos_z"]] = float(self.goal_xyz[2])
            for mid in self.models:
                if mid in CRL_IDS:
                    m = self.hub.get_crl(mid)
                    dev = self.hub.dev
                    t = lambda v: torch.tensor([bool(v)], dtype=torch.bool, device=dev)
                    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                        self.psi_goal_by_m[mid] = m.encode_goal(
                            torch.from_numpy(g_gi).to(dev), torch.from_numpy(g_gf).to(dev),
                            torch.from_numpy(self.obs0["oi"]).to(dev), torch.from_numpy(self.obs0["of"]).to(dev),
                            torch.from_numpy(self.obs0["om"]).to(dev),
                            t(True), t(False), t(False), t(True), t(False), use_geo_cache=True,
                        ).float()

        # Per-model persistent RRT* tree state
        self.states = {}
        cam0_rad = float(self.obs0["gi"][0, CI_CAM]) * ANG2RAD
        for mid in self.models:
            pool.load([0], [self.root_handle])
            h0 = pool.save([0])[0]
            phi0, psi0 = self._encode_pair(mid, self.obs0)
            v0_12 = _state_vec_12d(self.obs0["gi"], self.obs0["gf"], self.sch)[0]
            h_g0 = self._est_to_goal(mid, phi0, v0_12[None], self.start_xyz[None])[0] if not self.no_goal else 0.0
            if mid == "hnsw_crl" and (not self.no_goal) and self.hnsw_mem is not None and self.hnsw_mem.n_base > 0:
                # Precompute exact triangle-inequality Informed Ellipsoid f_hat = IQE(s0, z) + IQE(z, g) over ALL Base HNSW states!
                m5 = self.hub.get_crl("crl_v5")
                n_h = self.hnsw_mem.n_base
                f_parts = []
                with torch.no_grad():
                    for b0 in range(0, n_h, 8192):
                        b1 = min(n_h, b0 + 8192)
                        z_b = self.hnsw_mem.phi_cur[b0:b1]
                        d_s = m5.iqe_distance(phi0.expand(b1 - b0, -1, -1), z_b)
                        d_g = m5.iqe_distance(z_b, self.psi_goal_by_m[mid].expand(b1 - b0, -1, -1))
                        f_parts.append((d_s + d_g).float().cpu().numpy())
                self._hnsw_f_hat = np.concatenate(f_parts, axis=0)
            root_nd = dict(
                idx=0, parent=-1, children=[], pads_edge=np.zeros(0, np.uint32), cost=0, handle=h0,
                visits=0, pos=self.start_xyz.copy(), vec12=v0_12, gid=self._root_gid if mid == "ref_graph" else -1,
                cam_yaw=cam0_rad, phi=phi0[0], psi=psi0[0], h_goal=float(h_g0),
                stars=int(self.obs0["gi"][0, self.sch.gi["stars"]]),
                path_pts=[[round(float(self.start_xyz[0]), 1), round(float(self.start_xyz[1]), 1), round(float(self.start_xyz[2]), 1)]],
            )
            self.states[mid] = dict(
                wave=0, nodes=[root_nd], cell_best={self._ck(self.start_xyz): 0}, all_cells={self._ck(self.start_xyz)},
                tree_edges=[], best_path=list(root_nd["path_pts"]), best_m64=None, best_dist=self.start_dist,
                best_hit_frames=None, max_spread=0.0, max_dy=0.0, rewires=0, rewire_saved_f=0,
                total_arms=0, total_frames_sim=0, expanded_from=list(root_nd["path_pts"][0]),
                recent_arms=[], last_secs=0.0,
            )

    def _ck(self, p3):
        return (int(p3[0] // 180), int(p3[1] // 110), int(p3[2] // 180))

    @torch.no_grad()
    def _encode_pair(self, mid: str, obs: dict):
        if mid in CRL_IDS:
            m = self.hub.get_crl(mid)
            dev = self.hub.dev
            gi = torch.from_numpy(obs["gi"]).to(dev); gf = torch.from_numpy(obs["gf"]).to(dev)
            oi = torch.from_numpy(obs["oi"]).to(dev); of = torch.from_numpy(obs["of"]).to(dev); om = torch.from_numpy(obs["om"]).to(dev)
            tr = torch.ones(gi.shape[0], dtype=torch.bool, device=dev)
            with torch.autocast("cuda", torch.bfloat16):
                phi = m.encode_state(gi, gf, oi, of, om, use_geo_cache=True).float()
                psi = m.encode_goal(gi, gf, oi, of, om, tr, tr, tr, tr, tr, use_geo_cache=True).float()
            return phi, psi
        pos = np.stack([obs["gf"][:, self.sch.gf["pos_x"]], obs["gf"][:, self.sch.gf["pos_y"]], obs["gf"][:, self.sch.gf["pos_z"]]], -1).astype(np.float32)
        t = torch.from_numpy(pos[:, None, :]).to(self.hub.dev)
        return t, t

    @torch.no_grad()
    def _dist_batch(self, mid: str, phi_a: torch.Tensor, psi_b: torch.Tensor) -> np.ndarray:
        if mid in CRL_IDS:
            m = self.hub.get_crl(mid)
            return m.iqe_distance(phi_a, psi_b).float().cpu().numpy()
        return (phi_a[:, 0, :] - psi_b[:, 0, :]).norm(dim=-1).cpu().numpy()

    def _est_to_goal(self, mid: str, phi_b: torch.Tensor, v12_b: np.ndarray, pos_b: np.ndarray) -> np.ndarray:
        if self.no_goal:
            return np.zeros(len(pos_b), np.float32)
        if mid == "ref_graph" and self.ref_graph is not None and self.d_bwd_goal is not None:
            dg = self.ref_graph.query_to_precomputed(v12_b, pos_b, self.d_bwd_goal, k=6)
            de = np.linalg.norm(pos_b - self.goal_xyz[None, :], axis=-1) / 34.0
            return np.minimum(dg, de + 10.0).astype(np.float32)
        if mid in CRL_IDS:
            psi_g = self.psi_goal_by_m[mid].expand(phi_b.shape[0], -1, -1)
            return self._dist_batch(mid, phi_b, psi_g)
        return (np.linalg.norm(pos_b - self.goal_xyz[None, :], axis=-1) / 34.0).astype(np.float32)

    def _reconstruct_pads(self, st: dict, idx: int) -> np.ndarray:
        parts = []
        cur = idx
        while cur > 0:
            parts.append(st["nodes"][cur]["pads_edge"])
            cur = st["nodes"][cur]["parent"]
        parts.reverse()
        return np.concatenate(parts).astype(np.uint32) if parts else np.zeros(0, np.uint32)

    def _rebuild_tree_edges(self, st: dict):
        edges = []
        for nd in st["nodes"][1:]:
            p = st["nodes"][nd["parent"]]["pos"]
            c = nd["pos"]
            edges.extend([round(float(p[0]), 1), round(float(p[1]), 1), round(float(p[2]), 1),
                          round(float(c[0]), 1), round(float(c[1]), 1), round(float(c[2]), 1)])
        if len(edges) > 6500 * 6:
            edges = edges[-(6500 * 6):]
        st["tree_edges"] = edges

    def _propagate_cost(self, st: dict, idx: int, delta: int):
        for ch in st["nodes"][idx]["children"]:
            st["nodes"][ch]["cost"] -= delta
            self._propagate_cost(st, ch, delta)

    def free(self):
        pool = self.server.pool
        hs = [self.root_handle]
        for st in self.states.values():
            hs.extend([n["handle"] for n in st["nodes"]])
        if hs:
            pool.free(hs)

    def step_wave(self, K: int = 24, step_horizon: int = 128) -> dict:
        pool = self.server.pool
        t_all = time.time()
        P = min(24, max(16, K))
        G = 6
        H = min(128, max(96, (int(step_horizon) // 16) * 16))
        slots = list(range(P))
        out_models = {}

        for mid in self.models:
            tm0 = time.time()
            st = self.states[mid]
            st["wave"] += 1
            rng = np.random.default_rng(1337 + st["wave"] * 97 + abs(hash(mid)) % 997)
            recent_arms = []
            pending_rg_nodes = []  # (tree_idx, parent_gid, exact_dt, vec24, pos3, vel3)
            pending_rg_rewires = []  # (src_gid, dst_gid, exact_dt)

            # Run 2 genuine RRT* iterations per UI wave for smooth, snappy live 3D visualization!
            for sub_it in range(2):
                nodes = st["nodes"]
                N = len(nodes)

                # 1) SAMPLE target (Zero-goal RRT* OR Asymmetric Informed Ellipsoid for Informed RRT*!)
                d_bwd_tgt = None
                psi_tgt = None
                pos_tgt = None
                use_goal_direct = (not self.no_goal) and (rng.random() < (0.45 if st["best_hit_frames"] is None else 0.30))

                if use_goal_direct:
                    pos_tgt = self.goal_xyz.copy()
                    if mid == "ref_graph" and self.d_bwd_goal is not None:
                        d_bwd_tgt = self.d_bwd_goal
                    elif mid in CRL_IDS:
                        psi_tgt = self.psi_goal_by_m[mid]
                    else:
                        psi_tgt = torch.from_numpy(pos_tgt[None, None, :]).to(self.hub.dev)
                elif mid == "ref_graph" and self.ref_graph is not None and len(self.ref_graph.vecs) > 0:
                    g = self.ref_graph
                    if (not self.no_goal) and (st["best_hit_frames"] is not None) and (self.d_fwd_start is not None) and (self.d_bwd_goal is not None):
                        f_hat = self.d_fwd_start + self.d_bwd_goal
                        in_e = np.flatnonzero(np.isfinite(f_hat) & (f_hat < st["best_hit_frames"] * 1.03))
                        ri = int(in_e[int(rng.integers(len(in_e)))]) if len(in_e) > 0 else int(rng.integers(len(g.vecs)))
                    else:
                        ri = int(rng.integers(len(g.vecs)))
                    pos_tgt = g.pos[ri]
                    d_bwd_tgt = g.shortest_to(g.vecs[ri], g.pos[ri], k=6)
                elif mid == "hnsw_crl" and self.hnsw_mem is not None and self.hnsw_mem.n_items > 0:
                    # Cell-deduplicated full-corpus on-manifold target (zero OBRRT ground clutter!)
                    if (not self.no_goal) and (st["best_hit_frames"] is not None) and (self._hnsw_f_hat is not None):
                        in_e = np.flatnonzero(self._hnsw_f_hat < st["best_hit_frames"] * 1.04)
                        ri = int(in_e[int(rng.integers(len(in_e)))]) if len(in_e) > 0 else int(rng.integers(self.hnsw_mem.n_items))
                        psi_tgt = self.hnsw_mem.phi_cur[ri:ri + 1]
                    else:
                        psi_tgt = self.hnsw_mem.sample_random_emb(rng)
                elif mid in ("crl_v4", "crl_v5"):
                    bank = self.hub.get_zone_manifold_bank(mid, self.lv, self.ar)
                    if rng.random() < 0.65:
                        psi_tgt = bank[int(rng.integers(len(bank)))].unsqueeze(0)
                    else:
                        v0 = nodes[int(rng.integers(N))]
                        b1 = bank[int(rng.integers(len(bank)))]
                        a = float(rng.uniform(0.35, 0.85))
                        psi_tgt = ((1.0 - a) * v0["psi"] + a * b1).unsqueeze(0)
                else:
                    # Euclidean RRT* / Informed RRT*
                    bpos = self.hub.get_zone_manifold_bank("pink", self.lv, self.ar)
                    if (not self.no_goal) and (st["best_hit_frames"] is not None):
                        # Classic Euclidean Informed Ellipsoid sampling!
                        c_lim_u = st["best_hit_frames"] * 38.0
                        cands_e = [p for p in bpos if (np.linalg.norm(p - self.start_xyz) + np.linalg.norm(p - self.goal_xyz)) < c_lim_u]
                        pos_tgt = cands_e[int(rng.integers(len(cands_e)))] if cands_e else self.goal_xyz.copy()
                    elif rng.random() < 0.55 and len(bpos) > 1:
                        pos_tgt = bpos[int(rng.integers(len(bpos)))].copy()
                    else:
                        v0 = nodes[int(rng.integers(N))]
                        pos_tgt = v0["pos"] + rng.normal(0.0, [1400.0, 650.0, 1400.0]).astype(np.float32)
                    psi_tgt = torch.from_numpy(pos_tgt[None, None, :]).to(self.hub.dev)

                # 2) NEAREST neighbor in tree (Informed RRT* prunes inadmissible nodes `cost + h_goal >= c_best`!)
                if (not self.no_goal) and (st["best_hit_frames"] is not None):
                    admiss = [i for i, n in enumerate(nodes) if n["cost"] + n["h_goal"] < st["best_hit_frames"] * 1.03]
                    if not admiss:
                        admiss = list(range(N))
                else:
                    admiss = list(range(N))

                vis_a = np.array([nodes[i]["visits"] for i in admiss], np.float32)
                if mid == "ref_graph" and d_bwd_tgt is not None:
                    av = np.stack([nodes[i]["vec12"] for i in admiss], 0)
                    ap = np.stack([nodes[i]["pos"] for i in admiss], 0)
                    d_nn = self.ref_graph.query_to_precomputed(av, ap, d_bwd_tgt, k=6)
                    sc_nn = d_nn + 18.0 * vis_a
                elif mid in CRL_IDS:
                    phis_a = torch.stack([nodes[i]["phi"] for i in admiss], 0)
                    d_nn = self._dist_batch(mid, phis_a, psi_tgt.expand(len(admiss), -1, -1))
                    sc_nn = d_nn + 14.0 * vis_a
                else:
                    ap = np.stack([nodes[i]["pos"] for i in admiss], 0)
                    d_nn = np.linalg.norm(ap - pos_tgt[None, :], axis=-1)
                    sc_nn = d_nn + 240.0 * vis_a
                v_near = admiss[int(np.argmin(sc_nn))]
                pnode = nodes[v_near]
                pnode["visits"] += 1
                st["expanded_from"] = [round(float(pnode["pos"][0]), 1), round(float(pnode["pos"][1]), 1), round(float(pnode["pos"][2]), 1)]

                # 3) STEER with Heavy Pink-Noise GA (`P=24 x G=6 x H=112`, ZERO NN in 30Hz physics step!)
                #    For `hnsw_crl`: Two-Tier O(log N) HNSW seeding (`<0.8ms`)!
                #      - Goal-directed / Informed RRT*: top-10 target-directed camera-aligned 64f real SM64 trajectories
                #      - Pure zero-goal RRT*: 5 target-directed + 5 maximally-diverse high-displacement/climbing trajectories!
                pop = gen_pink_pads(P, H, rng)
                if mid == "hnsw_crl" and self.hnsw_mem is not None and self.hnsw_mem.n_items > 0:
                    L_s = min(64, H)
                    if self.no_goal:
                        s_tgt = self.hnsw_mem.retrieve_ga_seeds(
                            pnode["phi"], psi_tgt, n_seeds=5, k_cand=56, cur_cam_yaw_rad=pnode.get("cam_yaw")
                        )
                        s_nov = self.hnsw_mem.retrieve_novelty_seeds(
                            pnode["phi"], n_seeds=5, k_cand=64, cur_cam_yaw_rad=pnode.get("cam_yaw")
                        )
                        seeds_64 = np.concatenate([s_tgt, s_nov], axis=0) if (len(s_tgt) and len(s_nov)) else (s_tgt if len(s_tgt) else s_nov)
                    else:
                        seeds_64 = self.hnsw_mem.retrieve_ga_seeds(
                            pnode["phi"], psi_tgt, n_seeds=min(10, P // 2), k_cand=56, cur_cam_yaw_rad=pnode.get("cam_yaw")
                        )
                    if len(seeds_64) > 0:
                        n_put = min(len(seeds_64), P // 2)
                        pop[:n_put, :L_s] = seeds_64[:n_put, :L_s]
                ckpts = [H // 2, H]
                last_I, last_F = None, None
                d_best_k = np.full(P, 1e9, np.float32)
                t_best_k = np.full(P, H, np.int32)

                for gen in range(G):
                    pool.load(slots, [pnode["handle"]] * P)
                    prev_t = 0
                    d_best_k = np.full(P, 1e9, np.float32)
                    t_best_k = np.full(P, H, np.int32)
                    I_parts, F_parts = [], []
                    for ct in ckpts:
                        Ig, Fg, _ = pool.wm_rollout(slots, pop[:, prev_t:ct])
                        st["total_frames_sim"] += P * (ct - prev_t)
                        I_parts.append(Ig); F_parts.append(Fg)
                        ob = pool.read(slots)
                        ok = (ob["gi"][:, self.sch.gi["level"]] == self.lv) & (ob["gi"][:, self.sch.gi["play_mode"]] == 0)
                        p3 = np.stack([ob["gf"][:, self.sch.gf["pos_x"]], ob["gf"][:, self.sch.gf["pos_y"]], ob["gf"][:, self.sch.gf["pos_z"]]], -1).astype(np.float32)
                        if mid == "ref_graph" and d_bwd_tgt is not None:
                            v12 = _state_vec_12d(ob["gi"], ob["gf"], self.sch)
                            d_c = self.ref_graph.query_to_precomputed(v12, p3, d_bwd_tgt, k=6)
                            if pos_tgt is not None:
                                d_c = np.minimum(d_c, np.linalg.norm(p3 - pos_tgt[None, :], axis=-1) / 34.0 + 8.0)
                        elif mid in CRL_IDS:
                            phi_c, _ = self._encode_pair(mid, ob)
                            d_c = self._dist_batch(mid, phi_c, psi_tgt.expand(P, -1, -1))
                        else:
                            d_c = np.linalg.norm(p3 - pos_tgt[None, :], axis=-1)
                        d_c = np.where(ok, d_c, 1e9)
                        imp = d_c < d_best_k
                        d_best_k = np.where(imp, d_c, d_best_k)
                        t_best_k = np.where(imp, ct, t_best_k)
                        prev_t = ct
                    last_I = np.concatenate(I_parts, axis=1)
                    last_F = np.concatenate(F_parts, axis=1)
                    st["total_arms"] += P
                    if gen < G - 1:
                        order = np.argsort(d_best_k)
                        n_el = 4
                        pop = np.concatenate([pop[order[:n_el]].copy(), mutate_pink_pads(pop[order[:10]], P - n_el, rng)], axis=0)

                # Capture final-gen GA burst for 3D viewer visualization
                if sub_it == 1:
                    pos_last = np.stack([last_F[:, :, CF_PX], last_F[:, :, CF_PY], last_F[:, :, CF_PZ]], -1)
                    same_last = (last_I[:, :, CI_LEVEL] == self.lv)
                    p_from = [round(float(pnode["pos"][0]), 1), round(float(pnode["pos"][1]), 1), round(float(pnode["pos"][2]), 1)]
                    for k in range(min(16, P)):
                        pts = [p_from]
                        lp = pnode["pos"]
                        for t in range(0, H, 8):
                            if same_last[k, t]:
                                lp = pos_last[k, t]
                            pts.append([round(float(lp[0]), 1), round(float(lp[1]), 1), round(float(lp[2]), 1)])
                        recent_arms.append(dict(k=k, pts=pts))

                # 4) Harvest novel/faster states (EXACT game-confirmed `cost = parent.cost + ct`!)
                #    For `hnsw_crl` (HNSW-QD-RRT*): DENSE multi-frame QD harvesting across ALL `P=24` final-gen arms
                #    every 16f + teleporter regain + GA peak checkpoints -> 4-5x higher node yield per simulated frame
                #    at ZERO extra physics cost, with strict first-or-faster cell optimality & O(log N) live HNSW insert!
                ord_k = np.argsort(d_best_k)
                added = []
                if mid == "hnsw_crl":
                    pos_last = np.stack([last_F[:, :, CF_PX], last_F[:, :, CF_PY], last_F[:, :, CF_PZ]], -1)
                    same_last = (last_I[:, :, CI_LEVEL] == self.lv) & (last_I[:, :, CI_CTRL] == 1) & (last_I[:, :, CI_PMODE] == 0)
                    # 1) ALWAYS keep top-3 true `WorldCRL-V5` IQE GA winners FIRST (never evicted by short Euclidean hops!)
                    picked_cands = {}  # ck -> (cost_k, k_arm, ct_frames)
                    for k_pick in ord_k[:8]:
                        if len(picked_cands) >= 3:
                            break
                        if d_best_k[k_pick] >= 1e8:
                            continue
                        ct = int(t_best_k[k_pick])
                        t_i = ct - 1
                        if t_i < 4 or t_i >= H or not same_last[k_pick, t_i]:
                            continue
                        cost_k = pnode["cost"] + ct
                        p_k3 = pos_last[k_pick, t_i]
                        ck = self._ck(p_k3)
                        st["all_cells"].add(ck)
                        old_i = st["cell_best"].get(ck)
                        if old_i is not None and nodes[old_i]["cost"] <= cost_k:
                            continue
                        if ck not in picked_cands or cost_k < picked_cands[ck][0]:
                            picked_cands[ck] = (cost_k, int(k_pick), ct)

                    # 2) PLUS up to 6 genuinely novel / high-climbing dense intermediate QD cells (strictly >=260u from
                    #    existing tree nodes so we NEVER bloat NEAREST with redundant short hops near the start!)
                    tree_pos = np.stack([n["pos"] for n in nodes], 0)
                    dense_cands = {}  # ck -> (nov_score, cost_k, k_arm, ct_frames)
                    max_dense = 6 if self.no_goal else 2
                    min_sep = 260.0 if self.no_goal else 360.0
                    for k_arm in range(P):
                        if d_best_k[k_arm] >= 1e8:
                            continue
                        ts_k = set(range(32, H + 1, 16))
                        ctrl_k = same_last[k_arm]
                        for rt in np.flatnonzero((~ctrl_k[:-1]) & ctrl_k[1:]) + 1:
                            ts_k.add(int(rt) + 1)
                        for ct in ts_k:
                            t_i = ct - 1
                            if t_i < 16 or t_i >= H or not same_last[k_arm, t_i]:
                                continue
                            cost_k = pnode["cost"] + ct
                            if (not self.no_goal) and (st["best_hit_frames"] is not None) and (cost_k >= st["best_hit_frames"] - 4):
                                continue
                            p_k3 = pos_last[k_arm, t_i]
                            ck = self._ck(p_k3)
                            st["all_cells"].add(ck)
                            if ck in picked_cands:
                                continue
                            old_i = st["cell_best"].get(ck)
                            if old_i is not None and nodes[old_i]["cost"] <= cost_k:
                                continue
                            d_tree = float(np.linalg.norm(tree_pos - p_k3[None, :], axis=-1).min())
                            if old_i is None and d_tree < min_sep:
                                continue
                            # Pure novelty + height + spread (NO `-14*cost_k` bias against long climbing trajectories!)
                            sc_p = d_tree + 1.2 * float(p_k3[1] - self.start_xyz[1]) + (600.0 if old_i is not None else 0.0)
                            prev_c = dense_cands.get(ck)
                            if prev_c is None or cost_k < prev_c[1]:
                                dense_cands[ck] = (sc_p, cost_k, k_arm, ct)
                    for ck, (_, cost_k, k_arm, ct) in sorted(dense_cands.items(), key=lambda kv: -kv[1][0])[:max_dense]:
                        picked_cands[ck] = (cost_k, k_arm, ct)

                    # Group by exact length `ct` for fast batched `pool.wm_rollout` + `pool.save` + batched `WorldCRL-V5` encode!
                    by_ct = {}
                    for ck, (cost_k, k_arm, ct) in picked_cands.items():
                        if len(nodes) >= 1200:
                            break
                        by_ct.setdefault(ct, []).append((ck, cost_k, k_arm, ct))
                    for ct, grp in by_ct.items():
                        n_g = min(len(grp), max(0, 1200 - len(nodes)))
                        if n_g <= 0:
                            break
                        grp = grp[:n_g]
                        sl_g = list(range(n_g))
                        segs_g = np.stack([pop[k_arm, :ct] for _, _, k_arm, _ in grp], 0).astype(np.uint32)
                        pool.load(sl_g, [pnode["handle"]] * n_g)
                        pool.wm_rollout(sl_g, segs_g)
                        ob_g = pool.read(sl_g)
                        phi_g, psi_g = self._encode_pair(mid, ob_g)
                        v12_g = _state_vec_12d(ob_g["gi"], ob_g["gf"], self.sch)
                        p3_g = np.stack([ob_g["gf"][:, self.sch.gf["pos_x"]], ob_g["gf"][:, self.sch.gf["pos_y"]], ob_g["gf"][:, self.sch.gf["pos_z"]]], -1).astype(np.float32)
                        hg_g = self._est_to_goal(mid, phi_g, v12_g, p3_g) if not self.no_goal else np.zeros(n_g, np.float32)
                        hs_g = pool.save(sl_g)
                        for gi_i, (ck, cost_k, k_arm, _) in enumerate(grp):
                            if int(ob_g["gi"][gi_i, self.sch.gi["level"]]) != self.lv or int(ob_g["gi"][gi_i, self.sch.gi["controllable"]]) != 1:
                                pool.free([hs_g[gi_i]])
                                continue
                            h_gk = float(hg_g[gi_i])
                            if (not self.no_goal) and (st["best_hit_frames"] is not None) and (cost_k + h_gk >= st["best_hit_frames"] * 1.04):
                                pool.free([hs_g[gi_i]])
                                continue
                            p_k3 = p3_g[gi_i]
                            old_i = st["cell_best"].get(ck)
                            if old_i is not None and cost_k < nodes[old_i]["cost"]:
                                # Strict faster-path QD rewire count!
                                st["rewires"] += 1
                                st["rewire_saved_f"] += int(nodes[old_i]["cost"] - cost_k)
                            pt_r = [round(float(p_k3[0]), 1), round(float(p_k3[1]), 1), round(float(p_k3[2]), 1)]
                            ni = len(nodes)
                            cam_k_rad = float(ob_g["gi"][gi_i, CI_CAM]) * ANG2RAD
                            seg_k = segs_g[gi_i].copy()
                            nd_new = dict(
                                idx=ni, parent=v_near, children=[], pads_edge=seg_k, cost=int(cost_k), handle=hs_g[gi_i],
                                visits=0, pos=p_k3, vec12=v12_g[gi_i], gid=-1, cam_yaw=cam_k_rad, phi=phi_g[gi_i], psi=psi_g[gi_i], h_goal=h_gk,
                                stars=int(ob_g["gi"][gi_i, self.sch.gi["stars"]]), path_pts=pnode["path_pts"] + [pt_r],
                            )
                            nodes.append(nd_new)
                            pnode["children"].append(ni)
                            st["cell_best"][ck] = ni
                            added.append(ni)
                            if self.hnsw_mem is not None:
                                self.hnsw_mem.add_live_transition(pnode["phi"], phi_g[gi_i], seg_k, pnode["pos"], pnode.get("cam_yaw", 0.0), p_k3)
                            spread = float(np.linalg.norm(p_k3 - self.start_xyz))
                            dy_v = float(p_k3[1] - self.start_xyz[1])
                            improved_best = False
                            if self.no_goal:
                                if spread > st["max_spread"]:
                                    st["max_spread"] = spread; improved_best = True
                                if dy_v > st["max_dy"]:
                                    st["max_dy"] = dy_v
                            else:
                                dg_u = float(np.linalg.norm(p_k3 - self.goal_xyz))
                                st["max_dy"] = max(st["max_dy"], dy_v)
                                if dg_u < GOAL_HIT_RADIUS and (st["best_hit_frames"] is None or cost_k < st["best_hit_frames"]):
                                    st["best_hit_frames"] = int(cost_k); st["best_dist"] = dg_u; improved_best = True
                                elif st["best_hit_frames"] is None and dg_u < st["best_dist"]:
                                    st["best_dist"] = dg_u; improved_best = True
                            if improved_best:
                                st["best_path"] = list(nd_new["path_pts"])
                                rel_m64 = f"live_replays/{self.algo}_{self.sid}_{mid}.m64"
                                full_p = np.concatenate([self.prefix_pads, self._reconstruct_pads(st, ni)]).astype(np.uint32)
                                E.write_movie(os.path.join(OUT_DIR, rel_m64), full_p)
                                st["best_m64"] = rel_m64
                else:
                    for k_pick in ord_k[:8]:
                        if len(added) >= 3 or len(nodes) >= 650:
                            break
                        if d_best_k[k_pick] >= 1e8:
                            continue
                        ct = int(t_best_k[k_pick])
                        seg_k = pop[k_pick, :ct].copy()
                        cost_k = pnode["cost"] + ct
                        pool.load([0], [pnode["handle"]])
                        pool.wm_rollout([0], seg_k[None, :])
                        ob_k = pool.read([0])
                        if int(ob_k["gi"][0, self.sch.gi["level"]]) != self.lv or int(ob_k["gi"][0, self.sch.gi["controllable"]]) != 1:
                            continue
                        p_k3 = np.array([ob_k["gf"][0, self.sch.gf["pos_x"]], ob_k["gf"][0, self.sch.gf["pos_y"]], ob_k["gf"][0, self.sch.gf["pos_z"]]], np.float32)
                        ck = self._ck(p_k3)
                        st["all_cells"].add(ck)
                        old_i = st["cell_best"].get(ck)
                        if old_i is not None and nodes[old_i]["cost"] <= cost_k:
                            continue
                        phi_k, psi_k = self._encode_pair(mid, ob_k)
                        v12_k = _state_vec_12d(ob_k["gi"], ob_k["gf"], self.sch)[0]
                        h_gk = float(self._est_to_goal(mid, phi_k, v12_k[None], p_k3[None])[0]) if not self.no_goal else 0.0
                        if (not self.no_goal) and (st["best_hit_frames"] is not None) and (cost_k + h_gk >= st["best_hit_frames"] * 1.04):
                            continue
                        h_s = pool.save([0])[0]
                        pt_r = [round(float(p_k3[0]), 1), round(float(p_k3[1]), 1), round(float(p_k3[2]), 1)]
                        ni = len(nodes)
                        vl_k3 = np.array([ob_k["gf"][0, self.sch.gf["vel_x"]], ob_k["gf"][0, self.sch.gf["vel_y"]], ob_k["gf"][0, self.sch.gf["vel_z"]]], np.float32)
                        cam_k_rad = float(ob_k["gi"][0, CI_CAM]) * ANG2RAD
                        nd_new = dict(
                            idx=ni, parent=v_near, children=[], pads_edge=seg_k, cost=int(cost_k), handle=h_s,
                            visits=0, pos=p_k3, vec12=v12_k, gid=-1, cam_yaw=cam_k_rad, phi=phi_k[0], psi=psi_k[0], h_goal=h_gk,
                            stars=int(ob_k["gi"][0, self.sch.gi["stars"]]), path_pts=pnode["path_pts"] + [pt_r],
                        )
                        nodes.append(nd_new)
                        pnode["children"].append(ni)
                        st["cell_best"][ck] = ni
                        added.append(ni)
                        if mid == "ref_graph" and self.ref_graph is not None:
                            pending_rg_nodes.append((ni, pnode["gid"], int(ct), v12_k, p_k3, vl_k3))

                        # Update best goal/exploration replay (EXACT game-confirmed frame count!)
                        spread = float(np.linalg.norm(p_k3 - self.start_xyz))
                        dy_v = float(p_k3[1] - self.start_xyz[1])
                        improved_best = False
                        if self.no_goal:
                            if spread > st["max_spread"]:
                                st["max_spread"] = spread; improved_best = True
                            if dy_v > st["max_dy"]:
                                st["max_dy"] = dy_v
                        else:
                            dg_u = float(np.linalg.norm(p_k3 - self.goal_xyz))
                            st["max_dy"] = max(st["max_dy"], dy_v)
                            if dg_u < GOAL_HIT_RADIUS and (st["best_hit_frames"] is None or cost_k < st["best_hit_frames"]):
                                st["best_hit_frames"] = int(cost_k)
                                st["best_dist"] = dg_u
                                improved_best = True
                            elif st["best_hit_frames"] is None and dg_u < st["best_dist"]:
                                st["best_dist"] = dg_u
                                improved_best = True
                        if improved_best:
                            st["best_path"] = list(nd_new["path_pts"])
                            rel_m64 = f"live_replays/{self.algo}_{self.sid}_{mid}.m64"
                            full_p = np.concatenate([self.prefix_pads, self._reconstruct_pads(st, ni)]).astype(np.uint32)
                            E.write_movie(os.path.join(OUT_DIR, rel_m64), full_p)
                            st["best_m64"] = rel_m64

                # 5) GENUINE RRT* `REWIRE` (HNSW-seeded for `hnsw_crl` -> tight technical shortcuts!)
                if added and len(nodes) >= 12 and sub_it == 1:
                    ni = added[0]
                    nd_n = nodes[ni]
                    rew_cands = []
                    for wi in range(1, len(nodes) - len(added)):
                        w = nodes[wi]
                        if w["cost"] <= nd_n["cost"] + 24:
                            continue
                        d3 = float(np.linalg.norm(w["pos"] - nd_n["pos"]))
                        if d3 < 1000.0:
                            rew_cands.append((w["cost"] - nd_n["cost"] - d3 / 32.0, wi))
                    if rew_cands:
                        rew_cands.sort(key=lambda x: -x[0])
                        wi = rew_cands[0][1]
                        w = nodes[wi]
                        h_try = min(H, max(48, w["cost"] - nd_n["cost"] - 10))
                        pop_r = gen_pink_pads(16, h_try, rng)
                        if mid == "hnsw_crl" and self.hnsw_mem is not None and self.hnsw_mem.n_items > 0:
                            sr = self.hnsw_mem.retrieve_ga_seeds(
                                nd_n["phi"], w["psi"].unsqueeze(0), n_seeds=8, k_cand=48, cur_cam_yaw_rad=nd_n.get("cam_yaw")
                            )
                            if len(sr) > 0:
                                lr = min(64, h_try)
                                pop_r[:len(sr), :lr] = sr[:, :lr]
                        pool.load(list(range(16)), [nd_n["handle"]] * 16)
                        Ir, Fr, _ = pool.wm_rollout(list(range(16)), pop_r)
                        st["total_frames_sim"] += 16 * h_try
                        pr = np.stack([Fr[:, :, CF_PX], Fr[:, :, CF_PY], Fr[:, :, CF_PZ]], -1)
                        dr = np.where(Ir[:, :, CI_LEVEL] == self.lv, np.linalg.norm(pr - w["pos"][None, None, :], axis=-1), 1e9)
                        kb, tb = np.unravel_index(int(np.argmin(dr)), dr.shape)
                        c_try = nd_n["cost"] + int(tb) + 1
                        if float(dr[kb, tb]) < 150.0 and c_try < w["cost"] - 12:
                            delta = w["cost"] - c_try
                            pool.load([0], [nd_n["handle"]])
                            seg_r = pop_r[kb, :int(tb) + 1].copy()
                            pool.wm_rollout([0], seg_r[None, :])
                            old_p = w["parent"]
                            if old_p >= 0 and wi in nodes[old_p]["children"]:
                                nodes[old_p]["children"].remove(wi)
                            pool.free([w["handle"]])
                            w["parent"] = ni; w["pads_edge"] = seg_r; w["cost"] = c_try
                            w["handle"] = pool.save([0])[0]
                            w["path_pts"] = nd_n["path_pts"] + [[round(float(w["pos"][0]), 1), round(float(w["pos"][1]), 1), round(float(w["pos"][2]), 1)]]
                            nd_n["children"].append(wi)
                            self._propagate_cost(st, wi, delta)
                            st["rewires"] += 1
                            st["rewire_saved_f"] += int(delta)
                            if mid == "ref_graph" and self.ref_graph is not None and nd_n["gid"] >= 0 and w["gid"] >= 0:
                                pending_rg_rewires.append((nd_n["gid"], w["gid"], len(seg_r)))
                            elif mid == "hnsw_crl" and self.hnsw_mem is not None:
                                self.hnsw_mem.add_live_transition(nd_n["phi"], w["phi"], seg_r, nd_n["pos"], nd_n.get("cam_yaw", 0.0), w["pos"])

            # Live online RefGraph stitching: insert all newly-discovered RRT* nodes + EXACT game-confirmed edges!
            if mid == "ref_graph" and self.ref_graph is not None and (pending_rg_nodes or pending_rg_rewires):
                if pending_rg_nodes:
                    n_vecs = np.stack([x[3] for x in pending_rg_nodes], 0)
                    n_pos = np.stack([x[4] for x in pending_rg_nodes], 0)
                    n_vel = np.stack([x[5] for x in pending_rg_nodes], 0)
                    base_gid = len(self.ref_graph.vecs)
                    exact_edges = list(pending_rg_rewires)
                    for off_i, (t_idx, par_gid, dt_e, _, _, _) in enumerate(pending_rg_nodes):
                        cgid = base_gid + off_i
                        st["nodes"][t_idx]["gid"] = cgid
                        if par_gid >= 0:
                            exact_edges.append((par_gid, cgid, dt_e))
                    self.ref_graph.add_live_nodes_batch(n_vecs, n_pos, n_vel, exact_edges)
                else:
                    self.ref_graph.add_live_nodes_batch(np.zeros((0, 24), np.float32), np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32), pending_rg_rewires)
                # Refresh exact Dijkstra distances for Informed RRT* so newly-discovered shortcuts shrink the ellipsoid live!
                if (not self.no_goal) and (self._vg_24 is not None):
                    self.d_fwd_start = self.ref_graph.shortest_from(self._v0_24, self.start_xyz, k=8)
                    self.d_bwd_goal = self.ref_graph.shortest_to(self._vg_24, self.goal_xyz, k=8)
                    all_v = np.stack([n["vec12"] for n in st["nodes"]], 0)
                    all_p = np.stack([n["pos"] for n in st["nodes"]], 0)
                    hs_new = self._est_to_goal("ref_graph", None, all_v, all_p)
                    for n_nd, hv in zip(st["nodes"], hs_new):
                        n_nd["h_goal"] = float(hv)

            self._rebuild_tree_edges(st)
            st["recent_arms"] = recent_arms
            st["last_secs"] = round(time.time() - tm0, 2)
            frontier_pts = [[round(float(n["pos"][0]), 1), round(float(n["pos"][1]), 1), round(float(n["pos"][2]), 1)] for n in st["nodes"]]
            closed = 0.0 if self.no_goal else max(0.0, 100.0 * (1.0 - st["best_dist"] / max(self.start_dist, 1.0)))
            out_models[mid] = dict(
                anytime=True,
                algo=self.algo,
                no_goal=self.no_goal,
                wave=st["wave"],
                mode=f"{self.algo}_{mid}",
                solved=st["best_hit_frames"] is not None,
                best_hit_frames=st["best_hit_frames"],
                closed=round(closed, 1),
                min_dist=round(st["max_spread"] if self.no_goal else st["best_dist"], 0),
                max_spread=round(st["max_spread"], 0),
                buckets=len(st["all_cells"]),
                frontier_count=len(st["nodes"]),
                rewires=st["rewires"],
                rewire_saved_f=st["rewire_saved_f"],
                total_arms=st["total_arms"],
                total_frames_sim=st["total_frames_sim"],
                max_dy=round(st["max_dy"], 0),
                secs=st["last_secs"],
                m64=st["best_m64"],
                start_frame=max(0, self.base_frame - 6),
                base_frame=self.base_frame,
                expanded_from=st["expanded_from"],
                best_path=st["best_path"],
                tree_edges=st["tree_edges"],
                frontier_pts=frontier_pts,
                recent_arms=recent_arms,
            )

        return dict(
            ok=True,
            session_id=self.sid,
            algo=self.algo,
            no_goal=self.no_goal,
            level=self.lv,
            area=self.ar,
            zone=self.zone,
            start_id=self.start_id,
            start=[round(float(x), 1) for x in self.start_xyz],
            goal=None if self.no_goal else [round(float(x), 1) for x in self.goal_xyz],
            start_dist=round(self.start_dist, 1),
            base_frame=self.base_frame,
            total_secs=round(time.time() - t_all, 2),
            models=out_models,
        )
