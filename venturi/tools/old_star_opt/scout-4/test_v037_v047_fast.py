import sys, ctypes, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
gen = SM64GameGenerator.from_file(jp_core.JP_ROM)

# === 1. V037 Bowser 2: test earlier throw (r=488..512) & eliminating +9f JP lag at r=674..684 ===
print("=== 1. V037 Bowser 2 throw + dialog test ===")
_, p37 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v037.m64")
g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
for i in range(71009 + 488): g.step_game(p37[i])
st488 = gen.copy(g)
oa0 = jp_core.JP["gObjectPool"]
# Print r=488..516 pads and Bowser yaw/angVel to see when Bowser can be thrown into bomb (0, 1329, -3583)!
for r in range(489, 515):
    p = p37[71009 + r - 1]
    g.step_game(p)
    if r >= 500 or r in (489, 495):
        byaw = ctypes.c_int16.from_address(s.base + oa0 + 0xd2).value
        print(f"  r={r:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) m_yaw={s.yaw:6d} b_yaw={byaw:6d} act={s.action:08x}")

# Test releasing B earlier at r_rel in 502..512!
for r_rel in range(502, 513):
    gen.copy_to(st488, g); s.refresh_base()
    hit_bomb = None
    for r in range(489, 560):
        if r < r_rel:
            p = p37[71009 + r - 1]
        elif r == r_rel:
            p = GamePad(0x4000, 0, 0) # B press to throw!
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p)
        ba = ctypes.c_int32.from_address(s.base + oa0 + 0x14c).value
        if ba == 4 and hit_bomb is None:
            hit_bomb = r; break
    print(f"  r_rel={r_rel}: hit_bomb_r={hit_bomb} (vs orig 526: {(hit_bomb-526) if hit_bomb else 999:+d}f)")

# === 2. V047 MIPS 2: test earlier grab (skip_wait 1..8 + B-grab sweep) + faster LLL jump ===
print("\n=== 2. V047 MIPS 2 early grab + fast LLL jump test ===")
_, p46 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v046.m64")
_, p47 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v047_opt.m64")
n46 = len(p46)
g2 = gen.create_game(); s2 = jp_core.FastState(g2, jp_core.JP)
for i in range(n46 + 210): g2.step_game(p47[i])
st210 = gen.copy(g2)
# Print pads at r=210..231
for r in range(211, 232):
    p = p47[n46 + r - 1]
    g2.step_game(p)
    if r >= 220 or r in (211, 215, 219):
        print(f"  v047 r={r:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({s2.pos[0]:7.1f},{s2.pos[2]:7.1f}) fv={s2.fvel:6.1f} act={s2.action:08x}")

# Test skipping skip_w frames at r=210 (deleting p47[210..210+skip_w]) and testing B-press timing!
for skip_w in range(1, 9):
    gen.copy_to(st210, g2); s2.refresh_base()
    # Step p47[210+skip_w .. 225] then press B on frame k_b
    for k_b in range(-3, 4):
        gen.copy_to(st210, g2); s2.refresh_base()
        grab = None
        for step_i, orig_r in enumerate(range(211 + skip_w, 235), 1):
            p = p47[n46 + orig_r - 1]
            cur_r = 210 + step_i
            if orig_r == 226 + k_b:
                p = GamePad(p.button | 0x4000, p.stick_x, p.stick_y)
            elif orig_r == 226 and k_b != 0:
                p = GamePad(p.button & ~0x4000, p.stick_x, p.stick_y)
            g2.step_game(p)
            if s2.action == 0x00000383:
                grab = (cur_r, round(s2.pos[0],1), round(s2.pos[2],1))
                break
        if grab and grab[0] < 230:
            print(f"  *** EARLY MIPS2 GRAB: skip_w={skip_w} k_b={k_b:+d} -> r={grab[0]} ({grab[0]-230:+d}f!!) pos=({grab[1]},{grab[2]}) ***")
            break
