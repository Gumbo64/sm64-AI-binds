import sys, os
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
gen = SM64GameGenerator.from_file(jp_core.JP_ROM)

def inspect_visit(vi, prev_vi, us_course_f, label):
    p_prev = f"{ROOT}/tools/jp_port/chain/v{prev_vi:03d}.m64"
    p_cur = f"{ROOT}/tools/jp_port/chain/v{vi:03d}.m64"
    if not (os.path.exists(p_prev) and os.path.exists(p_cur)):
        print(f"V{vi:03d} {label}: missing chain file"); return
    _, pads_prev = jp_core.load_m64(p_prev)
    _, pads_cur = jp_core.load_m64(p_cur)
    n0 = len(pads_prev); n1 = len(pads_cur)
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    for i in range(n0): g.step_game(pads_cur[i])
    l0 = (s.level, s.area)
    c_enter = None; c_star = None; c_exit = None; prev_st = s.stars; prev_coins = s.coins
    rc_times = []; max_fv = 0.0; dlgs = 0; prev_act = s.action
    for i in range(n0, n1):
        g.step_game(pads_cur[i])
        la = (s.level, s.area)
        if c_enter is None and la != l0 and s.level != 6 and s.level != 16 and s.level != 26:
            c_enter = (i + 1, la)
        if c_enter is not None:
            if abs(s.fvel) > max_fv: max_fv = abs(s.fvel)
            if s.coins >= prev_coins + 2 and s.coins <= 20:
                rc_times.append((i + 1 - c_enter[0], s.coins, tuple(round(x) for x in s.pos)))
            prev_coins = s.coins
            if s.action == 0x20001306 and prev_act != 0x20001306:
                dlgs += 1
            if s.stars > prev_st and c_star is None:
                c_star = i + 1
            if c_star is not None and s.level in (6, 16, 26) and c_exit is None:
                c_exit = i + 1
        prev_act = s.action
    ce = c_enter[0] if c_enter else n0
    cx = c_exit if c_exit else n1
    course_dur = cx - ce
    hub_dur = ce - n0
    print(f"V{vi:03d} {label:16s} | visit={n1-n0:4d}f hub={hub_dur:3d}f course={course_dur:4d}f (US={us_course_f:4d}f d={course_dur-us_course_f:+4d}f) | max_fv={max_fv:6.1f} dlgs={dlgs} rc={len(rc_times)} star_rel={c_star-ce if c_star else -1}")
    if rc_times and len(rc_times) <= 10:
        print("   coins:", [(t, c) for t, c, _ in rc_times])

for vi, prev_vi, us_f, lbl in [
    (31, 30, 946, "DDD:S2 Chests"),
    (32, 31, 1134, "DDD:S4 Rings"),
    (33, 32, 1247, "DDD:S6 Caps"),
    (34, 33, 1037, "DDD:S1 Sub"),
    (35, 34, 571, "DDD:S5 Manta"),
    (36, 35, 1611, "BitFS:S1"),
    (37, 36, 1056, "Bowser2"),
    (67, 66, 1301, "SA:S1"),
    (95, 94, 785, "RR:S2 House"),
    (97, 96, 588, "RR:S1 Cruiser"),
    (98, 97, 719, "RR:S3 Maze"),
    (99, 98, 405, "RR:S5 Swing"),
    (106, 105, 1226, "WMotR:S1"),
]:
    inspect_visit(vi, prev_vi, us_f, lbl)
