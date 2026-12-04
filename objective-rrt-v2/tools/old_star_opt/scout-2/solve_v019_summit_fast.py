#!/usr/bin/env python3
"""Ship-first V019 BoB:100c+S2 summit optimizer using ACT_AIR_THROW on Bob-omb slot=63!
At r=2076..2078: hold-jump (A) -> air-throw (B) throws Bob-omb ~320u right into Koopa's 360u
circle near S2 (3025, 4500, -4608) AND frees Mario 14 frames earlier than ground throw!
Mario stands at d_c = 25..65u BEFORE r=2116 -> talks to Koopa at r=2116..2118 (-26..28f!),
grabs c=100 on r=2191..2193 (overlapping S2 cutscene!), grabs st22, DIALOG_13, S2 (st23) -> L6A1!
"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
OUT  = f"{BASE}/runs/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

KOOPA_STOP = (3183.7, -4357.3)
S2_POS     = (3025.0, 4500.0, -4608.2)

def steer(s, tx, tz, mag=127.0):
    dx, dz = tx - s.pos[0], tz - s.pos[2]
    if dx*dx + dz*dz < 1e-9: return 0, 0
    rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx/m*mag)))), max(-128, min(127, int(round(sy/m*mag))))

def main():
    t0 = time.time()
    hdr, w19 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    J_ENT = 24372
    r0 = 2040
    f0 = J_ENT + r0

    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in w19[:f0]: jg.step_game(p)
    sn0 = jc.dump_mutable(gen, jg)
    JP_P = jc.JP["gObjectPool"]
    def obj_pos(sl): return struct.unpack("<fff", jg.read_memory(JP_P + sl * 0x260 + 0xA0, 12))

    # Stage 1: Carry Bob-omb SW toward (2550, -4050) for r=2076..r_turn, turn toward ang for 4f,
    # then ACT_AIR_THROW (A at r_jump, B at r_jump+1)! 600u air-throw lands DEAD-CENTER at (3050, -4600)
    # (right under S2 AND well inside Koopa's 360u talk circle!), and Mario runs right up to dc=35..75u BEFORE r=2116!
    s1_hits = []
    for r_turn in (2082, 2085, 2088, 2091):
        r_jump = r_turn + 4
        for ang_deg in range(295, 345, 5):
            ang = math.radians(ang_deg)
            for stop_d in (55.0, 75.0, 95.0):
                jc.restore_mutable(gen, jg, sn0)
                pads = []
                r_talk = None
                for k in range(95):
                    r = r0 + k
                    if sj.coins >= 100: break
                    if sj.time_stop != 0:
                        r_talk = r; break
                    bx, by, bz = obj_pos(63)
                    if r < 2076:
                        d_b = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
                        sx, sy = steer(sj, bx, bz)
                        btn = 0x4000 if (d_b < 145 and sj.action == 0x04000440 and k % 2 == 0) else 0
                    elif r < r_turn:
                        sx, sy = steer(sj, 2550.0, -4050.0); btn = 0
                    elif r < r_jump:
                        tx, tz = sj.pos[0] + 500*math.cos(ang), sj.pos[2] + 500*math.sin(ang)
                        sx, sy = steer(sj, tx, tz); btn = 0
                    elif r == r_jump:
                        tx, tz = sj.pos[0] + 500*math.cos(ang), sj.pos[2] + 500*math.sin(ang)
                        sx, sy = steer(sj, tx, tz); btn = 0x8000
                    elif r == r_jump + 1:
                        tx, tz = sj.pos[0] + 500*math.cos(ang), sj.pos[2] + 500*math.sin(ang)
                        sx, sy = steer(sj, tx, tz); btn = 0x4000
                    else:
                        cs = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                        if cs:
                            cx, cy, cz = cs[0]
                            vx, vz = KOOPA_STOP[0] - cx, KOOPA_STOP[1] - cz
                            vm = max(math.hypot(vx, vz), 1e-6)
                            wx, wz = cx + vx/vm * stop_d, cz + vz/vm * stop_d
                        else:
                            wx, wz = 3060.0, -4580.0
                        dk = math.hypot(wx - KOOPA_STOP[0], wz - KOOPA_STOP[1])
                        if dk > 348.0:
                            wx = KOOPA_STOP[0] + (wx - KOOPA_STOP[0]) * (342.0 / dk)
                            wz = KOOPA_STOP[1] + (wz - KOOPA_STOP[1]) * (342.0 / dk)
                        dt = math.hypot(wx - sj.pos[0], wz - sj.pos[2])
                        sx, sy = steer(sj, wx, wz, min(127.0, max(35.0, dt * 3.0))) if dt > 8.0 else (0, 0)
                        btn = 0
                    p = GamePad(btn, sx, sy)
                    jg.step_game(p); pads.append(p)
                if r_talk is not None and r_talk <= 2124 and sj.coins == 99:
                    cs = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                    if cs:
                        cx, cy, cz = cs[0]
                        dc = math.hypot(cx - sj.pos[0], cz - sj.pos[2])
                        ds2 = math.hypot(cx - S2_POS[0], cz - S2_POS[2])
                        if dc < 140.0:
                            sc = (r_talk - 2116) * 25.0 + ds2 * 0.5 + dc * 1.2
                            s1_hits.append((sc, r_talk, dc, ds2, (r_turn, ang_deg, stop_d), list(pads), jc.dump_mutable(gen, jg)))

    s1_hits.sort(key=lambda x: x[0])
    print(f"Stage 1 (AIR-THROW): {len(s1_hits)} hits with r_talk<=2124 & dc<120u!! Top 10:", flush=True)
    for h in s1_hits[:10]:
        print(f"  sc={h[0]:5.1f} r_talk={h[1]} (-{2144-h[1]}f!) dc={h[2]:5.1f} ds2={h[3]:5.1f} cfg={h[4]}", flush=True)

    # Stage 2: Finish win dialog (dk>=2!) -> grab c=100 right as ts=74 fires! -> st22 -> DIALOG_13 -> S2 (st23) -> L6A1!
    best = None
    for idx, (sc, r_talk, dc, ds2, cfg, tail1, sn_talk) in enumerate(s1_hits[:16]):
        for ph in (0, 1):
            for dive_c in (False, True):
                jc.restore_mutable(gen, jg, sn_talk)
                pads = list(tail1)
                dk = 0
                while dk < 80 and sj.time_stop != 0:
                    btn = 0x8000 if (dk >= 2 and (dk + ph) % 2 == 0) else 0
                    p = GamePad(btn, 0, 0)
                    jg.step_game(p); pads.append(p); dk += 1
                r_dlg_end = r0 + len(pads)
                r_c100 = r_st22 = r_st23 = r_l6 = d13_on = None
                for k2 in range(520):
                    r = r0 + len(pads)
                    if sj.stars >= 23 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                        r_l6 = r; break
                    if sj.stars >= 23:
                        p = GamePad(0x8000 if k2 % 2 == 0 else 0, 0, 0)
                    elif sj.stars == 22:
                        if sj.time_stop != 0:
                            if d13_on is None: d13_on = r
                            d_dk = r - d13_on
                            p = GamePad(0x8000 if (d_dk >= 1 and (d_dk + ph) % 2 == 0) else 0, 0, 0)
                        else:
                            sts = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f8a40]
                            if sts:
                                sx, sy = steer(sj, sts[0][0], sts[0][2])
                                d_s = math.hypot(sts[0][0] - sj.pos[0], sts[0][2] - sj.pos[2])
                                btn = 0x8000 if (d_s < 160 and sj.action in (0x0c400201, 0x04000440, 0x04000470)) else (0x8000 if sj.vel[1] > 0 else 0)
                                p = GamePad(btn, sx, sy)
                            else:
                                p = GamePad(0, 0, 0)
                    elif sj.coins >= 100:
                        if r_c100 is None: r_c100 = r
                        if sj.time_stop != 0:
                            p = GamePad(0, 0, 0)
                        else:
                            st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                            if st100:
                                sx, sy = steer(sj, st100[0][0], st100[0][2])
                                d_s = math.hypot(st100[0][0] - sj.pos[0], st100[0][2] - sj.pos[2])
                                btn = 0x8000 if (d_s < 160 and sj.action in (0x0c400201, 0x04000440, 0x04000470)) else (0x8000 if sj.vel[1] > 0 else 0)
                                p = GamePad(btn, sx, sy)
                            else:
                                p = GamePad(0, 0, 0)
                    else:
                        cs2 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                        if cs2:
                            sx, sy = steer(sj, cs2[0][0], cs2[0][2])
                            d2 = math.hypot(cs2[0][0]-sj.pos[0], cs2[0][2]-sj.pos[2])
                            btn = 0x4000 if (dive_c and d2 > 40.0 and sj.action == 0x04000440) else 0
                            p = GamePad(btn, sx, sy)
                        else:
                            p = GamePad(0, 0, 0)
                    jg.step_game(p); pads.append(p)
                    if r_st22 is None and sj.stars >= 22: r_st22 = r0 + len(pads)
                    if r_st23 is None and sj.stars >= 23: r_st23 = r0 + len(pads)
                if r_l6 is not None:
                    dur = 296 + r_l6
                    if best is None or dur < best[0]:
                        best = (dur, r_talk, r_dlg_end, r_c100, r_st22, r_st23, r_l6, sj.rng, list(pads), (idx, ph, dive_c, cfg))
                        print(f"  *** NEW BEST V019: dur={dur}f (US=2769f, {dur-2769:+d}f! w19=2878f, {dur-2878:+d}f!!) | talk=r{r_talk} dlg=r{r_dlg_end} c100=r{r_c100} st22=r{r_st22} st23=r{r_st23} l6=r{r_l6} cfg={(ph, dive_c, cfg)}", flush=True)

    if best is None:
        print(f"No complete V019 found in {time.time()-t0:.1f}s!", flush=True)
        return
    dur, r_talk, r_dlg_end, r_c100, r_st22, r_st23, r_l6, end_rng, tail_best, meta = best
    full_pads = list(w19[:f0]) + tail_best
    out_p = f"{OUT}/v019_bob_100c_s2_welded_fast.m64"
    jc.save_m64(out_p, hdr, full_pads)
    print(f"\nSAVED {out_p} len={len(full_pads)} dur={dur}f ({dur-2769:+d}f vs US, {dur-2878:+d}f vs w19!!) end_rng=0x{end_rng:04x} meta={meta} in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
