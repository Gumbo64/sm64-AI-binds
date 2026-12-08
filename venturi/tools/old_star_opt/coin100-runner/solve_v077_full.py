#!/usr/bin/env python3
"""Closed-loop Frame-0 solver for V077 THI:100c+S3 (100c FIRST -> S3 SECOND -> L6A2 exit).

Starts from verified Frame-0 v077_39f5_r1252.m64 (which branches from
v076_s1s2_prefix.m64 -> L6A2 3 GPs + 6 dust frames -> exact 0x39f5 entry).
"""
import ctypes, json, math, pathlib, random, struct, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
SEED_M64 = ROOT / "runs/old_star_opt/coin100-runner/v077_39f5_r1252.m64"
BLJ_REF_JSON = ROOT / "tools/old_star_opt/coin100-runner/v077_blj_ref.json"
REP_JSON = ROOT / "tools/jp_port/repairs/077_THI_s100c.json"
OUT_M64 = ROOT / "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_opt.m64"

BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000

POOL = jc.JP["gObjectPool"]
STRIDE = 0x260
M_OFF = jc.JP["gMarioStates"]


def load_m64(path):
    raw = pathlib.Path(path).read_bytes()
    hdr = raw[:0x400]
    n = (len(raw) - 0x400) // 4
    inps = [struct.unpack_from(">Hbb", raw, 0x400 + i * 4) for i in range(n)]
    return hdr, inps


def save_m64(path, hdr, inps):
    h = bytearray(hdr)
    struct.pack_into("<I", h, 0x018, len(inps))
    with open(path, "wb") as f:
        f.write(h)
        for btn, sx, sy in inps:
            f.write(struct.pack(">Hbb", btn, sx, sy))


def ang_diff(a, b):
    d = (a - b) & 0xFFFF
    return d - 65536 if d >= 32768 else d


def s16(x):
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x


