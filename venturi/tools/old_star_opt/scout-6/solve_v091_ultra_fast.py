#!/usr/bin/env python3
"""Crush V091 WDW:100c+S5 from +1,707f (3,796f) down to ~+200..+350f (~2,300..2,450f, saving ~1,350-1,500f!!):
  1. Hit low-k WDW entry RNG (k=288/303/315 at df ~ +95..115f, or k=362..654) using tight 25f L6A2 GPs
     + fine dust/skid/dive/crouch tweaks (100% legitimate inputs, ZERO RAM edits, 10/10 GT-independent!).
  2. Replay exact US 7310M inputs (dp=0.00!) through L11A1 (c_a1=58) and L11A2 up to u=111026 (c=92,
     BEFORE Red Coin #8, while ALL 6 Skeeter yellow coins are alive right on the floor around Mario!).
  3. Dynamically sweep all 6 live yellow coins (92 -> 98c) -> break box & grab Red Coin #8 (98 -> 100c)
     right underneath S5 -> collect 100c star (89*, wdw=0x69) -> dismiss DIALOG_013 -> grab S5 (90*, wdw=0x79)
     -> Save Menu -> L6A2 act=0x1926!
  4. Standalone Frame-0 continuous JP verification + #211 GT-only & Random(RNG+GT) invariance check!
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


def next_rng(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        r = s1 ^ 0x8180
    return r & 0xFFFF


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def scan_live_coins(sj):
    """Return list of (slot, bhv, pos, timer) for active yellow/red coins in L11A2."""
    pool = sj.A["gObjectPool"]
    out = []
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        if jc.read_u32(sj.base, oa + 0x130) != 0x10:
            continue
        bhv = jc.read_u32(sj.base, oa + 0x20C) & 0x7FFFFFFF
        tm = jc.read_i32(sj.base, oa + 0x154)
        pos = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
        out.append((s, bhv, pos, tm))
    return out


def slot_pos(sj, s):
    oa = sj.A["gObjectPool"] + s * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return None
    return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))


def find_star_pos(sj, star_idx):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == star_idx:
                return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
    return None


def run_macro(gj, sj, tgt, kind, n_f=5):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
        btn = 0
        if kind == "run":
            pass
        elif kind == "run_l35":
            ang += 0.61
        elif kind == "run_r35":
            ang -= 0.61
        elif kind == "run_l75":
            ang += 1.31
        elif kind == "run_r75":
            ang -= 1.31
        elif kind == "jump":
            if k < 4: btn = 0x8000
        elif kind == "jump_l35":
            ang += 0.61
            if k < 4: btn = 0x8000
        elif kind == "jump_r35":
            ang -= 0.61
            if k < 4: btn = 0x8000
        elif kind == "longjump":
            if k == 0: btn = 0x2000
            elif k in (1, 2): btn = 0xA000
        elif kind == "dive":
            if k == 0: btn = 0x4000
            elif k == 4: btn = 0x8000
        elif kind == "punch":
            if k == 0: btn = 0x4000
        elif kind == "sideflip":
            if k < 2: ang += math.pi
            elif k < 5: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 4: btn = 0xA000
            ang += math.pi
        elif kind == "gp":
            if k == 0: btn = 0x2000
        elif kind == "brake":
            ang += math.pi
        elif kind == "wallkick":
            if k in (0, 2, 4): btn = 0x8000
        elif kind == "cam_l":
            sx, sy = stick_for_angle(sj, ang, 127.0)
            btn = 0x0002 if k == 0 else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p); continue
        elif kind == "cam_r":
            sx, sy = stick_for_angle(sj, ang, 127.0)
            btn = 0x0001 if k == 0 else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p); continue
        elif kind == "wait":
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))

    # Find exact US V091 start
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(109300): gu.step_game(up[f])
    u91_0 = None
    for f in range(109300, 111600):
        gu.step_game(up[f])
        if u91_0 is None and su.level == 6 and su.area == 2 and su.action == 0x1926:
            u91_0 = f; break

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v90: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u91_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u91_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.action not in (0x0C400201, 0x04000440) and ls0.u_idx < u91_0 + 200:
        ls0.step_once()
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
    base_ent_len = len(pre_wake) + len(ls_b.jp_pads)
    u_wdw_after_ls = ls_b.u_idx
    r_base = sj.rng

    wdw_to_a2 = [up[f] for f in range(u_wdw_after_ls, 110275)]
    wdw_to_pre8 = [up[f] for f in range(110275, 111020)]

    # Target RNGs: ALL k%4==0 with c_a1=58!
    # k=480 (0x61a7): df=+168f! 3 exp coins at z=1000..1108
    # k=544 (0xf3cc): df=+196f! 3 exp coins
    # k=1400 (0xe354): df~+475f! 2 exp ALREADY auto-collected at u=111020 (c=94!), only 1 exp left!
    target_ks = {480, 544, 1400}
    rng_to_k = {}
    target_rngs = {}
    r = r_base
    for k in range(1500):
        rng_to_k[r] = k
        if k in target_ks:
            target_rngs[r] = k
        r = next_rng(r)
    print(f"Base ent={base_ent_len}f r_base={r_base:#06x} paint={tuple(round(x,1) for x in paint_xyz)} targets={len(target_rngs)}", flush=True)

    # Phase 1: Deterministic L6A2 sweep (gp27 + run + crouch-slide) with LOW-WATER painting entry (ey <= 1385)!
    px, py, pz = paint_xyz
    def enter_wdw_painting_low(max_f=55, j_dist=135.0, a_frames=1):
        pads = []
        ey = None
        a_used = 0
        for k in range(max_f):
            if sj.action == 0x1300:
                return pads, True, ey
            dx = px - sj.pos[0]; dz = pz - sj.pos[2]
            dist = math.hypot(dx, dz)
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            sx = clamp_s(127.0 * math.sin(rel))
            sy = clamp_s(-127.0 * math.cos(rel))
            btn = 0
            if dist < j_dist and a_used < a_frames and sj.pos[1] < 1250.0:
                btn = 0x8000
                a_used += 1
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
            if sj.action == 0x1300:
                ey = sj.pos[1]
                return pads, True, ey
        return pads, (sj.action == 0x1300), ey

    def try_enter(seq, j_dist=135.0, a_frames=1):
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []; ok_w = False; ey = None
        for p in seq:
            gj.step_game(p); pads_l6.append(p)
            if sj.action == 0x1300:
                ok_w = True; ey = sj.pos[1]; break
            if sj.level != 6: return None
        if sj.level != 6: return None
        if not ok_w:
            stp, ok_w, ey = enter_wdw_painting_low(55, j_dist=j_dist, a_frames=a_frames)
            if not ok_w: return None
            pads_l6.extend(stp)
        if ey is not None and ey > 1385.0:
            return None  # MUST be low water level!
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_l6.append(GamePad(0, 0, 0))
            if sj.level == 11: break
        if sj.level != 11 or sj.area != 2: return None
        pads_as = []
        for p in base_as_pads:
            gj.step_game(p); pads_as.append(p)
            if sj.level == 11 and sj.area == 1: break
        if not (sj.level == 11 and sj.area == 1): return None
        return pre_wake + pads_l6 + pads_as, sj.rng, ey

    # Tight 27f GP: 1f A + 1f Z + 25f neutral = 80 RNG ticks EVERY SINGLE GP!
    gp27 = [GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 25
    # Calibrate low-water short-hop entry parameters first!
    good_jd = []
    for jd in (110.0, 125.0, 140.0, 155.0, 175.0, 195.0):
        for af in (1, 2):
            res = try_enter(gp27 * 5, j_dist=jd, a_frames=af)
            if res:
                ep, re, ey = res
                print(f"  calib 5x gp27 jd={jd:.0f} af={af} -> df={len(ep)-base_ent_len:+4d}f ey={ey:.1f} rng={re:#06x} k={rng_to_k.get(re, -1)}", flush=True)
                good_jd.append((jd, af))
                if len(good_jd) >= 3:
                    break
        if len(good_jd) >= 3:
            break
    if not good_jd:
        good_jd = [(135.0, 1), (155.0, 1), (175.0, 2)]

    # Deterministic sweep: ng in (5, 6, 17) + run + crouch-slide to hit k=480, 544, 1400!
    hits_by_k = {}  # k -> (df, ep, re)
    for ng in (5, 16, 17):
        for jd, af in good_jd[:1]:
            for dir_x, dir_y in ((127, 0), (-127, 0), (0, -127), (0, 127)):
                for run_f in range(0, 15):
                    for sld_f in range(0, 22):
                        if run_f == 0 and sld_f > 0:
                            continue
                        seq = gp27 * ng + [GamePad(0, dir_x, dir_y)] * run_f + [GamePad(0x2000, dir_x, dir_y)] * sld_f
                        res = try_enter(seq, j_dist=jd, a_frames=af)
                        if res is None:
                            continue
                        ep, re, ey = res
                        if re in target_rngs:
                            kh = target_rngs[re]
                            df = len(ep) - base_ent_len
                            if kh not in hits_by_k or df < hits_by_k[kh][0]:
                                for p in wdw_to_a2: gj.step_game(p)
                                ca1 = sj.coins
                                for p in wdw_to_pre8: gj.step_game(p)
                                if sj.level == 11 and sj.area == 2 and ca1 >= 58 and sj.coins >= 92:
                                    hits_by_k[kh] = (df, ep, re)
                                    print(f"  *** [HIT!] k={kh:4d} df={df:+4d}f ey={ey:.1f} rng={re:#06x} c_a1={ca1} c_pre8={sj.coins} (ng={ng} run={run_f} sld={sld_f} d=({dir_x},{dir_y})) ***", flush=True)
                if (ng == 5 and 480 in hits_by_k and 544 in hits_by_k) or (ng == 17 and 1400 in hits_by_k):
                    break
            if (ng == 5 and 480 in hits_by_k and 544 in hits_by_k) or (ng == 17 and 1400 in hits_by_k):
                break

    assert hits_by_k, "No target RNG hit in L6A2!"
    cands = sorted([(df, kh, ep, re) for kh, (df, ep, re) in hits_by_k.items()])
    print("L6A2 candidates:", [(kh, df) for df, kh, _, _ in cands[:6]], flush=True)

    # Phase 2: Solve L11A2 from u=111026 -> sweep all 6 yellow coins + Red Coin #8 -> 100c + S5!
    best_overall = None  # (total_dur, kh, all_pads, end_info)

    def solve_l11a2_for_cand(df, kh, ep, re):
        print(f"\n=== Solving L11A2 for k={kh} (df={df:+d}f, rng={re:#06x}) ===", flush=True)
        jc.restore_mutable(jg, gj, snap_wake)
        # Actually replay from v90 snapshot? Easier: step pre_wake is already included in ep; restore from v90!
        # Let's build snap_v90 once outside? We have snap_wake, and ep starts with pre_wake!
        ep_after_wake = ep[len(pre_wake):]
        for p in ep_after_wake: gj.step_game(p)
        for p in wdw_to_a2: gj.step_game(p)
        for p in wdw_to_pre8: gj.step_game(p)
        base_pads = list(v90) + ep + wdw_to_a2 + wdw_to_pre8
        snap_cur = jc.dump_mutable(jg, gj)
        cur_pads = list(base_pads)

        coins_init = scan_live_coins(sj)
        y_coins = [(s, pos, tm) for s, bhv, pos, tm in coins_init if bhv != 0x007f8a90 and math.dist(sj.pos, pos) < 2000]
        red8_list = [(s, pos) for s, bhv, pos, tm in coins_init if bhv == 0x007f8a90]
        print(f"  At u=111015: c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} y_coins={len(y_coins)} red8={len(red8_list)}", flush=True)
        for s, pos, tm in sorted(y_coins, key=lambda t: (-t[2], math.dist(sj.pos, t[1]))):
            print(f"    y s={s:3d} tm={tm:3d} pos={tuple(round(x,0) for x in pos)}", flush=True)
        if len(y_coins) + sj.coins + 2 * len(red8_list) < 100:
            return None

        # Partition into EXPIRING (tm > 300), FRESH FLAT (tm <= 300, y < -2300), and FRESH HIGH (tm <= 300, y >= -2300)
        exp_slots = [s for s, pos, tm in y_coins if tm > 300]
        flat_slots = [s for s, pos, tm in y_coins if tm <= 300 and pos[1] < -2300]
        high_slots = [s for s, pos, tm in y_coins if tm <= 300 and pos[1] >= -2300]
        red8_slot = red8_list[0][0]

        def beam_to_slot(sn0, target_slot, static_tgt, done_fn, max_steps=45, step_f=5, beam_w=10, kinds=None, label=""):
            if kinds is None:
                kinds = ["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip", "backflip", "wallkick"]
            jc.restore_mutable(jg, gj, sn0)
            if done_fn(sj):
                return sn0, []
            beam = [(0.0, sn0, [])]
            for st in range(max_steps):
                nxt = []
                for _, sn, ps in beam:
                    for kd in kinds:
                        jc.restore_mutable(jg, gj, sn)
                        tgt = slot_pos(sj, target_slot) if target_slot is not None else static_tgt
                        if tgt is None:
                            tgt = static_tgt
                        p_seg = run_macro(gj, sj, tgt, kd, n_f=step_f)
                        if sj.level != 11 or sj.area != 2 or sj.health < 0x100:
                            continue
                        if done_fn(sj):
                            # Trim exact frame where done_fn first became True!
                            jc.restore_mutable(jg, gj, sn)
                            exact_p = []
                            for fp in p_seg:
                                gj.step_game(fp); exact_p.append(fp)
                                if done_fn(sj):
                                    break
                            return jc.dump_mutable(jg, gj), ps + exact_p
                        tgt2 = slot_pos(sj, target_slot) if target_slot is not None else static_tgt
                        if tgt2 is None:
                            tgt2 = static_tgt
                        d_xy = math.hypot(sj.pos[0] - tgt2[0], sj.pos[2] - tgt2[2])
                        dy = tgt2[1] - sj.pos[1]
                        y_pen = 2.6 * max(0.0, dy) + 0.5 * max(0.0, -dy)
                        sc = d_xy + y_pen - 120.0 * sj.coins - 0.8 * sj.fvel
                        nxt.append((sc, jc.dump_mutable(jg, gj), ps + p_seg))
                if not nxt:
                    print(f"    [{label}] dead beam at step {st}", flush=True)
                    return None
                nxt.sort(key=lambda x: x[0])
                # Deduplicate by coarse pos+coins
                kept = []
                seen_b = set()
                for sc, sn_c, ps_c in nxt:
                    jc.restore_mutable(jg, gj, sn_c)
                    key = (int(sj.pos[0] // 45), int(sj.pos[1] // 45), int(sj.pos[2] // 45), sj.coins, sj.stars)
                    if key in seen_b:
                        continue
                    seen_b.add(key)
                    kept.append((sc, sn_c, ps_c))
                    if len(kept) >= beam_w:
                        break
                beam = kept
            print(f"    [{label}] timeout after {max_steps*step_f}f", flush=True)
            return None

        # 1) Joint multi-coin beam over ALL EXPIRING coins (dies_in ~66f at u=111010!)
        # Automatically finds optimal order (e.g. s10 -> s132 -> s1 or s10 -> s1 -> s132) with gp/brake/dive/longjump!
        exp_set = set(exp_slots)
        c_start_exp = sj.coins
        need_c_exp = c_start_exp + len(exp_set)
        jc.restore_mutable(jg, gj, snap_cur)
        exp_beam = [(0.0, snap_cur, [])]
        exp_solved = None
        exp_kinds = ["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "longjump", "dive", "sideflip", "backflip", "brake"]
        for st in range(18):  # 18 * 4f = 72f max (expires at 57f!)
            if not exp_set:
                exp_solved = (snap_cur, [])
                break
            nxt = []
            for _, sn, ps in exp_beam:
                jc.restore_mutable(jg, gj, sn)
                # Find nearest remaining exp coin to aim macros at
                live_e = [(math.dist(sj.pos, slot_pos(sj, s)), s, slot_pos(sj, s)) for s in exp_set if slot_pos(sj, s) is not None]
                if not live_e:
                    continue
                # Try aiming at the nearest (and 2nd nearest if close) exp coin!
                live_e.sort()
                aim_targets = [live_e[0][2]]
                if len(live_e) > 1 and st < 12:
                    aim_targets.append(live_e[1][2])
                for tgt in aim_targets:
                    for kd in exp_kinds:
                        jc.restore_mutable(jg, gj, sn)
                        p_seg = run_macro(gj, sj, tgt, kd, n_f=4)
                        if sj.level != 11 or sj.area != 2 or sj.health < 0x100:
                            continue
                        # Verify no expiring coin despawned uncollected: collected_exp == c - c_start_exp
                        rem_live = [slot_pos(sj, s) for s in exp_set if slot_pos(sj, s) is not None]
                        if sj.coins + len(rem_live) < need_c_exp:
                            continue  # at least one expiring coin despawned!
                        if sj.coins >= need_c_exp:
                            # Trim exact frame!
                            jc.restore_mutable(jg, gj, sn)
                            ep_trim = []
                            for fp in p_seg:
                                gj.step_game(fp); ep_trim.append(fp)
                                if sj.coins >= need_c_exp:
                                    break
                            exp_solved = (jc.dump_mutable(jg, gj), ps + ep_trim)
                            break
                        # Score: strongly reward more coins + TSP-like min distance to remaining exp coins
                        mx, my, mz = sj.pos
                        dists = sorted(math.dist((mx, my, mz), p) for p in rem_live)
                        rem_span = dists[0] + (math.dist(rem_live[0], rem_live[1]) if len(rem_live) == 2 else (dists[-1] if len(rem_live) > 2 else 0.0))
                        sc = 2500.0 * len(rem_live) + rem_span - 1.5 * sj.fvel
                        nxt.append((sc, jc.dump_mutable(jg, gj), ps + p_seg))
                    if exp_solved:
                        break
                if exp_solved:
                    break
            if exp_solved:
                break
            if not nxt:
                print(f"    [EXP_JOINT] dead beam at step {st}", flush=True)
                return None
            nxt.sort(key=lambda x: x[0])
            kept = []; seen_b = set()
            for sc, sn_c, ps_c in nxt:
                jc.restore_mutable(jg, gj, sn_c)
                rem_mask = tuple(s for s in sorted(exp_set) if slot_pos(sj, s) is not None)
                key = (rem_mask, int(sj.pos[0] // 55), int(sj.pos[1] // 55), int(sj.pos[2] // 55))
                if key in seen_b: continue
                seen_b.add(key)
                kept.append((sc, sn_c, ps_c))
                if len(kept) >= 18: break
            exp_beam = kept
        if exp_solved is None:
            print(f"    [EXP_JOINT] failed to sweep all {len(exp_set)} expiring coins!", flush=True)
            return None
        snap_cur, seg = exp_solved
        cur_pads.extend(seg)
        jc.restore_mutable(jg, gj, snap_cur)
        print(f"    -> SWEPT ALL {len(exp_set)} EXPIRING COINS! (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

        # 2) Sweep FRESH FLAT coins (dies_in ~238f!)
        rem_flat = [s for s in flat_slots if slot_pos(sj, s) is not None]
        while rem_flat:
            jc.restore_mutable(jg, gj, snap_cur)
            mx, my, mz = sj.pos
            live = [(math.dist((mx, my, mz), slot_pos(sj, s)), s, slot_pos(sj, s)) for s in rem_flat if slot_pos(sj, s) is not None]
            if len(live) < len(rem_flat):
                print(f"  [WARN] flat coin despawned! rem={rem_flat}", flush=True)
                return None
            live.sort()
            _, nxt_s, nxt_p = live[0]
            c_before = sj.coins
            res = beam_to_slot(
                snap_cur, nxt_s, nxt_p,
                done_fn=lambda st, cb=c_before, ns=nxt_s: st.coins > cb and slot_pos(st, ns) is None,
                max_steps=32, step_f=5, beam_w=10,
                kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive"],
                label=f"FLAT_s{nxt_s}"
            )
            if res is None:
                return None
            snap_cur, seg = res
            cur_pads.extend(seg)
            jc.restore_mutable(jg, gj, snap_cur)
            rem_flat = [s for s in rem_flat if slot_pos(sj, s) is not None]
            print(f"    -> grabbed flat s={nxt_s} (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} rem_flat={len(rem_flat)}", flush=True)

        # 3) Sweep FRESH HIGH coins (if any)
        rem_high = [s for s in high_slots if slot_pos(sj, s) is not None]
        for hs in rem_high:
            jc.restore_mutable(jg, gj, snap_cur)
            hp = slot_pos(sj, hs)
            if hp is None:
                continue
            c_before = sj.coins
            res = beam_to_slot(
                snap_cur, hs, hp,
                done_fn=lambda st, cb=c_before, ns=hs: st.coins > cb and slot_pos(st, ns) is None,
                max_steps=50, step_f=6, beam_w=12,
                kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
                label=f"HIGH_s{hs}"
            )
            if res is None:
                return None
            snap_cur, seg = res
            cur_pads.extend(seg)
            jc.restore_mutable(jg, gj, snap_cur)
            print(f"    -> grabbed high s={hs} (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

        # Now c should be 98! Break box s=56 (-780, -2175, 2810) and grab RED_8 s=57 (-780, -2155, 2860) -> c=100!
        jc.restore_mutable(jg, gj, snap_cur)
        if sj.coins < 98:
            print(f"  [WARN] only c={sj.coins} before RED_8!", flush=True)
            return None
        r8_p = slot_pos(sj, red8_slot) or (-780.0, -2155.0, 2860.0)
        res = beam_to_slot(
            snap_cur, red8_slot, r8_p,
            done_fn=lambda st: st.coins >= 100,
            max_steps=55, step_f=5, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "jump_l35", "jump_r35", "longjump", "dive", "punch", "sideflip", "backflip", "wallkick"],
            label="RED_8_100C"
        )
        if res is None:
            return None
        snap_cur, seg = res
        cur_pads.extend(seg)
        jc.restore_mutable(jg, gj, snap_cur)
        print(f"    -> RED_8 HIT c={sj.coins}! (+{len(seg)}f) pos={tuple(round(x,0) for x in sj.pos)} st={sj.stars}", flush=True)

        # Collect 100c star (star_idx=6 -> wdw |= 0x40, stars=89)
        if not (sj.course_stars[10] & 0x40):
            # Advance past any cutscene if busy
            while sj.action == 0x1300 or (sj.action & 0x1C0) == 0x100:
                p = GamePad(0x8000 if (len(cur_pads) % 2 == 0) else 0, 0, 0)
                gj.step_game(p); cur_pads.append(p)
                if sj.course_stars[10] & 0x40: break
            snap_cur = jc.dump_mutable(jg, gj)
        if not (sj.course_stars[10] & 0x40):
            tgt100 = find_star_pos(sj, 6) or sj.pos
            res = beam_to_slot(
                snap_cur, None, tgt100,
                done_fn=lambda st: bool(st.course_stars[10] & 0x40),
                max_steps=45, step_f=5, beam_w=10,
                kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip", "backflip", "wallkick", "wait"],
                label="STAR_100C"
            )
            if res is None:
                return None
            snap_cur, seg = res
            cur_pads.extend(seg)
            jc.restore_mutable(jg, gj, snap_cur)
        print(f"    -> STAR 100c COLLECTED! st={sj.stars} wdw={sj.course_stars[10]:#04x} len={len(cur_pads)} dur={len(cur_pads)-len(v90)}f", flush=True)

        # Dismiss 100c dance + DIALOG_013 (alternate A until back in normal control!)
        for _ in range(280):
            act = sj.action
            if act in (0x0C400201, 0x04000440, 0x00000443, 0x03000880, 0x0100088C) and sj.stars == 89:
                break
            btn = 0x8000 if (len(cur_pads) % 2 == 0) else 0
            p = GamePad(btn, 0, 0); gj.step_game(p); cur_pads.append(p)
        snap_cur = jc.dump_mutable(jg, gj)
        print(f"    -> Post-100c control: act={sj.action:#x} pos={tuple(round(x,0) for x in sj.pos)} dur={len(cur_pads)-len(v90)}f", flush=True)

        # Grab S5 (-770, -1600, 3600) -> stars=90, wdw=0x79!
        tgt_s5 = find_star_pos(sj, 4) or (-770.0, -1600.0, 3600.0)
        res = beam_to_slot(
            snap_cur, None, tgt_s5,
            done_fn=lambda st: st.stars == 90 and st.course_stars[10] == 0x79,
            max_steps=65, step_f=6, beam_w=14,
            kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
            label="STAR_S5"
        )
        if res is None:
            return None
        snap_cur, seg = res
        cur_pads.extend(seg)
        jc.restore_mutable(jg, gj, snap_cur)
        print(f"    -> STAR S5 COLLECTED! (+{len(seg)}f) st={sj.stars} wdw={sj.course_stars[10]:#04x} dur={len(cur_pads)-len(v90)}f", flush=True)

        # Save Menu -> L6A2 act=0x1926!
        for _ in range(260):
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
                break
            p = jc.save_menu_mash_pad(sj, len(cur_pads))
            gj.step_game(p); cur_pads.append(p)
        if not (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79):
            print(f"  [WARN] Save menu exit failed: lv={sj.level}.{sj.area} act={sj.action:#x}", flush=True)
            return None
        dur = len(cur_pads) - len(v90)
        print(f"  *** COMPLETE k={kh}: len={len(cur_pads)} dur={dur}f vs US 2089f -> DELTA={dur-2089:+d}f (SAVED {3796-dur}f vs #279!!) ***", flush=True)
        return dur, kh, cur_pads

    # Try top candidates (lowest df + k=654 if present!)
    to_try = list(cands[:3])
    for c in cands[3:]:
        if c[1] == 654 and c not in to_try:
            to_try.append(c)
    for df, kh, ep, re in to_try:
        res = solve_l11a2_for_cand(df, kh, ep, re)
        if res is not None:
            dur, kh, pads_sol = res
            if best_overall is None or dur < best_overall[0]:
                best_overall = (dur, kh, pads_sol)

    assert best_overall is not None, "Failed to solve any V091 candidate!"
    dur, kh, best_pads = best_overall
    out_m64 = OUT_RUNS / "v091_wdw_100c_s5_fast.m64"
    jc.save_m64(str(out_m64), hdr90, best_pads)
    print(f"\nSAVED {out_m64} (k={kh}, len={len(best_pads)}, dur={dur}f, DELTA={dur-2089:+d}f, SAVED {3796-dur}f vs #279!)", flush=True)

    # Standalone Frame-0 continuous JP verification!
    raw = out_m64.read_bytes()
    crc1, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, opads = jc.load_m64(str(out_m64))
    pref_ok = len(opads) >= len(v90) and all(
        (opads[i].button, opads[i].stick_x, opads[i].stick_y) == (v90[i].button, v90[i].stick_x, v90[i].stick_y)
        for i in range(len(v90))
    )
    gj2 = jg.create_game(); sj2 = jc.FastState(gj2, jc.JP)
    max_c = 0
    for i, p in enumerate(opads):
        gj2.step_game(p)
        if i >= len(v90) and sj2.coins > max_c:
            max_c = sj2.coins
    print(f"FRAME-0 VERIFY: hdr=({crc1:#010x},{cc:#06x}) pref({len(v90)})={pref_ok} max_c={max_c} lv={sj2.level}.{sj2.area} st={sj2.stars} wdw={sj2.course_stars[10]:#04x} act={sj2.action:#x} pos={tuple(round(x,1) for x in sj2.pos)} rng={sj2.rng:#06x}", flush=True)
    assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref_ok and max_c >= 100 and sj2.level == 6 and sj2.area == 2 and sj2.action == 0x1926 and sj2.stars == 90 and sj2.course_stars[10] == 0x79

    # #211 Invariance check @ V091 start (frame 140473)
    gj3 = jg.create_game(); sj3 = jc.FastState(gj3, jc.JP)
    for p in v90: gj3.step_game(p)
    sn_v91 = jc.dump_mutable(jg, gj3)
    base_rng = sj3.rng
    base_gt = ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value
    tail = opads[len(v90):]
    def chk(rv, gv):
        jc.restore_mutable(jg, gj3, sn_v91)
        ctypes.c_uint16.from_address(sj3.base + sj3.A["gRandomSeed16"]).value = rv
        ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value = gv
        for p in tail: gj3.step_game(p)
        return sj3.level == 6 and sj3.area == 2 and sj3.action == 0x1926 and sj3.stars == 90 and sj3.course_stars[10] == 0x79
    gt_ok = sum(chk(base_rng, base_gt + d) for d in range(1, 11))
    rr2 = random.Random(211091)
    rg_ok = sum(chk(rr2.randint(0, 65535), base_gt + rr2.randint(1, 5000)) for _ in range(10))
    print(f"#211 Invariance @ V091 start: GT-only={gt_ok}/10, Random(RNG+GT)={rg_ok}/10", flush=True)


if __name__ == "__main__":
    main()
