#!/usr/bin/env python3
"""1T (nice -n 10) Pure Ordering A Exact 0x7316 Solver for 3F v4 (#373) using #372 v096_rr_s4_lower_fast.m64 (843f, 2,137t!).

Pure Ordering A:
  V094 -> RRx5 (v095..v099 with #372 V096 843f!) -> V100 (FAST=1, 633f) -> V100->V101 (266f, EXACT 0x7316!)
       -> V101..V105 (4,029f) -> V106 WMotR (1,496f) -> V107 BitS (1,899f) -> V108 Bowser 3 (1,120f / 1,109f)
  = ~13,875f (120*) / ~13,864f (<120*) — -382f vs 3F v3 (14,257f), -1,036f vs #366 (14,911f)!
"""
from __future__ import annotations

import itertools
import json
import os
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_S1 = f"{ROOT}/runs/old_star_opt/scout-1/ttc_random2"
OUT_DIR = f"{ROOT}/runs/old_star_opt/scout-3/3f_v3_polish"
V096_NEW = f"{ROOT}/runs/old_star_opt/scout-2/jp_exclusive_saves/v096_rr_s4_lower_fast.m64"

A_BTN = 0x8000
NEUT = GamePad(0, 0, 0)
AS_TMR_OFF = C.JP["sActSelectorMenuTimer"]
AS_INIT_OFF = C.JP["sInitSelectedActNum"]


def read_i16(g, a): return struct.unpack("<h", g.read_memory(a, 2))[0]
def read_sb(g): return bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
def load_sl(p, s): return list(C.load_m64(p)[1][s:])


def rng_step(x: int) -> int:
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF


IDX = {}
_v = 0
for _i in range(65114):
    IDX[_v] = _i
    _v = rng_step(_v)


