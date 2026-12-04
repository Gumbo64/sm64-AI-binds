#!/usr/bin/env python3
"""Prepare clean live JP entry seeds for Slice 3 (RR:S4, RR:S6, WMotR) & inspect live objects + cannon math."""
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OUT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/scouts/scout-3"
os.makedirs(OUT_DIR, exist_ok=True)

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)


def step_into_course(in_m64, target_level, target_act, out_m64):
    hdr, pads = C.load_m64(in_m64)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    # Wait for act select or target_level
    for _ in range(120):
        if sj.act_select or (sj.level == target_level and sj.area == 1 and sj.action == C.ACT_IDLE):
            break
        g.step_game(C.NEUTRAL_PAD)
        out.append(C.NEUTRAL_PAD)
    if sj.act_select:
        for _ in range(20):
            g.step_game(C.NEUTRAL_PAD)
            out.append(C.NEUTRAL_PAD)
        for _ in range(max(0, target_act - 1)):
            for _ in range(3):
                g.step_game(GamePad(0, 80, 0))
                out.append(GamePad(0, 80, 0))
            for _ in range(8):
                g.step_game(C.NEUTRAL_PAD)
                out.append(C.NEUTRAL_PAD)
        for i in range(40):
            if not sj.act_select:
                break
            p = GamePad(C.A_BTN, 0, 0) if (i % 2 == 0) else C.NEUTRAL_PAD
            g.step_game(p)
            out.append(p)
    for _ in range(200):
        if sj.level == target_level and sj.area == 1 and not sj.act_select and not sj.busy() and sj.action == C.ACT_IDLE:
            break
        g.step_game(C.NEUTRAL_PAD)
        out.append(C.NEUTRAL_PAD)
    C.save_m64(out_m64, hdr, out)
    return g, sj, len(out)


def scan_objs(g, interesting):
    # Read object pool directly using jp_core helpers if available
    objs = []
    if hasattr(C, "scan_objects"):
        for o in C.scan_objects(g, C.JP):
            objs.append(o)
    return objs


def check_cannon_math(name, cannon_pos, base_yaw_deg_or_u16, target, is_u16=True):
    aim_yaw = (base_yaw_deg_or_u16 + 16305) % 65536 if is_u16 else base_yaw_deg_or_u16
    dx = target[0] - cannon_pos[0]
    dz = target[2] - cannon_pos[2]
    want = int(round(math.atan2(dx, dz) * 65536.0 / (2.0 * math.pi))) & 0xFFFF
    diff = ((want - aim_yaw + 32768) % 65536) - 32768
    if abs(diff) > 0x4000:
        print(f"  CANNON {name}: YAW OUT OF RANGE! aim_yaw={aim_yaw} want={want} diff={diff} (>16384)")
        return
    yaw = aim_yaw + diff
    to_rad = 2.0 * math.pi / 65536.0
    y = yaw * to_rad
    best_miss = 1e9
    best_p = 0
    for p_u16 in range(0, 0x38E4, 16):
        p = p_u16 * to_rad
        pos = [
            cannon_pos[0] + 120.0 * math.cos(p) * math.sin(y),
            cannon_pos[1] + 350.0 + 120.0 * math.sin(p),
            cannon_pos[2] + 120.0 * math.cos(p) * math.cos(y),
        ]
        fv = 100.0 * math.cos(p)
        vy = 100.0 * math.sin(p)
        m = math.dist(pos, target)
        for _ in range(600):
            pos[0] += fv * math.sin(y)
            pos[1] += vy
            pos[2] += fv * math.cos(y)
            vy = max(vy - 1.0, -75.0)
            d = math.dist(pos, target)
            if d < m:
                m = d
            if pos[1] < target[1] - 3000.0:
                break
        if m < best_miss:
            best_miss = m
            best_p = p_u16
    ok = "OK" if best_miss <= 300.0 else "FAIL(>300)"
    print(f"  CANNON {name}: aim_yaw={aim_yaw} want={want} diff={diff} best_pitch=0x{best_p:04x} ({best_p*360/65536:.1f}deg) miss={best_miss:.1f} [{ok}]")


def dump_interesting_objs(g, label):
    # Inspect jp_core for object pool reading
    print(f"--- Objects in {label} ---")
    if hasattr(C, "read_objects"):
        objs = C.read_objects(g, C.JP)
    elif hasattr(C, "scan_objects"):
        objs = C.scan_objects(g, C.JP)
    else:
        print("  jp_core attrs:", [a for a in dir(C) if "obj" in a.lower() or "scan" in a.lower()])
        return []
    for o in objs:
        print(" ", o)
    return objs


# 1. RR S4 seed (Act 4 from stuck_v096_seed.m64)
g1, sj1, n1 = step_into_course(
    "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/stuck_v096_seed.m64",
    15, 4, os.path.join(OUT_DIR, "seed_rr_s4.m64")
)
print(f"seed_rr_s4.m64: n={n1} lvl={sj1.level}.{sj1.area} act={sj1.act} stars={sj1.stars} pos=({sj1.pos[0]:.0f},{sj1.pos[1]:.0f},{sj1.pos[2]:.0f}) rr_mask=0x{sj1.course_stars[14]:02x}")

# 2. RR S6 seed (Act 6 from stuck_v094_seed.m64)
g2, sj2, n2 = step_into_course(
    "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/stuck_v094_seed.m64",
    15, 6, os.path.join(OUT_DIR, "seed_rr_s6_entry.m64")
)
print(f"seed_rr_s6_entry.m64: n={n2} lvl={sj2.level}.{sj2.area} act={sj2.act} stars={sj2.stars} pos=({sj2.pos[0]:.0f},{sj2.pos[1]:.0f},{sj2.pos[2]:.0f}) rr_mask=0x{sj2.course_stars[14]:02x}")

# 3. WMotR seed (slice v106.m64 at frame 146258)
hdr, pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v106.m64")
w_pads = pads[:146258]
C.save_m64(os.path.join(OUT_DIR, "seed_wmotr.m64"), hdr, w_pads)
g3 = jp_gen.create_game()
sj3 = C.FastState(g3, C.JP)
for p in w_pads:
    g3.step_game(p)
print(f"seed_wmotr.m64: n={len(w_pads)} lvl={sj3.level}.{sj3.area} act={sj3.act} stars={sj3.stars} pos=({sj3.pos[0]:.0f},{sj3.pos[1]:.0f},{sj3.pos[2]:.0f}) action=0x{sj3.action:08x}")

print("jp_core object helpers:", [a for a in dir(C) if "obj" in a.lower() or "scan" in a.lower() or "pool" in a.lower()])
