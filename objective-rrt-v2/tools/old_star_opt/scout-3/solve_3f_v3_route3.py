#!/usr/bin/env python3
"""1T (nice -n 10) Fast Exact 0x7316 Solver for 3F v3 Route 3 (Live #366 120* 0x16c3 & 0x0680) + Fast TTC->TTC FAST=1."""
from __future__ import annotations

import ctypes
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

OUT_DIR = f"{ROOT}/runs/old_star_opt/scout-3/3f_v3_polish"
os.makedirs(OUT_DIR, exist_ok=True)

A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
NEUT = GamePad(0, 0, 0)
TTC_OFF = C.JP["gTTCSpeedSetting"]
AS_TMR_OFF = C.JP["sActSelectorMenuTimer"]
AS_INIT_OFF = C.JP["sInitSelectedActNum"]


def read_i16(g, addr): return struct.unpack("<h", g.read_memory(addr, 2))[0]
def read_u16(g, addr): return struct.unpack("<H", g.read_memory(addr, 2))[0]
def read_sb(g): return bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
def set_rng(sj, val: int): ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"]).value = val & 0xFFFF
def set_gt(sj, val: int): ctypes.c_uint32.from_address(sj.base + C.JP["gGlobalTimer"]).value = val & 0xFFFFFFFF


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


def load_sl(path, start):
    return list(C.load_m64(path)[1][start:])


def build_fast_ttc_to_ttc_fast1(gen, p341):
    """Build ~289f TTC->TTC FAST=1 hub from V105 exit (vs #341's 319f -> saves -30f!)."""
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p341[:153480]: g.step_game(p)
    snap_v105 = C.dump_mutable(gen, g)
    hub_r2_267 = list(p341[150945:151212])
    k_idle = None
    for k, p in enumerate(hub_r2_267, 1):
        g.step_game(p)
        if k_idle is None and sj.action == 0x0c400201:
            k_idle = k
    best = None
    for n_w in range(1, 55):
        cand = hub_r2_267[:k_idle] + [NEUT] * n_w + hub_r2_267[k_idle:] + [NEUT] * 15
        C.restore_mutable(gen, g, snap_v105); sj.refresh_base()
        for k, p in enumerate(cand, 1):
            g.step_game(p)
            if sj.level == 14 and sj.area == 2:
                if read_u16(g, TTC_OFF) == 1:
                    if best is None or k < best[0]:
                        best = (k, list(cand[:k]), f"idle_w{n_w}")
                break
    if best:
        ok_inv = 0
        for i in range(10):
            C.restore_mutable(gen, g, snap_v105); sj.refresh_base()
            set_rng(sj, (0x1234 + i * 6007) & 0xFFFF); set_gt(sj, 150000 + i * 17)
            for p in best[1]: g.step_game(p)
            if sj.level == 14 and sj.area == 2 and read_u16(g, TTC_OFF) == 1:
                ok_inv += 1
        print(f"[TTC->TTC FAST=1] BEST={best[0]}f (-{319-best[0]}f vs #341 319f!) tag={best[2]} inv={ok_inv}/10", flush=True)
    return best


