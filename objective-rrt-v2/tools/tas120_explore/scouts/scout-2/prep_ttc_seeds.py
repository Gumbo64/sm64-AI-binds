#!/usr/bin/env python3
"""Prepare clean JP Castle Upstairs clock-face seed and verify TTC clock speeds & stars."""
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT = os.path.join(ROOT, "tools/tas120_explore/scouts/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

SRC = os.path.join(ROOT, "runs/coin100_ttc_jp_stopped_seed.m64")

def main():
    hdr, pads = jc.load_m64(SRC)
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    game = gen.create_game()
    sj = jc.FastState(game, jc.JP)

    # Fast-forward to frame 142230 (just before exit from V100 TTC S3 into L6 A2)
    for i in range(142230):
        game.step_game(pads[i])
    sj.refresh_base()

    hub_ctrl_frame = None
    for i in range(142230, len(pads)):
        game.step_game(pads[i])
        f = i + 1
        act = sj.action
        lv = sj.level
        if lv == 6 and sj.area == 2 and f in range(142234, 142640, 15) or (lv == 6 and hub_ctrl_frame is None and (act & 0x00000800) == 0 and act in (0x0C400201, 0x04000440, 0x04000443)):
            print(f"f={f} L{lv}A{sj.area} ttc_spd={sj.ttc_speed} stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)} act={hex(act)} gt={sj.gt} rng={hex(sj.rng)}")
            if hub_ctrl_frame is None and act in (0x0C400201, 0x04000440, 0x04000443):
                hub_ctrl_frame = f

    print(f"Found hub_ctrl_frame={hub_ctrl_frame}")
    # Check save file TTC course star flags (course 14 -> index 13 in courseStars[15])
    # In JP save buffer, gSaveBuffer.files[0][0].courseStars is at offset 0x0C + 13
    # Let's just print hub_ctrl_frame and save a clean hub seed!
    if hub_ctrl_frame:
        out_hub = os.path.join(SCOUT, "seed_jp_hub_ttc_clock.m64")
        jc.save_m64(out_hub, hdr, pads[:hub_ctrl_frame])
        print(f"Saved {out_hub} ({hub_ctrl_frame}f)")

    # Also save SLOW (ttc_speed=0) entry seed from SRC
    out_slow = os.path.join(SCOUT, "seed_jp_ttc_slow0.m64")
    jc.save_m64(out_slow, hdr, pads)
    print(f"Saved {out_slow} ({len(pads)}f, ttc_spd={sj.ttc_speed})")

    # Check TTC object positions after 30 frames of neutral in SLOW (ttc_speed=0)
    # Wait: let's also read courseStars byte from gSaveBuffer if we have its address
    print("JP symbols matching Save:", [k for k in jc.JP.keys() if "Save" in k or "save" in k or "Course" in k])

if __name__ == "__main__":
    main()
