#!/usr/bin/env python3
"""Probe breaking obj[53] (beh 0x7f6e20, INTERACT_BREAKABLE 0x200 -> breakable box!) at (6022,-1722,-633)
from the post-[20] state on Flag Peninsula high ground. Reports coins gained and frames."""
import ctypes, math, pathlib, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F
from solve_v077_post_d9 import clean_gp_one

STATE = ROOT / "runs/old_star_opt/coin100-runner/v077_test_post20_state.m64"
gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
hdr, _ = S.load_m64(F.SEED_39F5)
if STATE.exists():
    _, inps = S.load_m64(STATE)
    g = gen.create_game()
    for p in inps:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, list(inps))
else:
    _, inps = S.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_hw_sub2500.m64")
    g = gen.create_game()
    for p in inps:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, list(inps))
    for wx, wz, flj in [(6000, -6100, True), (7250, -6180, False)]:
        run.walk_smart(wx, wz, tol=150, max_f=75, use_lj=flj)
    for gidx in (23, 20):
        if run.pos()[2] < -5400:
            run.walk_smart(7250, -5250, tol=160, max_f=35, use_lj=False)
        clean_gp_one(run, gidx, stop_dist=325.0, max_f=115)
    S.save_m64(STATE, hdr, run.inps)

ms = jc.JP["gMarioStates"]
mlen = run.g.memory.data_len(run.g.store)
snap = ctypes.string_at(run.b, mlen)
c0 = run.coins()
print(f"[STATE] r={len(run.inps)-F.ENTRY_39F5} c={c0} pos={[round(x) for x in run.pos()]}", flush=True)
A, B, Z = S.BTN_A, S.BTN_B, S.BTN_Z
BOX = (6022.0, -1722.0, -633.0)


def sim(wps, attack_dist, mode, horizon=200, trace=False):
    ctypes.memmove(run.b, snap, mlen)
    wi = 0
    broke_f = None
    for f in range(horizon):
        mx, my, mz = run.pos()
        info = run.obj_info(53)
        alive = info is not None and info[1] == 0x7f6e20
        if not alive and broke_f is None:
            broke_f = f
        if alive:
            # follow waypoints then box
            while wi < len(wps) and math.hypot(wps[wi][0] - mx, wps[wi][1] - mz) < 120:
                wi += 1
            tx, tz = wps[wi] if wi < len(wps) else (BOX[0], BOX[2])
        else:
            cs = run.find_objs(it=0x10, near=run.pos(), rad=900)
            if not cs:
                break
            cs.sort(key=lambda o: math.hypot(o[3] - mx, o[5] - mz))
            tx, tz = cs[0][3], cs[0][5]
        sx, sy = run.stick_toward(tx - mx, tz - mz, 127)
        btn = 0
        act = run.act()
        d = math.hypot(BOX[0] - mx, BOX[2] - mz)
        if alive and wi >= len(wps) and d < attack_dist and abs(my - BOX[1]) < 120 and (act & 0x800) == 0:
            btn = B if mode == "punch" else (A | B if mode == "dive" else B)
            if mode == "dive" and act == 0x04000440:
                btn = B  # running B = dive
        elif act == 0x0080023c:
            btn = A
        run.g.step_game(GamePad(btn, sx, sy))
        if trace and f % 4 == 0:
            print(f"   f={f} m={[round(x) for x in run.pos()]} act={run.act():#x} wi={wi} alive={alive} c={run.coins()}")
    return broke_f, jc.read_i16(run.b, ms + 0xa8) - c0, f


# Waypoint candidates: stay on high ground (y~-1535/-1734) and approach ledge (6140,-860) from the East/North-East
cands = {
    "direct": [],
    "via6400_-1500": [(6400, -1500)],
    "via6500_-1200": [(6500, -1200)],
    "via6300_-1100": [(6300, -1100)],
    "via6600_-1500_6250_-900": [(6600, -1500), (6250, -900)],
    "via6140_-860": [(6140, -860)],
    "via6800_-1600_6400_-900": [(6800, -1600), (6400, -900)],
}
if __name__ == "__main__":
  for name, wps in cands.items():
      for ad in (110, 160, 220):
          for mode in ("punch", "dive"):
              bf, dc, ff = sim(wps, ad, mode)
              print(f"{name:28s} ad={ad} {mode:5s} broke@{bf} +{dc}c end_f={ff}", flush=True)
