#!/usr/bin/env python3
"""Exact human 7310M V019 (BoB:100c+S2) + V022 (BoB:S5) cross-game splice on JP!
Matches full 12D Mario flight/ground state (pos, vel, fvel, pitch/yaw/roll, angleVel[0..2])
using ultra-fast dump_mutable/restore_mutable (1+1)-ES micro-re-locking!
"""
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_TOOLS.mkdir(parents=True, exist_ok=True)
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def ang_diff(a, b):
    return ((a - b + 32768) % 65536) - 32768


def turned_pad(p: GamePad, d: int) -> GamePad:
    d = ang_diff(d, 0)
    if d == 0 or (p.stick_x == 0 and p.stick_y == 0):
        return p
    a = math.atan2(p.stick_x, -p.stick_y) + d * (2.0 * math.pi / 65536.0)
    r = math.hypot(p.stick_x, p.stick_y)
    sx = max(-127, min(127, int(round(r * math.sin(a)))))
    sy = max(-127, min(127, int(round(-r * math.cos(a)))))
    return GamePad(p.button, sx, sy)


def state_sig(st):
    b = st.base
    ms = st.A["gMarioStates"]
    fa = (jc.read_i16(b, ms + 44), jc.read_i16(b, ms + 46), jc.read_i16(b, ms + 48))
    av = (jc.read_i16(b, ms + 50), jc.read_i16(b, ms + 52), jc.read_i16(b, ms + 54))
    cam = jc.read_i16(b, st.A["gLakituState"] + jc.LAKITU_yaw)
    return (st.pos, st.vel, st.fvel, fa, av, cam, st.action, st.coins, st.flags)


def loss_12d(st, target, require_wing=True, check_act=True, check_coins=False, w_vel=6.0, w_fv=10.0, w_fa=0.04, w_av=0.06, exact_coins=False, min_coins=None):
    t_pos, t_vel, t_fv, t_fa, t_av, t_cam, t_act, t_c, t_fl = target
    dp = math.sqrt(sum((a - b) ** 2 for a, b in zip(st.pos, t_pos)))
    dv = math.sqrt(sum((a - b) ** 2 for a, b in zip(st.vel, t_vel)))
    dfv = abs(st.fvel - t_fv)
    b, ms = st.base, st.A["gMarioStates"]
    fa = (jc.read_i16(b, ms + 44), jc.read_i16(b, ms + 46), jc.read_i16(b, ms + 48))
    av = (jc.read_i16(b, ms + 50), jc.read_i16(b, ms + 52), jc.read_i16(b, ms + 54))
    dfa = abs(ang_diff(fa[0], t_fa[0])) + abs(ang_diff(fa[1], t_fa[1])) + abs(ang_diff(fa[2], t_fa[2]))
    dav = abs(ang_diff(av[0], t_av[0])) + abs(ang_diff(av[1], t_av[1])) + abs(ang_diff(av[2], t_av[2]))
    pen = 0.0
    if check_act and st.action != t_act:
        pen += 5000.0
    if require_wing and (t_fl & 8) and not (st.flags & 8):
        pen += 5000.0
    if exact_coins and st.coins != t_c:
        pen += 1000.0 * abs(st.coins - t_c)
    elif min_coins is not None and st.coins < min_coins:
        pen += 500.0 * (min_coins - st.coins)
    elif check_coins and st.coins < t_c:
        pen += 300.0 * (t_c - st.coins)
    return dp + w_vel * dv + w_fv * dfv + w_fa * dfa + w_av * dav + pen, dp