class Runner:
    def __init__(self, gen, g, inps_prefix):
        self.gen = gen
        self.g = g
        self.b = jc._base_ptr(g)
        self.inps = list(inps_prefix)

    def step(self, btn, sx, sy):
        sx = max(-128, min(127, int(sx)))
        sy = max(-128, min(127, int(sy)))
        self.g.step_game(GamePad(btn, sx, sy))
        self.inps.append((btn, sx, sy))

    def pos(self):
        b, m = self.b, M_OFF
        return (jc.read_f32(b, m + 0x3c), jc.read_f32(b, m + 0x40), jc.read_f32(b, m + 0x44))

    def vel(self):
        b, m = self.b, M_OFF
        return (jc.read_f32(b, m + 0x48), jc.read_f32(b, m + 0x4c), jc.read_f32(b, m + 0x50))

    def fvel(self): return jc.read_f32(self.b, M_OFF + 0x54)
    def yaw(self): return jc.read_i16(self.b, M_OFF + 0x2e)
    def act(self): return jc.read_u32(self.b, M_OFF + 0x0c)
    def coins(self): return jc.read_i16(self.b, M_OFF + jc.MARIO_numCoins)
    def stars(self): return jc.read_i16(self.b, M_OFF + jc.MARIO_numStars)
    def level(self): return jc.read_i16(self.b, jc.JP["gCurrLevelNum"])
    def area(self): return jc.read_i16(self.b, jc.JP["gCurrAreaIndex"])
    def dialog(self): return jc.read_i16(self.b, jc.JP["gDialogID"])
    def dialog_state(self): return jc.read_i8(self.b, jc.JP["gDialogBoxState"])
    def cam_yaw(self):
        cp = jc.read_u32(self.b, jc.JP["gCamera"])
        return jc.read_i16(self.b, cp + 0x02)

    def stick_toward(self, dx, dz, mag=127):
        if abs(dx) < 1e-6 and abs(dz) < 1e-6:
            return 0, 0
        ty = math.atan2(dx, dz)
        cy = self.cam_yaw() * (math.pi / 32768.0)
        rel = ty - cy
        sx = int(round(mag * math.sin(rel)))
        sy = int(round(-mag * math.cos(rel)))
        return max(-128, min(127, sx)), max(-128, min(127, sy))

    def stick_for_iyaw(self, iyaw_s16, mag=127):
        rel = (iyaw_s16 - self.cam_yaw()) * (math.pi / 32768.0)
        sx = int(round(mag * math.sin(rel)))
        sy = int(round(-mag * math.cos(rel)))
        return max(-128, min(127, sx)), max(-128, min(127, sy))

    def obj_info(self, idx):
        o = POOL + idx * STRIDE
        if jc.read_u16(self.b, o + 0x74) == 0:
            return None
        beh = jc.read_u32(self.b, o + 0x20c) & 0xFFFFFF
        it = jc.read_u32(self.b, o + 0x130)
        ox, oy, oz = jc.read_f32(self.b, o + 0xa0), jc.read_f32(self.b, o + 0xa4), jc.read_f32(self.b, o + 0xa8)
        oact = jc.read_i32(self.b, o + 0x14c)
        bp = jc.read_u32(self.b, o + 0x144)
        return (idx, beh, it, ox, oy, oz, oact, bp)

    def find_objs(self, *, beh=None, it=None, near=None, rad=1e9):
        res = []
        for i in range(240):
            info = self.obj_info(i)
            if info is None:
                continue
            if beh is not None:
                if isinstance(beh, (set, tuple, list)):
                    if info[1] not in beh: continue
                elif info[1] != beh: continue
            if it is not None and info[2] != it:
                continue
            if near is not None:
                d = math.hypot(info[3] - near[0], info[5] - near[2])
                if d > rad:
                    continue
            res.append(info)
        return res

    def find_koopa(self):
        ks = self.find_objs(beh=0x7f9250)
        # Prefer racing Koopa (bp=0x3)
        for k in ks:
            if k[7] == 0x3:
                return k
        return ks[0] if ks else None

    def find_flag(self):
        fs = self.find_objs(beh=0x7f92a0)
        return fs[0] if fs else None

    def flag_won(self):
        f = self.find_flag()
        if f is None: return False
        o = POOL + f[0] * STRIDE
        return jc.read_i32(self.b, o + 0xfc) != 0

    def walk_to(self, tx, tz, tol=60.0, max_f=300, use_lj=False, jump_over_y=None):
        lj_cd = 0
        for _ in range(max_f):
            mx, my, mz = self.pos()
            dx, dz = tx - mx, tz - mz
            dist = math.hypot(dx, dz)
            if dist <= tol:
                return True
            sx, sy = self.stick_toward(dx, dz, 127 if dist > 90 else 80)
            btn = 0
            act = self.act()
            fv = self.fvel()
            # Handle bonk/dive recovery
            if act in (0x00880456, 0x0100088a): # dive slide
                btn = BTN_A
            elif jump_over_y is not None and my < jump_over_y and act in (0x04000440, 0x0c400201):
                btn = BTN_A
            elif use_lj and dist > 450 and fv > 24.0 and act == 0x04000440 and lj_cd == 0:
                # Check yaw alignment before long jump
                ty = s16(int(round(math.atan2(dx, dz) * 32768.0 / math.pi)))
                if abs(ang_diff(self.yaw(), ty)) < 2500:
                    self.step(BTN_Z, sx, sy)
                    self.step(BTN_Z | BTN_A, sx, sy)
                    lj_cd = 18
                    continue
            if lj_cd > 0: lj_cd -= 1
            self.step(btn, sx, sy)
        return False

    def wait_ground(self, max_f=45):
        for _ in range(max_f):
            act = self.act()
            if act in (0x0c400201, 0x04000440, 0x00000443, 0x04000445, 0x0c000230, 0x0c00023e):
                return True
            self.step(0, 0, 0)
        return False

    def gp_stomp_goomba(self, near_xy, max_f=220, collect_blue=True):
        """Find nearest Huge Goomba near near_xy, Ground-Pound it, and collect its +5c Blue Coin."""
        c0 = self.coins()
        f_start = len(self.inps)
        # Pick closest live Huge Goomba
        gs = self.find_objs(beh=0x7f9420, near=(near_xy[0], 0, near_xy[1]), rad=1600)
        if not gs:
            print(f"  [gp_stomp] No Goomba near {near_xy}!")
            return False
        gs.sort(key=lambda o: math.hypot(o[3] - near_xy[0], o[5] - near_xy[1]))
        gidx = gs[0][0]
        print(f"  [gp_stomp] Targeting obj[{gidx}] at ({gs[0][3]:.0f},{gs[0][4]:.0f},{gs[0][5]:.0f}), c={c0}", flush=True)

        # Approach & GP!
        stomped = False
        for attempt in range(4):
            info = self.obj_info(gidx)
            if info is None or info[1] != 0x7f9420:
                stomped = True
                break
            for _ in range(120):
                info = self.obj_info(gidx)
                if info is None or info[1] != 0x7f9420:
                    stomped = True
                    break
                mx, my, mz = self.pos()
                ox, oy, oz = info[3], info[4], info[5]
                dx, dz = ox - mx, oz - mz
                dist = math.hypot(dx, dz)
                act = self.act()
                # Huge Goomba shockwave kill! Wait until Goomba is grounded (oy < my + 60) and dist < 290!
                if dist < 290 and abs(oy - my) < 70 and act in (0x04000440, 0x0c400201, 0x04000445, 0x00000443, 0x0c000230, 0x0c00023e):
                    self.step(BTN_A, 0, 0)
                    self.step(BTN_A, 0, 0)
                    self.step(BTN_Z, 0, 0)
                    for _ in range(30):
                        self.step(0, 0, 0)
                        if self.act() in (0x0c00023e, 0x0c400201):
                            break
                    if self.coins() >= c0 + 5 or self.find_objs(it=0x10, near=self.pos(), rad=700):
                        stomped = True
                        break
                    info3 = self.obj_info(gidx)
                    if info3 is None or info3[1] != 0x7f9420 or info3[6] >= 100:
                        stomped = True
                        break
                    print(f"    [gp_stomp] attempt {attempt} miss: M=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f}) G=({info3[3]:.0f},{info3[4]:.0f},{info3[5]:.0f})", flush=True)
                    break # retry attempt
                sx, sy = self.stick_toward(dx, dz, 127)
                btn = BTN_A if act in (0x00880456, 0x0100088a) else 0
                self.step(btn, sx, sy)
            if stomped:
                break

        if not collect_blue:
            return stomped

        # Collect the spawned Blue Coin (it=0x10 near Mario)!
        for _ in range(90):
            if self.coins() >= c0 + 5:
                print(f"  [gp_stomp] SUCCESS in {len(self.inps)-f_start}f! c={c0}->{self.coins()} at pos=({self.pos()[0]:.0f},{self.pos()[1]:.0f},{self.pos()[2]:.0f})", flush=True)
                return True
            mx, my, mz = self.pos()
            coins = self.find_objs(it=0x10, near=(mx, my, mz), rad=700)
            if coins:
                coins.sort(key=lambda o: math.hypot(o[3] - mx, o[5] - mz))
                cobj = coins[0]
                dx, dz = cobj[3] - mx, cobj[5] - mz
                sx, sy = self.stick_toward(dx, dz, 127)
                btn = BTN_A if (cobj[4] > my + 70 and math.hypot(dx, dz) < 120 and self.act() in (0x04000440, 0x0c400201)) else 0
                self.step(btn, sx, sy)
            else:
                self.step(0, 0, 0)
        print(f"  [gp_stomp] WARN in {len(self.inps)-f_start}f: ended at c={self.coins()} (wanted {c0+5})", flush=True)
        return self.coins() >= c0 + 5

    def talk_koopa_and_mash(self, target_dialog=9, max_walk=250):
        """Walk to Koopa, trigger dialog, mash optimally until back in gameplay."""
        for _ in range(max_walk):
            if self.dialog() == target_dialog or self.act() == 0x20001306:
                break
            k = self.find_koopa()
            if k is None:
                self.step(0, 0, 0); continue
            mx, my, mz = self.pos()
            dx, dz = k[3] - mx, k[5] - mz
            d = math.hypot(dx, dz)
            sx, sy = self.stick_toward(dx, dz, 127 if d > 150 else 60)
            btn = 0
            if d < 180 and self.act() in (0x04000440, 0x0c400201, 0x04000445):
                # Press B to talk (for dialog 9; dialog 31 auto-triggers near Koopa when ka==6!)
                btn = BTN_B if (target_dialog == 9 and len(self.inps) % 2 == 0) else 0
            self.step(btn, sx, sy)
        # Mash through dialog!
        entered = False
        for k in range(250):
            act = self.act()
            if act == 0x20001306 or self.dialog() >= 0:
                entered = True
            if entered and act == 0x0c400201 and self.dialog() < 0:
                print(f"  [koopa] Finished DIALOG {target_dialog}! pos=({self.pos()[0]:.1f},{self.pos()[1]:.1f},{self.pos()[2]:.1f}) c={self.coins()}", flush=True)
                return True
            btn = BTN_A if (k % 2 == 0) else 0
            self.step(btn, 0, 0)
        print(f"  [koopa] WARN: dialog {target_dialog} did not finish! act={self.act():#x} dlg={self.dialog()}", flush=True)
        return False

    def lock_and_run_overhang_blj(self, blj_ref):
        """Walk to Overhang BLJ setup, lock into u1370, and execute camera-invariant Overhang BLJ -> ep_fc=1!"""
        # 1. Walk safely around the west rock wall along US's exact corridor to (-2540, 4630)!
        self.walk_to(-3140.0, 3000.0, tol=180.0, max_f=150)
        self.walk_to(-2900.0, 3750.0, tol=160.0, max_f=150)
        self.walk_to(-2550.0, 4620.0, tol=90.0, max_f=150)
        # Stop completely on flat y=-511 BEFORE walking gently to staging (-2420, 4705)!
        for _ in range(25):
            if self.act() == 0x0c400201: break
            self.step(0, 0, 0)
        for _ in range(70):
            mx, my, mz = self.pos()
            dx, dz = -2425.0 - mx, 4705.0 - mz
            dist = math.hypot(dx, dz)
            if dist <= 40.0:
                break
            sx, sy = self.stick_toward(dx, dz, 40)
            self.step(0, sx, sy)
        # Stop cleanly to idle
        for _ in range(25):
            if self.act() == 0x0c400201: break
            self.step(0, 0, 0)
        print(f"  [blj] Staged at pos=({self.pos()[0]:.1f},{self.pos()[1]:.1f},{self.pos()[2]:.1f}) yaw={self.yaw()} cam_yaw={self.cam_yaw()} act={self.act():#x}", flush=True)

        # Target u1370: pos=(-2309.94, -511.00, 4751.09), v=(12.48, 0, 3.85), yaw=13262, act=0x04808459
        tx, ty, tz = -2309.94, -511.00, 4751.09
        tvx, tvy, tvz = 12.48, 0.0, 3.85
        tyaw = 13262

        st_stage = jc.dump_mutable(self.gen, self.g)

        # Try exact approach lengths 11..18 with Z on last 1 frame (enough frames to reach u1370 at fv=13.06!)
        best_init = None
        for n_run in range(11, 19):
            jc.restore_mutable(self.gen, self.g, st_stage)
            seq = []
            for k in range(n_run):
                mx, my, mz = self.pos()
                dx, dz = tx - mx, tz - mz
                dist = math.hypot(dx, dz)
                mag = 127 if dist > 55 else 65
                sx, sy = self.stick_toward(dx, dz, mag)
                btn = BTN_Z if k == n_run - 1 else 0
                self.g.step_game(GamePad(btn, sx, sy))
                seq.append([btn, sx, sy])
            mx, my, mz = self.pos()
            vx, vy, vz = self.vel()
            dp = math.sqrt((mx - tx) ** 2 + (my - ty) ** 2 + (mz - tz) ** 2)
            dv = math.sqrt((vx - tvx) ** 2 + (vy - tvy) ** 2 + (vz - tvz) ** 2)
            dy = abs(ang_diff(self.yaw(), tyaw))
            pen = dp + 2.0 * dv + 0.005 * dy + (0 if self.act() == 0x04808459 else 500)
            if best_init is None or pen < best_init[0]:
                best_init = (pen, seq)

        best_cost, best_seq = best_init
        print(f"  [blj] Init lock len={len(best_seq)} cost={best_cost:.2f}", flush=True)

        # ES optimize stick values of best_seq to hit u1370 to < 0.05u!
        rng = random.Random(1370)
        n = len(best_seq)
        def eval_seq(seq):
            jc.restore_mutable(self.gen, self.g, st_stage)
            for p in seq:
                self.g.step_game(GamePad(p[0], p[1], p[2]))
            mx, my, mz = self.pos()
            vx, vy, vz = self.vel()
            dp = math.sqrt((mx - tx) ** 2 + (my - ty) ** 2 + (mz - tz) ** 2)
            dv = math.sqrt((vx - tvx) ** 2 + (vy - tvy) ** 2 + (vz - tvz) ** 2)
            dy = abs(ang_diff(self.yaw(), tyaw))
            pen = dp + 2.0 * dv + 0.005 * dy + (0 if self.act() == 0x04808459 else 3000)
            return pen, dp, dv, dy

        best_cost, dp, dv, dy = eval_seq(best_seq)
        for it in range(1500):
            if best_cost < 0.03:
                break
            cand = [list(p) for p in best_seq]
            scale = 30 if it < 600 else (8 if it < 1100 else 2)
            k_mut = rng.choice([1, 1, 2]) if it < 1000 else 1
            for _ in range(k_mut):
                idx = rng.randrange(n)
                cand[idx][1] = max(-128, min(127, cand[idx][1] + rng.randint(-scale, scale)))
                cand[idx][2] = max(-128, min(127, cand[idx][2] + rng.randint(-scale, scale)))
            cost, cdp, cdv, cdy = eval_seq(cand)
            if cost < best_cost:
                best_cost, best_seq, dp, dv, dy = cost, cand, cdp, cdv, cdy
        print(f"  [blj] Locked u1370: dp={dp:.4f} dv={dv:.4f} dy={dy} act={self.act():#x}", flush=True)

        # Apply locked approach!
        jc.restore_mutable(self.gen, self.g, st_stage)
        for p in best_seq:
            self.step(p[0], p[1], p[2])

        # Now replay camera-remapped blj_ref (r=1371..1530)!
        c_pre = self.coins()
        for entry in blj_ref:
            r, btn, sx_us, sy_us, cy_us, iy_us, im_us = entry
            if sx_us == 0 and sy_us == 0:
                self.step(btn, 0, 0)
            else:
                # Rotate (sx_us, sy_us) by (cy_us - cy_jp) so intendedYaw & mag match US EXACTLY!
                cy_jp = self.cam_yaw()
                d_ang = (cy_jp - cy_us) * (math.pi / 32768.0)
                # Note: iy = atan2s(-sy, sx) + cy -> to keep iy constant when cy changes by +d_ang,
                # atan2(sx, -sy) must change by -d_ang!
                # Let ux = sx_us, uy = -sy_us (so angle = atan2(ux, uy)).
                # Rotate (ux, uy) by -d_ang:
                # ux' = ux*cos(d) - uy*sin(d), uy' = ux*sin(d) + uy*cos(d)
                ux, uy = float(sx_us), float(-sy_us)
                cd, sd = math.cos(d_ang), math.sin(d_ang)
                ux2 = ux * cd - uy * sd
                uy2 = ux * sd + uy * cd
                sx_jp = int(round(ux2))
                sy_jp = int(round(-uy2))
                self.step(btn, sx_jp, sy_jp)
            if self.flag_won() and r >= 1527:
                break
        print(f"  [blj] DONE! pos=({self.pos()[0]:.1f},{self.pos()[1]:.1f},{self.pos()[2]:.1f}) c={c_pre}->{self.coins()} (+{self.coins()-c_pre}) flag_won={self.flag_won()} koopa={self.find_koopa()}", flush=True)
        return self.flag_won()


