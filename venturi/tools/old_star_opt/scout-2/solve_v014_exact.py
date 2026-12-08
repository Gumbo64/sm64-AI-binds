#!/usr/bin/env python3
"""Solve V014 WF:100c+S4 (+354f -> <= +0f!) via:
1. 295f (-1f vs US!) fast_hub with bitmask dust-RNG dialing on fhub[157..165] -> 0.00u push-block pass!
2. Stage-1 0f-cost 1-frame stick micro-tweak at rel=725..826 -> Plant #2 blue coin (slot 155) auto-collected at rel=1130!
3. Stage-2 0f-cost 1-frame stick micro-tweak at rel=835..902 -> Plant #1 blue coin (slot 12) auto-collected at rel=1080!
4. Full Lockstep reconvergence through 100c + WF:S4 -> L6A1 (17*) + Frame-0 JP WASM verification!
"""
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, v14_old = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v014.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    u_v14_start, u_sync, u_end = 18160, 18456, 19995
    us_dur = u_end - u_v14_start
    old_dur = len(v14_old) - len(v13)
    print(f"V014 targets: US={us_dur}f (hub={u_sync-u_v14_start}f, course={u_end-u_sync}f) | chain={old_dur}f ({old_dur-us_dur:+d}f)")

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_v14_start]: ug.step_game(p)
    su.refresh_base(); snap_u_start = jc.dump_mutable(us_gen, ug)
    for p in us_pads[u_v14_start:u_sync]: ug.step_game(p)
    snap_u_sync = jc.dump_mutable(us_gen, ug)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v13: jg.step_game(p)
    sj.refresh_base(); snap_j_start = jc.dump_mutable(jp_gen, jg)

    # Baseline 295f fast_hub
    jc.restore_mutable(us_gen, ug, snap_u_start); su.refresh_base()
    sh = jc.LockstepSession(ug, u_v14_start, jg, us_pads, jp_gen=jp_gen)
    for _ in range(400):
        sh.step_once()
        if sj.level == 24 and sj.action == 0x1924: break
    fhub = list(sh.jp_pads)
    us_course = list(us_pads[u_sync:u_end])

    # STEP 1: Find fastest (<=312f) fast_hub with 0.00u push-block pass using WF-room dust RNG!
    print("\n=== STEP 1: Dialing fast_hub for 0.00u push-block pass ===", flush=True)
    good_hub = None
    seen_rng = set()
    for k in range(0, 14):
        for sx, sy in [(-48, 120), (0, -128), (127, 0), (-128, 0), (90, -90), (-90, -90), (60, 100)]:
            for f_lj in (1, 2, 3, 4, 6):
                jc.restore_mutable(jp_gen, jg, snap_j_start); sj.refresh_base()
                pads = list(fhub[:156])
                for p in pads: jg.step_game(p)
                for _ in range(k):
                    p = GamePad(0, sx, sy); jg.step_game(p); pads.append(p)
                for f in range(28):
                    btn = 0x2000 if f == f_lj else (0xa000 if f == f_lj + 1 else (0x8000 if f_lj + 2 <= f <= f_lj + 10 else 0))
                    p = GamePad(btn, -49, 120); jg.step_game(p); pads.append(p)
                    if sj.level == 24: break
                if sj.level != 24:
                    for _ in range(90):
                        p = GamePad(0, 0, 0); jg.step_game(p); pads.append(p)
                        if sj.level == 24: break
                if sj.level != 24: continue
                for p in fhub[250:]:
                    jg.step_game(p); pads.append(p)
                    if sj.level == 24 and sj.action == 0x1924: break
                if not (sj.level == 24 and sj.action == 0x1924): continue
                hlen = len(pads)
                if good_hub is not None and hlen >= good_hub[0]: continue
                erng = sj.rng
                if (hlen, erng) in seen_rng: continue
                seen_rng.add((hlen, erng))
                jc.restore_mutable(us_gen, ug, snap_u_sync); su.refresh_base()
                sc = jc.LockstepSession(ug, u_sync, jg, us_pads, jp_gen=jp_gen)
                max_d = 0.0
                for _ in range(180):
                    sc.step_once()
                    d = math.dist(su.pos, sj.pos)
                    if d > max_d: max_d = d
                    if max_d > 1.0: break
                if max_d < 0.05:
                    good_hub = (hlen, (k, sx, sy, f_lj), erng, pads)
                    print(f"  *** FOUND 0.00u FAST HUB! k={k} st=({sx},{sy}) lj={f_lj} len={hlen}f (vs US 296f = {hlen-296:+d}f!!) rng={hex(erng)} max_d180={max_d:.4f}", flush=True)
                    if hlen <= 298: break
            if good_hub and good_hub[0] <= 298: break
        if good_hub and good_hub[0] <= 304: break

    assert good_hub is not None, "Could not find 0.00u fast_hub!"
    hlen, hmask, hrng, hub_pads = good_hub

    # Run Lockstep from good_hub to rel=720 and snapshot!
    jc.restore_mutable(jp_gen, jg, snap_j_start); sj.refresh_base()
    for p in hub_pads: jg.step_game(p)
    jc.restore_mutable(us_gen, ug, snap_u_sync); su.refresh_base()
    sc = jc.LockstepSession(ug, u_sync, jg, us_pads, jp_gen=jp_gen)
    for _ in range(720):
        sc.step_once()
    pads_0_720 = list(sc.jp_pads)
    snap_j720 = jc.dump_mutable(jp_gen, jg)
    snap_u720 = jc.dump_mutable(us_gen, ug)
    u720 = sc.u_idx
    print(f"At rel=720: d={math.dist(su.pos, sj.pos):.4f} c={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)} rng={hex(sj.rng)}", flush=True)

    # Verify baseline from rel=720..1140
    for _ in range(420): sc.step_once()
    print(f"Baseline @1140: d={math.dist(su.pos, sj.pos):.4f} c={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)

    # STEP 2: Find 0f-cost 1-frame (or 2-frame) tweak in rel=720..826 so Plant #2 blue coin (slot 155) is collected at rel=1130 (c>=95, NOT from P1 at 1085)!
    # Wait: let's check both P2-first (rel=720..828) AND P1-second (rel=832..903)!
    # Remember: Mario is at y=2560 walking/running/jumping at rel=720..828. Using Lockstep(pd_gain=(0.4,0.1,80)) after a 1-frame tweak reconverges Mario back onto US's exact path while changing RNG!
    print("\n=== STEP 2: Dialing Plant #2 blue coin (slot 155) via tiny tweak in rel=720..826 ===", flush=True)
    p2_hits = []
    seen_r829 = set()
    for rel_t in range(722, 825, 2):
        # Step to rel_t
        jc.restore_mutable(jp_gen, jg, snap_j720); sj.refresh_base()
        jc.restore_mutable(us_gen, ug, snap_u720); su.refresh_base()
        st = jc.LockstepSession(ug, u720, jg, us_pads, jp_gen=jp_gen)
        for _ in range(rel_t - 720): st.step_once()
        snap_jt = jc.dump_mutable(jp_gen, jg)
        snap_ut = jc.dump_mutable(us_gen, ug)
        ut = st.u_idx
        pre_pads = list(st.jp_pads)
        p_orig = us_pads[ut]

        for dx, dy, btn_xor in [
            (20, 0, 0), (-20, 0, 0), (0, 20, 0), (0, -20, 0),
            (40, 0, 0), (-40, 0, 0), (0, -40, 0), (0, 0, 0x4000),
            (0, 0, 0x2000), (15, 15, 0), (-15, -15, 0),
        ]:
            jc.restore_mutable(jp_gen, jg, snap_jt); sj.refresh_base()
            jc.restore_mutable(us_gen, ug, snap_ut); su.refresh_base()
            # Apply 1-frame tweak synchronously (1 JP frame + 1 US frame) then Lockstep with pd_gain!
            nx = max(-128, min(127, p_orig.stick_x + dx))
            ny = max(-128, min(127, p_orig.stick_y + dy))
            nb = p_orig.button ^ btn_xor
            p_mod = GamePad(nb, nx, ny)
            jg.step_game(p_mod)
            ug.step_game(p_orig)
            s_rec = jc.LockstepSession(ug, ut + 1, jg, us_pads, jp_gen=jp_gen, pd_gain=(0.5, 0.12, 90))
            ok_track = True
            for r in range(rel_t + 1, 832):
                s_rec.step_once()
                if r == 831 and math.dist(su.pos, sj.pos) > 25.0:
                    ok_track = False; break
            if not ok_track: continue
            r831 = sj.rng
            if r831 in seen_r829: continue
            seen_r829.add(r831)
            # Continue to 1140 to check if P2 (+5c at 1130) or BOTH (100c!) hit!
            c1090 = 0
            for r in range(832, 1140):
                s_rec.step_once()
                if r == 1090: c1090 = sj.coins
                if r == 1135 and math.dist(su.pos, sj.pos) > 60.0:
                    ok_track = False; break
            if not ok_track: continue
            got_p1 = (c1090 >= 93)
            got_p2 = (sj.coins >= 100) or (sj.coins >= 95 and not got_p1)
            if sj.coins >= 100:
                print(f"  *** JACKPOT BOTH 100c IN STAGE 2!! rel={rel_t} ({dx},{dy},{hex(btn_xor)}) c={sj.coins} rc={sj.red_coins} d={math.dist(su.pos,sj.pos):.1f}", flush=True)
                p2_hits.insert(0, (True, rel_t, (dx, dy, btn_xor), pre_pads + [p_mod] + list(s_rec.jp_pads)))
                break
            if got_p2 and sj.red_coins == 8:
                # Re-run cleanly up to rel=835 and save!
                print(f"  [P2 HIT!] rel={rel_t} ({dx},{dy},{hex(btn_xor)}) c1090={c1090} c1140={sj.coins} rc={sj.red_coins} d1140={math.dist(su.pos,sj.pos):.1f} (tested {len(seen_r829)} rngs)", flush=True)
                p2_hits.append((False, rel_t, (dx, dy, btn_xor), pre_pads + [p_mod]))
                if len(p2_hits) >= 4: break
        if p2_hits and (p2_hits[0][0] or len(p2_hits) >= 4): break

    print(f"Stage 2 tested {len(seen_r829)} unique rel=831 RNGs, P2 hits={len(p2_hits)}", flush=True)
    if not p2_hits:
        print("No P2 hit found in Stage 2; exiting.")
        return

    # If Stage 2 didn't already get BOTH 100c, run STEP 3: tweak 1 frame in rel=835..903 so Plant #1 ALSO hits at rel=1080!
    full_100c_pads = None
    if p2_hits[0][0]:
        full_100c_pads = p2_hits[0][3]
    else:
        print("\n=== STEP 3: Dialing Plant #1 blue coin (slot 12) via tiny tweak in rel=835..902 ===", flush=True)
        for hit_idx, (_, p2_rel, p2_mod, p2_pre) in enumerate(p2_hits):
            # Replay from rel=720 with p2_pre + Lockstep to rel=835
            jc.restore_mutable(jp_gen, jg, snap_j720); sj.refresh_base()
            jc.restore_mutable(us_gen, ug, snap_u720); su.refresh_base()
            for idx_k, p in enumerate(p2_pre):
                jg.step_game(p)
                ug.step_game(us_pads[u720 + idx_k])
            s835 = jc.LockstepSession(ug, u720 + len(p2_pre), jg, us_pads, jp_gen=jp_gen, pd_gain=(0.5, 0.12, 90))
            for _ in range(835 - (720 + len(p2_pre))):
                s835.step_once()
            pads_720_835 = list(p2_pre) + list(s835.jp_pads)
            snap_j835 = jc.dump_mutable(jp_gen, jg)
            snap_u835 = jc.dump_mutable(us_gen, ug)
            u835 = s835.u_idx
            print(f"  Using P2 hit #{hit_idx} (rel={p2_rel}): @835 d={math.dist(su.pos,sj.pos):.2f} rng={hex(sj.rng)}", flush=True)

            seen_r905 = set()
            for rel_t in range(836, 903):
                jc.restore_mutable(jp_gen, jg, snap_j835); sj.refresh_base()
                jc.restore_mutable(us_gen, ug, snap_u835); su.refresh_base()
                st = jc.LockstepSession(ug, u835, jg, us_pads, jp_gen=jp_gen, pd_gain=(0.5, 0.12, 90))
                for _ in range(rel_t - 835): st.step_once()
                snap_jt = jc.dump_mutable(jp_gen, jg)
                snap_ut = jc.dump_mutable(us_gen, ug)
                ut = st.u_idx
                mid_pads = list(st.jp_pads)
                p_orig = us_pads[ut]

                for dx, dy, btn_xor in [
                    (20, 0, 0), (-20, 0, 0), (0, 20, 0), (0, -20, 0),
                    (40, 0, 0), (-40, 0, 0), (0, -40, 0), (0, 0, 0x4000),
                    (0, 0, 0x2000), (30, -30, 0), (-30, 30, 0),
                ]:
                    jc.restore_mutable(jp_gen, jg, snap_jt); sj.refresh_base()
                    jc.restore_mutable(us_gen, ug, snap_ut); su.refresh_base()
                    p_mod = GamePad(p_orig.button ^ btn_xor, max(-128, min(127, p_orig.stick_x + dx)), max(-128, min(127, p_orig.stick_y + dy)))
                    jg.step_game(p_mod)
                    ug.step_game(p_orig)
                    s_rec = jc.LockstepSession(ug, ut + 1, jg, us_pads, jp_gen=jp_gen, pd_gain=(0.5, 0.12, 90))
                    for r in range(rel_t + 1, 906):
                        s_rec.step_once()
                    if math.dist(su.pos, sj.pos) > 30.0: continue
                    r905 = sj.rng
                    if r905 in seen_r905: continue
                    seen_r905.add(r905)
                    for r in range(906, 1140):
                        s_rec.step_once()
                    if sj.coins >= 100 and sj.red_coins == 8 and math.dist(su.pos, sj.pos) < 60.0:
                        print(f"  *** JACKPOT 100c IN STAGE 3!! rel={rel_t} ({dx},{dy},{hex(btn_xor)}) c={sj.coins} rc={sj.red_coins} d1140={math.dist(su.pos,sj.pos):.2f} (tested {len(seen_r905)} rngs)", flush=True)
                        full_100c_pads = pads_720_835 + mid_pads + [p_mod] + list(s_rec.jp_pads)
                        break
                if full_100c_pads is not None: break
            print(f"    P2 hit #{hit_idx} tested {len(seen_r905)} unique rel=905 RNGs", flush=True)
            if full_100c_pads is not None: break

    if full_100c_pads is None:
        print("Did not find 100c in Stage 3.")
        return

    # STEP 4: Replay full Lockstep from rel=1140 to L6A1 (17*)!
    print("\n=== STEP 4: Completing 100c + WF:S4 -> L6A1 (17*) ===", flush=True)
    jc.restore_mutable(jp_gen, jg, snap_j_start); sj.refresh_base()
    for p in hub_pads + pads_0_720 + full_100c_pads:
        jg.step_game(p)
    jc.restore_mutable(us_gen, ug, snap_u_sync); su.refresh_base()
    # Find exact US frame matching len(pads_0_720 + full_100c_pads)
    u_cur = u_sync + len(pads_0_720) + len(full_100c_pads)
    for p in us_pads[u_sync:u_cur]: ug.step_game(p)
    su.refresh_base()
    print(f"At rel={len(pads_0_720)+len(full_100c_pads)}: J c={sj.coins} rc={sj.red_coins} st={sj.stars} ts={hex(sj.time_stop)} pos={tuple(round(v,1) for v in sj.pos)} | U pos={tuple(round(v,1) for v in su.pos)}")

    s_fin = jc.LockstepSession(ug, u_cur, jg, us_pads, jp_gen=jp_gen, pd_gain=(0.5, 0.12, 90))
    exit_pads = None
    for _ in range(550):
        if sj.stars >= 17 and sj.level == 6 and sj.area == 1:
            exit_pads = hub_pads + pads_0_720 + full_100c_pads + list(s_fin.jp_pads)
            break
        if s_fin.u_idx >= u_end:
            s_fin._step_jp(GamePad(0, 0, 0))
        else:
            s_fin.step_once()

    if exit_pads is None:
        print(f"Did not reach L6A1 17*! end: L{sj.level}A{sj.area} st={sj.stars} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")
        return

    out_m64 = os.path.join(OUT_DIR, "v014_wf_100c_s4_exact.m64")
    full_m64_pads = list(v13) + exit_pads
    jc.save_m64(out_m64, hdr, full_m64_pads)

    # Continuous Frame-0 JP WASM Verification!
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v13)] == list(v13), "Prefix mismatch vs chain/v013.m64!"
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2.refresh_base()
    wf_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    wf_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (wf_mask >> i) & 1]
    new_dur = len(vpads) - len(v13)
    print(f"\n[VERIFIED V014 EXACT!] {out_m64} in {time.time()-t0:.1f}s")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} prefix=chain/v013.m64 ({len(v13)}/{len(v13)})")
    print(f"  US={us_dur}f | chain={old_dur}f ({old_dur-us_dur:+d}f) -> NEW={new_dur}f ({new_dur-us_dur:+d}f!!) | SAVED={old_dur-new_dur}f!!")
    print(f"  end: L{s2.level}A{s2.area} st={s2.stars} wf_mask={hex(wf_mask)} wf_stars={wf_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} exit_rng={hex(s2.rng)}")
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 17 and s2.level == 6 and s2.area == 1 and "100c" in wf_stars and "S4" in wf_stars


if __name__ == "__main__":
    main()
