#!/usr/bin/env python3
"""Build, Frame-0 verify, and #211-audit runs/old_star_opt/coin100-runner/v107_reconv.m64."""
import ctypes, json, pathlib, struct, sys
ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
d = json.load(open(ROOT / "tools/jp_port/repairs/107_BitS_sS1.json"))
us_inps = d["us_inputs"]
ps = json.load(open(ROOT / "tools/old_star_opt/coin100-runner/v107_pause_sync.json"))
hdr, v106 = jc.load_m64(ROOT / "tools/jp_port/chain/v106.m64")
_, seed_rc6 = jc.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v107_seed_rc6.m64")

gen = SM64GameGenerator(open(WASM_JP, "rb").read())
g = gen.create_game()
bits_entry = None
for i, p in enumerate(seed_rc6):
    g.step_game(p)
    if i >= len(v106) and jc.read_i16(jc._base_ptr(g), jc.JP["gCurrLevelNum"]) == 21:
        bits_entry = i + 1
        break
hub_prefix = seed_rc6[:bits_entry]
print(f"v106={len(v106)} bits_entry={bits_entry} hub_dur={bits_entry - len(v106)}", flush=True)

g = gen.create_game()
for p in hub_prefix: g.step_game(p)
pre_star = [GamePad(*p) for p in ps["inputs"][:1293]]
for p in pre_star: g.step_game(p)
s1293 = jc.dump_mutable(gen, g)

best_mash = None
best_dismiss = 9999
for start_off in range(0, 80, 1):
    jc.restore_mutable(gen, g, s1293)
    mash = []
    for k in range(160):
        if k < start_off:
            p = GamePad(0, 0, 0)
        else:
            p = GamePad(32768 if ((k - start_off) % 2 == 0) else 16384, 0, 0)
        g.step_game(p)
        mash.append(p)
        act = jc.read_u32(jc._base_ptr(g), jc.JP["gMarioStates"] + 0x0c)
        if act == 0xc400201:
            if k + 1 < best_dismiss:
                best_dismiss = k + 1
                best_mash = mash
            break
print(f"Fastest JP DIALOG 14 dismiss: {best_dismiss}f after star_jp (jp_rel={1293 + best_dismiss} vs US 1414!)", flush=True)

tail_pipe = [GamePad(*us_inps[r]) for r in range(1414, len(us_inps))]
jc.restore_mutable(gen, g, s1293)
for p in best_mash: g.step_game(p)
full_in_course = list(pre_star) + list(best_mash)
first_34_rel = None
for i, p in enumerate(tail_pipe):
    g.step_game(p)
    full_in_course.append(p)
    b = jc._base_ptr(g); m = jc.JP["gMarioStates"]
    lv = jc.read_i16(b, jc.JP["gCurrLevelNum"])
    ar = jc.read_i16(b, jc.JP["gCurrAreaIndex"])
    if lv == 34 and first_34_rel is None:
        first_34_rel = len(full_in_course)
        rv = jc.read_u16(b, jc.JP["gRandomSeed16"])
        pos = (jc.read_f32(b,m+0x3c), jc.read_f32(b,m+0x40), jc.read_f32(b,m+0x44))
        act = jc.read_u32(b,m+0x0c)
        st = jc.read_i16(b,m+jc.MARIO_numStars)
        print(f"ENTERED BOWSER 3 (L{lv}A{ar}) at jp_rel={first_34_rel} (US=1468, delta={first_34_rel-1468:+d}f!!) pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) act={hex(act)} stars={st} rng={rv:#06x}", flush=True)
        break

_, v107_opt = jc.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v107_opt.m64")
print(f"v107_opt len={len(v107_opt)} (dur={len(v107_opt)-len(v106)}f)", flush=True)

full_m64 = list(hub_prefix) + list(full_in_course)
out_m64 = ROOT / "runs/old_star_opt/coin100-runner/v107_reconv.m64"
jc.save_m64(out_m64, hdr, full_m64)
print(f"Saved {out_m64} ({len(full_m64)} frames, total visit dur={len(full_m64)-len(v106)}f, BitS dur={len(full_in_course)}f)", flush=True)

h2, inps2 = jc.load_m64(out_m64)
crc, cc = struct.unpack_from("<IH", h2, 0xe4)
prefix_match = sum(1 for a, b in zip(v106, inps2) if (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y))
g = gen.create_game()
s_entry = None
for i, p in enumerate(inps2):
    if i == bits_entry:
        s_entry = jc.dump_mutable(gen, g)
    g.step_game(p)
b = jc._base_ptr(g); m = jc.JP["gMarioStates"]
sb = jc.JP["gSaveBuffer"]
stars = jc.read_i16(b, m + jc.MARIO_numStars)
lv = jc.read_i16(b, jc.JP["gCurrLevelNum"])
ar = jc.read_i16(b, jc.JP["gCurrAreaIndex"])
exit_rng = jc.read_u16(b, jc.JP["gRandomSeed16"])
bits_byte = jc.read_i8(b, sb + 12 + 17) & 0xFF
print(f"STANDALONE FRAME-0 VERIFY: hdr={len(h2):#x} crc={crc:#010x} cc={cc:#06x} prefix={prefix_match}/{len(v106)} len={len(inps2)} lv={lv}A{ar} stars={stars} bits_mask={bits_byte:#04x} exit_rng={exit_rng:#06x}", flush=True)

rng_seeds = [0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x3141, 0x2718, 0xbeef, 0xcafe, 0xffff]
gt_deltas = [0, 17, 63, 199, 503, 1231, 4099, 9973, 18001, 31337]
rng_pass = 0
rng_gt_pass = 0
for s_val in rng_seeds:
    jc.restore_mutable(gen, g, s_entry)
    ctypes.memmove(jc._base_ptr(g) + jc.JP["gRandomSeed16"], struct.pack("<H", s_val), 2)
    for p in inps2[bits_entry:]: g.step_game(p)
    b = jc._base_ptr(g); m = jc.JP["gMarioStates"]
    if jc.read_i16(b, jc.JP["gCurrLevelNum"]) == 34 and jc.read_i16(b, m + jc.MARIO_numStars) == 97:
        rng_pass += 1
for s_val, gtd in zip(rng_seeds, gt_deltas):
    jc.restore_mutable(gen, g, s_entry)
    b = jc._base_ptr(g)
    ctypes.memmove(b + jc.JP["gRandomSeed16"], struct.pack("<H", s_val), 2)
    gt0 = jc.read_u32(b, jc.JP["gGlobalTimer"])
    ctypes.memmove(b + jc.JP["gGlobalTimer"], struct.pack("<I", (gt0 + gtd) & 0xFFFFFFFF), 4)
    for p in inps2[bits_entry:]: g.step_game(p)
    b = jc._base_ptr(g); m = jc.JP["gMarioStates"]
    if jc.read_i16(b, jc.JP["gCurrLevelNum"]) == 34 and jc.read_i16(b, m + jc.MARIO_numStars) == 97:
        rng_gt_pass += 1
print(f"#211 INVARIANCE AUDIT: RNG={rng_pass}/10, RNG+GT={rng_gt_pass}/10", flush=True)
