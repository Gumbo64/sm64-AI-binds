#!/usr/bin/env python3
"""Fast minimum-extra-frame live S3==60 clone finder for V070 (TTM:100c+S3).
Tests 5 zero-frame GT-invariant TTM prefixes x increasing dr (L6A2 walk-dust)
x gt_off in (0,1) x 34 steering modes at crs+2255..2258.
"""
import json, math, os, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-1/v066_v073_bridge")
WINNERS_JSON = os.path.join(OUT_DIR, "v070_gt10_winners.json")
UNIF81_M64 = os.path.join(BASE, "runs/pass2_compile/unified_v000_v073_81star_jp.m64")
V69_DE_M64 = os.path.join(BASE, "runs/old_star_opt/scout-2/v069_fast_chain_1928de.m64")
V70_FC_M64 = os.path.join(BASE, "runs/old_star_opt/scout-2/v069_v070_fast_chain.m64")

OBJ_POOL = C.JP["gObjectPool"]
OBJ_SIZE = C.OBJECT_SIZE
OBJ_ACT = C.OBJ_activeFlags
OBJ_BHV = C.OBJ_behavior
BHV_S3 = C.JP_BHV_STAR_SPAWN_COORDS  # 0x7f8a40


def obj_bhv(sj, slot):
    return C.read_u32(sj.base, OBJ_POOL + slot * OBJ_SIZE + OBJ_BHV)

def obj_active(sj, slot):
    return C.read_u16(sj.base, OBJ_POOL + slot * OBJ_SIZE + OBJ_ACT)

def held_idx(sj):
    h = sj.held_obj
    if h == 0:
        return -1
    return (h - OBJ_POOL) // OBJ_SIZE

