#!/usr/bin/env python3
"""
Venturi Live Agent, Compute & SM64 .m64 Demo Dashboard (stdlib-only HTTP server).

Serves:
  /                 -> Live dark-mode dashboard (Agents, Worktrees, CPU/RAM/GPU, GCP Spot $/hr, .m64 Demos)
  /api/state        -> Live JSON snapshot (also /api/status and /api/agents)
  /api/log/<id>     -> Last 250 lines of an agent's log / transcript
  /sm64-viewer/...  -> Local sm64-viewer dist/ so .m64 demos play live in-browser (same origin, zero CORS)
  /viz/...          -> Offline BitFS and PSS 3D route inspectors
  /m64/<token>      -> Direct download / stream of discovered .m64 demo files
  /st/<token>       -> Download a replay's paired savestate
  /api/st-for/<token>?frame=N -> Cached portable state for a replay
  /api/mupen-{st,m64}/<token>?frame=N -> Mupen64-rr downloads
  /api/mupen-export -> GET capability probe; POST raw movie with frame, rom, format
  /api/pads-for/<token>?frame=N -> Raw controller samples following that state

Run:
  python3 venturi/tools/agent_dashboard.py --port 8098
"""

from __future__ import annotations

import argparse
import base64
import gzip
import io
import glob
import hashlib
import json
import logging
import mimetypes
import os
import re
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zlib
from collections import Counter
from datetime import datetime
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple

VIEWER_DIST = Path("/workspaces/sm64-combined/sm64-viewer/frontend/dist")
ST_CACHE_DIR = Path("/tmp/w6_savestates")
# sm64-binds 2.6.0 portable tables, indexed by the source code at offset 12.
PORT_IDS = tuple(bytes.fromhex(s) for s in (
    "5e3b86e14bab07ee6c0e7b1d955bc8b259b7cb82", "32cc39058ba5101ebef0c67289ce819032ca8e60",
    "57b747182120815bd99d32bdc708b12dc07e79dc", "52575a6d905cc3143d44624e0beb35401b6a9117",
))
HEADLESS = {"jp": 2, "us": 0}
WASM_SHA256 = {"jp": "0069e36b0cf8e2d89911716f19b21db8cc12c5eae30ccf76e863477def04a1b9",
               "us": "52108f78a630c00a2c338a8bd051e18267d0b0a7c1fba245f9201a967ca63155"}
MUPEN_MAX_MOVIE = 16 << 20
_mupen_lock = threading.Lock()
MAX_START_FRAME = 200_000_000  # Also enforced by the viewer's URL parser.
EXPORT_ST_SCRIPT = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/tools/export_portable_st.mjs")
NODE_MODULES = "/workspaces/sm64-combined/sm64-viewer/frontend/node_modules"
BASE_SHA = "ebf8cd5"
PROC_ROOT = Path("/proc")
CLAUDE_PROJECTS = Path.home() / ".claude/projects"
CODEX_SESSIONS = Path.home() / ".codex/sessions"
AGY_BRAIN = Path("/home/vscode/.gemini/antigravity-cli/brain")
RECENT_SECONDS = 6 * 3600
ACTIVE_SECONDS = 120
W6_ROOT = Path("/tmp/w6_out")
W6_LOGS = Path("/tmp/w6_logs")
QUEUE_STATUS = W6_ROOT / "micro_venturi_gpu/queue_status.json"
ASTRA_PROGRESS = W6_ROOT / "astra_meta_reviews/PROGRESS.md"
OPENCODE_DB = Path.home() / ".local/share/opencode/opencode.db"
VIZ_ROOT = W6_ROOT / "astra_3d_viz" / "viz"
PSS_ATLAS_ROOT = W6_ROOT / "astra_pss_viz_pack"
BITFS_ATLAS_ROOT = W6_ROOT / "astra_bitfs_viz_pack"
CHARTS_DIR = W6_ROOT / "dashboard_charts"
ROUTE_LAB_PSS_DIR = W6_ROOT / "neon_pss_05xa_closer"
ROUTE_LAB_EXTRACT_PSS = W6_ROOT / "astra_3d_viz" / "scripts" / "extract_pss.py"
ROUTE_LAB_SYNC_INTERVAL_S = 30.0
_route_lab_sync_lock = threading.Lock()
_route_lab_last_fp: tuple[tuple[str, int, int], ...] | None = None
VIZ_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".zip": "application/zip",
    ".woff2": "font/woff2",
}
DASHBOARD_CHARTS = (
    (
        "01_hex_pillar_floor_shadow_squeeze.png",
        "PSS Hex Pillar & at=31 Floor-Shadow Squeeze (B/G/R)",
        "Top-down + side-elevation SM64 collision plot showing +54.8u pillar clearance, Y=-3057 top bounce, f=13944 hi=500u cutoff, and f=13950 corner stall",
    ),
    (
        "02_curbtop_highway_and_bridge_gap.png",
        "PSS 2,804u Curb-Top Highway & Frame-0 Bridge Gap",
        "Raised curb-top highway (F[513] -> F[360] 275 u/f -> F[213]/F[181] 268 u/f) vs real Frame-0 forward reachable envelopes",
    ),
    (
        "03_pss_rgb_collision_cross_sections.png",
        "PSS 4-Panel Blue/Green/Red Collision Cross-Sections",
        "Scale cross-sections of Arch 2 curb, Hex Pillar, Tunnel Mouth W[201], and Star 9 Direct-Touch / GP hitboxes",
    ),
    (
        "01_bitfs_0xa_poweron_speed_ladder.png",
        "BitFS 0×A Power-On Speed Ladder (C1 → C4 329,973 u/f → Pole)",
        "Verified Power-On speed ladder across 40.56M frames (C1–C4, 0 BitFS A-presses, 0 RAM edits) and remaining C5/terminal gaps",
    ),
    (
        "02_bitfs_rgb_collision_and_bully_arena.png",
        "BitFS Blue/Green/Red Collision Atlas & Bully Arena",
        "1,215 verified static collision triangles (floors/lava/X-walls/Z-walls/ceilings) + P84 Bully 27 C1–C4 inset",
    ),
    (
        "03_bitfs_quarterstep_pu_corridors.png",
        "BitFS Quarter-Step & 65,536u PU Wrap Corridors",
        "Quarter-step (fv/4) + Parallel Universe wraparound geometry, dry C4->C5 HP=640 constraint, and terminal launch mechanics",
    ),
    (
        "pss_8h_summary_map.png",
        "PSS 8-Hour Summary Map",
        "8-hour Princess's Secret Slide 0×A / 0.5×A route discovery & clipping map",
    ),
    (
        "seam_w201_trajectories_full.png",
        "SEAM W[201, 203] Full Live JP Trajectories + Elevation",
        "Full live JP trajectories and elevation across SEAM W[201, 203] into the tunnel & Star 9",
    ),
    (
        "seam_w201_pareto_pool.png",
        "SEAM W[201, 203] 184-Candidate Pareto Pool & Opposite-Wall Bounce",
        "184-candidate speed vs incidence-angle Pareto frontier and opposite-wall bounce pool",
    ),
    (
        "pss_clip_trajectories.png",
        "All 6 Live-JP Clipping Surfaces Compared",
        "Side-by-side comparison of all 6 live JP clipping surfaces on Princess's Secret Slide",
    ),
    (
        "pss_wall_clip_heatmap.png",
        "PSS 117-Wall Star 9 Heatmap + 4 Clippable Seams",
        "117-wall PSS Star 9 reachability heatmap highlighting all 4 clippable seams",
    ),
)
PROVIDERS = {
    "claude": ("claude", "#c084fc"),
    "codex": ("codex", "#34d399"),
    "antigravity": ("neon", "#38bdf8"),
    "opencode": ("opencode", "#fbbf24"),
}

# Keep accepted results available when there is no recent activity.
# (id, title, git revision, worktree, source log or conversation ID)
WAVE6_WINNERS = (
    ("neon_seam1", "Neon #1 — Seam #1 Merged", "3dba959", "/tmp/w6_neon_seam1",
     "4485e3d0-45dc-4ff1-b0ba-9a5552bfa225"),
    ("neon_crosschain", "Neon #2 — 9× Chain Merged", "90697e0", "/tmp/w6_neon_crosschain",
     "0e6238bb-9a26-4814-86d5-0c560ea936c2"),
    ("astra_heart_hp", "Astra-HeartHP — 2,176 HP Seed", "", "/tmp/w6_out/heart_hp_seed", "astra_heart_hp.log"),
    ("astra_pulaunch", "Astra-PuLaunch — 256m 3.19M", "5ed0209", "/tmp/w6_kimi_pulaunch", "astra_pulaunch_finish.log"),
    ("astra_cross_pollinator", "Astra-CrossPollinator — v6/v7 Merged", "2b98d0c",
     "/tmp/w6_cross_pollinator", "astra_cross_pollinator.log"),
)

FUNNEL_GROUP = "Funnel Mouths"
MILESTONE_GROUP = "Frame-0"
OPUS_GROUP = "Opus"
SCRATCH_GROUP = "Scratch"
SCRATCH_PREFIXES = ("drysq_c", "spot_c")
C5_SAFE = "demo_c5dry_safe_jp.m64"
C5_FATAL = ("demo_c5_exit_fatal_m0.m64", "demo_c5_exit_fatal_m1.m64")
C5_TITLE = "C5 Dry Safe Exit (18.45k → 55.1k, 2176 HP)"
C5_DESCRIPTION = "Mario idles at full HP. B27 stays pinned to the P84 rim for 600f."
PU_RETURN = "bitfs_0xa_puspeed_return_to_bowser2_jp.m64"
KB_BRIDGE = "mouth_05_c4_to_kb_jp.m64"
NEON_CHAINS = ("demo_c4_to_c5_m0.m64", "demo_c4_to_c5_m1.m64")
UPPER_PIPE = "mouth_06_upper_to_pipe_jp.m64"
HEART_SEED = "frame0_bitfs_0xa_heart_hp_jp.m64"
HEART_GROUP = "Spinning Heart"
FEATURED_TILES = [PU_RETURN, UPPER_PIPE]

# Only direct publications in these folders are eligible for the Frame-0 tab.
MILESTONE_FOLDERS = {
    "heart_hp_seed": HEART_GROUP,
    "opus_slbb_longcharge": MILESTONE_GROUP,
    "opus_inverse_tyler_seam1": MILESTONE_GROUP,
    "v8_frontier_exports": MILESTONE_GROUP,
}

DEMO_SCAN_SOURCES = [
    ("W6", str(W6_ROOT / "**/*.m64")),
    ("BitFS 0xA Frame-0", "/tmp/opencode/bitfs_funnels/*.m64"),
    ("BitFS 0xA Earlier", "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/*.m64"),
    ("120★ WR (US/JP)", "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_us120_wr/*.m64"),
    ("120★ WR (US/JP)", "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_jp120_dag/*.m64"),
]

# Human-readable titles & descriptions for notable replays
BITFS_LINK4D_SW_GOLDEN = "demo_bitfs_link4d_p84_sw_golden_0xa_jp.m64"
FRESH_SHOWCASE_PREFIXES = ("demo_", "frame0_", "chain_frame0_")
FRESH_SHOWCASE_FOLDERS = frozenset(("neon_bitfs_link6", "neon_bitfs_link4", "neon_pss_05xa_closer", "astra_meta_reviews"))
CURATED_TODAY_DEMOS = (
    (
        "candidate_sw80_jp.m64",
        "BitFS 0×A — Frame-0 Stable SW B27 Checkpoint (V=460,734 u/f, 313+ Returns, HP=640)",
        "BitFS JP · Frame-0 · Zero RAM edits · A=0 · B27 stabilized in SW home (-2225, -2918, -450) for 313+ local returns while Mario holds HP=640 on P84",
        40581380,
    ),
    (
        "candidate_ne23_jp.m64",
        "BitFS 0×A — Frame-0 NE23 Dry Retention Baseline (V=458,710 u/f, Odd Yaw 6253)",
        "BitFS JP · Frame-0 · Zero RAM edits · A=0 · 600f dry retention on P84 with odd B27 yaw 6253",
        40581380,
    ),
    (
        "key1_to_basement_verified_us.m64",
        "0-Star US — Key 1 → Castle Basement Bridge (f3,955 Arrival · 0f vs Ref)",
        "Frame-0 US · 0★ · 1 Key · Zero RAM edits · Byte-identical 3,605f seed → L6A3 arrival f3,955 (0f tied vs 2016M ref) · Controllable f3,995",
        3580,
    ),
    (
        "demo_se_corner_minfv304_wallclip_EDITED_SAVE_STATE_jp.m64",
        "SE Corner · Lowered Wall-Clip · fv 304.0 u/f · yaw −8192 → One-Sided W575 → Finish Room (Z=+6193)",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Lowered SE-corner (−5026, −1778) clip floor from 357 → 304 u/f, flies through one-sided W575 to Z=+6193",
        0,
    ),
    (
        "demo_se_corner_seam_w37_clip_tunnel_EDITED_SAVE_STATE_jp.m64",
        "SE Corner · SEAM W[37] · fv 311.0 u/f · yaw −8997 → SE Cavity Clip → Z=+5209",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Westbound SEAM W[37] exit clips straight into SE corner cavity and flies to (−5178, −4216, +5209)",
        0,
    ),
    (
        "demo_se_corner_w201_posfv315_mouth278_pinball_EDITED_SAVE_STATE_jp.m64",
        "SE Corner / W[201] · Pinball fv0 −364.6 → SEAM W[201] +315.6 u/f POSITIVE → Tunnel Mouth (+318.6 u/f)",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Real tunnel-exit speed pinball clips SEAM W[201] at +315.6 u/f POSITIVE and enters tunnel mouth at (−6070, −3576, −1661)",
        0,
    ),
    (
        "demo_se_corner_w429_posfv343_pinball_EDITED_SAVE_STATE_jp.m64",
        "SE Corner / W[429] · Pinball fv0 −359.0 → W429/W431 +343.0 u/f POSITIVE → Toward SE Corner",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Real tunnel-exit speed pinball clips W429/W431 at +343.0 u/f POSITIVE aimed right at SE Corner (−5026, −1778)",
        0,
    ),
    (
        "demo_c7_288_80_star9_EDITED_SAVE_STATE_jp.m64",
        "PIN · C7_Arch1_W · fv 288.80 → 311.5 u/f · yaw −24320 → ★ STAR 9 @ f363",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Lowest verified C7 Band-3 Star-9 entry (−7.0 u/f vs 295.8) · Yaw −24320 · hi=501.1u → Ground Pound Star 9 (PSS:0x01)",
        0,
    ),
    (
        "demo_c7_281_760_to_418_550_EDITED_SAVE_STATE_jp.m64",
        "PIN · C7_Arch1_W · fv 281.760 → 418.55 u/f · yaw −24544 (Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · Global min C7 Band-3 lock (281.760 → 418.55 u/f, 1,084f) · B-release caps at 297.4 u/f (hi=492.4u, charge-only)",
        0,
    ),
    (
        "demo_pin_arch1e_fv281_405_yaw_p24624_to_417_EDITED_SAVE_STATE_jp.m64",
        "PIN · Arch 1 East · fv 281.405 → 417.06 u/f · yaw +24624 (Solid Floor · Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (2251, −1942.6, −2786.1) · 100% solid Band-3 floor (W556 +0.57° tilt) · Charges 1,075f to 417.06 u/f",
        0,
    ),
    (
        "demo_pin_w318_fv206_25_yaw_m25600_to_372_EDITED_SAVE_STATE_jp.m64",
        "PIN · W318/W341 South Curve · fv 206.25 → 371.63 u/f · yaw −25600 (+1.32/f · Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (−1908.7, −3095.7, −4097.5) · Lowest-entry Band-3 pin on PSS (206.25 u/f, 67.4 u/f below Arch 2 W!) · 223f",
        0,
    ),
    (
        "demo_pin_w318_negfv305_yaw_p7216_to_396_EDITED_SAVE_STATE_jp.m64",
        "PIN · W318/W341 South Curve (−fv) · fv −305.0 → −396.22 u/f · yaw +7216 (Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (−1908.7, −3095.7, −4097.5) · Peak negative-fv charge at W318/W341 to −396.22 u/f in 123f",
        0,
    ),
    (
        "demo_pin_upper2_negfv250_yaw_m32768_to_340_EDITED_SAVE_STATE_jp.m64",
        "PIN · Upper Slide #2 · fv −250.0 → −340.45 u/f · yaw −32768 (Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (−900.0, +2732.1, +2678.0) · RTX 4080 catalog discovery · Charges +90.5 u/f in 99f (peaks 379.9 from −305)",
        0,
    ),
    (
        "demo_pin_upper3_f106_negfv305_yaw_m25600_to_395_EDITED_SAVE_STATE_jp.m64",
        "PIN · Upper Hairpin F106 #3 · fv −305.0 → −395.53 u/f · yaw −25600 (Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (−5122.1, +4306.5, −4728.2) · Upper hairpin F106 corner · Charges +90.5 u/f in 184f",
        0,
    ),
    (
        "demo_pin_upper4_floor_fv305_yaw_m512_to_405_EDITED_SAVE_STATE_jp.m64",
        "PIN · Upper Playable Floor #4 · fv +305.0 → +405.40 u/f · yaw −512 (Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (−4105.7, +3019.1, +2659.2) · RTX 4080 catalog discovery on playable upper floor · +100.4 u/f in 226f",
        0,
    ),
    (
        "demo_pin_arch2w_fv200_yaw_m24576_to_273_EDITED_SAVE_STATE_jp.m64",
        "PIN · Arch 2 West Leg · fv 200.0 → 272.82 u/f · yaw −24576 (Frame-0 Reachable Baseline)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (1480.0, −1828.7, −1644.0) · Classic Arch 2 West leg pin cap (272.82 pin / 273.69 release) · 577f",
        0,
    ),
    (
        "demo_pin_w318_206_alt_early_relfv340_se_corner_EDITED_SAVE_STATE_jp.m64",
        "PIN ALT (Early) · W318/W341 · fv 206.25 → rel 339.7 u/f · yaw −25600 → Finish Room (Z=+4548)",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Earlier W318 release (f180, 339.7 vs 365.7) tightens banana into tunnel & reaches finish room Z=+4548",
        0,
    ),
    (
        "demo_pin_arch1e_281_alt_early_relfv302_mouth_tight_EDITED_SAVE_STATE_jp.m64",
        "PIN ALT (Right Banana) · Arch 1 East · fv 281.405 → rel 302.2 u/f · yaw +24624 → South Curve",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Earlier Arch 1 East release turning right (+16384) cuts mouth distance in half (8,693 → 4,092u)",
        0,
    ),
    (
        "demo_pin_f695_roof_alt_early_relfv103_mouth_tight_EDITED_SAVE_STATE_jp.m64",
        "PIN ALT (Early) · Upper Roof F695 · fv 30.0 → rel 103.4 u/f · yaw −587 → Roof Throat (Z=+4070)",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Early f15 F695 release (103.4 vs 348 u/f) drops onto finish-room roof throat (-6077, -2027, 4070)",
        0,
    ),
    (
        "demo_pin_upper3_f106_alt_early_relfv315_pillar1_bounce_EDITED_SAVE_STATE_jp.m64",
        "PIN ALT (Early) · Upper Hairpin F106 #3 · fv −305.0 → rel −314.8 u/f · yaw −25600 (83u over mouth)",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Early f20 release arcs 83u XZ over tunnel mouth",
        0,
    ),
    (
        "demo_pin_upper4_flr_alt_early_relfv318_mouth_tight_EDITED_SAVE_STATE_jp.m64",
        "PIN ALT (Early) · Upper Playable Floor #4 · fv +305.0 → rel +318.3 u/f · yaw −512",
        "EDITED SAVE STATE · PSS JP · 0.5×A · Early f30 release off playable upper floor curving toward mouth",
        0,
    ),
    (
        "demo_pin_f695_roof_fv30_yaw_m587_to_358_EDITED_SAVE_STATE_jp.m64",
        "PIN · Upper Roof Tangent F695 · fv 30.0 → 357.74 u/f · yaw −587 (+4.89/f · Charge Only)",
        "EDITED SAVE STATE · PSS JP · Pure 0×A C-Up · (−3972.3, +3926.4, +2015.0) · ny=0.0563 steep roof face above upper tunnel · 30 → 357.74 u/f in 67f",
        0,
    ),
    (
        "parallel_w201_pure0xa_air_mouth_jp.m64",
        "PSS Pure 0×A — W201 Parallel Seam Clip → Airborne Tunnel Mouth (−266.6 u/f, cmf=0)",
        "Frame-0 JP · Pure 0×A · W201 seam clip clears cmf=0 → airborne into tunnel mouth (−6424, −3878, −1724) at −266.56 u/f",
        13575,
    ),
    (
        "liproll118_jp.m64",
        "PSS Pure 0×A — Early Plate Dive-Slide → Forward Rollout (Apex Y=−1355.5)",
        "PSS JP · Pure 0×A · Early BSA turn off bank drop lands flat plate (Z=−812) → B Forward Rollout (+26 vy)",
        11845,
    ),
    (
        "ledge118_jp.m64",
        "PSS Pure 0×A — Direct C7 Guard-Rail Ledge Grab (X=1428, Y=−1843, Z=−2820)",
        "PSS JP · Pure 0×A · Bank drop grabs the C7 guard-rail corner ledge directly without A presses",
        11845,
    ),
    (
        "pureBreak111_jp.m64",
        "PSS Pure 0×A — Wall Sign-Flip → Forward Rollout Box Break (f14,013)",
        "PSS JP · Pure 0×A · Diagonal-79 braking pin → wall flip → Forward Rollout breaks ! Box (slot 40)",
        13825,
    ),
    (
        "flight108_jp.m64",
        "PSS Pure 0×A — Uphill C-Up DECEL Return → Freefall Unlock (Y=−1859)",
        "PSS JP · Pure 0×A · Finish-room negative walk → C-Up uphill DECEL climb → unlocks Freefall at Y=−1859",
        13505,
    ),
    (
        "climb107_jp.m64",
        "PSS Pure 0×A — C-Up Uphill Return Loop (Peaks Y=−2405, +2180u Above Box)",
        "PSS JP · Pure 0×A · Negative walking exit → C-Up DECEL rockets back up the slide to Y=−2405",
        13505,
    ),
    (
        "dive83_jp.m64",
        "PSS Pure 0×A — Break Box → Uphill Ramp Escape Climb (Z=2473, Y=−4435.8)",
        "PSS JP · Pure 0×A · Breaks ! Box first, then dives/climbs back up the ramp to Z=2473 (Y=−4435.8) before sliding back",
        12550,
    ),
    (
        "diagonal79_jp.m64",
        "PSS Pure 0×A — Upstream Braking Pin (Zero-A Replacement for Held-A Pin)",
        "PSS JP · Pure 0×A · Rest-to-rest diagonal walk into C-Up braking pin at (1480, −1829, −1644), holds to fv=273.0",
        12170,
    ),
    (
        "bsa80_jp.m64",
        "PSS Pure 0×A — Post-Pin BSA Launch (fv=273.56, Zero A from f11,490)",
        "PSS JP · Pure 0×A · Launches straight from diagonal79 braking pin into ACT_BSA at 273.56 u/f",
        13800,
    ),
    (
        "roll79_jp.m64",
        "PSS Pure 0×A — Double Forward Rollout Box Break (f14,029)",
        "PSS JP · Pure 0×A · Diagonal-79 launch → dive-slide → double Forward Rollout breaks ! Box",
        13825,
    ),
    (
        "arch82_jp.m64",
        "PSS Pure 0×A — Upstream Z+B Slide-Kick Bounce Over Arch (vy=+21)",
        "PSS JP · Pure 0×A · Z+B Slide-Kick bounce before pin clears arch at Y=−1744 into negative slide",
        12175,
    ),
    (
        "gate76_cup_speed_preserve_jp.m64",
        "PSS Pure 0×A — 1f C-Up Uphill Speed Preservation (fv=362 → 332 u/f)",
        "PSS JP · Pure 0×A · Single-frame C-Up locks DECEL on the slide, climbing +1,272u uphill instead of clamping to 38",
        13500,
    ),
    (
        "slide75_jp.m64",
        "PSS Pure 0×A — Bank-Slide Dive → Under Timer Star → Forward Rollout Box Break",
        "PSS JP · Pure 0×A · Adapted from pss_24-53: ducks under timer star in DIVE_SLIDE, B Forward Rollout breaks ! Box",
        12195,
    ),
    (
        "pss_24_53_frame0_jp.m64",
        "PSS Pure 0×A — Timer Star Clear Reference (pss_24-53, 9★ PSS:0x02, f12,221)",
        "PSS JP · Pure 0×A · User-provided 0×A reference: bank braking + DIVE_SLIDE + B Forward Rollout collects <21s star",
        11870,
    ),
    (
        "chain_frame0_real_full_C3_v115618.m64",
        "BitFS 0×A Frame-0 Chain C3 — V=115,619 u/f (×3.000, dr600=0, A=0)",
        "BitFS JP · REAL Frame-0 Cycle 3 continuation · V=115,619 u/f · ×3.000 · dr600=0 · A=0 · Zero RAM edits",
        0,
    ),
    (
        "chain_frame0_real_full_C2_v43391.m64",
        "BitFS 0×A Frame-0 Chain C2 — V=43,392 u/f (B.y=−2918, A=0)",
        "BitFS JP · REAL Frame-0 Cycle 2 continuation · V=43,392 u/f · B.y=−2918 · A=0 · Zero RAM edits",
        0,
    ),
    (
        "demo_bitfs_frame0_real_c1_nw_hp1408_0xa_jp.m64",
        "BitFS 0×A Frame-0 Chain C1 — V=18,881 u/f (HP 1408→640, A=0)",
        "BitFS JP · REAL Frame-0 Cycle 1 continuation · V=18,881 u/f · NW HP 1408→640 · A=0 · Zero RAM edits",
        0,
    ),
    (
        "demo_w201_east_tun_curbsling_star9_EDITED_SAVE_STATE_jp.m64",
        "PSS East Tunnel Boosted → 9-Bounce → W[201] Curb-Sling → Star 9",
        "PSS JP · East Tunnel boosted 9-bounce into W[201] curb-sling → Live JP 1.0 Star 9",
        0,
    ),
    (
        "frame0_pure0xa_sidle_turn_tun361_sb332.m64",
        "PSS Pure 0×A 1f Finish-Room Sidle-Turn (Tunnel 361 → South Bend +332.1 u/f)",
        "PSS JP · Pure 0×A · 1f finish-room sidle-turn launches through Tunnel 361 into South Bend at +332.1 u/f",
        13490,
    ),
    (
        "demo_frame0_demo4_seam201_pure0xa_jp.m64",
        "PSS Demo #4 Pure 0×A — SEAM W[201, 203] Strict Clip → Clean Zero-Bonk Tunnel Landing",
        "PSS JP · Pure 0×A · Frame-0 strict clip through SEAM W[201, 203] into a clean zero-bonk tunnel landing",
        13515,
    ),
    (
        "demo_frame0_demo4_seam201_05xa_jp.m64",
        "PSS Demo #4 0.5×A — SEAM W[201, 203] Strict Clip → Clean Tunnel Landing",
        "PSS JP · 0.5×A · Frame-0 strict clip through SEAM W[201, 203] into a clean tunnel landing",
        13515,
    ),
    (
        BITFS_LINK4D_SW_GOLDEN,
        "BitFS 0×A Link 4D — P84 SW Golden Corner (Zero RAM Edits, A=0)",
        "BitFS JP · Link 4D seed_east7722_real continuation · A=0 · Zero RAM edits · 1f lava-touch bounce → Spinning Heart → P84 SW Golden delivery & lossless hover",
        0,
    ),
    (
        "demo_seam201_pareto_minfv275_roadclip_star9_EDITED_SAVE_STATE_jp.m64",
        "PSS SEAM W[201, 203] Road-Clip → Star 9 (Lowest Speed 274.9 u/f)",
        "PSS JP · Pareto lowest-speed (274.9 u/f) road-clip through SEAM W[201, 203] straight to Star 9",
        0,
    ),
    (
        "demo_seam201_pareto_perp13deg_roadclip_star9_EDITED_SAVE_STATE_jp.m64",
        "PSS SEAM W[201, 203] Road-Clip → Star 9 (Most Perpendicular 2.5°)",
        "PSS JP · Pareto most-perpendicular (2.5°) road-clip through SEAM W[201, 203] straight to Star 9",
        0,
    ),
    (
        "demo_sb400_ff_lip_star9_EDITED_SAVE_STATE_jp.m64",
        "PSS SB_400 / F[28] 270 u/f 1f-Lip → Star 9",
        "PSS JP · 270 u/f 1-frame lip clip off SB_400 / F[28] straight to Star 9",
        0,
    ),
    (
        "demo_vbounce_southbend_w154_tunnel_EDITED_SAVE_STATE_jp.m64",
        "PSS Original Demo #4 — South Bend Triple-Bounce W[78] ↔ W[203] → SEAM W[201]",
        "PSS JP · South Bend triple-bounce between W[78] ↔ W[203] firing cleanly through SEAM W[201] into the tunnel",
        0,
    ),
    (
        "demo_vbounce_d4_pillar1_land_EDITED_SAVE_STATE_jp.m64",
        "PSS Demo #4 Pillar 1 Salvage",
        "PSS JP · Demo #4 South Bend bounce salvaged onto Pillar 1",
        0,
    ),
    (
        "demo_vbounce_arch1_sw_280_flight_jp.m64",
        "PSS Arch 1 SW 280 Flight",
        "PSS JP · Frame-0 Arch 1 southwest 280 u/f flight line",
        13462,
    ),
    (
        "demo_vbounce_plat1_w628_sw_EDITED_SAVE_STATE_jp.m64",
        "PSS Plat 1 W[628] SW Reflect",
        "PSS JP · Platform 1 wall W[628] southwest bounce reflection",
        0,
    ),
)
CURATED_TODAY_RANK = {name: i for i, (name, _, _, _) in enumerate(CURATED_TODAY_DEMOS)}
CURATED_STARTS = {name: start for name, _, _, start in CURATED_TODAY_DEMOS if start > 0}
CURATED_SUBTITLES = {name: sub for name, _, sub, _ in CURATED_TODAY_DEMOS}

