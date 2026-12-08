#!/usr/bin/env python3
"""Live data server for the Venturi (Atlas-Directive Search) visualizer in sm64-viewer.

Usage:
    python3 venturi_viz_server.py [port]

Default port: 8095
Serves:
  GET /api/venturi/runs
      Lists all venturi runs in venturi/runs/ (newest first) with live status,
      cells_count, max_stars, max_keys, best_frames, has_summary, etc.
  GET /api/engine/atlases
      Lists available atlas JSON files in engine/atlases/.
  GET /api/venturi/atlas?run=R[&atlas=A]
      Full Atlas tree JSON enriched with per-node live stats (cells, visits, succ,
      best_frames, centroid, bounds, levels), global config, per-stage tracking summary,
      and run telemetry.
  GET /api/venturi/run_data?run=R[&level=L&area=A&max_cells=12000]
      Decoded cells for the given level/area (decoded x,y,z from Stage/Lens/Root
      pack_pos with 10-bit signed fields + grid_log2/y_grid_log2), best-progress
      lineage path, run milestones, zone summary, and operator/directive summary.
  GET /api/venturi/health
      Simple health check.

Everything checks file (mtime_ns, size) on request so live running searches update
immediately with zero stale caching.
"""

import gzip
import json
import math
import os
import struct
import sys
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VENTURI_DIR = os.path.dirname(SCRIPT_DIR)
REPO_ROOT = os.path.dirname(VENTURI_DIR)
RUNS_DIR = os.path.abspath(os.environ.get("VENTURI_RUNS_DIR") or os.path.join(REPO_ROOT, "runs"))
ATLASES_DIR = os.path.abspath(os.environ.get("VENTURI_ATLASES_DIR") or os.path.join(VENTURI_DIR, "atlases"))

LIVE_THRESHOLD_S = 45.0

# Known SM64 landmark coordinates for Quest / Boss / Collectible facets when
# a run hasn't visited them yet (or to provide reference anchors).
KNOWN_LANDMARKS = {
    "BoBChompPost": {"pos": [1460, 768, 1280], "radius": 450, "note": "Chain Chomp Post (BoB)"},
    "BoBKingBobomb": {"pos": [1995, 4296, -4600], "radius": 700, "note": "King Bob-omb Summit (BoB)"},
    "WFEarlyWhomp": {"pos": [180, 3840, 290], "radius": 700, "note": "Whomp King Tower Top (WF)"},
    "WFKey1Whomp": {"pos": [180, 3840, 290], "radius": 700, "note": "Whomp King Tower Top (WF)"},
    "CCMTuxie": {"pos": [3500, -4550, 4450], "radius": 550, "note": "Mother Penguin / Li'l Penguin (CCM)"},
    "CCMPenguinTalk": {"pos": [-6325, 5888, -6950], "radius": 450, "note": "Racing Penguin Start (CCM Slide)"},
    "CCMPenguinWin": {"pos": [-5600, -5836, 6100], "radius": 600, "note": "Penguin Race Finish (CCM Slide)"},
    "BasementToad": {"pos": [-1980, -1074, 1500], "radius": 420, "note": "Basement Toad Star (Castle A3)"},
    "MipsState": {"pos": [-1500, -1074, 1400], "radius": 480, "note": "MIPS the Rabbit (Castle A3)"},
    "LLLBigBully": {"pos": [100, 307, -4500], "radius": 650, "note": "Big Bully Platform (LLL)"},
    "LLLBullies": {"pos": [-3500, 307, 1500], "radius": 650, "note": "Three Bullies Platform (LLL)"},
    "SSLKlepto": {"pos": [-2000, 600, -2500], "radius": 650, "note": "Klepto the Condor (SSL)"},
    "SSLPillars": {"pos": [1900, 1100, 1200], "radius": 600, "note": "Four Pillars around Pyramid (SSL)"},
    "DDDPurpleSwitch": {"pos": [3400, 150, -3400], "radius": 450, "note": "DDD Sub Dock / Switch (DDD A2)"},
    "BitSPurpleSwitch": {"pos": [450, 3050, -2200], "radius": 450, "note": "BitS Purple Switch (BitS)"},
    "Bowser1Fight": {"pos": [0, 307, 0], "radius": 900, "note": "Bowser 1 Arena (L30)"},
    "Bowser2Fight": {"pos": [0, 1229, 0], "radius": 900, "note": "Bowser 2 Arena (L33)"},
    "Bowser3Fight": {"pos": [0, 307, 0], "radius": 1000, "note": "Bowser 3 Arena (L34)"},
    "Bowser1Key": {"pos": [0, 450, 0], "radius": 400, "note": "Bowser 1 Key"},
    "Bowser2Key": {"pos": [0, 1380, 0], "radius": 400, "note": "Bowser 2 Key"},
    "Bowser3GrandStar": {"pos": [0, 500, 0], "radius": 500, "note": "Bowser 3 Grand Star"},
}


def sign10(n: int) -> int:
    n &= 0x3FF
    return n - 1024 if (n & 0x200) else n


def unpack_pos(packed: int, xz_log2: int, y_log2: int = None):
    if y_log2 is None:
        y_log2 = xz_log2
    qx = sign10(packed >> 20)
    qy = sign10(packed >> 10)
    qz = sign10(packed)
    sx = 1 << xz_log2
    sy = 1 << y_log2
    return (
        qx * sx + sx * 0.5,
        qy * sy + sy * 0.5,
        qz * sx + sx * 0.5,
    )


def safe_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def file_stamp(path: str):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def safe_run_dir(run_name: str):
    if not run_name:
        return None
    base = os.path.basename(run_name)
    if base != run_name or base in (".", ".."):
        return None
    path = os.path.join(RUNS_DIR, base)
    if not os.path.isdir(path):
        return None
    return path


def get_run_version(run_name: str, parsed=None) -> str:
    """Resolve 'us' or 'jp' for an venturi run from stats.json, game_version, or schema.json."""
    if parsed is not None:
        st = getattr(parsed, "stats", None)
        if isinstance(st, dict) and st.get("version"):
            v = str(st["version"]).strip().lower()
            if v in ("us", "jp"):
                return v
    run_dir = safe_run_dir(run_name) if run_name else None
    if run_dir:
        st = safe_json(os.path.join(run_dir, "stats.json"))
        if isinstance(st, dict) and st.get("version"):
            v = str(st["version"]).strip().lower()
            if v in ("us", "jp"):
                return v
        gv_p = os.path.join(run_dir, "game_version")
        try:
            with open(gv_p, "r", encoding="utf-8") as f:
                v = f.read().strip().lower()
            if v in ("us", "jp"):
                return v
        except OSError:
            pass
        sc = safe_json(os.path.join(run_dir, "schema.json"))
        if isinstance(sc, dict):
            v = sc.get("version") or (sc.get("params") or {}).get("version")
            if isinstance(v, str) and v.strip().lower() in ("us", "jp"):
                return v.strip().lower()
    return "us"


def build_m64_header(n_frames: int, version: str = "us") -> bytes:
    """Build a 0x400-byte Mupen64 .m64 header matching engine/src/archive.rs::write_m64_pads."""
    hdr = bytearray(0x400)
    hdr[0:4] = b"M64\x1a"
    struct.pack_into("<I", hdr, 4, 3)  # version 3
    struct.pack_into("<I", hdr, 0x0C, n_frames)  # VIs
    hdr[0x15] = 1  # 1 controller
    struct.pack_into("<I", hdr, 0x18, n_frames)  # input samples
    hdr[0x1C] = 2  # start from power-on
    struct.pack_into("<I", hdr, 0x20, 1)  # controller 1 present
    rom_name = b"SUPER MARIO 64"
    hdr[0xC4 : 0xC4 + len(rom_name)] = rom_name
    if str(version).strip().lower() == "jp":
        crc, country = 0x4EAA3D0E, 0x004A  # 'J'
    else:
        crc, country = 0x635A2BFF, 0x0045  # 'E'
    struct.pack_into("<I", hdr, 0xE4, crc)
    struct.pack_into("<H", hdr, 0xE8, country)
    return bytes(hdr)


