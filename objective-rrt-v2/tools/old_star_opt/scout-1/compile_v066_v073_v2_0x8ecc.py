#!/usr/bin/env python3
"""Compile & Independently Frame-0 Verify fast_v000_v073_81star_v2_0x8ecc_jp.m64!

Anchors directly on #385 fast_basement_jrb_onpace_v2.m64 (88,404f, -918f vs v1!).
Uses L6A1 JRB-aquarium idle dial (~72.5 RNG ticks/frame!) at V066 f=157 + aim entry
into JRB painting -> verbatim V066[252:] + V067 + V068 + V069(k69) + hub201(hk)
to hit EXACT L36A2 entry rng = 0x8ecc (IDX=39,518) with ZERO L6A2 dive-dial (or tiny
0..12f dust trim if needed) -> V070 S3->slot-60 clone (2,808..2,809f) -> V071 -> V072
-> V073 exiting at EXACT BIT-IDENTICAL 0x7703 (IDX = 63,680)!
"""
import hashlib, json, math, os, struct, sys, time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge"))
import jp_core as C
import apply_v070_exact as V70
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge")
BASE72_V2_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v2.m64")
OUT_M64 = os.path.join(OUT_DIR, "fast_v000_v073_81star_v2_0x8ecc_jp.m64")
REPORT_JSON = os.path.join(OUT_DIR, "v066_v073_bridge_v2_0x8ecc_report.json")


def rng_step(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)


IDX = {}
_v = 0
for _i in range(65114):
    IDX[_v] = _i
    _v = rng_step(_v)


def rdist(a, b):
    return (IDX[b] - IDX[a]) % 65114


def pads_to_list(pads):
    return [[int(p.button), int(p.stick_x), int(p.stick_y)] for p in pads]


def build_tiny_l6a2_trim(gen, snap69, h_base, rem_ticks):
    """If rem_ticks in (4, 8, ..., 160) is 0 mod 4, add a tiny B-dive/walk-dust trim
    in L6A2 at hub+107 to hit EXACT 0x8ecc!
    """
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    g.memory.write(g.store, snap69, 0)
    pre107 = list(h_base[:107])
    for p in pre107:
        g.step_game(p)
    snap107 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))

    best = None
    # Try 0, 1, or 2 short B-dives / walk-dust bursts then aim straight into TTM painting!
    for n_dives in (0, 1, 2):
        for dive_run_f in (2, 3, 4):
            for dive_slide_f in (4, 6, 8, 10, 12, 15, 18):
                g.memory.write(g.store, snap107, 0)
                dial = []
                for di in range(n_dives):
                    sy = 127 if (di % 2 == 0) else -127
                    for _ in range(dive_run_f):
                        if rdist(sj.rng, 0x8ECC) <= 20:
                            break
                        p = GamePad(0, 0, sy)
                        g.step_game(p); dial.append(p)
                    if rdist(sj.rng, 0x8ECC) > 20:
                        p = GamePad(0x4000, 0, sy)
                        g.step_game(p); dial.append(p)
                        for sf in range(dive_slide_f):
                            if rdist(sj.rng, 0x8ECC) <= 20:
                                break
                            btn = 0x8000 if (sf == dive_slide_f - 1) else 0
                            p = GamePad(btn, 0, 0)
                            g.step_game(p); dial.append(p)
                        for _ in range(16):
                            if sj.action in (0xC400201, 0x4000440, 0x4000443):
                                break
                            p = GamePad(0, 0, 0)
                            g.step_game(p); dial.append(p)

                rem = rdist(sj.rng, 0x8ECC)
                if rem > 64 or rem % 4 != 0:
                    continue

                entered = False
                for ef in range(140):
                    if sj.level == 36 and sj.area == 2:
                        entered = True
                        break
                    rem = rdist(sj.rng, 0x8ECC)
                    if rem > 60000:
                        break
                    dx = -675.0 - sj.pos[0]
                    dz = 4100.0 - sj.pos[2]
                    if rem > 0:
                        if sj.pos[2] > 3580 and rem >= 8:
                            sx, sy = V70._aim_stick(-dx, -dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                        else:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                    else:
                        if sj.pos[1] > 1205:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                        elif sj.pos[2] > 3580:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 50)
                            p = GamePad(0x8000, sx, sy)
                        else:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 50)
                            p = GamePad(0, sx, sy)
                    g.step_game(p); dial.append(p)

                if entered and sj.rng == 0x8ECC:
                    tot = len(pre107) + len(dial)
                    if best is None or tot < best[0]:
                        best = (tot, pre107 + dial, sj.gt)
    return best


