#!/usr/bin/env python3
"""Complete V018 BoB:S1 from v018_after_t3.json -> Dive to star spawn -> JP DIALOG_116 mash -> Frame-1 bhvSpawnedStar catch -> Save Menu -> L6A1!"""
import json, math, os, re, sys
OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

V017_M64 = os.path.join(OBRRT, "tools/jp_port/chain/v017.m64")
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
T3_JSON = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_after_t3.json")
OUT_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_opt.m64")
TRIG_INC = "/workspaces/sm64-combined/sm64-binds/sm64-port/include/trig_tables.inc.c"

txt = open(TRIG_INC).read()
ARCTAN_TBL = [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|-?\d+", re.search(r"gArctanTable\[0x401\]\s*=\s*\{([^}]+)\}", txt, re.S).group(1))]

def sm64_atan2s(y, x):
    def lu(a, b): return ARCTAN_TBL[int(a / b * 1024.0 + 0.5)] if b != 0 else 0
    if x >= 0:
        if y >= 0: ret = lu(x, y) if y >= x else 0x4000 - lu(y, x)
        else: y = -y; ret = 0x4000 + lu(y, x) if y < x else 0x8000 - lu(x, y)
    else:
        x = -x
        if y < 0: y = -y; ret = 0x8000 + lu(x, y) if y >= x else 0xC000 - lu(y, x)
        else: ret = 0xC000 + lu(y, x) if y < x else (0x10000 - lu(x, y)) & 0xFFFF
    ret &= 0xFFFF
    return ret - 0x10000 if ret >= 0x8000 else ret

def yaw_to_stick(ty, cam, mag=127):
    rel = ((ty - cam + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rad))))), max(-128, min(127, int(round(-mag * math.cos(rad)))))

