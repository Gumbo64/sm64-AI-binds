import os, sys, json, ctypes, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V095_M64 = f"{ROOT}/tools/jp_port/chain/v095.m64"
V096_BASE = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
OUT_M64 = f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64"
WIN_JSON = f"{ROOT}/tools/old_star_opt/scout-4/v096_best_sub600.json"

hdr95, v95_pads = jp_core.load_m64(V095_M64)
hdr96, v96_pads = jp_core.load_m64(V096_BASE)
win = json.load(open(WIN_JSON))

# Verify exact prefix match between v95 and v96_base
assert len(v95_pads) == 142786, f"v95 len {len(v95_pads)}"
assert all(v95_pads[i] == v96_pads[i] for i in range(142786)), "v96_base prefix mismatch!"

# Build candidate pads:
# 1. Exact chain/v095.m64 prefix (0..142786)
# 2. Exact v096 hub entry from coin100-runner (142786..143102 -> L15A1 entry at f=143102)
# 3. Exact V095 climb on L15A1 (k=0..425 -> v95_pads[142044 : 142044+425])
# 4. Our Sky-BLJ GP snipe pads (k=425..603 -> grabs RR:S4 at k_star=603!)
# 5. Optimal JP star dance + save menu mash -> L6A2 exit + clean ACT_IDLE settle!
pads = list(v96_pads[:143102])
pads.extend(v95_pads[142044 : 142044 + win["start_k"]])
for (b, sx, sy) in win["pads"]:
    pads.append(GamePad(b, sx, sy))

# Replay to star grab and then append optimal save menu mash until L6A2 ACT_IDLE!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for p in pads:
    g.step_game(p)
f_star = len(pads)
print(f"After star grab f={f_star} (k={f_star-143102}): L{sj.level}A{sj.area} stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#010x}")
assert sj.stars == 92 and sj.level == 15 and sj.area == 1

# Step through star dance & save menu to L6A2 exit!
# Wait: test both phase=0 and phase=1 of A/Start mashing (every 2 frames) to get the FASTEST possible L15A1 -> L6A2 exit!
st_star = jp_gen.copy(g)
best_exit = None
for phase in (0, 1):
    for btn_mode in (0x8000, 0x9000): # A vs A+Start
        jp_gen.copy_to(st_star, g); sj.refresh_base()
        tail = []
        f_exit = None
        for i in range(450):
            if f_exit is None:
                b = btn_mode if ((i + phase) % 2 == 0) else 0
                q = GamePad(b, 0, 0)
            else:
                # Dismiss Save & Continue menu in L6A2 (A mash every 2 frames until Mario is back in ACT_IDLE!)
                b = 0x8000 if (i % 2 == 0 and sj.action != 0x0c400201) else 0
                q = GamePad(b, 0, 0)
            g.step_game(q); tail.append(q)
            if f_exit is None and sj.level == 6 and sj.area == 2:
                f_exit = f_star + i + 1
            if f_exit is not None and (f_star + i + 1 - f_exit) >= 60 and sj.level == 6 and sj.area == 2 and sj.action == 0x0c400201:
                if best_exit is None or f_exit < best_exit[0]:
                    best_exit = (f_exit, f_star + len(tail), phase, btn_mode, tail, sj.rng, sj.pos)
                break
        if f_exit:
            print(f"  phase={phase} btn={btn_mode:#06x}: L6A2 exit at f={f_exit} (course_dur={f_exit-143102}f, star->exit={f_exit-f_star}f), idle at f={f_star+len(tail)} act={sj.action:#010x} rng={sj.rng:#06x}")

assert best_exit is not None, "Failed to exit to L6A2!"
f_exit, f_end, phase, btn_mode, best_tail, exit_rng, exit_pos = best_exit
final_pads = pads + best_tail

# Export with exact JP 0x400 header (from v95_m64)!
jp_core.save_m64(OUT_M64, hdr95, final_pads)
print(f"\nExported {OUT_M64} ({len(final_pads)} frames)")

# === STANDALONE FRAME-0 JP WASM VERIFICATION ===
hdr_out, out_pads = jp_core.load_m64(OUT_M64)
crc = int.from_bytes(hdr_out[0xe4:0xe8], "little")
country = int.from_bytes(hdr_out[0xe8:0xea], "little")
assert crc == 0x4eaa3d0e and country == 0x004a, f"Bad JP header: crc={crc:#x} country={country:#x}"
assert len(out_pads) == len(final_pads)
assert all(out_pads[i] == v95_pads[i] for i in range(142786)), "Prefix mismatch!"

