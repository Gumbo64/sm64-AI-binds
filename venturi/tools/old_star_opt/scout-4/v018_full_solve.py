#!/usr/bin/env python3
"""V018 BoB:S1 Complete End-to-End Optimizer on baserom.jp.z64!
Continuous from tools/jp_port/chain/v017.m64 (22,807f) -> runs/old_star_opt/scout-4/v018_opt.m64.
Uses:
  1. Verified post-DIALOG_017 prefix (-21f lead vs US 7310M!)
  2. Exact ALL_ATAN2S Throw #1 (rel=77, 0f delta vs US)
  3. Exact atan2s zero-delta KBB a=2 transition on Throw #2 (0f turning!) + fast grab/throw at exact ALL_ATAN2S yaw
  4. Exact atan2s zero-delta KBB a=2 transition on Throw #3 (0f turning!) + rim-drop (or fast grab) Throw #3
  5. Dive straight to (1912.0, 4293.0, -4554.5) -> frame-perfect JP DIALOG_116 mash (~-35f!) -> grounded star grab -> Save Menu -> L6A1!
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
V017_M64 = os.path.join(OBRRT, "tools/jp_port/chain/v017.m64")
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
OUT_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_opt.m64")
TRIG_INC = "/workspaces/sm64-combined/sm64-binds/sm64-port/include/trig_tables.inc.c"

def load_atan2s_table():
    txt = open(TRIG_INC).read()
    m = re.search(r"gArctanTable\[0x401\]\s*=\s*\{([^}]+)\}", txt, re.S)
    tbl = [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|-?\d+", m.group(1))]
    assert len(tbl) == 0x401
    valid = set()
    for v in tbl:
        for u in (v, 0x4000 - v, 0x4000 + v, 0x8000 - v, 0x8000 + v, 0xC000 - v, 0xC000 + v, (0x10000 - v) & 0xFFFF):
            valid.add(u - 0x10000 if u >= 0x8000 else u)
    return tbl, valid

ARCTAN_TBL, ALL_ATAN2S = load_atan2s_table()

def sm64_atan2s(y, x):
    def lu(a, b):
        return ARCTAN_TBL[int(a / b * 1024.0 + 0.5)] if b != 0 else 0
    if x >= 0:
        if y >= 0: ret = lu(x, y) if y >= x else 0x4000 - lu(y, x)
        else: y = -y; ret = 0x4000 + lu(y, x) if y < x else 0x8000 - lu(x, y)
    else:
        x = -x
        if y < 0: y = -y; ret = 0x8000 + lu(x, y) if y >= x else 0xC000 - lu(y, x)
        else: ret = 0xC000 + lu(y, x) if y < x else (0x10000 - lu(x, y)) & 0xFFFF
    ret &= 0xFFFF
    return ret - 0x10000 if ret >= 0x8000 else ret

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),
                C.read_i32(st.base, b + 336),
                C.read_i32(st.base, b + 340),
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),
            )
    return None

def get_star(st, pool, star_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == star_bhv:
            return (
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i32(st.base, b + 0x138), # oIntangibleTimer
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
    v017_hdr, v017_pads = C.load_m64(V017_M64)
    _, pre_pads = C.load_m64(PREFIX_M64)
    assert len(v017_pads) == 22807
    assert pre_pads[:22807] == v017_pads, "PREFIX_M64 does not match v017.m64!"

    g_us = us_gen.create_game()
    for f in range(22870): g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_st, us_cam = {}, {}
    for f in range(22870, 23085):
        us_st[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.action)
        us_cam[f] = su.lakitu_yaw
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    for p in pre_pads: g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    star_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvStar"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]
    all_pads = list(pre_pads)

    def step(p):
        g_jp.step_game(p)
        all_pads.append(p)

    # === STEP 1: Exact ALL_ATAN2S Throw #1 (ty1=-5228, KBB1=(1316.570, 4293.0, -5273.10)) ===
    step(GamePad(0, *yaw_to_stick(-20000, sj.lakitu_yaw, 127)))
    for i in range(6):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        step(GamePad(0x0002 if i in (0, 2, 4) else 0, sx, sy))
    sx6b, sy6b = yaw_to_stick(-4500, sj.lakitu_yaw)
    step(GamePad(0x0002, max(-128, min(127, sx6b + 8)), max(-128, min(127, sy6b + 3))))
    for k in range(6):
        step(GamePad(0x4000 if k == 0 else 0, 0, 0))
        if sj.action == 0x383: break
    assert sj.yaw == -5228, f"Expected ty1=-5228, got {sj.yaw}"
    ty1 = sj.yaw
    while True:
        step(GamePad(0x4000 if sj.action == 0x08000208 else 0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 4 and sj.action != 0x80000589: break
    kx1, kz1 = 1316.5701904296875, -5273.09716796875
    dx1, dz1 = kx1 - 1320.52, kz1 - (-5306.05)
    print(f"[STEP 1] Throw #1 done at jp_f={len(all_pads)} (rel={len(all_pads)-len(pre_pads)}) ty1={ty1}")

    # === STEP 2: Exact atan2s KBB a=2@u=22940 + Fast Grab & Throw #2 at exact ALL_ATAN2S yaw! ===
    for u in range(22870, 22877):
        k = u - 22870
        step(GamePad(0, *yaw_to_stick(10000 if k < 2 else -306, sj.lakitu_yaw, 64 if k < 2 else 127)))
    for u in range(22877, 22905):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        step(pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2))
    for u in range(22905, 22939):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        if u == 22937: op = GamePad(0, op.stick_x, op.stick_y)
        step(pd_pad(sj, op, us_st[u][0] + dx1 - 11.4, us_st[u][2] + dz1 - 13.0, 1.2))
    step(GamePad(0, 74, 48))
    kb = get_kbb(sj, pool, kbb_jp)
    assert kb and kb[0] == 2, f"Expected KBB a=2, got {kb}"
    for u in range(22940, 22944):
        step(rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768))
    snap44 = C.dump_mutable(jp_gen, g_jp)
    print(f"[STEP 2a] KBB a=2@u=22940 HIT! M44=({sj.pos[0]:.3f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) cam={sj.lakitu_yaw}")

    # Find fastest Throw #2 grab whose throw yaw IS in ALL_ATAN2S (near 0..+1200 -> KBB2 lands cleanly on summit!)
    t2_best = None
    for sx44 in range(-120, 20, 2):
        for sy44 in range(-120, 20, 2):
            r2 = sx44 * sx44 + sy44 * sy44
            if r2 < 34 * 34 or r2 > 127 * 127: continue
            C.restore_mutable(jp_gen, g_jp, snap44); sj.refresh_base()
            p44 = GamePad(0, sx44, sy44)
            g_jp.step_game(p44)
            if sj.action != 0x4000440 or not (0 <= sj.yaw <= 1200): continue
            if sj.yaw not in ALL_ATAN2S: continue
            ty2 = sj.yaw
            seg = [p44]
            grabbed = False
            for k in range(6):
                p = GamePad(0x4000, 0, 0)
                g_jp.step_game(p); seg.append(p)
                if sj.action == 0x383: grabbed = True; break
            if not grabbed: continue
            # Finish pickup & throw immediately!
            ok = False
            for _ in range(85):
                btn = 0x4000 if sj.action == 0x08000208 else 0
                p = GamePad(btn, 0, 0)
                g_jp.step_game(p); seg.append(p)
                kb = get_kbb(sj, pool, kbb_jp)
                if kb and kb[0] == 4 and sj.action != 0x80000589 and sj.pos[1] >= 4292.5:
                    ok = True; break
                if sj.pos[1] < 4292.0 or (kb and kb[0] == 3):
                    break
            if not ok: continue
            # Check KBB2 landing!
            snap_t2 = C.dump_mutable(jp_gen, g_jp)
            for _ in range(35):
                g_jp.step_game(GamePad(0, 0, 0))
                kbl = get_kbb(sj, pool, kbb_jp)
                if kbl and kbl[0] == 6:
                    if abs(kbl[4] - 4293.0) < 2.0 and 1306.0 <= kbl[3] <= 1450.0:
                        sc = (len(seg), abs(kbl[3] - 1320.5))
                        if t2_best is None or sc < t2_best[0]:
                            t2_best = (sc, ty2, kbl[3], kbl[5], seg, snap_t2)
                    break
    assert t2_best is not None, "Could not find ALL_ATAN2S Throw #2!"
    _, ty2, kx2, kz2, t2_seg, snap_t2 = t2_best
    C.restore_mutable(jp_gen, g_jp, snap44); sj.refresh_base()
    for p in t2_seg: step(p)
    print(f"[STEP 2b] EXACT ALL_ATAN2S Throw #2! seg={len(t2_seg)}f jp_f={len(all_pads)} ty2={ty2} KBB2=({kx2:.2f}, {kz2:.2f}) M=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) cam={sj.lakitu_yaw}")

    # === STEP 3: Translated US Backflip (u=22952..23034) -> exact atan2s KBB a=2@t=59 -> Throw #3! ===
    # Notice: right after normal Throw #2 (ACT_THROWING -> ACT_IDLE), Mario is at (1298..1300, -5400) with KBB2=(4, 0, 12..14) already 12f in flight!
    # Check exact KBB2 oTimer right now so we align u=23034 EXACTLY with KBB2=(6, 2, 58)!!
    kb_now = get_kbb(sj, pool, kbb_jp)
    print(f"  Post-Throw #2 KBB2={kb_now[:3]} M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) act={sj.action:#x}")
    # Count exact frames from now until KBB2=(6, 2, 58)!
    snap_after_t2 = C.dump_mutable(jp_gen, g_jp)
    f_to_58 = None
    for dt in range(1, 100):
        g_jp.step_game(GamePad(0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 6 and kb[2] == 58:
            f_to_58 = dt
            break
    assert f_to_58 is not None, "KBB2 never reached (6, 2, 58)!"
    print(f"  Exact frames to KBB2=(6, 2, 58): {f_to_58}f (US u=22952..23034 is 82f)")
    # Since KBB2 is at (kx2, kz2) ~ (1315..1322, -4940), we need Mario to reach (kx2 + sin(ty2)*10, kz2 + cos(ty2)*10)
    # on frame f_to_58 (actually 1 frame later at f_to_58+1, landing with fv=-15.5 facing y~61 so KBB2 pushes Mario NORTH onto x=1298.1!).
    # Look at US u=22952..23034:
    #   u=22952..23000 (48f): run/dive south from z=-5424 to z=-4583 (+841u south, passing KBB2 at -4946!)
    #   u=23000..23003 (3f): crouch/turn -> u=23004 BACKFLIP north from z=-4597 -> lands at u=23035 on (1312.8, -4935.6)! (31f airtime!)
    # Our Mario is at z~-5400, f_to_58 ~ 70f! So we have ~39f to run/dive south to z ~ kz2 + 350, crouch 2f, BACKFLIP (31f airtime) -> land at f_to_58+1!
    # Let's check exact Backflip airtime & distance!
    C.restore_mutable(jp_gen, g_jp, snap_after_t2); sj.refresh_base()
    # First run/dive+rollout south from z=-5400 to z ~ kz2 + 345 in (f_to_58 - 32) frames!
    t_bf = f_to_58 - 31 # frame to press Z+A for Backflip (31f airtime -> lands on f_to_58 + 1!)
    print(f"  Planning Backflip at dt={t_bf} (airtime=31f -> land at dt={f_to_58+1})")

    # Build a clean south sprint/dive-rollout to (kx2 + 5, kz2 + 355) by dt = t_bf - 1, then Backflip -> fine-sweep last airborne frame for KBB2=(2,0,0)!
    # Let's test diving on frame 2..4 -> dive rollout -> run -> crouch -> Backflip!
    best_bf = None
    for dive_f in (2, 3, 4, 5, 6):
        for stop_z_off in range(300, 410, 10):
            C.restore_mutable(jp_gen, g_jp, snap_after_t2); sj.refresh_base()
            sp = []
            crouched = False
            bf_done = False
            for dt in range(f_to_58):
                # Aim toward (kx2 + 4, kz2 + stop_z_off) until dt == t_bf - 2
                if dt < t_bf - 2:
                    tx, tz = kx2 + 4.0, kz2 + stop_z_off
                    ang = sm64_atan2s(tz - sj.pos[2], tx - sj.pos[0])
                    sx, sy = yaw_to_stick(ang, sj.lakitu_yaw, 127)
                    btn = 0
                    if dt == dive_f: btn = 0x4000 # B dive!
                    elif sj.action == 0x00880456: btn = 0x8000 # A rollout!
                    elif sj.action in (0x0188088a,): btn = 0
                    elif dt > dive_f + 6 and sj.pos[2] < kz2 + stop_z_off - 160 and sj.action == 0x04000440 and sj.fvel > 28:
                        btn = 0x4000 # 2nd dive if still far!
                    if sj.pos[2] >= kz2 + stop_z_off - 10 and sj.action == 0x04000440:
                        # Slow down / crouch!
                        sx, sy = yaw_to_stick(61, sj.lakitu_yaw, 32)
                    p = GamePad(btn, sx, sy)
                elif dt == t_bf - 2:
                    # Press Z to crouch facing south (yaw~61)
                    sx, sy = yaw_to_stick(61, sj.lakitu_yaw, 40)
                    p = GamePad(0x2000, sx, sy)
                elif dt == t_bf - 1:
                    # Press Z + A for BACKFLIP!
                    p = GamePad(0xA000, 0, 0)
                else:
                    # Airborne Backflip (31f): steer directly onto KBB2 ray (kx2 + sin(ty2)*10, kz2 + cos(ty2)*10)!
                    bf_done = (sj.action == 0x01000883)
                    tx = kx2 + math.sin(ty2 * math.pi / 32768.0) * 10.0
                    tz = kz2 + math.cos(ty2 * math.pi / 32768.0) * 10.0
                    p = pd_pad(sj, GamePad(0, 0, 0), tx, tz, 2.5)
                g_jp.step_game(p); sp.append(p)
            kb = get_kbb(sj, pool, kbb_jp)
            if sj.action == 0x01000883 and abs(sj.pos[1] - 4355.0) < 25.0:
                tx = kx2 + math.sin(ty2 * math.pi / 32768.0) * 10.0
                tz = kz2 + math.cos(ty2 * math.pi / 32768.0) * 10.0
                err = math.hypot(sj.pos[0] - tx, sj.pos[2] - (tz + 15.0))
                if best_bf is None or err < best_bf[0]:
                    best_bf = (err, dive_f, stop_z_off, sp, C.dump_mutable(jp_gen, g_jp), round(sj.pos[0]-kx2,2), round(sj.pos[2]-kz2,2), round(sj.pos[1],1), round(sj.fvel,1))
    if best_bf:
        print(f"  [BF diag] best err={best_bf[0]:.2f} dive_f={best_bf[1]} stop_z={best_bf[2]} M_pre=({best_bf[5]:+.2f},{best_bf[6]:+.2f},y={best_bf[7]}) fv={best_bf[8]}")
    else:
        print("  [BF diag] No clean Backflip found — checking direct sprint!")

if __name__ == "__main__":
    main()
