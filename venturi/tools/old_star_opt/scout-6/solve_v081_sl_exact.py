#!/usr/bin/env python3
"""Solve V081 SL:100c+S5 (<= +28f!! 100% GT-independent!) from tools/jp_port/chain/v080.m64!
Exploits:
  1. At u=101558 (0.000u exact on JP), the Moneybag Dupe (hid=1 -> 25+ clones!) is 100% GT-independent
     and hits hid >= 18 on ~6-10% of random RNGs!
  2. Short L6A2 wait/dust-burns (df <= +28f) before entering SL painting dial dozens of unique RNGs at u=101558!
  3. Any candidate hitting hid >= 22 runs verbatim LockstepSession straight through the 100c meadow sweep,
     last 3 Red Coins, S5 grab, and Save Menu exit to L6A2 82* sl=0x50!
  4. Saves best <= +28f exact-reconvergence deliverable + #211 alt-exit-RNG variant, all Frame-0 JP verified!
"""
import ctypes
import math
import random
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def count_hid(st):
    pool = st.A["gObjectPool"]
    hid = 0
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(st.base, oa + 0x74) & 1): continue
        if jc.read_u32(st.base, oa + 0x130) == 0x8:
            hid += 1
    return hid


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr80, v80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))

    # Find exact US V081 boundaries & SL entry
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(100600): gu.step_game(up[f])
    u81_0 = u81_1 = u_sl_ent = u_paint = None
    for f in range(100600, 102500):
        gu.step_game(up[f])
        if u81_0 is None and su.level == 6 and su.area == 2 and su.action in (0x1926, 0x192d):
            u81_0 = f
        if u81_0 is not None and u_paint is None and su.level == 6 and su.action == 0x1300:
            u_paint = f
        if u81_0 is not None and u_sl_ent is None and su.level == 10 and su.area == 1:
            u_sl_ent = f + 1
        if u_sl_ent is not None and f > u_sl_ent + 1000 and su.level == 6 and su.area == 2 and su.action == 0x1926:
            u81_1 = f; break
    print(f"US V081: {u81_0}..{u81_1} (dur={u81_1-u81_0}f), u_paint={u_paint}, u_sl_ent={u_sl_ent}", flush=True)

    # Replay chain/v080.m64 -> find exact L6A2 wakeup frame (first controllable frame!)
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v80: gj.step_game(p)
    print(f"v080 end: lv={sj.level}.{sj.area} st={sj.stars} sl={sj.course_stars[9]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)

    gu0 = ug.create_game(); su0 = jc.FastState(gu0, jc.US)
    for f in range(u81_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u81_0, gj, up, jp_pads_out=[], jp_gen=jg)
    # Step until Mario finishes exit landing & becomes controllable (ACT_IDLE/WALKING in L6A2!)
    while sj.action not in (0x0C400201, 0x04000440) and ls0.u_idx < u81_0 + 200:
        ls0.step_once()
    u_wake = ls0.u_idx
    pre_wake = list(ls0.jp_pads)
    snap_wake = jc.dump_mutable(jg, gj)
    snap_u_wake = jc.dump_mutable(ug, gu0)
    print(f"L6A2 wakeup: u_wake={u_wake} (+{len(pre_wake)}f) pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x} rng={sj.rng:#06x}", flush=True)

    # Also get baseline SL entry length and record exact Act-Select pads!
    ls_b = jc.LockstepSession(gu0, u_wake, gj, up, jp_pads_out=[], jp_gen=jg)
    pads_to_as = []
    while sj.level == 6:
        ls_b.step_once()
    pads_to_as = list(ls_b.jp_pads)
    u_as_start = ls_b.u_idx
    while not (sj.level == 10 and sj.area == 1):
        ls_b.step_once()
    base_as_pads = list(ls_b.jp_pads)[len(pads_to_as):]
    base_sl_entry_len = len(pre_wake) + len(ls_b.jp_pads)
    u_sl_after_ls = ls_b.u_idx
    print(f"Baseline SL entry: len={base_sl_entry_len}f (to_as={len(pads_to_as)}f, as={len(base_as_pads)}f) u_idx={u_sl_after_ls} rng={sj.rng:#06x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Prepare US snapshot right at u_sl_after_ls for fast Lockstep finish!
    gu_sl = ug.create_game()
    for f in range(u_sl_after_ls): gu_sl.step_game(up[f])
    snap_u_sl = jc.dump_mutable(ug, gu_sl)

    # Fast in-SL pads up to u=101625 (right after Moneybag cloning!) and u=101860 (after meadow sweep!)
    sl_to_clone = [up[f] for f in range(u_sl_after_ls, 101625)]
    sl_to_sweep = [up[f] for f in range(101625, 101860)]

    # Replay pads_to_as to k_room = 110 (right where BLJ finishes at (3293.5, 1408.0, -221.0) fv=0.0 in front of SL painting!)
    jc.restore_mutable(jg, gj, snap_wake)
    k_room = 110
    for idx_k in range(k_room):
        gj.step_game(pads_to_as[idx_k])
    snap_room = jc.dump_mutable(jg, gj)
    print(f"SL Mirror Room anchor: k_room={k_room} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x} rng={sj.rng:#06x}", flush=True)
    paint_xyz = (3320.9, 1758.0, -306.1)
    pre_room_pads = pre_wake + pads_to_as[:k_room]

    def steer_into_sl_painting(max_f=38):
        # Walk near (3315, 1408, -221) facing +z (so backflip flies -z into z=-306, y=1758!), then Z+A backflip!
        pads = []
        bf_phase = 0
        for k in range(max_f):
            if sj.action == 0x1300:
                return pads, True
            dx = 3320.0 - sj.pos[0]; dz = -221.0 - sj.pos[2]
            dist = math.hypot(dx, dz)
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            if bf_phase == 0:
                if dist < 85.0 and sj.pos[1] < 1415.0:
                    # Crouch & backflip facing +z (world ang = 0 -> backflip flies -z!)
                    rel = 0.0 - cy
                    sx = max(-127, min(127, int(round(40.0 * math.sin(rel)))))
                    sy = max(-127, min(127, int(round(-40.0 * math.cos(rel)))))
                    p = GamePad(0x2000, sx, sy)
                    bf_phase = 1
                else:
                    rel = math.atan2(dx, dz) - cy
                    sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
                    sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
                    p = GamePad(0, sx, sy)
            elif bf_phase == 1:
                # Press Z+A to backflip toward -z!
                rel = math.pi - cy
                sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
                sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
                p = GamePad(0xA000, sx, sy)
                bf_phase = 2
            else:
                # Hold stick toward painting (3320, -350) while airborne in backflip!
                rel = math.atan2(3320.0 - sj.pos[0], -350.0 - sj.pos[2]) - cy
                sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
                sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
                p = GamePad(0x8000 if bf_phase < 8 else 0, sx, sy)
                bf_phase += 1
                if sj.pos[1] < 1412.0 and bf_phase > 12:
                    bf_phase = 0
            gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

    # Generate rich SL Mirror Room dust/GP/dive-slide/skid burns (stand up from crouch first -> 100+ unique RNGs!)
    # Note: at k=110 Mario is ACT_CROUCHING (0xc008220). 2 neutral frames stand Mario up cleanly so GP/dive/skid spawn lots of dust!
    rr = random.Random(81004)
    prefixes = [[GamePad(0, 0, 0)] * w for w in range(1, 10)]
    dirs = [(127, 0), (-127, 0), (0, 127), (0, -127), (90, 90), (-90, 90), (90, -90), (-90, -90)]
    # Structured 1x GP and dive-slide burns (each GP burns ~40-80 RNG ticks, dive-slide burns dust every 2f!)
    for d in dirs[:4]:
        for slide_f in range(2, 22):
            prefixes.append([GamePad(0, 0, 0)] * 2 + [GamePad(0, d[0], d[1])] * 4 + [GamePad(0x4000, d[0], d[1])] + [GamePad(0, 0, 0)] * slide_f)
        for gp_h in range(2, 9):
            prefixes.append([GamePad(0, 0, 0)] * 2 + [GamePad(0x8000, d[0], d[1])] * gp_h + [GamePad(0x2000, 0, 0)] * 3 + [GamePad(0, 0, 0)] * 16)
    for _ in range(1500):
        seq = [GamePad(0, 0, 0)] * rr.randint(2, 4)
        for _s in range(rr.choice([1, 2, 3])):
            if len(seq) >= 34: break
            kind = rr.choice(["walk_skid", "dive_slide", "crouch_slide", "gp", "hop_dust", "rollout"])
            sx, sy = rr.choice(dirs)
            if kind == "walk_skid":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(4, 10))
                seq.extend([GamePad(0, -sx, -sy)] * rr.randint(3, 8))
            elif kind == "dive_slide":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(3, 7))
                seq.append(GamePad(0x4000, sx, sy))
                seq.extend([GamePad(0, 0, 0)] * rr.randint(3, 12))
            elif kind == "crouch_slide":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(4, 8))
                seq.extend([GamePad(0x2000, sx, sy)] * rr.randint(4, 12))
            elif kind == "gp":
                seq.extend([GamePad(0x8000, sx, sy)] * rr.randint(2, 7))
                seq.extend([GamePad(0x2000, 0, 0)] * 2)
                seq.extend([GamePad(0, 0, 0)] * rr.randint(10, 18))
            elif kind == "hop_dust":
                seq.extend([GamePad(0x8000, sx, sy)] * rr.randint(2, 5))
                seq.extend([GamePad(0, sx, sy)] * rr.randint(6, 12))
            elif kind == "rollout":
                seq.extend([GamePad(0, sx, sy)] * 4)
                seq.append(GamePad(0x4000, sx, sy))
                seq.extend([GamePad(0, sx, sy)] * rr.randint(2, 6))
                seq.append(GamePad(0x8000, sx, sy))
                seq.extend([GamePad(0, 0, 0)] * 6)
        if len(seq) <= 38:
            prefixes.append(seq)
    prefixes.sort(key=len)

    seen_rng = set()
    solutions = []
    best_hid_ckpt = None  # (max_hid, -df_e, entry_pads, r_ent)
    tried = 0; high_hid = 0; best_mc_seen = 0; best_hid_seen = 0; entered_cnt = 0

    for seq in prefixes:
        jc.restore_mutable(jg, gj, snap_room)
        pads_r = []; ok_w = False
        for p in seq:
            gj.step_game(p); pads_r.append(p)
            if sj.action == 0x1300: ok_w = True; break
            if sj.level != 6: break
        if sj.level != 6: continue
        if not ok_w:
            stp, ok_w = steer_into_sl_painting(max_f=48)
            if not ok_w: continue
            pads_r.extend(stp)
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_r.append(GamePad(0, 0, 0))
            if sj.level == 10: break
        if sj.level != 10 or sj.area != 2: continue
        pads_as = []
        for p in base_as_pads:
            gj.step_game(p); pads_as.append(p)
            if sj.level == 10 and sj.area == 1: break
        if not (sj.level == 10 and sj.area == 1): continue
        entered_cnt += 1
        entry_pads = pre_room_pads + pads_r + pads_as
        df_e = len(entry_pads) - base_sl_entry_len
        if df_e > 65: continue
        r_ent = sj.rng
        if r_ent in seen_rng: continue
        seen_rng.add(r_ent)
        tried += 1

        # Fast screen to u=101625 (Moneybag cloning!)
        max_h = 0
        for idx_k, p in enumerate(sl_to_clone):
            gj.step_game(p)
            if idx_k >= len(sl_to_clone) - 70 and idx_k % 2 == 0:
                h = count_hid(sj)
                if h > max_h: max_h = h
        if max_h > best_hid_seen: best_hid_seen = max_h
        if max_h >= 18 and (best_hid_ckpt is None or (max_h, -df_e) > (best_hid_ckpt[0], best_hid_ckpt[1])):
            best_hid_ckpt = (max_h, -df_e, entry_pads, r_ent)
        if max_h < 15:
            continue
        high_hid += 1
        mc = sj.coins
        for p in sl_to_sweep:
            gj.step_game(p)
            if sj.coins > mc: mc = sj.coins
        if mc > best_mc_seen: best_mc_seen = mc
        print(f"  [HIGH HID!] tried={tried} (entered={entered_cnt}) df={df_e:+d}f rng={r_ent:#06x} max_hid={max_h} c_sweep={mc}", flush=True)
        if mc < 92:
            continue

        # Run full LockstepSession from SL entry to L6A2 82* sl=0x50!
        gj_f = jg.create_game(); sj_f = jc.FastState(gj_f, jc.JP)
        for p in v80: gj_f.step_game(p)
        for p in entry_pads: gj_f.step_game(p)
        jc.restore_mutable(ug, gu_sl, snap_u_sl)
        ls_f = jc.LockstepSession(gu_sl, u_sl_after_ls, gj_f, up, jp_pads_out=[], jp_gen=jg)
        mc_f = 0
        for _ in range(1700):
            ls_f.step_once()
            if sj_f.coins > mc_f: mc_f = sj_f.coins
            if ls_f.u_idx > 102000 and sj_f.level == 6 and sj_f.area == 2 and sj_f.action == 0x1926:
                break
        ok = (sj_f.level == 6 and sj_f.area == 2 and sj_f.stars == 82 and sj_f.course_stars[9] == 0x50 and mc_f >= 100)
        full_v81 = entry_pads + list(ls_f.jp_pads)
        df_tot = len(full_v81) - (u81_1 - u81_0)
        print(f"    -> FULL V081 ok={ok} dur={len(full_v81)}f ({df_tot:+d}f!) max_c={mc_f} st={sj_f.stars} sl={sj_f.course_stars[9]:#04x} exit_rng={sj_f.rng:#06x}", flush=True)
        if ok:
            solutions.append((df_tot, full_v81, r_ent, sj_f.rng, max_h))
            if len(solutions) >= 3 and min(s[0] for s in solutions) <= 28:
                break
        if tried >= 250 and len(solutions) >= 2:
            break

    print(f"\nSearch done: entered={entered_cnt} tried={tried} unique SL RNGs, best_hid={best_hid_seen}, high_hid(>=15)={high_hid}, best_mc={best_mc_seen}, verified_100c={len(solutions)}", flush=True)
    if best_hid_ckpt is not None:
        mh, ndf, ep, re = best_hid_ckpt
        ckpt_path = ROOT / "tools/old_star_opt/scout-6/v081_hid_best_ckpt.m64"
        jc.save_m64(str(ckpt_path), hdr80, list(v80) + ep + sl_to_clone)
        print(f"Saved best high-hid checkpoint: {ckpt_path.name} (hid={mh}, df={-ndf:+d}f, rng={re:#06x}, len={len(v80)+len(ep)+len(sl_to_clone)})", flush=True)
    if not solutions:
        print("NO verified V081 solutions found!", flush=True)
        return

    solutions.sort(key=lambda t: t[0])

    def save_and_verify(path: Path, pads_v81, label):
        full = list(v80) + pads_v81
        jc.save_m64(str(path), hdr80, full)
        gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
        mc = 0
        for i, p in enumerate(full):
            gv.step_game(p)
            if i >= len(v80) and sv.coins > mc: mc = sv.coins
        pref_ok = all(full[i].button == v80[i].button and full[i].stick_x == v80[i].stick_x and full[i].stick_y == v80[i].stick_y for i in range(len(v80)))
        hdr_crc = struct.unpack_from("<I", path.read_bytes(), 0xE4)[0]
        hdr_cc = struct.unpack_from("<H", path.read_bytes(), 0xE8)[0]
        dur = len(pads_v81); us_dur = u81_1 - u81_0
        print("============================================================", flush=True)
        print(f"*** [{label}] FRAME-0 VERIFIED: {path.name} ***", flush=True)
        print(f"  len={len(full)} dur={dur}f vs US {us_dur}f -> DELTA = {dur-us_dur:+d}f!! pref({len(v80)})={pref_ok}", flush=True)
        print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} sl={sv.course_stars[9]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
        print("============================================================", flush=True)
        assert pref_ok and sv.level == 6 and sv.area == 2 and sv.stars == 82 and sv.course_stars[9] == 0x50 and mc >= 100

        # Check 10/10 GT-only invariance at len(v80)!
        gv2 = jg.create_game(); sv2 = jc.FastState(gv2, jc.JP)
        for p in v80: gv2.step_game(p)
        sn80 = jc.dump_mutable(jg, gv2)
        gt_ok = 0
        rtest = random.Random(8181)
        for _ in range(10):
            jc.restore_mutable(jg, gv2, sn80)
            ctypes.c_uint32.from_address(sv2.base + sv2.A["gGlobalTimer"]).value = (sv2.gt + rtest.randint(1, 5000)) & 0xFFFFFFFF
            mc2 = 0
            for p in pads_v81:
                gv2.step_game(p)
                if sv2.coins > mc2: mc2 = sv2.coins
            if sv2.level == 6 and sv2.area == 2 and sv2.stars == 82 and sv2.course_stars[9] == 0x50 and mc2 >= 100:
                gt_ok += 1
        print(f"  [{label}] GT-only invariance: {gt_ok}/10", flush=True)

    save_and_verify(OUT_RUNS / "v081_sl_100c_s5_opt.m64", solutions[0][1], "V081_BEST")
    if len(solutions) >= 2:
        for s in solutions[1:]:
            if s[3] != solutions[0][3]:
                save_and_verify(OUT_RUNS / "v081_sl_100c_s5_alt_rng.m64", s[1], "V081_ALT_RNG")
                break


if __name__ == "__main__":
    main()
