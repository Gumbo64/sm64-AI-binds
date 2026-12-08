#!/usr/bin/env python3
"""Solve #15 V069 TTM:S2 (+189f -> NEGATIVE ~-50f! SAVING ~240f!) by steering Mario onto Ukiki's cage trigger at s=765..780 and re-locking to 7310M's death-exit!"""
import math
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

B_BTN = 0x4000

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

    # First inspect exact frames s=745..785 (u=783..823) around cage landing & Ukiki dialog 0x20001306!
    sess = jc.LockstepSession(ug, us_start, jg, us_pads, jp_gen=jp_gen)
    snap_755 = None
    us_snap_755 = None
    u_at_755 = None
    pads_755 = None
    for s in range(785):
        sess.step_once()
        if s == 755:
            snap_755 = jc.dump_mutable(jp_gen, jg)
            us_snap_755 = jc.dump_mutable(us_gen, ug)
            u_at_755 = sess.u_idx
            pads_755 = list(sess.jp_pads)
        if 755 <= s <= 782:
            d = sj.pos_dist(su) if sj.level == su.level else 9999.0
            print(f"  s={s:3d} u={sess.u_idx-us_start:3d} d={d:5.1f} jp_act={hex(sj.action)} us_act={hex(su.action)} jp_pos={tuple(round(v,1) for v in sj.pos)} us_pos={tuple(round(v,1) for v in su.pos)} pad={sess.jp_pads[-1]}")

    # Now sweep simple stick/B overrides on frames s=760..778 (only ~18 frames!) to trigger 0x20001306 at the cage
    # AND then resume LockstepSession all the way to death-exit in L6A2!
    print("\nSweeping local s=760..780 cage-landing brake/steer...")
    best = None
    for start_off in range(0, 18, 2):  # offset from s=755
        for dur in (2, 4, 6, 8, 12):
            for mode in ("neutral", "back", "left", "right", "drop_b", "back_b"):
                jc.restore_mutable(jp_gen, jg, snap_755); sj.refresh_base()
                jc.restore_mutable(us_gen, ug, us_snap_755); su.refresh_base()
                sess2 = jc.LockstepSession(ug, u_at_755, jg, us_pads, jp_gen=jp_gen)
                # Step start_off normal Lockstep frames
                for _ in range(start_off):
                    sess2.step_once()
                # Apply override for dur frames while stepping US alongside
                hit_dlg = False
                for k in range(dur):
                    if sess2.u_idx >= us_end: break
                    u_p = us_pads[sess2.u_idx]
                    if mode == "neutral": p = GamePad(0, 0, 0)
                    elif mode == "back": p = GamePad(0, -u_p.stick_x, -u_p.stick_y)
                    elif mode == "left": p = GamePad(0, -127, 0)
                    elif mode == "right": p = GamePad(0, 127, 0)
                    elif mode == "drop_b": p = GamePad(B_BTN if k == 0 else 0, 0, 0)
                    elif mode == "back_b": p = GamePad(B_BTN if k == 0 else 0, -u_p.stick_x, -u_p.stick_y)
                    sess2._step_jp(p)
                    sess2._step_us()
                    if sj.action == 0x20001306:
                        hit_dlg = True
                        break
                # Continue Lockstep to end of V069 (us_end = 87323)!
                exit_idx = None
                for _ in range(480):
                    if sj.action == 0x20001306:
                        hit_dlg = True
                    if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                        exit_idx = len(pads_755) + len(sess2.jp_pads)
                        break
                    if sess2.u_idx >= us_end:
                        if sj.stars >= 71:
                            # finish death exit
                            sess2._step_jp(GamePad(0, 0, 0))
                            continue
                        break
                    sess2.step_once()
                if sj.stars >= 71 and exit_idx is not None:
                    d_end = sj.pos_dist(su) if (sj.level == su.level and sj.area == su.area) else 99999.0
                    if best is None or exit_idx < best[0]:
                        best = (exit_idx, f"off={start_off}_dur={dur}_{mode}", pads_755 + list(sess2.jp_pads), hex(sj.action), d_end)
                        print(f"  *** [PASS V069!] {best[1]:22s} dur={exit_idx}f (delta={exit_idx-us_dur:+d}f, SAVED {old_dur-exit_idx}f!) act={best[3]} d_end={d_end:.2f} ***")
                elif hit_dlg and best is None:
                    print(f"  [dlg hit, no star yet] off={start_off} dur={dur} {mode}: end st={sj.stars} L{sj.level}A{sj.area} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")

    if best:
        exit_idx, desc, visit_pads, end_act, d_end = best
        full_pads = list(jp_prev) + visit_pads
        final_m64 = os.path.join(OUT_DIR, "v069_opt.m64")
        jc.save_m64(final_m64, hdr, full_pads)

        # Verify continuously from Frame 0!
        vhdr, vpads = jc.load_m64(final_m64)
        crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
        cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in vpads: g2.step_game(p)
        s2.refresh_base()
        ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
        ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
        new_dur = len(vpads) - len(jp_prev)
        print(f"\n[VERIFIED #15 V069] {final_m64} ({desc})")
        print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)}")
        print(f"  old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
        print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
        assert crc == 0x4EAA3D0E and cc == 0x004A
        assert s2.stars == 71 and s2.level == 6 and s2.area == 2 and "S2" in ttm_stars

if __name__ == "__main__":
    main()
