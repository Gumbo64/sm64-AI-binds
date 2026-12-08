#!/usr/bin/env python3
"""Crush V081 SL:100c+S5 from +1,019f (2,774f) down to <= +80f (~1,835f)!
Strategy:
  1. Replay chain/v080.m64 -> LockstepSession into SL -> exact 7310M replay up to u=101663 (dp=0.00, +0f!).
     At u=101663, Mario is ALREADY on the Koopa Shell at (-2416, 1167, -4042) with 7 cloned Moneybags
     and a cloud of bouncing coins (beh=0x7f7b70) right around Mario!
  2. Closed-loop Koopa Shell beam through the live coin cloud & Moneybags until c >= 92 (takes ~120..160f!).
  3. Ride Koopa Shell east to sweep all remaining Red Coins (bhvRedCoin, +2c each -> c >= 100 & spawns S5 @ (5058,1024,-94)!).
  4. Collect 100c star (81*, sl=0x40) -> dismiss DIALOG_013 -> run/shell to S5 (5058,1024,-94) (82*, sl=0x50) -> Save Menu -> L6A2!
  5. Standalone Frame-0 continuous JP verification + #211 GT/RNG invariance audit!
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

OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def scan_moneybag_coins(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    coins = []
    bags = []
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        it = jc.read_u32(sj.base, oa + 0x130)
        beh = jc.read_u32(sj.base, oa + 0x20C)
        p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
        d = math.dist((mx, my, mz), p)
        if it == 0x10 and beh == 0x7f7b70 and d < 2500.0:
            coins.append((d, p, s))
        elif it == 0x8000 and beh == 0x7f84b0 and d < 2500.0:
            bags.append((d, p, s))
    coins.sort(key=lambda t: t[0])
    bags.sort(key=lambda t: t[0])
    return coins, bags


def scan_red_coins(sj):
    """Find remaining Red Coins in SL (it==0x10, oDamageOrCoinValue==2)."""
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    reds = []
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x10:
            # In SM64, Red Coin has oDamageOrCoinValue (offset 0x194? No, check beh or value!)
            # Check both beh (bhvRedCoin) and position: SL red coins are along the north slope z < -3500!
            beh = jc.read_u32(sj.base, oa + 0x20C)
            # We'll print all red coin behs at start!
            p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
            reds.append((math.dist((mx, my, mz), p), p, s, beh))
    reds.sort(key=lambda t: t[0])
    return reds


def find_star(sj, star_id):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == star_id:
                return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
    return None


def run_shell_macro(gj, sj, tgt, kind, n_f=5):
    """Shell-safe macros (NEVER press Z while on shell so Mario keeps the shell!)."""
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
        btn = 0; mag = 127.0
        on_shell = (sj.action & 0x00800000) != 0 or sj.action in (0x20810446, 0x281089A, 0x20810447)
        if kind == "run": pass
        elif kind == "l35": ang += 0.62
        elif kind == "r35": ang -= 0.62
        elif kind == "l75": ang += 1.32
        elif kind == "r75": ang -= 1.32
        elif kind == "l120": ang += 2.1
        elif kind == "r120": ang -= 2.1
        elif kind == "jump":
            if k < 4: btn = 0x8000
        elif kind == "jump_l45":
            ang += 0.78
            if k < 4: btn = 0x8000
        elif kind == "jump_r45":
            ang -= 0.78
            if k < 4: btn = 0x8000
        elif kind == "slow":
            mag = 55.0
        elif kind == "dive":
            if not on_shell:
                if k == 0: btn = 0x4000
                elif k == 4: btn = 0x8000
        elif kind == "longjump":
            if not on_shell:
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
        elif kind == "sideflip":
            if not on_shell:
                if k < 2: ang += math.pi
                elif k < 5: btn = 0x8000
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

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(100626): gu.step_game(up[f])
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v80: gj.step_game(p)

    # Lockstep from chain/v080 to SL Act Select -> wait w_as=11 (+11f) with C-DOWN (0x0004) on load frame!
    # At w_as=11, up[u_sl:101705] spawns 26 cloned Moneybags = 169 coins right around Mario!!
    ls = jc.LockstepSession(gu, 100626, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6: ls.step_once()
    all_pads = list(v80) + list(ls.jp_pads)
    u_as = ls.u_idx
    snap_as = jc.dump_mutable(jg, gj)
    # Find u_sl from baseline Act Select
    ls2 = jc.LockstepSession(gu, u_as, gj, up, jp_pads_out=[], jp_gen=jg)
    while not (sj.level == 10 and sj.area == 1): ls2.step_once()
    u_sl = ls2.u_idx

    # Replay w_as=11 Act Select with exact C-DOWN (0x0004) on 10.1 load frame!
    jc.restore_mutable(jg, gj, snap_as)
    w_as = 11
    for _ in range(25 + w_as):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    p = GamePad(0x8000, 0, 0); gj.step_game(p); all_pads.append(p)
    p = GamePad(0x1000, -128, 0); gj.step_game(p); all_pads.append(p)
    for k in range(25):
        p = GamePad(0x0004 if k >= 15 else 0, 0, 0); gj.step_game(p); all_pads.append(p)
        if sj.level == 10 and sj.area == 1: break
    assert sj.level == 10 and sj.area == 1

    # Replay exact 7310M inputs up to u=101685 so Moneybags are tightly clustered right around Mario!
    for f in range(u_sl, 101685):
        p = up[f]; gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    cs0, bgs0 = scan_moneybag_coins(sj)
    print(f"At w_as=11 u=101685: len={len(all_pads)} (+{len(all_pads)-len(v80)}f) c={sj.coins} live_coins={len(cs0)} live_bags={len(bgs0)} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)

    # Identify exact Red Coin behavior pointer & remaining Red Coins at u=101663!
    all_c = scan_red_coins(sj)
    beh_counts = {}
    for _, p, s, b in all_c:
        beh_counts[b] = beh_counts.get(b, 0) + 1
    print("Coin beh counts at u=101663:", {hex(k): v for k, v in beh_counts.items()}, flush=True)
    # Print non-Moneybag coins (beh != 0x7f7b70)
    red_behs = set()
    for d, p, s, b in all_c:
        if b != 0x7f7b70:
            print(f"  non-mb coin s={s:3d} beh={b:#x} dist={d:6.0f} pos={tuple(round(x) for x in p)}", flush=True)
            if p[2] < -3000 and p[0] > -2000:
                red_behs.add(b)
    # In SM64 JP, bhvRedCoin is distinct from bhvYellowCoin (0x7f5380) and bhvMovingYellowCoin (0x7f7b70)!
    RED_BEH = None
    for _, p, s, b in all_c:
        if b not in (0x7f7b70, 0x7f5380):
            RED_BEH = b; break
    print(f"Detected RED_BEH={hex(RED_BEH) if RED_BEH else None}", flush=True)

    def get_reds(st):
        pool = st.A["gObjectPool"]
        mx, my, mz = st.pos
        out = []
        for s in range(240):
            oa = pool + s * 0x260
            if not (jc.read_u16(st.base, oa + 0x74) & 1): continue
            if jc.read_u32(st.base, oa + 0x130) == 0x10 and jc.read_u32(st.base, oa + 0x20C) == RED_BEH:
                p = tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
                out.append((math.dist((mx, my, mz), p), p, s))
        out.sort(key=lambda t: t[0])
        return out

    init_reds = get_reds(sj)
    print(f"Remaining Red Coins ({len(init_reds)}): {[tuple(round(x) for x in r[1]) for r in init_reds]}", flush=True)
    # Target c >= 94 from Moneybags -> RED_6 (96) -> RED_7 (98) -> RED_8 (100c exact at (4719, 1063, -5212)!)
    target_mb_coins = 94
    print(f"Moneybag coin target before east Red Coin sweep: c >= {target_mb_coins}", flush=True)

    shell_macros = ["run", "l35", "r35", "l75", "r75", "l120", "r120", "jump", "jump_l45", "jump_r45", "slow"]
    foot_macros = ["run", "l35", "r35", "l75", "r75", "jump", "jump_l45", "jump_r45", "dive", "longjump", "sideflip", "wait"]

    # Step 1: Moneybag Dupe Coin Harvest on Koopa Shell!
    # First pop nearby live Moneybags (5 coins each!), then vacuum the densest coin pile!
    def best_cluster_target(cs, bgs, coins_now):
        if bgs and bgs[0][0] < 950.0 and coins_now < 82:
            return bgs[0][1]
        pts = [p for _, p, _ in cs] + [p for _, p, _ in bgs] * 3
        if not pts: return (-2500.0, 1130.0, -3700.0)
        best_p = pts[0]; best_s = -1e9
        for d, p, _ in (cs[:30] + bgs[:10]):
            n_near = sum(1 for q in pts if abs(p[0]-q[0]) + abs(p[2]-q[2]) < 550.0)
            s = n_near * 220.0 - d
            if s > best_s:
                best_s = s; best_p = p
        return best_p

    jc.restore_mutable(jg, gj, snap_cur)
    beam = [(0.0, snap_cur, [])]
    sn_mb = None; ps_mb = None
    for step in range(72):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            jc.restore_mutable(jg, gj, sn)
            cs, bgs = scan_moneybag_coins(sj)
            tgt = best_cluster_target(cs, bgs, sj.coins)
            for mk in shell_macros:
                jc.restore_mutable(jg, gj, sn)
                ps = run_shell_macro(gj, sj, tgt, mk, n_f=4)
                if sj.level != 10 or sj.area != 1: continue
                if sj.action not in (0x20810446, 0x281089A, 0x20810447): continue
                if sj.coins >= target_mb_coins:
                    print(f"  [MONEYBAG] DONE at step={step+1} (+{(step+1)*4}f)! c={sj.coins} pos={tuple(round(x) for x in sj.pos)} fv={sj.fvel:.1f}", flush=True)
                    sn_mb = jc.dump_mutable(jg, gj); ps_mb = pa + ps
                    break
                cs2, bgs2 = scan_moneybag_coins(sj)
                d_near = (bgs2[0][0] if (bgs2 and bgs2[0][0] < 900.0 and sj.coins < 82) else (cs2[0][0] if cs2 else 1000.0))
                near_cnt = sum(1 for d, _, _ in cs2 if d < 750.0) + 4 * sum(1 for d, _, _ in bgs2 if d < 750.0)
                # Reward popping bags (more live coins!) AND collecting coins!
                sc = -750.0 * sj.coins - 180.0 * min(len(cs2), 95) - 35.0 * near_cnt + 0.5 * d_near
                gk = (int(sj.pos[0]//140), int(sj.pos[2]//140), sj.coins // 2)
                cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            if sn_mb is not None: break
        if sn_mb is not None: break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 48: break
        if not beam: break
        if (step + 1) % 8 == 0:
            jc.restore_mutable(jg, gj, beam[0][1])
            cs_b, bgs_b = scan_moneybag_coins(sj)
            print(f"  [MONEYBAG] step={step+1:2d} (+{(step+1)*4:3d}f) c={sj.coins} live_c={len(cs_b)} live_b={len(bgs_b)} pos={tuple(round(x) for x in sj.pos)}", flush=True)

    assert sn_mb is not None, "Moneybag harvest did not reach target coins!"
    snap_cur = sn_mb; all_pads.extend(ps_mb)

    # Step 2: Sweep all remaining Red Coins on Koopa Shell (west-to-east -> c >= 100 & spawns S5 @ (5058,1024,-94)!)
    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, macros_use, max_steps=60, step_f=5, beam_w=32, label="b"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(score_fn(sj), cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                tgt = tgt_fn(sj)
                for mk in macros_use:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_shell_macro(gj, sj, tgt, mk, n_f=step_f)
                    if sj.level != 10 or sj.area != 1: continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f)! c={sj.coins} st={sj.stars} sl={sj.course_stars[9]:#04x} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180), sj.coins // 2, sj.stars)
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
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
        return None, None

    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        reds = get_reds(sj)
        if not reds: break
        # Pick nearest remaining red coin!
        rc_pos = reds[0][1]
        n_rem = len(reds)
        max_c_ok = 100 - 2 * (n_rem - 1)  # 96 after RED_6, 98 after RED_7, >=100 after RED_8!
        max_c_pre = max_c_ok - 2          # 94 before RED_6, 96 before RED_7
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st, p0=rc_pos: p0,
            score_fn=lambda st, p0=rc_pos, nr=n_rem, mc=max_c_ok, mp=max_c_pre: (
                -10000.0 * (nr - len(get_reds(st)))
                - (100.0 * st.coins if nr == 1 else 0.0)
                + (25000.0 if (nr > 1 and len(get_reds(st)) == nr and st.coins > mp) else 0.0)
                + (25000.0 if (nr > 1 and st.coins > mc) else 0.0)
                + math.dist(st.pos, p0)
            ),
            done_fn=lambda st, nr=n_rem, mc=max_c_ok: len(get_reds(st)) < nr and (st.coins >= 100 if nr == 1 else st.coins <= mc),
            macros_use=shell_macros if (sj.action in (0x20810446, 0x281089A, 0x20810447)) else foot_macros,
            max_steps=55, step_f=5, beam_w=32, label=f"RED_{8-n_rem+1}",
        )
        assert sn_n is not None, f"Failed RED_{8-n_rem+1} at {rc_pos}!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 3: Dismount shell cleanly on RED_8 (press Z on first unfrozen frames!) so Mario stays right under star100
    # and grabs star100 immediately (~12f after S5 cutscene) instead of flying off into the tree at x=5395 (-155f!!)!
    jc.restore_mutable(jg, gj, snap_cur)
    assert sj.coins >= 100, f"Only {sj.coins} coins after all 8 reds!"
    for kf in range(135):
        if sj.stars >= 81: break
        s100 = find_star(sj, 6)
        if s100 is not None:
            on_sh = sj.action in (0x20810446, 0x281089A, 0x20810447)
            if on_sh:
                p = GamePad(0x2000, 0, 0)  # Z dismount right under star100!
            else:
                sx, sy = stick_for_angle(sj, math.atan2(s100[0] - sj.pos[0], s100[2] - sj.pos[2]), 127.0)
                p = GamePad(0x8000 if kf % 3 == 0 else 0, sx, sy)
        else:
            p = GamePad(0x2000 if kf == 0 else 0, 0, 0)
        p_prev = sj.pos
        gj.step_game(p); all_pads.append(p)
        if kf >= 105 and math.dist(sj.pos, p_prev) > 2.0 and s100 is not None and sj.action not in (0x20810446, 0x281089A, 0x20810447):
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After RED_8 freeze: len={len(all_pads)} st={sj.stars} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} s100={find_star(sj, 6)}", flush=True)
    if sj.stars < 81:
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: find_star(st, 6) or (st.pos[0], st.pos[1] + 200.0, st.pos[2]),
            score_fn=lambda st: -25000.0 * (1 if st.stars >= 81 else 0) + math.dist(st.pos, find_star(st, 6) or (st.pos[0], st.pos[1] + 200.0, st.pos[2])),
            done_fn=lambda st: st.stars >= 81,
            macros_use=foot_macros, max_steps=50, step_f=4, beam_w=28, label="STAR_100C",
        )
        assert sn_n is not None, "Failed STAR_100C!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    # Wait out 100c dance + dismiss DIALOG_013!
    jc.restore_mutable(jg, gj, snap_cur)
    for kd in range(260):
        p = GamePad(0x8000 if (kd >= 10 and kd % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.action in (0x0C400201, 0x04000440, 0x0100088C, 0x20810446):
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After 100c dance+DIALOG_013: len={len(all_pads)} st={sj.stars} sl={sj.course_stars[9]:#04x} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)

    # Step 4: Run/longjump straight south along flat east slope (x > 4200) to S5 (5058, 1024, -94) -> stars==82, sl==0x50!
    S5 = (5058.0, 1024.0, -94.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: find_star(st, 4) or S5,
        score_fn=lambda st: -30000.0 * (1 if st.stars >= 82 else 0) + math.dist(st.pos, find_star(st, 4) or S5) + 2.0 * max(0.0, 4200.0 - st.pos[0]),
        done_fn=lambda st: st.stars >= 82,
        macros_use=shell_macros if (sj.action in (0x20810446, 0x281089A, 0x20810447)) else foot_macros,
        max_steps=85, step_f=5, beam_w=36, label="STAR_S5",
    )
    assert sn_n is not None, "Failed STAR_S5!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 5: Star dance + Save Menu -> L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(520):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break

    dur = len(all_pads) - len(v80)
    print(f"\nV081 FAST DONE!! len={len(all_pads)} dur={dur}f vs US 1755f -> DELTA={dur-1755:+d}f (SAVED {2774-dur}f vs #279!)", flush=True)
    print(f"  exit: lv={sj.level}.{sj.area} st={sj.stars} sl={sj.course_stars[9]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 82 and sj.course_stars[9] == 0x50

    out_m64 = OUT_RUNS / "v081_sl_100c_s5_fast.m64"
    jc.save_m64(str(out_m64), hdr80, all_pads)

    # Standalone Frame-0 verification + #211 invariance check!
    raw = out_m64.read_bytes()
    crc1, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, opads = jc.load_m64(str(out_m64))
    pref_ok = len(opads) >= len(v80) and all(
        (opads[i].button, opads[i].stick_x, opads[i].stick_y) == (v80[i].button, v80[i].stick_x, v80[i].stick_y)
        for i in range(len(v80))
    )
    gj2 = jg.create_game(); sj2 = jc.FastState(gj2, jc.JP)
    max_c = 0
    for i, p in enumerate(opads):
        gj2.step_game(p)
        if i >= len(v80) and sj2.coins > max_c: max_c = sj2.coins
    print(f"FRAME-0 VERIFY: hdr=({crc1:#010x},{cc:#06x}) pref({len(v80)})={pref_ok} max_c={max_c} st={sj2.stars} sl={sj2.course_stars[9]:#04x} act={sj2.action:#x} rng={sj2.rng:#06x}", flush=True)
    assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref_ok and max_c >= 100 and sj2.stars == 82 and sj2.course_stars[9] == 0x50

    gj3 = jg.create_game(); sj3 = jc.FastState(gj3, jc.JP)
    for p in v80: gj3.step_game(p)
    sn_v81 = jc.dump_mutable(jg, gj3)
    base_rng = sj3.rng; base_gt = ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value
    tail = opads[len(v80):]
    def chk(rv, gv):
        jc.restore_mutable(jg, gj3, sn_v81)
        ctypes.c_uint16.from_address(sj3.base + sj3.A["gRandomSeed16"]).value = rv
        ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value = gv
        for p in tail: gj3.step_game(p)
        return sj3.level == 6 and sj3.area == 2 and sj3.action == 0x1926 and sj3.stars == 82 and sj3.course_stars[9] == 0x50
    gt_ok = sum(chk(base_rng, base_gt + d) for d in range(1, 11))
    rr = random.Random(211081)
    rg_ok = sum(chk(rr.randint(0, 65535), base_gt + rr.randint(1, 5000)) for _ in range(10))
    print(f"#211 Invariance @ V081 start: GT-only={gt_ok}/10, Random(RNG+GT)={rg_ok}/10", flush=True)


if __name__ == "__main__":
    main()
