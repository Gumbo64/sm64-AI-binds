import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
states = {}
for k in range(136):
    if k >= 127: states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Note: In diag_tjdive, from k=130 holding (-116, -52) gave yaw=-12255 -> FREEFALL_LAND at t=7 (666.8, 3774.5)!
# Even better: tune the exact stick (sx, sy) to get yaw in [-12020..-11900] (exact sweetspot!)
# Let's check what (sx, sy) produces yaw in [-12050..-11850] when lakitu_yaw == 0!
# Remember: SM64 atan2s(-sy, sx) -> for yaw=-11960: sx=-115, sy=-56 etc.
cand_sticks = []
for sx in range(-127, -100, 2):
    for sy in range(-70, -45, 2):
        if sx*sx + sy*sy < 110*110: continue
        # Approximate intendedYaw = atan2(sx, -sy)
        y_est = int(round(math.atan2(sx, -sy) * 32768.0 / math.pi))
        if -12150 <= y_est <= -11800:
            cand_sticks.append((sx, sy, y_est))
# Deduplicate by y_est bucket
seen = set(); sticks = []
for sx, sy, ye in sorted(cand_sticks, key=lambda x: x[2]):
    b = ye // 30
    if b not in seen:
        seen.add(b); sticks.append((sx, sy, ye))
print(f"Testing {len(sticks)} exact sweetspot sticks (yaw -12150..-11800)")

hits = []
for k0 in (129, 130, 131, 132):
    for sx0, sy0, ye in sticks:
        jp_gen.copy_to(states[k0], g); sj.refresh_base()
        seq = []
        # Step until ACT_FREEFALL_LAND (0x4000471) over the hole seam!
        ffl_frames = []
        for t in range(14):
            p = GamePad(0, sx0, sy0); g.step_game(p); seq.append(p)
            if sj.action == 0x04000471 and abs(sj.pos[1] - (-1116.0)) < 1.0:
                ffl_frames.append((len(seq), jp_gen.copy(g), sj.pos, sj.yaw, sj.fvel))
        for flen, st_ffl, fpos, fyaw, ffv in ffl_frames:
            # Launch ACT_DOUBLE_JUMP from ACT_FREEFALL_LAND!
            for mag_dj in (127, 90, 50, 0, -50, -90, -127):
                for hold_a in (0, 1, 2):
                    jp_gen.copy_to(st_ffl, g); sj.refresh_base()
                    seq2 = list(seq[:flen])
                    # Press A for ACT_DOUBLE_JUMP!
                    p = GamePad(0x8000, sx0, sy0); g.step_game(p); seq2.append(p)
                    if sj.action != 0x03000881: continue
                    # Short hop DOUBLE_JUMP
                    for f in range(25):
                        if sj.action != 0x03000881: break
                        btn = 0x8000 if f < hold_a else 0
                        if mag_dj >= 0:
                            ax, ay = int(round(sx0 * mag_dj / 127.0)), int(round(sy0 * mag_dj / 127.0))
                        else:
                            ax, ay = int(round(-sx0 * (-mag_dj) / 127.0)), int(round(-sy0 * (-mag_dj) / 127.0))
                        p = GamePad(btn, max(-128,min(127,ax)), max(-128,min(127,ay)))
                        g.step_game(p); seq2.append(p)
                    if sj.action != 0x04000472: continue
                    px, py, pz = sj.pos
                    if abs(py - (-1116.0)) > 1.0 or sj.fvel <= 20.5: continue
                    if not (425 <= px <= 465 and 3855 <= pz <= 3929.5): continue
                    # TRIPLE_JUMP -> FRAME-1 DIVE!!
                    st_djl = jp_gen.copy(g)
                    for wl in (0, 1):
                        jp_gen.copy_to(st_djl, g); sj.refresh_base()
                        seq3 = list(seq2)
                        for _ in range(wl):
                            p = GamePad(0, sx0, sy0); g.step_game(p); seq3.append(p)
                        if sj.action != 0x04000472: continue
                        p = GamePad(0x8000, sx0, sy0); g.step_game(p); seq3.append(p)
                        if sj.action != 0x01000882: continue
                        # Frame 1: Press B (0xc000) -> ACT_DIVE!
                        p = GamePad(0xc000, sx0, sy0); g.step_game(p); seq3.append(p)
                        if sj.action != 0x0188088a: continue
                        for f in range(42):
                            p = GamePad(0x8000, sx0, sy0); g.step_game(p); seq3.append(p)
                            pos = sj.pos
                            fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                            if pos[0] <= -1200 and fh > -1200 and pos[1] <= fh + 5:
                                k_arr = k0 + len(seq3)
                                hits.append((k_arr, k0, (sx0, sy0), fyaw, flen, mag_dj, hold_a, wl, (round(px,1), round(pz,1)), (round(pos[0],1), round(pos[1],1), round(pos[2],1)), hex(sj.action), round(sj.fvel,1), [(q.button, q.stick_x, q.stick_y) for q in seq3]))
                                if len(hits) <= 8 or k_arr < min(h[0] for h in hits[:-1]):
                                    print(f"  *** JACKPOT!! k_arr={k_arr} (US=210, {k_arr-210:+d}f!!) djl=({px:.1f},{pz:.1f}) yaw={fyaw} land={hits[-1][9]} act={hits[-1][10]} fv={hits[-1][11]} ***")
                                break
                            if pos[1] < -1280 or sj.action == 0x10208b0: break

print(f"\nTotal REAL GAMEPAD hits: {len(hits)}")
if hits:
    hits.sort(key=lambda x: x[0])
    print("FASTEST:", hits[0][:12])
    print("LATEST:", hits[-1][:12])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_tjdive_hits.json", "w") as fp:
        json.dump({
            "fastest": {"k0": hits[0][1], "k_arr": hits[0][0], "meta": list(hits[0][2:12]), "pads": hits[0][12]},
            "latest": {"k0": hits[-1][1], "k_arr": hits[-1][0], "meta": list(hits[-1][2:12]), "pads": hits[-1][12]},
        }, fp)
