#!/usr/bin/env python3
"""Crush V081 SL:100c+S5 from 2,141f (+386f) down to ~1,850f (< +100f) via Double-Cutscene Overlap!
Key upgrades over #294 (2,141f):
  1. Tighter Moneybag harvest -> RED_6 (c=95 exact, ~-95f saved!).
  2. RED_7 (c=97 exact) -> kill Spindrift s=29 @ (3833, 1052, -5234) on the straight line east!
     Spindrift drops 3 moving yellow coins (beh=0x7f7b70), one bouncing east toward x~4300.
  3. Quick U-turn past RED_8 (4750, 1061, -5230), hit RED_8 heading west (c=97->99), then
     hit the Spindrift coin 1..4 frames later (c=99->100) -> OVERLAPS S5 & 100c cutscenes into
     ONE single 102f cutscene (skips the entire 129-frame second cutscene, net -100f!!)!
  4. Fast dive-slide + longjump down east slope to S5 (5058, 1024, -94) (~105-115f, -35f!).
"""
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

SCRATCH = ROOT / "tools/old_star_opt/scout-6"


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def scan_moneybag_coins(sj, max_d=3200.0):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    coins = []
    bags = []
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        it = jc.read_u32(sj.base, oa + 0x130)
        beh = jc.read_u32(sj.base, oa + 0x20C)
        p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
        d = math.dist((mx, my, mz), p)
        if it == 0x10 and beh == 0x7F7B70 and d < max_d:
            coins.append((d, p, s))
        elif it == 0x8000 and beh == 0x7F84B0 and d < max_d:
            bags.append((d, p, s))
    coins.sort(key=lambda t: t[0])
    bags.sort(key=lambda t: t[0])
    return coins, bags


def find_obj_pos(sj, slot, expect_it=None):
    oa = sj.A["gObjectPool"] + slot * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return None
    if expect_it is not None and jc.read_u32(sj.base, oa + 0x130) != expect_it:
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


def is_on_shell(act):
    return (act & 0x00800000) != 0 or act in (0x20810446, 0x0281089A, 0x20810447)


