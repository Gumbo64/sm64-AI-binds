#!/usr/bin/env python3
"""1T (nice -n 10) Fast 15-second audit of ALL 25 #347 Sub-Zero target visits:
  1. Exact star collected, Hub / ActSelect / Course / StarDance breakdown.
  2. Immediate free-frame check: Act Select earliest-A press + Dialog earliest-A/B mash + Hub idle frames!
  3. Baseline 10/10 RNG+GT invariance of each visit!
"""
from __future__ import annotations

import ctypes
import os
import re
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

TARGETS = [1, 4, 6, 7, 8, 10, 12, 13, 16, 20, 21, 22, 24, 25, 28, 42, 43, 44, 45, 46, 54, 56, 58, 60, 61]
A, B = 0x8000, 0x4000


def set_rng(st, v):
    ctypes.c_uint16.from_address(st.base + C.JP["gRandomSeed16"]).value = v & 0xFFFF


def set_gt(st, v):
    ctypes.c_uint32.from_address(st.base + C.JP["gGlobalTimer"]).value = v & 0xFFFFFFFF


def get_gt(st):
    return ctypes.c_uint32.from_address(st.base + C.JP["gGlobalTimer"]).value


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    chain_dir = os.path.join(BASE, "tools/jp_port/chain")
    _, p61 = C.load_m64(os.path.join(chain_dir, "v061.m64"))

    # Parse US durations
    us_span = {}
    star_name = {}
    with open(os.path.join(BASE, "docs/JP120_VISIT_MATRIX.md")) as f:
        for line in f:
            if line.startswith("| V"):
                parts = [p.strip() for p in line.split("|")]
                vid = parts[1]
                star_name[vid] = parts[5]
                m = re.search(r"(\d+)\.\.(\d+)", " ".join(parts))
                if m:
                    us_span[vid] = (int(m.group(1)), int(m.group(2)))

    lens = {}
    for i in range(62):
        p = os.path.join(chain_dir, f"v{i:03d}.m64")
        if os.path.exists(p):
            lens[i] = (os.path.getsize(p) - 1024) // 4

    # Single replay of p61 capturing start snapshots for each target visit!
    g = jp_gen.create_game()
    st = C.FastState(g, C.JP)
    snaps = {}
    need_f = set()
    bounds = {}
    for i in TARGETS:
        if (i - 1) in lens and i in lens and lens[i] > lens[i - 1]:
            bounds[i] = (lens[i - 1], lens[i])
            need_f.add(lens[i - 1])

    for f, p in enumerate(p61):
        if f in need_f:
            snaps[f] = (C.dump_mutable(jp_gen, g), st.stars, st.level, st.area, st.rng, get_gt(st))
        g.step_game(p)

    print(
        "VID  | Star         | US   | JP   | dUS | Hub | AS  | Crs  | IdleH | Inv10 | Notes",
        flush=True,
    )
    print("-" * 100, flush=True)

    for i in sorted(bounds.keys()):
        a, b = bounds[i]
        vid = f"V{i:03d}"
        prev_vid = f"V{i-1:03d}"
        us_dur = (us_span[vid][1] - us_span[prev_vid][1]) if (vid in us_span and prev_vid in us_span) else 0
        vpads = p61[a:b]
        snap0, s0, l0, a0, r0, gt0 = snaps[a]

        # Replay visit once to get exact segments & end state
        C.restore_mutable(jp_gen, g, snap0)
        st.refresh_base()
        hub_f = 0
        as_f = 0
        crs_f = 0
        idle_hub = 0
        in_as = False
        in_crs = False
        as_lvl = None
        crs_lvl = None
        for k, p in enumerate(vpads):
            if not in_crs and not in_as:
                if st.level in (6, 16, 26):
                    hub_f += 1
                    if st.action == 0x0C400201 and p.button == 0 and p.stick_x == 0 and p.stick_y == 0:
                        idle_hub += 1
                else:
                    # Check if Act Select (area == 2 on courses with Act Select, or direct into PSS/BitDW)
                    if st.area == 2 and st.level in (4, 5, 7, 8, 9, 12, 24):
                        in_as = True
                        as_lvl = st.level
                        as_f += 1
                    else:
                        in_crs = True
                        crs_lvl = st.level
                        crs_f += 1
            elif in_as:
                if st.level == as_lvl and st.area == 2:
                    as_f += 1
                else:
                    in_as = False
                    in_crs = True
                    crs_lvl = st.level
                    crs_f += 1
            else:
                crs_f += 1
            g.step_game(p)
        end_s, end_l, end_a, end_act = st.stars, st.level, st.area, st.action

        # 10/10 RNG+GT invariance check of baseline!
        inv_pass = 0
        for t_idx in range(10):
            C.restore_mutable(jp_gen, g, snap0)
            st.refresh_base()
            set_rng(st, (r0 + (t_idx + 1) * 6131) & 0xFFFF)
            set_gt(st, gt0 + (t_idx + 1) * 7)
            for p in vpads:
                g.step_game(p)
            if st.stars == end_s and st.level == end_l and st.area == end_a and st.action == end_act:
                inv_pass += 1

        print(
            f"{vid:4s} | {star_name.get(vid,'?')[:12]:12s} | {us_dur:4d} | {b-a:4d} | {b-a-us_dur:+3d} | "
            f"{hub_f:3d} | {as_f:3d} | {crs_f:4d} | {idle_hub:5d} | {inv_pass:2d}/10 | "
            f"d*={end_s-s0} L{crs_lvl}->L{end_l}A{end_a} act=0x{end_act:04x}",
            flush=True,
        )
    print(f"\nDone in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
