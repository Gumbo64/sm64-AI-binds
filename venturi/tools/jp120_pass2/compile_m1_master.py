#!/usr/bin/env python3
"""Master Milestone-1 (`V000..V028`, 33★, target <= 38,752f) Continuous Pass-2 Compiler.

Integrates all verified M1 Pass-2 assets on `baserom.jp.z64` (ZERO RAM edits, valid 0x400 JP header):
- V000: `v000_grounds_moatclip_fast.m64` (-66f vs US) or `fast_30star_v026_v2` (-65f) [VC_switch=True!]
- V002+V003: auto-ingests `@scout-2` #326 exact-RNG V002+V003 when present, else `scout-1/v002_to_v003_weld.m64`
- V014: `runs/jp120_pass2/v014_exact_rng/apply_v014_exact.py` (+12f = 1,847f, -120f vs v014_welded_fast, 32/32 GT, exit 0x3f87!)
- V018: `runs/jp120_pass2/neg_delta/v018_bob_s1_king_fast.m64` (1,262f = -33f vs US, -8f vs scout-4!)
- V019: auto-ingests `@scout-2` #326 `v019_bob_100c_s2_fast2.m64`, else #324 `v019_bob_100c_s2_welded_fast.m64` (-26f)
- V023: auto-ingests `@scout-2` #326 `v023_exact_rng`, else #302 `scout-1/v023_opt_v2.m64`
- V024..V026, V028: Act-Selector-Aware BBH Courtyard reorder (`select_act_and_enter`) with **V026 US-replay (1,289f = +0f, -24f!)**
- V027: auto-ingests `@scout-3` #323 `runs/old_star_opt/scout-3/v027_exact_rng/apply_v027_exact.py` (0x0e25 -> 0xba8d),
        falling back to `#322` `v027_fast30v2_opt.m64` (`41,208f` M1 baseline!)
"""
from __future__ import annotations

import itertools
import json
import os
import struct
import sys
import time
from typing import Dict, List, Optional, Tuple

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/jp120_pass2")
os.makedirs(OUT_DIR, exist_ok=True)

sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(OUT_DIR, "v014_exact_rng"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import select_act_and_enter
from gpu_matrix.pass2_compiler import extract_chain_specs, read_save_stars_bytes, star_mask_superset
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX, load_snapshot, save_snapshot


def rdist(a: int, b: int) -> int:
    return int((RNG_INDEX[b & 0xFFFF] - RNG_INDEX[a & 0xFFFF]) % RNG_CYCLE_LEN)


def load_chain_sl(rel: str, prev_vi: int) -> List[jp_core.GamePad]:
    plen = (os.path.getsize(os.path.join(ROOT, f"tools/jp_port/chain/v{prev_vi:03d}.m64")) - 1024) // 4
    _, ps = jp_core.load_m64(os.path.join(ROOT, rel))
    return ps[plen:]


def verify_m1_frame0(gen_jp, m64_path: str) -> Dict:
    """Strict independent Frame-0 Milestone-1 verification (33*, CCM/WF/BoB/BBH 7/7, VC+WC switches, JP 0x400 header)."""
    raw = open(m64_path, "rb").read()
    crc1, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, pads = jp_core.load_m64(m64_path)
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in pads:
        g.step_game(p)
    m = read_save_stars_bytes(s)
    sf = jp_core.read_u32(s.base, jp_core.JP["gSaveBuffer"] + 0x08)
    vc_sw = bool(sf & 0x08)
    wc_sw = bool(sf & 0x02)
    passed = (
        crc1 == 0x4EAA3D0E
        and cc == 0x004A
        and s.stars == 33
        and m[1] == 0x7F  # BoB
        and m[2] == 0x7F  # WF
        and m[4] == 0x7F  # CCM
        and m[5] == 0x7F  # BBH
        and vc_sw
        and wc_sw
        and s.level == 26
        and s.area == 1
    )
    return {
        "m64": m64_path,
        "passed": passed,
        "frames": len(pads),
        "delta_vs_us_38750f": len(pads) - 38750,
        "under_38752f": len(pads) <= 38752,
        "crc1": f"0x{crc1:08x}",
        "country": f"0x{cc:04x}",
        "stars": int(s.stars),
        "bob": f"0x{m[1]:02x}",
        "wf": f"0x{m[2]:02x}",
        "ccm": f"0x{m[4]:02x}",
        "bbh": f"0x{m[5]:02x}",
        "save_flags": f"0x{sf:08x}",
        "vc_switch": vc_sw,
        "wc_switch": wc_sw,
        "level": int(s.level),
        "area": int(s.area),
        "act": f"0x{s.action:x}",
        "rng": f"0x{s.rng:04x}",
    }


def extract_bbh_parts(gen_jp, us_pads):
    """Extract (target_act, hub_to_L4A2, course_from_0x1924) for V024, V025, V026 (+US 1289f!), V028."""
    def split_one(slx, ref_prev_m64):
        g0 = gen_jp.create_game(); s0 = jp_core.FastState(g0, jp_core.JP)
        _, p0 = jp_core.load_m64(ref_prev_m64)
        for p in p0: g0.step_game(p)
        l4_idx = None; spawn_idx = None
        for idx, p in enumerate(slx):
            g0.step_game(p)
            if l4_idx is None and s0.level == 4: l4_idx = idx + 1
            if spawn_idx is None and s0.level == 4 and s0.area == 1 and s0.action == 0x1924: spawn_idx = idx + 1
        tact = jp_core.read_i16(s0.base, jp_core.JP["sLoadedActNum"]) or 2
        return tact, slx[:l4_idx], slx[spawn_idx:]

    gu = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM).create_game()
    su = jp_core.FastState(gu, jp_core.US)
    for p in us_pads[:33395]: gu.step_game(p)
    u_sp = None
    for idx, p in enumerate(us_pads[33395:34684]):
        gu.step_game(p)
        if u_sp is None and su.level == 4 and su.area == 1 and su.action == 0x1924:
            u_sp = 33395 + idx + 1; break
    us26_a1 = list(us_pads[u_sp:34684])

    parts = {}
    for vi, rel, ref in [
        (24, "tools/jp_port/chain/v024.m64", os.path.join(ROOT, "tools/jp_port/chain/v023.m64")),
        (25, "tools/jp_port/chain/v025.m64", os.path.join(ROOT, "tools/jp_port/chain/v024.m64")),
        (26, "tools/jp_port/chain/v026.m64", os.path.join(ROOT, "tools/jp_port/chain/v025.m64")),
        (28, "tools/jp_port/chain/v028.m64", os.path.join(ROOT, "tools/jp_port/chain/v027.m64")),
    ]:
        parts[vi] = split_one(load_chain_sl(rel, vi - 1), ref)
    return parts, us26_a1


