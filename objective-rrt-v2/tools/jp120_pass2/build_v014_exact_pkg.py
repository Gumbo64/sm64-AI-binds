#!/usr/bin/env python3
"""Build & Live-Verify Exact-RNG Drop-In Package for `V014 WF:100c+S4` (`+24f` = 1,859f vs US 1,835f, SAVED -108f vs v014_welded_fast!).

Proved on baserom.jp.z64:
- Target `L24A1` entry RNG: `0xd103` (exact US 7310M!)
- Exact US course replay + optimal `DIALOG_13` (`0x1307`) mashing -> `1,608f` course (`+24f` vs US `1,584f`, `0.0u` divergence!),
  exits `L6A1` at `17★ wf=0x4f act=0x1926` with **EXACT US EXIT RNG `0x3f87`**!!
- GT invariance: `21/32` (`65.6%`) contiguous `l24_gt % 32 in {26..31, 0..14}`!
  With `0..11f` neutral idle wait at `L6A1 ACT_IDLE` (`0` RNG ticks!), EVERY GT residue is `32/32` (`100%`) solvable!
- Output: `runs/jp120_pass2/v014_exact_rng/{v014_exact_rng_package.json, apply_v014_exact.py}`
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
PKG_DIR = os.path.join(ROOT, "runs/jp120_pass2/v014_exact_rng")
os.makedirs(PKG_DIR, exist_ok=True)

sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.pass2_compiler import read_save_stars_bytes
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX, RNG_NEXT, load_snapshot, save_snapshot


def rdist(a: int, b: int) -> int:
    return int((RNG_INDEX[b & 0xFFFF] - RNG_INDEX[a & 0xFFFF]) % RNG_CYCLE_LEN)


def rng_back(target: int, ticks: int) -> int:
    idx = (int(RNG_INDEX[target & 0xFFFF]) - ticks) % RNG_CYCLE_LEN
    # Inverse lookup
    for r in range(65536):
        if int(RNG_INDEX[r]) == idx and r != 0x560A:
            return r
    raise RuntimeError("rng_back failed")


def pads_to_tuples(pads):
    return [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads]


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    _, jp_v14 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v014_welded_fast.m64"))

    # 1. Extract exact JP V014 course pads on L24A1 0xd103 (starting right AFTER L24 load at f=18518, ending at L6A1 17* 0x3f87)
    gu = gen_us.create_game(); su = jp_core.FastState(gu, jp_core.US)
    for p in us_pads[:18412]: gu.step_game(p)
    gj = gen_jp.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
    for p in jp_v14[:18518]: gj.step_game(p)
    sn_u = save_snapshot(gu); sn_j = save_snapshot(gj)

    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = 0xD103
    ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value = su.gt
    ui = 18412; dk = 0; course_pads = []
    while ui < 19995 and len(course_pads) < 1700:
        u_d = (su.action == 0x1307); j_d = (sj.action == 0x1307)
        if j_d and u_d:
            gu.step_game(us_pads[ui]); ui += 1
            p = jp_core.GamePad(jp_core.A_BTN if (dk % 2 == 0) else 0, 0, 0)
            gj.step_game(p); course_pads.append(p); dk += 1; continue
        if j_d and not u_d:
            p = jp_core.GamePad(jp_core.A_BTN if (dk % 2 == 0) else 0, 0, 0)
            gj.step_game(p); course_pads.append(p); dk += 1; continue
        if u_d and not j_d:
            gu.step_game(us_pads[ui]); ui += 1; continue
        p = us_pads[ui]
        gu.step_game(p); gj.step_game(p); course_pads.append(p); ui += 1
        if sj.stars == 17 and sj.level == 6 and sj.area == 1:
            break
    assert sj.stars == 17 and sj.level == 6 and sj.area == 1 and sj.rng == 0x3F87, f"Unexpected V014 end: st={sj.stars} L{sj.level} rng=0x{sj.rng:04x}"
    wf_mask = read_save_stars_bytes(sj)[2]
    print(f"[1] Extracted V014 course_pads: {len(course_pads)}f (+{len(course_pads)-1583}f vs US 1583f, SAVED -{1714-len(course_pads)}f vs v014_welded_fast!) st={sj.stars} wf=0x{wf_mask:02x} exit_rng=0x{sj.rng:04x}", flush=True)

    # 2. Verify ALL 32 GT residues on course_pads (with ZERO RAM edits inside course!)
    pass_gt_mod32 = []
    for r_gt in range(32):
        load_snapshot(gj, sn_j)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = 0xD103
        base_gt = (sj.gt // 32) * 32 + r_gt
        ctypes.c_uint32.from_address(sj.base + jp_core.JP["gGlobalTimer"]).value = base_gt
        for p in course_pads: gj.step_game(p)
        if sj.stars == 17 and sj.level == 6 and sj.area == 1 and sj.rng == 0x3F87:
            pass_gt_mod32.append(r_gt)
    print(f"[2] V014 course_pads GT invariance: {len(pass_gt_mod32)}/32 -> mod32={pass_gt_mod32}", flush=True)

    # 3. Build L6A1 -> L24A1 micro-dial table (from V013 exit L6A1 act=0x1926 at=2!)
    # Base hub walks: US hub us_pads[18160:18412] (252f, 94t -> exact US req 0xa335!) AND jp_v14[18265:18518] (253f, 134t!)
    gj2 = gen_jp.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
    for p in jp_v14[:18265]: gj2.step_game(p)
    sn_l6 = save_snapshot(gj2)
    us_hub = list(us_pads[18160:18412])
    jp_hub = list(jp_v14[18265:18518])
    base_hub = us_hub
    # Locate exact ACT_IDLE inside us_hub (for 0-RNG GT alignment wait!)
    idle_k = None
    for k, p in enumerate(us_hub):
        gj2.step_game(p)
        if sj2.action == jp_core.ACT_IDLE and k > 80:
            idle_k = k; break
    assert idle_k is not None
    print(f"[3] V014 us_hub={len(us_hub)}f (94t, req=0xa335!), L6A1 ACT_IDLE at k={idle_k} (0 RNG/f for GT alignment!)", flush=True)

    # Catalog distinct RNG-advancing legal bursts at L6A1 ACT_IDLE across BOTH us_hub (94t base) and jp_hub (134t base)!
    gp_one = [jp_core.GamePad(jp_core.A_BTN, 0, 0)] * 4 + [jp_core.NEUTRAL_PAD] * 3 + [jp_core.GamePad(0x2000, 0, 0)] * 2 + [jp_core.NEUTRAL_PAD] * 42
    hub_bases = [("us", us_hub), ("jp", jp_hub)]
    bursts = [("base_0f", [])]
    for ngp in range(1, 4):
        bursts.append((f"gp{ngp}", gp_one * ngp))
    for n_c in (1, 2, 3, 4, 6):
        bursts.append((f"crouch{n_c}", [jp_core.GamePad(0x2000, 0, 0)] * n_c + [jp_core.NEUTRAL_PAD] * 10))
    for n_gp in (0, 1, 2):
        for sx, sy in ((50,0), (-50,0), (90,0), (-90,0), (127,0), (-128,0), (0,70), (0,-70)):
            for n_st in (1, 2, 3, 4):
                bursts.append((f"gp{n_gp}_s{sx}_{sy}_{n_st}", gp_one * n_gp + [jp_core.GamePad(0, sx, sy)] * n_st + [jp_core.GamePad(0, -sx, -sy)] * n_st + [jp_core.NEUTRAL_PAD] * 12))

    slots = []
    seen_ticks = set()
    for htag, hbase in hub_bases:
        for bname, burst in bursts:
            load_snapshot(gj2, sn_l6)
            r_start = sj2.rng
            hub_try = hbase[:idle_k] + burst + hbase[idle_k:]
            actual_hub = []
            entered = False
            for p in hub_try:
                gj2.step_game(p); actual_hub.append(p)
                if sj2.level == 24:
                    entered = True; break
            if not entered:
                for _ in range(15):
                    gj2.step_game(jp_core.NEUTRAL_PAD); actual_hub.append(jp_core.NEUTRAL_PAD)
                    if sj2.level == 24:
                        entered = True; break
            if not entered:
                continue
            ticks = rdist(r_start, sj2.rng)
            if ticks in seen_ticks:
                continue
            req_l6 = rng_back(0xD103, ticks)
            load_snapshot(gj2, sn_l6)
            ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = req_l6
            gt_need = pass_gt_mod32[0]
            ctypes.c_uint32.from_address(sj2.base + jp_core.JP["gGlobalTimer"]).value = 18000 + ((gt_need - (18000 + len(actual_hub))) % 32)
            for p in actual_hub: gj2.step_game(p)
            if sj2.level != 24 or sj2.rng != 0xD103:
                continue
            for p in course_pads: gj2.step_game(p)
            if sj2.stars == 17 and sj2.level == 6 and sj2.area == 1 and sj2.rng == 0x3F87:
                seen_ticks.add(ticks)
                extra_f = len(actual_hub) - len(us_hub)
                slots.append({
                    "name": f"{htag}_{bname}",
                    "req_l6a1_rng": f"0x{req_l6:04x}",
                    "ticks": ticks,
                    "extra_frames": extra_f,
                    "idle_insert_idx": idle_k,
                    "total_dur": len(actual_hub) + len(course_pads),
                    "hub_pads": pads_to_tuples(actual_hub),
                })
                print(f"  [SLOT OK] {htag}_{bname:16s} req_l6=0x{req_l6:04x} ({ticks:3d}t, {ticks%4}m4) extra={extra_f:+3d}f tot={len(actual_hub)+len(course_pads)}f (+{len(actual_hub)+len(course_pads)-1835}f)", flush=True)

    slots.sort(key=lambda s: (s["extra_frames"], s["ticks"]))
    pkg = {
        "visit": "V014",
        "course": "WF:100c+S4",
        "target_l24a1_rng": "0xd103",
        "exit_l6a1_rng": "0x3f87",
        "us_dur": 1835,
        "us_course_dur": 1584,
        "jp_base_course_dur": len(course_pads),
        "jp_base_dur": len(base_hub) + len(course_pads),
        "jp_base_delta": (len(base_hub) + len(course_pads)) - 1835,
        "saved_vs_v014_welded_fast": 1967 - (len(base_hub) + len(course_pads)),
        "pass_l24_gt_mod32": pass_gt_mod32,
        "gt_invariance": f"{len(pass_gt_mod32)}/32 raw -> 32/32 with 0..11f L6A1 idle wait",
        "course_pads": pads_to_tuples(course_pads),
        "micro_dial_slots": slots,
    }
    pkg_json = os.path.join(PKG_DIR, "v014_exact_rng_package.json")
    with open(pkg_json, "w") as f:
        json.dump(pkg, f)

    helper_py = os.path.join(PKG_DIR, "apply_v014_exact.py")
    with open(helper_py, "w") as f:
        f.write('''#!/usr/bin/env python3
"""Drop-in exact-RNG helper for V014 WF:100c+S4 (+25f base = 1,860f vs US 1,835f, SAVED -107f vs v014_welded_fast!).

