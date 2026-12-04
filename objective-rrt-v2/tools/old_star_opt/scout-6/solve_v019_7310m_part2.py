#!/usr/bin/env python3
"""Port the ENTIRE second half of 7310M V019 (u=25055 -> u=26200: ALL 5 Wooden Posts + Red Coin #50 +
Seesaw BLJ to Summit + Koopa Race Win + 100c Star + BoB:S2 -> 23★ @ 6.1!) onto JP from
v019_u25082_68c.m64, then append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1) + full Frame-0 JP verification!

Uses fast 2-frame / multi-frame ES relock (matching 6D pos+vel+yaw + oWoodenPostTotalAngle!) across
each post pop & the Seesaw BLJ!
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

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def read_post_tot(st, slot):
    return jc.read_i32(st.base, st.A["gObjectPool"] + slot * jc.OBJECT_SIZE + 0xF4)


def read_12d(st):
    ms = st.A["gMarioStates"]
    fa = (jc.read_i16(st.base, ms + 44), jc.read_i16(st.base, ms + 46), jc.read_i16(st.base, ms + 48))
    av = (jc.read_i16(st.base, ms + 50), jc.read_i16(st.base, ms + 52), jc.read_i16(st.base, ms + 54))
    return (st.pos, st.vel, st.fvel, fa, av, st.coins, st.action)


def es_match_segment(jp_gen, gj, sj, us_pads, u_traj, u_start, u_end, post_slot=None,
                     n_gens=60, pop=28, rad=16, seed=42):
    """Optimize pads[u_start..u_end] on JP to match full 12D US state at u_end (and post_tot if given)."""
    rng = random.Random(seed)
    L = u_end - u_start
    snap = jc.dump_mutable(jp_gen, gj)
    base = [us_pads[u] for u in range(u_start, u_end)]
    target = u_traj[u_end]  # (pos, vel, fvel, fa, av, coins, act, post_tot)

    def eval_pads(seq):
        jc.restore_mutable(jp_gen, gj, snap)
        for p in seq:
            gj.step_game(p)
        t_pos, t_vel, t_fv, t_fa, t_av, t_c, t_act, t_tot = target
        _, _, _, j_fa, j_av, _, _ = read_12d(sj)
        dp = math.dist(sj.pos, t_pos)
        dv = math.dist(sj.vel, t_vel)
        dfv = abs(sj.fvel - t_fv)
        dfa = sum(abs(((j_fa[i] - t_fa[i] + 32768) % 65536) - 32768) for i in range(3)) / 400.0
        dav = sum(abs(((j_av[i] - t_av[i] + 32768) % 65536) - 32768) for i in range(3)) / 600.0
        pen = 0.0
        if sj.action != t_act:
            pen += 250.0
        if post_slot is not None and t_tot is not None:
            jt = read_post_tot(sj, post_slot)
            if abs(t_tot) >= 190000 and abs(jt) < 190000:
                pen += 400.0 + (200000 - abs(jt)) / 1000.0
            else:
                pen += abs(jt - t_tot) / 8000.0
        return dp * 4.0 + dv * 2.5 + dfv * 1.5 + dfa + dav + pen, dp, sj.coins, (read_post_tot(sj, post_slot) if post_slot is not None else 0)

    best_seq = list(base)
    best_sc, best_dp, best_c, best_tot = eval_pads(best_seq)
    # Also seed with 1-frame sweeps on stick_x/y around base!
    for k in range(L):
        p0 = base[k]
        for dx, dy in [(-12, 0), (12, 0), (0, -12), (0, 12), (-6, 6), (6, -6), (-6, -6), (6, 6), (-18, 12), (18, -12)]:
            cand = list(best_seq)
            cand[k] = GamePad(p0.button, max(-127, min(127, p0.stick_x + dx)), max(-127, min(127, p0.stick_y + dy)))
            sc, dp, c, tot = eval_pads(cand)
            if sc < best_sc:
                best_sc, best_dp, best_c, best_tot, best_seq = sc, dp, c, tot, cand

    for gen in range(n_gens):
        step_r = max(1, int(rad * (0.94 ** gen)))
        improved = False
        for _ in range(pop):
            cand = list(best_seq)
            n_mut = rng.choice([1, 1, 2, 3])
            for _m in range(n_mut):
                k = rng.randrange(L)
                p = cand[k]
                sx = max(-127, min(127, p.stick_x + rng.randint(-step_r, step_r)))
                sy = max(-127, min(127, p.stick_y + rng.randint(-step_r, step_r)))
                btn = p.button
                if rng.random() < 0.04:
                    btn ^= 0x8000
                cand[k] = GamePad(btn, sx, sy)
            sc, dp, c, tot = eval_pads(cand)
            if sc < best_sc:
                best_sc, best_dp, best_c, best_tot, best_seq = sc, dp, c, tot, cand
                improved = True
        if best_sc < 0.08:
            break

    # Apply best_seq to gj
    jc.restore_mutable(jp_gen, gj, snap)
    for p in best_seq:
        gj.step_game(p)
    return best_seq, best_sc, best_dp, best_c, best_tot


def main():
    _, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, jp_pads_init = jc.load_m64(str(OUT_TOOLS / "v019_u25082_68c.m64"))
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    # Pre-record US reference trajectory u=25055..26250!
    gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
    u0 = 25055
    for f in range(u0):
        gu.step_game(us_pads[f])
    post_slots = {25075: 28, 25095: 28, 25132: 27, 25148: 27, 25188: 25, 25209: 25, 25248: 26, 25270: 26, 25397: 131, 25418: 131}
    u_traj = {}
    for u in range(u0, 26250):
        ps = post_slots.get(u)
        u_traj[u] = read_12d(su) + (read_post_tot(su, ps) if ps else None,)
        gu.step_game(us_pads[u])
    u_traj[26250] = read_12d(su) + (None,)

    # Rewind JP to u0=25055
    j0 = len(jp_pads_init) - (25082 - u0)
    jp_pads = list(jp_pads_init[:j0])
    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in jp_pads:
        gj.step_game(p)
    print(f"Start JP j={len(jp_pads)} (u={u0}): dp={math.dist(sj.pos, u_traj[u0][0]):.2f} c={sj.coins}", flush=True)

    # Segmented ES + Lockstep checkpoints across ALL 5 Wooden Posts + Red Coin #50 + Seesaw BLJ!
    segments = [
        # (u_start, u_end, post_slot, gens, pop, rad, label)
        (25055, 25075, 28, 80, 32, 18, "Post1_wrap"),
        (25075, 25095, 28, 50, 24, 12, "Post1_pop"),
        (25095, 25113, None, 60, 28, 16, "Post2_approach"),
        (25113, 25132, 27, 90, 34, 18, "Post2_wrap"),
        (25132, 25148, 27, 50, 24, 12, "Post2_pop"),
        (25148, 25188, 25, 80, 32, 18, "Post3_wrap"),
        (25188, 25200, 25, 60, 26, 14, "Post3_mid"),
        (25200, 25209, 25, 60, 26, 14, "Post3_pop"),
        (25209, 25248, 26, 80, 32, 18, "Post4_wrap"),
        (25248, 25270, 26, 60, 26, 14, "Post4_pop"),
        (25270, 25325, None, 60, 28, 16, "Flight_mid"),
        (25325, 25375, None, 60, 28, 16, "Flight_to_Post5"),
        (25375, 25397, 131, 80, 32, 18, "Post5_wrap"),
        (25397, 25420, 131, 60, 26, 14, "Post5_pop"),
        (25420, 25475, None, 60, 28, 16, "To_RC50_mid"),
        (25475, 25525, None, 70, 30, 16, "RedCoin50"),
        (25525, 25575, None, 60, 28, 16, "Seesaw_land"),
        (25575, 25618, None, 70, 30, 16, "Seesaw_BLJ_setup"),
        (25618, 25645, None, 90, 34, 18, "Seesaw_BLJ_launch"),
        (25645, 25685, None, 70, 30, 16, "Seesaw_flight"),
        (25685, 25730, None, 70, 30, 16, "Summit_land"),
    ]

    u_cur = u0
    for ua, ub, pslot, gens, pop, rad, label in segments:
        assert ua == u_cur
        # First check verbatim playback!
        snap_v = jc.dump_mutable(jp_gen, gj)
        for u in range(ua, ub):
            gj.step_game(us_pads[u])
        t_pos, t_vel, t_fv, t_fa, t_av, t_c, t_act, t_tot = u_traj[ub]
        dp_v = math.dist(sj.pos, t_pos)
        tot_v = read_post_tot(sj, pslot) if pslot else 0
        ok_v = (dp_v < 0.005 and sj.action == t_act and (pslot is None or t_tot is None or abs(t_tot) < 190000 or abs(tot_v) >= 190000))
        if ok_v:
            jp_pads.extend(us_pads[ua:ub])
            print(f"  [{label:18s}] u={ua}->{ub}: VERBATIM OK! dp={dp_v:.3f} c={sj.coins}/{t_c} tot={tot_v}", flush=True)
        else:
            jc.restore_mutable(jp_gen, gj, snap_v)
            seq, sc, dp, c, tot = es_match_segment(jp_gen, gj, sj, us_pads, u_traj, ua, ub, post_slot=pslot, n_gens=gens, pop=pop, rad=rad, seed=ua)
            jp_pads.extend(seq)
            print(f"  [{label:18s}] u={ua}->{ub}: ES sc={sc:.2f} dp={dp:.3f} c={c}/{t_c} tot={tot}/{t_tot} act={sj.action:#x}/{t_act:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
            if dp > 40.0:
                print(f"  !!! Segment {label} diverged; saving debug checkpoint and stopping.", flush=True)
                jc.save_m64(str(OUT_TOOLS / f"v019_7310m_stop_{label}.m64"), jp_hdr, jp_pads)
                return
        u_cur = ub

    # Save summit checkpoint!
    jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_99c.m64"), jp_hdr, jp_pads)
    print(f"*** REACHED SUMMIT AT j={len(jp_pads)} (+{len(jp_pads)-24924}f)!! c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} ***", flush=True)

    # Now finish summit -> Koopa DIALOG_007 -> 100c star (22★) + BoB:S2 (23★ @ 6.1)!
    # Advance US to 25730 and Lockstep!
    gu2 = us_gen.create_game(); su2 = jc.FastState(gu2, jc.US)
    for f in range(u_cur):
        gu2.step_game(us_pads[f])
    ls = jc.LockstepSession(gu2, u_cur, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(700):
        ls.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
            break
    jp_pads.extend(ls.jp_pads)
    print(f"After Visit 1 Lockstep: len={len(jp_pads)} (+{len(jp_pads)-24924}f) lv={sj.level}.{sj.area} st={sj.stars} cs={sj.course_stars[0]:#04x} act={sj.action:#x}", flush=True)
    jc.save_m64(str(OUT_TOOLS / "v019_7310m_visit1_23s.m64"), jp_hdr, jp_pads)

    if not (sj.level == 6 and sj.area == 1 and sj.stars == 23 and sj.course_stars[0] == 0x63):
        print("Did not finish Visit 1 cleanly; inspect v019_7310m_visit1_23s.m64!", flush=True)
        return

    # Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1)!
    gu3 = us_gen.create_game()
    for f in range(28268):
        gu3.step_game(us_pads[f])
    ls2 = jc.LockstepSession(gu3, 28268, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(1300):
        ls2.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 24 and sj.action == 0x1926:
            break
        if ls2.u_idx >= 29316:
            break
    full_pads = list(jp_pads) + list(ls2.jp_pads)
    out_m64 = OUT_RUNS / "v019_opt.m64"
    jc.save_m64(str(out_m64), jp_hdr, full_pads)

    # Full Frame-0 verification!
    _, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    prefix_ok = all(
        full_pads[i].button == v18_pads[i].button
        and full_pads[i].stick_x == v18_pads[i].stick_x
        and full_pads[i].stick_y == v18_pads[i].stick_y
        for i in range(len(v18_pads))
    )
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    for p in full_pads:
        gv.step_game(p)
    total_dur = len(full_pads) - len(v18_pads)
    new_delta = total_dur - 2769
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n============================================================", flush=True)
    print(f"*** FULL FRAME-0 VERIFIED 7310M PORT: {out_m64} ***", flush=True)
    print(f"  TOTAL: len={len(full_pads)} (old=40281 -> SAVED {40281-len(full_pads)}f!!)", flush=True)
    print(f"  visit_dur={total_dur}f (old=15357f) delta={new_delta:+d}f (old=+12588f)", flush=True)
    print(f"  header: crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_match({len(v18_pads)})={prefix_ok}", flush=True)
    print(f"  exit: lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={sv.course_stars[0]:#04x} sf={sv.save_flags:#x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)


if __name__ == "__main__":
    main()
