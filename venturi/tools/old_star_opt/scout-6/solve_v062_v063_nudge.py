#!/usr/bin/env python3
"""Solve V062 JRB:100c+S4 (<= +15f!) + V063 JRB:S2 (+0f!) from tools/jp_port/chain/v061.m64!
Strategy:
  1. Scan legal L6A1 dust-burn prefixes + clean Act-2 gt%2==0 dial (df <= +20f).
  2. If any hits 100c verbatim -> instant win!
  3. For every 99c seed found (3.2% basin -> ~15+ seeds at df = +1..+15f!), find the 1 missed rolling coin's
     minimum distance to Mario during u=78390..78450 (or u=77950..77965).
  4. Pick the tightest near-miss (often only 10..80u outside Mario's hitbox!) and run a 25f ES micro-nudge
     (+0f extra frames!) to collect that 100th coin AND relock 0.00u onto 7310M!
  5. Complete V062 via Lockstep -> L6A1 (67* jrb=0x49), append verbatim V063 JRB:S2 (+0f -> 68* jrb=0x4b),
     and run full Frame-0 JP WASM verification!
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
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926:
            u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926:
            u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926:
            u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} (dur={u62_1-u62_0}f), US V063: {u62_1}..{u63_1} (dur={u63_1-u62_1}f)", flush=True)

    # Pre-record US reference states u=78380..78480 for 12D ES relock!
    gu_r = ug.create_game(); su_r = jc.FastState(gu_r, jc.US)
    for f in range(77767): gu_r.step_game(up[f])
    snap_u_jrb = jc.dump_mutable(ug, gu_r)
    u_ref = {}
    for u in range(77767, 78500):
        if u >= 78370:
            u_ref[u] = (su_r.pos, su_r.vel, su_r.fvel, su_r.yaw, su_r.action)
        gu_r.step_game(up[u])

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
    base_paint = list(ls_b.jp_pads)
    base_pre_len = len(pre_wake_pads) + len(base_paint)

    jrb_s1 = [up[f] for f in range(77767, 77965)]
    jrb_s2 = [up[f] for f in range(77965, 78465)]
    jrb_s3 = [up[f] for f in range(78465, 79530)]

    def enter_jrb_act2(delay_f):
        pads_a = [GamePad(0, 0, 0)] * 15 + [GamePad(0, 127, 0)] + [GamePad(0, 0, 0)] * (10 + delay_f)
        for p in pads_a: gj.step_game(p)
        for k in range(30):
            p = GamePad(0x8000 if k == 0 else 0, 0, 0)
            gj.step_game(p); pads_a.append(p)
            if sj.level == 12 and sj.area == 1:
                return pads_a, True
        return pads_a, False

    def steer_into_painting(max_f=34):
        pads = []
        jumped = False
        for k in range(max_f):
            if sj.action == 0x1300: return pads, True
            dx = 4340.0 - sj.pos[0]; dz = -230.0 - sj.pos[2]
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            sx = int(round(127.0 * math.sin(rel)))
            sy = int(round(-127.0 * math.cos(rel)))
            btn = 0
            if sj.pos[0] > 4100.0 and sj.pos[1] < 312.0 and not jumped:
                if sj.fvel > 12.0 and k >= 1: btn = 0x2000; jumped = True
                else: btn = 0x8000
            elif jumped and sj.action == 0x4808459:
                btn = 0x8000
            elif sj.pos[0] > 4170.0 and sj.pos[1] < 312.0:
                btn = 0x8000
            p = GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))
            gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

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

    seen_rng = set()
    hits_100 = []
    hits_99 = []  # (min_coin_dist, df, u_best, entry_pads, ent_rng, coin_pos)
    for pref in prefixes:
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []
        early_warp = False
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
        df_tot = (len(pre_wake_pads) + len(pads_l6) + len(pa)) - (base_pre_len + 44)
        if df_tot > 25: continue
        ent_rng = sj.rng
        if ent_rng in seen_rng: continue
        seen_rng.add(ent_rng)
        snap_ent = jc.dump_mutable(jg, gj)
        for p in jrb_s1: gj.step_game(p)
        if sj.coins < 3: continue
        for p in jrb_s2: gj.step_game(p)
        c2 = sj.coins
        if c2 < 56: continue
        mc = c2
        for p in jrb_s3:
            gj.step_game(p)
            if sj.coins > mc: mc = sj.coins
        full_entry = pre_wake_pads + pads_l6 + pa
        if mc >= 100:
            print(f"  *** DIRECT 100c VERBATIM!! df={df_tot:+d}f ent_rng={ent_rng:#06x} c2={c2} ***", flush=True)
            hits_100.append((df_tot, full_entry, ent_rng))
            if len(hits_100) >= 2: break
        elif mc == 99:
            # Find minimum distance to ANY uncollected coin during u=78385..78455!
            jc.restore_mutable(jg, gj, snap_ent)
            for u in range(77767, 78385): gj.step_game(up[u])
            best_d = 9999.0; best_u = 78400; best_cpos = None
            for u in range(78385, 78455):
                gj.step_game(up[u])
                for s in range(240):
                    a = sj.A["gObjectPool"] + s * jc.OBJECT_SIZE
                    if (jc.read_u16(sj.base, a+0x74) & 1) and (jc.read_u32(sj.base, a+0x130) & 0x10):
                        cx, cy, cz = jc.read_f32(sj.base, a+0xA0), jc.read_f32(sj.base, a+0xA4), jc.read_f32(sj.base, a+0xA8)
                        # Ignore blue coin slot 41 before u=78400 (which Mario collects anyway!)
                        if u < 78400 and math.dist((cx,cy,cz), (2900,-2966,-7347)) < 50: continue
                        d = math.dist(sj.pos, (cx,cy,cz))
                        # Check if it's still alive 10f later? Actually just track coins after u=78400 or any coin > 120u!
                        if u >= 78401 and d < best_d:
                            best_d = d; best_u = u + 1; best_cpos = (round(cx,1), round(cy,1), round(cz,1))
            print(f"  99c seed df={df_tot:+d}f ent_rng={ent_rng:#06x} nearest_uncollected_coin d={best_d:.1f}u @ u={best_u} cpos={best_cpos}", flush=True)
            hits_99.append((best_d, df_tot, best_u, full_entry, ent_rng, best_cpos))

    print(f"\nFound {len(hits_100)} direct 100c seeds, {len(hits_99)} 99c seeds (out of {len(seen_rng)} unique rngs).", flush=True)

    # Build final V062 pad sequences (either direct 100c or micro-nudged 99c -> 100c!)
    final_v62_cands = []  # (df, v62_pads, ent_rng, label)

    def finish_from_u(entry_pads, in_jrb_pads, u_resume, ent_rng, label):
        gj_s = jg.create_game(); sj_s = jc.FastState(gj_s, jc.JP)
        for p in v61: gj_s.step_game(p)
        for p in entry_pads: gj_s.step_game(p)
        for p in in_jrb_pads: gj_s.step_game(p)
        gu_s = ug.create_game(); su_s = jc.FastState(gu_s, jc.US)
        for f in range(u_resume): gu_s.step_game(up[f])
        ls = jc.LockstepSession(gu_s, u_resume, gj_s, up, jp_pads_out=[], jp_gen=jg)
        mc = sj_s.coins
        for _ in range(2500):
            ls.step_once()
            if sj_s.coins > mc: mc = sj_s.coins
            if ls.u_idx > 79600 and sj_s.level == 6 and sj_s.area == 1 and sj_s.action == 0x1926:
                break
            if ls.u_idx >= u62_1 + 40:
                break
        if sj_s.level == 6 and sj_s.area == 1 and sj_s.stars == 67 and sj_s.course_stars[2] == 0x49 and mc >= 100:
            v62_pads = entry_pads + in_jrb_pads + list(ls.jp_pads)
            df = len(v62_pads) - (u62_1 - u62_0)
            print(f"  *** COMPLETE V062 [{label}]: dur={len(v62_pads)}f (DELTA={df:+d}f!) exit_rng={sj_s.rng:#06x} ***", flush=True)
            return (df, v62_pads, ent_rng, sj_s.rng, label)
        print(f"  [{label}] failed finish: lv={sj_s.level}.{sj_s.area} st={sj_s.stars} jrb={sj_s.course_stars[2]:#04x} mc={mc}", flush=True)
        return None

    for df_e, entry_pads, ent_rng in sorted(hits_100)[:2]:
        res = finish_from_u(entry_pads, [], 77767, ent_rng, f"DIRECT_df{df_e}")
        if res: final_v62_cands.append(res)

    # If < 2 direct 100c hits, micro-nudge the closest 99c seeds to grab the 100th coin AND relock 0.00u!
    hits_99.sort(key=lambda t: t[0] + t[1] * 8.0)
    for best_d, df_e, u_near, entry_pads, ent_rng, cpos in hits_99[:5]:
        if len(final_v62_cands) >= 2: break
        if best_d > 900.0: continue
        print(f"\nTrying 0f..+12f micro-nudge on 99c seed df={df_e:+d}f ent_rng={ent_rng:#06x} (coin d={best_d:.1f}u @ u={u_near})...", flush=True)
        gj_n = jg.create_game(); sj_n = jc.FastState(gj_n, jc.JP)
        for p in v61: gj_n.step_game(p)
        for p in entry_pads: gj_n.step_game(p)
        u0 = max(78385, u_near - 25)
        u1 = min(78475, u_near + 30)
        pre_n = [up[f] for f in range(77767, u0)]
        for p in pre_n: gj_n.step_game(p)
        snap_n = jc.dump_mutable(jg, gj_n)
        t_pos, t_vel, t_fv, t_yaw, t_act = u_ref[u1]

        solved_nudge = None
        for extra_f in (0, 2, 4, 6, 8, 12):
            base_w = [up[f] for f in range(u0, u1)] + [GamePad(0, 0, 0)] * extra_f
            L_w = len(base_w)
            def eval_n(seq):
                jc.restore_mutable(jg, gj_n, snap_n)
                for p in seq: gj_n.step_game(p)
                c_pen = 0.0 if sj_n.coins >= 57 else (57 - sj_n.coins) * 600.0
                dp = math.dist(sj_n.pos, t_pos)
                dv = math.dist(sj_n.vel, t_vel)
                dfv = abs(sj_n.fvel - t_fv)
                dy = abs(((sj_n.yaw - t_yaw + 32768) % 65536) - 32768) / 400.0
                apen = 250.0 if sj_n.action != t_act else 0.0
                return c_pen + dp * 4.0 + dv * 2.0 + dfv * 2.0 + dy + apen, sj_n.coins, dp

            best_w = list(base_w); bsc, bc, bdp = eval_n(best_w)
            r2 = random.Random(ent_rng + extra_f * 97)
            for gi in range(90):
                rad = max(2, int(45 * (0.94 ** gi)))
                for _ in range(35):
                    cand = list(best_w)
                    for _m in range(r2.choice([1, 2, 3])):
                        k = r2.randrange(L_w)
                        p = cand[k]
                        btn = p.button
                        if bc < 57 and r2.random() < 0.08:
                            btn ^= r2.choice([0x8000, 0x4000])
                        cand[k] = GamePad(btn, max(-127, min(127, p.stick_x + r2.randint(-rad, rad))), max(-127, min(127, p.stick_y + r2.randint(-rad, rad))))
                    sc, c_, d_ = eval_n(cand)
                    if sc < bsc: bsc, bc, bdp, best_w = sc, c_, d_, cand
                if bc >= 57 and bdp < 1.5 and bsc < 20.0:
                    break
            print(f"  extra={extra_f:+d}f -> c={bc} dp={bdp:.2f} sc={bsc:.1f}", flush=True)
            if bc >= 57 and bdp < 12.0:
                res = finish_from_u(entry_pads, pre_n + best_w, u1, ent_rng, f"NUDGE_df{df_e}_ex{extra_f}")
                if res:
                    final_v62_cands.append(res)
                    solved_nudge = res
                    break
        if solved_nudge:
            continue

    if not final_v62_cands:
        print("No complete V062 solutions yet!", flush=True)
        return

    final_v62_cands.sort(key=lambda t: t[0])

    # Append verbatim V063 JRB:S2 (+0f!) and Frame-0 verify!
    gu_63 = ug.create_game()
    for f in range(u62_1): gu_63.step_game(up[f])
    snap_u_63 = jc.dump_mutable(ug, gu_63)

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

    best = final_v62_cands[0]
    save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_opt.m64", best[1], 67, 0x49, 100, f"V062_BEST_{best[4]}", u62_1 - u62_0)

    # Append verbatim V063 JRB:S2 (+0f!)
    gj_63 = jg.create_game(); sj_63 = jc.FastState(gj_63, jc.JP)
    for p in list(v61) + best[1]: gj_63.step_game(p)
    jc.restore_mutable(ug, gu_63, snap_u_63)
    ls_63 = jc.LockstepSession(gu_63, u62_1, gj_63, up, jp_pads_out=[], jp_gen=jg)
    for _ in range(1300):
        ls_63.step_once()
        if ls_63.u_idx > u62_1 + 600 and sj_63.level == 6 and sj_63.area == 1 and sj_63.action == 0x1926:
            break
    v63_pads = list(ls_63.jp_pads)
    print(f"V063 JRB:S2 standalone dur={len(v63_pads)}f vs US {u63_1-u62_1}f -> DELTA = {len(v63_pads)-(u63_1-u62_1):+d}f!", flush=True)
    save_and_verify(OUT_RUNS / "v063_jrb_s2_opt.m64", best[1] + v63_pads, 68, 0x4b, 100, "V062+V063_CONT", u63_1 - u62_0)

    if len(final_v62_cands) >= 2 and final_v62_cands[1][3] != best[3]:
        alt = final_v62_cands[1]
        save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_alt_rng.m64", alt[1], 67, 0x49, 100, f"V062_ALT_{alt[4]}", u62_1 - u62_0)


if __name__ == "__main__":
    main()
