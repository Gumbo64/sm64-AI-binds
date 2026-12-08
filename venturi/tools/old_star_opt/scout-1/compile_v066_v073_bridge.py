#!/usr/bin/env python3
"""Compile & Independently Frame-0 Verify the Contiguous V066..V073 (72★ -> 81★) Bridge!

Outputs:
  - runs/old_star_opt/scout-1/v066_v073_bridge/v070_exact_rng_package.json
  - runs/old_star_opt/scout-1/v066_v073_bridge/fast_v000_v073_81star_jp.m64
  - runs/old_star_opt/scout-1/v066_v073_bridge/v066_v073_bridge_report.json
"""
import hashlib, json, math, os, struct, sys, time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad
import apply_v070_exact as V70

OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge")
BASE72_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace.m64")
UNIF81_M64 = os.path.join(ROOT, "runs/pass2_compile/unified_v000_v073_81star_jp.m64")
V69_DE_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-2/v069_fast_chain_1928de.m64")
V70_FC_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-2/v069_v070_fast_chain.m64")
WINNERS_JSON = os.path.join(OUT_DIR, "v070_gt10_winners.json")
LIVE_HIT_JSON = os.path.join(OUT_DIR, "best_live_s3clone.json")
LIVE_DR_JSON = os.path.join(OUT_DIR, "live_dr_s3clone_hits.json")
PKG_JSON = os.path.join(OUT_DIR, "v070_exact_rng_package.json")
OUT_M64 = os.path.join(OUT_DIR, "fast_v000_v073_81star_jp.m64")
REPORT_JSON = os.path.join(OUT_DIR, "v066_v073_bridge_report.json")


def pads_to_list(pads):
    return [[int(p.button), int(p.stick_x), int(p.stick_y)] for p in pads]


def build_crs_prefix_2255(us_pads, fix_2205_2228):
    crs = [GamePad(p.button, p.stick_x, p.stick_y) for p in us_pads[87522 : 87522 + 2255]]
    for i, (b, sx, sy) in enumerate(fix_2205_2228):
        crs[2205 + i] = GamePad(b, sx, sy)
    crs[2242] = GamePad(0, -127, 0)
    for k in range(2243, 2248):
        p = us_pads[87522 + k]
        crs[k] = GamePad(p.button, int(round(p.stick_x * 0.3)), int(round(p.stick_y * 0.3)))
    return crs


