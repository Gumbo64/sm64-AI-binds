import sys, shutil
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-4")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad
from subzero_sweep_driver import verify_and_audit, load_ledger, save_ledger, BANK_DIR

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
gen = SM64GameGenerator.from_file(jp_core.JP_ROM)

# === 1. V038 MIPS 1 + Toad 1: shave -2f on MIPS1 dialog (r=359) AND -2f on Toad1 dialog (r=838) ===
print("=== 1. V038 MIPS1+Toad1 exact dialog mash ===")
hdr, p38 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v038_opt.m64")
_, p37 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v037.m64")
n0 = len(p37)
g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
for i in range(n0): g.step_game(p38[i])
# Find exact start & end of both 0x20001306 dialogs
dlgs = []; in_d = None
for i in range(n0, len(p38)):
    g.step_game(p38[i])
    if s.action == 0x20001306 and in_d is None: in_d = i
    elif s.action != 0x20001306 and in_d is not None:
        dlgs.append((in_d, i)); in_d = None
print("Original dialogs (0-based frame indices):", [(a-n0, b-n0, b-a) for a, b in dlgs])

# Rebuild V038 replacing each dialog slice [a..b) with fastest A/B mash!
out_p38 = list(p38[:dlgs[0][0]])
g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
for p in out_p38: g.step_game(p)
# Step first frame of dialog 1
out_p38.append(p38[dlgs[0][0]]); g.step_game(p38[dlgs[0][0]])
k = 0
while s.action == 0x20001306 and k < 120:
    k += 1
    p = GamePad(0x8000 if k % 2 == 1 else 0x4000, 0, 0)
    out_p38.append(p); g.step_game(p)
print(f"Dialog 1 mashed len={k} (orig={dlgs[0][1]-dlgs[0][0]}) end_act={s.action:08x}")
# Now append original segment between dialog 1 end and dialog 2 start!
mid = p38[dlgs[0][1] : dlgs[1][0]]
for p in mid:
    out_p38.append(p); g.step_game(p)
print(f"Reached dialog 2 start: act={s.action:08x} pos=({s.pos[0]:.1f},{s.pos[2]:.1f})")
if s.action != 0x20001306:
    # Step 1-2 extra frames from p38[dlgs[1][0]:]
    for extra in range(3):
        p = p38[dlgs[1][0] + extra]
        out_p38.append(p); g.step_game(p)
        if s.action == 0x20001306: break
k2 = 0
while s.action == 0x20001306 and k2 < 120:
    k2 += 1
    p = GamePad(0x8000 if k2 % 2 == 1 else 0x4000, 0, 0)
    out_p38.append(p); g.step_game(p)
print(f"Dialog 2 mashed len={k2} (orig={dlgs[1][1]-dlgs[1][0]}) end_act={s.action:08x}")
# Append tail from dlgs[1][1] onward!
for p in p38[dlgs[1][1]:]:
    out_p38.append(p); g.step_game(p)
print(f"V038 mashed end: len={len(out_p38)} (saved={len(out_p38)-len(p38):+d}f!) L{s.level}A{s.area} st={s.stars} act={s.action:08x}")

if s.level == 7 and s.area == 2 and s.stars >= 43 and len(out_p38) < len(p38):
    tmp = f"{ROOT}/tools/old_star_opt/scout-4/v038_mash_cand.m64"
    jp_core.save_m64(tmp, hdr, out_p38)
    ok, info = verify_and_audit(tmp, f"{ROOT}/tools/jp_port/chain/v037.m64", 7, 2, 43)
    print("V038 VERIFY:", ok, info)
    if ok and info["inv_rng"] == 10 and info["inv_gt"] == 10 and info["inv_rng_gt"] == 10:
        dst = f"{BANK_DIR}/v038_castle_mips1_toad1.m64"
        shutil.copyfile(tmp, dst)
        led = load_ledger()
        led["entries"]["V038"] = {
            "vi": 38, "slug": "castle_mips1_toad1", "m64": dst,
            "prev_m64": f"{ROOT}/tools/jp_port/chain/v037.m64",
            "us_dur": 1283, "orig_best_dur": 1264, "new_dur": info["dur"],
            "delta_vs_us": info["dur"] - 1283, "saved_vs_orig": info["dur"] - 1264,
            **info,
        }
        save_ledger(led)
        print(f"*** BANKED V038: dur={info['dur']}f (vs US {info['dur']-1283:+d}f, saved {info['dur']-1264:+d}f, 10/10 RNG+GT!) ***")

# === 2. V047 MIPS 2: test faster LLL painting jump from r=637 (after 0x20001305 mash!) ===
print("\n=== 2. V047 MIPS2 faster LLL painting jump ===")
hdr47, p47 = jp_core.load_m64(f"{BANK_DIR}/v047_castle_mips2.m64")
_, p46 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v046.m64")
n46 = len(p46)
g2 = gen.create_game(); s2 = jp_core.FastState(g2, jp_core.JP)
for i in range(n46): g2.step_game(p47[i])
r_ctrl = None; r_enter = None
for i in range(n46, len(p47)):
    g2.step_game(p47[i])
    r = i + 1 - n46
    if r >= 630 and s2.action == 0x0c400201 and r_ctrl is None: r_ctrl = r
    if r >= 630 and s2.action == 0x00001300 and r_enter is None: r_enter = r
print(f"V047 banked: dur={len(p47)-n46}f r_ctrl={r_ctrl} r_enter={r_enter} (jump_dur={r_enter-r_ctrl}f)")
# Test immediate B-dive / jump-kick / rollout / side-flip / long-jump from r_ctrl into LLL painting (-1532, -937, -3977)!
g2 = gen.create_game(); s2 = jp_core.FastState(g2, jp_core.JP)
for i in range(n46 + r_ctrl): g2.step_game(p47[i])
st_c = gen.copy(g2)
# Print camera/stick direction in original p47[r_ctrl..r_enter]
print("Orig jump pads:", [(r, hex(p47[n46+r-1].button), p47[n46+r-1].stick_x, p47[n46+r-1].stick_y) for r in range(r_ctrl, r_enter+1)])
# Try launching long jump earlier (nw=2,3,4,5,6,7) OR immediate dive/rollout + jump!
sx0, sy0 = p47[n46+r_ctrl].stick_x, p47[n46+r_ctrl].stick_y
for nw in range(1, 9):
    for sy_t in (sy0, 127, -128):
        for sx_t in (sx0, 0, -20, 20):
            gen.copy_to(st_c, g2); s2.refresh_base()
            seq = []
            for _ in range(nw):
                p = GamePad(0, sx_t, sy_t); g2.step_game(p); seq.append(p)
            p = GamePad(0x2000, sx_t, sy_t); g2.step_game(p); seq.append(p)
            p = GamePad(0xa000, sx_t, sy_t); g2.step_game(p); seq.append(p)
            for k in range(1, 22):
                p = GamePad(0x8000, sx_t, sy_t); g2.step_game(p); seq.append(p)
                if s2.action == 0x00001300:
                    if len(seq) < r_enter - r_ctrl:
                        print(f"  FASTER LJ: nw={nw} stick=({sx_t},{sy_t}) -> enter in {len(seq)}f (vs {r_enter-r_ctrl}f: {len(seq)-(r_enter-r_ctrl):+d}f!)")
                    break
