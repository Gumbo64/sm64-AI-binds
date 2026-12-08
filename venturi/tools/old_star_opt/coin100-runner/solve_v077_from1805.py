#!/usr/bin/env python3
"""Closed-loop Frame-0 solver for V077 THI:100c+S3 starting from verified v077_seed_r1805.m64.

Route from v077_seed_r1805.m64 (c=63, st=79, ep_fc=1 Koopa race ALREADY WON!):
  1. 3-step North Bridge climb -> West Plateau (-4211, -511, 2173)
  2. GP obj[39] (+5c -> 68c, heals HP to 8/8!)
  3. Drop to Spawn Beach (-6000, -2969, 6400) -> GP 2 Spawn Huge Goombas (+10c -> 78c)
  4. South Beach -> obj[41] Wooden Post (-520, -2559, 6660) (+5c -> 83c)
  5. SE Beach -> obj[62] (+5c -> 88c) + obj[59] Fly Guy (+2c -> 90c)
  6. Climb SE slope -> obj[50] (4912, -1535, 3902) (+5c -> 95c) -> obj[29] (3044, -511, 3167) (+5c -> 100c!)
  7. Grab 100c STAR FIRST (st=79->80, thi_mask=0x03->0x43) + mash DIALOG 13
  8. Walk north along East Ridge (x=5200, y=+62) -> drop straight onto Flag Peninsula -> Koopa (ka=6)!
  9. DIALOG 31 -> Grab S3 STAR SECOND (st=80->81, thi_mask=0x43->0x47) -> clean L6A2 exit!
"""
import ctypes, json, math, pathlib, struct, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S

SEED_1805 = ROOT / "runs/old_star_opt/coin100-runner/v077_seed_r1805.m64"
OUT_M64 = ROOT / "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_opt.m64"


