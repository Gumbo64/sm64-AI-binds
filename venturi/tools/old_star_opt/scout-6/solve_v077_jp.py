#!/usr/bin/env python3
"""Solve JP V077 (THI:100c+S3) exact-RNG port from US 7310M!"""
import sys, struct, math, json
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

US_START = 94300
US_END = 96895
PAD_N = jc.GamePad(0, 0, 0)
PAD_A = jc.GamePad(0x8000, 0, 0)
PAD_B = jc.GamePad(0x4000, 0, 0)

def main():
    _, us_pads = jc.load_m64(jc.US_M64)
    v77 = us_pads[US_START:US_END]

    # Get US target states at k=1599, 1600, 1625, 2172, 2253, 2440, 2461
    gu = jc.SM64GameGenerator.from_file(jc.US_ROM).create_game()
    su = jc.FastState(gu, jc.US)
    for p in us_pads[:US_START]:
        gu.step_game(p)
    us_ref = {}
    for k, p in enumerate(v77):
        gu.step_game(p)
        if k in (1575, 1599, 1600, 1620, 1625, 1650, 1700, 2172, 2253, 2440, 2461):
            us_ref[k] = (su.action, su.pos, su.fvel, su.yaw, su.lakitu_yaw, su.coins, su.rng)
    for k in (1599, 1600, 1620, 1625):
        a, pos, fv, y, ly, c, r = us_ref[k]
        print(f"US ref k={k}: act={a:#x} pos={[round(x,2) for x in pos]} fvel={fv:.2f} yaw={y} lky={ly} rng={r:#06x}")

    # Prepare JP state right after Dialog 9 exits
    gen_j = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    gj = gen_j.create_game()
    sj = jc.FastState(gj, jc.JP)
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    for p in p76:
        gj.step_game(p)
    jc.write_bytes(gj, jc.JP["gRandomSeed16"], struct.pack("<H", 0x3f98))
    jc.write_bytes(gj, jc.JP["gSaveBuffer"] + jc.SAVE_FILE_COURSE_STARS + 12, bytes([0x03]))

    # Step 0..1570 with US pads, then neutral until NPC dialog exits
    prefix_pads = []
    for k in range(1570):
        gj.step_game(v77[k])
        prefix_pads.append(v77[k])
    while sj.action == 0x20001306:
        gj.step_game(PAD_N)
        prefix_pads.append(PAD_N)
    print(f"JP post-Dialog9 @ len={len(prefix_pads)}: act={sj.action:#x} pos={[round(x,2) for x in sj.pos]} fvel={sj.fvel:.2f} yaw={sj.yaw} lky={sj.lakitu_yaw} rng={sj.rng:#06x}")
    snap_d9 = jc.dump_mutable(gen_j, gj)

    # Notice: if we keep v77[1576:1600] (24f), we land at [-3231.8, -511.0, 2762.0] instead of [-3187.9, -511.0, 2761.8] (+43.9 units too far -X!).
    # Wait: why not just dial down stick on a few frames of 1576..1599 (or adjust 1578..1587 air-drag / 1592..1599 walk) to land EXACTLY on [-3187.9, -511.0, 2761.8] with yaw=25912?!
    # Even better: check what happens on US at k=1600..1625 first:
    tx, ty, tz = us_ref[1600][1]
    tyaw = us_ref[1600][3]
    tlky = us_ref[1600][4]

    # Simple coordinate-descent / beam over the 24 frames v77[1576:1600] (or 23/24/25 frames)!
    # Actually at k=1578..1587 Mario is in long jump (airborne, stick changes fvel/angle smoothly!)
    # AND at k=1592..1599 Mario is walking (`ACT_WALKING`)!
    # Let's optimize (stick_x, stick_y) on frames 0..23 keeping exact US buttons on frames 0..23!
    best_pads = list(v77[1576:1600])
    def eval_seg(seg):
        jc.restore_mutable(gen_j, gj, snap_d9)
        for p in seg:
            gj.step_game(p)
        # Step k=1600 pad (v77[1600]) to check ground-pound / backflip state
        gj.step_game(v77[1600])
        dx = sj.pos[0] - tx
        dy = sj.pos[1] - ty
        dz = sj.pos[2] - tz
        dist = math.hypot(dx, dz) + abs(dy) * 5.0
        dyaw = ((sj.yaw - tyaw + 32768) % 65536) - 32768
        dlky = ((sj.lakitu_yaw - tlky + 32768) % 65536) - 32768
        act_pen = 0.0 if sj.action == us_ref[1600][0] else 1000.0
        return dist + abs(dyaw) * 0.002 + abs(dlky) * 0.0005 + act_pen, sj.pos, sj.yaw, sj.lakitu_yaw, sj.action, sj.rng

    score, pos, yaw, lky, act, rng = eval_seg(best_pads)
    print(f"Init 24f seg: score={score:.3f} pos={[round(x,2) for x in pos]} yaw={yaw} lky={lky} act={act:#x} rng={rng:#06x}")

    # Fast hill-climb on stick_x, stick_y of frames 0..23!
    for step_sz in (32, 16, 8, 4, 2, 1):
        improved = True
        iters = 0
        while improved and iters < 20:
            improved = False
            iters += 1
            for idx in range(len(best_pads)):
                orig = best_pads[idx]
                for dx_s, dy_s in ((step_sz,0),(-step_sz,0),(0,step_sz),(0,-step_sz),(step_sz,step_sz),(-step_sz,-step_sz),(step_sz,-step_sz),(-step_sz,step_sz)):
                    nx = max(-128, min(127, orig.stick_x + dx_s))
                    ny = max(-128, min(127, orig.stick_y + dy_s))
                    if nx == orig.stick_x and ny == orig.stick_y:
                        continue
                    best_pads[idx] = jc.GamePad(orig.button, nx, ny)
                    sc, p2, y2, l2, a2, r2 = eval_seg(best_pads)
                    if sc < score - 1e-6:
                        score, pos, yaw, lky, act, rng = sc, p2, y2, l2, a2, r2
                        orig = best_pads[idx]
                        improved = True
                    else:
                        best_pads[idx] = orig
    print(f"Optimized 24f seg: score={score:.4f} pos={[round(x,2) for x in pos]} yaw={yaw} (US {tyaw}) lky={lky} (US {tlky}) act={act:#x} rng={rng:#06x} (US {us_ref[1600][6]:#06x})")

    # Now replay v77[1600:] after best_pads and see how far we get!!
    jc.restore_mutable(gen_j, gj, snap_d9)
    for p in best_pads:
        gj.step_game(p)
    for k in range(1600, 2260):
        gj.step_game(v77[k])
        if k in (1600, 1620, 1625, 1650, 1700, 1800, 1900, 2000, 2100, 2170, 2172, 2173, 2174, 2175, 2192, 2222, 2253):
            print(f"  JP k={k:4d} act={sj.action:#010x} dlg={sj.dialog:3d} c={sj.coins:3d} pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x}")

if __name__ == "__main__":
    main()
