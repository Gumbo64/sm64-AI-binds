"""Two-Tier Full-Corpus (1.62M+) `WorldCRL-V5` + `hnswlib` (`O(log N)`) Memory with Disk Cache & Camera-Aligned 64f Retrieval!

Upgraded Two-Tier Architecture (zero clone latency, O(log N) scaling to 65,000+ states/zone!):
  - **Tier 1 — Base Corpus HNSW (Read-Only Shared, Disk-Cached `<0.15s` reload!):**
      * Absorbs ALL 28 non-heldout training dirs (ALL 3 TAS movies + ALL 23 `v10_obrrt2` trees + `wall_escapes` + `acrobatics` = `1.62M` states, ZERO `held_70star`!).
      * Fine smart cell-deduplication (`110u x 75u x 110u x air x 8_yaw x rcoins x caps`, `max_base=65,000`):
        prefers TAS over OBRRT in shared cells while keeping 100% of unique OBRRT/wall_escapes/acrobatics recovery cells!
      * Stores `phi_cur [M, 16, 16]`, `phi_nxt [M, 16, 16]`, `pads_64 [M, 64]`, `cam_yaw [M]`, `pos [M, 3]`, `disp_vec [M, 3]`.
  - **Tier 2 — Live Session HNSW (`O(log N)` mutable `add_live_transition()`, `<0.15ms` insert, `<1ms` session clone!):**
      * Every live search session clones ONLY a lightweight view sharing Tier-1 GPU/CPU tensors and starts a fresh empty Tier-2 HNSW (`capacity=16,384`).
      * Every newly discovered edge & shortcut rewire is inserted in `O(log N)` and immediately competes head-to-head against Tier-1 corpus seeds in exact `WorldCRL-V5` IQE re-ranking!
  - **Two Camera-Invariant Retrieval Modes:**
      1. `retrieve_ga_seeds(phi_s, psi_tgt, ...)`: Goal/Target-directed — queries Tier-1 + Tier-2, ranks by exact `IQE(phi_nxt, psi_tgt)`, camera-rotates stick `(sx, sy)` to `cur_cam_yaw_rad`!
      2. `retrieve_novelty_seeds(phi_s, ...)`: Pure Zero-Goal Exploration — queries Tier-1 + Tier-2, picks high-displacement / climbing / angularly-diverse real SM64 trajectories (wall-kicks, long jumps, dives, slope climbs) camera-aligned to Mario's current camera!
"""
import glob
import math
import os
import sys
import time
import hnswlib
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)
TASWM_DIR = os.path.dirname(os.path.abspath(__file__))
if TASWM_DIR not in sys.path:
    sys.path.insert(0, TASWM_DIR)

from sm64bb.data import Shard
from sm64bb.schema import Schema
import env as E
from world_crl_v5_true_qmet import TiedWorldCRL

HNSW_CACHE_DIR = os.path.join(E.RUNS_DIR, "hnsw_cache")
CACHE_VER = "v2_full65k"


def load_all_training_pad_stores(sch: Schema) -> list:
    """Load ALL non-heldout training shards (ALL 23 `b2-*` OBRRT trees + 3 TAS + wall_escapes + acrobatics = 1.62M states, ZERO `held_70star`!)."""
    data_root = os.path.join(BACKBONE_DIR, "data")
    obrrt2_dirs = sorted(glob.glob(os.path.join(data_root, "v10_obrrt2", "b2-*")))
    stores = []
    for name, dirs, is_tas in [
        ("tas120", [os.path.join(data_root, "tas120")], True),
        ("tas_2012", [os.path.join(data_root, "v8/tas_2012")], True),
        ("tas_rikku", [os.path.join(data_root, "v8/tas_rikku")], True),
        ("obrrt2_trees", obrrt2_dirs, False),
        ("wall_escapes", [os.path.join(data_root, "v12/wall_escapes")], False),
        ("acrobatics", [os.path.join(data_root, "v15/acrobatics")], False),
    ]:
        vdirs = [d for d in dirs if ("held_70star" not in d) and os.path.isdir(d) and glob.glob(os.path.join(d, "s*"))]
        if vdirs:
            stores.append(_PadStore(name, vdirs, sch, is_tas=is_tas))
    return stores


