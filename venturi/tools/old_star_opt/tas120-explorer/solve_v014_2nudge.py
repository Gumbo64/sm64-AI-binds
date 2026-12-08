#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+15f, saving ~339f!!):
On our +4f-cost 0x818b seed + (f=19864..19869, dsx=-80, dsy=0):
  - Mario hits rel=1380 with 93c and d=0.0u, and rel=1415 with 93c and d=0.0u!
  - At rel=1416..1426, Mario drifts by ONLY 21.2u (dx=+15, dz=-15) and finishes rel=1426 with 95c+8rc!
  - Test a tiny 2nd nudge over rel=1410..1425 (and also test other Stage-1 nudges that hit 93c at rel=1380!)
    to close that 21.2u gap, catch Blue Coin #2 (95->100c!), and complete V014 verbatim at +15f!!
"""
import json, math, os, shutil, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 18496
US_START = 18161
US_END = 19996
US_VISIT_LEN = 1835
OLD_DELTA = 354


def main():
    t0 = time.time()
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, pads_818b = jc.load_m64(os.path.join(OUT_ROOT, "_tmp_v014_818b_opt.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    g_u = us_gen.create_game(); su = jc.FastState(g_u, jc.US)
    for f in range(US_START): g_u.step_game(us_pads[f])
    us_cs0, us_sf0 = su.course_stars, su.save_flags
    for f in range(US_START, US_START + 1360): g_u.step_game(us_pads[f])
    u_snap_1360 = jc.dump_mutable(us_gen, g_u)

    g_j = jp_gen.create_game(); sj = jc.FastState(g_j, jc.JP)
    for p in pre13: g_j.step_game(p)
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags
    for p in pads_818b[PRE_LEN:19860]: g_j.step_game(p)
    j_snap_19860 = jc.dump_mutable(jp_gen, g_j)

    # First replay the winning (19864, 6, -80, 0) up to rel=1412 (j=19912, 93c, d=0.0u!)
    s1 = jc.LockstepSession(g_u, US_START + 1360, g_j, us_pads, jp_pads_out=list(pads_818b[:19860]), prev_jp_btn=pads_818b[19859].button, jp_gen=jp_gen)
    while s1.u_idx < US_START + 1410:
        cur_j = len(s1.jp_pads)
        if 19864 <= cur_j < 19870:
            up = us_pads[s1.u_idx]
            g_u.step_game(up); s1.u_idx += 1
            s1._step_jp(GamePad(up.button, max(-127, min(127, up.stick_x - 80)), up.stick_y))
        else:
            s1.step_once()
    u_snap_1410 = jc.dump_mutable(us_gen, g_u)
    j_snap_1410 = jc.dump_mutable(jp_gen, g_j)
    j_pads_1410 = list(s1.jp_pads)
    pb_1410 = s1.prev_jp_btn
    print(f"Snap @rel=1410 (j={len(j_pads_1410)}): d={su.pos_dist(sj):.2f} c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]}", flush=True)

    # First inspect rel=1414..1428 to see WHY d jumped 0.0 -> 21.2 at rel=1416..1420!
    s_dbg = jc.LockstepSession(g_u, US_START + 1410, g_j, us_pads, jp_pads_out=list(j_pads_1410), prev_jp_btn=pb_1410, jp_gen=jp_gen)
    while s_dbg.u_idx < US_START + 1428:
        s_dbg.step_once()
        rel = s_dbg.u_idx - US_START
        if 1414 <= rel <= 1427:
            print(f"  dbg rel={rel} d={su.pos_dist(sj):5.1f} uc={su.coins} jc={sj.coins} upos={[round(x,1) for x in su.pos]} jpos={[round(x,1) for x in sj.pos]} uact={hex(su.action)} jact={hex(sj.action)}")

    # Sweep 2nd nudge over rel=1410..1425 to catch Blue Coin #2 (95 -> 100c) and finish V014 verbatim!
    best_win = None
    best_100 = None
    for f2 in range(1411, 1424, 2):
        for dur2 in (2, 4, 6, 8):
            for dsx in (-100, -60, -30, 0, 30, 60, 100):
                for dsy in (-100, -60, -30, 0, 30, 60, 100):
                    if dsx == 0 and dsy == 0: continue
                    jc.restore_mutable(us_gen, g_u, u_snap_1410); su.refresh_base()
                    jc.restore_mutable(jp_gen, g_j, j_snap_1410); sj.refresh_base()
                    s2 = jc.LockstepSession(g_u, US_START + 1410, g_j, us_pads, jp_pads_out=list(j_pads_1410), prev_jp_btn=pb_1410, jp_gen=jp_gen)
                    while s2.u_idx < US_END:
                        rel = s2.u_idx - US_START
                        if f2 <= rel < f2 + dur2:
                            up = us_pads[s2.u_idx]
                            nx = max(-127, min(127, up.stick_x + dsx))
                            ny = max(-127, min(127, up.stick_y + dsy))
                            g_u.step_game(up); s2.u_idx += 1
                            s2._step_jp(GamePad(up.button, nx, ny))
                        else:
                            s2.step_once()
                        rel_after = s2.u_idx - US_START
                        if rel_after == 1432:
                            if sj.coins >= 100 and sj.red_coins == 8:
                                if best_100 is None or su.pos_dist(sj) < best_100[0]:
                                    best_100 = (round(su.pos_dist(sj), 1), f2, dur2, dsx, dsy, sj.coins)
                            else:
                                break
                    if s2.u_idx < US_END:
                        continue
                    req_sb = jc.target_star_bits(us_cs0, su.course_stars)
                    req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
                    ok = jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1)
                    if not ok:
                        for _ in range(45):
                            if jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1):
                                ok = True; break
                            s2._step_jp(jc.save_menu_mash_pad(sj, s2.prev_jp_btn))
                    if ok:
                        vd = (len(s2.jp_pads) - PRE_LEN) - US_VISIT_LEN
                        print(f"  >>> V014 VERBATIM WIN!! f2={f2} dur2={dur2} ({dsx},{dsy}) total={len(s2.jp_pads)}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f end_d={su.pos_dist(sj):.2f} <<<", flush=True)
                        best_win = list(s2.jp_pads)
                        break
                if best_win: break
            if best_win: break
        if best_win: break

    print(f"Done in {time.time()-t0:.1f}s | best_100={best_100}", flush=True)
    if best_win is not None:
        tmp = os.path.join(OUT_ROOT, "_tmp_v014_2nudge.m64")
        jc.save_m64(tmp, hdr_jp, best_win)
        h2, p2 = jc.load_m64(tmp)
        crc, cty = struct.unpack_from("<IH", h2, 0xE4)
        gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
        for p in p2: gv.step_game(p)
        pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
        vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
        ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1
        print(f"FRAME-0 VERIFY: ok={ok} pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} total={len(p2)}f vf={vf}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}", flush=True)
        if ok:
            shutil.copy2(tmp, opt_path)
            print(f">>> SAVED VERIFIED {opt_path}: {len(p2)}f (vd={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)


if __name__ == "__main__":
    main()
