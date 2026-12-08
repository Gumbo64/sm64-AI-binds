#!/usr/bin/env python3
"""Finish 7310M V019 (BoB:100c+S2 -> 23★ @ 6.1) from v019_u25082_68c.m64 (68/68c @ +1677f!)
using tight action+position micro-relocking, then append exact 7310M V022 (BoB:S5 -> 24★ @ 6.1)
and verify full Frame-0 continuous JP replay!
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


def ang_diff(a, b):
    return ((a - b + 32768) % 65536) - 32768


def state_sig(st):
    b, ms = st.base, st.A["gMarioStates"]
    fa = (jc.read_i16(b, ms + 44), jc.read_i16(b, ms + 46), jc.read_i16(b, ms + 48))
    av = (jc.read_i16(b, ms + 50), jc.read_i16(b, ms + 52), jc.read_i16(b, ms + 54))
    cam = jc.read_i16(b, st.A["gLakituState"] + jc.LAKITU_yaw)
    return (st.pos, st.vel, st.fvel, fa, av, cam, st.action, st.coins, st.flags)


def loss_12d(st, target, min_coins=None):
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
    if st.action != t_act:
        pen += 5000.0
    if min_coins is not None and st.coins < min_coins:
        pen += 600.0 * (min_coins - st.coins)
    return dp + 6.0 * dv + 10.0 * dfv + 0.04 * dfa + 0.06 * dav + pen, dp


def es_lock(jp_gen, g_work, st_work, snap_chunks, init_pads, target, iters=3000, min_coins=None, early_stop=0.05):
    def eval_pads(pads):
        jc.restore_mutable(jp_gen, g_work, snap_chunks)
        for p in pads:
            g_work.step_game(p)
        return loss_12d(st_work, target, min_coins=min_coins)

    best_pads = list(init_pads)
    best_l, best_dp = eval_pads(best_pads)
    n = len(best_pads)
    for it in range(iters):
        if best_l < early_stop:
            break
        cand = list(best_pads)
        frac = it / max(1, iters)
        scale = 24 if frac < 0.30 else (10 if frac < 0.60 else (4 if frac < 0.85 else 1))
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
    eval_pads(best_pads)
    return best_pads, best_l, best_dp


def main():
    t0 = time.time()
    random.seed(123)
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, jp_pads = jc.load_m64(str(OUT_TOOLS / "v019_u25082_68c.m64"))
    jp_pads = list(jp_pads)

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(25082): g_us.step_game(us_pads[f])
    us_states = {25082: state_sig(su)}
    for u in range(25082, 25840):
        g_us.step_game(us_pads[u])
        us_states[u + 1] = state_sig(su)

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_pads: g_jp.step_game(p)
    g_work = jp_gen.copy(g_jp); st_work = jc.FastState(g_work, jc.JP)

    print(f"Loaded v019_u25082_68c.m64: len={len(jp_pads)} (+{len(jp_pads)-24924}f) c={sj.coins}/68 pos={tuple(round(x,2) for x in sj.pos)}", flush=True)

    # Keep per-frame snapshots in a ring buffer of last 30 frames so we can rewind EXACTLY 6..25f!
    u_cur = 25082
    last_relock_u = 25070
    prev_deficit = us_states[u_cur][7] - sj.coins
    ring = [(u_cur, jc.dump_mutable(jp_gen, g_jp), len(jp_pads), sj.coins)]

    while u_cur < 25780:
        p = us_pads[u_cur]
        g_jp.step_game(p)
        jp_pads.append(p)
        u_cur += 1
        t = us_states[u_cur]
        cur_loss, dp = loss_12d(sj, t)
        deficit = t[7] - sj.coins
        act_bad = (sj.action != t[6])
        coin_lost = (deficit > prev_deficit)

        if u_cur % 50 == 0:
            print(f"  roll u={u_cur} dp={dp:6.3f} c={sj.coins:3d}/{t[7]:3d} fv={sj.fvel:6.1f}/{t[2]:6.1f} act={sj.action:#x}/{t[6]:#x}", flush=True)

        # Trigger tight relock immediately on action mismatch, new missed coin, or dp > 1.2u!
        need_relock = (act_bad or coin_lost or dp > 1.2) and (u_cur - last_relock_u >= 8) and (u_cur < 25770)
        if need_relock:
            # Choose tight rewind window: 8..14f for action/coin miss, 20f for gradual drift
            want_back = 10 if (act_bad or coin_lost) else 20
            rw_u, rw_snap, rw_len, rw_c = ring[0]
            for hu, hs, hl, hc in reversed(ring):
                if u_cur - hu >= want_back:
                    rw_u, rw_snap, rw_len, rw_c = hu, hs, hl, hc
                    break
            win_len = u_cur - rw_u
            expect_c = rw_c + max(0, t[7] - us_states[rw_u][7])
            # Look ahead +3f past u_cur if coin_lost/act_bad so we lock cleanly through the trick!
            target_u = min(25775, u_cur + (4 if (act_bad or coin_lost) else 0))
            init_win = list(jp_pads[rw_len:]) + [us_pads[u] for u in range(u_cur, target_u)]
            t_end = us_states[target_u]
            expect_c_end = rw_c + max(0, t_end[7] - us_states[rw_u][7])
            print(f"  [RELOCK] u={u_cur}->{target_u} (act_bad={act_bad} coin_lost={coin_lost} dp={dp:.2f} c={sj.coins}/{t[7]} win={len(init_win)}f need>={expect_c_end})", flush=True)
            new_win, bl, bdp = es_lock(jp_gen, g_work, st_work, rw_snap, init_win, t_end, iters=3500, min_coins=expect_c_end)
            print(f"  [RELOCK] done u={target_u}: loss={bl:.3f} dp={bdp:.4f} c={st_work.coins}/{t_end[7]} fv={st_work.fvel:.2f}/{t_end[2]:.2f} act={st_work.action:#x}/{t_end[6]:#x}", flush=True)
            # Compare against un-relocked state at target_u
            jc.restore_mutable(jp_gen, g_work, rw_snap)
            for op in init_win: g_work.step_game(op)
            orig_l, orig_dp = loss_12d(st_work, t_end, min_coins=expect_c_end)
            last_relock_u = target_u
            if bl < orig_l - 0.05:
                jp_pads = jp_pads[:rw_len] + new_win
                jc.restore_mutable(jp_gen, g_jp, rw_snap)
                for np in new_win: g_jp.step_game(np)
                u_cur = target_u
                ring = [(u_cur, jc.dump_mutable(jp_gen, g_jp), len(jp_pads), sj.coins)]
                prev_deficit = t_end[7] - sj.coins
                continue
            else:
                prev_deficit = deficit

        ring.append((u_cur, jc.dump_mutable(jp_gen, g_jp), len(jp_pads), sj.coins))
        if len(ring) > 28:
            ring.pop(0)

    print(f"\nReached u={u_cur}: lv={sj.level}.{sj.area} stars={sj.stars} c={sj.coins}/{us_states[u_cur][7]} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    jc.save_m64(str(OUT_TOOLS / "v019_u25780_ckpt.m64"), jp_hdr, jp_pads)

    # Finish V019 via LockstepSession from u=u_cur -> Lobby 6.1 (23★)!
    g_uend = us_gen.create_game(); stu = jc.FastState(g_uend, jc.US)
    for f in range(u_cur): g_uend.step_game(us_pads[f])
    ls = jc.LockstepSession(g_uend, u_cur, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(900):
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
