#!/usr/bin/env python3
"""Optimize #15 V069 TTM:S2 (+189f -> ~-7f..+5f, saving ~190f!) continuously from tools/jp_port/chain/v068.m64."""
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, jp_v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_start, us_end = 86142, 87323
    us_dur = us_end - us_start
    old_dur = len(jp_v69) - len(jp_prev)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base(); jp_snap = jc.dump_mutable(jp_gen, jg)

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:us_start]: ug.step_game(p)
    su.refresh_base(); us_snap = jc.dump_mutable(us_gen, ug)

    # First try pure Lockstep from v068.m64 (hub + course) with pd_gain (kp, kd, cap) sweep!
    best = None
    for pd in (None, (0.05, 0.0, 30), (0.10, 0.0, 40), (0.15, 0.0, 50), (0.20, 0.05, 60), (0.30, 0.10, 80), (0.50, 0.15, 100), (0.80, 0.20, 127)):
        jc.restore_mutable(jp_gen, jg, jp_snap); sj.refresh_base()
        jc.restore_mutable(us_gen, ug, us_snap); su.refresh_base()
        sess = jc.LockstepSession(ug, us_start, jg, us_pads, jp_gen=jp_gen, pd_gain=pd)
        got_s2 = None
        exit_idx = None
        for step in range(us_dur + 150):
            if sess.u_idx >= us_end:
                break
            sess.step_once()
            if sj.stars >= 71 and got_s2 is None:
                got_s2 = len(sess.jp_pads)
            if sj.stars >= 71 and sj.level == 6 and sj.area == 2 and exit_idx is None:
                exit_idx = len(sess.jp_pads)
                break
        # If got S2 and still exiting (death-exit), step neutral/mash to L6A2!
        if sj.stars >= 71 and exit_idx is None:
            prev_b = sess.jp_pads[-1].button if sess.jp_pads else 0
            for _ in range(180):
                if sj.level == 6 and sj.area == 2:
                    exit_idx = len(sess.jp_pads)
                    break
                p = jc.save_menu_mash_pad(sj, prev_b) if sj.in_save_menu() else GamePad(0, 0, 0)
                sess._step_jp(p)
                prev_b = p.button
        d_end = sj.pos_dist(su) if (sj.level == su.level and sj.area == su.area) else 99999.0
        print(f"  [pd={str(pd):4s}] dur={exit_idx or len(sess.jp_pads)}f (delta={(exit_idx or len(sess.jp_pads))-us_dur:+d}f) st={sj.stars} got_s2={got_s2} L{sj.level}A{sj.area} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)} d_end={d_end:.1f}")
        if sj.stars == 71 and exit_idx is not None:
            if best is None or exit_idx < best[0]:
                best = (exit_idx, pd, list(sess.jp_pads[:exit_idx]), hex(sj.action), tuple(round(v,1) for v in sj.pos))

    if best is None:
        # Check exact divergence frame after Ukiki dialog to apply targeted 1f pre-dialog brake!
        jc.restore_mutable(jp_gen, jg, jp_snap); sj.refresh_base()
        jc.restore_mutable(us_gen, ug, us_snap); su.refresh_base()
        sess = jc.LockstepSession(ug, us_start, jg, us_pads, jp_gen=jp_gen, pd_gain=(0.20, 0.05, 60))
        for step in range(us_dur + 50):
            if sess.u_idx >= us_end: break
            sess.step_once()
            d = sj.pos_dist(su) if sj.level == su.level else 9999.0
            if sj.level == 36 and (step % 25 == 0 or (660 <= step <= 720 and step % 5 == 0) or (d > 5.0 and step % 15 == 0)):
                print(f"    trace s={step:4d} u={sess.u_idx-us_start:4d} st={sj.stars}/{su.stars} d={d:6.1f} jp_act={hex(sj.action)} us_act={hex(su.action)} jp_pos={tuple(round(v,1) for v in sj.pos)} us_pos={tuple(round(v,1) for v in su.pos)}")
        return

    exit_idx, pd, best_pads, end_act, end_pos = best
    full_pads = list(jp_prev) + best_pads
    final_m64 = os.path.join(OUT_DIR, "v069_opt.m64")
    jc.save_m64(final_m64, hdr, full_pads)

    # Continuous Frame-0 verification!
    vhdr, vpads = jc.load_m64(final_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2.refresh_base()
    ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    new_dur = len(vpads) - len(jp_prev)
    print(f"\n[VERIFIED #15 V069] {final_m64} (pd={pd})")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)}")
    print(f"  old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
    print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 71 and s2.level == 6 and s2.area == 2 and "S2" in ttm_stars

if __name__ == "__main__":
    main()