def main():
    gen = SM64GameGenerator(open(WASM_JP, "rb").read())
    hdr, seed_inps = load_m64(SEED_M64)
    blj_ref = json.load(open(BLJ_REF_JSON))
    entry_frame = len(seed_inps) - 1252

    # Replay ALL of v077_39f5_r1252.m64 (r=0..1252, DIALOG 9 already finished, c=49!)
    g = gen.create_game()
    for btn, sx, sy in seed_inps:
        g.step_game(GamePad(btn, sx, sy))
    run = Runner(gen, g, seed_inps)
    print(f"Start @ r=1252 (frame {len(run.inps)}): pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) c={run.coins()} st={run.stars()} koopa={run.find_koopa()}", flush=True)

    # 1. West plateau Huge Goombas: obj[29] FIRST (straight path!), then obj[39] (+10c -> 59c)!
    run.gp_stomp_goomba((-3167, 3100))
    run.gp_stomp_goomba((-3437, 1755))
    print(f"After West Goombas: rel={len(run.inps)-entry_frame} c={run.coins()} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f}) koopa={run.find_koopa()}", flush=True)

    # 2. Camera-Invariant Overhang Ceiling BLJ -> ep_fc=1 (+9c -> 68c)!
    ok_blj = run.lock_and_run_overhang_blj(blj_ref)
    print(f"After Overhang BLJ: rel={len(run.inps)-entry_frame} c={run.coins()} ok_blj={ok_blj}", flush=True)


if __name__ == "__main__":
    main()
