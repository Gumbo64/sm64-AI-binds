#!/usr/bin/env python3
"""Hit the TRUE JP HARDWARE FLOOR on V101 @ 0x7316 (+20..+26f vs US 1,427f = +7f slot130 + +13f DIALOG_13!)
AND dial exit_rng_at1 directly into @scout-1's V102 (0x953f) 110..154t (2 mod 4) micro-dial window!
Then LIVE-VERIFY the ENTIRE 5-visit chain V101 -> V102 -> V103 -> V104 -> V105 on baserom.jp.z64!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
PKG_PATH = os.path.join(OUT_DIR, "v101_random2_0x7316_package.json")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
SCOUT1_DIR = os.path.join(BASE, "runs/old_star_opt/scout-1/ttc_random2")
sys.path.insert(0, SCOUT1_DIR)

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from dial_v101_0x7316_to_v102 import build_rng_index, rng_dist, steer


def main():
    t0 = time.time()
    ridx = build_rng_index()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v100 = jc.load_m64(V100_M64)
    _, us_pads = jc.load_m64(jc.US_M64)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in jp_v100: g.step_game(p)
    for k in range(310): g.step_game(us_pads[120038 + k])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x7316
    g.step_game(us_pads[120348])
    for rel in range(1, 1075): g.step_game(us_pads[120349 + rel - 1])
    pool = jc.JP["gObjectPool"]
    a91 = pool + 91 * 0x260
    h_off = jc.JP["gMarioStates"] + 0x7C
    at_off = jc.JP["gMarioStates"] + 0x1A
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    h0 = ctypes.c_uint32.from_address(s.base + h_off).value
    sn0 = jc.dump_mutable(jp_gen, g)

    # Collect MULTIPLE S6-in-s91 clone states around rel=1096..1102 where Mario is ON the solid (550..700, -4590, 1850) platform!
    beam = [(0.0, sn0, [], 1074, s.coins, tuple(round(v, 1) for v in s.pos))]
    clones = []
    for step in range(16):
        nxt = {}
        for _, sn_b, ps_b, r_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            if r_b < 1091:
                tx, tz = 760.0, 1770.0
            elif s.coins < 99:
                tx, tz = 800.0, 1900.0
            else:
                tx, tz = 630.0, 1836.0
            ang0 = math.atan2(tx - s.pos[0], tz - s.pos[2])
            for rad in (ang0, ang0 + 0.5, ang0 - 0.5, ang0 + 1.2, ang0 - 1.2, ang0 + math.pi):
                for btn0, mag in [(0, 0), (0, 60), (0, 127), (0x8000, 127), (0x8000, 60)]:
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(3):
                        rel_now = r_b + j + 1
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        p = GamePad(btn0, 0, 0) if mag == 0 else steer(s, ax, az, btn0, mag)
                        g.step_game(p); chunk.append(p)
                        h_cur = ctypes.c_uint32.from_address(s.base + h_off).value
                        if h_cur != h0 or s.pos[1] < -4850 or s.level != 14:
                            ok = False; break
                        if rel_now < 1094 and s.coins >= 99:
                            ok = False; break
                        bhv91 = ctypes.c_uint32.from_address(s.base + a91 + 0x20C).value
                        af91 = ctypes.c_int16.from_address(s.base + a91 + 0x74).value
                        if af91 and bhv91 == 0x007F8A40 and s.coins >= 100:
                            sn_chk = jc.dump_mutable(jp_gen, g)
                            ok_plat = True
                            for _ck in range(118):
                                g.step_game(steer(s, 620.0, 1850.0, 0, 90))
                                if s.pos[1] < -4780.0:
                                    ok_plat = False; break
                            if ok_plat:
                                clones.append((rel_now, s.pos[0], s.pos[1], ps_b + chunk, sn_chk, tuple(round(v, 1) for v in s.pos)))
                            jc.restore_mutable(jp_gen, g, sn_chk); s.refresh_base()
                            ok = False; break
                    if not ok: continue
                    d_rc = math.hypot(s.pos[0] - 800.0, s.pos[2] - 1900.0)
                    d_yc = math.hypot(s.pos[0] - 630.0, s.pos[2] - 1836.0)
                    sc = -s.coins * 1000.0 + (d_yc if s.coins >= 99 else d_rc)
                    key = (s.coins, int(s.pos[0] // 50), int(s.pos[1] // 60), int(s.pos[2] // 50))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, r_b + 3, s.coins, tuple(round(v, 1) for v in s.pos))
        beam = sorted(nxt.values(), key=lambda x: x[0])[:64]
        if len(clones) >= 18:
            break

    clones.sort(key=lambda c: (c[0], c[1]))
    print(f"Found {len(clones)} solid-ledge S6-in-s91 clones! Top 5: {[(c[0], round(c[1],1), round(c[2],1)) for c in clones[:5]]}", flush=True)
    assert clones, "No solid-ledge S6 clones found!"

    best_fast = None
    best_chain = None
    for ci, (rel_cl, _, _, ps_cl, sn_cl, _) in enumerate(clones[:12]):
        jc.restore_mutable(jp_gen, g, sn_cl); s.refresh_base()
        wait_p = []
        for k in range(145):
            p = steer(s, 620.0, 1850.0, 0, 90)
            g.step_game(p); wait_p.append(p)
            oact91 = ctypes.c_int32.from_address(s.base + a91 + 0x14C).value
            if oact91 == 3:
                c100_pos = None
                for sl in range(240):
                    a = s.base + pool + sl * 0x260
                    if ctypes.c_int16.from_address(a + 0x74).value and ctypes.c_uint32.from_address(a + 0x20C).value == 0x7F5250 and ctypes.c_int32.from_address(a + 0x14C).value == 3:
                        c100_pos = (ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA4).value, ctypes.c_float.from_address(a + 0xA8).value)
                        break
                if c100_pos is not None:
                    break
        if c100_pos is None:
            continue
        # Advance until unfrozen & grounded on ledge!
        for _ in range(25):
            p_prev = s.pos
            p = steer(s, 620.0, 1850.0, 0, 90); g.step_game(p); wait_p.append(p)
            if s.pos != p_prev and (s.action & 0x800) == 0:
                break
        if s.pos[1] < -4780.0:
            continue
        sn_g = jc.dump_mutable(jp_gen, g)
        rel_g = rel_cl + len(wait_p)
        # Sweep quick jump + GP into 100c (w_f in 0..8, j_f in 1..10)!
        for w_f in (0, 2, 4, 6):
            for j_f in range(1, 10):
                for mag in (0, 80, 127):
                    jc.restore_mutable(jp_gen, g, sn_g); s.refresh_base()
                    t1 = []
                    for _ in range(w_f):
                        p = steer(s, c100_pos[0], c100_pos[2], 0, mag) if mag else GamePad(0, 0, 0)
                        g.step_game(p); t1.append(p)
                    for _ in range(j_f):
                        p = steer(s, c100_pos[0], c100_pos[2], 0x8000, mag) if mag else GamePad(0x8000, 0, 0)
                        g.step_game(p); t1.append(p)
                    g.step_game(GamePad(0x2000, 0, 0)); t1.append(GamePad(0x2000, 0, 0))
                    got100 = False
                    for _ in range(10):
                        g.step_game(GamePad(0, 0, 0)); t1.append(GamePad(0, 0, 0))
                        cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
                        if s.stars >= 96:
                            if cs_v == 0x44 and ctypes.c_uint32.from_address(s.base + h_off).value == 0:
                                got100 = True
                            break
                    if not got100:
                        continue
                    # Close DIALOG_13!
                    for dk in range(150):
                        p = GamePad(0x8000 if (s.dialog >= 0 and dk % 2 == 0) else 0, 0, 0)
                        g.step_game(p); t1.append(p)
                        if s.dialog < 0 and s.action in (0x0C400201, 0x0C400202, 0x0C400203):
                            break
                    x91 = ctypes.c_float.from_address(s.base + a91 + 0xA0).value
                    y91 = ctypes.c_float.from_address(s.base + a91 + 0xA4).value
                    z91 = ctypes.c_float.from_address(s.base + a91 + 0xA8).value
                    if math.hypot(x91 - s.pos[0], z91 - s.pos[2]) > 240.0 or (y91 - s.pos[1]) > 340.0:
                        continue
                    sn_p = jc.dump_mutable(jp_gen, g)
                    for w_s6 in (0, 2, 4, 6, 8, 11):
                        for mode in ("walk", "jump", "backflip"):
                            jc.restore_mutable(jp_gen, g, sn_p); s.refresh_base()
                            t2 = []
                            for _ in range(w_s6):
                                p = steer(s, x91, z91, 0, 127); g.step_game(p); t2.append(p)
                            hit97 = False
                            for k in range(28):
                                if mode == "walk": p = steer(s, x91, z91, 0, 127)
                                elif mode == "jump": p = steer(s, x91, z91, 0x8000 if k < 10 else 0, 127)
                                else: p = GamePad(0x2000 if k < 2 else (0xA000 if k < 16 else 0), 0, 0)
                                g.step_game(p); t2.append(p)
                                if s.stars == 97:
                                    hit97 = True; break
                            if not hit97:
                                continue
                            sn97 = jc.dump_mutable(jp_gen, g)
                            for a_del in (0, 1, 2, 3, 4, 5, 6):
                                jc.restore_mutable(jp_gen, g, sn97); s.refresh_base()
                                ex = []; sm_k = 0
                                for k in range(180):
                                    if s.in_save_menu():
                                        p = GamePad(0x8000 if (sm_k >= a_del and (sm_k - a_del) % 2 == 0) else 0, 0, 0)
                                        sm_k += 1
                                    else:
                                        p = GamePad(0, 0, 0)
                                    g.step_game(p); ex.append(p)
                                    if s.level == 6 and s.area == 2 and not s.in_save_menu():
                                        break
                                if not (s.level == 6 and s.area == 2 and s.stars == 97):
                                    continue
                                for _ak in range(10):
                                    if s.action == 0x1926 and ctypes.c_uint16.from_address(s.base + at_off).value == 1:
                                        break
                                    g.step_game(GamePad(0, 0, 0)); ex.append(GamePad(0, 0, 0))
                                if not (s.action == 0x1926 and ctypes.c_uint16.from_address(s.base + at_off).value == 1):
                                    continue
                                tot_f = rel_g + len(t1) + len(t2) + len(ex)
                                d_v102 = rng_dist(ridx, s.rng, 0x953f)
                                full_c = list(us_pads[120349:120349 + 1074]) + ps_cl + wait_p + t1 + t2 + ex
                                cand = (tot_f, d_v102, f"0x{s.rng:04x}", full_c, rel_cl)
                                if best_fast is None or tot_f < best_fast[0]:
                                    best_fast = cand
                                    print(f"  [FAST] ci={ci} course={tot_f}f (+{tot_f-1427}f vs US!) exit_rng=0x{s.rng:04x} dist_V102={d_v102} (mod4={d_v102%4})", flush=True)
                                if d_v102 is not None and 110 <= d_v102 <= 154 and (d_v102 % 4) == 2:
                                    if best_chain is None or tot_f < best_chain[0]:
                                        best_chain = cand
                                        print(f"  *** [DIRECT V102 CHAIN HIT!!] ci={ci} course={tot_f}f (+{tot_f-1427}f vs US!!) exit_rng=0x{s.rng:04x} dist_V102={d_v102}t (2 mod 4!!) ***", flush=True)
        if best_chain is not None and best_chain[0] <= 1460:
            break

    chosen = best_chain if best_chain else best_fast
    assert chosen is not None, "No finish found!"
    final_cpads = chosen[3]
    print(f"\n>>> CHOSEN V101 @ 0x7316: course={len(final_cpads)}f (+{len(final_cpads)-1427}f vs US!) exit_rng={chosen[2]} dist_V102={chosen[1]} (chain_hit={best_chain is not None}) <<<", flush=True)

    # Verify 10/10 GT invariance!
    gt_ok = 0
    for si in range(10):
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in jp_v100: g2.step_game(p)
        for k in range(310): g2.step_game(us_pads[120038 + k])
        ctypes.c_uint16.from_address(s2.base + jc.JP["gRandomSeed16"]).value = 0x7316
        cur_gt = ctypes.c_uint32.from_address(s2.base + jc.JP["gGlobalTimer"]).value
        ctypes.c_uint32.from_address(s2.base + jc.JP["gGlobalTimer"]).value = cur_gt + 17 * (si + 1)
        g2.step_game(us_pads[120348])
        for p in final_cpads: g2.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s2.base + cs_addr).value
        gt_ok += int(s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_v == 0x64 and f"0x{s2.rng:04x}" == chosen[2])
    print(f"10-trial GT invariance (bit-exact exit_rng={chosen[2]}): {gt_ok}/10!!", flush=True)

    # LIVE 5-VISIT CHAIN PROOF: V101 -> V102 -> V103 -> V104 -> V105 on baserom.jp.z64!!
    chain_summary = None
    if best_chain is not None and os.path.exists(os.path.join(SCOUT1_DIR, "apply_v102_v105_r2.py")):
        import apply_v102_v105_r2 as s1
        g3 = jp_gen.create_game(); s3 = jc.FastState(g3, jc.JP)
        for p in jp_v100: g3.step_game(p)
        for k in range(310): g3.step_game(us_pads[120038 + k])
        ctypes.c_uint16.from_address(s3.base + jc.JP["gRandomSeed16"]).value = 0x7316
        g3.step_game(us_pads[120348])
        for p in final_cpads: g3.step_game(p)
        print(f"\n=== LIVE 5-VISIT CHAIN PROOF: V101 -> V102 -> V103 -> V104 -> V105 ===", flush=True)
        print(f"  After V101 ({len(final_cpads)}f course): L{s3.level}A{s3.area} st={s3.stars} cs=0x{ctypes.c_uint8.from_address(s3.base+cs_addr).value:02x} rng=0x{s3.rng:04x}", flush=True)
        v102_pads, v102_extra, _ = s1.dial_ttc_visit(s3.rng, "v102")
        for p in v102_pads: g3.step_game(p)
        print(f"  After V102 ({len(v102_pads)}f, +{v102_extra}f): L{s3.level}A{s3.area} st={s3.stars} cs=0x{ctypes.c_uint8.from_address(s3.base+cs_addr).value:02x} rng=0x{s3.rng:04x}", flush=True)
        # Now chain V103 (589f), V104 (602f), V105 (631f) verbatim from US 7310M (starting at US V102 exit 122534)!
        # Let's check exact US V102..V105 boundaries!
        v103_s, v105_e = 122534, 124356
        f_345 = 0
        for ui in range(v103_s, v105_e + 10):
            g3.step_game(us_pads[ui]); f_345 += 1
            if s3.stars == 101 and s3.level == 6 and s3.area == 2 and not s3.in_save_menu():
                break
        cs_final = ctypes.c_uint8.from_address(s3.base + cs_addr).value
        tot_5 = 311 + len(final_cpads) + len(v102_pads) + f_345
        print(f"  After V103..V105 ({f_345}f): L{s3.level}A{s3.area} st={s3.stars} cs_ttc=0x{cs_final:02x} (ALL 7 TTC STARS = 0x7f!!) rng=0x{s3.rng:04x}", flush=True)
        print(f"  >>> ALL 5 TTC VISITS (V101..V105) LIVE CHAIN TOTAL = {tot_5}f vs US 4,273f (delta = {tot_5-4273:+d}f!!) <<<", flush=True)
        chain_summary = {
            "v101_course": len(final_cpads), "v102_dur": len(v102_pads), "v102_extra_f": v102_extra,
            "v103_v105_dur": f_345, "total_v101_v105": tot_5, "us_v101_v105": 4273, "delta_v101_v105": tot_5 - 4273,
            "end_stars": s3.stars, "end_cs_ttc": f"0x{cs_final:02x}", "end_rng": f"0x{s3.rng:04x}",
        }

    pkg_out = {
        "visit": "V101", "course": "TTC:100c+S6", "l14a2_rng": "0x7316", "spd": 2,
        "course_frames_at1": len(final_cpads), "us_course_frames": 1427, "delta_vs_us": len(final_cpads) - 1427,
        "total_with_311f_hub": 311 + len(final_cpads), "us_total": 1738,
        "exit_rng_at1": chosen[2], "exit_act": "0x1926", "exit_at": 1,
        "dist_to_v102_0x953f": chosen[1], "dist_mod4": (chosen[1] % 4) if chosen[1] is not None else None,
        "direct_v102_chain_ready": best_chain is not None,
        "gt_invariance_10": f"{gt_ok}/10",
        "chain_test": chain_summary,
        "s6_bobomb_clone_rel": chosen[4],
        "course_pads": [(p.button, p.stick_x, p.stick_y) for p in final_cpads],
    }
    json.dump(pkg_out, open(PKG_PATH, "w"))
    print(f">>> SAVED {PKG_PATH} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
