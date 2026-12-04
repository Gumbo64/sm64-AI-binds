import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 700):
    if i < JP_L22A1:
        g.step_game(p53[i])
    else:
        r = i - JP_L22A1
        if 264 <= r <= 382:
            g.step_game(GamePad(*lk["pads"][r - 264]))
        else:
            g.step_game(pus[US_L22A1 + r])
st700 = jp_gen.copy(g)
print(f"At r=699 end: c={sj.coins} pos={tuple(round(v,2) for v in sj.pos)} act={sj.action:#x}")

# Scan single-frame stick nudges in r=700..782 for clean L22A2 Volcano entry at r=1359 with MAX coins!
hits = []
for rn in range(700, 783):
    o = pus[US_L22A1 + rn]
    for dsx, dsy in [(1,0), (-1,0), (0,1), (0,-1), (2,0), (-2,0), (0,2), (0,-2)]:
        nx = max(-128, min(127, o.stick_x + dsx))
        ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st700, g); sj.refresh_base()
        for r in range(700, 1360):
            p = GamePad(o.button, nx, ny) if r == rn else pus[US_L22A1 + r]
            g.step_game(p)
            if r == 785 and sj.level != 22: break
            if r == 900 and sj.level != 22: break
        if sj.level == 22 and sj.area == 2:
            hits.append((sj.coins, rn, dsx, dsy, tuple(round(v,1) for v in sj.pos)))
hits.sort(reverse=True)
print(f"Found {len(hits)} clean +0f L22A2 Volcano entries! Top 15:")
for h in hits[:15]:
    print(" ", h)

if hits:
    best_c, rn, dsx, dsy, _ = hits[0]
    # Print coin diff log vs US for best hit!
    us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
    gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
    for i in range(US_L22A1): gu.step_game(pus[i])
    g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
    for i in range(JP_L22A1): g2.step_game(p53[i])
    print(f"\n=== COIN DIFF LOG FOR BEST +0f ENTRY (rn={rn} d=({dsx},{dsy}) coins={best_c}) ===")
    pjc = 0; puc = 0
    for r in range(1360):
        if 264 <= r <= 382: pj = GamePad(*lk["pads"][r - 264])
        elif r == rn:
            o = pus[US_L22A1 + r]
            pj = GamePad(o.button, o.stick_x + dsx, o.stick_y + dsy)
        else: pj = pus[US_L22A1 + r]
        g2.step_game(pj); gu.step_game(pus[US_L22A1 + r])
        dj = sj2.coins - pjc; du = su.coins - puc
        if dj != du:
            d = math.sqrt(sum((a-b)**2 for a,b in zip(sj2.pos, su.pos)))
            print(f"  r={r:4d}: JP {pjc:2d}->{sj2.coins:2d} ({dj:+d}) | US {puc:2d}->{su.coins:2d} ({du:+d}) | d={d:5.2f}")
        pjc = sj2.coins; puc = su.coins
    print(f"Final: JP L{sj2.level}A{sj2.area} coins={sj2.coins} (US={su.coins}) pos={tuple(round(v,1) for v in sj2.pos)}")
