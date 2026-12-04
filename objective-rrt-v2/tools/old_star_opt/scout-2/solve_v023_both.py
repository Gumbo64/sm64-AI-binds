#!/usr/bin/env python3
"""Compare & crush BOTH fast V023 seeds:
1) v023_hit3_ne_dead.m64 (ts74 ends rel=1803, Mario ALREADY near east wall (1491, 1206)!):
   Test instant Dive-Rollout / Long-Jump + Sideflip/Backflip/DJ at x_tr=1520..1720 -> hit WK at rel<=1818 -> grab S1 <= 1852 -> dur <= 1968f!
2) v023_opt_v2.m64 (ts74 ends rel=1769, Mario at (908, 50, 1765)!):
   Test fast Dive-Rollout / LJ + East Wall-Kick OR North Wall-Kick / Stairs -> beat v023_opt_v2's rel_wk=1830 & star=1863 -> dur <= 1955f!"""
import sys, math, struct
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack("<I", g.read_memory(C.JP["gCamera"], 4))[0]
    return struct.unpack("<h", g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

def find_best_climb(jp_gen, gj, sj, name, hdr, pref, V23_0, max_rel_wk):
    for p in pref: gj.step_game(p)
    sn0 = C.dump_mutable(jp_gen, gj)
    # Also test exact v023_opt_v2 post-WK dive pattern: WK -> 10..15f -> Dive (0x4000) straight to (1069.6, 903.7, 269.3)!
    wk_states = []
    # 1) Fast Dive-Rollout / LJ / Run + Double-Jump / Sideflip into East Wall (x=1998) or 2F Balcony Wall (z=869)!
    for app in ("run", "dive", "lj"):
        for yaw1 in (20000, 21500, 23000, 24500, 26000):
            for mode in ("sf", "dj", "bf"):
                for t_trig in (4, 8, 12, 16, 20, 24, 28, 32):
                    C.restore_mutable(jp_gen, gj, sn0)
                    seq = []; prev_a = False; st = 0; live = 0; lk = None; tr_l = 0; app_done = False; j1_l = 0
                    for k in range(205):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.time_stop & 0x48:
                            p = GamePad(0, 0, 0)
                        else:
                            live += 1
                            rel_now = len(pref) + k - V23_0
                            if rel_now > max_rel_wk: break
                            if act == 0x000008a7 and py >= 430 and pz <= 1060 and px >= 1650:
                                wk_states.append((rel_now, -py, round(px), round(py), round(pz), (app, yaw1, mode, t_trig), list(seq), C.dump_mutable(jp_gen, gj)))
                                break
                            sx, sy = stick_for_yaw(yaw1, cy, 127)
                            if py <= 1.0 and lk is None: lk = live
                            if st == 0:
                                if lk is not None and live >= lk + t_trig and py <= 1.0 and act not in (0x00880456, 0x00800457):
                                    st = 1; tr_l = live
                                    if mode == "bf": p = GamePad(0x2000, 0, 0)
                                    elif mode == "sf":
                                        sxw, syw = stick_for_yaw(yaw1 + 32768, cy, 127)
                                        p = GamePad(0, sxw, syw)
                                    else:
                                        j1_l = live; p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                elif app == "dive" and not app_done and py <= 1.0 and act == 0x04000440 and sj.fvel >= 14:
                                    app_done = True; p = GamePad(0x4000, sx, sy)
                                elif app == "lj" and not app_done and py <= 1.0 and act == 0x04000440 and sj.fvel >= 12:
                                    app_done = True; p = GamePad(0xA000, sx, sy)
                                elif act in (0x00880456, 0x00800457):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                else:
                                    p = GamePad(0, sx, sy)
                            elif st == 1:
                                dt = live - tr_l
                                if mode == "bf":
                                    if dt <= 1:
                                        sxw, syw = stick_for_yaw(-18000, cy, 80); p = GamePad(0x2000, sxw, syw)
                                    elif dt == 2: p = GamePad(0xA000, 0, 0); st = 2
                                    else: p = GamePad(0x2000, 0, 0)
                                elif mode == "sf":
                                    if dt < 2:
                                        sxw, syw = stick_for_yaw(yaw1 + 32768, cy, 127); p = GamePad(0, sxw, syw)
                                    elif dt == 2: p = GamePad(0x8000, sx, sy); st = 2
                                    else: p = GamePad(0, sx, sy)
                                else:
                                    if py <= 1.0 and live > j1_l + 4:
                                        st = 2; p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                    else:
                                        p = GamePad(0x8000 if live < j1_l + 4 else 0, sx, sy)
                            else:
                                if py <= 1.0 and act in (0x04000440,0x04000470,0x04000471,0x04000472,0x0c400201,0x04000445,0x0c000232):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                else:
                                    b = 0x8000 if (px < 1935 and sj.vel[1] > 0) else 0
                                    p = GamePad(b, sx, sy)
                        prev_a = bool(p.button & 0x8000)
                        gj.step_game(p); seq.append(p)

    wk_states.sort(key=lambda x: (x[0], x[1]))
    print(f"\n=== [{name}] Found {len(wk_states)} WKs <= rel {max_rel_wk}! Top 8 earliest: ===", flush=True)
    for w in wk_states[:8]:
        print(f"  rel_wk={w[0]:4d} pos=({w[2]},{w[3]},{w[4]}) cfg={w[5]}", flush=True)

    best = None; seen = set()
    for rel_wk, neg_py, wpx, wpy, wpz, wcfg, seq_pre, sn_wk in wk_states:
        key = (rel_wk, wpy // 10, wpz // 25)
        if key in seen: continue
        seen.add(key)
        if len(seen) > 35: break
        for wk_yoff in (-4000, -2000, 0, 2000, 4000):
            for dive_dt in (None, 8, 10, 12, 14, 16):
                for dive_yoff in (-1500, 0, 1500):
                    C.restore_mutable(jp_gen, gj, sn_wk)
                    seq2 = []; prev_a = False; star_r = None; dt_live = 0
                    for t in range(195):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.stars >= 27:
                            if star_r is None: star_r = len(pref) + len(seq_pre) + t - V23_0
                            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
                        elif sj.time_stop & 0x48:
                            p = GamePad(0, 0, 0)
                        else:
                            dt_live += 1
                            dx = 1069.6 - px; dz = 269.3 - pz; dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            if dt_live == 1:
                                sx, sy = stick_for_yaw(ty + wk_yoff, cy, 127); p = GamePad(0x8000, sx, sy)
                            elif act == 0x03000886:
                                if dive_dt is not None and dt_live == dive_dt:
                                    sx, sy = stick_for_yaw(ty + dive_yoff, cy, 127); p = GamePad(0x4000, sx, sy)
                                else:
                                    sx, sy = stick_for_yaw(ty + wk_yoff, cy, 127); p = GamePad(0x8000, sx, sy)
                            elif act in (0x00880456, 0x00800457, 0x00000478):
                                sx, sy = stick_for_yaw(ty, cy, 127); p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            elif py >= 780:
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                if dist < 185 and py < 865 and not prev_a: p = GamePad(0x8000, sx, sy)
                                elif dist > 260 and sj.fvel > 25 and py < 835 and act == 0x04000440: p = GamePad(0x4000, sx, sy)
                                else: p = GamePad(0, sx, sy)
                            else:
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                if dt_live > 35 and py < 400: break
                                p = GamePad(0, sx, sy)
                        prev_a = bool(p.button & 0x8000)
                        gj.step_game(p); seq2.append(p)
                        if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x192b:
                            dur = len(pref) + len(seq_pre) + len(seq2) - V23_0
                            if best is None or dur < best[0]:
                                best = (dur, star_r, (rel_wk, wpx, wpy, wpz), wcfg, sj.rng, list(pref) + seq_pre + seq2)
                                print(f"  *** [{name}] JACKPOT!! dur={dur}f (US=1842f {dur-1842:+d}f!! SAVED {1980-dur}f vs v023_opt_v2!!) star={star_r} rel_wk={rel_wk} ({wpx},{wpy},{wpz}) exit_rng=0x{sj.rng:04x} ***", flush=True)
                            break
    return best

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    V23_0 = 42373
    hdr_ne, pads_ne = C.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v023_hit3_ne_dead.m64")
    hdr_v2, pads_v2 = C.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64")

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    b1 = find_best_climb(jp_gen, gj, sj, "hit3_ne", hdr_ne, list(pads_ne), V23_0, 1835)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    # In v023_opt_v2, ts=74 ends at rel=1769 (frame 42373+1769 = 44142)!
    b2 = find_best_climb(jp_gen, gj, sj, "opt_v2_post74", hdr_v2, list(pads_v2[:V23_0+1769]), V23_0, 1829)

    cands = [b for b in (b1, b2) if b is not None]
    if cands:
        cands.sort(key=lambda x: x[0])
        dur, star_r, wk_info, cfg, erng, full = cands[0]
        if dur < 1980:
            out_p = f"{BASE}/runs/old_star_opt/scout-2/v023_bbh_s1_fast.m64"
            C.save_m64(out_p, hdr_v2, full)
            print(f"\nSAVED NEW BEST {out_p}: len={len(full)} dur={dur}f (US=1842f {dur-1842:+d}f, SAVED {1980-dur}f vs v023_opt_v2!) star={star_r} wk={wk_info} exit_rng=0x{erng:04x}")
        else:
            print(f"\nBest dur={dur}f (did not beat v023_opt_v2 1980f yet)")

if __name__ == "__main__":
    main()