def rng_step(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        r = s1 ^ 0x8180
    return r & 0xFFFF

def build_crs_prefix_2255(us_pads, fix_2205_2228):
    crs = [GamePad(p.button, p.stick_x, p.stick_y) for p in us_pads[87522:87522+2255]]
    for i, (b, sx, sy) in enumerate(fix_2205_2228):
        crs[2205 + i] = GamePad(b, sx, sy)
    crs[2242] = GamePad(0, -127, 0)
    for k in range(2243, 2248):
        p = us_pads[87522 + k]
        crs[k] = GamePad(p.button, int(round(p.stick_x * 0.3)), int(round(p.stick_y * 0.3)))
    return crs

def make_steering_modes(us_s4):
    modes = []
    modes.append(("US", [GamePad(b, sx, sy) for b, sx, sy in us_s4]))
    modes.append(("IDLE", [GamePad(0, 0, 0)] * 4))
    for i in range(16):
        ang = i * (2.0 * math.pi / 16.0)
        sx = max(-127, min(127, int(round(127 * math.cos(ang)))))
        sy = max(-127, min(127, int(round(127 * math.sin(ang)))))
        modes.append((f"M127_a{i}", [GamePad(0, sx, sy)] * 4))
    for i in range(8):
        ang = i * (2.0 * math.pi / 8.0)
        sx = max(-127, min(127, int(round(75 * math.cos(ang)))))
        sy = max(-127, min(127, int(round(75 * math.sin(ang)))))
        modes.append((f"M75_a{i}", [GamePad(0, sx, sy)] * 4))
    for i in range(0, 16, 2):
        ang = i * (2.0 * math.pi / 16.0)
        sx = max(-127, min(127, int(round(127 * math.cos(ang)))))
        sy = max(-127, min(127, int(round(127 * math.sin(ang)))))
        modes.append((f"M127_d1_a{i}", [GamePad(0, 0, 0), GamePad(0, sx, sy), GamePad(0, sx, sy), GamePad(0, sx, sy)]))
    return modes

def main():
    t0 = time.time()
    wdata = json.load(open(WINNERS_JSON))
    fix_2205_2228 = wdata["fix_2205_2228"]
    w0 = wdata["winners"][0]
    us_s4 = w0["s4"]
    tail_pads = [GamePad(b, sx, sy) for b, sx, sy in w0["tail"]]

    _, unif_pads = C.load_m64(UNIF81_M64)
    _, v69_full = C.load_m64(V69_DE_M64)
    _, v70_full = C.load_m64(V70_FC_M64)
    _, us_pads = C.load_m64(C.US_M64)

    v69_pads = v69_full[112005:]
    hub201 = v70_full[len(v69_full):len(v69_full)+201]
    v71_pads = unif_pads[93956:94521]
    v72_pads = unif_pads[97545:98227]
    crs_2255 = build_crs_prefix_2255(us_pads, fix_2205_2228)

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in unif_pads[:92630]:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap_92630 = bytes(g.memory.read(g.store, 0, mem_len))
    print(f"Base @92630: L{sj.level}A{sj.area} act={hex(sj.action)} st={sj.stars} ttm={hex(sj.course_stars[11])} rng={hex(sj.rng)} gt={sj.gt} ({time.time()-t0:.1f}s)")

    prefix_defs = [
        ("NONE", []),
        ("V71", [("V71", v71_pads)]),
        ("V72", [("V72", v72_pads)]),
        ("V71_V72", [("V71", v71_pads), ("V72", v72_pads)]),
        ("V72_V71", [("V72", v72_pads), ("V71", v71_pads)]),
    ]
    prefixes = []
    for pname, steps in prefix_defs:
        g.memory.write(g.store, snap_92630, 0)
        for sname, spads in steps:
            for p in spads:
                g.step_game(p)
        for p in v69_pads:
            g.step_game(p)
        v69_exit_info = (sj.level, sj.action, sj.stars, sj.course_stars[11], sj.rng, sj.gt)
        snap_v69_exit = bytes(g.memory.read(g.store, 0, mem_len))
        for p in hub201:
            g.step_game(p)
        snap_entry_full = bytes(g.memory.read(g.store, 0, mem_len))
        snap_entry_mut = C.dump_mutable(gen, g)
        print(f"Prefix {pname:8s}: v69_exit=L{v69_exit_info[0]} act={hex(v69_exit_info[1])} st={v69_exit_info[2]} ttm={hex(v69_exit_info[3])} rng={hex(v69_exit_info[4])} gt={v69_exit_info[5]} -> L{sj.level}A{sj.area} entry rng={hex(sj.rng)} gt={sj.gt}")
        prefixes.append((pname, steps, snap_v69_exit, snap_entry_full, snap_entry_mut, sj.rng, sj.gt))

    # Sanity check 0x5f6b on prefix NONE
    pname0, _, _, snap0_full, snap0_mut, _, gt0 = prefixes[0]
    g.memory.write(g.store, snap0_full, 0)
    C.write_bytes(g, C.JP["gRandomSeed16"], struct.pack("<H", 0x5F6B))
    for p in crs_2255:
        g.step_game(p)
    print(f"Sanity 0x5f6b @2255: c={sj.coins} held={held_idx(sj)} L{sj.level}A{sj.area} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    for b, sx, sy in us_s4:
        g.step_game(GamePad(b, sx, sy))
    s3_bhv = obj_bhv(sj, 60)
    print(f"Sanity 0x5f6b @2259: c={sj.coins} held={held_idx(sj)} obj60_act={obj_active(sj,60)} obj60_bhv={hex(s3_bhv)} (expected {hex(BHV_S3)})")
    for i, p in enumerate(tail_pads):
        g.step_game(p)
        if sj.level == 6 and sj.action in (0x1926, 0x1928) and not sj.in_save_menu():
            print(f"Sanity 0x5f6b EXIT at crs+{2259+i+1}: L{sj.level}A{sj.area} act={hex(sj.action)} st={sj.stars} ttm={hex(sj.course_stars[11])} rng={hex(sj.rng)}")
            break

    modes = make_steering_modes(us_s4)
    print(f"Scanning 5 prefixes x dr=0..112 (step 4) x gt_off=(0,1) x {len(modes)} steering modes...")

    hits = []
    candidates = []
    for dr in range(0, 116, 4):
        for gt_off in (0, 1):
            est_f = dr // 4 + gt_off
            candidates.append((est_f, dr, gt_off))
    candidates.sort()

    for p_idx, (pname, steps, snap_v69_exit, snap_entry_full, snap_entry_mut, rng_base, gt_base) in enumerate(prefixes):
        g.memory.write(g.store, snap_entry_full, 0)
        rng_at = [rng_base]
        for _ in range(120):
            rng_at.append(rng_step(rng_at[-1]))
        best_so_far = hits[0]["est_f"] if hits else 999
        for est_f, dr, gt_off in candidates:
            if est_f > best_so_far:
                break
            C.restore_mutable(gen, g, snap_entry_mut)
            rv = rng_at[dr]
            C.write_bytes(g, C.JP["gRandomSeed16"], struct.pack("<H", rv))
            C.write_bytes(g, C.JP["gGlobalTimer"], struct.pack("<I", gt_base + gt_off))
            for p in crs_2255:
                g.step_game(p)
            if sj.coins < 99 or held_idx(sj) != 60:
                continue
            snap_2255 = C.dump_mutable(gen, g)
            found_mode = None
            for mname, mpads in modes:
                C.restore_mutable(gen, g, snap_2255)
                for p in mpads:
                    g.step_game(p)
                if sj.coins >= 100 and obj_active(sj, 60) and obj_bhv(sj, 60) == BHV_S3:
                    exit_f = None
                    for ti, tp in enumerate(tail_pads):
                        g.step_game(tp)
                        if sj.level == 6 and sj.action in (0x1926, 0x1928) and not sj.in_save_menu():
                            exit_f = 2259 + ti + 1
                            break
                    if exit_f is not None and (sj.course_stars[11] & 0x44) == 0x44:
                        found_mode = (mname, [(p.button, p.stick_x, p.stick_y) for p in mpads], exit_f, sj.action, sj.stars, sj.course_stars[11], sj.rng)
                        break
            if found_mode:
                mname, mpads_l, exit_f, eact, estars, ettm, erng = found_mode
                rec = {
                    "prefix": pname,
                    "dr": dr,
                    "gt_off": gt_off,
                    "gt_parity": (gt_base + gt_off) % 2,
                    "est_f": est_f,
                    "entry_rng": rv,
                    "entry_rng_hex": hex(rv),
                    "mode": mname,
                    "s4": mpads_l,
                    "crs_len": exit_f,
                    "tot_est": 201 + est_f + exit_f,
                    "exit_act": hex(eact),
                    "exit_stars": estars,
                    "exit_ttm": hex(ettm),
                    "exit_rng": erng,
                }
                hits.append(rec)
                hits.sort(key=lambda x: (x["tot_est"], x["est_f"]))
                best_so_far = hits[0]["est_f"]
                print(f"HIT! {pname} dr={dr} gt_off={gt_off} (p={(gt_base+gt_off)%2}) est_f=+{est_f}f rng={hex(rv)} mode={mname} crs={exit_f}f tot~{201+est_f+exit_f}f ({time.time()-t0:.1f}s)")
                if best_so_far <= 2:
                    break
        if hits and hits[0]["est_f"] <= 2:
            break

    out_path = os.path.join(OUT_DIR, "best_live_s3clone.json")
    with open(out_path, "w") as f:
        json.dump({"hits": hits, "s3_bhv": hex(BHV_S3)}, f, indent=2)
    print(f"DONE in {time.time()-t0:.1f}s: {len(hits)} hits, best={hits[0] if hits else None}")

if __name__ == "__main__":
    main()
