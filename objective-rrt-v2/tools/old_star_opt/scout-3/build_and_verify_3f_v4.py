#!/usr/bin/env python3
"""Build, package, and independently Frame-0 JP WASM verify 3F v4 Pure Ordering A (#373) for BOTH V094 anchors!

Pure Ordering A (+0f dial, 0f clock wait, exact 0x4d8f -> 0x7316!):
  V094 -> RRx5 (with #372 v096_rr_s4_lower_fast.m64 843f!)
       -> V100 (RR->TTC FAST=1, 633f)
       -> V100->V101 (us_base_266f, 266f -> EXACT 0x7316!)
       -> V101..V105 (ALL-5 TTC RANDOM=2, 4,029f)
       -> V106 WMotR (TTC->WMotR 270f + 1,226f)
       -> V107 BitS (WMotR->BitS 424f + 1,476f)
       -> V108 Bowser 3 (1,120f 120* / 1,109f <120*) -> L34A1 act=0x1909 Grand Star!
"""
from __future__ import annotations

import ctypes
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
TTC_OFF = C.JP["gTTCSpeedSetting"]
AS_TMR_OFF = C.JP["sActSelectorMenuTimer"]
AS_INIT_OFF = C.JP["sInitSelectedActNum"]


def read_i16(g, a): return struct.unpack("<h", g.read_memory(a, 2))[0]
def read_u16(g, a): return struct.unpack("<H", g.read_memory(a, 2))[0]
def read_sb(g): return bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
def set_gt(sj, val: int): ctypes.c_uint32.from_address(sj.base + C.JP["gGlobalTimer"]).value = val & 0xFFFFFFFF
def load_sl(p, s): return list(C.load_m64(p)[1][s:])


