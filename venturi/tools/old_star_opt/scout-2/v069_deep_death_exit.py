#!/usr/bin/env python3
"""Deep optimize #15 V069 TTM:S2 (+189f -> NEGATIVE delta!) by triggering Ukiki cage DIALOG_080 cleanly in JP & re-locking to 7310M's wind-pit death-exit!"""
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

A_BTN, B_BTN = 0x8000, 0x4000

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, jp_v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_start, us_end = 86142, 87323
    us_dur = us_end - us_start
    old_dur = len(jp_v69) - len(jp_prev)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base()
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:us_start]: ug.step_game(p)
    su.refresh_base()

    # Step Lockstep cleanly to s=755 and check where any extra frames came from
    sess = jc.LockstepSession(ug, us_start, jg, us_pads, jp_gen=jp_gen)
    prev_df = 0
    for s in range(755):
        sess.step_once()
        df = len(sess.jp_pads) - (sess.u_idx - us_start)
        if abs(df - prev_df) >= 3:
            print(f"  V069 drift s={s:3d} jp={len(sess.jp_pads):3d} us={sess.u_idx-us_start:3d} df={df:+4d} L{sj.level}A{sj.area} jp_act={hex(sj.action)} us_act={hex(su.action)} jp_dlg={sj.dialog} us_dlg={su.dialog}")
            prev_df = df

    snap_j755 = jc.dump_mutable(jp_gen, jg)
    snap_u755 = jc.dump_mutable(us_gen, ug)
    u755 = sess.u_idx
    pads_755 = list(sess.jp_pads)
    print(f"At s=755: jp={len(pads_755)}f us={u755-us_start}f pos={tuple(round(v,1) for v in sj.pos)} us_pos={tuple(round(v,1) for v in su.pos)}")

    # Find exact US frame where Ukiki cage dialog (DIALOG_080) finishes and Mario starts moving into the wind pit!
    ug2 = us_gen.create_game(); su2 = jc.FastState(ug2, jc.US)
    for p in us_pads[:u755]: ug2.step_game(p)
    su2.refresh_base()
    us_post_dlg_u = None
    us_post_dlg_pos = None
    for u in range(u755, us_end):
        ug2.step_game(us_pads[u])
        if u > us_start + 820 and su2.action != 0x20001306 and us_post_dlg_u is None:
            us_post_dlg_u = u
            us_post_dlg_pos = su2.pos
            print(f"US post-cage-dialog: u={u} (rel={u-us_start}) act={hex(su2.action)} pos={tuple(round(v,1) for v in su2.pos)}")
            break
    snap_u_post = jc.dump_mutable(us_gen, ug2)

    # Sweep cage landing overrides from s=755 to trigger DIALOG_080, mash DIALOG_080 cleanly in JP,
    # then sync directly with US at us_post_dlg_u using pd_gain so Mario jumps straight into the wind-pit death-exit!
    best = None
    for off in range(10, 19, 1):
        for dur in (2, 4, 6, 8):
            for mode in ("neutral", "back", "drop_b", "back_b"):
                jc.restore_mutable(jp_gen, jg, snap_j755); sj.refresh_base()
                jc.restore_mutable(us_gen, ug, snap_u755); su.refresh_base()
                s_loc = jc.LockstepSession(ug, u755, jg, us_pads, jp_gen=jp_gen)
                for _ in range(off):
                    s_loc.step_once()
                hit_dlg = False
                for k in range(dur):
                    u_p = us_pads[min(s_loc.u_idx, us_end - 1)]
                    if mode == "neutral": p = GamePad(0, 0, 0)
                    elif mode == "back": p = GamePad(0, -u_p.stick_x, -u_p.stick_y)
                    elif mode == "drop_b": p = GamePad(B_BTN if k == 0 else 0, 0, 0)
                    elif mode == "back_b": p = GamePad(B_BTN if k == 0 else 0, -u_p.stick_x, -u_p.stick_y)
                    s_loc._step_jp(p)
                    if sj.action == 0x20001306:
                        hit_dlg = True
                        break
                # Wait up to 15f neutral for 0x20001306 if not hit yet
                if not hit_dlg:
                    for _ in range(15):
                        s_loc._step_jp(GamePad(0, 0, 0))
                        if sj.action == 0x20001306:
                            hit_dlg = True
                            break
                if not hit_dlg:
                    continue
                # Mash through JP Ukiki cage dialog (0x20001306) cleanly!
                tog = 0
                for _ in range(120):
                    if sj.action != 0x20001306 and sj.time_stop == 0:
                        break
                    s_loc._step_jp(GamePad(A_BTN if (tog % 2 == 0) else B_BTN, 0, 0))
                    tog += 1
                if sj.action == 0x20001306:
                    continue
                d_cage = sum((sj.pos[i] - us_post_dlg_pos[i])**2 for i in range(3))**0.5
                # Now re-lock directly to US at us_post_dlg_u with pd_gain!
                snap_post_j = jc.dump_mutable(jp_gen, jg)
                pads_pre_pit = pads_755 + list(s_loc.jp_pads)
                for pd in (None, (0.20, 0.05, 60), (0.40, 0.10, 90), (0.70, 0.15, 127)):
                    jc.restore_mutable(jp_gen, jg, snap_post_j); sj.refresh_base()
                    jc.restore_mutable(us_gen, ug2, snap_u_post); su2.refresh_base()
                    s_pit = jc.LockstepSession(ug2, us_post_dlg_u, jg, us_pads, jp_gen=jp_gen, pd_gain=pd)
                    exit_len = None
                    for _ in range(420):
                        if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                            exit_len = len(pads_pre_pit) + len(s_pit.jp_pads)
                            break
                        if s_pit.u_idx >= us_end:
                            if sj.stars >= 71:
                                s_pit._step_jp(GamePad(0, 0, 0))
                                continue
                            break
                        s_pit.step_once()
                    if exit_len is not None and sj.stars == 71:
                        ttm_mask = jc.read_u16(sj.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
                        if (ttm_mask >> 1) & 1:  # S2!
                            if best is None or exit_len < best[0]:
                                best = (exit_len, f"off={off}_dur={dur}_{mode}_pd={pd}", pads_pre_pit + list(s_pit.jp_pads), hex(sj.action), tuple(round(v,1) for v in sj.pos))
                                print(f"  *** [PASS V069 DEATH-EXIT S2!!] {best[1]} dur={exit_len}f (delta={exit_len-us_dur:+d}f, SAVED {old_dur-exit_len}f!) act={best[3]} d_cage={d_cage:.1f} ***")

    if best:
        exit_len, desc, visit_pads, end_act, end_pos = best
        cur_p = os.path.join(OUT_DIR, "v069_opt.m64")
        cur_len = (os.path.getsize(cur_p) - 1024) // 4 if os.path.exists(cur_p) else 999999999
        full_pads = list(jp_prev) + visit_pads
        if len(full_pads) < cur_len:
            jc.save_m64(cur_p, hdr, full_pads)
            vhdr, vpads = jc.load_m64(cur_p)
            crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
            cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
            g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
            for p in vpads: g2.step_game(p)
            s2.refresh_base()
            ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
            ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
            new_dur = len(vpads) - len(jp_prev)
            print(f"\n[UPGRADED & VERIFIED #15 V069] {cur_p} ({desc})")
            print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} old_delta=+{old_dur-us_dur}f -> new_delta={new_dur-us_dur:+d}f | SAVED={old_dur-new_dur}f!")
            print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
            assert crc == 0x4EAA3D0E and cc == 0x004A
            assert s2.stars == 71 and s2.level == 6 and s2.area == 2 and "S2" in ttm_stars

if __name__ == "__main__":
    main()