DEMO_TITLES = {
    **{name: (title, sub) for name, title, sub, _ in CURATED_TODAY_DEMOS},
    C5_SAFE: (C5_TITLE, C5_DESCRIPTION),
    HEART_SEED: ("Spinning Heart 8w", "BitFS 0×A · Full health on Pyramid 84 with Bully 27"),
    "frame0_seam1_squish176_jp.m64": ("BitFS 0×A Seam #1 — Squish-176 (P84.nx=-0.136)", "Frame-0 JP · 0×A · 4.4f shy of -728.3 u/f steep-ceiling cancel over 176.3 u/f B27"),
    "frame0_seam1_c1_jp.m64": ("BitFS 0×A Seam #1 — 65f Dry Capture on P84", "Frame-0 JP · 0×A · Mario & B27 both dry on P84 for 65 consecutive frames"),
    "frame0_seam1_dry17_jp.m64": ("BitFS 0×A Seam #1 — 17f Consecutive Dry B27", "Frame-0 JP · 0×A · 17 consecutive dry B27 frames on P84"),
    "frame0_squish_f33280.m64": ("BitFS 0×A — Mounted v5 Search Seed (f33,280)", "Frame-0 JP · 0×A · Base seed for 69k fps / 83.6% Glass Wormhole hit benchmark"),
    "sublava_dry_f29714_jp.m64": ("BitFS 0×A — Sub-Lava Dry Extract #1 (144.7 u/f)", "Frame-0 JP · 0×A · B27 dry across P84 at f29,800"),
    "sublava_dry_f32962_jp.m64": ("BitFS 0×A — Sub-Lava Dry Extract #2 (127.7 u/f)", "Frame-0 JP · 0×A · Independent dry B27 extraction at f32,962"),
    "mouth_01_sublava_dry_jp.m64": ("Funnel Mouth 1: Sub-Lava Dry Entry", "BitFS 0×A · Dry entry under the lava"),
    "mouth_01b_c1_wide_jp.m64": ("Funnel Mouth 1B: P84 Cycle-1 Wide Cancel", "BitFS 0×A · First wide cancel on P84"),
    "mouth_02_c2_dry_lead_jp.m64": ("Funnel Mouth 2: P84 Cycle-2 Dry Lead", "BitFS 0×A · Second cycle on P84"),
    "mouth_03_c3_dry_return_jp.m64": ("Funnel Mouth 3: P84 Cycle-3 Dry Return (3.4k u/f)", "BitFS 0×A · Dry return at 3.4k u/f"),
    "mouth_04_c4_wide_jp.m64": ("Funnel Mouth 4: P84 Cycle-4 Wide Cancel", "BitFS 0×A · Fourth wide cancel on P84"),
    KB_BRIDGE: ("Funnel Mouth 5: C4 → KB Bridge Chain (131f)", "BitFS 0×A · Cycle 4 to KB bridge · 4.4 s"),
    UPPER_PIPE: ("Funnel Mouth 6: Upper Deck → Bowser 2 Pipe", "BitFS 0×A · Upper deck to the pipe · 100f"),
    "mouth_07_lowspeed_3m_bowser2_jp.m64": ("PuLaunch Wide Mouth → Bowser 2 (5099f)", "BitFS 0×A · Squish cancel, PU lift and return hops to Bowser 2"),
    PU_RETURN: ("Funnel Mouth 7: PUSpeed 3-Hop Return → Bowser 2 (144f)", "BitFS 0×A · Three hops from PU [-178,-601] to Bowser 2 · 4.8 s"),
    "bitfs_0xa_puspeed_to_bowser2_demo_jp.m64": ("BitFS 0×A — PUSpeed → Bowser 2 Launch (Full 5,089f w/ 4,945f PU Dial)", "DIAGNOSTIC_ONLY · Starts from installed pyramid squish .st -> PU [-178,-601] -> 3-hop return -> y=4403 -> L33A1 Bowser 2 (5,089f)"),
    "us120_candidate.m64": ("US 120★ VI WR — 267,093 VIs (-162 VIs vs 7310M)", "Frame-0 US · cf=0x4 · Grand Star f128,714 · New -1 VI record in V031 DDD"),
    "us120_frames.m64": ("US 120★ Frames WR — 128,714f (-94f vs 7310M)", "Frame-0 US · cf=0x4 · Grand Star f128,713 · 267,100 VIs"),
    "jp120_dag_candidate.m64": ("JP 120★ DAG Master — 129,177f / 268,096 VIs", "Frame-0 JP · cf=0x4 · -73f faster than master_live"),
}

_st_registry: dict[str, Path] = {}
_native_pairs: set[Path] = set()
# A multi-million-frame export must not stall every short tile in the grid.
# Equal requests always take the same lock, with at most two exporters total.
_short_st_gen_lock = threading.Lock()
_long_st_gen_lock = threading.Lock()

# Spot hourly cost estimates (USD/hr) for budget meter
SPOT_PRICE_PER_VCPU = {
    "n2": 0.009,
    "c2d": 0.010,
    "c2": 0.011,
    "c3": 0.012,
    "t2d": 0.0085,
    "e2": 0.007,
}

_gcp_cache: dict[str, Any] = {"updated_at": 0.0, "vms": [], "total_vcpus": 0, "est_usd_hr": 0.0, "error": None}
_gcp_lock = threading.Lock()
_m64_registry: dict[str, Path] = {}
_m64_lock = threading.Lock()


def _run_cmd(args: list[str], timeout: float = 3.0, cwd: str | None = None) -> tuple[int, str]:
    try:
        out = subprocess.check_output(args, stderr=subprocess.STDOUT, timeout=timeout, cwd=cwd, text=True, errors="replace")
        return 0, out
    except subprocess.CalledProcessError as e:
        return e.returncode, e.output or ""
    except Exception as e:
        return -1, str(e)


def _read_system_metrics() -> dict[str, Any]:
    load1, load5, load15 = os.getloadavg()
    ncpu = os.cpu_count() or 1
    mem: dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r") as f:
            for ln in f:
                parts = ln.split(":")
                if len(parts) == 2:
                    val = int(parts[1].strip().split()[0])
                    mem[parts[0]] = val
    except Exception:
        pass
    mem_total_gb = mem.get("MemTotal", 0) / (1024 * 1024)
    mem_avail_gb = mem.get("MemAvailable", 0) / (1024 * 1024)
    mem_used_gb = max(0.0, mem_total_gb - mem_avail_gb)
    swap_total_gb = mem.get("SwapTotal", 0) / (1024 * 1024)
    swap_free_gb = mem.get("SwapFree", 0) / (1024 * 1024)

    st = os.statvfs("/")
    disk_free_gb = (st.f_bavail * st.f_frsize) / (1024 ** 3)
    disk_total_gb = (st.f_blocks * st.f_frsize) / (1024 ** 3)

    gpu = {"available": False}
    rc, gout = _run_cmd(
        ["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw", "--format=csv,noheader,nounits"],
        timeout=2.0,
    )
    if rc == 0 and gout.strip():
        parts = [p.strip() for p in gout.strip().splitlines()[0].split(",")]
        if len(parts) >= 6:
            gpu = {
                "available": True,
                "name": parts[0],
                "temp_c": int(float(parts[1])),
                "util_pct": int(float(parts[2])),
                "vram_used_mb": int(float(parts[3])),
                "vram_total_mb": int(float(parts[4])),
                "power_w": float(parts[5]),
            }

    # Command arguments can contain entire prompts. Metrics need only process names.
    rc, ps_out = _run_cmd(["ps", "-eo", "pid,pcpu,pmem,comm"], timeout=2.0)
    procs = ps_out.splitlines() if rc == 0 else []
    heavy = []
    for ln in procs[1:]:
        low = ln.lower()
        if any(k in low for k in ["claude", "codex", "opencode", "agy", "funnel_build", "atlas_search", "rustc", "neon_"]):
            heavy.append(ln.strip()[:140])

    return {
        "ts": time.time(),
        "load": [round(load1, 2), round(load5, 2), round(load15, 2)],
        "ncpu": ncpu,
        "mem_used_gb": round(mem_used_gb, 2),
        "mem_avail_gb": round(mem_avail_gb, 2),
        "mem_total_gb": round(mem_total_gb, 2),
        "swap_used_gb": round(max(0.0, swap_total_gb - swap_free_gb), 2),
        "disk_free_gb": round(disk_free_gb, 1),
        "disk_total_gb": round(disk_total_gb, 1),
        "gpu": gpu,
        "heavy_procs": heavy[:20],
    }


def _clean_text(text: str) -> str:
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text)
    # Keep account-specific billing links out of shared dashboard screenshots.
    return re.sub(r"https://opencode\.ai/console/\S+/billing\S*", "[billing]", text)


