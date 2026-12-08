#!/usr/bin/env python3
"""Solve V059 SSL:S4 (Eyerok, u=74376..75884 = 1509f in US 7310M) on JP:
- Unlock JP's ~-70f Eyerok intro + death dialog save!
- Exact reconvergence onto 7310M across the Family-A rel=577 (+19.3u) Eyerok intro dialog offset
  using 1f brake lookahead + 12D ES post-dialog bridge!
- Verify BOTH:
  (A) From tools/jp_port/chain/v058.m64 (117,293f prefix match; note cs_ssl=0x5f already has S4 bit)
  (B) From runs/old_star_opt/tas120-explorer/v057_opt.m64 + verbatim V058 (SSL:S2 -> 64* cs_ssl=0x77, S4 UNCOLLECTED -> 65* cs_ssl=0x7f!)
"""
import math
import random
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def diag_v059():
    _, us_pads = jc.load_m64(jc.US_M64)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    # 1. Inspect US V059 exact boundaries (L6A3 -> L8A1 -> L8A2 Eyerok -> L6A3)
    gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(74250):
        gu.step_game(us_pads[f])
    u_start = None
    u_end = None
    prev_dlg = -1
    prev_lv = (su.level, su.area)
    for f in range(74250, 76050):
        gu.step_game(us_pads[f])
        if u_start is None and su.level == 6 and su.area == 3 and su.action == 0x1926 and f >= 74300:
            u_start = f
        if (su.level, su.area) != prev_lv:
            print(f"  US zone change f={f}: {prev_lv} -> {(su.level, su.area)} st={su.stars} act={su.action:#x} pos={tuple(round(x,1) for x in su.pos)}", flush=True)
            prev_lv = (su.level, su.area)
        if su.dialog != prev_dlg:
            print(f"  US dialog f={f}: {prev_dlg} -> {su.dialog} lv={su.level}.{su.area} act={su.action:#x} pos={tuple(round(x,1) for x in su.pos)}", flush=True)
            prev_dlg = su.dialog
        if u_start is not None and f > u_start + 500 and su.level == 6 and su.area == 3 and su.action == 0x1926 and u_end is None:
            u_end = f
            print(f"  US V059 END f={f} (dur={f - u_start}f, st={su.stars}, ssl={su.course_stars[7]:#04x})", flush=True)
            break
    print(f"US V059: u_start={u_start} u_end={u_end} dur={u_end - u_start if u_end and u_start else -1}", flush=True)

    # 2. Test verbatim LockstepSession from chain/v058.m64!
    jp_hdr, v58_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v058.m64"))
    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v58_pads: gj.step_game(p)
    gu2 = us_gen.create_game(); su2 = jc.FastState(gu2, jc.US)
    for f in range(u_start): gu2.step_game(us_pads[f])
    print(f"JP v58 start: f={len(v58_pads)} lv={sj.level}.{sj.area} st={sj.stars} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} ssl={sj.course_stars[7]:#04x}", flush=True)
    print(f"US u_start={u_start}: lv={su2.level}.{su2.area} st={su2.stars} act={su2.action:#x} pos={tuple(round(x,1) for x in su2.pos)} ssl={su2.course_stars[7]:#04x}", flush=True)

    ls = jc.LockstepSession(gu2, u_start, gj, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for step_i in range(1800):
        ls.step_once()
        if step_i % 100 == 0 or (sj.level == 8 and sj.area == 2 and (step_i % 25 == 0 or sj.dialog != -1)):
            dp = math.dist(su2.pos, sj.pos) if (su2.level, su2.area) == (sj.level, sj.area) else -1
            if step_i % 50 == 0 or dp > 5.0:
                print(f"  step={step_i:4d} u={ls.u_idx} j=+{len(ls.jp_pads):4d} (df={len(ls.jp_pads)-(ls.u_idx-u_start):+4d}) lv=({su2.level}.{su2.area},{sj.level}.{sj.area}) dp={dp:6.1f} dlg=({su2.dialog},{sj.dialog}) act=({su2.action:#x},{sj.action:#x})", flush=True)
                if dp > 150.0:
                    break
        if step_i > 500 and sj.level == 6 and sj.area == 3 and sj.action == 0x1926:
            print(f"*** LOCKSTEP ALREADY FINISHED V059!! dur={len(ls.jp_pads)} vs US {u_end-u_start} -> d={len(ls.jp_pads)-(u_end-u_start):+d}f ***", flush=True)
            break


if __name__ == "__main__":
    diag_v059()