gv = jp_gen.create_game()
sjv = jp_core.FastState(gv, jp_core.JP)
entry_f = None; star_f = None; exit_f = None
prev_la = (0, 0); prev_st = 0
for idx, p in enumerate(out_pads):
    gv.step_game(p)
    la = (sjv.level, sjv.area)
    if idx >= 142786:
        if entry_f is None and la == (15, 1): entry_f = idx + 1
        if star_f is None and sjv.stars == 92: star_f = idx + 1
        if star_f is not None and exit_f is None and la == (6, 2): exit_f = idx + 1
    prev_la = la; prev_st = sjv.stars

# Read RR star mask (course 15 = index 14 in gSaveBuffer.files[0].courseStars -> offset 0x0c + 14 = 0x1a in SaveFile? Use jp_core helper if present!)
save_buf = sjv.base + jp_core.JP["gSaveBuffer"]
rr_mask = ctypes.c_uint8.from_address(save_buf + 0x0c + 14).value
course_dur = exit_f - entry_f
old_course_dur = 144364 - 143102 # coin100-runner: 1262 (or 1263 inclusive)
us_dur = 472
print("\n=== FRAME-0 VERIFICATION SUMMARY ===")
print(f"  Header: JP 0x400 crc={crc:#010x} country={country:#06x}")
print(f"  Prefix match vs chain/v095.m64: 142786/142786 EXACT")
print(f"  L15A1 entry={entry_f}, star92={star_f} (k_star={star_f-entry_f}), L6A2 exit={exit_f}, end={len(out_pads)}")
print(f"  Course dur: {course_dur}f (coin100-runner={old_course_dur}f, US={us_dur}f -> delta={course_dur-us_dur:+d}f, SAVED={old_course_dur-course_dur}f!!)")
print(f"  Final state: L{sjv.level}A{sjv.area} stars={sjv.stars} RR_mask={rr_mask:#04x} act={sjv.action:#010x} pos={tuple(round(v,1) for v in sjv.pos)} rng={sjv.rng:#06x}")

# === #211 10/10 RNG & 10/10 RNG+GT INVARIANCE AUDIT ===
# Replay to L15A1 entry (f=143102), snapshot, then perturb gRandomSeed16 (10 seeds) and (gRandomSeed16 + gGlobalTimer) (10 seeds)!
print("\n=== #211 RNG & RNG+GT INVARIANCE AUDIT (10/10 + 10/10) ===")
g_aud = jp_gen.create_game()
sj_aud = jp_core.FastState(g_aud, jp_core.JP)
for i in range(142786): g_aud.step_game(out_pads[i])
st_hub = jp_gen.copy(g_aud)
rng_seeds = [0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x4242, 0xdead, 0xbeef, 0x7fff, 0xffff]
gt_deltas = [1, 7, 19, 37, 61, 103, 211, 509, 1009, 4093]

rng_pass = 0
for s in rng_seeds:
    jp_gen.copy_to(st_hub, g_aud); sj_aud.refresh_base()
    ctypes.c_uint16.from_address(sj_aud.base + jp_core.JP["gRandomSeed16"]).value = s
    for p in out_pads[142786:]: g_aud.step_game(p)
    ok = (sj_aud.level == 6 and sj_aud.area == 2 and sj_aud.stars == 92 and sj_aud.action == 0x0c400201)
    if ok: rng_pass += 1
    else: print(f"  RNG FAIL seed={s:#06x}: L{sj_aud.level}A{sj_aud.area} st={sj_aud.stars} act={sj_aud.action:#010x}")

rng_gt_pass = 0
gt_addr_off = jp_core.JP.get("gGlobalTimer")
for s, dt in zip(rng_seeds, gt_deltas):
    jp_gen.copy_to(st_hub, g_aud); sj_aud.refresh_base()
    ctypes.c_uint16.from_address(sj_aud.base + jp_core.JP["gRandomSeed16"]).value = s
    if gt_addr_off is not None:
        cur_gt = ctypes.c_uint32.from_address(sj_aud.base + gt_addr_off).value
        ctypes.c_uint32.from_address(sj_aud.base + gt_addr_off).value = (cur_gt + dt) & 0xffffffff
    for p in out_pads[142786:]: g_aud.step_game(p)
    ok = (sj_aud.level == 6 and sj_aud.area == 2 and sj_aud.stars == 92 and sj_aud.action == 0x0c400201)
    if ok: rng_gt_pass += 1
    else: print(f"  RNG+GT FAIL seed={s:#06x} dt={dt}: L{sj_aud.level}A{sj_aud.area} st={sj_aud.stars} act={sj_aud.action:#010x}")

print(f"  RNG invariance (at f=142786 hub start): {rng_pass}/10")
print(f"  RNG+GT invariance (at f=142786 hub start): {rng_gt_pass}/10 (gt_sym={'YES' if gt_addr_off else 'NO'})")