def read_cells_meta_count(run_dir: str):
    p = os.path.join(run_dir, "cells.meta")
    try:
        with open(p, "rb") as f:
            hdr = f.read(24)
        if len(hdr) >= 16 and hdr[:4] == b"OSSM":
            return int.from_bytes(hdr[8:16], "little")
    except OSError:
        pass
    return None


def parse_objectives(run_dir: str):
    objs = safe_json(os.path.join(run_dir, "objectives.json"))
    if not isinstance(objs, list):
        return [], {}
    by_id = {}
    for o in objs:
        oid = o.get("id")
        if oid is not None:
            by_id[oid] = o
    return objs, by_id


def build_depth_and_stage_maps(objs, by_id):
    parent_of = {}
    for o in objs:
        oid = o["id"]
        for cid in o.get("children") or []:
            parent_of[cid] = oid

    depth_of = {}
    stage_of = {}

    def get_depth(oid):
        if oid in depth_of:
            return depth_of[oid]
        p = parent_of.get(oid)
        d = 0 if p is None else get_depth(p) + 1
        depth_of[oid] = d
        return d

    def get_stage(oid):
        if oid in stage_of:
            return stage_of[oid]
        cur = oid
        seen = set()
        res = None
        while cur is not None and cur not in seen:
            seen.add(cur)
            o = by_id.get(cur)
            if o and o.get("kind") == "Stage":
                res = cur
                break
            cur = parent_of.get(cur)
        stage_of[oid] = res
        return res

    for o in objs:
        get_depth(o["id"])
        get_stage(o["id"])
    return parent_of, depth_of, stage_of


# LRU cache for parsed runs, keyed by run_name -> (stamp, ParsedRun)
_run_cache = OrderedDict()
_run_cache_lock = threading.Lock()
MAX_CACHED_RUNS = 4

# Per-run single-flight locks so concurrent requests never double-parse cells.jsonl
_run_build_locks = {}
_run_build_locks_guard = threading.Lock()


def _get_run_lock(run_name: str) -> threading.Lock:
    with _run_build_locks_guard:
        lk = _run_build_locks.get(run_name)
        if lk is None:
            lk = threading.Lock()
            _run_build_locks[run_name] = lk
        return lk


# LRU cache for pre-serialized JSON / gzipped response bodies:
# cache_key -> (etag, raw_bytes, gz_bytes_or_None)
_resp_cache = OrderedDict()
_resp_cache_lock = threading.Lock()
MAX_CACHED_RESPS = 48

# Cache for list_atlases() keyed by tuple of (filename, mtime_ns, size)
_atlases_cache = {"stamp": None, "data": []}
_atlases_cache_lock = threading.Lock()

# LRU cache for indexed tree.bin files, keyed by run_name -> (stamp, TreeBinIndex)
_tree_cache = OrderedDict()
_tree_cache_lock = threading.Lock()
MAX_CACHED_TREES = 4

# Lightweight metadata cache for /api/venturi/runs, keyed by run_name -> (stamp, meta_dict)
_run_meta_cache = {}
_run_meta_lock = threading.Lock()


def read_cell_raw_key(run_dir: str, cell_id: int):
    """O(1) lookup of a single cell's raw_key via cells.meta byte offset (with scan fallback)."""
    cells_p = os.path.join(run_dir, "cells.jsonl")
    meta_p = os.path.join(run_dir, "cells.meta")
    try:
        if os.path.isfile(meta_p):
            with open(meta_p, "rb") as mf:
                hdr = mf.read(24)
                if len(hdr) == 24 and hdr[:4] == b"OSSM":
                    n = struct.unpack_from("<Q", hdr, 8)[0]
                    if 0 <= cell_id < n:
                        mf.seek(24 + cell_id * 8)
                        off_b = mf.read(8)
                        if len(off_b) == 8:
                            off = struct.unpack("<Q", off_b)[0]
                            with open(cells_p, "rb") as cf:
                                cf.seek(off)
                                line = cf.readline()
                            raw = json.loads(line)
                            if raw.get("id", cell_id) == cell_id:
                                return raw.get("key") or []
    except (OSError, ValueError):
        pass
    # Fallback scan if cells.meta missing/stale
    try:
        with open(cells_p, "r", encoding="utf-8", errors="replace") as cf:
            for idx, line in enumerate(cf):
                if not line or line[0] != "{":
                    continue
                if idx == cell_id or f'"id":{cell_id},' in line or f'"id":{cell_id}}}' in line:
                    raw = json.loads(line)
                    if raw.get("id", idx) == cell_id:
                        return raw.get("key") or []
    except (OSError, ValueError):
        pass
    return []


class TreeBinIndex:
    """Fast indexed reader for venturi tree.bin: u32 count, then per record (i32 parent, u32 n, 4*n bytes)."""

    def __init__(self, path: str):
        with open(path, "rb") as f:
            data = f.read()
        if len(data) < 4:
            raise ValueError("tree.bin too short")
        count = struct.unpack_from("<I", data, 0)[0]
        parents = [0] * count
        offsets = [0] * count
        lengths = [0] * count
        pos = 4
        nbytes = len(data)
        for i in range(count):
            if pos + 8 > nbytes:
                count = i
                break
            p, n = struct.unpack_from("<iI", data, pos)
            parents[i] = p
            offsets[i] = pos + 8
            lengths[i] = n
            pos += 8 + 4 * n
        self.data = data
        self.count = count
        self.parents = parents
        self.offsets = offsets
        self.lengths = lengths

    def build_replay(self, node_id: int) -> bytes:
        if node_id < 0 or node_id >= self.count:
            raise IndexError(f"node {node_id} out of range (0..{self.count})")
        chain = []
        r = node_id
        seen = set()
        while r >= 0 and r < self.count and r not in seen:
            seen.add(r)
            chain.append(r)
            r = self.parents[r]
        chain.reverse()
        out = bytearray()
        mv = memoryview(self.data)
        for r in chain:
            n = self.lengths[r]
            if n > 0:
                at = self.offsets[r]
                out += mv[at : at + 4 * n]
        return bytes(out)


def get_tree_bin(run_name: str):
    run_dir = safe_run_dir(run_name)
    if not run_dir:
        return None
    tree_p = os.path.join(run_dir, "tree.bin")
    stamp = file_stamp(tree_p)
    if stamp is None:
        return None
    with _tree_cache_lock:
        hit = _tree_cache.get(run_name)
        if hit and hit[0] == stamp:
            _tree_cache.move_to_end(run_name)
            return hit[1]
    idx = TreeBinIndex(tree_p)
    with _tree_cache_lock:
        _tree_cache[run_name] = (stamp, idx)
        _tree_cache.move_to_end(run_name)
        while len(_tree_cache) > MAX_CACHED_TREES:
            _tree_cache.popitem(last=False)
    return idx


