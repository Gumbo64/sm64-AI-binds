#!/usr/bin/env python3
"""Clean, fast, 100% closed-loop Frame-0 solver for V077 THI:100c+S3.

Strict order: 100c STAR FIRST (79->80, thi_mask 0x03->0x43) -> S3 STAR SECOND (80->81, 0x43->0x47) -> L6A2 exit.
Architecture (zero BLJ, zero water, zero North Bridge backtrack!):
  1. Start from v077_39f5_r1252.m64[:133074+90] (on L13A1 Spawn Beach, c=0)
  2. Spawn Beach: GP all 3 Huge Goombas (+15c -> 15c)
  3. Spawn Tunnel (z=6450, tol=60) -> Center Canyon Blue Coin Switch (-777,-1544,1233) (+10c -> 25c)
  4. Stomp Green Koopa obj[38] -> ride Koopa Shell up Center Canyon to (523,-511,1074) -> enter L13A3 door (410,-512,717)
  5. Replay deterministic 309f L13A3 Red Coin Cave slice (+24c -> 49c) -> exit to L13A1 (402,-511,927)
  6. High Ground Pre-Race (+25c -> 74c):
       - obj[34] 5 yellow coins (870,-502,2828) (+5c -> 54c)
       - East Plateau obj[15] Huge Goomba (3444,-511,3011) (+5c -> 59c)
       - Sky Bridge z=1000 -> West Plateau obj[35] (-3180,-511,2080) (+5c -> 64c)
       - West Plateau obj[16] (-3622,-511,3100) (+5c -> 69c)
       - West Ridge obj[19] (-3177,932,-2366) (+5c -> 74c)  [optional if >=75c]
  7. Talk to Koopa (DIALOG 9) at (-1900,-511,2400) -> Race STRAIGHT DOWNHILL (beats Koopa by ~600f!):
       - West Ridge 5 coins (-4911,-395,-1433) (+5c -> 79c)  [wait: collect remaining +26c!]
       Wait: let's also grab Spawn Wooden Post obj[31] (+5c) + FlyGuy obj[36] (+2c) = +7c extra so we have 101c+ margin!
       - North Bridge 5 coins (-66,-1637,-4944) (+5c)
       - Flag Peninsula obj[6] (7069,-1535,-4758) (+5c) + obj[7] (7177,-1535,-3522) (+5c) -> 100c+!
  8. Grab 100c STAR FIRST right on Flag Peninsula (st=79->80, thi_mask=0x03->0x43)
  9. Walk to Koopa at Flag (7400,-1535,-6300) -> DIALOG 31 -> Grab S3 STAR SECOND (st=80->81, 0x43->0x47) -> L6A2 exit!
"""
import ctypes, math, pathlib, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_from1805 import V077Runner

SEED_39F5 = ROOT / "runs/old_star_opt/coin100-runner/v077_39f5_r1252.m64"
OUT_M64 = ROOT / "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_opt.m64"
ENTRY_FRAME = 133074


