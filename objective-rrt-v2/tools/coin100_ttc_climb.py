#!/usr/bin/env python3
"""Closed-loop JP TTC_SPEED_SLOW climb & coin-box helper (coin100-runner).

Uses instant WASM dump_mutable/restore_mutable search over clean Mario
primitives (walk, running-jump, long-jump, backflip, sideflip, box-break,
coin-sweep, elevator-ride) to climb TTC from y=-19 (65c, 8/8 red) through
the upper 10-coin boxes to 100c FIRST + companion star.
"""
import math
import pathlib
import pickle
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from jp_core import (
    JP, MARIO_action, MARIO_faceAngle, MARIO_forwardVel, MARIO_numCoins,
    MARIO_numStars, MARIO_pos, MARIO_vel, OBJ_activeFlags, OBJ_behavior,
    OBJ_oAction, OBJ_oBehParams, OBJ_oPosX, OBJ_oPosY, OBJ_oPosZ, OBJECT_SIZE,
    _base_ptr, dump_mutable, load_m64, read_f32, read_i16, read_i32, read_u32,
    restore_mutable, save_m64,
)
from sm64_binds import GamePad, SM64GameGenerator

WASM = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
A_BTN, B_BTN, Z_TRIG = 0x8000, 0x4000, 0x2000
SNAP_DIR = pathlib.Path("/home/vscode/.gemini/antigravity-cli/brain/df4f43a6-8744-413b-91f0-793c82a19eb4/scratch")