class V077Runner(S.Runner):
    def walk_smart(self, tx, tz, tol=120.0, max_f=350, use_lj=True):
        """Walk / long-jump / surface-swim smoothly toward (tx, tz)."""
        lj_cd = 0
        stuck = 0
        last_d = 1e9
        for f in range(max_f):
            mx, my, mz = self.pos()
            dx, dz = tx - mx, tz - mz
            dist = math.hypot(dx, dz)
            if dist <= tol:
                return True
            if dist > last_d - 2.5:
                stuck += 1
            else:
                stuck = 0
            last_d = min(last_d, dist) if stuck == 0 else dist

            act = self.act()
            fv = self.fvel()
            sx, sy = self.stick_toward(dx, dz, 127 if dist > 110 else 75)
            btn = 0
            # Swimming actions (0x300022xx / 0x300024xx): STAY AT SURFACE (y=-3151) & water-jump onto shore!
            if (act & 0x00002000) != 0:
                if my < -3170.0:
                    # Float straight UP to surface (neutral stick + tap A)!
                    self.step(S.BTN_A if (f % 4 == 0) else 0, 0, 0)
                else:
                    # At surface! Swim toward target; if stuck against beach ledge, press A to water-jump out!
                    # Note: in SM64 water, stick toward target while NOT holding down pitches Mario slightly down,
                    # so tap A every 8f; if stuck >= 6, hold stick toward target + press A to water-jump!
                    btn = S.BTN_A if (f % 6 == 0 or stuck >= 6) else 0
                    self.step(btn, sx, sy)
                continue
            # Ledge grab climb
            if act == 0x00000380:
                self.step(S.BTN_A, sx, sy)
                continue
            # Dive slide recovery
            if act in (0x00880456, 0x0100088a):
                btn = S.BTN_A
            elif stuck >= 12 and act in (0x04000440, 0x0c400201, 0x0000054c, 0x0000054d, 0x0000054e, 0x0000054f):
                btn = S.BTN_A
                stuck = 0
            elif use_lj and dist > 450 and fv > 24.0 and act == 0x04000440 and lj_cd == 0:
                ty = S.s16(int(round(math.atan2(dx, dz) * 32768.0 / math.pi)))
                if abs(S.ang_diff(self.yaw(), ty)) < 2500:
                    self.step(S.BTN_Z, sx, sy)
                    self.step(S.BTN_Z | S.BTN_A, sx, sy)
                    lj_cd = 20
                    continue
            if lj_cd > 0: lj_cd -= 1
            self.step(btn, sx, sy)
        return False

    def backflip_dir(self, dir_x, dir_z, target_y, check_fn):
        """Face opposite to (dir_x, dir_z), crouch, backflip in (dir_x, dir_z) with auto wall-kick + ledge climb."""
        for attempt in range(4):
            if check_fn(self.pos()):
                return True
            for _ in range(10):
                sx, sy = self.stick_toward(-dir_x, -dir_z, 80)
                self.step(0, sx, sy)
            for _ in range(18):
                if self.act() == 0x0c400201: break
                self.step(0, 0, 0)
            for _ in range(4): self.step(S.BTN_Z, 0, 0)
            for k in range(55):
                mx, my, mz = self.pos(); act = self.act()
                if act in (0x00000886, 0x00000380):
                    sx, sy = self.stick_toward(dir_x, dir_z, 127)
                    self.step(S.BTN_A, sx, sy)
                    continue
                sx, sy = self.stick_toward(dir_x, dir_z, 100 if k < 14 else 127)
                btn = (S.BTN_Z | S.BTN_A) if k < 6 else (S.BTN_A if k < 14 else 0)
                self.step(btn, sx, sy)
                if check_fn(self.pos()) and act in (0x04000440, 0x0c400201, 0x04000471, 0x0c000230):
                    return True
            for _ in range(15):
                if self.act() in (0x0c400201, 0x04000440): break
                self.step(0, 0, 0)
        return check_fn(self.pos())

    def collect_nearby_coins(self, want_gain, rad=1400, max_f=160):
        c0 = self.coins()
        stuck = 0
        last_d = 1e9
        for f in range(max_f):
            if self.coins() >= c0 + want_gain or self.coins() >= 100:
                return True
            mx, my, mz = self.pos()
            cs = self.find_objs(it=0x10, near=(mx, my, mz), rad=rad)
            if not cs:
                self.step(0, 0, 0)
                continue
            cs.sort(key=lambda o: math.hypot(o[3] - mx, o[5] - mz))
            co = cs[0]
            dx, dz = co[3] - mx, co[5] - mz
            dist = math.hypot(dx, dz)
            if dist > last_d - 2.0: stuck += 1
            else: stuck = 0
            last_d = dist
            sx, sy = self.stick_toward(dx, dz, 127)
            btn = 0
            act = self.act()
            if (act & 0x00002000) != 0:
                if my < -3170.0:
                    self.step(S.BTN_A if (f % 4 == 0) else 0, 0, 0)
                else:
                    self.step(S.BTN_A if (f % 6 == 0) else 0, sx, sy)
                continue
            elif act in (0x00000380, 0x00880456, 0x0100088a):
                btn = S.BTN_A
            elif (co[4] > my + 65 and dist < 150) or stuck >= 12:
                if act in (0x04000440, 0x0c400201, 0x0000054c, 0x0000054d, 0x0000054e, 0x0000054f):
                    btn = S.BTN_A
                    stuck = 0
            self.step(btn, sx, sy)
        return self.coins() >= c0 + want_gain or self.coins() >= 100

    def gp_huge_goomba(self, near_xy, rad=2200):
        c0 = self.coins()
        f0 = len(self.inps)
        gs = self.find_objs(beh=0x7f9420, near=(near_xy[0], 0, near_xy[1]), rad=rad)
        if not gs:
            print(f"  [gp_goomba] NONE near {near_xy}", flush=True)
            return False
        gs.sort(key=lambda o: math.hypot(o[3] - near_xy[0], o[5] - near_xy[1]))
        gidx = gs[0][0]
        print(f"  [gp_goomba] obj[{gidx}] at ({gs[0][3]:.0f},{gs[0][4]:.0f},{gs[0][5]:.0f}), c={c0}", flush=True)
        for attempt in range(4):
            info = self.obj_info(gidx)
            if info is None or info[1] != 0x7f9420:
                break
            for f in range(140):
                info = self.obj_info(gidx)
                if info is None or info[1] != 0x7f9420:
                    break
                mx, my, mz = self.pos()
                ox, oy, oz = info[3], info[4], info[5]
                dx, dz = ox - mx, oz - mz
                dist = math.hypot(dx, dz)
                act = self.act()
                if dist < 290 and abs(oy - my) < 100 and act in (0x04000440, 0x0c400201, 0x04000445, 0x00000443, 0x0c000230, 0x0c00023e):
                    self.step(S.BTN_A, 0, 0)
                    self.step(S.BTN_A, 0, 0)
                    self.step(S.BTN_Z, 0, 0)
                    for _ in range(28):
                        self.step(0, 0, 0)
                        if self.act() in (0x0c00023e, 0x0c400201):
                            break
                    if self.coins() >= c0 + 5 or self.coins() >= 100 or self.find_objs(it=0x10, near=self.pos(), rad=900):
                        break
                    info2 = self.obj_info(gidx)
                    if info2 is None or info2[1] != 0x7f9420:
                        break
                    break
                sx, sy = self.stick_toward(dx, dz, 127)
                btn = S.BTN_A if (act in (0x00880456, 0x0100088a, 0x00000380) or ((act & 0x2000) != 0 and f % 6 == 0)) else 0
                self.step(btn, sx, sy)
            if self.coins() >= c0 + 5 or self.coins() >= 100 or self.find_objs(it=0x10, near=self.pos(), rad=900):
                break
        ok = self.collect_nearby_coins(5, rad=1200, max_f=120)
        print(f"  [gp_goomba] {'OK' if ok else 'FAIL'} in {len(self.inps)-f0}f: c={c0}->{self.coins()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f})", flush=True)
        return ok

    def pound_wooden_post(self, near_xy):
        c0 = self.coins()
        f0 = len(self.inps)
        ps = self.find_objs(beh=0x7f9530, near=(near_xy[0], 0, near_xy[1]), rad=1600)
        if not ps:
            print(f"  [post] NONE near {near_xy}", flush=True)
            return False
        pobj = ps[0]
        px, py, pz = pobj[3], pobj[4], pobj[5]
        print(f"  [post] obj[{pobj[0]}] at ({px:.0f},{py:.0f},{pz:.0f}), c={c0}", flush=True)
        self.walk_smart(px, pz, tol=160.0, max_f=220, use_lj=False)
        for pound_i in range(5):
            if self.find_objs(it=0x10, near=(px, py, pz), rad=900) or self.coins() >= c0 + 5:
                break
            for jf in range(18):
                mx, my, mz = self.pos()
                dx, dz = px - mx, pz - mz
                d2 = math.hypot(dx, dz)
                sx, sy = self.stick_toward(dx, dz, 110 if d2 > 40 else 25)
                if jf >= 6 and d2 < 85 and my > py + 80:
                    self.step(S.BTN_Z, 0, 0)
                    break
                self.step(S.BTN_A if jf < 12 else 0, sx, sy)
            else:
                self.step(S.BTN_Z, 0, 0)
            for _ in range(30):
                self.step(0, 0, 0)
                if self.act() in (0x0c00023e, 0x0c400201):
                    break
        ok = self.collect_nearby_coins(5, rad=1000, max_f=160)
        print(f"  [post] {'OK' if ok else 'FAIL'} in {len(self.inps)-f0}f: c={c0}->{self.coins()} pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f})", flush=True)
        return ok

    def stomp_flyguy(self, near_xy):
        c0 = self.coins()
        f0 = len(self.inps)
        fs = self.find_objs(beh=0x7f93d0, near=(near_xy[0], 0, near_xy[1]), rad=1800)
        if not fs:
            print(f"  [flyguy] NONE near {near_xy}", flush=True)
            return False
        fidx = fs[0][0]
        print(f"  [flyguy] obj[{fidx}] at ({fs[0][3]:.0f},{fs[0][4]:.0f},{fs[0][5]:.0f}), c={c0}", flush=True)
        for attempt in range(4):
            info = self.obj_info(fidx)
            if info is None or info[1] != 0x7f93d0:
                break
            for _ in range(120):
                info = self.obj_info(fidx)
                if info is None or info[1] != 0x7f93d0:
                    break
                mx, my, mz = self.pos()
                ox, oy, oz = info[3], info[4], info[5]
                dx, dz = ox - mx, oz - mz
                dist = math.hypot(dx, dz)
                act = self.act()
                if dist < 240 and act in (0x04000440, 0x0c400201, 0x04000445, 0x00000443):
                    for jf in range(18):
                        info2 = self.obj_info(fidx)
                        if info2 is None or info2[1] != 0x7f93d0: break
                        mx2, my2, mz2 = self.pos()
                        sx, sy = self.stick_toward(info2[3] - mx2, info2[5] - mz2, 127)
                        btn = S.BTN_A if jf < 14 else 0
                        if jf == 11 and abs(info2[4] - my2) < 120:
                            btn = S.BTN_B
                        self.step(btn, sx, sy)
                    for _ in range(25):
                        if self.act() in (0x0c400201, 0x04000440): break
                        self.step(0, 0, 0)
                    break
                sx, sy = self.stick_toward(dx, dz, 127)
                self.step(0, sx, sy)
        ok = self.collect_nearby_coins(2, rad=1000, max_f=120)
        print(f"  [flyguy] {'OK' if ok else 'FAIL'} in {len(self.inps)-f0}f: c={c0}->{self.coins()}", flush=True)
        return ok

    def grab_star_obj(self, is_100c=True, max_f=420):
        st0 = self.stars()
        f0 = len(self.inps)
        for f in range(max_f):
            if is_100c and self.stars() > st0 and self.dialog() < 0 and self.act() == 0x0c400201:
                print(f"  [star_100c] GRABBED + DIALOG DONE in {len(self.inps)-f0}f! st={st0}->{self.stars()}", flush=True)
                return True
            if (not is_100c) and self.stars() > st0:
                print(f"  [star_s3] GRABBED in {len(self.inps)-f0}f! st={st0}->{self.stars()}", flush=True)
                return True
            if self.dialog() >= 0 or self.act() in (0x00001904, 0x00001909, 0x20001306):
                self.step(S.BTN_A if (f % 2 == 0) else 0, 0, 0)
                continue
            if jc.read_i32(self.b, jc.JP["gTimeStopState"]) != 0:
                self.step(0, 0, 0)
                continue
            stars = self.find_objs(beh=jc.JP_STAR_BEHAVIORS)
            if not stars:
                self.step(0, 0, 0)
                continue
            mx, my, mz = self.pos()
            stars.sort(key=lambda o: math.hypot(o[3] - mx, o[5] - mz))
            so = stars[0]
            dx, dz = so[3] - mx, so[5] - mz
            dist = math.hypot(dx, dz)
            sx, sy = self.stick_toward(dx, dz, 127 if dist > 90 else 55)
            btn = 0
            act = self.act()
            if (act & 0x2000) != 0:
                btn = S.BTN_A if (f % 6 == 0) else 0
            elif dist < 170 and so[4] > my + 50 and act in (0x04000440, 0x0c400201, 0x04000445):
                for jf in range(14):
                    if self.stars() > st0: break
                    mx2, my2, mz2 = self.pos()
                    sx2, sy2 = self.stick_toward(so[3] - mx2, so[5] - mz2, 90 if math.hypot(so[3]-mx2, so[5]-mz2) > 40 else 20)
                    self.step(S.BTN_A if jf < 12 else 0, sx2, sy2)
                continue
            self.step(btn, sx, sy)
        print(f"  [star] WARN in {len(self.inps)-f0}f: st={st0}->{self.stars()} act={self.act():#x} dlg={self.dialog()}", flush=True)
        return self.stars() > st0


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_1805 = S.load_m64(SEED_1805)
    g = gen.create_game()
    for btn, sx, sy in inps_1805:
        g.step_game(GamePad(btn, sx, sy))
    run = V077Runner(gen, g, inps_1805)
    print(f"Start @ 1805 ({len(run.inps)}): pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()} st={run.stars()} flag_won={run.flag_won()}", flush=True)

    for _ in range(20):
        run.step(0, 0, 0)
        if run.act() in (0x0c400201, 0x04000440): break

    # === STAGE 0: GP obj[113] right on East Flag Peninsula (+5c -> 68c)! ===
    for wx, wz in [(7100, -5300), (7350, -4100), (7450, -3650)]:
        run.walk_smart(wx, wz, tol=220, max_f=220, use_lj=False)
    print(f"At obj[113]: pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)
    run.gp_huge_goomba((7492, -3477), rad=1500)
    for wx, wz in [(7450, -4500), (7450, -5600), (6900, -5950)]:
        run.walk_smart(wx, wz, tol=220, max_f=220, use_lj=False)
    print(f"[STAGE 0 DONE] lv={run.level()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)

    # === STAGE 1: 3-step North Bridge climb -> West Plateau (-4211, -511, 2173) ===
    for wx, wz in [(6121, -5836), (4255, -5422), (2652, -5452), (1600, -4850), (1120, -4750)]:
        run.walk_smart(wx, wz, tol=140, max_f=220, use_lj=False)
    print(f"  pre-step1 lv={run.level()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f})", flush=True)
    assert run.backflip_dir(-1, 0, -1660, lambda p: p[1] >= -1660 and p[0] <= 950), "Step 1 failed"
    run.walk_smart(-860, -4700, tol=120, max_f=220, use_lj=False)
    assert run.backflip_dir(-1, 0, -1390, lambda p: p[1] >= -1390 and p[0] <= -1080), "Step 2 failed"
    for wx, wz in [(-1800, -4600), (-2600, -4600), (-3260, -4600)]:
        run.walk_smart(wx, wz, tol=100, max_f=220, use_lj=False)
    assert run.backflip_dir(-1, 0, -430, lambda p: p[1] >= -430 and p[0] <= -3420), "Step 3 failed"
    for wx, wz in [(-4200, -4750), (-5000, -4750), (-5050, -3500), (-4900, -2100), (-4960, -400), (-5020, 930), (-4055, 2415)]:
        run.walk_smart(wx, wz, tol=300, max_f=220, use_lj=False)
    print(f"[STAGE 1 DONE] f={len(run.inps)} lv={run.level()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)

    # === STAGE 2: GP obj[39] (+5c -> 73c, heals HP to 8/8!) ===
    run.walk_smart(-3700, 2100, tol=250, max_f=150, use_lj=False)
    run.gp_huge_goomba((-3700, 1900))

    # === STAGE 3: Drop SW -> enter Spawn Tunnel (z=6450) -> GP 2 Spawn Huge Goombas (+10c -> 83c)! ===
    for wx, wz in [(-4400, 4200), (-4500, 5600), (-4500, 6450)]:
        run.walk_smart(wx, wz, tol=120, max_f=250, use_lj=False)
    for wx, wz in [(-4500, 6450), (-5450, 6450), (-6000, 6450)]:
        run.walk_smart(wx, wz, tol=60, max_f=220, use_lj=False)
    gs_spawn = run.find_objs(beh=0x7f9420, near=(-6200, 0, 6400), rad=2600)
    print(f"At Spawn Beach: pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()} spawn_goombas={[(g0[0], round(g0[3]), round(g0[5])) for g0 in gs_spawn]}", flush=True)
    for g0 in gs_spawn[:2]:
        run.gp_huge_goomba((g0[3], g0[5]), rad=2400)

    # === STAGE 4: Exit EAST through Spawn Tunnel (z=6450, tol=60!) -> DRY South Slope -> obj[40] Fly Guy (+2c -> 85c) -> SE Beach obj[62] (+5c -> 90c)! ===
    for wx, wz in [(-5400, 6450), (-4500, 6450)]:
        run.walk_smart(wx, wz, tol=60, max_f=240, use_lj=False)
    for wx, wz in [(-3700, 5800), (-2200, 5200), (-1200, 4400), (-350, 4000)]:
        run.walk_smart(wx, wz, tol=220, max_f=260, use_lj=False)
    print(f"At obj[40] FlyGuy: pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)
    run.stomp_flyguy((-300, 3940))

    # Dry-land traverse at z=4650..4900 (all y=-2360..-2750, well above water -3151!)
    for wx, wz in [(1200, 4300), (2000, 4650), (2700, 4900), (4200, 4900), (5500, 4900), (6100, 4800), (6450, 4450)]:
        run.walk_smart(wx, wz, tol=220, max_f=260, use_lj=False)
    print(f"At SE Beach: pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)
    run.gp_huge_goomba((6517, 4327))
    if run.coins() < 90:
        run.walk_smart(6450, 5050, tol=220, max_f=180, use_lj=False)
        run.stomp_flyguy((6493, 5189))

    # === STAGE 5: Climb DRY SE Ramp (x=5500, z=4900->4150) -> obj[50] (4912,-1535,3902) (+5c -> 95c) ===
    for wx, wz in [(6100, 4900), (5450, 4900), (5450, 4400), (5350, 4050), (4950, 3950)]:
        run.walk_smart(wx, wz, tol=220, max_f=240, use_lj=False)
    print(f"At obj[50]: pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)
    run.gp_huge_goomba((4912, 3902))

    # === STAGE 6: Walk west to smooth ramp at x=2350 -> East Plateau obj[29] (3044,-511,3167) (+5c -> 100c!) ===
    for wx, wz in [(3600, 3950), (2400, 3950), (2350, 3450), (2350, 3000), (2750, 3000), (3000, 3100)]:
        run.walk_smart(wx, wz, tol=200, max_f=240, use_lj=False)
    print(f"At East Plateau obj[29]: pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()}", flush=True)
    run.gp_huge_goomba((3044, 3167))

    # === STAGE 7: GRAB 100c STAR FIRST (st=79->80) ===
    print(f"[PRE-100c] f={len(run.inps)} lv={run.level()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()} st={run.stars()}", flush=True)
    if run.coins() >= 100:
        run.grab_star_obj(is_100c=True, max_f=420)
    print(f"[POST-100c] f={len(run.inps)} st={run.stars()} c={run.coins()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f})", flush=True)

    # === STAGE 8: Climb ramp (x=2900) -> Flat Sky Bridge (z=1000, y=+862) -> West Ridge -> North Bridge -> Koopa! ===
    return_path = [
        (2900, 2600), (2900, 1900), (2900, 1300), (2600, 1000),
        (1400, 1000), (0, 1000), (-1400, 1000), (-2400, 1000),
        (-3600, 1000), (-4900, 1000), (-5000, -400), (-5000, -2100),
        (-5050, -3500), (-5000, -4750), (-3200, -4750), (-1200, -4800),
        (1200, -4850), (2652, -5452), (4255, -5422), (6121, -5836), (7400, -6400),
    ]
    for wx, wz in return_path:
        ok = run.walk_smart(wx, wz, tol=280, max_f=250, use_lj=False)
        print(f"  return ({wx:5d},{wz:5d}) ok={ok} lv={run.level()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f})", flush=True)
        if run.level() != 13: break

    # === STAGE 9: DIALOG 31 -> GRAB S3 STAR SECOND (st=80->81) -> L6A2 EXIT! ===
    if run.level() == 13 and run.stars() == 80:
        run.talk_koopa_and_mash(target_dialog=31, max_walk=250)
        run.grab_star_obj(is_100c=False, max_f=450)
        for _ in range(220):
            if run.level() == 6: break
            run.step(0, 0, 0)
        for _ in range(5): run.step(0, 0, 0)
        thi_mask = jc.read_u8(run.b, jc.JP["gSaveBuffer"] + 0x0c + 12)
        print(f"=== FINAL: len={len(run.inps)} lv={run.level()}A{run.area()} st={run.stars()} thi_mask={thi_mask:#04x} act={run.act():#x} rng={jc.read_u16(run.b, jc.JP['gRandomSeed16']):#06x} ===", flush=True)
        if run.level() == 6 and run.stars() == 81 and thi_mask == 0x47:
            S.save_m64(OUT_M64, hdr, run.inps)
            print(f"SAVED VERIFIED {OUT_M64} (len={len(run.inps)})!!", flush=True)


if __name__ == "__main__":
    main()