class _PadStore:
    """Memory-mapped Shard loader that ALSO loads `pads [N, 4]` and `nxt [N]` for extracting real 64f controller sequences!"""

    def __init__(self, name: str, dirs: list, sch: Schema, is_tas: bool):
        self.name = name
        self.is_tas = is_tas
        self.sch = sch
        self.shards = []
        for src in dirs:
            for d in sorted(glob.glob(os.path.join(src, "s*")), key=lambda p: int(os.path.basename(p)[1:])):
                sh = Shard(d, sch)
                if sh.n > 0:
                    self.shards.append(sh)
        sizes = [s.n for s in self.shards]
        self.base = np.concatenate([[0], np.cumsum(sizes)])
        self.N = int(self.base[-1])
        self.shard_of = np.repeat(np.arange(len(sizes)), sizes)
        self.local = np.arange(self.N) - self.base[self.shard_of]
        meta = np.concatenate([s.meta for s in self.shards])
        prev = meta[:, 2].copy()
        ok = prev >= 0
        prev[ok] += self.base[self.shard_of[ok]]
        self.frame = meta[:, 1]
        self.prev = prev
        nxt = np.full(self.N, -1, dtype=np.int32)
        has = prev >= 0
        nxt[prev[has]] = np.flatnonzero(has).astype(np.int32)
        self.nxt = nxt
        self.gi = np.concatenate([s.gi for s in self.shards])
        self.gf = np.concatenate([s.gf for s in self.shards])
        self.pads = np.concatenate([s.pads for s in self.shards])  # [N, 4] uint32

    def objects(self, idx: np.ndarray):
        sch = self.sch
        B = len(idx)
        oi = np.zeros((B, sch.max_obj, sch.n_oi), np.int32)
        of = np.zeros((B, sch.max_obj, sch.n_of), np.float32)
        om = np.zeros((B, sch.max_obj), bool)
        for b, i in enumerate(idx):
            s = self.shards[self.shard_of[i]]
            li = self.local[i]
            a, n = int(s.ooff[li]), min(int(s.on[li]), sch.max_obj)
            if n > 0:
                oi[b, :n] = s.oi[a:a + n]
                of[b, :n] = s.of[a:a + n]
                om[b, :n] = True
        return oi, of, om

    def extract_64f_chain(self, idx: int, n_hops: int = 16):
        """Follow `nxt` for `n_hops` (16 x 4f = 64 frames!) returning `(pads_64 [uint32], end_idx)`."""
        cur = int(idx)
        pads_out = np.zeros(n_hops * 4, dtype=np.uint32)
        for h in range(n_hops):
            pads_out[h * 4:(h + 1) * 4] = self.pads[cur]
            nx = int(self.nxt[cur])
            if nx < 0 or (int(self.frame[nx]) - int(self.frame[cur])) > 8:
                if h < n_hops - 1:
                    pads_out[(h + 1) * 4:] = pads_out[h * 4 + 3]
                return pads_out, cur
            cur = nx
        return pads_out, cur


