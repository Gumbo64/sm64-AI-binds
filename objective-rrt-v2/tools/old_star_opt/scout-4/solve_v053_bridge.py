import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
us_tr = {}
for rel in range(375):
    gu.step_game(pus[US_L22A1 + rel])
    if 275 <= rel <= 370:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins)
        if rel % 5 == 0:
            p = su.pos
            print(f"US rel={rel:3d} pos=({p[0]:7.1f},{p[1]:5.1f},{p[2]:7.1f}) fv={su.fvel:5.1f} y={su.yaw:6d} a={su.action&0xfff:03x} c={su.coins}")

# Now test JP from rel=270: jump at rel=278 (hold 5), then steer smoothly to match US at rel=320..350 (d_shift = 0..4 frames!)
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(270): g.step_game(pus[US_L22A1 + rel])
st270 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# First test simply replaying US pads from rel=286..1360 after ONLY changing rel=278 jump (+ steering rel=284..315 toward US)!
# Wait: how does Mario leave the y=307 island at rel=320..360? Look at US rel=285..370 above first!
# Let's ALSO test a clean PD shell-pursuit controller on rel=284..340 targeting US[rel + shift] (for shift in 0, 1, 2, 3, -1)!
print("\n=== Testing shell-pursuit reconvergence onto US rel=320..365 ===")
best = None
for jrel in (277, 278):
    for pre_yaw_bias in (-1500, -800, 0, 800, 1500):
        for target_rel in (325, 340, 355):
            for jp_extra in (0, 1, 2, 3, 4, 5):
                jp_gen.copy_to(st270, g); sj.refresh_base()
                pads = []
                # rel=270..285: slight steer + early jump at jrel
                for rel in range(270, 286):
                    orig = pus[US_L22A1 + rel]
                    btn = orig.button & ~0x8000
                    if jrel <= rel < jrel + 5: btn |= 0x8000
                    if 273 <= rel <= 278 and pre_yaw_bias != 0:
                        sx, sy = stick_for_yaw(sj.yaw + pre_yaw_bias, sj.lakitu_yaw)
                    else:
                        sx, sy = orig.stick_x, orig.stick_y
                    p = GamePad(btn, sx, sy); g.step_game(p); pads.append(p)
                if sj.fvel < 45 or sj.pos[1] < 290: continue
                # rel=286 .. target_rel+jp_extra: pure pursuit toward US trajectory!
                n_steer = (target_rel + jp_extra) - 286
                for step in range(n_steer):
                    # Target US point ~4 frames ahead along US trajectory
                    u_idx = min(target_rel, int(round(286 + (step + 3) * (target_rel - 286) / max(1, n_steer))))
                    tp, tfv, tyaw, tact, _ = us_tr[u_idx]
                    p = sj.pos
                    if step >= n_steer - 4:
                        # Final alignment to exact target yaw & position!
                        tx, tz = us_tr[target_rel][0][0], us_tr[target_rel][0][2]
                        ang = int(round(math.atan2(tx - p[0], tz - p[2]) * 32768.0 / math.pi))
                        # Blend toward exact target yaw on final 2 frames
                        if step >= n_steer - 2:
                            ang = us_tr[target_rel][2]
                    else:
                        ang = int(round(math.atan2(tp[0] - p[0], tp[2] - p[2]) * 32768.0 / math.pi))
                    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
                    pad = GamePad(0, sx, sy); g.step_game(pad); pads.append(pad)
                # Score vs US[target_rel]
                tp, tfv, tyaw, tact, _ = us_tr[target_rel]
                dp = math.hypot(sj.pos[0]-tp[0], sj.pos[2]-tp[2])
                dy = abs(((sj.yaw - tyaw + 32768) % 65536) - 32768)
                dfv = abs(sj.fvel - tfv)
                if dp < 120 and dy < 3000 and sj.pos[1] > 290:
                    # IMMEDIATELY TEST VERBATIM US REPLAY FROM target_rel+1..1360!!
                    st_chk = jp_gen.copy(g)
                    ok_l22a2 = False
                    for r2 in range(target_rel + 1, 1360):
                        g.step_game(pus[US_L22A1 + r2])
                        if sj.level == 22 and sj.area == 2:
                            ok_l22a2 = True; break
                    if ok_l22a2 or dp < 45:
                        print(f"  jrel={jrel} bias={pre_yaw_bias:+5d} tgt={target_rel} +{jp_extra}f: dp={dp:5.1f} dy={dy:4d} dfv={dfv:4.1f} -> L22A2={ok_l22a2} (L{sj.level}A{sj.area} c={sj.coins} at r2={r2})")
                        if ok_l22a2 and (best is None or (jp_extra, -sj.coins) < (best[0], -best[1])):
                            best = (jp_extra, sj.coins, jrel, pre_yaw_bias, target_rel, r2, dp, dy, [(z.button,z.stick_x,z.stick_y) for z in pads])
                    jp_gen.copy_to(st_chk, g); sj.refresh_base()

if best:
    print("\n*** BOOM!! FULL LEGAL L22A1 VERBATIM BRIDGE FOUND!! ***", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v053_bridge_seed.json", "w") as fp:
        json.dump({"jp_extra": best[0], "coins": best[1], "meta": list(best[:8]), "pads": best[8]}, fp)
