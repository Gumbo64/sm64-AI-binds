#!/usr/bin/env python3
"""Quick 10s check:
1. US V075 (520f) RNG pass rate & US V074 (736f) viability on JP!
2. V088_s1 -> wdw_dj_V087 (~1185f) AND US V087_hub (430f) + V087_course (920f) = 1350f!
3. THI exit -> V081_SL_walk (342f) -> V082_SL_S6 (469f)!
"""
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

def build_rng_table():
    r = 0; idx = {}; seq = []
    while r not in idx:
        idx[r] = len(seq); seq.append(r)
        if r == 0x560A: r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        r = (0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()

def main():
    gen_jp = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, pm2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, pads74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, pads86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
    _, pads87 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64"))
    _, pads88s1 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    g = gen_jp.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pm2:
        g.step_game(p)
    snap_m2 = jc.dump_mutable(gen_jp, g)

    # 1. US V075 (520f) RNG pass rate across 40 RNGs from snap_v74_end
    for p in pads74[130152:]:
        g.step_game(p)
    snap_v74_end = jc.dump_mutable(gen_jp, g)
    us_v75 = us_pads[91924 + 737 : 93181]  # shift=+2 => 520f
    ok_us75 = []
    for k in range(40):
        jc.restore_mutable(gen_jp, g, snap_v74_end)
        sj.refresh_base()
        trng = RNG_SEQ[(RNG_IDX[0x82ad] + k * 4) % len(RNG_SEQ)]
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
        for p in us_v75:
            g.step_game(p)
        if (sj.course_stars[12] & 0x02) and sj.level == 6 and sj.action == 0x192d:
            ok_us75.append((k*4, hex(trng), hex(sj.rng)))
    print(f"1. US V075 (520f, -81f vs scout-3!): passed {len(ok_us75)}/40 (+4t steps) -> first 5: {ok_us75[:5]}")

    # 2. Test US V087_hub (430f) + V087_course (920f) from SL exit!
    g2 = gen_jp.create_game()
    sj2 = jc.FastState(g2, jc.JP)
    for p in pads86:
        g2.step_game(p)
    snap_sl = jc.dump_mutable(gen_jp, g2)

    # Find exact L11A2 entry in US V087 (us_pads[105828:106258])
    us_v87_hub = us_pads[105828 : 106262]
    jc.restore_mutable(gen_jp, g2, snap_sl)
    sj2.refresh_base()
    us87_ent = None
    for k, p in enumerate(us_v87_hub):
        g2.step_game(p)
        if us87_ent is None and sj2.level == 11:
            us87_ent = k
            print(f"2a. US V087 SL->WDW hub enters L11A{sj2.area} at {us87_ent}f (vs scout-3 607f = -{607-us87_ent}f!!)")
            break
    if us87_ent is not None:
        v87_course = pads87[137907 + 607:]
        for shift in (-1, 0, 1):
            jc.restore_mutable(gen_jp, g2, snap_sl)
            sj2.refresh_base()
            seq = list(us_v87_hub[:us87_ent + shift]) + list(v87_course)
            for p in seq:
                g2.step_game(p)
            ok = bool(sj2.course_stars[10] & 0x04) and sj2.level == 6 and sj2.action == 0x1926
            print(f"    US_hub({us87_ent+shift})+V087_course({len(v87_course)}) = {len(seq)}f -> ok={ok} wdw={sj2.course_stars[10]:#x} L{sj2.level}A{sj2.area} rng={sj2.rng:#06x}")

    # 2b. Test V088_s1 (935f from SL) -> wdw_dj_high_water -> V087_course (920f)!
    jc.restore_mutable(gen_jp, g2, snap_sl)
    sj2.refresh_base()
    for p in pads88s1[137907:]:
        g2.step_game(p)
    snap_after_88 = jc.dump_mutable(gen_jp, g2)
    # Use compile_2f's exact double-jump high-water WDW entry!
    pre0 = []
    saw_d = False
    for kf in range(240):
        if sj2.action == 0x1327: saw_d = True
        if sj2.action == 0x0c400201 and (saw_d or kf > 100): break
        pm = jc.GamePad(jc.A_BTN if (kf % 2 == 0) else 0, 0, 0)
        g2.step_game(pm); pre0.append(pm)
    snap_idle = jc.dump_mutable(gen_jp, g2)

    def steer_w(wx, wz, btn=0):
        yaw = math.atan2(wx, wz)
        cam_rad = (sj2.lakitu_yaw / 65536.0) * 2.0 * math.pi
        rel = yaw - (cam_rad + math.pi)
        return jc.GamePad(btn, int(max(-127, min(127, round(-127.0 * math.sin(rel))))), int(max(-127, min(127, round(127.0 * math.cos(rel))))))

    v87_course = pads87[137907 + 607:]
    found_87_dj = None
    for j1_f in (10, 9, 11, 8, 12, 7, 13):
        for j2_ha in (2, 4, 6, 8):
            jc.restore_mutable(gen_jp, g2, snap_idle)
            sj2.refresh_base()
            jp_p = []
            landed = False; j2_k = None
            for kf in range(100):
                if sj2.level == 11: break
                if kf > j1_f + 4 and sj2.pos[1] <= 1204.0 and not landed:
                    landed = True; j2_k = kf
                btn = 0
                if j1_f <= kf < j1_f + 4: btn = jc.A_BTN
                elif j2_k is not None and j2_k <= kf < j2_k + j2_ha: btn = jc.A_BTN
                p = steer_w(-659.0 - sj2.pos[0], -400.0 - sj2.pos[2], btn)
                g2.step_game(p); jp_p.append(p)
            if sj2.level != 11: continue
            # Splice v87_course right on first L11 frame!
            for p in v87_course:
                g2.step_game(p)
            if (sj2.course_stars[10] & 0x04) and sj2.level == 6 and sj2.action == 0x1926:
                found_87_dj = (j1_f, j2_ha, len(pre0) + len(jp_p) + len(v87_course), hex(sj2.rng))
                break
        if found_87_dj: break
    print(f"2b. V088_s1 (935f) -> wdw_dj_V087: {found_87_dj} (total V088+V087 = {935 + found_87_dj[2] if found_87_dj else 'FAIL'}f vs US 2103f!!)")

if __name__ == "__main__":
    main()