class Runner:
    def __init__(self, snap_path=None):
        self.gen = SM64GameGenerator(open(WASM, "rb").read())
        self.g = self.gen.create_game()
        self.base = _base_ptr(self.g)
        self.M = JP["gMarioStates"]
        self.CAM = JP["gCamera"]
        self.POOL = JP["gObjectPool"]
        self.pads = []
        if snap_path:
            with open(snap_path, "rb") as f:
                restore_mutable(self.gen, self.g, pickle.load(f))

    def snap(self):
        return (dump_mutable(self.gen, self.g), len(self.pads))

    def restore(self, state):
        chunks, n = state
        restore_mutable(self.gen, self.g, chunks)
        del self.pads[n:]

    def step(self, pad):
        self.g.step_game(pad)
        self.pads.append(pad)

    def pos(self):
        return (
            read_f32(self.base, self.M + MARIO_pos),
            read_f32(self.base, self.M + MARIO_pos + 4),
            read_f32(self.base, self.M + MARIO_pos + 8),
        )

    def vel(self):
        return (
            read_f32(self.base, self.M + MARIO_vel),
            read_f32(self.base, self.M + MARIO_vel + 4),
            read_f32(self.base, self.M + MARIO_vel + 8),
        )

    def act(self): return read_u32(self.base, self.M + MARIO_action)
    def fvel(self): return read_f32(self.base, self.M + MARIO_forwardVel)
    def yaw(self): return read_i16(self.base, self.M + MARIO_faceAngle + 2)
    def coins(self): return read_i16(self.base, self.M + MARIO_numCoins)
    def stars(self): return read_i16(self.base, self.M + MARIO_numStars)
    def cam_yaw(self): return read_i16(self.base, read_u32(self.base, self.CAM) + 2)
    def grounded(self):
        a = self.act()
        return (a & 0x800) == 0 and a not in (0x0800034b, 0x0000054e, 0x0000054f, 0x00000550)

    def obj_pos(self, slot):
        off = self.POOL + slot * OBJECT_SIZE
        return (
            read_f32(self.base, off + OBJ_oPosX),
            read_f32(self.base, off + OBJ_oPosY),
            read_f32(self.base, off + OBJ_oPosZ),
        )

    def obj_active(self, slot):
        off = self.POOL + slot * OBJECT_SIZE
        return (read_i16(self.base, off + OBJ_activeFlags) & 1) != 0

    def obj_act(self, slot):
        off = self.POOL + slot * OBJECT_SIZE
        return read_i32(self.base, off + OBJ_oAction)

    def stick_angle(self, world_yaw_rad, mag=80):
        cam_rad = self.cam_yaw() * math.pi / 32768.0
        rel = world_yaw_rad - cam_rad
        sx = max(-127, min(127, round(mag * math.sin(rel))))
        sy = max(-127, min(127, round(-mag * math.cos(rel))))
        return sx, sy

    def stick_to(self, tx, tz, mag=80):
        mx, _, mz = self.pos()
        return self.stick_angle(math.atan2(tx - mx, tz - mz), mag)

    def wait_grounded(self, max_f=60):
        for _ in range(max_f):
            if self.grounded() and abs(self.fvel()) < 4.0:
                return True
            self.step(GamePad(0, 0, 0))
        return self.grounded()

    def walk_to(self, tx, tz, tol=90, max_f=150, mag=65, min_y=None):
        if min_y is None:
            min_y = self.pos()[1] - 120.0
        for _ in range(max_f):
            mx, my, mz = self.pos()
            if my < min_y:
                return False
            d = math.hypot(tx - mx, tz - mz)
            if d < tol and self.grounded():
                return True
            m = mag if d > 180 else max(30, int(mag * d / 180))
            sx, sy = self.stick_to(tx, tz, m)
            self.step(GamePad(0, sx, sy))
        return math.hypot(tx - self.pos()[0], tz - self.pos()[2]) < tol * 1.5 and self.grounded()

    def jump_to(self, tx, tz, target_y, tol=220, y_tol=120, modes=None):
        """Try several run durations and jump types to land grounded near (tx, target_y, tz)."""
        if modes is None:
            modes = ["jump", "longjump", "sideflip", "backflip", "run_jump"]
        s0 = self.snap()
        best = None  # (score, pads_tail)

        def eval_state():
            mx, my, mz = self.pos()
            if not self.grounded():
                return None
            if my < target_y - y_tol:
                return None
            d = math.hypot(tx - mx, tz - mz)
            if d <= tol:
                return (d + abs(my - target_y) * 0.5 + len(self.pads) * 0.1)
            return None

        for mode in modes:
            run_grid = [0, 6, 12, 18, 26, 36] if mode in ("jump", "longjump", "run_jump") else [0, 8, 16]
            for run_f in run_grid:
                for hold_a in ([4, 12, 22] if mode != "longjump" else [6, 14]):
                    self.restore(s0)
                    # Run toward target
                    ok_run = True
                    for rf in range(run_f):
                        if self.pos()[1] < s0_y(self, s0) - 80 if False else False:
                            pass
                        sx, sy = self.stick_to(tx, tz, 80)
                        self.step(GamePad(0, sx, sy))
                        if not self.grounded():
                            ok_run = False
                            break
                    if not ok_run:
                        continue

                    if mode == "backflip":
                        # Face away from target, hold Z, press A
                        mx, _, mz = self.pos()
                        away = math.atan2(mx - tx, mz - tz)
                        for _ in range(10):
                            sx, sy = self.stick_angle(away, 50)
                            self.step(GamePad(0, sx, sy))
                        for _ in range(6):
                            self.step(GamePad(Z_TRIG, 0, 0))
                        sx, sy = self.stick_to(tx, tz, 80)
                        for jf in range(hold_a):
                            self.step(GamePad(Z_TRIG | A_BTN, sx, sy))
                    elif mode == "sideflip":
                        # Run away 10f then snap stick toward target + A
                        mx, _, mz = self.pos()
                        away = math.atan2(mx - tx, mz - tz)
                        for _ in range(12):
                            sx, sy = self.stick_angle(away, 80)
                            self.step(GamePad(0, sx, sy))
                        sx, sy = self.stick_to(tx, tz, 80)
                        self.step(GamePad(0, sx, sy))
                        self.step(GamePad(0, sx, sy))
                        for jf in range(hold_a):
                            sx, sy = self.stick_to(tx, tz, 80)
                            self.step(GamePad(A_BTN, sx, sy))
                    elif mode == "longjump":
                        # Need fvel > 10: run a few frames first if needed
                        for _ in range(max(0, 8 - run_f)):
                            sx, sy = self.stick_to(tx, tz, 80)
                            self.step(GamePad(0, sx, sy))
                        sx, sy = self.stick_to(tx, tz, 80)
                        self.step(GamePad(Z_TRIG, sx, sy))
                        for jf in range(hold_a):
                            sx, sy = self.stick_to(tx, tz, 80)
                            self.step(GamePad(Z_TRIG | A_BTN, sx, sy))
                    else:
                        # Regular / running jump
                        for jf in range(hold_a):
                            sx, sy = self.stick_to(tx, tz, 80)
                            self.step(GamePad(A_BTN, sx, sy))

                    # Steer in air until landed (climbing up automatically if Mario grabs a ledge!)
                    landed = False
                    for af in range(75):
                        mx, my, mz = self.pos()
                        a = self.act()
                        if a == 0x0800034b:  # ACT_LEDGE_GRAB -> climb up!
                            sx, sy = self.stick_to(tx, tz, 80)
                            for _ in range(4):
                                self.step(GamePad(A_BTN, sx, sy))
                            for _ in range(25):
                                sx, sy = self.stick_to(tx, tz, 50)
                                self.step(GamePad(0, sx, sy))
                                if self.grounded():
                                    landed = True
                                    break
                            break
                        d = math.hypot(tx - mx, tz - mz)
                        mag = 80 if d > 100 else max(25, int(80 * d / 100))
                        sx, sy = self.stick_to(tx, tz, mag)
                        self.step(GamePad(0, sx, sy))
                        if self.grounded() and af >= 4:
                            landed = True
                            break
                        if my < min(target_y, self.pos()[1]) - 400:
                            break
                    if landed:
                        # Settle 4 frames
                        for _ in range(4):
                            mx, my, mz = self.pos()
                            if math.hypot(tx - mx, tz - mz) > 60:
                                sx, sy = self.stick_to(tx, tz, 40)
                                self.step(GamePad(0, sx, sy))
                            else:
                                self.step(GamePad(0, 0, 0))
                        sc = eval_state()
                        if sc is not None and (best is None or sc < best[0]):
                            best = (sc, list(self.pads[s0[1]:]))
                            if sc < 100:
                                break
                if best is not None and best[0] < 100:
                    break
            if best is not None and best[0] < 100:
                break

        self.restore(s0)
        if best is None:
            return False
        for p in best[1]:
            self.step(p)
        return True

    def sweep_nearby_coins(self, radius=750, y_band=160, max_f=140, avoid=None):
        """Walk over all spawned moving/yellow coins near Mario's current floor."""
        base_y = self.pos()[1]
        for _ in range(max_f):
            mx, my, mz = self.pos()
            nearest = None
            for i in range(240):
                off = self.POOL + i * OBJECT_SIZE
                if not (read_i16(self.base, off + OBJ_activeFlags) & 1):
                    continue
                itype = read_u32(self.base, off + 304)
                if itype != 0x00000010:  # INTERACT_COIN
                    continue
                cx = read_f32(self.base, off + OBJ_oPosX)
                cy = read_f32(self.base, off + OBJ_oPosY)
                cz = read_f32(self.base, off + OBJ_oPosZ)
                if abs(cy - base_y) > y_band:
                    continue
                if avoid and math.hypot(cx - avoid[0], cz - avoid[1]) < avoid[2]:
                    continue
                d = math.hypot(cx - mx, cz - mz)
                if d < radius and (nearest is None or d < nearest[0]):
                    nearest = (d, cx, cy, cz)
            if nearest is None:
                break
            _, cx, cy, cz = nearest
            sx, sy = self.stick_to(cx, cz, 75 if nearest[0] > 120 else 55)
            s1 = self.snap()
            self.step(GamePad(0, sx, sy))
            ny = self.pos()[1]
            if ny < base_y - 80 or ny > base_y + 180:
                self.restore(s1)
                break

    def break_box(self, slot, avoid=None, sweep_radius=750):
        """Walk under exclamation box `slot`, jump/backflip to break it, then sweep coins."""
        bx, by, bz = self.obj_pos(slot)
        print(f"  Breaking box slot={slot} at ({bx:.0f},{by:.0f},{bz:.0f}), Mario={tuple(round(v,1) for v in self.pos())}")
        self.walk_to(bx, bz, tol=110, max_f=140, mag=65)
        s0 = self.snap()
        base_y = self.pos()[1]
        broken = False
        for mode in ["jump", "backflip", "sideflip"]:
            for offset_f in [0, 5, 10]:
                self.restore(s0)
                for _ in range(offset_f):
                    sx, sy = self.stick_to(bx, bz, 45)
                    self.step(GamePad(0, sx, sy))
                if mode == "jump":
                    for _ in range(18):
                        sx, sy = self.stick_to(bx, bz, 40)
                        self.step(GamePad(A_BTN, sx, sy))
                elif mode == "backflip":
                    for _ in range(6):
                        self.step(GamePad(Z_TRIG, 0, 0))
                    for _ in range(18):
                        sx, sy = self.stick_to(bx, bz, 55)
                        self.step(GamePad(Z_TRIG | A_BTN, sx, sy))
                elif mode == "sideflip":
                    mx, _, mz = self.pos()
                    away = math.atan2(mx - bx, mz - bz)
                    for _ in range(10):
                        sx, sy = self.stick_angle(away, 75)
                        self.step(GamePad(0, sx, sy))
                    sx, sy = self.stick_to(bx, bz, 80)
                    self.step(GamePad(0, sx, sy))
                    for _ in range(18):
                        sx, sy = self.stick_to(bx, bz, 55)
                        self.step(GamePad(A_BTN, sx, sy))
                for _ in range(35):
                    sx, sy = self.stick_to(bx, bz, 45)
                    self.step(GamePad(0, sx, sy))
                    if self.obj_act(slot) != 2:
                        broken = True
                    if broken and self.grounded():
                        break
                if broken and self.grounded() and abs(self.pos()[1] - base_y) < 80:
                    break
            if broken and self.grounded() and abs(self.pos()[1] - base_y) < 80:
                break
        if not broken:
            self.restore(s0)
            return False
        # Wait up to 25f for spawned coins to appear, nudging away from `avoid` if needed
        for _ in range(25):
            mx, my, mz = self.pos()
            if avoid and math.hypot(mx - avoid[0], mz - avoid[1]) < avoid[2] + 80:
                away = math.atan2(mx - avoid[0], mz - avoid[1])
                sx, sy = self.stick_angle(away, 55)
                self.step(GamePad(0, sx, sy))
            else:
                self.step(GamePad(0, 0, 0))
        self.sweep_nearby_coins(radius=sweep_radius, y_band=260, max_f=160, avoid=avoid)
        return True

    def ride_elevator(self, slot, board_max_y, ride_min_y, max_wait=400):
        """Wait until elevator `slot` is <= board_max_y, jump onto it, then ride until y >= ride_min_y."""
        for f in range(max_wait):
            ex, ey, ez = self.obj_pos(slot)
            if ey <= board_max_y:
                ok = self.jump_to(ex, ez, ey, tol=140, y_tol=120, modes=["jump", "sideflip", "backflip"])
                if ok:
                    break
            self.step(GamePad(0, 0, 0))
        else:
            return False
        # Stay centered on elevator while riding up
        for f in range(max_wait):
            ex, ey, ez = self.obj_pos(slot)
            mx, my, mz = self.pos()
            if my < ey - 150:
                return False
            if my >= ride_min_y and self.grounded():
                return True
            if math.hypot(ex - mx, ez - mz) > 40:
                sx, sy = self.stick_to(ex, ez, 40)
                self.step(GamePad(0, sx, sy))
            else:
                self.step(GamePad(0, 0, 0))
        return False