class CleanV077(V077Runner):
    def gp_point(self, tx, tz, rad=1200, want_gain=10, max_walk=220):
        """Walk onto (tx, tz), ground-pound (for Blue Coin Switch), and collect spawned coins."""
        c0 = self.coins()
        f0 = len(self.inps)
        self.walk_smart(tx, tz, tol=40.0, max_f=max_walk, use_lj=False)
        print(f"  [gp_switch] pre-gp pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) target=({tx},{tz})", flush=True)
        for _ in range(3):
            self.step(0, 0, 0)
        # Jump straight onto switch and GP
        for attempt in range(4):
            if self.find_objs(it=0x10, near=(tx, self.pos()[1], tz), rad=rad) or self.coins() >= c0 + want_gain:
                break
            mx, my, mz = self.pos()
            dx, dz = tx - mx, tz - mz
            if math.hypot(dx, dz) > 45:
                self.walk_smart(tx, tz, tol=35.0, max_f=60, use_lj=False)
                mx, my, mz = self.pos()
                dx, dz = tx - mx, tz - mz
            for jf in range(10):
                mx, my, mz = self.pos()
                dx, dz = tx - mx, tz - mz
                d2 = math.hypot(dx, dz)
                sx, sy = self.stick_toward(dx, dz, 65 if d2 > 22 else 0)
                self.step(S.BTN_A, sx, sy)
            self.step(S.BTN_Z, 0, 0)
            for _ in range(28):
                self.step(0, 0, 0)
                if self.act() in (0x0c00023e, 0x0c400201):
                    break
        ok = self.collect_nearby_coins(want_gain, rad=rad, max_f=180)
        print(f"  [gp_switch] {'OK' if ok else 'PARTIAL'} in {len(self.inps)-f0}f: c={c0}->{self.coins()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f})", flush=True)
        return ok

    def pound_post_clean(self, near_xy):
        """Run 5 tight circles around Wooden Post obj[31] (oWoodenPostTotalAngle) to pop 5 yellow coins!"""
        c0 = self.coins()
        f0 = len(self.inps)
        ps = self.find_objs(beh=0x7f9530, near=(near_xy[0], 0, near_xy[1]), rad=1600)
        if not ps:
            print(f"  [post] NONE near {near_xy}", flush=True)
            return False
        px, py, pz = ps[0][3], ps[0][4], ps[0][5]
        print(f"  [post] obj[{ps[0][0]}] at ({px:.0f},{py:.0f},{pz:.0f}) c={c0}", flush=True)
        self.walk_smart(px + 130, pz, tol=60.0, max_f=160, use_lj=False)
        # Orbit post at radius ~130u until 5 coins spawn!
        for f in range(260):
            if self.coins() >= c0 + 5 or self.find_objs(it=0x10, near=(px, py, pz), rad=700):
                break
            mx, my, mz = self.pos()
            rx, rz = mx - px, mz - pz
            r = max(1.0, math.hypot(rx, rz))
            # Tangent (counterclockwise) + gentle radial pull toward r=125
            tx = -rz / r + (125.0 - r) * (rx / r) * 0.015
            tz = rx / r + (125.0 - r) * (rz / r) * 0.015
            sx, sy = self.stick_toward(tx, tz, 127)
            self.step(0, sx, sy)
        ok = self.collect_nearby_coins(5, rad=1000, max_f=140)
        print(f"  [post] {'OK' if ok else 'PARTIAL'} in {len(self.inps)-f0}f: c={c0}->{self.coins()}", flush=True)
        return ok

    def ride_koopa_shell_up(self):
        """Find Green Koopa Troopa (beh=0x7f9250, bp=1), knock off shell, ride up Center Canyon to (523,-511,1074)!"""
        f0 = len(self.inps)
        ks = [o for o in self.find_objs(beh=0x7f9250) if o[7] == 1]
        if not ks:
            print("  [shell] NO Green Koopa found!", flush=True)
            return False
        kidx = ks[0][0]
        print(f"  [shell] Green Koopa obj[{kidx}] at ({ks[0][3]:.0f},{ks[0][4]:.0f},{ks[0][5]:.0f})", flush=True)
        # Chase & dive/jump onto Koopa until shell spawns or Mario is riding shell
        for f in range(320):
            if self.act() in (0x20810446, 0x0281089a, 0x0281089b, 0x2081089a, 0x2081089b):
                break
            shells = self.find_objs(beh=0x7f6ad0, near=self.pos(), rad=1800)
            if shells:
                so = shells[0]
                mx, my, mz = self.pos()
                dx, dz = so[3] - mx, so[5] - mz
                sx, sy = self.stick_toward(dx, dz, 127)
                btn = S.BTN_A if (self.act() in (0x00880456, 0x0100088a)) else 0
                self.step(btn, sx, sy)
                continue
            info = self.obj_info(kidx)
            if info is None or info[1] != 0x7f9250:
                self.step(0, 0, 0)
                continue
            mx, my, mz = self.pos()
            dx, dz = info[3] - mx, info[5] - mz
            dist = math.hypot(dx, dz)
            sx, sy = self.stick_toward(dx, dz, 127)
            btn = 0
            if dist < 170 and self.act() in (0x04000440, 0x0c400201):
                btn = S.BTN_B
            elif self.act() in (0x00880456, 0x0100088a):
                btn = S.BTN_A
            self.step(btn, sx, sy)

        if self.act() not in (0x20810446, 0x0281089a, 0x0281089b, 0x2081089a, 0x2081089b):
            print(f"  [shell] FAILED to mount shell in {len(self.inps)-f0}f! act={self.act():#x} pos={self.pos()}", flush=True)
            return False
        print(f"  [shell] MOUNTED in {len(self.inps)-f0}f! pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) c={self.coins()}", flush=True)
        # Run over naked Koopa Troopa obj[kidx] for +5c Blue Coin (if still alive nearby)!
        c_sh = self.coins()
        for _ in range(95):
            if self.coins() >= c_sh + 5:
                break
            bcs = self.find_objs(it=0x10, near=self.pos(), rad=1100)
            if bcs:
                bcs.sort(key=lambda o: math.hypot(o[3]-self.pos()[0], o[5]-self.pos()[2]))
                sx, sy = self.stick_toward(bcs[0][3]-self.pos()[0], bcs[0][5]-self.pos()[2], 127)
                self.step(0, sx, sy)
                continue
            info = self.obj_info(kidx)
            if info is None or info[1] != 0x7f9250:
                break
            sx, sy = self.stick_toward(info[3]-self.pos()[0], info[5]-self.pos()[2], 127)
            self.step(0, sx, sy)
        print(f"  [shell] post-naked-koopa c={c_sh}->{self.coins()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f})", flush=True)
        # Grab BOTH free yellow coins at (-250, 1150) & (-1200, 1150) on the shell!
        for cx, cz in [(-400, 2200), (-250, 1150), (-1200, 1150), (-600, 2200)]:
            for _ in range(65):
                mx, my, mz = self.pos()
                if math.hypot(cx - mx, cz - mz) < 120:
                    break
                sx, sy = self.stick_toward(cx - mx, cz - mz, 127)
                self.step(0, sx, sy)
        print(f"  [shell] post-canyon-2c c={self.coins()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f})", flush=True)

        # Approach (940,-480,1080) grounded, short-hop across 350u notch, then brake/curve NORTH into (450,-511,717)!
        shell_wps = [(200, 2800, 260), (1400, 2050, 240), (1550, 1550, 200), (940, 1090, 90), (500, 1050, 90), (430, 717, 60)]
        prev_a = False
        for wi, (wx, wz, wtol) in enumerate(shell_wps):
            for sf in range(110):
                if self.area() == 3:
                    break
                mx, my, mz = self.pos()
                dx, dz = wx - mx, wz - mz
                if math.hypot(dx, dz) < wtol:
                    break
                # Air-brake (hold EAST) once airborne past x=760 on wi>=4 so Mario drops straight onto x=360..550 (-511 ledge)!
                act = self.act()
                if wi >= 4 and act == 0x0281089a and mx < 980.0:
                    sx, sy = self.stick_toward(1.0, -0.25, 127)
                elif wi == 5 and mz > 950.0:
                    sx, sy = self.stick_toward(180.0 if mx < 470.0 else (460.0 - mx), -260.0, 127)
                else:
                    sx, sy = self.stick_toward(dx, dz, 127)
                want_hop = (wi <= 2 and mx > 100.0) or (wi == 4 and mx > 580.0)
                if want_hop and act == 0x20810446 and not prev_a:
                    btn = S.BTN_A
                    prev_a = True
                elif (wi <= 2) and act == 0x0281089a:
                    btn = S.BTN_A
                    prev_a = True
                else:
                    btn = 0
                    prev_a = False
                self.step(btn, sx, sy)
                # Dismount on flat -511 alcove floor so we never overshoot west!
                if wi == 5 and act == 0x20810446 and my >= -520.0 and 350.0 <= mx <= 560.0 and mz <= 1300.0:
                    self.step(S.BTN_Z, 0, 0)
                    break
            print(f"    shell wp[{wi}] ({wx},{wz}) -> A{self.area()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) act={self.act():#x}", flush=True)
            if self.area() == 3:
                break
        ok = (self.area() == 3) or (self.pos()[1] >= -535.0 and 280.0 <= self.pos()[0] <= 620.0 and self.pos()[2] <= 1360.0)
        print(f"  [shell] CLIMB {'OK' if ok else 'FAIL'} in {len(self.inps)-f0}f! A{self.area()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) act={self.act():#x}", flush=True)
        return ok

    def canyon_cross_east_to_west(self):
        """Closed-loop fast canyon cross: East Plateau (2980,-511,2825) -> LJ onto W slope -> Butt Slide (fv~105) -> Jump -> Double Jump -> West Plateau (-1850,-511,2780)!"""
        f0 = len(self.inps)
        ms = jc.JP["gMarioStates"]
        # Step 1: Approach from EAST (3120, 2960) running straight WEST along z=2955, then curve WNW at x<=2900 -> LJ at x<=2840 (exact (2781,-481,2904) -> lands West Plateau in 150f!)
        self.walk_smart(3120, 2960, tol=50.0, max_f=140, use_lj=False)
        did_lj = False
        for _ in range(50):
            mx, my, mz = self.pos()
            fv = jc.read_f32(self.b, ms + 0x54)
            tx, tz = (2880, 2955) if mx > 2900.0 else (2623, 2812)
            sx, sy = self.stick_toward(tx - mx, tz - mz, 127)
            if not did_lj and fv >= 17.0 and mx <= 2840.0 and self.act() == 0x04000440:
                self.step(S.BTN_Z, sx, sy)
                self.step(S.BTN_A, sx, sy)
                did_lj = True
                print(f"  [canyon] LJ @ pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) fv={fv:.1f} act={self.act():#x}", flush=True)
                break
            self.step(0, sx, sy)
        # Fly onto upper slope (2623,-343,2812), accelerate in butt slide (0x840452) to fv >= 104, Jump -> land on (920,-581,2925) -> Double Jump!
        jumped_slide = False
        did_dj = False
        prev_a = True
        for f in range(110):
            mx, my, mz = self.pos()
            act = self.act()
            fv = jc.read_f32(self.b, ms + 0x54)
            if f in (0, 5, 7, 10, 15, 20, 25, 30, 40, 50, 65):
                print(f"    canyon f={f:2d} pos=({mx:7.1f},{my:6.1f},{mz:7.1f}) fv={fv:5.1f} act={act:#010x}", flush=True)
            # Success check: landed on West Plateau!
            if mx < -1400.0 and my >= -530.0 and act in (0x04000472, 0x04000470, 0x04000440, 0x0c400201, 0x0c000232):
                print(f"  [canyon] LANDED West Plateau in {len(self.inps)-f0}f! pos=({mx:.0f},{my:.0f},{mz:.0f}) act={act:#x}", flush=True)
                return True
            if not jumped_slide:
                if act == 0x03000880:
                    jumped_slide = True
                elif act == 0x00840452:
                    # Closed-loop yaw lock to exact -17000 (WNW, just like ref k=462 yaw=-16926!) so jump flies straight along z=2970->2925!
                    yaw = jc.read_i16(self.b, ms + 0x2e)
                    # Note: in SM64 yaw=-16384 is -X (West), -24576 is NW (-X,-Z), -8192 is SW (-X,+Z).
                    # To decrease yaw (turn more NW/-Z), aim stick NORTH (0, -1000); to increase yaw (turn SW/+Z), aim stick SOUTH (0, +1000)!
                    if yaw > -17000:
                        sx, sy = self.stick_toward(-200.0, -1000.0, 127)
                    else:
                        sx, sy = self.stick_toward(-200.0, 1000.0, 127)
                    if fv >= 104.0 and not prev_a:
                        print(f"  [canyon] SLIDE JUMP @ pos=({mx:.1f},{my:.1f},{mz:.1f}) fv={fv:.1f} yaw={yaw}", flush=True)
                        self.step(S.BTN_A, sx, sy)
                        prev_a = True
                        continue
                    self.step(0, sx, sy)
                    prev_a = False
                    continue
                else:
                    # Hold A for 6f just like ref k=443..448 so Mario lands dead center on (2623,-343,2812)!
                    sx, sy = self.stick_toward(2623 - mx, 2812 - mz, 127)
                    btn = S.BTN_A if (act == 0x03000888 and f < 6) else 0
                    self.step(btn, sx, sy)
                    prev_a = bool(btn)
                    continue
            # Airborne after slide jump: aim for center ridge (920, 2925) then West Plateau (-2000, 2780)!
            tx, tz = (920, 2925) if (not did_dj and mx > 900.0) else (-2000, 2780)
            sx, sy = self.stick_toward(tx - mx, tz - mz, 127)
            if act == 0x04000470 and not did_dj:
                self.step(S.BTN_A, sx, sy)
                did_dj = True
                prev_a = True
            elif act == 0x03000880:
                vy = jc.read_f32(self.b, ms + 0x4c)
                btn = S.BTN_A if (vy > 42.0 and prev_a) else 0
                self.step(btn, sx, sy)
                prev_a = bool(btn)
            elif act == 0x03000881:
                self.step(S.BTN_A, sx, sy)
                prev_a = True
            else:
                self.step(0, sx, sy)
                prev_a = False
        print(f"  [canyon] FAIL in {len(self.inps)-f0}f! pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) act={self.act():#x} fv={jc.read_f32(self.b, ms+0x54):.1f}", flush=True)
        return False

    def collect_coin_line(self, near_xy, want_gain=5, max_f=140):
        c0 = self.coins()
        self.walk_smart(near_xy[0], near_xy[1], tol=280.0, max_f=180, use_lj=False)
        self.collect_nearby_coins(want_gain, rad=1000, max_f=max_f)
        print(f"  [coin_line] near {near_xy}: c={c0}->{self.coins()}", flush=True)


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(SEED_39F5)
    # Record exact PRE-step reference cam_yaw + pos for i=591..1106 (aligned to A3 act=0x800380!)
    g_ref = gen.create_game()
    ref_cams = []
    ref_poss = []
    b_ref = ctypes.addressof(g_ref.memory.data_ptr(g_ref.store).contents)
    m_ref = jc.JP["gMarioStates"]
    for i, (rb, rsx, rsy) in enumerate(inps_39f5[:ENTRY_FRAME + 1106]):
        if i >= ENTRY_FRAME + 591:
            ref_cams.append(jc.read_i16(b_ref, jc.read_u32(b_ref, jc.JP["gCamera"]) + 0x02))
            ref_poss.append((jc.read_f32(b_ref, m_ref+0x3c), jc.read_f32(b_ref, m_ref+0x40), jc.read_f32(b_ref, m_ref+0x44)))
        g_ref.step_game(GamePad(rb, rsx, rsy))
    l13a3_to_west_slice = inps_39f5[ENTRY_FRAME + 591 : ENTRY_FRAME + 1106]

    g = gen.create_game()
    init_inps = inps_39f5[:ENTRY_FRAME + 90]
    entry_f = ENTRY_FRAME
    for btn, sx, sy in init_inps:
        g.step_game(GamePad(btn, sx, sy))
    run = CleanV077(gen, g, init_inps)
    print(f"Start @ r=90 ({len(run.inps)}, entry_f={entry_f}): L{run.level()}A{run.area()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f}) c={run.coins()} st={run.stars()}", flush=True)
    for _ in range(18):
        run.step(0, 0, 0)
        if run.act() in (0x0c400201, 0x04000440): break

    # === STAGE 1: Spawn Beach — 3 Huge Goombas (+15c) + Wooden Post obj[31] (+5c) -> 20c ===
    gs = run.find_objs(beh=0x7f9420, near=(-6500, 0, 6500), rad=2200)
    print(f"[STAGE 1] Spawn Goombas: {[(o[0], round(o[3]), round(o[5])) for o in gs]}", flush=True)
    for o in gs:
        run.gp_huge_goomba((o[3], o[5]), rad=2200)
    if run.coins() < 15:
        run.collect_nearby_coins(15 - run.coins(), rad=1800, max_f=140)
    run.pound_post_clean((-5822, 5822))
    print(f"[STAGE 1 DONE] r={len(run.inps)-entry_f} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # === STAGE 2 & 3: Spawn Tunnel (z=6450, tol=60) -> fast LJ to Green Koopa obj[38] -> Shell Climb! ===
    for wx, wz in [(-5400, 6450), (-4500, 6450)]:
        run.walk_smart(wx, wz, tol=60, max_f=220, use_lj=False)
    for wx, wz in [(-3600, 5800), (-2000, 5200), (-1000, 4200), (-800, 3200)]:
        run.walk_smart(wx, wz, tol=220, max_f=220, use_lj=False)
    print(f"[STAGE 2 DONE] r={len(run.inps)-entry_f} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    ok_shell = run.ride_koopa_shell_up()
    if not ok_shell:
        print("ABORT: shell climb failed!", flush=True)
        return
    # Finish entering L13A3 door (410, -512, 717) with exact fire_at=22 C_DOWN edge -> cam_a3=-32768 bit-exact!
    for _ in range(80):
        if run.act() == 0x00001300:
            break
        mx, my, mz = run.pos()
        sx, sy = run.stick_toward(410 - mx, 717 - mz, 127)
        run.step(0, sx, sy)
    for t in range(23):
        inp = inps_39f5[ENTRY_FRAME + 590] if t == 22 else (0, 0, 0)
        run.step(*inp)
    print(f"[STAGE 3 DONE] r={len(run.inps)-ENTRY_FRAME} L{run.level()}A{run.area()} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f}) act={run.act():#x}", flush=True)
    if run.area() != 3:
        print("ABORT: did not enter L13A3!", flush=True)
        return

    # === STAGE 4A: Replay bit-exact 420f L13A3 (+24c) + CaveExit (+4..5c) -> flat East Plateau (2982,-511,2824)! ===
    c_in = run.coins()
    for k, (btn, sx, sy) in enumerate(l13a3_to_west_slice[:421]):
        run.step(btn, sx, sy)
        if k in (290, 410, 420):
            d = math.dist(run.pos(), ref_poss[min(k+1, len(ref_poss)-1)])
            print(f"    s4a k={k:3d} A{run.area()} d={d:5.1f} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    # Grab East Plateau Huge Goomba (3487,-511,3068) (+5c -> 62c!) then closed-loop Canyon Cross to West Plateau!
    for _ in range(10):
        run.step(0, 0, 0)
        if run.act() in (0x0c400201, 0x0c00023e): break
    run.gp_huge_goomba((3487, 3068), rad=1800)
    print(f"[STAGE 4A DONE] r={len(run.inps)-ENTRY_FRAME} c={c_in}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    ok_canyon = run.canyon_cross_east_to_west()
    print(f"[STAGE 4B DONE] ok={ok_canyon} r={len(run.inps)-ENTRY_FRAME} L{run.level()}A{run.area()} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f}) dlg={run.dialog()}", flush=True)
    if not ok_canyon:
        print("ABORT: canyon cross failed!", flush=True)
        return

    # === STAGE 5: West Plateau obj[35] & obj[16] (+10c -> 72c) + West Ridge 5c (+5c -> 77c) + obj[19] (+5c -> 82c) ===
    print(f"At West Plateau: r={len(run.inps)-entry_f} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    run.walk_smart(-3200, 2150, tol=240, max_f=220, use_lj=True)
    run.gp_huge_goomba((-3180, 2080), rad=1800)
    run.walk_smart(-3500, 3000, tol=260, max_f=180, use_lj=False)
    run.gp_huge_goomba((-3622, 3100), rad=1800)
    # Grab ALL 5 West Ridge yellow coins (-4911,-395,-1433) (+5c -> 77c) and climb to flat stone ledge (-3200,512,-3200)
    for wx, wz, flj in [(-4850, 1400, True), (-4911, -900, False), (-4911, -1433, False), (-4911, -1850, False), (-4800, -3200, True), (-4000, -3200, True), (-3200, -3120, False)]:
        run.walk_smart(wx, wz, tol=90 if wz in (-900, -1433, -1850) else 140, max_f=220, use_lj=flj)
    print(f"  [obj19_ledge] r={len(run.inps)-entry_f} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    # Single Backflip SOUTH (0, +1) from y=512 onto y=862 (-3200, -2800), then GP obj[19] (-3177, 932, -2366) (+5c -> 82c)!
    run.backflip_dir(0, 1, 820, lambda p: p[1] >= 820 and p[2] >= -2900)
    run.walk_smart(-3180, -2450, tol=200, max_f=160, use_lj=False)
    run.gp_huge_goomba((-3177, -2366), rad=1600)
    # Drop cleanly back down WEST (walk off cliff, then fast LJs south!) to West Plateau SOUTH of tree/sign (-3200,2850) -> (-2200,2600) for DIALOG 9!
    for wx, wz, flj in [(-4600, -2400, False), (-4850, -1000, False), (-4850, 1200, True), (-3600, 2850, False), (-2600, 2750, False)]:
        run.walk_smart(wx, wz, tol=220, max_f=220, use_lj=flj)
    print(f"[STAGE 5 DONE] r={len(run.inps)-entry_f} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # === STAGE 6: Talk to Koopa (DIALOG 9) at (-1900, -511, 2400) -> RACE STRAIGHT DOWNHILL! ===
    run.walk_smart(-2200, 2550, tol=160, max_f=220, use_lj=False)
    ok_d9 = run.talk_koopa_and_mash(target_dialog=9, max_walk=180)
    r_d9 = len(run.inps) - entry_f
    print(f"[DIALOG 9] ok={ok_d9} r={r_d9} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # Race downhill! Fast LJs on straight flat stretches; walk cleanly across North Bridge 5c (-66,-1637,-4944)!
    # DASH STRAIGHT TO THE FLAG (7400,-6300) FIRST to lock in flag_won=True (+170f ahead of Koopa!) — Mario stays 100% free!
    race_wps = [
        (-3600, 2100, True), (-4850, 1200, True), (-4911, -1400, True),
        (-4950, -3400, True), (-4950, -4750, False), (-3200, -4750, True), (-1400, -4850, True),
        (-500, -4944, False), (450, -4944, False), (1600, -4850, False), (2300, -5250, False),
        (2850, -5450, False), (4200, -5450, True), (5200, -5450, False),
        (6000, -5600, False), (7050, -5950, False), (7250, -6150, False),
    ]
    for wx, wz, flj in race_wps:
        run.walk_smart(wx, wz, tol=110 if (not flj and wx >= 1500) else (150 if not flj else 220), max_f=200, use_lj=flj)
    ks_dbg = [o for o in run.find_objs(beh=0x7f9250) if o[7] == 3]
    print(f"[TOUCHED FLAG] r={len(run.inps)-entry_f} (+{len(run.inps)-entry_f-r_d9}f) lv={run.level()} c={run.coins()} flag_won={run.flag_won()} koopa={[(o[6],round(o[3]),round(o[5])) for o in ks_dbg]} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f}) act={run.act():#x}", flush=True)

    # === STAGE 7: Race already WON! Optimal order: obj[8] Wind Bridge (+5c -> 91c) -> obj[7] south (+5c -> 96c) -> obj[6] north (+5c -> 101c RIGHT NEXT TO FLAG!) ===
    # Route south of warp pipe (6656,-5632) via (7100,-5150) -> (6000,-5000)!
    for wx, wz in [(7100, -5150), (6000, -5000), (5600, -4600), (5600, -3800), (5620, -2944)]:
        run.walk_smart(wx, wz, tol=90 if wx <= 6000 else 160, max_f=160, use_lj=False)
    run.collect_nearby_coins(min(5, 91 - run.coins()), rad=700, max_f=90)
    for wx, wz in [(5600, -3800), (5600, -4650), (6000, -5000), (7100, -5000), (7250, -4100)]:
        run.walk_smart(wx, wz, tol=110 if wx <= 6000 else 180, max_f=160, use_lj=False)
    print(f"  [post-obj8] r={len(run.inps)-entry_f} lv={run.level()} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    run.gp_huge_goomba((7177, -3522), rad=1800)
    if run.coins() < 100:
        run.walk_smart(7200, -4500, tol=160, max_f=140, use_lj=False)
        run.gp_huge_goomba((7069, -4758), rad=1800)
    print(f"[PRE-100c] r={len(run.inps)-entry_f} (+{len(run.inps)-entry_f-r_d9}f) lv={run.level()} c={run.coins()} st={run.stars()} flag_won={run.flag_won()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # === STAGE 8: GRAB 100c STAR FIRST RIGHT NEXT TO FLAG (st=79->80, thi_mask=0x03->0x43) ===
    if run.coins() >= 100:
        run.grab_star_obj(is_100c=True, max_f=420)
    print(f"[POST-100c] r={len(run.inps)-entry_f} (+{len(run.inps)-entry_f-r_d9}f) st={run.stars()} c={run.coins()} flag_won={run.flag_won()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # === STAGE 9: Short walk north to Koopa at Flag (7400,-1535,-6300) -> DIALOG 31 -> S3 SECOND -> L6A2 EXIT! ===
    for wx, wz, flj in [(7200, -5600, True), (7400, -6300, False)]:
        run.walk_smart(wx, wz, tol=160, max_f=160, use_lj=flj)
    for wf in range(900):
        ks = [o for o in run.find_objs(beh=0x7f9250) if o[7] == 3]
        if ks and ks[0][6] == 6:
            print(f"  [koopa_wait] Koopa arrived (ka=6) after {wf}f at ({ks[0][3]:.0f},{ks[0][5]:.0f})!", flush=True)
            break
        run.step(0, 0, 0)
    if run.level() == 13 and run.stars() == 80:
        run.talk_koopa_and_mash(target_dialog=31, max_walk=260)
        run.grab_star_obj(is_100c=False, max_f=450)
        for _ in range(220):
            if run.level() == 6: break
            run.step(0, 0, 0)
        thi_mask = jc.read_i8(run.b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff
        print(f"=== FINAL: len={len(run.inps)} dur={len(run.inps)-entry_f}f lv={run.level()}A{run.area()} st={run.stars()} thi_mask={thi_mask:#04x} act={run.act():#x} rng={jc.read_u16(run.b, jc.JP['gRandomSeed16']):#06x} ===", flush=True)
        if run.level() == 6 and run.stars() == 81 and thi_mask == 0x47:
            prev_len = len(S.load_m64(OUT_M64)[1]) if OUT_M64.exists() else 9999999
            if len(run.inps) < prev_len:
                S.save_m64(OUT_M64, hdr, run.inps)
                print(f"SAVED NEW FASTER VERIFIED {OUT_M64} (len={len(run.inps)}, saved -{prev_len-len(run.inps)}f)!!", flush=True)
            else:
                print(f"Kept existing faster {OUT_M64} (prev={prev_len} vs new={len(run.inps)})", flush=True)


if __name__ == "__main__":
    main()
