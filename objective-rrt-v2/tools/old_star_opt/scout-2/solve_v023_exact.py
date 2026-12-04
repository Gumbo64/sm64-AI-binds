#!/usr/bin/env python3
"""Solve V023 BBH:S1 (Ghost Hunt) exact US 7310M replay on JP WASM (~1,914f, -65f vs v023_opt_v2)."""
import struct, sys, math, json
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def pad_yaw(cy, ty, btn=0, mag=127):
    rel = (ty - cy) * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel); m = max(abs(sx), abs(sy), 1e-9)
    return GamePad(btn, max(-127,min(127,int(round(sx/m*mag)))), max(-127,min(127,int(round(sy/m*mag)))))

def pad_toward(sj, tx, tz, btn=0, mag=127):
    ty = math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi
    return pad_yaw(sj.lakitu_yaw, ty, btn, mag)

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, c21 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v021.m64")
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in c21[:-1]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", 0x20df))
    for p in us[:29315]: ug.step_game(p)

    out = []; u_i = 29315
    def step_sync_until(u_target):
        nonlocal u_i
        while u_i < 29315 + u_target:
            j_dlg = (sj.action == 0x20001306 or (sj.time_stop == 66 and sj.action == 0xc400201))
            u_dlg = (su.action == 0x20001306 or (su.time_stop == 66 and su.action == 0xc400201))
            if j_dlg and not u_dlg:
                btn = 0x8000 if (sj.dialog != -1 and len(out) % 2 == 0) else 0
                p = GamePad(btn, 0, 0); jg.step_game(p); out.append(p); continue
            if u_dlg and not j_dlg:
                ug.step_game(us[u_i]); u_i += 1; continue
            if sj.action == 0x20001306 and su.action == 0x20001306:
                up = us[u_i]; ug.step_game(up); u_i += 1
                btn = (up.button & 0x00FF) | (0x8000 if (sj.dialog != -1 and len(out) % 2 == 0) else 0)
                p = GamePad(btn, 0, 0); jg.step_game(p); out.append(p); continue
            up = us[u_i]
            d_cam = ((su.lakitu_yaw - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
            jp_pad = jc.turned_pad(up, d_cam) if abs(d_cam) >= 16 else up
            ug.step_game(up); u_i += 1; jg.step_game(jp_pad); out.append(jp_pad)

    step_sync_until(1375)
    jg.step_game(us[29315 + 1375]); out.append(us[29315 + 1375])
    seen_d = False
    while sj.time_stop != 0 or sj.action == 0x20001306:
        if sj.dialog != -1: seen_d = True
        btn = 0x8000 if (seen_d and sj.dialog == -1) else (0x8000 if (sj.dialog != -1 and len(out) % 2 == 0) else 0)
        p = GamePad(btn, 0, 0); jg.step_game(p); out.append(p)
    ug.step_game(us[29315 + 1375])
    rel = 20300 * (2.0 * math.pi / 65536.0) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel); m = max(abs(sx), abs(sy), 1e-9)
    p_snap = GamePad(0x8000, max(-127,min(127,int(round(sx/m*127)))), max(-127,min(127,int(round(sy/m*127)))))
    jg.step_game(p_snap); out.append(p_snap)
    u_i = 29315 + 1376
    step_sync_until(1462)

    # Hit #1 @ k=12 (ty_go=1000, kick_k=9)!
    for k in range(13):
        if k == 0: p = pad_yaw(sj.lakitu_yaw, 1000, 0, 127)
        elif k < 9: p = pad_yaw(sj.lakitu_yaw, 1000, 0x2000, 127)
        elif k == 9: p = pad_yaw(sj.lakitu_yaw, 1000, 0xe000, 127)
        else: p = GamePad(0, 0, 0)
        jg.step_game(p); out.append(p)
    sn_hit1 = jc.dump_mutable(gen_j, jg); out_hit1 = list(out)

    # Advance U to u=1564..1568 and save snapshots!
    u_snaps = {}
    while u_i <= 29315 + 1572:
        if 1562 <= u_i - 29315 <= 1572:
            u_snaps[u_i - 29315] = jc.dump_mutable(gen_u, ug)
            if u_i - 29315 in (1564, 1565, 1566, 1567):
                print(f"U@{u_i-29315}: pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) fv={su.fvel:.1f} yw={su.yaw} a={hex(su.action)}", flush=True)
        ug.step_game(us[u_i]); u_i += 1

    # Stage 1: From Hit #1 (t=0, M=(1072, 930), Boo -> (1025, 1518)),
    # run south around Boo to W1=(1025, 1800) by t=46, then dive NORTH at t=49..51 -> HIT #2!
    # Boo bounces NORTH to ~(1025, 1000)!
    # Stage 2: Run cleanly onto U@1565 = (866.6, 0, 883.9) facing northeast (yw~20300, toward (1562, 494)!)
    # and hand off directly to US u=1565..1842!!
    # Sweep W=(840,1600) [already proven hit2@52!] and south-east W=(1250,1920) with later turn!
    sn_t60 = None; out_t60 = None; hit2_t = -1; best_boo = (9999, None)
    for wx1, wz1, tt1, td1, tx1, tz1 in [
        (840, 1600, 42, 50, 260, 1370),
        (840, 1600, 44, 51, 260, 1370),
        (800, 1680, 46, 51, 260, 1200),
        (880, 1720, 48, 52, 400, 1000),
        (950, 1800, 48, 52, 600, 1000),
        (1150, 1920, 48, 52, 740, 937),
        (1300, 1950, 50, 54, 740, 937),
    ]:
        jc.restore_mutable(gen_j, jg, sn_hit1)
        cur_out = list(out_hit1)
        did_air = False; h2 = -1
        for t in range(65):
            if t < 6: p = pad_toward(sj, wx1, wz1, 0, 127)
            elif sj.action == 0x4000471: p = pad_toward(sj, wx1, wz1, 0x8000, 127)
            elif t < tt1:
                if sj.action == 0x3000881 and not did_air:
                    did_air = True; p = pad_toward(sj, wx1, wz1, 0x4000, 127)
                elif sj.action == 0x800457:
                    p = pad_toward(sj, wx1, wz1, 0x8000 if (t % 2 == 0) else 0, 127)
                else:
                    p = pad_toward(sj, wx1, wz1, 0, 127)
            elif t < td1:
                p = pad_toward(sj, tx1, tz1, 0, 127)
            elif t == td1:
                p = pad_toward(sj, tx1, tz1, 0x4000, 127)
            else:
                if sj.action in (0x800457, 0x880456):
                    p = pad_toward(sj, 700, 960, 0x8000 if (t % 2 == 0) else 0, 127)
                else:
                    p = pad_toward(sj, 700, 960, 0, 127)
            jg.step_game(p); cur_out.append(p)
            h = struct.unpack("<I", jg.read_memory(jc.JP["gObjectPool"]+80*608+388,4))[0]
            if h <= 1 and h2 < 0: h2 = t
        bx, _, bz = struct.unpack("<fff", jg.read_memory(jc.JP["gObjectPool"]+80*608+160, 12))
        db = math.hypot(bx - 709, bz - 1116)
        print(f"W1=({wx1},{wz1}) tt={tt1} td={td1}: hit2@{h2:2d} M=({sj.pos[0]:.0f},{sj.pos[2]:.0f}) Boo=({bx:.0f},{bz:.0f}) db={db:.0f} a={hex(sj.action)}", flush=True)
        if h2 >= 0 and db < best_boo[0]:
            best_boo = (db, h2)
            sn_t60 = jc.dump_mutable(gen_j, jg); out_t60 = list(cur_out); hit2_t = h2
    if sn_t60 is None:
        sys.exit(0)
    print(f"Picked best Hit #2: hit2_t={hit2_t} db={best_boo[0]:.0f}", flush=True)
    t_base = 65

    # Sweep exact approach (wx2, wz2, t_go, u_hand) to land on U@1564/1565/1566 at full speed (fv~32..42) facing U@1566!
    # Look at U@1564..1567: U is moving along vector (740,937) -> (867,884) -> (904,866) -> (938,850) -> (968,835) -> (1360,649) -> (1562,494)!
    # So start at W2=(700..780, 950..920) at t=hit2_t+40, then run+dive/walk straight through (904,866) toward (1360,649)!
    # At t = hit2_t + 49, hand off to US u=1565 (or 1564/1566)!
    best = (9999, None)
    for wx2, wz2 in [(700, 955), (740, 937), (660, 975), (780, 918), (620, 990)]:
        for t_launch in range(hit2_t + 30, hit2_t + 44, 2):
            for dive_launch in (False, True):
                for u_hand in (1564, 1565, 1566, 1567):
                    jc.restore_mutable(gen_j, jg, sn_t60); jc.restore_mutable(gen_u, ug, u_snaps[u_hand])
                    c_out = list(out_t60)
                    t_end = hit2_t + (u_hand - 1516)
                    for t in range(t_base, t_end):
                        if t < t_launch:
                            d2 = math.hypot(sj.pos[0]-wx2, sj.pos[2]-wz2)
                            if sj.action in (0x800457, 0x880456):
                                p = pad_toward(sj, wx2, wz2, 0x8000 if (t % 2 == 0) else 0, 127)
                            elif d2 > 40:
                                p = pad_toward(sj, wx2, wz2, 0, 127)
                            else:
                                p = pad_toward(sj, 1360, 649, 0, 40)
                        elif dive_launch and t == t_launch:
                            p = pad_toward(sj, 1360, 649, 0x4000, 127)
                        else:
                            if sj.action in (0x800457, 0x880456):
                                p = pad_toward(sj, 1360, 649, 0x8000 if (t % 2 == 0) else 0, 127)
                            else:
                                p = pad_toward(sj, 1360, 649, 0, 127)
                        jg.step_game(p); c_out.append(p)
                    dp = math.hypot(sj.pos[0]-su.pos[0], sj.pos[2]-su.pos[2])
                    if dp < best[0]:
                        best = (dp, (wx2, wz2, t_launch, dive_launch, u_hand, tuple(round(v,1) for v in sj.pos), round(sj.fvel,1), hex(sj.action)))
                    if dp < 120:
                        u_cur = 29315 + u_hand; st27 = None; h_min = 3; max_y = 0
                        while u_cur < 31157 + 15 and len(c_out) < 2100:
                            up = us[u_cur] if u_cur < len(us) else GamePad(0, 0, 0)
                            d_cam = ((su.lakitu_yaw - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                            jp_pad = jc.turned_pad(up, d_cam) if abs(d_cam) >= 16 else up
                            ug.step_game(up); u_cur += 1; jg.step_game(jp_pad); c_out.append(jp_pad)
                            if sj.pos[1] > max_y: max_y = sj.pos[1]
                            h = struct.unpack("<I", jg.read_memory(jc.JP["gObjectPool"]+80*608+388,4))[0]
                            if h < h_min: h_min = h
                            if st27 is None and sj.stars >= 27: st27 = len(c_out)
                            if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x192b:
                                print(f"*** JACKPOT!! W2=({wx2},{wz2}) tl={t_launch} dl={dive_launch} uh={u_hand} dp={dp:.1f} st27@{st27} V023 COMPLETE: dur={len(c_out)}f (US=1842f, {len(c_out)-1842:+d}f!! vs v023_opt_v2=1979f, {len(c_out)-1979:+d}f!!) bbh=0x{sj.course_stars[4]:02x} rng=0x{sj.rng:04x} ***", flush=True)
                                with open(f"{BASE}/tools/old_star_opt/scout-2/v023_win_pads.json", "w") as f:
                                    json.dump([[p.button, p.stick_x, p.stick_y] for p in c_out], f)
                                sys.exit(0)
                        if h_min == 0 or max_y > 600:
                            print(f"CLOSE! W2=({wx2},{wz2}) tl={t_launch} dl={dive_launch} uh={u_hand}: dp={dp:5.1f} h_min={h_min} max_y={max_y:4.0f} st={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    print(f"Best dp: {best}", flush=True)

if __name__ == "__main__":
    main()
