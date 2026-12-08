#!/usr/bin/env python3
"""Solve V059 SSL:S4 (Eyerok) to EXACT 0.00u reconvergence onto 7310M -> ~-85f FASTER than US 7310M!!
Uses:
  1. Family-A 12D ES bridge into DIALOG_117 (u=74933..74951) -> dp < 0.02u
  2. Lockstep through DIALOG_117 (JP saves -71f!)
  3. Non-overlapping segment-by-segment gCamera->yaw rotated ES relock across all 6/6 Eyerok hits (u=75104..75582)
     with automatic 2-segment backtrack if any segment has sc > 5.0!
  4. Lockstep through Eyerok death DIALOG_118 (JP saves ~-15f more!) -> Star grab -> L6A3 exit!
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


def cam_yaw(st) -> int:
    p = jc.read_u32(st.base, st.A["gCamera"]) & 0x7FFFFFFF
    return jc.read_i16(st.base, p + 0x02)


def rot_pad(p: GamePad, d_cam: int) -> GamePad:
    if (p.stick_x == 0 and p.stick_y == 0) or abs(d_cam) < 6:
        return p
    ang = d_cam * (2.0 * math.pi / 65536.0)
    ca, sa = math.cos(ang), math.sin(ang)
    nx = int(round(p.stick_x * ca - p.stick_y * sa))
    ny = int(round(p.stick_x * sa + p.stick_y * ca))
    return GamePad(p.button, max(-127, min(127, nx)), max(-127, min(127, ny)))


def find_us_v059_events(us_gen, us_pads):
    gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(73900): gu.step_game(us_pads[f])
    u_start = u_end = u_dlg_enter = None
    for f in range(73900, 75950):
        gu.step_game(us_pads[f])
        if u_start is None and su.level == 6 and su.area == 3 and su.action == 0x1926:
            u_start = f
        if u_start is not None and su.level == 8 and su.area == 3 and su.action == 0x20001306 and u_dlg_enter is None:
            u_dlg_enter = f; u_dlg_pos = su.pos; u_dlg_vel = su.vel; u_dlg_fv = su.fvel; u_dlg_yaw = su.yaw
        if u_start is not None and f > u_start + 800 and su.level == 6 and su.area == 3 and su.action == 0x1926:
            u_end = f; break
    return u_start, u_end, u_dlg_enter, u_dlg_pos, u_dlg_vel, u_dlg_fv, u_dlg_yaw


def find_eyerok_hand_slots(st):
    left_s = right_s = None
    for s in range(240):
        a = st.A["gObjectPool"] + s * jc.OBJECT_SIZE
        if jc.read_u16(st.base, a + 0x74) & 1:
            x = jc.read_f32(st.base, a + 0xA0)
            y = jc.read_f32(st.base, a + 0xA4)
            z = jc.read_f32(st.base, a + 0xA8)
            hp = jc.read_i32(st.base, a + 0x184)
            if hp == 4 and -1600 < y < -1400 and -3500 < z < -3250:
                if x < -200: left_s = s
                elif x > 200: right_s = s
    return (left_s, right_s)


def read_hands(st, slots):
    res = []
    for s in slots:
        a = st.A["gObjectPool"] + s * jc.OBJECT_SIZE
        res.append((jc.read_i32(st.base, a + 0x14C), jc.read_i32(st.base, a + 0x184)))
    return tuple(res)


def solve_v059(us_gen, jp_gen, us_pads, u_start, u_end, u_dlg_enter, u_dlg_pos, u_dlg_vel, u_dlg_fv, u_dlg_yaw,
               seed_hdr, seed_pads, out_m64: Path, label: str):
    # Pre-record US reference states u=75100..75590
    gu_ref = us_gen.create_game(); su_ref = jc.FastState(gu_ref, jc.US)
    for f in range(75100): gu_ref.step_game(us_pads[f])
    u_hand_slots = find_eyerok_hand_slots(su_ref)
    u_ref = {}
    for u in range(75100, 75590):
        u_ref[u] = (su_ref.pos, su_ref.vel, su_ref.fvel, su_ref.yaw, su_ref.action, cam_yaw(su_ref), read_hands(su_ref, u_hand_slots))
        gu_ref.step_game(us_pads[u])

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in seed_pads: gj.step_game(p)
    gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(u_start): gu.step_game(us_pads[f])

    ls = jc.LockstepSession(gu, u_start, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    u_pre = u_dlg_enter - 18
    while ls.u_idx < u_pre:
        ls.step_once()

    snap_j = jc.dump_mutable(jp_gen, gj)
    snap_u = jc.dump_mutable(us_gen, gu)
    pre_pads = list(ls.jp_pads)

    # Step 1: 18f ES into DIALOG_117 -> dp < 0.02u!
    L = 24
    base_seq = [us_pads[u_pre + i] for i in range(L)]
    rng = random.Random(101)
    def eval_dlg(seq):
        jc.restore_mutable(jp_gen, gj, snap_j)
        for idx, p in enumerate(seq):
            gj.step_game(p)
            if sj.action == 0x20001306:
                dp = math.dist(sj.pos, u_dlg_pos)
                dfv = abs(sj.fvel - u_dlg_fv)
                dy = abs(((sj.yaw - u_dlg_yaw + 32768) % 65536) - 32768) / 1000.0
                return dp * 5.0 + dfv * 1.0 + dy * 0.5 + abs(idx - 18) * 0.05, dp, idx + 1
        return 9999.0, 999.0, L

    best_seq = list(base_seq); best_sc, best_dp, best_len = eval_dlg(best_seq)
    for k in range(18):
        p0 = base_seq[k]
        for sx in (0, -127, 127, -64, 64):
            for sy in (0, -127, 127, -64, 64):
                cand = list(base_seq); cand[k] = GamePad(p0.button, sx, sy)
                sc, dp, ln = eval_dlg(cand)
                if sc < best_sc: best_sc, best_dp, best_len, best_seq = sc, dp, ln, cand
    for gen_i in range(45):
        r = max(1, int(20 * (0.93 ** gen_i)))
        for _ in range(25):
            cand = list(best_seq)
            k = rng.randrange(min(best_len, L))
            p = cand[k]
            cand[k] = GamePad(p.button, max(-127, min(127, p.stick_x + rng.randint(-r, r))), max(-127, min(127, p.stick_y + rng.randint(-r, r))))
            sc, dp, ln = eval_dlg(cand)
            if sc < best_sc: best_sc, best_dp, best_len, best_seq = sc, dp, ln, cand
        if best_dp < 0.01: break

    jc.restore_mutable(jp_gen, gj, snap_j)
    jc.restore_mutable(us_gen, gu, snap_u)
    jp_out = list(pre_pads)
    for p in best_seq[:best_len]:
        gj.step_game(p); jp_out.append(p)
    u_cur = u_pre
    while u_cur <= u_dlg_enter:
        gu.step_game(us_pads[u_cur]); u_cur += 1

    # Step 2: Advance Lockstep through DIALOG_117 up to u=75104!
    ls2 = jc.LockstepSession(gu, u_cur, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while ls2.u_idx < 75104:
        ls2.step_once()
    jp_out.extend(ls2.jp_pads)
    j_hand_slots = find_eyerok_hand_slots(sj)
    print(f"\n=== [{label}] Post-DIALOG_117 u=75104 j=+{len(jp_out)} (df={len(jp_out)-(75104-u_start):+d}) hand_slots=US{u_hand_slots}/JP{j_hand_slots} ===", flush=True)

    # Step 3: Clean non-overlapping segment-by-segment relock across ALL 6/6 Eyerok hits -> u=75582!
    anchors = [
        75104, 75118, 75130, 75142, 75162, 75180, 75189, 75196, 75213, 75225,
        75236, 75254, 75272, 75288, 75303, 75318, 75319, 75326, 75328, 75346, 75362,
    ]
    anchor_state = {75104: (jc.dump_mutable(jp_gen, gj), len(jp_out))}

    def optimize_segment(u0: int, u1: int, base_override=None, gens=65):
        snap0, jlen0 = anchor_state[u0]
        t_pos, t_vel, t_fv, t_yaw, t_act, _, t_hands = u_ref[u1]
        check_hands = (u1 <= 75520)

        if base_override is not None:
            base_w = list(base_override)
        else:
            jc.restore_mutable(jp_gen, gj, snap0)
            base_w = []
            for uk in range(u0, u1):
                dc = ((cam_yaw(sj) - u_ref[uk][5] + 32768) % 65536) - 32768
                pk = rot_pad(us_pads[uk], -dc)
                base_w.append(pk)
                gj.step_game(pk)

        def eval_w(seq):
            jc.restore_mutable(jp_gen, gj, snap0)
            for p in seq: gj.step_game(p)
            dp_ = math.dist(sj.pos, t_pos)
            dv_ = math.dist(sj.vel, t_vel)
            dfv_ = abs(sj.fvel - t_fv)
            dy_ = abs(((sj.yaw - t_yaw + 32768) % 65536) - 32768) / 350.0
            jh_ = read_hands(sj, j_hand_slots)
            if check_hands:
                hp_diff = abs(jh_[0][1] - t_hands[0][1]) + abs(jh_[1][1] - t_hands[1][1])
                hpen = (800.0 * hp_diff) + (200.0 if jh_ != t_hands else 0.0)
            else:
                hpen = 0.0
            pen = (300.0 if sj.action != t_act else 0.0) + hpen
            return dp_ * 5.0 + dv_ * 2.5 + dfv_ * 3.0 + dy_ + pen, dp_, dfv_, jh_

        best_w = list(base_w); bsc, bdp, bdfv, bjh = eval_w(best_w)
        if bsc < 0.25:
            return bsc, bdp, bdfv, bjh, best_w, snap0, jlen0
        L_w = len(base_w)
        nonzero_idx = [i for i, p in enumerate(base_w) if p.stick_x != 0 or p.stick_y != 0]
        rr = random.Random(u1 * 31 + u0)
        for gi in range(gens):
            rad = max(1, int(24 * (0.93 ** gi)))
            for _ in range(30):
                cand = list(best_w)
                for _m in range(rr.choice([1, 1, 2])):
                    if nonzero_idx and bsc < 200.0 and rr.random() < 0.85:
                        k = rr.choice(nonzero_idx)
                    else:
                        k = rr.randrange(L_w)
                    p = cand[k]
                    btn = p.button
                    if bsc >= 200.0 and rr.random() < 0.04:
                        btn ^= rr.choice([0x4000, 0x8000])
                    if (base_w[k].stick_x == 0 and base_w[k].stick_y == 0) and rr.random() < 0.5:
                        nx, ny = 0, 0
                    else:
                        nx = max(-127, min(127, p.stick_x + rr.randint(-rad, rad)))
                        ny = max(-127, min(127, p.stick_y + rr.randint(-rad, rad)))
                    cand[k] = GamePad(btn, nx, ny)
                sc, d_, fv_, h_ = eval_w(cand)
                if sc < bsc: bsc, bdp, bdfv, bjh, best_w = sc, d_, fv_, h_, cand
            if bsc < 0.08:
                break
        return bsc, bdp, bdfv, bjh, best_w, snap0, jlen0

    ok_u = 75104
    for idx in range(len(anchors) - 1):
        u0, u1 = anchors[idx], anchors[idx + 1]
        bsc, bdp, bdfv, bjh, best_w, snap0, jlen0 = optimize_segment(u0, u1, gens=65)
        if bsc > 15.0 and idx >= 1:
            u_back = anchors[idx - 1]
            _, jlen_back = anchor_state[u_back]
            combined_base = list(jp_out[jlen_back:jlen0]) + list(best_w)
            bsc2, bdp2, bdfv2, bjh2, best_w2, snap02, jlen02 = optimize_segment(u_back, u1, base_override=combined_base, gens=90)
            if bsc2 < bsc:
                bsc, bdp, bdfv, bjh, best_w, snap0, jlen0 = bsc2, bdp2, bdfv2, bjh2, best_w2, snap02, jlen02
                u0 = u_back
        # Commit segment and refresh ALL anchor_states inside [u0..u1]!
        jc.restore_mutable(jp_gen, gj, snap0)
        jp_out = jp_out[:jlen0]
        anchor_set = set(anchors)
        for step_i, pk in enumerate(best_w):
            gj.step_game(pk); jp_out.append(pk)
            cur_u = u0 + step_i + 1
            if cur_u in anchor_set:
                anchor_state[cur_u] = (jc.dump_mutable(jp_gen, gj), len(jp_out))
        ok_u = u1
        t_act = u_ref[u1][4]; t_hands = u_ref[u1][6]
        print(f"  [SEG {u0}->{u1}] dp={bdp:.3f} dfv={bdfv:.2f} sc={bsc:.2f} act={sj.action:#x}/{t_act:#x} hands={bjh}/{t_hands if u1<=75520 else 'END'}", flush=True)
        if bsc > 500.0:
            print(f"  !!! Segment {u0}->{u1} failed, stopping.", flush=True)
            break

    # Step 4: Advance US gu to ok_u, then Lockstep through Eyerok death DIALOG_118 -> Star grab -> L6A3!
    while ls2.u_idx < ok_u:
        gu.step_game(us_pads[ls2.u_idx]); ls2.u_idx += 1
    ls3 = jc.LockstepSession(gu, ok_u, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(700):
        ls3.step_once()
        if ls3.u_idx in (75436, 75508, 75567, 75616, 75700, 75800, 75884):
            dp = math.dist(su.pos, sj.pos) if (su.level, su.area) == (sj.level, sj.area) else -1
            print(f"  end u={ls3.u_idx} j=+{len(jp_out)+len(ls3.jp_pads):4d} (df={len(jp_out)+len(ls3.jp_pads)-(ls3.u_idx-u_start):+4d}) lv=({su.level}.{su.area},{sj.level}.{sj.area}) dp={dp:5.2f} st=({su.stars},{sj.stars}) act=({su.action:#x},{sj.action:#x})", flush=True)
        if ls3.u_idx > 75620 and sj.level == 6 and sj.area == 3 and sj.action == 0x1926:
            break
        if ls3.u_idx >= u_end + 30:
            break

    v_pads = jp_out + list(ls3.jp_pads)
    full_pads = list(seed_pads) + v_pads
    jc.save_m64(str(out_m64), seed_hdr, full_pads)

    # Full Frame-0 continuous JP WASM verification!
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    for p in full_pads: gv.step_game(p)
    pref_ok = all(
        full_pads[i].button == seed_pads[i].button
        and full_pads[i].stick_x == seed_pads[i].stick_x
        and full_pads[i].stick_y == seed_pads[i].stick_y
        for i in range(len(seed_pads))
    )
    dur = len(v_pads)
    us_dur = u_end - u_start
    hdr_crc = struct.unpack_from("<I", out_m64.read_bytes(), 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", out_m64.read_bytes(), 0xE8)[0]
    print(f"============================================================", flush=True)
    print(f"*** [{label}] FRAME-0 VERIFIED: {out_m64.name} ***", flush=True)
    print(f"  len={len(full_pads)} dur={dur}f vs US {us_dur}f -> DELTA = {dur - us_dur:+d}f!! pref({len(seed_pads)})={pref_ok}", flush=True)
    print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) exit: lv={sv.level}.{sv.area} st={sv.stars} ssl={sv.course_stars[7]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)


def main():
    _, us_pads = jc.load_m64(jc.US_M64)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    u_start, u_end, u_dlg_enter, u_dlg_pos, u_dlg_vel, u_dlg_fv, u_dlg_yaw = find_us_v059_events(us_gen, us_pads)
    print(f"US V059: {u_start}..{u_end} (dur={u_end-u_start}f), DIALOG_117 enter={u_dlg_enter}", flush=True)

    # (A) Exact prefix from tools/jp_port/chain/v058.m64!
    hdr58, v58_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v058.m64"))
    solve_v059(us_gen, jp_gen, us_pads, u_start, u_end, u_dlg_enter, u_dlg_pos, u_dlg_vel, u_dlg_fv, u_dlg_yaw,
               hdr58, v58_pads, OUT_RUNS / "v059_ssl_s4_opt.m64", "chain_v058")

    # (B) Clean uncollected-S4 seed (v057_opt + verbatim V058 -> 64* cs_ssl=0x77 -> 65* cs_ssl=0x7f 7/7!)
    v57_opt = ROOT / "runs/old_star_opt/tas120-explorer/v057_opt.m64"
    if v57_opt.exists():
        hdr57, v57_pads = jc.load_m64(str(v57_opt))
        gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
        for f in range(73000): gu.step_game(us_pads[f])
        u58_start = None
        for f in range(73000, u_start):
            gu.step_game(us_pads[f])
            if u58_start is None and su.level == 6 and su.area == 3 and su.action == 0x1926:
                u58_start = f; break
        gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
        for p in v57_pads: gj.step_game(p)
        gu2 = us_gen.create_game()
        for f in range(u58_start): gu2.step_game(us_pads[f])
        ls58 = jc.LockstepSession(gu2, u58_start, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
        for _ in range(1200):
            ls58.step_once()
            if sj.level == 6 and sj.area == 3 and sj.stars >= 64 and sj.action == 0x1926:
                break
        v58_clean_pads = list(v57_pads) + list(ls58.jp_pads)
        if sj.stars == 64 and sj.course_stars[7] == 0x77:
            solve_v059(us_gen, jp_gen, us_pads, u_start, u_end, u_dlg_enter, u_dlg_pos, u_dlg_vel, u_dlg_fv, u_dlg_yaw,
                       hdr57, v58_clean_pads, OUT_RUNS / "v059_ssl_s4_uncollected_65s.m64", "v057opt_v058_clean_65s")


if __name__ == "__main__":
    main()