def test_stage1():
    r = Runner(SNAP_DIR / "ttc_65c_y0.pkl")
    r.wait_grounded(20)
    print(f"Start: pos={tuple(round(v,1) for v in r.pos())} coins={r.coins()}")

    # 1. Jump clockwise across to slot=35 cog (1050, -19, -1037)
    ok = r.jump_to(1050, -1037, -19, tol=250, y_tol=80, modes=["longjump", "jump"])
    print(f"1. Cog35: ok={ok} pos={tuple(round(v,1) for v in r.pos())} coins={r.coins()} f=+{len(r.pads)}")
    if not ok: return

    # 2. Jump to East ledge (1600, -19, 100)
    ok = r.jump_to(1600, 100, -19, tol=280, y_tol=80, modes=["longjump", "jump"])
    print(f"2. East ledge: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if not ok: return

    # 3. Jump to SE ledge under box 102 (1240, 300, 840)
    ok = r.jump_to(1240, 840, -19, tol=200, y_tol=80, modes=["jump", "longjump"])
    print(f"3. Under Box102: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        hx, _, hz = r.obj_pos(78)
        b1 = r.break_box(102, avoid=(hx, hz, 220))
        r.wait_grounded(50)
        print(f"   Box102 broken={b1} coins={r.coins()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 4. Walk/jump to Box103 (520, 300, 1500)
    ok = r.walk_to(520, 1500, tol=160, max_f=100) or r.jump_to(520, 1500, -19, tol=220, y_tol=80, modes=["jump", "longjump"])
    print(f"4. Under Box103: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        hx, _, hz = r.obj_pos(78)
        b2 = r.break_box(103, avoid=(hx, hz, 220))
        r.wait_grounded(50)
        print(f"   Box103 broken={b2} coins={r.coins()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 5. Jump to South (-131, -19, 1825) -> SW (-920, -19, 1450) (avoid pole at -1080, 1573!)
    ok = r.jump_to(-131, 1825, -19, tol=220, y_tol=80, modes=["longjump", "jump"])
    print(f"5a. South: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if not ok: return
    ok = r.jump_to(-880, 1450, -19, tol=220, y_tol=80, modes=["longjump", "jump"])
    print(f"5b. SW: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if not ok: return

    # Walk close to y=287 step (-1150, 1350) -> hop up to y=287 (-1336, 287, 1100)
    r.walk_to(-1150, 1320, tol=100, max_f=100)
    ok = r.jump_to(-1336, 1100, 287, tol=200, y_tol=60, modes=["backflip", "sideflip", "jump"])
    print(f"6. Ledge y=287: ok={ok} pos={tuple(round(v,1) for v in r.pos())} coins={r.coins()} f=+{len(r.pads)}")
    if not ok: return

    # 7. Ride slot=68 elevator (-1179, 445..1045, 1413) to y>=1010
    ok = r.ride_elevator(68, board_max_y=550, ride_min_y=1010)
    print(f"7. Elev68 top: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if not ok: return

    # 8. Jump from Elev68 top (-1179, 1020, 1413) to Cog34 (-620, 1296, 1233) -> Cog94 (-1020, 1296, 537) -> Ledge y=1228 (-1619, 1228, 488)
    ok = r.jump_to(-620, 1233, 1296, tol=250, y_tol=120, modes=["sideflip", "backflip", "jump", "longjump"])
    print(f"8a. Cog34: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(-1020, 537, 1296, tol=280, y_tol=140, modes=["longjump", "jump", "sideflip", "backflip"])
        print(f"8b. Cog94: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(-1619, 488, 1228, tol=260, y_tol=120, modes=["longjump", "jump", "sideflip"])
        print(f"8c. Ledge y=1228: ok={ok} pos={tuple(round(v,1) for v in r.pos())} coins={r.coins()} f=+{len(r.pads)}")

    # 9. Climb West side: y=1228 (-1619, 488) -> y=1567 (-1876, -42) -> Rot1 (-1881, 1767, -446) -> Rot2 (-1870, 2068, 362) -> y=2678 (-1865, -42) -> y=3072 (-1717, 846)
    if ok:
        ok = r.jump_to(-1876, -42, 1567, tol=180, y_tol=100, modes=["backflip", "sideflip", "jump", "longjump"])
        print(f"9a. Ledge y=1567: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(-1881, -446, 1767, tol=240, y_tol=150, modes=["jump", "sideflip", "backflip", "longjump"])
        print(f"9b. Rot1 y=1767: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(-1870, 362, 2068, tol=260, y_tol=150, modes=["longjump", "jump", "sideflip", "backflip"])
        print(f"9c. Rot2 y=2068: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(-1865, -42, 2678, tol=220, y_tol=150, modes=["backflip", "sideflip", "jump"])
        print(f"9d. Ledge y=2678: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(-1717, 846, 3072, tol=260, y_tol=140, modes=["backflip", "sideflip", "jump", "longjump"])
        print(f"9e. Ledge y=3072: ok={ok} pos={tuple(round(v,1) for v in r.pos())} coins={r.coins()} f=+{len(r.pads)}")

    # 10. Along y=3072 SW (-1031, 1448) -> Moving Bars 21/27 -> Box104 (-400, 3600, 1880) (+10c!) -> y=3072 (88, 1876) -> Bar26 -> (1080, 3072, 1608)
    if ok:
        ok = r.jump_to(-992, 1468, 3072, tol=280, y_tol=120, modes=["longjump", "jump"])
        print(f"10a. y=3072 SW: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        # Try jumping ON TOP of Bar21 (y_top ~ 3275) or Bar27 to reach Box104 (-400, 3600, 1880) (+10c!)
        for _ in range(120):
            bx, by, bz = r.obj_pos(21)
            if bz < 1860:
                break
            r.step(GamePad(0, 0, 0))
        bx, by, bz = r.obj_pos(21)
        ok = r.jump_to(bx, bz - 100, 3275, tol=280, y_tol=90, modes=["sideflip", "backflip", "jump", "longjump"])
        if not ok:
            ok = r.jump_to(bx, bz - 120, 3175, tol=280, y_tol=160, modes=["longjump", "jump", "sideflip"])
        print(f"10b. Bar21 ({bx:.0f},{bz:.0f}): ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        # Break Box104 (-400, 3600, 1880) (+10c!) if high enough
        s_pre104 = r.snap()
        b3 = r.break_box(104)
        print(f"   Box104 (10c!) broken={b3} coins={r.coins()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
        if not b3 or r.pos()[1] < 2900:
            r.restore(s_pre104)
            print("   Box104 skipped, continuing across bars...")
        ok = r.jump_to(88, 1876, 3072, tol=300, y_tol=260, modes=["longjump", "jump", "sideflip"])
        print(f"10c. South y=3072/3318: ok={ok} pos={tuple(round(v,1) for v in r.pos())} coins={r.coins()} f=+{len(r.pads)}")
    if ok:
        # Jump via Bar26 (518, 3175, z) to SE y=3072 (1080, 3072, 1608)
        bx, by, bz = r.obj_pos(26)
        ok26 = r.jump_to(bx, min(bz, 1820), 3175, tol=280, y_tol=200, modes=["longjump", "jump"])
        print(f"10d. Bar26: ok={ok26} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 11. East to (1080, 3072, 1608) -> Treadmills 15,14,13 -> y=3860 deck -> Box105 (-40, 4160, -1280) (+3c)
    if ok:
        ok = r.jump_to(1080, 1608, 3072, tol=260, y_tol=160, modes=["longjump", "jump"])
        print(f"11a. SE y=3072: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(1306, 1069, 2939, tol=280, y_tol=200, modes=["longjump", "jump"])
        print(f"11b. Tread15: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(963, 608, 3297, tol=280, y_tol=180, modes=["backflip", "sideflip", "jump", "longjump"])
        print(f"11c. Tread14: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(618, 148, 3656, tol=280, y_tol=180, modes=["backflip", "sideflip", "jump", "longjump"])
        print(f"11d. Tread13: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        ok = r.jump_to(387, -1036, 3860, tol=300, y_tol=160, modes=["longjump", "jump", "sideflip"])
        print(f"11e. Deck y=3860: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        b4 = r.break_box(105)
        print(f"   Box105 (3c!) broken={b4} coins={r.coins()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 12. Static Spiral Ramp y=3860 -> Spinners 49/44 -> y=4475 -> Center (0, 4475, 0) Box96 (+10c!)
    if ok:
        for name, tx, tz, ty, use_jump in [
            ("12a. NW Deck", -916, -916, 3860, False),
            ("12b. Ramp1", -1364, -141, 3963, False),
            ("12c. Ramp2", -1314, 545, 4168, False),
            ("12d1. Spin49", -1037, 772, 4244, True),
            ("12d2. Spin44", -762, 1047, 4347, True),
            ("12d3. Ramp3", -544, 1315, 4475, True),
        ]:
            if use_jump:
                ok = r.jump_to(tx, tz, ty, tol=240, y_tol=140, modes=["jump", "sideflip", "backflip", "longjump"])
            else:
                ok = r.walk_to(tx, tz, tol=160, max_f=140, min_y=ty - 350) or r.jump_to(tx, tz, ty, tol=240, y_tol=160)
            print(f"{name}: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
            if not ok: break
    if ok:
        ok = r.jump_to(0, 0, 4475, tol=240, y_tol=120, modes=["longjump", "jump"])
        print(f"12e. Center y=4475: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        b5 = r.break_box(96, sweep_radius=420)
        print(f"   Box96 (10c!) broken={b5} coins={r.coins()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 13. Back from Center (0, 4475, 0) to Ramp -> y=5284 (1853, 5284, 1853) -> Box95 (+10c!)
    if ok:
        r.walk_to(0, 0, tol=120, max_f=50, min_y=4350)
        s_c = r.snap()
        # Walk/jump back along the SW bridge to Ramp3 (-518, 4475, 1331)
        ok = r.jump_to(-518, 1331, 4475, tol=320, y_tol=200, modes=["longjump", "jump", "sideflip"])
        if not ok:
            r.restore(s_c)
            ok = r.walk_to(-518, 1331, tol=240, max_f=140, min_y=4350)
        if not ok:
            r.restore(s_c)
            ok = r.jump_to(-250, 650, 4475, tol=280, y_tol=180, modes=["longjump", "jump"]) and \
                 r.jump_to(-518, 1331, 4475, tol=320, y_tol=200, modes=["longjump", "jump"])
        print(f"13a0. Back to Ramp: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
    if ok:
        for name, tx, tz, ty in [
            ("13a1. Ramp y=4680", 142, 1195, 4680),
            ("13a2. Ramp y=4782", 545, 1315, 4782),
            ("13a3. Ramp y=4987", 945, 745, 4987),
            ("13b1. Ramp y=5089", 1315, 545, 5089),
            ("13b2. Ramp y=5191", 1365, 142, 5191),
            ("13c. Deck y=5284", 1750, 1750, 5284),
        ]:
            s_try = r.snap()
            ok = r.walk_to(tx, tz, tol=160, max_f=100, min_y=ty - 250)
            if not ok:
                r.restore(s_try)
                ok = r.jump_to(tx, tz, ty, tol=300, y_tol=180, modes=["longjump", "jump", "sideflip", "backflip"])
            print(f"{name}: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
            if not ok: break
    if ok:
        b6 = r.break_box(95)
        print(f"   Box95 (10c!) broken={b6} coins={r.coins()} stars={r.stars()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 14. If < 100c, walk back to inner corner of y=5284 deck -> Ramp y=5191 -> y=5396 -> Rot7 -> Rot6 -> y=6011 -> Box107 (-780, 6316, -1020) (+10c!)
    if ok and r.coins() < 100:
        r.walk_to(1450, 1450, tol=160, max_f=140, min_y=5150)
        print(f"14a0. Inner y=5284: pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
        for name, tx, tz, ty in [
            ("14a. Ramp y=5191", 1365, 142, 5191),
            ("14b. Ramp y=5396", 1315, -544, 5396),
            ("14c. Rot7", 1063, -744, 5562),
            ("14d. Rot6", 780, -1027, 5767),
            ("14e. Deck y=6011 E", 343, -1339, 6011),
            ("14f. Deck y=6011 W", -623, -1079, 6011),
        ]:
            s_try = r.snap()
            ok = r.walk_to(tx, tz, tol=180, max_f=90, min_y=ty - 250)
            if not ok:
                r.restore(s_try)
                ok = r.jump_to(tx, tz, ty, tol=300, y_tol=220, modes=["longjump", "jump", "sideflip", "backflip"])
            print(f"{name}: ok={ok} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
            if not ok: break
        if ok:
            b7 = r.break_box(107, sweep_radius=650)
            print(f"   Box107 (10c!) broken={b7} coins={r.coins()} stars={r.stars()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")

    # 15. Wait for 100c star (bhv=0x7f7650 = bhvSpawnedStarNoLevelExit) to spawn and grab it FIRST (98 -> 99*)!
    if ok and r.coins() >= 100 and r.stars() == 98:
        star_slot = None
        for wait_f in range(120):
            for i in range(240):
                off = r.POOL + i * OBJECT_SIZE
                if not (read_i16(r.base, off + OBJ_activeFlags) & 1):
                    continue
                if read_u32(r.base, off + OBJ_behavior) == 0x7f7650:
                    star_slot = i
                    break
            if star_slot is not None and read_u32(r.base, r.POOL + star_slot * OBJECT_SIZE + 304) == 0x00001000:
                break
            r.step(GamePad(0, 0, 0))
        if star_slot is not None:
            sx, sy, sz = r.obj_pos(star_slot)
            print(f"15. Found 100c star slot={star_slot} at ({sx:.1f},{sy:.1f},{sz:.1f}) itype={read_u32(r.base, r.POOL+star_slot*OBJECT_SIZE+304):#x}, Mario={tuple(round(v,1) for v in r.pos())}")
            # Backflip straight up into the 100c star (+330u)!
            for _ in range(8):
                r.step(GamePad(Z_TRIG, 0, 0))
            for f in range(180):
                if r.stars() >= 99:
                    break
                sx, sy, sz = r.obj_pos(star_slot)
                mx, my, mz = r.pos()
                d = math.hypot(sx - mx, sz - mz)
                stx, sty = r.stick_to(sx, sz, 60 if d > 35 else 0)
                if r.grounded():
                    btn = Z_TRIG | A_BTN if (f % 30 >= 8) else Z_TRIG
                else:
                    btn = A_BTN if f % 30 < 24 else 0
                r.step(GamePad(btn, stx, sty))
            # Finish 100c star dance & dismiss the 100c dialog box with A!
            for df in range(240):
                if r.stars() >= 99 and r.grounded() and r.act() in (0x0c400201, 0x0c000203, 0x04000440):
                    break
                r.step(GamePad(A_BTN if df % 12 == 0 else 0, 0, 0))
            print(f"   AFTER 100c STAR: stars={r.stars()} coins={r.coins()} pos={tuple(round(v,1) for v in r.pos())} act={r.act():#x} f=+{len(r.pads)}")

    if r.stars() >= 99:
        hdr, base_pads = load_m64("runs/coin100_ttc_jp_65c_y0.m64")
        save_m64("runs/coin100_ttc_jp_99star.m64", hdr, base_pads + r.pads)
        print(f"SAVED runs/coin100_ttc_jp_99star.m64 ({len(base_pads) + len(r.pads)} frames)!")

        # 16. Drop y=6011 -> land ALIVE (4/8 HP!) on y=-19 ring (-406, -19, 1674) -> hop West around y=-19 -> S2 (-1850, 300, -950) -> 100* -> 6.2!
        s2x, s2y, s2z = -1850.0, 300.0, -950.0
        hit_comp = False
        for f in range(220):
            mx, my, mz = r.pos()
            stx, sty = r.stick_to(-1050.0, -790.0, 65 if math.hypot(-1050-mx, -790-mz) > 60 else 15)
            r.step(GamePad(0, stx, sty))
            if r.grounded() and 3750 < my < 3950:
                break
        r.wait_grounded(50)
        print(f"  16b. Landed on y=-19 ring: pos={tuple(round(v,1) for v in r.pos())} hp={read_i16(r.base, r.M + 174):#x} act={r.act():#x}")
        # Hop around the verified y=-19 static ring (East -> North -> NW) to S2 (-1850, 300, -950)!
        ok_ring = True
        for nm, wx, wz, wy in [
            ("16c1. South y=-19", -131, 1825, -19),
            ("16c2. SE1 y=-19", 520, 1500, -19),
            ("16c3. SE2 y=-19", 1240, 840, -19),
            ("16c4. East y=-19", 1601, 288, -19),
            ("16c5. Cog35 y=-19", 1050, -1037, -19),
            ("16c5b. NE y=-19", 250, -1600, -19),
            ("16c6. North y=-19", -131, -1708, -19),
            ("16c6b. NNW y=-19", -550, -1450, -19),
            ("16c7. NW y=-19", -742, -620, -19),
            ("16e. Mid y=-71", -1091, -1022, -71),
            ("16f. S2 ledge y=-19", -1746, -1051, -19),
        ]:
            s_try = r.snap()
            ok_ring = r.walk_to(wx, wz, tol=180, max_f=110, min_y=-160)
            if not ok_ring:
                r.restore(s_try)
                ok_ring = r.jump_to(wx, wz, wy, tol=280, y_tol=260, modes=["longjump", "jump", "sideflip"])
            print(f"  {nm}: ok={ok_ring} pos={tuple(round(v,1) for v in r.pos())}")
            if not ok_ring:
                break
        if ok_ring:
            for _ in range(8):
                r.step(GamePad(Z_TRIG, 0, 0))
            for f in range(180):
                if r.stars() >= 100:
                    hit_comp = True
                    break
                mx, my, mz = r.pos()
                d = math.hypot(s2x - mx, s2z - mz)
                stx, sty = r.stick_to(s2x, s2z, 65 if d > 35 else 0)
                if r.grounded():
                    btn = Z_TRIG | A_BTN if (f % 30 >= 8) else Z_TRIG
                else:
                    btn = A_BTN if f % 30 < 24 else 0
                r.step(GamePad(btn, stx, sty))
        hit_s5 = hit_comp
        if hit_s5:
            print(f"16. S5 COLLECTED!! stars={r.stars()} pos={tuple(round(v,1) for v in r.pos())} f=+{len(r.pads)}")
            # Step until back in 6.2 Castle Upstairs grounded ACT_IDLE!
            lvl_addr = JP["gCurrLevelNum"]
            area_addr = JP["gCurrAreaIndex"]
            for f in range(600):
                lvl = read_i16(r.base, lvl_addr)
                area = read_i16(r.base, area_addr)
                btn = A_BTN if (f % 15 == 0) else 0
                r.step(GamePad(btn, 0, 0))
                if lvl == 6 and area == 2 and r.act() == 0x0c400201:
                    break
            lvl = read_i16(r.base, lvl_addr)
            area = read_i16(r.base, area_addr)
            print(f"17. EXIT STATE: lvl={lvl}.{area} stars={r.stars()} pos={tuple(round(v,1) for v in r.pos())} act={r.act():#x} total_f={len(base_pads) + len(r.pads)}")
            save_m64("runs/coin100_ttc_jp_100star.m64", hdr, base_pads + r.pads)
            print(f"SAVED runs/coin100_ttc_jp_100star.m64 ({len(base_pads) + len(r.pads)} frames)!")
        else:
            print(f"16. S5 drop missed, last pos={tuple(round(v,1) for v in r.pos())} act={r.act():#x}")


if __name__ == "__main__":
    test_stage1()
