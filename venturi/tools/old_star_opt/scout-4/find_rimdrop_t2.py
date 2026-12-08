#!/usr/bin/env python3
"""Find exact +0f 1-frame west-rim drop Throw #2 (k=4, KBB1=(1,0,0), Mp1<1298.0, ACT_DIVE onto summit, ty2 in ALL_ATAN2S)."""
import math, os, re, sys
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

    # Build ty1 = -5259 Throw #1 (KBB1 = (1314.728, 4293.0, -5273.14))
    g_jp.step_game(GamePad(0, *yaw_to_stick(-20000, sj.lakitu_yaw, 127)))
    for i in range(6):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        g_jp.step_game(GamePad(0x0002 if i in (0, 2, 4) else 0, sx, sy))
    sx6b, sy6b = yaw_to_stick(-4500, sj.lakitu_yaw)
    g_jp.step_game(GamePad(0x0002, max(-128, min(127, sx6b - 18)), max(-128, min(127, sy6b + 3))))
    for k in range(6):
        g_jp.step_game(GamePad(0x4000 if k == 0 else 0, 0, 0))
        if sj.action == 0x383: break
    ty1 = sj.yaw
    while True:
        g_jp.step_game(GamePad(0x4000 if sj.action == 0x08000208 else 0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 4 and sj.action != 0x80000589: break
    snap70 = C.dump_mutable(jp_gen, g_jp)
    for _ in range(15):
        g_jp.step_game(GamePad(0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 6:
            kx1, kz1 = kb[3], kb[5]
            break
    print(f"Throw #1: ty1={ty1} (in_tbl={ty1 in ALL_ATAN2S}) KBB1=({kx1:.3f}, {kz1:.3f})")
    dx1, dz1 = kx1 - 1320.52, kz1 - (-5306.05)

    # Pre-run u=22870..22905
    C.restore_mutable(jp_gen, g_jp, snap70); sj.refresh_base()
    for u in range(22870, 22877):
        k = u - 22870
        g_jp.step_game(GamePad(0, *yaw_to_stick(10000 if k < 2 else -306, sj.lakitu_yaw, 64 if k < 2 else 127)))
    for u in range(22877, 22905):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        g_jp.step_game(pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2))
    snap05 = C.dump_mutable(jp_gen, g_jp)

    # Search (shx, shz) to land M44 on x in [1298.005, 1298.35] with dz in [164.0, 174.0]!
    m44_cands = []
    for shz_i in range(-22, -11): # -22 .. -12
        shz = float(shz_i)
        for shx_i in range(-132, -112, 2): # -13.2 .. -11.4
            shx = shx_i / 10.0
            C.restore_mutable(jp_gen, g_jp, snap05); sj.refresh_base()
            for u in range(22905, 22939):
                op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                if u == 22937: op = GamePad(0, op.stick_x, op.stick_y)
                g_jp.step_game(pd_pad(sj, op, us_st[u][0] + dx1 + shx, us_st[u][2] + dz1 + shz, 1.2))
            if sj.action != 0x01000882 or abs(sj.pos[1] - 4328.0) > 6.0: continue
            snap39 = C.dump_mutable(jp_gen, g_jp)
            # Find p39 hitting KBB a=2@22940
            hit39 = None
            for sx in range(40, 125, 4):
                def eval_d(sy_v):
                    C.restore_mutable(jp_gen, g_jp, snap39); sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx, sy_v))
                    kb = get_kbb(sj, pool, kbb_jp)
                    if kb and kb[0] == 2: return 0, True
                    ang = sm64_atan2s(sj.pos[2] - kb[5], sj.pos[0] - kb[3])
                    return ((ang - ty1 + 32768) % 65536) - 32768, False
                best = (99999, 0)
                for sy0 in range(-40, 120, 16):
                    d, ok = eval_d(sy0)
                    if ok: hit39 = (sx, sy0); break
                    if abs(d) < best[0]: best = (abs(d), sy0)
                if hit39: break
                if best[0] < 400:
                    for sy1 in range(max(-128, best[1]-15), min(127, best[1]+16)):
                        d, ok = eval_d(sy1)
                        if ok: hit39 = (sx, sy1); break
                if hit39: break
            if not hit39: continue
            C.restore_mutable(jp_gen, g_jp, snap39); sj.refresh_base()
            g_jp.step_game(GamePad(0, hit39[0], hit39[1]))
            snap40 = C.dump_mutable(jp_gen, g_jp)
            for u in range(22940, 22944):
                g_jp.step_game(rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768))
            if sj.action == 0x800023a and abs(sj.pos[1] - 4293.0) < 0.5 and 1298.001 <= sj.pos[0] <= 1298.40:
                dz44 = kz1 - sj.pos[2]
                m44_cands.append((dz44, sj.pos[0], sj.pos[2], shx, shz, hit39, snap40))
                print(f"  M44 cand: sh=({shx:.1f},{shz:.1f}) p39={hit39} M44=({sj.pos[0]:.3f},{sj.pos[2]:.2f}) dz={dz44:.2f}")
                break # 1 good shx per shz!

    print(f"\nFound {len(m44_cands)} M44 candidates! Testing 1-frame rim-drop across dz={sorted(round(c[0],1) for c in m44_cands)}...")
    cam_btns = [
        (0,0,0,0), (0,0,0,16), (0,0,16,0), (0,16,0,0), (16,0,0,0),
        (0,0,16,16), (0,0,0,4), (0,0,4,16), (16,0,0,4), (0,16,0,16),
    ]
    wins = []
    for dz44, mx44, mz44, shx, shz, hit39, snap40 in sorted(m44_cands, key=lambda c: -c[0]):
        if dz44 < 163.5: continue
        for cbtn in cam_btns:
            C.restore_mutable(jp_gen, g_jp, snap40); sj.refresh_base()
            for idx, u in enumerate(range(22940, 22944)):
                op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                g_jp.step_game(GamePad(cbtn[idx], op.stick_x, op.stick_y))
            if sj.action != 0x800023a or sj.pos[0] < 1298.0: continue
            snap44 = C.dump_mutable(jp_gen, g_jp)
            # Sweep stick ring r in [36..68] targeting y44 in [0..120]
            # Approximate stick dir for y=20 using lakitu_yaw:
            sx_c, sy_c = yaw_to_stick(20, sj.lakitu_yaw, 50)
            for sx44 in range(max(-128, sx_c - 22), min(127, sx_c + 23)):
                for sy44 in range(max(-128, sy_c - 22), min(127, sy_c + 23)):
                    r2 = sx44*sx44 + sy44*sy44
                    if r2 < 36*36 or r2 > 72*72: continue
                    C.restore_mutable(jp_gen, g_jp, snap44); sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx44, sy44))
                    if sj.action != 0x04000440 or not (0 <= sj.yaw <= 200): continue
                    ty2 = sj.yaw
                    fv44 = sj.fvel
                    # Step k=0..4 with B
                    hit_k4 = False
                    for k in range(5):
                        g_jp.step_game(GamePad(0x4000, 0, 0))
                        if sj.action == 0x383:
                            if k == 4: hit_k4 = True
                            break
                    if not hit_k4: continue
                    distg = math.hypot(sj.pos[0]-kx1, sj.pos[2]-kz1)
                    mgx = sj.pos[0]
                    # Step 1 more frame (u=22950 -> 22951): pickup finishes (KBB=(1,0,0)) + pushout!
                    g_jp.step_game(GamePad(0, 0, 0))
                    kb1 = get_kbb(sj, pool, kbb_jp)
                    if not (kb1 and kb1[0] == 1 and sj.pos[0] < 1298.0): continue
                    mp1x = sj.pos[0]
                    snap51 = C.dump_mutable(jp_gen, g_jp)
                    # Test 1-frame throw + dive back onto summit!
                    dive_ok = None
                    for dsx, dsy in [(0,-128),(30,-120),(60,-110),(90,-90),(127,-40),(127,0),(127,40),(127,80),(100,100),(60,115),(0,127),(-60,115),(-120,40),(-127,0),(-120,-40),(-80,-100)]:
                        C.restore_mutable(jp_gen, g_jp, snap51); sj.refresh_base()
                        g_jp.step_game(GamePad(0x4000, dsx, dsy))
                        kb2 = get_kbb(sj, pool, kbb_jp)
                        if kb2 and kb2[0] == 4 and sj.pos[0] >= 1298.0 and abs(sj.pos[1] - 4293.0) < 0.5:
                            # Check KBB2 landing!
                            kbl_ok = None
                            for _ in range(35):
                                g_jp.step_game(GamePad(0, 0, 0))
                                kbl = get_kbb(sj, pool, kbb_jp)
                                if kbl and kbl[0] == 6:
                                    kbl_ok = (kbl[3], kbl[4], kbl[5], kbl[6])
                                    break
                            dive_ok = (dsx, dsy, sj.pos[0], sj.action, kbl_ok)
                            break
                    in_tbl = (ty2 in ALL_ATAN2S)
                    print(f"  *** 1F RIM-DROP HIT!! sh=({shx:.1f},{shz:.1f}) dz={dz44:.2f} cbtn={cbtn} p44=({sx44},{sy44}) fv={fv44:.2f} ty2={ty2}(tbl={in_tbl}) distg={distg:.2f} Mg={mgx:.3f} Mp1={mp1x:.3f} dive={dive_ok}")
                    wins.append((in_tbl, ty2, shx, shz, hit39, cbtn, (sx44, sy44), dive_ok))
                    if in_tbl and dive_ok and dive_ok[4] and abs(dive_ok[4][1]-4293.0) < 2.0 and dive_ok[4][0] >= 1308.0:
                        print("  >>> PERFECT ALL_ATAN2S 1-FRAME WEST-RIM DROP THROW #2 FOUND!! <<<")
                        return
        if len(wins) >= 5:
            break
    print(f"Total 1f rim-drop hits: {len(wins)}")

if __name__ == "__main__":
    main()
