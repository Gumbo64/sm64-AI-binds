#!/usr/bin/env python3
"""V018 BoB:S1 Master 1-Frame West-Rim Drop Solver using exact SM64 atan2s zero-delta KBB a=2 transition!
Step 1: Find a rel=12 Throw #1 grab whose throw_yaw IS an exact SM64 atan2s table value (e.g. -5196, -5204, -5188)
        and lands KBB near (1318, -5273) at rel=88 (-21f vs US!).
Step 2: Replay US Triple Jump (u=22870..22939) translated to JP KBB, then fine-sweep 1f pad at u=22939
        so atan2s(M - KBB) == KBB.yaw EXACTLY -> KBB enters a=2, t=0 at u=22940!
        -> u=22942 pushout to x=1298.18 -> u=22945..22952 1-frame rim-drop Throw #2 (KBB thrown at yaw~+31)!
Step 3: Replay US Backflip (u=22952..23034) translated to JP KBB #2, fine-sweep 1f pad at u=23034
        so atan2s(M - KBB) == KBB.yaw EXACTLY -> KBB enters a=2, t=0 at u=23035!
        -> u=23037 pushout to x=1298.06 -> u=23040..23047 1-frame rim-drop Throw #3!
Step 4: Dive to star spawn (1912, 4293, -4554) -> mash JP DIALOG_116 (-25f!) -> grounded star grab -> Save Menu -> L6A1!
"""
import math
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
TRIG_INC = "/workspaces/sm64-combined/sm64-binds/sm64-port/include/trig_tables.inc.c"

def load_atan2s_table():
    txt = open(TRIG_INC).read()
    m = re.search(r"gArctanTable\[0x401\]\s*=\s*\{([^}]+)\}", txt, re.S)
    tbl = [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|-?\d+", m.group(1))]
    assert len(tbl) == 0x401, len(tbl)
    valid = set()
    for v in tbl:
        for u in (v, 0x4000 - v, 0x4000 + v, 0x8000 - v, 0x8000 + v, 0xC000 - v, 0xC000 + v, (0x10000 - v) & 0xFFFF):
            s = u - 0x10000 if u >= 0x8000 else u
            valid.add(s)
    return tbl, valid

ARCTAN_TBL, ALL_ATAN2S = load_atan2s_table()

def sm64_atan2s(y, x):
    def lu(a, b):
        return ARCTAN_TBL[int(a / b * 1024.0 + 0.5)] if b != 0 else 0
    if x >= 0:
        if y >= 0:
            ret = lu(x, y) if y >= x else 0x4000 - lu(y, x)
        else:
            y = -y
            ret = 0x4000 + lu(y, x) if y < x else 0x8000 - lu(x, y)
    else:
        x = -x
        if y < 0:
            y = -y
            ret = 0x8000 + lu(x, y) if y >= x else 0xC000 - lu(y, x)
        else:
            ret = 0xC000 + lu(y, x) if y < x else (0x10000 - lu(x, y)) & 0xFFFF
    ret &= 0xFFFF
    return ret - 0x10000 if ret >= 0x8000 else ret

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),     # oAction
                C.read_i32(st.base, b + 336),     # oSubAction
                C.read_i32(st.base, b + 340),     # oTimer
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),    # yaw
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = max(-128, min(127, int(round(mag * math.sin(rad)))))
    sy = max(-128, min(127, int(round(-mag * math.cos(rad)))))
    return sx, sy

def rot_pad(op, dcam):
    if dcam == 0 or (op.stick_x == 0 and op.stick_y == 0):
        return op
    ang = dcam * math.pi / 32768.0
    c, s = math.cos(ang), math.sin(ang)
    sx = max(-128, min(127, int(round(op.stick_x * c + op.stick_y * s))))
    sy = max(-128, min(127, int(round(op.stick_y * c - op.stick_x * s))))
    return GamePad(op.button, sx, sy)

