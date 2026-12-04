#!/usr/bin/env python3
"""Solve V023 Hit #3 @ j=1640 (no GP stun!) -> 2F climb -> S1 -> L26A1 on exact US RNG 0x20df!"""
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
    hdr_c21, c21 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v021.m64")
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in c21[:-1]: jg.step_game(p)
    sn_l6 = jc.dump_mutable(gen_j, jg)
    base_gt = sj.gt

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

    # Hit #1 @ k=12
    for k in range(13):
        if k == 0: p = pad_yaw(sj.lakitu_yaw, 1000, 0, 127)
        elif k < 9: p = pad_yaw(sj.lakitu_yaw, 1000, 0x2000, 127)
        elif k == 9: p = pad_yaw(sj.lakitu_yaw, 1000, 0xe000, 127)
        else: p = GamePad(0, 0, 0)
        jg.step_game(p); out.append(p)
    while u_i < 29315 + 1536: ug.step_game(us[u_i]); u_i += 1
    # Hit #2 @ t=53 -> rollout to j=1609
    wx1, wz1, tt1, td1, tx1, tz1 = 840, 1600, 44, 51, 260, 1370
    did_air = False
    for t in range(72):
        if t < 6: p = pad_toward(sj, wx1, wz1, 0, 127)
        elif sj.action == 0x4000471: p = pad_toward(sj, wx1, wz1, 0x8000, 127)
        elif t < tt1:
            if sj.action == 0x3000881 and not did_air: did_air = True; p = pad_toward(sj, wx1, wz1, 0x4000, 127)
            elif sj.action in (0x800457, 0x880456): p = pad_toward(sj, wx1, wz1, 0x8000 if (t % 2 == 0) else 0, 127)
            else: p = pad_toward(sj, wx1, wz1, 0, 127)
        elif t < td1: p = pad_toward(sj, tx1, tz1, 0, 127)
        elif t == td1: p = pad_toward(sj, tx1, tz1, 0x4000, 127)
        else:
            if sj.action in (0x800457, 0x880456): p = pad_toward(sj, 221, 1289, 0x8000 if (t % 2 == 0) else 0, 127)
            else: p = pad_toward(sj, 221, 1289, 0, 127)
        jg.step_game(p); out.append(p)

    # Save snapshot at j=1609 (M=(66, 110, 1253), Boo=(554, 1467), h=1, oa=3, 30f before Hit #3!)
    sn_1609 = jc.dump_mutable(gen_j, jg); out_1609 = list(out)
    # Advance U to u=1566..1585 and save U@1566..1580!
    u_snaps = {}
    while u_i <= 29315 + 1585:
        if 1564 <= u_i - 29315 <= 1582: u_snaps[u_i - 29315] = jc.dump_mutable(gen_u, ug)
        ug.step_game(us[u_i]); u_i += 1

    # From j=1609 (landing at j=1614 at (54, 0, 1270)):
    # Jump-cancel/run EAST-NORTH-EAST -> hit Boo (530, 1460) at j=1640 (k=31) with DIVE/SLIDE-KICK at ~(780, 0, 1300),
    # OR land RIGHT ON U@1566=(904, 0, 866)?? Wait: (904, 866) is 700u from Boo (530, 1460), too far!
    # Instead, hit Boo at (750, 0, 1250) at j=1640 (d=304u < 317u!), then keep running/diving NE to east wall (1562, 494)
    # OR west wall (50, 494) -> double wall-kick to 2F balcony (y=819) BEFORE j=1672 (ts=74)!!
    # Wait: HOW DOES U CLIMB FROM FLOOR 1 TO 2F BALCONY IN 22 FRAMES (u=1577 -> 1598)?!
    # Look at U@1577..1598:
    #   u=1577: U=(1278, 0, 688) fv=34 (ACT_SLIDE_KICK_SLIDE -> ACT_DOUBLE_JUMP @ 1578!)
    #   u=1589: U=(1588, 465, 516) (wall-kick off x=1588 east wall!)
    #   u=1598: U=(1327, 879, 446) (ON 2F BALCONY!!)
    # IT ONLY TAKES 21 FRAMES FROM (1278, 0, 688) TO (1327, 879, 446)!!
    # Wait: what about from (750, 0, 1280) at j=1640 to (1278, 0, 688) in 11 frames? That is 790u (a bit far for 11f),
    # WHAT ABOUT THE **WEST** WALL (x=50, z=494) OR **SOUTH-WEST** WALL (x=50, z=1200) -> 2F WEST BALCONY (x=200, y=819, z=500)?!
    # CHECK! From (366, 0, 1292) at j=1640 to WEST WALL (50, 0, 1100) is ONLY 370u (= 9 frames!!),
    # and double-jump + wall-kick off WEST WALL puts Mario ON THE 2F WEST BALCONY (x=250, y=819, z=900) BEFORE ts=74 (j=1672)!!
    # THEN WHEN ts=74 ENDS AT j=1786, MARIO IS ALREADY ON 2F (y=819!) AND RUNS STRAIGHT TO S1 (1067, 904, 277) IN ~30f -> st27 @ 1816 -> L26A1 @ ~1,932f (-47f vs v023_opt_v2)!!
    # EVEN BETTER: WHAT IF WE CLIMB TO (1067, 819, 277) FROM (780, 0, 1260) VIA EAST WALL -> REACH (1327, 879, 446) RIGHT AT j=1672?!
    # Let us check BOTH:
    # (1) How fast can we reach (1067, 904, 277) starting from j=1609 after hitting Boo @ j=1640?
    # Let us print a clean climb to S1 via east wall OR stairs right now!
    for mode, wp_h3, dive_k, target_2f in [
        ("east_dive", (760, 1280), 30, (1588, 516)),
        ("east_sk",   (720, 1290), 29, (1588, 516)),
        ("west_wk",   (350, 1250), 30, (50, 1100)),
        ("north_sk",  (600, 1180), 30, (1588, 516)),
    ]:
        jc.restore_mutable(gen_j, jg, sn_1609)
        c_out = list(out_1609)
        h_zero = None; ts74_f = None; ts74_pos = None; st27_f = None
        for k in range(300):
            if k < dive_k:
                btn = 0x8000 if sj.action == 0x4000471 else (0x8000 if sj.action in (0x800457, 0x880456) and k%2==0 else 0)
                p = pad_toward(sj, wp_h3[0], wp_h3[1], btn, 127)
            elif k == dive_k:
                p = pad_toward(sj, target_2f[0], target_2f[1], 0x4000, 127)
            elif sj.time_stop == 74:
                if ts74_f is None: ts74_f = len(c_out); ts74_pos = tuple(round(v) for v in sj.pos)
                p = GamePad(0, 0, 0)
            else:
                if sj.action in (0x800457, 0x880456):
                    p = pad_toward(sj, target_2f[0], target_2f[1], 0x8000 if k%2==0 else 0, 127)
                elif h_zero is not None and ts74_f is None:
                    # 32f window before star spawn! Sprint to east/west wall and jump + wall-kick!
                    d_wall = math.hypot(sj.pos[0]-target_2f[0], sj.pos[2]-target_2f[1])
                    btn = 0x8000 if (sj.pos[1] < 10 and d_wall < 550) or (sj.action == 0x8a7) else 0
                    p = pad_toward(sj, target_2f[0], target_2f[1], btn, 127)
                else:
                    # After cutscene: if on 2F (y>=750), run straight to star (1067, 904, 277)!
                    # If on 1F, go up the stairs (900, 1200) -> (900, 400)!
                    if sj.pos[1] >= 750:
                        d_s = math.hypot(sj.pos[0]-1067, sj.pos[2]-277)
                        btn = 0x8000 if (d_s < 200 and sj.pos[1] < 830) else 0
                        p = pad_toward(sj, 1067, 277, btn, 127)
                    else:
                        # Climb stairs at x=900, z=1150 -> 450!
                        tx, tz = (900, 1150) if (sj.pos[1] < 50 and abs(sj.pos[0]-900) > 150) else (900, 350)
                        btn = 0x8000 if (k % 8 == 0 and sj.pos[1] < 800) else 0
                        p = pad_toward(sj, tx, tz, btn, 127)
            jg.step_game(p); c_out.append(p)
            h = struct.unpack("<I", jg.read_memory(jc.JP["gObjectPool"]+80*608+388,4))[0]
            if h == 0 and h_zero is None: h_zero = k
            if sj.stars >= 27 and st27_f is None:
                st27_f = len(c_out)
                # Finish star dance to L26A1!
                for _ in range(140):
                    jg.step_game(GamePad(0, 0, 0)); c_out.append(GamePad(0, 0, 0))
                    if sj.level == 26 and sj.area == 1 and sj.action == 0x192b:
                        break
                print(f"*** COMPLETE ({mode})!! h0@+{h_zero} ts74@{ts74_f} pos={ts74_pos} st27@{st27_f} END={len(c_out)}f (vs US {len(c_out)-1842:+d}f, vs v023_opt_v2 {len(c_out)-1979:+d}f) L{sj.level}A{sj.area} bbh=0x{sj.course_stars[4]:02x} ***", flush=True)
                break
        else:
            print(f"  {mode:10s}: h0={h_zero} ts74@{ts74_f} pos={ts74_pos} end=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) st={sj.stars}", flush=True)

if __name__ == "__main__":
    main()
