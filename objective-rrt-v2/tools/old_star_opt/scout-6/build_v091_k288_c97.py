#!/usr/bin/env python3
"""From tools/old_star_opt/scout-6/v091_k288_postfreeze.m64 (L11A1_ent=0x5e02, df=+103f in L6A2,
-371f faster than #294's k=1400!!, c=94, S5 spawned, 3 live plaza coins s20/s9/s93):
  1. Grab s=20 -> s=9 -> s=93 (94 -> 97c) using the verified street-waypoint beam from finish_v091_from_c58.py!
  2. Save tools/old_star_opt/scout-6/v091_k288_c97_exact.m64 (dur ~ 2,130f, c=97!).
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


def run_macro(gj, sj, tgt, kind, n_f=4):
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
            elif k == 3: btn = 0x8000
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

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in pf: gj.step_game(p)
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(pf)
    print(f"Start k288 postfreeze: len={len(all_pads)} dur={len(all_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    for sid in (20, 9, 93, 148):
        print(f"  coin s={sid}: {coin_pos(sj, sid)}", flush=True)

    macros = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "backflip", "wallkick", "wait"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=38, step_f=4, beam_w=40, label="b"):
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
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f, total dur={len(all_pads)-len(v90)+(step+1)*step_f}f)! c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//120), int(sj.pos[1]//120), int(sj.pos[2]//120), sj.coins)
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
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
        return None, None

    # Grab s=20 -> s=93 -> s=9 (94 -> 97c! s=20 & s=93 are BOTH on west side of x=150 building -> ZERO wall!!)
    for slot_id, fallback, lbl in [
        (20, (-512.0, -1791.0, 2548.0), "COIN_S20"),
        (93, (-726.0, -2559.0, 1195.0), "COIN_S93"),
        (9,  (246.0,  -2559.0, 2039.0), "COIN_S9"),
    ]:
        jc.restore_mutable(jg, gj, snap_cur)
        c0 = sj.coins
        def tgt_coin(st, s=slot_id, fb=fallback):
            p = coin_pos(st, s) or fb
            if s == 9:
                # Stay in open west/south street until z >= 1960, THEN run straight east to s=9!
                if st.pos[2] < 1960.0 and st.pos[0] < 150.0:
                    return (-300.0, -2559.0, 2060.0)
            return p
        def sc_coin(st, c=c0, s=slot_id, fb=fallback):
            p = coin_pos(st, s) or fb
            y_pen = 3.0 * max(0.0, st.pos[1] - (-2380.0)) if s in (93, 9) else 0.0
            if s == 9 and st.pos[2] < 1960.0 and st.pos[0] < 150.0:
                return -5000.0 * (st.coins - c) + math.dist(st.pos, (-300.0, -2559.0, 2060.0)) + 1200.0 + y_pen
            return -5000.0 * (st.coins - c) + math.dist(st.pos, p) + y_pen
        sn_n, ps_n = beam_to(
            snap_cur, tgt_fn=tgt_coin, score_fn=sc_coin,
            done_fn=lambda st, c=c0: st.coins > c,
            max_steps=42, step_f=4, beam_w=44, label=lbl,
        )
        assert sn_n is not None, f"Failed {lbl}!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    out = OUT_TOOLS / "v091_k288_c97_exact.m64"
    jc.save_m64(str(out), hdr90, all_pads)
    print(f"SAVED {out}! len={len(all_pads)} dur={len(all_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)


if __name__ == "__main__":
    main()
