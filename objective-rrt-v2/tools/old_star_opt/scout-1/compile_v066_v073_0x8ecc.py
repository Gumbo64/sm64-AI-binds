#!/usr/bin/env python3
"""Compile & Independently Frame-0 Verify fast_v000_v073_81star_0x8ecc_jp.m64!

Uses 4 alternating B-dives (4.00 RNG ticks/frame!) in L6A2 TTM room after V069 (-3f DE)
to hit EXACT L36A2 entry rng = 0x8ecc (IDX=39,518) with ZERO RAM writes, then executes
V070 S3->slot-60 object clone (AIM127_0, crs=2,607f) -> V071 -> V072 -> V073,
exiting at L6A2 act=0x1926 rng=0x7703 (IDX=63,680) — dead-center of @scout-6's #381
Option A SUPER-JACKPOT window ([62,500..64,200], ~-1,000f live 120★ master save)!
"""
import hashlib, json, math, os, struct, sys, time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge"))
import jp_core as C
import apply_v070_exact as V70
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge")
BASE72_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace.m64")
OUT_M64 = os.path.join(OUT_DIR, "fast_v000_v073_81star_0x8ecc_jp.m64")
REPORT_JSON = os.path.join(OUT_DIR, "v066_v073_bridge_0x8ecc_report.json")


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


def build_l6a2_dive_dial_to_0x8ecc(gen, snap69, h_base):
    """Build shortest ZERO-RAM-WRITE L6A2 hub sequence from V069 exit (rng=0x4919)
    to L36A2 entry rng=0x8ecc using 4.00 t/f alternating B-dives + direct TTM painting entry!
    """
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    g.memory.write(g.store, snap69, 0)
    pre107 = list(h_base[:107])
    for p in pre107:
        g.step_game(p)
    snap107 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))

    best = None
    # Try 3 or 4 alternating dives (left/right along x: stick_y=+127 / -127, cam~16740)
    # Wait: after dive ends (act=0x4000440 or 0x800457 stops), stand up / immediately dive opposite!
    for n_dives in (4, 3):
        for dive_run_f in (3, 4, 5):
            for dive_slide_f in range(12, 22):
                g.memory.write(g.store, snap107, 0)
                dial = []
                for di in range(n_dives):
                    sy = 127 if (di % 2 == 0) else -127
                    # Run dive_run_f frames, then B dive!
                    for _ in range(dive_run_f):
                        p = GamePad(0, 0, sy)
                        g.step_game(p); dial.append(p)
                    p = GamePad(0x4000, 0, sy)
                    g.step_game(p); dial.append(p)
                    for sf in range(dive_slide_f):
                        rem = rdist(sj.rng, 0x8ECC)
                        if rem <= 24:
                            break
                        # Press A on last frame of slide to pop up fast, else neutral
                        btn = 0x8000 if (sf == dive_slide_f - 1) else 0
                        p = GamePad(btn, 0, 0)
                        g.step_game(p); dial.append(p)
                    # Wait until grounded/walkable (up to 14f)
                    for _ in range(16):
                        if sj.action in (0xC400201, 0x4000440, 0x4000443):
                            break
                        p = GamePad(0, 0, 0)
                        g.step_game(p); dial.append(p)
                    if rdist(sj.rng, 0x8ECC) <= 24:
                        break

                rem = rdist(sj.rng, 0x8ECC)
                if rem > 60 or rem % 4 != 0:
                    continue

                # Now steer straight into TTM painting (-675, 4100), burning exact rem ticks!
                # Once rem == 0, use mag=50 (no dust!) and jump at z > 3620 into painting!
                entered = False
                for ef in range(140):
                    if sj.level == 36 and sj.area == 2:
                        entered = True
                        break
                    rem = rdist(sj.rng, 0x8ECC)
                    if rem > 60000:
                        # Overshot!
                        break
                    dx = -675.0 - sj.pos[0]
                    dz = 4100.0 - sj.pos[2]
                    if rem > 0:
                        # Need more dust ticks! If already close to painting (z > 3580), brake/steer away slightly first
                        if sj.pos[2] > 3580 and rem >= 8:
                            sx, sy = V70._aim_stick(-dx, -dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                        else:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 127)
                            # If in ACT_WALKING at high speed (no dust), tap Z or B? Actually alternating stick works, or Z crouch-slide
                            p = GamePad(0, sx, sy)
                    else:
                        # Exact 0x8ecc! Zero-dust approach & jump into painting!
                        if sj.pos[1] > 1205:
                            # Airborne toward painting: full stick creates 0 dust in air!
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
                    tot_hub = len(pre107) + len(dial)
                    if best is None or tot_hub < best[0]:
                        best = (tot_hub, pre107 + dial, sj.gt, (n_dives, dive_run_f, dive_slide_f))
                        print(f"  L6A2 dial HIT 0x8ecc! hub={tot_hub}f (+{tot_hub-201}f vs hub201) params={best[3]} gt={sj.gt} (p={sj.gt%2})")

    assert best is not None, "Failed to build L6A2 dive-dial to 0x8ecc!"
    return best