def fix_jp_header(path: str):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    if len(data) >= 0x400:
        struct.pack_into("<I", data, 0xE4, 0x4EAA3D0E)
        struct.pack_into("<H", data, 0xE8, 0x004A)
        with open(path, "wb") as f:
            f.write(data)


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)

    with open(f"{OUT_DIR}/v4_ordering_a_solutions.json") as f:
        sol_data = json.load(f)
    sols = sol_data["solutions"]
    f_v094_m120 = sol_data["f_v094_m120"]
    with open(f"{OUT_DIR}/ttc2ttc_random2_dials.json") as f:
        ttc_dials_raw = json.load(f)

    hdr_m120, p_m120 = C.load_m64(f"{ROOT}/runs/pass2_compile/master_pass2_120star_jp.m64")
    hdr_341, p341 = C.load_m64(f"{OUT_S1}/fast_3f_ALL5_TTC_r2_grandstar_v2.m64")

    raw_rr = {
        "v095": (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
        "v096": (load_sl(V096_NEW, 142786), 0x08),
        "v097": (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
        "v098": (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
        "v099": (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
    }
    hubs = {k: raw_rr[k][0][:272] for k in ("v096", "v097", "v098", "v099")}
    sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
    all5_ttc_pads = list(p341[149451:153480])   # Exact 4,029f L14A2(0x7316, spd=2) -> L6A2(0x2ce6, ttc=0x7f)!
    # Check exact V100 exit action_timer in p341 around 154112!
    g_c = gen.create_game(); sj_c = C.FastState(g_c, C.JP)
    f_v105_at2 = None; f_v100_at2 = None
    for f, p in enumerate(p341, 1):
        g_c.step_game(p)
        if f >= 153478 and f_v105_at2 is None and sj_c.level == 6 and sj_c.area == 2 and sj_c.action == 0x1926 and sj_c.action_timer == 2:
            f_v105_at2 = f
        if f >= 154110 and f_v100_at2 is None and sj_c.level == 6 and sj_c.area == 2 and sj_c.action == 0x1926 and sj_c.action_timer == 2:
            f_v100_at2 = f
    print(f"#341 alignment: f_v105_at2={f_v105_at2} (slice end 153480), f_v100_at2={f_v100_at2}", flush=True)
    # In p341, 153480 is at=1 or at=2; align v106+v107 start to exact same action_timer!
    off_105 = f_v105_at2 - 153480
    sl_v106_v107 = list(p341[f_v100_at2 - off_105:157508])  # Unbroken TTC->WMotR + V106 + WMotR->BitS + V107 -> L34A1!

    # Extract exact 120* V108 Bowser 3 (1,120f) from #370 master_pass2_120star_jp.m64!
    g_m = gen.create_game(); sj_m = C.FastState(g_m, C.JP)
    f_l34_m120 = None
    for f, p in enumerate(p_m120, 1):
        g_m.step_game(p)
        if f_l34_m120 is None and sj_m.level == 34 and sj_m.area == 1:
            f_l34_m120 = f
    sl_v108_120 = list(p_m120[f_l34_m120:])
    sl_v108_lt120 = list(p341[157508:])
    print(f"Slices: all5_ttc={len(all5_ttc_pads)}f, v106+v107={len(sl_v106_v107)}f, v108_120={len(sl_v108_120)}f, v108_lt120={len(sl_v108_lt120)}f", flush=True)

    def build_ordering_a_tail(g_cur, sj_cur, sol: dict, is_120_star: bool):
        out = []
        splits = {}
        f0 = 0

        def mark(name):
            nonlocal f0
            splits[name] = {
                "dur": len(out) - f0,
                "cum": len(out),
                "stars": sj_cur.stars,
                "lvl": sj_cur.level,
                "area": sj_cur.area,
                "rng": f"0x{sj_cur.rng:04x}",
            }
            f0 = len(out)

        # 1) RRx5 (all 5 RR stars including #372 V096 843f!)
        for nm, hk in zip(sol["perm"], sol["hubs"]):
            pads, bit = raw_rr[nm]
            for p in hubs[hk]:
                g_cur.step_game(p); out.append(p)
            if nm == "v095":
                while sj_cur.level != 15 or read_i16(g_cur, AS_TMR_OFF) < 10:
                    g_cur.step_game(NEUT); out.append(NEUT)
                cur = g_cur.read_memory(AS_INIT_OFF, 1)[0]
                for _ in range(max(0, cur - 1)):
                    for _ in range(2):
                        p = GamePad(0, -127, 0); g_cur.step_game(p); out.append(p)
                    for _ in range(2):
                        g_cur.step_game(NEUT); out.append(NEUT)
                for kf in range(60):
                    if sj_cur.level == 15 and sj_cur.area == 1 and sj_cur.action == 0x1924:
                        break
                    p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
                    g_cur.step_game(p); out.append(p)
                tail = pads[43:]
            else:
                tail = list(pads[272:])
            ok = False
            for p in tail + [NEUT] * 15:
                g_cur.step_game(p); out.append(p)
                if sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x192b and sj_cur.action_timer == 2:
                    if (read_sb(g_cur)[14] & bit) == bit:
                        ok = True; break
            assert ok, f"RR visit {nm} failed!"
            mark(nm)
        assert (read_sb(g_cur)[14] & 0x7F) == 0x7F, f"RR not 7/7: 0x{read_sb(g_cur)[14]:02x}"

        # 2) V100 (RR->TTC FAST=1, 633f -> exact 0x4d8f!)
        ok = False
        for p in sl_v100 + [NEUT] * 5:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x1926 and sj_cur.action_timer == 2:
                if (read_sb(g_cur)[13] & 0x04) == 0x04:
                    ok = True; break
        assert ok, "V100 failed!"
        mark("v100_fast1")

        # 3) V100 -> V101 (us_base_266f, 266f -> EXACT L14A2 spd=2 rng=0x7316!)
        dial_pads = [GamePad(*p) for p in ttc_dials_raw[str(sol["ttc_d"])]["pads"]]
        ok = False
        for p in dial_pads + [NEUT] * 5:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 14 and sj_cur.area == 2:
                ok = (read_u16(g_cur, TTC_OFF) == 2 and sj_cur.rng == 0x7316)
                break
        assert ok, f"V100->V101 missed 0x7316! lvl={sj_cur.level} spd={read_u16(g_cur, TTC_OFF)} rng=0x{sj_cur.rng:04x}"
        mark("ttc2ttc_r2_0x7316")

        # 4) V101..V105 (ALL-5 TTC RANDOM=2, 4,029f -> ttc=0x7f, L6A2 0x2ce6!)
        for p in all5_ttc_pads:
            g_cur.step_game(p); out.append(p)
        assert sj_cur.level == 6 and sj_cur.area == 2 and (read_sb(g_cur)[13] & 0x7F) == 0x7F
        mark("v101_v105_all5_ttc_r2")

        # 5) V106 WMotR (TTC->WMotR 270f + 1,226f) + V107 BitS (WMotR->BitS 424f + 1,476f) -> L34A1!
        v106_done = False
        ok = False
        for p in sl_v106_v107 + [NEUT] * 15:
            g_cur.step_game(p); out.append(p)
            if not v106_done and sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x192b and sj_cur.action_timer == 2:
                v106_done = True
                mark("v106_wmotr")
            if sj_cur.level == 34 and sj_cur.area == 1:
                ok = True; break
        assert ok, f"V106+V107 failed! end L{sj_cur.level}A{sj_cur.area} st={sj_cur.stars}"
        mark("v107_bits")

        # 6) V108 Bowser 3 -> Grand Star Cutscene (L34A1 act=0x1909)!
        v108_pads = sl_v108_120 if is_120_star else sl_v108_lt120
        ok = False
        for p in v108_pads + [NEUT] * 25:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 34 and sj_cur.action == 0x1909:
                ok = True; break
        assert ok, f"V108 Bowser 3 failed! end L{sj_cur.level}A{sj_cur.area} act=0x{sj_cur.action:08x}"
        mark("v108_bowser3_grandstar")
        return out, splits

    results = {}
    for tag, hdr, prefix_pads, sol_key, is_120, out_name in [
        ("live120_0x16c3", hdr_m120, list(p_m120[:f_v094_m120]), "anchor2_16c3_live120", True, "fast_3f_v4_live120_from_0xf620_grandstar.m64"),
        ("v094_88bd_0x0680", hdr_341, list(p341[:144414]), "anchor1_0680_v094_88bd", False, "fast_3f_v4_from_0x0680_grandstar.m64"),
    ]:
        print(f"\n=== Building & Frame-0 Verifying 3F v4 ({tag}) ===", flush=True)
        g_b = gen.create_game(); sj_b = C.FastState(g_b, C.JP)
        for p in prefix_pads: g_b.step_game(p)
        snap_anchor = C.dump_mutable(gen, g_b)
        tail_pads, splits = build_ordering_a_tail(g_b, sj_b, sols[sol_key], is_120)
        full_pads = prefix_pads + tail_pads
        out_path = f"{OUT_DIR}/{out_name}"
        C.save_m64(out_path, hdr, full_pads)
        fix_jp_header(out_path)

        # INDEPENDENT FRESH FRAME-0 JP WASM VERIFICATION!
        with open(out_path, "rb") as f:
            hb = f.read(0x400)
        crc1 = struct.unpack_from("<I", hb, 0xE4)[0]
        cc = struct.unpack_from("<H", hb, 0xE8)[0]
        _, ver_pads = C.load_m64(out_path)
        gv = gen.create_game(); sjv = C.FastState(gv, C.JP)
        for p in ver_pads: gv.step_game(p)
        sb = read_sb(gv)
        main15_all_7 = all((sb[i] & 0x7F) == 0x7F for i in range(15))
        assert sjv.level == 34 and sjv.action == 0x1909, f"Frame-0 verify FAILED for {tag}!"
        if is_120:
            assert sjv.stars == 120 and main15_all_7, f"120* verify FAILED: st={sjv.stars} main15={main15_all_7}"

        # 10/10 #211 GT INVARIANCE ON FULL 3F v4 TAIL!
        gt_ok = 0
        for gi in range(10):
            C.restore_mutable(gen, gv, snap_anchor); sjv.refresh_base()
            set_gt(sjv, 100000 + gi * 313)
            for p in tail_pads: gv.step_game(p)
            if sjv.level == 34 and sjv.action == 0x1909 and (not is_120 or sjv.stars == 120):
                gt_ok += 1

        print(
            f"  [FRAME-0 VERIFIED 3F v4 {tag}] total={len(ver_pads)}f | 3F_tail={len(tail_pads)}f | "
            f"stars={sjv.stars} | main15_7of7={main15_all_7} | L{sjv.level}A{sjv.area} act=0x{sjv.action:04x} | "
            f"hdr=(0x{crc1:08x}, 0x{cc:04x}) | GT_inv={gt_ok}/10",
            flush=True,
        )
        for k_s, v_s in splits.items():
            print(f"    {k_s:24s}: {v_s['dur']:4d}f (cum={v_s['cum']:5d}f) st={v_s['stars']:3d} L{v_s['lvl']}A{v_s['area']} rng={v_s['rng']}", flush=True)

        results[tag] = {
            "m64": out_path,
            "total_frames": len(ver_pads),
            "prefix_frames": len(prefix_pads),
            "tail_3f_frames": len(tail_pads),
            "stars": sjv.stars,
            "main15_all_7of7": main15_all_7,
            "end_level": sjv.level,
            "end_area": sjv.area,
            "end_action": f"0x{sjv.action:04x}",
            "header_crc": f"0x{crc1:08x}",
            "header_cc": f"0x{cc:04x}",
            "gt_invariance": f"{gt_ok}/10",
            "solution": sols[sol_key],
            "splits": splits,
            "tail_pads": [[p.button, p.stick_x, p.stick_y] for p in tail_pads],
        }

    pkg = {
        "version": "3f_v4_pure_ordering_a",
        "v096_source": V096_NEW,
        "anchors": {
            "0x16c3": results["live120_0x16c3"],
            "0x0680": results["v094_88bd_0x0680"],
        },
        "components": {
            "v108_120star_1120f": [[p.button, p.stick_x, p.stick_y] for p in sl_v108_120],
            "v108_lt120star_1109f": [[p.button, p.stick_x, p.stick_y] for p in sl_v108_lt120],
        },
    }
    with open(f"{OUT_DIR}/3f_v4_package.json", "w") as f:
        json.dump(pkg, f, separators=(",", ":"))
    rep = {k: {kk: vv for kk, vv in v.items() if kk != "tail_pads"} for k, v in results.items()}
    with open(f"{OUT_DIR}/3f_v4_report.json", "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\nALL 3F v4 BUILT & FRAME-0 VERIFIED in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