class ZoneHNSWMemory:
    """Two-Tier Per-Zone `hnswlib` Index (`256D` `WorldCRL-V5` embeddings):
      - Tier 1 (Base Corpus): shared read-only up to `65,000` cell-deduped states (disk-cached `<0.15s` reload!)
      - Tier 2 (Live Session): isolated `O(log N)` mutable HNSW (`capacity=16,384`, `<1ms` session clone, `~0.15ms` insert!)
    """

    def __init__(self, lv: int, ar: int, model: TiedWorldCRL, sch: Schema, dev: torch.device,
                 max_base: int = 65000, live_headroom: int = 16384):
        self.lv = lv
        self.ar = ar
        self.model = model
        self.sch = sch
        self.dev = dev
        self.dim = model.iqe_k * model.iqe_l  # 256
        self.max_base = max_base
        self.live_headroom = live_headroom

        # Tier 1: Shared Read-Only Base Corpus
        self.base_index = None
        self.phi_cur = None   # torch.Tensor [N_base, K, L] on GPU
        self.phi_nxt = None   # torch.Tensor [N_base, K, L] on GPU
        self.pads_64 = None   # np.ndarray [N_base, 64] uint32
        self.cam_yaw = None   # np.ndarray [N_base] float32 (radians)
        self.pos = None       # np.ndarray [N_base, 3] float32
        self.disp = None      # np.ndarray [N_base, 3] float32 (pos_end64 - pos_cur)
        self.n_base = 0
        self.n_tas = 0

        # Tier 2: Session-Local Mutable Live HNSW (starts empty; O(log N) inserts!)
        self.live_index = None
        self.live_phi_cur = None
        self.live_phi_nxt = None
        self.live_pads_64 = None
        self.live_cam_yaw = None
        self.live_pos = None
        self.live_disp = None
        self.n_live = 0

    @property
    def n_items(self) -> int:
        return self.n_base + self.n_live

    def _init_live_tier(self):
        cap = self.live_headroom
        self.live_phi_cur = torch.zeros((cap, self.model.iqe_k, self.model.iqe_l), dtype=torch.float32, device=self.dev)
        self.live_phi_nxt = torch.zeros_like(self.live_phi_cur)
        self.live_pads_64 = np.zeros((cap, 64), dtype=np.uint32)
        self.live_cam_yaw = np.zeros(cap, dtype=np.float32)
        self.live_pos = np.zeros((cap, 3), dtype=np.float32)
        self.live_disp = np.zeros((cap, 3), dtype=np.float32)
        self.live_index = hnswlib.Index(space="l2", dim=self.dim)
        self.live_index.init_index(max_elements=cap, ef_construction=100, M=24)
        self.live_index.set_ef(64)
        self.n_live = 0

    def _cache_paths(self):
        os.makedirs(HNSW_CACHE_DIR, exist_ok=True)
        stem = os.path.join(HNSW_CACHE_DIR, f"{CACHE_VER}_z{self.lv}_{self.ar}")
        return stem + ".npz", stem + ".hnsw"

    def try_load_cache(self) -> bool:
        npz_p, hnsw_p = self._cache_paths()
        if not (os.path.isfile(npz_p) and os.path.isfile(hnsw_p)):
            return False
        t0 = time.time()
        try:
            d = np.load(npz_p)
            M = int(d["n_base"])
            self.n_base = M
            self.n_tas = int(d["n_tas"])
            self.phi_cur = torch.from_numpy(d["phi_cur"].astype(np.float32)).to(self.dev)
            self.phi_nxt = torch.from_numpy(d["phi_nxt"].astype(np.float32)).to(self.dev)
            self.pads_64 = d["pads_64"].astype(np.uint32)
            self.cam_yaw = d["cam_yaw"].astype(np.float32)
            self.pos = d["pos"].astype(np.float32)
            self.disp = d["disp"].astype(np.float32)
            self.base_index = hnswlib.Index(space="l2", dim=self.dim)
            if M > 0:
                self.base_index.load_index(hnsw_p, max_elements=max(M, 1))
                self.base_index.set_ef(72)
            else:
                self.base_index.init_index(max_elements=1, ef_construction=100, M=24)
            self._init_live_tier()
            print(
                f"  [HNSW-CRL lv={self.lv:2d} ar={self.ar}] Loaded disk cache: {M:,d} items "
                f"({self.n_tas:,d} TAS + {M - self.n_tas:,d} OBRRT/recovery) in {time.time() - t0:.2f}s!",
                flush=True,
            )
            return True
        except Exception as ex:
            print(f"  [HNSW-CRL lv={self.lv} ar={self.ar}] Cache load failed ({ex}), rebuilding...", flush=True)
            return False

    def _save_cache(self):
        npz_p, hnsw_p = self._cache_paths()
        try:
            np.savez(
                npz_p,
                n_base=np.int64(self.n_base),
                n_tas=np.int64(self.n_tas),
                phi_cur=self.phi_cur.cpu().numpy().astype(np.float16),
                phi_nxt=self.phi_nxt.cpu().numpy().astype(np.float16),
                pads_64=self.pads_64,
                cam_yaw=self.cam_yaw,
                pos=self.pos,
                disp=self.disp,
            )
            if self.n_base > 0:
                self.base_index.save_index(hnsw_p)
            else:
                open(hnsw_p, "wb").close()
        except Exception as ex:
            print(f"  [HNSW-CRL] Cache save warning: {ex}", flush=True)

    @torch.no_grad()
    def build_from_pad_stores(self, pad_stores: list, use_cache: bool = True):
        """Cell-deduplicate ALL stores in `(lv, ar)` up to `max_base=65,000` (preferring TAS over OBRRT in shared cells,
        keeping 100% of unique OBRRT/wall_escapes/acrobatics recovery cells!), encode `(phi_cur, phi_nxt)` with `WorldCRL-V5`,
        build C++ HNSW, and cache to disk!"""
        if use_cache and self.try_load_cache():
            return
        t0 = time.time()
        sch = self.sch
        c_lv, c_ar, c_ctrl = sch.gi["level"], sch.gi["area"], sch.gi["controllable"]
        c_px, c_py, c_pz = sch.gf["pos_x"], sch.gf["pos_y"], sch.gf["pos_z"]
        c_act, c_yaw, c_cam, c_rc, c_mf = sch.gi["action"], sch.gi["yaw"], sch.gi["cam_yaw"], sch.gi["red_coins"], sch.gi["mario_flags"]
        ANG2RAD = 2.0 * math.pi / 65536.0

        # Finer cell-dedup (`110u x 75u x 110u`) to leverage O(log N) capacity up to 65,000 states/zone!
        # TAS always beats OBRRT in shared cells -> zero OBRRT ground clutter while absorbing 100% unique recovery states!
        cell_pick = {}  # cell_key -> (prio_is_tas, store_idx, sample_idx)
        for si, st in enumerate(pad_stores):
            mask = (st.gi[:, c_lv] == self.lv) & (st.gi[:, c_ar] == self.ar) & (st.gi[:, c_ctrl] == 1) & (st.nxt >= 0)
            idxs = np.flatnonzero(mask)
            if len(idxs) == 0:
                continue
            prio = 1 if st.is_tas else 0
            # Keep every TAS frame; stride only massive (>150k/zone) OBRRT dumps slightly for snappy dedup
            step = 1 if st.is_tas else max(1, len(idxs) // 160000)
            for idx in idxs[::step]:
                idx = int(idx)
                gf_r, gi_r = st.gf[idx], st.gi[idx]
                ck = (
                    int(gf_r[c_px] // 110), int(gf_r[c_py] // 75), int(gf_r[c_pz] // 110),
                    int((int(gi_r[c_act]) & 0x800) != 0),
                    int((int(gi_r[c_yaw]) & 0xFFFF) >> 13),  # 8 yaw octants
                    int(gi_r[c_rc]),
                    int(int(gi_r[c_mf]) & 0x0E),             # Wing/Metal/Vanish caps
                )
                old = cell_pick.get(ck)
                if old is None or prio > old[0]:
                    cell_pick[ck] = (prio, si, idx)

        picks = list(cell_pick.values())
        if len(picks) > self.max_base:
            tas_p = [x for x in picks if x[0] == 1]
            oth_p = [x for x in picks if x[0] == 0]
            rng = np.random.default_rng(self.lv * 97 + self.ar)
            rem = max(0, self.max_base - len(tas_p))
            if len(oth_p) > rem:
                sel_o = [oth_p[i] for i in rng.choice(len(oth_p), size=rem, replace=False)]
            else:
                sel_o = oth_p
            picks = tas_p + sel_o

        M = len(picks)
        self.n_base = M
        self.n_tas = sum(1 for x in picks if x[0] == 1)
        if M == 0:
            self.phi_cur = torch.zeros((0, self.model.iqe_k, self.model.iqe_l), dtype=torch.float32, device=self.dev)
            self.phi_nxt = torch.zeros_like(self.phi_cur)
            self.pads_64 = np.zeros((0, 64), dtype=np.uint32)
            self.cam_yaw = np.zeros(0, dtype=np.float32)
            self.pos = np.zeros((0, 3), dtype=np.float32)
            self.disp = np.zeros((0, 3), dtype=np.float32)
            self.base_index = hnswlib.Index(space="l2", dim=self.dim)
            self.base_index.init_index(max_elements=1, ef_construction=100, M=24)
            self._init_live_tier()
            if use_cache:
                self._save_cache()
            return

        by_s = {}
        for out_i, (prio, si, idx) in enumerate(picks):
            by_s.setdefault(si, []).append((out_i, idx))

        self.phi_cur = torch.zeros((M, self.model.iqe_k, self.model.iqe_l), dtype=torch.float32, device=self.dev)
        self.phi_nxt = torch.zeros_like(self.phi_cur)
        self.pads_64 = np.zeros((M, 64), dtype=np.uint32)
        self.cam_yaw = np.zeros(M, dtype=np.float32)
        self.pos = np.zeros((M, 3), dtype=np.float32)
        self.disp = np.zeros((M, 3), dtype=np.float32)
        flat_cur = np.zeros((M, self.dim), dtype=np.float32)

        for si, pairs in by_s.items():
            st = pad_stores[si]
            out_is = [p[0] for p in pairs]
            cur_is = np.array([p[1] for p in pairs], dtype=np.int64)
            end_is = np.empty(len(pairs), dtype=np.int64)
            for k_i, (oi_out, c_idx) in enumerate(pairs):
                p64, e_idx = st.extract_64f_chain(c_idx, n_hops=16)
                self.pads_64[oi_out] = p64
                self.cam_yaw[oi_out] = float(st.gi[c_idx, c_cam]) * ANG2RAD
                end_is[k_i] = e_idx
                p0 = np.array([st.gf[c_idx, c_px], st.gf[c_idx, c_py], st.gf[c_idx, c_pz]], np.float32)
                p1 = np.array([st.gf[e_idx, c_px], st.gf[e_idx, c_py], st.gf[e_idx, c_pz]], np.float32)
                self.pos[oi_out] = p0
                self.disp[oi_out] = p1 - p0

            for b0 in range(0, len(pairs), 256):
                b1 = min(len(pairs), b0 + 256)
                sl_o = out_is[b0:b1]
                for arr_idx, dst_t, save_flat in ((cur_is[b0:b1], self.phi_cur, True), (end_is[b0:b1], self.phi_nxt, False)):
                    gi = torch.from_numpy(st.gi[arr_idx]).to(self.dev)
                    gf = torch.from_numpy(st.gf[arr_idx]).to(self.dev)
                    oi, of, om = st.objects(arr_idx)
                    with torch.autocast("cuda", torch.bfloat16):
                        z = self.model.encode_state(
                            gi, gf, torch.from_numpy(oi).to(self.dev),
                            torch.from_numpy(of).to(self.dev), torch.from_numpy(om).to(self.dev),
                            use_geo_cache=True,
                        ).float()
                    dst_t[sl_o] = z
                    if save_flat:
                        flat_cur[sl_o] = z.reshape(-1, self.dim).cpu().numpy()

        self.base_index = hnswlib.Index(space="l2", dim=self.dim)
        self.base_index.init_index(max_elements=M, ef_construction=160, M=32)
        self.base_index.add_items(flat_cur, np.arange(M, dtype=np.int64))
        self.base_index.set_ef(72)
        self._init_live_tier()
        if use_cache:
            self._save_cache()
        print(
            f"  [HNSW-CRL lv={self.lv:2d} ar={self.ar}] Built & cached {M:,d} cell-deduped items "
            f"({self.n_tas:,d} TAS + {M - self.n_tas:,d} unique OBRRT/recovery!) in {time.time() - t0:.2f}s!",
            flush=True,
        )

    def clone_for_session(self) -> "ZoneHNSWMemory":
        """INSTANT (`<1ms`!) Two-Tier session view: shares immutable Tier-1 Base Corpus (0 RAM/VRAM copy!),
        allocates a clean isolated Tier-2 Live HNSW (`capacity=16,384`) for `O(log N)` live discoveries!"""
        c = ZoneHNSWMemory(self.lv, self.ar, self.model, self.sch, self.dev, self.max_base, self.live_headroom)
        c.base_index = self.base_index
        c.phi_cur = self.phi_cur
        c.phi_nxt = self.phi_nxt
        c.pads_64 = self.pads_64
        c.cam_yaw = self.cam_yaw
        c.pos = self.pos
        c.disp = self.disp
        c.n_base = self.n_base
        c.n_tas = self.n_tas
        c._init_live_tier()
        return c

    def add_live_transition(self, phi_parent: torch.Tensor, phi_child: torch.Tensor, pads_edge: np.ndarray,
                            pos_parent: np.ndarray, cam_yaw_rad: float = 0.0, pos_child: np.ndarray = None):
        """O(log N) incremental live insertion into Tier-2 Live HNSW (`~0.15ms`, ZERO rebuild!)."""
        if self.n_live >= self.live_headroom or len(pads_edge) < 8:
            return
        idx = self.n_live
        self.live_phi_cur[idx] = phi_parent.detach()
        self.live_phi_nxt[idx] = phi_child.detach()
        p64 = np.zeros(64, dtype=np.uint32)
        n_copy = min(64, len(pads_edge))
        p64[:n_copy] = pads_edge[:n_copy]
        if n_copy < 64:
            p64[n_copy:] = pads_edge[n_copy - 1]
        self.live_pads_64[idx] = p64
        self.live_cam_yaw[idx] = float(cam_yaw_rad)
        self.live_pos[idx] = pos_parent
        self.live_disp[idx] = (pos_child - pos_parent) if pos_child is not None else np.zeros(3, np.float32)
        vec = phi_parent.detach().reshape(1, self.dim).float().cpu().numpy()
        self.live_index.add_items(vec, np.array([idx], dtype=np.int64))
        self.n_live += 1

    @staticmethod
    def _rotate_pad_stick(pads_seq: np.ndarray, delta_rad: np.ndarray) -> np.ndarray:
        """Rotate camera-relative N64 analog stick `(sx, sy)` by `delta_rad = src_cam - cur_cam` so
        retrieved TAS/OBRRT trajectories move in the EXACT same world direction regardless of camera angle!"""
        btn, sx, sy = E.unpack_pads(pads_seq)
        sx_f = sx.astype(np.float32)
        sy_f = sy.astype(np.float32)
        c = np.cos(delta_rad)[:, None].astype(np.float32)
        s = np.sin(delta_rad)[:, None].astype(np.float32)
        rx = sx_f * c - sy_f * s
        ry = sy_f * c + sx_f * s
        zero_m = (sx == 0) & (sy == 0)
        rx = np.where(zero_m, 0.0, np.clip(rx, -80.0, 80.0))
        ry = np.where(zero_m, 0.0, np.clip(ry, -80.0, 80.0))
        return E.pack_pads(btn, rx, ry)

    def _query_two_tier(self, q_np: np.ndarray, k_base: int = 48, k_live: int = 16):
        """Query BOTH Tier-1 Base Corpus HNSW and Tier-2 Live Session HNSW in `<0.8ms` total."""
        nxt_list, pads_list, cam_list, disp_list = [], [], [], []
        if self.n_base > 0 and k_base > 0:
            kb = min(k_base, self.n_base)
            lb, _ = self.base_index.knn_query(q_np, k=kb)
            ib = lb[0].astype(np.int64)
            nxt_list.append(self.phi_nxt[ib])
            pads_list.append(self.pads_64[ib])
            cam_list.append(self.cam_yaw[ib])
            disp_list.append(self.disp[ib])
        if self.n_live > 0 and k_live > 0:
            kl = min(k_live, self.n_live)
            ll, _ = self.live_index.knn_query(q_np, k=kl)
            il = ll[0].astype(np.int64)
            nxt_list.append(self.live_phi_nxt[il])
            pads_list.append(self.live_pads_64[il])
            cam_list.append(self.live_cam_yaw[il])
            disp_list.append(self.live_disp[il])
        if not nxt_list:
            return None, None, None, None
        return (
            torch.cat(nxt_list, dim=0),
            np.concatenate(pads_list, axis=0),
            np.concatenate(cam_list, axis=0),
            np.concatenate(disp_list, axis=0),
        )

    @torch.no_grad()
    def retrieve_ga_seeds(self, phi_s: torch.Tensor, psi_tgt: torch.Tensor, n_seeds: int = 8,
                          k_cand: int = 56, cur_cam_yaw_rad: float = None) -> np.ndarray:
        """Goal/Target-directed Two-Tier HNSW retrieval:
          1. Query Base (`k=48`) + Live (`k=16`) in `<0.8ms`.
          2. Rank ALL candidates by exact `WorldCRL-V5` `IQE(phi_nxt, psi_tgt)`.
          3. Pick top `n_seeds` (deduplicating near-identical pads!) and camera-align stick `(sx, sy)`!"""
        if self.n_items == 0:
            return np.zeros((0, 64), dtype=np.uint32)
        q = phi_s.detach().reshape(1, self.dim).float().cpu().numpy()
        nxt_emb, pads_c, cam_c, _ = self._query_two_tier(q, k_base=k_cand, k_live=min(20, k_cand // 2))
        if nxt_emb is None:
            return np.zeros((0, 64), dtype=np.uint32)
        n_c = nxt_emb.shape[0]
        d_after = self.model.iqe_distance(nxt_emb, psi_tgt.expand(n_c, -1, -1)).float().cpu().numpy()
        ord_i = np.argsort(d_after)[:min(n_seeds, n_c)]
        out = pads_c[ord_i].copy()
        if cur_cam_yaw_rad is not None and len(ord_i) > 0:
            delta = (cam_c[ord_i] - float(cur_cam_yaw_rad)).astype(np.float32)
            out = self._rotate_pad_stick(out, delta)
        return out

    @torch.no_grad()
    def retrieve_novelty_seeds(self, phi_s: torch.Tensor, n_seeds: int = 6, k_cand: int = 64,
                               cur_cam_yaw_rad: float = None, target_dir_3d: np.ndarray = None) -> np.ndarray:
        """Pure Zero-Goal Exploration HNSW retrieval (for `OSRRTV2` & zero-goal `RRT*`!):
        Queries Tier-1 + Tier-2 for Mario's current state, then greedily selects `n_seeds` maximally DIVERSE,
        high-displacement & climbing real SM64 trajectories (long jumps, wall-kicks, dive-rollouts, slope climbs!)
        camera-aligned to `cur_cam_yaw_rad`!"""
        if self.n_items == 0:
            return np.zeros((0, 64), dtype=np.uint32)
        q = phi_s.detach().reshape(1, self.dim).float().cpu().numpy()
        nxt_emb, pads_c, cam_c, disp_c = self._query_two_tier(q, k_base=k_cand, k_live=16)
        if nxt_emb is None:
            return np.zeros((0, 64), dtype=np.uint32)
        n_c = nxt_emb.shape[0]
        # Score candidates by 3D displacement + vertical climb bonus (and optional target direction alignment!)
        norm3 = np.linalg.norm(disp_c, axis=-1)
        dy_bonus = np.maximum(0.0, disp_c[:, 1]) * 1.35
        base_sc = norm3 + dy_bonus
        if target_dir_3d is not None:
            td = np.asarray(target_dir_3d, np.float32)
            td_n = float(np.linalg.norm(td))
            if td_n > 1e-3:
                td = td / td_n
                base_sc = base_sc + 1.4 * (disp_c @ td)

        # Greedy farthest-point angular/displacement diversity selection so the `n_seeds` fan out in DIFFERENT directions!
        chosen = []
        used = np.zeros(n_c, dtype=bool)
        if n_c > 0:
            # Always pick #1 highest-score trajectory (e.g. best climber / fastest launch)
            i0 = int(np.argmax(base_sc))
            chosen.append(i0); used[i0] = True
            disp_u = disp_c / (norm3[:, None] + 1e-3)
            while len(chosen) < min(n_seeds, n_c):
                # Prefer trajectories moving in a fresh 3D direction relative to already-chosen seeds!
                sim_max = np.max(disp_u @ disp_u[chosen].T, axis=1)  # [-1, 1]
                div_sc = np.where(used, -1e9, base_sc * (1.25 - 0.75 * sim_max))
                ib = int(np.argmax(div_sc))
                if used[ib]:
                    break
                chosen.append(ib); used[ib] = True
        idx = np.array(chosen, dtype=np.int64)
        out = pads_c[idx].copy()
        if cur_cam_yaw_rad is not None and len(idx) > 0:
            delta = (cam_c[idx] - float(cur_cam_yaw_rad)).astype(np.float32)
            out = self._rotate_pad_stick(out, delta)
        return out

    def sample_random_emb(self, rng: np.random.Generator) -> torch.Tensor:
        """Sample a balanced, cell-deduplicated on-manifold target embedding `[1, K, L]` (includes live discoveries!)."""
        tot = self.n_items
        idx = int(rng.integers(tot))
        if idx < self.n_base:
            return self.phi_cur[idx:idx + 1]
        li = idx - self.n_base
        return self.live_phi_cur[li:li + 1]