class ParsedRun:
    """Complete decoded state of a single venturi run, automatically invalidated when files change."""

    def __init__(self, run_name: str, run_dir: str):
        self.run_name = run_name
        self.run_dir = run_dir
        self.objs, self.by_id = parse_objectives(run_dir)
        self.parent_of, self.depth_of, self.stage_of = build_depth_and_stage_maps(self.objs, self.by_id)
        self.summary = safe_json(os.path.join(run_dir, "summary.json"))
        self.stats = safe_json(os.path.join(run_dir, "stats.json"))
        self.schema = safe_json(os.path.join(run_dir, "schema.json"))

        # Precompute position field metadata per objective id
        pos_meta = {}  # (oid, field_idx) -> (xz_log2, y_log2)
        busy_ids = set()
        modal_ids = set()
        stage_ids = set()
        lens_ids = set()
        side_ids = set()
        prio_facet_ids = set()
        root_grid = 10
        if 0 in self.by_id:
            root_grid = int((self.by_id[0].get("params") or {}).get("grid_log2", 10))
        for o in self.objs:
            oid = o["id"]
            kind = o.get("kind", "")
            params = o.get("params") or {}
            fields = o.get("fields") or []
            if kind == "Busy":
                busy_ids.add(oid)
            if kind in ("Busy", "DialogOption", "SaveMenuOption", "ActSelectOption"):
                modal_ids.add(oid)
            if kind == "Stage":
                stage_ids.add(oid)
            if kind == "Lens":
                lens_ids.add(oid)
            if kind == "Side":
                side_ids.add(oid)
            if kind not in ("Root", "Stage", "Busy"):
                prio_facet_ids.add(oid)
            gl = params.get("grid_log2")
            ygl = params.get("y_grid_log2")
            for fidx, fname in enumerate(fields):
                if fname == "pos" or fname.endswith("_pos") or fname.endswith("pos"):
                    fgl = params.get(f"{fname}_grid_log2", gl)
                    if fgl is None:
                        fgl = root_grid if oid == 0 else None
                    if fgl is not None:
                        pos_meta[(oid, fidx)] = (int(fgl), int(ygl) if (ygl is not None and fname == "pos") else int(fgl))

        # Per-node stats accumulators
        def new_replay_slots():
            return {
                "best_cell": None,
                "enter_cell": None,
                "leave_cell": None,
                "side0_cell": None,
                "side1_cell": None,
                "cross_0_to_1_cell": None,
                "cross_1_to_0_cell": None,
                "payoff_cell": None,
            }

        stage_rank = {}
        _rank_counter = 0
        for o in self.objs:
            if o.get("kind") == "Stage":
                _rank_counter += 1
                stage_rank[o["id"]] = _rank_counter

        node_stats = {}
        archive_acc = {}
        best_acc = {}
        for o in self.objs:
            oid = o["id"]
            node_stats[oid] = {
                "cells": 0,
                "visits": 0.0,
                "succ": 0.0,
                "best_frames": None,
                "sum_x": 0.0,
                "sum_y": 0.0,
                "sum_z": 0.0,
                "pos_n": 0,
                "min_x": math.inf,
                "min_y": math.inf,
                "min_z": math.inf,
                "max_x": -math.inf,
                "max_y": -math.inf,
                "max_z": -math.inf,
                "levels": {},
            }
            archive_acc[oid] = new_replay_slots()
            best_acc[oid] = new_replay_slots()

        zones_info = {}  # zone -> summary dict
        cells_by_zone = {}  # zone -> list of compact decoded cell dicts (NO raw_key)
        # Compact tuples for lineage & replay lookup:
        # cid -> (id, node, parent, frames, x, y, z, stars, keys, red_coins, zone)
        all_cells_by_id = {}
        # Bitmask per cell for fast O(1) parent enter/leave transitions
        cell_member_mask = {}
        cell_payoff_mask = {}
        cell_side_vals = {}
        milestones = []
        seen_stars = set()
        seen_keys = set()
        seen_stages = set()

        max_stars = 0
        max_keys = 0
        best_progress_frames = 0
        best_progress_cid = None
        # Matches Archive::best_progress_cell: (endgame, keys, stars, ddd_sub, stage_rank, -frames)
        best_progress_tuple = (-1, -1, -1, -1, -1, -math.inf)
        total_cells = 0

        def make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best_run=None):
            ref = {
                "id": cid,
                "node": node_id,
                "frames": frames,
                "stars": stars_val,
                "keys": keys_val,
                "zone": zone,
            }
            if on_best_run is not None:
                ref["on_best_run"] = bool(on_best_run)
            return ref

        loads = json.loads
        depth_get = self.depth_of.get
        pm_get = pos_meta.get
        ns_get = node_stats.get

        cells_path = os.path.join(run_dir, "cells.jsonl")
        if os.path.isfile(cells_path):
            try:
                with open(cells_path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if not line or line[0] != "{":
                            line = line.strip()
                            if not line:
                                continue
                        try:
                            raw = loads(line)
                        except ValueError:
                            continue
                        total_cells += 1
                        cid = raw.get("id", total_cells - 1)
                        node_id = int(raw.get("node", cid))
                        parent = raw.get("parent", -1)
                        frames = int(raw.get("frames", 0))
                        visits = float(raw.get("visits", 0.0))
                        succ = float(raw.get("succ", 0.0))
                        prob = float(raw.get("p", 0.0))
                        key = raw.get("key") or ()

                        zone = 0
                        keys_val = 0
                        stars_val = 0
                        red_coins = 0
                        holding = False
                        ddd_sub = False
                        health = None
                        coins = None
                        busy = False
                        is_prio_facet = False

                        best_pos_grid = 999
                        best_pos_val = None
                        best_pos_ygrid = 999

                        facet_mask = 0
                        member_mask = 0
                        payoff_mask = 0
                        svals = None
                        stage_id = None
                        deepest_id = 0
                        deepest_depth = -1

                        for entry in key:
                            if len(entry) < 3:
                                continue
                            oid, fidx, val = entry[0], entry[1], entry[2]
                            bit = 1 << oid
                            facet_mask |= bit
                            if oid == 0:
                                member_mask |= bit
                                if fidx == 0:
                                    zone = int(val)
                                elif fidx == 1:
                                    keys_val = int(val)
                                elif fidx == 2:
                                    stars_val = int(val)
                                elif fidx == 4:
                                    if val > red_coins:
                                        red_coins = int(val)
                                elif fidx == 5:
                                    holding = bool(val)
                                elif fidx == 6:
                                    ddd_sub = bool(val)
                            else:
                                if oid in lens_ids:
                                    if fidx == 0:
                                        member_mask |= bit
                                    elif fidx == 4 and val:
                                        payoff_mask |= bit
                                else:
                                    member_mask |= bit
                                if oid in side_ids and fidx == 0:
                                    if svals is None:
                                        svals = {}
                                    svals[oid] = int(val)
                                if oid in prio_facet_ids:
                                    is_prio_facet = True
                                if oid in busy_ids and fidx == 0 and val != 0:
                                    busy = True
                                elif oid in modal_ids:
                                    busy = True
                                elif oid in stage_ids:
                                    stage_id = oid
                                    if fidx == 3:
                                        health = int(val)
                                    elif fidx == 4:
                                        if val > red_coins:
                                            red_coins = int(val)
                                    elif fidx == 5:
                                        coins = int(val)

                            pm = pm_get((oid, fidx))
                            if pm is not None:
                                gl, ygl = pm
                                if gl < best_pos_grid:
                                    best_pos_grid = gl
                                    best_pos_ygrid = ygl
                                    best_pos_val = int(val)

                            d = depth_get(oid, 0)
                            if d > deepest_depth or (d == deepest_depth and oid > deepest_id):
                                deepest_depth = d
                                deepest_id = oid

                        if best_pos_val is not None:
                            x, y, z = unpack_pos(best_pos_val, best_pos_grid, best_pos_ygrid)
                            grid_u = 1 << best_pos_grid
                        else:
                            x, y, z = 0.0, 0.0, 0.0
                            grid_u = 1 << root_grid

                        if stars_val > max_stars:
                            max_stars = stars_val
                        if keys_val > max_keys:
                            max_keys = keys_val

                        lv = zone >> 8
                        endgame = 2 if lv == 34 else (1 if lv == 21 else 0)
                        ddd_i = 1 if ddd_sub else 0
                        rank_i = stage_rank.get(stage_id, 0) if stage_id is not None else 0
                        prog_t = (endgame, keys_val, stars_val, ddd_i, rank_i, -frames)
                        if prog_t > best_progress_tuple:
                            best_progress_tuple = prog_t
                            best_progress_frames = frames
                            best_progress_cid = cid

                        # Milestones tracking
                        if stars_val > 0 and stars_val not in seen_stars:
                            seen_stars.add(stars_val)
                            milestones.append({
                                "type": "star",
                                "label": f"★ {stars_val} Star{'s' if stars_val != 1 else ''}",
                                "value": stars_val,
                                "frames": frames,
                                "zone": zone,
                                "level": zone >> 8,
                                "area": zone & 0xFF,
                                "cell_id": cid,
                            })
                        if keys_val > 0 and keys_val not in seen_keys:
                            seen_keys.add(keys_val)
                            milestones.append({
                                "type": "key",
                                "label": f"🔑 Key {keys_val}",
                                "value": keys_val,
                                "frames": frames,
                                "zone": zone,
                                "level": zone >> 8,
                                "area": zone & 0xFF,
                                "cell_id": cid,
                            })
                        if stage_id is not None and stage_id not in seen_stages:
                            seen_stages.add(stage_id)
                            so = self.by_id.get(stage_id) or {}
                            milestones.append({
                                "type": "stage",
                                "label": so.get("name", f"Stage {stage_id}"),
                                "stage_id": stage_id,
                                "frames": frames,
                                "zone": zone,
                                "level": zone >> 8,
                                "area": zone & 0xFF,
                                "cell_id": cid,
                            })

                        # Accumulate per-node stats by iterating set bits of facet_mask
                        fm = facet_mask
                        has_pos = best_pos_val is not None
                        while fm:
                            lsb = fm & -fm
                            oid = lsb.bit_length() - 1
                            fm ^= lsb
                            ns = ns_get(oid)
                            if ns is None:
                                continue
                            ns["cells"] += 1
                            ns["visits"] += visits
                            ns["succ"] += succ
                            bf = ns["best_frames"]
                            if bf is None or frames < bf:
                                ns["best_frames"] = frames
                            if has_pos:
                                ns["sum_x"] += x
                                ns["sum_y"] += y
                                ns["sum_z"] += z
                                ns["pos_n"] += 1
                                if x < ns["min_x"]:
                                    ns["min_x"] = x
                                if y < ns["min_y"]:
                                    ns["min_y"] = y
                                if z < ns["min_z"]:
                                    ns["min_z"] = z
                                if x > ns["max_x"]:
                                    ns["max_x"] = x
                                if y > ns["max_y"]:
                                    ns["max_y"] = y
                                if z > ns["max_z"]:
                                    ns["max_z"] = z
                            lv = ns["levels"]
                            lv[zone] = lv.get(zone, 0) + 1

                        # Zone summary
                        zi = zones_info.get(zone)
                        if zi is None:
                            zi = {
                                "zone": zone,
                                "level": zone >> 8,
                                "area": zone & 0xFF,
                                "cells": 0,
                                "max_stars": 0,
                                "max_keys": 0,
                                "max_red_coins": 0,
                                "best_frames": frames,
                                "stage_ids": set(),
                            }
                            zones_info[zone] = zi
                        zi["cells"] += 1
                        if stars_val > zi["max_stars"]:
                            zi["max_stars"] = stars_val
                        if keys_val > zi["max_keys"]:
                            zi["max_keys"] = keys_val
                        if red_coins > zi["max_red_coins"]:
                            zi["max_red_coins"] = red_coins
                        if frames < zi["best_frames"]:
                            zi["best_frames"] = frames
                        if stage_id is not None:
                            zi["stage_ids"].add(stage_id)

                        rx = round(x, 1)
                        ry = round(y, 1)
                        rz = round(z, 1)
                        # Compact cell dict (raw_key fetched lazily via /api/venturi/cell!)
                        cell_rec = {
                            "id": cid,
                            "node": node_id,
                            "parent": parent,
                            "frames": frames,
                            "x": rx,
                            "y": ry,
                            "z": rz,
                            "grid": grid_u,
                            "stars": stars_val,
                            "keys": keys_val,
                            "busy": busy,
                            "red_coins": red_coins,
                            "holding": holding,
                            "ddd_sub": ddd_sub,
                            "health": health,
                            "coins": coins,
                            "visits": round(visits, 2),
                            "succ": round(succ, 2),
                            "p": round(prob, 4),
                            "stage_id": stage_id,
                            "deepest_id": deepest_id,
                            "zone": zone,
                            "_prio": is_prio_facet or red_coins > 0,
                        }
                        zb = cells_by_zone.get(zone)
                        if zb is None:
                            cells_by_zone[zone] = [cell_rec]
                        else:
                            zb.append(cell_rec)
                        all_cells_by_id[cid] = (cid, node_id, parent, frames, rx, ry, rz, stars_val, keys_val, red_coins, zone)
                        cell_member_mask[cid] = member_mask
                        if payoff_mask:
                            cell_payoff_mask[cid] = payoff_mask
                        if svals is not None:
                            cell_side_vals[cid] = svals
            except OSError:
                pass

        # Walk best_progress_cid -> parent -> ... to obtain the current best-run lineage
        best_run_chain = []
        if best_progress_cid is not None:
            cur_id = best_progress_cid
            seen_best = set()
            while cur_id is not None and cur_id >= 0 and cur_id not in seen_best:
                tup = all_cells_by_id.get(cur_id)
                if tup is None:
                    break
                seen_best.add(cur_id)
                best_run_chain.append(cur_id)
                pid = tup[2]
                cur_id = pid if (pid is not None and pid >= 0) else None
            best_run_chain.reverse()
        best_run_ids = set(best_run_chain)
        self.best_progress_cid = best_progress_cid
        self.best_run_ids = best_run_ids

        def record_cell_replays(acc, cid, tup, on_best):
            _, node_id, pid, frames, _, _, _, stars_val, keys_val, _, zone = tup
            mm = cell_member_mask[cid]
            pmm = cell_member_mask.get(pid, 0) if (pid is not None and pid >= 0) else 0
            acc_get = acc.get

            # best_cell for active facets
            m = mm
            while m:
                lsb = m & -m
                oid = lsb.bit_length() - 1
                m ^= lsb
                ra = acc_get(oid)
                if ra is not None:
                    cur = ra["best_cell"]
                    if cur is None or frames < cur["frames"]:
                        ra["best_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)

            # entered facets: in child but not parent
            entered = mm & ~pmm
            while entered:
                lsb = entered & -entered
                oid = lsb.bit_length() - 1
                entered ^= lsb
                ra = acc_get(oid)
                if ra is not None:
                    cur = ra["enter_cell"]
                    if cur is None or frames < cur["frames"]:
                        ra["enter_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)

            # left facets: in parent but not child
            if pmm:
                left = pmm & ~mm
                while left:
                    lsb = left & -left
                    oid = lsb.bit_length() - 1
                    left ^= lsb
                    ra = acc_get(oid)
                    if ra is not None:
                        cur = ra["leave_cell"]
                        if cur is None or frames < cur["frames"]:
                            ra["leave_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)

            # Lens speed payoff hits
            pmask = cell_payoff_mask.get(cid, 0)
            while pmask:
                lsb = pmask & -pmask
                oid = lsb.bit_length() - 1
                pmask ^= lsb
                ra = acc_get(oid)
                if ra is not None:
                    cur = ra["payoff_cell"]
                    if cur is None or frames < cur["frames"]:
                        ra["payoff_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)

            # Side plane states & crossings (0 <-> 1)
            svals = cell_side_vals.get(cid)
            if svals:
                psvals = cell_side_vals.get(pid) if (pid is not None and pid >= 0) else None
                for oid, sval in svals.items():
                    ra = acc_get(oid)
                    if ra is None:
                        continue
                    if sval == 0:
                        cur = ra["side0_cell"]
                        if cur is None or frames < cur["frames"]:
                            ra["side0_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)
                        if psvals is not None and psvals.get(oid) == 1:
                            cur = ra["cross_1_to_0_cell"]
                            if cur is None or frames < cur["frames"]:
                                ra["cross_1_to_0_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)
                    elif sval == 1:
                        cur = ra["side1_cell"]
                        if cur is None or frames < cur["frames"]:
                            ra["side1_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)
                        if psvals is not None and psvals.get(oid) == 0:
                            cur = ra["cross_0_to_1_cell"]
                            if cur is None or frames < cur["frames"]:
                                ra["cross_0_to_1_cell"] = make_ref(cid, node_id, frames, stars_val, keys_val, zone, on_best)

        # Pass 1: full archive replays (fallback when a facet is not visited on best run)
        for cid, tup in all_cells_by_id.items():
            record_cell_replays(archive_acc, cid, tup, False)

        # Pass 2: current best-run lineage replays (preferred whenever visited on best run)
        for cid in best_run_chain:
            tup = all_cells_by_id.get(cid)
            if tup is not None:
                record_cell_replays(best_acc, cid, tup, True)

        replay_keys = (
            "best_cell",
            "enter_cell",
            "leave_cell",
            "side0_cell",
            "side1_cell",
            "cross_0_to_1_cell",
            "cross_1_to_0_cell",
            "payoff_cell",
        )
        replay_acc = {}
        for oid in archive_acc:
            ba = best_acc[oid]
            aa = archive_acc[oid]
            visited_on_best = any(ba[k] is not None for k in replay_keys)
            chosen = dict(ba if visited_on_best else aa)
            if chosen["enter_cell"] is None and chosen["best_cell"] is not None:
                chosen["enter_cell"] = chosen["best_cell"]
            chosen["on_best_run"] = visited_on_best
            replay_acc[oid] = chosen

        self.facet_replays = replay_acc

        # Finalize node_stats
        self.node_stats = {}
        for oid, ns in node_stats.items():
            pos_n = ns["pos_n"]
            centroid = (
                [round(ns["sum_x"] / pos_n, 1), round(ns["sum_y"] / pos_n, 1), round(ns["sum_z"] / pos_n, 1)]
                if pos_n > 0
                else None
            )
            bounds = (
                [
                    round(ns["min_x"], 1),
                    round(ns["min_y"], 1),
                    round(ns["min_z"], 1),
                    round(ns["max_x"], 1),
                    round(ns["max_y"], 1),
                    round(ns["max_z"], 1),
                ]
                if pos_n > 0
                else None
            )
            ra = replay_acc.get(oid) or {}
            replays_clean = {k: v for k, v in ra.items() if v is not None}
            self.node_stats[oid] = {
                "cells": ns["cells"],
                "visits": round(ns["visits"], 2),
                "succ": round(ns["succ"], 2),
                "best_frames": ns["best_frames"],
                "centroid": centroid,
                "bounds": bounds,
                "levels": {str(k): v for k, v in sorted(ns["levels"].items(), key=lambda kv: -kv[1])},
                "replays": replays_clean,
            }

        self.zones = []
        for z in sorted(zones_info.values(), key=lambda d: (-d["cells"], d["best_frames"])):
            self.zones.append({
                "zone": z["zone"],
                "level": z["level"],
                "area": z["area"],
                "cells": z["cells"],
                "max_stars": z["max_stars"],
                "max_keys": z["max_keys"],
                "max_red_coins": z["max_red_coins"],
                "best_frames": z["best_frames"],
                "stage_ids": sorted(z["stage_ids"]),
            })

        self.cells_by_zone = cells_by_zone
        self.all_cells_by_id = all_cells_by_id
        self.milestones = sorted(milestones, key=lambda m: (m["frames"], m["type"]))
        self.total_cells = total_cells
        self.max_stars = max_stars
        self.max_keys = max_keys
        self.best_frames = best_progress_frames


def get_parsed_run(run_name: str):
    run_dir = safe_run_dir(run_name)
    if not run_dir:
        return None
    cells_p = os.path.join(run_dir, "cells.jsonl")
    obj_p = os.path.join(run_dir, "objectives.json")
    stats_p = os.path.join(run_dir, "stats.json")
    stamp = (file_stamp(cells_p), file_stamp(obj_p), file_stamp(stats_p))
    with _run_cache_lock:
        hit = _run_cache.get(run_name)
        if hit and hit[0] == stamp:
            _run_cache.move_to_end(run_name)
            return hit[1]
    # Single-flight lock per run so concurrent requests never double-parse cells.jsonl
    with _get_run_lock(run_name):
        stamp = (file_stamp(cells_p), file_stamp(obj_p), file_stamp(stats_p))
        with _run_cache_lock:
            hit = _run_cache.get(run_name)
            if hit and hit[0] == stamp:
                _run_cache.move_to_end(run_name)
                return hit[1]
        parsed = ParsedRun(run_name, run_dir)
        parsed.stamp = stamp
        parsed.etag = f'"{run_name}:{stamp[0]}:{stamp[2]}"'
        with _run_cache_lock:
            _run_cache[run_name] = (stamp, parsed)
            _run_cache.move_to_end(run_name)
            while len(_run_cache) > MAX_CACHED_RUNS:
                _run_cache.popitem(last=False)
        return parsed


def quick_scan_run_progress(cells_path: str):
    """Fast lightweight scan for max_stars, max_keys, best_frames, cells_count."""
    max_stars = 0
    max_keys = 0
    best_prog = (-1, -1, 0)
    best_frames = 0
    count = 0
    try:
        with open(cells_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line or line[0] != "{":
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    continue
                count += 1
                frames = int(raw.get("frames", 0))
                k = 0
                s = 0
                for e in raw.get("key") or ():
                    if e[0] == 0:
                        if e[1] == 1:
                            k = e[2]
                        elif e[1] == 2:
                            s = e[2]
                    elif e[0] > 0:
                        break
                if s > max_stars:
                    max_stars = s
                if k > max_keys:
                    max_keys = k
                pt = (k, s, -frames)
                if pt > best_prog:
                    best_prog = pt
                    best_frames = frames
    except OSError:
        pass
    return count, max_stars, max_keys, best_frames


def list_runs():
    if not os.path.isdir(RUNS_DIR):
        return []
    now = time.time()
    candidates = []
    for d in os.listdir(RUNS_DIR):
        p = os.path.join(RUNS_DIR, d)
        if not os.path.isdir(p):
            continue
        cells_p = os.path.join(p, "cells.jsonl")
        obj_p = os.path.join(p, "objectives.json")
        has_cells = os.path.isfile(cells_p)
        has_obj = os.path.isfile(obj_p)
        if not has_cells and not has_obj:
            continue
        ref = cells_p if has_cells else obj_p
        try:
            st = os.stat(ref)
        except OSError:
            continue
        candidates.append((st.st_mtime, st.st_mtime_ns, st.st_size, d, p, has_cells, has_obj))

    candidates.sort(key=lambda x: -x[0])

    out = []
    for idx, (mtime, mtime_ns, size, name, run_dir, has_cells, has_obj) in enumerate(candidates):
        stamp = (mtime_ns, size)
        cached = None
        with _run_meta_lock:
            hit = _run_meta_cache.get(name)
            if hit and hit[0] == stamp:
                cached = hit[1]

        if cached is not None:
            item = dict(cached)
            item["age_s"] = round(max(0.0, now - mtime), 1)
            item["live"] = (now - mtime) < LIVE_THRESHOLD_S
            out.append(item)
            continue

        # Check if already in full parsed cache
        parsed = None
        with _run_cache_lock:
            phit = _run_cache.get(name)
            if phit and phit[0][0] == (mtime_ns, size):
                parsed = phit[1]

        summary_p = os.path.join(run_dir, "summary.json")
        stats_p = os.path.join(run_dir, "stats.json")
        schema_p = os.path.join(run_dir, "schema.json")
        has_summary = os.path.isfile(summary_p)
        has_stats = os.path.isfile(stats_p)
        has_schema = os.path.isfile(schema_p)

        stats = safe_json(stats_p) if has_stats else None
        summary = safe_json(summary_p) if has_summary else None
        schema = safe_json(schema_p) if has_schema else None

        atlas_name = (schema or {}).get("name")
        cells_count = (
            (summary or {}).get("cells")
            or (stats or {}).get("cells")
            or read_cells_meta_count(run_dir)
            or 0
        )
        max_stars = None
        max_keys = None
        best_frames = None

        if parsed is not None:
            cells_count = parsed.total_cells
            max_stars = parsed.max_stars
            max_keys = parsed.max_keys
            best_frames = parsed.best_frames
        # NOTE: Never full-scan cells.jsonl inside list_runs() — on 20-60MB runs
        # that made /api/venturi/runs take 10+ seconds on every refresh! Use summary/stats/
        # cells.meta (and cached ParsedRun when already loaded) for instant <15ms listing.

        item = {
            "name": name,
            "mtime": mtime,
            "age_s": round(max(0.0, now - mtime), 1),
            "live": (now - mtime) < LIVE_THRESHOLD_S,
            "cells_count": int(cells_count or 0),
            "max_stars": max_stars,
            "max_keys": max_keys,
            "best_frames": best_frames,
            "has_summary": has_summary,
            "has_schema": has_schema,
            "has_stats": has_stats,
            "atlas_name": atlas_name,
            "elapsed_s": round((stats or {}).get("elapsed_s", 0.0), 1) if stats else None,
            "total_frames": (stats or {}).get("frames") if stats else None,
            "rollouts": (stats or {}).get("rollouts") if stats else None,
            "cells_bytes": size if has_cells else 0,
        }
        with _run_meta_lock:
            _run_meta_cache[name] = (stamp, dict(item))
        out.append(item)

    return out


def list_atlases():
    if not os.path.isdir(ATLASES_DIR):
        return []
    entries = []
    for fname in sorted(os.listdir(ATLASES_DIR)):
        if not fname.endswith(".json"):
            continue
        p = os.path.join(ATLASES_DIR, fname)
        st = file_stamp(p)
        if st is not None:
            entries.append((fname, st[0], st[1]))
    stamp = tuple(entries)
    with _atlases_cache_lock:
        if _atlases_cache["stamp"] == stamp:
            return _atlases_cache["data"]

    out = []
    for fname, mtime_ns, _ in entries:
        p = os.path.join(ATLASES_DIR, fname)
        data = safe_json(p)
        if not isinstance(data, dict):
            continue
        stages = 0
        facets = 0

        def walk(node):
            nonlocal stages, facets
            facets += 1
            if node.get("kind") == "Stage":
                stages += 1
            for ch in node.get("children") or []:
                walk(ch)

        walk(data.get("atlas") if isinstance(data.get("atlas"), dict) else data)
        out.append({
            "filename": fname,
            "name": data.get("name", fname),
            "doc": data.get("doc"),
            "params": data.get("params") or {},
            "stages_count": stages,
            "facets_count": facets,
            "mtime": mtime_ns / 1e9,
        })
    with _atlases_cache_lock:
        _atlases_cache["stamp"] = stamp
        _atlases_cache["data"] = out
    return out


def build_tree_from_objectives(objs, by_id):
    """Build nested tree directly from objectives.json (exact facet IDs guaranteed)."""
    if not objs:
        return None
    root_obj = by_id.get(0) or objs[0]

    def build(oid):
        o = by_id[oid]
        children = [build(cid) for cid in (o.get("children") or []) if cid in by_id]
        return {
            "id": o["id"],
            "kind": o.get("kind", "Unknown"),
            "name": o.get("name", f"Facet_{oid}"),
            "doc": o.get("doc"),
            "params": o.get("params") or {},
            "fields": o.get("fields") or [],
            "children": children,
        }

    return build(root_obj["id"])


def atlas_tree_of(doc):
    """Root facet node of an atlas/schema JSON: `{name, version, doc, config, atlas: {...}}`
    files keep it under "atlas" (bare `{kind: Root, children}` trees are returned as-is).
    The wrapper's doc is carried onto the root when the root has none."""
    if isinstance(doc, dict) and isinstance(doc.get("atlas"), dict):
        root = dict(doc["atlas"])
        if not root.get("doc") and doc.get("doc"):
            root["doc"] = doc["doc"]
        return root
    return doc


def assign_ids_to_schema_tree(schema_tree):
    """Assign pre-order IDs matching Rust's Tree::from_schema order for standalone atlas JSONs."""
    schema_tree = atlas_tree_of(schema_tree)
    counter = [0]

    def walk(node):
        oid = counter[0]
        counter[0] += 1
        children = [walk(ch) for ch in (node.get("children") or [])]
        return {
            "id": oid,
            "kind": node.get("kind", "Unknown"),
            "name": node.get("name", f"Facet_{oid}"),
            "doc": node.get("doc"),
            "params": node.get("params") or {},
            "fields": [],
            "children": children,
        }

    return walk(schema_tree)


def enrich_atlas_tree(tree_node, node_stats=None, parent_stage=None):
    oid = tree_node["id"]
    kind = tree_node.get("kind", "")
    name = tree_node.get("name", "")
    params = tree_node.get("params") or {}
    st = (node_stats or {}).get(oid) or {
        "cells": 0,
        "visits": 0.0,
        "succ": 0.0,
        "best_frames": None,
        "centroid": None,
        "bounds": None,
        "levels": {},
        "replays": {},
    }

    cur_stage = tree_node if kind == "Stage" else parent_stage
    stage_info = None
    if cur_stage is not None:
        sp = cur_stage.get("params") or {}
        stage_info = {
            "id": cur_stage["id"],
            "name": cur_stage["name"],
            "level": sp.get("level"),
            "area": sp.get("area"),
            "min_stars": sp.get("min_stars"),
            "max_stars": sp.get("max_stars"),
            "min_keys": sp.get("min_keys"),
            "max_keys": sp.get("max_keys"),
            "require_ddd_sub": sp.get("require_ddd_sub"),
        }

    landmark = KNOWN_LANDMARKS.get(name)

    enriched = {
        "id": oid,
        "kind": kind,
        "name": name,
        "doc": tree_node.get("doc"),
        "params": params,
        "fields": tree_node.get("fields") or [],
        "stage": stage_info,
        "landmark": landmark,
        "stats": st,
        "children": [enrich_atlas_tree(ch, node_stats, cur_stage) for ch in (tree_node.get("children") or [])],
    }
    return enriched


def extract_global_config(tree):
    root_params = tree.get("params") or {}
    stages_summary = []
    total_facets = 0
    kind_counts = {}

    def walk(n):
        nonlocal total_facets
        total_facets += 1
        k = n.get("kind", "Unknown")
        kind_counts[k] = kind_counts.get(k, 0) + 1
        if k == "Stage":
            p = n.get("params") or {}
            st = n.get("stats") or {}
            stages_summary.append({
                "id": n["id"],
                "name": n["name"],
                "level": p.get("level"),
                "area": p.get("area"),
                "min_stars": p.get("min_stars"),
                "max_stars": p.get("max_stars"),
                "min_keys": p.get("min_keys"),
                "max_keys": p.get("max_keys"),
                "grid_log2": p.get("grid_log2"),
                "y_grid_log2": p.get("y_grid_log2"),
                "key_red_coins": bool(p.get("key_red_coins", False)),
                "red_coin_star": p.get("red_coin_star"),
                "red_coin_acts": p.get("red_coin_acts"),
                "key_health": bool(p.get("key_health", False)),
                "key_coins": bool(p.get("key_coins", False)),
                "coin_step": p.get("coin_step"),
                "require_ddd_sub": p.get("require_ddd_sub"),
                "key_vy_sign": bool(p.get("key_vy_sign", False)),
                "key_yaw_quad": bool(p.get("key_yaw_quad", False)),
                "children_count": len(n.get("children") or []),
                "cells": st.get("cells", 0),
                "best_frames": st.get("best_frames"),
            })
        for ch in n.get("children") or []:
            walk(ch)

    walk(tree)
    return {
        "name": tree.get("name"),
        "doc": tree.get("doc"),
        "grid_log2": root_params.get("grid_log2", 10),
        "key_red_coins": bool(root_params.get("key_red_coins", False)),
        "key_holding": bool(root_params.get("key_holding", False)),
        "key_ddd_sub": bool(root_params.get("key_ddd_sub", False)),
        "key_save_mask": root_params.get("key_save_mask", 0),
        "key_course_stars": bool(root_params.get("key_course_stars", False)),
        "raw_params": root_params,
        "total_facets": total_facets,
        "total_stages": len(stages_summary),
        "kind_counts": kind_counts,
        "stages": stages_summary,
    }


def get_atlas_payload(run_name: str = None, atlas_file: str = None):
    parsed = get_parsed_run(run_name) if run_name else None
    tree = None
    source = None
    node_stats = None

    if parsed is not None:
        if parsed.objs:
            tree = build_tree_from_objectives(parsed.objs, parsed.by_id)
            source = f"runs/{run_name}/objectives.json"
            # Preserve schema doc if objectives root doc is missing
            if tree and not tree.get("doc") and parsed.schema:
                tree["doc"] = (atlas_tree_of(parsed.schema) or {}).get("doc")
        elif parsed.schema:
            tree = assign_ids_to_schema_tree(parsed.schema)
            source = f"runs/{run_name}/schema.json"
        node_stats = parsed.node_stats

    if tree is None:
        fname = os.path.basename(atlas_file) if atlas_file else "star16.json"
        ap = os.path.join(ATLASES_DIR, fname)
        if not os.path.isfile(ap):
            # Pick first json in atlases dir
            avail = list_atlases()
            if avail:
                fname = avail[0]["filename"]
                ap = os.path.join(ATLASES_DIR, fname)
        raw_atlas = safe_json(ap)
        if raw_atlas is None:
            return {"error": f"Atlas not found: {fname}"}
        tree = assign_ids_to_schema_tree(raw_atlas)
        source = f"engine/atlases/{fname}"

    enriched = enrich_atlas_tree(tree, node_stats)
    global_config = extract_global_config(enriched)

    run_telemetry = None
    if parsed is not None:
        cells_p = os.path.join(parsed.run_dir, "cells.jsonl")
        mtime = os.path.getmtime(cells_p) if os.path.isfile(cells_p) else os.path.getmtime(parsed.run_dir)
        now = time.time()
        stats = parsed.stats or {}
        run_telemetry = {
            "run": run_name,
            "live": (now - mtime) < LIVE_THRESHOLD_S,
            "mtime": mtime,
            "age_s": round(max(0.0, now - mtime), 1),
            "total_cells": parsed.total_cells,
            "max_stars": parsed.max_stars,
            "max_keys": parsed.max_keys,
            "best_frames": parsed.best_frames,
            "zones": parsed.zones,
            "elapsed_s": stats.get("elapsed_s"),
            "frames_simulated": stats.get("frames"),
            "rollouts": stats.get("rollouts"),
            "replaced": stats.get("replaced"),
            "nodes": stats.get("nodes"),
            "checkpoints": stats.get("checkpoints"),
            "rss_bytes": stats.get("rss_bytes"),
            "improved_per_mframe": stats.get("improved_per_mframe"),
            "operators": stats.get("operators"),
            "ga": stats.get("ga"),
            "groups": stats.get("groups"),
        }

    return {
        "source": source,
        "run": run_name or None,
        "atlas": enriched,
        "global_config": global_config,
        "run_telemetry": run_telemetry,
    }


def get_run_data_payload(run_name: str, level=None, area=None, max_cells: int = 12000):
    parsed = get_parsed_run(run_name)
    if parsed is None:
        return {"error": f"Run not found: {run_name}"}

    # Determine target zone
    target_zone = None
    if level is not None:
        if area is not None:
            target_zone = (int(level) << 8) | int(area)
        else:
            # Find highest-cell zone matching this level
            matching = [z for z in parsed.zones if z["level"] == int(level)]
            if matching:
                target_zone = matching[0]["zone"]
            else:
                target_zone = (int(level) << 8) | 1
    else:
        # Auto-select the zone with most cells (excluding boot menus level < 4 if possible)
        non_menu = [z for z in parsed.zones if z["level"] >= 4]
        if non_menu:
            target_zone = non_menu[0]["zone"]
        elif parsed.zones:
            target_zone = parsed.zones[0]["zone"]
        else:
            target_zone = (6 << 8) | 1

    zone_cells = parsed.cells_by_zone.get(target_zone, [])
    total_in_zone = len(zone_cells)

    # Best-progress lineage in this zone
    lineage = []
    lineage_ids = set()
    if zone_cells:
        best_cell = max(
            zone_cells,
            key=lambda c: (c["keys"], c["stars"], c["red_coins"], -c["frames"]),
        )
        cur = parsed.all_cells_by_id.get(best_cell["id"])
        visited = set()
        chain = []
        while cur is not None and cur[0] not in visited and len(chain) < 5000:
            cid, _node_id, pid, frames, cx, cy, cz, stars_val, keys_val, red_coins, czone = cur
            visited.add(cid)
            if czone == target_zone:
                chain.append({
                    "id": cid,
                    "x": cx,
                    "y": cy,
                    "z": cz,
                    "frames": frames,
                    "stars": stars_val,
                    "keys": keys_val,
                    "red_coins": red_coins,
                })
                lineage_ids.add(cid)
            if pid is None or pid < 0:
                break
            nxt = parsed.all_cells_by_id.get(pid)
            if nxt is None:
                break
            # Stop if we walked back out of this zone into an earlier visit
            if nxt[10] != target_zone and len(chain) > 1:
                break
            cur = nxt
        lineage = list(reversed(chain))

    # Stratified sampling if zone_cells > max_cells
    sampled = False
    if total_in_zone > max_cells:
        sampled = True
        priority = []
        normal = []
        for c in zone_cells:
            if c["_prio"] or c["id"] in lineage_ids:
                priority.append(c)
            else:
                normal.append(c)
        rem = max(0, max_cells - len(priority))
        if len(priority) > max_cells:
            step = max(1, math.ceil(len(priority) / max_cells))
            selected = priority[::step]
        elif len(normal) > rem and rem > 0:
            step = max(1, math.ceil(len(normal) / rem))
            selected = priority + normal[::step]
        else:
            selected = priority + normal[:rem]
        selected.sort(key=lambda c: c["id"])
    else:
        selected = zone_cells

    # Compact facet legend for client-side key decoding
    facets_map = {}
    for o in parsed.objs:
        facets_map[str(o["id"])] = {
            "id": o["id"],
            "name": o.get("name"),
            "kind": o.get("kind"),
            "fields": o.get("fields") or [],
        }

    stats = parsed.stats or {}
    cells_p = os.path.join(parsed.run_dir, "cells.jsonl")
    mtime = os.path.getmtime(cells_p) if os.path.isfile(cells_p) else os.path.getmtime(parsed.run_dir)

    return {
        "run": run_name,
        "live": (time.time() - mtime) < LIVE_THRESHOLD_S,
        "mtime": mtime,
        "zone": target_zone,
        "level": target_zone >> 8,
        "area": target_zone & 0xFF,
        "total_cells_in_run": parsed.total_cells,
        "total_in_zone": total_in_zone,
        "returned_cells": len(selected),
        "sampled": sampled,
        "max_stars": parsed.max_stars,
        "max_keys": parsed.max_keys,
        "best_frames": parsed.best_frames,
        "cells": selected,
        "lineage": lineage,
        "zones": parsed.zones,
        "milestones": parsed.milestones[:80],
        "facets_map": facets_map,
        "operators": stats.get("operators"),
        "ga": stats.get("ga"),
        "groups": stats.get("groups"),
        "elapsed_s": stats.get("elapsed_s"),
    }


class VenturiVizHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Quiet unless debugging
        pass

    def send_json(self, code: int, obj, allow_gz: bool = True, etag: str = None):
        if etag and self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Expose-Headers", "ETag")
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        gz = allow_gz and len(body) > 2048 and "gzip" in self.headers.get("Accept-Encoding", "")
        if gz:
            body = gzip.compress(body, compresslevel=1)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, If-None-Match")
        self.send_header("Access-Control-Expose-Headers", "ETag")
        self.send_header("Cache-Control", "no-cache")
        if etag:
            self.send_header("ETag", etag)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_cached_json(self, cache_key, etag: str, builder):
        if etag and self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Expose-Headers", "ETag")
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        want_gz = "gzip" in self.headers.get("Accept-Encoding", "")
        entry = None
        with _resp_cache_lock:
            hit = _resp_cache.get(cache_key)
            if hit and hit[0] == etag:
                _resp_cache.move_to_end(cache_key)
                entry = hit
        if entry is None:
            payload = builder()
            code = 404 if isinstance(payload, dict) and "error" in payload else 200
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            gz_bytes = gzip.compress(raw, compresslevel=1) if len(raw) > 2048 else None
            entry = (etag, code, raw, gz_bytes)
            with _resp_cache_lock:
                _resp_cache[cache_key] = entry
                _resp_cache.move_to_end(cache_key)
                while len(_resp_cache) > MAX_CACHED_RESPS:
                    _resp_cache.popitem(last=False)
        _, code, raw, gz_bytes = entry
        use_gz = want_gz and gz_bytes is not None
        body = gz_bytes if use_gz else raw
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, If-None-Match")
        self.send_header("Access-Control-Expose-Headers", "ETag")
        self.send_header("Cache-Control", "no-cache")
        if etag:
            self.send_header("ETag", etag)
        if use_gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, code: int, body: bytes, ctype: str = "application/octet-stream", extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, If-None-Match")
        self.send_header("Access-Control-Expose-Headers", "X-Replay-Frames, X-Replay-Cell, X-Replay-Node, X-Replay-Version, ETag")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, str(v))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, If-None-Match")
        self.end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        q = parse_qs(url.query)

        try:
            if path == "/api/venturi/health":
                return self.send_json(200, {"ok": True, "runs_dir": RUNS_DIR, "atlases_dir": ATLASES_DIR, "ts": time.time()})

            if path == "/api/venturi/runs":
                return self.send_json(200, {"runs": list_runs()})

            if path == "/api/engine/atlases":
                return self.send_json(200, {"atlases": list_atlases()})

            if path == "/api/venturi/atlas":
                run_name = q.get("run", [""])[0] or None
                atlas_file = q.get("atlas", [""])[0] or None
                if run_name:
                    run_dir = safe_run_dir(run_name)
                    if not run_dir:
                        return self.send_json(404, {"error": f"Run not found: {run_name}"})
                    st = (
                        file_stamp(os.path.join(run_dir, "cells.jsonl")),
                        file_stamp(os.path.join(run_dir, "objectives.json")),
                        file_stamp(os.path.join(run_dir, "stats.json")),
                    )
                    etag = f'"atlas:{run_name}:{st[0]}:{st[2]}"'
                    return self.send_cached_json(("atlas", run_name), etag, lambda: get_atlas_payload(run_name, atlas_file))
                payload = get_atlas_payload(run_name, atlas_file)
                code = 404 if "error" in payload else 200
                return self.send_json(code, payload)

            if path == "/api/venturi/cell":
                run_name = q.get("run", [""])[0]
                cid_s = q.get("id", [None])[0]
                if not run_name or cid_s is None:
                    return self.send_json(400, {"error": "Missing required query params: run, id"})
                run_dir = safe_run_dir(run_name)
                if not run_dir:
                    return self.send_json(404, {"error": f"Run not found: {run_name}"})
                raw_key = read_cell_raw_key(run_dir, int(cid_s))
                return self.send_json(200, {"run": run_name, "id": int(cid_s), "raw_key": raw_key})

            if path == "/api/venturi/facet_replays":
                run_name = q.get("run", [""])[0]
                facet_s = q.get("facet", [None])[0]
                if not run_name or facet_s is None:
                    return self.send_json(400, {"error": "Missing required query params: run, facet"})
                parsed = get_parsed_run(run_name)
                if parsed is None:
                    return self.send_json(404, {"error": f"Run not found: {run_name}"})
                fid = int(facet_s)
                obj = parsed.by_id.get(fid)
                if obj is None:
                    return self.send_json(404, {"error": f"Facet {fid} not found in run {run_name}"})
                ra = parsed.facet_replays.get(fid) or {}
                return self.send_json(200, {
                    "run": run_name,
                    "facet_id": fid,
                    "name": obj.get("name"),
                    "kind": obj.get("kind"),
                    "replays": {k: v for k, v in ra.items() if v is not None},
                })

            if path == "/api/venturi/replay.m64":
                run_name = q.get("run", [""])[0]
                cell_s = q.get("cell", [None])[0]
                node_s = q.get("node", [None])[0]
                if not run_name or (cell_s is None and node_s is None):
                    return self.send_json(400, {"error": "Missing required query params: run and (cell or node)"})
                tree = get_tree_bin(run_name)
                if tree is None:
                    return self.send_json(404, {"error": f"tree.bin not found for run {run_name}"})
                parsed_ref = None
                cell_id = None
                if node_s not in (None, ""):
                    node_id = int(node_s)
                    if cell_s not in (None, ""):
                        cell_id = int(cell_s)
                else:
                    cell_id = int(cell_s)
                    parsed = get_parsed_run(run_name)
                    if parsed is None:
                        return self.send_json(404, {"error": f"Run not found: {run_name}"})
                    parsed_ref = parsed
                    cell = parsed.all_cells_by_id.get(cell_id)
                    if cell is None:
                        return self.send_json(404, {"error": f"Cell {cell_id} not found in run {run_name}"})
                    node_id = int(cell[1])
                try:
                    raw_pads = tree.build_replay(node_id)
                except IndexError as ie:
                    return self.send_json(404, {"error": str(ie)})
                frames = len(raw_pads) // 4
                ver = get_run_version(run_name, parsed=parsed_ref)
                m64_bytes = build_m64_header(frames, ver) + raw_pads
                extra = {
                    "X-Replay-Frames": frames,
                    "X-Replay-Node": node_id,
                    "X-Replay-Version": ver,
                }
                if cell_id is not None:
                    extra["X-Replay-Cell"] = cell_id
                if q.get("download", ["0"])[0] not in ("", "0", "false"):
                    fname = f"{os.path.basename(run_name)}-cell-{cell_id if cell_id is not None else f'n{node_id}'}.m64"
                    extra["Content-Disposition"] = f'attachment; filename="{fname}"'
                return self.send_bytes(200, m64_bytes, "application/octet-stream", extra_headers=extra)

            if path == "/api/venturi/run_data":
                run_name = q.get("run", [""])[0]
                if not run_name:
                    return self.send_json(400, {"error": "Missing required query param: run"})
                run_dir = safe_run_dir(run_name)
                if not run_dir:
                    return self.send_json(404, {"error": f"Run not found: {run_name}"})
                level_s = q.get("level", [None])[0]
                area_s = q.get("area", [None])[0]
                max_cells = max(500, min(50000, int(q.get("max_cells", ["6000"])[0])))
                level = int(level_s) if level_s not in (None, "") else None
                area = int(area_s) if area_s not in (None, "") else None
                st = (
                    file_stamp(os.path.join(run_dir, "cells.jsonl")),
                    file_stamp(os.path.join(run_dir, "stats.json")),
                )
                etag = f'"rd:{run_name}:{level}:{area}:{max_cells}:{st[0]}:{st[1]}"'
                return self.send_cached_json(
                    ("rd", run_name, level, area, max_cells),
                    etag,
                    lambda: get_run_data_payload(run_name, level=level, area=area, max_cells=max_cells),
                )

            return self.send_json(404, {"error": f"Unknown endpoint: {path}"})
        except Exception as e:
            return self.send_json(500, {"error": str(e)})


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8095
    print(f"[venturi_viz_server] runs={RUNS_DIR} atlases={ATLASES_DIR}", flush=True)
    print(f"[venturi_viz_server] listening on http://0.0.0.0:{port}", flush=True)
    srv = ReusableThreadingHTTPServer(("0.0.0.0", port), VenturiVizHandler)
    srv.serve_forever()
