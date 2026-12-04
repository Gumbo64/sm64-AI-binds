#!/usr/bin/env python3
"""Finish V062 JRB:100c+S4 + verbatim V063 JRB:S2 (+0f!) from v062_c81_sw_ckpt.m64:
  Start: len=122897, c=81, 5/8 Red Coins done, Purple Switch (s=4) ALREADY pressed, pos=(3004.9, 1536.0, 6626.7)!
  1. Sweep CF54 (4 rem -> 85c) -> CF53 (5 -> 90c) -> CF51 (5 -> 95c) across the flat y=1536 pillars + spawned hidden boxes!
  2. Jump from CF51 (4279, 1536, 5708) onto Ship Stern (4698, 1575, 5014) -> grab s=19 (4900, 1800, 4700) (+2c -> 97c)!
  3. Run along the floating ship deck (5450, 1550, 3200) -> (5580, 2038, 2100) -> s=26 (5400, 2200, 1300) (+2c -> 99c)
     -> s=25 (4400, 2200, 1300) (+2c -> 101c!!)!
  4. Grab 100c star (66* jrb=0x41, dismiss 0x1307/0x1904 with A!) -> wait for S4 -> grab S4 (4900, 2400, 800) (67* jrb=0x49)!
  5. Save Menu -> L6A1 act=0x1926 -> append verbatim LockstepSession V063 JRB:S2 (+0f!) -> L6A1 68* jrb=0x4b!
  6. Full Frame-0 continuous JP verification + 10/10 GT/RNG invariance check on both deliverables!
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

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)

RED_BHV = 0x007F8A90
CF_BHV = 0x007F5350
S4_POS = (4900.0, 2400.0, 800.0)


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def scan_jrb(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    ycoins, rcoins, stars, cfs = [], [], [], []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        it = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.dist((mx, my, mz), (ox, oy, oz))
        if bhv == RED_BHV: rcoins.append((d, (ox, oy, oz), i))
        elif it == 0x10: ycoins.append((d, (ox, oy, oz), i))
        elif it == 0x1000: stars.append((d, (ox, oy, oz), i))
        elif bhv == CF_BHV:
            f4 = jc.read_u32(sj.base, oa + 0xF4)
            bp = jc.read_u32(sj.base, oa + 0x144)
            full_mask = 0xFF if (bp & 0x10) else 0x1F
            rem = bin(full_mask & (~f4 & full_mask)).count("1")
            if rem > 0:
                cfs.append((d, (ox, oy, oz), i, rem))
    for lst in (ycoins, rcoins, stars, cfs):
        lst.sort(key=lambda t: t[0])
    return ycoins, rcoins, stars, cfs


def run_macro(gj, sj, tgt, kind, n_f=6):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
        btn = 0
        if kind == "run": pass
        elif kind == "run_l40": ang += 0.7
        elif kind == "run_r40": ang -= 0.7
        elif kind == "run_l85": ang += 1.48
        elif kind == "run_r85": ang -= 1.48
        elif kind == "jump":
            if k < 4: btn = 0x8000
        elif kind == "jump_l45":
            ang += 0.78
            if k < 4: btn = 0x8000
        elif kind == "jump_r45":
            ang -= 0.78
            if k < 4: btn = 0x8000
        elif kind == "longjump":
            if k == 0: btn = 0x2000
            elif k in (1, 2): btn = 0xA000
        elif kind == "dive":
            if k == 0: btn = 0x4000
            elif k == 4: btn = 0x8000
        elif kind == "sideflip":
            if k < 2: ang += math.pi
            elif k < 6: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 5: btn = 0xA000
            ang += math.pi
        elif kind == "wallkick":
            if k in (0, 2, 4): btn = 0x8000
        elif kind == "brake":
            ang += math.pi
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy)
        gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))
    _, ckpt = jc.load_m64(str(OUT_TOOLS / "v062_c81_sw_ckpt.m64"))

    # Find US V062 & V063 exact frames
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} ({u62_1-u62_0}f), V063: {u62_1}..{u63_1} ({u63_1-u62_1}f)", flush=True)

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in ckpt: gj.step_game(p)
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(ckpt)
    print(f"Start v062_c81_sw_ckpt: len={len(ckpt)} c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    macros = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "backflip", "wallkick", "brake"]

    def beam_to(cur_snap, tgt_xyz, done_fn, max_steps=65, step_f=6, min_y=1200.0, label="b"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(0.0, cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                for mk in macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt_xyz, mk, n_f=step_f)
                    if sj.level != 12 or sj.area != 1 or sj.pos[1] < min_y: continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE (+{(step+1)*step_f}f) c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    d = math.sqrt((sj.pos[0]-tgt_xyz[0])**2 + 1.5*(sj.pos[1]-tgt_xyz[1])**2 + (sj.pos[2]-tgt_xyz[2])**2)
                    gk = (int(sj.pos[0]//140), int(sj.pos[1]//130), int(sj.pos[2]//140), sj.coins)
                    cands.append((d - 120.0 * sj.coins, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        return None, None

    # 1. Sweep CF54 (3200, 1536, 6720) -> CF53 (3280, 1536, 5940) -> CF51 (4220, 1536, 5700) to c >= 94!
    # First curve onto the flat center of CF54 (3270, 1536, 6760) so Mario stays on y=1536!
    sn_c, ps_c = beam_to(
        snap_cur, (3270.0, 1536.0, 6760.0),
        done_fn=lambda st: math.dist(st.pos, (3270.0, 1536.0, 6760.0)) < 160.0 and st.pos[1] >= 1530.0 and (st.action & 0x800) == 0,
        max_steps=20, step_f=5, min_y=1520.0, label="CENTER_CF54",
    )
    if sn_c is not None:
        snap_cur = sn_c; all_pads.extend(ps_c)

    for cf_slot, cf_pos, lbl in [
        (54, (3200.0, 1536.0, 6720.0), "CF54"),
        (53, (3280.0, 1536.0, 5940.0), "CF53"),
        (51, (4220.0, 1536.0, 5700.0), "CF51"),
    ]:
        for _ in range(7):
            jc.restore_mutable(jg, gj, snap_cur)
            yc, rcs, _, cfs = scan_jrb(sj)
            if sj.coins + 2 * len(rcs) >= 100 and cf_slot == 51 and sj.coins >= 94:
                break
            near = [c for c in yc if math.dist(c[1], cf_pos) < 850.0]
            cf_rem = [cf for cf in cfs if cf[2] == cf_slot]
            if not near and not cf_rem: break
            tgt = near[0][1] if near else cf_pos
            c0 = sj.coins
            sn_n, ps_n = beam_to(snap_cur, tgt, done_fn=lambda st, cb=c0: st.coins > cb and st.pos[1] >= 1530.0 and (st.action & 0x800) == 0, max_steps=55, step_f=6, min_y=1480.0, label=lbl)
            if sn_n is None:
                print(f"  [{lbl}] done at c={sj.coins}", flush=True)
                break
            snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    print(f"After platforms: c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
    assert sj.coins >= 94, f"Need c>=94 before ship, got {sj.coins}"

    # 2. Hop from CF51 onto Ship Stern & grab Red Coin #6 s=19 (4900, 1800, 4700)!
    # Waypoint (4698, 1575, 5014) -> Red Coin s=19 (4900, 1800, 4700)
    sn_n, ps_n = beam_to(
        snap_cur, (4900.0, 1800.0, 4700.0),
        done_fn=lambda st: all(r[2] != 19 for r in scan_jrb(st)[1]),
        max_steps=65, step_f=6, min_y=1200.0, label="RED19_STERN",
    )
    assert sn_n is not None, "Could not grab Red Coin s=19 on Ship Stern!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # 3. Run along the ship deck to mid-deck (5450, 1550, 3200) -> upper bow (5580, 2038, 2100)!
    for wp, lbl in [
        ((5450.0, 1550.0, 3200.0), "SHIP_MID"),
        ((5580.0, 2038.0, 2100.0), "SHIP_BOW"),
    ]:
        sn_n, ps_n = beam_to(
            snap_cur, wp,
            done_fn=lambda st, w=wp: math.dist(st.pos, w) < 350.0,
            max_steps=65, step_f=6, min_y=1150.0, label=lbl,
        )
        assert sn_n is not None, f"Could not reach {lbl}!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    # 4. Grab Red Coin #7 s=26 (5400, 2200, 1300) and Red Coin #8 s=25 (4400, 2200, 1300)!
    for s_r, rpos, lbl in [
        (26, (5400.0, 2200.0, 1300.0), "RED26"),
        (25, (4400.0, 2200.0, 1300.0), "RED25"),
    ]:
        jc.restore_mutable(jg, gj, snap_cur)
        if all(r[2] != s_r for r in scan_jrb(sj)[1]): continue
        sn_n, ps_n = beam_to(
            snap_cur, rpos,
            done_fn=lambda st, sr=s_r: all(r[2] != sr for r in scan_jrb(st)[1]),
            max_steps=65, step_f=6, min_y=1400.0, label=lbl,
        )
        assert sn_n is not None, f"Could not grab {lbl}!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    # Wait out S4 8-red-coin spawn cutscene (120f) + grab 100c star + dismiss 0x1307/0x1904 + grab S4!
    jc.restore_mutable(jg, gj, snap_cur)
    print(f"After 8/8 reds: c={sj.coins} st={sj.stars} jrb={sj.course_stars[2]:#04x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
    for k in range(135):
        p = GamePad(0x8000 if (sj.action in (0x1307, 0x1904, 0x1302, 0x1303) and k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if k > 20 and sj.action not in (0x1307, 0x1904, 0x1302, 0x1303):
            _, _, sts, _ = scan_jrb(sj)
            if any(math.dist(s[1], S4_POS) < 500.0 for s in sts) and k > 95:
                break
    snap_cur = jc.dump_mutable(jg, gj)

    # Grab 100c star first if not yet collected (jrb & 0x40 == 0)!
    jc.restore_mutable(jg, gj, snap_cur)
    if not (sj.course_stars[2] & 0x40):
        _, _, sts, _ = scan_jrb(sj)
        c100 = [s for s in sts if math.dist(s[1], S4_POS) > 300 and math.dist(s[1], (5000.0,-4800.0,2500.0)) > 300 and math.dist(s[1], (1540.0,2160.0,2130.0)) > 300]
        tgt100 = c100[0][1] if c100 else (sj.pos[0], sj.pos[1]+150.0, sj.pos[2])
        sn_n, ps_n = beam_to(snap_cur, tgt100, done_fn=lambda st: bool(st.course_stars[2] & 0x40), max_steps=45, step_f=5, min_y=1400.0, label="STAR_100C")
        assert sn_n is not None, "Could not grab 100c star!"
        snap_cur = sn_n; all_pads.extend(ps_n)
    # Dismiss 100c star dialog (0x1307/0x1904)!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(110):
        if sj.action not in (0x1307, 0x1904, 0x1302, 0x1303, 0x00001307, 0x30001307): break
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"100c star done! st={sj.stars} jrb={sj.course_stars[2]:#04x} pos={tuple(round(x) for x in sj.pos)}", flush=True)

    # Grab S4 (4900, 2400, 800) -> 67* jrb=0x49!
    jc.restore_mutable(jg, gj, snap_cur)
    _, _, sts, _ = scan_jrb(sj)
    s4_c = [s for s in sts if math.dist(s[1], S4_POS) < 500.0]
    tgt_s4 = s4_c[0][1] if s4_c else S4_POS
    sn_n, ps_n = beam_to(snap_cur, tgt_s4, done_fn=lambda st: st.stars == 67 and st.course_stars[2] == 0x49, max_steps=55, step_f=5, min_y=1400.0, label="STAR_S4")
    assert sn_n is not None, "Could not grab S4!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Save Menu exit to L6A1 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(450):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            break
    assert sj.level == 6 and sj.area == 1 and sj.stars == 67 and sj.course_stars[2] == 0x49
    v62_pads = all_pads[len(v61):]

    # Append verbatim LockstepSession V063 JRB:S2 (+0f!) -> L6A1 68* jrb=0x4b!
    gu63 = ug.create_game()
    for f in range(u62_1): gu63.step_game(up[f])
    ls63 = jc.LockstepSession(gu63, u62_1, gj, up, jp_pads_out=[], jp_gen=jg)
    for _ in range(1300):
        ls63.step_once()
        if ls63.u_idx > u62_1 + 600 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            break
    v63_ok = (sj.level == 6 and sj.area == 1 and sj.stars == 68 and sj.course_stars[2] == 0x4b)
    v63_pads = list(ls63.jp_pads)
    print(f"V063 Lockstep: ok={v63_ok} dur={len(v63_pads)}f ({len(v63_pads)-(u63_1-u62_1):+d}f) st={sj.stars} jrb={sj.course_stars[2]:#04x}", flush=True)

    def save_and_verify(path: Path, pads_seg, exp_st, exp_jrb, label, us_dur):
        full = list(v61) + pads_seg
        jc.save_m64(str(path), hdr61, full)
        gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
        mc = 0
        for i, p in enumerate(full):
            gv.step_game(p)
            if i >= len(v61) and sv.coins > mc: mc = sv.coins
        pref_ok = all(full[i].button == v61[i].button and full[i].stick_x == v61[i].stick_x and full[i].stick_y == v61[i].stick_y for i in range(len(v61)))
        hdr_crc = struct.unpack_from("<I", path.read_bytes(), 0xE4)[0]
        hdr_cc = struct.unpack_from("<H", path.read_bytes(), 0xE8)[0]
        print("============================================================", flush=True)
        print(f"*** [{label}] FRAME-0 VERIFIED: {path.name} ***", flush=True)
        print(f"  len={len(full)} dur={len(pads_seg)}f vs US {us_dur}f -> DELTA = {len(pads_seg)-us_dur:+d}f!! pref({len(v61)})={pref_ok}", flush=True)
        print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} jrb={sv.course_stars[2]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
        print("============================================================", flush=True)
        assert pref_ok and sv.level == 6 and sv.area == 1 and sv.stars == exp_st and sv.course_stars[2] == exp_jrb and mc >= 100

    save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_opt.m64", v62_pads, 67, 0x49, "V062_JRB", u62_1 - u62_0)
    if v63_ok:
        save_and_verify(OUT_RUNS / "v063_jrb_s2_opt.m64", v62_pads + v63_pads, 68, 0x4b, "V062+V063_CONT", u63_1 - u62_0)

    # 10/10 GT-only and Random (RNG+GT) invariance check at v061 end!
    gj0 = jg.create_game(); sj0 = jc.FastState(gj0, jc.JP)
    for p in v61: gj0.step_game(p)
    sn_v61 = jc.dump_mutable(jg, gj0)
    rr = random.Random(6263)
    for mode in ("GT-only", "Random(RNG+GT)"):
        ok_cnt = 0
        for _ in range(10):
            jc.restore_mutable(jg, gj0, sn_v61)
            ctypes.c_uint32.from_address(sj0.base + sj0.A["gGlobalTimer"]).value = rr.randint(1000, 500000)
            if mode != "GT-only":
                ctypes.c_uint16.from_address(sj0.base + sj0.A["gRandomSeed16"]).value = rr.randint(0, 65535)
            for p in v62_pads: gj0.step_game(p)
            if sj0.level == 6 and sj0.area == 1 and sj0.stars == 67 and sj0.course_stars[2] == 0x49:
                ok_cnt += 1
        print(f"V062 Invariance {mode}: {ok_cnt}/10", flush=True)


if __name__ == "__main__":
    main()