def main():
    t0 = time.time()
    hdr_base72, base72_pads = C.load_m64(BASE72_M64)
    hdr_unif, unif_pads = C.load_m64(UNIF81_M64)
    _, v69_full = C.load_m64(V69_DE_M64)
    _, v70_full = C.load_m64(V70_FC_M64)
    _, us_pads = C.load_m64(C.US_M64)

    assert len(base72_pads) == 89322, f"Unexpected base72 len: {len(base72_pads)}"
    # Verify base72 matches unif81[:89322]
    assert pads_to_list(base72_pads) == pads_to_list(unif_pads[:89322]), "base72 != unif81[:89322]!"

    # Extract exact visit slices
    v066_pads = unif_pads[89322:89987]  # 665f JRB:S6
    v067_pads = unif_pads[89987:91535]  # 1548f SA:S1
    v068_pads = unif_pads[91535:92630]  # 1095f TTM:S1
    v069_pads = v69_full[112005:]       # 1179f TTM:S2 (-3f DE, -147f vs unified!)
    v071_pads = unif_pads[93956:94521]  # 565f TTM:S4
    v072_pads = unif_pads[97545:98227]  # 682f TTM:S5
    v073_pads = unif_pads[98227:98788]  # 561f TTM:S6
    hub201_base = v70_full[len(v69_full) : len(v69_full) + 201]

    wdata = json.load(open(WINNERS_JSON))
    ldata = json.load(open(LIVE_HIT_JSON))
    ddata = json.load(open(LIVE_DR_JSON))

    fix_2205_2228 = wdata["fix_2205_2228"]
    w0 = wdata["winners"][0]
    live_hit = ldata["hits"][0]
    crs_2255 = build_crs_prefix_2255(us_pads, fix_2205_2228)

    # Build the 6 verified ZERO-EXTRA-FRAME hub201 variants
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in base72_pads + v066_pads + v067_pads + v068_pads:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap_v068_exit = bytes(g.memory.read(g.store, 0, mem_len))
    for p in v069_pads:
        g.step_game(p)
    snap_v69_0 = bytes(g.memory.read(g.store, 0, mem_len))
    for p in hub201_base:
        g.step_game(p)
    base_lvl = (sj.level, sj.area)
    hub201_variants = {"h_base": pads_to_list(hub201_base)}
    seen_hr = {sj.rng}
    toggle_fs = [109, 110, 111, 112, 113, 114]
    for k_on in range(len(toggle_fs) + 1):
        hp = [GamePad(p.button, p.stick_x, p.stick_y) for p in hub201_base]
        for idx_i, fi in enumerate(toggle_fs):
            p = hp[fi]
            mag = math.hypot(p.stick_x, p.stick_y)
            target_mag = 76.0 if idx_i < k_on else 53.0
            if mag > 1:
                sc = target_mag / mag
                hp[fi] = GamePad(
                    p.button,
                    max(-127, min(127, int(round(p.stick_x * sc)))),
                    max(-127, min(127, int(round(p.stick_y * sc)))),
                )
        g.memory.write(g.store, snap_v69_0, 0)
        for p in hp:
            g.step_game(p)
        if (sj.level, sj.area) == base_lvl and sj.rng not in seen_hr:
            seen_hr.add(sj.rng)
            hub201_variants[f"hk{k_on}"] = pads_to_list(hp)

    # Save v070_exact_rng_package.json
    pkg = {
        "name": "v070_ttm_100c_s3_exact_s3clone_jp",
        "description": "JP SM64 V070 (TTM:100c+S3) S3->slot-60 object clone exact-RNG drop-in package + V066..V073 bridge visits.",
        "us_ref_v070_frames": 2794,
        "unified_v070_frames": 3024,
        "fast_chain_v070_frames": 2874,
        "clone_v070_frames": 2808,
        "crs_prefix_2255": pads_to_list(crs_2255),
        "fix_2205_2228": fix_2205_2228,
        "us_s4": w0["s4"],
        "tail_pads": w0["tail"],
        "hub201_variants": hub201_variants,
        "verified_slots": [
            {
                "name": "exact_0xca25_live_bridge",
                "entry_rng": live_hit["entry_rng"],
                "entry_rng_hex": live_hit["entry_rng_hex"],
                "gt_parity": live_hit["gt_parity"],
                "gt_verified": f"{live_hit['same_gt_10']}/10 same-parity + 1f hub+107 idle wait -> 10/10 ALL-GT",
                "mode": live_hit["mode"],
                "s4": live_hit["s4"],
                "crs_len": live_hit["crs_len"],
                "v070_tot": live_hit["v070_tot"],
                "bridge_prefix": live_hit["pre_spec"],
                "bridge_k69": live_hit["k69"],
                "bridge_hub201_var": live_hit["hub201_var"],
            },
            {
                "name": "exact_0x5f6b_all_gt",
                "entry_rng": w0["entry_rng"],
                "entry_rng_hex": w0["entry_rng_hex"],
                "gt_parity": None,
                "gt_verified": "10/10 UNCONDITIONAL ALL-GT (both even & odd gt, +0f)",
                "mode": w0["mode"],
                "s4": w0["s4"],
                "crs_len": w0["crs_len"],
                "v070_tot": 201 + w0["crs_len"],
            },
            {
                "name": "exact_0x8ecc_p1",
                "entry_rng": ddata["hits"][0][2],
                "entry_rng_hex": hex(ddata["hits"][0][2]),
                "gt_parity": 1,
                "gt_verified": "same-parity p=1 verified crs=2607f",
                "mode": ddata["hits"][0][3],
                "s4": ddata["hits"][0][4],
                "crs_len": 2607,
                "v070_tot": 2808,
            },
        ],
        "visits": {
            "V066": pads_to_list(v066_pads),
            "V067": pads_to_list(v067_pads),
            "V068": pads_to_list(v068_pads),
            "V069": pads_to_list(v069_pads),
            "V071": pads_to_list(v071_pads),
            "V072": pads_to_list(v072_pads),
            "V073": pads_to_list(v073_pads),
        },
    }
    with open(PKG_JSON, "w") as f:
        json.dump(pkg, f, indent=2)
    print(f"Wrote {PKG_JSON} ({os.path.getsize(PKG_JSON)//1024} KB)")

    # Compile V069..V073 via apply_v070_exact.compile_ttm_block_v069_v073
    ttm_res = V70.compile_ttm_block_v069_v073(gen, snap_v068_exit, pkg=pkg)
    full_pads = base72_pads + v066_pads + v067_pads + v068_pads + ttm_res["pads"]
    print(f"Compiled full_pads: {len(full_pads)}f (base72={len(base72_pads)}f, V066..V073={len(full_pads)-len(base72_pads)}f, delta vs unified 98789f = {len(full_pads)-98789:+d}f!)")

    # Save M64 with exact JP 0x400 header from base72
    C.save_m64(OUT_M64, hdr_base72, full_pads)

    # INDEPENDENT CONTINUOUS FRAME-0 JP WASM VERIFICATION (ZERO RAM WRITES!)
    hdr_chk, chk_pads = C.load_m64(OUT_M64)
    assert len(hdr_chk) == 0x400, f"Bad header len: {len(hdr_chk)}"
    crc1 = struct.unpack_from("<I", hdr_chk, 0xE4)[0]
    cc = struct.unpack_from("<H", hdr_chk, 0xE8)[0]
    assert crc1 == 0x4EAA3D0E and cc == 0x004A, f"Bad JP header crc1={hex(crc1)} cc={hex(cc)}"
    assert len(chk_pads) == len(full_pads)
    assert pads_to_list(chk_pads[:89322]) == pads_to_list(base72_pads), "Prefix mismatch!"

    g_ver = gen.create_game()
    sj_ver = C.FastState(g_ver, C.JP)
    boundaries = [
        ("base72", 89322),
        ("V066_JRB_S6", 89322 + len(v066_pads)),
        ("V067_SA_S1", 89322 + len(v066_pads) + len(v067_pads)),
        ("V068_TTM_S1", 89322 + len(v066_pads) + len(v067_pads) + len(v068_pads)),
    ]
    cur = boundaries[-1][1]
    for vname, vvar, vlen in ttm_res["order"]:
        cur += vlen
        boundaries.append((f"{vname}({vvar})", cur))
    assert cur == len(chk_pads)

    b_map = {idx: name for name, idx in boundaries}
    splits = []
    prev_f = 0
    for fi, p in enumerate(chk_pads, 1):
        g_ver.step_game(p)
        if fi in b_map:
            cs = list(sj_ver.course_stars)
            rec = {
                "visit": b_map[fi],
                "end_frame": fi,
                "len": fi - prev_f,
                "level": sj_ver.level,
                "area": sj_ver.area,
                "action": hex(sj_ver.action),
                "in_save_menu": bool(sj_ver.in_save_menu()),
                "stars": sj_ver.stars,
                "jrb_mask": hex(cs[2]),
                "ttm_mask": hex(cs[11]),
                "sa_mask": hex(cs[23]),
                "rng": hex(sj_ver.rng),
                "gt": sj_ver.gt,
            }
            splits.append(rec)
            print(f"  [Frame-0] {rec['visit']:16s} @ {fi:6d}f ({rec['len']:5d}f) L{rec['level']}A{rec['area']} act={rec['action']} save={rec['in_save_menu']} st={rec['stars']:2d} jrb={rec['jrb_mask']} ttm={rec['ttm_mask']} sa={rec['sa_mask']} rng={rec['rng']} gt={rec['gt']}")
            prev_f = fi

    # Verify final state assertions
    cs_final = list(sj_ver.course_stars)
    completed_10 = {
        "BoB": cs_final[0], "WF": cs_final[1], "JRB": cs_final[2], "CCM": cs_final[3],
        "BBH": cs_final[4], "HMC": cs_final[5], "LLL": cs_final[6], "SSL": cs_final[7],
        "DDD": cs_final[8], "TTM": cs_final[11],
    }
    assert sj_ver.stars == 81, f"Expected 81 stars, got {sj_ver.stars}"
    assert all(v == 0x7F for v in completed_10.values()), f"Incomplete courses: {completed_10}"
    assert cs_final[23] == 0x01, f"Expected SA (idx 23)=0x01, got {hex(cs_final[23])} (all={ [hex(x) for x in cs_final] })"
    assert sj_ver.level == 6 and sj_ver.area == 2 and sj_ver.action == 0x1926 and not sj_ver.in_save_menu()

    sha = hashlib.sha256(open(OUT_M64, "rb").read()).hexdigest()
    report = {
        "movie_path": OUT_M64,
        "movie_sha256": sha,
        "package_path": PKG_JSON,
        "applier_path": os.path.join(OUT_DIR, "apply_v070_exact.py"),
        "header_verified": {"len": len(hdr_chk), "crc1": hex(crc1), "country_code": hex(cc)},
        "base72_prefix_verified": {"path": BASE72_M64, "frames": 89322, "exact_match": True},
        "total_frames": len(chk_pads),
        "v066_v073_frames": len(chk_pads) - 89322,
        "us_7310m_v066_v073_frames": 9091,
        "delta_vs_us_v066_v073": (len(chk_pads) - 89322) - 9091,
        "unified_81star_frames": 98789,
        "saved_vs_unified_81star": 98789 - len(chk_pads),
        "v070_frames": ttm_res["v070_len"],
        "v070_delta_vs_us_2794": ttm_res["v070_len"] - 2794,
        "v070_saved_vs_unified_3024": 3024 - ttm_res["v070_len"],
        "v070_saved_vs_fast_chain_2874": 2874 - ttm_res["v070_len"],
        "v069_frames": 1179,
        "v069_saved_vs_unified_1326": 1326 - 1179,
        "final_state": {
            "stars": sj_ver.stars,
            "level": sj_ver.level,
            "area": sj_ver.area,
            "action": hex(sj_ver.action),
            "in_save_menu": bool(sj_ver.in_save_menu()),
            "exit_rng": hex(sj_ver.rng),
            "exit_gt": sj_ver.gt,
            "completed_10_courses_all_7of7": {k: hex(v) for k, v in completed_10.items()},
            "sa_mask": hex(cs_final[23]),
            "course_stars_25": [hex(x) for x in cs_final],
        },
        "v070_meta": ttm_res["v070_meta"],
        "splits": splits,
    }
    with open(REPORT_JSON, "w") as f:
        json.dump(report, f, indent=2)
    print(f"FRAME-0 CONTINUOUS PROOF PASSED! {OUT_M64} = {len(chk_pads)}f (-{98789-len(chk_pads)}f vs unified 98789f!), V066..V073={len(chk_pads)-89322}f (+{(len(chk_pads)-89322)-9091}f vs US 9091f!), 81/81★, exit L6A2 act=0x1926 rng={hex(sj_ver.rng)} gt={sj_ver.gt} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
