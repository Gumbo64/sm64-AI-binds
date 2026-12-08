#!/usr/bin/env python3
"""Ship-first V019 BoB:100c+S2 summit optimizer anchored on scout-1/v018_to_v019_weld.m64[:24372+2040].
At r=2040: Mario=(2767.6, 4293.0, -4357.6) c=99; Bob-omb slot=63=(2897.1, 4293.0, -4315.0).
Koopa arrives at (3183.7, 4293.1, -4357.3) at r=2103 (42f earlier than w19's r=2145!).
Plan:
  1) Grab & throw (or kick) Bob-omb slot=63 during r=2040..2075 so its 100th coin settles near Koopa's talk zone.
  2) Talk to Koopa on the earliest frame possible (~r=2103..2105, -40..42f!).
  3) Optimal win-dialog mash -> grab 100th coin (+1f after dialog!) -> grab 100c star (st22) -> optimal DIALOG_13 mash -> instant S2 grab (st23) -> L6A1!
"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
OUT  = f"{BASE}/runs/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

KOOPA_STOP = (3183.7, -4357.3)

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
    V18_END = 24076
    J_ENT = 24372
    r0 = 2040
    f0 = J_ENT + r0

    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in w19[:f0]: jg.step_game(p)
    sn0 = jc.dump_mutable(gen, jg)
    JP_P = jc.JP["gObjectPool"]
    def obj_pos(sl): return struct.unpack("<fff", jg.read_memory(JP_P + sl * 0x260 + 0xA0, 12))

    # Inspect w19's win-dialog mash and DIALOG_13 mash timings!
    # In w19: Koopa win dialog ts_on=2144 -> ts_off=2202 (58f), DIALOG_13 ts_on=2406 -> ts_off=2454 (48f).
    w_win_dlg = [w19[J_ENT + r] for r in range(2144, 2205)]
    w_d13     = [w19[J_ENT + r] for r in range(2406, 2457)]

    # Stage 1: Grab Bob-omb slot=63 immediately at r=2040..2060, throw toward (throw_x, throw_z), stand RIGHT beside coin (80..115u) so +1f grabs c=100 & cancels S2 cutscene!
    best_all = None
    for throw_tx, throw_tz in ((3140.0, -4420.0), (3180.0, -4400.0), (3100.0, -4480.0), (3200.0, -4460.0), (3060.0, -4550.0)):
        for k_lj in (3, 5, 7, 9, 11):
            for lim in (10.0, 45.0, 72.0):
                jc.restore_mutable(gen, jg, sn0)
                tail = []
                holding = False; hold_k = 0; thrown = False; r_talk = None; coin_pos = None; t_k = 0
                for k in range(185):
                    r = r0 + k
                    if sj.coins >= 100 and r_talk is None: break
                    if r_talk is not None and sj.time_stop == 0 and sj.action == 0x0c400201:
                        break
                    if r_talk is not None:
                        dk = r - r_talk
                        p = w_win_dlg[dk] if dk < len(w_win_dlg) else GamePad(0x8000 if dk%2==0 else 0, 0, 0)
                        jg.step_game(p); tail.append(p)
                        continue
                    if sj.time_stop != 0:
                        r_talk = r
                        p = w_win_dlg[0]
                        jg.step_game(p); tail.append(p)
                        continue

                    if not thrown:
                        bx, by, bz = obj_pos(63)
                        low = sj.action & 0x00000FFF
                        if low in (0x383, 0x207, 0x588, 0x442):
                            holding = True
                        if holding:
                            sx, sy = steer(sj, throw_tx, throw_tz)
                            if low in (0x207, 0x442):
                                hold_k += 1
                                btn = 0x4000 if hold_k == 1 else 0
                            else:
                                btn = 0
                            if hold_k >= 1 and low not in (0x383, 0x207, 0x588, 0x442):
                                thrown = True
                        else:
                            d_b = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
                            sx, sy = steer(sj, bx, bz)
                            btn = 0x4000 if (d_b < 145 and sj.action == 0x04000440 and k % 2 == 0) else 0
                    else:
                        t_k += 1
                        cs = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                        if cs: coin_pos = cs[0]
                        tx, tz = (coin_pos[0], coin_pos[2]) if coin_pos else (obj_pos(63)[0], obj_pos(63)[2])
                        d_tgt = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                        btn = 0
                        if t_k == k_lj:
                            sx, sy = steer(sj, tx, tz, 127.0); btn = 0x2000
                        elif t_k == k_lj + 1:
                            sx, sy = steer(sj, tx, tz, 127.0); btn = 0xA000
                        elif sj.action == 0x3000888:
                            if d_tgt < 130.0: sx, sy = 0, 0; btn = 0x2000
                            else: sx, sy = steer(sj, tx, tz, 127.0)
                        elif d_tgt > lim:
                            sx, sy = steer(sj, tx, tz, min(127.0, max(40.0, (d_tgt - lim)*3.0)))
                        else:
                            sx, sy = 0, 0
                    p = GamePad(btn, sx, sy)
                    jg.step_game(p); tail.append(p)

                if r_talk is None or sj.coins >= 100: continue
                cs = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                if not cs: continue
                cx, cy, cz = cs[0]
                d_c = math.hypot(cx - sj.pos[0], cz - sj.pos[2])
                if d_c > 150.0: continue
                print(f"  S1 HIT: r_talk={r_talk} end_r={r0+len(tail)} d_c={d_c:.1f} cy={cy:.0f} cfg=({(throw_tx,throw_tz)},klj={k_lj},lim={lim})", flush=True)

                # Stage 2: Grab 100th coin (+1..2f -> cancels S2 cutscene!) -> 100c star (st22) -> DIALOG_13 -> S2 (0x7f8a40, st23) -> L6A1!
                t_pre = list(tail)
                r_c100 = r_st22 = r_st23 = r_l6 = None
                d13_on = None
                for k2 in range(440):
                    r = r0 + len(t_pre)
                    if sj.stars >= 23 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                        r_l6 = r; break
                    if sj.stars >= 23:
                        p = GamePad(0x8000 if k2 % 2 == 0 else 0, 0, 0)
                    elif sj.stars == 22:
                        if sj.time_stop != 0:
                            if d13_on is None: d13_on = r
                            dk = r - d13_on
                            p = w_d13[dk] if dk < len(w_d13) else GamePad(0x8000 if dk%2==0 else 0, 0, 0)
                        else:
                            sts = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f8a40]
                            if sts:
                                sx, sy = steer(sj, sts[0][0], sts[0][2])
                                d_s = math.hypot(sts[0][0]-sj.pos[0], sts[0][2]-sj.pos[2])
                                btn = 0x8000 if (d_s < 160 and sj.action in (0x0c400201, 0x04000440)) else (0x8000 if sj.vel[1] > 0 else 0)
                                p = GamePad(btn, sx, sy)
                            else:
                                p = GamePad(0, 0, 0)
                    elif sj.coins >= 100:
                        if r_c100 is None: r_c100 = r
                        if sj.time_stop != 0: p = GamePad(0, 0, 0)
                        else:
                            st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                            if st100:
                                sx, sy = steer(sj, st100[0][0], st100[0][2])
                                d_s = math.hypot(st100[0][0]-sj.pos[0], st100[0][2]-sj.pos[2])
                                btn = 0x8000 if (d_s < 160 and sj.action in (0x0c400201, 0x04000440)) else (0x8000 if sj.vel[1] > 0 else 0)
                                p = GamePad(btn, sx, sy)
                            else: p = GamePad(0, 0, 0)
                    else:
                        cs2 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] in (0x7f7b70, 0x7f5380) and o["pos"][1] > 4200]
                        if cs2:
                            sx, sy = steer(sj, cs2[0][0], cs2[0][2])
                            d2 = math.hypot(cs2[0][0]-sj.pos[0], cs2[0][2]-sj.pos[2])
                            btn = 0x8000 if (cs2[0][1] > 4360 and d2 < 95 and sj.action in (0x0c400201, 0x04000440)) else 0
                            p = GamePad(btn, sx, sy)
                        else:
                            p = GamePad(0, 0, 0)
                    jg.step_game(p); t_pre.append(p)
                    if r_st22 is None and sj.stars >= 22: r_st22 = r0 + len(t_pre)
                    if r_st23 is None and sj.stars >= 23: r_st23 = r0 + len(t_pre)

                if r_l6 is not None:
                    dur = 296 + r_l6
                    print(f"  *** COMPLETE V019: dur={dur}f (US=2769f, {dur-2769:+d}f!! w19=2878f, {dur-2878:+d}f!!) | talk=r{r_talk} c100=r{r_c100} st22=r{r_st22} st23=r{r_st23} l6=r{r_l6} d_c={d_c:.0f} cfg=({(throw_tx,throw_tz)},klj={k_lj},lim={lim})", flush=True)
                    if best_all is None or dur < best_all[0]:
                        best_all = (dur, r_talk, r_c100, r_st22, r_st23, r_l6, sj.rng, list(t_pre))

    if best_all is None:
        print("No complete summit V019 found!")
        return
    dur, r_talk, r_c100, r_st22, r_st23, r_l6, end_rng, tail_best = best_all
    full_pads = list(w19[:f0]) + tail_best
    out_p = f"{OUT}/v019_bob_100c_s2_welded_fast.m64"
    jc.save_m64(out_p, hdr, full_pads)
    print(f"\nSAVED {out_p} len={len(full_pads)} dur={dur}f ({dur-2769:+d}f vs US, {dur-2878:+d}f vs w19!!) end_rng=0x{end_rng:04x} in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
