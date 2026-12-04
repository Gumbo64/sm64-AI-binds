#!/usr/bin/env python3
"""TWO-STAGE DECOUPLED V014 SOLVER (+354f -> ~+15f, saving ~339f!!):
Stage 1 (ALREADY LOCKED!): 0x818b (+4f) + (f=19864..19869, dsx=-80) -> hits rel=1385 (j=19885)
  with 93 COINS ALREADY IN POCKET and d=0.00u!!
Stage 2 (THIS SCRIPT):
  1. Check oracle RNG at rel=1385 (j=19885): what fraction of RNG seeds catch Blue Coin #2 -> 100c + PASS!
  2. Sweep real 1..4f stick/cam/btn perturbations in f=19885..19925 to catch Blue Coin #2 (95->100c!)
     and finish V014 verbatim at visit_delta ~+15..+25f!!
"""
import json, math, os, random, shutil, struct, sys, time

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

    g_j = jp_gen.create_game(); sj = jc.FastState(g_j, jc.JP)
    for p in pre13: g_j.step_game(p)
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags
    for p in pads_818b[PRE_LEN:19860]: g_j.step_game(p)

    # Replay Stage 1 (19864..19869 dsx=-80) to rel=1385 (j=19885, 93c, d=0.00u!)
    s1 = jc.LockstepSession(g_u, US_START + 1360, g_j, us_pads, jp_pads_out=list(pads_818b[:19860]), prev_jp_btn=pads_818b[19859].button, jp_gen=jp_gen)
    while s1.u_idx < US_START + 1385:
        cur_j = len(s1.jp_pads)
        if 19864 <= cur_j < 19870:
            up = us_pads[s1.u_idx]
            g_u.step_game(up); s1.u_idx += 1
            s1._step_jp(GamePad(up.button, max(-127, min(127, up.stick_x - 80)), up.stick_y))
        else:
            s1.step_once()
    u_snap = jc.dump_mutable(us_gen, g_u)
    j_snap = jc.dump_mutable(jp_gen, g_j)
    j_pads_1385 = list(s1.jp_pads)
    pb_1385 = s1.prev_jp_btn
    print(f"LOCKED STAGE 1 @rel=1385 (j={len(j_pads_1385)}): c={sj.coins} rc={sj.red_coins} d={su.pos_dist(sj):.2f} u_rng=0x{su.rng:04x} j_rng=0x{sj.rng:04x}", flush=True)

    # 1. Quick oracle test at rel=1385 (test us_rng + 30 random seeds!)
    def test_oracle(seed_val):
        jc.restore_mutable(us_gen, g_u, u_snap); su.refresh_base()
        jc.restore_mutable(jp_gen, g_j, j_snap); sj.refresh_base()
        jc.write_bytes(g_j, jc.JP["gRandomSeed16"], struct.pack("<H", seed_val))
        s2 = jc.LockstepSession(g_u, US_START + 1385, g_j, us_pads, jp_pads_out=[], prev_jp_btn=pb_1385, jp_gen=jp_gen)
        while s2.u_idx < US_END: s2.step_once()
        req_sb = jc.target_star_bits(us_cs0, su.course_stars)
        req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
        ok = jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1)
        if not ok:
            for _ in range(45):
                if jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1): ok = True; break
                s2._step_jp(jc.save_menu_mash_pad(sj, s2.prev_jp_btn))
        return ok, sj.coins, sj.stars, round(su.pos_dist(sj), 1)

    print("Oracle @1385 us_rng:", test_oracle(su.rng), flush=True)

    # 2. Check WHY rel=1417->1418 had d=21.2 in Stage 1 (was it RNG, or was it Piranha Plant #2?)
    #    AND test 1000 random small stick/btn/wait tweaks in rel=1385..1426 (taking ~10s!)
    #    Also try tweaking Stage 1 itself: ANY (f_n in 19860..19876, dur in 1..10, dsx, dsy) that hits c=93 at rel=1385!
    #    Wait: why did (19864, 6, -80, 0) lose Blue Coin #2 when 0x818b RAW caught Blue Coin #2?!
    #    Let us check ALL (f_n, dur, dsx, dsy) that hit c=93 at rel=1385 AND test if ANY of them keep Blue Coin #2!!
    jc.restore_mutable(us_gen, g_u, u_snap); su.refresh_base()
    # Re-snap at 1360!
    g_u2 = us_gen.create_game(); su2 = jc.FastState(g_u2, jc.US)
    for f in range(US_START + 1360): g_u2.step_game(us_pads[f])
    u_snap_1360 = jc.dump_mutable(us_gen, g_u2)
    g_j2 = jp_gen.create_game(); sj2 = jc.FastState(g_j2, jc.JP)
    for p in pads_818b[:19860]: g_j2.step_game(p)
    j_snap_1360 = jc.dump_mutable(jp_gen, g_j2)

    hits_93 = []
    best_win = None
    rng_py = random.Random(777)
    for trial in range(1500):
        # 1..2 small stick/btn tweaks in rel=1360..1426!
        f1 = rng_py.randint(1360, 1380)
        d1 = rng_py.randint(1, 8)
        sx1 = rng_py.randint(-120, 120)
        sy1 = rng_py.randint(-120, 120)
        use_2 = rng_py.random() < 0.7
        f2 = rng_py.randint(1385, 1423)
        d2 = rng_py.randint(1, 6)
        sx2 = rng_py.randint(-120, 120)
        sy2 = rng_py.randint(-120, 120)
        b2 = rng_py.choice([0, 0, 0, 0x0001, 0x0002, 0x0004, 0x0008, 0x4000, 0x8000])

        jc.restore_mutable(us_gen, g_u2, u_snap_1360); su2.refresh_base()
        jc.restore_mutable(jp_gen, g_j2, j_snap_1360); sj2.refresh_base()
        s2 = jc.LockstepSession(g_u2, US_START + 1360, g_j2, us_pads, jp_pads_out=list(pads_818b[:19860]), prev_jp_btn=pads_818b[19859].button, jp_gen=jp_gen)
        while s2.u_idx < US_END:
            rel = s2.u_idx - US_START
            if f1 <= rel < f1 + d1:
                up = us_pads[s2.u_idx]
                g_u2.step_game(up); s2.u_idx += 1
                s2._step_jp(GamePad(up.button, max(-127, min(127, up.stick_x + sx1)), max(-127, min(127, up.stick_y + sy1))))
            elif use_2 and f2 <= rel < f2 + d2:
                up = us_pads[s2.u_idx]
                g_u2.step_game(up); s2.u_idx += 1
                s2._step_jp(GamePad(up.button ^ b2, max(-127, min(127, up.stick_x + sx2)), max(-127, min(127, up.stick_y + sy2))))
            else:
                s2.step_once()
            rel_a = s2.u_idx - US_START
            if rel_a == 1384 and sj2.coins < 93:
                break
            if rel_a == 1384:
                hits_93.append((round(su2.pos_dist(sj2), 1), f1, d1, sx1, sy1))
            if rel_a == 1432 and (sj2.coins < 100 or sj2.red_coins < 8):
                break
        if s2.u_idx < US_END:
            continue
        req_sb = jc.target_star_bits(us_cs0, su2.course_stars)
        req_sf = jc.target_sf_bits(us_sf0, su2.save_flags)
        ok = jc.check_jp_only_passed(v14, sj2, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1)
        if not ok:
            for _ in range(45):
                if jc.check_jp_only_passed(v14, sj2, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1):
                    ok = True; break
                s2._step_jp(jc.save_menu_mash_pad(sj2, s2.prev_jp_btn))
        if ok:
            vd = (len(s2.jp_pads) - PRE_LEN) - US_VISIT_LEN
            print(f"  >>> BOOM!! V014 100/100 VERBATIM WIN!! trial={trial} total={len(s2.jp_pads)}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f end_d={su2.pos_dist(sj2):.2f} <<<", flush=True)
            best_win = list(s2.jp_pads)
            break

    print(f"Done 1500 trials in {time.time()-t0:.1f}s | hits_93={len(hits_93)} | win={best_win is not None}", flush=True)
    if best_win is not None:
        tmp = os.path.join(OUT_ROOT, "_tmp_v014_decoupled.m64")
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
