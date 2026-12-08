#!/usr/bin/env python3
"""Solve V062 JRB:100c+S4 (<= +28f!) + V063 JRB:S2 (+0f!) on chain/v061.m64 using 99c seed 0x764b (df=+21f)
with smooth distance-to-coin-163 gradient micro-detour on the flat floor u=78399..78441 (+2..+6f -> total <= +27f!).
"""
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


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} (dur={u62_1-u62_0}f), US V063: {u62_1}..{u63_1} (dur={u63_1-u62_1}f)", flush=True)

    # Record US targets at u1=78441, u2=78489, u3=78534 (water) + u4=78640 (mid-swim) + pitch!
    u1, u2, u3, u4 = 78441, 78489, 78534, 78640
    def m_pitch(st): return jc.read_i16(st.base, st.A["gMarioStates"] + 0x2C)
    gu_r = ug.create_game(); su_r = jc.FastState(gu_r, jc.US)
    for f in range(u1): gu_r.step_game(up[f])
    t_pos, t_vel, t_fv, t_yaw, t_act = su_r.pos, su_r.vel, su_r.fvel, su_r.yaw, su_r.action
    for f in range(u1, u2): gu_r.step_game(up[f])
    t2_pos, t2_vel, t2_fv, t2_yaw, t2_act = su_r.pos, su_r.vel, su_r.fvel, su_r.yaw, su_r.action
    u2_cam = jc.read_i16(su_r.base, (jc.read_u32(su_r.base, su_r.A["gCamera"]) & 0x7FFFFFFF) + 0x02)
    u_ref3 = {}
    for f in range(u2, u4 + 5):
        uc = jc.read_i16(su_r.base, (jc.read_u32(su_r.base, su_r.A["gCamera"]) & 0x7FFFFFFF) + 0x02)
        u_ref3[f] = (su_r.pos, su_r.vel, su_r.fvel, su_r.yaw, su_r.action, uc, m_pitch(su_r))
        if f == u3:
            t3_pos, t3_vel, t3_fv, t3_yaw, t3_act, _, t3_pitch = u_ref3[f]
        if f == u4:
            t4_pos, t4_vel, t4_fv, t4_yaw, t4_act, _, t4_pitch = u_ref3[f]
            snap_u4 = jc.dump_mutable(ug, gu_r)
        gu_r.step_game(up[f])
    print(f"US @ u2={u2}: pos={tuple(round(v,1) for v in t2_pos)} fv={t2_fv:.1f} cam={u2_cam} act={t2_act:#x}", flush=True)
    print(f"US @ u3={u3}: pos={tuple(round(v,1) for v in t3_pos)} fv={t3_fv:.1f} pitch={t3_pitch} act={t3_act:#x}", flush=True)
    print(f"US @ u4={u4}: pos={tuple(round(v,1) for v in t4_pos)} fv={t4_fv:.1f} pitch={t4_pitch} act={t4_act:#x}", flush=True)

    # Reconstruct exact L6A1 prefix for 0x764b (and ALSO check if an even faster <= +20f seed has coin < 450u!)
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u62_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u62_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while ls0.u_idx < 77629: ls0.step_once()
    pre_wake_pads = list(ls0.jp_pads)
    snap_wake = jc.dump_mutable(jg, gj)
    ls_b = jc.LockstepSession(gu0, 77629, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6: ls_b.step_once()
    base_pre_len = len(pre_wake_pads) + len(ls_b.jp_pads)

    def enter_jrb_act2(delay_f):
        pads_a = [GamePad(0, 0, 0)] * 15 + [GamePad(0, 127, 0)] + [GamePad(0, 0, 0)] * (10 + delay_f)
        for p in pads_a: gj.step_game(p)
        for k in range(30):
            p = GamePad(0x8000 if k == 0 else 0, 0, 0)
            gj.step_game(p); pads_a.append(p)
            if sj.level == 12 and sj.area == 1: return pads_a, True
        return pads_a, False

    def steer_into_painting(max_f=34):
        pads = []; jumped = False
        for k in range(max_f):
            if sj.action == 0x1300: return pads, True
            dx = 4340.0 - sj.pos[0]; dz = -230.0 - sj.pos[2]
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            sx = int(round(127.0 * math.sin(rel))); sy = int(round(-127.0 * math.cos(rel)))
            btn = 0
            if sj.pos[0] > 4100.0 and sj.pos[1] < 312.0 and not jumped:
                if sj.fvel > 12.0 and k >= 1: btn = 0x2000; jumped = True
                else: btn = 0x8000
            elif jumped and sj.action == 0x4808459: btn = 0x8000
            elif sj.pos[0] > 4170.0 and sj.pos[1] < 312.0: btn = 0x8000
            p = GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))
            gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

    # Re-generate exact same prefixes from seed 6299 to recover 0x764b entry_pads cleanly!
    rr = random.Random(6299)
    prefixes = [[GamePad(0, 0, 0)] * w for w in range(21)]
    dirs = [(-50, 118), (50, -118), (118, 50), (-118, -50), (0, 127), (0, -127), (127, 0), (-127, 0)]
    for _ in range(3000):
        seq = [GamePad(0, 0, 0)] * rr.randint(0, 10)
        for _s in range(rr.choice([1, 2, 3])):
            if len(seq) >= 18: break
            kind = rr.choice(["walk", "dive", "crouch_slide", "jump", "punch", "idle", "skid"])
            sx, sy = rr.choice(dirs)
            dur = rr.randint(1, min(6, 19 - len(seq)))
            if kind == "idle": seq.extend([GamePad(0, 0, 0)] * dur)
            elif kind == "walk": seq.extend([GamePad(0, sx, sy)] * dur)
            elif kind == "dive": seq.append(GamePad(0x4000, sx, sy)); seq.extend([GamePad(0, sx, sy)] * (dur - 1))
            elif kind == "crouch_slide": seq.extend([GamePad(0x2000, sx, sy)] * dur)
            elif kind == "jump": seq.append(GamePad(0x8000, sx, sy)); seq.extend([GamePad(0, sx, sy)] * (dur - 1))
            elif kind == "punch": seq.append(GamePad(0x4000, 0, 0)); seq.extend([GamePad(0, 0, 0)] * (dur - 1))
            elif kind == "skid":
                d1 = max(1, dur // 2)
                seq.extend([GamePad(0, sx, sy)] * d1); seq.extend([GamePad(0, -sx, -sy)] * (dur - d1))
        prefixes.append(seq)
    prefixes.sort(key=len)

    entry_764b = None; df_764b = None
    for pref in prefixes:
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []; early_warp = False
        for p in pref:
            gj.step_game(p); pads_l6.append(p)
            if sj.action == 0x1300: early_warp = True; break
            if sj.level != 6: break
        if sj.level != 6: continue
        if not early_warp:
            st_pads, ok = steer_into_painting(max_f=34)
            if not ok: continue
            pads_l6.extend(st_pads)
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_l6.append(GamePad(0, 0, 0))
            if sj.level == 12: break
        if sj.level != 12 or sj.area != 2: continue
        w_act = 0 if ((sj.gt + 44) & 1) == 0 else 1
        pa, ok_a = enter_jrb_act2(w_act)
        if not ok_a: continue
        if sj.rng == 0x764b:
            entry_764b = pre_wake_pads + pads_l6 + pa
            df_764b = len(entry_764b) - (base_pre_len + 44)
            print(f"Recovered 0x764b entry! df_entry={df_764b:+d}f gt={sj.gt}", flush=True)
            break
    assert entry_764b is not None

    # Advance to u0 = 78399 (c=56 on flat floor right before curving toward coin 163 @ (3584,-2966,-5814)!)
    u0 = 78399
    gj_n = jg.create_game(); sj_n = jc.FastState(gj_n, jc.JP)
    for p in v61: gj_n.step_game(p)
    for p in entry_764b: gj_n.step_game(p)
    pre_n = [up[f] for f in range(77767, u0)]
    for p in pre_n: gj_n.step_game(p)
    snap_n = jc.dump_mutable(jg, gj_n)
    print(f"At u0={u0}: c={sj_n.coins} pos={tuple(round(v,1) for v in sj_n.pos)} act={sj_n.action:#x}", flush=True)

    # Smooth 2-stage ES: Stage A grabs coin 163 (c>=57) via smooth min-dist gradient + relocks to u1=78441!
    def eval_detour(seq):
        jc.restore_mutable(jg, gj_n, snap_n)
        min_d_coin = 9999.0
        for p in seq:
            gj_n.step_game(p)
            if sj_n.coins < 57:
                a = sj_n.A["gObjectPool"] + 163 * jc.OBJECT_SIZE
                if jc.read_u16(sj_n.base, a + 0x74) & 1:
                    cx, cy, cz = jc.read_f32(sj_n.base, a+0xA0), jc.read_f32(sj_n.base, a+0xA4), jc.read_f32(sj_n.base, a+0xA8)
                    d = math.dist(sj_n.pos, (cx, cy, cz))
                    if d < min_d_coin: min_d_coin = d
        c_pen = 0.0 if sj_n.coins >= 57 else (2500.0 + min_d_coin * 6.0)
        dp = math.dist(sj_n.pos, t_pos)
        dv = math.dist(sj_n.vel, t_vel)
        dfv = abs(sj_n.fvel - t_fv)
        dy = abs(((sj_n.yaw - t_yaw + 32768) % 65536) - 32768) / 200.0
        apen = 800.0 if sj_n.action != t_act else 0.0
        return c_pen + dp * 4.0 + dv * 4.0 + dfv * 6.0 + dy + apen, sj_n.coins, dp, min_d_coin

    solved = None
    for extra_f in (4,):
        # Stage 1: u=78399 -> u1=78441 (grab coin 163 -> c=57 + arrive near u1 with fv >= 46!)
        raw = [up[f] for f in range(u0, u1)]
        base_w = raw[:18] + [raw[18]] * extra_f + raw[18:]
        L_w = len(base_w)
        best_w = list(base_w); bsc, bc, bdp, bmd = eval_detour(best_w)
        r2 = random.Random(76400 + extra_f * 13)
        for gi in range(130):
            rad = max(2, int(55 * (0.95 ** gi)))
            for _ in range(35):
                cand = list(best_w)
                if r2.random() < 0.45:
                    k0 = r2.randrange(L_w - 1)
                    blen = r2.randint(2, min(7, L_w - k0))
                    dsx = r2.randint(-rad, rad); dsy = r2.randint(-rad, rad)
                    for kk in range(k0, k0 + blen):
                        p = cand[kk]
                        cand[kk] = GamePad(p.button, max(-127, min(127, p.stick_x + dsx)), max(-127, min(127, p.stick_y + dsy)))
                else:
                    for _m in range(r2.choice([1, 2])):
                        kk = r2.randrange(L_w)
                        p = cand[kk]
                        btn = p.button
                        if r2.random() < 0.03: btn ^= r2.choice([0x8000, 0x4000])
                        cand[kk] = GamePad(btn, max(-127, min(127, p.stick_x + r2.randint(-rad, rad))), max(-127, min(127, p.stick_y + r2.randint(-rad, rad))))
                sc, c_, d_, md_ = eval_detour(cand)
                if sc < bsc: bsc, bc, bdp, bmd, best_w = sc, c_, d_, md_, cand
            if bc >= 57 and bdp < 1.0:
                break
        eval_detour(best_w)
        print(f"  [S1 extra={extra_f:+d}f] c={bc} dp={bdp:.2f} act={sj_n.action:#x} fv={sj_n.fvel:.1f}/{t_fv:.1f}", flush=True)
        if bc < 57 or bdp > 20.0:
            continue

        # Stage 2: u1=78441 -> u2=78489 (48f + 13f -> dp=0.01, act=0x4000440!)
        snap_s2 = jc.dump_mutable(jg, gj_n)
        raw2 = [up[f] for f in range(u1, u2)]
        for extra2 in (14,):
            base2 = raw2[:20] + [raw2[20]] * extra2 + raw2[20:]
            L2 = len(base2)
            def eval_s2(seq):
                jc.restore_mutable(jg, gj_n, snap_s2)
                for p in seq: gj_n.step_game(p)
                dp = math.dist(sj_n.pos, t2_pos)
                dv = math.dist(sj_n.vel, t2_vel)
                dfv = abs(sj_n.fvel - t2_fv)
                dy = abs(((sj_n.yaw - t2_yaw + 32768) % 65536) - 32768) / 250.0
                apen = 0.0 if sj_n.action == t2_act else (150.0 if sj_n.action in (0xc000232, 0x4000471, 0x400044a) else 500.0)
                return dp * 4.0 + dv * 3.0 + dfv * 5.0 + dy + apen, dp, sj_n.action, sj_n.fvel

            best2 = list(base2); b2sc, b2dp, b2act, b2fv = eval_s2(best2)
            r3 = random.Random(8489 + extra_f * 101 + extra2 * 17)
            for gi in range(200):
                rad = max(1, int(45 * (0.955 ** gi)))
                for _ in range(40):
                    cand = list(best2)
                    if r3.random() < 0.45:
                        k0 = r3.randrange(L2 - 1)
                        blen = r3.randint(2, min(7, L2 - k0))
                        dsx = r3.randint(-rad, rad); dsy = r3.randint(-rad, rad)
                        for kk in range(k0, k0 + blen):
                            p = cand[kk]
                            cand[kk] = GamePad(p.button, max(-127, min(127, p.stick_x + dsx)), max(-127, min(127, p.stick_y + dsy)))
                    else:
                        for _m in range(r3.choice([1, 2])):
                            kk = r3.randrange(L2)
                            p = cand[kk]
                            btn = p.button
                            if r3.random() < 0.05: btn ^= r3.choice([0x8000, 0x4000])
                            cand[kk] = GamePad(btn, max(-127, min(127, p.stick_x + r3.randint(-rad, rad))), max(-127, min(127, p.stick_y + r3.randint(-rad, rad))))
                    sc, d_, a_, fv_ = eval_s2(cand)
                    if sc < b2sc: b2sc, b2dp, b2act, b2fv, best2 = sc, d_, a_, fv_, cand
                if b2sc < 0.5:
                    break
            eval_s2(best2)
            j2_cam = jc.read_i16(sj_n.base, (jc.read_u32(sj_n.base, sj_n.A["gCamera"]) & 0x7FFFFFFF) + 0x02)
            print(f"    [S2 extra2={extra2:+d}f] dp={b2dp:.2f} act={b2act:#x}/{t2_act:#x} fv={b2fv:.2f}/{t2_fv:.2f} cam={j2_cam}/{u2_cam} sc={b2sc:.2f}", flush=True)
            if b2dp > 5.0:
                continue

            # Stage 3: u2=78489 -> u3=78534 (45f long jump into water, matching 12D + pitch!)
            snap_s3 = jc.dump_mutable(jg, gj_n)
            def cam_yaw_j():
                return jc.read_i16(sj_n.base, (jc.read_u32(sj_n.base, sj_n.A["gCamera"]) & 0x7FFFFFFF) + 0x02)
            def rot_pad(p, dc):
                if (p.stick_x == 0 and p.stick_y == 0) or abs(dc) < 6: return p
                ang = dc * (2.0 * math.pi / 65536.0)
                ca, sa = math.cos(ang), math.sin(ang)
                return GamePad(p.button, max(-127, min(127, int(round(p.stick_x * ca - p.stick_y * sa)))),
                                         max(-127, min(127, int(round(p.stick_x * sa + p.stick_y * ca)))))
            base3 = []
            for uk in range(u2, u3):
                dc = ((cam_yaw_j() - u_ref3[uk][5] + 32768) % 65536) - 32768
                pk = rot_pad(up[uk], -dc)
                base3.append(pk); gj_n.step_game(pk)
            L3 = len(base3)
            def eval_s3(seq):
                jc.restore_mutable(jg, gj_n, snap_s3)
                for p in seq: gj_n.step_game(p)
                dp = math.dist(sj_n.pos, t3_pos)
                dv = math.dist(sj_n.vel, t3_vel)
                dfv = abs(sj_n.fvel - t3_fv)
                dy = abs(((sj_n.yaw - t3_yaw + 32768) % 65536) - 32768) / 200.0
                dpitch = abs(((m_pitch(sj_n) - t3_pitch + 32768) % 65536) - 32768) / 100.0
                apen = 0.0 if sj_n.action == t3_act else 400.0
                return dp * 5.0 + dv * 3.0 + dfv * 4.0 + dy + dpitch + apen, dp, sj_n.action

            best3 = list(base3); b3sc, b3dp, b3act = eval_s3(best3)
            r4 = random.Random(78534 + extra2)
            for gi in range(110):
                rad = max(1, int(25 * (0.94 ** gi)))
                for _ in range(30):
                    cand = list(best3)
                    for _m in range(r4.choice([1, 2])):
                        kk = r4.randrange(L3)
                        p = cand[kk]
                        cand[kk] = GamePad(p.button, max(-127, min(127, p.stick_x + r4.randint(-rad, rad))), max(-127, min(127, p.stick_y + r4.randint(-rad, rad))))
                    sc, d_, a_ = eval_s3(cand)
                    if sc < b3sc: b3sc, b3dp, b3act, best3 = sc, d_, a_, cand
                if b3sc < 0.08: break
            eval_s3(best3)
            print(f"      [S3 78489->78534] dp={b3dp:.3f} act={b3act:#x}/{t3_act:#x} pitch={m_pitch(sj_n)}/{t3_pitch} cam={cam_yaw_j()}/{u_ref3[u3][5]} sc={b3sc:.2f}", flush=True)

            # Stage 4: u3=78534 -> u4=78640 (106f swim relock -> exact 0.000u + pitch + yaw + cam!)
            snap_s4 = jc.dump_mutable(jg, gj_n)
            base4 = [up[uk] for uk in range(u3, u4)]
            L4 = len(base4)
            def eval_s4(seq):
                jc.restore_mutable(jg, gj_n, snap_s4)
                for p in seq: gj_n.step_game(p)
                dp = math.dist(sj_n.pos, t4_pos)
                dv = math.dist(sj_n.vel, t4_vel)
                dfv = abs(sj_n.fvel - t4_fv)
                dy = abs(((sj_n.yaw - t4_yaw + 32768) % 65536) - 32768) / 200.0
                dpitch = abs(((m_pitch(sj_n) - t4_pitch + 32768) % 65536) - 32768) / 100.0
                apen = 0.0 if sj_n.action == t4_act else 400.0
                return dp * 5.0 + dv * 3.0 + dfv * 4.0 + dy + dpitch + apen, dp, sj_n.action

            best4 = list(base4); b4sc, b4dp, b4act = eval_s4(best4)
            r5 = random.Random(78640 + extra2)
            for gi in range(90):
                rad = max(1, int(20 * (0.94 ** gi)))
                for _ in range(25):
                    cand = list(best4)
                    for _m in range(r5.choice([1, 2])):
                        kk = r5.randrange(L4)
                        p = cand[kk]
                        cand[kk] = GamePad(p.button, max(-127, min(127, p.stick_x + r5.randint(-rad, rad))), max(-127, min(127, p.stick_y + r5.randint(-rad, rad))))
                    sc, d_, a_ = eval_s4(cand)
                    if sc < b4sc: b4sc, b4dp, b4act, best4 = sc, d_, a_, cand
                if b4sc < 0.05: break
            eval_s4(best4)
            print(f"      [S4 78534->78640] dp={b4dp:.3f} act={b4act:#x}/{t4_act:#x} pitch={m_pitch(sj_n)}/{t4_pitch} cam={cam_yaw_j()}/{u_ref3[u4][5]} sc={b4sc:.2f}", flush=True)

            # Now run Lockstep from u4=78640 -> L6A1!
            gj_f = jg.create_game(); sj_f = jc.FastState(gj_f, jc.JP)
            for p in v61: gj_f.step_game(p)
            for p in entry_764b: gj_f.step_game(p)
            for p in pre_n + best_w + best2 + best3 + best4: gj_f.step_game(p)
            jc.restore_mutable(ug, gu_r, snap_u4)
            ls_f = jc.LockstepSession(gu_r, u4, gj_f, up, jp_pads_out=[], jp_gen=jg)
            mc = sj_f.coins; first_d = None
            for _ in range(1700):
                ls_f.step_once()
                if sj_f.coins > mc: mc = sj_f.coins
                if first_d is None and su_r.level == 12 and sj_f.level == 12 and math.dist(su_r.pos, sj_f.pos) > 5.0:
                    first_d = (ls_f.u_idx, round(math.dist(su_r.pos, sj_f.pos), 1), su_r.coins, sj_f.coins, hex(su_r.action), hex(sj_f.action))
                if ls_f.u_idx > 79600 and sj_f.level == 6 and sj_f.area == 1 and sj_f.action == 0x1926:
                    break
                if ls_f.u_idx >= u62_1 + 30: break
            tot_dur = len(entry_764b) + len(pre_n) + len(best_w) + len(best2) + len(best3) + len(best4) + len(ls_f.jp_pads)
            print(f"      Lockstep finish: lv={sj_f.level}.{sj_f.area} st={sj_f.stars} jrb={sj_f.course_stars[2]:#04x} mc={mc} dur={tot_dur} (df={tot_dur-(u62_1-u62_0):+d}f) first_d={first_d}", flush=True)
            if sj_f.level == 6 and sj_f.area == 1 and sj_f.stars == 67 and sj_f.course_stars[2] == 0x49 and mc >= 100:
                solved = (entry_764b + pre_n + best_w + best2 + best3 + best4 + list(ls_f.jp_pads), extra_f + extra2)
                break
        if solved:
            break

    if not solved:
        print("Did not finish V062 on 0x764b!", flush=True)
        return

    v62_pads, ex_used = solved
    # Append verbatim V063 JRB:S2 (+0f!)
    gj_63 = jg.create_game(); sj_63 = jc.FastState(gj_63, jc.JP)
    for p in list(v61) + v62_pads: gj_63.step_game(p)
    gu_63 = ug.create_game()
    for f in range(u62_1): gu_63.step_game(up[f])
    ls_63 = jc.LockstepSession(gu_63, u62_1, gj_63, up, jp_pads_out=[], jp_gen=jg)
    for _ in range(1300):
        ls_63.step_once()
        if ls_63.u_idx > u62_1 + 600 and sj_63.level == 6 and sj_63.area == 1 and sj_63.action == 0x1926:
            break
    v63_pads = list(ls_63.jp_pads)

    def save_and_verify(path: Path, pads_list, exp_st, exp_jrb, exp_mc, label, us_dur):
        full = list(v61) + pads_list
        jc.save_m64(str(path), hdr61, full)
        gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
        mc = 0
        for i, p in enumerate(full):
            gv.step_game(p)
            if i >= len(v61) and sv.coins > mc: mc = sv.coins
        pref_ok = all(full[i].button == v61[i].button and full[i].stick_x == v61[i].stick_x and full[i].stick_y == v61[i].stick_y for i in range(len(v61)))
        hdr_crc = struct.unpack_from("<I", path.read_bytes(), 0xE4)[0]
        hdr_cc = struct.unpack_from("<H", path.read_bytes(), 0xE8)[0]
        print(f"============================================================", flush=True)
        print(f"*** [{label}] FRAME-0 VERIFIED: {path.name} ***", flush=True)
        print(f"  len={len(full)} dur={len(pads_list)}f vs US {us_dur}f -> DELTA = {len(pads_list)-us_dur:+d}f!! pref({len(v61)})={pref_ok}", flush=True)
        print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} jrb={sv.course_stars[2]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
        print(f"============================================================", flush=True)
        assert pref_ok and sv.level == 6 and sv.area == 1 and sv.stars == exp_st and sv.course_stars[2] == exp_jrb and mc >= exp_mc

    save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_opt.m64", v62_pads, 67, 0x49, 100, f"V062_0x764b_ex{ex_used}", u62_1 - u62_0)
    print(f"V063 standalone dur={len(v63_pads)}f vs US {u63_1-u62_1}f -> DELTA = {len(v63_pads)-(u63_1-u62_1):+d}f!", flush=True)
    save_and_verify(OUT_RUNS / "v063_jrb_s2_opt.m64", v62_pads + v63_pads, 68, 0x4b, 100, "V062+V063_CONT", u63_1 - u62_0)


if __name__ == "__main__":
    main()
