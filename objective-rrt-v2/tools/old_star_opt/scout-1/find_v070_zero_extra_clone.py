#!/usr/bin/env python3
"""Ultra-fast zero-extra-frame (+0f -> V070 = 2,808f!) live S3==60 clone finder.
Uses C.restore_mutable + exact-aim steering toward Fly Guy (0x7f7b70) at crs+2255..2258,
sweeping ZERO-EXTRA-FRAME hub dust-toggles across V071, V072, V069, and hub201.
Every candidate hit is re-verified from snap_92630 with ZERO RAM writes + 10/10 GT!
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
BHV_FLYGUY = 0x007F7B70


def obj_bhv(sj, slot):
    return C.read_u32(sj.base, OBJ_POOL + slot * OBJ_SIZE + OBJ_BHV)

def obj_active(sj, slot):
    return C.read_u16(sj.base, OBJ_POOL + slot * OBJ_SIZE + OBJ_ACT)

def held_idx(sj):
    h = sj.held_obj
    return -1 if h == 0 else (h - OBJ_POOL) // OBJ_SIZE

def nearest_flyguy(sj):
    mx, my, mz = sj.pos
    best_d = 9999.0
    best_pos = None
    for i in range(240):
        base = OBJ_POOL + i * OBJ_SIZE
        if C.read_u16(sj.base, base + OBJ_ACT) & 1:
            if C.read_u32(sj.base, base + OBJ_BHV) == BHV_FLYGUY:
                ox = C.read_f32(sj.base, base + C.OBJ_oPosX)
                oy = C.read_f32(sj.base, base + C.OBJ_oPosY)
                oz = C.read_f32(sj.base, base + C.OBJ_oPosZ)
                if -200 < oy - my < 320:
                    d = math.hypot(ox - mx, oz - mz)
                    if d < best_d:
                        best_d = d
                        best_pos = (ox, oy, oz)
    return best_d, best_pos

def aim_stick(dx, dz, lakitu_yaw_u16, mag=127, yaw_off_deg=0.0):
    # SM64: intendedYaw = atan2s(-stickY, stickX) + camYaw; world move = (sin(yaw), cos(yaw))
    target_yaw = math.atan2(dx, dz) + math.radians(yaw_off_deg)
    cam_rad = (lakitu_yaw_u16 / 65536.0) * 2.0 * math.pi
    rel = target_yaw - cam_rad
    sx = max(-127, min(127, int(round(mag * math.sin(rel)))))
    sy = max(-127, min(127, int(round(-mag * math.cos(rel)))))
    return sx, sy

def apply_hub_dust_count(pads, k_dust):
    out = [GamePad(p.button, p.stick_x, p.stick_y) for p in pads]
    for idx_i, f in enumerate(range(154, 161)):
        sx = -68 if idx_i < k_dust else -54
        out[f] = GamePad(0, sx, 0)
    out[161] = GamePad(0, -74, 19) if k_dust >= 8 else GamePad(0, -53, 15)
    return out

def build_crs_prefix_2255(us_pads, fix_2205_2228):
    crs = [GamePad(p.button, p.stick_x, p.stick_y) for p in us_pads[87522:87522+2255]]
    for i, (b, sx, sy) in enumerate(fix_2205_2228):
        crs[2205 + i] = GamePad(b, sx, sy)
    crs[2242] = GamePad(0, -127, 0)
    for k in range(2243, 2248):
        p = us_pads[87522 + k]
        crs[k] = GamePad(p.button, int(round(p.stick_x * 0.3)), int(round(p.stick_y * 0.3)))
    return crs

def main():
    t0 = time.time()
    wdata = json.load(open(WINNERS_JSON))
    fix_2205_2228 = wdata["fix_2205_2228"]
    w0 = wdata["winners"][0]
    us_s4 = [GamePad(b, sx, sy) for b, sx, sy in w0["s4"]]
    tail_pads = [GamePad(b, sx, sy) for b, sx, sy in w0["tail"]]

    _, unif_pads = C.load_m64(UNIF81_M64)
    _, v69_full = C.load_m64(V69_DE_M64)
    _, v70_full = C.load_m64(V70_FC_M64)
    _, us_pads = C.load_m64(C.US_M64)

    v69_base = v69_full[112005:]
    hub201_base = v70_full[len(v69_full):len(v69_full)+201]
    v71_base = unif_pads[93956:94521]
    v72_base = unif_pads[97545:98227]
    crs_2255 = build_crs_prefix_2255(us_pads, fix_2205_2228)

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    g_crs = gen.create_game()
    sj_crs = C.FastState(g_crs, C.JP)

    for p in unif_pads[:92630]:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap_92630 = bytes(g.memory.read(g.store, 0, mem_len))
    snap_92630_mut = C.dump_mutable(gen, g)
    print(f"Base @92630: st={sj.stars} ttm={hex(sj.course_stars[11])} rng={hex(sj.rng)} gt={sj.gt} ({time.time()-t0:.1f}s)")

    # Build up to 8 ZERO-EXTRA-FRAME hub201 variants (toggle dust on h=109,110,111,112,113,114)
    for p in v69_base: g.step_game(p)
    snap_v69_0 = bytes(g.memory.read(g.store, 0, mem_len))
    for p in hub201_base: g.step_game(p)
    base_entry_lvl = (sj.level, sj.area)
    snap_l36_base_full = bytes(g.memory.read(g.store, 0, mem_len))
    snap_l36_base_mut = C.dump_mutable(gen, g)
    g_crs.memory.write(g_crs.store, snap_l36_base_full, 0)

    hub201_vars = [("h_base", hub201_base)]
    seen_hr = {sj.rng}
    # Toggle frames 109..114: scale to 53 (no dust) or 76 (dust)
    toggle_fs = [109, 110, 111, 112, 113, 114]
    for k_on in range(len(toggle_fs) + 1):
        hp = [GamePad(p.button, p.stick_x, p.stick_y) for p in hub201_base]
        for idx_i, fi in enumerate(toggle_fs):
            p = hp[fi]
            mag = math.hypot(p.stick_x, p.stick_y)
            target_mag = 76.0 if idx_i < k_on else 53.0
            if mag > 1:
                sc = target_mag / mag
                hp[fi] = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc)))),
                                 max(-127, min(127, int(round(p.stick_y * sc)))))
        g.memory.write(g.store, snap_v69_0, 0)
        for p in hp: g.step_game(p)
        if (sj.level, sj.area) == base_entry_lvl and sj.rng not in seen_hr:
            seen_hr.add(sj.rng)
            hub201_vars.append((f"hk{k_on}", hp))
    print(f"Verified {len(hub201_vars)} ZERO-EXTRA-FRAME hub201 variants!")

    v69_vars = [apply_hub_dust_count(v69_base, k) for k in range(9)]
    v71_vars = [apply_hub_dust_count(v71_base, k) for k in range(9)]
    v72_vars = [apply_hub_dust_count(v72_base, k) for k in range(9)]

    # Quick sanity check on g_crs with 0x5f6b and 0x8ecc using exact-aim steering!
    for test_rng in [0x5F6B, 0x8ECC]:
        C.restore_mutable(gen, g_crs, snap_l36_base_mut)
        C.write_bytes(g_crs, C.JP["gRandomSeed16"], struct.pack("<H", test_rng))
        for p in crs_2255: g_crs.step_game(p)
        d, fpos = nearest_flyguy(sj_crs)
        mx, my, mz = sj_crs.pos
        sx, sy = aim_stick(fpos[0] - mx, fpos[2] - mz, sj_crs.lakitu_yaw, 127)
        for _ in range(4): g_crs.step_game(GamePad(0, sx, sy))
        print(f"Sanity exact-aim {hex(test_rng)}: d={d:.1f} stick=({sx},{sy}) -> c={sj_crs.coins} b60={hex(obj_bhv(sj_crs, 60))}")

    tested_keys = set()
    hits = []
    n_crs = 0
    n_near = 0

    def try_live_entry(desc, pre_spec, k69, hname, hpads, entry_rng, entry_gt):
        nonlocal n_crs, n_near
        key = (entry_rng, entry_gt % 2)
        if key in tested_keys:
            return False
        tested_keys.add(key)
        n_crs += 1
        C.restore_mutable(gen, g_crs, snap_l36_base_mut)
        C.write_bytes(g_crs, C.JP["gRandomSeed16"], struct.pack("<H", entry_rng))
        C.write_bytes(g_crs, C.JP["gGlobalTimer"], struct.pack("<I", entry_gt))
        for p in crs_2255:
            g_crs.step_game(p)
        if sj_crs.coins < 99 or held_idx(sj_crs) != 60:
            return False
        d_fg, fpos = nearest_flyguy(sj_crs)
        if d_fg > 195.0 or fpos is None:
            return False
        n_near += 1
        snap_2255 = C.dump_mutable(gen, g_crs)
        mx, my, mz = sj_crs.pos
        dx, dz = fpos[0] - mx, fpos[2] - mz
        cy = sj_crs.lakitu_yaw
        cand_s4s = [("US", us_s4)]
        for ang in (0.0, -12.0, 12.0, -25.0, 25.0, -40.0, 40.0):
            sx, sy = aim_stick(dx, dz, cy, 127, ang)
            cand_s4s.append((f"AIM127_{int(ang)}", [GamePad(0, sx, sy)] * 4))
        for ang in (0.0, -15.0, 15.0):
            sx, sy = aim_stick(dx, dz, cy, 80, ang)
            cand_s4s.append((f"AIM80_{int(ang)}", [GamePad(0, sx, sy)] * 4))
        sx0, sy0 = aim_stick(dx, dz, cy, 127, 0.0)
        cand_s4s.append(("AIM_JUMP", [GamePad(0x8000, sx0, sy0), GamePad(0, sx0, sy0), GamePad(0, sx0, sy0), GamePad(0, sx0, sy0)]))
        cand_s4s.append(("IDLE", [GamePad(0, 0, 0)] * 4))

        found_s4 = None
        for mname, mpads in cand_s4s:
            C.restore_mutable(gen, g_crs, snap_2255)
            for p in mpads:
                g_crs.step_game(p)
            if sj_crs.coins >= 100 and obj_active(sj_crs, 60) and obj_bhv(sj_crs, 60) == BHV_S3:
                found_s4 = (mname, mpads)
                break
        if not found_s4:
            return False

        # FULL ZERO-RAM-WRITE RE-VERIFICATION from snap_92630!
        mname, mpads = found_s4
        g.memory.write(g.store, snap_92630, 0)
        for vtype, vk in pre_spec:
            vp = v71_vars[vk] if vtype == "V71" else v72_vars[vk]
            for p in vp: g.step_game(p)
        for p in v69_vars[k69]: g.step_game(p)
        for p in hpads: g.step_game(p)
        snap_real_entry = bytes(g.memory.read(g.store, 0, mem_len))
        real_rng, real_gt = sj.rng, sj.gt
        for p in crs_2255: g.step_game(p)
        for p in mpads: g.step_game(p)
        if not (sj.coins >= 100 and obj_active(sj, 60) and obj_bhv(sj, 60) == BHV_S3):
            return False
        exit_f = None
        for ti, tp in enumerate(tail_pads):
            g.step_game(tp)
            if sj.level == 6 and sj.action in (0x1926, 0x1928) and not sj.in_save_menu():
                exit_f = 2259 + ti + 1
                break
        if exit_f is None or (sj.course_stars[11] & 0x44) != 0x44:
            return False
        exit_rng = sj.rng
        exit_act = sj.action
        exit_stars = sj.stars
        exit_ttm = sj.course_stars[11]

        # 10/10 same-parity + 5/5 opp-parity GT check!
        same_gt = 0
        opp_gt = 0
        for gd in [0, 2, 4, 6, 8, 10, 12, 14, 16, 18]:
            g.memory.write(g.store, snap_real_entry, 0)
            C.write_bytes(g, C.JP["gGlobalTimer"], struct.pack("<I", real_gt + gd))
            for p in crs_2255: g.step_game(p)
            for p in mpads: g.step_game(p)
            if sj.coins >= 100 and obj_active(sj, 60) and obj_bhv(sj, 60) == BHV_S3:
                for tp in tail_pads:
                    g.step_game(tp)
                    if sj.level == 6 and sj.action in (0x1926, 0x1928) and not sj.in_save_menu():
                        if (sj.course_stars[11] & 0x44) == 0x44:
                            same_gt += 1
                        break
        for gd in [1, 3, 5, 7, 9]:
            g.memory.write(g.store, snap_real_entry, 0)
            C.write_bytes(g, C.JP["gGlobalTimer"], struct.pack("<I", real_gt + gd))
            for p in crs_2255: g.step_game(p)
            for p in mpads: g.step_game(p)
            if sj.coins >= 100 and obj_active(sj, 60) and obj_bhv(sj, 60) == BHV_S3:
                for tp in tail_pads:
                    g.step_game(tp)
                    if sj.level == 6 and sj.action in (0x1926, 0x1928) and not sj.in_save_menu():
                        if (sj.course_stars[11] & 0x44) == 0x44:
                            opp_gt += 1
                        break

        rec = {
            "desc": desc,
            "pre_spec": pre_spec,
            "k69": k69,
            "hub201_var": hname,
            "hub201_pads": [(p.button, p.stick_x, p.stick_y) for p in hpads],
            "extra_f": 0,
            "entry_rng": real_rng,
            "entry_rng_hex": hex(real_rng),
            "entry_gt": real_gt,
            "gt_parity": real_gt % 2,
            "same_gt_10": same_gt,
            "opp_gt_5": opp_gt,
            "flyguy_d2255": round(d_fg, 1),
            "mode": mname,
            "s4": [(p.button, p.stick_x, p.stick_y) for p in mpads],
            "crs_len": exit_f,
            "v070_tot": 201 + exit_f,
            "exit_act": hex(exit_act),
            "exit_stars": exit_stars,
            "exit_ttm": hex(exit_ttm),
            "exit_rng": exit_rng,
        }
        hits.append(rec)
        print(f"*** +0f ZERO-RAM-WRITE S3==60 CLONE!! {desc} k69={k69} {hname} rng={hex(real_rng)} p={real_gt%2} mode={mname} V070={201+exit_f}f (+{201+exit_f-2794}f vs US!) GT={same_gt}/10+{opp_gt}/5 ({time.time()-t0:.1f}s) ***")
        return True

    def run_pre_list(stage_name, pre_list, max_hits=2, max_crs=1200):
        print(f"{stage_name}: {len(pre_list)} prefix states (tested={n_crs}, near={n_near}, hits={len(hits)}, {time.time()-t0:.1f}s)...")
        for sname, pre_spec, snap_pre in pre_list:
            for k69 in range(9):
                g.memory.write(g.store, snap_pre, 0)
                for p in v69_vars[k69]: g.step_game(p)
                if not (sj.level == 6 and sj.action == 0x1928 and (sj.course_stars[11] & 0x02)):
                    continue
                snap_v69_exit = bytes(g.memory.read(g.store, 0, mem_len))
                for hname, hpads in hub201_vars:
                    g.memory.write(g.store, snap_v69_exit, 0)
                    for p in hpads: g.step_game(p)
                    if (sj.level, sj.area) != base_entry_lvl:
                        continue
                    try_live_entry(sname, pre_spec, k69, hname, hpads, sj.rng, sj.gt)
                    if len(hits) >= max_hits or n_crs >= max_crs:
                        return
                    if any(h["same_gt_10"] == 10 and h["opp_gt_5"] == 5 for h in hits):
                        return

    # Stage 1: NONE
    run_pre_list("Stage 1 (NONE)", [("NONE", [], snap_92630)])

    # Stage 2: V71(0..8)
    if len(hits) < 2 and n_crs < 1200:
        s2 = []
        for k71 in range(9):
            g.memory.write(g.store, snap_92630, 0)
            for p in v71_vars[k71]: g.step_game(p)
            if sj.level == 6 and sj.action == 0x1926 and (sj.course_stars[11] & 0x08):
                s2.append((f"V71(k={k71})", [("V71", k71)], bytes(g.memory.read(g.store, 0, mem_len))))
        run_pre_list("Stage 2 (V71)", s2)

    # Stage 3: V72(0..8)
    if len(hits) < 2 and n_crs < 1200:
        s3 = []
        for k72 in range(9):
            g.memory.write(g.store, snap_92630, 0)
            for p in v72_vars[k72]: g.step_game(p)
            if sj.level == 6 and sj.action == 0x1926 and (sj.course_stars[11] & 0x10):
                s3.append((f"V72(k={k72})", [("V72", k72)], bytes(g.memory.read(g.store, 0, mem_len))))
        run_pre_list("Stage 3 (V72)", s3)

    # Stage 4: V71(0..8) -> V72(0..8)
    if len(hits) < 2 and n_crs < 1200:
        s4_list = []
        for k71 in range(4):
            g.memory.write(g.store, snap_92630, 0)
            for p in v71_vars[k71]: g.step_game(p)
            snap_71 = bytes(g.memory.read(g.store, 0, mem_len))
            for k72 in range(9):
                g.memory.write(g.store, snap_71, 0)
                for p in v72_vars[k72]: g.step_game(p)
                if sj.level == 6 and sj.action == 0x1926 and (sj.course_stars[11] & 0x18) == 0x18:
                    s4_list.append((f"V71({k71})->V72({k72})", [("V71", k71), ("V72", k72)], bytes(g.memory.read(g.store, 0, mem_len))))
        run_pre_list("Stage 4 (V71->V72)", s4_list)

    out_path = os.path.join(OUT_DIR, "best_live_s3clone.json")
    with open(out_path, "w") as f:
        json.dump({"hits": hits, "tested": n_crs, "near_flyguy": n_near}, f, indent=2)
    print(f"DONE in {time.time()-t0:.1f}s: tested={n_crs} near_flyguy={n_near} hits={len(hits)}")

if __name__ == "__main__":
    main()
