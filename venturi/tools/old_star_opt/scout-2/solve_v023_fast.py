#!/usr/bin/env python3
"""Optimize V023 BBH:S1 from v023_hit3_ne_dead.m64 (rel=1,655, ts74=+31..+148) -> target <= 1,945f (-35f+ vs v023_opt_v2 1,980f!):
1) Fast Dive-Rollout / Long-Jump / Instant-Run from (1491, 1206) to (1800..1890, 880..1020) BEFORE ts=74!
2) Immediate Backflip (Z+A) OR Sideflip into East Wall (x=1998, y=450..540, z=850..1030) -> Wall-Kick at k <= 30 (pre-ts74!) OR k=149..165!
3) Tight midair dive straight into S1 (1069.6, 903.7, 269.3) at low height for 116f ground Star-Dance exit -> L26A1!"""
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

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr_ne, pads_ne = C.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v023_hit3_ne_dead.m64")
    V23_0 = 42373

    # Also allow backing up 0, 2, 4 frames of pads_ne (Mario is already airborne in ACT_JUMP_KICK after Hit #3 -> drift east earlier!)
    sn_backs = {}
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for i, p in enumerate(pads_ne):
        gj.step_game(p)
        b = len(pads_ne) - 1 - i
        if b in (0, 2, 4):
            sn_backs[b] = (C.dump_mutable(jp_gen, gj), list(pads_ne[:i+1]))

    # Stage 1: Sweep fast approach (Run / Dive-Rollout / Long-Jump) + Backflip/Sideflip into East Wall (x=1998, y>=440, z<=1040)!
    wk_states = []
    for back in (0, 2):
        sn_b, pref_b = sn_backs[back]
        for app in ("run", "dive", "lj"):
            for yaw1 in (21000, 22500, 24000, 25500):
                for flip in ("bf", "sf"):
                    for x_tr in (1720, 1770, 1810, 1850, 1890, 1925):
                        for turn_f in (1, 2, 3):
                            C.restore_mutable(jp_gen, gj, sn_b)
                            seq = []; prev_a = False; st = 0; tr_live = 0; live = 0; app_done = False
                            for k in range(182):
                                cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                                if sj.time_stop & 0x48:
                                    p = GamePad(0, 0, 0)
                                else:
                                    live += 1
                                    if act == 0x000008a7 and py >= 435 and pz <= 1040:
                                        rel_wk = len(pref_b) + k - V23_0
                                        wk_states.append((rel_wk, -py, round(px), round(py), round(pz), (back, app, yaw1, flip, x_tr, turn_f), pref_b, list(seq), C.dump_mutable(jp_gen, gj)))
                                        break
                                    if st == 0:
                                        sx, sy = stick_for_yaw(yaw1, cy, 127)
                                        if px >= x_tr and py <= 1.0 and act not in (0x00880456, 0x00800457):
                                            st = 1; tr_live = live
                                            if flip == "bf": p = GamePad(0x2000, 0, 0)
                                            else:
                                                sxw, syw = stick_for_yaw(yaw1 + 32768, cy, 127)
                                                p = GamePad(0, sxw, syw)
                                        elif app == "dive" and not app_done and py <= 1.0 and act == 0x04000440 and sj.fvel >= 14:
                                            app_done = True; p = GamePad(0x4000, sx, sy)
                                        elif app == "lj" and not app_done and py <= 1.0 and act == 0x04000440 and sj.fvel >= 12:
                                            app_done = True; p = GamePad(0xA000, sx, sy)
                                        elif act in (0x00880456, 0x00800457):
                                            p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                        else:
                                            p = GamePad(0, sx, sy)
                                    elif st == 1:
                                        dt = live - tr_live
                                        if flip == "bf":
                                            if dt < turn_f:
                                                sxw, syw = stick_for_yaw(-18000, cy, 80)
                                                p = GamePad(0x2000, sxw, syw)
                                            elif dt == turn_f:
                                                p = GamePad(0xA000, 0, 0); st = 2
                                            else:
                                                p = GamePad(0x2000, 0, 0)
                                        else:
                                            if dt < turn_f:
                                                sxw, syw = stick_for_yaw(yaw1 + 32768, cy, 127)
                                                p = GamePad(0, sxw, syw)
                                            elif dt == turn_f:
                                                sx, sy = stick_for_yaw(yaw1, cy, 127)
                                                p = GamePad(0x8000, sx, sy); st = 2
                                            else:
                                                sx, sy = stick_for_yaw(yaw1, cy, 127)
                                                p = GamePad(0, sx, sy)
                                    else:
                                        sx, sy = stick_for_yaw(18000 if flip == "bf" else yaw1, cy, 127)
                                        b = 0x8000 if (px < 1935 and sj.vel[1] > 0) else 0
                                        p = GamePad(b, sx, sy)
                                prev_a = bool(p.button & 0x8000)
                                gj.step_game(p); seq.append(p)

    wk_states.sort(key=lambda x: (x[0], x[1]))
    print(f"Found {len(wk_states)} FAST East WKs (py>=435, z<=1040)! Top 15 earliest:", flush=True)
    for w in wk_states[:15]:
        print(f"  rel_wk={w[0]:4d} pos=({w[2]},{w[3]},{w[4]}) cfg={w[5]}", flush=True)

    # Stage 2: From top 35 earliest distinct WKs, sweep post-WK dive & steer straight into S1 (1069.6, 903.7, 269.3)!
    best = None
    seen = set()
    for rel_wk, neg_py, wpx, wpy, wpz, wcfg, pref_b, seq_pre, sn_wk in wk_states:
        key = (rel_wk, wpy // 8, wpz // 20)
        if key in seen: continue
        seen.add(key)
        if len(seen) > 35: break

        for wk_yoff in (-4000, -2000, 0, 2000, 4000):
            for dive_dt in (None, 7, 9, 11, 13, 15, 17):
                for dive_yoff in (-2000, 0, 2000):
                    C.restore_mutable(jp_gen, gj, sn_wk)
                    seq2 = []; prev_a = False; star_r = None; dt_live = 0
                    for t in range(210):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.stars >= 27:
                            if star_r is None: star_r = len(pref_b) + len(seq_pre) + t - V23_0
                            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
                        elif sj.time_stop & 0x48:
                            p = GamePad(0, 0, 0)
                        else:
                            dt_live += 1
                            dx = 1069.6 - px; dz = 269.3 - pz; dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            if dt_live == 1:
                                sx, sy = stick_for_yaw(ty + wk_yoff, cy, 127)
                                p = GamePad(0x8000, sx, sy)
                            elif act == 0x03000886:
                                if dive_dt is not None and dt_live == dive_dt:
                                    sx, sy = stick_for_yaw(ty + dive_yoff, cy, 127)
                                    p = GamePad(0x4000, sx, sy)
                                else:
                                    sx, sy = stick_for_yaw(ty + wk_yoff, cy, 127)
                                    p = GamePad(0x8000, sx, sy)
                            elif act in (0x00880456, 0x00800457, 0x00000478):
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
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
                            dur = len(pref_b) + len(seq_pre) + len(seq2) - V23_0
                            if best is None or dur < best[0]:
                                best = (dur, star_r, (rel_wk, wpx, wpy, wpz), (wcfg, wk_yoff, dive_dt, dive_yoff), sj.rng, list(pref_b) + seq_pre + seq2)
                                print(f"*** JACKPOT!! dur={dur}f (US=1842f {dur-1842:+d}f!! SAVED {1980-dur}f vs v023_opt_v2!!) star={star_r} rel_wk={rel_wk} ({wpx},{wpy},{wpz}) exit_rng=0x{sj.rng:04x} cfg={wcfg} ***", flush=True)
                            break

    if best is not None:
        dur, star_r, wk_info, cfg, erng, full = best
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v023_bbh_s1_fast.m64"
        C.save_m64(out_p, hdr_ne, full)
        print(f"\nSAVED {out_p}: len={len(full)} dur={dur}f (US=1842f {dur-1842:+d}f, SAVED {1980-dur}f vs v023_opt_v2!) star={star_r} wk={wk_info} exit_rng=0x{erng:04x}")

if __name__ == "__main__":
    main()
