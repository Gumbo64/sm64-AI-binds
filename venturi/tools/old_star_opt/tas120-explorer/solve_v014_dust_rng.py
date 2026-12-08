#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+15..+65f, saving ~290..340f!) via L6A1 centered dust-skid RNG dial!
Mines 400+ distinct WF Act Select gRandomSeed16 values (cost +1..+75f) by doing centered
left/right/back/crouch/dive-slide dust maneuvers around (256, -306, -4226) -> walking straight into
the WF painting at (256, -306, -4650), then tests every seed through verbatim 7310M LockstepSession!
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


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def enter_wf_painting(g_jp, sj, pads_out, max_f=110):
    """Walk/jump cleanly into the WF painting at (256, -306, -4560) and stop at WF Act Select."""
    for k in range(max_f):
        if sj.level == 24 and sj.act_select:
            return True
        if sj.level == 24:
            p = GamePad(0, 0, 0)
        elif sj.level == 6 and sj.action == 0x1300:
            p = GamePad(0, 0, 0)
        else:
            # First align x toward 256, then sprint into z=-4650!
            dx = 256.0 - sj.pos[0]
            if abs(dx) > 140.0 and sj.pos[2] < -4420.0:
                dz = -4350.0 - sj.pos[2]
            else:
                dz = -4680.0 - sj.pos[2]
            sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=127.0)
            btn = 0x8000 if (abs(dx) < 160.0 and sj.pos[2] < -4350.0 and sj.vel[1] == 0.0 and k % 10 < 2) else 0
            p = GamePad(btn, sx, sy)
        g_jp.step_game(p); pads_out.append(p)
    return False


def main():
    t0 = time.time()
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Replay US to u=18428 (WF Act Select!)
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(US_START): g_us.step_game(us_pads[f])
    us_cs0, us_sf0 = su.course_stars, su.save_flags
    u_as = US_START
    while not (su.level == 24 and su.act_select):
        g_us.step_game(us_pads[u_as]); u_as += 1
    u_snap_as = jc.dump_mutable(us_gen, g_us)

    # Replay JP to f=18652 (landing in L6A1 right in front of WF painting!)
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in pre13: g_jp.step_game(p)
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags
    for p in v14_pads[PRE_LEN:18652]: g_jp.step_game(p)
    j_snap_ctrl = jc.dump_mutable(jp_gen, g_jp)
    j_pads_ctrl = list(v14_pads[:18652])

    # Mine 450+ distinct RNG seeds via centered random dust maneuvers (staying near x=256, z=-4226)!
    rng_py = random.Random(1337)
    seen_rngs = {}  # rng -> (as_f, pads_as, snap_as)
    max_trials = 1400
    for trial in range(max_trials):
        jc.restore_mutable(jp_gen, g_jp, j_snap_ctrl); sj.refresh_base()
        pads = list(j_pads_ctrl)
        # 1..4 short segments of running/skidding/crouching/diving/jumping staying near the painting!
        n_segs = rng_py.randint(1, 5)
        for seg in range(n_segs):
            dur = rng_py.randint(2, 12)
            # Bias stick back toward x=256 if drifted
            dx_c = 256.0 - sj.pos[0]
            if abs(dx_c) > 220.0:
                sx, sy = world_to_stick(sj.lakitu_yaw, dx_c, -4226.0 - sj.pos[2], mag=127.0)
                btn = rng_py.choice([0, 0, 0x2000, 0x4000])
            else:
                sx = rng_py.choice([-127, -96, -64, 0, 64, 96, 127])
                sy = rng_py.choice([-127, -64, 0, 64, 127])
                btn = rng_py.choice([0, 0, 0, 0x2000, 0x4000, 0x8000])
            for k in range(dur):
                p = GamePad(btn if (btn != 0x8000 or k < 2) else 0, sx, sy)
                g_jp.step_game(p); pads.append(p)
        if not enter_wf_painting(g_jp, sj, pads, max_f=110):
            continue
        if not (sj.level == 24 and sj.act_select):
            continue
        as_f = len(pads)
        if as_f - 18763 > 120:
            continue
        r = sj.rng
        if r not in seen_rngs or as_f < seen_rngs[r][0]:
            seen_rngs[r] = (as_f, pads, jc.dump_mutable(jp_gen, g_jp))
        if len(seen_rngs) >= 450:
            break

    print(f"Mined {len(seen_rngs)} DISTINCT WF ActSelect RNG seeds from {trial+1} trials in {time.time()-t0:.1f}s!", flush=True)

    # Evaluate ALL distinct RNG seeds in ascending cost order!
    best_pass = None
    best_near = (0, 0, 9999, None, None)
    n_pass_438 = 0
    for r, (as_f, pads_as, snap_as) in sorted(seen_rngs.items(), key=lambda kv: kv[1][0]):
        cost_f = as_f - 18763
        if best_pass is not None and cost_f >= best_pass[1] - 5:
            break
        jc.restore_mutable(us_gen, g_us, u_snap_as); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, snap_as); sj.refresh_base()
        s2 = jc.LockstepSession(g_us, u_as, g_jp, us_pads, jp_pads_out=list(pads_as), prev_jp_btn=0, jp_gen=jp_gen)
        aborted = False
        while s2.u_idx < US_END:
            s2.step_once()
            rel = s2.u_idx - US_START
            if rel == 460 and su.pos_dist(sj) > 8.0:
                aborted = True; break
            if rel == 460:
                n_pass_438 += 1
            if rel == 1430:
                if su.pos_dist(sj) < 20.0 and (sj.coins, sj.red_coins, -cost_f) > (best_near[0], best_near[1], -best_near[2]):
                    best_near = (sj.coins, sj.red_coins, cost_f, hex(r), list(s2.jp_pads))
                if sj.coins >= 95:
                    print(f"  [NEAR] rng=0x{r:04x} cost={cost_f:+d}f -> rel=1430 c={sj.coins} rc={sj.red_coins} d={su.pos_dist(sj):.1f}", flush=True)
            if rel == 1500 and sj.coins < 100:
                aborted = True; break
        if aborted:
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
            vf = len(s2.jp_pads) - PRE_LEN
            vd = vf - US_VISIT_LEN
            print(f"  >>> VERBATIM V014 PASS!! rng=0x{r:04x} cost={cost_f:+d}f total={len(s2.jp_pads)}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f end_d={su.pos_dist(sj):.2f} <<<", flush=True)
            if best_pass is None or len(s2.jp_pads) < best_pass[0]:
                best_pass = (len(s2.jp_pads), vd, r, list(s2.jp_pads))

    print(f"Done in {time.time()-t0:.1f}s | passed rel=438: {n_pass_438}/{len(seen_rngs)} | best_near_at_1430={best_near[:4]}", flush=True)
    if best_pass is not None:
        tot, vd, r, fpads = best_pass
        tmp = os.path.join(OUT_ROOT, "_tmp_v014_rngwin.m64")
        jc.save_m64(tmp, hdr_jp, fpads)
        h2, p2 = jc.load_m64(tmp)
        crc, cty = struct.unpack_from("<IH", h2, 0xE4)
        gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
        for p in p2: gv.step_game(p)
        pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
        ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1
        print(f"FRAME-0 VERIFY: ok={ok} pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} total={len(p2)}f vf={len(p2)-PRE_LEN}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}", flush=True)
        if ok:
            shutil.copy2(tmp, opt_path)
            print(f">>> SAVED VERIFIED {opt_path}: {len(p2)}f (vd={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)


if __name__ == "__main__":
    main()
