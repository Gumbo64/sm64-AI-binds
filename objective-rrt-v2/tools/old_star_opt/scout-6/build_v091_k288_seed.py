#!/usr/bin/env python3
"""Build ultra-fast V091 k=288 (df ~ +100f in L6A2, -374f faster than k=1400!) c=97 seed:
  1. Hit k=288 (rng=0x5e02, c_a1=58, low-water ey<=1385) via 3x gp27 + short run/crouch-slide (~+100f!).
  2. Replay exact US 7310M (dp=0.00!) through L11A1 (c_a1=58) + L11A2 through RED_8 (u=111085, c=94, S5 SPAWNED!).
  3. Wait out S5 spawn freeze (active stick!) and grab the 3 live Skeeter coins:
       s=41 (-512,-1791,2548) [right on same roof!] -> c=95
       s=120 (244,-2559,2041) [flat!] -> c=96
       s=20 (-726,-2559,1192) [flat!] -> c=97
  4. Save v091_k288_c97_seed.m64 for atlas_search (s=148 + CF76 2 coins -> 100c + S5 -> L6A2)!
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


def next_rng(r):
    if r == 0x560A: r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) & 0xFFFF if (s0 & 1) == 0 else (s1 ^ 0x8180) & 0xFFFF


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def coin_pos(sj, s):
    oa = sj.A["gObjectPool"] + s * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1): return None
    if jc.read_u32(sj.base, oa + 0x130) != 0x10: return None
    return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))


def run_macro(gj, sj, tgt, kind, n_f=4):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        ang = math.atan2(tx - mx, tz - mz)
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
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(109300): gu.step_game(up[f])
    for f in range(109300, 111600):
        gu.step_game(up[f])
        if su.level == 6 and su.area == 2 and su.action == 0x1926:
            u91_0 = f; break

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v90: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u91_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u91_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.action not in (0x0C400201, 0x04000440) and ls0.u_idx < u91_0 + 200: ls0.step_once()
    pre_wake = list(ls0.jp_pads); u_wake = ls0.u_idx
    snap_wake = jc.dump_mutable(jg, gj)

    ls_b = jc.LockstepSession(gu0, u_wake, gj, up, jp_pads_out=[], jp_gen=jg)
    paint_xyz = None
    while sj.level == 6:
        ls_b.step_once()
        if paint_xyz is None and sj.action == 0x1300: paint_xyz = sj.pos
    pads_to_as = list(ls_b.jp_pads)
    while not (sj.level == 11 and sj.area == 1): ls_b.step_once()
    base_as_pads = list(ls_b.jp_pads)[len(pads_to_as):]
    base_ent = len(pre_wake) + len(ls_b.jp_pads)
    u_ent = ls_b.u_idx
    r288 = sj.rng
    for _ in range(288): r288 = next_rng(r288)
    wdw_to_post8 = [up[f] for f in range(u_ent, 111085)]

    # Deterministic L6A2 sweep for k=288 (3x gp27 -> k=260 + tiny run/slide -> k=288!)
    px, py, pz = paint_xyz
    gp27 = [GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 25
    best_ep = None
    for ng in (2, 3):
        for dx, dy in ((127, 0), (-127, 0), (0, 127), (0, -127)):
            for rf in range(1, 14):
                for sf in range(0, 20):
                    jc.restore_mutable(jg, gj, snap_wake)
                    seq = gp27 * ng + [GamePad(0, dx, dy)] * rf + [GamePad(0x2000, dx, dy)] * sf
                    pads_l6 = []
                    ok = True
                    for p in seq:
                        gj.step_game(p); pads_l6.append(p)
                        if sj.level != 6 or sj.action == 0x1300: ok = False; break
                    if not ok: continue
                    a_u = 0; ey = None
                    for _ in range(55):
                        if sj.action == 0x1300: ey = sj.pos[1]; break
                        ddx, ddz = px - sj.pos[0], pz - sj.pos[2]
                        cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
                        cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
                        rel = math.atan2(ddx, ddz) - cy
                        sx, sy = clamp_s(127*math.sin(rel)), clamp_s(-127*math.cos(rel))
                        btn = 0x8000 if (math.hypot(ddx, ddz) < 110.0 and a_u < 1 and sj.pos[1] < 1250.0) else 0
                        if btn: a_u += 1
                        p = GamePad(btn, sx, sy); gj.step_game(p); pads_l6.append(p)
                        if sj.action == 0x1300: ey = sj.pos[1]; break
                    if ey is None or ey > 1385.0: continue
                    for _ in range(95):
                        p = GamePad(0, 0, 0); gj.step_game(p); pads_l6.append(p)
                        if sj.level == 11: break
                    if sj.level != 11 or sj.area != 2: continue
                    pads_as = []
                    for p in base_as_pads:
                        gj.step_game(p); pads_as.append(p)
                        if sj.level == 11 and sj.area == 1: break
                    if sj.level == 11 and sj.area == 1 and sj.rng == r288:
                        ep = pre_wake + pads_l6 + pads_as
                        df = len(ep) - base_ent
                        if best_ep is None or df < best_ep[0]:
                            best_ep = (df, ep, ey, (ng, dx, dy, rf, sf))
                            print(f"  HIT k=288! df={df:+d}f ey={ey:.1f} cfg={(ng, dx, dy, rf, sf)}", flush=True)
            if best_ep and best_ep[0] <= 110: break
        if best_ep and best_ep[0] <= 110: break
    assert best_ep is not None, "Failed to hit k=288!"
    df, ep, ey, cfg = best_ep

    # Replay to u=111085 (post-RED8, S5 spawned, c=94)
    jc.restore_mutable(jg, gj, snap_wake)
    for p in ep[len(pre_wake):]: gj.step_game(p)
    for p in wdw_to_post8: gj.step_game(p)
    cur_pads = list(v90) + ep + wdw_to_post8
    assert sj.coins == 94, f"c={sj.coins}"
    print(f"Post-RED8 k=288: len={len(cur_pads)} dur={len(cur_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Active stick wait out S5 spawn freeze toward s=41 (-512,-1791,2548)
    saw_f = False
    for _ in range(130):
        p0 = sj.pos
        ang = math.atan2(-512.0 - p0[0], 2548.0 - p0[2])
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(0, sx, sy); gj.step_game(p); cur_pads.append(p)
        mv = math.dist(p0, sj.pos)
        if mv < 0.01: saw_f = True
        elif saw_f and mv > 1.0: break
    snap_cur = jc.dump_mutable(jg, gj)
    # Dynamically scan the 3 live Skeeter coins (y < -1500) after freeze!
    def live_plaza_coins(st):
        out = []
        for s in range(240):
            p = coin_pos(st, s)
            if p is not None and p[1] < -1500.0:
                out.append((s, p))
        return out

    plaza = live_plaza_coins(sj)
    print(f"Post-freeze: dur={len(cur_pads)-len(v90)}f pos={tuple(round(x,1) for x in sj.pos)} plaza_coins={[(s, tuple(round(x,0) for x in p)) for s,p in plaza]}", flush=True)

    # Grab s20 -> s93 (c=96 at dur=2055f, with s9 still alive for 61f!), save seed immediately for OBRRT_GEO atlas_search!
    macros13 = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "backflip", "wallkick"]
    for sl, fb, lbl in [
        (20, (-512.0, -1791.0, 2548.0), "s20"),
        (93, (-726.0, -2559.0, 1195.0), "s93"),
    ]:
        jc.restore_mutable(jg, gj, snap_cur)
        cb = sj.coins
        print(f"  [{lbl}] start pos={tuple(round(x,0) for x in sj.pos)} coin={coin_pos(sj, sl)}", flush=True)
        beam = [(0.0, snap_cur, [])]
        solved = None
        for st in range(36):
            nxt = []
            for _, sn, ps in beam:
                for kd in macros13:
                    jc.restore_mutable(jg, gj, sn)
                    p_live = coin_pos(sj, sl) or fb
                    tgt = p_live
                    if sl == 9 and sj.pos[0] < -50.0 and sj.pos[2] < 1700.0:
                        tgt = (-90.0, -2559.0, 1860.0)
                    seg = run_macro(gj, sj, tgt, kd, n_f=4)
                    if sj.level != 11 or sj.area != 2 or sj.health < 0x100: continue
                    if coin_pos(sj, sl) is None and sj.coins > cb:
                        jc.restore_mutable(jg, gj, sn)
                        ex = []
                        for fp in seg:
                            gj.step_game(fp); ex.append(fp)
                            if coin_pos(sj, sl) is None and sj.coins > cb: break
                        solved = (jc.dump_mutable(jg, gj), ps + ex); break
                    p2 = coin_pos(sj, sl) or fb
                    yp = 2.0 * max(0.0, sj.pos[1] - (-2380.0)) if sl in (93, 9) else 0.0
                    if sl == 9 and sj.pos[0] < -50.0 and sj.pos[2] < 1700.0:
                        sc = math.dist(sj.pos, (-90.0, -2559.0, 1860.0)) + 900.0 + yp
                    else:
                        sc = math.dist(sj.pos, p2) + yp
                    sc -= 5000.0 * (sj.coins - cb)
                    nxt.append((sc, jc.dump_mutable(jg, gj), ps + seg))
                if solved: break
            if solved: break
            nxt.sort(key=lambda x: x[0])
            kept = []; seen = set()
            for sc, sn_c, ps_c in nxt:
                jc.restore_mutable(jg, gj, sn_c)
                k = (int(sj.pos[0]//140), int(sj.pos[1]//140), int(sj.pos[2]//140), sj.coins)
                if k in seen: continue
                seen.add(k); kept.append((sc, sn_c, ps_c))
                if len(kept) >= 36: break
            beam = kept
        assert solved is not None, f"Failed {lbl}"
        snap_cur, seg = solved
        cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
        print(f"  -> {lbl} (+{len(seg)}f) dur={len(cur_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    out_seed = OUT_TOOLS / "v091_k288_c97_seed.m64"
    jc.save_m64(str(out_seed), hdr90, cur_pads)
    print(f"SAVED {out_seed.name} len={len(cur_pads)} dur={len(cur_pads)-len(v90)}f c={sj.coins} (vs #294 c=97 was ~2500f!)", flush=True)


if __name__ == "__main__":
    main()
