#!/usr/bin/env python3
"""Build v062_c57_ckpt.m64 (exact chain/v061.m64 prefix, df=+1f 0x928f, c=57 after Clam coins!)
so atlas_search --guide-m64 7310M.m64 finishes V062 JRB:100c+S4 cleanly and then we append verbatim V063 (+0f)!
"""
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(77470): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, 77470, gj, up, jp_pads_out=[], jp_gen=jg)
    while ls0.u_idx < 77629: ls0.step_once()
    pre_wake = list(ls0.jp_pads)

    # Wait 1 frame on L6A1 wakeup -> 0x928f (df=+1f, gt%2==0 -> 3/3 at Box #1, 56/57 at Clam!)
    w_pads = [GamePad(0, 0, 0)]
    for p in w_pads: gj.step_game(p)
    # Steer into JRB painting cleanly!
    st_pads = []; jumped = False
    for k in range(34):
        if sj.action == 0x1300: break
        dx = 4340.0 - sj.pos[0]; dz = -230.0 - sj.pos[2]
        cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
        cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
        rel = math.atan2(dx, dz) - cy
        sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
        sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
        btn = 0
        if sj.pos[0] > 4100.0 and sj.pos[1] < 312.0 and not jumped:
            if sj.fvel > 12.0 and k >= 1: btn = 0x2000; jumped = True
            else: btn = 0x8000
        elif jumped and sj.action == 0x4808459: btn = 0x8000
        elif sj.pos[0] > 4170.0 and sj.pos[1] < 312.0: btn = 0x8000
        p = GamePad(btn, sx, sy); gj.step_game(p); st_pads.append(p)
    for _ in range(95):
        p = GamePad(0, 0, 0); gj.step_game(p); st_pads.append(p)
        if sj.level == 12: break
    assert sj.level == 12 and sj.area == 2
    w_act = 0 if ((sj.gt + 44) & 1) == 0 else 1
    pa = [GamePad(0, 0, 0)] * 15 + [GamePad(0, 127, 0)] + [GamePad(0, 0, 0)] * (10 + w_act)
    for p in pa: gj.step_game(p)
    for k in range(30):
        p = GamePad(0x8000 if k == 0 else 0, 0, 0); gj.step_game(p); pa.append(p)
        if sj.level == 12 and sj.area == 1: break
    print(f"JRB entry: rng={sj.rng:#06x} gt={sj.gt} (gt%2={sj.gt&1})", flush=True)

    # Replay up[77767..78415] -> c=56!
    jrb_p = [up[f] for f in range(77767, 78415)]
    for p in jrb_p: gj.step_game(p)
    print(f"At u=78415: c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
    assert sj.coins == 56

    # Steer directly to the remaining Clam coin -> c=57!
    grab_pads = []
    for k in range(80):
        if sj.coins >= 57:
            print(f"Grabbed coin #57 at +{k}f! c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
            break
        pool = sj.A["gObjectPool"]
        bd = 2000.0; bp = None
        for sl in range(240):
            oa = pool + sl * 0x260
            if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
            if jc.read_u32(sj.base, oa + 0x130) != 0x10: continue
            ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
            oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
            oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
            d = math.dist(sj.pos, (ox, oy, oz))
            if d < bd: bd = d; bp = (ox, oy, oz)
        assert bp is not None
        dx, dz = bp[0] - sj.pos[0], bp[2] - sj.pos[2]
        cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
        cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
        rel = math.atan2(dx, dz) - cy
        sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
        sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
        p = GamePad(0, sx, sy); gj.step_game(p); grab_pads.append(p)
    assert sj.coins == 57
    full = list(v61) + pre_wake + w_pads + st_pads + pa + jrb_p + grab_pads
    out = OUT_TOOLS / "v062_c57_ckpt.m64"
    jc.save_m64(str(out), hdr61, full)
    print(f"Saved {out.name}! len={len(full)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)


if __name__ == "__main__":
    main()