def es_lock(jp_gen, g_work, st_work, snap_chunks, init_pads, target, iters=3000, early_stop=0.002, **kw):
    """Ultra-fast (1+1)-ES using dump_mutable/restore_mutable on a single SM64Game instance!"""
    def eval_pads(pads):
        jc.restore_mutable(jp_gen, g_work, snap_chunks)
        for p in pads:
            g_work.step_game(p)
        return loss_12d(st_work, target, **kw)

    best_pads = list(init_pads)
    best_l, best_dp = eval_pads(best_pads)
    n = len(best_pads)
    for it in range(iters):
        if best_l < early_stop:
            break
        cand = list(best_pads)
        frac = it / max(1, iters)
        scale = 24 if frac < 0.25 else (10 if frac < 0.55 else (4 if frac < 0.80 else 1))
        k = random.choice([1, 1, 2, 3])
        for _ in range(k):
            idx = random.randrange(n)
            p = cand[idx]
            nx = max(-128, min(127, p.stick_x + random.randint(-scale, scale)))
            ny = max(-128, min(127, p.stick_y + random.randint(-scale, scale)))
            cand[idx] = GamePad(p.button, nx, ny)
        l, dp = eval_pads(cand)
        if l < best_l:
            best_l, best_dp, best_pads = l, dp, cand
    # Leave g_work at best state
    eval_pads(best_pads)
    return best_pads, best_l, best_dp


