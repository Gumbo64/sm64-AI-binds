#!/usr/bin/env python3
"""Scripted closed-loop RR blue-coin wall-kick climb (JP), coin100-runner.

Mirrors the 7310M US route (visit #94): press the RR blue coin switch at
(-6930,-1791,521), wall-kick up the shaft between x~-6727 / x~-7116 (z~30..120)
to y~1600 and sweep the 5 hidden blue coins at y=1700, x=-6500..-5300.

Usage:
  python tools/coin100_rr_bluekick.py <in.m64> <start_frame> <out.m64> [--max 320]
"""
import argparse
import ctypes
import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from jp_core import (JP, MARIO_numCoins, MARIO_pos, MARIO_action, MARIO_faceAngle, MARIO_forwardVel,
                     _base_ptr, load_m64, save_m64, dump_mutable, restore_mutable)
from sm64_binds import SM64GameGenerator, GamePad

A_BTN, B_BTN, Z_TRIG = 0x8000, 0x4000, 0x2000
ACT_AIR_HIT_WALL = 0x000008A7
ACT_WALL_KICK_AIR = 0x03000886
WASM = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
BLUE_ROW = [-6500.0, -6200.0, -5900.0, -5600.0, -5300.0]


class Sim:
    def __init__(self):
        self.gen = SM64GameGenerator(open(WASM, "rb").read())
        self.g = self.gen.create_game()
        self.p = _base_ptr(self.g)

    def s16(self, a): return ctypes.c_int16.from_address(self.p + a).value
    def u32(self, a): return ctypes.c_uint32.from_address(self.p + a).value
    def f32(self, a): return ctypes.c_float.from_address(self.p + a).value

    @property
    def M(self): return JP["gMarioStates"]
    def pos(self): return (self.f32(self.M + MARIO_pos), self.f32(self.M + MARIO_pos + 4), self.f32(self.M + MARIO_pos + 8))
    def act(self): return self.u32(self.M + MARIO_action)
    def yaw(self): return self.s16(self.M + MARIO_faceAngle + 2)
    def fv(self): return self.f32(self.M + MARIO_forwardVel)
    def coins(self): return self.s16(self.M + MARIO_numCoins)
    def intended_yaw(self): return self.s16(self.M + 0x24)

    def cam_yaw(self):
        ptr = self.u32(JP["gCamera"])
        return self.s16(ptr + 2) if 0 < ptr < 0x4000000 else self.s16(JP["gLakituState"] + 124)

    def stick_for(self, world_yaw_s16, mag=80):
        rel = (world_yaw_s16 - self.cam_yaw()) * math.pi / 32768.0
        sx = int(round(mag * math.sin(rel)))
        sy = int(round(-mag * math.cos(rel)))
        return max(-80, min(80, sx)), max(-80, min(80, sy))

    def step(self, pad):
        self.g.step_game(pad)

    def snap(self): return dump_mutable(self.gen, self.g)
    def load(self, s): restore_mutable(self.gen, self.g, s)


def yaw_to(src, dst):
    return int(round(math.atan2(dst[0] - src[0], dst[2] - src[2]) * 32768.0 / math.pi))


