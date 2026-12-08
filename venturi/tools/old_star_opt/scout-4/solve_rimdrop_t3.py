#!/usr/bin/env python3
"""Solve Step 3: Clean run->crouch->Backflip at dt=52 -> KBB2=(2,0,0) at dt=84 -> 8f 1-frame west-rim drop Throw #3!"""
import json, math, os, re, sys
OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
T2_JSON = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_after_t2.json")
T3_JSON = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_after_t3.json")
TRIG_INC = "/workspaces/sm64-combined/sm64-binds/sm64-port/include/trig_tables.inc.c"

txt = open(TRIG_INC).read()
ARCTAN_TBL = [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|-?\d+", re.search(r"gArctanTable\[0x401\]\s*=\s*\{([^}]+)\}", txt, re.S).group(1))]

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
    t2 = json.load(open(T2_JSON))
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    _, pre_pads = C.load_m64(PREFIX_M64)

    g_us = us_gen.create_game()
    for f in range(23003): g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_st, us_cam = {}, {}
    for f in range(23003, 23045):
        us_st[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.action)
        us_cam[f] = su.lakitu_yaw
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    for p in pre_pads: g_jp.step_game(p)
    for b, sx, sy in t2["pads"]: g_jp.step_game(GamePad(b, sx, sy))
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]
    kx2, kz2 = t2["kx2"], t2["kz2"]
    dx2, dz2 = kx2 - 1312.75, kz2 - (-4946.50)
    snap0 = C.dump_mutable(jp_gen, g_jp)

    # First verify exact dt when KBB2 hits (6, 2, 58) -> (6, 2, 59)!
    t58 = None
    for dt in range(1, 100):
        g_jp.step_game(GamePad(0, 0, 0))
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 6 and kb[2] == 58: t58 = dt; break
    print(f"Exact dt to KBB2=(6,2,58): t58={t58} (so land at dt={t58+2}, press Z+A at dt={t58+2-32}={t58-30}!)")
    t_bf = t58 - 30 # press Z+A on dt == t_bf -> airborne dt=t_bf+1..t58+1 -> lands at dt=t58+2!

    # Clean run (1 rollout only!) safely inside summit -> park near (kx2 + 0.0, kz2 + 365.0) -> face y=+61 -> crouch on dt=50..51!
    # Clean straight run along x~1312 -> park at (kx2 + 6.0, kz2 + 348.0) so Backflip lands at M85 = KBB2 + (-0.5, -4.8)!
    tgt_x, tgt_z = kx2 + 6.0, kz2 + 348.0
    C.restore_mutable(jp_gen, g_jp, snap0); sj.refresh_base()
    run_pads = []
    for dt in range(t_bf):
        rem = t_bf - dt
        dist_tgt = math.hypot(tgt_x - sj.pos[0], tgt_z - sj.pos[2])
        wx, wz = tgt_x, tgt_z
        if dt == 0:
            ang = sm64_atan2s(wz - sj.pos[2], wx - sj.pos[0])
            p = GamePad(0x8000, *yaw_to_stick(ang, sj.lakitu_yaw, 127))
        elif rem <= 4:
            p = GamePad(0x2000, 0, 0)
        elif rem <= 8:
            err_y = ((61 - sj.yaw + 32768) % 65536) - 32768
            if abs(err_y) > 120:
                p = GamePad(0, *yaw_to_stick(61 + 1658, sj.lakitu_yaw, 24))
            else:
                p = GamePad(0, 0, 0)
        elif rem <= 12 or dist_tgt < 6.0:
            p = GamePad(0, 0, 0)
        else:
            ang = sm64_atan2s(wz - sj.pos[2], wx - sj.pos[0])
            if dist_tgt < 220.0 and sj.fvel > max(4.0, dist_tgt * 0.14):
                p = GamePad(0, 0, 0)
            else:
                mag = 127 if dist_tgt > 180.0 else max(24, min(85, int(dist_tgt * 0.6)))
                p = GamePad(0, *yaw_to_stick(ang, sj.lakitu_yaw, mag))
        g_jp.step_game(p); run_pads.append((p.button, p.stick_x, p.stick_y))
    print(f"At dt={t_bf} (pre-BF): M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) vs tgt=({tgt_x:.2f},{tgt_z:.2f}) fv={sj.fvel:.1f} y={sj.yaw} act={hex(sj.action)}")
    if sj.action not in (0xc008220, 0xc008221):
        print("NOT CROUCHED YET — dumping last 12 frames:")
        C.restore_mutable(jp_gen, g_jp, snap0); sj.refresh_base()
        for dt, (b, sx, sy) in enumerate(run_pads):
            g_jp.step_game(GamePad(b, sx, sy))
            if dt >= t_bf - 12:
                print(f"  dt={dt+1}: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} y={sj.yaw} act={hex(sj.action)}")
        return

    # Press Z+A on dt = t_bf to Backflip!
    p_bf = GamePad(0xA000, 0, 0)
    g_jp.step_game(p_bf); run_pads.append((p_bf.button, p_bf.stick_x, p_bf.stick_y))
    assert sj.action == 0x01000883, f"Expected BACKFLIP, got {hex(sj.action)}"
    snap_bf = C.dump_mutable(jp_gen, g_jp)
    print(f"BACKFLIP LAUNCHED! y={sj.yaw} M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) fv={sj.fvel:.1f}")

    # Sweep (shx, shz) during airborne Backflip (u=23004..23034, 30 frames -> dt=t_bf+1..t58+1)!
    # At dt=t58 (u=23033): KBB2=(6,2,58) -> KBB2 rotates 18 -> ang_t58!
    # At dt=t58+1 (u=23034): KBB2=(6,2,59), Mario at y=4355 -> sweep p_land so atan2s(M_land - KBB2) == KBB2.yaw -> KBB2=(2,0,0) on dt=t58+2!
    m88_cands = []
    for shz in (-28.0, -27.5, -28.5, -27.0):
        for shx_i in range(22, 42, 2): # +2.2 .. +4.0 step 0.2
            shx = shx_i / 10.0
            C.restore_mutable(jp_gen, g_jp, snap_bf); sj.refresh_base()
            bf_seg = []
            for k in range(30):
                u = 23004 + k
                op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                p = pd_pad(sj, op, us_st[u][0] + dx2 + shx, us_st[u][2] + dz2 + shz, 1.5)
                g_jp.step_game(p); bf_seg.append((p.button, p.stick_x, p.stick_y))
            kb = get_kbb(sj, pool, kbb_jp)
            if sj.action != 0x01000883 or not (kb and kb[0] == 6 and kb[2] == 59):
                continue
            ky_tgt = kb[6]
            snap_preland = C.dump_mutable(jp_gen, g_jp)
            for sx in range(-120, 126, 2):
                def eval_d(sy_v):
                    C.restore_mutable(jp_gen, g_jp, snap_preland); sj.refresh_base()
                    g_jp.step_game(GamePad(0, sx, sy_v))
                    kb2 = get_kbb(sj, pool, kbb_jp)
                    if kb2 and kb2[0] == 2: return 0, True
                    ang = sm64_atan2s(sj.pos[2] - kb2[5], sj.pos[0] - kb2[3])
                    return ((ang - ky_tgt + 32768) % 65536) - 32768, False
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
                C.restore_mutable(jp_gen, g_jp, snap_preland); sj.refresh_base()
                g_jp.step_game(GamePad(0, sx, hit_sy))
                snap_land = C.dump_mutable(jp_gen, g_jp)
                seg_land = []
                for u in range(23035, 23039):
                    op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    g_jp.step_game(op); seg_land.append((op.button, op.stick_x, op.stick_y))
                if sj.action == 0x0400047a:
                    g_jp.step_game(GamePad(0, 0, 0)); seg_land.append((0, 0, 0))
                if 1298.001 <= sj.pos[0] <= 1298.25:
                    print(f"  [near-rim] sh=({shx:+.1f},{shz:.1f}) p_l=({sx},{hit_sy}) M=({sj.pos[0]:.4f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) act={hex(sj.action)} d={math.hypot(sj.pos[0]-kx2, sj.pos[2]-kz2):.3f}")
                if sj.action == 0x800022f and abs(sj.pos[1] - 4293.0) < 0.5 and 1298.001 <= sj.pos[0] <= 1298.18:
                    d88 = math.hypot(sj.pos[0]-kx2, sj.pos[2]-kz2)
                    m88_cands.append((sj.pos[0], d88, shx, shz, (sx, hit_sy), bf_seg, seg_land, snap_land))
                    print(f"  *** T3 M88 HIT!! sh=({shx:+.1f},{shz:.1f}) ky={ky_tgt} p_l=({sx},{hit_sy}) M88.x={sj.pos[0]:.4f} d88={d88:.3f}")
                    if len(m88_cands) >= 3: break
            if len(m88_cands) >= 3: break
        if len(m88_cands) >= 3: break

    print(f"\nFound {len(m88_cands)} T3 M88 hits! Sweeping 8f 1-frame west-rim drop Throw #3 (ANY yaw works!)...")
    ring = []
    for sx in range(-45, 46):
        for sy in range(-45, 46):
            m = math.hypot(max(0, abs(sx)-6), max(0, abs(sy)-6))
            if 20.0 <= m <= 32.5:
                ring.append((sx, sy))
    for mx88, d88, shx, shz, p_l, bf_seg, seg_land, snap_land in sorted(m88_cands):
        C.restore_mutable(jp_gen, g_jp, snap_land); sj.refresh_base()
        for b, sx, sy in seg_land: g_jp.step_game(GamePad(b, sx, sy))
        snap88 = C.dump_mutable(jp_gen, g_jp)
        for sx88, sy88 in ring:
            C.restore_mutable(jp_gen, g_jp, snap88); sj.refresh_base()
            g_jp.step_game(GamePad(0, sx88, sy88))
            if sj.action != 0x04000440 or not (-40 <= sj.yaw <= 300): continue
            ty3, fv88 = sj.yaw, sj.fvel
            hit_k4 = False
            for k in range(5):
                g_jp.step_game(GamePad(0x4000, 0, 0))
                if sj.action == 0x383:
                    if k == 4: hit_k4 = True
                    break
            if not hit_k4: continue
            g_jp.step_game(GamePad(0, 0, 0))
            kb1 = get_kbb(sj, pool, kbb_jp)
            if not (kb1 and kb1[0] == 1 and sj.pos[0] < 1298.0): continue
            mp1x = sj.pos[0]
            snap95 = C.dump_mutable(jp_gen, g_jp)
            for dsx, dsy in [(127,80),(127,40),(127,0),(127,-40),(90,-90),(60,-110),(0,-128),(100,100),(60,115),(0,127),(-60,115),(-120,40),(-127,0)]:
                C.restore_mutable(jp_gen, g_jp, snap95); sj.refresh_base()
                g_jp.step_game(GamePad(0x4000, dsx, dsy))
                kb3 = get_kbb(sj, pool, kbb_jp)
                if kb3 and kb3[0] == 4 and sj.pos[0] >= 1298.0 and abs(sj.pos[1] - 4293.0) < 0.5:
                    m3 = (round(sj.pos[0],3), round(sj.pos[2],3), hex(sj.action), round(sj.fvel,2))
                    # Verify KBB3 lands on summit and hits a=7 (dying/DIALOG_116)!
                    kbl_ok = None
                    for dt_l in range(1, 45):
                        g_jp.step_game(GamePad(0, 0, 0))
                        kbl = get_kbb(sj, pool, kbb_jp)
                        if kbl and kbl[0] == 7:
                            kbl_ok = (dt_l, round(kbl[3],2), round(kbl[4],1), round(kbl[5],2))
                            break
                    if kbl_ok:
                        full_t3 = (t2["pads"] + run_pads + bf_seg + [(0, p_l[0], p_l[1])] + seg_land +
                                   [(0, sx88, sy88)] + [(0x4000, 0, 0)]*5 + [(0, 0, 0)] + [(0x4000, dsx, dsy)])
                        rec = {"ty3": ty3, "mp1x": mp1x, "m3": m3, "kbb_die": kbl_ok, "pads": full_t3}
                        open(T3_JSON, "w").write(json.dumps(rec))
                        print(f">>> PERFECT 1-FRAME WEST-RIM DROP THROW #3 SAVED!! total_rel={len(full_t3)} ty3={ty3} Mp1={mp1x:.3f} M3={m3} KBB3_die={kbl_ok} <<<")
                        return

if __name__ == "__main__":
    main()
