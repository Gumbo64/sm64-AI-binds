#!/usr/bin/env python3
"""Create clean JP course-entry seeds for HMC Act 2 (from chain/v040) and SSL Act 6 (from chain/v056)."""
import math, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT_DIR = os.path.join(OBRRT_ROOT, "tools/tas120_explore/scouts/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from blitz_basement_lobby import settle_to_hub
from sm64_binds import SM64GameGenerator, GamePad


def finish_act_select(g, s, out, target_level, target_act):
    for _ in range(80):
        if s.act_select:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    if s.act_select:
        for _ in range(48):
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        for _ in range(max(0, target_act - 1)):
            for _ in range(3):
                p = GamePad(0, 80, 0); g.step_game(p); out.append(p)
            for _ in range(18):
                g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        for i in range(40):
            if not s.act_select:
                break
            p = GamePad(C.A_BTN, 0, 0) if (i % 2 == 0) else C.NEUTRAL_PAD
            g.step_game(p); out.append(p)
    for _ in range(120):
        if s.level == target_level and s.area == 1 and not s.act_select and not s.busy():
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)


def steer_to(gen, m64_path, target_level, target_act, target_xz, jump_near, out_name):
    full = os.path.join(OBRRT_ROOT, m64_path)
    hdr, _ = C.load_m64(full)
    out, st, lvl = settle_to_hub(gen, hdr, full)
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    for p in out:
        g.step_game(p)
    print(f"Settled {out_name}: lvl={s.level}.{s.area} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) act=0x{s.action:x} stars={s.stars}", flush=True)
    # Use camera yaw to steer directly toward target_xz!
    entered = False
    for f in range(240):
        dx = target_xz[0] - s.pos[0]
        dz = target_xz[1] - s.pos[2]
        d = math.hypot(dx, dz)
        # Desired world yaw: in SM64 yaw=0 is +Z, yaw=0x4000 is +X -> atan2(dx, dz)
        want_yaw = math.atan2(dx, dz)
        cam_yaw = s.cam_yaw * (2.0 * math.pi / 65536.0) if hasattr(s, "cam_yaw") else 0.0
        # In SM64 stick_x = sin(rel), stick_y = -cos(rel) where rel = want_yaw - cam_yaw? Let's verify sign:
        # Actually mario intendedYaw = atan2(-stick_y, stick_x) + cam_yaw -> stick_x = sin(want - cam), stick_y = -cos(want - cam)
        rel = want_yaw - cam_yaw
        sx = int(max(-127, min(127, round(127 * math.sin(rel)))))
        sy = int(max(-127, min(127, round(-127 * math.cos(rel)))))
        btn = C.A_BTN if (jump_near and d < 350 and f % 20 < 4) else 0
        p = GamePad(btn, sx, sy)
        g.step_game(p); out.append(p)
        if s.act_select or s.level == target_level:
            entered = True
            break
    if entered:
        finish_act_select(g, s, out, target_level, target_act)
        out_path = os.path.join(SCOUT_DIR, out_name)
        C.save_m64(out_path, hdr, out)
        print(f"  SAVED {out_path} ({len(out)}f): lvl={s.level}.{s.area} act={s.act} stars={s.stars} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) act=0x{s.action:x}", flush=True)
    else:
        print(f"  FAILED {out_name}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) target={target_xz}", flush=True)


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    # HMC pool center: corner [2099.2, -1484.8, -2278.4], size 768 -> center x=2483, z=-1894
    steer_to(gen, "tools/jp_port/chain/v040.m64", 7, 2, (2483.0, -1894.0), True, "hmc_act2_entry.m64")
    # SSL wall center: corner [-2611.2, -1177.6, -1075.2], yaw=180, size 614 -> center x=-2918, z=-1075
    steer_to(gen, "tools/jp_port/chain/v056.m64", 8, 6, (-2918.0, -1075.0), True, "ssl_act6_entry.m64")


if __name__ == "__main__":
    main()
