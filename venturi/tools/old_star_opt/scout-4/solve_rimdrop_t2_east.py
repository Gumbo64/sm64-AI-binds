#!/usr/bin/env python3
"""Solve exact ALL_ATAN2S Throw #1 (KBB1.x ~ 1325..1330 -> -0.30u rim pushout!) + 1-frame west-rim drop Throw #2 (ty2 in ALL_ATAN2S)!"""
import json, math, os, re, sys
OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
TRIG_INC = "/workspaces/sm64-combined/sm64-binds/sm64-port/include/trig_tables.inc.c"

txt = open(TRIG_INC).read()
ARCTAN_TBL = [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|-?\d+", re.search(r"gArctanTable\[0x401\]\s*=\s*\{([^}]+)\}", txt, re.S).group(1))]
ALL_ATAN2S = set()
for v in ARCTAN_TBL:
    for u in (v, 0x4000 - v, 0x4000 + v, 0x8000 - v, 0x8000 + v, 0xC000 - v, 0xC000 + v, (0x10000 - v) & 0xFFFF):
        ALL_ATAN2S.add(u - 0x10000 if u >= 0x8000 else u)

def sm64_atan2s(y, x):
    def lu(a, b): return ARCTAN_TBL[int(a / b * 1024.0 + 0.5)] if b != 0 else 0
    if x >= 0:
        if y >= 0: ret = lu(x, y) if y >= x else 0x4000 - lu(y, x)
        else: y = -y; ret = 0x4000 + lu(y, x) if y < x else 0x8000 - lu(x, y)
    else:
        x = -x
        if y < 0: y = -y; ret = 0x8000 + lu(x, y) if y >= x else 0xC000 - lu(y, x)
        else: ret = 0xC000 + lu(y, x) if y < x else (0x10000 - lu(x, y)) & 0xFFFF
    ret &= 0xFFFF
    return ret - 0x10000 if ret >= 0x8000 else ret

def get_kbb(st, pool, bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == bhv:
            return (C.read_i32(st.base, b+332), C.read_i32(st.base, b+336), C.read_i32(st.base, b+340),
                    C.read_f32(st.base, b+0xA0), C.read_f32(st.base, b+0xA4), C.read_f32(st.base, b+0xA8),
                    C.read_i16(st.base, b+0xD4))
    return None

def yaw_to_stick(ty, cam, mag=127):
    rel = ((ty - cam + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rad))))), max(-128, min(127, int(round(-mag * math.cos(rad)))))

def rot_pad(op, dcam):
    if dcam == 0 or (op.stick_x == 0 and op.stick_y == 0): return op
    ang = dcam * math.pi / 32768.0
    c, s = math.cos(ang), math.sin(ang)
    return GamePad(op.button, max(-128, min(127, int(round(op.stick_x*c + op.stick_y*s)))),
                              max(-128, min(127, int(round(op.stick_y*c - op.stick_x*s)))))

