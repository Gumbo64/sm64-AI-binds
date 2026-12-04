#!/usr/bin/env python3
"""Solve exact +0f 1-frame west-rim drop Throw #2 by tuning p40/p41 pushout -> M44.x in [1298.002, 1298.095], d44 in [162.4, 163.5]!"""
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

    # Build ty1 = -5259 Throw #1 (KBB1 = (1314.728, 4293.0, -5273.143))
    pads = []
    def step(p):
        g_jp.step_game(p); pads.append(p)

    step(GamePad(0, *yaw_to_stick(-20000, sj.lakitu_yaw, 127)))
    for i in range(6):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        step(GamePad(0x0002 if i in (0, 2, 4) else 0, sx, sy))
    sx6b, sy6b = yaw_to_stick(-4500, sj.lakitu_yaw)
    step(GamePad(0x0002, max(-128, min(127, sx6b - 18)), max(-128, min(127, sy6b + 3))))
    for k in range(6):
        step(GamePad(0x4000 if k == 0 else 0, 0, 0))
        if sj.action == 0x383: break
    ty1 = sj.yaw
    while True:
        step(GamePad(0x4000 if sj.action == 0x08000208 else 0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 4 and sj.action != 0x80000589: break
    kx1, kz1 = 1314.7281494140625, -5273.14306640625
    dx1, dz1 = kx1 - 1320.52, kz1 - (-5306.05)

    # Exact verified path to KBB a=2@u=22940: sh=(-12.14, -12.2), p39=(88, 49)
    for u in range(22870, 22877):
        k = u - 22870
        step(GamePad(0, *yaw_to_stick(10000 if k < 2 else -306, sj.lakitu_yaw, 64 if k < 2 else 127)))
    for u in range(22877, 22905):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        step(pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2))
    for u in range(22905, 22939):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        if u == 22937: op = GamePad(0, op.stick_x, op.stick_y)
        step(pd_pad(sj, op, us_st[u][0] + dx1 - 12.14, us_st[u][2] + dz1 - 12.2, 1.2))
    step(GamePad(0, 88, 49))
    kb = get_kbb(sj, pool, kbb_jp)
    assert kb and kb[0] == 2, f"Expected KBB a=2, got {kb}"
    print(f"u=22940: M=({sj.pos[0]:.3f},{sj.pos[1]:.1f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f} y={sj.yaw} act={hex(sj.action)} KBB={kb[:3]} ({kb[3]:.3f},{kb[5]:.3f})")
    snap40 = C.dump_mutable(jp_gen, g_jp)

    # First print default u=22940..22944 trace!
    for u in range(22940, 22944):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        g_jp.step_game(op)
        kb = get_kbb(sj, pool, kbb_jp)
        d = math.hypot(sj.pos[0]-kb[3], sj.pos[2]-kb[5])
        print(f"  def u={u+1}: M=({sj.pos[0]:.3f},{sj.pos[1]:.1f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f} y={sj.yaw} act={hex(sj.action)} d={d:.3f} op=({op.button},{op.stick_x},{op.stick_y})")

    # Sweep p40 & p41 sticks to see exact reachable (M44.x, d44)!
    cands = []
    for sx40 in range(-120, 121, 30):
        for sy40 in range(-120, 121, 30):
            C.restore_mutable(jp_gen, g_jp, snap40); sj.refresh_base()
            g_jp.step_game(GamePad(0, sx40, sy40))
            if sj.action != 0x04000478: continue
            snap41 = C.dump_mutable(jp_gen, g_jp)
            for sx41 in range(-120, 121, 20):
                for sy41 in range(-120, 121, 20):
                    C.restore_mutable(jp_gen, g_jp, snap41); sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx41, sy41))
                    if sj.pos[0] < 1298.0 or sj.pos[0] > 1298.45: continue
                    # step u=22942, 22943 with (0,0,0)
                    g_jp.step_game(GamePad(0, 0, 0))
                    g_jp.step_game(GamePad(0, 0, 0))
                    if sj.action == 0x800023a and 1298.001 <= sj.pos[0] <= 1298.16 and abs(sj.pos[1] - 4293.0) < 0.5:
                        d44 = math.hypot(sj.pos[0]-kx1, sj.pos[2]-kz1)
                        cands.append((sj.pos[0], d44, (sx40, sy40), (sx41, sy41), sj.pos[2]))
    cands.sort(key=lambda c: (c[0], -c[1]))
    print(f"\nFound {len(cands)} tight M44.x in [1298.001, 1298.16] cands! Top 12:")
    for c in cands[:12]:
        print(f"  M44.x={c[0]:.4f} d44={c[1]:.3f} z={c[4]:.3f} p40={c[2]} p41={c[3]}")

    # Test 1-frame west-rim drop on top 25 tightest M44 cands!
    cam_btns = [
        (0,0,0,0), (0,0,0,16), (0,0,16,0), (0,16,0,0), (16,0,0,0),
        (0,0,16,16), (0,0,0,4), (0,0,4,16), (16,0,0,4), (0,16,0,16),
        (0,0,0,2), (0,0,0,8), (0,0,16,2), (0,0,16,8), (0,4,16,0),
    ]
    # Deduplicate by (round(M44.x, 3), round(d44, 2))
    seen = set()
    uniq = []
    for c in cands:
        key = (round(c[0], 3), round(c[1], 2))
        if key not in seen:
            seen.add(key); uniq.append(c)

    best_any = None
    best_tbl = None
    for mx44, d44, p40, p41, mz44 in uniq[:30]:
        for cbtn in cam_btns:
            C.restore_mutable(jp_gen, g_jp, snap40); sj.refresh_base()
            g_jp.step_game(GamePad(cbtn[0], p40[0], p40[1]))
            g_jp.step_game(GamePad(cbtn[1], p41[0], p41[1]))
            g_jp.step_game(GamePad(cbtn[2], 0, 0))
            g_jp.step_game(GamePad(cbtn[3], 0, 0))
            if sj.action != 0x800023a or sj.pos[0] < 1298.0: continue
            snap44 = C.dump_mutable(jp_gen, g_jp)
            sx_c, sy_c = yaw_to_stick(20, sj.lakitu_yaw, 41)
            for sx44 in range(max(-128, sx_c - 18), min(127, sx_c + 19)):
                for sy44 in range(max(-128, sy_c - 18), min(127, sy_c + 19)):
                    r2 = sx44*sx44 + sy44*sy44
                    if r2 < 34*34 or r2 > 55*55: continue
                    C.restore_mutable(jp_gen, g_jp, snap44); sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx44, sy44))
                    if sj.action != 0x04000440 or not (0 <= sj.yaw <= 120): continue
                    ty2 = sj.yaw
                    fv44 = sj.fvel
                    hit_k4 = False
                    for k in range(5):
                        g_jp.step_game(GamePad(0x4000, 0, 0))
                        if sj.action == 0x383:
                            if k == 4: hit_k4 = True
                            break
                    if not hit_k4: continue
                    distg = math.hypot(sj.pos[0]-kx1, sj.pos[2]-kz1)
                    mgx = sj.pos[0]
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
                    print(f"  *** 1F RIM-DROP HIT!! M44.x={mx44:.4f} d44={d44:.2f} p40={p40} p41={p41} cbtn={cbtn} p44=({sx44},{sy44}) fv={fv44:.2f} ty2={ty2}(tbl={in_tbl}) distg={distg:.2f} Mp1={mp1x:.3f} dive={dive_ok}")
                    rec = {"p40": list(p40), "p41": list(p41), "cbtn": list(cbtn), "p44": [sx44, sy44], "ty2": ty2, "in_tbl": in_tbl, "mp1x": mp1x, "dive": dive_ok}
                    if dive_ok and dive_ok[3] and abs(dive_ok[3][1]-4293.0) < 2.0 and dive_ok[3][0] >= 1308.0:
                        if best_any is None: best_any = rec
                        if in_tbl:
                            best_tbl = rec
                            print("  >>> PERFECT ALL_ATAN2S 1-FRAME WEST-RIM DROP THROW #2 FOUND!! <<<")
                            open(os.path.join(OBRRT, "tools/old_star_opt/scout-4/t2_rimdrop.json"), "w").write(json.dumps(rec, indent=2))
                            return
    if best_any:
        open(os.path.join(OBRRT, "tools/old_star_opt/scout-4/t2_rimdrop.json"), "w").write(json.dumps(best_any, indent=2))
        print("Saved best_any (non-tbl) to t2_rimdrop.json")

if __name__ == "__main__":
    main()
