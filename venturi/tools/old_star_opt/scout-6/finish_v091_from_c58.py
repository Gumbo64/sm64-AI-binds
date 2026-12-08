#!/usr/bin/env python3
"""From v091_c58_a2_ckpt.m64 (c=94, S5 already spawned at (-770,-1600,3600)):
  1. Grab the 3 nearby yellow coins before any despawn:
       s=20 (-512,-1791,2548) -> 95c
       s=9  ( 244,-2559,2041) -> 96c
       s=93 (-726,-2559,1192) -> 97c
     Save v091_c97_ckpt.m64!
  2. Grab the 2 permanent coins at CF s=76 (1089, -1279, 968) -> 99c!
  3. Grab the 1 permanent coin s=149 (-770, -306, 3140) -> 100c -> collect 100c star (89*, wdw=0x69)!
  4. Drop straight onto S5 (-770, -1600, 3600) (90*, wdw=0x79) -> Save Menu -> L6A2 act=0x1926!
  5. Save runs/old_star_opt/scout-6/v091_wdw_100c_s5_opt.m64!
"""
import math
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


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def slot_pos(sj, s):
    oa = sj.A["gObjectPool"] + s * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return None
    return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))


def scan_coins(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    out = []
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x10:
            p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
            out.append((math.dist((mx, my, mz), p), p, s))
    out.sort(key=lambda t: t[0])
    return out


def find_100c_star(sj):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == 6:
                return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
    return None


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
            elif k < 5: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 4: btn = 0xA000
            ang += math.pi
        elif kind == "wallkick":
            if k in (0, 2, 4): btn = 0x8000
        elif kind == "wait":
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, _ = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, ckpt = jc.load_m64(str(OUT_TOOLS / "v091_c58_a2_ckpt.m64"))

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in ckpt: gj.step_game(p)
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(ckpt)
    print(f"Start c58 ckpt: len={len(all_pads)} c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    macros = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "backflip", "wallkick", "wait"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=60, step_f=6, beam_w=24, label="b"):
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
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f)! c={sj.coins} st={sj.stars} wdw={sj.course_stars[10]:#04x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//140), int(sj.pos[1]//140), int(sj.pos[2]//140), sj.coins, sj.stars)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= beam_w: break
            if not beam: break
            if (step + 1) % 15 == 0:
                jc.restore_mutable(jg, gj, beam[0][1])
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)}", flush=True)
        return None, None

    # 0. Wait out S5 spawn camera freeze (~113f) before starting beam!
    p_init = sj.pos
    for _ in range(130):
        p = GamePad(0, 0, 127)
        gj.step_game(p); all_pads.append(p)
        if math.dist(sj.pos, p_init) > 5.0:
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After S5 spawn freeze: len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)

    # 1. Grab s=20 -> s=9 -> s=93 (94 -> 97c) BEFORE they despawn (~176f window)!
    # s=20 -> s=9 takes only ~85f (leaving ~90f!). Then from s=9 (421,-2559,1867) to s=93 (-726,-2559,1450):
    #   (a) x > 60 -> go WEST to (-80, -2559, 1850) (clears x=150 wall south end at z=1750!)
    #   (b) x > -220 and z > 1300 -> go NORTH up open x=-80 street to (-80, -2559, 1200)
    #   (c) then straight WEST into s=93 (-726, -2559, 1450)!
    # Keep Mario on floor (y < -2350) during street transit so it never climbs roofs!
    for slot_id, fallback, lbl in [
        (20, (-512.0, -1791.0, 2548.0), "COIN_S20"),
        (9,  (380.0,  -2559.0, 1900.0), "COIN_S9"),
        (93, (-726.0, -2559.0, 1450.0), "COIN_S93"),
    ]:
        jc.restore_mutable(jg, gj, snap_cur)
        c0 = sj.coins
        def tgt_coin(st, s=slot_id, fb=fallback):
            p = slot_pos(st, s) or fb
            if s == 93:
                if st.pos[0] > 40.0 and st.pos[2] > 1300.0:
                    return (-90.0, -2559.0, 1860.0)
                if st.pos[0] > -240.0 and st.pos[2] > 1280.0:
                    return (-90.0, -2559.0, 1180.0)
            return p
        def sc_coin(st, c=c0, s=slot_id, fb=fallback):
            p = slot_pos(st, s) or fb
            y_pen = 3.0 * max(0.0, st.pos[1] - (-2380.0)) if s == 93 else 0.0
            if s == 93:
                if st.pos[0] > 40.0 and st.pos[2] > 1300.0:
                    return -5000.0 * (st.coins - c) + math.dist(st.pos, (-90.0, -2559.0, 1860.0)) + 1600.0 + y_pen
                if st.pos[0] > -240.0 and st.pos[2] > 1280.0:
                    return -5000.0 * (st.coins - c) + math.dist(st.pos, (-90.0, -2559.0, 1180.0)) + 800.0 + y_pen
            return -5000.0 * (st.coins - c) + math.dist(st.pos, p) + y_pen
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=tgt_coin,
            score_fn=sc_coin,
            done_fn=lambda st, c=c0: st.coins > c,
            max_steps=32, step_f=4, beam_w=36, label=lbl,
        )
        assert sn_n is not None, f"Failed {lbl}!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    jc.save_m64(str(OUT_TOOLS / "v091_c97_ckpt.m64"), hdr90, all_pads)
    print(f"SAVED v091_c97_ckpt.m64! len={len(all_pads)} c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # 2. Climb to CF s=76 (1089, -1279, 968) and grab its 2 remaining permanent coins (97 -> 99c)!
    CF76 = (1089.0, -1279.0, 968.0)
    for idx_c in range(2):
        jc.restore_mutable(jg, gj, snap_cur)
        c0 = sj.coins
        if c0 >= 99: break
        def cf76_tgt(st):
            cs = [c for c in scan_coins(st) if c[1][0] > 500.0 and c[1][1] > -1600.0]
            return cs[0][1] if cs else CF76
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=cf76_tgt,
            score_fn=lambda st, c=c0: -8000.0 * (st.coins - c) + math.sqrt((st.pos[0]-cf76_tgt(st)[0])**2 + 1.8*(st.pos[1]-cf76_tgt(st)[1])**2 + (st.pos[2]-cf76_tgt(st)[2])**2),
            done_fn=lambda st, c=c0: st.coins > c,
            max_steps=85, step_f=6, beam_w=28, label=f"CF76_{idx_c+1}",
        )
        if sn_n is None:
            print("CF76 climb stalled; v091_c97_ckpt.m64 is saved for atlas_search!", flush=True)
            sys.exit(0)
        snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    jc.save_m64(str(OUT_TOOLS / "v091_c99_ckpt.m64"), hdr90, all_pads)
    print(f"SAVED v091_c99_ckpt.m64! len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # 3. Grab s=149 (-770, -306, 3140) -> 100c!
    S149 = (-770.0, -306.0, 3140.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: slot_pos(st, 149) or S149,
        score_fn=lambda st: -15000.0 * (1 if st.coins >= 100 else 0) + math.sqrt((st.pos[0]-S149[0])**2 + 1.8*(st.pos[1]-S149[1])**2 + (st.pos[2]-S149[2])**2),
        done_fn=lambda st: st.coins >= 100,
        max_steps=95, step_f=6, beam_w=28, label="COIN_100",
    )
    if sn_n is None:
        print("S149 climb stalled; v091_c99_ckpt.m64 is saved for atlas_search!", flush=True)
        sys.exit(0)
    snap_cur = sn_n; all_pads.extend(ps_n)

    # 4. Collect the spawned 100c star (stars == 89, wdw == 0x69)!
    jc.restore_mutable(jg, gj, snap_cur)
    if sj.stars < 89:
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: find_100c_star(st) or (st.pos[0], st.pos[1] + 200.0, st.pos[2]),
            score_fn=lambda st: -20000.0 * (1 if st.stars >= 89 else 0) + math.dist(st.pos, find_100c_star(st) or (st.pos[0], st.pos[1] + 200.0, st.pos[2])),
            done_fn=lambda st: st.stars >= 89,
            max_steps=45, step_f=5, beam_w=20, label="STAR_100C",
        )
        assert sn_n is not None, "Could not grab 100c star!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    # Wait out 100c star dance (until Mario can move again, ~60f)
    jc.restore_mutable(jg, gj, snap_cur)
    for _ in range(85):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
        if sj.action in (0x0C400201, 0x04000440, 0x0100088C):
            break
    snap_cur = jc.dump_mutable(jg, gj)

    # 5. Drop onto S5 (-770, -1600, 3600) -> stars == 90, wdw == 0x79!
    S5 = (-770.0, -1600.0, 3600.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: S5,
        score_fn=lambda st: -30000.0 * (1 if st.stars >= 90 else 0) + math.dist(st.pos, S5),
        done_fn=lambda st: st.stars >= 90,
        max_steps=65, step_f=6, beam_w=24, label="STAR_S5",
    )
    assert sn_n is not None, "Could not grab S5!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # 6. Star dance + Save Menu -> L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(520):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break
    print(f"V091 DONE!! len={len(all_pads)} dur={len(all_pads)-140473}f (vs US 2089f -> DELTA={len(all_pads)-140473-2089:+d}f) lv={sj.level}.{sj.area} st={sj.stars} wdw={sj.course_stars[10]:#04x} act={sj.action:#x} rng={sj.rng:#06x}", flush=True)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79
    out_m64 = OUT_RUNS / "v091_wdw_100c_s5_opt.m64"
    jc.save_m64(str(out_m64), hdr90, all_pads)
    print(f"SAVED {out_m64}!", flush=True)


if __name__ == "__main__":
    main()