def rdist(a: int, b: int) -> int:
    return (IDX[b & 0xFFFF] - IDX[a & 0xFFFF]) % 65114


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, p_m120 = C.load_m64(f"{ROOT}/runs/pass2_compile/master_pass2_120star_jp.m64")
    _, p341 = C.load_m64(f"{OUT_S1}/fast_3f_ALL5_TTC_r2_grandstar_v2.m64")

    with open(f"{OUT_DIR}/ttc2ttc_random2_dials.json") as f:
        ttc_dials = {int(k): (v["dur"], v["tag"]) for k, v in json.load(f).items()}
    with open(f"{OUT_DIR}/v100_fast_variants.json") as f:
        v100_vars = sorted([(k, v["dur"], [GamePad(*p) for p in v["pads"]]) for k, v in json.load(f).items()], key=lambda x: x[1])

    raw_rr = {
        "v095": (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
        "v096": (load_sl(V096_NEW, 142786), 0x08),
        "v097": (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
        "v098": (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
        "v099": (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
    }
    hubs = {k: raw_rr[k][0][:272] for k in ("v096", "v097", "v098", "v099")}

    # Snapshot Anchor 1 (0x0680) and Anchor 2 (live #370 120* 0x16c3)!
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p341[:144414]: g.step_game(p)
    snap_0680 = C.dump_mutable(gen, g)

    g_m = gen.create_game(); sj_m = C.FastState(g_m, C.JP)
    f_v094_m120 = None
    for f_m, p in enumerate(p_m120, 1):
        g_m.step_game(p)
        if f_m >= 123600 and sj_m.level == 6 and sj_m.area == 2 and sj_m.action == 0x192b and sj_m.action_timer == 2:
            f_v094_m120 = f_m
            print(f"[Anchor 2 live #370] f={f_m} st={sj_m.stars} rng=0x{sj_m.rng:04x} rr=0x{read_sb(g_m)[14]:02x}", flush=True)
            break
    snap_16c3 = C.dump_mutable(gen, g_m)

    # Sanity-check new v096 from snap_16c3!
    C.restore_mutable(gen, g, snap_16c3); sj.refresh_base()
    r0 = sj.rng
    ok96 = False
    for k, p in enumerate(raw_rr["v096"][0] + [NEUT] * 10, 1):
        g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
            if read_sb(g)[14] & 0x08:
                ok96 = True
                print(f"  [Sanity new V096] PASS dur={k}f ticks={rdist(r0, sj.rng)}", flush=True)
            break
    assert ok96, "New V096 failed sanity!"

    def run_rr(nm: str, hk: str, w_wind: int = 0) -> bool:
        pads, bit = raw_rr[nm]
        for p in hubs[hk]: g.step_game(p)
        if nm == "v095":
            while sj.level != 15 or read_i16(g, AS_TMR_OFF) < 10: g.step_game(NEUT)
            cur = g.read_memory(AS_INIT_OFF, 1)[0]
            for _ in range(max(0, cur - 1)):
                for _ in range(2): g.step_game(GamePad(0, -127, 0))
                for _ in range(2): g.step_game(NEUT)
            for kf in range(60):
                if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
                g.step_game(GamePad(A_BTN, 0, 0) if kf == 2 else NEUT)
            tail = pads[43:]
        else:
            tail = list(pads[272:])
            if nm == "v097" and w_wind > 0:
                ins = 741 - 272
                tail = tail[:ins] + [NEUT] * w_wind + tail[ins:]
        for p in tail + [NEUT] * 15:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
                if (read_sb(g)[14] & bit) == bit:
                    return True
        return False

    def run_v100(vpads) -> bool:
        for p in vpads + [NEUT] * 5:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.action_timer == 2:
                if (read_sb(g)[13] & 0x04) == 0x04:
                    return True
        return False

    rr5 = ["v095", "v096", "v097", "v098", "v099"]
    hub_keys = ["v097", "v098", "v099", "v096"]
    sols = {}

    for aname, snap_a, w_list in [
        ("anchor2_16c3_live120", snap_16c3, [0, 1, 2, 3]),
        ("anchor1_0680_v094_88bd", snap_0680, [0, 1, 2, 3, 4]),
    ]:
        print(f"\n=== Solving Pure Ordering A EXACT 0x7316 for {aname} ===", flush=True)
        ta = time.time()
        best = None
        tested = 0
        signed_stats = []
        stop = False
        for w_wind in w_list:
            if stop: break
            if best is not None and w_wind >= best["extra_f"]:
                break
            for perm in itertools.permutations(rr5):
                if stop: break
                if (time.time() - ta) > 50.0 and best is not None:
                    stop = True; break
                C.restore_mutable(gen, g, snap_a); sj.refresh_base()
                if not all(run_rr(nm, "v097", w_wind if nm == "v097" else 0) for nm in perm[:4]):
                    continue
                s4 = C.dump_mutable(gen, g)
                for hk5 in hub_keys:
                    if stop: break
                    C.restore_mutable(gen, g, s4); sj.refresh_base()
                    if not run_rr(perm[4], hk5, w_wind if perm[4] == "v097" else 0):
                        continue
                    s5 = C.dump_mutable(gen, g)
                    for vnm, vlen, vpads in v100_vars:
                        if best is not None and (w_wind + (vlen - 633)) >= best["extra_f"]:
                            continue
                        C.restore_mutable(gen, g, s5); sj.refresh_base()
                        if not run_v100(vpads): continue
                        tested += 1
                        d = rdist(sj.rng, 0x7316)
                        if w_wind == 0 and hk5 == "v097" and vnm == "base":
                            sd = d if d < 32557 else d - 65114
                            signed_stats.append((sd, list(perm)))
                        if d in ttc_dials:
                            dur_h, tag_h = ttc_dials[d]
                            extra = w_wind + (vlen - 633) + (dur_h - 266)
                            if best is None or extra < best["extra_f"]:
                                best = {
                                    "extra_f": extra,
                                    "w_wind": w_wind,
                                    "perm": list(perm),
                                    "hubs": ["v097", "v097", "v097", "v097", hk5],
                                    "v100_var": vnm,
                                    "v100_f": vlen,
                                    "ttc_d": d,
                                    "ttc_hub_f": dur_h,
                                    "ttc_tag": tag_h,
                                    "v100_exit_rng": f"0x{sj.rng:04x}",
                                }
                                print(
                                    f"  [HIT #{tested} @ {time.time()-ta:.1f}s] extra={extra:+d}f w={w_wind} v100={vnm}({vlen}f) hub={dur_h}f d={d} perm={list(perm)} hk5={hk5}",
                                    flush=True,
                                )
                                if extra == 0:
                                    stop = True; break
            if w_wind == 0 and signed_stats:
                signed_stats.sort(reverse=True)
                print(f"  [w=0 base stats] n={len(signed_stats)} top5={signed_stats[:5]} bot3={signed_stats[-3:]}", flush=True)
        print(f"DONE {aname}: tested={tested} in {time.time()-ta:.1f}s | BEST={best}", flush=True)
        sols[aname] = best

    with open(f"{OUT_DIR}/v4_ordering_a_solutions.json", "w") as f:
        json.dump({"f_v094_m120": f_v094_m120, "solutions": sols}, f, indent=2)
    print(f"\nAll done in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
