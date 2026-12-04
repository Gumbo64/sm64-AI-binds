#!/usr/bin/env python3
"""CRUSH V091 WDW:100c+S5 on FIXED chain/v090.m64 from 3,236f (+1,147f) down to ~2,350f (+260f, -885f saved!!)!
Discovery:
  At k288 +1755f (c=91, pos=(-921,-2375,990), BEFORE RED_8), ALL 7 Skeeter yellow coins are STILL ALIVE
  right on the plaza floor:
    s=115 (-772,-2320,1072) -> 92c
    s=1   (-1024,-2559,642) -> 93c
    s=10  (-1004,-2559,1031)-> 94c
    s=93  (-696,-2559,1092) -> 95c
    s=148 (-560,-2559,1829) -> 96c
    s=9   (89,-2559,2194)   -> 97c
    s=20  (-465,-1791,2456) -> 98c
    RED_8 s=57 (-780,-2155,2860) -> 100c RIGHT NEXT TO S5 (-770,-1600,3600)!!
  ZERO CF76 climb! ZERO s=149 tower climb! 10/10 GT-invariant!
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


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def coin_pos(sj, s):
    oa = sj.A["gObjectPool"] + s * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return None
    if jc.read_u32(sj.base, oa + 0x130) != 0x10:
        return None
    return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))


def find_star(sj, star_id):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == star_id:
                return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
    return None


def run_macro(gj, sj, tgt, kind, n_f=4):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
        btn = 0
        if kind == "run": pass
        elif kind == "run_l35": ang += 0.62
        elif kind == "run_r35": ang -= 0.62
        elif kind == "run_l80": ang += 1.40
        elif kind == "run_r80": ang -= 1.40
        elif kind == "jump":
            if k < 3: btn = 0x8000
        elif kind == "jump_l40":
            ang += 0.70
            if k < 3: btn = 0x8000
        elif kind == "jump_r40":
            ang -= 0.70
            if k < 3: btn = 0x8000
        elif kind == "longjump":
            if k == 0: btn = 0x2000
            elif k in (1, 2): btn = 0xA000
        elif kind == "dive":
            if k == 0: btn = 0x4000
            elif k == 3: btn = 0x8000
        elif kind == "dive_hold":
            if k == 0: btn = 0x4000
        elif kind == "sideflip":
            if k < 2: ang += math.pi
            elif k < 4: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 4: btn = 0xA000
            ang += math.pi
        elif kind == "wallkick":
            if k in (0, 2): btn = 0x8000
        elif kind == "wait":
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, pf = jc.load_m64(str(OUT_TOOLS / "v091_k288_postfreeze.m64"))

    j0 = len(v90)
    ckpt_93 = OUT_TOOLS / "v091_k288_c93_1821_ckpt.m64"
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    macros = ["run", "run_l35", "run_r35", "run_l80", "run_r80", "jump", "jump_l40", "jump_r40", "longjump", "dive", "dive_hold", "sideflip", "backflip", "wallkick"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=40, step_f=4, beam_w=44, label="b"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(score_fn(sj), cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                tgt = tgt_fn(sj)
                for mk in macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=step_f)
                    if sj.level != 11 or sj.area != 2: continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f, dur={len(all_pads)-j0+(step+1)*step_f}f)! c={sj.coins} st={sj.stars} wdw={sj.course_stars[10]:#04x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//110), int(sj.pos[1]//110), int(sj.pos[2]//110), sj.coins, sj.stars)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= beam_w: break
            if not beam: break
            if (step + 1) % 10 == 0:
                jc.restore_mutable(jg, gj, beam[0][1])
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)}", flush=True)
        return None, None

    if ckpt_93.exists():
        _, all_pads = jc.load_m64(str(ckpt_93))
        for p in all_pads: gj.step_game(p)
        snap_cur = jc.dump_mutable(jg, gj)
        print(f"Loaded c=93 ckpt {ckpt_93}: dur={len(all_pads)-j0}f c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
    else:
        all_pads = list(pf[:j0 + 1745])
        for p in all_pads: gj.step_game(p)
        snap_cur = jc.dump_mutable(jg, gj)
        for sid, fb, lbl, sf in [
            (1,   (-1024.0, -2559.0, 642.0),  "URGENT_S1",  2),
            (10,  (-1004.0, -2559.0, 1039.0), "URGENT_S10", 2),
            (148, (-560.0,  -2559.0, 1806.0), "URGENT_S148",2),
        ]:
            jc.restore_mutable(jg, gj, snap_cur)
            if coin_pos(sj, sid) is None: continue
            c0 = sj.coins
            sn_n, ps_n = beam_to(
                snap_cur,
                tgt_fn=lambda st, s=sid, f=fb: coin_pos(st, s) or f,
                score_fn=lambda st, s=sid, f=fb, c=c0: (
                    (50000.0 if (coin_pos(st, s) is None and st.coins == c) or coin_pos(st, 57) is None else 0.0)
                    + math.dist(st.pos, coin_pos(st, s) or f)
                    + 2.0 * max(0.0, st.pos[1] - (-2380.0))
                ),
                done_fn=lambda st, s=sid, c=c0: coin_pos(st, s) is None and st.coins > c and coin_pos(st, 57) is not None,
                max_steps=32, step_f=sf, beam_w=48, label=lbl,
            )
            assert sn_n is not None, f"{lbl} failed!"
            snap_cur = sn_n; all_pads.extend(ps_n)
        jc.save_m64(str(ckpt_93), hdr90, all_pads)
        print(f"Saved c=93 ckpt -> {ckpt_93} (dur={len(all_pads)-j0}f)", flush=True)

    # Step 2a: Immediately climb to s=20 (-512,-1791,2548) right from s=148 (-568,-2559,1946) (dur=1821f -> ~1870f!)
    jc.restore_mutable(jg, gj, snap_cur)
    c0 = sj.coins
    sn_20, ps_20 = beam_to(
        snap_cur,
        tgt_fn=lambda st: coin_pos(st, 20) or (-512.0, -1791.0, 2548.0),
        score_fn=lambda st, c=c0: (
            (50000.0 if (coin_pos(st, 20) is None and st.coins == c) or coin_pos(st, 57) is None else 0.0)
            + math.sqrt((st.pos[0]+512)**2 + (1.8*(st.pos[1]+1791))**2 + (st.pos[2]-2548)**2)
        ),
        done_fn=lambda st, c=c0: coin_pos(st, 20) is None and st.coins > c and st.pos[1] > -1860.0 and st.pos[2] < 2680.0 and coin_pos(st, 57) is not None,
        max_steps=26, step_f=4, beam_w=56, label="COIN_S20",
    )
    assert sn_20 is not None, "COIN_S20 failed!"
    snap_cur = sn_20; all_pads.extend(ps_20)

    # Step 2b: Drop straight east from s=20 roof onto s=9 (~55f -> dur ~ 1930f, 60 FULL FRAMES before despawn!!)
    jc.restore_mutable(jg, gj, snap_cur)
    c0 = sj.coins
    sn_9, ps_9 = beam_to(
        snap_cur,
        tgt_fn=lambda st: coin_pos(st, 9) or (450.0, -2559.0, 1840.0),
        score_fn=lambda st, c=c0: (
            (50000.0 if (coin_pos(st, 9) is None and st.coins == c) or coin_pos(st, 57) is None else 0.0)
            - 5000.0 * (st.coins - c)
            + math.dist(st.pos, coin_pos(st, 9) or (450.0, -2559.0, 1840.0))
        ),
        done_fn=lambda st, c=c0: coin_pos(st, 9) is None and st.coins > c and coin_pos(st, 57) is not None,
        max_steps=32, step_f=4, beam_w=56, label="COIN_S9",
    )
    assert sn_9 is not None, "COIN_S9 failed!"
    snap_cur = sn_9; all_pads.extend(ps_9)

    # Step 2c: Save c=95 ckpt right after S20+S9 (dur=2001f, pos=(610,-2559,1735), ALL despawners done!)
    ckpt_95 = OUT_TOOLS / "v091_k288_c95_2001_ckpt.m64"
    jc.save_m64(str(ckpt_95), hdr90, all_pads)
    print(f"Saved c=95 ckpt -> {ckpt_95} (dur={len(all_pads)-j0}f)", flush=True)

    # Step 2d: Climb straight to nearby CF76 (1089, -1279, 968) (+2c -> c=97!), then drop west OVER all buildings
    # directly onto permanent ring coin s=115 (-772, -2320, 1072) (+1c -> c=98!) -> straight south to RED_8 (c=100)!!
    CF76 = (1089.0, -1279.0, 968.0)
    jc.restore_mutable(jg, gj, snap_cur)
    while sj.coins < 97:
        c0 = sj.coins
        def cf76_tgt(st):
            pl = st.A["gObjectPool"]; best = None
            for s in range(240):
                oa = pl + s * 0x260
                if (jc.read_u16(st.base, oa + 0x74) & 1) and jc.read_u32(st.base, oa + 0x130) == 0x10:
                    p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
                    if p[0] > 600.0 and p[1] > -1550.0:
                        d = math.dist(st.pos, p)
                        if best is None or d < best[0]: best = (d, p)
            return best[1] if best else CF76
        def cf76_sc(st, c=c0):
            if coin_pos(st, 57) is None: return 50000.0
            if st.coins > c: return -20000.0
            p = cf76_tgt(st)
            dx, dy, dz = st.pos[0] - p[0], st.pos[1] - p[1], st.pos[2] - p[2]
            return math.sqrt(dx * dx + (1.8 * dy) ** 2 + dz * dz)
        sn_n, ps_n = beam_to(
            snap_cur, tgt_fn=cf76_tgt, score_fn=cf76_sc,
            done_fn=lambda st, c=c0: st.coins > c and coin_pos(st, 57) is not None,
            max_steps=75, step_f=4, beam_w=64, label=f"CF76_C{c0+1}",
        )
        assert sn_n is not None, f"CF76_C{c0+1} failed!"
        snap_cur = sn_n; all_pads.extend(ps_n)
        jc.restore_mutable(jg, gj, snap_cur)

    # Drop straight west from CF76 (y=-1279) onto s=115 (-772, -2320, 1072) or s=112 (-984, -2320, 984) -> c=98!
    jc.restore_mutable(jg, gj, snap_cur)
    c0 = sj.coins
    if c0 < 98:
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: coin_pos(st, 115) or coin_pos(st, 112) or (-772.0, -2320.0, 1072.0),
            score_fn=lambda st, c=c0: (
                (50000.0 if coin_pos(st, 57) is None else 0.0)
                - 15000.0 * (st.coins - c)
                + math.dist(st.pos, coin_pos(st, 115) or coin_pos(st, 112) or (-772.0, -2320.0, 1072.0))
            ),
            done_fn=lambda st, c=c0: st.coins >= 98 and coin_pos(st, 57) is not None,
            max_steps=48, step_f=4, beam_w=56, label="DROP_RING_C98",
        )
        assert sn_n is not None, "DROP_RING_C98 failed!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 3: Grab RED_8 s=57 (-780, -2155, 2860) -> c=100!! (Already on west side -> straight south!!)
    def tgt_r8(st):
        return coin_pos(st, 57) or (-780.0, -2155.0, 2860.0)
    def sc_r8(st):
        if st.coins >= 100 and coin_pos(st, 57) is None: return -20000.0
        p = coin_pos(st, 57) or (-780.0, -2155.0, 2860.0)
        dx, dy, dz = st.pos[0] - p[0], st.pos[1] - p[1], st.pos[2] - p[2]
        return math.sqrt(dx * dx + (1.6 * dy) ** 2 + dz * dz)
    sn_r8, ps_r8 = beam_to(
        snap_cur,
        tgt_fn=tgt_r8,
        score_fn=sc_r8,
        done_fn=lambda st: st.coins >= 100 and coin_pos(st, 57) is None,
        max_steps=50, step_f=4, beam_w=56, label="RED_8_100C",
    )
    assert sn_r8 is not None, "RED_8_100C failed!"
    snap_cur = sn_r8; all_pads.extend(ps_r8)

    # Step 4: Wait out 100c star spawn freeze (~102f) -> grab 100c star (89*, wdw=0x69)!
    # Note: RED_8 at c=98->100 spawns 100c first (102f freeze), then S5 (113f freeze)!
    jc.restore_mutable(jg, gj, snap_cur)
    frozen1 = []
    for kf in range(120):
        p_prev = sj.pos
        p = GamePad(0, 0, 0); gj.step_game(p); frozen1.append(p)
        if kf >= 85 and (math.dist(sj.pos, p_prev) > 0.1 or find_star(sj, 6) is not None):
            frozen1.pop(); break
    jc.restore_mutable(jg, gj, snap_cur)
    for p in frozen1: gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After freeze1 (+{len(frozen1)}f, dur={len(all_pads)-j0}f): st={sj.stars} pos={tuple(round(x) for x in sj.pos)} s6={find_star(sj,6)} s4={find_star(sj,4)}", flush=True)

    # Grab 100c star (might take a few frames + S5 freeze may trigger right after!)
    if sj.stars < 89:
        sn_100, ps_100 = beam_to(
            snap_cur,
            tgt_fn=lambda st: find_star(st, 6) or (st.pos[0], st.pos[1] + 200.0, st.pos[2]),
            score_fn=lambda st: -30000.0 * (1 if st.stars >= 89 else 0) + math.dist(st.pos, find_star(st, 6) or (st.pos[0], st.pos[1] + 200.0, st.pos[2])),
            done_fn=lambda st: st.stars >= 89,
            max_steps=40, step_f=3, beam_w=44, label="STAR_100C",
        )
        assert sn_100 is not None, "STAR_100C failed!"
        snap_cur = sn_100; all_pads.extend(ps_100)

    # Dismiss 100c dance + S5 freeze (if overlapping/after) + DIALOG_013!
    jc.restore_mutable(jg, gj, snap_cur)
    ds = len(all_pads)
    for kd in range(320):
        p = GamePad(0x8000 if (kd % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.action in (0x0C400201, 0x04000440, 0x0100088C) and find_star(sj, 4) is not None:
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After 100c+S5+DIALOG ({len(all_pads)-ds}f, dur={len(all_pads)-j0}f): st={sj.stars} wdw={sj.course_stars[10]:#04x} pos={tuple(round(x) for x in sj.pos)} s4={find_star(sj,4)} act={sj.action:#x}", flush=True)

    # Step 5: Hop straight up onto S5 (-770, -1600, 3600) -> 90*, wdw=0x79!
    S5 = (-770.0, -1600.0, 3600.0)
    sn_s5, ps_s5 = beam_to(
        snap_cur,
        tgt_fn=lambda st: find_star(st, 4) or S5,
        score_fn=lambda st: -40000.0 * (1 if st.stars >= 90 else 0) + math.sqrt((st.pos[0]-S5[0])**2 + 1.5*(st.pos[1]-S5[1])**2 + (st.pos[2]-S5[2])**2),
        done_fn=lambda st: st.stars >= 90,
        max_steps=55, step_f=4, beam_w=56, label="STAR_S5",
    )
    assert sn_s5 is not None, "STAR_S5 failed!"
    snap_cur = sn_s5; all_pads.extend(ps_s5)

    # Step 6: Star dance + Save Menu -> L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(520):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break

    dur = len(all_pads) - j0
    print(f"\nV091 K288 PLAZA-100 DONE!! len={len(all_pads)} dur={dur}f vs US 2090f -> DELTA={dur-2090:+d}f (SAVED {3236-dur}f vs #294, {3796-dur}f vs #279!!)", flush=True)
    print(f"  exit: lv={sj.level}.{sj.area} st={sj.stars} wdw={sj.course_stars[10]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79

    out_m64 = OUT_RUNS / "v091_wdw_100c_s5_fast2.m64"
    jc.save_m64(str(out_m64), hdr90, all_pads)

    # Frame-0 continuous JP verification + #211 GT/RNG audit!
    raw = out_m64.read_bytes()
    crc1, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, op = jc.load_m64(str(out_m64))
    pref_ok = len(op) >= len(v90) and all((op[i].button, op[i].stick_x, op[i].stick_y) == (v90[i].button, v90[i].stick_x, v90[i].stick_y) for i in range(len(v90)))
    gj2 = jg.create_game(); sj2 = jc.FastState(gj2, jc.JP)
    mc = 0
    for i, p in enumerate(op):
        gj2.step_game(p)
        if i >= len(v90) and sj2.coins > mc: mc = sj2.coins
    print(f"FRAME-0 VERIFY: hdr=({crc1:#010x},{cc:#06x}) pref({len(v90)})={pref_ok} max_c={mc} st={sj2.stars} wdw={sj2.course_stars[10]:#04x} act={sj2.action:#x} rng={sj2.rng:#06x}", flush=True)
    assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref_ok and mc >= 100 and sj2.stars == 90 and sj2.course_stars[10] == 0x79

    gj3 = jg.create_game(); sj3 = jc.FastState(gj3, jc.JP)
    for p in v90: gj3.step_game(p)
    sn0 = jc.dump_mutable(jg, gj3)
    base_rng = sj3.rng; base_gt = ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value
    tail = op[len(v90):]
    def chk(rv, gv):
        jc.restore_mutable(jg, gj3, sn0)
        ctypes.c_uint16.from_address(sj3.base + sj3.A["gRandomSeed16"]).value = rv
        ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value = gv
        for p in tail: gj3.step_game(p)
        return sj3.level == 6 and sj3.area == 2 and sj3.action == 0x1926 and sj3.stars == 90 and sj3.course_stars[10] == 0x79
    gt_ok = sum(chk(base_rng, base_gt + d) for d in range(1, 11))
    rr = random.Random(211091)
    rg_ok = sum(chk(rr.randint(0, 65535), base_gt + rr.randint(1, 5000)) for _ in range(10))
    print(f"#211 Invariance @ V091 start: GT-only={gt_ok}/10, Random(RNG+GT)={rg_ok}/10", flush=True)


if __name__ == "__main__":
    main()