def build_dense_ttc_r2_dials(gen):
    """Expand TTC->TTC RANDOM=2 dials across ticks [127..240] using in-place GP (+68t) & stick tweaks at k=161..171!"""
    with open(f"{OUT_DIR}/ttc2ttc_random2_dials.json") as f:
        raw = json.load(f)
    dials = {int(k): (v["dur"], [GamePad(*p) for p in v["pads"]], v["tag"]) for k, v in raw.items()}
    base_hub = list(dials[147][1])

    _, p100 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v100.m64")
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p100: g.step_game(p)
    snap_p100 = C.dump_mutable(gen, g)

    def register(pads, tag):
        ts = []
        hit_f = None
        for rt in (0x1234, 0xabcd):
            C.restore_mutable(gen, g, snap_p100); sj.refresh_base(); set_rng(sj, rt)
            ok = False
            for k, p in enumerate(pads, 1):
                g.step_game(p)
                if sj.level == 14 and sj.area == 2:
                    if read_u16(g, TTC_OFF) == 2:
                        ok = True; hit_f = k; ts.append(rdist(rt, sj.rng))
                    break
            if not ok:
                return
        if len(ts) == 2 and ts[0] == ts[1]:
            t = ts[0]
            if hit_f <= 296 and (t not in dials or hit_f < dials[t][0]):
                dials[t] = (hit_f, list(pads[:hit_f]), tag)

    # Try GP (+68t) right at k=161..164 before base_hub[161:]!
    for k_gp in (161, 162):
        for dz in (1, 2):
            for n_post in range(14, 24):
                gp_seq = [GamePad(A_BTN, 0, 0)] + [NEUT] * (dz - 1) + [GamePad(Z_BTN, 0, 0)] + [NEUT] * n_post
                register(base_hub[:k_gp] + gp_seq + base_hub[k_gp:], f"gp{k_gp}_z{dz}_p{n_post}")
    # Try subtle stick/A variations at k=160..176 to hit more mod-4 values!
    for k0 in range(160, 174):
        for dur in (1, 2, 3, 4, 5, 6, 7):
            for sc in (0.0, 0.25, 0.45, 0.65, 0.85):
                cand = list(base_hub)
                for j in range(k0, min(176, k0 + dur)):
                    p = cand[j]
                    cand[j] = GamePad(p.button, int(round(p.stick_x * sc)), int(round(p.stick_y * sc)))
                register(cand, f"st_{k0}_{dur}_{int(sc*100)}")
    print(f"[TTC->TTC R2 Dials] {len(dials)} slots: {sorted(dials.keys())}", flush=True)
    return dials


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, p_m120 = C.load_m64(f"{ROOT}/runs/pass2_compile/master_pass2_120star_jp.m64")
    _, p341 = C.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64")

    ttc_dials = build_dense_ttc_r2_dials(gen)
    fast1_hub = build_fast_ttc_to_ttc_fast1(gen, p341)

    raw_rr = {
        "v095": (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
        "v096": (load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64", 142786), 0x08),
        "v097": (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
        "v098": (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
        "v099": (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
    }
    hubs = {k: raw_rr[k][0][:272] for k in ("v096", "v097", "v098", "v099")}

    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p341[:144414]: g.step_game(p)
    snap_0680 = C.dump_mutable(gen, g)

    g_m = gen.create_game(); sj_m = C.FastState(g_m, C.JP)
    for f_m, p in enumerate(p_m120, 1):
        g_m.step_game(p)
        if f_m >= 123780 and sj_m.level == 6 and sj_m.area == 2 and sj_m.action == 0x192b and sj_m.action_timer == 2:
            print(f"[Anchor 2 live #366] f={f_m} st={sj_m.stars} rng=0x{sj_m.rng:04x} rr=0x{read_sb(g_m)[14]:02x}", flush=True)
            break
    snap_16c3 = C.dump_mutable(gen, g_m)

    with open(f"{OUT_DIR}/v100_fast_variants.json") as f:
        v100_raw = json.load(f)
    v100_variants = [(k, v["dur"], [GamePad(*p) for p in v["pads"]]) for k, v in v100_raw.items()]
    v100_variants.sort(key=lambda x: x[1])

    def run_rr(nm: str, hk: str, w_wind: int = 0, gp96: bool = False) -> bool:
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
            if nm == "v096" and gp96:
                tail[752 - 272] = GamePad(A_BTN, 0, 0)
                tail[753 - 272] = GamePad(Z_BTN, 0, 0)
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

    rr4 = ["v095", "v096", "v097", "v098"]
    hub_keys = ["v097", "v098", "v099", "v096"]
    solutions = {}

    for aname, snap_a in [("anchor2_16c3_live120", snap_16c3), ("anchor1_0680_v094_88bd", snap_0680)]:
        print(f"\n=== Solving Route 3 EXACT 0x7316 for {aname} ===", flush=True)
        ta = time.time()
        best = None
        tested = 0
        closest = (999999, None)
        for w_wind in range(0, 10):
            if best is not None and w_wind > best["extra_f"]:
                break
            for gp96 in (False, True):
                if best is not None and w_wind > best["extra_f"]:
                    break
                for perm in itertools.permutations(rr4):
                    if best is not None and w_wind > best["extra_f"]:
                        break
                    for hk3 in ("v097", "v098"):
                        if best is not None and w_wind > best["extra_f"]:
                            break
                        C.restore_mutable(gen, g, snap_a); sj.refresh_base()
                        ok = True
                        for idx_p, nm in enumerate(perm[:3]):
                            hk = hk3 if idx_p == 2 else "v097"
                            if not run_rr(nm, hk, w_wind if nm == "v097" else 0, gp96 if nm == "v096" else False):
                                ok = False; break
                        if not ok: continue
                        snap_3 = C.dump_mutable(gen, g)
                        for hk4 in hub_keys:
                            C.restore_mutable(gen, g, snap_3); sj.refresh_base()
                            if not run_rr(perm[3], hk4, w_wind if perm[3] == "v097" else 0, gp96 if perm[3] == "v096" else False):
                                continue
                            snap_4 = C.dump_mutable(gen, g)
                            for vnm, vlen, vpads in v100_variants:
                                if best is not None and (w_wind + (vlen - 633)) >= best["extra_f"]:
                                    continue
                                C.restore_mutable(gen, g, snap_4); sj.refresh_base()
                                if not run_v100(vpads): continue
                                tested += 1
                                d = rdist(sj.rng, 0x7316)
                                if d < closest[0]:
                                    closest = (d, (w_wind, gp96, list(perm), hk3, hk4, vnm))
                                if d in ttc_dials:
                                    dur_h, _, tag_h = ttc_dials[d]
                                    extra = w_wind + (vlen - 633) + (dur_h - 266)
                                    if best is None or extra < best["extra_f"]:
                                        best = {
                                            "extra_f": extra,
                                            "w_wind": w_wind,
                                            "gp96": gp96,
                                            "perm": list(perm),
                                            "hubs": ["v097", "v097", hk3, hk4],
                                            "v100_var": vnm,
                                            "v100_f": vlen,
                                            "ttc_d": d,
                                            "ttc_hub_f": dur_h,
                                            "ttc_tag": tag_h,
                                            "v100_exit_rng": f"0x{sj.rng:04x}",
                                        }
                                        print(
                                            f"  [HIT #{tested} @ {time.time()-ta:.1f}s] extra={extra:+d}f (w={w_wind} gp96={gp96} v100={vnm}({vlen}f) hub={dur_h}f t={d} {tag_h}) perm={list(perm)} hk3={hk3} hk4={hk4}",
                                            flush=True,
                                        )
        print(f"  Done {aname}: tested={tested} closest={closest} in {time.time()-ta:.1f}s | BEST = {best}", flush=True)
        solutions[aname] = best

    with open(f"{OUT_DIR}/route3_solutions.json", "w") as f:
        json.dump(
            {
                "solutions": solutions,
                "ttc_to_ttc_fast1": {"dur": fast1_hub[0], "tag": fast1_hub[2], "pads": [[p.button, p.stick_x, p.stick_y] for p in fast1_hub[1]]} if fast1_hub else None,
            },
            f,
            indent=2,
        )
    with open(f"{OUT_DIR}/ttc2ttc_random2_dials_expanded.json", "w") as f:
        json.dump(
            {str(t): {"ticks": t, "dur": dur, "tag": tag, "pads": [[p.button, p.stick_x, p.stick_y] for p in pads]} for t, (dur, pads, tag) in sorted(ttc_dials.items())},
            f,
            separators=(",", ":"),
        )
    print(f"\nAll done in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