def get_obj(st, pool, bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == bhv:
            return (C.read_i32(st.base, b+332), C.read_i32(st.base, b+336), C.read_i32(st.base, b+340),
                    C.read_f32(st.base, b+0xA0), C.read_f32(st.base, b+0xA4), C.read_f32(st.base, b+0xA8),
                    C.read_i32(st.base, b+0x138))
    return None

def main():
    t3 = json.load(open(T3_JSON))
    v017_hdr, v017_pads = C.load_m64(V017_M64)
    _, pre_pads = C.load_m64(PREFIX_M64)
    assert len(v017_pads) == 22807 and pre_pads[:22807] == v017_pads

    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = jp_gen.create_game()
    all_pads = list(pre_pads)
    for p in pre_pads: g.step_game(p)
    for b, sx, sy in t3["pads"]:
        p = GamePad(b, sx, sy)
        g.step_game(p); all_pads.append(p)
    sj = C.FastState(g, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    sstar_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvSpawnedStar"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]
    print(f"[T3 END] jp_f={len(all_pads)} M=({sj.pos[0]:.2f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) act={hex(sj.action)} KBB={get_obj(sj,pool,kbb_jp)[:3]} bhvSpawnedStar={hex(sstar_jp)}")
    snap_t3 = C.dump_mutable(jp_gen, g)

    # Test dive-sprint to (1985, -4510) + DIALOG_116 mash phases + jump vs GP catch + save menu phase!
    best_finish = None
    for park_x in (1985.0, 1940.0, 1912.0):
        for dlg_phase in (0, 1):
            for dlg_btn in (0x8000, 0x4000, 0xC000):
                for catch_mode in ("jump_gp", "jump_only"):
                    for save_phase in (0, 1):
                        C.restore_mutable(jp_gen, g, snap_t3); sj.refresh_base()
                        seg = []
                        dlg_start = None
                        dlg_end = None
                        star_grab_f = None
                        star_seen = None
                        for f in range(420):
                            st = get_obj(sj, pool, sstar_jp)
                            if st is not None and star_seen is None:
                                star_seen = (f, round(st[3],1), round(st[4],1), round(st[5],1))
                            if sj.level == 6 and sj.area == 1 and sj.stars == 21 and sj.action == 0x1926:
                                tot = len(all_pads) + len(seg)
                                dur = tot - 22807
                                delta = dur - 1295
                                if best_finish is None or tot < best_finish[0]:
                                    best_finish = (tot, delta, list(seg), park_x, dlg_phase, hex(dlg_btn), catch_mode, save_phase, dlg_start, dlg_end, star_grab_f, star_seen, sj.rng)
                                    print(f"  *** [NEW BEST] total={tot} dur={dur} DELTA={delta:+d}f (saved={24924-tot}f!) park={park_x} dlg={dlg_start}..{dlg_end}({dlg_end-dlg_start if dlg_end else '?'}f) grab={star_grab_f} mode={catch_mode} btn={hex(dlg_btn)} rng={hex(sj.rng)}")
                                break

                            if sj.dialog == 116 or sj.action == 0x20001306:
                                if dlg_start is None: dlg_start = f
                                btn = dlg_btn if ((f + dlg_phase) % 2 == 0) else 0
                                p = GamePad(btn, 0, 0)
                            elif sj.stars == 21 or sj.action in (0x00001302, 0x00001303, 0x00001307, 0x00001904):
                                if star_grab_f is None: star_grab_f = f
                                p = GamePad(0x8000 if ((f + save_phase) % 2 == 0) else 0, 0, 0)
                            else:
                                if dlg_start is not None and dlg_end is None:
                                    dlg_end = f
                                if st is not None:
                                    tx, tz = st[3], st[5]
                                    sy_star = st[4]
                                else:
                                    tx, tz = park_x, -4510.0 if park_x > 1950 else -4550.0
                                    sy_star = 4500.0
                                dist = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                                ang = sm64_atan2s(tz - sj.pos[2], tx - sj.pos[0])
                                if f == 0 and sj.action == 0x00880456:
                                    p = GamePad(0x8000, *yaw_to_stick(ang, sj.lakitu_yaw, 127))
                                elif st is not None and dlg_end is not None and f >= dlg_end + 100:
                                    # Star spawn cutscene ending — jump (+ optional GP) straight into bhvSpawnedStar!
                                    if sj.pos[1] < 4295.0 and dist < 110.0:
                                        p = GamePad(0x8000, *yaw_to_stick(ang, sj.lakitu_yaw, 127 if dist > 15 else 0))
                                    elif catch_mode == "jump_gp" and sj.action == 0x03000880 and sj.pos[1] >= 4330.0:
                                        p = GamePad(0x2000, *yaw_to_stick(ang, sj.lakitu_yaw, 127))
                                    else:
                                        p = GamePad(0, *yaw_to_stick(ang, sj.lakitu_yaw, 127 if dist > 10 else 0))
                                elif dist < 15.0:
                                    p = GamePad(0, 0, 0)
                                else:
                                    # Fast dive-rollout sprint before DIALOG_116!
                                    btn = 0
                                    if sj.action == 0x04000440 and sj.fvel > 29.0 and dist > 220.0:
                                        btn = 0x4000
                                    elif sj.action == 0x00880456:
                                        btn = 0x8000
                                    p = GamePad(btn, *yaw_to_stick(ang, sj.lakitu_yaw, 127))
                            g.step_game(p); seg.append(p)

    assert best_finish is not None, "No finish found!"
    tot, delta, best_seg, park_x, dp, db, cm, sp, ds, de, gf, ss, rng = best_finish
    final_pads = all_pads + best_seg
    os.makedirs(os.path.dirname(OUT_M64), exist_ok=True)
    C.save_m64(OUT_M64, v017_hdr, final_pads)
    print(f"\n>>> SAVED {OUT_M64}! total={len(final_pads)}f dur={len(final_pads)-22807}f DELTA={delta:+d}f (saved={24924-len(final_pads)}f vs old chain/v018.m64!) star_seen={ss} exit_rng={hex(rng)} <<<")

if __name__ == "__main__":
    main()
