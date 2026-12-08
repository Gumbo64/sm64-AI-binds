#!/usr/bin/env python3
"""Build, package, and independently Frame-0 JP WASM verify 3F v3 (#353) for BOTH V094 anchors:
  - Anchor 2 (LIVE #366 master_pass2_120star_jp.m64, V094 0xf620 exit 0x16c3, 106* -> 120/120* Grand Star!)
  - Anchor 1 (#341 V094 0x88bd exit 0x0680, 92* -> 106* Grand Star!)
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
os.makedirs(OUT_DIR, exist_ok=True)

A_BTN, Z_BTN = 0x8000, 0x2000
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

    with open(f"{OUT_DIR}/route3_solutions.json") as f:
        sols = json.load(f)
    with open(f"{OUT_DIR}/ttc2ttc_random2_dials.json") as f:
        ttc_dials_raw = json.load(f)
    with open(f"{OUT_S1}/all5_ttc_random2_package.json") as f:
        ttc_r2_pkg = json.load(f)

    # Load all verbatim verified slices!
    hdr_m120, p_m120 = C.load_m64(f"{ROOT}/runs/pass2_compile/master_pass2_120star_jp.m64")
    hdr_341, p341 = C.load_m64(f"{OUT_S1}/fast_3f_ALL5_TTC_r2_grandstar_v2.m64")

    raw_rr = {
        "v095": (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
        "v096": (load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64", 142786), 0x08),
        "v097": (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
        "v098": (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
        "v099": (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
    }
    hubs = {k: raw_rr[k][0][:272] for k in ("v096", "v097", "v098", "v099")}
    sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
    all5_ttc_pads = list(p341[149451:153480])  # Exact 4,029f L14A2(0x7316, spd=2) -> L6A2(0x2ce6, ttc=0x7f)!

    # Our newly optimized hubs:
    # 1) TTC -> RR (399f, from ttc_to_rr_fast2.m64[153480:])
    hub_ttc_to_rr = load_sl(f"{OUT_DIR}/ttc_to_rr_fast2.m64", 153480)
    # 2) RR -> WMotR (355f, from rr_to_wmotr_fast2.m64[145317:])
    hub_rr_to_wmotr = load_sl(f"{OUT_DIR}/rr_to_wmotr_fast2.m64", 145317)
    # 3) V106 WMotR course (from #341 f=154382..155608, 1,226f!)
    sl_v106_course = list(p341[154382:155608])
    # 4) WMotR -> BitS + V107 course (from #341 f=155609 at=2 -> f=157508 L34A1, 1,899f!)
    sl_v107_full = list(p341[155609:157508])
    # 5) V108 Bowser 3:
    #    - 120* Bowser 3 (from #366 master_pass2_120star_jp.m64[-1120:], 1,120f!)
    #    - <120* Bowser 3 (from #341 f=157508..158617, 1,109f!)
    # Find exact L34A1 start in p_m120!
    g_chk = gen.create_game(); sj_chk = C.FastState(g_chk, C.JP)
    f_l34_m120 = None; f_v094_m120 = None
    for f, p in enumerate(p_m120, 1):
        g_chk.step_game(p)
        if f_v094_m120 is None and f >= 123780 and sj_chk.level == 6 and sj_chk.area == 2 and sj_chk.action == 0x192b and sj_chk.action_timer == 2:
            f_v094_m120 = f
        if f_l34_m120 is None and sj_chk.level == 34 and sj_chk.area == 1:
            f_l34_m120 = f
    sl_v108_120 = list(p_m120[f_l34_m120:])
    sl_v108_lt120 = list(p341[157508:])
    print(f"Live #366 anchor: f_v094={f_v094_m120}, f_l34={f_l34_m120}, v108_120={len(sl_v108_120)}f, v108_lt120={len(sl_v108_lt120)}f", flush=True)

    # Also extract V099 course tail (from L15A1 act=0x1924)!
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p341[:144414]: g.step_game(p)
    snap_0680 = C.dump_mutable(gen, g)
    for k, p in enumerate(raw_rr["v099"][0], 1):
        g.step_game(p)
        if sj.level == 15 and sj.area == 1 and sj.action == 0x1924:
            v099_course = list(raw_rr["v099"][0][k:])
            print(f"V099 course tail from L15A1 (k={k}): {len(v099_course)}f", flush=True)
            break

    def build_route3_tail(g_cur, sj_cur, sol: dict, is_120_star: bool) -> tuple[list[GamePad], dict]:
        """Execute Route 3 live from current L6A2 V094 exit state and record exact pads + split telemetry."""
        out = []
        splits = {}
        f0 = 0

        def mark(name):
            nonlocal f0
            splits[name] = {"dur": len(out) - f0, "cum": len(out), "stars": sj_cur.stars, "lvl": sj_cur.level, "area": sj_cur.area, "rng": f"0x{sj_cur.rng:04x}"}
            f0 = len(out)

        # 1) RRx4 (v095..v098)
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
                if nm == "v097" and sol["w_wind"] > 0:
                    ins = 741 - 272
                    tail = tail[:ins] + [NEUT] * sol["w_wind"] + tail[ins:]
                if nm == "v096" and sol["gp96"]:
                    tail[752 - 272] = GamePad(A_BTN, 0, 0)
                    tail[753 - 272] = GamePad(Z_BTN, 0, 0)
            ok = False
            for p in tail + [NEUT] * 15:
                g_cur.step_game(p); out.append(p)
                if sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x192b and sj_cur.action_timer == 2:
                    if (read_sb(g_cur)[14] & bit) == bit:
                        ok = True; break
            assert ok, f"RR visit {nm} failed!"
            mark(nm)

        # 2) V100 (RR->TTC FAST=1, 633f)
        ok = False
        for p in sl_v100 + [NEUT] * 5:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x1926 and sj_cur.action_timer == 2:
                if (read_sb(g_cur)[13] & 0x04) == 0x04:
                    ok = True; break
        assert ok, "V100 failed!"
        mark("v100_fast1")

        # 3) V100 -> V101 (TTC->TTC RANDOM=2, 266f -> EXACT 0x7316!)
        dial_pads = [GamePad(*p) for p in ttc_dials_raw[str(sol["ttc_d"])]["pads"]]
        ok = False
        for p in dial_pads + [NEUT] * 5:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 14 and sj_cur.area == 2:
                ok = (read_u16(g_cur, TTC_OFF) == 2 and sj_cur.rng == 0x7316)
                break
        assert ok, f"V100->V101 missed 0x7316! got lvl={sj_cur.level} spd={read_u16(g_cur, TTC_OFF)} rng=0x{sj_cur.rng:04x}"
        mark("ttc2ttc_r2_0x7316")

        # 4) V101..V105 (ALL-5 TTC RANDOM=2, 4,029f verbatim -> exits L6A2 0x2ce6!)
        for p in all5_ttc_pads:
            g_cur.step_game(p); out.append(p)
        assert sj_cur.level == 6 and sj_cur.area == 2 and (read_sb(g_cur)[13] & 0x7F) == 0x7F, f"ALL5 TTC failed: ttc=0x{read_sb(g_cur)[13]:02x}"
        mark("v101_v105_all5_ttc_r2")

        # 5) V105 -> V099 (TTC->RR 399f + Act 5 Select + V099 course 361f -> rr=0x7f!)
        ok = False
        for p in hub_ttc_to_rr + [NEUT] * 10:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 15 and sj_cur.area == 2:
                ok = True; break
        assert ok, f"TTC->RR failed! end L{sj_cur.level}A{sj_cur.area}"
        mark("hub_ttc_to_rr")

        # Dynamic Act 5 select on L15A2! (At this point rr=0x6f -> S1,S2,S3,S4,S6,100c collected -> sInitSelectedActNum == 5!)
        while sj_cur.level != 15 or read_i16(g_cur, AS_TMR_OFF) < 10:
            g_cur.step_game(NEUT); out.append(NEUT)
        cur = g_cur.read_memory(AS_INIT_OFF, 1)[0]
        diff = 5 - cur
        if diff != 0:
            sx = 127 if diff > 0 else -127
            for _ in range(abs(diff)):
                for _ in range(2):
                    p = GamePad(0, sx, 0); g_cur.step_game(p); out.append(p)
                for _ in range(2):
                    g_cur.step_game(NEUT); out.append(NEUT)
        for kf in range(60):
            if sj_cur.level == 15 and sj_cur.area == 1 and sj_cur.action == 0x1924:
                break
            p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
            g_cur.step_game(p); out.append(p)
        assert sj_cur.level == 15 and sj_cur.area == 1, "V099 Act Select failed!"
        ok = False
        for p in v099_course + [NEUT] * 15:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x192b and sj_cur.action_timer == 2:
                if (read_sb(g_cur)[14] & 0x7F) == 0x7F:
                    ok = True; break
        assert ok, f"V099 failed! rr=0x{read_sb(g_cur)[14]:02x}"
        mark("v099_rr_s5")

        # 6) V099 -> V106 WMotR (RR->WMotR 355f + 1,226f course!)
        ok = False
        for p in hub_rr_to_wmotr + [NEUT] * 10:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 31 and sj_cur.area == 1:
                ok = True; break
        assert ok, f"RR->WMotR failed! end L{sj_cur.level}A{sj_cur.area}"
        mark("hub_rr_to_wmotr")

        ok = False
        for p in sl_v106_course + [NEUT] * 15:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 6 and sj_cur.area == 2 and sj_cur.action == 0x192b and sj_cur.action_timer == 2:
                ok = True; break
        assert ok, f"V106 WMotR failed! end L{sj_cur.level}A{sj_cur.area} act=0x{sj_cur.action:08x}"
        mark("v106_wmotr")

        # 7) V106 -> V107 BitS (WMotR->BitS 424f + 1,476f course -> L34A1!)
        ok = False
        for p in sl_v107_full + [NEUT] * 15:
            g_cur.step_game(p); out.append(p)
            if sj_cur.level == 34 and sj_cur.area == 1:
                ok = True; break
        assert ok, f"V107 BitS failed! end L{sj_cur.level}A{sj_cur.area} st={sj_cur.stars}"
        mark("v107_bits")

        # 8) V108 Bowser 3 -> Grand Star Cutscene (L34A1 act=0x1909)!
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

    # === BUILD & INDEPENDENTLY FRAME-0 VERIFY BOTH ANCHORS! ===
    for tag, hdr, prefix_pads, sol_key, is_120, out_name in [
        ("live120_0x16c3", hdr_m120, list(p_m120[:f_v094_m120]), "anchor2_16c3_live120", True, "fast_3f_v3_live120_from_0xf620_grandstar.m64"),
        ("v094_88bd_0x0680", hdr_341, list(p341[:144414]), "anchor1_0680_v094_88bd", False, "fast_3f_v3_from_0x0680_grandstar.m64"),
    ]:
        print(f"\n=== Building & Frame-0 Verifying {tag} ===", flush=True)
        g_b = gen.create_game(); sj_b = C.FastState(g_b, C.JP)
        for p in prefix_pads: g_b.step_game(p)
        snap_anchor = C.dump_mutable(gen, g_b)
        tail_pads, splits = build_route3_tail(g_b, sj_b, sols[sol_key], is_120)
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
            assert sjv.stars == 120 and main15_all_7, f"120* check FAILED: st={sjv.stars} main15={main15_all_7}"

        # 10/10 #211 GT INVARIANCE ON FULL 3F v3 TAIL!
        gt_ok = 0
        for gi in range(10):
            C.restore_mutable(gen, gv, snap_anchor); sjv.refresh_base()
            set_gt(sjv, 100000 + gi * 313)
            for p in tail_pads: gv.step_game(p)
            if sjv.level == 34 and sjv.action == 0x1909 and (not is_120 or sjv.stars == 120):
                gt_ok += 1

        print(
            f"  [FRAME-0 VERIFIED {tag}] total={len(ver_pads)}f | 3F_tail={len(tail_pads)}f | "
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

    # Save 3f_v3_package.json (with BOTH exact pre-verified tails + modular components!)
    pkg = {
        "version": "3f_v3_route3",
        "anchors": {
            "0x16c3": {k: v for k, v in results["live120_0x16c3"].items()},
            "0x0680": {k: v for k, v in results["v094_88bd_0x0680"].items()},
        },
        "components": {
            "hub_ttc_to_rr_399f": [[p.button, p.stick_x, p.stick_y] for p in hub_ttc_to_rr],
            "hub_rr_to_wmotr_355f": [[p.button, p.stick_x, p.stick_y] for p in hub_rr_to_wmotr],
            "v108_120star_1120f": [[p.button, p.stick_x, p.stick_y] for p in sl_v108_120],
            "v108_lt120star_1109f": [[p.button, p.stick_x, p.stick_y] for p in sl_v108_lt120],
        },
    }
    with open(f"{OUT_DIR}/3f_v3_package.json", "w") as f:
        json.dump(pkg, f, separators=(",", ":"))
    # Also save compact human-readable report without pads!
    rep = {
        k: {kk: vv for kk, vv in v.items() if kk != "tail_pads"}
        for k, v in results.items()
    }
    with open(f"{OUT_DIR}/3f_v3_report.json", "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\nALL BUILT & FRAME-0 VERIFIED in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