def run(sim, max_frames, kick_dir_first=0x4000, approach=(-7150.0, 200.0), verbose=False, lj_x=-6990.0, aim=(-6650.0, 20.0)):
    """Closed-loop controller. Returns (pads, log)."""
    pads, log = [], []
    phase = "approach"
    prev_a = False
    kicks = 0
    lj_step = 0
    land_k = None
    jump_hold = 0
    for k in range(max_frames):
        x, y, z = sim.pos()
        act = sim.act()
        btn, sx, sy = 0, 0, 0
        if phase == "approach":
            tgt = (approach[0], y, approach[1])
            d = math.hypot(tgt[0] - x, tgt[2] - z)
            if d < 70:
                phase = "run"
            else:
                sx, sy = sim.stick_for(yaw_to((x, y, z), tgt))
        if phase == "run":
            sx, sy = sim.stick_for(yaw_to((x, y, z), (aim[0], y, aim[1])))
            if x > lj_x and (act & 0x800) == 0:
                if lj_step == 0 and sim.fv() > 18:
                    btn |= Z_TRIG
                    lj_step = 1
                elif lj_step == 1:
                    btn |= A_BTN | Z_TRIG
                    lj_step = 2
                    phase = "air"
        elif phase == "air":
            # Hold A during wall-kick ascent (ACT_FLAG_CONTROL_JUMP_HEIGHT cuts vy/4 if A released while vy>20);
            # on ACT_AIR_HIT_WALL release A for one frame, then press it again (actionTimer <= 2 window).
            if act == ACT_AIR_HIT_WALL:
                if prev_a:
                    btn = 0
                else:
                    btn |= A_BTN
                    kicks += 1
            elif act == 0x0800034B:  # ACT_LEDGE_GRAB -> fast climb
                if not prev_a:
                    btn |= A_BTN
                sx, sy = sim.stick_for(0x4000)
            else:
                btn |= A_BTN
                sx, sy = sim.stick_for(sim.yaw())
            if y > 1420 and x > -6690 and (act & 0x800) == 0 and act != 0x0800034B:
                phase = "row"
                land_k = k
        elif phase == "row":
            sx, sy = sim.stick_for(yaw_to((x, y, z), (-5000.0, y, 0.0)))
            on_ground = (act & 0x800) == 0
            if on_ground:
                if land_k is None:
                    land_k = k
                ahead = [c for c in BLUE_ROW if c - x > 60]
                if ahead and ahead[0] - x < 330 and k - land_k >= 6 and not prev_a and y < 1560:
                    btn |= A_BTN
                    jump_hold = 8
            else:
                land_k = None
            if jump_hold > 0 and not (btn & A_BTN):
                btn |= A_BTN
            jump_hold = max(0, jump_hold - 1)
            if x > -5180:
                phase = "done"
        if phase == "done":
            pads.append(GamePad(0, 0, 0)); sim.step(pads[-1])
            log.append((k, phase, sim.pos(), sim.act(), sim.coins()))
            break
        pad = GamePad(btn, sx, sy)
        pads.append(pad)
        sim.step(pad)
        prev_a = bool(btn & A_BTN)
        log.append((k, phase, sim.pos(), sim.act(), sim.coins(), kicks))
        if verbose and (k % 4 == 0):
            p = sim.pos()
            print(f"  k={k:3d} {phase:8s} pos=({p[0]:.0f},{p[1]:.0f},{p[2]:.0f}) act=0x{sim.act():08x} fv={sim.fv():.1f} coins={sim.coins()} kicks={kicks}")
    return pads, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("start", type=int)
    ap.add_argument("out")
    ap.add_argument("--max", type=int, default=320)
    ap.add_argument("--ax", type=float, default=-7150.0)
    ap.add_argument("--az", type=float, default=200.0)
    ap.add_argument("--ljx", type=float, default=-6990.0)
    ap.add_argument("--aimz", type=float, default=20.0)
    a = ap.parse_args()
    hdr, inp = load_m64(a.inp)
    sim = Sim()
    for x in inp[:a.start]:
        sim.step(x)
    c0 = sim.coins()
    print(f"start f={a.start} coins={c0} pos={tuple(round(v) for v in sim.pos())} act=0x{sim.act():08x}")
    pads, log = run(sim, a.max, approach=(a.ax, a.az), verbose=True, lj_x=a.ljx, aim=(-6650.0, a.aimz))
    print(f"end coins={sim.coins()} (+{sim.coins() - c0}) pos={tuple(round(v) for v in sim.pos())} frames={len(pads)}")
    save_m64(a.out, hdr, inp[:a.start] + pads)
    print("saved", a.out, len(inp[:a.start]) + len(pads))


if __name__ == "__main__":
    main()
