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
for k in range(138):
    if k >= 125: states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Also check if z0=3929 works for TJ -> Frame-1 DIVE!
print("=== Check z0=3929 sweetspot ===")
for x0 in range(425, 480, 5):
    for ys in (-12150, -12100, -12050, -12000, -11950):
        jp_gen.copy_to(states[134], g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        yr = ys * math.pi / 32768.0
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x0)
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
        ctypes.c_float.from_address(base + m + 0x48).value = 33.0 * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
        ctypes.c_float.from_address(base + m + 0x50).value = 33.0 * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = 33.0
        ctypes.c_int16.from_address(base + m + 0x2e).value = ys
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        for f in range(1, 40):
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            btn = 0xc000 if f == 1 else 0x8000
            g.step_game(GamePad(btn, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5:
                print(f"  z0=3929 x0={x0} ys={ys}: LANDED f={f} pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) act=0x{sj.action:x} fv={sj.fvel:.1f}")
                break
            if p[1] < -1280 or sj.action == 0x10208b0: break

# Now REAL GAMEPAD SEARCH: allow turning fully to yaw in [-12200..-11850] BEFORE JUMP 1!
# Note: at k=127, yaw=-600, pos=(860, 3543), fv=41.6. In 6 frames of turning toward -12000 (0x800/f = 2048/f),
# yaw reaches -12000 cleanly! And we can also run/brake during JUMP 1 and DOUBLE_JUMP to land dead on x0=430..465, z0=3870..3929!
print("\n=== REAL GAMEPAD SEARCH: Full turn -> JUMP -> DOUBLE_JUMP -> TRIPLE_JUMP -> FRAME-1 DIVE ===")
hits = []
for k0 in (127, 128, 129, 130, 131, 132, 133, 134):
    for tgt_yaw in (-11900, -11960, -12020, -12080, -12140):
        # First turn in ACT_WALKING until |yaw - tgt_yaw| < 800, then try 0..3 extra walk frames
        jp_gen.copy_to(states[k0], g); sj.refresh_base()
        base_seq = []
        ok_turn = False
        for t in range(14):
            if sj.action != 0x04000440: break
            dy = ((tgt_yaw - sj.yaw + 32768) % 65536) - 32768
            if abs(dy) <= 500 and t >= 1:
                ok_turn = True; break
            sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
            p = GamePad(0, sx, sy); g.step_game(p); base_seq.append(p)
        if not ok_turn: continue
        st_aligned = jp_gen.copy(g)
        for extra_w in (0, 1, 2):
            for mag_j1 in (127, 60, 0, -60, -127):
                for mag_dj in (127, 60, 0, -60, -127):
                    jp_gen.copy_to(st_aligned, g); sj.refresh_base()
                    seq = list(base_seq)
                    for _ in range(extra_w):
                        sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
                        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x04000440: continue
                    # JUMP 1
                    sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
                    p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x03000880: continue
                    for f in range(25):
                        if sj.action != 0x03000880: break
                        if mag_j1 >= 0: sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, mag_j1)
                        else: sx, sy = stick_for_yaw(tgt_yaw + 32768, sj.lakitu_yaw, -mag_j1)
                        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x04000470: continue
                    # DOUBLE JUMP
                    sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
                    p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x03000881: continue
                    for f in range(28):
                        if sj.action != 0x03000881: break
                        if mag_dj >= 0: sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, mag_dj)
                        else: sx, sy = stick_for_yaw(tgt_yaw + 32768, sj.lakitu_yaw, -mag_dj)
                        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x04000472: continue
                    px, py, pz = sj.pos
                    if abs(py - (-1116.0)) > 1.0 or sj.fvel <= 20.5: continue
                    if not (425 <= px <= 475 and 3860 <= pz <= 3929.5): continue
                    # TRIPLE JUMP -> FRAME-1 DIVE!
                    st_djl = jp_gen.copy(g)
                    for wl in (0, 1):
                        jp_gen.copy_to(st_djl, g); sj.refresh_base()
                        seq2 = list(seq)
                        for _ in range(wl):
                            sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy); g.step_game(p); seq2.append(p)
                        if sj.action != 0x04000472: continue
                        sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
                        p = GamePad(0x8000, sx, sy); g.step_game(p); seq2.append(p)
                        if sj.action != 0x01000882: continue
                        # Frame 1: Press B (0xc000) -> ACT_DIVE!
                        p = GamePad(0xc000, sx, sy); g.step_game(p); seq2.append(p)
                        if sj.action != 0x0188088a: continue
                        for f in range(42):
                            sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw, 127)
                            p = GamePad(0x8000, sx, sy); g.step_game(p); seq2.append(p)
                            pos = sj.pos
                            fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                            if pos[0] <= -1200 and fh > -1200 and pos[1] <= fh + 5:
                                k_arr = k0 + len(seq2)
                                hits.append((k_arr, k0, tgt_yaw, extra_w, mag_j1, mag_dj, wl, (round(px,1), round(pz,1)), (round(pos[0],1), round(pos[1],1), round(pos[2],1)), hex(sj.action), round(sj.fvel,1), [(p.button, p.stick_x, p.stick_y) for p in seq2]))
                                if len(hits) <= 8 or k_arr < min(h[0] for h in hits[:-1]):
                                    print(f"  *** HIT!! k_arr={k_arr} (US=210, {k_arr-210:+d}f!!) djl=({px:.1f},{pz:.1f}) land={hits[-1][8]} act={hits[-1][9]} fv={hits[-1][10]} ***")
                                break
                            if pos[1] < -1280 or sj.action == 0x10208b0: break

print(f"\nTotal REAL GAMEPAD hits: {len(hits)}")
if hits:
    hits.sort(key=lambda x: x[0])
    print("FASTEST:", hits[0][:11])
    print("LATEST (closest to US k=210):", hits[-1][:11])
    # Save best + closest-to-210 sequences!
    out = {"fastest": {"k0": hits[0][1], "k_arr": hits[0][0], "meta": list(hits[0][2:11]), "pads": hits[0][11]}}
    c210 = min(hits, key=lambda x: abs(x[0] - 210))
    out["near210"] = {"k0": c210[1], "k_arr": c210[0], "meta": list(c210[2:11]), "pads": c210[11]}
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_cross_hits.json", "w") as fp:
        json.dump(out, fp)
