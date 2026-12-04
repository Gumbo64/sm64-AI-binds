#!/usr/bin/env python3
"""Solve #13 V014 WF:100c+S4 (+354f -> ~+60..+90f, saving ~265..295f!):
1. First trim & Frame-0 verify v014_speedup/best.m64 to exact 0x1926 exit (+30f guaranteed floor!).
2. From chain/v014.m64 f=19940 (93c, 7rc, standing on y=2560 platform at [1586, 2560, 139]!),
   run/jump/DIVE (NO long jump!) straight through RC#8 (1379, 2536, 1314) AND Piranha Plant (1277, 2600, 1350)
   to hit 100c + 8rc at f~19980..20010, then grab 100c star + drop straight to S4 Red Coin Star [4496, 353, 2470] -> L6A1!
"""
import copy, json, math, os, shutil, struct, subprocess, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 18496
US_VISIT_LEN = 1835
OLD_DELTA = 354


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def verify_and_save(cand_pads, hdr_jp, pre13, jp_gen, opt_path, tag=""):
    # Trim to exact first L6A1 17* cs_wf==0x4f non-save-menu frame (matching chain/ 0x1926 exit!)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    cut = None
    for f, p in enumerate(cand_pads):
        g.step_game(p)
        if f >= PRE_LEN + 500 and sj.stars == 17 and sj.course_stars[1] == 0x4F and sj.level == 6 and sj.area == 1 and not sj.in_save_menu():
            cut = f + 1
            break
    if cut is None:
        print(f"  [{tag}] did not reach 17* cs_wf=0x4f L6A1 (end L{sj.level}A{sj.area} st={sj.stars} cs_wf={hex(sj.course_stars[1])})")
        return None
    trimmed = cand_pads[:cut]
    tmp = os.path.join(OUT_ROOT, f"_tmp_v014_{tag}.m64")
    jc.save_m64(tmp, hdr_jp, trimmed)
    # Full Frame-0 verify
    h2, p2 = jc.load_m64(tmp)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    for p in p2: gv.step_game(p)
    pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
    vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
    ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1 and not sv.in_save_menu()
    info = {
        "tag": tag, "ok": ok, "total_frames": len(p2), "visit_frames": vf, "visit_delta": vd,
        "frames_saved": OLD_DELTA - vd, "stars": sv.stars, "cs_wf": hex(sv.course_stars[1]),
        "level": sv.level, "area": sv.area, "pos": [round(x, 1) for x in sv.pos],
        "act": hex(sv.action), "rng": hex(sv.rng), "crc": hex(crc), "country": hex(cty),
    }
    print("  VERIFY:", json.dumps(info), flush=True)
    if ok:
        keep = True
        if os.path.exists(opt_path):
            _, oldp = jc.load_m64(opt_path)
            if len(oldp) <= len(p2):
                keep = False
        if keep:
            shutil.copy2(tmp, opt_path)
            print(f"  >>> NEW BEST {opt_path}: {len(p2)}f (visit_delta={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)
    return info


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")
    if os.path.exists(opt_path):
        os.remove(opt_path)

    # 1. Trim & verify v014_speedup/best.m64 (+30f guaranteed baseline!)
    sp_m64 = os.path.join(OUT_ROOT, "v014_speedup/best.m64")
    if os.path.exists(sp_m64):
        _, sp_pads = jc.load_m64(sp_m64)
        verify_and_save(sp_pads, hdr_jp, pre13, jp_gen, opt_path, tag="speedup_trim")

    # 2. Check chain/v014.m64 f=19935..19955 -> jump/run/DIVE into (1379, 2536, 1314) RC#8 + (1277, 2600, 1350) Piranha Plant!
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(19940): g.step_game(v14_pads[f])
    snap_19940 = jc.dump_mutable(jp_gen, g)
    print(f"At 19940: c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)} yaw={sj.yaw} cam={sj.lakitu_yaw}", flush=True)

    # Search simple walk/jump/dive sequences from f=19940..19955 to reach 100c+8rc!
    # Notice at f=19940 Mario is at [1586, 2590, 107.9] heading +Z toward z=1350 (~1250u away, ~30-40f of walking/jumping/diving!).
    best_100c = None
    for f0 in (19940, 19945, 19950, 19955):
        jc.restore_mutable(jp_gen, g, snap_19940); sj.refresh_base()
        for f in range(19940, f0): g.step_game(v14_pads[f])
        s0 = jc.dump_mutable(jp_gen, g)
        # Try walking toward (1340, 1330) with jump + dive (B) at various timings!
        for j1 in (-1, 0, 5, 10, 15):
            for dive_k in range(18, 46, 3):
                for aim_x, aim_z in [(1330, 1330), (1277, 1350), (1380, 1315)]:
                    jc.restore_mutable(jp_gen, g, s0); sj.refresh_base()
                    seq = []
                    for k in range(60):
                        # First steer through RC#8 (1379, 1314), then Piranha Plant (1277, 1350)!
                        tx, tz = (1379.0, 1314.0) if sj.red_coins < 8 else (1277.0, 1350.0)
                        if k < 15:
                            tx, tz = aim_x, aim_z
                        sx, sy = world_to_stick(sj.lakitu_yaw, tx - sj.pos[0], tz - sj.pos[2])
                        btn = 0
                        if j1 >= 0 and j1 <= k < j1 + 3:
                            btn = 0x8000
                        elif dive_k <= k < dive_k + 3:
                            btn = 0x4000
                        p = GamePad(btn, sx, sy)
                        g.step_game(p); seq.append(p)
                        if sj.coins >= 100 and sj.red_coins == 8:
                            cf = f0 + k + 1
                            if best_100c is None or cf < best_100c[0]:
                                best_100c = (cf, f0, j1, dive_k, (aim_x, aim_z), [round(x, 1) for x in sj.pos], list(v14_pads[:f0]) + seq)
                            break
    if best_100c is not None:
        print(f"BOOM!! HIT 100c+8rc AT f={best_100c[0]} (vs old 20158 -> -{20158-best_100c[0]}f!!) info={best_100c[1:6]}", flush=True)
        # Step through Red Coin cutscene + 100c star pickup -> then guide Mario straight down to S4 Red Coin Star [4496, 353, 2470]!
        pads_100 = list(best_100c[6])
        jc.restore_mutable(jp_gen, g, snap_19940); sj.refresh_base()
        for p in pads_100[19940:]: g.step_game(p)
        print(f"  State at 100c+8rc ({len(pads_100)}f): L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)
        # Wait/mash through 100c star dance & cutscene, then drop to S4 [4496, 353, 2470]!
        for k in range(380):
            if sj.stars == 17 and sj.level == 6 and sj.area == 1 and not sj.in_save_menu():
                break
            if sj.in_save_menu() or sj.in_blocking_dialog():
                p = jc.save_menu_mash_pad(sj, pads_100[-1].button)
            elif sj.stars == 15:
                # Touch 100c star right above/around Mario (hold neutral or steer slightly toward spawn)
                p = GamePad(0, 0, 0)
            else:
                # 16* -> run/jump straight to S4 Red Coin Star at (4496, 353, 2470)!
                sx, sy = world_to_stick(sj.lakitu_yaw, 4496.0 - sj.pos[0], 2470.0 - sj.pos[2])
                btn = 0x8000 if (k % 18 == 0 and sj.vel[1] == 0.0) else 0
                p = GamePad(btn, sx, sy)
            g.step_game(p); pads_100.append(p)
        print(f"  After S4 drop ({len(pads_100)}f): L{sj.level}A{sj.area} st={sj.stars} cs_wf={hex(sj.course_stars[1])} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)
        verify_and_save(pads_100, hdr_jp, pre13, jp_gen, opt_path, tag="pplant_direct")
    else:
        print("No direct walk/jump/dive hit from 19940..19955; check why Piranha Plant wasn't killed!", flush=True)


if __name__ == "__main__":
    main()
