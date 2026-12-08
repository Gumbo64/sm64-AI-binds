#!/usr/bin/env python3
"""Build & continuously verify optimized #9 V070 TTM:100c+S3 (+444f -> ~+30f!) from tools/jp_port/chain/v069.m64."""
import math
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

A_BTN, B_BTN = 0x8000, 0x4000
S3_POS = (-1600.0, -1650.0, -2500.0)

def verify_full_m64(jp_gen, path, expected_stars, expected_level=6, expected_area=2):
    hdr, pads = jc.load_m64(path)
    # Check JP header CRC & country code
    crc = int.from_bytes(hdr[0xE4:0xE8], "little")
    cc = int.from_bytes(hdr[0xE8:0xEA], "little")
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    sj.refresh_base()
    # Read TTM course stars byte (course 12 = index 11 in courseStars at +0x0C)
    ttm_mask = jc.read_u16(sj.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    ok = (sj.stars == expected_stars and sj.level == expected_level and sj.area == expected_area
          and "S3" in ttm_stars and "100c" in ttm_stars)
    print(f"[VERIFY] {path}: frames={len(pads)} crc={hex(crc)} cc={hex(cc)} L{sj.level}A{sj.area} stars={sj.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)} rng={hex(sj.rng)} OK={ok}")
    return ok, sj

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, jp_v70 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # Set up hub snap at v069 end
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base()
    hub_snap = jc.dump_mutable(jp_gen, jg)

    hub_pads = list(jp_v70[len(jp_prev):125399])  # 293f
    ctrl_rel = 155
    # Test w=1f wait at ctrl_rel (294f hub -> odd gt -> 100c at step 2210!)
    h_pads_raw = hub_pads[:ctrl_rel] + [GamePad(0, 0, 0)] + hub_pads[ctrl_rel:]
    used_h = []
    for p in h_pads_raw:
        jg.step_game(p)
        used_h.append(p)
        if sj.level == 36 and sj.area == 1:
            break
    print(f"Entered TTM A3: hub={len(used_h)}f act={sj.act} gt={sj.gt} rng={hex(sj.rng)}")

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:87566]: ug.step_game(p)
    su.refresh_base()

    sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
    # Run Lockstep until JP grabs 100c (stars == 72) AND finishes DIALOG_013 / star dance (controllable!)
    got_100c_rel = None
    ctrl_post_100c = None
    for step in range(2500):
        if sess.u_idx >= 90117: break
        # Once JP has stars == 72, step JP independently so we don't wait for US's longer DIALOG_013!
        if sj.stars >= 72:
            if got_100c_rel is None:
                got_100c_rel = len(sess.jp_pads)
                print(f"  JP got 100c (72*) at course_rel={got_100c_rel} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")
            # Mash dialog/star dance until controllable!
            if sj.in_blocking_dialog():
                p = jc.dialog_mash_pad(sj, sess.prev_jp_btn)
            elif sj.action in (0x0C400201, 0x04000440, 0x04000443) and (sj.time_stop & 0x42) == 0:
                ctrl_post_100c = len(sess.jp_pads)
                print(f"  JP controllable post-100c at course_rel={ctrl_post_100c} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")
                break
            else:
                p = GamePad(0, 0, 0)
            sess._step_jp(p)
        else:
            sess.step_once()

    snap_post100 = jc.dump_mutable(jp_gen, jg)
    prefix_course_pads = list(sess.jp_pads)

    # Check if Bob-omb star clone or S3 star is right there! Scan all star objects!
    stars_near = jc.scan_jp_objects(sj, star_or_key_only=True)
    print(f"  Stars present post-100c: {stars_near}")

    # Sweep stick directions (24 angles) + jump frame to grab S3 (-1600, -1650, -2500) fastest!
    best_tail = None
    for ang_i in range(24):
        ang = 2.0 * math.pi * ang_i / 24.0
        sx = int(round(127 * math.cos(ang)))
        sy = int(round(127 * math.sin(ang)))
        for j_start in (-1, 0, 2, 4, 6, 8, 10, 12):
            jc.restore_mutable(jp_gen, jg, snap_post100); sj.refresh_base()
            tail = []
            grabbed = False
            for t in range(40):
                btn = A_BTN if (j_start >= 0 and j_start <= t <= j_start + 5) else 0
                p = GamePad(btn, sx, sy)
                jg.step_game(p)
                tail.append(p)
                if sj.stars >= 73:
                    grabbed = True
                    break
            if grabbed:
                grab_t = len(tail)
                # Finish star dance & exit to L6 A2 (act 0x1926)!
                prev_b = tail[-1].button
                exited = False
                for _ in range(180):
                    if sj.level == 6 and sj.area == 2:
                        exited = True
                        break
                    if sj.in_save_menu():
                        p = jc.save_menu_mash_pad(sj, prev_b)
                    elif sj.in_blocking_dialog():
                        p = jc.dialog_mash_pad(sj, prev_b)
                    else:
                        p = GamePad(0, 0, 0)
                    jg.step_game(p)
                    tail.append(p)
                    prev_b = p.button
                if exited:
                    if best_tail is None or len(tail) < len(best_tail):
                        best_tail = tail
                        print(f"  [NEW BEST S3] ang_i={ang_i:2d} ({sx:4d},{sy:4d}) j={j_start:2d} grab=+{grab_t}f tail={len(tail)}f total_dur={len(used_h)+len(prefix_course_pads)+len(tail)}f (delta={len(used_h)+len(prefix_course_pads)+len(tail)-2794:+d}f)")

    if best_tail is None:
        print("ERROR: Did not grab S3 in 40f sweep!")
        sys.exit(1)

    full_pads = list(jp_prev) + used_h + prefix_course_pads + best_tail
    new_dur = len(full_pads) - len(jp_prev)
    us_dur = 90117 - 87323
    old_dur = len(jp_v70) - len(jp_prev)
    print(f"\n=== V070 RESULT: old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED {old_dur-new_dur}f! ===")

    out_m64 = os.path.join(OUT_DIR, "v070_opt.m64")
    jc.save_m64(out_m64, hdr, full_pads)
    ok, _ = verify_full_m64(jp_gen, out_m64, expected_stars=73, expected_level=6, expected_area=2)
    assert ok, "Full replay verification FAILED!"

if __name__ == "__main__":
    main()