def main():
    t0 = time.time()
    pkg = V70.load_package()
    hdr_base72, base72 = C.load_m64(BASE72_M64)

    v66 = V70._to_pads(pkg["visits"]["V066"])
    v67 = V70._to_pads(pkg["visits"]["V067"])
    v68 = V70._to_pads(pkg["visits"]["V068"])
    v69 = V70._to_pads(pkg["visits"]["V069"])
    v71 = V70._to_pads(pkg["visits"]["V071"])
    v72 = V70._to_pads(pkg["visits"]["V072"])
    v73 = V70._to_pads(pkg["visits"]["V073"])
    h_base = V70._to_pads(pkg["hub201_variants"]["h_base"])
    crs_2255 = V70._to_pads(pkg["crs_prefix_2255"])
    us_s4 = V70._to_pads(pkg["us_s4"])
    tail_pads = V70._to_pads(pkg["tail_pads"])

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in base72 + v66 + v67 + v68 + v69:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap69 = bytes(g.memory.read(g.store, 0, mem_len))
    print(f"V069 exit: L{sj.level}A{sj.area} act={hex(sj.action)} st={sj.stars} rng={hex(sj.rng)} gt={sj.gt} ({time.time()-t0:.1f}s)")

    hub_len, hub_pads, entry_gt, dial_params = build_l6a2_dive_dial_to_0x8ecc(gen, snap69, h_base)

    # Verify exact L36A2 entry and select act_delay for p=1 (0x8ecc requires gt % 2 == 1!)
    g.memory.write(g.store, snap69, 0)
    for p in hub_pads:
        g.step_game(p)
    assert (sj.level, sj.area) == (36, 2) and sj.rng == 0x8ECC
    act_delay = 0 if (sj.gt % 2 == 1) else 1
    snap_entry = bytes(g.memory.read(g.store, 0, mem_len))
    res = V70._find_s4_for_entry(gen, g, sj, snap_entry, crs_2255, us_s4, tail_pads, act_delay=act_delay)
    assert res is not None, f"0x8ecc S3==60 clone failed at entry_gt={sj.gt} act_delay={act_delay}!"
    mname, s4_pads, crs_len, einfo = res
    crs_use = V70.delay_crs_act_select(crs_2255, act_delay)
    v70_pads = hub_pads + crs_use + s4_pads + tail_pads[: crs_len - len(crs_use) - 4]
    print(f"V070(0x8ecc): hub={hub_len}f act_delay={act_delay} crs={crs_len}f total={len(v70_pads)}f mode={mname} exit={einfo}")

    # Test 10/10 #211 GT invariance of V070(0x8ecc) via auto act_delay in (0, 1)!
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
    print(f"V070(0x8ecc) #211 GT invariance (gd=0,1,2,3,5,7,11,13,17,19): {gt_ok}/10!")
    assert gt_ok == 10

    # Assemble full movie: base72 + V066 + V067 + V068 + V069 + V070(0x8ecc) + V071 + V072 + V073
    full_pads = base72 + v66 + v67 + v68 + v69 + v70_pads + v71 + v72 + v73
    C.save_m64(OUT_M64, hdr_base72, full_pads)

    # INDEPENDENT CONTINUOUS FRAME-0 JP WASM PROOF (ZERO RAM WRITES!)
    hdr_chk, chk_pads = C.load_m64(OUT_M64)
    assert len(hdr_chk) == 0x400
    crc1 = struct.unpack_from("<I", hdr_chk, 0xE4)[0]
    cc = struct.unpack_from("<H", hdr_chk, 0xE8)[0]
    assert crc1 == 0x4EAA3D0E and cc == 0x004A
    assert pads_to_list(chk_pads[:89322]) == pads_to_list(base72)

    g_ver = gen.create_game()
    sj_ver = C.FastState(g_ver, C.JP)
    segments = [
        ("base72", len(base72)),
        ("V066_JRB_S6", len(v66)),
        ("V067_SA_S1", len(v67)),
        ("V068_TTM_S1", len(v68)),
        ("V069_TTM_S2_DE", len(v69)),
        ("V070_0x8ecc", len(v70_pads)),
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
            print(f"  [Frame-0] {rec['visit']:16s} @ {fi:6d}f ({rec['len']:5d}f) L{rec['level']}A{rec['area']} act={rec['action']} save={rec['in_save_menu']} st={rec['stars']:2d} ttm={rec['ttm_mask']} rng={rec['rng']}(IDX={rec['rng_idx']}) gt={rec['gt']}")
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

    sha = hashlib.sha256(open(OUT_M64, "rb").read()).hexdigest()
    report = {
        "movie_path": OUT_M64,
        "movie_sha256": sha,
        "header_verified": {"len": len(hdr_chk), "crc1": hex(crc1), "country_code": hex(cc)},
        "base72_prefix_verified": {"path": BASE72_M64, "frames": 89322, "exact_match": True},
        "total_frames": len(chk_pads),
        "v066_v073_frames": len(chk_pads) - 89322,
        "delta_vs_0xca25_98425f": len(chk_pads) - 98425,
        "saved_vs_unified_98789f": 98789 - len(chk_pads),
        "v070_frames": len(v70_pads),
        "v070_hub_frames": hub_len,
        "v070_act_delay_f": act_delay,
        "v070_entry_rng": "0x8ecc",
        "v070_entry_idx": IDX[0x8ECC],
        "v070_mode": mname,
        "v070_gt_verified": f"{gt_ok}/10 ALL-GT (auto act_delay)",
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
    print(f"FRAME-0 CONTINUOUS PROOF PASSED! {OUT_M64} = {len(chk_pads)}f (delta vs 0xca25 = {len(chk_pads)-98425:+d}f, saved vs unified = -{98789-len(chk_pads)}f!), 81/81★, exit L6A2 act=0x1926 rng={hex(sj_ver.rng)} (IDX={IDX[sj_ver.rng]}) gt={sj_ver.gt} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