def _text(value: Any) -> str:
    """Only extract text blocks. Do not stringify tool payloads, images or reasoning."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(b["text"] for b in value if isinstance(b, dict)
                         and b.get("type") in (None, "text", "input_text", "output_text")
                         and isinstance(b.get("text"), str))
    return ""


def _brief(text: str, width: int = 180) -> str:
    line = " ".join(_clean_text(text).split())
    if line.startswith(("{", "[{", "data:")) or re.search(r"[A-Za-z0-9+/=_-]{96}", line):
        return ""
    return line if len(line) <= width else line[:width-1] + "…"


def _tool_summary(name: str, args: Any) -> str:
    if isinstance(args, str) and args.lstrip().startswith("{"):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    if isinstance(args, dict):
        args = next((args[k] for k in ("toolSummary", "command", "cmd", "CommandLine", "file_path", "path",
                                       "AbsolutePath", "pattern", "query", "description", "message") if args.get(k)), "")
        if isinstance(args, str) and args.startswith('"'):
            try:
                args = json.loads(args)
            except ValueError:
                pass
    if isinstance(args, list) and all(isinstance(part, str) for part in args):
        args = " ".join(args)
    arg = _text(args).strip()
    if "*** Begin Patch" in arg:
        files = re.findall(r"\*\*\* (?:Update|Add|Delete) File: ([^\n\\]+)", arg)
        return "apply_patch " + (_brief(", ".join(dict.fromkeys(files))) or "edit files")
    if name == "exec":
        # Codex code mode wraps the command in JS. Show the command, never the program.
        cmd = re.search(r"""\bcmd['"]?\s*:\s*['"\x60]([^'"\x60\\\n]+)""", arg)
        helper = re.search(r"""\bload\(['"](\w+)['"]\)\)\(\s*['"\x60]?([^\n\x60]*)""", arg)
        tools = re.findall(r"\btools\.([a-zA-Z_]\w*)\(", arg)
        if cmd:
            arg = cmd[1]
        elif tools:
            arg = ", ".join(dict.fromkeys(tools))
        elif helper:
            name, arg = helper[1], helper[2] if helper[1] in ("shell", "bash", "run") else ""
        elif arg.startswith(("await ", "const ", "let ", "store(", "text(", "//")):
            arg = "code run"
    first = arg.partition("\n")[0]
    return f"{name} {_brief(first, 145)}".rstrip()


def _result_summary(text: str, code: Any = None) -> str:
    # Keep a long command from displacing every other turn in the tail.
    match = re.search(r"(?:Process exited with code|Command exited with code|Exit code:)\s*(-?\d+)", text)
    if match:
        code = int(match[1])
    prefix = "ERROR exit " + str(code) if code not in (None, 0, "0") else ""
    text = re.sub(r"(?m)^(?:Created At:|Completed At:|Command exited with code).*?$", "", text)
    text = re.split(r"(?m)^(?:Command output|Output):\s*", text, maxsplit=1)[-1].strip()
    if text.startswith("Tool is running as a background task"):
        return "Background task started"
    if text.startswith("Task: ") and (status := re.search(r"(?m)^Status: (\w+)", text)):
        return "Task " + status[1].lower()
    if not text:
        return prefix or "OK"
    lines = text.splitlines()
    first = _brief(lines[0])
    if len(lines) > 6 or not first:
        if verdict := re.search(r"(?m)^\d+ (?:passed|failed)[^\n]*", text):
            return _brief(verdict[0])
        summary = f"{len(lines):,} lines" if len(lines) > 1 else "structured output"
        return " · ".join(filter(None, (prefix or ("OK" if code == 0 else ""), summary)))
    return " · ".join(filter(None, (prefix, first, f"+{len(lines)-1} lines" if len(lines) > 1 else "")))


def _user_request(text: str) -> str:
    if "<USER_REQUEST>" in text:
        text = text.split("<USER_REQUEST>", 1)[1].split("</USER_REQUEST>", 1)[0]
    if text.startswith(("The following is a <SYSTEM_MESSAGE>", "<SYSTEM_MESSAGE>", "<ADDITIONAL_METADATA>")):
        return ""
    return text.strip().partition("\n")[0]


def _jsonl_events(obj: dict[str, Any]) -> list[str]:
    """Normalize public events without rendering raw records, prompts or private reasoning."""
    ts = obj.get("timestamp") or obj.get("created_at") or ""
    if isinstance(ts, (float, int)):
        ts = time.strftime("%H:%M:%S", time.gmtime(ts / 1000 if ts > 1e11 else ts))
    else:
        match = re.search(r"\d\d:\d\d:\d\d", str(ts))
        ts = match[0] if match else ""
    events = []

    def emit(kind: str, text: str) -> None:
        if text:
            events.append(f"{ts} [{kind}] {text}".lstrip())

    kind = obj.get("type")
    if kind in ("item.started", "item.completed"):
        # codex exec --json emits item events on stdout before a rollout is available.
        item = obj.get("item", {})
        if item.get("type") == "agent_message":
            emit("assistant", _brief(_text(item.get("text")), 240))
        elif item.get("type") == "command_execution":
            if kind == "item.started":
                emit("tool", _tool_summary("shell", item))
            else:
                emit("result", _result_summary(_text(item.get("aggregated_output")), item.get("exit_code")))
    elif kind in ("response_item", "event_msg"):
        # Codex rollouts. item_completed mirrors response_item and can include opaque state.
        item = obj.get("payload") or {}
        event = item.get("type")
        if event == "message" and item.get("role") == "assistant" and item.get("phase") != "analysis":
            emit("assistant", _brief(_text(item.get("content")), 240))
        elif event == "agent_message":
            emit("assistant", _brief(_text(item.get("message")), 240))
        elif event in ("function_call", "custom_tool_call"):
            emit("tool", _tool_summary(item.get("name", "tool"), item.get("arguments") or item.get("input")))
        elif event in ("function_call_output", "custom_tool_call_output"):
            emit("result", _result_summary(_text(item.get("output"))))
        elif event == "exec_command_end":
            emit("result", _result_summary(_text(item.get("aggregated_output")), item.get("exit_code")))
    elif kind in ("assistant", "user") and isinstance(obj.get("message"), dict):
        blocks = obj["message"].get("content", [])
        if isinstance(blocks, str) and kind == "assistant":
            for line in blocks.splitlines():
                emit("assistant", _brief(line, 240))
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                emit("tool", _tool_summary(block.get("name", "tool"), block.get("input")))
            elif block.get("type") == "tool_result":
                emit("result", ("ERROR " if block.get("is_error") else "") + _result_summary(_text(block.get("content"))))
            elif block.get("type") == "text" and kind == "assistant":
                emit("assistant", _brief(_text(block.get("text")), 240))
    elif kind == "USER_INPUT":
        emit("user", _brief(_user_request(_text(obj.get("content")))))
    elif kind == "GENERIC":
        emit("result", _result_summary(_text(obj.get("content")), obj.get("exit_code")))
    elif kind == "PLANNER_RESPONSE" or (kind in (None, "message") and obj.get("role") in ("assistant", "model")):
        emit("assistant", _brief(_text(obj.get("text") or obj.get("content") or obj.get("message")), 240))
        for tool in obj.get("tool_calls") or obj.get("toolCalls") or []:
            fn = tool.get("function") or tool
            emit("tool", _tool_summary(fn.get("name", "tool"), fn.get("args") or fn.get("arguments")))
    elif kind in ("text", "tool_use") and isinstance(obj.get("part"), dict):
        # opencode run --format json
        part = obj["part"]
        if kind == "text":
            emit("assistant", _brief(_text(part.get("text")), 240))
        else:
            state = part.get("state", {})
            emit("tool", _tool_summary(part.get("tool", "tool"), state.get("input")))
            if state.get("output"):
                emit("result", _result_summary(_text(state["output"])))
    return events


def _record_events(record: str | bytes) -> list[str]:
    try:
        return _jsonl_events(json.loads(record))
    except (ValueError, AttributeError, TypeError, OverflowError, OSError, RecursionError):
        return []  # Partial writes and malformed provider records.


def _tail_text_file(path: Path, max_lines: int) -> tuple[list[str], int, float]:
    try:
        with path.open("rb") as f:
            st = os.fstat(f.fileno())
            start = max(0, st.st_size - (512_000 if max_lines > 25 else 128_000))
            f.seek(start)
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return [], 0, 0.0
    events = []
    prompt = False
    for line in lines[1 if start else 0:]:
        line = _clean_text(line).strip()
        if line == "user":
            prompt = True
        if line in ("codex", "exec", "assistant", "tokens used"):
            prompt = False
            continue
        if prompt or not line:
            continue
        if line.startswith(("{", "[{")):
            events.extend(_record_events(line))
        elif brief := _brief(line, 240):
            events.append(brief)
    return events[-max_lines:], st.st_size, st.st_mtime


def _tail_jsonl(path: Path, max_lines: int) -> tuple[list[str], int, float]:
    # Walk bounded blocks backwards. A giant tool record or a quiet session
    # must not make every dashboard poll read the entire history.
    events = []
    try:
        with path.open("rb") as f:
            stat = os.fstat(f.fileno())
            pos = stat.st_size
            stop = max(0, pos - (4_194_304 if max_lines > 25 else 1_048_576))
            carry = b""
            while pos > stop and len(events) < max_lines:
                n = min(pos - stop, 65536)
                pos -= n
                f.seek(pos)
                records = (f.read(n) + carry).split(b"\n")
                carry = records.pop(0) if pos else b""
                for record in reversed(records):
                    if not record:
                        continue
                    for line in reversed(_record_events(record)):
                        if not events or line != events[-1]:
                            events.append(line)
                    if len(events) >= max_lines:
                        break
            return events[:max_lines][::-1], stat.st_size, stat.st_mtime
    except OSError:
        return [], 0, 0.0


def _newest_claude_jsonl(project_dir: str) -> Path | None:
    """Resolve each request independently so a restart can change the session ID."""
    newest = None
    try:
        with os.scandir(project_dir) as entries:
            for entry in entries:
                try:
                    if not entry.name.endswith(".jsonl") or not entry.is_file(follow_symlinks=False):
                        continue
                    key = (entry.stat(follow_symlinks=False).st_mtime_ns, entry.path)
                except OSError:
                    continue  # A session rotated during the scan.
                if newest is None or key > newest:
                    newest = key
    except OSError:
        return None
    return Path(newest[1]) if newest else None


def _recent_files(root: Path, pattern: str, now: float) -> list[tuple[float, Path]]:
    files = []
    for path in root.glob(pattern):
        try:
            mtime = path.stat().st_mtime
            if now - mtime <= RECENT_SECONDS and not path.is_symlink() and path.is_file():
                files.append((mtime, path))
        except OSError:
            continue
    return sorted(files, reverse=True)


def _role(line: str) -> str:
    # Extract only the name, never the task itself. A prompt may have **Markdown** around it.
    line = line.strip(" #*_").replace("**", "")
    match = re.match(r"(?i)(?:you are (?:the )?|role:\s*|agent:\s*|(?=astra[-_]))[\x60\"']?"
                     r"([a-z][\w-]*(?: #\d+\w*)?)", line)
    return match[1][:80] if match and match[1].lower() not in ("a", "an", "the", "astra", "codex") else ""


def _assigned_workspace(text: str) -> str:
    """Take an explicit work assignment, never a path cited as a reference."""
    match = re.search(
        r"(?i)\b(?:work(?:ing)?(?: only)? (?:in|under|from|at)|"
        r"(?:work(?:ing)?[ _-]?(?:dir(?:ectory)?|space|tree|folder)|cwd|output dir(?:ectory)?)"
        r"\s*(?:is|[:=]))[\s*\x60'\"]*(/tmp/w6_out/[\w-]+)(?=[/\s*\x60'\".,]|$)", text)
    return match[1] if match else ""


def _session_header(path: Path) -> tuple[str, str, str]:
    """Find the first task, skipping Codex's AGENTS.md and environment preamble."""
    cwd = model = role = ""
    try:
        with path.open("rb") as f:
            for _ in range(64):
                if f.tell() >= 512_000:
                    break
                line = f.readline(512_000)
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(obj, dict):
                    continue
                item = obj.get("payload", obj)
                if not isinstance(item, dict):
                    continue
                kind = obj.get("type")
                # Neon subagents may start with only a launch assignment and tool
                # events, without a USER_INPUT or a local worker process.
                if kind == "SYSTEM_MESSAGE":
                    assignment = _text(obj.get("content"))
                    workspace = _assigned_workspace(assignment)
                    first = assignment.removeprefix("<SYSTEM_MESSAGE>").strip().partition("\n")[0]
                    assigned_role = _role(first)
                    if assigned_role.lower().startswith(("neon-", "neon_", "pss-", "bitfs-")):
                        role = assigned_role
                    if workspace:
                        return workspace, model, role
                    continue
                if kind in ("session_meta", "turn_context"):
                    if isinstance(item.get("cwd"), str):
                        cwd = item["cwd"]
                    if isinstance(item.get("model"), str):
                        model = item["model"]
                    continue
                if kind == "USER_INPUT":
                    content = _text(obj.get("content"))
                    prompt = _user_request(content)
                    if prompt:
                        cwd = cwd or _assigned_workspace(content)
                elif kind == "user" and isinstance(obj.get("message"), dict):
                    prompt = _text(obj["message"].get("content")).strip()
                elif item.get("role") == "user" or item.get("type") == "user_message":
                    prompt = _text(item.get("content") or item.get("message")).strip()
                else:
                    continue
                if not prompt or prompt.startswith(("# AGENTS.md", "<environment_context>", "<permissions ")):
                    continue
                role = _role(prompt.partition("\n")[0]) or role
                break
    except OSError:
        pass
    return cwd, model, role


def _codex_finished(path: Path) -> bool:
    # A final answer can be newer than a running command in another workspace.
    try:
        with path.open("rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 65_536))
            for line in reversed(f.read().splitlines()):
                try:
                    item = json.loads(line).get("payload", {})
                    if item.get("type") == "task_started":
                        return False
                    if item.get("type") in ("task_complete", "turn_aborted", "task_failed") or item.get("phase") == "final_answer":
                        return True
                except (ValueError, AttributeError, RecursionError):
                    continue
    except OSError:
        pass
    return False


def _label(worker: str, stem: str, model: str) -> str:
    stem = re.sub(r"^w\d+[_-]", "", stem, flags=re.I)
    if worker == "claude":
        if stem in ("gpu_drypocket", "opus_seam1_drypocket"):
            return "Opus-Seam1-PreTilt"
        if stem == "opus_c4_orbit":
            return "Opus-OrbitLadder"
    words = {"gpu": "GPU", "cpu": "CPU", "hp": "HP", "gcp": "GCP", "pu": "PU", "ui": "UI",
             "bitfs": "BitFS", "slbb": "SLBB", "polefix": "PoleFix",
             "hoverpin": "HoverPin", "drypocket": "DryPocket", "pretilt": "PreTilt", "dash": "Dashboard",
             "opencode": "OpenCode", "pulaunch": "PuLaunch", "orbitladder": "OrbitLadder"}

    def title(part: str) -> str:
        if re.fullmatch(r"c\d+(?:c\d+)*", part, re.I):
            return part.upper()
        if re.fullmatch(r"v\d+", part):
            return part
        return words.get(part.lower(), part[:1].upper() + part[1:])

    parts = [title(s) for s in re.split(r"[^a-zA-Z0-9]+", stem) if s]
    prefix = {"claude": next((m for m in ("Opus", "Sonnet", "Haiku") if m.lower() in model.lower()), "Claude"),
              "codex": "Astra" if "astra" in model.lower() else "Codex", "opencode": "OpenCode"}[worker]
    if not parts or parts[0] not in ("Astra", "Codex", "Opus", "Claude", "Sonnet", "Haiku", "OpenCode"):
        parts.insert(0, prefix)
    return "-".join(parts)[:80]


def _agent(aid: str, worker: str, name: str, *, cwd: str = "", model: str = "", log: Path | None = None,
           transcript: Path | None = None, status: str = "running", mtime: float = 0) -> dict[str, Any]:
    default_model, color = PROVIDERS.get(worker, (worker.upper(), "#38bdf8"))
    return {"id": aid, "worker": worker, "name": name, "model": model or default_model, "color": color,
            "worktree": cwd, "demo_folder": re.sub(r"^w\d+_", "", Path(cwd).name),
            "log": log, "transcript": transcript, "status": status, "mtime": mtime}


def _readlink(path: Path) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return ""


def _stdout_log(proc: Path) -> Path | None:
    for fd in ("1", "2"):
        target = _readlink(proc / "fd" / fd)
        # Never block the HTTP worker on a pipe, terminal or socket.
        if target.startswith("/") and not target.startswith(("/dev/", "/proc/", "/sys/")):
            path = Path(target)
            if path.is_file() and not path.is_symlink():
                return path
    return None


def _codex_launch(proc: Path, log: Path | None, argv: list[str]) -> tuple[str, str]:
    # A new exec may not have a rollout yet. Retain only an assigned name
    # from its inline prompt or the first user line of the launch log.
    def task_name(line: str) -> str:
        role = _role(line[:200].partition("\n")[0])
        return role if role.startswith(("Astra-", "Astra_", "Codex-")) else ""

    role = next(filter(None, map(task_name, argv[1:])), "")
    # Different exec jobs often share one cwd. An open rollout or the CLI's
    # session ID in the launcher log is stronger evidence than a timestamp.
    try:
        for fd in (proc / "fd").iterdir():
            path = Path(_readlink(fd))
            if path.is_relative_to(CODEX_SESSIONS) and path.match("rollout-*.jsonl"):
                return path.stem, role
    except OSError:
        pass
    if log:
        try:
            with log.open("rb") as f:
                header = _clean_text(f.read(4096).decode(errors="replace"))
            session = re.search(r"(?m)^session id:\s*([\w-]+)", header)
            prompt = re.search(r"(?m)^user\r?\n([^\r\n]+)", header)
            if prompt and not role:
                role = task_name(prompt[1])
            return session[1] if session else "", role
        except OSError:
            pass
    return "", role


def _worker_command(argv: list[str]) -> tuple[str, str] | None:
    if not argv:
        return None
    exe = Path(argv[0]).name
    args = argv[1:]
    if exe in ("node", "bun") and args:
        exe = Path(args.pop(0)).name.removesuffix(".js")
    if exe == "claude":
        if not any(a in ("-p", "--print") for a in args):
            return None
    elif exe in ("codex", "opencode"):
        command = "exec" if exe == "codex" else "run"
        if next((a for a in args if a in ("app-server", "serve", "exec", "run")), None) != command:
            return None
    else:
        return None
    model = ""
    for i, arg in enumerate(args):
        if arg in ("--model", "-m") and i+1 < len(args):
            model = args[i+1]
            break
        if arg.startswith(("--model=", "-m=")):
            model = arg.split("=", 1)[1]
            break
    return exe, model


def _astra_worktree(cwd: str) -> str:
    # A worker can be launched from a subdirectory such as .../w6_astra_*/venturi.
    return next((part for part in reversed(Path(cwd).parts) if part.startswith("w6_astra_")), "")


def _claude_launch(proc: Path, argv: list[str], project: Path, claimed: set[Path]) -> tuple[Path | None, str]:
    """Match a live `claude -p` worker to its own role and transcript when multiple workers share one cwd."""
    def task_name(text: str) -> str:
        role = _role(text[:200].partition("\n")[0])
        return role if role.startswith(("Opus-", "Claude-", "Sonnet-", "Haiku-")) else ""

    role = next(filter(None, map(task_name, argv[1:])), "")
    try:
        for fd in (proc / "fd").iterdir():
            path = Path(_readlink(fd))
            if path.is_relative_to(project) and path.suffix == ".jsonl":
                t_role = _session_header(path)[2]
                return path, role or (t_role if t_role.startswith(("Opus-", "Claude-", "Sonnet-", "Haiku-")) else "")
    except OSError:
        pass
    if project.is_dir():
        candidates = []
        try:
            for p in project.glob("*.jsonl"):
                try:
                    candidates.append((p.stat().st_mtime, p))
                except OSError:
                    continue
        except OSError:
            pass
        candidates.sort(reverse=True)
        # Prefer newest unclaimed transcript whose header role matches this worker's argv role.
        if role:
            for _, p in candidates:
                if p in claimed:
                    continue
                if _session_header(p)[2] == role:
                    return p, role
            for _, p in candidates:
                if _session_header(p)[2] == role:
                    return p, role
        # Fallback: newest unclaimed transcript in the project dir.
        for _, p in candidates:
            if p not in claimed:
                t_role = _session_header(p)[2]
                return p, role or (t_role if t_role.startswith(("Opus-", "Claude-", "Sonnet-", "Haiku-")) else "")
    return None, role


def _live_workers() -> list[dict[str, Any]]:
    workers = {}
    parents = {}
    launchers = set()
    claimed_claude: set[Path] = set()
    for proc in PROC_ROOT.glob("[0-9]*"):
        try:
            with (proc / "cmdline").open("rb") as f:
                argv = f.read(131072).decode(errors="replace").rstrip("\0").split("\0")
        except OSError:
            continue  # Process exited or belongs to another user.
        command = _worker_command(argv)
        if not command:
            continue
        worker, model = command
        if Path(argv[0]).name in ("node", "bun"):
            launchers.add(proc.name)
        cwd = _readlink(proc / "cwd")
        log = _stdout_log(proc)
        stem = log.stem if log else Path(cwd).name
        if worker == "codex":
            stem = _astra_worktree(cwd) or stem
        if worker == "claude" and (Path(cwd).name.startswith("w6_opus_") or Path(cwd).name == "gpu_drypocket"):
            stem = Path(cwd).name
        a = _agent(f"{worker}-{proc.name}", worker, _label(worker, stem, model), cwd=cwd, model=model, log=log)
        if worker == "claude" and cwd:
            project = CLAUDE_PROJECTS / cwd.replace("/", "-").replace("_", "-")
            transcript, role = _claude_launch(proc, argv, project, claimed_claude)
            if transcript:
                a["transcript"] = transcript
                claimed_claude.add(transcript)
            if role:
                a["name"] = a["role"] = role
        elif worker == "codex":
            a["session_id"], role = _codex_launch(proc, log, argv)
            if role:
                a["name"] = a["role"] = role
        workers[proc.name] = a
        try:
            status = (proc / "status").read_text()
            if re.search(r"(?m)^State:\s*[TtZX]\b", status):
                a["status"] = "stopped"
            parent = re.search(r"(?m)^PPid:\s*(\d+)", status)
            if parent:
                parents[proc.name] = parent[1]
        except OSError:
            pass
    # npm launchers can remain as node .../codex.js exec beside the native child.
    wrappers = {parent for pid, parent in parents.items() if parent in launchers
                and workers[parent]["worker"] == workers[pid]["worker"]
                and workers[parent]["log"] == workers[pid]["log"]}
    return [workers[pid] for pid in sorted(workers, key=int) if pid not in wrappers]


def _legacy_agents() -> list[dict[str, Any]]:
    now = time.time()
    agents = _live_workers()
    codex = [a for a in agents if a["worker"] == "codex"]
    for mtime, path in _recent_files(AGY_BRAIN, "*/.system_generated/logs/transcript.jsonl", now):
        conversation = path.parents[2].name
        cwd, _, role = _session_header(path)
        if not role and Path(cwd).name.startswith("neon_"):
            names = {"pss": "PSS", "bitfs": "BitFS"}
            role = "-".join(names.get(w, w.capitalize()) for w in Path(cwd).name.split("_"))
        name = role or ("Neon-Coordinator" if not any(a["name"] == "Neon-Coordinator" for a in agents)
                        else "Neon-" + conversation[:8])
        agents.append(_agent("neon-" + conversation, "antigravity", name, cwd=cwd, transcript=path, mtime=mtime,
                             status="running" if now - mtime <= ACTIVE_SECONDS else "idle"))

    recent = {}
    for mtime, path in _recent_files(CODEX_SESSIONS, "????/??/??/rollout-*.jsonl", now):
        fresh = now - mtime <= ACTIVE_SECONDS
        match = next((a for a in codex if a["session_id"] and
                      (path.stem == a["session_id"] or path.stem.endswith("-" + a["session_id"]))), None)
        cwd, model, role = _session_header(path)
        if not (cwd or role or match):
            continue  # Empty or partially written session header.
        active = fresh and not _codex_finished(path)
        if not match and active and cwd:
            candidates = [a for a in codex if not a["session_id"] and a["worktree"] == cwd]
            match = next((a for a in candidates if role and a.get("role") == role), None)
            if not match:
                match = next((a for a in candidates if not a.get("role") or not role), None)
        if match:
            match.update(transcript=path, mtime=mtime)
            # Prefer the assigned task over an abbreviated worktree. In a
            # shared cwd a named launcher log can also identify a specific pass.
            if role and (_astra_worktree(cwd) or not match["log"]
                         or not match["log"].stem.startswith(("astra_", "codex_"))):
                match["name"] = role
            if role:
                match["role"] = role
            if match["model"] == "codex" and model:
                match["model"] = model
            codex.remove(match)
            continue
        name = role or _label("codex", _astra_worktree(cwd) or Path(cwd).name or path.stem[-8:], model)
        a = _agent("codex-" + path.stem, "codex", name, cwd=cwd, model=model, transcript=path,
                   mtime=mtime, status="running" if active else "done")
        if active:
            agents.append(a)
        else:
            recent.setdefault(name, a)

    # Only collapse repeated *past* runs of a Codex job. A role, worktree or
    # log name is never a live identity: distinct PIDs/sessions get cards.
    names = {a.get("role") or a["name"] for a in agents if a["worker"] == "codex"}
    agents.extend(a for name, a in recent.items() if name not in names)
    if agents:
        live_names = Counter(a["name"] for a in agents if a["status"] == "running")
        for a in agents:
            if a["status"] == "running" and (live_names[a["name"]] > 1 or a["name"] in ("Astra", "Codex")):
                a["name"] += " · " + a["id"].rsplit("-", 1)[-1][-8:]
        # Group live providers in stable process order so log writes don't
        # move cards under the pointer. History follows, newest first.
        providers = tuple(PROVIDERS)
        return sorted(agents, key=lambda a: (0, providers.index(a["worker"])) if a["status"] == "running"
                      else (1, -a["mtime"]))

    for aid, name, sha, cwd, source in WAVE6_WINNERS:
        if aid.startswith("neon_"):
            path = AGY_BRAIN / source / ".system_generated/logs/transcript.jsonl"
            winner = _agent(aid, "antigravity", name, cwd=cwd, transcript=path, status="done")
        else:
            winner = _agent(aid, "codex", name, cwd=cwd, model="gpt-6.3-astra",
                            log=Path("/tmp/w6_logs") / source, status="done")
        winner.update(merged_commit=sha, completed=True)
        agents.append(winner)
    return agents


def _timestamp(value) -> float:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, TypeError, OverflowError):
        return 0


def _opencode_sessions(now):
    # Only session metadata for this workspace, never prompts, parts or tools.
    workspace = str(Path(__file__).resolve().parents[3])
    try:
        db = sqlite3.connect(OPENCODE_DB.as_uri() + "?mode=ro", uri=True, timeout=.1)
        try:
            rows = db.execute("""
                SELECT id, title, json_extract(model,'$.id'), time_busy, time_idle,
                       idle_outcome, time_updated
                FROM session_v2 WHERE (directory=? OR directory LIKE ?)
                  AND time_archived IS NULL AND time_updated >= ?
                ORDER BY time_updated DESC LIMIT 20
            """, (workspace, workspace + "/%", (now - RECENT_SECONDS) * 1000)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return
    for sid, title, model, busy, idle, outcome, updated in rows:
        running = (busy or 0) > (idle or 0)
        status = "running" if running else ("failed" if outcome in ("failed", "error") else "done")
        stamp = (updated if running else idle or updated) / 1000
        a = _agent("oc-" + sid, "opencode", _brief(title or sid, 120), model=model,
                   status=status, mtime=stamp)
        a.update(summary=f"{model or 'OpenCode'} · {status} · {a['name']}",
                 elapsed_s=max(0, (now if running else stamp) - busy / 1000) if busy else None)
        yield a


def _queue_activity(now):
    try:
        q = json.loads(QUEUE_STATUS.read_text())
    except (OSError, ValueError):
        return
    if not isinstance(q, dict):
        return
    updated = _timestamp(q.get("updated_at"))
    for key in ("current_job", "completed", "failed", "queued"):
        jobs = [q.get(key)] if key == "current_job" else q.get(key)
        if not isinstance(jobs, list):
            continue
        for job in reversed(jobs):
            if isinstance(job, str):
                job = {"name": Path(job).stem}
            if not isinstance(job, dict) or not job.get("name"):
                continue
            start = _timestamp(job.get("started_at"))
            finish = _timestamp(job.get("finished_at"))
            stamp = finish or updated or start
            if now - stamp > RECENT_SECONDS:
                continue
            rc = job.get("exit_code", job.get("returncode"))
            if key == "queued":
                status = "queued"
            elif key == "current_job" and not finish:
                status = "running" if (q.get("state") not in ("drained", "stopped")
                                       and (now - stamp < ACTIVE_SECONDS or
                                            (PROC_ROOT / str(job.get("pid")) / "cmdline").is_file())) else "stopped"
            else:
                status = "failed" if key == "failed" or rc else "done"
            log = Path(str(job.get("log") or ""))
            if log.parent != W6_LOGS or log.is_symlink() or not log.is_file():
                log = None
            name = str(job["name"])
            a = _agent("gpu-" + name, "gpu", name, status=status, mtime=stamp, log=log)
            a.update(summary=f"{name} · {status}" + (f" · exit {rc}" if rc is not None else ""),
                     elapsed_s=max(0, now-start) if status == "running" and start else job.get("elapsed_s"),
                     pid=job.get("pid"))
            yield a


def _progress_ticks(now):
    try:
        with ASTRA_PROGRESS.open("rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 128_000))
            text = f.read().decode(errors="replace")
    except OSError:
        return
    for section in re.split(r"(?m)^## ", text)[1:]:
        header, _, body = section.partition("\n")
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d) UTC — (tick \d+.*)", header, re.I)
        if m and (stamp := _timestamp(m[1] + "+00:00")) >= now - RECENT_SECONDS:
            a = _agent(f"tick-{int(stamp)}", "codex", "Astra · " + m[2], model="Astra",
                       status="done", mtime=stamp)
            a["summary"] = _brief(body.strip() or header, 400)
            yield a


def _process_activity(now):
    for proc in PROC_ROOT.glob("[0-9]*"):
        try:
            argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
            exe = Path(argv[0]).name
            if exe.startswith("python"):
                exe = next((Path(s).name for s in argv[1:] if not s.startswith("-")), "")
            if exe not in ("atlas_search", "venturi_cli.py", "gpu_queue_runner.py",
                            "agent_dashboard.py", "oss2_gpu_sidecar.py", "oss2_gpu_sidecar"):
                continue
            stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            elapsed = time.clock_gettime(time.CLOCK_BOOTTIME) - int(stat[19]) / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError, IndexError):
            continue
        log = _stdout_log(proc)
        if log and (log.parent != W6_LOGS or log.stem == "agent_dashboard"):
            log = None
        a = _agent("pid-" + proc.name, "venturi", exe, log=log, mtime=now - elapsed)
        a.update(pid=int(proc.name), elapsed_s=elapsed, summary=f"{exe} · PID {proc.name}")
        yield a


def _discover_agents() -> list[dict[str, Any]]:
    now = time.time()
    legacy = _legacy_agents()
    recent = []
    logs = {a["log"] for a in legacy if a.get("log")}
    ids, pids = set(), set()
    for source in (_queue_activity, _process_activity, _opencode_sessions, _progress_ticks):
        for a in source(now):
            if a["id"] in ids or a.get("log") in logs or a.get("pid") in pids:
                continue
            ids.add(a["id"])
            if a.get("log"):
                logs.add(a["log"])
            if a.get("pid") and a["status"] == "running":
                pids.add(a["pid"])
            recent.append(a)
    for stamp, log in _recent_files(W6_LOGS, "*.log", now):
        if log in logs or log.stem == "agent_dashboard":
            continue
        a = _agent("log-" + log.stem, "venturi", log.stem, log=log, status="done", mtime=stamp)
        a["summary"] = log.stem
        recent.append(a)
    if not recent:
        return legacy
    return sorted(recent + legacy, key=lambda a: (a["status"] != "running", -a["mtime"]))


def _agent_log(agent: dict[str, Any], limit: int) -> tuple[list[str], int, float, str]:
    lines, size, mtime = [], 0, 0.0
    if agent.get("transcript"):
        lines, size, mtime = _tail_jsonl(Path(agent["transcript"]), limit)
    if not lines and agent.get("log"):
        lines, size, mtime = _tail_text_file(Path(agent["log"]), limit)
    status = agent.get("status") or ("done" if size else "idle")
    if agent.get("summary"):
        return lines or [agent["summary"]], size, agent["mtime"], status
    if not agent.get("completed") and status == "done":
        if lines and re.search(r"usage limit reached|limit is used up|balance is empty", lines[-1], re.I):
            status = "limited"
        elif "flagged for possible cybersecurity risk" in "\n".join(lines).lower():
            status = "flagged"
    return lines, size, mtime, status


def _git_worktree_info(wt: str) -> dict[str, Any]:
    if not os.path.isdir(wt):
        return {"commits": [], "dirty": [], "new_commit_count": 0}
    rc, log_out = _run_cmd(["git", "-C", wt, "log", f"{BASE_SHA}..HEAD", "--oneline", "-n", "10"], timeout=2.0)
    commits = [ln.strip() for ln in log_out.splitlines() if ln.strip()] if rc == 0 else []
    rc2, st_out = _run_cmd(["git", "--no-optional-locks", "-C", wt, "status", "--short", "--branch"], timeout=2.0)
    status = st_out.splitlines() if rc2 == 0 else []
    branch = status[0].removeprefix("## ").split("...")[0] if status else ""
    return {"commits": commits, "dirty": [ln.strip() for ln in status[1:13]], "new_commit_count": len(commits),
            "branch": branch}


def _read_agents() -> list[dict[str, Any]]:
    out = []
    now = time.time()
    seen_worktrees = set()
    for a in _discover_agents():
        # Attribute a shared worktree's changes to its current lead only.
        wt = a["worktree"]
        git_info = ({"commits": [], "dirty": [], "new_commit_count": 0}
                    if not wt or wt in seen_worktrees else _git_worktree_info(wt))
        seen_worktrees.add(wt)
        tail, size, mtime, status = _agent_log(a, 25)
        if a.get("completed"):
            # Keep accepted results short. The expanded log still reads the original source.
            sha = a["merged_commit"]
            result = a["name"].split(" — ")[-1]
            if sha:
                commit = next((c for c in git_info["commits"] if c.startswith(sha)), None)
                tail = ["Merged " + (commit or sha + " · " + result)]
            else:
                tail = ["Completed · " + result]

        card = {key: a[key] for key in ("id", "worker", "name", "model", "color", "worktree", "demo_folder")}
        # Keep matching hints only until the replay scan. Never serialize a log path.
        card["_role"] = a.get("role", "")
        card["_log_stem"] = a["log"].stem if a.get("log") else ""
        card.update(git_info, branch=git_info.get("branch") or Path(wt).name, status=status,
                    elapsed_s=a.get("elapsed_s"),
                    flagged=status == "flagged", log_bytes=size, tail=tail,
                    age_s=max(0, round(now - mtime, 1)) if mtime else None)
        out.append(card)
    return out


EDITED_MARKERS = (
    "diagnostic", "poked", "edited", "t0_", "puspeed_to_bowser2", "puspeed_return_to_bowser2",
    "m2_t0", "sw_example", "db_uploaded", "seed_contact", "/funnel_demos/",
)


def _provenance(path: Path, *, power_on: bool) -> dict[str, str]:
    if not power_on:
        if path.name == BITFS_LINK4D_SW_GOLDEN:
            return {"provenance": "edited", "provenance_label": "LINK 4D .ST · 0 RAM EDITS"}
        if path.name.startswith(("chain_frame0_real_", "demo_bitfs_frame0_real_")):
            return {"provenance": "edited", "provenance_label": "FRAME-0 .ST · 0 RAM EDITS"}
    edited = {"provenance": "edited", "provenance_label": "EDITED SAVE STATE"}
    name = str(path).lower()
    # Match 0214 as a diagnostic tag, leaving the verified tyler0214 pose intact.
    if (not power_on or path.name in (*C5_FATAL, C5_SAFE) or re.search(r"(?:^|[/_\-])0214_", name)
            or any(marker in name for marker in EDITED_MARKERS)):
        return edited

    # Accept both movie.m64.meta.json and movie.meta.json. Fail closed on unreadable metadata.
    for sidecar in (path.with_name(path.name + ".meta.json"), path.with_suffix(".meta.json")):
        try:
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return edited
        if (not isinstance(meta, dict) or meta.get("edited") is True or meta.get("diagnostic") is True
                or meta.get("diagnostic_only") is True or str(meta.get("legality")).upper() == "DIAGNOSTIC_ONLY"):
            return edited
    return {"provenance": "frame0", "provenance_label": "FRAME-0"}


def _demo_sidecar(path: Path) -> dict[str, Any]:
    """Read display metadata only. Live exports can be missing or mid-write."""
    sidecar = path.with_suffix(".json")
    try:
        if sidecar.is_symlink() or not sidecar.is_file():
            return {}
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}

    fields: dict[str, Any] = {}
    for key, label in (("funnel_title", "title"), ("funnel_what", "desc")):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            fields[key] = fields[label] = value.strip()
    phases = data.get("phases")
    if phases is None and "in_funnel_start" in data:
        phases = {"before_end": data.get("in_funnel_start"), "inside_end": data.get("in_funnel_end"),
                  "after_end": data.get("total_frames")}
    if isinstance(phases, dict):
        keys = ("before_end", "inside_end", "after_end")
        ends = [phases.get(key) for key in keys]
        if all(type(n) is int for n in ends) and 0 <= ends[0] < ends[1] <= ends[2]:
            fields["phases"] = dict(zip(keys, ends))
    return fields


def _replay_track(*labels: str) -> str:
    """Use explicit course names first. W6 also contains non-BitFS work."""
    text = " ".join(labels).lower()
    if "pss" in text or "secret slide" in text or "secret_slide" in text:
        return "pss"
    if ("bitfs" in text or "fire sea" in text or
            re.search(r"seam[123]|sublava|abovelava|squish|slbb|funnel_demos|heart_hp_seed|"
                      r"negcancel|drypocket|stage0|bowser2|bully[_ -]?27|v8_frontier_exports|"
                      r"mouth_\d+|demo_c5dry_safe|frame0_negpin|gpu_pipe_needles", text)):
        return "bitfs"
    return ""