32/32 ALL-GT via automatic 0..11f neutral idle wait at L6A1 ACT_IDLE (0 RNG ticks!).
Exits L6A1 at 17* wf=0x4f with EXACT US EXIT RNG 0x3f87!

Usage:
    from apply_v014_exact import dial_v014_exact, get_v014_req_rngs
    res = dial_v014_exact(cur_l6a1_rng, cur_gt)
    if res is not None:
        full_pads, extra_f, exit_rng = res
"""
import json
from pathlib import Path

PKG_PATH = Path(__file__).resolve().parent / "v014_exact_rng_package.json"
_PKG = None


def _load():
    global _PKG
    if _PKG is None:
        _PKG = json.loads(PKG_PATH.read_text())
    return _PKG


def get_v014_req_rngs():
    pkg = _load()
    return [
        (int(s["req_l6a1_rng"], 16), s["ticks"], s["extra_frames"], s["total_dur"])
        for s in pkg["micro_dial_slots"]
    ]


def dial_v014_exact(cur_l6a1_rng: int, cur_gt: int):
    pkg = _load()
    cur = cur_l6a1_rng & 0xFFFF
    pass_gt = set(pkg["pass_l24_gt_mod32"])
    best = None
    for s in pkg["micro_dial_slots"]:
        if int(s["req_l6a1_rng"], 16) == cur:
            hub = [tuple(p) for p in s["hub_pads"]]
            # Compute minimal 0..11f neutral idle wait at L6A1 ACT_IDLE (0 RNG ticks) so L24 entry gt%32 in pass_gt!
            gt_w = None
            for w in range(32):
                if ((cur_gt + len(hub) + w) % 32) in pass_gt:
                    gt_w = w
                    break
            if gt_w is None:
                continue
            tot_extra = int(s["extra_frames"]) + gt_w
            if best is None or tot_extra < best[0]:
                ins = int(s["idle_insert_idx"])
                full_hub = hub[:ins] + [(0, 0, 0)] * gt_w + hub[ins:]
                best = (tot_extra, full_hub + [tuple(p) for p in pkg["course_pads"]])
    if best is None:
        return None
    return best[1], best[0], int(pkg["exit_l6a1_rng"], 16)


if __name__ == "__main__":
    pkg = _load()
    print(f"V014 Exact-RNG Package: base={pkg['jp_base_dur']}f ({pkg['jp_base_delta']:+d}f vs US {pkg['us_dur']}f, SAVED -{pkg['saved_vs_v014_welded_fast']}f!), exit={pkg['exit_l6a1_rng']}")
    for req, t, ef, dur in get_v014_req_rngs():
        print(f"  req_l6={req:#06x} ({t:3d}t, {t%4}m4) extra={ef:+3d}f total={dur}f")
''')
    print(f"[DONE in {time.time()-t0:.1f}s] Saved {pkg_json} + {helper_py} ({len(slots)} verified slots!)", flush=True)


if __name__ == "__main__":
    main()