def pd_pad(sj, op, tx, tz, kp):
    ex = tx - sj.pos[0]
    ez = tz - sj.pos[2]
    ang = sj.lakitu_yaw * math.pi / 32768.0
    dsx = kp * (ex * math.cos(ang) - ez * math.sin(ang))
    dsy = kp * (-(ez * math.cos(ang) + ex * math.sin(ang)))
    sx = max(-128, min(127, int(round(op.stick_x + dsx))))
    sy = max(-128, min(127, int(round(op.stick_y + dsy))))
    return GamePad(op.button, sx, sy)

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)

    g_us = us_gen.create_game()
    for f in range(22870):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_st, us_cam = {}, {}
    for f in range(22870, 23080):
        us_st[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.action)
        us_cam[f] = su.lakitu_yaw
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g_jp)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    star_bhv = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvStar"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # === STEP 1: Find a rel=12 Throw #1 whose throw_yaw IS in ALL_ATAN2S! ===
    t1_best = None
    C.restore_mutable(jp_gen, g_jp, snap0)
    sj.refresh_base()
    tp_pre6 = []
    p = GamePad(0, *yaw_to_stick(-20000, sj.lakitu_yaw, 127)); g_jp.step_game(p); tp_pre6.append(p)
    for i in range(6):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        btn = 0x0002 if i in (0, 2, 4) else 0
        p = GamePad(btn, sx, sy); g_jp.step_game(p); tp_pre6.append(p)
    snap_pre6 = C.dump_mutable(jp_gen, g_jp)
    sx6_base, sy6_base = yaw_to_stick(-4500, sj.lakitu_yaw)
    seen_yaws = set()
    for dsx6 in range(-16, 17):
        for dsy6 in range(-16, 17):
            sx6 = max(-128, min(127, sx6_base + dsx6))
            sy6 = max(-128, min(127, sy6_base + dsy6))
            C.restore_mutable(jp_gen, g_jp, snap_pre6)
            sj.refresh_base()
            tp = list(tp_pre6)
            p = GamePad(0x0002, sx6, sy6); g_jp.step_game(p); tp.append(p)
            grabbed = False
            for k in range(6):
                p = GamePad(0x4000 if k == 0 else 0, 0, 0)
                g_jp.step_game(p); tp.append(p)
                if sj.action == 0x00000383:
                    grabbed = True
                    break
            if not grabbed:
                continue
            seen_yaws.add(sj.yaw)
            if sj.yaw not in ALL_ATAN2S:
                continue
            ty1 = sj.yaw
            while True:
                btn = 0x4000 if sj.action == 0x08000208 else 0
                p = GamePad(btn, 0, 0)
                g_jp.step_game(p); tp.append(p)
                kb = get_kbb(sj, pool, kbb_jp)
                if kb and kb[0] == 4 and sj.action != 0x80000589:
                    break
            # Check KBB landing spot — prefer closest to US (1320.5, -5306.1) with exact atan2s yaw!
            snap_70 = C.dump_mutable(jp_gen, g_jp)
            for _ in range(15):
                g_jp.step_game(GamePad(0, 0, 0))
                kb = get_kbb(sj, pool, kbb_jp)
                if kb and kb[0] == 6:
                    if abs(kb[4] - 4293.0) < 2.0 and 1314.0 <= kb[3] <= 1326.0:
                        score = abs(kb[3] - 1320.5)
                        if t1_best is None or score < t1_best[0]:
                            t1_best = (score, len(tp), ty1, kb[3], kb[5], tp, snap_70)
                    break

    if t1_best is None:
        print(f"ERROR: Could not find exact atan2s Throw #1! seen_yaws={sorted(seen_yaws)[:20]}")
        return
    _, t1_len, ty1, kx1, kz1, t1_pads, snap_70 = t1_best
    print(f"[STEP 1] EXACT atan2s Throw #1! rel={t1_len} (US=77 -> {t1_len-77:+d}f) yaw={ty1} KBB_land=({kx1:.2f}, {kz1:.2f})")

    # === STEP 2: Replay US Triple Jump (u=22870..22939), sweep 1f pad at u=22939 for KBB a=2@22940 -> exact pushout to x=1298.2 -> 1f rim-drop Throw #2! ===
    dx1 = kx1 - 1320.52
    dz1 = kz1 - (-5306.05)
    C.restore_mutable(jp_gen, g_jp, snap_70)
    sj.refresh_base()
    t2_pre = []
    for u in range(22870, 22877):
        k = u - 22870
        p = GamePad(0, *yaw_to_stick(10000 if k < 2 else 146, sj.lakitu_yaw, 64 if k < 2 else 127))
        g_jp.step_game(p); t2_pre.append(p)
    for u in range(22877, 22905):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        p = pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2)
        g_jp.step_game(p); t2_pre.append(p)
    snap05 = C.dump_mutable(jp_gen, g_jp)

    # First check sh=(0,0) offset at u=22939 so we sweep the exact right neighborhood!
    C.restore_mutable(jp_gen, g_jp, snap05); sj.refresh_base()
    for u in range(22905, 22939):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        p = pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2)
        g_jp.step_game(p)
    print(f"  [diag sh=(0,0)] u=22939 M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) vs tgt=({us_st[22939][0]+dx1:.2f},{us_st[22939][2]+dz1:.2f}) fv={sj.fvel:.1f} y={sj.yaw} act={sj.action:#x}")

    # Sweep (shx, shz) right across the 1298.0..1301.0 pushout boundary (check M42 AND M45, NEVER trigger act=0x54e!)
    a2_cands = []
    for shx in (-18, -17, -16, -19, -20):
        for shz in (-21, -20, -19):
            C.restore_mutable(jp_gen, g_jp, snap05)
            sj.refresh_base()
            tj_pads = []
            for u in range(22905, 22939):
                op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                p = pd_pad(sj, op, us_st[u][0] + dx1 + shx, us_st[u][2] + dz1 + shz, 1.2)
                g_jp.step_game(p); tj_pads.append(p)
            if sj.action != 0x01000882 or abs(sj.pos[1] - 4328.0) > 5.0:
                continue
            snap39 = C.dump_mutable(jp_gen, g_jp)
            hits39 = []
            for sx in range(-60, 126, 2):
                def eval_d(sy_v):
                    C.restore_mutable(jp_gen, g_jp, snap39)
                    sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx, sy_v))
                    kb = get_kbb(sj, pool, kbb_jp)
                    if kb and kb[0] == 2:
                        return 0, True
                    ang = sm64_atan2s(sj.pos[2] - kb[5], sj.pos[0] - kb[3])
                    return ((ang - ty1 + 32768) % 65536) - 32768, False
                best_sy = (99999, 0)
                for sy0 in range(-128, 128, 16):
                    d, hit = eval_d(sy0)
                    if hit:
                        hits39.append(GamePad(0, sx, sy0))
                        best_sy = (0, sy0)
                        break
                    if abs(d) < best_sy[0]:
                        best_sy = (abs(d), sy0)
                if best_sy[0] > 0 and best_sy[0] < 300:
                    for sy1 in range(max(-128, best_sy[1] - 16), min(128, best_sy[1] + 17)):
                        d, hit = eval_d(sy1)
                        if hit:
                            hits39.append(GamePad(0, sx, sy1))
                            break
            for p39 in hits39:
                C.restore_mutable(jp_gen, g_jp, snap39)
                sj.refresh_base()
                g_jp.step_game(p39)
                post = [p39]
                m42 = None
                for u in range(22940, 22945):
                    if u == 22944:
                        # Turn cleanly toward yaw=31 (ALL_ATAN2S!) instead of risking ledge climb down
                        p = GamePad(0, *yaw_to_stick(31, sj.lakitu_yaw, 40))
                    else:
                        p = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    g_jp.step_game(p); post.append(p)
                    if u == 22941:
                        m42 = (round(sj.pos[0], 3), round(sj.pos[1], 1), round(sj.pos[2], 2))
                kb45 = get_kbb(sj, pool, kbb_jp)
                if sj.pos[1] >= 4292.9 and sj.action == 0x04000440 and kb45 and kb45[0] == 2 and sj.pos[2] < kz1 - 100.0 and sj.pos[0] <= 1303.0:
                    print(f"  *** CLEAN RIM PUSHOUT!! sh=({shx},{shz}) p39=({p39.stick_x},{p39.stick_y}) M42={m42} -> M45=({sj.pos[0]:.3f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) fv={sj.fvel:.1f} y={sj.yaw} act={sj.action:#x} KBB={kb45[:3]}")
                    a2_cands.append((abs(sj.pos[0] - 1298.18), shx, shz, t2_pre + tj_pads + post, C.dump_mutable(jp_gen, g_jp)))
                if len(a2_cands) >= 12:
                    break
            if len(a2_cands) >= 12:
                break
        if len(a2_cands) >= 12:
            break

    if not a2_cands:
        print("ERROR: No a=2@22940 hit!")
        return

    # Test US u=22945..22952 (or quick 1f rim-drop search!) from each a=2@22940 pushout!
    a2_cands.sort(key=lambda x: x[0])
    t2_win = None
    for _, shx, shz, pads_to_45, snap45 in a2_cands:
        # First try US u=22945..22952 verbatim (with dcam rotation)!
        C.restore_mutable(jp_gen, g_jp, snap45)
        sj.refresh_base()
        seg = []
        for u in range(22945, 22954):
            p = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
            g_jp.step_game(p); seg.append(p)
            kb = get_kbb(sj, pool, kbb_jp)
            if kb and kb[0] == 4 and sj.pos[1] >= 4292.5:
                print(f"  >>> *** VERBATIM 1-FRAME RIM-DROP THROW #2 AT u={u+1}!! M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) KBB=(a=4 y={kb[6]}) ***")
                t2_win = (pads_to_45 + seg, C.dump_mutable(jp_gen, g_jp), u + 1, kb[6])
                break
        if t2_win is not None:
            break
        # Otherwise sweep 1f walk + punch -> 1f rim-drop from snap45!
        for walk_f in range(1, 5):
            for walk_mag in (36, 56, 80, 110):
                for ty in (-120, -40, 0, 15, 31, 50):
                    C.restore_mutable(jp_gen, g_jp, snap45)
                    sj.refresh_base()
                    rp = []
                    fell = False
                    for _ in range(walk_f):
                        p = GamePad(0, *yaw_to_stick(ty, sj.lakitu_yaw, walk_mag))
                        g_jp.step_game(p); rp.append(p)
                        if sj.pos[1] < 4292.9 or sj.action == 0x0100088c:
                            fell = True; break
                    if fell: continue
                    grabbed = False
                    for k in range(7):
                        p = GamePad(0x4000, 0, 0)
                        g_jp.step_game(p); rp.append(p)
                        if sj.action == 0x00000383:
                            grabbed = True; break
                        if sj.action not in (0x04000440, 0x00800457, 0x0c400201):
                            break
                    if not grabbed: continue
                    p1 = GamePad(0, 0, 0); g_jp.step_game(p1); rp.append(p1)
                    p2 = GamePad(0x4000, *yaw_to_stick(max(0, ty), sj.lakitu_yaw, 127))
                    g_jp.step_game(p2); rp.append(p2)
                    kb = get_kbb(sj, pool, kbb_jp)
                    if kb and kb[0] == 4 and sj.pos[1] >= 4292.5:
                        print(f"  >>> *** SWEPT 1-FRAME RIM-DROP THROW #2!! walk=({walk_f},{walk_mag},{ty}) M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) KBB=(a=4 y={kb[6]}) ***")
                        t2_win = (pads_to_45 + rp, C.dump_mutable(jp_gen, g_jp), 22945 + len(rp), kb[6])
                        break
                if t2_win is not None: break
            if t2_win is not None: break
        if t2_win is not None: break

    if t2_win is None:
        print("ERROR: a=2@22940 succeeded but Throw #2 rim-drop failed!")
        return

    # Save progress & inspect Throw #2 KBB landing + check if verbatim US u=22952..23072 immediately completes Throw #3!!
    t2_pads, snap_t2, u_t2, ky2 = t2_win
    C.restore_mutable(jp_gen, g_jp, snap_t2)
    sj.refresh_base()
    for _ in range(30):
        g_jp.step_game(GamePad(0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 6:
            print(f"[STEP 2 DONE] KBB #2 lands at ({kb[3]:.2f}, {kb[4]:.1f}, {kb[5]:.2f}) y={kb[6]} (US: (1312.7, 4293.0, -4946.5) y=31)")
            break

if __name__ == "__main__":
    main()