def _parse_m64_header(path: Path) -> dict[str, Any]:
    stat = path.stat()
    size = stat.st_size
    inputs = max(0, (size - 1024) // 4)
    rom = "jp"
    has_inputs = False
    power_on = False
    try:
        with open(path, "rb") as f:
            hdr = f.read(1024)
        if len(hdr) >= 0xEA and hdr[:4] == b"M64\x1a":
            hdr_inputs = struct.unpack_from("<I", hdr, 0x18)[0]
            # A live export may have written its header before all its pads.
            has_inputs = 0 < hdr_inputs <= inputs
            power_on = struct.unpack_from("<H", hdr, 0x1C)[0] == 2 and has_inputs
            if 0 < hdr_inputs <= inputs + 5:
                inputs = hdr_inputs
            country = struct.unpack_from("<H", hdr, 0xE8)[0]
            crc = struct.unpack_from("<I", hdr, 0xE4)[0]
            if country == 0x0045 or crc == 0x635A2BFF:
                rom = "us"
            elif country == 0x004A or crc == 0x4EAA3D0E:
                rom = "jp"
            elif "us" in path.name.lower() and "jp" not in path.name.lower():
                rom = "us"
    except Exception:
        pass

    provenance = _provenance(path, power_on=power_on)
    name = path.name.lower()
    track = _replay_track(str(path))
    start = 0
    if path.name in CURATED_STARTS and provenance["provenance"] == "frame0" and inputs > CURATED_STARTS[path.name]:
        start = CURATED_STARTS[path.name]
    elif (path.is_relative_to(W6_ROOT) or track) and provenance["provenance"] == "frame0" and inputs > 3100:
        if path.name == HEART_SEED and inputs > 3800:
            start = 3800  # Show the approach to the Spinning Heart at f3830.
        else:
            # At 3000 the area is still loading. Long runs can skip straight to the finale.
            start = min(inputs - 250, MAX_START_FRAME) if inputs > 5000 else 3100

    # Smart human-readable title + description
    if path.name in DEMO_TITLES:
        title, desc = DEMO_TITLES[path.name]
    else:
        stem = path.stem.replace("_", " ").replace("-", " ")
        title = re.sub(r"\s+", " ", stem).strip()
        if track == "bitfs" and ("cancel" in name or "728" in name or
                                 "bitfs" in str(path).lower() or re.match(r"^v\d+_", name)):
            title = f"BitFS 0×A — {title}"
        desc = f"{rom.upper()} · {inputs:,} frames · {path.parent.name}/{path.name}"

    curated_sub = CURATED_SUBTITLES.get(path.name)
    out = {
        **provenance,
        "kind": "m64",
        "track": track,
        "name": path.name,
        "title": title,
        "desc": desc.removeprefix("Frame-0 "),  # Only the live badge should claim provenance.
        "path": str(path),
        "size_kb": round(size / 1024, 1),
        "has_inputs": has_inputs,
        "inputs": inputs,
        "rom": rom,
        "start": start,
        "mtime": stat.st_mtime,
        **_demo_sidecar(path),
    }
    if curated_sub and not out.get("funnel_what"):
        out["funnel_what"] = curated_sub
    return out


def _cache_stem(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", path.stem)[:40]


def _portable_st_path(m64_path: Path, frame: int, rom: str, *, safe: bool = False) -> Path:
    st_stat = m64_path.stat()
    key = hashlib.sha1(f"{m64_path.resolve()}:{st_stat.st_mtime_ns}:{st_stat.st_size}:{frame}:{rom}".encode()).hexdigest()[:12]
    suffix = "_safe" if safe else ""
    build = PORT_IDS[HEADLESS[rom]].hex()[:12]
    return ST_CACHE_DIR / f"{_cache_stem(m64_path)}_{build}_{key}_f{frame}{suffix}.st"


def _cached_state_frame(st_path: Path, requested_frame: int) -> int:
    meta_path = st_path.with_suffix(".meta.json")
    try:
        meta = json.loads(meta_path.read_text())
        sf = meta.get("state_frame")
        if isinstance(sf, int) and not isinstance(sf, bool) and 0 <= sf <= requested_frame:
            return sf
    except (OSError, ValueError, TypeError):
        pass
    return requested_frame


def _snapshot_status(data: bytes) -> str | None:
    """Return playable, transition (download only), or None for invalid data."""
    if data.startswith(b"SM64VISU") and len(data) >= 44:
        stack, heap = struct.unpack_from("<II", data, 32)
        if struct.unpack_from("<I", data, 8)[0] == 1 and len(data) == 44 + stack + heap:
            return "playable"
        return None

    # SM64PORT v1 has no overall size field. Walk every variable and heap
    # block, including its relocation table, to reject short writes.
    if len(data) < 48 or data[:8] != b"SM64PORT":
        return None
    version, build = struct.unpack_from("<II", data, 8)
    tables, variables, blocks = struct.unpack_from("<III", data, 36)
    if version not in (1, 2) or build > 3 or not variables:
        return None
    if version == 2 and (len(data) < 52 or struct.unpack_from("<I", data, 48)[0] > blocks):
        return None
    status = "playable"
    offset = 52 if version == 2 else 48
    area_index = {0x5E5362C9: 392, 0x9AA3634B: 396, 0x30B5EFD8: 397}.get(tables)
    for index in range(variables + blocks):
        if offset + 8 > len(data):
            return None
        size, relocations = struct.unpack_from("<II", data, offset)
        # A null area during the warp is safe to download but hangs on step.
        if index == area_index and data[offset + 8:offset + 12] == bytes(4):
            status = "transition"
        offset += 8 + size + 4 * relocations
    return status if offset == len(data) else None


def _current_portable(data: bytes, rom: str | None = None) -> bool:
    if len(data) < 48 or not data.startswith(b"SM64PORT"):
        return False
    code = struct.unpack_from("<I", data, 12)[0]
    return (code < len(PORT_IDS) and (rom is None or code == HEADLESS[rom])
            and data[16:36] == PORT_IDS[code])


def _cached_portable(path: Path, rom: str) -> bool:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return False
    return _current_portable(data, rom) and _snapshot_status(data) is not None


def _refresh_wasm_cache() -> None:
    # export_portable_st.mjs otherwise uses this unversioned file indefinitely.
    for rom, digest in WASM_SHA256.items():
        path = ST_CACHE_DIR / f"sm64_headless.{rom}.wasm"
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            path.unlink(missing_ok=True)


def _upgrade_pair(data: bytes, movie: Path) -> bytes:
    """Migrate 2.4 headless clips. Their pads start *after* the snapshot."""
    if not data.startswith(b"SM64PORT") or _current_portable(data):
        return data
    if not _snapshot_status(data) or not movie.is_file():
        raise ValueError("Invalid or unpaired portable state")
    code = struct.unpack_from("<I", data, 12)[0]
    rom = "jp" if code >= 2 else "us"
    old_id, table, count, pool = {
        "jp": ("4691edd2797d6d962fbf0d958eebdfe9af6511f5", 0x5E5362C9, 744, 381),
        "us": ("897378b4ea1065e645be067fd130483837aa72a1", 0xAE297C08, 753, 386),
    }[rom]
    if (data[8:44] != struct.pack("<II20sII", 1, HEADLESS[rom], bytes.fromhex(old_id), table, count)):
        # Only a genuine power-on movie can be regenerated without its start state.
        if _parse_m64_header(movie)["provenance"] == "frame0":
            return _ensure_portable_st(movie, 0, rom).read_bytes()
        raise ValueError("Unsupported starting state build")

    def buffers(raw, offset, number):
        for _ in range(number):
            size, refs = struct.unpack_from("<II", raw, offset)
            end = offset + 8 + size + 4 * refs
            yield raw[offset:end]
            offset = end

    blocks = struct.unpack_from("<I", data, 44)[0]
    items = list(buffers(data, 48, count + blocks))
    variables, chunks = items[:count], items[count:]
    # Both builds use the same canonical functions, globals and 16-byte
    # heap offsets. Keep the old collision lists and their backing chunks.
    # Allocate separate contiguous pools for subsequent v2.6 surface loads.
    base = 0x40000000 + sum((int.from_bytes(c[:4], "little") + 15) & ~15 for c in chunks)
    pointers, ends = [], []
    # Legacy BitFS snapshots can already have 15,504 nodes / 4,888 surfaces,
    # beyond the new boot defaults. Reserve room for the dynamic geometry.
    for size in (32768 * 8, 8192 * 48):
        pointers.append(struct.pack("<IIII", 4, 1, base, 0))
        ends.append(struct.pack("<IIII", 4, 1, base + size, 0))
        # Leave room for the end pointer before the next canonical allocation.
        chunks.append(struct.pack("<II", size + 16, 0) + bytes(size + 16))
        base += size + 16
    variables[pool:pool+6] = [struct.pack("<IIH", 2, 0, 2300), *pointers, *ends, variables[pool+4]]
    boot = _ensure_portable_st(movie, 0, rom).read_bytes()
    if rom == "jp":
        # JP now saves gVec3fOne, script stack top, area index and sine table.
        defaults = list(buffers(boot, 52, 4))
        if variables[370][8:12] != bytes(4):  # sStackBase of the current level script
            defaults[1] = variables[370]
        variables[:0] = defaults
    return boot[:44] + struct.pack("<II", len(chunks), 0) + b"".join(variables + chunks)


def _file_token(path: Path) -> str:
    digest = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:12]
    return digest + "_" + re.sub(r"[^A-Za-z0-9_.-]", "_", path.name)


def _mupen_read(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Export file too large")
    return data


def _mupen_kind(data: bytes) -> str:
    """Inspect native state headers with a bounded inflate, including gzip CRC."""
    raw = data
    if data.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                raw = stream.read((24 << 20) + 1)
        except (OSError, EOFError, zlib.error):
            return ""
    if len(raw) > 24 << 20:
        return ""
    if raw.startswith(b"M64+SAVE"):
        return "plus"
    if len(raw) >= 0xA02BB4 + 8 and re.fullmatch(rb"[0-9a-fA-F]{32}", raw[:32]):
        return "rr"
    return ""


def _mupen_export(movie: bytes, frame: int, rom: str, paired: bytes | None, source_sha: str) -> tuple[bytes, bytes]:
    """Publish a complete native pair in one rename. Never cache portable snapshots."""
    key = f"{source_sha}_{rom}_f{frame}"
    if paired is not None:
        key += "_" + hashlib.sha256(paired).hexdigest()
    root = ST_CACHE_DIR / "mupen-rr-v1"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = root / key
    if ST_CACHE_DIR.is_symlink() or root.is_symlink() or dest.is_symlink():
        raise RuntimeError("Invalid cache path")
    if not _mupen_lock.acquire(timeout=180):
        raise TimeoutError
    try:
        if dest.is_dir():
            return _mupen_read(dest / "clip.st", 24 << 20), _mupen_read(dest / "clip.m64", MUPEN_MAX_MOVIE)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            work = Path(tmp)
            output = work / "pair"
            output.mkdir()
            state, clip = output / "clip.st", output / "clip.m64"
            plus = work / "plus.st"
            tool = [sys.executable, str(Path(__file__).with_name("st_tools.py").resolve())]

            def run(*args):
                subprocess.run([*tool, *map(str, args)], check=True, timeout=180,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               env={**os.environ, "HOME": tmp})

            if paired is None:
                # Plus polls one extra time at boot. Keep this neutral sample
                # private: the trimmed RR movie must begin at original pad F.
                source = work / "boot.m64"
                boot = bytearray(movie)
                boot[1024:1024] = bytes(4)
                struct.pack_into("<I", boot, 0x18, (len(boot) - 1024) // 4)
                source.write_bytes(boot)
                run("make-st", "--rom", rom, "--m64", source, "--frame", frame + 1,
                    "--out-st", plus, "--out-m64", clip, "--out-rr-st", state)
            else:
                kind = _mupen_kind(paired)
                if kind == "plus":
                    plus.write_bytes(paired)
                    run("to-rr", plus, "--out", state)
                elif kind == "rr":
                    state.write_bytes(paired if paired.startswith(b"\x1f\x8b") else gzip.compress(paired))
                else:
                    raise ValueError("A native Mupen state or the original power-on movie is required")
                clip.write_bytes(movie)
            st = _mupen_read(state, 24 << 20)
            m64 = _mupen_read(clip, MUPEN_MAX_MOVIE)
            if (not st.startswith(b"\x1f\x8b") or _mupen_kind(st) != "rr"
                    or m64[:8] != b"M64\x1a\x03\0\0\0" or len(m64) < 1024
                    or struct.unpack_from("<IH", m64, 0x18) != ((len(movie) - 1024) // 4 - frame, 1)
                    or m64[1024:] != movie[1024 + frame * 4:]):
                raise RuntimeError("Invalid Mupen export")
            output.rename(dest)
            return st, m64
    finally:
        _mupen_lock.release()


def _m64_prefix_hashes(m64_path: Path, frames: set[int]) -> dict[int, str]:
    """Hash all requested input prefixes in one pass, excluding the M64 header."""
    result = {}
    if not frames:
        return result
    h = hashlib.sha256()
    with m64_path.open("rb") as f:
        f.seek(0x400)
        for frame in sorted(frames):
            if frame <= 0:
                continue
            need = 0x400 + frame * 4 - f.tell()
            while need:
                chunk = f.read(min(need, 1 << 20))
                if not chunk:
                    return result
                h.update(chunk)
                need -= len(chunk)
            result[frame] = h.hexdigest()
    return result


def _m64_prefix_sha(m64_path: Path, frame: int) -> str:
    return _m64_prefix_hashes(m64_path, {frame}).get(frame, "")


def _find_prefix_st(m64_path: Path, frame: int, rom: str) -> tuple[Path, int] | None:
    """Find the longest cached portable .st for `rom` whose input prefix matches `m64_path` byte-for-byte."""
    if frame < 5000 or not ST_CACHE_DIR.is_dir():
        return None
    candidates: list[tuple[int, str, Path]] = []
    for meta_path in ST_CACHE_DIR.glob("*.meta.json"):
        try:
            meta = json.loads(meta_path.read_text())
            bframe = int(meta.get("state_frame", meta.get("frame", 0)))
            if meta.get("rom") != rom or bframe <= 0 or bframe > frame:
                continue
            st_path = meta_path.with_name(meta_path.name.removesuffix(".meta.json") + ".st")
            psha = meta.get("prefix_sha256", "")
            if psha and st_path.is_file():
                candidates.append((bframe, psha, st_path))
        except (OSError, ValueError, TypeError):
            continue
    candidates.sort(key=lambda t: t[0], reverse=True)
    # Many long branches can share the same early inputs but diverge near EOF.
    sha_cache = _m64_prefix_hashes(m64_path, {f for f, _, _ in candidates})
    for bframe, psha, st_path in candidates:
        if sha_cache.get(bframe) == psha and _cached_portable(st_path, rom):
            return st_path, bframe
    return None


def _parse_exporter_state_frame(stdout: bytes | str | None, default_frame: int) -> int:
    if not stdout:
        return default_frame
    text = stdout.decode("utf-8", errors="replace") if isinstance(stdout, bytes) else str(stdout)
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            info = json.loads(line)
            sf = info.get("state_frame")
            if isinstance(sf, int) and not isinstance(sf, bool) and 0 <= sf <= default_frame:
                return sf
        except ValueError:
            continue
    return default_frame


def _stderr_tail(exc: subprocess.CalledProcessError) -> str:
    raw = exc.stderr or exc.stdout or b""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " | ".join(lines[-3:])[:240]


def _ensure_portable_st(m64_path: Path, frame: int, rom: str, *, safe: bool = False) -> Path:
    ST_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _portable_st_path(m64_path, frame, rom, safe=safe)
    if _cached_portable(out_path, rom):
        return out_path
    lock = _long_st_gen_lock if frame >= 1_000_000 else _short_st_gen_lock
    with lock:
        if _cached_portable(out_path, rom):
            return out_path
        env = dict(os.environ)
        env["NODE_PATH"] = NODE_MODULES
        if safe:
            env["SM64_SAFE_LAND"] = "1"
        tmp = out_path.with_name(f"{out_path.name}.tmp.{os.getpid()}")
        prefix = None if safe else _find_prefix_st(m64_path, frame, rom)
        base_cmd = ["node", str(EXPORT_ST_SCRIPT), str(m64_path), str(frame), rom, str(tmp)]
        state_frame = frame
        try:
            if prefix and frame - prefix[1] == 0:
                # Identical input history in another worker's copy.
                tmp.write_bytes(prefix[0].read_bytes())
                state_frame = prefix[1]
            else:
                used_prefix = prefix is not None
                cmd = [*base_cmd, str(prefix[0]), str(prefix[1])] if used_prefix else base_cmd
                step_budget = frame - prefix[1] if used_prefix else frame
                try:
                    proc = subprocess.run(
                        cmd,
                        env=env,
                        check=True,
                        timeout=max(60, step_budget // 2000),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    state_frame = _parse_exporter_state_frame(getattr(proc, "stdout", None), frame)
                    if not _cached_portable(tmp, rom):
                        raise ValueError("Exporter returned an invalid SM64PORT snapshot")
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError) as exc:
                    if not used_prefix:
                        if isinstance(exc, subprocess.CalledProcessError):
                            detail = _stderr_tail(exc)
                            raise RuntimeError(f"{exc}{f' ({detail})' if detail else ''}") from exc
                        raise
                    detail = _stderr_tail(exc) if isinstance(exc, subprocess.CalledProcessError) else str(exc)
                    logging.warning(
                        "Prefix resume failed for %s f%d from %s (%s); retrying from frame 0",
                        m64_path.name, frame, prefix[0].name, detail,
                    )
                    tmp.unlink(missing_ok=True)
                    try:
                        proc = subprocess.run(
                            base_cmd,
                            env=env,
                            check=True,
                            timeout=max(60, frame // 2000),
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                        )
                    except subprocess.CalledProcessError as retry_exc:
                        retry_detail = _stderr_tail(retry_exc)
                        raise RuntimeError(f"{retry_exc}{f' ({retry_detail})' if retry_detail else ''}") from retry_exc
                    state_frame = _parse_exporter_state_frame(getattr(proc, "stdout", None), frame)
            if not _cached_portable(tmp, rom):
                raise ValueError("Exporter returned an invalid SM64PORT snapshot")
            psha = _m64_prefix_sha(m64_path, state_frame)
            # Don't associate a long-running export with a newer movie's prefix.
            if _portable_st_path(m64_path, frame, rom, safe=safe) != out_path:
                raise ValueError("Movie changed during savestate generation")
            os.replace(tmp, out_path)
            if psha or state_frame != frame:
                meta = out_path.with_suffix(".meta.json")
                tmp.write_text(json.dumps({
                    "rom": rom,
                    "frame": frame,
                    "state_frame": state_frame,
                    "prefix_sha256": psha,
                }))
                os.replace(tmp, meta)
        finally:
            tmp.unlink(missing_ok=True)
    return out_path


def _w6_group(path: Path) -> str | None:
    """Classify a path relative to the W6 root before reading movies or large states."""
    folders = path.parent.parts
    if any(part in {"ckpt", "census", "run", "snapshots", "live", "heart-live", "mupen64rr_ready"}
           or part.startswith("smoke") or (part.startswith("w") and part.endswith("_inspect"))
           for part in folders):
        return None
    publisher = folders[0] if len(folders) == 1 else None
    name = path.name.lower()
    if name == "roundtrip.m64" or name.startswith(("diag-", "diag_", "probe-", "probe_")):
        return None
    if re.match(r"v\d+-", name) and publisher not in ("funnel_demos", "v8_frontier_exports"):
        return None
    # GCP periodically exports the original seed as best.m64 even without a hit.
    # A rewritten M64 header can give that copy a different file hash.
    if path.match("gcp/*/best.m64"):
        return None
    if publisher == "funnel_demos":
        return FUNNEL_GROUP
    if publisher in MILESTONE_FOLDERS and name.startswith("frame0_"):
        return MILESTONE_FOLDERS[publisher]
    if publisher in ("gpu_drypocket", "opus_neon31_stitch"):
        return OPUS_GROUP
    # In worker folders only named exports (or explicit wins/ exports, or Astra's top-level *_jp.m64 checkpoints) belong in the gallery.
    if (any(part.startswith(("astra_", "opus_")) for part in folders)
            and "wins" not in folders
            and not (publisher == "astra_meta_reviews" and name.endswith(("_jp.m64", "_us.m64")))
            and not name.startswith(("frame0_", "demo_", "chain_frame0_", *SCRATCH_PREFIXES))
            and path.name not in DEMO_TITLES):
        return None
    return "W6"


_TAG_CACHE_PATH = Path("/tmp/w6_savestates/replay_tags_cache.json")
_tag_cache_lock = threading.Lock()
_tag_cache_mtime: float = 0.0
_tag_cache_data: dict[str, Any] = {}


def _load_verified_tag_cache() -> dict[str, Any]:
    global _tag_cache_mtime, _tag_cache_data
    try:
        st = _TAG_CACHE_PATH.stat()
    except OSError:
        return {}
    with _tag_cache_lock:
        if st.st_mtime != _tag_cache_mtime:
            try:
                raw = json.loads(_TAG_CACHE_PATH.read_text(encoding="utf-8"))
                _tag_cache_data = raw if isinstance(raw, dict) else {}
                _tag_cache_mtime = st.st_mtime
            except Exception:
                return _tag_cache_data
        return _tag_cache_data


_st_sha_cache: dict[tuple[str, int, int], str] = {}


def _st_sha256(path: Path) -> str:
    st = path.stat()
    k = (str(path), st.st_mtime_ns, st.st_size)
    hit = _st_sha_cache.get(k)
    if hit is not None:
        return hit
    val = hashlib.sha256(path.read_bytes()).hexdigest()
    _st_sha_cache[k] = val
    return val


def _verified_tags_for(path: Path, digest: Any, rom: str, paired_st: Path | None) -> dict[str, Any] | None:
    cache = _load_verified_tag_cache()
    if not cache:
        return None
    try:
        m_sha = _st_sha256(path)
        s_sha = _st_sha256(paired_st) if (paired_st is not None and paired_st.is_file()) else "frame0"
    except OSError:
        return None
    entry = cache.get(f"{rom}:{m_sha}:{s_sha}")
    return entry if (isinstance(entry, dict) and entry.get("ok")) else None


def _demo_tags(demo: dict[str, Any]) -> list[str]:
    """Classify a demo into course/category/goal tags for dashboard filtering."""
    name = (demo.get("name") or "").lower()
    title = (demo.get("title") or "").lower()
    desc = (demo.get("desc") or "").lower()
    path = (demo.get("path") or "").lower()
    group = (demo.get("group") or "")
    blob = f"{name} {title} {desc} {path}"
    tags: list[str] = []

    is_120 = group.startswith("120★") or "120star" in name or "120★" in title
    is_0star = "key1_to_basement" in name or "0-star" in title or "0star" in name

    is_pin = (
        name.startswith("demo_pin_")
        or name.startswith("demo_c7_288_80")
        or name.startswith("demo_c7_281_760")
        or "demo_c7_arch1w_upper_pin" in name
        or "c7_5sec" in name
        or "c7_upper_pin" in name
        or title.startswith("pin ·")
    )

    bitfs_tokens = (
        "bitfs", "b27", "p84", "sublava", "puspeed", "heart", "squish",
        "candidate_c5", "candidate_sw80", "candidate_ne23", "bowser2",
        "seam1", "mouth_0", "mouth_01", "mouth_07", "upper_pipe", "kb_bridge",
    )
    pss_tokens = (
        "pss", "c7_", "c7 ", "w318", "w201", "seam201", "cavne", "liproll",
        "ledge118", "diagonal79", "bsa80", "flight108", "arch82", "arch1e",
        "arch2w", "purebreak", "held111", "drop113", "guide111", "westff",
        "ev_chute", "ev_arch", "ev_butt", "ev_held", "parallel_w201",
        "f695", "f106", "curbsling", "curbtop", "sb400", "vbounce", "pillar1",
    )
    is_bitfs = (
        not is_120 and not is_0star and (
            group in (FUNNEL_GROUP, HEART_GROUP, "BitFS 0xA Frame-0")
            or any(t in blob for t in bitfs_tokens)
        )
    )
    is_pss = (
        not is_120 and not is_0star and not is_bitfs and (
            is_pin or any(t in blob for t in pss_tokens)
        )
    )

    if is_pss:
        tags.append("PSS")
    if is_bitfs:
        tags.append("BitFS")
    if is_pin:
        tags.append("Pin Catalog")

    # Target Star Collected (explicitly excludes PSS 21s speed star / 8-star prefixes!).
    is_speed_star_only = ("speed star" in blob or "21s" in blob or "21.0" in blob) and "star9" not in name and "star 9" not in title
    target_star = False
    if is_pss and not is_speed_star_only:
        if ("star9" in name or "star 9" in title or "pss:0x01" in blob or "pss=1" in blob) and "no star 9" not in desc:
            target_star = True
    elif is_bitfs:
        if any(t in name for t in ("bowser2", "upper_pipe", "pu_return", "puspeed_to_bowser2", "mouth_07")):
            target_star = True
    elif is_120:
        if "grand star" in blob:
            target_star = True
    if target_star:
        tags.append("Star Collected")

    # Heuristic 0xA / 0.5xA tags (overridden by RAM-verified a_mode when cached).
    if not is_120 and not is_0star:
        if any(t in blob for t in ("0.5xa", "0.5×a", "05xa", "held a", "a-held")):
            tags.append("0.5xA")
        elif any(t in blob for t in ("0xa", "0×a", "pure0xa", "pure 0×a", "pure-0×a")):
            tags.append("0xA")

    return tags


def _copy_priority(demo: dict[str, Any]) -> tuple:
    """Prefer a published, playable copy independent of glob order and copy time."""
    rank = {FUNNEL_GROUP: 0, MILESTONE_GROUP: 1, HEART_GROUP: 1, "W6": 3, SCRATCH_GROUP: 4}
    return (not demo["playable"], rank.get(demo["group"], 2), demo["name"] not in DEMO_TITLES, demo["path"])


def _project_key(name: str) -> str:
    # Worktrees, launcher logs and display names use different delimiters.
    name = re.sub(r"^w\d+[_-]", "", name.lower().split(" · ")[0])
    name = re.sub(r"^(?:opus|sonnet|haiku)(?=[_-])", "claude", name)
    name = re.sub(r"^codex(?=[_-])", "astra", name)
    return re.sub(r"[^a-z0-9]", "", name)


class _ReplayScope(NamedTuple):
    root: Path | None
    projects: set[str]
    track: str

    def owns(self, path: Path, project: str) -> bool:
        return (self.root is not None and path.is_relative_to(self.root)) or project in self.projects


class _ReplayCopy(NamedTuple):
    mtime_ns: int
    path: Path
    project: str
    digest: bytes
    demo: dict[str, Any]


def _replay_scope(agent: dict[str, Any]) -> _ReplayScope:
    cwd = Path(agent.get("worktree") or agent.get("cwd") or "")
    # A shared checkout (or W6 itself) is not a worker's private output tree.
    root = None
    if cwd.is_absolute() and cwd != W6_ROOT and cwd not in Path(__file__).resolve().parents:
        if cwd.is_relative_to(W6_ROOT):
            root = cwd
        elif (len(cwd.parts) >= 3 and cwd.parts[1] in ("tmp", "workspaces")) or Path.home() in cwd.parents:
            root = next((d for d in (cwd, *cwd.parents) if re.match(r"w\d+_", d.name)), cwd)
    role = agent.get("_role") or agent.get("role", "")
    log = agent.get("_log_stem") or Path(agent.get("log") or "").stem
    name = agent.get("name", "")
    projects = {agent.get("demo_folder", ""), root.name if root else "", role, name, log}
    if root and root.is_relative_to(W6_ROOT):
        projects.add(root.relative_to(W6_ROOT).parts[0])
    # Unprefixed role names are common in subagent launch messages.
    worker = agent.get("worker", "")
    prefix = {"antigravity": "neon", "codex": "astra"}.get(worker, worker)
    keys = {_project_key(k) for k in projects if k}
    keys.update(prefix + _project_key(k) for k in (role, name) if k and not _project_key(k).startswith(prefix))
    track = _replay_track(agent.get("track", ""), agent.get("pillar", ""), str(cwd), role, name, log)
    return _ReplayScope(root, keys, track)


def _replay_files(scopes: list[_ReplayScope]):
    for source, pattern in DEMO_SCAN_SOURCES:
        root = Path(pattern).parent
        if root.name == "**":
            root = root.parent
            # Unlike recursive glob, rglob does not follow directory symlinks
            # into another worker's tree (or back into the same project).
            files = root.rglob(Path(pattern).name)
        else:
            files = glob.iglob(pattern)
        for filename in files:
            path = Path(filename)
            relative = path.relative_to(root)
            project = _project_key(relative.parts[0]) if source == "W6" else ""
            group = _w6_group(relative) if source == "W6" else source
            if path.name.endswith((".from_power_on.m64", "-mupen64plus.m64")):
                group = None
            # Keep working exports out of the gallery, but let their own
            # agent follow a playable movie even outside a wins/ folder.
            if group or any(scope.owns(path, project) for scope in scopes):
                yield path, group, project

    # A worker can also export directly in a separate checkout or project.
    roots = {s.root for s in scopes if s.root and not s.root.is_relative_to(W6_ROOT)}
    for root in roots:
        if any(parent in roots for parent in root.parents):
            continue
        for path in root.rglob("*.m64"):
            yield path, None, _project_key(root.name)


def _movie_digest(path: Path) -> bytes:
    with path.open("rb") as movie:
        return hashlib.file_digest(movie, "sha256").digest()


@lru_cache(maxsize=4096)
def _stable_movie_digest(path: Path, inode: int, mtime_ns: int, ctime_ns: int, size: int) -> bytes:
    # Multi-million-frame movies must not be read in full on every UI poll.
    return _movie_digest(path)


def _viewer_params(demo: dict[str, Any]) -> dict[str, Any]:
    token = urllib.parse.quote(demo["token"], safe="")
    start = demo["start"]
    params = {"title": demo["title"], "version": demo["rom"], "start": start, "m64": "/m64/" + token}
    if demo.get("paired_st"):
        params["state"] = demo["paired_st"]
    elif start:
        params["state"] = f"/api/st-for/{token}?frame={start}"
    if demo["track"] == "bitfs":
        params["obj"] = "27"
    return params


def _scan_m64_demos(agents: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    unique: dict[bytes, dict[str, Any]] = {}
    new_reg: dict[str, Path] = {}
    paired_states: dict[str, Path] = {}
    native_pairs: set[Path] = set()
    scopes = [_replay_scope(a) for a in agents or ()]
    copies: list[_ReplayCopy] = []
    stable_before = time.time() - 2
    for p, group, project in _replay_files(scopes):
        published = group is not None
        group = group or SCRATCH_GROUP
        if p.name in C5_FATAL or p.name.lower().startswith(SCRATCH_PREFIXES):
            group = SCRATCH_GROUP
        try:
            stat = p.stat()
            if stat.st_size < 1028 or p.is_symlink() or not p.is_file():
                continue
            token = _file_token(p)
            if token in new_reg:
                continue
            info = _parse_m64_header(p)
            # Rapid re-exports can share a filesystem timestamp.
            if stat.st_ctime >= stable_before:
                digest = _movie_digest(p)
            else:
                digest = _stable_movie_digest(p, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
            if p.stat().st_ctime_ns != stat.st_ctime_ns:
                continue  # A worker replaced the movie while we were reading it.
        except OSError:
            continue  # Live exports can move while the scan is in progress.
        new_reg[token] = p
        info.update(group=group, token=token)
        if p.name in C5_FATAL:
            info.update(title="Diagnostic: Fatal C5 Exit (Lava Death Proof)", desc=p.stem)
        if group == FUNNEL_GROUP:
            # These pads require an installed state, even if the header says power-on.
            info.update(_provenance(p, power_on=False), start=0)
            if p.name in NEON_CHAINS:
                info["credit"] = "Neon #2"
            if p.name == C5_SAFE:
                info.update(title=C5_TITLE, funnel_title=C5_TITLE, desc=C5_DESCRIPTION, funnel_what=C5_DESCRIPTION)
                if info["inputs"] == 460:
                    info.setdefault("phases", {"before_end": 0, "inside_end": 52, "after_end": 460})
        # Discover states only through a movie. Cache snapshots belong to /api/st-for/.
        # Worker wins often have an end-of-run verification state. Curated
        # publications instead use the adjacent state as an explicit start pair.
        sibling = p.with_suffix(".st")
        verification = (info["provenance"] == "frame0" and info["inputs"] > 5000
                        and group not in (MILESTONE_GROUP, HEART_GROUP))
        try:
            if not verification and sibling.is_file() and not sibling.is_symlink():
                # A state may still be writing. Do not advertise its pads as Frame-0.
                info.update(_provenance(p, power_on=False), start=0)
                snapshot = sibling.read_bytes()
                if snapshot.startswith((b"\x1f\x8b", b"M64+SAVE")) or re.fullmatch(rb"[0-9a-fA-F]{32}", snapshot[:32]):
                    native_pairs.add(sibling)
                    info["native_pair"] = True
                if info["has_inputs"] and (_snapshot_status(snapshot) == "playable" or (info.get("native_pair") and _mupen_kind(snapshot) in ("rr", "plus"))):
                    state_token = _file_token(sibling)
                    # Either half of a newly exported pair invalidates its watched badge.
                    mtime = max(info["mtime"], sibling.stat().st_mtime)
                    paired_states[state_token] = sibling
                    info.update(paired_st="/st/" + state_token, mtime=mtime)
        except OSError:
            pass
        info["playable"] = info["provenance"] == "frame0" or "paired_st" in info
        verified_entry = _verified_tags_for(p, digest, info["rom"], sibling if "paired_st" in info else None)
        if verified_entry is not None:
            vtags = list(verified_entry.get("tags") or [])
            amode = verified_entry.get("a_mode")
            if amode:
                info["a_mode"] = amode
                if amode in ("0xA", "0.5xA") and amode not in vtags and not (verified_entry.get("stars_end", 0) >= 16 or verified_entry.get("grand_star_frame")):
                    vtags.append(amode)
            info["tags"] = vtags
            info["tags_verified"] = True
            if verified_entry.get("pin"):
                info["pin_meta"] = verified_entry["pin"]
        else:
            info["tags"] = _demo_tags(info)
            info["tags_verified"] = False
        if group in (FUNNEL_GROUP, SCRATCH_GROUP) and not info["playable"] and not info.get("native_pair"):
            continue
        if ((group == OPUS_GROUP and info["playable"])
                or (group == HEART_GROUP and p.name == HEART_SEED and info["provenance"] == "frame0")):
            info["preferred"] = True
        # Retain the owner and publication time of every playable copy.
        # An older, curated duplicate may win the gallery's hash tie-break.
        if agents and info["playable"]:
            copies.append(_ReplayCopy(stat.st_mtime_ns, p, project, digest, info))
        if not published:
            continue
        if digest not in unique or _copy_priority(info) < _copy_priority(unique[digest]):
            unique[digest] = info

    with _m64_lock:
        _m64_registry.clear()
        _m64_registry.update(new_reg)
        _st_registry.clear()
        _st_registry.update(paired_states)
        _native_pairs.clear()
        _native_pairs.update(native_pairs)
    # Deduplicate monotonic/incremental replay series (e.g. rolling-horizon speed steps,
    # v17slbb cell sweeps c00001..c00179, round r01..r39 exports) by keeping only the single
    # highest-metric / latest representative in the main gallery and demoting superseded
    # intermediates to Scratch.
    protected = {FUNNEL_GROUP, MILESTONE_GROUP, "120★ WR (US/JP)", HEART_GROUP, "BitFS 0xA Frame-0", SCRATCH_GROUP}
    series: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for d in unique.values():
        if (d["group"] in protected or d["name"] in DEMO_TITLES
                or d["name"].lower().startswith("chain_frame0_")):
            continue
        dp = Path(d["path"])
        stem = dp.stem
        if "astra_seam1_abovelava" in d["path"]:
            scope = str(dp.parent)
            norm = re.sub(r"_f\d+", "", stem)
        else:
            # Collapse sibling rolling-horizon run dirs that export identical monotonic series.
            parts = dp.parts
            if "astra_rolling_horizon" in parts:
                scope = "astra_rolling_horizon"
            else:
                scope = str(dp.parent)
            norm = re.sub(r"_[0-9a-f]{8,40}(?=_|$)", "", stem)
            norm = re.sub(r"_(?:r|c|p|f)\d+", "", norm)
            norm = re.sub(r"_(?:cfv|mfv|bfv|fv)\d+(?:\.\d+)?", "", norm)
            norm = re.sub(r"_\d+(?:\.\d+)?fv", "", norm)
            norm = re.sub(r"_\d+$", "", norm)
        series.setdefault((scope, norm), []).append(d)

    def _series_rank(d: dict[str, Any]) -> tuple:
        fvs = re.findall(r"(\d+(?:\.\d+)?)fv", d["name"])
        bfvs = re.findall(r"bfv(\d+(?:\.\d+)?)", d["name"])
        return (
            bool(d.get("paired_st")),
            max((float(x) for x in fvs), default=0.0),
            max((float(x) for x in bfvs), default=0.0),
            d.get("inputs", 0),
            d.get("mtime", 0.0),
        )

    for items in series.values():
        if len(items) > 1:
            items.sort(key=_series_rank, reverse=True)
            for dup in items[1:]:
                dup["group"] = SCRATCH_GROUP

    order = {OPUS_GROUP: -1, FUNNEL_GROUP: 0, MILESTONE_GROUP: 1, HEART_GROUP: 1, "W6": 2, "BitFS 0xA Frame-0": 3,
             "120★ WR (US/JP)": 4, "BitFS 0xA Earlier": 5, SCRATCH_GROUP: 6}

    # Keep fresh showcase replays (and curated milestones) newest-first at the top,
    # and keep the numbered funnel route together below.
    def demo_order(d: dict[str, Any]) -> tuple:
        name = d["name"]
        today_idx = CURATED_TODAY_RANK.get(name)
        is_fresh_milestone = (
            d["group"] == "W6"
            and d.get("playable")
            and name.lower().startswith(FRESH_SHOWCASE_PREFIXES)
            and Path(d["path"]).parent.name in FRESH_SHOWCASE_FOLDERS
        )
        if d["group"] != SCRATCH_GROUP and (today_idx is not None or is_fresh_milestone):
            return (-2, -round(d.get("mtime", 0.0), 3), today_idx if today_idx is not None else 9999, name)
        rank = order[d["group"]]
        if d["group"] == FUNNEL_GROUP:
            if name == C5_SAFE:
                return rank, -1, name
            if name in NEON_CHAINS:
                return rank, 0, KB_BRIDGE, name
            return rank, 0 if name.startswith("mouth_") else 1, name
        return rank, not d.get("preferred"), -d["mtime"]

    demos = sorted(unique.values(), key=demo_order)
    if agents:
        _bind_agent_replays(agents, scopes, demos, unique, copies)
    return demos


def _scan_charts() -> list[dict[str, Any]]:
    """Return available PNG trajectory/heatmap charts from CHARTS_DIR."""
    if not CHARTS_DIR.is_dir():
        return []
    charts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, title, caption in DASHBOARD_CHARTS:
        fp = CHARTS_DIR / name
        try:
            if fp.is_symlink() or not fp.is_file():
                continue
            stat = fp.stat()
        except OSError:
            continue
        seen.add(name)
        charts.append({
            "file": name,
            "title": title,
            "caption": caption,
            "url": "/charts/" + urllib.parse.quote(name, safe=""),
            "mtime": stat.st_mtime,
            "size_kb": round(stat.st_size / 1024, 1),
        })
    extras: list[tuple[float, dict[str, Any]]] = []
    try:
        for fp in CHARTS_DIR.iterdir():
            if fp.name in seen or fp.suffix.lower() != ".png" or fp.is_symlink() or not fp.is_file():
                continue
            try:
                stat = fp.stat()
            except OSError:
                continue
            label = re.sub(r"\s+", " ", fp.stem.replace("_", " ").replace("-", " ")).strip()
            extras.append((stat.st_mtime, {
                "file": fp.name,
                "title": label,
                "caption": fp.name,
                "url": "/charts/" + urllib.parse.quote(fp.name, safe=""),
                "mtime": stat.st_mtime,
                "size_kb": round(stat.st_size / 1024, 1),
            }))
    except OSError:
        pass
    extras.sort(key=lambda item: item[0], reverse=True)
    charts.extend(item for _, item in extras)
    return charts


_SEED = "frame0_squish_f33280.m64"
_DRY = "frame0_seam1_dry17_jp.m64"
_C1 = "frame0_seam1_c1_jp.m64"
_CROSS = "sublava_dry_f29714_jp.m64"
_MOUTH1 = "mouth_01_sublava_dry_jp.m64"
_MOUTH1B = "mouth_01b_c1_wide_jp.m64"
_MOUTH2 = "mouth_02_c2_dry_lead_jp.m64"
_MOUTH3 = "mouth_03_c3_dry_return_jp.m64"
_MOUTH4 = "mouth_04_c4_wide_jp.m64"
# Recommendations belong to output folders, independent of who happens to be running.
BASELINES = {
    "neon_seam1": ("frame0_seam1_squish176_jp.m64", _C1, _MOUTH1, _MOUTH1B),
    "neon_crosschain": (*NEON_CHAINS, _MOUTH3, _MOUTH2, _MOUTH4, _CROSS, _C1),
    "heart_hp_seed": (_DRY, _C1, _MOUTH1, _MOUTH1B),
    "kimi_pulaunch": (PU_RETURN, UPPER_PIPE, _SEED),
    "gpu_drypocket": (_DRY, _SEED, _MOUTH1, _MOUTH1B),
    "opus_c4_orbit": (_MOUTH4, _MOUTH3, KB_BRIDGE, UPPER_PIPE, _SEED),
    "opus_neon31_stitch": (C5_SAFE, UPPER_PIPE, _MOUTH3, PU_RETURN, _SEED, _C1),
    "cross_pollinator": (_CROSS, _C1, _MOUTH2, _MOUTH3, KB_BRIDGE),
}
DEFAULT_DEMOS = (C5_SAFE, PU_RETURN, UPPER_PIPE, *NEON_CHAINS, _MOUTH1, _MOUTH1B, _MOUTH2, _MOUTH3, _MOUTH4)


def _agent_demos(folder: str, demos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    own = [d for d in demos if folder and d["path"].startswith(f"/tmp/w6_out/{folder}/")
           and d["group"] != SCRATCH_GROUP]
    own.sort(key=lambda d: (not d.get("preferred"), -d["mtime"]))
    baseline = {d["name"]: d for d in demos if d["group"] in ("BitFS 0xA Frame-0", FUNNEL_GROUP)
                or (d["name"] == PU_RETURN and d.get("paired_st") and d["group"] == "W6")}
    for name in BASELINES.get(folder, DEFAULT_DEMOS):
        if name in baseline and baseline[name] not in own:
            own.append(baseline[name])
    return own


def _bind_agent_replays(agents: list[dict[str, Any]], scopes: list[_ReplayScope],
                        demos: list[dict[str, Any]], unique: dict[bytes, dict[str, Any]],
                        copies: list[_ReplayCopy]) -> None:
    """Resolve Latest by movie time, independently of gallery and recommendation order."""
    copies.sort(key=lambda c: (c.mtime_ns, c.path), reverse=True)
    for agent, scope in zip(agents, scopes):
        folder = agent.pop("demo_folder", "")
        agent.pop("_role", None)
        agent.pop("_log_stem", None)
        match = "workspace"
        selected = next((c for c in copies if scope.root and c.path.is_relative_to(scope.root)), None)
        if not selected:
            match = "project"
            selected = next((c for c in copies if c.project in scope.projects), None)
        if not selected and scope.track:
            match = "track"
            selected = next((c for c in copies if c.demo["track"] == scope.track), None)
        if not selected and copies:
            match, selected = "global", copies[0]

        agent["latest_replay"] = None
        if selected:
            path, demo = selected.path, selected.demo
            if match in ("workspace", "project") and path.is_relative_to(W6_ROOT):
                folder = path.relative_to(W6_ROOT).parts[0]
            agent["latest_replay"] = dict(demo, matched_by=match, viewer_params=_viewer_params(demo))
        choices = _agent_demos(folder, demos)
        if selected:
            # Offer a pin for the exact file, with no duplicate of its canonical copy.
            canonical = unique.get(selected.digest)
            choices = [demo] + [d for d in choices if d is not canonical]
        agent["demos"] = choices


def _spot_fleet(items: list[dict[str, Any]]) -> dict[str, Any]:
    vms = []
    est_usd_hr = 0.0
    for it in items:
        scheduling = it.get("scheduling") or {}
        if it.get("status") != "RUNNING" or scheduling.get("provisioningModel") != "SPOT":
            continue
        mt = (it.get("machineType") or "").rsplit("/", 1)[-1]
        zone = (it.get("zone") or "").rsplit("/", 1)[-1]
        m = re.match(r"([a-z0-9]+)-[a-z]+-(\d+)", mt)
        fam, vcpus = (m.group(1), int(m.group(2))) if m else ("", 0)
        rate = vcpus * SPOT_PRICE_PER_VCPU.get(fam, 0.01)
        est_usd_hr += rate
        vms.append({
            "name": it.get("name"), "zone": zone, "machine": mt,
            "vcpus": vcpus, "status": it["status"],
            "agent": (it.get("labels") or {}).get("agent", "-"),
            "est_usd_hr": round(rate, 3),
        })
    return {"vms": vms, "total_vcpus": sum(vm["vcpus"] for vm in vms),
            "est_usd_hr": round(est_usd_hr, 3)}


def _poll_gcp_loop() -> None:
    project = os.environ.get("VENTURI_GCP_PROJECT", "").strip()
    while True:
        if not project:
            with _gcp_lock:
                _gcp_cache.update(vms=[], total_vcpus=0, est_usd_hr=0.0, updated_at=time.time(), error=None)
            time.sleep(60)
            continue
        try:
            rc, out = _run_cmd(
                [
                    os.path.expanduser("~/google-cloud-sdk/bin/gcloud"),
                    "compute",
                    "instances",
                    "list",
                    f"--project={project}",
                    "--format=json",
                ],
                timeout=12.0,
            )
            if rc == 0:
                fleet = _spot_fleet(json.loads(out or "[]"))
                with _gcp_lock:
                    _gcp_cache.update(fleet, updated_at=time.time(), error=None)
            else:
                with _gcp_lock:
                    _gcp_cache["error"] = out[:160]
        except Exception as e:
            with _gcp_lock:
                _gcp_cache["error"] = str(e)
        time.sleep(20)


def _route_lab_fingerprint(pss_dir: Path | None = None) -> tuple[tuple[str, int, int], ...]:
    """Cheap stat-only fingerprint of PSS replays and SEAM W[201] pool inputs."""
    root = pss_dir or ROUTE_LAB_PSS_DIR
    if not root.is_dir():
        return ()
    entries: list[tuple[str, int, int]] = []
    candidates = [
        *root.glob("*.m64"),
        *root.glob("*.st"),
        *((root / "seeds").glob("*.m64") if (root / "seeds").is_dir() else ()),
        root / "seam_w201_candidate_pool.json",
    ]
    for p in candidates:
        low = p.name.lower()
        if low.startswith(("tmp_", "diag_", "probe_", "venturi_")):
            continue
        try:
            if p.is_symlink() or not p.is_file():
                continue
            st = p.stat()
            entries.append((str(p.relative_to(root)), st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    entries.sort()
    return tuple(entries)


def _sync_route_lab_once(*, force: bool = False) -> bool:
    """Incrementally rebuild pss_scene.json if PSS replays changed. Non-overlapping."""
    global _route_lab_last_fp
    if not ROUTE_LAB_EXTRACT_PSS.is_file():
        return False
    if not _route_lab_sync_lock.acquire(blocking=False):
        return False
    try:
        fp = _route_lab_fingerprint()
        if not fp or (not force and fp == _route_lab_last_fp):
            return False
        env = dict(os.environ)
        env.update(
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MALLOC_ARENA_MAX="2",
            CUDA_VISIBLE_DEVICES="",
            RAYON_NUM_THREADS="1",
        )
        cmd = ["nice", "-n", "15", sys.executable, str(ROUTE_LAB_EXTRACT_PSS), "--auto"]
        proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, text=True)
        if proc.returncode == 0:
            _route_lab_last_fp = fp
            return True
        logging.warning("Route Lab PSS auto-sync exited %d: %s", proc.returncode, (proc.stderr or proc.stdout)[-240:])
        return False
    except Exception as exc:
        logging.warning("Route Lab PSS auto-sync failed: %s", exc)
        return False
    finally:
        _route_lab_sync_lock.release()


def _route_lab_sync_loop() -> None:
    time.sleep(5)
    while True:
        _sync_route_lab_once()
        time.sleep(ROUTE_LAB_SYNC_INTERVAL_S)


INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>BitFS 0xA · Mission Control</title>
<style>
:root {
  color-scheme:dark; --line:#283449; --muted:#98a9c3; --text:#eaf1fc;
  --mint:#34d399; --sky:#38bdf8; --accent:#72e4cf; --red:#f87171; --gold:#fbbf24;
  --mono:'Noto Sans Mono',ui-monospace,monospace;
  font:13px system-ui,sans-serif; color:var(--text); background:#080e19;
}
* {box-sizing:border-box;min-width:0;scrollbar-width:thin;scrollbar-color:#344660 transparent}
html,body {margin:0;height:100vh;overflow:hidden}
body {background:radial-gradient(ellipse at 30% 0,#15233b55,transparent 75%)}
[hidden] {display:none!important}
h1,h2,h3,p {margin:0}
h1 {font-size:16px;letter-spacing:-.45px}
h2 {font-size:15px;letter-spacing:-.3px}
h3 {font-size:13px}
button,a,select,input {
  background:#1a273b;border:1px solid #304059;border-radius:6px;
  font:600 11px system-ui,sans-serif;color:#dbeafe;padding:5px 9px;text-decoration:none
}
button,a,select {cursor:pointer;white-space:nowrap}
button:hover,a:hover,select:hover {border-color:#6782a8;background:#223451;color:white}
:focus-visible {outline:2px solid var(--accent);outline-offset:1px}
button:disabled {opacity:.5;cursor:default}
svg {width:15px;height:15px;vertical-align:middle;fill:none;stroke:currentColor;stroke-width:1.65;stroke-linecap:round;stroke-linejoin:round}
.row {display:flex;gap:7px;align-items:center}
.grow {flex:1}
.clip {white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.sub {color:var(--muted);font-size:11px}
.good {color:var(--mint)} .bad {color:var(--red)} .warn {color:var(--gold)}
.plain {background:none;border:1px solid transparent;color:#a4b7d2;padding:3px 5px}
.primary,.tab.active {color:var(--accent);background:#103336;border-color:#235352}
.primary:hover {background:#155052;border-color:var(--accent)}
header {height:44px;background:#101928;border-bottom:1px solid var(--line);padding:0 16px;gap:16px!important}
.viz-nav {flex:none;white-space:nowrap}
.viz-nav a {color:var(--accent);text-decoration:none;border:1px solid #235352;background:#103336;border-radius:5px;padding:4px 7px;font-size:12px;font-weight:600}
.viz-nav a:hover,.viz-nav a:focus-visible {background:#155052;border-color:var(--accent)}
.logo {color:var(--accent);width:26px;height:26px}
#poll-pill,.badge,.rom,.count {font-size:11px;font-weight:700;border-radius:5px;padding:2px 6px;background:#223047}
#poll-pill.good {background:#103530}
#metrics {justify-content:space-evenly;gap:16px;margin:0 12px}
.meter {font-size:11px;flex:1;max-width:145px;color:var(--muted);font-variant-numeric:tabular-nums}
.meter b {color:var(--text);float:right;font-weight:600}
.meter[data-metric=VRAM] {min-width:max-content}
.meter[data-metric=VRAM] b {margin-left:4px}
.track {clear:both;display:block;height:3px;background:#283852;border-radius:6px;margin-top:4px;overflow:hidden}
.track i {display:block;height:100%;background:var(--accent);transition:width .4s}
#gcp {min-width:285px;text-align:left;max-width:none;flex:none}
#gcp-box {inset:48px 12px auto auto;margin:0;max-width:560px;max-height:50vh;white-space:pre-wrap;padding:16px}
main {height:calc(100vh - 44px);display:grid;grid-template-columns:1.4fr 1fr;gap:14px;padding:0 14px 12px;overflow:hidden}
section,aside,.library,.stack {display:flex;flex-direction:column;min-height:0}
.section-head {height:44px;flex:none;gap:9px}
section {container-type:inline-size}
#agent-summary {background:#103530;color:var(--mint);font-variant-numeric:tabular-nums;white-space:nowrap}
#inactive-toggle {color:var(--muted);padding:3px 7px}
#inactive-toggle::after {content:' ▾'}
#inactive-toggle[aria-expanded=true] {color:var(--text);border-color:#6782a8}
#inactive-toggle[aria-expanded=true]::after {content:' ▴'}
#agents-grid {
  display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;min-height:0;flex:1;overflow:auto;overflow-anchor:none;
  /* Fit the live rows first. Only expanded history needs extra scroll space. */
  --rows:var(--pairs,1);
  grid-auto-rows:minmax(clamp(32px,calc((100% + 8px)/var(--rows) - 8px),110px),1fr)
}
#agents-grid .card:nth-child(odd):nth-last-child(1 of :not([hidden])) {grid-column:1/-1}
@container (max-width:600px) {
  #agents-grid {grid-template-columns:1fr;--rows:var(--active,1)}
}
.panel,dialog {border:1px solid var(--line);background:linear-gradient(120deg,#152135,#101927);border-radius:11px;box-shadow:0 4px 14px #0002,inset 0 1px #ffffff07}
.card {padding:8px 10px;gap:6px;position:relative;overflow:hidden;container-type:size}
.card-head {gap:4px;height:23px;flex:none}
.card-head h3 {font-size:12.5px;letter-spacing:-.2px;flex-basis:auto}
.card-head .status,.card-head .age,.card-actions {flex:none}
.badge {color:var(--model);background:color-mix(in srgb,var(--model) 12%,transparent);max-width:31%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.status {font-size:11px;text-transform:capitalize}
.status:before {content:'●';font-size:9px;margin-right:4px}
.age {font-size:11px;color:#99abc4;font-variant-numeric:tabular-nums;white-space:nowrap}
.age[data-elapsed]::after {content:' ago'}
.commit-count {font:11px var(--mono);color:var(--mint)}
.card-actions {gap:1px}
.card-actions .plain {padding-inline:2px}
.log-box {position:relative;min-height:0;flex:1;display:flex;gap:6px}
.tail,#modal-pre {
  flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;overflow-anchor:none;cursor:zoom-in;
  padding:6px 8px;background:#080f1d;border:1px solid #223047;border-radius:6px;
  font:11.5px/1.46 var(--mono);color:#c6d5e8;white-space:pre-wrap;overflow-wrap:anywhere
}
.tail:hover {border-color:#3c5773}
.latest {position:absolute;bottom:7px;right:14px;border-radius:20px;background:#164866;color:white;box-shadow:0 2px 8px #0008}
.meta {color:#64748b} .tool {color:var(--sky)} .assistant {color:#f1f5f9}
.meta .result {color:#a5b4fc} .meta .assistant {color:var(--accent)} .meta .user {color:#fbbf24}
.num {color:#67e8f9} .sha {color:#c084fc}
.demo-choice {position:relative;flex:1;border:1px solid #304059;border-radius:6px;background:#101b2d;padding:3px 6px;font-size:11px;color:#b9c9df}
.demo-choice:focus-within {outline:2px solid var(--accent)}
.demo-choice:hover {border-color:#6782a8}
.demo-choice select {position:absolute;inset:0;width:100%;height:100%;opacity:0}
.demo-choice option {background:#101b2d;color:#b9c9df}
.controls button {height:26px;padding:3px 8px}
.changes {padding:8px 10px;gap:5px;height:94px;flex:none;margin-top:8px}
#changes {overflow:auto;flex:1;font-size:11.5px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:20px;align-content:start}
.change {padding:5px 0;border-top:1px solid #243045}
.change code {font:11px var(--mono)}
#screens {height:54%;min-height:0;display:flex;flex-direction:column}
#viewer-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-rows:minmax(0,1fr);gap:7px;min-height:0;flex:1}
#viewer-grid:has(.screen:only-child) {grid-template-columns:1fr}
#tile-cap, #speed-ctl {gap:2px;background:#101b2d;border:1px solid #304059;border-radius:8px;padding:2px}
#tile-cap button, #speed-ctl button {padding:2px 8px;background:none;border:1px solid transparent;font-size:12px}
#tile-cap button:hover, #speed-ctl button:hover {background:#223451}
#tile-cap [aria-pressed=true], #speed-ctl [aria-pressed=true] {background:#103a3b;border-color:#277065;color:var(--accent)}
#viewer-grid:empty:before {content:'Select Watch on an agent to open a viewer.';grid-column:1/-1;align-self:center;text-align:center;color:var(--muted)}
/* Keep eight 54px funnel rows and both toolbars in view on 900px-tall desktops. */
#screens:has(#viewer-grid:not([hidden]) .screen:nth-child(2):last-child) {
  max-height:min(15vw + 103px,max(320px,100vh - 580px))
}
.screen {border:1px solid #314059;border-radius:9px;overflow:hidden;background:#101a2a;display:flex;flex-direction:column;min-height:0;container-type:inline-size}
.screen-head {padding:4px 7px;font-size:11px;line-height:16px}
.demo-title {display:flex;align-items:center;gap:6px;overflow-wrap:anywhere}
.new {font:800 10px/14px system-ui,sans-serif;letter-spacing:.3px;flex:none;color:var(--mint)}
.provenance {flex:none;white-space:nowrap;border-radius:999px;padding:1px 7px;font:800 10px/14px system-ui,sans-serif;letter-spacing:.3px}
.provenance.frame0 {background:#064e3b;color:#34d399;border:1px solid #10b98188}
.provenance.edited {background:#78350f;color:#fbbf24;border:1px solid #f59e0b99}
.tag-pill {flex:none;white-space:nowrap;border-radius:999px;padding:1px 6px;font:700 10px/14px system-ui,sans-serif;letter-spacing:.2px;border:1px solid #334155;color:#cbd5e1;background:#1e293b;cursor:pointer}
.tag-pill.pss {background:#1e1b4b;color:#a5b4fc;border-color:#6366f188}
.tag-pill.bitfs {background:#451a03;color:#fdba74;border-color:#f9731688}
.tag-pill.pin {background:#164e63;color:#67e8f9;border-color:#06b6d488}
.tag-pill.star {background:#422006;color:#fde047;border-color:#eab30899}
.tag-pill.zxa {background:#052e16;color:#4ade80;border-color:#22c55e88}
.tag-pill.hxa {background:#0c4a6e;color:#38bdf8;border-color:#0ea5e988}
#demo-tag-bar {display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:4px}
#demo-tag-bar .tag-label {font:700 10px/16px system-ui,sans-serif;color:var(--muted);margin-right:2px}
.tag-chip {border-radius:999px;padding:2px 8px;font:700 11px/15px system-ui,sans-serif;border:1px solid #334155;background:#0f172a;color:#94a3b8;cursor:pointer;transition:all .12s}
.tag-chip:hover {border-color:#64748b;color:#e2e8f0}
.tag-chip.active {box-shadow:0 0 0 1px currentColor inset}
.tag-chip.pss.active {background:#1e1b4b;color:#a5b4fc;border-color:#818cf8}
.tag-chip.bitfs.active {background:#451a03;color:#fdba74;border-color:#fb923c}
.tag-chip.pin.active {background:#164e63;color:#67e8f9;border-color:#22d3ee}
.tag-chip.star.active {background:#422006;color:#fde047;border-color:#facc15}
.tag-chip.zxa.active {background:#052e16;color:#4ade80;border-color:#4ade80}
.tag-chip.hxa.active {background:#0c4a6e;color:#38bdf8;border-color:#38bdf8}
.tag-chip.clear {background:transparent;border-style:dashed;color:#94a3b8;font-weight:600}
.tag-chip.clear:hover {color:#f8fafc;border-color:#94a3b8}
[data-phase=before] {--phase:#94a3b8}
[data-phase=inside] {--phase:#38bdf8}
[data-phase=after] {--phase:#10b981}
.phase-pill {
  flex:none;white-space:nowrap;border-radius:999px;padding:1px 6px;font:800 10px/14px system-ui,sans-serif;
  color:color-mix(in srgb,var(--phase) 82%,white);background:color-mix(in srgb,var(--phase) 13%,transparent);
  border:1px solid color-mix(in srgb,var(--phase) 54%,transparent)
}
.funnel-what {color:#bbcbe0;font-size:10.5px;line-height:14px;letter-spacing:-.16px}
.screen-head .funnel-what {margin-left:3px}
.screen-head .phase-pill:not([hidden]) ~ small {display:none}
.screen-head .phase-pill:not([hidden]) + b {margin-left:auto}
.screen-head .provenance,.screen-head .phase-pill {font-size:9.5px;padding-inline:6px;letter-spacing:.15px}
@container (max-width:265px) {
  .screen-head .phase-pill:not([hidden]) + b {display:none}
  .screen-head .provenance,.screen-head .phase-pill {font-size:9px;letter-spacing:0;padding-inline:4px}
}
.screen-head .demo-choice {font-size:11.5px;font-weight:600;letter-spacing:-.15px;gap:3px;padding:1px 2px;border-color:transparent;background:transparent;color:var(--text)}
.screen-head .demo-choice:hover {background:#223451}
.screen-head .demo-title {gap:4px;margin:2px 0 1px 3px}
@container (max-width:215px) {
  #viewer-grid .demo-title:has(.phase-pill:not([hidden])) {flex-direction:column;align-items:flex-start;gap:1px}
}
.screen-head .row {gap:4px}
.screen-head .demo-title b {color:var(--model)}
.screen-head small {font-size:10.5px;color:#c4d4ef}
.screen-head a,.screen-head button {flex:none;font-size:15px;line-height:16px;padding:0 4px}
iframe {width:100%;flex:1;min-height:0;border:0;display:block;background:black}
.log-box .screen {width:max(48%,210px);flex:none}
.log-box .screen-head {padding:1px 4px}
.log-box .screen-head .funnel-what {display:none}
.library {flex:1;margin-top:12px;padding:10px 12px 0;gap:9px;overflow:hidden;container-type:inline-size}
#demo-search {width:42%;background:#0c1525;font-weight:400;font-size:12px}
#demo-filters {display:grid;gap:9px}
#demo-tabs {gap:4px;flex-wrap:wrap}
#demo-tabs .funnels:not(.active) {color:var(--sky);border-color:#286286;background:#12324a}
#mark-all {font-weight:500}
#mark-all:enabled:hover {color:var(--accent)}
.tab {border-radius:20px;padding:4px 7px;font-size:11px}
.credit {color:var(--sky);white-space:nowrap;font-size:10.5px;font-weight:600}
#demo-list {overflow:auto;min-height:0;flex:1}
.demo-row {padding:8px 2px;border-top:1px solid var(--line);gap:8px}
.demo-info {gap:6px;flex-wrap:wrap}
.demo-name {font-size:12px;font-weight:600;margin-bottom:4px}
.demo-row.active .demo-name {color:var(--accent)}
.demo-row.funnel {display:grid;grid-template-columns:1fr auto auto;row-gap:0;padding:3px 2px}
.funnel .demo-name {line-height:15px;margin-bottom:0}
.funnel .funnel-what {grid-column:1/-1}
.phase-split {
  display:inline-flex;align-items:center;gap:5px;white-space:nowrap;border:1px solid var(--line);
  background:linear-gradient(90deg,#94a3b8 0 var(--p0),#38bdf8 var(--p0) var(--p1),#10b981 var(--p1) 100%)
    bottom / 100% 2px no-repeat #0b1526;
  padding:0 6px 2px;border-radius:5px;font-size:10.5px;line-height:14px;font-variant-numeric:tabular-nums
}
.phase-split span {color:color-mix(in srgb,var(--phase) 80%,white)}
@container (max-width:590px) {
  #demo-tabs {gap:3px}
  .tab {padding-inline:4px}
  .funnel .demo-info {gap:3px 4px}
  .funnel:has(.credit) .demo-name {font-size:11.5px;letter-spacing:-.25px}
  .funnel .funnel-what {letter-spacing:-.26px}
  .phase-split {gap:4px;padding-inline:4px}
}
@container (max-width:550px) {
  .funnel .funnel-what {white-space:normal}
}
@container (max-width:485px) {
  #demo-tabs {display:grid;grid-template-columns:repeat(auto-fit,minmax(80px,1fr))}
}
.rom {font-size:10px;padding:1px 5px;color:#bdd4ff}
.instant {color:#ffd477}
#player {flex:1;gap:5px;padding:10px}
#player > .row {flex-wrap:wrap}
#jump {flex:none}
#viewer-frame {border-radius:6px}
#viewer-frame[src="about:blank"] {visibility:hidden}
#jump-frame {width:calc(10ch + 34px);font-variant-numeric:tabular-nums}
#log-modal {width:min(1040px,92vw);height:80vh;padding:16px;color:inherit}
#log-modal[open] {display:flex;flex-direction:column;gap:12px}
#chart-modal {width:min(1260px,95vw);max-height:92vh;padding:14px;color:inherit}
#chart-modal[open] {display:flex;flex-direction:column;gap:10px}
.chart-stage {flex:1;min-height:0;overflow:auto;display:flex;align-items:center;justify-content:center;background:#070d1a;border:1px solid #223047;border-radius:8px;padding:8px}
#chart-modal-img {max-width:100%;max-height:76vh;width:auto;height:auto;display:block;border-radius:4px}
#charts-strip {display:grid;grid-template-columns:repeat(auto-fit,minmax(84px,1fr));gap:6px;flex:none;padding-bottom:7px;border-bottom:1px solid var(--line)}
.chart-thumb {
  display:flex;flex-direction:column;gap:3px;padding:4px;text-align:left;background:#0c1525;
  border:1px solid #26354d;border-radius:7px;overflow:hidden;color:var(--text)
}
.chart-thumb:hover {border-color:var(--accent);background:#122038}
.chart-thumb img {width:100%;height:50px;object-fit:cover;border-radius:4px;background:#070d1a;display:block}
.chart-thumb span {font-size:10px;line-height:13px;font-weight:600;color:#c9d8ec}
.charts-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;padding:6px 0 12px}
.chart-card {
  display:flex;flex-direction:column;gap:6px;padding:8px;text-align:left;background:#0c1525;
  border:1px solid #26354d;border-radius:9px;color:var(--text)
}
.chart-card:hover {border-color:var(--accent);background:#122038}
.chart-card img {width:100%;height:145px;object-fit:contain;border-radius:6px;background:#070d1a;display:block}
.chart-card b {font-size:11.5px;line-height:15px;white-space:normal}
.chart-card small {font-size:10.5px;line-height:14px;color:var(--muted);font-weight:400;white-space:normal}
dialog::backdrop {background:#030711bb;backdrop-filter:blur(4px)}
#modal-pre {cursor:text;font-size:13px;padding:14px}
input[type=checkbox] {accent-color:var(--mint)}
@container (max-width:430px) {
  .card-head {gap:3px}
  .card-head .badge {font-size:10.5px;padding-inline:5px;letter-spacing:-.2px}
  .card-head h3 {font-size:12px;letter-spacing:-.3px}
  .commit-count,.age[data-elapsed]::after {display:none}
}
@container (max-width:370px) {
  .card-head .badge {display:none}
  .card-head h3 {color:var(--model)}
}
@container (max-width:330px) {
  .card-head .age,.card-actions .copy {display:none}
  .card-head h3 {font-size:11.5px}
}
@container (max-height:100px) {
  .log-box .tail {padding-block:2px}
}
@container (max-height:80px) {
  .card .controls {display:none}
}
@container (max-height:50px) {
  .card-head {height:100%}
  .card .log-box {display:none}
}
@media(max-width:1280px) {
  header {gap:9px!important;padding:0 9px;overflow-x:auto}
  header h1 {white-space:nowrap}
  #metrics {gap:8px;margin:0}
  .meter {font-size:10px}
  .meter[data-metric=GPU] {flex:.75}
}
@media(max-width:1100px),(max-height:760px) {
  #changes {grid-template-columns:1fr}
  header {overflow-x:auto} header>* {flex-shrink:0} #metrics {min-width:480px}
  .section-head {height:auto;min-height:42px;flex-wrap:wrap;padding:5px 0}
  main {padding:0 6px 6px;gap:6px}
}
@media(max-width:900px) {
  html,body {height:auto;min-height:100vh;overflow-y:auto;overflow-x:hidden}
  main {height:auto;display:flex;flex-direction:column;overflow:visible;padding:0 8px 18px;gap:10px}
  section {flex:none;height:auto}
  #agents-grid {max-height:46vh;min-height:180px}
  aside {flex:none;height:auto;overflow:visible;gap:10px}
  #screens {height:auto;max-height:none!important;flex:none}
  #viewer-grid {grid-template-columns:1fr;min-height:220px}
  #viewer-grid .screen {height:min(66vw,320px)}
  #player {flex:none;height:auto}
  #viewer-frame {flex:none;width:100%;aspect-ratio:4/3;height:auto;max-height:55vh;min-height:220px}
  .library {flex:none;margin-top:0;height:auto;min-height:420px;overflow:visible;padding-bottom:10px}
  #demo-filters > .row {flex-wrap:wrap}
  #demo-search {width:100%}
  #charts-strip {grid-template-columns:repeat(2,minmax(0,1fr))}
  #demo-list {flex:none;min-height:360px;max-height:70vh;overflow:auto}
  #log-modal .row,#now-playing {flex-wrap:wrap}
}
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute;width:0;height:0" aria-hidden="true">
  <symbol id="copy" viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5V3H3V16H5"/></symbol>
  <symbol id="expand" viewBox="0 0 24 24"><path d="M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15"/></symbol>
  <symbol id="monitor" viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M12 11H19V17H12Z"/></symbol>
</svg>
<header class="row">
  <svg class="logo" viewBox="0 0 28 28"><path d="M2 8 14 2 26 8 14 14Z M2 14 14 20 26 14 M2 20 14 26 26 20"/></svg>
  <h1>BitFS 0xA <span style="color:#95a8c4">/</span> Mission Control</h1>
  <nav class="row viz-nav" aria-label="3D route inspectors">
    <a href="/viz/bitfs.html">BitFS 3D</a>
    <a href="/viz/pss.html">PSS 3D</a>
    <a href="/pss-atlas/">PSS Atlas</a>
    <a href="/bitfs-atlas/">BitFS Atlas</a>
  </nav>
  <span id="poll-pill">Syncing</span>
  <div id="metrics" class="row grow"></div>
  <button id="gcp" class="meter" popovertarget="gcp-box"></button>
  <div id="gcp-box" class="panel" popover></div>
</header>
<main>
  <section>
    <div class="row section-head">
      <h2>Agent activity</h2><span class="count">W6</span><span class="count" id="agent-summary" aria-live="polite"></span>
      <button id="inactive-toggle" aria-controls="agents-grid" aria-expanded="false" hidden></button><span class="grow"></span>
      <button id="open-all">Fill Grid</button><button id="close-all">Close All Viewers</button>
    </div>
    <div id="agents-grid"></div>
    <article class="panel stack changes">
      <div class="row"><h3 class="grow">Worktree updates</h3><span class="sub" id="changes-summary"></span></div>
      <div id="changes"></div>
    </article>
  </section>
  <aside>
    <div id="screens">
      <div class="row section-head"><h2 id="screen-title">Mario viewers</h2><span id="viewer-count" class="count"></span>
        <span class="grow sub">Muted · Loop</span><button id="back" hidden>← Back to Grid</button>
        <div id="speed-ctl" class="row" role="group" aria-label="Replay playback speed">
          <button data-speed="auto" aria-pressed="true" title="Automatic speed by clip length">Auto</button><button data-speed="0.25" aria-pressed="false">0.25×</button><button data-speed="0.5" aria-pressed="false">0.5×</button><button data-speed="1" aria-pressed="false">1×</button><button data-speed="2" aria-pressed="false">2×</button><button data-speed="4" aria-pressed="false">4×</button>
        </div>
        <div id="tile-cap" class="row" role="group" aria-label="Live tile limit">
          <button aria-pressed="false">1</button><button aria-pressed="true">2</button><button aria-pressed="false">4</button>
        </div>
      </div>
      <div id="viewer-grid"></div>
      <div id="player" class="stack panel" hidden>
        <h3 class="demo-title" id="now-playing">
          <span></span><span class="provenance"></span><span class="phase-pill" hidden></span><b class="new" hidden>NEW</b>
        </h3>
        <p class="sub" id="now-playing-sub"></p>
        <iframe id="viewer-frame" src="about:blank" title="Demo player"></iframe>
        <div class="row">
          <a id="dl-btn" download>↓ .m64</a><a id="dl-st-btn" download>↓ .st</a>
          <form id="jump" class="row"><input id="jump-frame" type="number" required min="0" step="1" aria-label="Jump frame"><button>Jump</button></form>
          <span class="grow"></span><a id="open-tab-btn" target="_blank" rel="noopener">Open Full Viewer ↗</a>
        </div>
      </div>
    </div>
    <div class="library panel">
      <div id="demo-filters">
        <div class="row"><h2>Demo gallery</h2><span id="demo-count" class="sub grow"></span>
          <button id="mark-all" class="plain" title="Mark every playable demo watched in this browser">Mark all watched</button>
          <input id="demo-search" type="search" aria-label="Search demos" placeholder="Search titles, ROMs, files…">
        </div>
        <div id="demo-tabs" class="row" role="group" aria-label="Filter demos"></div>
        <div id="demo-tag-bar" role="group" aria-label="Filter by tags (multi-select)"></div>
      </div>
      <div id="charts-strip" hidden aria-label="Trajectory and heatmap charts"></div>
      <div id="demo-list"></div>
    </div>
  </aside>
</main>
<template id="agent-template">
  <article class="panel stack card">
    <div class="row card-head">
      <span class="badge"></span><h3 class="grow clip"></h3>
      <span class="commit-count"></span><span class="status"></span><span class="age"></span>
      <div class="row card-actions">
        <button class="plain copy" title="Copy log"><svg><use href="#copy"/></svg></button>
        <button class="plain expand" title="Expand log"><svg><use href="#expand"/></svg></button>
      </div>
    </div>
    <div class="log-box"><div class="tail" tabindex="0" role="log"></div><button class="latest" hidden>↓ Latest</button></div>
    <div class="row controls">
      <div class="demo-choice row">
        <span class="provenance" hidden></span><span class="clip grow"></span><b class="new" hidden>NEW</b>▾
        <select aria-label="Agent demo"></select>
      </div>
      <button class="watch" title="Play this agent’s latest replay">▶ Play</button>
      <button class="hide-viewer plain" title="Hide Viewer" aria-label="Hide Viewer" hidden>×</button>
      <button class="inline" title="Show viewer inside this card"><svg><use href="#monitor"/></svg></button>
    </div>
  </article>
</template>
<template id="tile-template">
  <div class="screen">
    <div class="screen-head">
      <div class="row">
        <div class="demo-choice row">
          <span class="grow clip"></span><b class="new" hidden>NEW</b>▾
          <select aria-label="Tile demo"></select>
        </div>
        <a class="plain" target="_blank" rel="noopener" title="Open Full Viewer ↗">↗</a>
        <button class="plain" title="Hide Viewer">×</button>
      </div>
      <div class="demo-title"><span class="provenance"></span><span class="phase-pill" hidden></span><b class="clip"></b><small class="grow clip"></small></div>
      <p class="funnel-what clip" hidden></p>
    </div>
  </div>
</template>
<dialog id="log-modal">
  <div class="row"><h2 id="modal-title" class="grow"></h2><span id="lines" class="sub"></span>
    <label class="row"><input type="checkbox" id="live-tail" checked>Live tail</label>
    <button id="copy-modal">Copy</button><button id="close-modal">Close ×</button>
  </div>
  <div class="log-box"><div id="modal-pre" role="log" tabindex="0"></div><button class="latest" hidden>↓ Latest</button></div>
</dialog>
<dialog id="chart-modal">
  <div class="row">
    <div class="grow">
      <h2 id="chart-modal-title"></h2>
      <p id="chart-modal-caption" class="sub"></p>
    </div>
    <a id="chart-modal-open" target="_blank" rel="noopener">Open Full PNG ↗</a>
    <a id="chart-modal-dl" download>↓ Download</a>
    <button id="close-chart-modal">Close ×</button>
  </div>
  <div class="chart-stage"><img id="chart-modal-img" alt=""></div>
</dialog>
<script>
const $ = id => document.getElementById(id);
const cards = new Map();
const screens = new Map();
let agents = [], demos = [], charts = [], group = 'ALL', activeDemo = null;
const number = n => n.toLocaleString('en-US');
const esc = s => String(s).replace(/[&<>"']/g,c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function put(el, value) {
  if (el.textContent !== value) el.textContent = value;
}
function markup(el, html) {
  if (el.lastMarkup !== html) {
    el.innerHTML = html;
    el.lastMarkup = html;
  }
}

function colorLine(line) {
  const prefix = line.match(/^(?:\[?\d{2}:\d{2}:\d{2}\]?\s+)?(?:\[(?:result|assistant|tool|user)\]\s+)?/i)[0];
  const status = line.replace(/\b0 (?:failed|errors?)\b/gi,'');
  const cls = /\[tool\]/i.test(line) ? 'tool'
    : /\b(error|fail(?:ed)?|panic|flagged)\b/i.test(status) ? 'bad'
    : /\b(warn(?:ing)?|timeout|retry|WIP)\b/i.test(line) ? 'warn'
    : /\b(pass(?:ed)?|ok|verified|completed|committed|merged|deck)\b/i.test(line) ? 'good'
    : /\b(cargo|git|bash|run_command)\b|^(?:\$ |→ |← |exec$|> build|apply_patch)/i.test(line) ? 'tool'
    : /\[assistant\]|\bsummary\b|^#|^codex$/.test(line) ? 'assistant' : '';
  const text = esc(line.slice(prefix.length))
    .replace(/\b(f=?[\d,]+|\d+f\b|[-+]?\d+(?:\.\d+)?\s*u\/f|[bn]?fv[=+-]?\d+(?:\.\d+)?|n[xyz]=[-+.\d]+|L\d+A\d+)\b|\b(?:0x[\da-f]+|[\da-f]{7,40})\b/gi,
      (match,metric) => '<span class="'+(metric?'num':'sha')+'">'+match+'</span>');
  const tag = esc(prefix).replace(/\[(tool|result|assistant|user)\]/,'<span class="$1">[$1]</span>');
  return '<span class="meta">'+tag+'</span><span class="'+cls+'">'+text+'</span>';
}

// Freeze the visible window while reading. Polls can roll the entire tail
// off the server, so keep the newest response separately until re-lock.
function bindLog(el) {
  const latest = el.nextElementSibling;
  let stickToBottom = true, pending = '', displayed = null;
  function paint(force = false) {
    if (!stickToBottom || (!force && pending === displayed)) return;
    if (pending !== displayed) {
      el.innerHTML = pending.split('\n').map(colorLine).join('\n');
      displayed = pending;
    }
    el.scrollTop = el.scrollHeight;
  }
  function lock() {
    stickToBottom = true;
    latest.hidden = true;
    paint(true);
  }
  latest.onclick = lock;
  el.onscroll = () => {
    if (el.scrollHeight - el.scrollTop - el.clientHeight > 24) {
      stickToBottom = false;
      latest.hidden = false;
    } else if (!stickToBottom) lock();
  };
  new ResizeObserver(() => paint(true)).observe(el);
  return (text, reset = false) => {
    pending = text;
    if (reset) lock();
    else paint();
  };
}
async function copyLog(button, el) {
  const old = button.innerHTML;
  button.disabled = true;
  try {
    await navigator.clipboard.writeText(el.textContent);
    button.textContent = '✓';
  } catch {
    button.textContent = 'Copy failed';
  }
  setTimeout(() => {button.innerHTML = old; button.disabled = false},1200);
}
const modal = $('log-modal'), live = $('live-tail'), modalLog = bindLog($('modal-pre'));
let modalId, timer, request;
async function refreshModal() {
  if (!modal.open || request) return;
  const controller = request = new AbortController();
  try {
    const r = await fetch('/api/log/'+encodeURIComponent(modalId), {signal:controller.signal});
    if (!r.ok) throw Error();
    const text = await r.text();
    if (request !== controller) return;
    modalLog(text);
    put($('lines'), (text ? text.split('\n').length : 0)+' lines');
  } catch {
    if (!controller.signal.aborted) put($('lines'),'Refresh failed');
  } finally {
    if (request === controller) request = null;
  }
}
function openLog(a) {
  modalId = a.id;
  put($('modal-title'),a.name);
  put($('lines'),'');
  live.checked = true;
  modal.showModal();
  modalLog(a.tail.join('\n'),true);
  refreshModal();
  timer = setInterval(() => {if (live.checked) refreshModal()},2500);
}
function cancelRefresh() {request?.abort();request = null}
modal.onclose = () => {clearInterval(timer);cancelRefresh()};
live.onchange = () => live.checked ? refreshModal() : cancelRefresh();
$('close-modal').onclick = () => modal.close();
$('copy-modal').onclick = e => copyLog(e.currentTarget,$('modal-pre'));
const chartModal = $('chart-modal');
function openChart(c) {
  if (!c) return;
  put($('chart-modal-title'), c.title);
  put($('chart-modal-caption'), c.caption || c.file);
  $('chart-modal-open').href = c.url;
  $('chart-modal-dl').href = c.url;
  $('chart-modal-dl').download = c.file;
  const img = $('chart-modal-img');
  img.src = c.url;
  img.alt = c.title;
  chartModal.showModal();
}
$('close-chart-modal').onclick = () => chartModal.close();
chartModal.onclick = e => { if (e.target === chartModal) chartModal.close(); };

const metrics = ['CPU load','RAM','Disk','GPU','VRAM'];
for (const name of metrics) {
  const el = document.createElement('div');
  el.className = 'meter';
  el.dataset.metric = name;
  $('metrics').append(el);
}
function meter(el, label, value, ratio, hint) {
  if (!el.childElementCount) el.innerHTML = '<b></b>'+label+'<span class="track"><i></i></span>';
  put(el.firstElementChild,value);
  el.title = hint;
  const bar = el.querySelector('i');
  bar.style.width = Math.max(0,Math.min(100,ratio*100))+'%';
  bar.style.background = ratio >= .9 ? 'var(--red)' : ratio >= .75 ? 'var(--gold)' : 'var(--accent)';
}
function renderSystem(s, gcp) {
  const g = s.gpu, boxes = $('metrics').children;
  const vramGB = mb => Number((mb/1024).toFixed(1));
  const values = [
    [s.load[0]+' / '+s.ncpu,s.load[0]/s.ncpu,'1, 5, 15 min load · '+s.load.join(' / ')],
    [s.mem_used_gb.toFixed(1)+' GB',s.mem_used_gb/s.mem_total_gb,s.mem_avail_gb+' GB available'],
    [s.disk_free_gb.toFixed(0)+' GB free',1-s.disk_free_gb/s.disk_total_gb,s.disk_total_gb+' GB total'],
    g.available && [g.util_pct+'%',g.util_pct/100,g.name+' · '+g.power_w+' W'],
    g.available && [vramGB(g.vram_used_mb)+'/'+vramGB(g.vram_total_mb)+' GB',
      g.vram_used_mb/g.vram_total_mb,g.vram_total_mb+' MB total']
  ];
  metrics.forEach((name,i) => meter(boxes[i],name,...(values[i] || ['N/A',0,'No GPU telemetry'])));
  const fleet = gcp.vms.length+(gcp.vms.length===1?' VM':' VMs')+' · '+gcp.total_vcpus+' vCPUs · ~$'+gcp.est_usd_hr.toFixed(2)+'/hr';
  meter($('gcp'),'GCP Spot',gcp.error ? 'Update failed' : gcp.updated_at ? fleet : 'Checking…',
    gcp.est_usd_hr/3,'Running Spot VMs · estimated spend against $3.00/hr budget');
  put($('gcp-box'),[gcp.error || 'GCP Spot · '+gcp.total_vcpus+' active vCPUs',
    ...gcp.vms.map(v => [v.name,v.zone,v.machine,v.agent,v.status,'$'+v.est_usd_hr+'/hr'].join(' · '))].join('\n'));
}

const shortTitle = d => d.credit ? '9× C4 → C5 · '+Math.round(d.inputs/30)+'s' : d.title.replace(/^BitFS 0×A (Seam #1 )?— /,'')
  .replace(/^Funnel Mouth \d+B?: /,'').replace('PUSpeed 3-Hop Return','PUSpeed Return')
  .replace(/ (?:Chain )?\(\d+f\)$/,'')
  .replace(/ \((?!Full ).+?\)$/,'').replace('Mounted v5 Search Seed','Mounted v5 seed')
  .replace('Sub-Lava Dry Extract','Sub-lava dry').replace('Consecutive Dry','Dry');
const cardTitle = d => d.credit ? '9× · '+Math.round(d.inputs/30)+'s' : shortTitle(d).replace('PUSpeed Return','PU Return')
  .replace('Upper Deck → Bowser 2 Pipe','Bowser 2 Pipe').replace(/^P84 Cycle-(\d) /,'C$1 ');
const model = a => a.name.split(' — ')[0];
const playable = d => d.kind === 'm64' && d.playable;
const LATEST = 'latest';

// One version per token. Retain sub-second precision for quick re-exports.
const watchedKey = 'venturi.dashboard.watched.v1';
const speedKey = 'venturi.dashboard.speed.v1';
const validSpeeds = new Set([0.25, 0.5, 1, 2, 4]);
function readSpeedPref() {
  try {
    const raw = localStorage.getItem(speedKey);
    if (raw === 'auto' || raw === null) return 'auto';
    const n = Number(raw);
    if (validSpeeds.has(n)) return n;
  } catch { /* Storage may be blocked. */ }
  return 'auto';
}
let speedPref = readSpeedPref();
function autoSpeedFor(d, start) {
  return d.group === 'Funnel Mouths' || d.inputs - start <= 600 ? 1 : d.inputs - start <= 3000 ? 2 : 4;
}
function resolvedSpeedFor(d, start) {
  return speedPref === 'auto' ? autoSpeedFor(d, start) : speedPref;
}
function syncSpeedButtons() {
  const cur = String(speedPref);
  for (const b of $('speed-ctl').querySelectorAll('button')) {
    b.setAttribute('aria-pressed', String(b.dataset.speed === cur));
  }
}
function applySpeedPref(next, persist = true) {
  speedPref = next === 'auto' ? 'auto' : (validSpeeds.has(Number(next)) ? Number(next) : 'auto');
  if (persist) {
    try { localStorage.setItem(speedKey, String(speedPref)); } catch {}
  }
  syncSpeedButtons();
  // Push live speed immediately to every loaded tile & player iframe (zero reload!).
  if (activeDemo) {
    const start = activeDemo.paired_st ? 0 : ($('jump-frame').valueAsNumber || activeDemo.start || 0);
    const sp = resolvedSpeedFor(activeDemo, start);
    $('viewer-frame').contentWindow?.postMessage({type:'sm64-tile-speed', speed:sp}, location.origin);
    const sub = $('now-playing-sub');
    if (!activeDemo.funnel_what) put(sub, activeDemo.desc+' · f'+number(start)+' · '+sp+'×');
  }
  for (const tile of screens.values()) {
    const d = tile._demo;
    const sp = d ? resolvedSpeedFor(d, d.paired_st ? 0 : d.start) : (speedPref === 'auto' ? 1 : speedPref);
    tile.querySelector('iframe')?.contentWindow?.postMessage({type:'sm64-tile-speed', speed:sp}, location.origin);
    if (tile.dataset.src) {
      const u = new URL(tile.dataset.src, location.href);
      u.searchParams.set('speed', String(sp));
      tile.dataset.src = u.pathname + u.search;
    }
    const meta = tile.querySelector('.sub');
    if (d && meta && !(d.group === 'Funnel Mouths' && d.paired_st)) {
      put(meta, jumpLabel(d)+' · '+sp+'×');
    }
  }
}
syncSpeedButtons();
for (const b of $('speed-ctl').querySelectorAll('button')) {
  b.onclick = () => applySpeedPref(b.dataset.speed, true);
}
function readWatched() {
  try {
    const saved = JSON.parse(localStorage.getItem(watchedKey));
    if (saved && typeof saved === 'object' && !Array.isArray(saved)) return saved;
  } catch { /* Storage may be blocked or contain malformed data. */ }
  return {};
}
let watched = readWatched();
const isNew = d => playable(d) && watched[d.token] !== d.mtime;
function markWatched(items) {
  const fresh = items.filter(isNew);
  if (!fresh.length) return;
  for (const d of fresh) watched[d.token] = d.mtime;
  try {
    localStorage.setItem(watchedKey,JSON.stringify(watched));
  } catch { /* Keep the current session usable without persistent storage. */ }
}
window.addEventListener('storage',event => {
  if (event.key === speedKey || event.key === null) {
    applySpeedPref(readSpeedPref(), false);
  }
  if (event.key !== watchedKey && event.key !== null) return;
  watched = readWatched();
  renderReplays();
});
$('mark-all').onclick = () => {markWatched(demos);renderReplays()};

const fileUrl = d => '/m64/'+encodeURIComponent(d.token);
const provenance = d => '<span class="provenance '+esc(d.provenance)+'">'+esc(d.provenance_label)+'</span>';
const jumpLabel = d => d.paired_st ? '⚡ .st + pads' : d.start ? '⚡ .st f'+number(d.start) : 'f0';
function urls(d, start = d.start) {
  if (d.paired_st) start = 0;
  const speed = resolvedSpeedFor(d, start);
  const q = new URLSearchParams(d.viewer_params || {title:d.title,version:d.rom,m64:fileUrl(d)});
  q.set('start',start);
  if (d.track === 'bitfs') q.set('obj','27');
  else q.delete('obj');
  const state = d.paired_st || (start ? '/api/st-for/'+encodeURIComponent(d.token)+'?frame='+start : '');
  if (state) q.set('state',state);
  else q.delete('state');
  const full = '/sm64-viewer/?'+q;
  const phases = d.phases ? '&p0='+d.phases.before_end+'&p1='+d.phases.inside_end : '';
  return {full,state,speed,embed:full+'&embed=1&loop=1&mute=1&autoplay=1&speed='+speed+phases};
}
function syncScreens() {
  put($('viewer-count'),String(screens.size));
  for (const [id,card] of cards) {
    const screen = screens.get(id);
    const inline = screen && screen.parentNode !== $('viewer-grid');
    card.hide.hidden = !screen;
    card.watch.title = 'Play latest · '+card.agent.name;
    card.watch.classList.toggle('primary',!!screen);
    card.inline.title = inline ? 'Move to viewer grid' : 'Show viewer inside this card';
  }
}
let tileCap = 2, nextBoot = 0, bootTimer = null, followRoster = true;
// Navigating an iframe aborts its in-flight downloads. Keep one document
// per slot and queue only the latest click while its scripts are loading.
const loads = new WeakMap();
function sendPendingClip(frame, slot) {
  if (!slot.ready || !slot.pending) return;
  frame.contentWindow.postMessage({type:'sm64-tile-load',query:slot.pending},location.origin);
  slot.pending = null;
}
function loadClip(frame, embed) {
  const slot = loads.get(frame);
  if (!slot) {
    loads.set(frame,{watch:1,ready:false});
    frame.src = embed+'&watch=1';
    return;
  }
  slot.settled = false;
  slot.pending = new URL(embed+'&watch='+(++slot.watch),location.href).search;
  sendPendingClip(frame,slot);
}
function setGridPaused(paused) {
  for (const tile of screens.values()) {
    tile.querySelector('iframe')?.contentWindow?.postMessage({type:'sm64-tile-pause',paused},location.origin);
  }
}
const phaseLabels = {before:'BEFORE',inside:'IN FUNNEL',after:'AFTER RANGE'};
window.addEventListener('message', event => {
  if (event.origin !== location.origin || !event.source) return;
  const {type,phase} = event.data || {};
  if (!['sm64-tile-ready','sm64-tile-phase','sm64-tile-settled'].includes(type)) return;
  // Match the live frame, so a late message cannot update a replacement tile.
  const frame = [...document.querySelectorAll('.screen iframe,#viewer-frame')].find(f => f.contentWindow === event.source);
  const slot = loads.get(frame);
  if (!slot) return;
  const gallery = frame === $('viewer-frame');
  if (type === 'sm64-tile-ready') {
    slot.ready = true;
    sendPendingClip(frame,slot);
    // The visible section may have changed while the scripts were loading.
    if (gallery !== !!activeDemo) event.source.postMessage({type:'sm64-tile-pause',paused:true},location.origin);
    return;
  }
  if (event.data.watch !== String(slot.watch)) return;
  if (type === 'sm64-tile-settled') {
    slot.settled = true;
    if (gallery && !activeDemo) clearGalleryFrame();
  } else if (Object.hasOwn(phaseLabels,phase)) {
    const pill = frame.parentElement.querySelector('.phase-pill');
    if (!pill) return;
    pill.dataset.phase = phase;
    put(pill,phaseLabels[phase]);
    pill.hidden = false;
  }
});

// Pick from the current slots at each tick. Removing a slot cancels its pending boot.
function scheduleGrid() {
  if (bootTimer !== null || activeDemo) return;
  const tile = [...screens.values()].find(t => t.dataset.src);
  if (!tile) return;
  const delay = nextBoot - performance.now();
  if (delay > 0) {
    bootTimer = setTimeout(() => {bootTimer = null; scheduleGrid()}, Math.ceil(delay));
    return;
  }
  const frame = document.createElement('iframe');
  frame.title = tile.title;
  loadClip(frame,tile.dataset.src);
  delete tile.dataset.src;
  tile.append(frame);
  nextBoot = performance.now() + 450;
  scheduleGrid();
}
function clearGalleryFrame() {
  const old = $('viewer-frame');
  const slot = loads.get(old);
  if (!slot) return;
  // Going back to the grid during a download must not cancel that response.
  if (!slot.settled) {
    old.contentWindow.postMessage({type:'sm64-tile-pause',paused:true},location.origin);
    return;
  }
  // Detach the outgoing document synchronously. Navigating it in place can
  // leave its disposed canvas visible until Chrome commits about:blank.
  const frame = old.cloneNode(false);
  frame.src = 'about:blank';
  old.replaceWith(frame);
}
function returnToGrid() {
  if ($('player').hidden) return;
  $('player').hidden = $('back').hidden = true;
  $('viewer-grid').hidden = $('tile-cap').hidden = false;
  clearGalleryFrame();
  $('viewer-count').hidden = false;
  put($('screen-title'),'Mario viewers');
  activeDemo = null;
  setGridPaused(false);
  scheduleGrid();
  renderDemos();
}
function hideViewer(id) {
  screens.get(id)?.remove();
  screens.delete(id);
  syncScreens();
}
function closeViewer(id) {
  followRoster = false;
  hideViewer(id);
}
function showViewer(id, inline = false, token = LATEST) {
  const card = cards.get(id);
  const d = token === LATEST ? card.agent.latest_replay :
    card.agent.demos.find(item => item.token === token) || card.manual;
  if (!d || !playable(d)) return;
  // An explicit choice owns this slot. Other Latest tiles still follow their agents.
  followRoster = false;
  card.manual = token === LATEST ? null : d;
  returnToGrid();
  bindViewer(card,d,inline);
  syncScreens();
  renderReplays();
  scheduleGrid();
}
function bindViewer(card,d,inline = false) {
  const a = card.agent, id = a.id;
  const parent = inline ? card.box : $('viewer-grid');
  const current = screens.get(id);
  if (current?.parentNode === parent && current.dataset.token === d.token &&
      current.dataset.mtime === String(d.mtime)) return;
  markWatched([d]);
  const url = urls(d);
  // A full grid can hand its oldest slot directly to the next agent.
  // Moving a live iframe between parents would reload it, so only reuse in place.
  const replaceId = !current && screens.size >= tileCap ? screens.keys().next().value : id;
  let tile = screens.get(replaceId);
  screens.delete(replaceId);
  if (tile?.parentNode !== parent) {
    tile?.remove();
    tile = $('tile-template').content.firstElementChild.cloneNode(true);
    parent.append(tile);
  }
  tile.dataset.agent = id;
  tile.dataset.token = d.token;
  tile.dataset.mtime = String(d.mtime);
  tile.querySelector('.phase-pill').hidden = true;
  tile.style.setProperty('--model',a.color);
  tile.querySelector('.demo-title b').textContent = model(a);
  tile.querySelector('small').textContent = d.paired_st
    ? number(d.inputs)+'f · '+(d.inputs/30).toFixed(1)+'s' : jumpLabel(d)+' · '+url.speed+'×';
  const subtitle = tile.querySelector('.funnel-what');
  subtitle.hidden = !d.funnel_what;
  subtitle.textContent = subtitle.title = d.funnel_what || '';
  tile.querySelector('select').onchange = e => showViewer(id,inline,e.target.value);
  tile.querySelector('a').href = url.full;
  tile.querySelector('button').onclick = () => closeViewer(id);
  tile.title = [model(a),d.title,d.funnel_what].filter(Boolean).join(' · ');
  const frame = tile.querySelector('iframe');
  if (frame) {
    frame.title = tile.title;
    loadClip(frame,url.embed);
  } else tile.dataset.src = url.embed;
  tile._demo = d;
  screens.set(id,tile);
}
function refreshViewers(reset = false) {
  if (activeDemo) return;
  if (followRoster) {
    // renderAgents keeps running workers first. Equal fallback tokens still
    // belong to different agents and may diverge on the next poll.
    const available = agents.filter(a => a.latest_replay && playable(a.latest_replay));
    // Transcript activity can reorder Neon workers. Keep live slots stable
    // until a worker leaves, becomes inactive, or the user asks to refill.
    if (!reset) available.sort((a,b) => Number(isActive(b))-Number(isActive(a)) ||
      Number(screens.has(b.id))-Number(screens.has(a.id)));
    const roster = available.slice(0,tileCap);
    const ids = new Set(roster.map(a => a.id));
    for (const id of screens.keys()) if (!ids.has(id)) hideViewer(id);
    for (const a of roster) {
      const card = cards.get(a.id);
      card.manual = null;
      bindViewer(card,a.latest_replay);
    }
  } else {
    for (const [id,tile] of [...screens]) {
      const card = cards.get(id);
      const latest = card.agent.latest_replay;
      if (!card.manual && latest && playable(latest)) bindViewer(card,latest,tile.parentNode === card.box);
    }
  }
  syncScreens();
  scheduleGrid();
}
function fillGrid() {
  returnToGrid();
  followRoster = true;
  refreshViewers(true);
  renderReplays();
}
for (const button of $('tile-cap').children) {
  button.onclick = () => {
    tileCap = Number(button.textContent);
    for (const el of $('tile-cap').children) el.setAttribute('aria-pressed',String(el===button));
    fillGrid();
  };
}
$('back').onclick = returnToGrid;
$('open-all').onclick = () => fillGrid();
$('close-all').onclick = () => {returnToGrid();followRoster = false;for (const id of screens.keys()) hideViewer(id)};

function updateBadges(root, d) {
  const badge = root.querySelector('.provenance');
  badge.hidden = !d;
  if (d) {
    badge.className = 'provenance '+d.provenance;
    put(badge,d.provenance_label);
  }
  root.querySelector('.new').hidden = !d || !isNew(d);
}
function updatePicker(root, options, d, manual) {
  const select = root.querySelector('select');
  markup(select,options);
  const value = manual ? d.token : LATEST;
  if (select.value !== value) select.value = value;
  select.disabled = !d;
  select.title = d ? [d.title,d.funnel_what].filter(Boolean).join(' · ') : 'No playable demos';
  updateBadges(root,d);
  const title = d && (root.classList.contains('controls') ? cardTitle(d) : shortTitle(d));
  put(root.querySelector('.demo-choice .clip'),title ? (manual ? '' : 'Latest · ')+title : select.title);
}
// The auto option has a stable value even when its movie changes. Keep a
// pinned fallback selectable if it leaves this agent's menu on the next poll.
function renderReplays() {
  for (const [id,card] of cards) {
    const latest = card.agent.latest_replay;
    const selected = card.manual || latest;
    const choices = [...card.agent.demos];
    if (card.manual && !choices.some(d => d.token === card.manual.token)) choices.unshift(card.manual);
    const options = '<option value="'+LATEST+'"'+(latest?'':' disabled')+'>Latest'+
      (latest?' · '+esc(latest.title):' · waiting for a replay')+'</option>' +
      choices.map(d => '<option value="'+esc(d.token)+'" '+(playable(d)?'':'disabled')+'>'+
        esc((isNew(d)?'NEW · ':'')+'['+d.provenance_label+'] '+d.title+' · '+(playable(d)?jumpLabel(d):'Download only'))+'</option>').join('');
    updatePicker(card.el.querySelector('.controls'),options,selected,card.manual);
    card.watch.disabled = !latest;
    card.inline.disabled = !selected;
    const tile = screens.get(id);
    if (tile) updatePicker(tile.querySelector('.screen-head'),options,selected,card.manual);
  }
  if (activeDemo) {
    activeDemo = demos.find(x => x.token === activeDemo.token) || activeDemo;
    // Keep the live phase intact across polls and watched-history changes.
    put($('now-playing').firstElementChild,activeDemo.title);
    updateBadges($('now-playing'),activeDemo);
  }
  renderDemos();
}
function createCard(a) {
  const el = $('agent-template').content.firstElementChild.cloneNode(true);
  const find = name => el.querySelector(name);
  el.dataset.agent = a.id;
  $('agents-grid').append(el);
  const card = {el,select:find('select'),box:find('.log-box'),watch:find('.watch'),hide:find('.hide-viewer'),inline:find('.inline'),manual:null,
    updateLog:bindLog(find('.tail')),age:find('.age'),status:find('.status'),commits:find('.commit-count')};
  find('.tail').onclick = () => {if (window.getSelection().isCollapsed) openLog(card.agent)};
  find('.expand').onclick = () => openLog(card.agent);
  find('.copy').onclick = e => copyLog(e.currentTarget,find('.tail'));
  card.watch.onclick = () => showViewer(a.id);
  card.hide.onclick = () => closeViewer(a.id);
  card.inline.onclick = () => showViewer(a.id,screens.get(a.id)?.parentNode !== card.box,card.select.value);
  card.select.onchange = () => showViewer(a.id,screens.get(a.id)?.parentNode === card.box,card.select.value);
  cards.set(a.id,card);
  return card;
}
function updateAge() {
  for (const card of cards.values()) {
    const n = Math.max(0,Math.floor((Date.now()-card.last)/1000));
    card.age.toggleAttribute('data-elapsed',!!card.last && n>=5 && !card.timing);
    put(card.age,!card.last?'—':n<5?'now':n<60?n+'s':n<3600?Math.floor(n/60)+'m':Math.floor(n/3600)+'h');
  }
}
const inactiveToggle = $('inactive-toggle');
inactiveToggle.onclick = () => {
  inactiveToggle.setAttribute('aria-expanded', String(inactiveToggle.getAttribute('aria-expanded') !== 'true'));
  renderAgents();
  $('agents-grid').scrollTop = 0;
};
const isActive = a => a.status === 'running';
function renderAgents() {
  // Stable partition on every poll, including when an existing card changes state.
  agents.sort((a,b) => Number(isActive(b)) - Number(isActive(a)));
  const running = agents.filter(isActive).length, inactive = agents.length - running;
  put($('agent-summary'),running+' ACTIVE · '+agents.length+' TOTAL');
  inactiveToggle.hidden = !running || !inactive;
  put(inactiveToggle,'Inactive ('+inactive+')');
  inactiveToggle.title = ['idle','done','failed','queued','stopped','limited','flagged','starting'].map(status => {
    const n = agents.filter(a => a.status === status).length;
    return n ? n+' '+status : '';
  }).filter(Boolean).join(' · ');
  const showInactive = !running || inactiveToggle.getAttribute('aria-expanded') === 'true';
  const grid = $('agents-grid'), ids = new Set(agents.map(a => a.id));
  grid.style.setProperty('--active',Math.max(1,running));
  grid.style.setProperty('--pairs',Math.max(1,Math.ceil(running/2)));
  for (const [id,card] of cards) {
    if (ids.has(id)) continue;
    if (modal.open && modalId === id) live.checked = false;
    if (screens.has(id)) hideViewer(id);
    card.el.remove();
    cards.delete(id);
  }
  for (const a of agents) if (!cards.has(a.id)) createCard(a);
  for (const [i,a] of agents.entries()) {
    const card = cards.get(a.id);
    if (grid.children[i] !== card.el) {
      if (grid.moveBefore) grid.moveBefore(card.el,grid.children[i]);
      else grid.insertBefore(card.el,grid.children[i]);
    }
    card.agent = a;
    card.el.hidden = !isActive(a) && !showInactive && i >= running + 6;
    card.el.setAttribute('aria-label',a.name);
    card.el.dataset.provider = a.worker;
    card.el.style.setProperty('--model',a.color);
    // Leave room for the full task name when it already identifies Astra.
    const badge = card.el.querySelector('.badge');
    badge.title = a.model;
    put(badge, a.worker === 'opencode' ? 'opencode'
      : a.name.startsWith('Astra-') ? a.model.replace(/-astra$/i,'') : a.model);
    put(card.el.querySelector('h3'),a.name);
    card.el.querySelector('.card-head').title = [a.name,a.worker+' · '+a.model,a.worktree,a.branch].filter(Boolean).join('\n');
    card.timing = isActive(a) && a.elapsed_s != null;
    const seconds = card.timing ? a.elapsed_s : a.age_s;
    card.last = seconds == null ? null : Date.now()-1000*seconds;
    card.age.title = (a.log_bytes/1024).toFixed(1)+' KB · '+a.worktree;
    put(card.status,a.status);
    card.status.className = 'status '+(isActive(a)?'good':a.status==='limited'?'warn':a.flagged||a.status==='failed'?'bad':'sub');
    put(card.commits,a.new_commit_count ? '+'+a.new_commit_count : '');
    card.commits.title = a.commits.join('\n');
    card.updateLog(a.tail.join('\n') || 'Waiting for output…');
  }
  updateAge();
  const visible = showInactive ? agents : agents.filter(isActive);
  const changes = visible.flatMap(a => [...a.commits,...a.dirty.map(path => 'WIP '+path)].map(line =>
    '<div class="row change" title="'+esc(a.branch+' · '+line)+'"><b style="color:'+a.color+'">'+esc(model(a))+'</b>'+
    '<code class="'+(line.startsWith('WIP')?'warn':'sha')+'">'+esc(line.split(' ')[0])+'</code><span class="clip grow">'+esc(line.slice(line.indexOf(' ')+1))+'</span></div>'));
  markup($('changes'),changes.join('') || 'No changes yet');
  put($('changes-summary'),visible.reduce((n,a)=>n+a.new_commit_count,0)+' commits · '+visible.reduce((n,a)=>n+a.dirty.length,0)+' WIP');
}

function playDemo(d,start=d.start) {
  markWatched([d]);
  if (!activeDemo) setGridPaused(true);
  activeDemo = d;
  const frame = $('viewer-frame');
  const url = urls(d,start);
  $('viewer-grid').hidden = $('tile-cap').hidden = true;
  $('player').hidden = $('back').hidden = false;
  $('viewer-count').hidden = true;
  put($('screen-title'),'Now playing');
  $('now-playing').querySelector('.phase-pill').hidden = true;
  const sub = $('now-playing-sub');
  sub.className = d.funnel_what ? 'funnel-what clip' : 'sub';
  sub.title = d.funnel_what || '';
  put(sub,d.funnel_what || d.desc+' · f'+number(start)+' · '+url.speed+'×');
  $('open-tab-btn').href = url.full;
  $('jump').hidden = !!d.paired_st;
  const download = encodeURIComponent(d.token)+'?frame='+(d.paired_st ? 0 : start);
  $('dl-btn').href = '/api/mupen-m64/'+download;
  $('dl-st-btn').href = '/api/mupen-st/'+download;
  $('jump-frame').value = start;
  $('jump-frame').max = Math.min(d.inputs-1, __MAX_START_FRAME__);
  frame.title = d.title;
  renderReplays();
  loadClip(frame,url.embed);
}
$('jump').onsubmit = e => {e.preventDefault();playDemo(activeDemo,$('jump-frame').valueAsNumber)};
const filters = {
  'Latest': () => true,
  'ALL': () => true,
  'Unwatched': isNew,
  'Funnels': d => d.group === 'Funnel Mouths',
  'W6': d => ['W6','Opus','Spinning Heart','Frame-0'].includes(d.group),
  'Frame-0': d => d.provenance === 'frame0' && ['Frame-0','Spinning Heart'].includes(d.group),
  '120★ WR': d => d.group.startsWith('120★'),
  'Earlier': d => d.group.endsWith('Earlier'),
  'Scratch': d => d.group === 'Scratch',
  'Charts': () => false
};
const TAG_DEFS = [
  {id: 'PSS', label: 'PSS', cls: 'pss'},
  {id: 'BitFS', label: 'BitFS', cls: 'bitfs'},
  {id: 'Pin Catalog', label: 'Pin Catalog', cls: 'pin'},
  {id: 'Star Collected', label: '★ Star Collected', cls: 'star'},
  {id: '0xA', label: '0×A', cls: 'zxa'},
  {id: '0.5xA', label: '0.5×A', cls: 'hxa'},
];
const selectedTags = new Set();
function toggleTag(tagId) {
  if (selectedTags.has(tagId)) selectedTags.delete(tagId);
  else selectedTags.add(tagId);
  if (group === 'Charts') group = 'ALL';
  renderDemos();
  $('demo-list').scrollTop = 0;
}
function buildTagBar() {
  const bar = $('demo-tag-bar');
  bar.innerHTML = '';
  const lbl = document.createElement('span');
  lbl.className = 'tag-label';
  lbl.textContent = 'Tags (AND):';
  bar.append(lbl);
  for (const t of TAG_DEFS) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'tag-chip ' + t.cls;
    b.dataset.tag = t.id;
    b.textContent = t.label;
    b.onclick = () => toggleTag(t.id);
    bar.append(b);
  }
  const clr = document.createElement('button');
  clr.type = 'button';
  clr.id = 'clear-tags';
  clr.className = 'tag-chip clear';
  clr.textContent = '✕ Clear';
  clr.hidden = true;
  clr.onclick = () => { selectedTags.clear(); renderDemos(); $('demo-list').scrollTop = 0; };
  bar.append(clr);
}
buildTagBar();
for (const label of Object.keys(filters)) {
  const tab = document.createElement('button');
  tab.className = label === 'Funnels' ? 'tab funnels' : 'tab';
  tab.textContent = label;
  tab.onclick = () => {
    group = label;
    renderDemos();
    $('demo-list').scrollTop = 0;
  };
  $('demo-tabs').append(tab);
}
$('demo-search').oninput = () => {renderDemos();$('demo-list').scrollTop = 0};
$('charts-strip').onclick = e => {
  const file = e.target.closest('button')?.dataset.chart;
  if (file) openChart(charts.find(c => c.file === file));
};
$('demo-list').onclick = e => {
  const pill = e.target.closest('.tag-pill[data-tag]');
  if (pill) { e.stopPropagation(); toggleTag(pill.dataset.tag); return; }
  const btn = e.target.closest('button');
  if (!btn) return;
  if (btn.dataset.chart) openChart(charts.find(c => c.file === btn.dataset.chart));
  else if (btn.dataset.token) playDemo(demos.find(d => d.token === btn.dataset.token));
};
function phaseSplit({before_end:p0,inside_end:p1,after_end:total}) {
  const range = (start,end) => number(start)+'–'+number(end)+'f';
  const title = 'Before '+range(0,p0)+' · In Funnel '+range(p0,p1)+' · After Range '+range(p1,total);
  const labels = p0 === 0 && p1 < total
    ? '<span data-phase="inside">In Funnel '+range(0,p1)+'</span> · <span data-phase="after">After Range '+range(p1,total)+'</span>'
    : '<span data-phase="before">Before '+number(p0)+'f</span> · <span data-phase="inside">In Funnel '+number(p1-p0)+
      'f</span> · <span data-phase="after">After '+number(total-p1)+'f</span>';
  return '<span class="phase-split" title="'+title+'" style="--p0:'+100*p0/total+'%;--p1:'+100*p1/total+'%">'+labels+'</span>';
}
function ageLabel(mtime) {
  if (!mtime) return '';
  const s = Math.max(0, Math.floor(Date.now()/1000 - mtime));
  if (s < 60) return s+'s ago';
  if (s < 3600) return Math.floor(s/60)+'m ago';
  if (s < 86400) return Math.floor(s/3600)+'h ago';
  return Math.floor(s/86400)+'d ago';
}
function tagPills(d) {
  const cls = {'PSS':'pss','BitFS':'bitfs','Pin Catalog':'pin','Star Collected':'star','0xA':'zxa','0.5xA':'hxa'};
  const lbl = {'Star Collected':'★ Star Collected','0xA':'0×A','0.5xA':'0.5×A'};
  const check = d.tags_verified ? ' ✓' : '';
  const tip = d.tags_verified ? ' title="RAM-verified (click to toggle filter)"' : ' title="Heuristic tag (click to toggle filter)"';
  return (d.tags || []).map(t => '<span class="tag-pill '+(cls[t]||'')+'" data-tag="'+esc(t)+'"'+tip+'>'+esc((lbl[t]||t)+check)+'</span>').join('');
}
function demoRow(d) {
  const funnel = d.funnel_what || d.phases;
  const credit = d.credit ? '<span class="credit">'+esc(d.credit)+' · '+Math.round(d.inputs/30)+'s</span>' : '';
  const fresh = isNew(d) ? '<b class="new">NEW</b>' : '';
  const when = d.mtime ? ' · <span title="'+esc(new Date(d.mtime*1000).toLocaleString())+'">'+ageLabel(d.mtime)+'</span>' : '';
  const info = d.phases ? phaseSplit(d.phases) :
    '<span class="rom">'+esc(d.rom.toUpperCase())+'</span>.'+d.kind+' · '+number(d.inputs)+(d.inputs===1?' frame ':' frames ')+
    (playable(d) && (d.paired_st || d.start)?'<span class="instant">⚡ Instant .st</span>':'')+when;
  return '<div class="row demo-row '+(funnel?'funnel ':'')+(activeDemo?.token===d.token?'active':'')+'">'+
    '<div class="grow" title="'+esc(d.desc)+'">'+
    '<div class="demo-title demo-name">'+esc(d.title)+(funnel?fresh:'')+'</div>'+
    '<div class="row sub demo-info">'+provenance(d)+tagPills(d)+(funnel?'':fresh)+info+credit+'</div></div>'+
    (playable(d)?'<button class="primary" data-token="'+esc(d.token)+'">▶ Watch</button>':'<span class="sub">Download only</span>')+
    '<a title="Download Mupen64-rr movie" download href="/api/mupen-m64/'+encodeURIComponent(d.token)+'?frame=0">↓</a>'+
    (d.native_pair?'<a download href="/api/mupen-st/'+encodeURIComponent(d.token)+'?frame=0">↓ .st</a>':'')+
    (d.funnel_what?'<p class="funnel-what clip" title="'+esc(d.funnel_what)+'">'+esc(d.funnel_what)+'</p>':'')+'</div>';
}
function renderDemos() {
  for (const tab of $('demo-tabs').children) {
    const active = tab.textContent === group;
    tab.classList.toggle('active',active);
    tab.setAttribute('aria-pressed',String(active));
  }
  for (const chip of $('demo-tag-bar').querySelectorAll('.tag-chip[data-tag]')) {
    const active = selectedTags.has(chip.dataset.tag);
    chip.classList.toggle('active', active);
    chip.setAttribute('aria-pressed', String(active));
  }
  $('clear-tags').hidden = selectedTags.size === 0;
  $('mark-all').disabled = !demos.some(isNew);
  const term = $('demo-search').value.trim().toLowerCase();
  const matchedCharts = charts.filter(c =>
    !term || [c.title,c.caption,c.file].join(' ').toLowerCase().includes(term));
  const showStrip = matchedCharts.length > 0 && ['ALL','Latest','W6'].includes(group) && !term && selectedTags.size === 0;
  const strip = $('charts-strip');
  strip.hidden = !showStrip;
  if (showStrip) {
    markup(strip, matchedCharts.slice(0,5).map(c =>
      '<button class="chart-thumb" data-chart="'+esc(c.file)+'" title="'+esc(c.title+(c.caption?' — '+c.caption:''))+'">'+
      '<img src="'+esc(c.url)+'" alt="'+esc(c.title)+'" loading="lazy">'+
      '<span class="clip">'+esc(c.title)+'</span></button>').join(''));
  }
  if (group === 'Charts') {
    put($('demo-count'), matchedCharts.length+' charts');
    markup($('demo-list'), matchedCharts.length
      ? '<div class="charts-grid">'+matchedCharts.map(c =>
          '<button class="chart-card" data-chart="'+esc(c.file)+'" title="Click for full size">'+
          '<img src="'+esc(c.url)+'" alt="'+esc(c.title)+'" loading="lazy">'+
          '<b>'+esc(c.title)+'</b><small>'+esc(c.caption || c.file)+'</small></button>').join('')+'</div>'
      : '<p class="sub">No charts match this filter.</p>');
    return;
  }
  const results = demos.filter(d => (d.group !== 'Scratch' || group === 'Scratch') && filters[group](d)
    && Array.from(selectedTags).every(t => (d.tags || []).includes(t))
    && [d.name,d.title,d.desc,d.rom,d.group,d.provenance_label,...(d.tags||[])].join(' ').toLowerCase().includes(term));
  if (group === 'Latest') results.sort((a,b) => (b.mtime||0) - (a.mtime||0));
  put($('demo-count'),String(results.length));
  markup($('demo-list'),results.map(demoRow).join('') ||
    '<p class="sub">'+(group==='Unwatched' && !term && selectedTags.size === 0 ? 'All caught up.' : 'No demos match this filter.')+'</p>');
}

let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const r = await fetch('/api/state',{cache:'no-store'});
    if (!r.ok) throw Error(r.status);
    const data = await r.json();
    agents = data.agents;
    demos = data.demos;
    charts = Array.isArray(data.charts) ? data.charts : [];
    renderSystem(data.system,data.gcp);
    renderAgents();
    refreshViewers();
    renderReplays();
    put($('poll-pill'),'● LIVE');
    $('poll-pill').className = 'good';
    $('poll-pill').title = 'Updated '+new Date().toLocaleTimeString();
  } catch (error) {
    put($('poll-pill'),'Offline');
    $('poll-pill').className = 'bad';
    $('poll-pill').title = String(error);
  } finally {
    polling = false;
  }
}
poll();
setInterval(poll,3500);
setInterval(updateAge,1000);
</script>
</body>
</html>
""".replace("__MAX_START_FRAME__", str(MAX_START_FRAME))

class DashboardServer(ThreadingHTTPServer):
    # A forwarder can open a burst of connections on behalf of several grids.
    request_queue_size = 256


NO_STORE = "no-store, no-cache, must-revalidate"
IMMUTABLE = "public, max-age=31536000, immutable"
# Default Vite [name]-[hash][extname], including .wasm.zip.xor-<hash>.png.
VITE_ASSET = re.compile(r"assets/[^/]+-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+")


class DashboardHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30  # Bound idle keep-alive reads, never a slow response drain.
    disable_nagle_algorithm = True

    def log_message(self, fmt: str, *args: Any) -> None:
        return  # quiet stdout

    # Mupen64-rr / Discord encoder-bot on-disk byte order at 0xE4..0xE7 (read as >I by bots):
    #   JP: 4E AA 3D 0E (raw ROM bytes 0x10..0x13)
    #   US: 63 5A 2B FF (raw ROM bytes 0x10..0x13)
    _M64_SWAPPED_CRC_TO_MUPEN = {
        b"\x0e\x3d\xaa\x4e": b"\x4e\xaa\x3d\x0e",
        b"\xff\x2b\x5a\x63": b"\x63\x5a\x2b\xff",
    }
    _M64_MUPEN_CRCS = frozenset(_M64_SWAPPED_CRC_TO_MUPEN.values())
    _M64_DEFAULT_PLUGINS = (
        (0x122, b"TAS Video 1.4.0-5"),
        (0x162, b"TAS Audio 1.4.0-5"),
        (0x1A2, b"TAS Input 1.4.0-5"),
        (0x1E2, b"TAS RSP 1.4.0-5"),
    )

    @classmethod
    def _normalize_m64_header(cls, hdr: bytes, *, start_type: int | None = None, rom: str | None = None) -> bytes | None:
        """Return a Mupen64-rr 1.4+ / TASCompbot-compliant 0x400-byte header, or None if unchanged."""
        if len(hdr) < 0x400 or hdr[:4] != b"M64\x1a":
            return None
        rom_name = hdr[0xC4:0xE4].split(b"\x00", 1)[0]
        crc_raw = hdr[0xE4:0xE8]
        ver = struct.unpack_from("<I", hdr, 0x04)[0]
        is_stub_v3 = ver == 3 and rom_name == b"" and crc_raw == b"\x00\x00\x00\x00" and start_type == 1
        is_sm64 = (
            rom_name.startswith(b"SUPER MARIO 64")
            or crc_raw in cls._M64_SWAPPED_CRC_TO_MUPEN
            or crc_raw in cls._M64_MUPEN_CRCS
            or is_stub_v3
        )
        if not is_sm64:
            return None
        out = bytearray(hdr[:0x400])
        changed = False
        if is_stub_v3:
            is_us = (rom or "jp").lower() == "us"
            out[0xC4:0xE4] = b"SUPER MARIO 64".ljust(32, b"\x00")
            out[0xE4:0xE8] = b"\x63\x5a\x2b\xff" if is_us else b"\x4e\xaa\x3d\x0e"
            struct.pack_into("<H", out, 0xE8, 0x0045 if is_us else 0x004A)
            if struct.unpack_from("<I", out, 0x20)[0] == 0:
                struct.pack_into("<I", out, 0x20, 1)
            changed = True
        fixed = cls._M64_SWAPPED_CRC_TO_MUPEN.get(bytes(out[0xE4:0xE8]))
        if fixed is not None:
            out[0xE4:0xE8] = fixed
            changed = True
        if out[0x14] == 0:
            out[0x14] = 60  # NTSC vis_per_second (0 crashes Mupen64-rr / FFmpeg encoders)
            changed = True
        if struct.unpack_from("<I", out, 0x08)[0] == 0:
            struct.pack_into("<I", out, 0x08, 0x56454E54)  # non-zero UID
            changed = True
        samples = struct.unpack_from("<I", out, 0x18)[0]
        cur_vis = struct.unpack_from("<I", out, 0x0C)[0]
        if samples > 0 and cur_vis <= samples * 2:
            struct.pack_into("<I", out, 0x0C, max(samples * 2 + 600, int(samples * 2.15)))
            changed = True
        if start_type is not None and struct.unpack_from("<H", out, 0x1C)[0] != start_type:
            struct.pack_into("<H", out, 0x1C, start_type)
            changed = True
        if is_sm64:
            for off, name in cls._M64_DEFAULT_PLUGINS:
                if out[off] == 0:
                    out[off:off + 64] = name.ljust(64, b"\x00")
                    changed = True
        return bytes(out) if changed else None

    @classmethod
    def _normalize_m64_header_crc(cls, hdr: bytes) -> bytes | None:
        return cls._normalize_m64_header(hdr)

    def _send_bytes(self, data: bytes | BinaryIO, content_type: str, status: int = 200,
                    extra_headers: dict[str, str] | None = None, *, immutable: bool = False,
                    count: int | None = None, head_override: bytes | None = None) -> None:
        # A 100M-input replay is 400 MB. Stream from the same open descriptor
        # used for sizing, even if a worker replaces its export mid-download.
        if isinstance(data, bytes):
            length = len(data)
        else:
            length = os.fstat(data.fileno()).st_size - data.tell()
            if count is not None:
                if length < count:
                    self._send_bytes(b"Incomplete replay", "text/plain", status=409)
                    return
                length = count
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        # HTTP/1.1 is persistent by default. Honor a client's close request;
        # TCPServer.shutdown_request performs SHUT_WR after the handler finishes.
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", IMMUTABLE if immutable else NO_STORE)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.connection.settimeout(None)
        try:
            self.end_headers()
            if self.command != "HEAD" and length:
                # StreamRequestHandler's default unbuffered wfile uses sendall.
                if isinstance(data, bytes):
                    self.wfile.write(data)
                elif head_override is not None:
                    n_head = min(len(head_override), length)
                    self.wfile.write(head_override[:n_head])
                    rem = length - n_head
                    if rem and self.connection.sendfile(data, offset=data.tell() + n_head, count=rem) != rem:
                        raise OSError("Movie truncated during download")
                elif self.connection.sendfile(data, offset=data.tell(), count=length) != length:
                    raise OSError("Movie truncated during download")
            self.wfile.flush()
        except OSError as exc:
            # A partial response cannot be followed by another on this socket.
            self.close_connection = True
            logging.warning("Dashboard write failed for %s %s (%d bytes): %s",
                            self.command, self.path.split("?", 1)[0], length, exc)
        finally:
            self.connection.settimeout(self.timeout)

    def _send_state(self, path: Path, state_frame: int | None = None) -> None:
        # Validate the exact bytes sent, even if a sidecar changed after discovery.
        data = path.read_bytes()
        headers = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Expose-Headers": "X-SM64-State, X-SM64-Frame",
            "Content-Disposition": f'inline; filename="{path.name}"',
        }
        cached = path.parent == ST_CACHE_DIR
        if state_frame is None and data.startswith(b"SM64PORT"):
            try:
                data = _upgrade_pair(data, path.with_suffix(".m64"))
            except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
                self._send_bytes(str(exc).encode(), "text/plain", status=422)
                return
        if cached or data.startswith((b"SM64PORT", b"SM64VISU")):
            status = _snapshot_status(data)
            if status is None or (cached and not _current_portable(data)):
                self._send_bytes(b"Invalid savestate", "text/plain", status=422)
                return
            headers["X-SM64-State"] = status
        if state_frame is not None:
            headers["X-SM64-Frame"] = str(state_frame)
        self._send_bytes(data, "application/octet-stream", extra_headers=headers)

    def _send_viz(self, path: str) -> None:
        if path in ("/viz", "/viz/"):
            self._send_bytes(b"", "text/plain", HTTPStatus.FOUND, {"Location": "/viz/bitfs.html"})
            return
        try:
            rel = urllib.parse.unquote(path[len("/viz/"):], errors="strict")
            if any(not part or part.startswith(".") or "\\" in part for part in rel.split("/")):
                raise ValueError("Invalid asset path")
            root = VIZ_ROOT.resolve(strict=True)
            target = (root / rel).resolve(strict=True)
            target.relative_to(root)
            mime = VIZ_MIME.get(target.suffix)
            if not mime or not target.is_file():
                raise ValueError("Not a viewer asset")
            stream = target.open("rb")
        except (OSError, ValueError, RuntimeError):
            self._send_bytes(b"Not Found", "text/plain", HTTPStatus.NOT_FOUND)
            return
        with stream:
            self._send_bytes(stream, mime, extra_headers={"X-Content-Type-Options": "nosniff"})

    def _send_chart(self, path: str) -> None:
        try:
            rel = urllib.parse.unquote(path[len("/charts/"):], errors="strict")
            if not rel or "/" in rel or "\\" in rel or rel.startswith(".") or "\x00" in rel:
                raise ValueError("Invalid chart path")
            root = CHARTS_DIR.resolve(strict=True)
            target = (root / rel).resolve(strict=True)
            target.relative_to(root)
            if target.suffix.lower() != ".png" or not target.is_file():
                raise ValueError("Not a PNG chart")
            stream = target.open("rb")
        except (OSError, ValueError, RuntimeError):
            self._send_bytes(b"Not Found", "text/plain", HTTPStatus.NOT_FOUND)
            return
        with stream:
            self._send_bytes(stream, "image/png", extra_headers={"X-Content-Type-Options": "nosniff"})

    def _send_static_pack(self, path: str, prefix: str, pack_root: Path, default_file: str) -> None:
        if path in (prefix, prefix + "/"):
            self._send_bytes(b"", "text/plain", HTTPStatus.FOUND, {"Location": f"{prefix}/{default_file}"})
            return
        try:
            rel = urllib.parse.unquote(path[len(prefix) + 1:], errors="strict")
            if any(not part or part.startswith(".") or "\\" in part for part in rel.split("/")):
                raise ValueError("Invalid asset path")
            root = pack_root.resolve(strict=True)
            target = (root / rel).resolve(strict=True)
            target.relative_to(root)
            mime = VIZ_MIME.get(target.suffix.lower())
            if not mime or not target.is_file():
                raise ValueError("Not a static pack asset")
            stream = target.open("rb")
        except (OSError, ValueError, RuntimeError):
            self._send_bytes(b"Not Found", "text/plain", HTTPStatus.NOT_FOUND)
            return
        with stream:
            self._send_bytes(stream, mime, extra_headers={"X-Content-Type-Options": "nosniff"})

    def _export_error(self, status: int, message: str) -> None:
        if self.command == "POST":
            self.close_connection = True  # May still have unread body bytes.
        self._send_bytes(json.dumps({"error": message}).encode(), "application/json", status)

    def _send_mupen(self, query: str, token: str | None = None, fmt: str = "st") -> None:
        try:
            qs = urllib.parse.parse_qs(query, keep_blank_values=True, max_num_fields=8)
            if any(len(v) != 1 for v in qs.values()):
                raise ValueError("Duplicate parameter")
            number = qs.get("frame", ["0"])[0]
            if not re.fullmatch("[0-9]{1,9}", number):
                raise ValueError("Invalid frame")
            frame = int(number)
            paired = None
            if token is None:
                rom = qs.get("rom", ["jp"])[0]
                fmt = qs.get("format", ["st"])[0]
                if rom not in ("jp", "us") or fmt not in ("st", "m64", "json"):
                    raise ValueError("Invalid rom or format")
                stem = f"sm64_{rom}"
                lengths = self.headers.get_all("Content-Length", [])
                if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not re.fullmatch("[0-9]{1,18}", lengths[0]):
                    raise ValueError("Expected a single Content-Length")
                size = int(lengths[0])
                if size > MUPEN_MAX_MOVIE:
                    return self._export_error(413, "Movie exceeds 16 MiB")
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("Incomplete movie upload")
            else:
                if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", token):
                    raise ValueError("Invalid movie token")
                with _m64_lock:
                    fp = _m64_registry.get(token)
                if not fp:
                    _scan_m64_demos(_discover_agents())
                    with _m64_lock:
                        fp = _m64_registry.get(token)
                if not fp:
                    return self._export_error(404, "Movie not found")
                raw = _mupen_read(fp, MUPEN_MAX_MOVIE)
                stem = re.sub(r"[^A-Za-z0-9_.-]", "_", fp.stem).lstrip(".")[:160] or "movie"
                crc = raw[0xE4:0xE8]
                crc = self._M64_SWAPPED_CRC_TO_MUPEN.get(crc, crc)
                if crc in self._M64_MUPEN_CRCS:
                    rom = "us" if crc == b"\x63\x5a\x2b\xff" else "jp"
                else:
                    rom = _parse_m64_header(fp)["rom"]
                sibling = fp.with_suffix(".st")
                with _m64_lock:
                    has_pair = sibling in _native_pairs or sibling in _st_registry.values()
                if has_pair or (raw[28:30] == b"\x01\0" and sibling.is_file()):
                    paired = _mupen_read(sibling, 24 << 20)

            if len(raw) < 1028 or raw[:4] != b"M64\x1a" or len(raw) % 4:
                raise ValueError("Invalid M64 movie")
            count, start = struct.unpack_from("<IH", raw, 0x18)
            if not 0 < count <= (len(raw) - 1024) // 4 or frame > count:
                raise ValueError("Invalid frame or input count")
            if (start != 2 and paired is None) or (paired is not None and frame):
                raise ValueError("Replay requires the original power-on movie")
            header = bytearray(raw[:1024])
            struct.pack_into("<I", header, 4, 3)
            header[0x15] = 1
            struct.pack_into("<I", header, 0x20, 1)
            header[0xC4:0xE4] = b"SUPER MARIO 64".ljust(32, b"\0")
            header[0xE4:0xEA] = bytes.fromhex("635a2bff4500" if rom == "us" else "4eaa3d0e4a00")
            fixed = self._normalize_m64_header(bytes(header), start_type=1 if paired is not None else 2)
            movie = (fixed or bytes(header)) + raw[1024:1024 + count * 4]
            st = b""
            if token is None or frame or fmt == "st":
                st, movie = _mupen_export(movie, frame, rom, paired, hashlib.sha256(raw).hexdigest())
        except ValueError as exc:
            return self._export_error(400, str(exc))
        except (subprocess.TimeoutExpired, TimeoutError):
            return self._export_error(504, "Mupen export timed out")
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            logging.exception("Mupen export failed: %s", _stderr_tail(exc) if isinstance(exc, subprocess.CalledProcessError) else exc)
            return self._export_error(500, "Mupen export failed; check dashboard logs")

        name = f"{stem}_f{frame}"
        if fmt == "json":
            payload = {"format": "mupen64-rr", "frame": frame, "rom": rom,
                       "st_name": name + ".st", "m64_name": name + ".m64",
                       "st_b64": base64.b64encode(st).decode("ascii"),
                       "m64_b64": base64.b64encode(movie).decode("ascii")}
            self._send_bytes(json.dumps(payload).encode(), "application/json")
        else:
            self._send_bytes(st if fmt == "st" else movie, "application/octet-stream", extra_headers={
                "Content-Disposition": f'attachment; filename="{name}.{fmt}"',
                "X-State-Format": "mupen64-rr",
                "X-Content-Type-Options": "nosniff",
            })

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/api/mupen-export":
            return self._export_error(405, "Method not allowed")
        self._send_mupen(parsed.query)

    def do_HEAD(self) -> None:
        # Only static resources. Probing a header must never generate a savestate.
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html", "/sm64-viewer", "/viz", "/pss-atlas", "/bitfs-atlas") or path.startswith(("/sm64-viewer/", "/viz/", "/charts/", "/pss-atlas/", "/bitfs-atlas/")):
            self.do_GET()
        else:
            self._send_bytes(b"Method not allowed", "text/plain", HTTPStatus.METHOD_NOT_ALLOWED, {"Allow": "GET"})

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/mupen-export":
            self._send_bytes(b'{"available": true}', "application/json")
            return
        if path.startswith(("/api/mupen-st/", "/api/mupen-m64/")):
            fmt, token = path[len("/api/mupen-"):].split("/", 1)
            self._send_mupen(parsed.query, urllib.parse.unquote(token), fmt)
            return

        if path == "/" or path == "/index.html":
            self._send_bytes(INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path == "/viz" or path.startswith("/viz/"):
            self._send_viz(path)
            return

        if path == "/pss-atlas" or path.startswith("/pss-atlas/"):
            self._send_static_pack(path, "/pss-atlas", PSS_ATLAS_ROOT, "pss_interactive_atlas.html")
            return

        if path == "/bitfs-atlas" or path.startswith("/bitfs-atlas/"):
            self._send_static_pack(path, "/bitfs-atlas", BITFS_ATLAS_ROOT, "bitfs_interactive_explorer.html")
            return

        if path.startswith("/charts/"):
            self._send_chart(path)
            return

        if path in ("/api/state", "/api/status", "/api/agents"):
            sys_m = _read_system_metrics()
            agents = _read_agents()
            demos = _scan_m64_demos(agents)
            charts = _scan_charts()
            with _gcp_lock:
                gcp = dict(_gcp_cache)
            counts = {"active": sum(a["status"] == "running" for a in agents), "total": len(agents)}
            payload = json.dumps({"system": sys_m, "agents": agents, "agent_counts": counts, "demos": demos,
                                  "charts": charts, "featured": FEATURED_TILES, "gcp": gcp}).encode("utf-8")
            self._send_bytes(payload, "application/json")
            return

        if path.startswith("/api/log/"):
            aid = urllib.parse.unquote(path[len("/api/log/"):])
            agent = next((a for a in _discover_agents() if a["id"] == aid), None)
            if not agent:
                self._send_bytes(b"Unknown agent", "text/plain", status=404)
                return
            lines, _, _, _ = _agent_log(agent, 250)
            self._send_bytes("\n".join(lines).encode("utf-8"), "text/plain; charset=utf-8")
            return

        prefix = next((p for p in ("/m64/", "/st/", "/api/st-for/", "/api/pads-for/") if path.startswith(p)), None)
        if prefix:
            token = urllib.parse.unquote(path[len(prefix):])
            registry = _st_registry if prefix == "/st/" else _m64_registry
            with _m64_lock:
                fp = registry.get(token)
            if not fp:
                _scan_m64_demos(_discover_agents())
                with _m64_lock:
                    fp = registry.get(token)
            missing = b"Savestate not found" if prefix == "/st/" else b"M64 not found"
            if not fp:
                self._send_bytes(missing, "text/plain", status=404)
                return
            # A worker may replace or remove its export after discovery. Open
            # the movie or read the generated state before sending headers.
            try:
                state_frame: int | None = None
                if prefix in ("/api/st-for/", "/api/pads-for/"):
                    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                    try:
                        frame = int(qs.get("frame", ["0"])[0])
                    except ValueError:
                        self._send_bytes(b"Invalid frame", "text/plain", status=400)
                        return
                    info = _parse_m64_header(fp)
                    # A state can represent EOF. A playable clip needs at least one more pad.
                    remaining = info["inputs"] - frame
                    if not info["has_inputs"] or not 0 <= frame <= MAX_START_FRAME or remaining < 0:
                        self._send_bytes(b"Invalid frame", "text/plain", status=400)
                        return
                    if prefix == "/api/pads-for/":
                        if not remaining:
                            self._send_bytes(b"Invalid frame", "text/plain", status=400)
                            return
                        # Looping tiles never rewind before their starting snapshot.
                        # Send just the declared samples, excluding any file padding.
                        with fp.open("rb") as movie:
                            movie.seek(0x400 + frame * 4)
                            self._send_bytes(movie, "application/octet-stream", count=remaining * 4)
                        return
                    safe = qs.get("safe", ["0"])[0].lower() in ("1", "true", "yes")
                    try:
                        fp = _ensure_portable_st(fp, frame, info["rom"], safe=True) if safe else _ensure_portable_st(fp, frame, info["rom"])
                    except Exception as e:
                        self._send_bytes(f"Savestate generation error: {e}".encode("utf-8"), "text/plain", status=500)
                        return
                    state_frame = _cached_state_frame(fp, frame)
                if prefix == "/m64/":
                    # Edited savestate clips (with a paired .st) must declare start_type=1 for Mupen64-rr.
                    with _m64_lock:
                        has_paired_st = fp.with_suffix(".st") in _st_registry.values()
                    with fp.open("rb") as movie:
                        head = movie.read(0x400)
                        movie.seek(0)
                        self._send_bytes(
                            movie,
                            "application/octet-stream",
                            extra_headers={
                                "Access-Control-Allow-Origin": "*",
                                "Content-Disposition": f'inline; filename="{fp.name}"',
                            },
                            head_override=self._normalize_m64_header(
                                head,
                                start_type=1 if has_paired_st else None,
                                rom="us" if "us" in fp.name.lower() and "jp" not in fp.name.lower() else "jp",
                            ),
                        )
                else:
                    self._send_state(fp, state_frame=state_frame)
            except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
                self._send_bytes(missing, "text/plain", status=404)
            return

        if path == "/sm64-viewer" or path.startswith("/sm64-viewer/"):
            rel = path[len("/sm64-viewer"):].lstrip("/")
            if not rel:
                rel = "index.html"
            target = (VIEWER_DIST / rel).resolve()
            if not target.is_relative_to(VIEWER_DIST.resolve()):
                self._send_bytes(b"Not Found", "text/plain", status=404)
                return
            if not target.is_file() and not (rel.startswith("assets/") or target.suffix):
                target = VIEWER_DIST / "index.html"
            try:
                data = target.read_bytes()
            except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
                self._send_bytes(b"Not Found", "text/plain", status=404)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            if data.startswith(b"SM64PORT"):
                try:
                    data = _upgrade_pair(data, target.with_suffix(".m64"))
                except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
                    self._send_bytes(str(exc).encode(), "text/plain", status=422)
                    return
            if target.suffix == ".html":
                ctype = "text/html; charset=utf-8"
            elif target.suffix == ".wasm":
                ctype = "application/wasm"
            elif target.suffix in (".js", ".mjs"):
                ctype = "application/javascript; charset=utf-8"
            elif target.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            immutable = bool(VITE_ASSET.fullmatch(rel)) and target.suffix.lower() not in (".html", ".m64", ".st")
            self._send_bytes(data, ctype or "application/octet-stream", immutable=immutable)
            return

        self._send_bytes(b"Not Found", "text/plain", status=HTTPStatus.NOT_FOUND)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8098)
    args = ap.parse_args()

    _refresh_wasm_cache()
    t = threading.Thread(target=_poll_gcp_loop, daemon=True)
    t.start()
    t_rl = threading.Thread(target=_route_lab_sync_loop, daemon=True)
    t_rl.start()
    _scan_m64_demos()

    with DashboardServer((args.host, args.port), DashboardHandler) as server:
        print(f"[agent_dashboard] Listening on http://{args.host}:{args.port}/ (sm64-viewer mounted at /sm64-viewer/)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