def main():
    t0 = time.time()
    random.seed(42)
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(23406):
        g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for f in range(len(v18_pads)):
        g_jp.step_game(v18_pads[f])

    s = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while s.u_idx < 23970:
        s.step_once()
    assert s.u_idx == 23970
    pre_jp_pads = list(v18_pads) + list(s.jp_pads)
    snap_23970 = jc.dump_mutable(jp_gen, g_jp)
    print(f"Post-DIALOG_005 u=23970: pre_jp_len={len(pre_jp_pads)} (+{len(s.jp_pads)}f)", flush=True)

    # Record US reference states for u=23970..25840
    us_states = {}
    g_ur = us_gen.copy(g_us); sur = jc.FastState(g_ur, jc.US)
    us_states[23970] = state_sig(sur)
    for u in range(23970, 25840):
        g_ur.step_game(us_pads[u])
        us_states[u + 1] = state_sig(sur)

    g_work = jp_gen.copy(g_jp); st_work = jc.FastState(g_work, jc.JP)
    seg = [GamePad(us_pads[u].button, us_pads[u].stick_x, us_pads[u].stick_y) for u in range(23970, 24233)]
    seg[0] = GamePad(us_pads[23970].button, -12, 50)

    # Stage 1: EXACT task-449 S1 (600 iters, seed=42 -> hits wing=1 + dp=1.78u at u=24200!)
    jc.restore_mutable(jp_gen, g_work, snap_23970)
    for p in seg[:74]: g_work.step_game(p)
    snap_74 = jc.dump_mutable(jp_gen, g_work)
    t054 = us_states[24054]
    def eval_054(sub):
        jc.restore_mutable(jp_gen, g_work, snap_74)
        for p in sub: g_work.step_game(p)
        dfv = abs(st_work.fvel - t054[2])
        dyaw = abs(ang_diff(st_work.yaw, t054[3][1]))
        pen = 0.0 if st_work.action == t054[6] else 10000.0
        return abs(st_work.pos[2]-t054[0][2])*4.0 + 0.2*abs(st_work.pos[0]-t054[0][0]) + 40.0*dfv + 1.0*dyaw + pen
    sub1 = list(seg[74:84]); b1 = eval_054(sub1)
    for it in range(600):
        cand = list(sub1)
        scale = 24 if it < 200 else (8 if it < 400 else 2)
        for _ in range(random.choice([1,1,2])):
            idx = random.randrange(len(cand)); p = cand[idx]
            cand[idx] = GamePad(p.button, max(-128,min(127,p.stick_x+random.randint(-scale,scale))), max(-128,min(127,p.stick_y+random.randint(-scale,scale))))
        l = eval_054(cand)
        if l < b1: b1, sub1 = l, cand
    seg[74:84] = sub1
    print(f"S1 @24054: loss={b1:.4f}", flush=True)

    # Stage 2: EXACT task-449 S2 (1500 iters -> hits dp=1.78u at u=24200 & c=5/5!)
    jc.restore_mutable(jp_gen, g_work, snap_23970)
    for p in seg[:118]: g_work.step_game(p)
    snap_118 = jc.dump_mutable(jp_gen, g_work)
    t104 = us_states[24104]
    def eval_104(sub):
        jc.restore_mutable(jp_gen, g_work, snap_118)
        for p in sub: g_work.step_game(p)
        dp = math.hypot(st_work.pos[0]-t104[0][0], st_work.pos[2]-t104[0][2])
        dfv = abs(st_work.fvel - t104[2])
        dyaw = abs(ang_diff(st_work.yaw, t104[3][1]))
        pen = 0.0
        if st_work.action != t104[6]: pen += 5000.0
        if (st_work.flags & 8) == 0: pen += 5000.0
        if st_work.coins != t104[7]: pen += 500.0 * abs(st_work.coins - t104[7])
        return dp + 15.0*dfv + 0.05*dyaw + 10.0*abs(st_work.pos[1]-t104[0][1]) + pen
    sub2 = list(seg[118:134]); b2 = eval_104(sub2)
    for it in range(1500):
        cand = list(sub2)
        scale = 20 if it < 400 else (8 if it < 900 else (3 if it < 1250 else 1))
        for _ in range(random.choice([1,2,2,3])):
            idx = random.randrange(len(cand)); p = cand[idx]
            cand[idx] = GamePad(p.button, max(-128,min(127,p.stick_x+random.randint(-scale,scale))), max(-128,min(127,p.stick_y+random.randint(-scale,scale))))
        l = eval_104(cand)
        if l < b2: b2, sub2 = l, cand
    seg[118:134] = sub2
    eval_104(sub2)
    print(f"S2 @24104: loss={b2:.4f} wing={int((st_work.flags&8)!=0)} c={st_work.coins}/2", flush=True)

    # Stage 3: u=24190..24232 -> u=24233 (exact 12D bridge BLJ entry, c==5, dp < 0.002!)
    jc.restore_mutable(jp_gen, g_work, snap_23970)
    for p in seg[:220]: g_work.step_game(p)
    snap_220 = jc.dump_mutable(jp_gen, g_work)
    seg[220:263], b3, dp3 = es_lock(jp_gen, g_work, st_work, snap_220, seg[220:263], us_states[24233], iters=8000, early_stop=0.0005, check_coins=True)
    sig_j = state_sig(st_work); sig_u = us_states[24233]
    print(f"S3 @24233: loss={b3:.5f} dp={dp3:.5f} fv={st_work.fvel:.4f} wing={int((st_work.flags&8)!=0)} c={st_work.coins}/5 cam=({sig_j[5]},{sig_u[5]})", flush=True)
    assert (st_work.flags & 8) != 0 and dp3 < 0.01, f"S3 failed! dp3={dp3} wing={st_work.flags&8}"
    jc.save_m64(str(OUT_TOOLS / "v019_u24233_locked.m64"), jp_hdr, pre_jp_pads + seg)

    # Roll forward from u=24233..25780 with 12D-safe + coin-preserving micro-relock when dp > 0.5u!
    jp_pads = list(pre_jp_pads) + list(seg)
    jc.restore_mutable(jp_gen, g_jp, snap_23970)
    for p in seg: g_jp.step_game(p)

    u_cur = 24233
    last_relock_u = 24233
    prev_deficit = us_states[u_cur][7] - sj.coins
    history = [(u_cur, jc.dump_mutable(jp_gen, g_jp), len(jp_pads), sj.coins)]
    saved_25082 = False
    while u_cur < 25780:
        raw_p = us_pads[u_cur]
        # Camera-yaw compensate on ground/non-flying frames!
        if sj.action != 0x10880899:
            jp_cam = jc.read_i16(sj.base, sj.A["gLakituState"] + jc.LAKITU_yaw)
            us_cam = us_states[u_cur][5]
            p = turned_pad(raw_p, us_cam - jp_cam)
        else:
            p = raw_p
        g_jp.step_game(p)
        jp_pads.append(p)
        u_cur += 1
        t = us_states[u_cur]
        cur_loss, dp = loss_12d(sj, t, check_coins=False)
        deficit = t[7] - sj.coins
        if u_cur == 25082 and not saved_25082:
            jc.save_m64(str(OUT_TOOLS / "v019_u25082_68c.m64"), jp_hdr, jp_pads)
            saved_25082 = True
        if u_cur % 50 == 0:
            sj_sig = state_sig(sj)
            print(f"  roll u={u_cur} dp={dp:6.3f} c={sj.coins:3d}/{t[7]:3d} fv={sj.fvel:6.1f}/{t[2]:6.1f} cam=({sj_sig[5]},{t[5]}) act={sj.action:#x}/{t[6]:#x}", flush=True)
        # Relock if spatial drift > 0.6u OR we just missed a new coin!
        if (dp > 0.6 or deficit > prev_deficit) and u_cur >= 24280 and u_cur - last_relock_u >= 30 and u_cur < 25760:
            rw_u, rw_snap, rw_len, rw_c = history[0]
            for hu, hs, hl, hc in reversed(history):
                if u_cur - hu >= 28:
                    rw_u, rw_snap, rw_len, rw_c = hu, hs, hl, hc
                    break
            win_len = u_cur - rw_u
            expect_c = rw_c + max(0, t[7] - us_states[rw_u][7])
            print(f"  [RELOCK] u={u_cur} (dp={dp:.3f} loss={cur_loss:.2f} c={sj.coins}/{t[7]} need>={expect_c}): rewinding {win_len}f to u={rw_u}...", flush=True)
            init_win = jp_pads[rw_len:]
            new_win, bl, bdp = es_lock(jp_gen, g_work, st_work, rw_snap, init_win, t, iters=3500, early_stop=0.005, min_coins=expect_c)
            print(f"  [RELOCK] done u={u_cur}: loss={bl:.4f} (was {cur_loss:.2f}) dp={bdp:.4f} c={st_work.coins}/{t[7]} fv={st_work.fvel:.2f}/{t[2]:.2f} act={st_work.action:#x}/{t[6]:#x}", flush=True)
            last_relock_u = u_cur
            cur_pen_loss = cur_loss + (500.0 * max(0, expect_c - sj.coins))
            if bl < cur_pen_loss - 0.05:
                jp_pads = jp_pads[:rw_len] + new_win
                jc.restore_mutable(jp_gen, g_jp, rw_snap)
                for np in new_win: g_jp.step_game(np)
                history = [(u_cur, jc.dump_mutable(jp_gen, g_jp), len(jp_pads), sj.coins)]
                if u_cur == 25082:
                    jc.save_m64(str(OUT_TOOLS / "v019_u25082_68c.m64"), jp_hdr, jp_pads)
            prev_deficit = t[7] - sj.coins
        if u_cur % 10 == 0:
            history.append((u_cur, jc.dump_mutable(jp_gen, g_jp), len(jp_pads), sj.coins))
            if len(history) > 8:
                history.pop(0)

    print(f"\nReached u={u_cur}: lv={sj.level}.{sj.area} stars={sj.stars} c={sj.coins}/{us_states[u_cur][7]} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    jc.save_m64(str(OUT_TOOLS / "v019_u25780_ckpt.m64"), jp_hdr, jp_pads)

    # Finish V019 via LockstepSession from u=u_cur -> Lobby 6.1 (23★)!
    g_uend = us_gen.create_game(); stu = jc.FastState(g_uend, jc.US)
    for f in range(u_cur): g_uend.step_game(us_pads[f])
    ls = jc.LockstepSession(g_uend, u_cur, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(800):
        ls.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23:
            break
        if ls.u_idx >= 26175:
            break
    v1_pads = jp_pads + list(ls.jp_pads)
    jc.save_m64(str(OUT_TOOLS / "v019_visit1_23s.m64"), jp_hdr, v1_pads)
    print(f"Visit 1 END: u={ls.u_idx} len={len(v1_pads)} (+{len(v1_pads)-24924}f vs US 2769f -> DELTA={len(v1_pads)-24924-2769:+d}f) lv={sj.level}.{sj.area} stars={sj.stars} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    print(f"Elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