def main():
    t0 = time.time()
    pkg = V70.load_package()
    hdr_b2, b2 = C.load_m64(BASE72_V2_M64)
    assert len(b2) == 88404

    v66 = V70._to_pads(pkg["visits"]["V066"])
    v67 = V70._to_pads(pkg["visits"]["V067"])
    v68 = V70._to_pads(pkg["visits"]["V068"])
    v69 = V70._to_pads(pkg["visits"]["V069"])
    v71 = V70._to_pads(pkg["visits"]["V071"])
    v72 = V70._to_pads(pkg["visits"]["V072"])
    v73 = V70._to_pads(pkg["visits"]["V073"])
    h_vars = [(k, V70._to_pads(v)) for k, v in pkg["hub201_variants"].items()]
    v69_vars = [V70.apply_hub_dust_count(v69, k) for k in range(9)]
    crs_2255 = V70._to_pads(pkg["crs_prefix_2255"])
    us_s4 = V70._to_pads(pkg["us_s4"])
    tail_pads = V70._to_pads(pkg["tail_pads"])

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in b2 + v66[:157]:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap_i66 = bytes(g.memory.read(g.store, 0, mem_len))
    v66_crs = v66[252:]

    def run_jrb_entry_after_wait(w):
        g.memory.write(g.store, snap_i66, 0)
        pads = [GamePad(0, 0, 0)] * w
        for p in pads:
            g.step_game(p)
        for _ in range(130):
            sx, sy = V70._aim_stick(4550.0 - sj.pos[0], -232.0 - sj.pos[2], sj.lakitu_yaw, 127)
            btn = 0x8000 if (sj.pos[0] > 4160 and sj.pos[1] < 310) else 0
            p = GamePad(btn, sx, sy)
            g.step_game(p); pads.append(p)
            if sj.level == 12 and sj.area == 2:
                return pads
        return None

    # Sweep w in 110..190 for exact 0x8ecc (rem == 0) OR tiny 0 mod 4 rem <= 120!
    exact_hits = []
    near_mod4 = []
    for w in range(110, 192):
        ep = run_jrb_entry_after_wait(w)
        if ep is None:
            continue
        for p in v66_crs + v67 + v68:
            g.step_game(p)
        if not (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 75
                and sj.course_stars[2] == 0x7F and sj.course_stars[23] == 1 and sj.course_stars[11] == 1):
            continue
        snap68_w = bytes(g.memory.read(g.store, 0, mem_len))
        # Quick check with v69_vars[0] + h_base
        for p in v69_vars[0] + h_vars[0][1]:
            g.step_game(p)
        d0 = rdist(sj.rng, 0x8ECC)
        if d0 <= 240 or d0 >= 64900:
            for k69 in range(9):
                g.memory.write(g.store, snap68_w, 0)
                for p in v69_vars[k69]:
                    g.step_game(p)
                if not (sj.level == 6 and sj.action == 0x1928):
                    continue
                snap69_w = bytes(g.memory.read(g.store, 0, mem_len))
                for hn, hp in h_vars:
                    g.memory.write(g.store, snap69_w, 0)
                    for p in hp:
                        g.step_game(p)
                    if (sj.level, sj.area) != (36, 2):
                        continue
                    dd = rdist(sj.rng, 0x8ECC)
                    if dd == 0:
                        ad = 0 if (sj.gt % 2 == 1) else 1
                        tot_extra = (len(ep) - 95) + ad
                        print(f"*** EXACT 0x8ecc (+0f L6A2!) w={w} k69={k69} {hn} ad={ad} extra={tot_extra:+d}f gt={sj.gt} ({time.time()-t0:.1f}s) ***")
                        exact_hits.append((tot_extra, w, ep, k69, hn, hp, snap69_w, ad))
                    elif dd <= 140 and (dd % 4 == 0):
                        est = (len(ep) - 95) + dd // 4
                        near_mod4.append((est, dd, w, ep, k69, snap69_w))
            if exact_hits:
                # Keep checking a few more w in case an even smaller w hits!
                if w > exact_hits[0][1] + 5:
                    break

    chosen = None
    if exact_hits:
        exact_hits.sort(key=lambda x: x[0])
        tot_extra, w, ep, k69, hn, hp, snap69_w, ad = exact_hits[0]
        chosen = ("EXACT_ZERO_L6A2", w, ep, k69, hn, hp, snap69_w)
    else:
        assert near_mod4, "No exact or near mod-4 0x8ecc candidates found!"
        near_mod4.sort(key=lambda x: x[0])
        print(f"No 0-trim hit; building tiny L6A2 trim for top near_mod4 candidates (best est={near_mod4[0][0]}f, rem={near_mod4[0][1]}t)...")
        best_trim = None
        seen_wk = set()
        for est, dd, w, ep, k69, snap69_w in near_mod4[:15]:
            if (w, k69) in seen_wk:
                continue
            seen_wk.add((w, k69))
            tr = build_tiny_l6a2_trim(gen, snap69_w, h_vars[0][1], dd)
            if tr is not None:
                hub_len, hp, egt = tr
                ad = 0 if (egt % 2 == 1) else 1
                tot_extra = (len(ep) - 95) + (hub_len - 201) + ad
                print(f"  Trim HIT! w={w} k69={k69} rem={dd}t hub={hub_len}f ad={ad} tot_extra={tot_extra:+d}f")
                if best_trim is None or tot_extra < best_trim[0]:
                    best_trim = (tot_extra, w, ep, k69, f"trim_{hub_len}f", hp, snap69_w)
        assert best_trim is not None, "All tiny trims failed!"
        _, w, ep, k69, hn, hp, snap69_w = best_trim
        chosen = ("TINY_L6A2_TRIM", w, ep, k69, hn, hp, snap69_w)

    mode_tag, w, ep, k69, hn, hp, snap69_w = chosen
    v66_new = v66[:157] + ep + v66_crs
    v69_use = v69_vars[k69]

    # Build V070(0x8ecc) with auto act_delay
    g.memory.write(g.store, snap69_w, 0)
    for p in hp:
        g.step_game(p)
    assert (sj.level, sj.area) == (36, 2) and sj.rng == 0x8ECC
    entry_gt = sj.gt
    act_delay = 0 if (entry_gt % 2 == 1) else 1
    snap_entry = bytes(g.memory.read(g.store, 0, mem_len))
    res = V70._find_s4_for_entry(gen, g, sj, snap_entry, crs_2255, us_s4, tail_pads, act_delay=act_delay)
    assert res is not None, "0x8ecc S3==60 clone failed!"
    mname, s4_pads, crs_len, einfo = res
    crs_use = V70.delay_crs_act_select(crs_2255, act_delay)
    v70_pads = hp + crs_use + s4_pads + tail_pads[: crs_len - len(crs_use) - 4]

    # Test 10/10 #211 GT invariance of V070(0x8ecc)
    gt_ok = 0
    for gd in [0, 1, 2, 3, 5, 7, 11, 13, 17, 19]:
        g.memory.write(g.store, snap_entry, 0)
        C.write_bytes(g, C.JP["gGlobalTimer"], struct.pack("<I", entry_gt + gd))
        ad_t = 0 if (sj.gt % 2 == 1) else 1
        c_t = V70.delay_crs_act_select(crs_2255, ad_t)
        for p in c_t + s4_pads + tail_pads[: crs_len - len(crs_use) - 4]:
            g.step_game(p)
        if sj.level == 6 and sj.action == 0x1926 and not sj.in_save_menu() and (sj.course_stars[11] & 0x44) == 0x44:
            gt_ok += 1
    assert gt_ok == 10

    full_pads = b2 + v66_new + v67 + v68 + v69_use + v70_pads + v71 + v72 + v73
    C.save_m64(OUT_M64, hdr_b2, full_pads)

    # INDEPENDENT CONTINUOUS FRAME-0 JP WASM PROOF (ZERO RAM WRITES!)
    hdr_chk, chk_pads = C.load_m64(OUT_M64)
    assert len(hdr_chk) == 0x400
    crc1 = struct.unpack_from("<I", hdr_chk, 0xE4)[0]
    cc = struct.unpack_from("<H", hdr_chk, 0xE8)[0]
    assert crc1 == 0x4EAA3D0E and cc == 0x004A
    assert pads_to_list(chk_pads[:88404]) == pads_to_list(b2)

    g_ver = gen.create_game()
    sj_ver = C.FastState(g_ver, C.JP)
    segments = [
        ("base72_v2", len(b2)),
        (f"V066_JRB_w{w}", len(v66_new)),
        ("V067_SA_S1", len(v67)),
        ("V068_TTM_S1", len(v68)),
        (f"V069_DE_k{k69}", len(v69_use)),
        (f"V070_0x8ecc_{hn}", len(v70_pads)),
        ("V071_TTM_S4", len(v71)),
        ("V072_TTM_S5", len(v72)),
        ("V073_TTM_S6", len(v73)),
    ]
    b_map = {}
    acc = 0
    for nm, ln in segments:
        acc += ln
        b_map[acc] = nm
    assert acc == len(chk_pads)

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
                "rng_idx": IDX[sj_ver.rng],
                "gt": sj_ver.gt,
            }
            splits.append(rec)
            print(f"  [Frame-0] {rec['visit']:18s} @ {fi:6d}f ({rec['len']:5d}f) L{rec['level']}A{rec['area']} act={rec['action']} save={rec['in_save_menu']} st={rec['stars']:2d} ttm={rec['ttm_mask']} rng={rec['rng']}(IDX={rec['rng_idx']}) gt={rec['gt']}")
            prev_f = fi

    cs_final = list(sj_ver.course_stars)
    completed_10 = {
        "BoB": cs_final[0], "WF": cs_final[1], "JRB": cs_final[2], "CCM": cs_final[3],
        "BBH": cs_final[4], "HMC": cs_final[5], "LLL": cs_final[6], "SSL": cs_final[7],
        "DDD": cs_final[8], "TTM": cs_final[11],
    }
    assert sj_ver.stars == 81
    assert all(v == 0x7F for v in completed_10.values())
    assert cs_final[23] == 0x01
    assert sj_ver.level == 6 and sj_ver.area == 2 and sj_ver.action == 0x1926 and not sj_ver.in_save_menu()
    assert sj_ver.rng == 0x7703, f"Expected exact 0x7703 exit, got {hex(sj_ver.rng)} (IDX={IDX[sj_ver.rng]})!"

    sha = hashlib.sha256(open(OUT_M64, "rb").read()).hexdigest()
    report = {
        "movie_path": OUT_M64,
        "movie_sha256": sha,
        "header_verified": {"len": len(hdr_chk), "crc1": hex(crc1), "country_code": hex(cc)},
        "base72_v2_prefix_verified": {"path": BASE72_V2_M64, "frames": 88404, "exact_match": True},
        "dial_mode": mode_tag,
        "v066_idle_wait_f": w,
        "v069_k69": k69,
        "v070_hub_var": hn,
        "v070_hub_frames": len(hp),
        "v070_act_delay_f": act_delay,
        "v070_frames": len(v70_pads),
        "v070_mode": mname,
        "v070_gt_verified": f"{gt_ok}/10 ALL-GT (auto act_delay)",
        "total_frames": len(chk_pads),
        "v066_v073_frames": len(chk_pads) - 88404,
        "saved_vs_v1_0x8ecc_98515f": 98515 - len(chk_pads),
        "saved_vs_v1_0xca25_98425f": 98425 - len(chk_pads),
        "saved_vs_unified_98789f": 98789 - len(chk_pads),
        "final_state": {
            "stars": sj_ver.stars,
            "level": sj_ver.level,
            "area": sj_ver.area,
            "action": hex(sj_ver.action),
            "in_save_menu": bool(sj_ver.in_save_menu()),
            "exit_rng": hex(sj_ver.rng),
            "exit_rng_idx": IDX[sj_ver.rng],
            "exit_gt": sj_ver.gt,
            "completed_10_courses_all_7of7": {k: hex(v) for k, v in completed_10.items()},
            "sa_mask": hex(cs_final[23]),
        },
        "splits": splits,
    }
    with open(REPORT_JSON, "w") as f:
        json.dump(report, f, indent=2)
    print(f"FRAME-0 CONTINUOUS PROOF PASSED! {OUT_M64} = {len(chk_pads)}f (-{98515-len(chk_pads)}f vs #382 98515f, -{98789-len(chk_pads)}f vs unified 98789f!), 81/81★, EXACT exit L6A2 act=0x1926 rng={hex(sj_ver.rng)} (IDX={IDX[sj_ver.rng]}) gt={sj_ver.gt} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