def pd_pad(sj, op, tx, tz, kp):
    ex, ez = tx - sj.pos[0], tz - sj.pos[2]
    ang = sj.lakitu_yaw * math.pi / 32768.0
    dsx = kp * (ex * math.cos(ang) - ez * math.sin(ang))
    dsy = kp * (-(ez * math.cos(ang) + ex * math.sin(ang)))
    return GamePad(op.button, max(-128, min(127, int(round(op.stick_x + dsx)))),
                              max(-128, min(127, int(round(op.stick_y + dsy)))))

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    _, pre_pads = C.load_m64(PREFIX_M64)

    g_us = us_gen.create_game()
    for f in range(22870): g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_st, us_cam = {}, {}
    for f in range(22870, 22955):
        us_st[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.action)
        us_cam[f] = su.lakitu_yaw
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    for p in pre_pads: g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # Step 1: Reach ACT_HOLD_HEAVY_IDLE (fc=51) and find exact ALL_ATAN2S Throw #1 with KBB1.x in [1325.0, 1331.0]!
    t1_pre = []
    def step_pre(p):
        g_jp.step_game(p); t1_pre.append((p.button, p.stick_x, p.stick_y))
    step_pre(GamePad(0, *yaw_to_stick(-20000, sj.lakitu_yaw, 127)))
    for i in range(5):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        step_pre(GamePad(0x0002 if i in (0, 2, 4) else 0, sx, sy))
    step_pre(GamePad(0, *yaw_to_stick(-3250, sj.lakitu_yaw)))
    step_pre(GamePad(0x0002, *yaw_to_stick(-3250, sj.lakitu_yaw)))
    for k in range(6):
        step_pre(GamePad(0x4000 if k == 0 else 0, 0, 0))
        if sj.action == 0x383: break
    while sj.action != 0x08000208:
        step_pre(GamePad(0, 0, 0))
    snap_h = C.dump_mutable(jp_gen, g_jp)

    # Sweep stick (r, y_t) on 1-frame turn in ACT_HOLD_HEAVY_IDLE to hit exact ALL_ATAN2S with KBB1.x in [1323.5, 1333.0]!
    t1_best = None
    seen_st = set()
    for mag in range(25, 128, 4):
        for y_t in range(-5150, -4600, 15):
            sx, sy = yaw_to_stick(y_t, sj.lakitu_yaw, mag)
            if (sx, sy) in seen_st: continue
            seen_st.add((sx, sy))
            C.restore_mutable(jp_gen, g_jp, snap_h); sj.refresh_base()
            g_jp.step_game(GamePad(0, sx, sy))
            g_jp.step_game(GamePad(0x4000, sx, sy))
            t1_tail = [(0, sx, sy), (0x4000, sx, sy)]
            while True:
                g_jp.step_game(GamePad(0, 0, 0)); t1_tail.append((0, 0, 0))
                kb = get_kbb(sj, pool, kbb_jp)
                if kb and kb[0] == 4 and sj.action != 0x80000589: break
            ty1 = sj.yaw
            if ty1 not in ALL_ATAN2S: continue
            snap_post = C.dump_mutable(jp_gen, g_jp)
            for _ in range(15):
                g_jp.step_game(GamePad(0, 0, 0))
                kb = get_kbb(sj, pool, kbb_jp)
                if kb and kb[0] == 6:
                    if abs(kb[4] - 4293.0) < 2.0 and 1323.5 <= kb[3] <= 1333.0:
                        sc = abs(kb[3] - 1327.0)
                        if t1_best is None or sc < t1_best[0]:
                            t1_best = (sc, ty1, kb[3], kb[5], t1_pre + t1_tail, snap_post)
                    break
        if t1_best is not None and t1_best[0] < 1.5: break
    assert t1_best is not None, "No ALL_ATAN2S Throw #1 found in 1324.5..1331.0!"
    _, ty1, kx1, kz1, t1_pads, snap70 = t1_best
    print(f"[STEP 1] EXACT ALL_ATAN2S Throw #1! rel={len(t1_pads)} ty1={ty1} KBB1=({kx1:.3f}, {kz1:.3f}) |dx_rim|={kx1-1298.0:.2f}u")
    dx1, dz1 = kx1 - 1320.52, kz1 - (-5306.05)

    # Step 2: Run translated US Triple Jump (u=22870..22939), sweep (shx, shz) -> find M44.x in [1298.01, 1298.26]!
    C.restore_mutable(jp_gen, g_jp, snap70); sj.refresh_base()
    t2_pre = []
    for u in range(22870, 22877):
        k = u - 22870
        p = GamePad(0, *yaw_to_stick(10000 if k < 2 else -306, sj.lakitu_yaw, 64 if k < 2 else 127))
        g_jp.step_game(p); t2_pre.append((p.button, p.stick_x, p.stick_y))
    for u in range(22877, 22905):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        p = pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2)
        g_jp.step_game(p); t2_pre.append((p.button, p.stick_x, p.stick_y))
    snap05 = C.dump_mutable(jp_gen, g_jp)

    # Ultra-fine sweep right across M44.x == 1298.0 with step=1 on sx!
    m44_cands = []
    for shz in (-9.5, -9.7, -9.9, -9.3, -10.1):
        for shx_i in range(-104, -58, 2):
            shx = shx_i / 10.0
            C.restore_mutable(jp_gen, g_jp, snap05); sj.refresh_base()
            seg05 = []
            for u in range(22905, 22939):
                op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                if u == 22937: op = GamePad(0, op.stick_x, op.stick_y)
                p = pd_pad(sj, op, us_st[u][0] + dx1 + shx, us_st[u][2] + dz1 + shz, 1.2)
                g_jp.step_game(p); seg05.append((p.button, p.stick_x, p.stick_y))
            if sj.action != 0x01000882: continue
            snap39 = C.dump_mutable(jp_gen, g_jp)
            xs = []
            for sx in range(-40, 126, 1):
                def eval_d(sy_v):
                    C.restore_mutable(jp_gen, g_jp, snap39); sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx, sy_v))
                    kb = get_kbb(sj, pool, kbb_jp)
                    if kb and kb[0] == 2: return 0, True
                    ang = sm64_atan2s(sj.pos[2] - kb[5], sj.pos[0] - kb[3])
                    return ((ang - ty1 + 32768) % 65536) - 32768, False
                best = (99999, 0)
                hit_sy = None
                for sy0 in range(-100, 120, 16):
                    d, ok = eval_d(sy0)
                    if ok: hit_sy = sy0; break
                    if abs(d) < best[0]: best = (abs(d), sy0)
                if hit_sy is None and best[0] < 350:
                    for sy1 in range(max(-128, best[1]-15), min(127, best[1]+16)):
                        d, ok = eval_d(sy1)
                        if ok: hit_sy = sy1; break
                if hit_sy is None: continue
                C.restore_mutable(jp_gen, g_jp, snap39); sj.refresh_base()
                g_jp.step_game(GamePad(0, sx, hit_sy))
                snap40 = C.dump_mutable(jp_gen, g_jp)
                seg40 = []
                for u in range(22940, 22944):
                    op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    g_jp.step_game(op); seg40.append((op.button, op.stick_x, op.stick_y))
                xs.append(round(sj.pos[0], 2))
                if sj.action == 0x800023a and abs(sj.pos[1] - 4293.0) < 0.5 and 1298.001 <= sj.pos[0] <= 1298.36:
                    d44 = math.hypot(sj.pos[0]-kx1, sj.pos[2]-kz1)
                    m44_cands.append((sj.pos[0], d44, shx, (sx, hit_sy), seg05, seg40, snap40))
                    print(f"  *** M44 HIT!! sh=({shx:.1f},{shz:.1f}) p39=({sx},{hit_sy}) M44.x={sj.pos[0]:.4f} d44={d44:.3f}")
                    if len(m44_cands) >= 6: break
            if len(m44_cands) >= 6: break
        if len(m44_cands) >= 6: break

    m44_cands.sort(key=lambda c: c[0])
    print(f"\nFound {len(m44_cands)} M44.x in [1298.001, 1298.30]! Sweeping 1-frame west-rim drop Throw #2...")
    # Precompute full ring fv ~ 7.6..8.4
    ring = []
    for sx in range(-45, 46):
        for sy in range(-45, 46):
            m = math.hypot(max(0, abs(sx)-6), max(0, abs(sy)-6))
            if 28.5 <= m <= 31.8:
                ring.append((sx, sy))
    cam_btns = [
        (0,0,0,0), (0,0,0,16), (0,0,16,0), (0,16,0,0), (16,0,0,0),
        (0,0,16,16), (0,0,0,4), (0,0,4,16), (16,0,0,4), (0,16,0,16),
        (0,0,0,2), (0,0,0,8), (0,0,16,2), (0,0,16,8), (0,4,16,0),
        (4,0,0,16), (0,8,0,16), (0,2,0,16), (8,0,0,16), (2,0,0,16),
    ]
    best_any = None
    for mx44, d44, shx, p39, seg05, seg40, snap40 in m44_cands:
        for cbtn in cam_btns:
            C.restore_mutable(jp_gen, g_jp, snap40); sj.refresh_base()
            seg40_c = []
            for idx, (b, sx, sy) in enumerate(seg40):
                p = GamePad(cbtn[idx], sx, sy)
                g_jp.step_game(p); seg40_c.append((p.button, p.stick_x, p.stick_y))
            if sj.action != 0x800023a or sj.pos[0] < 1298.0 or sj.pos[0] > 1298.32: continue
            snap44 = C.dump_mutable(jp_gen, g_jp)
            for sx44, sy44 in ring:
                C.restore_mutable(jp_gen, g_jp, snap44); sj.refresh_base()
                g_jp.step_game(GamePad(0, sx44, sy44))
                if sj.action != 0x04000440 or not (0 <= sj.yaw <= 180): continue
                ty2, fv44 = sj.yaw, sj.fvel
                hit_k4 = False
                for k in range(5):
                    g_jp.step_game(GamePad(0x4000, 0, 0))
                    if sj.action == 0x383:
                        if k == 4: hit_k4 = True
                        break
                if not hit_k4: continue
                distg, mgx = math.hypot(sj.pos[0]-kx1, sj.pos[2]-kz1), sj.pos[0]
                g_jp.step_game(GamePad(0, 0, 0))
                kb1 = get_kbb(sj, pool, kbb_jp)
                if not (kb1 and kb1[0] == 1 and sj.pos[0] < 1298.0): continue
                mp1x = sj.pos[0]
                snap51 = C.dump_mutable(jp_gen, g_jp)
                dive_ok = None
                for dsx, dsy in [(0,-128),(30,-120),(60,-110),(90,-90),(127,-40),(127,0),(127,40),(127,80),(100,100),(60,115),(0,127),(-60,115),(-120,40),(-127,0),(-120,-40),(-80,-100)]:
                    C.restore_mutable(jp_gen, g_jp, snap51); sj.refresh_base()
                    g_jp.step_game(GamePad(0x4000, dsx, dsy))
                    kb2 = get_kbb(sj, pool, kbb_jp)
                    if kb2 and kb2[0] == 4 and sj.pos[0] >= 1298.0 and abs(sj.pos[1] - 4293.0) < 0.5:
                        m2 = (round(sj.pos[0],3), round(sj.pos[2],3), hex(sj.action), round(sj.fvel,2))
                        kbl_ok = None
                        for _ in range(35):
                            g_jp.step_game(GamePad(0, 0, 0))
                            kbl = get_kbb(sj, pool, kbb_jp)
                            if kbl and kbl[0] == 6:
                                kbl_ok = (round(kbl[3],3), round(kbl[4],1), round(kbl[5],3), kbl[6])
                                break
                        dive_ok = (dsx, dsy, m2, kbl_ok)
                        break
                in_tbl = (ty2 in ALL_ATAN2S)
                print(f"  *** 1F RIM-DROP THROW #2!! M44.x={mx44:.4f} cbtn={cbtn} p44=({sx44},{sy44}) fv={fv44:.2f} ty2={ty2}(tbl={in_tbl}) distg={distg:.2f} Mg={mgx:.3f} Mp1={mp1x:.3f} dive={dive_ok}")
                if dive_ok and dive_ok[3] and abs(dive_ok[3][1]-4293.0) < 2.0 and dive_ok[3][0] >= 1310.0:
                    full_t2_pads = (t1_pads + t2_pre + seg05 + [(0, p39[0], p39[1])] + seg40_c +
                                    [(0, sx44, sy44)] + [(0x4000, 0, 0)]*5 + [(0, 0, 0)] + [(0x4000, dive_ok[0], dive_ok[1])])
                    rec = {"ty1": ty1, "kx1": kx1, "kz1": kz1, "ty2": ty2, "in_tbl": in_tbl,
                           "kx2": dive_ok[3][0], "kz2": dive_ok[3][2], "m2": dive_ok[2], "pads": full_t2_pads}
                    if best_any is None: best_any = rec
                    if in_tbl:
                        open(os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_after_t2.json"), "w").write(json.dumps(rec))
                        print(f"  >>> PERFECT ALL_ATAN2S 1-FRAME WEST-RIM DROP THROW #2 SAVED! len={len(full_t2_pads)} ty2={ty2} KBB2=({dive_ok[3][0]}, {dive_ok[3][2]}) <<<")
                        return
    if best_any:
        open(os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_after_t2.json"), "w").write(json.dumps(best_any))
        print("Saved best_any (non-tbl) to v018_after_t2.json")

if __name__ == "__main__":
    main()
