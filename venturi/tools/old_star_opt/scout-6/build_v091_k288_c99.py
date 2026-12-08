#!/usr/bin/env python3
"""Build V091 k=288 c=99 post-RED_8 checkpoint (dur ~ 2,120f, c=99, S5 already spawned,
ONLY 1 coin s=149 (-770,-306,3140) right overhead needed -> 100c -> drop straight onto S5!)
from already-verified v091_k288_c96_1917_ckpt.m64 (dur=1,917f, c=96):
  1. Grab s=20 (-512,-1791,2548) -> c=97 (dur=1,989f!)
  2. Grab RED_8 s=57 (-780,-2155,2860) -> c=99 (dur~2,005f, spawns S5 @ (-770,-1600,3600)!)
  3. Wait out 113f S5 freeze -> save tools/old_star_opt/scout-6/v091_k288_c99_postfreeze.m64 (dur~2,120f, c=99!)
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
        elif kind == "punch":
            if k in (0, 2): btn = 0x4000
        elif kind == "gp":
            if k == 0: btn = 0x8000
            elif k == 1: btn = 0x2000
        elif kind == "sideflip":
            if k < 2: ang += math.pi
            elif k < 4: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 4: btn = 0xA000
            ang += math.pi
        elif kind == "wallkick":
            if k in (0, 2): btn = 0x8000
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, all_pads = jc.load_m64(str(OUT_TOOLS / "v091_k288_c96_1917_ckpt.m64"))
    j0 = len(v90)
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in all_pads: gj.step_game(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"Loaded c=96 ckpt: dur={len(all_pads)-j0}f c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)

    macros = ["run", "run_l35", "run_r35", "run_l80", "run_r80", "jump", "jump_l40", "jump_r40", "longjump", "dive", "punch", "gp", "sideflip", "backflip", "wallkick"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=35, step_f=3, beam_w=56, label="b"):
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
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f, dur={len(all_pads)-j0+(step+1)*step_f}f)! c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//110), int(sj.pos[1]//110), int(sj.pos[2]//110), sj.coins)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= beam_w: break
            if not beam: break
        return None, None

    # 1. Grab s=20 (-512,-1791,2548) -> c=97
    sn_20, ps_20 = beam_to(
        snap_cur,
        tgt_fn=lambda st: coin_pos(st, 20) or (-512.0, -1791.0, 2548.0),
        score_fn=lambda st: (50000.0 if (coin_pos(st, 20) is None and st.coins == 96) or coin_pos(st, 57) is None else 0.0) + math.sqrt((st.pos[0]+512)**2 + (1.8*(st.pos[1]+1791))**2 + (st.pos[2]-2548)**2),
        done_fn=lambda st: coin_pos(st, 20) is None and st.coins >= 97 and coin_pos(st, 57) is not None,
        max_steps=32, step_f=3, beam_w=64, label="COIN_S20",
    )
    assert sn_20 is not None
    snap_cur = sn_20; all_pads.extend(ps_20)

    # 2. Drop right next door onto RED_8 box s=56/s=57 (-780,-2155,2860) -> punch/dive/gp to break box -> c=99!
    sn_r8, ps_r8 = beam_to(
        snap_cur,
        tgt_fn=lambda st: coin_pos(st, 57) or (-780.0, -2155.0, 2860.0),
        score_fn=lambda st: -20000.0 * (1 if st.coins >= 99 else 0) + math.dist(st.pos, coin_pos(st, 57) or (-780.0, -2155.0, 2860.0)),
        done_fn=lambda st: st.coins >= 99 and coin_pos(st, 57) is None,
        max_steps=45, step_f=4, beam_w=64, label="RED_8_C99",
    )
    assert sn_r8 is not None
    snap_cur = sn_r8; all_pads.extend(ps_r8)

    # 3. Wait out 113f S5 spawn freeze
    jc.restore_mutable(jg, gj, snap_cur)
    p0 = sj.pos
    for k in range(135):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
        if k >= 90 and math.dist(sj.pos, p0) > 1.0:
            break
    out = OUT_TOOLS / "v091_k288_c99_postfreeze.m64"
    jc.save_m64(str(out), hdr90, all_pads)
    print(f"SAVED {out}! len={len(all_pads)} dur={len(all_pads)-j0}f c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)


if __name__ == "__main__":
    main()