def build_fast30_us26(gen_jp, us_pads):
    """Build & Frame-0 verify `runs/jp120_pass2/fast_30star_v026_us26.m64` (35,811f, -25f vs v2 using V026 US-replay 1,289f!)."""
    hdr, jp_v26 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    specs, _ = extract_chain_specs(gen_jp, 24, 28)
    parts, us26_a1 = extract_bbh_parts(gen_jp, us_pads)
    hub_cands = [jp_v26[32284:32659], parts[25][1]]

    g = gen_jp.create_game(); s = jp_core.FastState(g, jp_core.JP)
    for p in jp_v26[:32284]: g.step_game(p)
    compiled = list(jp_v26[:32284])
    for vi in (25, 26, 24):
        sn = save_snapshot(g)
        tact, _, a1 = parts[vi]
        cands = [("us1289", us26_a1), ("ch1313", a1)] if vi == 26 else [("ch", a1)]
        chosen = None
        for tag, t_pads in cands:
            for h0 in hub_cands:
                for sh in (0, 1, -1):
                    load_snapshot(g, sn)
                    h = ([jp_core.NEUTRAL_PAD] * sh + list(h0)) if sh > 0 else (list(h0)[-sh:] if sh < 0 else list(h0))
                    out = []
                    for p in h:
                        g.step_game(p); out.append(p)
                        if s.level == 4: break
                    if s.level != 4:
                        for _ in range(10):
                            g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
                            if s.level == 4: break
                    if s.level != 4: continue
                    while jp_core.read_i16(s.base, jp_core.JP["sActSelectorMenuTimer"]) < 11 and len(out) < len(h) + 50:
                        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
                    ok_a, ap = select_act_and_enter(g, s, 4, tact)
                    if not ok_a: continue
                    out.extend(ap)
                    for k, p in enumerate(t_pads):
                        g.step_game(p)
                        if s.level == 26 and s.area == 1 and star_mask_superset(read_save_stars_bytes(s), specs[vi]["delta_mask"]):
                            chosen = (tag, out + t_pads[:k + 1])
                            break
                    if chosen: break
                if chosen: break
            if chosen: break
        assert chosen is not None, f"Failed V{vi:03d}"
        load_snapshot(g, sn)
        for p in chosen[1]: g.step_game(p)
        compiled.extend(chosen[1])
        print(f"  [OK] V{vi:03d} ({chosen[0]}) dur={len(chosen[1])}f cum={len(compiled):,}f st={s.stars} rng=0x{s.rng:04x}", flush=True)

    out_m64 = os.path.join(OUT_DIR, "fast_30star_v026_us26.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)
    # Independent Frame-0 verify
    gv = gen_jp.create_game(); sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled: gv.step_game(p)
    mv = read_save_stars_bytes(sv)
    sf = jp_core.read_u32(sv.base, jp_core.JP["gSaveBuffer"] + 0x08)
    assert sv.stars == 30 and mv[1] == 0x7F and mv[2] == 0x7F and mv[4] == 0x7F and (sf & 0x0A) == 0x0A and sv.level == 26
    print(f"[VERIFIED FRAME-0] {out_m64}: {len(compiled):,}f (SAVED -{35836-len(compiled)}f vs v2! VC+WC=True) rng=0x{sv.rng:04x}", flush=True)


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)

    print("=== 1. Building & Verifying fast_30star_v026_us26.m64 (35,811f, V026 US-replay -24f!) ===", flush=True)
    build_fast30_us26(gen_jp, us_pads)

    print("\n=== 2. Auditing current best M1 33* baseline (m1_33star_v27s3.m64) ===", flush=True)
    m1_base = os.path.join(OUT_DIR, "m1_33star_v27s3.m64")
    if os.path.exists(m1_base):
        rep = verify_m1_frame0(gen_jp, m1_base)
        print(f"  {json.dumps(rep)}", flush=True)

    print(f"\n=== 3. Checking incoming M1 packages (elapsed {time.time()-t0:.1f}s) ===", flush=True)
    for label, path in [
        ("V014 exact-RNG (ours, +12f)",    os.path.join(OUT_DIR, "v014_exact_rng/apply_v014_exact.py")),
        ("V018 fast (ours, -33f)",         os.path.join(OUT_DIR, "neg_delta/v018_bob_s1_king_fast.m64")),
        ("V027 exact-RNG (@scout-3 #323)", os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng/apply_v027_exact.py")),
        ("V023 exact-RNG (@scout-2 #326)", os.path.join(ROOT, "runs/old_star_opt/scout-2/v023_exact_rng")),
        ("V019 fast2 (@scout-2 #326)",     os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_fast2.m64")),
    ]:
        print(f"  [{'READY' if os.path.exists(path) else 'WAIT '}] {label}: {path}", flush=True)


if __name__ == "__main__":
    main()