def run_macro(gj, sj, tgt, kind, n_f=4):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
        btn = 0
        mag = 127.0
        on_sh = is_on_shell(sj.action)
        if kind == "run": pass
        elif kind == "l25": ang += 0.44
        elif kind == "r25": ang -= 0.44
        elif kind == "l55": ang += 0.96
        elif kind == "r55": ang -= 0.96
        elif kind == "l95": ang += 1.66
        elif kind == "r95": ang -= 1.66
        elif kind == "l140": ang += 2.44
        elif kind == "r140": ang -= 2.44
        elif kind == "jump":
            if k < 3: btn = 0x8000
        elif kind == "jump_l40":
            ang += 0.70
            if k < 3: btn = 0x8000
        elif kind == "jump_r40":
            ang -= 0.70
            if k < 3: btn = 0x8000
        elif kind == "dismount":
            if on_sh and k == 0: btn = 0x2000
        elif kind == "dismount_dive":
            if on_sh and k == 0: btn = 0x2000
            elif not on_sh and k == 1: btn = 0x4000
        elif kind == "dive":
            if not on_sh:
                if k == 0: btn = 0x4000
                elif k == 3: btn = 0x8000
        elif kind == "dive_hold":
            if not on_sh and k == 0: btn = 0x4000
        elif kind == "rollout":
            if not on_sh and k == 0: btn = 0x8000
        elif kind == "longjump":
            if not on_sh:
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
        elif kind == "longjump_l20":
            ang += 0.35
            if not on_sh:
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
        elif kind == "longjump_r20":
            ang -= 0.35
            if not on_sh:
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
        elif kind == "jump_gp":
            if not on_sh:
                if k == 0: btn = 0x8000
                elif k == 2: btn = 0x2000
        elif kind == "wait":
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
        sx, sy = stick_for_angle(sj, ang, mag)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr80, v80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))

    gu = ug.create_game()
    for f in range(100626): gu.step_game(up[f])
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v80: gj.step_game(p)

    ls = jc.LockstepSession(gu, 100626, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6: ls.step_once()
    all_pads = list(v80) + list(ls.jp_pads)
    u_as = ls.u_idx
    snap_as = jc.dump_mutable(jg, gj)
    ls2 = jc.LockstepSession(gu, u_as, gj, up, jp_pads_out=[], jp_gen=jg)
    while not (sj.level == 10 and sj.area == 1): ls2.step_once()
    u_sl = ls2.u_idx

    jc.restore_mutable(jg, gj, snap_as)
    w_as = 11
    for _ in range(25 + w_as):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    p = GamePad(0x8000, 0, 0); gj.step_game(p); all_pads.append(p)
    p = GamePad(0x1000, -128, 0); gj.step_game(p); all_pads.append(p)
    for k in range(25):
        p = GamePad(0x0004 if k >= 15 else 0, 0, 0); gj.step_game(p); all_pads.append(p)
        if sj.level == 10 and sj.area == 1: break
    for f in range(u_sl, 101685):
        p = up[f]; gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"Start @ u=101685: dur=+{len(all_pads)-len(v80)}f c={sj.coins}", flush=True)

    RED_BEH = None
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x10:
            b = jc.read_u32(sj.base, oa + 0x20C)
            if b not in (0x7F7B70, 0x7F5380):
                RED_BEH = b; break
    assert RED_BEH is not None

    def get_reds(st):
        pl = st.A["gObjectPool"]; mx, my, mz = st.pos; out = []
        for s in range(240):
            oa = pl + s * 0x260
            if not (jc.read_u16(st.base, oa + 0x74) & 1): continue
            if jc.read_u32(st.base, oa + 0x130) == 0x10 and jc.read_u32(st.base, oa + 0x20C) == RED_BEH:
                p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
                out.append((math.dist((mx, my, mz), p), p, s))
        out.sort(key=lambda t: t[0])
        return out

    init_reds = get_reds(sj)
    red6_pos = init_reds[0][1]

    # Cache MB+RED6+RED7 checkpoint so tweaks to Spindrift/Overlap run in 5s instead of 50s!
    ckpt_r7 = SCRATCH / "v081_r7_c97_ckpt.m64"
    if ckpt_r7.exists():
        _, all_pads = jc.load_m64(str(ckpt_r7))
        gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
        for p in all_pads: gj.step_game(p)
        snap_cur = jc.dump_mutable(jg, gj)
        reds = get_reds(sj)
        r8_pos = reds[0][1]
        print(f"Loaded RED_7 ckpt {ckpt_r7}: dur=+{len(all_pads)-len(v80)}f c={sj.coins} reds={len(reds)} pos={tuple(round(x) for x in sj.pos)}", flush=True)
    else:
        # Step 1: Moneybag harvest -> RED_6 with c == 95 EXACT! (So RED_7 -> 97, RED_8 -> 99, Spindrift coin -> 100!)
        mb_macros = ["run", "l25", "r25", "l55", "r55", "l95", "r95", "l140", "r140", "jump", "jump_l40", "jump_r40"]

        def mb_target(st, cs, bgs):
            if st.coins >= 93:
                reds = get_reds(st)
                return reds[0][1] if reds else red6_pos
            need_more = (st.coins < 76) or ((st.coins + len(cs)) < 107)
            if need_more and bgs and bgs[0][0] < 950.0 and st.coins < 76:
                return bgs[0][1]
            pts = [p for _, p, _ in cs] + ([p for _, p, _ in bgs] * 3 if need_more else [])
            if not pts: return red6_pos
            best_p = pts[0]; best_s = -1e9
            east_w = 0.0 if st.coins < 75 else (0.30 if st.coins < 87 else 0.75)
            for d, p, _ in (cs[:36] + (bgs[:10] if need_more else [])):
                n_near = sum(1 for q in pts if abs(p[0] - q[0]) + abs(p[2] - q[2]) < 520.0)
                s = n_near * 240.0 - d + east_w * (p[0] + 2500.0)
                if s > best_s: best_s = s; best_p = p
            return best_p

        jc.restore_mutable(jg, gj, snap_cur)
        beam = [(0.0, snap_cur, [])]
        sn_red6 = None; ps_red6 = None
        for step in range(85):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                cs, bgs = scan_moneybag_coins(sj)
                tgt = mb_target(sj, cs, bgs)
                for mk in mb_macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=4)
                    if sj.level != 10 or sj.area != 1 or not is_on_shell(sj.action): continue
                    reds = get_reds(sj)
                    if len(reds) <= 2 and sj.coins == 95:
                        print(f"  [MB+RED6] DONE at step={step+1} (+{(step+1)*4}f, total +{len(all_pads)-len(v80)+(step+1)*4}f)! c={sj.coins} pos={tuple(round(x) for x in sj.pos)} fv={sj.fvel:.1f}", flush=True)
                        sn_red6 = jc.dump_mutable(jg, gj); ps_red6 = pa + ps; break
                    if len(reds) <= 2 and sj.coins != 95: continue
                    if sj.coins > 95: continue
                    cs2, bgs2 = scan_moneybag_coins(sj)
                    d_r6 = math.dist(sj.pos, red6_pos)
                    if sj.coins >= 93:
                        sc = -800.0 * 93 - 18000.0 + 1.8 * d_r6 - 6.0 * sj.fvel
                    else:
                        d_near = (bgs2[0][0] if (bgs2 and bgs2[0][0] < 900.0 and sj.coins < 76) else (cs2[0][0] if cs2 else 1200.0))
                        near_cnt = sum(1 for d, _, _ in cs2 if d < 750.0) + (4 * sum(1 for d, _, _ in bgs2 if d < 750.0) if sj.coins < 76 else 0)
                        east_cost = (0.0 if sj.coins < 73 else (0.25 if sj.coins < 85 else 0.70)) * d_r6
                        sc = -820.0 * sj.coins - 200.0 * min(len(cs2), 110) - 35.0 * near_cnt + 0.5 * d_near + east_cost - 8.0 * max(0.0, sj.fvel)
                    gk = (int(sj.pos[0] // 140), int(sj.pos[2] // 140), sj.coins // 2 if sj.coins < 89 else sj.coins, len(reds))
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
                if sn_red6 is not None: break
            if sn_red6 is not None: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 56: break
            if not beam: break
            if (step + 1) % 8 == 0:
                jc.restore_mutable(jg, gj, beam[0][1])
                cs_b, bgs_b = scan_moneybag_coins(sj)
                print(f"  [MB+RED6] step={step+1:2d} (+{(step+1)*4:3d}f) c={sj.coins:2d} live_c={len(cs_b):2d} live_b={len(bgs_b):2d} pos={tuple(round(x) for x in sj.pos)}", flush=True)

        assert sn_red6 is not None
        snap_cur = sn_red6; all_pads.extend(ps_red6)

        jc.restore_mutable(jg, gj, snap_cur)
        reds = get_reds(sj)
        r7_pos = reds[0][1]; r8_pos = reds[1][1]
        shell_fast = ["run", "l25", "r25", "l55", "r55", "jump", "jump_l40", "jump_r40"]
        # Step 2: RED_7 on shell (c=95 -> c=97 exact!)
        beam = [(0.0, snap_cur, [])]
        sn_r7 = None; ps_r7 = None
        for step in range(30):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                for mk in shell_fast:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, r7_pos, mk, n_f=3)
                    if sj.level != 10 or sj.area != 1 or not is_on_shell(sj.action): continue
                    if len(get_reds(sj)) == 1 and sj.coins == 97:
                        print(f"  [RED_7] DONE at step={step+1} (+{(step+1)*3}f, total +{len(all_pads)-len(v80)+(step+1)*3}f)! c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        sn_r7 = jc.dump_mutable(jg, gj); ps_r7 = pa + ps; break
                    if sj.coins > 97: continue
                    sc = math.dist(sj.pos, r7_pos) - 2.0 * sj.fvel
                    gk = (int(sj.pos[0]//140), int(sj.pos[2]//140), sj.coins)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
                if sn_r7 is not None: break
            if sn_r7 is not None: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 36: break
        assert sn_r7 is not None
        snap_cur = sn_r7; all_pads.extend(ps_r7)
        jc.save_m64(str(ckpt_r7), hdr80, all_pads)
        print(f"Saved RED_7 ckpt -> {ckpt_r7}", flush=True)

    shell_fast = ["run", "l25", "r25", "l55", "r55", "jump", "jump_l40", "jump_r40"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, macros_use, max_steps=60, step_f=4, beam_w=40, label="b"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(score_fn(sj), cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                tgt = tgt_fn(sj)
                for mk in macros_use:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=step_f)
                    if sj.level != 10 or sj.area != 1: continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f, total +{len(all_pads)-len(v80)+(step+1)*step_f}f)! c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)} fv={sj.fvel:.1f} act={sj.action:#x}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0] // 140), int(sj.pos[1] // 140), int(sj.pos[2] // 140), sj.coins, sj.stars, 1 if is_on_shell(sj.action) else 0)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= beam_w: break
            if not beam: break
            if (step + 1) % 12 == 0:
                jc.restore_mutable(jg, gj, beam[0][1])
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)} fv={sj.fvel:.1f} act={sj.action:#x}", flush=True)
        return None, None

    # Step 3: Kill Spindrift s=29 @ ~(3833, 1052, -5234) on a frame whose coin rockets STRAIGHT EAST toward RED_8!
    def spindrift_coins(st):
        pl = st.A["gObjectPool"]; out = []
        for s in range(240):
            oa = pl + s * 0x260
            if not (jc.read_u16(st.base, oa + 0x74) & 1): continue
            if jc.read_u32(st.base, oa + 0x130) == 0x10 and jc.read_u32(st.base, oa + 0x20C) != RED_BEH:
                p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
                if p[0] > 3200 and p[2] < -4200:
                    # Also read oVelX (0xAC), oVelZ (0xB4) -> project 55f forward toward RED_8!
                    vx = struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xAC)))[0]
                    vz = struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xB4)))[0]
                    out.append((p[0], p, s, vx, vz))
        out.sort(key=lambda t: -t[0])
        return out

    def has_east_rocket_coin(st):
        cs = spindrift_coins(st)
        if len(cs) < 2: return False
        for _, p, s, vx, vz in cs:
            # Coin moving strongly east (+x >= 7.0 u/f) and staying close to RED_8's z (-5230)!
            pred_z = p[2] + vz * 45.0
            if vx >= 6.8 and -5480.0 <= pred_z <= -4980.0:
                return True
        return False

    sn_sp, ps_sp = beam_to(
        snap_cur,
        tgt_fn=lambda st: find_obj_pos(st, 29, 0x8000) or (3833.0, 1052.0, -5234.0),
        score_fn=lambda st: (
            (25000.0 if st.coins > 97 or not is_on_shell(st.action) else 0.0)
            + (25000.0 if (len(spindrift_coins(st)) >= 2 and not has_east_rocket_coin(st)) else 0.0)
            + (0.0 if has_east_rocket_coin(st) else math.dist(st.pos, find_obj_pos(st, 29, 0x8000) or (3833.0, 1052.0, -5234.0)))
            + 6.0 * max(0.0, st.pos[0] - 4050.0)
            - 2.0 * st.fvel
        ),
        done_fn=lambda st: has_east_rocket_coin(st) and st.coins == 97 and is_on_shell(st.action),
        macros_use=shell_fast + ["l95", "r95"], max_steps=42, step_f=2, beam_w=56, label="KILL_SPINDRIFT_EAST",
    )
    assert sn_sp is not None, "KILL_SPINDRIFT_EAST failed!"
    snap_cur = sn_sp; all_pads.extend(ps_sp)

    jc.restore_mutable(jg, gj, snap_cur)
    sc0 = spindrift_coins(sj)
    print(f"After Spindrift kill: pos={tuple(round(x) for x in sj.pos)} sp_coins={[(s, tuple(round(v) for v in p), round(vx,1), round(vz,1)) for _, p, s, vx, vz in sc0]}", flush=True)

    # Step 4: Swing just past RED_8 on ground (avoiding RED_8!), dismount shell -> dive/longjump WEST
    # straight through RED_8 (c=97->99) into rocket coin 200 (c=99->100) within 1..4 frames!!
    sn_turn, ps_turn = beam_to(
        snap_cur,
        tgt_fn=lambda st: (5100.0, 1065.0, -5150.0),
        score_fn=lambda st: (
            (30000.0 if (st.coins != 97 or len(get_reds(st)) != 1) else 0.0)
            + math.dist(st.pos, (5100.0, 1065.0, -5150.0))
            + 2.0 * max(0.0, st.pos[1] - 1140.0)
            + (4500.0 if math.dist(st.pos, r8_pos) < 260.0 else 0.0)
        ),
        done_fn=lambda st: st.coins == 97 and len(get_reds(st)) == 1 and st.pos[0] > 4980.0 and st.pos[1] < 1160.0,
        macros_use=shell_fast + ["l95", "r95", "dismount", "dismount_dive"], max_steps=28, step_f=2, beam_w=44, label="SWING_EAST",
    )
    assert sn_turn is not None, "SWING_EAST failed!"
    snap_cur = sn_turn; all_pads.extend(ps_turn)
    jc.restore_mutable(jg, gj, snap_cur)
    sc1 = spindrift_coins(sj)
    print(f"After SWING_EAST: pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x} sp_coins={[(s, tuple(round(v) for v in p), round(vx,1), round(vz,1)) for _, p, s, vx, vz in sc1]}", flush=True)

    # Now turn WEST (prefer dismounting shell so we turn around in 2f and approach RED_8 at fv=48..60 west!)
    # Hit RED_8 (c=97->99) and hit Spindrift coin (c=99->100) within 1..4 frames!
    jc.restore_mutable(jg, gj, snap_cur)
    ov_macros = ["run", "l25", "r25", "l55", "r55", "dismount", "dismount_dive", "dive", "dive_hold", "rollout", "longjump", "jump"]
    beam = [(0.0, snap_cur, [], -1)]  # (score, snap, pads, r8_step)
    sn_ov = None; ps_ov = None
    for step in range(45):
        cands = []; seen_g = set()
        for _, sn, pa, r8_f in beam:
            jc.restore_mutable(jg, gj, sn)
            sc_now = spindrift_coins(sj)
            east_c = sc_now[0][1] if sc_now else (4380.0, 1065.0, -5180.0)
            # Aim slightly through RED_8 toward east_c when RED_8 is still alive!
            tgt = east_c if len(get_reds(sj)) == 0 else r8_pos
            for mk in ov_macros:
                jc.restore_mutable(jg, gj, sn)
                nf = 2
                ps = []
                r8_new = r8_f
                hit_ov = False
                for kf in range(nf):
                    p_one = run_macro(gj, sj, tgt, mk, n_f=1)
                    ps.extend(p_one)
                    if r8_new < 0 and len(get_reds(sj)) == 0:
                        r8_new = len(pa) + len(ps)
                    if r8_new >= 0 and sj.coins >= 100:
                        dt_ov = (len(pa) + len(ps)) - r8_new
                        if 1 <= dt_ov <= 8:
                            hit_ov = True
                            break
                if sj.level != 10 or sj.area != 1: continue
                if hit_ov:
                    sn_hit = jc.dump_mutable(jg, gj)
                    for _ in range(112): gj.step_game(GamePad(0, 0, 0))
                    s4 = find_star(sj, 4); s6 = find_star(sj, 6)
                    if s4 is not None and s6 is not None:
                        print(f"  [DOUBLE_OVERLAP] JACKPOT at step={step+1} (+{len(pa)+len(ps)}f, dt_ov={dt_ov}f, total +{len(all_pads)-len(v80)+len(pa)+len(ps)}f)! BOTH s4={tuple(round(x) for x in s4)} AND s6={tuple(round(x) for x in s6)}!!", flush=True)
                        sn_ov = sn_hit; ps_ov = pa + ps
                        break
                    else:
                        print(f"  [DOUBLE_OVERLAP] hit dt_ov={dt_ov}f but s4={s4} s6={s6}", flush=True)
                        continue
                if len(get_reds(sj)) == 1 and sj.coins > 97: continue
                if r8_new >= 0 and (len(pa) + len(ps)) - r8_new > 8: continue
                sc_2 = spindrift_coins(sj)
                ec2 = sc_2[0][1] if sc_2 else (4380.0, 1065.0, -5180.0)
                if len(get_reds(sj)) == 0:
                    sc = -25000.0 + 3.0 * math.dist(sj.pos, ec2) - 8.0 * sj.fvel
                else:
                    d_r8 = math.dist(sj.pos, r8_pos)
                    # Stay ON SHELL (fv=64 u/f -> 256u in 4f + 160u hitboxes = 416u reach!!)
                    sh_pen = -300.0 if is_on_shell(sj.action) else 400.0
                    x_pen = 2.0 * max(0.0, sj.pos[0] - 5650.0) + (2000.0 if sj.pos[0] < r8_pos[0] - 60 else 0.0)
                    # Orbit around (5300, 1065, -5200) at full shell speed until ec2 reaches x>=4400, then rocket west!
                    if ec2[0] < 4400.0:
                        sc = math.dist(sj.pos, (5300.0, 1065.0, -5200.0)) + sh_pen - 8.0 * max(0.0, sj.fvel)
                    else:
                        sc = d_r8 + sh_pen + x_pen - 10.0 * max(0.0, sj.fvel)
                gk = (int(sj.pos[0] // 70), int(sj.pos[2] // 70), len(get_reds(sj)), sj.coins, 1 if is_on_shell(sj.action) else 0, int(sj.fvel // 15))
                cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps, r8_new))
            if sn_ov is not None: break
        if sn_ov is not None: break
        cands.sort(key=lambda t: t[0])
        beam = []
        n0 = n1 = 0
        for sc, gk, sn, pa, r8_new in cands:
            if gk in seen_g: continue
            if r8_new >= 0:
                if n0 >= 24: continue
                n0 += 1
            else:
                if n1 >= 44: continue
                n1 += 1
            seen_g.add(gk); beam.append((sc, sn, pa, r8_new))
            if len(beam) >= 68: break
        if not beam: break
        if (step + 1) % 8 == 0:
            jc.restore_mutable(jg, gj, beam[0][1])
            sc_b = spindrift_coins(sj)
            ec_b = tuple(round(v) for v in sc_b[0][1]) if sc_b else None
            print(f"  [DOUBLE_OVERLAP] step={step+1:2d} c={sj.coins} reds={len(get_reds(sj))} pos={tuple(round(x) for x in sj.pos)} fv={sj.fvel:.1f} sh={int(is_on_shell(sj.action))} east_c={ec_b}", flush=True)

    assert sn_ov is not None, "DOUBLE_OVERLAP failed!"
    snap_cur = sn_ov; all_pads.extend(ps_ov)

    # Step 5: Advance through the SINGLE 102f combined cutscene!
    jc.restore_mutable(jg, gj, snap_cur)
    frozen = []
    for kf in range(120):
        p_prev = sj.pos
        p = GamePad(0, 0, 0); gj.step_game(p); frozen.append(p)
        if kf >= 85 and (math.dist(sj.pos, p_prev) > 0.1 or find_star(sj, 6) is not None):
            frozen.pop(); break
    jc.restore_mutable(jg, gj, snap_cur)
    for p in frozen: gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After SINGLE combined freeze (+{len(frozen)}f, total +{len(all_pads)-len(v80)}f): st={sj.stars} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} s100={find_star(sj,6)} s4={find_star(sj,4)}", flush=True)

    # Step 6: Grab 100c star (shell-jump straight up into s100 OR dismount+jump right underneath!)
    if sj.stars < 81:
        s100_macros = ["run", "l25", "r25", "l95", "r95", "l140", "r140", "jump", "jump_l40", "jump_r40", "jump_gp", "dismount", "wait"]
        sn_100, ps_100 = beam_to(
            snap_cur,
            tgt_fn=lambda st: find_star(st, 6) or (st.pos[0], st.pos[1] + 240.0, st.pos[2]),
            score_fn=lambda st: -30000.0 * (1 if st.stars >= 81 else 0) + math.dist(st.pos, find_star(st, 6) or (st.pos[0], st.pos[1] + 240.0, st.pos[2])),
            done_fn=lambda st: st.stars >= 81,
            macros_use=s100_macros, max_steps=35, step_f=2, beam_w=48, label="STAR_100C",
        )
        assert sn_100 is not None
        snap_cur = sn_100; all_pads.extend(ps_100)

    # Wait out 100c dance + DIALOG_013 (~115f!)
    jc.restore_mutable(jg, gj, snap_cur)
    ds = len(all_pads)
    for kd in range(200):
        p = GamePad(0x8000 if (kd % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.action in (0x0C400201, 0x04000440, 0x0100088C):
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After 100c dance+DIALOG_013 ({len(all_pads)-ds}f, total +{len(all_pads)-len(v80)}f): st={sj.stars} sl={sj.course_stars[9]:#04x} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)

    # Step 7: Fast dive-slide + longjump straight south down east slope to S5 (5058, 1024, -94)!
    S5 = (5058.0, 1024.0, -94.0)
    s5_macros = ["run", "l25", "r25", "dive", "dive_hold", "rollout", "longjump", "longjump_l20", "longjump_r20", "jump"]
    sn_s5, ps_s5 = beam_to(
        snap_cur,
        tgt_fn=lambda st: find_star(st, 4) or S5,
        score_fn=lambda st: (
            -40000.0 * (1 if st.stars >= 82 else 0)
            + math.dist(st.pos, find_star(st, 4) or S5)
            - 5.0 * st.fvel
            + 1.5 * max(0.0, 4200.0 - st.pos[0])
            + 1.5 * max(0.0, st.pos[0] - 5350.0)
        ),
        done_fn=lambda st: st.stars >= 82,
        macros_use=s5_macros, max_steps=50, step_f=4, beam_w=56, label="STAR_S5",
    )
    assert sn_s5 is not None, "STAR_S5 failed!"
    snap_cur = sn_s5; all_pads.extend(ps_s5)

    # Step 8: Star dance + Save Menu -> L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(520):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break

    dur = len(all_pads) - len(v80)
    print(f"\nV081 DOUBLE-OVERLAP DONE!! len={len(all_pads)} dur={dur}f vs US 1755f -> DELTA={dur-1755:+d}f (SAVED {2141-dur}f vs #294, {2774-dur}f vs #279!)", flush=True)
    print(f"  exit: lv={sj.level}.{sj.area} st={sj.stars} sl={sj.course_stars[9]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 82 and sj.course_stars[9] == 0x50

    out_m64 = SCRATCH / "v081_ultra_seed.m64"
    jc.save_m64(str(out_m64), hdr80, all_pads)
    print(f"Saved -> {out_m64}", flush=True)


if __name__ == "__main__":
    main()
